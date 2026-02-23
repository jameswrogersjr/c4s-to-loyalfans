#!/usr/bin/env python3
"""
Shared memory ring buffer for log messages.
Uses mmap for zero-copy sharing between processes/threads.
Also writes to a traditional log file for persistence.
"""

import mmap
import struct
import threading
import os
from pathlib import Path
from datetime import datetime

# Ring buffer layout in shared memory:
# [4 bytes: write_pos] [4 bytes: read_pos] [4 bytes: entry_count] [rest: log entries]
# Each log entry: [2 bytes: length] [N bytes: message]

HEADER_SIZE = 12  # write_pos (4) + read_pos (4) + count (4)
MAX_ENTRY_SIZE = 512
BUFFER_SIZE = 1024 * 1024  # 1MB buffer
SHM_PATH = "/dev/shm/loyalfans_log_buffer"

# Log file path
LOG_DIR = Path(__file__).parent
LOG_FILE = None  # Will be set on first write


class SharedLogWriter:
    """Write logs to shared memory buffer and file"""

    def __init__(self):
        self.lock = threading.Lock()
        self.mm = None
        self.fd = None
        self.log_file = None
        self.log_file_handle = None
        self._init_buffer()
        self._init_log_file()

    def _init_buffer(self):
        """Initialize or open the shared memory buffer"""
        try:
            # Create/open the file
            self.fd = os.open(SHM_PATH, os.O_RDWR | os.O_CREAT, 0o666)

            # Ensure file is the right size
            os.ftruncate(self.fd, BUFFER_SIZE)

            # Memory map it
            self.mm = mmap.mmap(self.fd, BUFFER_SIZE, mmap.MAP_SHARED,
                               mmap.PROT_READ | mmap.PROT_WRITE)

            # Initialize header if new
            write_pos, read_pos, count = self._read_header()
            if write_pos == 0 and read_pos == 0 and count == 0:
                self._write_header(HEADER_SIZE, HEADER_SIZE, 0)

        except Exception as e:
            print(f"SharedLogWriter init error: {e}")
            self.mm = None

    def _init_log_file(self):
        """Initialize the log file"""
        try:
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            self.log_file = LOG_DIR / f"loyalfans_upload_{timestamp}.log"
            self.log_file_handle = open(self.log_file, 'a', encoding='utf-8')
        except Exception as e:
            print(f"Log file init error: {e}")
            self.log_file_handle = None

    def _read_header(self):
        """Read buffer header"""
        if not self.mm:
            return HEADER_SIZE, HEADER_SIZE, 0
        self.mm.seek(0)
        data = self.mm.read(HEADER_SIZE)
        return struct.unpack('III', data)

    def _write_header(self, write_pos, read_pos, count):
        """Write buffer header"""
        if not self.mm:
            return
        self.mm.seek(0)
        self.mm.write(struct.pack('III', write_pos, read_pos, count))

    def write(self, message):
        """Write a log message to both shared memory and file"""
        with self.lock:
            timestamp = datetime.now().strftime("%H:%M:%S")
            timestamped_msg = f"{timestamp} {message}"

            # Write to file first (always)
            if self.log_file_handle:
                try:
                    self.log_file_handle.write(f"{timestamped_msg}\n")
                    self.log_file_handle.flush()
                except:
                    pass

            # Write to shared memory buffer
            if not self.mm:
                return

            try:
                # Truncate message if too long
                msg = timestamped_msg[:MAX_ENTRY_SIZE - 2]
                if isinstance(msg, str):
                    msg = msg.encode('utf-8', errors='replace')

                entry_size = 2 + len(msg)  # 2 bytes for length

                write_pos, read_pos, count = self._read_header()

                # Check if we have space (wrap around if needed)
                if write_pos + entry_size >= BUFFER_SIZE:
                    write_pos = HEADER_SIZE  # Wrap to start

                # Write the entry
                self.mm.seek(write_pos)
                self.mm.write(struct.pack('H', len(msg)))
                self.mm.write(msg)

                # Update header
                new_write_pos = write_pos + entry_size
                self._write_header(new_write_pos, read_pos, count + 1)

            except Exception as e:
                pass  # Silently fail for shared memory

    def clear(self):
        """Clear the buffer"""
        if not self.mm:
            return
        with self.lock:
            self._write_header(HEADER_SIZE, HEADER_SIZE, 0)

    def close(self):
        """Close the buffer and log file"""
        if self.log_file_handle:
            self.log_file_handle.close()
        if self.mm:
            self.mm.close()
        if self.fd:
            os.close(self.fd)


