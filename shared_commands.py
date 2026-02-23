#!/usr/bin/env python3
"""
Shared memory command queue for inter-process control.
Uses mmap for zero-copy sharing between processes.

Commands are JSON objects like: {"action": "quit", "reason": "3 consecutive failures"}

The queue holds up to 16 pending commands.
"""

import mmap
import struct
import threading
import json
import os
from datetime import datetime

# Queue layout in shared memory:
# [4 bytes: write_index] [4 bytes: read_index] [4 bytes: sequence]
# Followed by 16 command slots, each:
# [4 bytes: sequence] [2 bytes: length] [506 bytes: command JSON]

HEADER_SIZE = 12  # write_idx (4) + read_idx (4) + seq (4)
MAX_CMD_SIZE = 506
SLOT_SIZE = 512  # 4 (seq) + 2 (len) + 506 (data)
NUM_SLOTS = 16
BUFFER_SIZE = HEADER_SIZE + (SLOT_SIZE * NUM_SLOTS)
SHM_PATH = "/dev/shm/loyalfans_commands"


class CommandSender:
    """Send commands via shared memory"""

    def __init__(self):
        self.lock = threading.Lock()
        self.mm = None
        self.fd = None
        self._init_buffer()

    def _init_buffer(self):
        """Initialize or open the shared memory buffer"""
        try:
            self.fd = os.open(SHM_PATH, os.O_RDWR | os.O_CREAT, 0o666)
            os.ftruncate(self.fd, BUFFER_SIZE)
            self.mm = mmap.mmap(self.fd, BUFFER_SIZE, mmap.MAP_SHARED,
                               mmap.PROT_READ | mmap.PROT_WRITE)

            # Initialize if new (all zeros)
            self.mm.seek(0)
            header = self.mm.read(HEADER_SIZE)
            if header == b'\x00' * HEADER_SIZE:
                self._write_header(0, 0, 1)

        except Exception as e:
            print(f"CommandSender init error: {e}")
            self.mm = None

    def _read_header(self):
        """Read buffer header: (write_idx, read_idx, sequence)"""
        if not self.mm:
            return 0, 0, 1
        self.mm.seek(0)
        data = self.mm.read(HEADER_SIZE)
        return struct.unpack('III', data)

    def _write_header(self, write_idx, read_idx, seq):
        """Write buffer header"""
        if not self.mm:
            return
        self.mm.seek(0)
        self.mm.write(struct.pack('III', write_idx, read_idx, seq))

    def send(self, action, **kwargs):
        """Send a command. Returns True if sent successfully."""
        if not self.mm:
            return False

        with self.lock:
            try:
                cmd = {"action": action, "time": datetime.now().isoformat(), **kwargs}
                cmd_json = json.dumps(cmd)
                cmd_bytes = cmd_json.encode('utf-8')[:MAX_CMD_SIZE]

                write_idx, read_idx, seq = self._read_header()

                # Calculate slot position
                slot_idx = write_idx % NUM_SLOTS
                slot_offset = HEADER_SIZE + (slot_idx * SLOT_SIZE)

                # Write command to slot
                self.mm.seek(slot_offset)
                self.mm.write(struct.pack('I', seq))  # Sequence number
                self.mm.write(struct.pack('H', len(cmd_bytes)))
                self.mm.write(cmd_bytes)
                # Pad rest of slot
                padding = MAX_CMD_SIZE - len(cmd_bytes)
                if padding > 0:
                    self.mm.write(b'\x00' * padding)

                # Update header
                self._write_header(write_idx + 1, read_idx, seq + 1)
                return True

            except Exception as e:
                print(f"CommandSender.send error: {e}")
                return False

    def close(self):
        """Close the buffer"""
        if self.mm:
            self.mm.close()
        if self.fd:
            os.close(self.fd)


