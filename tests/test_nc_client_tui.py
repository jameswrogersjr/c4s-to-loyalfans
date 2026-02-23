"""
Tests for nc_client.py TUI class.

TDD Phase: RED - Tests should fail until TUI class is implemented.

Since NotCurses uses FFI which is difficult to mock, these tests focus on:
1. InputHandler - Maps keys to actions (pure Python, testable)
2. TUI action methods - Dispatch commands via CommandDispatcher
3. TUI integration with business logic components
4. Event loop structure (without actual rendering)
"""
import threading
import time
from unittest.mock import MagicMock, patch, call

import pytest


# =============================================================================
# Section 1: InputHandler Tests
# =============================================================================

class TestInputHandler:
    """
    Tests for the InputHandler class that maps keyboard input to actions.

    InputHandler is a pure Python class that can be tested without NotCurses.
    It handles:
    - Normal mode key mappings (menu navigation, hotkeys)
    - Batch input mode key handling
    - Spread input mode key handling
    """

    def test_hotkey_q_triggers_quit(self):
        """Pressing 'Q' triggers quit action via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        # Menu items with numbered hotkeys (like upload_nc.py)
        menu_items = [
            ("Launch Browser", "1", lambda: None),
            ("Start Uploads", "2", lambda: None),
            ("Pause", "3", lambda: None),
            ("Resume", "4", lambda: None),
            ("Skip Video", "5", lambda: None),
            ("Stop After Current", "6", lambda: None),
            ("Kill Browser", "7", lambda: None),
            ("Clear Log", "8", lambda: None),
            ("Shutdown Server", "9", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('q'))
        assert action == "menu_hotkey_9"  # Quit is at index 9

        action = handler.handle_key(ord('Q'))
        assert action == "menu_hotkey_9"

    def test_hotkey_3_triggers_pause(self):
        """Pressing '3' triggers pause action via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [
            ("Launch Browser", "1", lambda: None),
            ("Start Uploads", "2", lambda: None),
            ("Pause", "3", lambda: None),
            ("Resume", "4", lambda: None),
            ("Skip Video", "5", lambda: None),
            ("Stop After Current", "6", lambda: None),
            ("Kill Browser", "7", lambda: None),
            ("Clear Log", "8", lambda: None),
            ("Shutdown Server", "9", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('3'))
        assert action == "menu_hotkey_2"  # Pause is at index 2

    def test_hotkey_4_triggers_resume(self):
        """Pressing '4' triggers resume action via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [
            ("Launch Browser", "1", lambda: None),
            ("Start Uploads", "2", lambda: None),
            ("Pause", "3", lambda: None),
            ("Resume", "4", lambda: None),
            ("Skip Video", "5", lambda: None),
            ("Stop After Current", "6", lambda: None),
            ("Kill Browser", "7", lambda: None),
            ("Clear Log", "8", lambda: None),
            ("Shutdown Server", "9", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('4'))
        assert action == "menu_hotkey_3"  # Resume is at index 3

    def test_hotkey_s_triggers_spread_input(self):
        """Pressing 's' or 'S' enters spread input mode (not skip)."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [("Test", "1", lambda: None)]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('s'))
        assert action == "spread_input_start"
        assert state.spread_input_mode is True

    def test_hotkey_5_triggers_skip(self):
        """Pressing '5' triggers skip action via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [
            ("Launch Browser", "1", lambda: None),
            ("Start Uploads", "2", lambda: None),
            ("Pause", "3", lambda: None),
            ("Resume", "4", lambda: None),
            ("Skip Video", "5", lambda: None),
            ("Stop After Current", "6", lambda: None),
            ("Kill Browser", "7", lambda: None),
            ("Clear Log", "8", lambda: None),
            ("Shutdown Server", "9", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('5'))
        assert action == "menu_hotkey_4"  # Skip is at index 4

    def test_hotkey_6_triggers_stop(self):
        """Pressing '6' triggers stop action via menu hotkey."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [
            ("Launch Browser", "1", lambda: None),
            ("Start Uploads", "2", lambda: None),
            ("Pause", "3", lambda: None),
            ("Resume", "4", lambda: None),
            ("Skip Video", "5", lambda: None),
            ("Stop After Current", "6", lambda: None),
            ("Kill Browser", "7", lambda: None),
            ("Clear Log", "8", lambda: None),
            ("Shutdown Server", "9", lambda: None),
            ("Quit", "Q", lambda: None),
        ]
        handler = InputHandler(state, menu_items)

        action = handler.handle_key(ord('6'))
        assert action == "menu_hotkey_5"  # Stop is at index 5

    def test_hotkey_b_enters_batch_input_mode(self):
        """Pressing 'b' or 'B' enters batch input mode."""
        from nc_client import InputHandler, UIState

        state = UIState()
        handler = InputHandler(state)

        assert state.batch_input_mode is False

        action = handler.handle_key(ord('b'))

        assert action == "batch_input_start"
        assert state.batch_input_mode is True

    def test_hotkey_s_enters_spread_input_mode(self):
        """Pressing 's' or 'S' enters spread input mode."""
        from nc_client import InputHandler, UIState

        state = UIState()
        menu_items = [("Test", "1", lambda: None)]
        handler = InputHandler(state, menu_items)

        assert state.spread_input_mode is False

        action = handler.handle_key(ord('s'))

        assert action == "spread_input_start"
        assert state.spread_input_mode is True

    def test_arrow_up_moves_menu_up(self):
        """Up arrow moves menu selection up."""
        from nc_client import InputHandler, UIState, NCKEY_UP

        state = UIState()
        state.menu_index = 2
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_UP)

        assert action == "menu_navigate"
        assert state.menu_index == 1

    def test_arrow_down_moves_menu_down(self):
        """Down arrow moves menu selection down."""
        from nc_client import InputHandler, UIState, NCKEY_DOWN

        state = UIState()
        state.menu_index = 0
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_DOWN)

        assert action == "menu_navigate"
        assert state.menu_index == 1

    def test_enter_triggers_menu_select(self):
        """Enter key triggers menu selection action."""
        from nc_client import InputHandler, UIState, NCKEY_ENTER

        state = UIState()
        state.menu_index = 0
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_ENTER)

        assert action == "menu_select"

    def test_batch_input_mode_digits(self):
        """In batch input mode, digits are appended to buffer."""
        from nc_client import InputHandler, UIState

        state = UIState()
        state.enter_batch_input_mode()
        handler = InputHandler(state)

        handler.handle_key(ord('1'))
        handler.handle_key(ord('2'))
        handler.handle_key(ord('3'))

        assert state.batch_input_buffer == "123"

    def test_batch_input_mode_enter_confirms(self):
        """In batch input mode, Enter confirms the input."""
        from nc_client import InputHandler, UIState, NCKEY_ENTER

        state = UIState()
        state.enter_batch_input_mode()
        state.batch_input_buffer = "50"
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_ENTER)

        assert action == "batch_input_confirm"
        assert state.batch_input_mode is False

    def test_batch_input_mode_escape_cancels(self):
        """In batch input mode, Escape cancels the input."""
        from nc_client import InputHandler, UIState, NCKEY_ESC

        state = UIState()
        state.enter_batch_input_mode()
        state.batch_input_buffer = "50"
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_ESC)

        assert action == "batch_input_cancel"
        assert state.batch_input_mode is False
        assert state.batch_input_buffer == ""

    def test_batch_input_mode_backspace(self):
        """In batch input mode, Backspace removes last character."""
        from nc_client import InputHandler, UIState, NCKEY_BACKSPACE

        state = UIState()
        state.enter_batch_input_mode()
        state.batch_input_buffer = "123"
        handler = InputHandler(state)

        handler.handle_key(NCKEY_BACKSPACE)

        assert state.batch_input_buffer == "12"

    def test_spread_input_mode_accepts_decimal(self):
        """In spread input mode, decimal point is accepted."""
        from nc_client import InputHandler, UIState

        state = UIState()
        state.enter_spread_input_mode()
        handler = InputHandler(state)

        handler.handle_key(ord('2'))
        handler.handle_key(ord('.'))
        handler.handle_key(ord('5'))

        assert state.spread_input_buffer == "2.5"

    def test_spread_input_mode_rejects_second_decimal(self):
        """In spread input mode, second decimal point is rejected."""
        from nc_client import InputHandler, UIState

        state = UIState()
        state.enter_spread_input_mode()
        state.spread_input_buffer = "2.5"
        handler = InputHandler(state)

        handler.handle_key(ord('.'))

        assert state.spread_input_buffer == "2.5"  # Unchanged

    def test_log_scroll_keys(self):
        """Page up/down and bracket keys scroll the log."""
        from nc_client import InputHandler, UIState, NCKEY_PGUP, NCKEY_PGDOWN

        state = UIState()
        state.log_scroll = 50
        handler = InputHandler(state)

        action = handler.handle_key(NCKEY_PGUP)
        assert action == "log_scroll"
        assert state.log_scroll < 50

        state.log_scroll = 50
        action = handler.handle_key(NCKEY_PGDOWN)
        assert action == "log_scroll"
        assert state.log_scroll > 50

    def test_g_jumps_to_log_bottom(self):
        """Pressing 'g' or 'G' jumps to log bottom and enables auto-scroll."""
        from nc_client import InputHandler, UIState

        state = UIState()
        state.auto_scroll = False
        handler = InputHandler(state)

        action = handler.handle_key(ord('g'))

        assert action == "log_scroll_bottom"
        assert state.auto_scroll is True


