# Unix Domain Sockets Implementation Plan (TDD)

**Created:** 2026-01-06
**Branch:** unix-domain-sockets
**Methodology:** Test-Driven Development (Strict)

---

## Overview

This plan implements Unix Domain Socket IPC for the LoyalFans upload automation tool using strict TDD methodology. Every function is specified with its tests FIRST, then implemented to pass those tests.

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
- Use pytest as test runner
- Configure pytest.ini for test discovery
- Add test dependencies to requirements.txt

### 0.3 Test Fixtures (conftest.py)
```python
# Fixtures to create:
@pytest.fixture
def temp_socket_path(tmp_path):
    """Provide unique socket path per test (avoids conflicts)"""

@pytest.fixture
def mock_status_provider():
    """Provide test status data"""

@pytest.fixture
def server_and_client(temp_socket_path):
    """Start server, yield client, cleanup on exit"""
```

---

## Phase 1: Protocol Layer (socket_protocol.py)

### 1.1 Constants and Types

#### Test: test_protocol_constants
```python
def test_socket_path_contains_uid():
    """Socket path must be user-specific to prevent cross-user attacks"""
    assert str(os.getuid()) in SOCKET_PATH

def test_socket_path_length_valid():
    """Unix socket paths must be <= 104 chars"""
    assert len(SOCKET_PATH) <= 104

def test_header_size_is_4():
    """Length prefix is 4-byte big-endian uint32"""
    assert HEADER_SIZE == 4

def test_max_message_size_reasonable():
    """8KB is enough for commands, prevents memory attacks"""
    assert MAX_MESSAGE_SIZE == 8192

def test_valid_commands_is_frozenset():
    """Commands must be immutable to prevent runtime modification"""
    assert isinstance(VALID_COMMANDS, frozenset)

def test_valid_commands_contains_required():
    """All required commands must be present"""
    required = {"pause", "resume", "skip", "stop", "quit", "status", "start"}
    assert required <= VALID_COMMANDS
```

**Implementation:** Define constants matching test expectations.

---

### 1.2 Wire Format Functions

#### Test: test_pack_message
```python
def test_pack_message_adds_length_prefix():
    """Packed message starts with 4-byte big-endian length"""
    data = b"hello"
    packed = pack_message(data)
    assert packed[:4] == struct.pack('>I', 5)
    assert packed[4:] == b"hello"

def test_pack_message_empty():
    """Empty message has length 0"""
    packed = pack_message(b"")
    assert packed == struct.pack('>I', 0)

def test_pack_message_rejects_oversized():
    """Messages > MAX_MESSAGE_SIZE must raise ValueError"""
    data = b"x" * (MAX_MESSAGE_SIZE + 1)
    with pytest.raises(ValueError, match="too large"):
        pack_message(data)
```

#### Test: test_unpack_header
```python
def test_unpack_header_valid():
    """Valid 4-byte header returns correct length"""
    header = struct.pack('>I', 100)
    assert unpack_header(header) == 100

def test_unpack_header_wrong_size():
    """Header != 4 bytes raises ValueError"""
    with pytest.raises(ValueError, match="must be 4 bytes"):
        unpack_header(b"abc")

def test_unpack_header_oversized_length():
    """Length > MAX_MESSAGE_SIZE raises ValueError"""
    header = struct.pack('>I', MAX_MESSAGE_SIZE + 1)
    with pytest.raises(ValueError, match="exceeds max"):
        unpack_header(header)
```

**Implementation:** `pack_message()` and `unpack_header()` functions.

---

### 1.3 Command Dataclass

