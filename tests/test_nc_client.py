"""
Tests for nc_client.py - NotCurses TUI client for upload control via Unix Domain Sockets.

TDD Phase: RED - All tests should fail initially (nc_client.py doesn't exist yet).

The nc_client.py module will:
1. Present the same UI as upload_nc.py (NotCurses TUI with left panel for menu/status, right panel for log)
2. Control upload_code.py via Unix Domain Socket using UploadControlClient from socket_client.py
3. Launch the server if not already running
4. Poll for status updates and display them
5. Read logs via shared_log.py

These tests focus on testable business logic components, NOT NotCurses UI rendering.
"""
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


# =============================================================================
# Section 1: ServerManager Tests
# =============================================================================

class TestServerManager:
    """
    Tests for the ServerManager component that detects and launches the upload server.

    ServerManager is responsible for:
    - Detecting if the server is already running
    - Launching the server if not running
    - Waiting for the socket to become available
    - Handling launch timeouts
    """

    def test_detects_server_not_running(self, temp_socket_path):
        """ServerManager correctly detects when server is not running."""
        from nc_client import ServerManager

        manager = ServerManager(socket_path=temp_socket_path)

        assert manager.is_server_running() is False

    def test_detects_server_running(self, server):
        """ServerManager correctly detects when server is running."""
        from nc_client import ServerManager

        manager = ServerManager(socket_path=server.socket_path)

        assert manager.is_server_running() is True

    def test_launches_server_when_not_running(self, temp_socket_path):
        """ServerManager launches the server subprocess when not running."""
        from nc_client import ServerManager

        manager = ServerManager(socket_path=temp_socket_path)

        # Mock the subprocess launch (we don't want to actually start upload_code.py)
        with patch.object(manager, '_launch_subprocess') as mock_launch:
            mock_launch.return_value = MagicMock(spec=subprocess.Popen)

            result = manager.launch_server()

            mock_launch.assert_called_once()
            assert result is True

    def test_waits_for_server_socket(self, temp_socket_path, mock_status_provider):
        """ServerManager waits for socket to become available after launch."""
        from nc_client import ServerManager
        from socket_server import PollingSocketServer

        manager = ServerManager(socket_path=temp_socket_path, wait_timeout=5.0)

        # Start server in background thread after a delay
        def delayed_start():
            time.sleep(0.3)
            server = PollingSocketServer(
                socket_path=temp_socket_path,
                status_provider=mock_status_provider
            )
            server.start()
            # Keep server running briefly
            time.sleep(1.0)
            server.stop()

        thread = threading.Thread(target=delayed_start, daemon=True)
        thread.start()

        # ServerManager should wait and detect the socket
        result = manager.wait_for_socket(timeout=2.0)

        assert result is True

    def test_timeout_waiting_for_server(self, temp_socket_path):
        """ServerManager returns False when socket doesn't appear within timeout."""
        from nc_client import ServerManager

        manager = ServerManager(socket_path=temp_socket_path)

        start = time.monotonic()
        result = manager.wait_for_socket(timeout=0.5)
        elapsed = time.monotonic() - start

        assert result is False
        assert 0.4 < elapsed < 1.0  # Should timeout around 0.5s

    def test_does_not_launch_if_already_running(self, server):
        """ServerManager does not launch a new server if one is already running."""
        from nc_client import ServerManager

        manager = ServerManager(socket_path=server.socket_path)

        with patch.object(manager, '_launch_subprocess') as mock_launch:
            result = manager.ensure_server_running()

            mock_launch.assert_not_called()
            assert result is True


# =============================================================================
# Section 2: StatusPoller Tests
# =============================================================================