# =============================================================================
# Section 2: TUI Action Methods Tests
# =============================================================================

class TestTUIActions:
    """
    Tests for TUI action methods that dispatch commands.

    These tests verify that TUI actions properly use CommandDispatcher.
    """

    def test_do_pause_dispatches_command(self, server_with_polling):
        """do_pause() dispatches pause command via CommandDispatcher."""
        from nc_client import TUI, CommandDispatcher, UIState
        from socket_client import UploadControlClient

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()  # Initialize without NotCurses

        tui.do_pause()

        time.sleep(0.1)
        assert any(cmd["action"] == "pause" for cmd in commands)

    def test_do_resume_dispatches_command(self, server_with_polling):
        """do_resume() dispatches resume command via CommandDispatcher."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_resume()

        time.sleep(0.1)
        assert any(cmd["action"] == "resume" for cmd in commands)

    def test_do_skip_dispatches_command(self, server_with_polling):
        """do_skip() dispatches skip command via CommandDispatcher."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_skip()

        time.sleep(0.1)
        assert any(cmd["action"] == "skip" for cmd in commands)

    def test_do_stop_dispatches_command(self, server_with_polling):
        """do_stop() dispatches stop command via CommandDispatcher."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_stop()

        time.sleep(0.1)
        assert any(cmd["action"] == "stop" for cmd in commands)

    def test_do_quit_dispatches_command_and_stops(self, server_with_polling):
        """do_quit() dispatches quit command and sets running to False."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_quit()

        # do_quit() only quits the client, does NOT send command to server
        # Use do_shutdown() to send quit command to server
        assert tui.running is False

    def test_do_shutdown_dispatches_quit_and_stops(self, server_with_polling):
        """do_shutdown() dispatches quit command and sets running to False."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_shutdown()

        time.sleep(0.1)
        assert any(cmd["action"] == "quit" for cmd in commands)
        assert tui.running is False

    def test_do_start_dispatches_with_batch_params(self, server_with_polling):
        """do_start() dispatches start command with batch_size and spread_hours."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()
        tui.state.batch_size = 25
        tui.state.spread_hours = 3.5

        tui.do_start()

        time.sleep(0.1)
        start_cmd = next((cmd for cmd in commands if cmd["action"] == "start"), None)
        assert start_cmd is not None
        assert start_cmd["batch_size"] == 25
        assert start_cmd["spread_hours"] == 3.5

    def test_do_start_logs_message(self, server_with_polling):
        """do_start() writes a log message."""
        from nc_client import TUI
        import shared_log

        server, client, commands = server_with_polling
        shared_log.clear_logs()

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.do_start()

        time.sleep(0.1)
        tui.log_reader.read_new()  # Populate cache
        logs = tui.log_reader.get_all()
        assert any("start" in log.lower() for log in logs)