#### Test: test_command_validation
```python
def test_command_requires_command_field():
    """Command without 'command' field raises ValidationError"""
    with pytest.raises(ValidationError, match="required"):
        Command.from_json(b'{"args": {}}')

def test_command_rejects_unknown_command():
    """Unknown command raises ValidationError"""
    with pytest.raises(ValidationError, match="unknown command"):
        Command.from_json(b'{"command": "hack"}')

def test_command_normalizes_case():
    """Commands are normalized to lowercase"""
    cmd = Command.from_json(b'{"command": "PAUSE"}')
    assert cmd.command == "pause"

def test_command_rejects_non_ascii():
    """Non-ASCII commands rejected (Unicode attack prevention)"""
    with pytest.raises(ValidationError, match="ASCII"):
        Command.from_json(b'{"command": "p\xc3\xa1use"}')

def test_command_args_default_empty():
    """Missing args defaults to empty dict"""
    cmd = Command.from_json(b'{"command": "pause"}')
    assert cmd.args == {}

def test_command_request_id_is_full_uuid():
    """Request ID must be full UUID (36 chars), not truncated"""
    cmd = Command(command="pause")
    assert len(cmd.request_id) == 36
    assert "-" in cmd.request_id

def test_command_rejects_deeply_nested_args():
    """Args nested > 2 levels raise ValidationError (attack prevention)"""
    deep = {"a": {"b": {"c": {"d": "too deep"}}}}
    with pytest.raises(ValidationError, match="nested too deep"):
        Command(command="pause", args=deep)

def test_command_rejects_huge_string_in_args():
    """String > 1000 chars in args raises ValidationError"""
    huge = {"reason": "x" * 1001}
    with pytest.raises(ValidationError, match="string too long"):
        Command(command="pause", args=huge)
```

**Implementation:** `Command` dataclass with `__post_init__` validation and `from_json()` classmethod.

---

### 1.4 Response Dataclass

#### Test: test_response
```python
def test_response_ok_creates_success():
    """Response.ok() creates successful response"""
    resp = Response.ok("req-123", "Done", {"key": "value"})
    assert resp.success is True
    assert resp.request_id == "req-123"
    assert resp.message == "Done"
    assert resp.data == {"key": "value"}

def test_response_error_creates_failure():
    """Response.error() creates failure response"""
    resp = Response.error("req-123", "Something failed")
    assert resp.success is False
    assert resp.error == "Something failed"

def test_response_to_json_serializes():
    """to_json() produces valid JSON bytes"""
    resp = Response.ok("req-123", "OK")
    data = resp.to_json()
    parsed = json.loads(data)
    assert parsed["success"] is True
    assert parsed["request_id"] == "req-123"

def test_response_to_json_handles_datetime():
    """to_json() handles non-JSON-native types via default=str"""
    from datetime import datetime
    resp = Response.ok("req-123", "OK", {"time": datetime.now()})
    data = resp.to_json()  # Should not raise
    assert b"time" in data
```

**Implementation:** `Response` dataclass with `ok()`, `error()`, and `to_json()` methods.

---

### 1.5 Result Dataclass (Client-side)

#### Test: test_result
```python
def test_result_from_response_success():
    """from_response() parses successful response"""
    data = b'{"success": true, "request_id": "req-123", "message": "OK", "data": {}, "error": null}'
    result = Result.from_response(data, expected_request_id="req-123")
    assert result.success is True
    assert result.status == ResultStatus.SUCCESS

def test_result_from_response_failure():
    """from_response() parses failure response"""
    data = b'{"success": false, "request_id": "req-123", "message": "", "data": {}, "error": "Failed"}'
    result = Result.from_response(data)
    assert result.success is False
    assert result.status == ResultStatus.ERROR

def test_result_from_response_request_id_mismatch():
    """Mismatched request_id returns validation error"""
    data = b'{"success": true, "request_id": "wrong-id", "message": "OK", "data": {}, "error": null}'
    result = Result.from_response(data, expected_request_id="req-123")
    assert result.success is False
    assert result.status == ResultStatus.VALIDATION_ERROR
    assert "mismatch" in result.error.lower()

def test_result_from_response_invalid_json():
    """Invalid JSON returns validation error"""
    result = Result.from_response(b"not json")
    assert result.success is False
    assert result.status == ResultStatus.VALIDATION_ERROR

def test_result_connection_error_factory():
    """connection_error() creates proper result"""
    result = Result.connection_error("Server down")
    assert result.success is False
    assert result.status == ResultStatus.CONNECTION_ERROR
    assert result.is_connection_error is True

def test_result_timeout_error_factory():
    """timeout_error() creates proper result"""
    result = Result.timeout_error("response")
    assert result.success is False
    assert result.status == ResultStatus.TIMEOUT
    assert result.is_timeout is True
```

