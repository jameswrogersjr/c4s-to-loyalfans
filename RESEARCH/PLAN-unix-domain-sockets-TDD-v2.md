# Unix Domain Sockets Implementation Plan (TDD) - Version 2

**Created:** 2026-01-06
**Revised:** 2026-01-06 (Post Adversarial Review)
**Branch:** unix-domain-sockets
**Methodology:** Test-Driven Development (Strict)

---

## Revision Summary

This revision addresses findings from 3 adversarial review agents:
- **TDD Compliance Agent**: 10 violations fixed
- **Logic Errors Agent**: 18 issues fixed
- **Completeness Agent**: 40+ missing tests added

Key changes:
1. All tests now focus on BEHAVIOR, not implementation details
2. All fixtures properly defined with explicit scope
3. Race conditions addressed with proper threading patterns
4. Missing edge cases and boundary tests added
5. Resource management tests added

---

## Phase 0: Test Infrastructure Setup

### 0.1 Create Test Directory Structure
```
tests/
  __init__.py
  test_socket_protocol.py    # Phase 1 tests
  test_socket_server.py      # Phase 2 tests
  test_socket_client.py      # Phase 3 tests
  test_integration.py        # Phase 4 tests
  conftest.py                # Shared fixtures
```

### 0.2 Test Runner Configuration

**pytest.ini:**
```ini
[pytest]
testpaths = tests
python_files = test_*.py
python_functions = test_*
addopts = -v --tb=short
filterwarnings =
    ignore::DeprecationWarning
markers =
    slow: marks tests as slow (deselect with '-m "not slow"')
    integration: marks integration tests
```

**requirements-dev.txt additions:**
```
pytest>=7.0.0
pytest-timeout>=2.0.0
```

### 0.3 Test Fixtures (conftest.py) - COMPLETE

```python
"""
Shared test fixtures for Unix Domain Socket tests.
All fixtures have explicit scope for predictable behavior.
"""
import errno
import os
import secrets
import socket
import struct
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest


# === Socket Path Fixtures ===

@pytest.fixture(scope="function")
def temp_socket_path(tmp_path):
    """
    Provide unique socket path per test.
    Guarantees path length <= 104 chars (Unix limit).
    """
    short_name = secrets.token_hex(4)  # 8 chars
    path = tmp_path / f"s_{short_name}.sock"
    # Verify length
    path_str = str(path)
    assert len(path_str) <= 104, f"Socket path too long: {len(path_str)}"
    yield path_str
    # Cleanup
    if Path(path_str).exists():
        Path(path_str).unlink()


# === Mock Fixtures ===

@pytest.fixture(scope="function")
def mock_socket():
    """
    Provide mock socket.socket for unit testing ClientConnection.
    Configured for basic non-blocking behavior.
    """
    mock = MagicMock(spec=socket.socket)
    mock.fileno.return_value = 10
    mock.recv.return_value = b""
    mock.send.return_value = 0
    return mock


@pytest.fixture(scope="function")
def mock_status_provider():
    """Provide test status data."""
    from socket_protocol import StatusData

    def provider():
        return StatusData(
            state="test",
            browser_launched=True,
            current_video="test_video.mp4",
            processed_count=5,
            success_count=4,
            failure_count=1
        )
    return provider


# === Server/Client Fixtures ===

@pytest.fixture(scope="function")
def server(temp_socket_path, mock_status_provider):
    """
    Start server, yield it, stop on cleanup.
    Server is NOT automatically polled - tests must poll manually.
    """
    from socket_server import PollingSocketServer

    server = PollingSocketServer(
        socket_path=temp_socket_path,
        status_provider=mock_status_provider
    )
    started = server.start()
    assert started, f"Server failed to start at {temp_socket_path}"

    yield server

    server.stop()


@pytest.fixture(scope="function")
def client(temp_socket_path):
    """Provide client configured for test socket path."""
    from socket_client import UploadControlClient
    return UploadControlClient(socket_path=temp_socket_path)


@pytest.fixture(scope="function")
def server_and_client(server, client):
    """
    Provide (server, client) tuple.
    Server is NOT automatically polled - for tests that need responses,
    use server_with_polling fixture.
    """
    return server, client


@pytest.fixture(scope="function")
def server_with_polling(server, client):
    """
    Server with automatic background polling.
    Yields (server, client, commands_list) where commands_list
    collects all received commands.
    """
    commands = []
    stop_event = threading.Event()

    def poll():
        while not stop_event.is_set():
            try:
                cmd = server.check_once()
                if cmd:
                    commands.append(cmd)
            except Exception:
                pass
            time.sleep(0.01)

    thread = threading.Thread(target=poll, daemon=True)
    thread.start()

    yield server, client, commands

    stop_event.set()
    thread.join(timeout=2.0)
    if thread.is_alive():
        pytest.fail("Polling thread did not stop within timeout")


# === Helper Functions for Tests ===

def send_raw_command(socket_path, command_json):
    """Send raw JSON command bytes to socket. Returns socket for reading response."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(socket_path)
    data = command_json if isinstance(command_json, bytes) else command_json.encode()
    sock.sendall(struct.pack('>I', len(data)) + data)
    return sock


def recv_response(sock, timeout=1.0):
    """Receive and parse response from socket."""
    import json
    sock.setblocking(True)
    sock.settimeout(timeout)
    header = sock.recv(4)
    if not header:
        return None
    length = struct.unpack('>I', header)[0]
    data = sock.recv(length)
    return json.loads(data)
```

---

## Phase 1: Protocol Layer (socket_protocol.py)

### 1.1 Constants and Types