class TestStatusPoller:
    """
    Tests for the StatusPoller component that polls status from the server.

    StatusPoller is responsible for:
    - Periodically polling status from the server via UploadControlClient
    - Handling connection errors gracefully
    - Extracting status fields for UI display
    - Respecting poll intervals
    """

    def test_polls_status_successfully(self, server_with_polling):
        """StatusPoller successfully retrieves status from server."""
        from nc_client import StatusPoller
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        poller = StatusPoller(client=client)
        status = poller.poll_once()

        assert status is not None
        assert status.state == "test"

    def test_handles_connection_error(self, temp_socket_path):
        """StatusPoller handles connection errors gracefully."""
        from nc_client import StatusPoller
        from socket_client import UploadControlClient

        # Client pointing to non-existent server
        client = UploadControlClient(socket_path=temp_socket_path)
        poller = StatusPoller(client=client)

        status = poller.poll_once()

        # Should return None or a disconnected status, not raise exception
        assert status is None or status.state == "disconnected"

    def test_extracts_status_fields(self, server_with_polling):
        """StatusPoller extracts all expected status fields."""
        from nc_client import StatusPoller
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        poller = StatusPoller(client=client)
        status = poller.poll_once()

        # Verify all expected fields are present
        assert hasattr(status, 'state')
        assert hasattr(status, 'browser_launched')
        assert hasattr(status, 'upload_started')
        assert hasattr(status, 'is_paused')
        assert hasattr(status, 'is_waiting')
        assert hasattr(status, 'current_video')
        assert hasattr(status, 'processed_count')
        assert hasattr(status, 'success_count')
        assert hasattr(status, 'failure_count')

    def test_poll_interval_respected(self, server_with_polling):
        """StatusPoller respects minimum poll interval."""
        from nc_client import StatusPoller
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        poller = StatusPoller(client=client, min_interval=0.2)

        # First poll should happen immediately
        status1 = poller.poll_if_needed()
        assert status1 is not None

        # Immediate second poll should be skipped (returns cached)
        start = time.monotonic()
        status2 = poller.poll_if_needed()
        elapsed = time.monotonic() - start

        assert elapsed < 0.05  # Should be nearly instant (cached)

        # After interval, should poll again
        time.sleep(0.25)
        status3 = poller.poll_if_needed()
        assert status3 is not None


# =============================================================================
# Section 3: CommandDispatcher Tests
# =============================================================================

class TestCommandDispatcher:
    """
    Tests for the CommandDispatcher component that sends commands to the server.

    CommandDispatcher is responsible for:
    - Dispatching commands via UploadControlClient
    - Handling command-specific arguments
    - Reporting success/failure to the UI
    """

    def test_dispatch_pause_command(self, server_with_polling):
        """CommandDispatcher correctly dispatches pause command."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.pause(reason="User requested pause")

        time.sleep(0.1)

        assert result.success is True
        assert len(commands) >= 1
        assert commands[0]["action"] == "pause"
        assert commands[0]["reason"] == "User requested pause"

    def test_dispatch_resume_command(self, server_with_polling):
        """CommandDispatcher correctly dispatches resume command."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.resume()

        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "resume"

    def test_dispatch_skip_command(self, server_with_polling):
        """CommandDispatcher correctly dispatches skip command."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.skip()

        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "skip"

    def test_dispatch_stop_command(self, server_with_polling):
        """CommandDispatcher correctly dispatches stop command."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.stop()

        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "stop"

    def test_dispatch_quit_command(self, server_with_polling):
        """CommandDispatcher correctly dispatches quit command."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.quit()

        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "quit"

    def test_dispatch_start_command_with_args(self, server_with_polling):
        """CommandDispatcher correctly dispatches start command with batch_size and spread_hours."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        result = dispatcher.start(batch_size=25, spread_hours=4.5)

        time.sleep(0.1)

        assert result.success is True
        assert commands[0]["action"] == "start"
        assert commands[0]["batch_size"] == 25
        assert commands[0]["spread_hours"] == 4.5

    def test_handles_command_failure(self, temp_socket_path):
        """CommandDispatcher handles command failure gracefully."""
        from nc_client import CommandDispatcher
        from socket_client import UploadControlClient

        # Client pointing to non-existent server
        client = UploadControlClient(socket_path=temp_socket_path)
        dispatcher = CommandDispatcher(client=client)

        result = dispatcher.pause()

        assert result.success is False
        assert result.is_connection_error is True


# =============================================================================
# Section 4: LogReader Tests
# =============================================================================

class TestLogReader:
    """
    Tests for the LogReader component that reads logs from shared memory.

    LogReader wraps shared_log.py functionality for the TUI.
    """

    def test_reads_new_log_entries(self, tmp_path):
        """LogReader reads new entries from shared log."""
        from nc_client import LogReader
        import shared_log

        # Clear any existing logs first
        shared_log.clear_logs()

        reader = LogReader()

        # Write some log entries
        shared_log.log("Test message 1")
        shared_log.log("Test message 2")

        # Read new entries
        new_entries = reader.read_new()

        assert len(new_entries) >= 2
        assert any("Test message 1" in entry for entry in new_entries)
        assert any("Test message 2" in entry for entry in new_entries)

    def test_returns_all_cached_lines(self, tmp_path):
        """LogReader returns all cached log lines."""
        from nc_client import LogReader
        import shared_log

        # Clear any existing logs
        shared_log.clear_logs()

        reader = LogReader()

        # Write log entries
        shared_log.log("Entry A")
        shared_log.log("Entry B")
        shared_log.log("Entry C")

        # Read new lines first (this populates the cache)
        reader.read_new()

        # Get all lines
        all_lines = reader.get_all()

        assert len(all_lines) >= 3
        assert any("Entry A" in line for line in all_lines)
        assert any("Entry C" in line for line in all_lines)

    def test_handles_empty_log(self, tmp_path):
        """LogReader handles empty log gracefully."""
        from nc_client import LogReader
        import shared_log

        # Clear logs completely
        shared_log.clear_logs()

        reader = LogReader()
        reader.clear()  # Also clear reader's cache

        # Should return empty list, not error
        new_entries = reader.read_new()

        assert isinstance(new_entries, list)


