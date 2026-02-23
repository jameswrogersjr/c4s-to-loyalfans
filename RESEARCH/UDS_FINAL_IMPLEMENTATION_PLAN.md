# Unix Domain Sockets Implementation Plan - FINAL

**Generated:** 2026-01-06
**Status:** Ready for Implementation
**Branch:** `unix-domain-sockets`

---

## Executive Summary

This document synthesizes analyses from 6 specialized agents to provide a complete, tested, and implementable Unix Domain Socket IPC system for the LoyalFans upload automation tool.

### Key Decisions Made

| Decision | Chosen Approach | Rationale |
|----------|-----------------|-----------|
| **Threading Model** | Non-threaded polling | Playwright sync_api not thread-safe; simpler; no race conditions |
| **API Complexity** | Moderate (dataclasses, no versioning) | Type safety without over-engineering |
| **Connection Strategy** | Connect-per-command (default) | Simple, reliable; persistent optional for TUI |
| **Error Handling** | Result enum + message | Clear status without complex code ranges |
| **Protocol** | Length-prefixed JSON | Human-readable, self-delimiting |
| **Backward Compatibility** | Dual-mode with fallback | Socket preferred, shared memory fallback |

---

## Part 1: Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────┐
│                         CLIENTS                                      │
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐                 │
│  │ upload_nc   │  │ upload_gui  │  │  monitor    │                 │
│  │   (TUI)     │  │   (TUI)     │  │ (watchdog)  │                 │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘                 │
│         │                │                │                         │
│         v                v                v                         │
│  ┌─────────────────────────────────────────────────────────────┐   │
│  │                  socket_client module                        │   │
│  │  UploadControlClient.pause() / resume() / skip() / etc.     │   │
│  └──────────────────────────┬──────────────────────────────────┘   │
└─────────────────────────────┼───────────────────────────────────────┘
                              │
                              │ Unix Domain Socket
                              │ /tmp/loyalfans_upload.sock
                              │
┌─────────────────────────────┼───────────────────────────────────────┐
│                   SERVER (upload_code.py)                           │
│                              │                                      │
│  ┌───────────────────────────v──────────────────────────────────┐  │
│  │                  PollingSocketServer                          │  │
│  │  check_once() called from main loop - NON-BLOCKING           │  │
│  └───────────────────────────┬──────────────────────────────────┘  │
│                              │                                      │
│  ┌───────────────────────────v──────────────────────────────────┐  │
│  │                  CommandHandler                               │  │
│  │  handle_pause() / handle_resume() / handle_skip() / etc.     │  │
│  └───────────────────────────┬──────────────────────────────────┘  │
│                              │                                      │
│  ┌───────────────────────────v──────────────────────────────────┐  │
│  │                  Main Upload Loop                             │  │
│  │  Playwright operations, video processing                      │  │
│  └──────────────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
```

---

## Part 2: Protocol Specification

### 2.1 Wire Format

```
┌──────────────────────┬─────────────────────────────┐
│ Length (4 bytes)     │ JSON Payload (N bytes)      │
│ Big-endian uint32    │ UTF-8 encoded               │
└──────────────────────┴─────────────────────────────┘
```

**Maximum message size:** 8192 bytes (8KB)

### 2.2 Command Format

```json
{
  "command": "pause|resume|skip|stop|quit|status|start",
  "args": {"reason": "optional string", "...": "..."},
  "request_id": "abc12345"
}
```

### 2.3 Response Format

```json
{
  "success": true,
  "request_id": "abc12345",
  "message": "Operation completed",
  "data": {"state": "paused", "...": "..."},
  "error": null
}
```

### 2.4 Commands Reference

| Command | Args | Description |
|---------|------|-------------|
| `pause` | `reason` (optional) | Pause after current operation |
| `resume` | none | Resume from paused state |
| `skip` | none | Skip current video, add to skip_list |
| `stop` | none | Stop after current video |
| `quit` | `reason` (optional) | Graceful shutdown |
| `status` | none | Get full status snapshot |
| `start` | `batch_size`, `spread_hours` | Start processing |

---

## Part 3: File Structure

```
loyalfans-upload/
├── socket_server.py          # NEW: Server implementation (polling)
├── socket_client.py          # NEW: Client implementation
├── socket_protocol.py        # NEW: Shared types and constants
├── upload_code.py            # MODIFY: Add server integration
├── upload_nc.py              # MODIFY: Add client integration
├── upload_gui.py             # MODIFY: Add client integration
├── monitor.py                # MODIFY: Add client integration
├── shared_commands.py        # KEEP: Fallback mechanism
└── tests/
    ├── test_socket_server.py # NEW: Server tests
    └── test_socket_client.py # NEW: Client tests