#### Test: test_protocol_constants
```python
"""
Tests for protocol constants.
RED: NameError (constants not defined)
GREEN: Define constants matching expectations
"""
import os
import struct

def test_socket_path_contains_uid():
    """Socket path must be user-specific to prevent cross-user attacks."""
    from socket_protocol import SOCKET_PATH
    assert str(os.getuid()) in SOCKET_PATH

def test_socket_path_length_valid():
    """Unix socket paths must be <= 104 chars."""
    from socket_protocol import SOCKET_PATH
    assert len(SOCKET_PATH) <= 104

def test_header_size_is_4():
    """Length prefix is 4-byte big-endian uint32."""
    from socket_protocol import HEADER_SIZE
    assert HEADER_SIZE == 4

def test_max_message_size_reasonable():
    """8KB is enough for commands, prevents memory attacks."""
    from socket_protocol import MAX_MESSAGE_SIZE
    assert MAX_MESSAGE_SIZE == 8192

def test_valid_commands_is_frozenset():
    """Commands must be immutable to prevent runtime modification."""
    from socket_protocol import VALID_COMMANDS
    assert isinstance(VALID_COMMANDS, frozenset)

def test_valid_commands_contains_required():
    """All required commands must be present."""
    from socket_protocol import VALID_COMMANDS
    required = {"pause", "resume", "skip", "stop", "quit", "status", "start"}
    assert required <= VALID_COMMANDS
```

---

### 1.2 Wire Format Functions

#### Test: test_pack_message
```python
"""
Tests for pack_message function.
RED: NameError (function not defined)
GREEN: Implement length-prefix packing
"""
import struct
from socket_protocol import HEADER_SIZE, MAX_MESSAGE_SIZE

def test_pack_message_adds_length_prefix():
    """Packed message starts with 4-byte big-endian length."""
    from socket_protocol import pack_message
    data = b"hello"
    packed = pack_message(data)
    assert packed[:4] == struct.pack('>I', 5)
    assert packed[4:] == b"hello"
    assert len(packed) == HEADER_SIZE + 5

def test_pack_message_empty():
    """Empty message has length 0, total size is header only."""
    from socket_protocol import pack_message
    packed = pack_message(b"")
    assert packed == struct.pack('>I', 0)
    assert len(packed) == HEADER_SIZE

def test_pack_message_at_max_boundary():
    """Message exactly at MAX_MESSAGE_SIZE should succeed."""
    from socket_protocol import pack_message
    data = b"x" * MAX_MESSAGE_SIZE
    packed = pack_message(data)
    assert len(packed) == HEADER_SIZE + MAX_MESSAGE_SIZE

def test_pack_message_rejects_oversized():
    """Messages > MAX_MESSAGE_SIZE must raise ValueError."""
    from socket_protocol import pack_message
    data = b"x" * (MAX_MESSAGE_SIZE + 1)
    with pytest.raises(ValueError, match="too large"):
        pack_message(data)
```

#### Test: test_unpack_header
```python
"""
Tests for unpack_header function.
RED: NameError (function not defined)
GREEN: Implement header parsing with validation
"""
import struct

def test_unpack_header_valid():
    """Valid 4-byte header returns correct length."""
    from socket_protocol import unpack_header
    header = struct.pack('>I', 100)
    assert unpack_header(header) == 100

def test_unpack_header_zero_length():
    """Zero length is valid (empty message)."""
    from socket_protocol import unpack_header
    header = struct.pack('>I', 0)
    assert unpack_header(header) == 0

def test_unpack_header_max_length_valid():
    """Exactly MAX_MESSAGE_SIZE is valid."""
    from socket_protocol import unpack_header, MAX_MESSAGE_SIZE
    header = struct.pack('>I', MAX_MESSAGE_SIZE)
    assert unpack_header(header) == MAX_MESSAGE_SIZE

def test_unpack_header_wrong_size():
    """Header != 4 bytes raises ValueError."""
    from socket_protocol import unpack_header
    with pytest.raises(ValueError, match="must be 4 bytes"):
        unpack_header(b"abc")
    with pytest.raises(ValueError, match="must be 4 bytes"):
        unpack_header(b"abcde")

def test_unpack_header_oversized_length():
    """Length > MAX_MESSAGE_SIZE raises ValueError."""
    from socket_protocol import unpack_header, MAX_MESSAGE_SIZE
    header = struct.pack('>I', MAX_MESSAGE_SIZE + 1)
    with pytest.raises(ValueError, match="exceeds max"):
        unpack_header(header)
```

---

### 1.3 Command Dataclass

