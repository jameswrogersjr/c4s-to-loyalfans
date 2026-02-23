"""
Tests for socket_server.py - Unix Domain Socket server implementation.

TDD Phase: RED - All tests should fail initially (module doesn't exist).
"""
import errno
import json
import os
import socket
import struct
import threading
import time
from pathlib import Path
from unittest.mock import MagicMock

import pytest


# =============================================================================
# Section 0: Convenience Function Tests
# =============================================================================

class TestConvenienceFunctions:
    """Tests for module-level convenience functions (singleton pattern)."""

    def test_start_server_creates_instance(self, temp_socket_path, mock_status_provider):
        """start_server() creates global server instance."""
        from socket_server import start_server, stop_server, get_server

        result = start_server(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        assert result is True
        assert get_server() is not None
        stop_server()

    def test_start_server_is_idempotent(self, temp_socket_path, mock_status_provider):
        """Calling start_server() twice returns True (already running)."""
        from socket_server import start_server, stop_server

        result1 = start_server(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        result2 = start_server(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        assert result1 is True
        assert result2 is True  # Already running, returns True
        stop_server()

    def test_stop_server_clears_instance(self, temp_socket_path, mock_status_provider):
        """stop_server() clears global instance."""
        from socket_server import start_server, stop_server, get_server

        start_server(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        assert get_server() is not None

        stop_server()
        assert get_server() is None

    def test_check_for_command_returns_none_when_not_started(self):
        """check_for_command() returns None when server not started."""
        from socket_server import check_for_command, stop_server

        stop_server()  # Ensure clean state
        result = check_for_command()
        assert result is None

    def test_check_for_command_returns_command(self, temp_socket_path, mock_status_provider):
        """check_for_command() returns command dict."""
        from socket_server import start_server, stop_server, check_for_command
        from tests.conftest import send_raw_command

        start_server(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )

        sock = send_raw_command(
            temp_socket_path,
            b'{"command": "pause", "args": {}, "request_id": "test-123"}'
        )

        result = check_for_command()
        assert result is not None
        assert result["action"] == "pause"

        sock.close()
        stop_server()


# =============================================================================
# Section 1: ClientConnection Tests
# =============================================================================

class TestClientConnectionReceive:
    """Tests for ClientConnection message receiving."""

    def test_receive_message_complete(self, mock_socket):
        """receive_message() returns complete message when fully received."""
        from socket_server import ClientConnection

        msg = b"hello"
        mock_socket.recv.return_value = struct.pack('>I', 5) + msg
        conn = ClientConnection(mock_socket, client_id=1)
        result = conn.receive_message()
        assert result == msg

    def test_receive_message_partial_returns_none(self, mock_socket):
        """receive_message() returns None if message incomplete (need more data)."""
        from socket_server import ClientConnection

        # First recv returns header, second raises EAGAIN
        mock_socket.recv.side_effect = [
            struct.pack('>I', 100),
            BlockingIOError(errno.EAGAIN, "Would block")
        ]
        conn = ClientConnection(mock_socket, client_id=1)
        result = conn.receive_message()
        assert result is None

    def test_receive_message_connection_closed(self, mock_socket):
        """receive_message() returns empty bytes if connection closed."""
        from socket_server import ClientConnection

        mock_socket.recv.return_value = b""
        conn = ClientConnection(mock_socket, client_id=1)
        result = conn.receive_message()
        assert result == b""

    def test_receive_message_buffer_overflow_closes(self, mock_socket):
        """Connection closes after buffer overflow attack."""
        from socket_server import ClientConnection, MAX_RECV_BUFFER

        mock_socket.recv.return_value = b"x" * (MAX_RECV_BUFFER + 1000)
        conn = ClientConnection(mock_socket, client_id=1)
        conn.receive_message()
        assert conn.receive_message() == b""

    def test_receive_message_invalid_header_closes(self, mock_socket):
        """Connection closes after invalid header (protocol violation)."""
        from socket_server import ClientConnection

        mock_socket.recv.return_value = struct.pack('>I', 1_000_000_000)
        conn = ClientConnection(mock_socket, client_id=1)
        result = conn.receive_message()
        assert result == b""


class TestClientConnectionSend:
    """Tests for ClientConnection message sending."""

    def test_queue_response_succeeds_normally(self, mock_socket):
        """queue_response() returns True when buffer has space."""
        from socket_server import ClientConnection
        from socket_protocol import Response

        conn = ClientConnection(mock_socket, client_id=1)
        resp = Response.ok("req-123", "OK")
        result = conn.queue_response(resp)
        assert result is True
        assert conn.has_pending_send() is True

    def test_flush_send_empties_buffer(self, mock_socket):
        """flush_send() sends data and returns True on success."""
        from socket_server import ClientConnection

        mock_socket.send.return_value = 100
        conn = ClientConnection(mock_socket, client_id=1)
        conn.send_buffer = b"x" * 100
        result = conn.flush_send()
        assert result is True

    def test_flush_send_partial(self, mock_socket):
        """flush_send() handles partial sends correctly."""
        from socket_server import ClientConnection

        mock_socket.send.side_effect = [50, 50]
        conn = ClientConnection(mock_socket, client_id=1)
        conn.send_buffer = b"x" * 100

        conn.flush_send()
        conn.flush_send()
        assert conn.has_pending_send() is False

    def test_flush_send_would_block(self, mock_socket):
        """flush_send() handles EAGAIN gracefully (not an error)."""
        from socket_server import ClientConnection

        mock_socket.send.side_effect = BlockingIOError(errno.EAGAIN, "Would block")
        conn = ClientConnection(mock_socket, client_id=1)
        conn.send_buffer = b"data"

        result = conn.flush_send()
        assert result is True
        assert conn.has_pending_send() is True


class TestClientConnectionIdle:
    """Tests for ClientConnection idle detection."""

    def test_connection_idle_detection(self, mock_socket, monkeypatch):
        """Connection detected as idle after timeout period."""
        from socket_server import ClientConnection

        frozen_time = [time.monotonic()]
        def mock_monotonic():
            return frozen_time[0]
        monkeypatch.setattr(time, 'monotonic', mock_monotonic)

        conn = ClientConnection(mock_socket, client_id=1)
        assert conn.is_idle(timeout=30) is False

        frozen_time[0] += 60
        assert conn.is_idle(timeout=30) is True


# =============================================================================
# Section 2: Server Start/Stop Tests
# =============================================================================

class TestServerStart:
    """Tests for server start lifecycle."""

    def test_server_start_creates_socket(self, temp_socket_path):
        """start() creates socket file."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        result = server.start()
        assert result is True
        assert os.path.exists(temp_socket_path)
        server.stop()

    def test_server_start_sets_permissions(self, temp_socket_path):
        """start() sets socket to owner-only (0600)."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()
        mode = os.stat(temp_socket_path).st_mode & 0o777
        assert mode == 0o600
        server.stop()

    def test_server_start_rejects_symlink(self, temp_socket_path):
        """start() rejects if socket path is symlink (attack prevention)."""
        from socket_server import PollingSocketServer

        os.symlink("/tmp/fake", temp_socket_path)
        server = PollingSocketServer(socket_path=temp_socket_path)
        result = server.start()
        assert result is False
        os.unlink(temp_socket_path)

    def test_server_start_removes_stale_socket(self, temp_socket_path):
        """start() removes stale socket file from crashed process."""
        from socket_server import PollingSocketServer

        Path(temp_socket_path).touch()
        server = PollingSocketServer(socket_path=temp_socket_path)
        result = server.start()
        assert result is True
        server.stop()

    def test_server_start_fails_if_in_use(self, temp_socket_path):
        """start() fails if socket already in use."""
        from socket_server import PollingSocketServer

        server1 = PollingSocketServer(socket_path=temp_socket_path)
        server1.start()

        server2 = PollingSocketServer(socket_path=temp_socket_path)
        result = server2.start()
        assert result is False

        server1.stop()

    def test_server_start_fails_missing_directory(self):
        """start() fails gracefully if directory doesn't exist."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path="/nonexistent/dir/socket.sock")
        result = server.start()
        assert result is False

    def test_server_double_start(self, temp_socket_path):
        """Second start() on running server returns True (idempotent)."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        assert server.start() is True
        assert server.start() is True
        server.stop()


class TestServerStop:
    """Tests for server stop behavior."""

    def test_server_stop_removes_socket(self, temp_socket_path):
        """stop() removes socket file."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()
        server.stop()
        assert not os.path.exists(temp_socket_path)

    def test_server_stop_closes_all_clients(self, temp_socket_path):
        """stop() closes all client connections."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(temp_socket_path)
        server.check_once()

        server.stop()

        data = sock.recv(1024)
        assert data == b""
        sock.close()

    def test_server_double_stop(self, temp_socket_path):
        """stop() is idempotent - safe to call multiple times."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()
        server.stop()
        server.stop()
        server.stop()


# =============================================================================
# Section 3: Server Command Processing Tests
# =============================================================================

class TestServerCheckOnce:
    """Tests for server command processing."""

    def test_check_once_returns_none_when_no_command(self, temp_socket_path):
        """check_once() returns None when no command pending."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()
        result = server.check_once()
        assert result is None
        server.stop()

    def test_check_once_returns_command_dict(self, temp_socket_path):
        """check_once() returns dict when command received."""
        from socket_server import PollingSocketServer
        from tests.conftest import send_raw_command

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        sock = send_raw_command(
            temp_socket_path,
            b'{"command": "pause", "args": {}, "request_id": "test-123"}'
        )

        result = server.check_once()
        assert result is not None
        assert result["action"] == "pause"
        assert result["request_id"] == "test-123"
        sock.close()
        server.stop()

    def test_check_once_handles_status_internally(self, temp_socket_path, mock_status_provider):
        """check_once() handles status command without returning to caller."""
        from socket_server import PollingSocketServer
        from tests.conftest import send_raw_command, recv_response

        server = PollingSocketServer(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        server.start()

        sock = send_raw_command(
            temp_socket_path,
            b'{"command": "status", "args": {}, "request_id": "test-123"}'
        )

        result = server.check_once()
        assert result is None

        server.check_once()

        response = recv_response(sock)
        assert response["success"] is True
        assert response["request_id"] == "test-123"
        sock.close()
        server.stop()

    def test_check_once_sends_response(self, temp_socket_path):
        """check_once() sends ACK response for action commands."""
        from socket_server import PollingSocketServer
        from tests.conftest import send_raw_command, recv_response

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        sock = send_raw_command(
            temp_socket_path,
            b'{"command": "pause", "args": {}, "request_id": "test-123"}'
        )

        server.check_once()
        server.check_once()

        response = recv_response(sock)
        assert response["request_id"] == "test-123"
        assert response["success"] is True
        sock.close()
        server.stop()

    def test_check_once_handles_pipelined_commands(self, temp_socket_path):
        """Server handles multiple commands in single recv()."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        cmd1 = b'{"command": "pause", "args": {}, "request_id": "req-1"}'
        cmd2 = b'{"command": "resume", "args": {}, "request_id": "req-2"}'

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(temp_socket_path)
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
        server.stop()


# =============================================================================
# Section 4: Server Limits Tests
# =============================================================================

class TestServerLimits:
    """Tests for server resource limits."""

    def test_server_rejects_excess_clients(self, temp_socket_path):
        """Server rejects connections beyond MAX_CLIENTS."""
        from socket_server import PollingSocketServer, MAX_CLIENTS

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        sockets = []
        for i in range(MAX_CLIENTS + 1):
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.connect(temp_socket_path)
            sockets.append(sock)
            server.check_once()

        assert server.stats['connections_rejected'] >= 1

        for sock in sockets:
            sock.close()
        server.stop()

    def test_server_disconnects_idle_clients(self, temp_socket_path, monkeypatch):
        """Server disconnects clients idle > IDLE_TIMEOUT."""
        from socket_server import PollingSocketServer

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(temp_socket_path)
        server.check_once()

        original_monotonic = time.monotonic
        frozen_time = [original_monotonic()]
        def mock_monotonic():
            return frozen_time[0]
        monkeypatch.setattr(time, 'monotonic', mock_monotonic)

        frozen_time[0] += 60
        server.check_once()

        assert server.stats['connections_closed'] >= 1
        sock.close()
        server.stop()

    def test_server_handles_eintr(self, temp_socket_path, monkeypatch):
        """Server recovers from EINTR during select."""
        from socket_server import PollingSocketServer
        import select

        server = PollingSocketServer(socket_path=temp_socket_path)
        server.start()

        original_select = select.select
        call_count = [0]

        def mock_select(*args, **kwargs):
            call_count[0] += 1
            if call_count[0] == 1:
                raise OSError(errno.EINTR, "Interrupted")
            return original_select(*args, **kwargs)

        monkeypatch.setattr(select, 'select', mock_select)

        server.check_once()
        assert call_count[0] >= 2
        server.stop()