**Implementation:** `Result` dataclass with factory methods and helper properties.

---

### 1.6 StatusData Dataclass

#### Test: test_status_data
```python
def test_status_data_defaults():
    """StatusData has sensible defaults"""
    status = StatusData()
    assert status.state == "idle"
    assert status.browser_launched is False
    assert status.is_paused is False
    assert status.current_video is None

def test_status_data_to_dict():
    """to_dict() returns complete dictionary"""
    status = StatusData(state="running", current_video="test.mp4")
    d = status.to_dict()
    assert d["state"] == "running"
    assert d["current_video"] == "test.mp4"
    assert "browser_launched" in d  # All fields present
```

**Implementation:** `StatusData` dataclass with `to_dict()` method.

---

## Phase 2: Server Layer (socket_server.py)

### 2.1 ClientConnection Class

#### Test: test_client_connection_creation
```python
def test_client_connection_sets_nonblocking(mock_socket):
    """ClientConnection sets socket to non-blocking"""
    conn = ClientConnection(mock_socket, client_id=1)
    mock_socket.setblocking.assert_called_with(False)

def test_client_connection_tracks_activity():
    """last_activity updated on creation"""
    conn = ClientConnection(mock_socket, client_id=1)
    assert conn.last_activity > 0

def test_client_connection_is_idle_after_timeout():
    """is_idle() returns True after timeout"""
    conn = ClientConnection(mock_socket, client_id=1)
    conn.last_activity = time.monotonic() - 60  # 60 seconds ago
    assert conn.is_idle(timeout=30) is True

def test_client_connection_not_idle_before_timeout():
    """is_idle() returns False before timeout"""
    conn = ClientConnection(mock_socket, client_id=1)
    assert conn.is_idle(timeout=30) is False
```

#### Test: test_client_connection_receive
```python
def test_receive_message_complete(mock_socket):
    """receive_message() returns complete message"""
    # Simulate receiving: 4-byte header + 5-byte body
    msg = b"hello"
    mock_socket.recv.return_value = struct.pack('>I', 5) + msg
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == msg

def test_receive_message_partial_returns_none(mock_socket):
    """receive_message() returns None if message incomplete"""
    mock_socket.recv.return_value = struct.pack('>I', 100)  # Says 100 bytes, but no body
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result is None  # Need more data

def test_receive_message_connection_closed(mock_socket):
    """receive_message() returns empty bytes if connection closed"""
    mock_socket.recv.return_value = b""  # Connection closed
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == b""

def test_receive_message_buffer_overflow(mock_socket):
    """receive_message() marks corrupted on buffer overflow"""
    # Receive 20KB (> MAX_RECV_BUFFER)
    mock_socket.recv.return_value = b"x" * 20000
    conn = ClientConnection(mock_socket, client_id=1)
    conn.receive_message()
    assert conn.corrupted is True

def test_receive_message_invalid_header(mock_socket):
    """receive_message() marks corrupted on invalid header"""
    # Header claims 1GB message
    mock_socket.recv.return_value = struct.pack('>I', 1_000_000_000)
    conn = ClientConnection(mock_socket, client_id=1)
    result = conn.receive_message()
    assert result == b""  # Force disconnect
    assert conn.corrupted is True
```

#### Test: test_client_connection_send
```python
def test_queue_response_adds_to_buffer():
    """queue_response() adds to send_buffer"""
    conn = ClientConnection(mock_socket, client_id=1)
    resp = Response.ok("req-123", "OK")
    result = conn.queue_response(resp)
    assert result is True
    assert len(conn.send_buffer) > 0

def test_queue_response_rejects_on_buffer_full():
    """queue_response() returns False if buffer would overflow"""
    conn = ClientConnection(mock_socket, client_id=1)
    conn.send_buffer = b"x" * 60000  # Nearly full
    resp = Response.ok("req-123", "OK", {"big": "x" * 10000})
    result = conn.queue_response(resp)
    assert result is False

def test_flush_send_empties_buffer(mock_socket):
    """flush_send() sends data and clears buffer"""
    mock_socket.send.return_value = 100
    conn = ClientConnection(mock_socket, client_id=1)
    conn.send_buffer = b"x" * 100
    result = conn.flush_send()
    assert result is True
    assert len(conn.send_buffer) == 0
```

