"""
Integration tests for full client-server communication.

These tests verify end-to-end behavior of the Unix Domain Socket IPC system.
"""
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest


# =============================================================================
# Section 1: End-to-End Communication Tests
# =============================================================================

class TestEndToEndCommunication:
    """Tests for complete client-server communication."""

    def test_pause_resume_cycle(self, server_with_polling):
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

    def test_command_ordering_preserved(self, server_with_polling):
        """Commands are processed in order received."""
        server, client, commands = server_with_polling

        for action in ["pause", "resume", "skip", "stop"]:
            getattr(client, action)()
            time.sleep(0.05)

        time.sleep(0.3)

        actions = [c["action"] for c in commands]
        assert actions == ["pause", "resume", "skip", "stop"]

    def test_multiple_clients_concurrent(self, temp_socket_path, mock_status_provider):
        """Multiple clients can send commands concurrently."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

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

    def test_all_command_types(self, server_with_polling):
        """All command types work correctly."""
        server, client, commands = server_with_polling

        # Test each command
        assert client.pause().success is True
        assert client.resume().success is True
        assert client.skip().success is True
        assert client.stop().success is True
        assert client.quit().success is True
        assert client.start(batch_size=10).success is True

        time.sleep(0.3)

        actions = [c["action"] for c in commands]
        assert "pause" in actions
        assert "resume" in actions
        assert "skip" in actions
        assert "stop" in actions
        assert "quit" in actions
        assert "start" in actions

    def test_status_returns_correct_data(self, server_with_polling):
        """Status command returns provider data."""
        server, client, commands = server_with_polling

        result = client.get_status()

        assert result.success is True
        assert result.data["state"] == "test"
        assert result.data["browser_launched"] is True
        assert result.data["current_video"] == "test_video.mp4"


# =============================================================================
# Section 2: Error Recovery Tests
# =============================================================================

class TestErrorRecovery:
    """Tests for error recovery scenarios."""

    def test_client_handles_server_restart(self, temp_socket_path, mock_status_provider):
        """Client handles server restart gracefully."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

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

    def test_client_recovers_after_timeout(self, temp_socket_path, mock_status_provider):
        """Client can send new commands after a timeout."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

        server = PollingSocketServer(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        server.start()

        client = UploadControlClient(
            socket_path=temp_socket_path,
            operation_timeout=0.1
        )

        # First command times out (no polling)
        r1 = client.get_status()
        assert r1.is_timeout is True

        # Start polling
        stop_event = threading.Event()

        def poll():
            while not stop_event.is_set():
                server.check_once()
                time.sleep(0.01)

        thread = threading.Thread(target=poll, daemon=True)
        thread.start()

        # Now commands work
        client2 = UploadControlClient(socket_path=temp_socket_path)
        r2 = client2.pause()
        assert r2.success is True

        stop_event.set()
        thread.join(timeout=2.0)
        server.stop()

    def test_server_handles_client_disconnect(self, temp_socket_path, mock_status_provider):
        """Server handles abrupt client disconnection."""
        from socket_server import PollingSocketServer
        import socket
        import struct

        server = PollingSocketServer(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        server.start()

        # Connect and disconnect without sending
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(temp_socket_path)
        server.check_once()  # Accept connection
        sock.close()  # Abrupt close

        # Server should handle gracefully
        server.check_once()  # Process disconnect

        # Server should still work
        assert server.check_once() is None  # No command pending

        server.stop()


# =============================================================================
# Section 3: Stress Tests
# =============================================================================

class TestStress:
    """Stress tests for load handling."""

    @pytest.mark.slow
    def test_rapid_commands_concurrent(self, temp_socket_path, mock_status_provider):
        """Rapid concurrent command sending from limited concurrent clients."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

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
                time.sleep(0.002)

        thread = threading.Thread(target=poll, daemon=True)
        thread.start()

        # Send 3 batches of 3 concurrent clients (well under MAX_CLIENTS=10)
        num_batches = 3
        per_batch = 3

        def send_pause(i):
            c = UploadControlClient(socket_path=temp_socket_path)
            return c.pause(reason=f"Test {i}")

        for batch in range(num_batches):
            with ThreadPoolExecutor(max_workers=per_batch) as executor:
                start_idx = batch * per_batch
                results = list(executor.map(send_pause, range(start_idx, start_idx + per_batch)))
                # Verify all succeeded
                for r in results:
                    assert r.success is True
            time.sleep(0.2)  # Let connections close and server cleanup

        time.sleep(0.5)
        stop_event.set()
        thread.join(timeout=2.0)

        # All commands received
        expected = num_batches * per_batch
        assert len(commands) == expected

        server.stop()

    @pytest.mark.slow
    def test_sequential_commands_no_loss(self, temp_socket_path, mock_status_provider):
        """Sequential commands are all received."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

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
                time.sleep(0.002)  # Fast polling

        thread = threading.Thread(target=poll, daemon=True)
        thread.start()

        # Send 10 sequential commands (well under MAX_CLIENTS)
        num_commands = 10
        for i in range(num_commands):
            client = UploadControlClient(socket_path=temp_socket_path)
            result = client.pause(reason=f"Test {i}")
            assert result.success is True, f"Command {i} failed: {result.error}"
            time.sleep(0.05)  # Let server process and cleanup

        time.sleep(0.5)
        stop_event.set()
        thread.join(timeout=2.0)

        assert len(commands) == num_commands

        server.stop()

    def test_large_reason_string(self, server_with_polling):
        """Large but valid reason strings are handled."""
        server, client, commands = server_with_polling

        large_reason = "x" * 500  # Under 1000 char limit
        result = client.pause(reason=large_reason)

        time.sleep(0.2)

        assert result.success is True
        assert len(commands) == 1
        assert commands[0]["reason"] == large_reason


# =============================================================================
# Section 4: Protocol Edge Cases
# =============================================================================

class TestProtocolEdgeCases:
    """Tests for protocol edge cases in integration context."""

    def test_request_id_matches_response(self, server_with_polling):
        """Response request_id matches the request."""
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        # The client validates request_id internally
        # A successful result means they matched
        result = client.pause()
        assert result.success is True

    def test_concurrent_status_queries(self, temp_socket_path, mock_status_provider):
        """Concurrent status queries all return correctly."""
        from socket_server import PollingSocketServer
        from socket_client import UploadControlClient

        server = PollingSocketServer(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        server.start()

        stop_event = threading.Event()

        def poll():
            while not stop_event.is_set():
                server.check_once()
                time.sleep(0.01)

        thread = threading.Thread(target=poll, daemon=True)
        thread.start()

        def get_status(i):
            c = UploadControlClient(socket_path=temp_socket_path)
            return c.get_status()

        with ThreadPoolExecutor(max_workers=5) as executor:
            results = list(executor.map(get_status, range(10)))

        stop_event.set()
        thread.join(timeout=2.0)

        # All should succeed with correct data
        for result in results:
            assert result.success is True
            assert result.data["state"] == "test"

        server.stop()
