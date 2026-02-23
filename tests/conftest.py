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
    # Import here to avoid import errors before implementation exists
    def provider():
        try:
            from socket_protocol import StatusData
            return StatusData(
                state="test",
                browser_launched=True,
                current_video="test_video.mp4",
                processed_count=5,
                success_count=4,
                failure_count=1
            )
        except ImportError:
            # Return dict if StatusData not yet implemented
            return {
                "state": "test",
                "browser_launched": True,
                "current_video": "test_video.mp4",
                "processed_count": 5,
                "success_count": 4,
                "failure_count": 1
            }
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
    Server is NOT automatically polled.
    """
    return server, client


@pytest.fixture(scope="function")
def server_with_polling(server, client):
    """
    Server with automatic background polling.
    Yields (server, client, commands_list).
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