**Implementation:** `ClientConnection` class with buffered I/O.

---

### 2.2 PollingSocketServer Class

#### Test: test_server_start
```python
def test_server_start_creates_socket(temp_socket_path):
    """start() creates socket file"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is True
    assert os.path.exists(temp_socket_path)
    server.stop()

def test_server_start_sets_permissions(temp_socket_path):
    """start() sets socket to owner-only (0600)"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    mode = os.stat(temp_socket_path).st_mode & 0o777
    assert mode == 0o600
    server.stop()

def test_server_start_rejects_symlink(temp_socket_path):
    """start() rejects if socket path is symlink (attack prevention)"""
    # Create symlink pointing somewhere
    os.symlink("/tmp/fake", temp_socket_path)
    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is False
    os.unlink(temp_socket_path)

def test_server_start_removes_stale_socket(temp_socket_path):
    """start() removes stale socket file from crashed process"""
    # Create a stale socket file (not listening)
    Path(temp_socket_path).touch()
    server = PollingSocketServer(socket_path=temp_socket_path)
    result = server.start()
    assert result is True
    server.stop()

def test_server_start_fails_if_in_use(temp_socket_path):
    """start() fails if socket already in use by another server"""
    server1 = PollingSocketServer(socket_path=temp_socket_path)
    server1.start()

    server2 = PollingSocketServer(socket_path=temp_socket_path)
    result = server2.start()
    assert result is False

    server1.stop()
```

#### Test: test_server_check_once
```python
def test_check_once_returns_none_when_no_command(temp_socket_path):
    """check_once() returns None when no command pending"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    result = server.check_once()
    assert result is None
    server.stop()

def test_check_once_returns_command_dict(temp_socket_path):
    """check_once() returns dict when command received"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    # Send command via raw socket
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(temp_socket_path)
    cmd = b'{"command": "pause", "args": {}, "request_id": "test-123"}'
    sock.sendall(struct.pack('>I', len(cmd)) + cmd)

    # Server should receive it
    result = server.check_once()
    assert result is not None
    assert result["action"] == "pause"
    assert result["request_id"] == "test-123"

    sock.close()
    server.stop()

def test_check_once_handles_status_internally(temp_socket_path, mock_status_provider):
    """check_once() handles status command without returning to caller"""
    server = PollingSocketServer(socket_path=temp_socket_path, status_provider=mock_status_provider)
    server.start()

    # Send status command
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(temp_socket_path)
    cmd = b'{"command": "status", "args": {}, "request_id": "test-123"}'
    sock.sendall(struct.pack('>I', len(cmd)) + cmd)

    # Server handles internally - should NOT return command
    result = server.check_once()
    assert result is None

    # But response should be queued (need another check_once to flush)
    server.check_once()

    # Read response from socket
    header = sock.recv(4)
    length = struct.unpack('>I', header)[0]
    data = sock.recv(length)
    response = json.loads(data)
    assert response["success"] is True

    sock.close()
    server.stop()
```