class CommandReceiver:
    """Receive commands from shared memory"""

    def __init__(self):
        self.mm = None
        self.fd = None
        self.last_read_idx = 0
        self._init_buffer()

    def _init_buffer(self):
        """Open the shared memory buffer"""
        try:
            if not os.path.exists(SHM_PATH):
                # Create it
                fd = os.open(SHM_PATH, os.O_RDWR | os.O_CREAT, 0o666)
                os.ftruncate(fd, BUFFER_SIZE)
                os.close(fd)

            self.fd = os.open(SHM_PATH, os.O_RDWR)
            self.mm = mmap.mmap(self.fd, BUFFER_SIZE, mmap.MAP_SHARED,
                               mmap.PROT_READ | mmap.PROT_WRITE)

            # Sync read index with current state - use read_idx to resume from checkpoint
            write_idx, read_idx, seq = self._read_header()
            self.last_read_idx = read_idx  # Resume from last processed position

        except Exception as e:
            print(f"CommandReceiver init error: {e}")
            self.mm = None

    def _read_header(self):
        """Read buffer header"""
        if not self.mm:
            return 0, 0, 1
        self.mm.seek(0)
        data = self.mm.read(HEADER_SIZE)
        return struct.unpack('III', data)

    def _write_header(self, write_idx, read_idx, seq):
        """Write buffer header (to update read_idx)"""
        if not self.mm:
            return
        self.mm.seek(0)
        self.mm.write(struct.pack('III', write_idx, read_idx, seq))

    def receive(self):
        """
        Receive next pending command. Returns dict or None.
        Non-blocking - returns None if no commands pending.
        """
        if not self.mm:
            return None

        try:
            write_idx, read_idx, seq = self._read_header()

            # Check if there are unread commands
            if self.last_read_idx >= write_idx:
                return None

            # Check for overflow (missed commands)
            if write_idx - self.last_read_idx > NUM_SLOTS:
                # Missed some commands, skip to most recent
                self.last_read_idx = write_idx - NUM_SLOTS

            # Read from our slot
            slot_idx = self.last_read_idx % NUM_SLOTS
            slot_offset = HEADER_SIZE + (slot_idx * SLOT_SIZE)

            self.mm.seek(slot_offset)
            cmd_seq = struct.unpack('I', self.mm.read(4))[0]
            cmd_len = struct.unpack('H', self.mm.read(2))[0]

            if cmd_len == 0 or cmd_len > MAX_CMD_SIZE:
                self.last_read_idx += 1
                return None

            cmd_bytes = self.mm.read(cmd_len)
            cmd = json.loads(cmd_bytes.decode('utf-8'))

            self.last_read_idx += 1

            # Update read_idx in header
            self._write_header(write_idx, self.last_read_idx, seq)

            return cmd

        except Exception as e:
            print(f"CommandReceiver.receive error: {e}")
            return None

    def receive_all(self):
        """Receive all pending commands. Returns list."""
        commands = []
        while True:
            cmd = self.receive()
            if cmd is None:
                break
            commands.append(cmd)
        return commands

    def peek(self):
        """Check if there are pending commands without consuming them."""
        if not self.mm:
            return False
        write_idx, _, _ = self._read_header()
        return write_idx > self.last_read_idx

    def clear(self):
        """Clear all pending commands (mark as read)."""
        if not self.mm:
            return
        write_idx, read_idx, seq = self._read_header()
        self.last_read_idx = write_idx
        self._write_header(write_idx, write_idx, seq)

    def close(self):
        """Close the buffer"""
        if self.mm:
            self.mm.close()
        if self.fd:
            os.close(self.fd)


# Global instances
_sender = None
_receiver = None


def get_sender():
    """Get the global command sender"""
    global _sender
    if _sender is None:
        _sender = CommandSender()
    return _sender


def get_receiver():
    """Get the global command receiver"""
    global _receiver
    if _receiver is None:
        _receiver = CommandReceiver()
    return _receiver


def send_command(action, **kwargs):
    """Send a command"""
    return get_sender().send(action, **kwargs)


def receive_command():
    """Receive next command (or None)"""
    return get_receiver().receive()


def has_pending_commands():
    """Check if there are pending commands"""
    return get_receiver().peek()


def clear_commands():
    """Clear all pending commands"""
    get_receiver().clear()


# Convenience functions for common commands
def send_quit(reason=None):
    """Send quit command"""
    return send_command("quit", reason=reason)


def send_pause(reason=None):
    """Send pause command"""
    return send_command("pause", reason=reason)


def send_resume():
    """Send resume command"""
    return send_command("resume")


def send_skip():
    """Send skip command"""
    return send_command("skip")


def send_stop():
    """Send stop-after-current command"""
    return send_command("stop")