class SharedLogReader:
    """Read logs from shared memory buffer"""

    def __init__(self):
        self.mm = None
        self.fd = None
        self.last_read_pos = HEADER_SIZE
        self.lines = []  # Local cache
        self.max_lines = 1000
        self._init_buffer()

    def _init_buffer(self):
        """Open the shared memory buffer for reading"""
        try:
            if not os.path.exists(SHM_PATH):
                return

            self.fd = os.open(SHM_PATH, os.O_RDONLY)
            self.mm = mmap.mmap(self.fd, BUFFER_SIZE, mmap.MAP_SHARED,
                               mmap.PROT_READ)
        except Exception as e:
            print(f"SharedLogReader init error: {e}")
            self.mm = None

    def _read_header(self):
        """Read buffer header"""
        if not self.mm:
            return HEADER_SIZE, HEADER_SIZE, 0
        self.mm.seek(0)
        data = self.mm.read(HEADER_SIZE)
        return struct.unpack('III', data)

    def read_new(self):
        """Read new log entries since last read"""
        if not self.mm:
            self._init_buffer()  # Try to connect
            if not self.mm:
                return []

        new_lines = []
        try:
            write_pos, read_pos, count = self._read_header()

            # If write position is at header, buffer was cleared
            if write_pos <= HEADER_SIZE:
                self.last_read_pos = HEADER_SIZE
                return []

            # Handle wrap-around: if write_pos < last_read_pos, buffer wrapped
            if write_pos < self.last_read_pos:
                self.last_read_pos = HEADER_SIZE

            # Read from our last position to current write position
            while self.last_read_pos < write_pos:
                if self.last_read_pos >= BUFFER_SIZE - 2:
                    break

                self.mm.seek(self.last_read_pos)
                length_data = self.mm.read(2)
                if len(length_data) < 2:
                    break

                length = struct.unpack('H', length_data)[0]
                if length == 0 or length > MAX_ENTRY_SIZE:
                    # Corrupted entry, skip to next potential entry
                    self.last_read_pos += 1
                    continue

                msg_data = self.mm.read(length)
                if len(msg_data) < length:
                    break

                try:
                    msg = msg_data.decode('utf-8', errors='replace')
                    new_lines.append(msg)
                    self.lines.append(msg)
                except:
                    pass

                self.last_read_pos += 2 + length

            # Trim local cache
            if len(self.lines) > self.max_lines:
                self.lines = self.lines[-self.max_lines:]

        except Exception as e:
            pass

        return new_lines

    def get_all(self):
        """Get all cached lines"""
        self.read_new()  # Update first
        return list(self.lines)

    def clear(self):
        """Clear local cache"""
        self.lines = []
        self.last_read_pos = HEADER_SIZE

    def close(self):
        """Close the buffer"""
        if self.mm:
            self.mm.close()
        if self.fd:
            os.close(self.fd)


# Global instances for easy import
_writer = None
_reader = None


def get_writer():
    """Get the global log writer"""
    global _writer
    if _writer is None:
        _writer = SharedLogWriter()
    return _writer


def get_reader():
    """Get the global log reader"""
    global _reader
    if _reader is None:
        _reader = SharedLogReader()
    return _reader


def log(message):
    """Write a log message"""
    get_writer().write(message)


def read_logs():
    """Read all logs"""
    return get_reader().get_all()


def clear_logs():
    """Clear logs - resets shared memory buffer and reader cache"""
    writer = get_writer()
    reader = get_reader()
    writer.clear()
    reader.clear()
    # Reset reader position to start
    reader.last_read_pos = HEADER_SIZE