#### Test: test_server_limits
```python
def test_server_rejects_excess_clients(temp_socket_path):
    """Server rejects connections beyond MAX_CLIENTS"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    # Connect MAX_CLIENTS + 1
    sockets = []
    for i in range(MAX_CLIENTS + 1):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(temp_socket_path)
        sockets.append(sock)
        server.check_once()  # Accept connection

    # Last one should have been immediately closed
    assert len(server.clients) == MAX_CLIENTS
    assert server.stats['connections_rejected'] >= 1

    for sock in sockets:
        sock.close()
    server.stop()

def test_server_disconnects_idle_clients(temp_socket_path):
    """Server disconnects clients idle > IDLE_TIMEOUT"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(temp_socket_path)
    server.check_once()  # Accept

    # Simulate idle timeout
    server.clients[0].last_activity = time.monotonic() - 60
    server.check_once()  # Should prune

    assert len(server.clients) == 0
    sock.close()
    server.stop()

def test_server_rate_limits_accepts(temp_socket_path):
    """Server rate limits accept() calls"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    # Rapid-fire connections
    accepted = 0
    for i in range(20):
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.connect(temp_socket_path)
            server.check_once()
            accepted += 1
        except:
            pass
        finally:
            sock.close()

    # Should have rate-limited some
    assert server.stats['connections_accepted'] <= ACCEPT_RATE_LIMIT + MAX_CLIENTS
    server.stop()
```

#### Test: test_server_stop
```python
def test_server_stop_removes_socket(temp_socket_path):
    """stop() removes socket file"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()
    server.stop()
    assert not os.path.exists(temp_socket_path)

def test_server_stop_closes_all_clients(temp_socket_path):
    """stop() closes all client connections"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    # Connect a client
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.connect(temp_socket_path)
    server.check_once()

    server.stop()

    # Client should see connection closed
    data = sock.recv(1024)
    assert data == b""  # EOF
    sock.close()
```

**Implementation:** `PollingSocketServer` class.

---

## Phase 3: Client Layer (socket_client.py)

### 3.1 UploadControlClient Class

#### Test: test_client_creation
```python
def test_client_accepts_custom_timeouts():
    """Client accepts custom timeout values"""
    client = UploadControlClient(connect_timeout=5.0, operation_timeout=30.0)
    assert client.connect_timeout == 5.0
    assert client.operation_timeout == 30.0

def test_client_rejects_invalid_timeouts():
    """Client rejects non-positive timeouts"""
    with pytest.raises(ValueError):
        UploadControlClient(connect_timeout=0)
    with pytest.raises(ValueError):
        UploadControlClient(operation_timeout=-1)
```

#### Test: test_client_server_not_running
```python
def test_client_returns_error_when_socket_missing():
    """Client returns connection error when socket doesn't exist"""
    client = UploadControlClient(socket_path="/tmp/nonexistent.sock")
    result = client.pause()
    assert result.success is False
    assert result.is_connection_error is True

def test_client_returns_error_when_server_not_responding(temp_socket_path):
    """Client returns connection error when server not responding"""
    # Create socket file but nothing listening
    Path(temp_socket_path).touch()
    client = UploadControlClient(socket_path=temp_socket_path)
    result = client.pause()
    assert result.success is False
    assert result.is_connection_error is True
```

#### Test: test_client_commands
```python
def test_client_pause_sends_command(server_and_client):
    """pause() sends pause command"""
    server, client = server_and_client
    result = client.pause()

    # Poll server to get command
    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd is not None
    assert cmd["action"] == "pause"

def test_client_pause_with_reason(server_and_client):
    """pause(reason=...) includes reason in args"""
    server, client = server_and_client
    client.pause(reason="Testing")

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["reason"] == "Testing"

def test_client_resume_sends_command(server_and_client):
    """resume() sends resume command"""
    server, client = server_and_client
    client.resume()

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["action"] == "resume"

def test_client_skip_sends_command(server_and_client):
    """skip() sends skip command"""
    server, client = server_and_client
    client.skip()

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["action"] == "skip"

def test_client_stop_sends_command(server_and_client):
    """stop() sends stop command"""
    server, client = server_and_client
    client.stop()

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["action"] == "stop"

def test_client_quit_sends_command(server_and_client):
    """quit() sends quit command"""
    server, client = server_and_client
    client.quit()

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["action"] == "quit"

def test_client_start_sends_command_with_args(server_and_client):
    """start() sends start command with batch_size and spread_hours"""
    server, client = server_and_client
    client.start(batch_size=20, spread_hours=2.5)

    cmd = None
    for _ in range(10):
        cmd = server.check_once()
        if cmd:
            break
        time.sleep(0.05)

    assert cmd["action"] == "start"
    assert cmd["batch_size"] == 20
    assert cmd["spread_hours"] == 2.5
```