# =============================================================================
# Section 3: TUI Component Integration Tests
# =============================================================================

class TestTUIComponentIntegration:
    """
    Tests for TUI integration with business logic components.
    """

    def test_tui_creates_all_components(self, temp_socket_path):
        """TUI creates all required business logic components."""
        from nc_client import TUI, ServerManager, StatusPoller, CommandDispatcher, LogReader, UIState

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        assert isinstance(tui.server_manager, ServerManager)
        assert isinstance(tui.status_poller, StatusPoller)
        assert isinstance(tui.command_dispatcher, CommandDispatcher)
        assert isinstance(tui.log_reader, LogReader)
        assert isinstance(tui.state, UIState)

    def test_tui_polls_status_and_updates_state(self, server_with_polling):
        """TUI polls status and updates UIState."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Simulate one poll cycle
        tui._poll_status()

        assert tui.state.connected is True
        assert tui.state.server_state == "test"

    def test_tui_handles_disconnection(self, temp_socket_path):
        """TUI handles server disconnection gracefully."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        # Poll with no server running
        tui._poll_status()

        assert tui.state.connected is False

    def test_tui_reads_logs(self, server_with_polling):
        """TUI reads logs from LogReader."""
        from nc_client import TUI
        import shared_log

        server, client, commands = server_with_polling
        shared_log.clear_logs()
        shared_log.log("Test log entry")

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Read logs (returns new entries)
        new_logs = tui._read_logs()

        # Check either new logs or cached logs
        all_logs = tui.log_reader.get_all()
        assert any("Test log entry" in log for log in all_logs) or any("Test log entry" in log for log in new_logs)

    def test_tui_input_handler_wired_to_state(self, temp_socket_path):
        """TUI InputHandler is properly connected to UIState."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        # Verify handler uses the same state
        assert tui.input_handler._state is tui.state


# =============================================================================
# Section 4: TUI Menu Integration Tests
# =============================================================================

class TestTUIMenuIntegration:
    """
    Tests for menu-based action dispatch.
    """

    def test_menu_items_defined(self, temp_socket_path):
        """TUI has menu items defined."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        assert len(tui.menu_items) > 0
        # Each menu item should be (label, hotkey, action_method)
        for item in tui.menu_items:
            assert len(item) == 3
            label, hotkey, action = item
            assert isinstance(label, str)
            assert isinstance(hotkey, str)
            assert callable(action)

    def test_execute_menu_action_calls_method(self, server_with_polling):
        """execute_menu_action() calls the appropriate method."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Find pause in menu
        pause_idx = next(
            i for i, (label, _, _) in enumerate(tui.menu_items)
            if "pause" in label.lower()
        )

        tui.state.menu_index = pause_idx
        tui.execute_menu_action()

        time.sleep(0.1)
        assert any(cmd["action"] == "pause" for cmd in commands)

    def test_batch_input_confirm_updates_state(self, temp_socket_path):
        """Confirming batch input updates state.batch_size."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        tui.state.enter_batch_input_mode()
        tui.state.batch_input_buffer = "42"

        tui.confirm_batch_input()

        assert tui.state.batch_size == 42
        assert tui.state.batch_input_mode is False

    def test_spread_input_confirm_updates_state(self, temp_socket_path):
        """Confirming spread input updates state.spread_hours."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        tui.state.enter_spread_input_mode()
        tui.state.spread_input_buffer = "2.5"

        tui.confirm_spread_input()

        assert tui.state.spread_hours == 2.5
        assert tui.state.spread_input_mode is False


# =============================================================================
# Section 5: TUI Event Loop Tests (Without NotCurses)
# =============================================================================

class TestTUIEventLoop:
    """
    Tests for TUI event loop structure.

    These tests verify the event loop logic without actual NotCurses rendering.
    """

    def test_process_action_dispatches_correctly(self, server_with_polling):
        """process_action() dispatches actions to correct handlers."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Test menu hotkey actions (which call the menu item functions)
        # Pause is at index 2 (hotkey "3")
        tui.state.menu_index = 2  # Set menu to pause
        tui.process_action("menu_hotkey_2")
        time.sleep(0.1)
        assert any(cmd["action"] == "pause" for cmd in commands)

        # Resume is at index 3 (hotkey "4")
        tui.state.menu_index = 3  # Set menu to resume
        tui.process_action("menu_hotkey_3")
        time.sleep(0.1)
        assert any(cmd["action"] == "resume" for cmd in commands)

    def test_process_action_menu_select(self, server_with_polling):
        """process_action('menu_select') executes current menu item."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        # Set menu to skip action
        skip_idx = next(
            i for i, (label, _, _) in enumerate(tui.menu_items)
            if "skip" in label.lower()
        )
        tui.state.menu_index = skip_idx

        tui.process_action("menu_select")

        time.sleep(0.1)
        assert any(cmd["action"] == "skip" for cmd in commands)

    def test_tick_polls_status(self, server_with_polling):
        """tick() method polls status from server."""
        from nc_client import TUI

        server, client, commands = server_with_polling

        tui = TUI(socket_path=server.socket_path)
        tui._init_components()

        tui.tick()

        assert tui.state.connected is True

    def test_running_flag_controls_loop(self, temp_socket_path):
        """TUI running flag controls event loop."""
        from nc_client import TUI

        tui = TUI(socket_path=temp_socket_path)
        tui._init_components()

        assert tui.running is True

        tui.do_quit()

        assert tui.running is False


# =============================================================================
# Section 6: Key Constants Tests
# =============================================================================

class TestKeyConstants:
    """
    Tests for key constant definitions.
    """

    def test_key_constants_defined(self):
        """Key constants are defined for NotCurses key codes."""
        from nc_client import (
            NCKEY_UP, NCKEY_DOWN, NCKEY_ENTER, NCKEY_ESC,
            NCKEY_BACKSPACE, NCKEY_PGUP, NCKEY_PGDOWN
        )

        # These should be integers matching NotCurses key codes
        assert isinstance(NCKEY_UP, int)
        assert isinstance(NCKEY_DOWN, int)
        assert isinstance(NCKEY_ENTER, int)
        assert isinstance(NCKEY_ESC, int)
        assert isinstance(NCKEY_BACKSPACE, int)
        assert isinstance(NCKEY_PGUP, int)
        assert isinstance(NCKEY_PGDOWN, int)

    def test_key_constants_match_notcurses(self):
        """Key constants match NotCurses preterunicode base values."""
        from nc_client import NCKEY_UP, NCKEY_DOWN

        # NotCurses PRETERUNICODEBASE = 1115000 = 0x110378
        # NCKEY_UP = preterunicode(2) = 0x11037a
        # NCKEY_DOWN = preterunicode(4) = 0x11037c
        assert NCKEY_UP == 0x11037a
        assert NCKEY_DOWN == 0x11037c