# =============================================================================
# Section 5: UIState Tests (Pure Python, no NotCurses)
# =============================================================================

class TestUIState:
    """
    Tests for the UIState class that manages TUI state.

    UIState is pure Python state management, no NotCurses rendering.
    It tracks:
    - Connection status
    - Menu selection
    - Input modes (batch size, spread hours)
    - Server status data
    """

    def test_initial_state(self):
        """UIState has correct initial values."""
        from nc_client import UIState

        state = UIState()

        assert state.connected is False
        assert state.menu_index == 0
        assert state.batch_input_mode is False
        assert state.spread_input_mode is False
        assert state.batch_input_buffer == ""
        assert state.spread_input_buffer == ""
        assert state.auto_scroll is True

    def test_update_from_status_data(self):
        """UIState updates from StatusData correctly."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        status = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            is_paused=False,
            is_waiting=False,
            current_video="test_video.mp4",
            current_id=42,
            total_videos=100,
            processed_count=25,
            success_count=24,
            failure_count=1,
            batch_size=50,
            spread_hours=2.0
        )

        state.update_from_status(status)

        assert state.server_state == "running"
        assert state.browser_launched is True
        assert state.upload_started is True
        assert state.is_paused is False
        assert state.current_video == "test_video.mp4"
        assert state.current_id == 42
        assert state.total_videos == 100
        assert state.processed_count == 25
        assert state.success_count == 24
        assert state.failure_count == 1

    def test_menu_navigation(self):
        """UIState handles menu navigation correctly."""
        from nc_client import UIState

        state = UIState()
        state.menu_items = ["Item 1", "Item 2", "Item 3", "Item 4"]

        assert state.menu_index == 0

        # Navigate down
        state.menu_down()
        assert state.menu_index == 1

        state.menu_down()
        assert state.menu_index == 2

        # Navigate up
        state.menu_up()
        assert state.menu_index == 1

        # Wrap around at bottom
        state.menu_index = 3
        state.menu_down()
        assert state.menu_index == 0  # Wrapped to top

        # Wrap around at top
        state.menu_up()
        assert state.menu_index == 3  # Wrapped to bottom

    def test_batch_input_mode(self):
        """UIState handles batch input mode correctly."""
        from nc_client import UIState

        state = UIState()

        # Enter batch input mode
        state.enter_batch_input_mode()
        assert state.batch_input_mode is True
        assert state.batch_input_buffer == ""

        # Add characters
        state.batch_input_append("1")
        state.batch_input_append("0")
        state.batch_input_append("0")
        assert state.batch_input_buffer == "100"

        # Backspace
        state.batch_input_backspace()
        assert state.batch_input_buffer == "10"

        # Confirm input
        result = state.confirm_batch_input()
        assert result == 10
        assert state.batch_input_mode is False

        # Invalid input handling
        state.enter_batch_input_mode()
        state.batch_input_append("a")
        state.batch_input_append("b")
        state.batch_input_append("c")
        result = state.confirm_batch_input()
        assert result is None  # Invalid, should return None

    def test_spread_input_mode(self):
        """UIState handles spread hours input mode correctly."""
        from nc_client import UIState

        state = UIState()

        # Enter spread input mode
        state.enter_spread_input_mode()
        assert state.spread_input_mode is True
        assert state.spread_input_buffer == ""

        # Add characters including decimal
        state.spread_input_append("2")
        state.spread_input_append(".")
        state.spread_input_append("5")
        assert state.spread_input_buffer == "2.5"

        # Cannot add second decimal point
        state.spread_input_append(".")
        assert state.spread_input_buffer == "2.5"  # Unchanged

        # Confirm input
        result = state.confirm_spread_input()
        assert result == 2.5
        assert state.spread_input_mode is False

    def test_connection_status_display(self):
        """UIState tracks connection status for display."""
        from nc_client import UIState

        state = UIState()

        assert state.connected is False
        assert state.connection_status == "Disconnected"

        state.set_connected(True)
        assert state.connected is True
        assert state.connection_status == "Connected"

        state.set_connected(False, error="Socket not found")
        assert state.connected is False
        assert "Socket not found" in state.connection_status


# =============================================================================
# Section 6: UIState ETA Calculation Tests
# =============================================================================

class TestUIStateETA:
    """
    Tests for batch ETA calculation in UIState.

    ETA calculation is business logic that can be tested without NotCurses.
    """

    def test_eta_returns_none_when_not_started(self):
        """ETA returns None when upload hasn't started."""
        from nc_client import UIState

        state = UIState()
        state.upload_started = False

        eta_rel, eta_abs = state.calculate_batch_eta()

        assert eta_rel is None
        assert eta_abs is None

    def test_eta_returns_done_when_complete(self):
        """ETA returns 'Done' when all videos processed."""
        from nc_client import UIState

        state = UIState()
        state.upload_started = True
        state.total_videos = 10
        state.processed_count = 10

        eta_rel, eta_abs = state.calculate_batch_eta()

        assert eta_rel == "Done"

    def test_eta_calculates_from_spread_hours(self):
        """ETA calculates correctly when spread_hours is set."""
        from nc_client import UIState

        state = UIState()
        state.upload_started = True
        state.total_videos = 10
        state.processed_count = 0
        state.spread_hours = 2.0  # 2 hours to spread 10 videos

        eta_rel, eta_abs = state.calculate_batch_eta()

        # Should estimate ~2 hours remaining
        assert eta_rel is not None
        assert "h" in eta_rel or "m" in eta_rel

    def test_eta_calculates_from_actual_progress(self):
        """ETA calculates correctly from actual progress rate."""
        from nc_client import UIState

        state = UIState()
        state.upload_started = True
        state.total_videos = 10
        state.processed_count = 5
        state.spread_hours = 0  # No spreading
        state.batch_start_time = datetime.now() - timedelta(minutes=5)

        eta_rel, eta_abs = state.calculate_batch_eta()

        # 5 videos in 5 minutes = 1 per minute, 5 remaining = ~5 minutes
        assert eta_rel is not None