#### Test: test_command_validation (Behavior-Focused)
```python
"""
Tests for Command validation.
Tests BEHAVIOR (what happens when...), not IMPLEMENTATION (internal flags).
RED: NameError or ValidationError not raised
GREEN: Implement Command with validation
"""

def test_command_requires_command_field():
    """Command without 'command' field raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="required"):
        Command.from_json(b'{"args": {}}')

def test_command_rejects_unknown_command():
    """Unknown command raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="unknown command"):
        Command.from_json(b'{"command": "hack"}')

def test_command_normalizes_case():
    """Commands are normalized to lowercase."""
    from socket_protocol import Command
    cmd = Command.from_json(b'{"command": "PAUSE"}')
    assert cmd.command == "pause"

def test_command_rejects_non_ascii():
    """Non-ASCII commands rejected (Unicode attack prevention)."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="ASCII"):
        Command.from_json(b'{"command": "p\xc3\xa1use"}')

def test_command_rejects_empty_string():
    """Empty command string rejected."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="required"):
        Command.from_json(b'{"command": ""}')

def test_command_args_default_empty():
    """Missing args defaults to empty dict."""
    from socket_protocol import Command
    cmd = Command.from_json(b'{"command": "pause"}')
    assert cmd.args == {}

def test_command_args_null_becomes_empty():
    """Explicit null args treated as empty dict."""
    from socket_protocol import Command
    cmd = Command.from_json(b'{"command": "pause", "args": null}')
    assert cmd.args == {}

def test_command_request_id_is_full_uuid():
    """Request ID must be full UUID (36 chars), not truncated."""
    from socket_protocol import Command
    cmd = Command(command="pause")
    assert len(cmd.request_id) == 36
    assert "-" in cmd.request_id

def test_command_accepts_2_level_nested_args():
    """Args nested exactly 2 levels are allowed."""
    from socket_protocol import Command
    two_deep = {"a": {"b": "ok"}}
    cmd = Command(command="pause", args=two_deep)
    assert cmd.args == two_deep

def test_command_rejects_3_level_nested_args():
    """Args nested exactly 3 levels raise ValidationError."""
    from socket_protocol import Command, ValidationError
    three_deep = {"a": {"b": {"c": "too deep"}}}
    with pytest.raises(ValidationError, match="nested too deep"):
        Command(command="pause", args=three_deep)

def test_command_rejects_huge_string_in_args():
    """String > 1000 chars in args raises ValidationError."""
    from socket_protocol import Command, ValidationError
    huge = {"reason": "x" * 1001}
    with pytest.raises(ValidationError, match="string too long"):
        Command(command="pause", args=huge)

# JSON parsing edge cases
def test_command_rejects_json_string():
    """JSON that's just a string raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError):
        Command.from_json(b'"just a string"')

def test_command_rejects_json_array():
    """JSON array raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError):
        Command.from_json(b'[1, 2, 3]')

def test_command_rejects_wrong_type_command():
    """Non-string command field raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError):
        Command.from_json(b'{"command": 123}')

def test_command_rejects_wrong_type_args():
    """Non-dict args field raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError):
        Command.from_json(b'{"command": "pause", "args": "not a dict"}')

def test_command_from_json_truncated():
    """Truncated JSON raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="invalid JSON"):
        Command.from_json(b'{"command": "pause"')  # Missing }

def test_command_from_json_invalid_utf8():
    """Invalid UTF-8 raises ValidationError."""
    from socket_protocol import Command, ValidationError
    with pytest.raises(ValidationError, match="UTF-8"):
        Command.from_json(b'\xff\xfe')
```

---

### 1.4 Response Dataclass

#### Test: test_response
```python
"""
Tests for Response class.
RED: NameError
GREEN: Implement Response dataclass
"""
import json

def test_response_ok_creates_success():
    """Response.ok() creates successful response."""
    from socket_protocol import Response
    resp = Response.ok("req-123", "Done", {"key": "value"})
    assert resp.success is True
    assert resp.request_id == "req-123"
    assert resp.message == "Done"
    assert resp.data == {"key": "value"}

def test_response_error_creates_failure():
    """Response.error() creates failure response."""
    from socket_protocol import Response
    resp = Response.error("req-123", "Something failed")
    assert resp.success is False
    assert resp.error == "Something failed"

def test_response_to_json_serializes():
    """to_json() produces valid JSON bytes."""
    from socket_protocol import Response
    resp = Response.ok("req-123", "OK")
    data = resp.to_json()
    parsed = json.loads(data)
    assert parsed["success"] is True
    assert parsed["request_id"] == "req-123"

def test_response_to_json_handles_datetime():
    """to_json() handles datetime via default=str."""
    from datetime import datetime
    from socket_protocol import Response
    dt = datetime(2026, 1, 6, 12, 34, 56)
    resp = Response.ok("req-123", "OK", {"time": dt})
    data = resp.to_json()
    parsed = json.loads(data)
    assert "2026-01-06" in parsed["data"]["time"]

def test_response_to_json_circular_reference():
    """to_json() fails cleanly on circular references (not infinite loop)."""
    from socket_protocol import Response
    data = {}
    data["self"] = data  # Circular
    resp = Response.ok("req-123", "OK", data)
    with pytest.raises((ValueError, TypeError)):
        resp.to_json()
```

---

### 1.5 Result Dataclass (Client-side)

#### Test: test_result
```python
"""
Tests for Result class (client-side response wrapper).
RED: NameError
GREEN: Implement Result with parsing and factories
"""

def test_result_from_response_success():
    """from_response() parses successful response."""
    from socket_protocol import Result, ResultStatus
    data = b'{"success": true, "request_id": "req-123", "message": "OK", "data": {}, "error": null}'
    result = Result.from_response(data, expected_request_id="req-123")
    assert result.success is True
    assert result.status == ResultStatus.SUCCESS

def test_result_from_response_failure():
    """from_response() parses failure response."""
    from socket_protocol import Result, ResultStatus
    data = b'{"success": false, "request_id": "req-123", "message": "", "data": {}, "error": "Failed"}'
    result = Result.from_response(data)
    assert result.success is False
    assert result.status == ResultStatus.ERROR

def test_result_from_response_request_id_mismatch():
    """Mismatched request_id returns validation error."""
    from socket_protocol import Result, ResultStatus
    data = b'{"success": true, "request_id": "wrong-id", "message": "OK", "data": {}, "error": null}'
    result = Result.from_response(data, expected_request_id="req-123")
    assert result.success is False
    assert result.status == ResultStatus.VALIDATION_ERROR
    assert "mismatch" in result.error.lower()

def test_result_from_response_invalid_json():
    """Invalid JSON returns validation error."""
    from socket_protocol import Result, ResultStatus
    result = Result.from_response(b"not json")
    assert result.success is False
    assert result.status == ResultStatus.VALIDATION_ERROR

def test_result_ignores_extra_fields():
    """Result parsing ignores unknown fields for forward compatibility."""
    from socket_protocol import Result
    data = b'{"success": true, "request_id": "req-123", "message": "OK", "data": {}, "error": null, "future_field": "ignored"}'
    result = Result.from_response(data)
    assert result.success is True

def test_result_connection_error_factory():
    """connection_error() creates proper result."""
    from socket_protocol import Result, ResultStatus
    result = Result.connection_error("Server down")
    assert result.success is False
    assert result.status == ResultStatus.CONNECTION_ERROR
    assert result.is_connection_error is True

def test_result_timeout_error_factory():
    """timeout_error() creates proper result."""
    from socket_protocol import Result, ResultStatus
    result = Result.timeout_error("response")
    assert result.success is False
    assert result.status == ResultStatus.TIMEOUT
    assert result.is_timeout is True
```