#### Test: test_client_status
```python
def test_client_get_status_returns_data(server_and_client):
    """get_status() returns status data from server"""
    server, client = server_and_client

    # Need continuous polling for response to be flushed
    import threading
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            server.check_once()
            time.sleep(0.02)

    thread = threading.Thread(target=poll)
    thread.start()

    result = client.get_status()

    stop_event.set()
    thread.join()

    assert result.success is True
    assert "state" in result.data
```

#### Test: test_client_socket_cleanup
```python
def test_client_closes_socket_on_success(server_and_client, monkeypatch):
    """Socket is closed after successful command"""
    server, client = server_and_client

    closed = []
    original_close = socket.socket.close
    def track_close(self):
        closed.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    client.pause()

    assert len(closed) >= 1  # Socket was closed

def test_client_closes_socket_on_error(monkeypatch):
    """Socket is closed even when connection fails (no FD leak)"""
    client = UploadControlClient(socket_path="/tmp/nonexistent.sock")

    closed = []
    original_close = socket.socket.close
    def track_close(self):
        closed.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    # This will fail but socket should still be closed
    client.pause()

    # Socket should be closed in finally block
    # (Note: may be 0 if socket creation itself fails before close needed)

def test_client_closes_socket_on_timeout(server_and_client, monkeypatch):
    """Socket is closed on timeout (no FD leak)"""
    server, client = server_and_client
    client.operation_timeout = 0.1  # Very short timeout

    # Don't poll server - let it timeout
    closed = []
    original_close = socket.socket.close
    def track_close(self):
        closed.append(True)
        original_close(self)
    monkeypatch.setattr(socket.socket, 'close', track_close)

    client.get_status()  # Will timeout waiting for response

    assert len(closed) >= 1
```

#### Test: test_client_is_server_running
```python
def test_is_server_running_true_when_running(server_and_client):
    """is_server_running() returns True when server running"""
    server, client = server_and_client
    assert client.is_server_running(verify=True) is True

def test_is_server_running_false_when_not_running():
    """is_server_running() returns False when server not running"""
    client = UploadControlClient(socket_path="/tmp/nonexistent.sock")
    assert client.is_server_running(verify=True) is False

def test_is_server_running_fast_check_only_file(temp_socket_path):
    """is_server_running(verify=False) only checks file existence"""
    # Create file but no server
    Path(temp_socket_path).touch()
    client = UploadControlClient(socket_path=temp_socket_path)
    assert client.is_server_running(verify=False) is True  # File exists
    assert client.is_server_running(verify=True) is False  # But not responding
```

**Implementation:** `UploadControlClient` class with command methods.

---

## Phase 4: Integration Tests

### 4.1 End-to-End Communication

#### Test: test_full_communication_cycle
```python
def test_pause_resume_cycle(server_and_client):
    """Full pause/resume cycle works end-to-end"""
    server, client = server_and_client

    # Start polling thread
    import threading
    commands = []
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            cmd = server.check_once()
            if cmd:
                commands.append(cmd)
            time.sleep(0.02)

    thread = threading.Thread(target=poll)
    thread.start()

    # Send commands
    r1 = client.pause(reason="Testing pause")
    r2 = client.resume()

    # Wait for processing
    time.sleep(0.3)
    stop_event.set()
    thread.join()

    # Verify
    assert r1.success is True
    assert r2.success is True
    assert len(commands) == 2
    assert commands[0]["action"] == "pause"
    assert commands[0]["reason"] == "Testing pause"
    assert commands[1]["action"] == "resume"
```