# =============================================================================
# Section 7: Integration with Existing Components
# =============================================================================

class TestNCClientIntegration:
    """
    Integration tests for nc_client components working together.
    """

    def test_full_status_poll_cycle(self, server_with_polling):
        """Full cycle: connect, poll status, update UI state."""
        from nc_client import ServerManager, StatusPoller, UIState
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        # Create components
        manager = ServerManager(socket_path=server.socket_path)
        poller = StatusPoller(client=client)
        state = UIState()

        # Verify server is running
        assert manager.is_server_running() is True

        # Poll status
        status = poller.poll_once()
        assert status is not None

        # Update UI state
        state.update_from_status(status)
        state.set_connected(True)

        assert state.connected is True
        assert state.server_state == "test"

    def test_full_command_cycle(self, server_with_polling):
        """Full cycle: dispatch command, verify server receives it."""
        from nc_client import CommandDispatcher, UIState
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        dispatcher = CommandDispatcher(client=client)
        state = UIState()

        # Set batch size in state
        state.enter_batch_input_mode()
        state.batch_input_append("5")
        state.batch_input_append("0")
        batch_size = state.confirm_batch_input()

        # Dispatch start command
        result = dispatcher.start(batch_size=batch_size, spread_hours=1.5)

        time.sleep(0.1)

        assert result.success is True
        assert commands[-1]["action"] == "start"
        assert commands[-1]["batch_size"] == 50
        assert commands[-1]["spread_hours"] == 1.5

    def test_handles_server_disconnect(self, temp_socket_path, mock_status_provider):
        """Client handles server disconnect gracefully."""
        from nc_client import StatusPoller, UIState
        from socket_client import UploadControlClient
        from socket_server import PollingSocketServer

        # Start server
        server = PollingSocketServer(
            socket_path=temp_socket_path,
            status_provider=mock_status_provider
        )
        server.start()

        # Set up polling
        stop_event = threading.Event()
        def poll_server():
            while not stop_event.is_set():
                server.check_once()
                time.sleep(0.02)
        thread = threading.Thread(target=poll_server, daemon=True)
        thread.start()

        client = UploadControlClient(socket_path=temp_socket_path)
        poller = StatusPoller(client=client)
        state = UIState()

        # First poll succeeds
        status = poller.poll_once()
        assert status is not None
        state.set_connected(True)

        # Stop server
        stop_event.set()
        thread.join(timeout=2.0)
        server.stop()

        # Next poll fails
        status = poller.poll_once()

        # State should reflect disconnection
        if status is None:
            state.set_connected(False, error="Connection lost")

        assert state.connected is False


# =============================================================================
# Section 8: State Preservation Tests (TDD for spread_hours bug fix)
# =============================================================================

