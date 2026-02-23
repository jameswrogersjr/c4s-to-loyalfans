"""
NotCurses TUI client for upload control via Unix Domain Sockets.

This module provides:
1. ServerManager - Detects and launches the upload server
2. StatusPoller - Polls status from the server
3. CommandDispatcher - Sends commands to the server
4. LogReader - Reads logs from shared memory
5. UIState - Manages TUI state (pure Python, no NotCurses dependencies)
6. InputHandler - Maps keyboard input to actions
7. TUI - Main TUI class (integrates all components)
"""
import subprocess
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple

import shared_log
from socket_client import UploadControlClient
from socket_protocol import SOCKET_PATH, StatusData, Result


# =============================================================================
# Key Constants (NotCurses preterunicode values)
# =============================================================================

# PRETERUNICODEBASE = 1115000 = 0x110378
NCKEY_UP = 0x11037a        # preterunicode(2)
NCKEY_DOWN = 0x11037c      # preterunicode(4)
NCKEY_DEL = 0x11037f       # preterunicode(7)
NCKEY_BACKSPACE = 0x110380  # preterunicode(8)
NCKEY_PGDOWN = 0x110381    # preterunicode(9)
NCKEY_PGUP = 0x110382      # preterunicode(10)
NCKEY_ENTER = 0x1103f1     # preterunicode(121) = 0x110378 + 121
NCKEY_TAB = 0x09
NCKEY_ESC = 0x1b

# ASCII fallback codes
ASCII_BACKSPACE = 8
ASCII_DEL = 127
ASCII_ENTER = 13
ASCII_NEWLINE = 10


# =============================================================================
# ServerManager - Detects and launches the upload server
# =============================================================================