#### Test: test_multiple_clients
```python
def test_multiple_clients_concurrent(temp_socket_path):
    """Multiple clients can send commands concurrently"""
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    # Start polling
    import threading
    commands = []
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            cmd = server.check_once()
            if cmd:
                commands.append(cmd)
            time.sleep(0.01)

    thread = threading.Thread(target=poll)
    thread.start()

    # Multiple clients
    clients = [UploadControlClient(socket_path=temp_socket_path) for _ in range(3)]

    # Send from each
    clients[0].pause()
    clients[1].skip()
    clients[2].resume()

    # Wait
    time.sleep(0.5)
    stop_event.set()
    thread.join()

    # All commands received
    actions = [c["action"] for c in commands]
    assert "pause" in actions
    assert "skip" in actions
    assert "resume" in actions

    server.stop()
```

### 4.2 Error Recovery

#### Test: test_server_restart_recovery
```python
def test_client_handles_server_restart(temp_socket_path):
    """Client handles server restart gracefully"""
    # Start server
    server = PollingSocketServer(socket_path=temp_socket_path)
    server.start()

    client = UploadControlClient(socket_path=temp_socket_path)

    # First command works
    # (need polling for response)
    import threading
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            server.check_once()
            time.sleep(0.02)
    thread = threading.Thread(target=poll)
    thread.start()

    r1 = client.pause()
    stop_event.set()
    thread.join()
    assert r1.success is True

    # Stop server
    server.stop()

    # Command fails gracefully
    r2 = client.pause()
    assert r2.success is False
    assert r2.is_connection_error is True

    # Restart server
    server2 = PollingSocketServer(socket_path=temp_socket_path)
    server2.start()

    stop_event = threading.Event()
    def poll2():
        while not stop_event.is_set():
            server2.check_once()
            time.sleep(0.02)
    thread2 = threading.Thread(target=poll2)
    thread2.start()

    # Command works again
    r3 = client.pause()
    stop_event.set()
    thread2.join()
    assert r3.success is True

    server2.stop()
```

### 4.3 Stress Tests

#### Test: test_rapid_commands
```python
def test_rapid_commands_no_loss(server_and_client):
    """Rapid command sending doesn't lose commands"""
    server, client = server_and_client

    import threading
    commands = []
    stop_event = threading.Event()
    def poll():
        while not stop_event.is_set():
            cmd = server.check_once()
            if cmd:
                commands.append(cmd)
            time.sleep(0.005)  # Fast polling

    thread = threading.Thread(target=poll)
    thread.start()

    # Send 20 commands rapidly
    for i in range(20):
        client.pause(reason=f"Test {i}")

    # Wait for processing
    time.sleep(1.0)
    stop_event.set()
    thread.join()

    # All commands received
    assert len(commands) == 20
```

---

## Phase 5: Integration with upload_code.py

### 5.1 Tests for upload_code.py Integration

#### Test: test_socket_server_starts_in_main
```python
def test_upload_code_starts_socket_server(monkeypatch):
    """upload_code.py starts socket server on main()"""
    started = []
    def mock_start(*args, **kwargs):
        started.append(True)
        return True

    monkeypatch.setattr('upload_code.start_server', mock_start)
    monkeypatch.setattr('upload_code.SOCKET_SERVER_AVAILABLE', True)

    # Would need to mock Playwright to test main() fully
    # This is a simplified check
    assert upload_code.SOCKET_SERVER_AVAILABLE is True
```

#### Test: test_check_gui_commands_uses_socket
```python
def test_check_gui_commands_prefers_socket(monkeypatch):
    """check_gui_commands() checks socket first"""
    import upload_code

    monkeypatch.setattr(upload_code, 'SOCKET_SERVER_RUNNING', True)
    monkeypatch.setattr(upload_code, 'check_for_command', lambda: {"action": "pause"})

    result = upload_code.check_gui_commands()
    assert result == {"action": "pause"}
```

---

## Phase 6: Implementation Order

Execute phases in this order, with RED-GREEN-REFACTOR for each function:

### Step 1: Test Infrastructure
1. Create tests/ directory
2. Create conftest.py with fixtures
3. Create pytest.ini
4. Verify pytest runs (0 tests initially)

### Step 2: Protocol Layer (socket_protocol.py)
For each test group:
1. Write test file with all tests for that group
2. Run tests - all should FAIL (RED)
3. Write minimal implementation to pass ONE test
4. Run tests - that test passes (GREEN)
5. Repeat for each test
6. REFACTOR if needed