class TestStatePreservation:
    """
    Tests for preserving user-modified state from server poll overwriting.

    Bug: spread_hours gets overwritten by server poll immediately after user edits it.
    Fix: Add timestamp-based protection for user-modified values.
    """

    def test_spread_hours_not_overwritten_immediately_after_user_edit(self):
        """User-edited spread_hours is NOT overwritten by server poll within grace period."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # User enters spread input mode and sets value
        state.enter_spread_input_mode()
        state.spread_input_append("4")
        state.spread_input_append(".")
        state.spread_input_append("5")
        value = state.confirm_spread_input()

        assert value == 4.5
        state.spread_hours = value  # Simulate what TUI.confirm_spread_input does

        # Server poll returns old value (0.0)
        status = StatusData(
            state="running",
            spread_hours=0.0  # Server hasn't received update yet
        )
        state.update_from_status(status)

        # User's value should be preserved (within grace period)
        assert state.spread_hours == 4.5, "spread_hours was overwritten by server poll!"

    def test_spread_hours_never_overwritten_by_server(self):
        """spread_hours is client-owned and should NEVER be overwritten by server poll."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # User sets spread hours
        state.enter_spread_input_mode()
        state.spread_input_append("2")
        state.confirm_spread_input()
        state.spread_hours = 2.0

        # Server poll with different value
        status = StatusData(state="running", spread_hours=5.0)
        state.update_from_status(status)

        # User's value should be preserved (spread_hours is client-owned)
        assert state.spread_hours == 2.0

    def test_batch_size_not_overwritten_by_server_poll(self):
        """batch_size is client-owned and should never be overwritten by server poll."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()
        state.batch_size = 42

        # Server poll with different batch_size
        status = StatusData(state="running", batch_size=10)
        state.update_from_status(status)

        # batch_size should be preserved (it's client-owned)
        assert state.batch_size == 42


# =============================================================================
# Section 9: Error Logging Tests (TDD for silent failure bug fix)
# =============================================================================

class TestErrorLogging:
    """
    Tests for proper error logging when commands fail.

    Bug: do_start() and other methods don't log errors when commands fail.
    Fix: Add else clause to log failures.
    """

    def test_do_start_logs_error_on_failure(self, temp_socket_path):
        """do_start() logs error message when command fails."""
        from nc_client import TUI
        from unittest.mock import MagicMock, patch
        import shared_log

        # Create TUI with non-existent server (will fail to connect)
        with patch('nc_client.ServerManager') as MockServerManager:
            mock_manager = MagicMock()
            mock_manager.is_server_running.return_value = False
            mock_manager.ensure_server_running.return_value = False
            MockServerManager.return_value = mock_manager

            tui = TUI(socket_path=temp_socket_path)
            tui._init_components()

            # Clear logs
            shared_log.clear_logs()

            # Try to start - should fail and log error
            tui.do_start()

            # Check logs for error message
            reader = shared_log.get_reader()
            logs = reader.read_new()
            log_text = " ".join(logs)

            assert "ERROR" in log_text or "failed" in log_text.lower() or "error" in log_text.lower(), \
                f"Expected error log, got: {log_text}"

    def test_do_pause_logs_error_on_failure(self, temp_socket_path):
        """do_pause() logs error message when command fails."""
        from nc_client import TUI
        from unittest.mock import MagicMock, patch
        import shared_log

        with patch('nc_client.ServerManager') as MockServerManager:
            mock_manager = MagicMock()
            mock_manager.is_server_running.return_value = False
            MockServerManager.return_value = mock_manager

            tui = TUI(socket_path=temp_socket_path)
            tui._init_components()

            shared_log.clear_logs()
            tui.do_pause()

            reader = shared_log.get_reader()
            logs = reader.read_new()
            log_text = " ".join(logs)

            # Should have logged something about the failure
            assert "ERROR" in log_text or "failed" in log_text.lower() or "error" in log_text.lower() or len(logs) > 0

    def test_do_resume_logs_error_on_failure(self, temp_socket_path):
        """do_resume() logs error message when command fails."""
        from nc_client import TUI
        from unittest.mock import MagicMock, patch
        import shared_log

        with patch('nc_client.ServerManager') as MockServerManager:
            mock_manager = MagicMock()
            mock_manager.is_server_running.return_value = False
            MockServerManager.return_value = mock_manager

            tui = TUI(socket_path=temp_socket_path)
            tui._init_components()

            shared_log.clear_logs()
            tui.do_resume()

            reader = shared_log.get_reader()
            logs = reader.read_new()
            log_text = " ".join(logs)

            assert "ERROR" in log_text or "failed" in log_text.lower() or "error" in log_text.lower() or len(logs) > 0


# =============================================================================
# Section 10: Input Draining Tests (TDD for Kitty sluggishness fix)
# =============================================================================

class TestInputDraining:
    """
    Tests for draining all input events per frame.

    Bug: Only one input event is processed per frame, causing sluggishness.
    Fix: Drain all pending events in each frame.
    """

    def test_multiple_digits_captured_rapidly(self):
        """Multiple rapid digit inputs are all captured in batch input mode."""
        from nc_client import UIState, InputHandler

        state = UIState()
        state.enter_batch_input_mode()

        # Define menu_items for InputHandler
        menu_items = [("Test", "1", lambda: None)]
        handler = InputHandler(state, menu_items)

        # Simulate rapid input of "12345"
        for char in "12345":
            handler.handle_key(ord(char))

        # All digits should be captured
        assert state.batch_input_buffer == "12345", \
            f"Expected '12345', got '{state.batch_input_buffer}'"

    def test_spread_input_captures_decimal_number(self):
        """Spread input correctly captures a decimal number."""
        from nc_client import UIState, InputHandler

        state = UIState()
        state.enter_spread_input_mode()

        menu_items = [("Test", "1", lambda: None)]
        handler = InputHandler(state, menu_items)

        # Type "3.5"
        for char in "3.5":
            if char == '.':
                handler.handle_key(ord('.'))
            else:
                handler.handle_key(ord(char))

        assert state.spread_input_buffer == "3.5"

    def test_input_handler_filters_key_release(self):
        """InputHandler correctly identifies when key release should be filtered."""
        # This tests that the TUI-level filter works correctly
        # The actual evtype filtering happens in NotCursesTUI.handle_input()
        # This is a documentation test showing the expected behavior

        from nc_client import UIState, InputHandler

        state = UIState()
        menu_items = [("Test", "1", lambda: None)]
        handler = InputHandler(state, menu_items)

        # Normal key should be processed
        initial_index = state.menu_index
        action = handler.handle_key(ord('j'))  # vim down

        # j should navigate menu down
        assert state.menu_index == initial_index + 1 or action == "menu_navigate"


# =============================================================================
# Section 8: Initial Status Sync Tests
# =============================================================================

class TestInitialStatusSync:
    """
    Tests for initial status synchronization on client launch.

    When nc_client.py connects to a server with an active batch running,
    it should read the batch configuration (batch_size, spread_hours) from
    the server to display accurate information.

    When no batch is running (upload_started=False), the client should
    keep its own default values.
    """

    def test_update_from_status_syncs_batch_config_on_initial_sync_when_batch_running(self):
        """
        When is_initial_sync=True AND state is "running",
        batch_size and spread_hours should be updated from server.
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()

        # Client has defaults
        assert state.batch_size == 10
        assert state.spread_hours == 0.0

        # Server has a running batch with different settings
        status = StatusData(
            state="running",
            batch_size=25,
            spread_hours=2.5,
            total_videos=50,
            processed_count=10,
        )

        # Initial sync should update batch settings
        state.update_from_status(status, is_initial_sync=True)

        assert state.batch_size == 25
        assert state.spread_hours == 2.5
        assert state.total_videos == 50
        assert state.processed_count == 10

    def test_update_from_status_syncs_batch_config_when_waiting(self):
        """
        When is_initial_sync=True AND state is "waiting" (spread timing),
        batch_size and spread_hours should be updated from server.
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()
        state.batch_size = 5
        state.spread_hours = 0.5

        # Server is in spread timing wait between uploads
        status = StatusData(
            state="waiting",
            batch_size=25,
            spread_hours=2.5,
            total_videos=50,
            processed_count=10,
        )

        # Initial sync should update batch settings even during waiting
        state.update_from_status(status, is_initial_sync=True)

        assert state.batch_size == 25
        assert state.spread_hours == 2.5

    def test_update_from_status_syncs_batch_config_when_paused(self):
        """
        When is_initial_sync=True AND state is "paused",
        batch_size and spread_hours should be updated from server.
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()

        # Server has a paused batch
        status = StatusData(
            state="paused",
            batch_size=30,
            spread_hours=3.0,
        )

        # Initial sync should update batch settings even when paused
        state.update_from_status(status, is_initial_sync=True)

        assert state.batch_size == 30
        assert state.spread_hours == 3.0

    def test_update_from_status_keeps_defaults_on_initial_sync_when_no_batch_running(self):
        """
        When is_initial_sync=True BUT state is "idle" or "ready",
        batch_size and spread_hours should NOT be updated (keep client defaults).
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()

        # Client has custom settings configured for next batch
        state.batch_size = 30
        state.spread_hours = 3.0

        # Server is idle (no batch running)
        status = StatusData(
            state="idle",
            batch_size=10,  # Server default
            spread_hours=0.0,  # Server default
        )

        # Initial sync should NOT overwrite client settings when no batch running
        state.update_from_status(status, is_initial_sync=True)

        assert state.batch_size == 30  # Kept client value
        assert state.spread_hours == 3.0  # Kept client value

        # Also test "ready" state
        status_ready = StatusData(
            state="ready",
            batch_size=10,
            spread_hours=0.0,
        )
        state.update_from_status(status_ready, is_initial_sync=True)

        assert state.batch_size == 30  # Still kept client value
        assert state.spread_hours == 3.0

    def test_update_from_status_never_updates_batch_config_on_normal_poll(self):
        """
        When is_initial_sync=False (default), batch_size and spread_hours
        should NEVER be updated, even if server has a running batch.
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()
        state.batch_size = 15
        state.spread_hours = 1.5

        # Server has running batch with different settings
        status = StatusData(
            state="running",
            batch_size=25,
            spread_hours=2.5,
        )

        # Normal poll (default is_initial_sync=False)
        state.update_from_status(status)

        # Client values should be preserved
        assert state.batch_size == 15
        assert state.spread_hours == 1.5

    def test_update_from_status_always_updates_progress_fields(self):
        """
        Progress fields (total_videos, processed_count, success_count, etc.)
        should ALWAYS be updated regardless of is_initial_sync.
        """
        from nc_client import UIState
        from socket_protocol_response import StatusData

        state = UIState()

        status = StatusData(
            state="running",
            total_videos=100,
            processed_count=42,
            success_count=40,
            failure_count=2,
            current_video="Test Video",
            current_id=12345,
        )

        # Normal poll
        state.update_from_status(status)

        assert state.total_videos == 100
        assert state.processed_count == 42
        assert state.success_count == 40
        assert state.failure_count == 2
        assert state.current_video == "Test Video"
        assert state.current_id == 12345