---

### 1.6 StatusData Dataclass

#### Test: test_status_data
```python
"""
Tests for StatusData class.
RED: NameError
GREEN: Implement StatusData dataclass
"""

def test_status_data_defaults():
    """StatusData has sensible defaults."""
    from socket_protocol import StatusData
    status = StatusData()
    assert status.state == "idle"
    assert status.browser_launched is False
    assert status.is_paused is False
    assert status.current_video is None

def test_status_data_to_dict():
    """to_dict() returns complete dictionary."""
    from socket_protocol import StatusData
    status = StatusData(state="running", current_video="test.mp4")
    d = status.to_dict()
    assert d["state"] == "running"
    assert d["current_video"] == "test.mp4"
    assert "browser_launched" in d  # All fields present
    assert "is_paused" in d
```

---

## Phase 2: Server Layer (socket_server.py)

### 2.1 ClientConnection Class

All tests focus on OBSERVABLE BEHAVIOR, not internal state.

#### Test: test_client_connection_receive (Behavior-Focused)
```python
"""
Tests for ClientConnection message receiving.
Tests BEHAVIOR: what the connection returns, not internal flags.
"""
import errno
import struct

def test_receive_message_complete(mock_socket):
    """receive_message() returns complete message when fully received."""
    from socket_server import ClientConnection

    msg = b"hello"
    mock_socket.recv.return_value = struct.pack('>I', 5) + msg
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == msg

def test_receive_message_partial_returns_none(mock_socket):
    """receive_message() returns None if message incomplete (need more data)."""
    from socket_server import ClientConnection

    # First recv returns header, second raises EAGAIN
    mock_socket.recv.side_effect = [
        struct.pack('>I', 100),  # Header says 100 bytes
        BlockingIOError(errno.EAGAIN, "Would block")
    ]
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result is None  # Need more data

def test_receive_message_connection_closed(mock_socket):
    """receive_message() returns empty bytes if connection closed."""
    from socket_server import ClientConnection

    mock_socket.recv.return_value = b""  # EOF
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == b""

def test_receive_message_buffer_overflow_closes(mock_socket):
    """Connection closes after buffer overflow attack."""
    from socket_server import ClientConnection, MAX_RECV_BUFFER

    mock_socket.recv.return_value = b"x" * (MAX_RECV_BUFFER + 1000)
    conn = ClientConnection(mock_socket, client_id=1)
    conn.receive_message()
    # Subsequent receive should indicate connection is closed
    assert conn.receive_message() == b""

def test_receive_message_invalid_header_closes(mock_socket):
    """Connection closes after invalid header (protocol violation)."""
    from socket_server import ClientConnection

    # Header claims 1GB message
    mock_socket.recv.return_value = struct.pack('>I', 1_000_000_000)
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == b""  # Force disconnect
```

#### Test: test_client_connection_send (Behavior-Focused)
```python
"""
Tests for ClientConnection message sending.
"""

def test_queue_response_succeeds_normally(mock_socket):
    """queue_response() returns True when buffer has space."""
    from socket_server import ClientConnection
    from socket_protocol import Response

    conn = ClientConnection(mock_socket, client_id=1)
    resp = Response.ok("req-123", "OK")
    result = conn.queue_response(resp)
    assert result is True
    assert conn.has_pending_send() is True

def test_flush_send_empties_buffer(mock_socket):
    """flush_send() sends data and returns True on success."""
    from socket_server import ClientConnection

    mock_socket.send.return_value = 100
    conn = ClientConnection(mock_socket, client_id=1)
    conn.send_buffer = b"x" * 100
    result = conn.flush_send()
    assert result is True

def test_flush_send_partial(mock_socket):
    """flush_send() handles partial sends correctly."""
    from socket_server import ClientConnection

    mock_socket.send.side_effect = [50, 50]
    conn = ClientConnection(mock_socket, client_id=1)
    conn.send_buffer = b"x" * 100

    conn.flush_send()  # Sends 50
    conn.flush_send()  # Sends remaining 50
    assert conn.has_pending_send() is False

def test_flush_send_would_block(mock_socket):
    """flush_send() handles EAGAIN gracefully (not an error)."""
    from socket_server import ClientConnection
    import errno

    mock_socket.send.side_effect = BlockingIOError(errno.EAGAIN, "Would block")
    conn = ClientConnection(mock_socket, client_id=1)
    conn.send_buffer = b"data"

    result = conn.flush_send()
    assert result is True  # Not an error
    assert conn.has_pending_send() is True  # Data still pending
```

#### Test: test_client_connection_idle
```python
"""
Tests for ClientConnection idle detection.
Uses time mocking instead of manipulating internal state.
"""

def test_connection_idle_detection(mock_socket, monkeypatch):
    """Connection detected as idle after timeout period."""
    from socket_server import ClientConnection, IDLE_TIMEOUT
    import time

    frozen_time = [time.monotonic()]
    def mock_monotonic():
        return frozen_time[0]
    monkeypatch.setattr(time, 'monotonic', mock_monotonic)

    conn = ClientConnection(mock_socket, client_id=1)

    # Not idle initially
    assert conn.is_idle(timeout=30) is False

    # Advance time past timeout
    frozen_time[0] += 60
    assert conn.is_idle(timeout=30) is True
```

---

### 2.2 PollingSocketServer Class