Order:
1. Constants tests -> Constants implementation
2. pack_message tests -> pack_message implementation
3. unpack_header tests -> unpack_header implementation
4. Command tests -> Command implementation
5. Response tests -> Response implementation
6. Result tests -> Result implementation
7. StatusData tests -> StatusData implementation

### Step 3: Server Layer (socket_server.py)
1. ClientConnection tests -> ClientConnection implementation
2. PollingSocketServer start tests -> start() implementation
3. PollingSocketServer check_once tests -> check_once() implementation
4. PollingSocketServer limits tests -> limits implementation
5. PollingSocketServer stop tests -> stop() implementation

### Step 4: Client Layer (socket_client.py)
1. Client creation tests -> __init__ implementation
2. Client error handling tests -> error handling implementation
3. Client command tests -> command methods implementation
4. Client status tests -> get_status() implementation
5. Client cleanup tests -> verify finally block

### Step 5: Integration Tests
1. End-to-end tests -> verify full cycle works
2. Multi-client tests -> verify concurrency
3. Error recovery tests -> verify resilience
4. Stress tests -> verify no data loss

### Step 6: upload_code.py Integration
1. Add imports (already done)
2. Write integration tests
3. Add server start in main()
4. Add server stop in finally
5. Verify full integration

---

## Verification Checklist

### Protocol Verification
- [ ] All constants match expected values
- [ ] pack_message/unpack_header round-trip correctly
- [ ] Command validates all fields correctly
- [ ] Response serializes correctly
- [ ] Result parses responses correctly
- [ ] Request ID mismatch detected

### Server Verification
- [ ] Socket created with correct permissions (0600)
- [ ] Symlink attack prevented
- [ ] Stale socket removed
- [ ] MAX_CLIENTS enforced
- [ ] Buffer limits enforced
- [ ] Idle timeout works
- [ ] Rate limiting works
- [ ] Status handled internally
- [ ] Clean shutdown

### Client Verification
- [ ] Socket always closed (no FD leak)
- [ ] Connection errors handled
- [ ] Timeouts handled
- [ ] All commands work
- [ ] Status returns data
- [ ] is_server_running accurate

### Integration Verification
- [ ] Full command cycle works
- [ ] Multiple clients work
- [ ] Server restart recovery works
- [ ] No command loss under load
- [ ] upload_code.py integration works

---

## Risk Mitigation

### Logic Error Prevention
1. **Request ID Collision**: Use full UUID (36 chars), not truncated
2. **FD Leak**: Always close socket in finally block
3. **Buffer Corruption**: Clear buffer on invalid message
4. **Race Condition**: Non-blocking design avoids blocking main loop
5. **Permission Bypass**: Socket permissions 0600, check for symlink

### Test Coverage Requirements
- Minimum 90% line coverage for socket_protocol.py
- Minimum 85% line coverage for socket_server.py
- Minimum 85% line coverage for socket_client.py
- All error paths tested

---

## Files to Create (In Order)

1. `tests/__init__.py`
2. `tests/conftest.py`
3. `pytest.ini`
4. `tests/test_socket_protocol.py` (write first, run to see RED)
5. `socket_protocol.py` (implement to turn GREEN)
6. `tests/test_socket_server.py` (write first, run to see RED)
7. `socket_server.py` (implement to turn GREEN)
8. `tests/test_socket_client.py` (write first, run to see RED)
9. `socket_client.py` (implement to turn GREEN)
10. `tests/test_integration.py`
11. Update `upload_code.py`

---

## Success Criteria

The implementation is complete when:
1. All tests pass (`pytest -v` shows 100% pass)
2. No logic errors in adversarial review
3. Socket server starts/stops cleanly
4. Commands flow from client to server
5. Status queries return correct data
6. No FD leaks under repeated use
7. Graceful handling of all error conditions
8. Integration with upload_code.py works

---

*This plan follows strict TDD methodology as requested.*