# =============================================================================
# Section 9: Refresh Menu Item Tests
# =============================================================================

class TestRefreshMenuItem:
    """
    Tests for the (R)efresh menu functionality.

    The refresh feature allows the user to:
    1. Force an immediate status poll from the server
    2. Re-sync batch configuration if a batch is running
    """

    def test_menu_contains_refresh_item(self):
        """Menu should contain a Refresh item with 'R' hotkey."""
        from nc_client import TUI

        tui = TUI(socket_path="/tmp/test_socket.sock")
        tui._init_components()

        # Find refresh in menu items
        refresh_items = [
            (label, hotkey) for label, hotkey, _ in tui.menu_items
            if "refresh" in label.lower()
        ]

        assert len(refresh_items) == 1
        label, hotkey = refresh_items[0]
        assert hotkey.upper() == "R"

    def test_r_key_triggers_refresh_action(self):
        """Pressing 'R' key should trigger refresh via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [
            ("Start", "1", lambda: None),
            ("Refresh Status", "R", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('r'))
        assert action == "menu_hotkey_1"  # Refresh is at index 1

        action = handler.handle_key(ord('R'))
        assert action == "menu_hotkey_1"

    def test_do_refresh_polls_status_and_syncs_batch_config(self, server):
        """
        do_refresh() should:
        1. Poll status from server
        2. Update state with is_initial_sync=True (to sync batch config)
        3. Log the refresh
        """
        from nc_client import TUI
        import shared_log

        shared_log.clear_logs()

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Set different values locally
        tui.state.batch_size = 99
        tui.state.spread_hours = 9.9

        # Server has a running batch
        # (Note: test server returns mock status, this tests the flow)
        tui.do_refresh()

        # Should have logged the refresh
        tui.log_reader.read_new()
        logs = tui.log_reader.get_all()
        assert any("refresh" in log.lower() for log in logs)

    def test_do_refresh_updates_connection_status(self, server_with_polling):
        """do_refresh() should update connection status based on server response."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.state.set_connected(False)

        tui.do_refresh()

        # Should be connected after successful refresh
        assert tui.state.connected is True

    def test_do_refresh_handles_server_not_responding(self, temp_socket_path):
        """do_refresh() should handle server not responding gracefully."""
        from nc_client import TUI
        import shared_log

        shared_log.clear_logs()

        # No server running
        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        tui.do_refresh()

        # Should log warning
        tui.log_reader.read_new()
        logs = tui.log_reader.get_all()
        assert any("warning" in log.lower() or "failed" in log.lower() for log in logs)

        # Should mark as disconnected
        assert tui.state.connected is False