#### Test: test_server_start
```python
"""
Tests for server start/stop lifecycle.
"""
import os
from pathlib import Path

def test_server_start_creates_socket(temp_socket_path):
    """start() creates socket file."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is True
    assert os.path.exists(temp_socket_path)
    server.stop()

def test_server_start_sets_permissions(temp_socket_path):
    """start() sets socket to owner-only (0600)."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    mode = os.stat(temp_socket_path).st_mode & 0o777
    assert mode == 0o600
    server.stop()

def test_server_start_rejects_symlink(temp_socket_path):
    """start() rejects if socket path is symlink (attack prevention)."""
    from socket_server import PollingSocketServer

    os.symlink("/tmp/fake", temp_socket_path)
    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is False
    os.unlink(temp_socket_path)

def test_server_start_removes_stale_socket(temp_socket_path):
    """start() removes stale socket file from crashed process."""
    from socket_server import PollingSocketServer

    Path(temp_socket_path).touch()
    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is True
    server.stop()

def test_server_start_fails_if_in_use(temp_socket_path):
    """start() fails if socket already in use."""
    from socket_server import PollingSocketServer

    server1 = PollingSocketServer(socket_path=temp_socket_path)
    server1.start()

    server2 = PollingSocketServer(socket_path=temp_socket_path)
    result = server2.start()
    assert result is False

    server1.stop()

def test_server_start_fails_missing_directory():
    """start() fails gracefully if directory doesn't exist."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path="/nonexistent/dir/socket.sock")
    result = server.start()
    assert result is False

def test_server_double_start(temp_socket_path):
    """Second start() on running server returns True (idempotent)."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path=temp_socket_path)
    assert server.start() is True
    assert server.start() is True  # Already running, no-op
    server.stop()
```

#### Test: test_server_stop
```python
"""
Tests for server stop behavior.
"""

def test_server_stop_removes_socket(temp_socket_path):
    """stop() removes socket file."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    server.stop()
    assert not os.path.exists(temp_socket_path)

def test_server_stop_closes_all_clients(server):
    """stop() closes all client connections."""
    import socket

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(server.socket_path)
    server.check_once()  # Accept

    server.stop()

    # Client should see connection closed
    data = sock.recv(1024)
    assert data == b""  # EOF
    sock.close()

def test_server_double_stop(temp_socket_path):
    """stop() is idempotent - safe to call multiple times."""
    from socket_server import PollingSocketServer

    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    server.stop()
    server.stop()  # Should not raise
    server.stop()  # Should not raise
```

#### Test: test_server_check_once
```python
"""
Tests for server command processing.
"""
import socket
import struct
import json

def test_check_once_returns_none_when_no_command(server):
    """check_once() returns None when no command pending."""
    result = server.check_once()
    assert result is None

def test_check_once_returns_command_dict(server):
    """check_once() returns dict when command received."""
    from conftest import send_raw_command

    sock = send_raw_command(
        server.socket_path,
        b'{"command": "pause", "args": {}, "request_id": "test-123"}'
    )

    result = server.check_once()
    assert result is not None
    assert result["action"] == "pause"
    assert result["request_id"] == "test-123"
    sock.close()

def test_check_once_handles_status_internally(server):
    """check_once() handles status command without returning to caller."""
    from conftest import send_raw_command, recv_response

    sock = send_raw_command(
        server.socket_path,
        b'{"command": "status", "args": {}, "request_id": "test-123"}'
    )

    # Server handles internally - should NOT return command
    result = server.check_once()
    assert result is None

    # Flush response
    server.check_once()

    # Client should receive status response
    response = recv_response(sock)
    assert response["success"] is True
    assert response["request_id"] == "test-123"
    sock.close()

def test_check_once_sends_response(server):
    """check_once() sends ACK response for action commands."""
    from conftest import send_raw_command, recv_response

    sock = send_raw_command(
        server.socket_path,
        b'{"command": "pause", "args": {}, "request_id": "test-123"}'
    )

    server.check_once()  # Process command
    server.check_once()  # Flush response

    response = recv_response(sock)
    assert response["request_id"] == "test-123"
    assert response["success"] is True
    sock.close()

def test_check_once_handles_pipelined_commands(server):
    """Server handles multiple commands in single recv()."""
    cmd1 = b'{"command": "pause", "args": {}, "request_id": "req-1"}'
    cmd2 = b'{"command": "resume", "args": {}, "request_id": "req-2"}'

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(server.socket_path)
    sock.sendall(
        struct.pack('>I', len(cmd1)) + cmd1 +
        struct.pack('>I', len(cmd2)) + cmd2
    )

    commands = []
    for _ in range(5):
        cmd = server.check_once()
        if cmd:
            commands.append(cmd)

    assert len(commands) == 2
    assert commands[0]["request_id"] == "req-1"
    assert commands[1]["request_id"] == "req-2"
    sock.close()
```

#### Test: test_server_limits
```python
"""
Tests for server resource limits.
Tests OBSERVABLE BEHAVIOR via stats and connection outcomes.
"""
import socket
from socket_server import MAX_CLIENTS, ACCEPT_RATE_LIMIT

def test_server_rejects_excess_clients(server):
    """Server rejects connections beyond MAX_CLIENTS."""
    sockets = []

    # Connect MAX_CLIENTS + 1
    for i in range(MAX_CLIENTS + 1):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(server.socket_path)
        sockets.append(sock)
        server.check_once()

    # Verify via stats (public interface)
    assert server.stats['connections_rejected'] >= 1

    for sock in sockets:
        sock.close()

def test_server_disconnects_idle_clients(server, monkeypatch):
    """Server disconnects clients idle > IDLE_TIMEOUT."""
    import time

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(server.socket_path)
    server.check_once()  # Accept

    # Mock time to simulate idle timeout
    original_monotonic = time.monotonic
    frozen_time = [original_monotonic()]
    def mock_monotonic():
        return frozen_time[0]
    monkeypatch.setattr(time, 'monotonic', mock_monotonic)

    # Advance time past idle timeout
    frozen_time[0] += 60
    server.check_once()  # Should prune

    # Verify via stats
    assert server.stats['connections_closed'] >= 1
    sock.close()

def test_server_handles_eintr(server, monkeypatch):
    """Server recovers from EINTR during select."""
    import errno
    import select

    original_select = select.select
    call_count = [0]

    def mock_select(*args, **kwargs):
        call_count[0] += 1
        if call_count[0] == 1:
            raise OSError(errno.EINTR, "Interrupted")
        return original_select(*args, **kwargs)

    monkeypatch.setattr(select, 'select', mock_select)

    # Should not raise
    server.check_once()
    assert call_count[0] >= 2  # Retried after EINTR
```