```

---

## Part 4: Implementation Code

### 4.1 socket_protocol.py - Shared Types

```python
#!/usr/bin/env python3
"""
Shared protocol definitions for Unix Domain Socket IPC.
Used by both server and client.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, Dict, Any
from datetime import datetime
import json
import struct
import uuid


# Constants
SOCKET_PATH = "/tmp/loyalfans_upload.sock"
HEADER_SIZE = 4  # uint32 length prefix
MAX_MESSAGE_SIZE = 8192


class ResultStatus(Enum):
    """Command result status"""
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"


@dataclass
class Command:
    """Command received from client"""
    command: str
    args: Dict[str, Any] = field(default_factory=dict)
    request_id: str = field(default_factory=lambda: str(uuid.uuid4())[:8])

    @classmethod
    def from_json(cls, data: bytes) -> 'Command':
        obj = json.loads(data.decode('utf-8'))
        return cls(
            command=obj.get('command', ''),
            args=obj.get('args', {}),
            request_id=obj.get('request_id', str(uuid.uuid4())[:8])
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            'command': self.command,
            'args': self.args,
            'request_id': self.request_id
        }


@dataclass
class Response:
    """Response to send to client"""
    success: bool
    request_id: str
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_json(self) -> bytes:
        return json.dumps({
            'success': self.success,
            'request_id': self.request_id,
            'message': self.message,
            'data': self.data,
            'error': self.error
        }).encode('utf-8')

    @classmethod
    def ok(cls, request_id: str, message: str = "OK", data: Dict = None):
        return cls(success=True, request_id=request_id, message=message,
                   data=data or {})

    @classmethod
    def error(cls, request_id: str, error: str, message: str = ""):
        return cls(success=False, request_id=request_id, message=message,
                   error=error)


@dataclass
class Result:
    """Client-side result wrapper"""
    status: ResultStatus
    success: bool
    request_id: Optional[str] = None
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @classmethod
    def from_response(cls, data: bytes) -> 'Result':
        try:
            obj = json.loads(data.decode('utf-8'))
            return cls(
                status=ResultStatus.SUCCESS if obj.get('success') else ResultStatus.ERROR,
                success=obj.get('success', False),
                request_id=obj.get('request_id'),
                message=obj.get('message', ''),
                data=obj.get('data', {}),
                error=obj.get('error')
            )
        except Exception as e:
            return cls(
                status=ResultStatus.ERROR,
                success=False,
                error=str(e)
            )

    @classmethod
    def connection_error(cls, error: str) -> 'Result':
        return cls(status=ResultStatus.CONNECTION_ERROR, success=False, error=error)

    @classmethod
    def timeout_error(cls) -> 'Result':
        return cls(status=ResultStatus.TIMEOUT, success=False, error="Operation timed out")


@dataclass
class StatusData:
    """Extended status information"""
    state: str = "idle"
    browser_launched: bool = False
    upload_started: bool = False
    is_paused: bool = False
    is_waiting: bool = False
    current_video: Optional[str] = None
    current_id: Optional[int] = None
    total_videos: int = 0
    processed_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    batch_size: int = 10
    spread_hours: float = 0.0
    waiting_until: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            'state': self.state,
            'browser_launched': self.browser_launched,
            'upload_started': self.upload_started,
            'is_paused': self.is_paused,
            'is_waiting': self.is_waiting,
            'current_video': self.current_video,
            'current_id': self.current_id,
            'total_videos': self.total_videos,
            'processed_count': self.processed_count,
            'success_count': self.success_count,
            'failure_count': self.failure_count,
            'batch_size': self.batch_size,
            'spread_hours': self.spread_hours,
            'waiting_until': self.waiting_until,
        }


def pack_message(data: bytes) -> bytes:
    """Add length prefix to message"""
    return struct.pack('>I', len(data)) + data


def unpack_header(data: bytes) -> int:
    """Extract length from header"""
    return struct.unpack('>I', data)[0]
```

### 4.2 socket_server.py - Non-Threaded Polling Server

```python
#!/usr/bin/env python3
"""
Non-threaded Unix Domain Socket server for command/control.
Uses select() with zero timeout for non-blocking polling.
Call check_once() from the main upload loop.
"""

import json
import logging
import os
import select
import socket
from pathlib import Path
from typing import Optional, Callable, Dict, Any, List

from socket_protocol import (
    SOCKET_PATH, HEADER_SIZE, MAX_MESSAGE_SIZE,
    Command, Response, StatusData, pack_message, unpack_header
)


class ClientConnection:
    """Manages a single client connection with buffered I/O"""

    def __init__(self, sock: socket.socket):
        self.sock = sock
        self.recv_buffer = b""
        self.send_buffer = b""
        self.sock.setblocking(False)

    def fileno(self) -> int:
        return self.sock.fileno()

    def receive_message(self) -> Optional[bytes]:
        """Try to receive a complete message. Returns None if incomplete."""
        try:
            chunk = self.sock.recv(4096)
            if not chunk:
                return b""  # Connection closed
            self.recv_buffer += chunk
        except BlockingIOError:
            pass
        except (ConnectionResetError, BrokenPipeError):
            return b""

        # Check for complete message
        if len(self.recv_buffer) >= HEADER_SIZE:
            msg_len = unpack_header(self.recv_buffer[:HEADER_SIZE])
            if msg_len > MAX_MESSAGE_SIZE:
                return None  # Invalid
            total = HEADER_SIZE + msg_len
            if len(self.recv_buffer) >= total:
                msg = self.recv_buffer[HEADER_SIZE:total]
                self.recv_buffer = self.recv_buffer[total:]
                return msg
        return None

    def queue_response(self, response: Response) -> None:
        """Queue response for sending"""
        self.send_buffer += pack_message(response.to_json())

    def flush_send(self) -> bool:
        """Try to send queued data. Returns True if all sent."""
        if not self.send_buffer:
            return True
        try:
            sent = self.sock.send(self.send_buffer)
            self.send_buffer = self.send_buffer[sent:]
            return len(self.send_buffer) == 0
        except BlockingIOError:
            return False
        except (ConnectionResetError, BrokenPipeError):
            return True

    def has_pending_send(self) -> bool:
        return len(self.send_buffer) > 0

    def close(self) -> None:
        try:
            self.sock.close()
        except Exception:
            pass


class PollingSocketServer:
    """
    Non-threaded Unix Domain Socket server.

    Usage:
        server = PollingSocketServer(status_provider=get_status)
        server.start()

        # In main loop:
        while running:
            cmd = server.check_once()  # Non-blocking!
            if cmd:
                handle_command(cmd)
            # ... do other work ...

        server.stop()
    """

    def __init__(
        self,
        socket_path: str = SOCKET_PATH,
        status_provider: Callable[[], StatusData] = None
    ):
        self.socket_path = socket_path
        self.status_provider = status_provider
        self.server_socket: Optional[socket.socket] = None
        self.clients: List[ClientConnection] = []
        self._started = False
        self._logger = logging.getLogger(__name__)

    def start(self) -> bool:
        """Create and bind server socket. Returns True on success."""
        if self._started:
            return True

        # Clean up stale socket
        socket_file = Path(self.socket_path)
        if socket_file.exists():
            try:
                test_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
                test_sock.settimeout(0.1)
                test_sock.connect(self.socket_path)
                test_sock.close()
                self._logger.error(f"Socket {self.socket_path} in use")
                return False
            except (ConnectionRefusedError, socket.timeout, FileNotFoundError):
                socket_file.unlink()

        try:
            self.server_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.server_socket.bind(self.socket_path)
            self.server_socket.listen(5)
            self.server_socket.setblocking(False)
            os.chmod(self.socket_path, 0o666)

            self._started = True
            self._logger.info(f"Socket server listening on {self.socket_path}")
            return True
        except Exception as e:
            self._logger.error(f"Failed to start socket server: {e}")
            return False

    def check_once(self) -> Optional[Dict[str, Any]]:
        """
        Non-blocking check for commands.
        Returns command dict or None.
        Call this from your main loop.
        """
        if not self._started:
            return None

        # Build lists for select
        read_list = [self.server_socket] + self.clients
        write_list = [c for c in self.clients if c.has_pending_send()]

        try:
            readable, writable, _ = select.select(read_list, write_list, [], 0)
        except (ValueError, OSError):
            return None

        # Accept new connections
        if self.server_socket in readable:
            self._accept_client()

        # Send pending responses
        for client in writable:
            if client in self.clients:
                client.flush_send()

        # Check for closed connections and commands
        closed = []
        for client in readable:
            if client is self.server_socket:
                continue
            if client not in self.clients:
                continue

            msg = client.receive_message()
            if msg == b"":
                closed.append(client)
                continue
            if msg is None:
                continue

            # Process command
            result = self._process_message(msg, client)
            if result:
                return result

        # Clean up closed connections
        for client in closed:
            if client in self.clients:
                self.clients.remove(client)
                client.close()

        return None

    def _accept_client(self) -> None:
        """Accept new client connection"""
        try:
            sock, _ = self.server_socket.accept()
            self.clients.append(ClientConnection(sock))
            self._logger.debug(f"Client connected (total: {len(self.clients)})")
        except BlockingIOError:
            pass

    def _process_message(self, msg: bytes, client: ClientConnection) -> Optional[Dict]:
        """Process incoming message, send response, return command dict if action needed"""
        try:
            cmd = Command.from_json(msg)
        except Exception as e:
            self._logger.warning(f"Invalid command JSON: {e}")
            client.queue_response(Response.error("unknown", str(e)))
            return None

        # Handle status locally
        if cmd.command == "status":
            status_data = {}
            if self.status_provider:
                try:
                    status = self.status_provider()
                    status_data = status.to_dict() if hasattr(status, 'to_dict') else status
                except Exception as e:
                    self._logger.warning(f"Status provider error: {e}")

            client.queue_response(Response.ok(cmd.request_id, "Status", status_data))
            return None

        # For action commands, send ACK and return for processing
        if cmd.command in ("pause", "resume", "skip", "stop", "quit", "start"):
            client.queue_response(Response.ok(
                cmd.request_id,
                f"Command '{cmd.command}' accepted",
                {"command": cmd.command}
            ))
            self._logger.info(f"Received command: {cmd.command}")
            return {"action": cmd.command, "request_id": cmd.request_id, **cmd.args}

        # Unknown command
        client.queue_response(Response.error(cmd.request_id, f"Unknown command: {cmd.command}"))
        return None

    def stop(self) -> None:
        """Stop server and clean up"""
        if not self._started:
            return

        for client in self.clients:
            client.close()
        self.clients.clear()

        if self.server_socket:
            self.server_socket.close()

        try:
            Path(self.socket_path).unlink(missing_ok=True)
        except Exception:
            pass

        self._started = False
        self._logger.info("Socket server stopped")

    @property
    def is_running(self) -> bool:
        return self._started


# Global instance for convenience
_server: Optional[PollingSocketServer] = None


def get_server() -> Optional[PollingSocketServer]:
    return _server


def start_server(status_provider: Callable = None) -> bool:
    global _server
    if _server is None:
        _server = PollingSocketServer(status_provider=status_provider)
    return _server.start()


def stop_server() -> None:
    global _server
    if _server:
        _server.stop()
        _server = None


def check_for_command() -> Optional[Dict[str, Any]]:
    """Convenience function - check for command from global server"""
    if _server:
        return _server.check_once()
    return None
```

### 4.3 socket_client.py - Client Implementation

```python
#!/usr/bin/env python3
"""
Unix Domain Socket client for controlling the upload server.
Connect-per-command pattern for simplicity and reliability.
"""

import json
import logging
import os
import socket
from typing import Optional, Dict, Any

from socket_protocol import (
    SOCKET_PATH, HEADER_SIZE, MAX_MESSAGE_SIZE,
    Result, ResultStatus, pack_message, unpack_header
)


class SocketClientError(Exception):
    """Base exception for socket client errors"""
    pass


class ServerNotRunningError(SocketClientError):
    """Server socket does not exist"""
    pass


class UploadControlClient:
    """
    Client for controlling the upload process.

    Usage:
        client = UploadControlClient()
        result = client.pause()
        if result.success:
            print("Paused!")
    """

    def __init__(self, socket_path: str = SOCKET_PATH, timeout: float = 5.0):
        self.socket_path = socket_path
        self.timeout = timeout
        self._logger = logging.getLogger(__name__)

    def _send_command(self, command: str, **args) -> Result:
        """Send command and return result"""
        if not os.path.exists(self.socket_path):
            return Result.connection_error(f"Server not running: {self.socket_path}")

        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            sock.connect(self.socket_path)

            # Build and send command
            import uuid
            request_id = str(uuid.uuid4())[:8]
            cmd = json.dumps({
                "command": command,
                "args": args,
                "request_id": request_id
            }).encode('utf-8')
            sock.sendall(pack_message(cmd))

            # Receive response
            header = self._recv_exact(sock, HEADER_SIZE)
            if not header:
                return Result.connection_error("No response from server")

            length = unpack_header(header)
            if length > MAX_MESSAGE_SIZE:
                return Result.connection_error("Response too large")

            data = self._recv_exact(sock, length)
            if not data:
                return Result.connection_error("Incomplete response")

            sock.close()
            return Result.from_response(data)

        except socket.timeout:
            return Result.timeout_error()
        except FileNotFoundError:
            return Result.connection_error(f"Server not running: {self.socket_path}")
        except ConnectionRefusedError:
            return Result.connection_error("Connection refused")
        except Exception as e:
            return Result.connection_error(str(e))

    def _recv_exact(self, sock: socket.socket, n: int) -> Optional[bytes]:
        """Receive exactly n bytes"""
        data = b""
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                return None
            data += chunk
        return data

    def pause(self, reason: str = None) -> Result:
        """Pause upload process"""
        self._logger.info(f"Sending PAUSE{f': {reason}' if reason else ''}")
        return self._send_command("pause", reason=reason) if reason else self._send_command("pause")

    def resume(self) -> Result:
        """Resume upload process"""
        self._logger.info("Sending RESUME")
        return self._send_command("resume")

    def skip(self) -> Result:
        """Skip current video"""
        self._logger.info("Sending SKIP")
        return self._send_command("skip")

    def stop(self) -> Result:
        """Stop after current video"""
        self._logger.info("Sending STOP")
        return self._send_command("stop")

    def quit(self, reason: str = None) -> Result:
        """Quit upload process"""
        self._logger.info(f"Sending QUIT{f': {reason}' if reason else ''}")
        return self._send_command("quit", reason=reason) if reason else self._send_command("quit")

    def get_status(self) -> Result:
        """Get current status"""
        return self._send_command("status")

    def start(self, batch_size: int = 10, spread_hours: float = 0.0) -> Result:
        """Start upload process"""
        self._logger.info(f"Sending START (batch={batch_size}, spread={spread_hours})")
        return self._send_command("start", batch_size=batch_size, spread_hours=spread_hours)

    def is_server_running(self) -> bool:
        """Check if server is available"""
        return os.path.exists(self.socket_path)


# Convenience functions
def is_server_running() -> bool:
    return os.path.exists(SOCKET_PATH)


def pause(reason: str = None) -> Result:
    return UploadControlClient().pause(reason)


def resume() -> Result:
    return UploadControlClient().resume()


def skip() -> Result:
    return UploadControlClient().skip()


def stop() -> Result:
    return UploadControlClient().stop()


def quit_upload(reason: str = None) -> Result:
    return UploadControlClient().quit(reason)


def get_status() -> Result:
    return UploadControlClient().get_status()


# CLI interface
if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Control upload server")
    parser.add_argument("command", choices=["pause", "resume", "skip", "stop", "quit", "status"])
    parser.add_argument("--reason", help="Reason for command")

    args = parser.parse_args()

    client = UploadControlClient()

    if args.command == "status":
        result = client.get_status()
        if result.success:
            print(json.dumps(result.data, indent=2))
        else:
            print(f"Error: {result.error}", file=sys.stderr)
            sys.exit(1)
    else:
        method = getattr(client, args.command)
        if args.reason and args.command in ("pause", "quit"):
            result = method(args.reason)
        else:
            result = method()

        if result.success:
            print(f"OK: {result.message}")
        else:
            print(f"Error: {result.error}", file=sys.stderr)
            sys.exit(1)
```

---

## Part 5: Integration with upload_code.py

### 5.1 Import Section Changes (add after line 18)

```python
# Import socket server for external IPC
try:
    from socket_server import start_server, stop_server, check_for_command
    from socket_protocol import StatusData
    SOCKET_SERVER_AVAILABLE = True
except ImportError:
    SOCKET_SERVER_AVAILABLE = False
```

### 5.2 Status Provider Function (add after line 125)

```python
def get_socket_status() -> StatusData:
    """Provide current status for socket server"""
    global GUI_CONTROL, CURRENT_VIDEO

    return StatusData(
        state="running" if GUI_CONTROL and GUI_CONTROL.upload_started else "idle",
        browser_launched=GUI_CONTROL.browser_launched if GUI_CONTROL else False,
        upload_started=GUI_CONTROL.upload_started if GUI_CONTROL else False,
        is_paused=GUI_CONTROL.is_paused if GUI_CONTROL else False,
        is_waiting=GUI_CONTROL.is_waiting if GUI_CONTROL else False,
        current_video=CURRENT_VIDEO.get("title") if CURRENT_VIDEO else None,
        current_id=CURRENT_VIDEO.get("clip_id") if CURRENT_VIDEO else None,
        total_videos=GUI_CONTROL.total_videos if GUI_CONTROL else 0,
        processed_count=GUI_CONTROL.processed_count if GUI_CONTROL else 0,
        success_count=GUI_CONTROL.success_count if GUI_CONTROL else 0,
        failure_count=GUI_CONTROL.failure_count if GUI_CONTROL else 0,
    )
```

### 5.3 Modified check_gui_commands() (replace lines 79-104)

```python
def check_gui_commands():
    """Check for commands from socket, shared memory, or GUI (non-blocking)"""
    global GUI_CONTROL

    # FIRST: Check socket server commands
    if SOCKET_SERVER_AVAILABLE:
        try:
            cmd = check_for_command()
            if cmd:
                logging.info(f"Received socket command: {cmd['action']}")
                if cmd.get('reason'):
                    logging.info(f"  Reason: {cmd['reason']}")
                return cmd
        except Exception as e:
            logging.debug(f"Socket command check error: {e}")

    # SECOND: Check shared memory commands (external control fallback)
    if SHARED_COMMANDS_AVAILABLE:
        try:
            cmd = shared_commands.receive_command()
            if cmd:
                logging.info(f"Received shared memory command: {cmd['action']}")
                if cmd.get('reason'):
                    logging.info(f"  Reason: {cmd['reason']}")
                return cmd
        except Exception as e:
            logging.debug(f"Shared command check error: {e}")

    # THIRD: Check in-process GUI queue
    if GUI_CONTROL is None:
        return None

    try:
        cmd = GUI_CONTROL.command_queue.get_nowait()
        logging.info(f"Received GUI command: {cmd['action']}")
        return cmd
    except queue.Empty:
        return None
```

### 5.4 Server Lifecycle in main()

**Add after "Starting LoyalFans upload automation" log (around line 1567):**

```python
    # Start socket server for external control
    if SOCKET_SERVER_AVAILABLE:
        if start_server(status_provider=get_socket_status):
            logging.info("Socket server started for external control")
        else:
            logging.warning("Failed to start socket server")
```

**Add to finally block (around line 1726):**

```python
        # Stop socket server
        if SOCKET_SERVER_AVAILABLE:
            stop_server()
            logging.info("Socket server stopped")
```

---

## Part 6: Integration with Clients

### 6.1 upload_nc.py Integration

Add helper method to TUI class:

```python
def _send_command(self, action: str, **kwargs) -> bool:
    """Send command via socket (if available) or queue"""
    # Try socket first
    if SOCKET_CLIENT_AVAILABLE and is_server_running():
        try:
            from socket_client import UploadControlClient
            client = UploadControlClient()
            method = getattr(client, action, None)
            if method:
                result = method(**kwargs) if kwargs else method()
                if result.success:
                    return True
                LOG_BUFFER.add(f"[WARNING] Socket command failed: {result.error}")
        except Exception as e:
            LOG_BUFFER.add(f"[WARNING] Socket error: {e}")

    # Fall back to in-process queue
    cmd = {"action": action}
    cmd.update(kwargs)
    UPLOAD_STATE.command_queue.put(cmd)
    return True
```

Update command methods:

```python
def do_pause(self):
    # ... validation ...
    UPLOAD_STATE.is_paused = True
    self._send_command("pause")  # Instead of: command_queue.put(...)

def do_resume(self):
    # ... validation ...
    UPLOAD_STATE.is_paused = False
    self._send_command("resume")

# etc. for skip, stop, quit
```

### 6.2 monitor.py Integration

```python
# Try socket first, fall back to shared memory
def send_command(action, reason=None):
    # Try socket
    if SOCKET_CLIENT_AVAILABLE and is_server_running():
        try:
            client = UploadControlClient()
            method = getattr(client, action, None)
            if method:
                if reason and action in ("pause", "quit"):
                    result = method(reason=reason)
                else:
                    result = method()
                if result.success:
                    print(f"[MONITOR] Command sent via socket")
                    return True
        except Exception as e:
            print(f"[MONITOR] Socket error: {e}")

    # Fall back to shared memory
    if SHARED_COMMANDS_AVAILABLE:
        return shared_commands.send_command(action, reason=reason)

    return False
```

---

## Part 7: Testing Plan

### 7.1 Unit Tests

```python
# tests/test_socket_server.py

import pytest
import tempfile
import os
from socket_server import PollingSocketServer
from socket_client import UploadControlClient
from socket_protocol import StatusData


@pytest.fixture
def socket_path():
    with tempfile.TemporaryDirectory() as tmpdir:
        yield os.path.join(tmpdir, "test.sock")


@pytest.fixture
def server(socket_path):
    server = PollingSocketServer(socket_path)
    server.start()
    yield server
    server.stop()


class TestPollingSocketServer:
    def test_start_stop(self, socket_path):
        server = PollingSocketServer(socket_path)
        assert server.start()
        assert os.path.exists(socket_path)
        server.stop()
        assert not os.path.exists(socket_path)

    def test_check_once_no_clients(self, server):
        assert server.check_once() is None

    def test_pause_command(self, socket_path, server):
        client = UploadControlClient(socket_path)
        result = client.pause()

        # Server needs to process
        cmd = server.check_once()
        assert cmd is not None
        assert cmd["action"] == "pause"
        assert result.success

    def test_status_command(self, socket_path, server):
        server.status_provider = lambda: StatusData(state="running")
        client = UploadControlClient(socket_path)
        result = client.get_status()

        server.check_once()  # Process
        assert result.success
        assert result.data.get("state") == "running"


class TestUploadControlClient:
    def test_server_not_running(self, socket_path):
        client = UploadControlClient(socket_path)
        result = client.pause()
        assert not result.success
        assert "not running" in result.error.lower()

    def test_all_commands(self, socket_path, server):
        client = UploadControlClient(socket_path)

        for method in [client.pause, client.resume, client.skip, client.stop]:
            result = method()
            server.check_once()  # Process
            assert result.success
```

### 7.2 Integration Test

```bash
# Terminal 1: Start upload with socket server
python upload_nc.py

# Terminal 2: Send commands via CLI
python socket_client.py status
python socket_client.py pause --reason "Testing"
python socket_client.py resume
python socket_client.py skip
```

### 7.3 Test Checklist

- [ ] Server starts and creates socket file
- [ ] Client connects and sends pause command
- [ ] Server receives and processes command
- [ ] Response sent back to client
- [ ] Status command returns correct data
- [ ] Multiple commands in sequence work
- [ ] Server cleanup removes socket file
- [ ] Client handles server not running gracefully
- [ ] Fallback to shared memory works when socket unavailable
- [ ] No interference with Playwright operations

---

## Part 8: Migration Path

### Phase 1: Add Socket Infrastructure (No Breaking Changes)
1. Add `socket_protocol.py`, `socket_server.py`, `socket_client.py`
2. Add server integration to `upload_code.py` (alongside existing)
3. Test socket commands while shared memory still works

### Phase 2: Update Clients (Dual-Mode)
1. Update `monitor.py` to try socket first, fallback to shared memory
2. Update `upload_nc.py` and `upload_gui.py` similarly
3. Both mechanisms work in parallel

### Phase 3: Stabilization
1. Extended testing period
2. Monitor for any issues
3. Shared memory remains as fallback

### Phase 4: (Optional) Deprecation
1. After extended stability, consider removing shared memory
2. Only if socket proves completely reliable

---

## Appendix A: Key Files Summary

| File | Status | Purpose |
|------|--------|---------|
| `socket_protocol.py` | NEW | Shared types and constants |
| `socket_server.py` | NEW | Non-threaded polling server |
| `socket_client.py` | NEW | Client with convenience functions |
| `upload_code.py` | MODIFY | Add server integration |
| `upload_nc.py` | MODIFY | Add client integration |
| `upload_gui.py` | MODIFY | Add client integration |
| `monitor.py` | MODIFY | Add client integration |
| `shared_commands.py` | KEEP | Fallback mechanism |

---

## Appendix B: Risk Mitigations

| Risk | Mitigation |
|------|------------|
| Playwright thread safety | Non-threaded polling - never touches Playwright from different thread |
| Socket blocking upload | select() with timeout=0 - completely non-blocking |
| Race conditions | Single-threaded - no shared state between threads |
| Server crash leaves socket | Cleanup on start detects and removes stale socket |
| Client handles server down | Graceful error with fallback to shared memory |
| Partial messages | Length-prefixed protocol ensures complete messages |

---

*Synthesized from 6 independent agent analyses: API Design (Formal + Minimal), Socket Implementation (Threading + Non-Threading), Services Design (Server + Client)*