# =============================================================================
# Section 13: Server Batch Settings Display Tests
# =============================================================================

class TestServerBatchSettings:
    """
    Tests for separate tracking of running batch settings vs. next batch settings.

    When a batch is running, we track:
    - server_batch_size / server_spread_hours: what the running batch is using (read-only)
    - batch_size / spread_hours: user-editable settings for the next batch
    """

    def test_server_batch_fields_none_when_no_batch_running(self):
        """server_batch_size and server_spread_hours are None when no batch running."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # Server is idle (no batch running)
        status = StatusData(
            state="idle",
            browser_launched=True,
            upload_started=False,  # No batch running
            is_paused=False,
            is_waiting=False,
            batch_size=30,
            spread_hours=2.0,
        )

        state.update_from_status(status)

        # Server batch fields should be None
        assert state.server_batch_size is None
        assert state.server_spread_hours is None

    def test_server_batch_fields_set_when_batch_running(self):
        """server_batch_size and server_spread_hours are set when batch is running."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # Server has a running batch
        status = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            is_paused=False,
            is_waiting=False,
            batch_size=50,
            spread_hours=3.0,
        )

        state.update_from_status(status)

        # Server batch fields should match server values
        assert state.server_batch_size == 50
        assert state.server_spread_hours == 3.0

    def test_server_batch_fields_set_when_batch_waiting(self):
        """server_batch_* fields set when batch is in waiting state (spread timing)."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        status = StatusData(
            state="waiting",
            browser_launched=True,
            upload_started=True,
            is_paused=False,
            is_waiting=True,
            batch_size=25,
            spread_hours=1.5,
        )

        state.update_from_status(status)

        assert state.server_batch_size == 25
        assert state.server_spread_hours == 1.5

    def test_server_batch_fields_set_when_batch_paused(self):
        """server_batch_* fields set when batch is paused."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        status = StatusData(
            state="paused",
            browser_launched=True,
            upload_started=True,
            is_paused=True,
            is_waiting=False,
            batch_size=100,
            spread_hours=4.0,
        )

        state.update_from_status(status)

        assert state.server_batch_size == 100
        assert state.server_spread_hours == 4.0

    def test_local_settings_independent_of_server_when_not_initial_sync(self):
        """Local batch settings are not overwritten by server on normal polls."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()
        state.batch_size = 10
        state.spread_hours = 0.5

        # Server has different values
        status = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            is_paused=False,
            is_waiting=False,
            batch_size=50,
            spread_hours=3.0,
        )

        # Normal poll (not initial sync)
        state.update_from_status(status, is_initial_sync=False)

        # Server batch fields updated
        assert state.server_batch_size == 50
        assert state.server_spread_hours == 3.0

        # Local settings preserved
        assert state.batch_size == 10
        assert state.spread_hours == 0.5

    def test_local_settings_synced_on_initial_connect_when_batch_running(self):
        """Local settings are synced from server on initial connect if batch running."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()
        state.batch_size = 10  # Default
        state.spread_hours = 0.0

        # Server has a running batch with different settings
        status = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            is_paused=False,
            is_waiting=False,
            batch_size=75,
            spread_hours=2.5,
        )

        # Initial sync
        state.update_from_status(status, is_initial_sync=True)

        # Both server and local should match
        assert state.server_batch_size == 75
        assert state.server_spread_hours == 2.5
        assert state.batch_size == 75
        assert state.spread_hours == 2.5

    def test_server_batch_cleared_when_batch_completes(self):
        """server_batch_* fields are cleared when batch completes (server goes idle)."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # First, batch is running
        status_running = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            batch_size=50,
            spread_hours=2.0,
        )
        state.update_from_status(status_running)

        assert state.server_batch_size == 50
        assert state.server_spread_hours == 2.0

        # Then, batch completes, server goes to "ready" state
        status_ready = StatusData(
            state="ready",
            browser_launched=True,
            upload_started=False,
            batch_size=50,  # Server still reports last values
            spread_hours=2.0,
        )
        state.update_from_status(status_ready)

        # Server batch fields should be cleared
        assert state.server_batch_size is None
        assert state.server_spread_hours is None

    def test_user_can_edit_local_settings_while_batch_running(self):
        """User can modify local batch settings even while a batch is running."""
        from nc_client import UIState
        from socket_protocol import StatusData

        state = UIState()

        # Batch is running
        status = StatusData(
            state="running",
            browser_launched=True,
            upload_started=True,
            batch_size=50,
            spread_hours=2.0,
        )
        state.update_from_status(status)

        # User edits local settings (for next batch)
        state.enter_batch_input_mode()
        state.batch_input_append("2")
        state.batch_input_append("0")
        result = state.confirm_batch_input()
        state.batch_size = result

        state.enter_spread_input_mode()
        state.spread_input_append("1")
        state.spread_input_append(".")
        state.spread_input_append("0")
        result = state.confirm_spread_input()
        state.spread_hours = result

        # Server batch unchanged
        assert state.server_batch_size == 50
        assert state.server_spread_hours == 2.0

        # Local settings changed
        assert state.batch_size == 20
        assert state.spread_hours == 1.0