---

## Phase 3: Client Layer (socket_client.py)

### 3.1 UploadControlClient Class

#### Test: test_client_creation
```python
"""
Tests for client instantiation and configuration.
"""

def test_client_accepts_custom_timeouts():
    """Client accepts custom timeout values."""
    from socket_client import UploadControlClient

    client = UploadControlClient(
        socket_path="/tmp/test.sock",
        connect_timeout=5.0,
        operation_timeout=30.0
    )
    assert client.connect_timeout == 5.0
    assert client.operation_timeout == 30.0

def test_client_rejects_invalid_timeouts():
    """Client rejects non-positive timeouts."""
    from socket_client import UploadControlClient

    with pytest.raises(ValueError):
        UploadControlClient(socket_path="/tmp/test.sock", connect_timeout=0)
    with pytest.raises(ValueError):
        UploadControlClient(socket_path="/tmp/test.sock", operation_timeout=-1)
```

#### Test: test_client_error_handling
```python
"""
Tests for client error handling.
"""
from pathlib import Path
import time

def test_client_returns_error_when_socket_missing():
    """Client returns connection error when socket doesn't exist."""
    from socket_client import UploadControlClient

    client = UploadControlClient(socket_path="/tmp/nonexistent.sock")
    result = client.pause()
    assert result.success is False
    assert result.is_connection_error is True

def test_client_returns_error_when_server_not_responding(temp_socket_path):
    """Client returns connection error when nothing listening."""
    from socket_client import UploadControlClient

    Path(temp_socket_path).touch()
    client = UploadControlClient(socket_path=temp_socket_path)
    result = client.pause()
    assert result.success is False
    assert result.is_connection_error is True

def test_client_connect_timeout_honored(temp_socket_path):
    """Connect timeout is applied during connection phase."""
    from socket_client import UploadControlClient

    Path(temp_socket_path).touch()
    client = UploadControlClient(
        socket_path=temp_socket_path,
        connect_timeout=0.1,
        operation_timeout=10.0
    )

    start = time.monotonic()
    result = client.pause()
    elapsed = time.monotonic() - start

    assert result.is_connection_error
    assert elapsed < 1.0  # Much less than operation_timeout

def test_client_operation_timeout_honored(server):
    """Operation timeout is applied waiting for response."""
    from socket_client import UploadControlClient

    # Server accepts but we don't poll, so no response
    client = UploadControlClient(
        socket_path=server.socket_path,
        operation_timeout=0.2
    )

    start = time.monotonic()
    result = client.get_status()
    elapsed = time.monotonic() - start

    assert result.is_timeout
    assert 0.2 <= elapsed < 0.5
```

#### Test: test_client_commands
```python
"""
Tests for client command methods.
Uses server_with_polling fixture for proper response handling.
"""

def test_client_pause_sends_command(server_with_polling):
    """pause() sends pause command and receives ACK."""
    server, client, commands = server_with_polling

    result = client.pause()
    time.sleep(0.1)

    assert result.success is True
    assert len(commands) >= 1
    assert commands[0]["action"] == "pause"

def test_client_pause_with_reason(server_with_polling):
    """pause(reason=...) includes reason in args."""
    server, client, commands = server_with_polling

    client.pause(reason="Testing")
    time.sleep(0.1)

    assert commands[0]["reason"] == "Testing"

def test_client_resume_sends_command(server_with_polling):
    """resume() sends resume command."""
    server, client, commands = server_with_polling

    result = client.resume()
    time.sleep(0.1)

    assert result.success is True
    assert commands[0]["action"] == "resume"

def test_client_skip_sends_command(server_with_polling):
    """skip() sends skip command."""
    server, client, commands = server_with_polling

    result = client.skip()
    time.sleep(0.1)

    assert result.success is True
    assert commands[0]["action"] == "skip"

def test_client_stop_sends_command(server_with_polling):
    """stop() sends stop command."""
    server, client, commands = server_with_polling

    result = client.stop()
    time.sleep(0.1)

    assert result.success is True
    assert commands[0]["action"] == "stop"

def test_client_quit_sends_command(server_with_polling):
    """quit() sends quit command."""
    server, client, commands = server_with_polling

    result = client.quit()
    time.sleep(0.1)

    assert result.success is True
    assert commands[0]["action"] == "quit"

def test_client_start_sends_command_with_args(server_with_polling):
    """start() sends start command with batch_size and spread_hours."""
    server, client, commands = server_with_polling

    result = client.start(batch_size=20, spread_hours=2.5)
    time.sleep(0.1)

    assert result.success is True
    assert commands[0]["action"] == "start"
    assert commands[0]["batch_size"] == 20
    assert commands[0]["spread_hours"] == 2.5

def test_client_get_status_returns_data(server_with_polling):
    """get_status() returns status data from server."""
    server, client, commands = server_with_polling

    result = client.get_status()

    assert result.success is True
    assert "state" in result.data
```