class ServerManager:
    """
    Manages the upload server lifecycle.

    Responsible for:
    - Detecting if the server is already running
    - Launching the server if not running
    - Waiting for the socket to become available
    """

    def __init__(self, socket_path: Optional[str] = None, wait_timeout: float = 30.0):
        """
        Initialize the ServerManager.

        Args:
            socket_path: Path to Unix domain socket. Defaults to SOCKET_PATH.
            wait_timeout: Default timeout for waiting on socket availability.
                          Default is 30 seconds to allow for browser launch.
        """
        self._socket_path = socket_path if socket_path is not None else SOCKET_PATH
        self._wait_timeout = wait_timeout
        self._client = UploadControlClient(socket_path=self._socket_path)
        self._process: Optional[subprocess.Popen] = None

    @property
    def socket_path(self) -> str:
        """Return the socket path."""
        return self._socket_path

    def is_server_running(self) -> bool:
        """
        Check if the server is running.

        Returns:
            True if server is running and accepting connections, False otherwise.
        """
        return self._client.is_server_running(verify=True)

    def launch_server(self) -> bool:
        """
        Launch the server subprocess.

        Returns:
            True if server was launched successfully.
        """
        self._process = self._launch_subprocess()
        return self._process is not None

    def _launch_subprocess(self) -> subprocess.Popen:
        """
        Launch the upload_code.py subprocess in socket-only mode.

        The --socket-only flag tells upload_code.py to:
        1. Start the socket server
        2. Launch the browser
        3. Navigate to LoyalFans
        4. Wait for a 'start' command via socket before beginning uploads

        The subprocess runs in a new session (start_new_session=True) so that:
        - Signals sent to the TUI don't propagate to the server
        - The server continues running even if the TUI exits
        - The browser window remains visible and interactive

        Returns:
            The Popen object for the subprocess.
        """
        import os

        # Use start_new_session on Unix to create a new process group
        # This prevents signals from propagating and allows the browser
        # to continue running independently
        return subprocess.Popen(
            ["python", "upload_code.py", "--socket-only"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,  # Create new process group
            cwd=os.getcwd(),  # Ensure correct working directory
        )

    def wait_for_socket(self, timeout: Optional[float] = None) -> bool:
        """
        Wait for the socket to become available.

        Args:
            timeout: Timeout in seconds. Uses default if not specified.

        Returns:
            True if socket became available within timeout, False otherwise.
        """
        timeout = timeout if timeout is not None else self._wait_timeout
        start = time.monotonic()

        while (time.monotonic() - start) < timeout:
            if self.is_server_running():
                return True
            time.sleep(0.05)  # Poll every 50ms

        return False

    def ensure_server_running(self) -> bool:
        """
        Ensure the server is running, launching if necessary.

        Returns:
            True if server is running (was already running or successfully launched).
        """
        if self.is_server_running():
            return True

        if not self.launch_server():
            return False

        return self.wait_for_socket()


# =============================================================================
# StatusPoller - Polls status from the server
# =============================================================================

class StatusPoller:
    """
    Polls status from the server via UploadControlClient.

    Handles:
    - Periodic polling with minimum interval
    - Connection error handling
    - Caching of last status
    """

    def __init__(self, client: UploadControlClient, min_interval: float = 0.5):
        """
        Initialize the StatusPoller.

        Args:
            client: The UploadControlClient to use for polling.
            min_interval: Minimum interval between polls in seconds.
        """
        self._client = client
        self._min_interval = min_interval
        self._last_poll_time: Optional[float] = None
        self._last_status: Optional[StatusData] = None

    def poll_once(self) -> Optional[StatusData]:
        """
        Poll the server for status once.

        Returns:
            StatusData if successful, None if connection failed.
        """
        result = self._client.get_status()

        if not result.success:
            return None

        # Convert result.data dict to StatusData
        data = result.data
        status = StatusData(
            state=data.get("state", "idle"),
            browser_launched=data.get("browser_launched", False),
            upload_started=data.get("upload_started", False),
            is_paused=data.get("is_paused", False),
            is_waiting=data.get("is_waiting", False),
            current_video=data.get("current_video"),
            current_id=data.get("current_id"),
            total_videos=data.get("total_videos", 0),
            processed_count=data.get("processed_count", 0),
            success_count=data.get("success_count", 0),
            failure_count=data.get("failure_count", 0),
            batch_size=data.get("batch_size", 10),
            spread_hours=data.get("spread_hours", 0.0),
            waiting_until=data.get("waiting_until"),
            batch_start_time=data.get("batch_start_time"),
        )

        self._last_status = status
        self._last_poll_time = time.monotonic()
        return status

    def poll_if_needed(self) -> Optional[StatusData]:
        """
        Poll the server if enough time has passed since last poll.

        Uses cached status if within min_interval.

        Returns:
            StatusData (possibly cached) or None if connection failed.
        """
        now = time.monotonic()

        # First poll or enough time passed
        if self._last_poll_time is None or (now - self._last_poll_time) >= self._min_interval:
            return self.poll_once()

        # Return cached status
        return self._last_status


# =============================================================================
# CommandDispatcher - Sends commands to the server
# =============================================================================

class CommandDispatcher:
    """
    Dispatches commands to the server via UploadControlClient.

    Provides typed methods for each command type.
    """

    def __init__(self, client: UploadControlClient):
        """
        Initialize the CommandDispatcher.

        Args:
            client: The UploadControlClient to use for sending commands.
        """
        self._client = client

    def pause(self, reason: Optional[str] = None) -> Result:
        """
        Pause the upload automation.

        Args:
            reason: Optional reason for pausing.

        Returns:
            Result indicating success or failure.
        """
        return self._client.pause(reason=reason)

    def resume(self) -> Result:
        """
        Resume the upload automation.

        Returns:
            Result indicating success or failure.
        """
        return self._client.resume()

    def skip(self) -> Result:
        """
        Skip the current video.

        Returns:
            Result indicating success or failure.
        """
        return self._client.skip()

    def stop(self) -> Result:
        """
        Stop the current batch.

        Returns:
            Result indicating success or failure.
        """
        return self._client.stop()

    def quit(self) -> Result:
        """
        Quit the automation entirely.

        Returns:
            Result indicating success or failure.
        """
        return self._client.quit()

    def start(
        self,
        batch_size: Optional[int] = None,
        spread_hours: Optional[float] = None,
    ) -> Result:
        """
        Start or restart the automation.

        Args:
            batch_size: Number of videos to process in this batch.
            spread_hours: Hours to spread uploads over.

        Returns:
            Result indicating success or failure.
        """
        return self._client.start(batch_size=batch_size, spread_hours=spread_hours)


# =============================================================================
# LogFileTailer - Tails the server log file
# =============================================================================

class LogFileTailer:
    """
    Tails the upload_code.py log file for detailed upload progress.

    Finds the most recent loyalfans_upload_*.log file and reads new lines.
    Handles file rotation when a new log file is created.
    """

    LOG_PATTERN = "loyalfans_upload_*.log"

    def __init__(self, log_dir: str = "."):
        """
        Initialize the LogFileTailer.

        Args:
            log_dir: Directory to search for log files.
        """
        self._log_dir = Path(log_dir)
        self._current_file: Optional[Path] = None
        self._file_handle: Optional[Any] = None
        self._file_position: int = 0
        self._cached_lines: List[str] = []

    def _find_latest_log(self) -> Optional[Path]:
        """Find the most recent log file."""
        log_files = sorted(self._log_dir.glob(self.LOG_PATTERN))
        return log_files[-1] if log_files else None

    def _open_file(self, log_path: Path, from_end: bool = False):
        """Open a log file for reading."""
        if self._file_handle:
            try:
                self._file_handle.close()
            except Exception:
                pass

        self._current_file = log_path
        self._file_handle = open(log_path, 'r', errors='replace')

        if from_end:
            # Start from end of file (don't read existing content)
            self._file_handle.seek(0, 2)  # Seek to end
            self._file_position = self._file_handle.tell()
        else:
            self._file_position = 0

    def read_new(self) -> List[str]:
        """
        Read new lines from the log file.

        Returns:
            List of new log lines since last read.
        """
        new_lines = []

        # Check for new/rotated log file
        latest = self._find_latest_log()
        if latest is None:
            return new_lines

        # If no file open or file changed, open the new one
        if self._current_file is None:
            self._open_file(latest, from_end=False)
            # Read last 100 lines of existing file for context
            try:
                self._file_handle.seek(0)
                all_lines = self._file_handle.readlines()
                context_lines = all_lines[-100:] if len(all_lines) > 100 else all_lines
                for line in context_lines:
                    clean = line.rstrip('\n\r')
                    if clean:
                        new_lines.append(clean)
                        self._cached_lines.append(clean)
                self._file_position = self._file_handle.tell()
            except Exception:
                pass
            return new_lines

        if latest != self._current_file:
            # Log file rotated - open new file from beginning
            self._open_file(latest, from_end=False)

        # Read new lines from current position
        try:
            self._file_handle.seek(self._file_position)
            for line in self._file_handle:
                clean = line.rstrip('\n\r')
                if clean:
                    new_lines.append(clean)
                    self._cached_lines.append(clean)
            self._file_position = self._file_handle.tell()
        except Exception:
            # File may have been deleted or truncated
            self._current_file = None
            self._file_handle = None

        return new_lines

    def get_all(self) -> List[str]:
        """Get all cached log lines."""
        return list(self._cached_lines)

    def clear(self):
        """Clear the cached log lines."""
        self._cached_lines.clear()

    def close(self):
        """Close the file handle."""
        if self._file_handle:
            try:
                self._file_handle.close()
            except Exception:
                pass
            self._file_handle = None


# =============================================================================
# LogReader - Reads logs from shared memory AND log file
# =============================================================================

class LogReader:
    """
    Reads logs from shared memory via shared_log AND tails the log file.

    Combines both sources to provide comprehensive log visibility.
    """

    def __init__(self, log_dir: str = "."):
        """
        Initialize the LogReader.

        Args:
            log_dir: Directory to search for log files.
        """
        self._shared_reader = shared_log.get_reader()
        self._file_tailer = LogFileTailer(log_dir)
        self._combined_lines: List[str] = []

    def read_new(self) -> List[str]:
        """
        Read new log entries from both sources.

        Returns:
            List of new log lines.
        """
        new_lines = []

        # Read from shared memory
        shared_lines = self._shared_reader.read_new()
        new_lines.extend(shared_lines)

        # Read from log file
        file_lines = self._file_tailer.read_new()
        new_lines.extend(file_lines)

        # Add to combined cache
        self._combined_lines.extend(new_lines)

        return new_lines

    def get_all(self) -> List[str]:
        """
        Get all cached log lines from both sources.

        Returns:
            List of all log lines.
        """
        return list(self._combined_lines)

    def clear(self):
        """Clear the local cache of log lines."""
        self._shared_reader.clear()
        self._file_tailer.clear()
        self._combined_lines.clear()

    def close(self):
        """Close file handles."""
        self._file_tailer.close()


# =============================================================================
# UIState - Manages TUI state (pure Python)
# =============================================================================

class UIState:
    """
    Manages TUI state without NotCurses dependencies.

    Tracks:
    - Connection status
    - Menu selection
    - Input modes (batch size, spread hours)
    - Server status data
    """

    # Default menu items
    DEFAULT_MENU_ITEMS = [
        "Launch Browser",
        "Start Uploads",
        "Pause",
        "Resume",
        "Skip Current",
        "Stop Batch",
        "Quit",
    ]

    def __init__(self):
        """Initialize UIState with default values."""
        # Connection state
        self.connected: bool = False
        self._connection_status: str = "Disconnected"

        # Menu state
        self.menu_index: int = 0
        self.menu_items: List[str] = list(self.DEFAULT_MENU_ITEMS)

        # Input modes
        self.batch_input_mode: bool = False
        self.spread_input_mode: bool = False
        self.batch_input_buffer: str = ""
        self.spread_input_buffer: str = ""

        # Display options
        self.auto_scroll: bool = True
        self.log_scroll: int = 0

        # Batch settings for NEXT batch (local, user-editable, sent with start command)
        self.batch_size: int = 10
        self.spread_hours: float = 0.0

        # Server status (updated from StatusData)
        self.server_state: str = "idle"
        self.browser_launched: bool = False
        self.upload_started: bool = False
        self.is_paused: bool = False
        self.is_waiting: bool = False
        self.current_video: Optional[str] = None
        self.current_id: Optional[int] = None
        self.total_videos: int = 0
        self.processed_count: int = 0
        self.success_count: int = 0
        self.failure_count: int = 0

        # Running batch settings (from server, read-only display)
        # These show what the CURRENTLY RUNNING batch is using
        self.server_batch_size: Optional[int] = None  # None = no batch running
        self.server_spread_hours: Optional[float] = None

        self._spread_hours_modified_at: Optional[float] = None  # Timestamp for grace period
        self.batch_start_time: Optional[datetime] = None
        self.waiting_until: Optional[datetime] = None  # Next upload time (spread timing)

    @property
    def connection_status(self) -> str:
        """Get the connection status string."""
        return self._connection_status

    def set_connected(self, connected: bool, error: Optional[str] = None):
        """
        Set the connection status.

        Args:
            connected: Whether connected to server.
            error: Optional error message if not connected.
        """
        self.connected = connected
        if connected:
            self._connection_status = "Connected"
        elif error:
            self._connection_status = f"Disconnected: {error}"
        else:
            self._connection_status = "Disconnected"

    def update_from_status(self, status: StatusData, is_initial_sync: bool = False):
        """
        Update state from StatusData received from server.

        Args:
            status: StatusData from server.
            is_initial_sync: If True AND server has a running batch, also sync
                            local batch_size/spread_hours from server.
                            Used on initial connect or manual refresh.
        """
        self.server_state = status.state
        self.browser_launched = status.browser_launched
        self.upload_started = status.upload_started
        self.is_paused = status.is_paused
        self.is_waiting = status.is_waiting
        self.current_video = status.current_video
        self.current_id = status.current_id
        self.total_videos = status.total_videos
        self.processed_count = status.processed_count
        self.success_count = status.success_count
        self.failure_count = status.failure_count

        # Track server's running batch settings separately
        # A batch is "in progress" if state is running, waiting (spread timing), or paused.
        batch_in_progress = status.state in ("running", "waiting", "paused")
        if batch_in_progress:
            # Always update server_* to show current running batch settings
            self.server_batch_size = status.batch_size
            self.server_spread_hours = status.spread_hours

            # On initial sync, also copy to local settings so user sees current values
            if is_initial_sync:
                self.batch_size = status.batch_size
                self.spread_hours = status.spread_hours
        else:
            # No batch running - clear server settings
            self.server_batch_size = None
            self.server_spread_hours = None

        # Parse waiting_until from ISO format string
        if hasattr(status, 'waiting_until') and status.waiting_until:
            try:
                self.waiting_until = datetime.fromisoformat(status.waiting_until)
            except (ValueError, TypeError):
                self.waiting_until = None
        else:
            self.waiting_until = None

        # Parse batch_start_time from ISO format string
        if hasattr(status, 'batch_start_time') and status.batch_start_time:
            try:
                self.batch_start_time = datetime.fromisoformat(status.batch_start_time)
            except (ValueError, TypeError):
                self.batch_start_time = None

    # === Menu Navigation ===

    def menu_up(self):
        """Move menu selection up (with wrap-around)."""
        if not self.menu_items:
            return
        self.menu_index = (self.menu_index - 1) % len(self.menu_items)

    def menu_down(self):
        """Move menu selection down (with wrap-around)."""
        if not self.menu_items:
            return
        self.menu_index = (self.menu_index + 1) % len(self.menu_items)

    # === Batch Input Mode ===

    def enter_batch_input_mode(self):
        """Enter batch size input mode."""
        self.batch_input_mode = True
        self.batch_input_buffer = ""

    def batch_input_append(self, char: str):
        """
        Append a character to batch input buffer.

        Only accepts digits.

        Args:
            char: Character to append.
        """
        if char.isdigit():
            self.batch_input_buffer += char

    def batch_input_backspace(self):
        """Remove last character from batch input buffer."""
        self.batch_input_buffer = self.batch_input_buffer[:-1]

    def confirm_batch_input(self) -> Optional[int]:
        """
        Confirm and parse batch input.

        Returns:
            Parsed integer value, or None if invalid.
        """
        self.batch_input_mode = False
        try:
            value = int(self.batch_input_buffer)
            self.batch_input_buffer = ""
            return value
        except ValueError:
            self.batch_input_buffer = ""
            return None

    # === Spread Input Mode ===

    def enter_spread_input_mode(self):
        """Enter spread hours input mode."""
        self.spread_input_mode = True
        self.spread_input_buffer = ""

    def spread_input_append(self, char: str):
        """
        Append a character to spread input buffer.

        Accepts digits and one decimal point.

        Args:
            char: Character to append.
        """
        if char.isdigit():
            self.spread_input_buffer += char
        elif char == "." and "." not in self.spread_input_buffer:
            self.spread_input_buffer += char

    def spread_input_backspace(self):
        """Remove last character from spread input buffer."""
        self.spread_input_buffer = self.spread_input_buffer[:-1]

    def confirm_spread_input(self) -> Optional[float]:
        """
        Confirm and parse spread input.

        Returns:
            Parsed float value, or None if invalid.
        """
        self.spread_input_mode = False
        try:
            value = float(self.spread_input_buffer)
            self.spread_input_buffer = ""
            # Set timestamp to protect from server overwrite during grace period
            self._spread_hours_modified_at = time.monotonic()
            return value
        except ValueError:
            self.spread_input_buffer = ""
            return None

    # === ETA Calculation ===

    def calculate_batch_eta(self) -> Tuple[Optional[str], Optional[str]]:
        """
        Calculate estimated time of batch completion.

        Logic matches upload_nc.py:
        - Returns (None, None) if not started or total_videos <= 0
        - Returns ("Done", time_string) if remaining <= 0
        - Uses spread_hours if > 0 to estimate timing
        - Otherwise uses batch_start_time and processed_count to estimate

        Returns:
            Tuple of (relative_string, absolute_string) or (None, None).
        """
        # Need at least: upload started, total known
        if not self.upload_started or self.total_videos <= 0:
            return None, None

        remaining = self.total_videos - self.processed_count
        if remaining <= 0:
            return "Done", datetime.now().strftime("%H:%M")

        # Calculate based on spreading if enabled
        if self.spread_hours > 0 and self.total_videos > 1:
            # Use spread timing: remaining gaps * avg delay per gap
            avg_delay_seconds = (self.spread_hours * 3600) / (self.total_videos - 1)
            # Remaining delays = remaining videos - 1 (no delay after last)
            remaining_delays = max(0, remaining - 1)
            # Add ~30 seconds per upload for actual upload time
            eta_seconds = (remaining_delays * avg_delay_seconds) + (remaining * 30)
        elif self.batch_start_time and self.processed_count > 0:
            # Estimate from actual progress
            elapsed = (datetime.now() - self.batch_start_time).total_seconds()
            avg_per_video = elapsed / self.processed_count
            eta_seconds = remaining * avg_per_video
        else:
            # No data to estimate
            return None, None

        # Format relative time
        eta_delta = timedelta(seconds=int(eta_seconds))
        hours, remainder = divmod(int(eta_seconds), 3600)
        minutes, _ = divmod(remainder, 60)

        if hours > 0:
            relative = f"{hours}h {minutes}m"
        else:
            relative = f"{minutes}m"

        # Format absolute time
        finish_time = datetime.now() + eta_delta
        absolute = finish_time.strftime("%H:%M")

        return relative, absolute


# =============================================================================
# InputHandler - Maps keyboard input to actions
# =============================================================================

class InputHandler:
    """
    Maps keyboard input to actions.

    Handles:
    - Normal mode: hotkeys, menu navigation
    - Batch input mode: digit entry, confirm/cancel
    - Spread input mode: digit/decimal entry, confirm/cancel
    - Log scrolling
    """

    # Log scroll amount for page up/down
    PAGE_SCROLL = 10

    def __init__(self, state: UIState, menu_items: list = None):
        """
        Initialize the InputHandler.

        Args:
            state: UIState to read and modify.
            menu_items: List of (label, hotkey, action) tuples.
        """
        self._state = state
        self._menu_items = menu_items or []

    def handle_key(self, key: int) -> Optional[str]:
        """
        Handle a key press and return the action to perform.

        Args:
            key: Key code (NotCurses key or ASCII).

        Returns:
            Action string or None if no action.
        """
        # Batch input mode
        if self._state.batch_input_mode:
            return self._handle_batch_input(key)

        # Spread input mode
        if self._state.spread_input_mode:
            return self._handle_spread_input(key)

        # Normal mode
        return self._handle_normal(key)

    def _handle_batch_input(self, key: int) -> Optional[str]:
        """Handle key in batch input mode."""
        # Enter confirms
        if key in (NCKEY_ENTER, ASCII_ENTER, ASCII_NEWLINE):
            self._state.batch_input_mode = False
            return "batch_input_confirm"

        # Escape cancels
        if key == NCKEY_ESC:
            self._state.batch_input_mode = False
            self._state.batch_input_buffer = ""
            return "batch_input_cancel"

        # Backspace/Delete removes character
        if key in (NCKEY_BACKSPACE, NCKEY_DEL, ASCII_BACKSPACE, ASCII_DEL):
            self._state.batch_input_backspace()
            return None

        # Digits append
        if ord('0') <= key <= ord('9'):
            self._state.batch_input_append(chr(key))
            return None

        return None

    def _handle_spread_input(self, key: int) -> Optional[str]:
        """Handle key in spread input mode."""
        # Enter confirms
        if key in (NCKEY_ENTER, ASCII_ENTER, ASCII_NEWLINE):
            self._state.spread_input_mode = False
            return "spread_input_confirm"

        # Escape cancels
        if key == NCKEY_ESC:
            self._state.spread_input_mode = False
            self._state.spread_input_buffer = ""
            return "spread_input_cancel"

        # Backspace/Delete removes character
        if key in (NCKEY_BACKSPACE, NCKEY_DEL, ASCII_BACKSPACE, ASCII_DEL):
            self._state.spread_input_backspace()
            return None

        # Digits append
        if ord('0') <= key <= ord('9'):
            self._state.spread_input_append(chr(key))
            return None

        # Decimal point
        if key == ord('.'):
            self._state.spread_input_append('.')
            return None

        return None

    def _handle_normal(self, key: int) -> Optional[str]:
        """Handle key in normal mode."""
        # Batch input mode (B) - checked before menu hotkeys
        if key in (ord('b'), ord('B')):
            self._state.enter_batch_input_mode()
            return "batch_input_start"

        # Spread input mode (S) - checked before menu hotkeys
        if key in (ord('s'), ord('S')):
            self._state.enter_spread_input_mode()
            return "spread_input_start"

        # Menu hotkeys (1-8, Q) - matches upload_nc.py
        if key < 128:
            for i, (label, hotkey, fn) in enumerate(self._menu_items):
                if chr(key).upper() == hotkey.upper():
                    self._state.menu_index = i
                    return f"menu_hotkey_{i}"

        # Menu navigation - up
        if key == NCKEY_UP or key == ord('k'):
            self._state.menu_up()
            return "menu_navigate"

        # Menu navigation - down
        if key == NCKEY_DOWN or key == ord('j'):
            self._state.menu_down()
            return "menu_navigate"

        # Menu select
        if key in (NCKEY_ENTER, ASCII_ENTER, ASCII_NEWLINE):
            return "menu_select"

        # Log scroll up (page)
        if key == NCKEY_PGUP or key == ord('['):
            self._state.log_scroll = max(0, self._state.log_scroll - self.PAGE_SCROLL)
            self._state.auto_scroll = False
            return "log_scroll"

        # Log scroll down (page)
        if key == NCKEY_PGDOWN or key == ord(']'):
            self._state.log_scroll += self.PAGE_SCROLL
            return "log_scroll"

        # Log scroll up (single line)
        if key == ord('-'):
            self._state.log_scroll = max(0, self._state.log_scroll - 1)
            self._state.auto_scroll = False
            return "log_scroll"

        # Log scroll down (single line)
        if key in (ord('+'), ord('=')):
            self._state.log_scroll += 1
            return "log_scroll"

        # Jump to bottom
        if key in (ord('g'), ord('G')):
            self._state.auto_scroll = True
            return "log_scroll_bottom"

        return None


# =============================================================================
# TUI - Main TUI class
# =============================================================================

class TUI:
    """
    Main TUI class that integrates all components.

    Handles:
    - Component initialization
    - Status polling
    - Input handling
    - Action dispatch
    - Event loop (without NotCurses rendering for testability)
    """

    def __init__(self, socket_path: Optional[str] = None):
        """
        Initialize the TUI.

        Args:
            socket_path: Path to Unix domain socket. Defaults to SOCKET_PATH.
        """
        self._socket_path = socket_path if socket_path is not None else SOCKET_PATH
        self.running = True

        # Components (initialized in _init_components)
        self.server_manager: Optional[ServerManager] = None
        self.status_poller: Optional[StatusPoller] = None
        self.command_dispatcher: Optional[CommandDispatcher] = None
        self.log_reader: Optional[LogReader] = None
        self.state: Optional[UIState] = None
        self.input_handler: Optional[InputHandler] = None

        # Menu items: (label, hotkey, action_method)
        self.menu_items: List[Tuple[str, str, Callable]] = []

    def _init_components(self):
        """Initialize all business logic components (without NotCurses)."""
        # Create client
        client = UploadControlClient(socket_path=self._socket_path)

        # Create components
        self.server_manager = ServerManager(socket_path=self._socket_path)
        self.status_poller = StatusPoller(client=client)
        self.command_dispatcher = CommandDispatcher(client=client)
        self.log_reader = LogReader()
        self.state = UIState()

        # Add log_scroll attribute to state if not present
        if not hasattr(self.state, 'log_scroll'):
            self.state.log_scroll = 0

        # Add batch_size attribute to state if not present
        if not hasattr(self.state, 'batch_size'):
            self.state.batch_size = 10

        # Define menu items - matches upload_nc.py
        self.menu_items = [
            ("Launch Browser", "1", self.do_launch),
            ("Start Uploads", "2", self.do_start),
            ("Pause", "3", self.do_pause),
            ("Resume", "4", self.do_resume),
            ("Skip Video", "5", self.do_skip),
            ("Stop After Current", "6", self.do_stop),
            ("Kill Browser", "7", self.do_kill_browser),
            ("Clear Log", "8", self.do_clear_log),
            ("Refresh Status", "R", self.do_refresh),
            ("Shutdown Server", "9", self.do_shutdown),
            ("Quit", "Q", self.do_quit),
        ]

        self.input_handler = InputHandler(self.state, self.menu_items)

    def _poll_status(self):
        """Poll status from server and update state."""
        status = self.status_poller.poll_once()
        if status is not None:
            self.state.update_from_status(status)
            self.state.set_connected(True)
        else:
            self.state.set_connected(False)

    def _read_logs(self) -> List[str]:
        """Read new logs and return all cached logs."""
        self.log_reader.read_new()  # Populate cache with new entries
        return self.log_reader.get_all()

    # === Action Methods ===

    def do_pause(self):
        """Pause the automation."""
        result = self.command_dispatcher.pause()
        if result.success:
            shared_log.log("[INFO] Paused")
        else:
            shared_log.log(f"[ERROR] Pause failed: {result.error}")

    def do_resume(self):
        """Resume the automation."""
        result = self.command_dispatcher.resume()
        if result.success:
            shared_log.log("[INFO] Resumed")
        else:
            shared_log.log(f"[ERROR] Resume failed: {result.error}")

    def do_skip(self):
        """Skip the current video."""
        result = self.command_dispatcher.skip()
        if result.success:
            shared_log.log("[INFO] Skipping current video")
        else:
            shared_log.log(f"[ERROR] Skip failed: {result.error}")

    def do_stop(self):
        """Stop the current batch."""
        result = self.command_dispatcher.stop()
        if result.success:
            shared_log.log("[INFO] Stopping after current video")
        else:
            shared_log.log(f"[ERROR] Stop failed: {result.error}")

    def do_quit(self):
        """Quit the client only (server keeps running)."""
        self.running = False
        shared_log.log("[INFO] Quitting client (server still running)")

    def do_shutdown(self):
        """Shutdown: quit uploads and terminate the server."""
        shared_log.log("[INFO] Shutting down server...")

        # Send quit command to stop uploads gracefully
        result = self.command_dispatcher.quit()
        if result.success:
            shared_log.log("[INFO] Quit command sent to server")
        else:
            shared_log.log(f"[WARNING] Quit command failed: {result.error}")

        # Terminate the server process if we launched it
        if self.server_manager._process is not None:
            try:
                self.server_manager._process.terminate()
                self.server_manager._process.wait(timeout=5)
                shared_log.log("[INFO] Server process terminated")
            except Exception as e:
                shared_log.log(f"[WARNING] Failed to terminate server: {e}")
                try:
                    self.server_manager._process.kill()
                    shared_log.log("[INFO] Server process killed")
                except Exception:
                    pass

        self.running = False
        shared_log.log("[INFO] Shutdown complete")

    def do_launch(self):
        """Launch browser - in client mode, this starts uploads which launches browser."""
        # In client mode, "Launch Browser" just starts uploads since server controls browser
        self.do_start()

    def do_start(self):
        """Start the automation with current batch settings."""
        batch_size = getattr(self.state, 'batch_size', 10)
        spread_hours = getattr(self.state, 'spread_hours', 0.0)
        result = self.command_dispatcher.start(
            batch_size=batch_size,
            spread_hours=spread_hours
        )
        if result.success:
            shared_log.log(f"[INFO] Starting (batch: {batch_size}, spread: {spread_hours}h)")
        else:
            shared_log.log(f"[ERROR] Start failed: {result.error}")

    def do_kill_browser(self):
        """Kill browser - in client mode, sends quit to server."""
        shared_log.log("[INFO] Sending quit to server (kills browser)")
        result = self.command_dispatcher.quit()
        if result.success:
            shared_log.log("[INFO] Quit command sent")
        else:
            shared_log.log(f"[WARNING] Quit failed: {result.error}")

    def do_clear_log(self):
        """Clear the log display."""
        # Reset log scroll to show fresh content
        self.state.log_scroll = 0
        self.state.auto_scroll = True
        shared_log.log("[INFO] Log display cleared")

    def do_refresh(self):
        """Refresh status from server, re-syncing batch configuration if running."""
        shared_log.log("[INFO] Refreshing status from server...")

        # Force immediate poll
        status = self.status_poller.poll_once()

        if status is not None:
            # Re-sync batch settings if server has active batch
            self.state.update_from_status(status, is_initial_sync=True)
            self.state.set_connected(True)

            if status.upload_started:
                shared_log.log(
                    f"[INFO] Refreshed: batch={self.state.batch_size}, "
                    f"spread={self.state.spread_hours}h, "
                    f"progress={self.state.processed_count}/{self.state.total_videos}"
                )
            else:
                shared_log.log("[INFO] Refreshed: server idle (no batch running)")
        else:
            self.state.set_connected(False)
            shared_log.log("[WARNING] Refresh failed - server not responding")

    def execute_menu_action(self):
        """Execute the currently selected menu action."""
        if 0 <= self.state.menu_index < len(self.menu_items):
            _, _, action = self.menu_items[self.state.menu_index]
            action()

    def confirm_batch_input(self):
        """Confirm batch input and update state."""
        value = self.state.confirm_batch_input()
        if value is not None:
            self.state.batch_size = value
            shared_log.log(f"[INFO] Batch size set to {value}")

    def confirm_spread_input(self):
        """Confirm spread input and update state."""
        value = self.state.confirm_spread_input()
        if value is not None:
            self.state.spread_hours = value
            shared_log.log(f"[INFO] Spread hours set to {value}")

    def process_action(self, action: str):
        """
        Process an action string from InputHandler.

        Args:
            action: Action string to process.
        """
        if action == "menu_select":
            self.execute_menu_action()
        elif action.startswith("menu_hotkey_"):
            # Menu hotkey pressed - execute the action directly
            self.execute_menu_action()
        elif action == "batch_input_confirm":
            self.confirm_batch_input()
        elif action == "spread_input_confirm":
            self.confirm_spread_input()
        # Other actions (menu_navigate, log_scroll, etc.) are handled by state changes

    def tick(self):
        """
        One iteration of the event loop.

        Polls status and reads logs.
        """
        self._poll_status()
        self._read_logs()


# =============================================================================
# NotCurses Rendering Layer
# =============================================================================

class NotCursesTUI(TUI):
    """
    TUI with NotCurses rendering.

    Extends TUI with actual terminal rendering via NotCurses FFI.
    """

    def __init__(self, socket_path: Optional[str] = None):
        """Initialize NotCursesTUI."""
        super().__init__(socket_path)
        self.nc = None
        self.stdplane = None
        self.lp = None  # Left panel
        self.rp = None  # Right panel
        self.rows = 0
        self.cols = 0
        self.lp_width = 38
        self.rp_width = 0

    def start(self):
        """Start NotCurses and create panels."""
        from notcurses.notcurses import ffi, lib

        self._init_components()

        # Ensure server is running before starting UI
        if not self.server_manager.is_server_running():
            shared_log.log("[INFO] Server not running, launching...")
            if self.server_manager.ensure_server_running():
                shared_log.log("[INFO] Server launched successfully")
            else:
                shared_log.log("[WARNING] Failed to launch server - will retry on connect")

        # Fetch initial status to sync batch configuration from server
        self._fetch_initial_status()

        opts = ffi.new("notcurses_options *")
        opts.flags = lib.NCOPTION_SUPPRESS_BANNERS

        self.nc = lib.notcurses_init(opts, ffi.NULL)
        if self.nc == ffi.NULL:
            raise RuntimeError("notcurses init failed")

        self.stdplane = lib.notcurses_stdplane(self.nc)

        # Get dimensions
        r = ffi.new("unsigned *")
        c = ffi.new("unsigned *")
        lib.ncplane_dim_yx(self.stdplane, r, c)
        self.rows = r[0]
        self.cols = c[0]

        # Disable scrolling and cursor
        lib.ncplane_set_scrolling(self.stdplane, 0)
        lib.notcurses_cursor_disable(self.nc)

        # Create panels
        self.rp_width = self.cols - self.lp_width

        # Left panel
        lp_opts = ffi.new("ncplane_options *")
        lp_opts.y = 0
        lp_opts.x = 0
        lp_opts.rows = self.rows
        lp_opts.cols = self.lp_width
        lp_opts.flags = 0
        self.lp = lib.ncplane_create(self.stdplane, lp_opts)
        lib.ncplane_set_scrolling(self.lp, 0)

        # Right panel
        rp_opts = ffi.new("ncplane_options *")
        rp_opts.y = 0
        rp_opts.x = self.lp_width
        rp_opts.rows = self.rows
        rp_opts.cols = self.rp_width
        rp_opts.flags = 0
        self.rp = lib.ncplane_create(self.stdplane, rp_opts)
        lib.ncplane_set_scrolling(self.rp, 0)

        # Log startup
        shared_log.log("=== NC Client Started ===")
        shared_log.log(f"Connected to: {self._socket_path}")

    def stop(self):
        """Stop NotCurses."""
        from notcurses.notcurses import lib

        if self.nc:
            lib.notcurses_stop(self.nc)
            self.nc = None

    def _clean_text(self, text: str) -> str:
        """Remove newlines and control characters."""
        if not isinstance(text, str):
            return str(text)
        text = text.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
        return ''.join(c if ord(c) >= 32 else ' ' for c in text)

    def _putstr(self, plane, y: int, x: int, text: str, max_width: Optional[int] = None):
        """Safe string output with bounds checking."""
        from notcurses.notcurses import lib

        text = self._clean_text(text)
        if max_width:
            text = text[:max_width]
        if text:
            lib.ncplane_putstr_yx(plane, y, x, text.encode('utf-8'))

    def draw_left_panel(self):
        """Draw left panel - menu and status."""
        from notcurses.notcurses import lib

        p = self.lp
        w = self.lp_width
        lib.ncplane_erase(p)

        y = 0

        # Header
        lib.ncplane_set_fg_rgb8(p, 0, 255, 255)
        self._putstr(p, y, 1, "=== NC CLIENT ===", w - 2)
        y += 2

        # Connection status
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        self._putstr(p, y, 1, "Status:")
        if self.state.connected:
            lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
            self._putstr(p, y, 9, "CONNECTED")
        else:
            lib.ncplane_set_fg_rgb8(p, 255, 80, 80)
            self._putstr(p, y, 9, "DISCONNECTED")
        y += 2

        # Server state
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        self._putstr(p, y, 1, f"Server: {self.state.server_state}")
        y += 1

        if self.state.browser_launched:
            lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
            self._putstr(p, y, 1, "Browser: READY")
        else:
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            self._putstr(p, y, 1, "Browser: not started")
        y += 1

        if self.state.upload_started:
            if self.state.is_paused:
                lib.ncplane_set_fg_rgb8(p, 255, 165, 0)
                self._putstr(p, y, 1, "Uploads: PAUSED")
            else:
                lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
                self._putstr(p, y, 1, "Uploads: RUNNING")
        else:
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            self._putstr(p, y, 1, "Uploads: idle")
        y += 2

        # Show RUNNING BATCH info if a batch is in progress
        if self.state.server_batch_size is not None:
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            self._putstr(p, y, 1, "RUNNING BATCH")
            y += 1
            lib.ncplane_set_fg_rgb8(p, 0, 200, 255)
            spread_str = f"{self.state.server_spread_hours:.1f}h" if self.state.server_spread_hours else "0h"
            self._putstr(p, y, 1, f"  Size: {self.state.server_batch_size}  Spread: {spread_str}")
            y += 2

        # Next batch settings (editable) - label changes based on context
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        if self.state.server_batch_size is not None:
            self._putstr(p, y, 1, "NEXT BATCH (edit)")
        else:
            self._putstr(p, y, 1, "BATCH SETTINGS")
        y += 1

        # Batch size (editable)
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        self._putstr(p, y, 1, "  Size:")
        if self.state.batch_input_mode:
            lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
            if self.state.batch_input_buffer:
                lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
                self._putstr(p, y, 9, f"[{self.state.batch_input_buffer}_]")
                hint_x = 9 + len(self.state.batch_input_buffer) + 4
            else:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                self._putstr(p, y, 9, "[_]")
                hint_x = 13
            lib.ncplane_set_bg_default(p)
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            self._putstr(p, y, hint_x, "Enter/Esc")
        else:
            lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
            self._putstr(p, y, 9, str(self.state.batch_size))
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            self._putstr(p, y, 9 + len(str(self.state.batch_size)) + 1, "(B)")
        y += 1

        # Spread hours (editable)
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        self._putstr(p, y, 1, "  Spread:")
        if self.state.spread_input_mode:
            lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
            if self.state.spread_input_buffer:
                lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
                self._putstr(p, y, 11, f"[{self.state.spread_input_buffer}_]")
                hint_x = 11 + len(self.state.spread_input_buffer) + 4
            else:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                self._putstr(p, y, 11, "[_]")
                hint_x = 15
            lib.ncplane_set_bg_default(p)
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            self._putstr(p, y, hint_x, "Enter/Esc")
        else:
            lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
            spread_str = f"{self.state.spread_hours:.1f}h" if self.state.spread_hours > 0 else "0h"
            self._putstr(p, y, 11, spread_str)
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            self._putstr(p, y, 11 + len(spread_str) + 1, "(S)")
        y += 1

        # Next upload time (when waiting/spread timing)
        if self.state.is_waiting and self.state.waiting_until:
            wait_delta = self.state.waiting_until - datetime.now()
            wait_mins = max(0, wait_delta.total_seconds() / 60)
            lib.ncplane_set_fg_rgb8(p, 255, 200, 0)
            self._putstr(p, y, 1, f"Next: {wait_mins:.1f} min")
            y += 1
        y += 1

        # Progress
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        self._putstr(p, y, 1, "PROGRESS", w - 2)
        y += 1

        lib.ncplane_set_fg_rgb8(p, 0, 200, 255)
        self._putstr(p, y, 1, f"Videos: {self.state.processed_count}/{self.state.total_videos}")
        y += 1

        lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
        self._putstr(p, y, 1, f"Success: {self.state.success_count}")
        lib.ncplane_set_fg_rgb8(p, 255, 80, 80)
        self._putstr(p, y, 16, f"Failed: {self.state.failure_count}")
        y += 1

        # Batch ETA
        eta_rel, eta_abs = self.state.calculate_batch_eta()
        if eta_rel and eta_abs:
            lib.ncplane_set_fg_rgb8(p, 180, 180, 255)
            self._putstr(p, y, 1, f"Batch ETA: {eta_rel} ({eta_abs})")
            y += 1
        y += 1

        # Current video
        if self.state.current_video:
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            self._putstr(p, y, 1, "CURRENT VIDEO", w - 2)
            y += 1
            lib.ncplane_set_fg_rgb8(p, 255, 255, 255)
            title = str(self.state.current_video)[:w - 3]
            self._putstr(p, y, 1, title)
            y += 1
            if self.state.current_id:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                self._putstr(p, y, 1, f"ID: {self.state.current_id}")
            y += 2

        # Separator
        lib.ncplane_set_fg_rgb8(p, 60, 60, 60)
        self._putstr(p, y, 0, "-" * w)
        y += 1

        # Menu
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        self._putstr(p, y, 1, "MENU (Up/Dn + Enter, or hotkey)")
        y += 1

        for i, (label, hotkey, _) in enumerate(self.menu_items):
            if y >= self.rows - 1:
                break

            if i == self.state.menu_index:
                lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
                lib.ncplane_set_fg_rgb8(p, 255, 255, 255)
                self._putstr(p, y, 1, f"> [{hotkey}] {label}")
                lib.ncplane_set_bg_default(p)
            else:
                lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
                self._putstr(p, y, 1, f"  [{hotkey}] {label}")
            y += 1

        # Bottom keys
        lib.ncplane_set_fg_rgb8(p, 60, 60, 60)
        self._putstr(p, y, 0, "-" * w)
        y += 1
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        self._putstr(p, y, 1, "KEYS")
        y += 1
        lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
        self._putstr(p, y, 1, "B  Edit batch size")
        y += 1
        self._putstr(p, y, 1, "S  Edit spread hours")
        y += 1
        self._putstr(p, y, 1, "R  Refresh status")
        y += 1
        self._putstr(p, y, 1, "1-9  Menu hotkeys")
        y += 1
        self._putstr(p, y, 1, "Up/Dn  Navigate menu")
        y += 1
        self._putstr(p, y, 1, "[/]  Scroll log 10 lines")
        y += 1
        self._putstr(p, y, 1, "-/+  Scroll log 1 line")
        y += 1
        self._putstr(p, y, 1, "G  Jump to bottom")
        y += 1
        self._putstr(p, y, 1, "Q  Quit")

        lib.ncplane_set_fg_default(p)
        lib.ncplane_set_bg_default(p)

    def draw_right_panel(self):
        """Draw right panel - log output."""
        from notcurses.notcurses import lib

        p = self.rp
        w = self.rp_width
        lib.ncplane_erase(p)

        # Header
        lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
        self._putstr(p, 0, 1, "=== LOG ===", w - 2)

        # Get logs - explicitly read new entries first
        self.log_reader.read_new()
        lines = self.log_reader.get_all()
        content_height = self.rows - 2

        max_scroll = max(0, len(lines) - content_height)

        # Auto-scroll to bottom
        if self.state.auto_scroll:
            self.state.log_scroll = max_scroll

        # Clamp scroll
        self.state.log_scroll = max(0, min(self.state.log_scroll, max_scroll))

        # Re-enable auto-scroll if at bottom
        if self.state.log_scroll >= max_scroll:
            self.state.auto_scroll = True

        # Draw lines
        for i in range(content_height):
            y = i + 1
            idx = self.state.log_scroll + i

            if idx < len(lines):
                line = self._clean_text(lines[idx])[:w - 2]

                # Color based on content
                if "ERROR" in line or "FAIL" in line:
                    lib.ncplane_set_fg_rgb8(p, 255, 80, 80)
                elif "WARNING" in line:
                    lib.ncplane_set_fg_rgb8(p, 255, 200, 0)
                elif "SUCCESS" in line or "INFO" in line:
                    lib.ncplane_set_fg_rgb8(p, 0, 200, 255)
                elif line.startswith("="):
                    lib.ncplane_set_fg_rgb8(p, 0, 255, 255)
                else:
                    lib.ncplane_set_fg_rgb8(p, 180, 180, 180)

                self._putstr(p, y, 1, line)

        # Scroll indicator
        lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
        if len(lines) > content_height:
            pct = int((self.state.log_scroll / max(1, max_scroll)) * 100) if max_scroll > 0 else 100
            self._putstr(p, self.rows - 1, 1, f"[{self.state.log_scroll + 1}/{len(lines)}, {pct}%]")
        else:
            self._putstr(p, self.rows - 1, 1, f"[{len(lines)} lines]")

        lib.ncplane_set_fg_default(p)

    def render(self):
        """Render both panels."""
        from notcurses.notcurses import lib

        self.draw_left_panel()
        self.draw_right_panel()
        lib.notcurses_render(self.nc)

    def handle_input(self):
        """Handle ALL pending keyboard input events."""
        from notcurses.notcurses import ffi, lib

        ni = ffi.new("ncinput *")
        max_events = 50  # Safety limit to prevent infinite loop

        for _ in range(max_events):
            key = lib.notcurses_get_nblock(self.nc, ni)

            if key == 0 or key == ffi.cast("uint32_t", -1):
                break  # No more events in queue

            # Filter out key release events (fixes double-keypress in Kitty terminal)
            # NCTYPE_RELEASE = 3 in the ncintype_e enum
            if ni.evtype == 3:
                continue

            # Filter out key repeat events (Kitty sends these rapidly)
            # NCTYPE_REPEAT = 2 in the ncintype_e enum
            if ni.evtype == 2:
                continue

            action = self.input_handler.handle_key(key)
            if action:
                self.process_action(action)

    def _fetch_initial_status(self):
        """
        Fetch initial status from server to sync batch configuration.

        This ensures we display the correct batch settings when connecting
        to an already-running batch. If no batch is running, client keeps
        its own default settings.
        """
        status = self.status_poller.poll_once()
        if status is not None:
            self.state.update_from_status(status, is_initial_sync=True)
            self.state.set_connected(True)
            if status.upload_started:
                shared_log.log(
                    f"[INFO] Synced with running batch: size={self.state.batch_size}, "
                    f"spread={self.state.spread_hours}h"
                )
            else:
                shared_log.log("[INFO] Connected to server (no batch running)")
        else:
            self.state.set_connected(False)
            shared_log.log("[INFO] Server not responding - using default settings")

    def run(self):
        """Main event loop."""
        try:
            self.start()
            while self.running:
                self.handle_input()
                self.tick()
                self.render()
                time.sleep(0.033)  # ~30 FPS
        except KeyboardInterrupt:
            shared_log.log("[INFO] Interrupted")
        finally:
            self.stop()


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    """Main entry point for nc_client."""
    import locale
    locale.setlocale(locale.LC_ALL, "")

    tui = NotCursesTUI()
    tui.run()


if __name__ == "__main__":
    main()
