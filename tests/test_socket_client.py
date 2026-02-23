"""
Tests for socket_client.py - Unix Domain Socket client implementation.

TDD Phase: RED - All tests should fail initially (module doesn't exist).
"""
import time
from pathlib import Path

import pytest


# =============================================================================
# Section 1: Client Creation Tests
# =============================================================================

class TestClientCreation:
    """Tests for client instantiation and configuration."""

    def test_client_accepts_custom_timeouts(self):
        """Client accepts custom timeout values."""
        from socket_client import UploadControlClient

        client = UploadControlClient(
            socket_path="/tmp/test.sock",
            connect_timeout=5.0,
            operation_timeout=30.0
        )
        assert client.connect_timeout == 5.0
        assert client.operation_timeout == 30.0

    def test_client_rejects_invalid_timeouts(self):
        """Client rejects non-positive timeouts."""
        from socket_client import UploadControlClient

        with pytest.raises(ValueError):
            UploadControlClient(socket_path="/tmp/test.sock", connect_timeout=0)
        with pytest.raises(ValueError):
            UploadControlClient(socket_path="/tmp/test.sock", operation_timeout=-1)

    def test_client_uses_default_socket_path(self):
        """Client uses protocol's default socket path if not specified."""
        from socket_client import UploadControlClient
        from socket_protocol import SOCKET_PATH

        client = UploadControlClient()
        assert client.socket_path == SOCKET_PATH


# =============================================================================
# Section 2: Client Error Handling Tests
# =============================================================================

class TestClientErrorHandling:
    """Tests for client error handling."""

    def test_client_returns_error_when_socket_missing(self):
        """Client returns connection error when socket doesn't exist."""
        from socket_client import UploadControlClient

        client = UploadControlClient(socket_path="/tmp/nonexistent_socket_path.sock")
        result = client.pause()
        assert result.success is False
        assert result.is_connection_error is True

    def test_client_returns_error_when_server_not_responding(self, temp_socket_path):
        """Client returns connection error when nothing listening."""
        from socket_client import UploadControlClient

        Path(temp_socket_path).touch()
        client = UploadControlClient(socket_path=temp_socket_path)
        result = client.pause()
        assert result.success is False
        assert result.is_connection_error is True

    def test_client_connect_timeout_honored(self, temp_socket_path):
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

    def test_client_operation_timeout_honored(self, server):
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


# =============================================================================
# Section 3: Client Commands Tests
# =============================================================================

class TestClientCommands:
    """Tests for client command methods."""

    def test_client_pause_sends_command(self, server_with_polling):
        """pause() sends pause command and receives ACK."""
        server, client, commands = server_with_polling

        result = client.pause()
        time.sleep(0.1)

        assert result.success is True
        assert len(commands) >= 1
        assert commands[0]["action"] == "pause"

    def test_client_pause_with_reason(self, server_with_polling):
        """pause(reason=...) includes reason in args."""
        server, client, commands = server_with_polling

        client.pause(reason="Testing")
        time.sleep(0.1)

        assert commands[0]["reason"] == "Testing"

    def test_client_resume_sends_command(self, server_with_polling):
        """resume() sends resume command."""
        server, client, commands = server_with_polling

        result = client.resume()
        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "resume"

    def test_client_skip_sends_command(self, server_with_polling):
        """skip() sends skip command."""
        server, client, commands = server_with_polling

        result = client.skip()
        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "skip"

    def test_client_stop_sends_command(self, server_with_polling):
        """stop() sends stop command."""
        server, client, commands = server_with_polling

        result = client.stop()
        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "stop"

    def test_client_quit_sends_command(self, server_with_polling):
        """quit() sends quit command."""
        server, client, commands = server_with_polling

        result = client.quit()
        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "quit"

    def test_client_start_sends_command_with_args(self, server_with_polling):
        """start() sends start command with batch_size and spread_hours."""
        server, client, commands = server_with_polling

        result = client.start(batch_size=20, spread_hours=2.5)
        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "start"
        assert commands[0]["batch_size"] == 20
        assert commands[0]["spread_hours"] == 2.5

    def test_client_get_status_returns_data(self, server_with_polling):
        """get_status() returns status data from server."""
        server, client, commands = server_with_polling

        result = client.get_status()

        assert result.success is True
        assert "state" in result.data


# =============================================================================
# Section 4: Client Socket Cleanup Tests
# =============================================================================

class TestClientSocketCleanup:
    """Tests for client socket resource cleanup."""

    def test_client_closes_socket_on_success(self, server_with_polling, monkeypatch):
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

    def test_client_closes_socket_on_connection_refused(self, temp_socket_path, monkeypatch):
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

    def test_client_closes_socket_on_timeout(self, server, monkeypatch):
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


# =============================================================================
# Section 5: Client is_server_running Tests
# =============================================================================

class TestClientIsServerRunning:
    """Tests for is_server_running() method."""

    def test_is_server_running_true_when_running(self, server, client):
        """is_server_running() returns True when server running."""
        assert client.is_server_running(verify=True) is True

    def test_is_server_running_false_when_not_running(self):
        """is_server_running() returns False when server not running."""
        from socket_client import UploadControlClient

        client = UploadControlClient(socket_path="/tmp/nonexistent_server.sock")
        assert client.is_server_running(verify=True) is False

    def test_is_server_running_fast_check_only_file(self, temp_socket_path):
        """is_server_running(verify=False) only checks file existence."""
        from socket_client import UploadControlClient

        Path(temp_socket_path).touch()
        client = UploadControlClient(socket_path=temp_socket_path)
        assert client.is_server_running(verify=False) is True
        assert client.is_server_running(verify=True) is False