#### Test: test_client_socket_cleanup
```python
"""
Tests for client socket resource cleanup.
Verifies no FD leaks via close() tracking.
"""

def test_client_closes_socket_on_success(server_with_polling, monkeypatch):
    """Socket is closed after successful command."""
    import socket
    server, client, commands = server_with_polling

    close_called = []
    original_close = socket.socket.close
    def track_close(self):
        close_called.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    client.pause()

    assert len(close_called) >= 1

def test_client_closes_socket_on_connection_refused(temp_socket_path, monkeypatch):
    """Socket is closed when connection is refused."""
    from socket_client import UploadControlClient
    import socket

    Path(temp_socket_path).touch()
    client = UploadControlClient(socket_path=temp_socket_path)

    close_called = []
    original_close = socket.socket.close
    def track_close(self):
        close_called.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    client.pause()

    assert len(close_called) >= 1

def test_client_closes_socket_on_timeout(server, monkeypatch):
    """Socket is closed on timeout (no FD leak)."""
    from socket_client import UploadControlClient
    import socket

    client = UploadControlClient(
        socket_path=server.socket_path,
        operation_timeout=0.1
    )

    close_called = []
    original_close = socket.socket.close
    def track_close(self):
        close_called.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    client.get_status()  # Will timeout

    assert len(close_called) >= 1
```

#### Test: test_client_is_server_running
```python
"""
Tests for is_server_running() method.
"""

def test_is_server_running_true_when_running(server, client):
    """is_server_running() returns True when server running."""
    assert client.is_server_running(verify=True) is True

def test_is_server_running_false_when_not_running():
    """is_server_running() returns False when server not running."""
    from socket_client import UploadControlClient

    client = UploadControlClient(socket_path="/tmp/nonexistent.sock")
    assert client.is_server_running(verify=True) is False

def test_is_server_running_fast_check_only_file(temp_socket_path):
    """is_server_running(verify=False) only checks file existence."""
    from socket_client import UploadControlClient

    Path(temp_socket_path).touch()
    client = UploadControlClient(socket_path=temp_socket_path)
    assert client.is_server_running(verify=False) is True
    assert client.is_server_running(verify=True) is False
```

---

## Phase 4: Integration Tests

### 4.1 End-to-End Communication

```python
"""
Integration tests for full client-server communication.
"""
import time

def test_pause_resume_cycle(server_with_polling):
    """Full pause/resume cycle works end-to-end."""
    server, client, commands = server_with_polling

    r1 = client.pause(reason="Testing pause")
    r2 = client.resume()

    time.sleep(0.3)

    assert r1.success is True
    assert r2.success is True
    assert len(commands) == 2
    assert commands[0]["action"] == "pause"
    assert commands[0]["reason"] == "Testing pause"
    assert commands[1]["action"] == "resume"

def test_command_ordering_preserved(server_with_polling):
    """Commands are processed in order received."""
    server, client, commands = server_with_polling

    for action in ["pause", "resume", "skip", "stop"]:
        getattr(client, action)()
        time.sleep(0.05)

    time.sleep(0.3)

    actions = [c["action"] for c in commands]
    assert actions == ["pause", "resume", "skip", "stop"]

def test_multiple_clients_concurrent(temp_socket_path, mock_status_provider):
    """Multiple clients can send commands concurrently."""
    from socket_server import PollingSocketServer
    from socket_client import UploadControlClient
    import threading

    server = PollingSocketServer(
        socket_path=temp_socket_path,
        status_provider=mock_status_provider
    )
    server.start()

    commands = []
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            cmd = server.check_once()
            if cmd:
                commands.append(cmd)
            time.sleep(0.01)

    thread = threading.Thread(target=poll, daemon=True)
    thread.start()

    # Multiple clients
    clients = [UploadControlClient(socket_path=temp_socket_path) for _ in range(3)]
    clients[0].pause()
    clients[1].skip()
    clients[2].resume()

    time.sleep(0.5)
    stop_event.set()
    thread.join(timeout=2.0)

    actions = [c["action"] for c in commands]
    assert "pause" in actions
    assert "skip" in actions
    assert "resume" in actions

    server.stop()
```

### 4.2 Error Recovery

```python
"""
Tests for error recovery scenarios.
"""

def test_client_handles_server_restart(temp_socket_path, mock_status_provider):
    """Client handles server restart gracefully."""
    from socket_server import PollingSocketServer
    from socket_client import UploadControlClient
    import threading

    # Start server
    server = PollingSocketServer(
        socket_path=temp_socket_path,
        status_provider=mock_status_provider
    )
    server.start()
    client = UploadControlClient(socket_path=temp_socket_path)

    # Start polling
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            server.check_once()
            time.sleep(0.02)
    thread = threading.Thread(target=poll, daemon=True)
    thread.start()

    r1 = client.pause()
    assert r1.success is True

    # Stop server
    stop_event.set()
    thread.join(timeout=2.0)
    server.stop()

    # Command fails gracefully
    r2 = client.pause()
    assert r2.success is False
    assert r2.is_connection_error is True

    # Restart server
    server2 = PollingSocketServer(
        socket_path=temp_socket_path,
        status_provider=mock_status_provider
    )
    server2.start()

    stop_event = threading.Event()
    def poll2():
        while not stop_event.is_set():
            server2.check_once()
            time.sleep(0.02)
    thread2 = threading.Thread(target=poll2, daemon=True)
    thread2.start()

    r3 = client.pause()
    assert r3.success is True

    stop_event.set()
    thread2.join(timeout=2.0)
    server2.stop()
```

### 4.3 Stress Tests

```python
"""
Stress tests for load handling.
"""
from concurrent.futures import ThreadPoolExecutor

@pytest.mark.slow
def test_rapid_commands_concurrent(temp_socket_path, mock_status_provider):
    """Rapid concurrent command sending doesn't lose commands."""
    from socket_server import PollingSocketServer
    from socket_client import UploadControlClient
    import threading

    server = PollingSocketServer(
        socket_path=temp_socket_path,
        status_provider=mock_status_provider
    )
    server.start()

    commands = []
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            cmd = server.check_once()
            if cmd:
                commands.append(cmd)
            time.sleep(0.005)

    thread = threading.Thread(target=poll, daemon=True)
    thread.start()

    # Send 20 commands CONCURRENTLY using separate clients
    def send_pause(i):
        c = UploadControlClient(socket_path=temp_socket_path)
        return c.pause(reason=f"Test {i}")

    with ThreadPoolExecutor(max_workers=10) as executor:
        results = list(executor.map(send_pause, range(20)))

    time.sleep(1.0)
    stop_event.set()
    thread.join(timeout=2.0)

    # All commands received
    assert len(commands) == 20

    server.stop()
```

---

## Phase 5: Implementation Order (RED-GREEN-REFACTOR)

### Step-by-Step Execution

For EACH test function:
1. **Write test** - Copy test from this plan to test file
2. **Run test** - `pytest tests/test_X.py::test_name -v`
3. **See RED** - Test should fail (NameError, AssertionError, etc.)
4. **Document RED** - Note the failure message
5. **Write minimal code** - Just enough to pass THIS test
6. **Run test** - `pytest tests/test_X.py::test_name -v`
7. **See GREEN** - Test passes
8. **Refactor if needed** - Clean up without changing behavior
9. **Run ALL tests** - `pytest tests/ -v` to ensure no regressions

### Execution Order

```
Phase 0: Setup
├── Create tests/ directory
├── Create tests/__init__.py
├── Create tests/conftest.py (from above)
├── Create pytest.ini
└── Verify: pytest --collect-only

Phase 1: Protocol (tests/test_socket_protocol.py)
├── test_protocol_constants (6 tests)
│   └── Implement: constants in socket_protocol.py
├── test_pack_message (4 tests)
│   └── Implement: pack_message()
├── test_unpack_header (5 tests)
│   └── Implement: unpack_header()
├── test_command_validation (15 tests)
│   └── Implement: Command dataclass
├── test_response (5 tests)
│   └── Implement: Response dataclass
├── test_result (7 tests)
│   └── Implement: Result dataclass
└── test_status_data (2 tests)
    └── Implement: StatusData dataclass

Phase 2: Server (tests/test_socket_server.py)
├── test_client_connection_receive (5 tests)
├── test_client_connection_send (4 tests)
├── test_client_connection_idle (1 test)
│   └── Implement: ClientConnection class
├── test_server_start (7 tests)
├── test_server_stop (3 tests)
├── test_server_check_once (5 tests)
├── test_server_limits (3 tests)
│   └── Implement: PollingSocketServer class

Phase 3: Client (tests/test_socket_client.py)
├── test_client_creation (2 tests)
├── test_client_error_handling (4 tests)
├── test_client_commands (9 tests)
├── test_client_socket_cleanup (3 tests)
├── test_client_is_server_running (3 tests)
│   └── Implement: UploadControlClient class

Phase 4: Integration (tests/test_integration.py)
├── test_pause_resume_cycle
├── test_command_ordering_preserved
├── test_multiple_clients_concurrent
├── test_client_handles_server_restart
└── test_rapid_commands_concurrent

Phase 5: upload_code.py Integration
├── Test: socket server starts in main()
├── Test: check_gui_commands uses socket
├── Test: socket server stops on exit
```

---

## Verification Checklist

### Protocol Verification
- [ ] All constants match expected values
- [ ] pack_message/unpack_header round-trip correctly
- [ ] pack_message rejects oversized messages
- [ ] unpack_header rejects invalid headers
- [ ] Command validates all fields correctly
- [ ] Command rejects malformed JSON
- [ ] Response serializes correctly
- [ ] Result parses responses correctly
- [ ] Request ID mismatch detected
- [ ] StatusData has all required fields

### Server Verification
- [ ] Socket created with correct permissions (0600)
- [ ] Symlink attack prevented
- [ ] Stale socket removed
- [ ] MAX_CLIENTS enforced (via stats)
- [ ] Buffer limits enforced
- [ ] Idle timeout works (via time mocking)
- [ ] EINTR handled
- [ ] Status handled internally
- [ ] Pipelined commands handled
- [ ] Clean shutdown

### Client Verification
- [ ] Socket always closed (tracked via monkeypatch)
- [ ] Connection errors handled
- [ ] Operation timeouts handled
- [ ] All commands work
- [ ] Status returns data
- [ ] is_server_running accurate

### Integration Verification
- [ ] Full command cycle works
- [ ] Command ordering preserved
- [ ] Multiple clients work
- [ ] Server restart recovery works
- [ ] No command loss under concurrent load

---

## Test Coverage Requirements

- Minimum 90% line coverage for socket_protocol.py
- Minimum 85% line coverage for socket_server.py
- Minimum 85% line coverage for socket_client.py
- 100% of error paths tested
- All boundary conditions tested

Run coverage: `pytest --cov=socket_protocol --cov=socket_server --cov=socket_client --cov-report=term-missing tests/`

---

## Files to Create (In TDD Order)

1. `tests/__init__.py` - Empty
2. `tests/conftest.py` - All fixtures from Phase 0
3. `pytest.ini` - Configuration
4. `tests/test_socket_protocol.py` - Write ALL protocol tests
5. `socket_protocol.py` - Implement to pass tests
6. `tests/test_socket_server.py` - Write ALL server tests
7. `socket_server.py` - Implement to pass tests
8. `tests/test_socket_client.py` - Write ALL client tests
9. `socket_client.py` - Implement to pass tests
10. `tests/test_integration.py` - Write integration tests
11. Update `upload_code.py` - Final integration

---

## Success Criteria

The implementation is complete when:
1. `pytest tests/ -v` shows 100% pass rate
2. `pytest --cov` shows coverage targets met
3. No logic errors in review
4. Socket server starts/stops cleanly
5. Commands flow from client to server with ACKs
6. Status queries return correct data
7. No FD leaks (verified via close tracking)
8. Graceful handling of all error conditions
9. Integration with upload_code.py functional

---

*This plan strictly follows TDD methodology with behavior-focused tests.*
*Revised based on adversarial review findings.*
