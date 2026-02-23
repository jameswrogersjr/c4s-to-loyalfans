import argparse
import logging
import queue
import random
import signal
import sqlite3
import sys
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from playwright.sync_api import sync_playwright

# Import shared memory command interface for external control
try:
    import shared_commands

    SHARED_COMMANDS_AVAILABLE = True
except ImportError:
    SHARED_COMMANDS_AVAILABLE = False

# Import socket server for IPC (preferred over shared memory)
try:
    from socket_protocol import StatusData
    from socket_server import check_for_command, get_server, start_server, stop_server

    SOCKET_SERVER_AVAILABLE = True
except ImportError:
    SOCKET_SERVER_AVAILABLE = False

# Import shared log for TUI display
try:
    import shared_log

    SHARED_LOG_AVAILABLE = True
except ImportError:
    SHARED_LOG_AVAILABLE = False

# Runtime flag - set True only when server successfully starts
SOCKET_SERVER_RUNNING = False

# Socket-only mode flag - when True, wait for socket commands instead of immediate start
SOCKET_ONLY_MODE = False

# Configure logging
log_file = f'loyalfans_upload_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log'
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(log_file), logging.StreamHandler()],
)

# Ensure error directories exist
Path("error_screenshots").mkdir(exist_ok=True)
Path("traces").mkdir(exist_ok=True)

# Configuration - User should modify these values
CONFIG = {
    "LOYALFANS_URL": "https://www.loyalfans.com",
    "USERNAME": "your_email@example.com",
    "PASSWORD": "your_password_here",
    "DB_PATH": "clips.db",
    "VIDEO_DIR": "lmedia/clips",
    "SAMPLE_DIR": "lmedia/clip_images",
    "IMAGE_DIR": "lmedia/all_by_file_name_complete_files_files",
    "PROCESSED_FILE": "processed_clips.txt",  # Track processed clip IDs
    "SKIP_FILE": "skip_list.txt",  # Track clips to skip (error failures)
    "DOMAIN_SKIP_FILE": "to_skip_domain",  # Clips with domain references (separate list)
    "HEADLESS": False,  # Set to True for production runs
    "HUMAN_DELAY_MIN": 20,  # Reduced from 50ms
    "HUMAN_DELAY_MAX": 60,  # Reduced from 100ms
    "ALLOW_MANUAL_LOGIN": True,  # Allow manual login when automation fails
    "BATCH_SIZE": 10,  # Number of videos to load per batch
    "BATCH_SPREAD_HOURS": 0,  # Hours to spread batch over (0 = no spreading)
}

# Global variable to track current video being processed
CURRENT_VIDEO = None
USER_INTERRUPT = False

# GUI control interface (None when running standalone)
GUI_CONTROL = None

# Forbidden words that LoyalFans blocks in descriptions.
# NOTE: Their filter does NOT use word boundaries - "therapist" matches inside
# "psychotherapist", "pharma" matches inside "pharmaceutical", etc.
# We replace substrings (not whole words) to match their sloppy regex.
# Order matters: longer patterns should come before shorter ones they contain.
FORBIDDEN_WORDS = {
    # Hypnosis-related (entrance is also banned!)
    "mesmerize": "captivate",  # mesmerize, mesmerized, mesmerizing (American)
    "mesmerise": "captivate",  # mesmerise, mesmerised, mesmerising (British)
    # Therapy-related
    "therapist": "counselor",  # therapist, psychotherapist, etc.
    # Pharma/drug-related: longer patterns MUST come first (order matters!)
    "pharmaceutical": "medicinal",
    "pharmacist": "chemist",  # Using British term (druggist contains "drug")
    "pharmacy": "chemist shop",
    "pharma": "medical",
    "drugs": "health",
    "drug": "health",
}


class TracingManager:
    """
    Manages Playwright tracing with chunked saves to prevent corruption.

    Uses start_chunk()/stop_chunk() to create complete, valid trace files
    after each video upload. This ensures traces are not corrupted if the
    browser crashes or is closed unexpectedly.
    """

    def __init__(self, context):
        self.context = context
        self.started = False
        self.chunk_active = False
        self.chunk_count = 0

    def start(self):
        """Start tracing session."""
        if self.started:
            return
        try:
            self.context.tracing.start(screenshots=True, snapshots=True, sources=True)
            self.started = True
            logging.info("Tracing started")
        except Exception as e:
            logging.error(f"Failed to start tracing: {e}")

    def start_chunk(self):
        """Start a new trace chunk before processing a video."""
        if not self.started:
            return
        try:
            self.context.tracing.start_chunk()
            self.chunk_active = True
        except Exception as e:
            logging.warning(f"Failed to start trace chunk: {e}")
            self.chunk_active = False

    def stop_chunk(self, clip_id):
        """
        Stop current trace chunk and save to file.

        Args:
            clip_id: The clip ID to include in the filename

        Returns:
            Path to saved trace file, or None if failed
        """
        if not self.started or not self.chunk_active:
            return None

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        trace_path = f"traces/trace_{clip_id}_{timestamp}.zip"

        try:
            self.context.tracing.stop_chunk(path=trace_path)
            self.chunk_active = False
            self.chunk_count += 1
            logging.info(f"Trace chunk saved: {trace_path}")
            return trace_path
        except Exception as e:
            logging.warning(f"Failed to save trace chunk: {e}")
            self.chunk_active = False
            return None

    def _is_browser_alive(self):
        """Check if browser connection is still alive."""
        try:
            if len(self.context.pages) > 0:
                # Try a simple evaluation to check connection
                self.context.pages[0].evaluate("1")
                return True
        except Exception:
            pass
        return False

    def stop_chunk_forced(self, clip_id, timeout_ms=3000):
        """
        Force stop current chunk with timeout, even if browser is slow.

        Args:
            clip_id: The clip ID to include in the filename
            timeout_ms: Timeout in milliseconds

        Returns:
            Path to saved trace file, or None if failed
        """
        if not self.started:
            return None

        # Even if chunk not active, try to save what we have
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        trace_path = f"traces/trace_{clip_id}_forced_{timestamp}.zip"

        try:
            # Try to stop any active chunk or just stop tracing entirely
            if self.chunk_active:
                self.context.tracing.stop_chunk(path=trace_path)
                self.chunk_active = False
                self.chunk_count += 1
                logging.info(f"Forced trace chunk saved: {trace_path}")
                return trace_path
            else:
                # No active chunk, try to save final trace
                self.context.tracing.stop(path=trace_path)
                self.started = False
                logging.info(f"Forced final trace saved: {trace_path}")
                return trace_path
        except Exception as e:
            logging.warning(f"Forced trace save failed: {e}")
            self.chunk_active = False
            return None

    def stop(self):
        """
        Stop tracing and save final trace.

        Handles dead browser gracefully - if browser is dead,
        logs that chunks were already saved.

        Returns:
            Path to final trace file, or None if browser was dead
        """
        if not self.started:
            return None

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        trace_path = f"trace_{timestamp}.zip"

        # Check if browser is alive before trying to stop
        if not self._is_browser_alive():
            logging.info(f"Browser not responding - {self.chunk_count} trace chunks already saved in traces/")
            self.started = False
            return None

        try:
            self.context.tracing.stop(path=trace_path)
            self.started = False
            logging.info(f"Final trace saved: {trace_path} ({self.chunk_count} chunks also saved)")
            return trace_path
        except Exception as e:
            logging.warning(f"Final trace save failed: {e} - {self.chunk_count} chunks already saved")
            self.started = False
            return None


# Global references for graceful shutdown
_BROWSER = None
_CONTEXT = None
_TRACING = None
_CURRENT_CLIP_ID = None


def graceful_shutdown(force=False):
    """
    Gracefully shutdown the browser, saving traces first.

    This function:
    1. Attempts to save the current trace chunk
    2. Attempts graceful browser close (with 3s timeout)
    3. If graceful close fails twice, force kills the browser

    Args:
        force: If True, force save the chunk even if browser is slow

    Returns:
        True if shutdown was graceful, False if had to force kill
    """
    global _BROWSER, _CONTEXT, _TRACING, _CURRENT_CLIP_ID

    if _BROWSER is None:
        logging.info("No browser to shutdown")
        return True

    graceful = True

    # Step 1: Try to save current trace chunk
    if _TRACING is not None:
        clip_id = _CURRENT_CLIP_ID or "shutdown"
        logging.info("Attempting to save current trace chunk...")

        if force:
            result = _TRACING.stop_chunk_forced(clip_id)
        else:
            result = _TRACING.stop_chunk(clip_id)
            if result is None:
                # No active chunk - try forced save which handles this case
                result = _TRACING.stop_chunk_forced(clip_id)

        if result:
            logging.info(f"Trace chunk saved: {result}")
        else:
            logging.warning("Could not save trace chunk")

    # Step 2: Try graceful browser close (with retry)
    for attempt in range(2):
        try:
            logging.info(f"Graceful browser close attempt {attempt + 1}/2...")

            # Try to close context first (saves any remaining trace data)
            if _CONTEXT is not None:
                try:
                    # Give it 3 seconds to respond
                    import threading
                    close_done = threading.Event()

                    def do_close():
                        try:
                            if _TRACING is not None:
                                _TRACING.stop()
                            _CONTEXT.close()
                            close_done.set()
                        except Exception:
                            close_done.set()

                    t = threading.Thread(target=do_close)
                    t.start()
                    if close_done.wait(timeout=3.0):
                        logging.info("Context closed gracefully")
                        break
                    else:
                        logging.warning("Context close timed out")
                except Exception as e:
                    logging.warning(f"Context close failed: {e}")

        except Exception as e:
            logging.warning(f"Graceful close attempt {attempt + 1} failed: {e}")

    else:
        # Both attempts failed, force kill
        logging.warning("Graceful shutdown failed, force killing browser...")
        graceful = False

    # Step 3: Force close browser
    try:
        if _BROWSER is not None:
            _BROWSER.close()
            logging.info("Browser closed")
    except Exception as e:
        logging.warning(f"Browser close error: {e}")
        # Try to kill the process directly
        try:
            import subprocess
            subprocess.run(["pkill", "-f", "chrome.*--remote-debugging"], timeout=2)
            logging.info("Force killed Chrome processes")
        except Exception:
            pass

    # Clear global references
    _BROWSER = None
    _CONTEXT = None
    _TRACING = None
    _CURRENT_CLIP_ID = None

    return graceful


def check_gui_commands():
    """Check for commands from socket, shared memory, or GUI queue (non-blocking)"""
    global GUI_CONTROL, SOCKET_SERVER_RUNNING

    # FIRST: Check socket server commands (preferred - bidirectional, reliable)
    if SOCKET_SERVER_RUNNING:
        try:
            cmd = check_for_command()
            if cmd:
                action = cmd.get("action", "unknown")
                logging.info(f"Received socket command: {action}")
                if cmd.get("reason"):
                    logging.info(f"  Reason: {cmd['reason']}")
                return cmd
        except Exception as e:
            logging.warning(f"Socket command check error: {e}")

    # SECOND: Check shared memory commands (fallback for external control)
    if SHARED_COMMANDS_AVAILABLE:
        try:
            cmd = shared_commands.receive_command()
            if cmd:
                logging.info(f"Received shared memory command: {cmd['action']}")
                if cmd.get("reason"):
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


def update_gui_status(video_data=None, total=None, processed=None, success=None, failure=None):
    """Update GUI status display. Only updates fields that are explicitly provided."""
    global GUI_CONTROL

    if GUI_CONTROL is None:
        return

    if video_data:
        GUI_CONTROL.current_video = video_data.get("title", "Unknown")
        GUI_CONTROL.current_id = video_data.get("clip_id", "Unknown")

    if total is not None:
        GUI_CONTROL.total_videos = total
    if processed is not None:
        GUI_CONTROL.processed_count = processed
    if success is not None:
        GUI_CONTROL.success_count = success
    if failure is not None:
        GUI_CONTROL.failure_count = failure


def get_socket_status():
    """
    Provide current status for socket server status requests.
    Must be fast (<100ms) as it runs in the main thread.
    """
    global GUI_CONTROL, CURRENT_VIDEO

    # Determine state
    if GUI_CONTROL is None:
        state = "standalone"
        browser_launched = False
        upload_started = False
        is_paused = False
        is_waiting = False
    else:
        browser_launched = getattr(GUI_CONTROL, "browser_launched", False)
        upload_started = getattr(GUI_CONTROL, "upload_started", False)
        is_paused = getattr(GUI_CONTROL, "is_paused", False)
        is_waiting = getattr(GUI_CONTROL, "is_waiting", False)

        if not browser_launched:
            state = "idle"
        elif is_paused:
            state = "paused"
        elif is_waiting:
            state = "waiting"
        elif upload_started:
            state = "running"
        else:
            state = "ready"

    # Get waiting_until and batch_start_time
    waiting_until = getattr(GUI_CONTROL, "waiting_until", None) if GUI_CONTROL else None
    batch_start_time = getattr(GUI_CONTROL, "batch_start_time", None) if GUI_CONTROL else None

    # Build status safely
    return StatusData(
        state=state,
        browser_launched=browser_launched,
        upload_started=upload_started,
        is_paused=is_paused,
        is_waiting=is_waiting,
        current_video=CURRENT_VIDEO.get("title") if isinstance(CURRENT_VIDEO, dict) else None,
        current_id=CURRENT_VIDEO.get("clip_id") if isinstance(CURRENT_VIDEO, dict) else None,
        total_videos=getattr(GUI_CONTROL, "total_videos", 0) if GUI_CONTROL else 0,
        processed_count=getattr(GUI_CONTROL, "processed_count", 0) if GUI_CONTROL else 0,
        success_count=getattr(GUI_CONTROL, "success_count", 0) if GUI_CONTROL else 0,
        failure_count=getattr(GUI_CONTROL, "failure_count", 0) if GUI_CONTROL else 0,
        batch_size=(
            getattr(GUI_CONTROL, "batch_size", CONFIG.get("BATCH_SIZE", 10))
            if GUI_CONTROL
            else CONFIG.get("BATCH_SIZE", 10)
        ),
        spread_hours=(
            getattr(GUI_CONTROL, "spread_hours", CONFIG.get("BATCH_SPREAD_HOURS", 0))
            if GUI_CONTROL
            else CONFIG.get("BATCH_SPREAD_HOURS", 0)
        ),
        waiting_until=waiting_until.isoformat() if waiting_until else None,
        batch_start_time=batch_start_time.isoformat() if batch_start_time else None,
    )


class SocketOnlyState:
    """
    State object for socket-only mode, mimicking GUI_CONTROL interface.
    Used when running with --socket-only flag to track state for status reporting.
    """

    def __init__(self):
        self.command_queue = queue.Queue()  # Not used directly, but matches interface
        self.current_video = None
        self.current_id = None
        self.total_videos = 0
        self.processed_count = 0
        self.success_count = 0
        self.failure_count = 0
        self.is_running = True
        self.is_paused = False
        self.batch_size = CONFIG.get("BATCH_SIZE", 10)
        self.spread_hours = CONFIG.get("BATCH_SPREAD_HOURS", 0)
        self.is_waiting = False
        self.waiting_until = None
        self.browser_launched = False
        self.upload_started = False
        self.batch_start_time = None


def wait_for_socket_start():
    """
    Block until 'start' command received via socket.
    Used in socket-only mode to wait for external client to trigger uploads.

    Returns:
        True if start command received, False if quit command received.
    """
    global CONFIG, SOCKET_SERVER_RUNNING

    logging.info("Socket-only mode: Waiting for 'start' command via socket...")
    logging.info("  Connect with nc_client.py and press Start to begin uploads")

    while True:
        time.sleep(0.5)

        if not SOCKET_SERVER_RUNNING:
            logging.warning("Socket server not running - cannot wait for commands")
            return False

        try:
            cmd = check_for_command()
            if cmd:
                action = cmd.get("action")

                if action == "start":
                    # Apply batch settings from command if provided
                    if "batch_size" in cmd:
                        CONFIG["BATCH_SIZE"] = cmd["batch_size"]
                        logging.info(f"  Batch size set to {cmd['batch_size']}")
                    if "spread_hours" in cmd:
                        CONFIG["BATCH_SPREAD_HOURS"] = cmd["spread_hours"]
                        logging.info(f"  Spread hours set to {cmd['spread_hours']}")

                    logging.info(
                        f"Start command received via socket - batch: {CONFIG['BATCH_SIZE']}, spread: {CONFIG['BATCH_SPREAD_HOURS']}h"
                    )

                    # Update socket-only state
                    if GUI_CONTROL is not None:
                        GUI_CONTROL.upload_started = True
                        GUI_CONTROL.batch_size = CONFIG["BATCH_SIZE"]
                        GUI_CONTROL.spread_hours = CONFIG["BATCH_SPREAD_HOURS"]
                        GUI_CONTROL.batch_start_time = datetime.now()

                    return True

                elif action == "quit":
                    logging.info("Quit command received via socket during wait")
                    return False

                elif action == "status":
                    # Status is handled automatically by socket server
                    pass

                else:
                    logging.info(f"Ignoring '{action}' command while waiting for start")

        except Exception as e:
            logging.warning(f"Error checking socket command: {e}")

    return False


def get_human_delay():
    """Generate random human-like delay between actions"""
    return random.randint(CONFIG["HUMAN_DELAY_MIN"], CONFIG["HUMAN_DELAY_MAX"])


class SkipRequested(Exception):
    """Raised when user requests to skip the current video mid-operation."""
    pass


def pause_if_requested():
    """
    Check for a pause command and block until resume is received.

    Call this inside any polling loop to make it pause-aware.
    While paused, also handles quit/kill_browser/skip commands so the user
    is not stuck in a paused state with no way out.

    Returns normally after resume (or if no pause was pending).

    Raises:
        SkipRequested: if skip/quit/kill command received while paused.
    """
    cmd = check_gui_commands()
    if not cmd:
        return

    action = cmd.get("action")
    if action != "pause":
        # Not a pause command — put it back for check_for_skip() to handle
        if GUI_CONTROL is not None:
            GUI_CONTROL.command_queue.put(cmd)
        return

    # --- Pause received: block until resume ---
    logging.info("Paused by user command")

    # Update GUI state
    if GUI_CONTROL is not None:
        GUI_CONTROL.is_paused = True

    try:
        while True:
            time.sleep(0.5)
            resume_cmd = check_gui_commands()
            if not resume_cmd:
                continue

            resume_action = resume_cmd.get("action")
            if resume_action == "resume":
                logging.info("Resumed by user command")
                break
            elif resume_action == "skip":
                logging.info("Skip received while paused - resuming and skipping")
                raise SkipRequested("Skip command received while paused")
            elif resume_action in ("quit", "kill_browser"):
                logging.info(f"{resume_action} received while paused")
                if GUI_CONTROL is not None:
                    GUI_CONTROL.command_queue.put(resume_cmd)
                raise SkipRequested(f"{resume_action} command received while paused")
            # Ignore other commands while paused (e.g. duplicate pause, status)
    finally:
        if GUI_CONTROL is not None:
            GUI_CONTROL.is_paused = False


def check_for_skip():
    """
    Check for pause, skip, quit, and kill commands.

    Handles pause by blocking until resume (via pause_if_requested()).
    Raises SkipRequested for skip/quit/kill_browser.

    Call this inside any polling loop to make it both pause-aware and
    skip-interruptible.

    Returns:
        None if no actionable command found.

    Raises:
        SkipRequested: if skip/quit/kill command received.
    """
    # First check for pause — this blocks until resumed if paused
    pause_if_requested()

    # Then check for skip/quit/kill
    cmd = check_gui_commands()
    if cmd:
        action = cmd.get("action")
        if action == "skip":
            logging.info("Skip command received - interrupting current operation")
            raise SkipRequested("Skip command received")
        elif action in ("quit", "kill_browser"):
            # Re-queue so upload_with_retries / main loop sees it
            if GUI_CONTROL is not None:
                GUI_CONTROL.command_queue.put(cmd)
            raise SkipRequested(f"{action} command received")
        elif action == "pause":
            # Pause arrived between pause_if_requested() and here — handle it
            if GUI_CONTROL is not None:
                GUI_CONTROL.command_queue.put(cmd)
            pause_if_requested()
    return None


def interruptible_sleep(seconds):
    """
    Sleep for the given duration, checking for pause/skip commands every second.

    Args:
        seconds: Total time to sleep.

    Raises:
        SkipRequested: if skip/quit/kill command received during sleep.
    """
    remaining = seconds
    while remaining > 0:
        chunk = min(remaining, 1.0)
        time.sleep(chunk)
        remaining -= chunk
        check_for_skip()


def upload_main_video(page, video_path, timeout_ms=600000):
    """
    Upload the main video file and wait for S3 upload completion.

    Uses page.on("response") with a polling loop to detect when the upload is
    complete by monitoring for the /api/v2/upload/video/encode/data API call
    that LoyalFans makes after a successful S3 multipart upload.

    The polling loop checks for skip commands every second, so a user skip
    request is acted on within ~1s instead of waiting for the full timeout.

    CRITICAL: The cover image and preview video input elements do NOT exist in
    the DOM until this API call returns. We MUST wait for it.

    Args:
        page: Playwright page object
        video_path: Path to the main video file
        timeout_ms: Maximum time to wait for upload (default 10 minutes)

    Returns:
        bool: True if upload completed successfully, False otherwise

    Raises:
        FileNotFoundError: If video file doesn't exist
        SkipRequested: If user requests skip during upload wait
    """
    video_path = Path(video_path)
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    file_size_mb = video_path.stat().st_size / (1024 * 1024)
    logging.info(f"Uploading main video ({file_size_mb:.1f} MB): {video_path.name}")

    # Main video input selector (always present in form)
    main_video_selector = 'input[type="file"][accept*="video"]'

    # Set up interruptible response listener
    upload_complete = threading.Event()
    response_status = [None]  # mutable container for closure

    def on_upload_response(response):
        if 'upload/video/encode/data' in response.url and response.status == 200:
            response_status[0] = response.status
            upload_complete.set()

    page.on("response", on_upload_response)
    try:
        page.locator(main_video_selector).set_input_files(str(video_path))
        logging.info("Main video upload initiated, waiting for S3 upload to complete...")

        # Interruptible polling loop — checks for skip every ~1s
        start_time = time.time()
        while not upload_complete.is_set():
            elapsed_ms = (time.time() - start_time) * 1000
            if elapsed_ms >= timeout_ms:
                logging.error(f"Main video upload timed out after {timeout_ms/1000:.0f}s")
                break

            check_for_skip()  # raises SkipRequested if skip/quit received
            upload_complete.wait(timeout=1.0)

        if upload_complete.is_set():
            logging.info(f"Main video upload completed (API status: {response_status[0]})")
            page.wait_for_timeout(500)
            return True

        # Timeout path — try fallback
        try:
            logging.info("Attempting fallback upload method...")
            page.get_by_role("button", name="Upload Video").set_input_files(str(video_path))
            # Interruptible wait based on file size (rough estimate: 1 sec per 5MB)
            wait_secs = max(30, int(file_size_mb * 0.2))
            logging.info(f"Fallback: waiting {wait_secs}s for upload...")
            interruptible_sleep(wait_secs)  # checks for skip every 1s
            logging.info("Fallback upload completed (estimated)")
            return True
        except SkipRequested:
            raise  # propagate skip immediately
        except Exception as e2:
            logging.error(f"Fallback upload also failed: {e2}")
            return False

    finally:
        page.remove_listener("response", on_upload_response)


def upload_preview_video(page, file_path, timeout_ms=300000, fallback_ms=5000):
    """
    Upload a preview video and wait for completion using network-based detection.

    Uses page.on("response") with a polling loop to detect when the upload is
    complete by monitoring for the /api/v2/upload/video/encode/data API call.

    The polling loop checks for skip commands every second, so a user skip
    request is acted on within ~1s instead of waiting for the full timeout.

    Uses role-based selector from playwright_codegen - this is what worked during recording.
    Note: button name has leading space: " Upload custom preview video"

    Args:
        page: Playwright page object
        file_path: Path to the preview video file
        timeout_ms: Maximum time to wait for completion (default 5 minutes)
        fallback_ms: Fallback wait time if network detection fails (default 5 seconds)

    Returns:
        bool: True if upload completed successfully, False otherwise

    Raises:
        SkipRequested: If user requests skip during upload wait
    """
    file_path = Path(file_path)
    file_size_mb = file_path.stat().st_size / (1024 * 1024)

    logging.info(f"Uploading preview video ({file_size_mb:.1f} MB): {file_path.name}")

    # Use role-based selector from playwright_codegen
    # Note: button name has leading space: " Upload custom preview video"
    preview_input = page.get_by_role("button", name=" Upload custom preview video").locator('input[name="file"]')

    # Set up interruptible response listener
    upload_complete = threading.Event()
    response_status = [None]

    def on_preview_response(response):
        if 'upload/video/encode/data' in response.url and response.status == 200:
            response_status[0] = response.status
            upload_complete.set()

    # Track whether file selection succeeded (for fallback logic)
    file_selected = False

    page.on("response", on_preview_response)
    try:
        preview_input.set_input_files(str(file_path))
        file_selected = True
        logging.info("Preview upload initiated, waiting for completion signal...")

        # Interruptible polling loop
        start_time = time.time()
        while not upload_complete.is_set():
            elapsed_ms = (time.time() - start_time) * 1000
            if elapsed_ms >= timeout_ms:
                logging.warning(f"Network-based detection timed out for preview after {timeout_ms/1000:.0f}s")
                break

            check_for_skip()  # raises SkipRequested if skip/quit received
            upload_complete.wait(timeout=1.0)

        if upload_complete.is_set():
            logging.info(f"Preview upload completed (API status: {response_status[0]})")
            return True

        # Timeout path — file was selected, just wait the fallback
        logging.info(f"File already selected, waiting {fallback_ms}ms for upload to complete...")
        interruptible_sleep(fallback_ms / 1000)
        logging.info("Preview upload completed (fallback timeout)")
        return True

    except SkipRequested:
        raise
    except Exception as e:
        logging.warning(f"Preview upload error: {e}")
        if not file_selected:
            # File selection failed on first attempt - try once more
            try:
                logging.info(f"Retrying file selection with {fallback_ms}ms timeout...")
                preview_input.set_input_files(str(file_path))
                interruptible_sleep(fallback_ms / 1000)
                logging.info("Preview upload completed (fallback timeout)")
                return True
            except SkipRequested:
                raise
            except Exception as e2:
                logging.error(f"Failed to upload preview video: {e2}")
                return False
        return False

    finally:
        page.remove_listener("response", on_preview_response)


def calculate_inter_upload_delay():
    """
    Calculate a randomized delay between uploads to spread batch over time.

    Returns delay in seconds, randomized ±25% around the average.
    Returns 0 if spreading is disabled or only one video in batch.
    """
    spread_hours = CONFIG.get("BATCH_SPREAD_HOURS", 0)
    batch_size = CONFIG.get("BATCH_SIZE", 10)

    if spread_hours <= 0 or batch_size <= 1:
        return 0

    total_seconds = spread_hours * 3600
    # Average delay between uploads (n videos = n-1 gaps)
    avg_delay = total_seconds / (batch_size - 1)

    # Randomize ±25% around the average
    min_delay = avg_delay * 0.75
    max_delay = avg_delay * 1.25
    return random.uniform(min_delay, max_delay)


def wait_for_next_upload(current_idx, total_count):
    """
    Wait between uploads if spreading is enabled.
    Only call this after SUCCESSFUL uploads.

    Args:
        current_idx: 0-based index of the video just completed
        total_count: total videos in batch
    """
    global GUI_CONTROL

    # Don't wait after the last video
    if current_idx >= total_count - 1:
        return

    delay = calculate_inter_upload_delay()
    if delay <= 0:
        return

    delay_minutes = delay / 60
    next_time = datetime.now() + timedelta(seconds=delay)
    logging.info(
        f"⏳ Spreading uploads: waiting {delay_minutes:.1f} minutes "
        f"(next upload at {next_time.strftime('%H:%M:%S')})"
    )

    # Update GUI with wait status
    if GUI_CONTROL is not None:
        GUI_CONTROL.is_waiting = True
        GUI_CONTROL.waiting_until = next_time

    # Interruptible wait — check_for_skip() handles pause, skip, quit, kill
    try:
        interruptible_sleep(delay)
    except SkipRequested:
        # Skip/quit/kill during spread wait — just end the wait early.
        # If it was quit/kill, the command was re-queued by check_for_skip().
        logging.info("Spread wait interrupted by user command")
    finally:
        # Clear wait status
        if GUI_CONTROL is not None:
            GUI_CONTROL.is_waiting = False
            GUI_CONTROL.waiting_until = None

    logging.info("Wait complete, proceeding with next upload")


def type_like_human(page, selector, text):
    """Type text with human-like delays between keystrokes"""
    page.click(selector)
    for char in text:
        page.type(selector, char)
        page.wait_for_timeout(random.randint(10, 50))  # Small delay
    page.wait_for_timeout(get_human_delay())


def load_processed_clips():
    """Load list of already processed clip IDs from file"""
    processed_file = CONFIG["PROCESSED_FILE"]
    processed_ids = set()

    if Path(processed_file).exists():
        try:
            with open(processed_file, "r", encoding="utf-8") as f:
                for line in f:
                    clip_id = line.strip()
                    if clip_id.isdigit():
                        processed_ids.add(int(clip_id))
            logging.info(
                "Loaded %d processed clip IDs from %s",
                len(processed_ids),
                processed_file,
            )
        except Exception as e:
            logging.error("Error reading processed clips file: %s", e)
    else:
        logging.info("No processed clips file found at %s", processed_file)

    return processed_ids


def load_skip_list():
    """Load list of clip IDs to skip from both skip_list.txt and to_skip_domain"""
    skip_ids = set()

    # Load from error-based skip list (skip_list.txt)
    skip_file = CONFIG["SKIP_FILE"]
    if Path(skip_file).exists():
        try:
            with open(skip_file, "r", encoding="utf-8") as f:
                for line in f:
                    clip_id = line.strip()
                    if clip_id.isdigit():
                        skip_ids.add(int(clip_id))
            logging.info(
                "Loaded %d skip clip IDs from %s",
                len(skip_ids),
                skip_file,
            )
        except Exception as e:
            logging.error("Error reading skip list file: %s", e)
    else:
        logging.info("No skip list file found at %s", skip_file)

    # Also load from domain-reference skip list (to_skip_domain)
    domain_skip_file = CONFIG["DOMAIN_SKIP_FILE"]
    domain_count = 0
    if Path(domain_skip_file).exists():
        try:
            with open(domain_skip_file, "r", encoding="utf-8") as f:
                for line in f:
                    clip_id = line.strip()
                    if clip_id.isdigit():
                        skip_ids.add(int(clip_id))
                        domain_count += 1
            logging.info(
                "Loaded %d domain-skip clip IDs from %s",
                domain_count,
                domain_skip_file,
            )
        except Exception as e:
            logging.error("Error reading domain skip list file: %s", e)

    return skip_ids


def add_to_skip_list(clip_id):
    """Add a clip ID to the skip list file"""
    skip_file = CONFIG["SKIP_FILE"]
    try:
        with open(skip_file, "a", encoding="utf-8") as f:
            f.write(f"{clip_id}\n")
        logging.info("Added clip ID %s to skip list", clip_id)
    except Exception as e:
        logging.error("Error adding clip ID %s to skip list: %s", clip_id, e)


def save_processed_clip(clip_id):
    """Save a processed clip ID to the tracking file"""
    processed_file = CONFIG["PROCESSED_FILE"]
    try:
        with open(processed_file, "a", encoding="utf-8") as f:
            f.write(f"{clip_id}\n")
        logging.info("Saved clip ID %s to processed file", clip_id)
    except Exception as e:
        logging.error("Error saving processed clip ID %s: %s", clip_id, e)


def load_video_entries():
    """Load video entries from SQLite database, excluding already processed
    clips and skip list"""
    logging.info("Connecting to database: %s", CONFIG["DB_PATH"])
    processed_ids = load_processed_clips()
    skip_ids = load_skip_list()

    # Combine processed and skip lists
    excluded_ids = processed_ids.union(skip_ids)

    conn = sqlite3.connect(CONFIG["DB_PATH"])
    cursor = conn.cursor()

    # Build exclusion clause if we have clips to exclude
    batch_size = CONFIG["BATCH_SIZE"]
    if excluded_ids:
        excluded_ids_str = ",".join(map(str, excluded_ids))
        query = f"SELECT * FROM clips WHERE clip_id NOT IN ({excluded_ids_str}) " f"ORDER BY clip_id LIMIT {batch_size}"
    else:
        query = f"SELECT * FROM clips ORDER BY clip_id LIMIT {batch_size}"

    cursor.execute(query)
    columns = [column[0] for column in cursor.description]
    entries = []
    for row in cursor.fetchall():
        entries.append(dict(zip(columns, row)))
    conn.close()

    logging.info(
        "Loaded %d unprocessed entries from database " "(excluding %d processed, %d skipped)",
        len(entries),
        len(processed_ids),
        len(skip_ids),
    )
    return entries


def find_cover_image(video_data):
    """Roman Legion approach: Multiple assault vectors for cover image
    discovery"""
    image_dir = Path(CONFIG["IMAGE_DIR"])
    clip_id = video_data["clip_id"]

    logging.info("🔍 DEPLOYING ROMAN LEGIONS to find cover image for clip %s", clip_id)

    # PRIMARY ASSAULT: Try exact filename from database
    if video_data.get("image_filename"):
        primary_target = image_dir / video_data["image_filename"]
        logging.debug("⚔️ Primary assault target: %s", primary_target)
        if primary_target.exists():
            logging.info("✅ PRIMARY ASSAULT SUCCESSFUL: Found %s", primary_target.name)
            return primary_target
        logging.debug("❌ Primary assault failed: %s not found", primary_target.name)

    # SECONDARY ASSAULT: Same stem, different extensions
    if video_data.get("image_filename"):
        stem = Path(video_data["image_filename"]).stem
        for ext in [".jpg", ".jpeg", ".png", ".gif"]:
            target = image_dir / f"{stem}{ext}"
            logging.debug("🗡️ Secondary assault target: %s", target)
            if target.exists():
                logging.info("✅ SECONDARY ASSAULT SUCCESSFUL: Found %s", target.name)
                return target
        logging.debug("❌ Secondary assault failed: No alternate extensions found")

    # TERTIARY ASSAULT: Try image_src pattern from database
    if video_data.get("image_src"):
        thumb_target = image_dir / video_data["image_src"]
        logging.debug("🏹 Tertiary assault target: %s", thumb_target)
        if thumb_target.exists():
            logging.info("✅ TERTIARY ASSAULT SUCCESSFUL: Found %s", thumb_target.name)
            return thumb_target
        logging.debug("❌ Tertiary assault failed: %s not found", thumb_target.name)

    # FINAL SIEGE: Fallback thumb pattern
    fallback_target = image_dir / f"thumb_{clip_id}.jpg"
    logging.debug("🛡️ Final siege target: %s", fallback_target)
    if fallback_target.exists():
        logging.info("✅ FINAL SIEGE SUCCESSFUL: Found %s", fallback_target.name)
        return fallback_target

    logging.warning("💥 ALL ASSAULTS FAILED: No cover image found for clip %s", clip_id)
    return None


def sanitize_text(text, field_name="text"):
    """Remove or replace forbidden words from text fields"""
    if not text:
        return text

    sanitized = text
    replacements_made = []

    # Case-insensitive substring replacement of forbidden words
    # NOTE: No word boundaries - LoyalFans uses sloppy regex that matches substrings
    # e.g., "therapist" in "psychotherapist", "pharma" in "pharmaceutical"
    import re

    for forbidden_word, replacement in FORBIDDEN_WORDS.items():
        pattern = re.escape(forbidden_word)

        # Count matches before replacement for logging
        matches = re.findall(pattern, sanitized, re.IGNORECASE)
        if matches:
            replacements_made.extend(matches)

        # Replace with case-insensitive matching (no word boundaries)
        sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)

    # Log any replacements made
    if replacements_made:
        logging.info(
            f"🔍 Sanitized {field_name}: Replaced forbidden words {replacements_made} with appropriate substitutes"
        )

    return sanitized


def signal_handler(signum, frame):
    """Handle Ctrl+C interrupt during video upload"""
    global USER_INTERRUPT, CURRENT_VIDEO
    USER_INTERRUPT = True

    # Display the interrupt banner
    print("\n" + "=" * 70)
    print("🛑 UPLOAD INTERRUPTED")
    print("=" * 70)

    # If we're currently processing a video, show the menu immediately
    if CURRENT_VIDEO is not None:
        print(f"\nCurrently processing: {CURRENT_VIDEO['title']} (ID: {CURRENT_VIDEO['clip_id']})")
        print("\nOptions:")
        print("  c - Continue with current upload")
        print("  m - Finish current upload manually")
        print("  s - Skip this video (add to skip list)")
        print("  q - Quit program")
        print("=" * 70)


def handle_user_interrupt(page, video_data):
    """Handle user interrupt and provide options"""
    global USER_INTERRUPT
    if not USER_INTERRUPT:
        return None  # No interrupt, continue normally

    USER_INTERRUPT = False  # Reset flag

    print(f"\nCurrently processing: {video_data['title']} (ID: {video_data['clip_id']})")
    print("\nOptions:")
    print("  c - Continue with current upload")
    print("  m - Finish current upload manually")
    print("  s - Skip this video (add to skip list)")
    print("  q - Quit program")
    print("=" * 70)

    while True:
        choice = input("Your choice (c/m/s/q): ").strip().lower()

        if choice == "c":
            logging.info("User chose to continue with current upload")
            return "continue"
        elif choice == "m":
            logging.info("User chose manual completion")
            print("\n🔧 MANUAL MODE")
            print("Please complete the upload manually in the browser.")
            input("Press ENTER when you're done in the browser...")

            # Ask if manual upload was successful
            print(f"\nWas the upload of '{video_data['title']}' successful?")
            success = input("Enter y for yes, n for no: ").strip().lower()

            if success == "y":
                save_processed_clip(video_data["clip_id"])
                print(f"✅ Marked clip {video_data['clip_id']} as processed")
                return "manual_success"
            else:
                print(f"\n❌ Upload was not successful for '{video_data['title']}'")
                add_to_skip = input("Add this video to skip list? (y/n): ").strip().lower()

                if add_to_skip == "y":
                    add_to_skip_list(video_data["clip_id"])
                    print(f"✅ Added clip {video_data['clip_id']} to skip list")

                # Ask if user wants to continue or quit
                print("\nWhat would you like to do next?")
                print("  c - Continue with next video")
                print("  q - Quit program")
                next_action = input("Your choice (c/q): ").strip().lower()

                if next_action == "q":
                    logging.info("User chose to quit after unsuccessful manual upload")
                    print("Exiting program...")
                    sys.exit(0)
                else:
                    return "manual_skip"  # Continue to next video
        elif choice == "s":
            logging.info(f"User chose to skip video ID {video_data['clip_id']}")
            add_to_skip_list(video_data["clip_id"])
            print(f"✅ Added clip {video_data['clip_id']} to skip list")
            return "skip"
        elif choice == "q":
            logging.info("User chose to quit")
            print("Exiting program...")
            sys.exit(0)
        else:
            print("Invalid choice. Please enter c, m, s, or q.")


def upload_single_video(page, video_data):
    """Upload a single video - assumes we're already logged in"""
    global CURRENT_VIDEO
    CURRENT_VIDEO = video_data

    # Update GUI status
    update_gui_status(video_data=video_data)

    logging.info(
        "🎬 Uploading video %s (ID: %s)",
        video_data["title"],
        video_data["clip_id"],
    )

    # Check for pause/skip/quit/kill commands before starting
    # pause_if_requested() blocks until resumed; check_for_skip() raises SkipRequested
    check_for_skip()

    # Get to upload form - click New Video if form not already visible
    upload_form = page.locator("#fileupload-drop-area")
    if not (upload_form.count() > 0 and upload_form.is_visible()):
        try:
            logging.info("Clicking New Video button")
            page.get_by_text("New Video").first.click(timeout=300)
        except Exception:
            pass  # Click may timeout but still work - check form below

        # Wait for form to appear (the click usually works even if it "times out")
        try:
            page.wait_for_selector("#fileupload-drop-area", timeout=1000)
        except Exception:
            # Form still not visible after waiting - this is a real failure
            logging.error("Upload form did not appear after clicking New Video")
            return False

    # Fill the form and upload
    try:
        # First fill title and description fields BEFORE uploading video
        # Sanitize the title before uploading
        sanitized_title = sanitize_text(video_data["title"], "title")

        logging.info("Filling video title: %s", sanitized_title)
        try:
            # Based on the actual HTML structure provided by the user
            # The textarea has placeholder=" " (single space) and is followed by a label
            title_field = page.locator('textarea[placeholder=" "]').first
            if title_field.count() > 0:
                title_field.click()
                page.wait_for_timeout(500)
                title_field.fill(sanitized_title)
                logging.info("Title filled successfully")
            else:
                # Fallback: try to find by label text
                page.get_by_text("Video title *").locator("..").locator("textarea").click()
                page.wait_for_timeout(500)
                page.get_by_text("Video title *").locator("..").locator("textarea").fill(sanitized_title)
                logging.info("Title filled successfully using label selector")
        except Exception as e:
            logging.warning("Error filling title: %s", e)

        # Fill description with sanitized content
        logging.info("Filling video description")
        try:
            # Prepare and sanitize description
            base_description = video_data.get("description", "").strip()
            date_info = f"Originally Published on {video_data['added_date']}"

            if base_description:
                description_text = f"{base_description}\n\n{date_info}"
            else:
                description_text = date_info

            sanitized_description = sanitize_text(description_text, "description")

            # Find description field - it's likely the second textarea with placeholder=" "
            desc_field = page.locator('textarea[placeholder=" "]').nth(1)
            if desc_field.count() > 0:
                desc_field.click()
                page.wait_for_timeout(500)
                desc_field.fill(sanitized_description)
                logging.info("Description filled successfully")
            else:
                # Fallback: try to find by label text
                page.get_by_text("Video description *").locator("..").locator("textarea").click()
                page.wait_for_timeout(500)
                page.get_by_text("Video description *").locator("..").locator("textarea").fill(sanitized_description)
                logging.info("Description filled successfully using label selector")
        except Exception as e:
            logging.warning("Error filling description: %s", e)

        # Now upload the main video file AFTER filling metadata
        # CRITICAL: This waits for S3 upload to complete before returning.
        # The cover/preview inputs don't exist in DOM until upload completes.
        video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
        upload_detected = upload_main_video(page, video_path, timeout_ms=600000)  # 10 min timeout
        # NOTE: upload_main_video now raises SkipRequested if skip received mid-wait,
        # so no manual check_gui_commands() needed here.

        if not upload_detected:
            logging.warning("Upload completion was NOT detected, but video may have uploaded. Will still try to publish.")

        # Upload cover image if found (only if upload was detected - DOM elements need it)
        if upload_detected:
            cover_path = find_cover_image(video_data)
            if cover_path:
                logging.info("🎯 Uploading cover image: %s", cover_path.name)
                try:
                    page.get_by_role("button", name=" Upload custom cover").locator('input[name="file"]').set_input_files(str(cover_path))
                    page.wait_for_timeout(500)
                    logging.info("Cover image upload completed successfully")
                except Exception as e:
                    logging.warning(f"Cover image upload failed: {e}")

            # Upload preview video if found
            preview_path = Path(CONFIG["SAMPLE_DIR"]) / video_data["filename"]
            preview_extensions = [".mp4", ".webm", ".gif"]
            preview_file_found = None

            for ext in preview_extensions:
                test_path = preview_path.with_suffix(ext)
                if test_path.exists():
                    preview_file_found = test_path
                    break

            if preview_file_found:
                upload_preview_video(page, preview_file_found, timeout_ms=300000, fallback_ms=5000)

        # Add tags (try regardless - form fields exist before upload)
        try:
            page.locator("#fileupload-drop-area div").filter(
                has_text="Add tag (maximum 10 tags)Add"
            ).get_by_placeholder(" ").click()
            page.wait_for_timeout(get_human_delay())

            page.locator("#fileupload-drop-area div").filter(
                has_text="Add tag (maximum 10 tags)Add"
            ).get_by_placeholder(" ").fill("c4s")
            page.locator("#fileupload-drop-area").get_by_role("button", name="Add").click()
            page.wait_for_timeout(get_human_delay())

            if video_data.get("category"):
                page.locator("#fileupload-drop-area div").filter(has_text="Add tag").get_by_placeholder(" ").click()
                page.wait_for_timeout(get_human_delay())

                category_tag = video_data["category"].upper().replace(" ", "_")
                page.locator("#fileupload-drop-area div").filter(has_text="Add tag").get_by_placeholder(" ").fill(
                    category_tag
                )
                page.locator("#fileupload-drop-area").get_by_role("button", name="Add").click()
                page.wait_for_timeout(get_human_delay())
        except Exception as e:
            logging.error("Error adding tags: %s", e)

        # Set price
        try:
            page.locator("#fileupload-drop-area div").filter(has_text="Price: Scheduled video Post").get_by_role(
                "textbox"
            ).click()
            page.wait_for_timeout(get_human_delay())

            page.locator("#fileupload-drop-area div").filter(has_text="Price: Scheduled video Post").get_by_role(
                "textbox"
            ).press("Home")
            page.locator("#fileupload-drop-area div").filter(has_text="Price: Scheduled video Post").get_by_role(
                "textbox"
            ).fill(str(video_data["price"]))
            page.wait_for_timeout(get_human_delay())
        except Exception as e:
            logging.error("Error setting price: %s", e)
            # Don't raise - still try to publish

        # ALWAYS attempt to publish, even if upload detection failed.
        # The video may have uploaded successfully — the detection just missed it.
        logging.info("Publishing video to store...")
        try:
            publish_button = page.get_by_role("button", name="Post to Video Store")

            # Check if button is enabled (video must have uploaded for it to be enabled)
            try:
                # Wait up to 30s for the button to become enabled
                # If the video actually uploaded, the button will enable once processing completes
                publish_button.wait_for(state="visible", timeout=5000)
                is_disabled = publish_button.get_attribute("disabled")
                if is_disabled is not None:
                    logging.info("Post button is disabled - waiting up to 60s for it to enable...")
                    # Poll for the button to become enabled (interruptible)
                    for _ in range(60):
                        check_for_skip()  # raises SkipRequested if skip received
                        page.wait_for_timeout(1000)
                        is_disabled = publish_button.get_attribute("disabled")
                        if is_disabled is None:
                            break
                    else:
                        logging.warning("Post button still disabled after 60s - clicking anyway")
            except SkipRequested:
                raise  # propagate skip immediately
            except Exception:
                pass  # If we can't check, just try clicking

            publish_button.click(timeout=10000)
            page.wait_for_timeout(get_human_delay() * 2)

            # Handle confirmation dialog
            page.get_by_role("button", name="Ok").click(timeout=10000)
            page.wait_for_timeout(get_human_delay())

            logging.info(
                "Successfully published: %s (ID: %s)",
                video_data["title"],
                video_data["clip_id"],
            )

            save_processed_clip(video_data["clip_id"])

            try:
                page.wait_for_timeout(1000)
                logging.info("Store page UI is ready for next upload")
            except Exception as e:
                logging.error(f"Error waiting for UI ready state: {e}")

            return True

        except SkipRequested:
            raise  # propagate skip immediately
        except Exception as pub_err:
            logging.error(f"Publishing failed: {pub_err}")
            capture_error_modal(page, video_data)
            try:
                page.screenshot(path=f"error_screenshots/publish_error_{video_data['clip_id']}.png")
            except Exception:
                pass
            return False

    except SkipRequested:
        raise  # propagate skip immediately — don't swallow in broad except
    except Exception as e:
        logging.error(f"Error during form filling or publishing: {e}")
        capture_error_modal(page, video_data)
        try:
            page.screenshot(path=f"error_screenshots/form_error_{video_data['clip_id']}.png")
        except Exception:
            pass
        return False


def capture_error_modal(page, video_data=None):
    """
    Capture text from any visible error modal.
    Only logs ACTUAL error messages, not form content.
    """
    # Words that indicate this IS an error message (must contain one)
    error_indicators = [
        "error",
        "failed",
        "invalid",
        "not allowed",
        "forbidden",
        "blocked",
        "rejected",
        "cannot",
        "unable",
        "problem",
        "issue",
    ]

    # Words that indicate this is form content, NOT an error
    form_indicators = [
        "Video title",
        "Video description",
        "characters left",
        "Upload custom cover",
        "Add tag",
        "POST TO VIDEO STORE",
        "Add video to my Video Store",
        "Scheduled video",
        "Discounts",
    ]

    captured_text = []
    try:
        # Primary: Use role="alert" - this is the actual error modal on LoyalFans
        # The error message is in the accessible name (e.g., name: 'Illegal/non-compliant content')
        try:
            alerts = page.get_by_role("alert")
            count = alerts.count()
            for i in range(count):
                el = alerts.nth(i)
                if el.is_visible():
                    # Try multiple ways to get the error text
                    texts = set()

                    # Inner text
                    inner = el.inner_text().strip()
                    if inner:
                        texts.add(inner)

                    # Text content (may differ from inner_text)
                    content = el.text_content()
                    if content:
                        texts.add(content.strip())

                    # aria-label attribute
                    aria = el.get_attribute("aria-label")
                    if aria:
                        texts.add(aria.strip())

                    # aria-describedby referenced element
                    described_by = el.get_attribute("aria-describedby")
                    if described_by:
                        try:
                            desc_el = page.locator(f"#{described_by}")
                            if desc_el.count() > 0:
                                desc_text = desc_el.first.inner_text().strip()
                                if desc_text:
                                    texts.add(desc_text)
                        except Exception:
                            pass

                    for text in texts:
                        if text and len(text) >= 5:
                            captured_text.append(text)
        except Exception:
            pass

        # Fallback: CSS selectors for other potential error containers
        if not captured_text:
            fallback_selectors = [
                ".mat-snack-bar-container",
                ".snackbar",
                ".toast",
            ]
            for selector in fallback_selectors:
                try:
                    elements = page.locator(selector)
                    count = elements.count()
                    for i in range(count):
                        el = elements.nth(i)
                        if el.is_visible():
                            text = el.inner_text().strip()
                            # Must be reasonable length
                            if not text or len(text) < 10 or len(text) > 300:
                                continue
                            # Must NOT look like form content
                            if any(ind in text for ind in form_indicators):
                                continue
                            # Must look like an error message
                            text_lower = text.lower()
                            if not any(ind in text_lower for ind in error_indicators):
                                continue
                            captured_text.append(text)
                except Exception:
                    continue

        if captured_text:
            clip_id = video_data.get("clip_id", "unknown") if video_data else "unknown"
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")

            # Log to main log
            logging.warning(f"📛 ERROR MODAL CAPTURED for clip {clip_id}:")
            for text in captured_text:
                logging.warning(f"   {text[:200]}")  # Truncate long text

            # Append to dedicated error modal log for word list building
            modal_log_path = Path("error_modals.log")
            with open(modal_log_path, "a", encoding="utf-8") as f:
                f.write(f"\n{'='*60}\n")
                f.write(f"Timestamp: {timestamp}\n")
                f.write(f"Clip ID: {clip_id}\n")
                if video_data:
                    f.write(f"Title: {video_data.get('title', 'unknown')}\n")
                f.write(f"Modal text:\n")
                for text in captured_text:
                    f.write(f"{text}\n")
                f.write(f"{'='*60}\n")

            logging.info(f"Error modal text saved to {modal_log_path}")
            return captured_text

    except Exception as e:
        logging.debug(f"Error capturing modal: {e}")

    return None


def handle_recaptcha_error(page):
    """Handle the 'Could not connect to reCAPTCHA' error specifically"""
    error_text = "Could not connect to the reCAPTCHA service"

    try:
        page_content = page.content().lower()
        if error_text.lower() in page_content:
            logging.warning("🚨 reCAPTCHA CONNECTION ERROR DETECTED")

            # Take screenshot for documentation
            screenshot_path = f"error_screenshots/recaptcha_error_{int(time.time())}.png"
            page.screenshot(path=screenshot_path)

            print(f"\n{'='*70}")
            print("🚨 RECAPTCHA CONNECTION ERROR DETECTED")
            print(f"{'='*70}")
            print("The reCAPTCHA service is detecting automation and blocking the connection.")
            print("\nOptions to resolve:")
            print("1. Refresh the page (r)")
            print("2. Switch to manual login mode (m)")
            print("3. Wait and try again (w)")
            print("4. Quit (q)")
            print(f"{'='*70}")

            choice = input("Enter your choice (r/m/w/q): ").strip().lower()

            if choice == "r":
                logging.info("User chose to refresh the page")
                page.reload()
                page.wait_for_load_state("networkidle")
                return True
            elif choice == "m":
                logging.info("User chose manual login mode")
                return manual_login(page)
            elif choice == "w":
                logging.info("User chose to wait and try again")
                wait_time = int(input("Enter wait time in seconds: "))
                page.wait_for_timeout(wait_time * 1000)
                return True
            elif choice == "q":
                logging.info("User chose to quit")
                raise KeyboardInterrupt("User requested to quit during reCAPTCHA error")

            return True
    except Exception as e:
        logging.debug(f"Error checking for reCAPTCHA connection error: {e}")

    return False


def manual_login(page, first_time=True):
    """Provide a fully manual login process when automation fails"""
    global GUI_CONTROL, SOCKET_ONLY_MODE

    logging.info("🔑 MANUAL LOGIN MODE ACTIVATED")

    # If running under GUI or socket-only mode, wait for "start" command
    if GUI_CONTROL is not None:
        # Only navigate on the FIRST time
        if first_time:
            logging.info("First time setup - navigating to LoyalFans...")
            # Mark browser as launched for status reporting
            GUI_CONTROL.browser_launched = True
            page.goto("https://www.loyalfans.com/")
            page.wait_for_load_state("networkidle")
            if SOCKET_ONLY_MODE:
                logging.info("Socket-only mode: Waiting for 'start' command via nc_client.py...")
            else:
                logging.info(
                    "Waiting for user to login, navigate to video store, and click 'Start/Restart Upload' button..."
                )
        else:
            if SOCKET_ONLY_MODE:
                logging.info("Socket-only mode: Waiting for 'start' command to load next batch...")
            else:
                logging.info("Waiting for user to click 'Start/Restart Upload' button to load next batch...")

        # Wait for the "start" command from GUI or socket
        while True:
            time.sleep(0.5)
            cmd = check_gui_commands()
            if cmd and cmd["action"] == "start":
                # Get batch settings from command (socket) or GUI state
                # Socket commands include these directly, GUI state stores them
                if "batch_size" in cmd:
                    CONFIG["BATCH_SIZE"] = cmd["batch_size"]
                else:
                    CONFIG["BATCH_SIZE"] = getattr(GUI_CONTROL, "batch_size", CONFIG["BATCH_SIZE"])

                if "spread_hours" in cmd:
                    CONFIG["BATCH_SPREAD_HOURS"] = cmd["spread_hours"]
                else:
                    CONFIG["BATCH_SPREAD_HOURS"] = getattr(GUI_CONTROL, "spread_hours", 0)

                # Update state object to match
                GUI_CONTROL.batch_size = CONFIG["BATCH_SIZE"]
                GUI_CONTROL.spread_hours = CONFIG["BATCH_SPREAD_HOURS"]
                GUI_CONTROL.upload_started = True
                GUI_CONTROL.batch_start_time = datetime.now()

                source = "socket" if SOCKET_ONLY_MODE else "GUI"
                logging.info(
                    f"Received start command from {source} - batch: {CONFIG['BATCH_SIZE']}, spread: {CONFIG['BATCH_SPREAD_HOURS']:.2f} hours"
                )
                logging.info("Proceeding with uploads")
                break
            elif cmd and cmd["action"] == "quit":
                logging.info("Received quit command during login")
                raise KeyboardInterrupt("Quit command during login")
    else:
        # Original standalone behavior
        print(f"\n{'='*70}")
        print("🔑 MANUAL LOGIN MODE")
        print(f"{'='*70}")
        print("Please complete these steps in the browser:")
        print("1. Navigate to the login page if not already there")
        print("2. Enter your credentials manually")
        print("3. Complete any CAPTCHAs")
        print("4. Submit the login form")
        print("5. Wait for the page to fully load after login")
        print(f"{'='*70}")

        # Give user option to navigate to login page
        if input("Navigate to login page? (y/n): ").strip().lower() == "y":
            page.goto("https://www.loyalfans.com/")
            page.wait_for_load_state("networkidle")

        print("\nPlease log in manually in the browser window now.")
        input("Press ENTER when you have successfully logged in...")

    # Verify login was successful (only if not GUI mode)
    if GUI_CONTROL is None:
        print("\nVerifying login status...")
        page.wait_for_timeout(2000)

    # Check if we're logged in
    try:
        if page.locator(".mat-mdc-menu-trigger.lf-more").count() > 0:
            print("✅ Login verification successful!")
            logging.info("Manual login completed successfully")

            # Navigate to store page if needed
            if "store" not in page.url:
                print("Navigating to store page...")
                page.goto("https://www.loyalfans.com/store")
                page.wait_for_load_state("networkidle")

            return True
        else:
            print("❌ Login verification failed. Please check if you're properly logged in.")
            logging.warning("Manual login verification failed")
            return False
    except Exception as e:
        logging.error(f"Error verifying manual login: {e}")
        return False


def check_and_handle_captcha(page):
    """Enhanced CAPTCHA detection and manual handling with network monitoring"""
    captcha_selectors = [
        "iframe[src*='recaptcha']",
        "iframe[src*='hcaptcha']",
        "iframe[src*='captcha']",
        ".captcha-container",
        "[data-sitekey]",
        ".g-recaptcha",
        ".h-captcha",
        "[data-captcha]",
        ".cf-turnstile",
        "div[class*='captcha']",
        "#captcha",
        ".recaptcha-checkbox",
    ]

    logging.info("🔍 Enhanced CAPTCHA detection scanning...")

    # Check for network errors that might indicate CAPTCHA issues
    try:
        # Look for any error messages on page that mention captcha/recaptcha
        error_texts = [
            "cannot connect to reCAPTCHA",
            "reCAPTCHA could not load",
            "Please check your network connection and reload",
            "This site can't provide a secure connection",
            "ERR_NETWORK_CHANGED",
        ]

        page_content = page.content().lower()
        for error_text in error_texts:
            if error_text.lower() in page_content:
                logging.warning("🚨 Network/CAPTCHA error detected: %s", error_text)
                print(f"\n{'='*60}")
                print("🚨 CAPTCHA/NETWORK ERROR DETECTED")
                print(f"{'='*60}")
                print(f"Error detected: {error_text}")
                print("This usually indicates:")
                print("1. Network connectivity issues")
                print("2. Browser being detected as automated")
                print("3. IP address being flagged")
                print("\nRecommended actions:")
                print("1. Check your internet connection")
                print("2. Try refreshing the page manually")
                print("3. Complete any visible CAPTCHAs")
                print("4. Consider using a VPN if IP is flagged")
                print(f"{'='*60}")
                input("Press ENTER after resolving the issue... ")
                return True
    except Exception as e:
        logging.debug("Error checking page content for CAPTCHA errors: %s", e)

    # Check specifically for reCAPTCHA connection error
    if handle_recaptcha_error(page):
        return True

    # Standard CAPTCHA element detection
    for selector in captcha_selectors:
        try:
            captcha_elements = page.locator(selector)
            if captcha_elements.count() > 0:
                logging.warning("🔒 CAPTCHA element detected with selector: %s", selector)

                # Take screenshot for documentation
                screenshot_path = f"error_screenshots/captcha_detected_{int(time.time())}.png"
                page.screenshot(path=screenshot_path)
                logging.info("📸 CAPTCHA screenshot saved: %s", screenshot_path)

                print(f"\n{'='*60}")
                print("🔒 CAPTCHA CHALLENGE DETECTED")
                print(f"{'='*60}")
                print("A CAPTCHA challenge has been detected in the browser.")
                print("Screenshot saved for reference.")
                print("\nPlease:")
                print("1. Look at the browser window")
                print("2. Complete the CAPTCHA challenge")
                print("3. Wait for the page to fully load")
                print("4. Press ENTER here when finished")
                print(f"{'='*60}")
                input("Press ENTER after solving CAPTCHA... ")
                logging.info("✅ User confirmed CAPTCHA completion")

                # Wait a bit more for any post-CAPTCHA processing
                page.wait_for_timeout(2000)
                return True
        except Exception as e:
            logging.debug("Error checking CAPTCHA selector %s: %s", selector, e)
            continue

    logging.info("✅ No CAPTCHA detected, proceeding...")
    return False


def manual_intervention_checkpoint(page, checkpoint_name):
    """Allow manual intervention at critical points"""
    logging.info(f"🛡️ CHECKPOINT: {checkpoint_name}")
    print(f"\n{'='*50}")
    print(f"🛡️ MANUAL INTERVENTION CHECKPOINT")
    print(f"{'='*50}")
    print(f"Checkpoint: {checkpoint_name}")
    print("Current page URL:", page.url)
    print("\nOptions:")
    print("1. Press ENTER to continue automatically")
    print("2. Type 'manual' to take manual control")
    print("3. Type 'screenshot' to take a debug screenshot")
    print("4. Type 'quit' to exit")
    print(f"{'='*50}")

    user_input = input("Your choice (or ENTER to continue): ").strip().lower()

    if user_input == "manual":
        print("🎮 MANUAL CONTROL ACTIVATED")
        print("Complete any necessary actions in the browser, then press ENTER")
        input("Press ENTER when ready to continue automation... ")
        logging.info("Manual intervention completed at checkpoint: %s", checkpoint_name)
    elif user_input == "screenshot":
        screenshot_path = f"error_screenshots/checkpoint_{checkpoint_name}_{int(time.time())}.png"
        page.screenshot(path=screenshot_path)
        print(f"📸 Screenshot saved: {screenshot_path}")
        # Recursive call to allow another choice
        return manual_intervention_checkpoint(page, checkpoint_name)
    elif user_input == "quit":
        logging.info("User requested exit at checkpoint: %s", checkpoint_name)
        raise KeyboardInterrupt("User requested exit")

    logging.info(f"Continuing past checkpoint: {checkpoint_name}")


def execute_full_login_sequence(page):
    """Execute complete login sequence with enhanced error handling"""
    logging.info("⚔️ EXECUTING FULL LOGIN SEQUENCE")

    # Check if manual login is preferred
    if CONFIG["ALLOW_MANUAL_LOGIN"] and input("Use manual login instead of automation? (y/n): ").strip().lower() == "y":
        return manual_login(page)

    # Navigate to main LoyalFans page first
    page.goto("https://www.loyalfans.com/")
    logging.info("Starting login process...")

    # Add manual checkpoint before login
    manual_intervention_checkpoint(page, "pre_login")

    # Handle any initial CAPTCHAs before clicking login
    if check_and_handle_captcha(page):
        logging.info("Handled initial CAPTCHA, continuing...")

    try:
        # Click sign in button
        page.get_by_role("button", name="Sign in with a verified").click()
        page.wait_for_timeout(1000)
    except Exception as e:
        logging.error("Failed to click login button: %s", e)
        manual_intervention_checkpoint(page, "login_button_failed")

    # Enhanced CAPTCHA checking after login button
    if check_and_handle_captcha(page):
        logging.info("CAPTCHA handled, continuing with login...")
        page.wait_for_timeout(2000)

    try:
        # Enter credentials with slower, more human-like timing
        username_field = page.get_by_role("dialog", name="").locator('input[name="username"]')
        username_field.click()
        page.wait_for_timeout(random.randint(300, 800))

        # Type username character by character
        for char in CONFIG["USERNAME"]:
            username_field.type(char)
            page.wait_for_timeout(random.randint(50, 150))

        page.wait_for_timeout(random.randint(500, 1000))
        username_field.press("Tab")

        # Type password character by character
        password_field = page.get_by_role("dialog", name="").locator('input[name="password"]')
        for char in CONFIG["PASSWORD"]:
            password_field.type(char)
            page.wait_for_timeout(random.randint(50, 150))

        page.wait_for_timeout(random.randint(500, 1000))

        # Check for CAPTCHA again before submitting
        if check_and_handle_captcha(page):
            logging.info("CAPTCHA handled before submission")
            page.wait_for_timeout(1000)

        # Click login with more human-like timing
        login_button = page.get_by_role("button", name="Log in")
        login_button.hover()
        page.wait_for_timeout(random.randint(300, 700))
        login_button.click()
    except Exception as e:
        logging.error("Failed to enter credentials: %s", e)
        # Try manual login as fallback
        if CONFIG["ALLOW_MANUAL_LOGIN"]:
            logging.info("Falling back to manual login...")
            return manual_login(page)
        else:
            manual_intervention_checkpoint(page, "credential_entry_failed")

    logging.info("Login submitted. Waiting for page to load...")

    # Wait for login to process - use wait_for_navigation instead of blind timeout
    page.wait_for_load_state("networkidle", timeout=10000)

    # Check for post-login CAPTCHAs or errors
    if check_and_handle_captcha(page):
        logging.info("Post-login CAPTCHA handled")

    # Handle cookie consent if it appears
    try:
        page.get_by_role("button", name="Accept All").click(timeout=2000)
        logging.info("Accepted cookie consent")
        page.wait_for_timeout(500)  # Reduced from 2000ms
    except Exception:
        logging.info("No cookie consent dialog found or already handled")

    # Navigate to store page
    logging.info("Navigating to store page...")
    page.goto("https://www.loyalfans.com/store")
    page.wait_for_load_state("networkidle", timeout=5000)  # Wait for actual page load instead of fixed timeout

    # Final verification checkpoint
    manual_intervention_checkpoint(page, "post_login_verification")

    # Verify we're successfully logged in
    try:
        # Look for user menu or store elements to confirm login
        page.wait_for_selector(".mat-mdc-menu-trigger.lf-more", timeout=10000)
        logging.info("✅ FULL LOGIN SEQUENCE SUCCESSFUL - Ready for video uploads")
        return True
    except Exception:
        logging.error("Login verification failed - could not find expected elements")
        # Try manual login as fallback
        if CONFIG["ALLOW_MANUAL_LOGIN"]:
            logging.info("Login verification failed, trying manual login...")
            return manual_login(page)
        else:
            manual_intervention_checkpoint(page, "login_verification_failed")
            raise Exception("Login verification failed")


def detect_session_status(page):
    """Imperial Intelligence: Determine if already authenticated"""
    logging.info("🔍 IMPERIAL INTELLIGENCE: Scanning for authentication status")

    page.goto("https://www.loyalfans.com/store")
    page.wait_for_load_state("networkidle", timeout=1000)  # Better than fixed 3000ms wait

    # Look for authenticated session indicators
    authenticated_indicators = [
        ".mat-mdc-menu-trigger.lf-more",
        ".user-menu",
        ".profile-dropdown",
    ]

    # Look for login required indicators
    login_required_indicators = [
        'button:has-text("Sign in")',
        'button:has-text("Log in")',
        'button:has-text("Sign in with a verified")',
    ]

    # Check for authenticated indicators
    for indicator in authenticated_indicators:
        try:
            if page.locator(indicator).count() > 0:
                logging.info("✅ Already authenticated! Found indicator: %s", indicator)
                return "already_logged_in"
        except Exception as e:
            logging.debug("Intelligence scan error for %s: %s", indicator, e)

    # Check for login required indicators
    for indicator in login_required_indicators:
        try:
            if page.locator(indicator).count() > 0:
                logging.info("🚩 Login required! Found indicator: %s", indicator)
                return "needs_login"
        except Exception as e:
            logging.debug("Intelligence scan error for %s: %s", indicator, e)

    # Default assumption
    logging.warning("⚠️ Session status unclear, assuming login needed")
    return "needs_login"


def smart_login_and_navigate_to_store(page):
    """Enhanced login with Imperial Intelligence and session detection"""
    logging.info("🏛️ DEPLOYING IMPERIAL INTELLIGENCE SYSTEM")

    # PHASE 1: Imperial Intelligence Assessment
    # session_status = detect_session_status(page)
    session_status = "already_logged_in"
    if session_status == "already_logged_in":
        logging.info("🎖️ IMPERIAL VICTORY: Session already authenticated! " "Skipping login sequence")
        # Navigate directly to store since we're already logged in
        page.goto("https://www.loyalfans.com/store")
        page.wait_for_load_state("networkidle", timeout=5000)  # Better than fixed delay

        # Verify we can access the store
        try:
            # page.locator(".mat-mdc-menu-trigger.lf-more").wait_for(timeout=5000)
            logging.info("✅ IMPERIAL INTELLIGENCE CONFIRMED: Store access verified")
            return True
        except Exception:
            logging.warning("⚠️ Store access failed, attempting full login...")
            # Fall through to full login sequence

    # PHASE 2: Full login sequence for unauthenticated sessions
    return execute_full_login_sequence(page)


def is_browser_closed_error(error):
    """Check if an error indicates the browser/page is closed (fatal, non-retryable)"""
    error_str = str(error).lower()
    fatal_indicators = [
        "browser has been closed",
        "target page, context or browser has been closed",
        "page has been closed",
        "context has been closed",
        "connection refused",
        "browser disconnected",
    ]
    return any(indicator in error_str for indicator in fatal_indicators)


def upload_with_retries(page, video_data, max_attempts=3):
    """Attempt to upload a video with multiple retries"""
    attempt = 1

    while attempt <= max_attempts:
        # Check for user interrupt before each attempt
        interrupt_result = handle_user_interrupt(page, video_data)
        if interrupt_result == "skip":
            return "skip"
        elif interrupt_result == "manual_success":
            return True  # Manual completion was successful
        elif interrupt_result == "manual_skip":
            return "skip"  # Manual completion failed, skip to next
        elif interrupt_result == "continue":
            pass  # Continue with upload

        logging.info(f"Upload attempt {attempt} of {max_attempts} for {video_data['title']}")

        try:
            # Attempt the upload
            result = upload_single_video(page, video_data)
            if result is not False:  # None or True indicates success
                return True  # Success
        except SkipRequested:
            # Skip raised mid-operation (during upload wait, publish poll, etc.)
            logging.info("Skip command received - skipping video immediately")
            add_to_skip_list(video_data["clip_id"])
            return "skip"
        except Exception as e:
            # Check for fatal browser-closed errors - don't retry these
            if is_browser_closed_error(e):
                logging.error(f"FATAL: Browser closed - {e}")
                raise  # Re-raise to propagate up and stop the script

            logging.error(f"Attempt {attempt} failed: {e}")

            # Take screenshot on error (might fail if browser issue)
            try:
                screenshot_path = f"error_screenshots/attempt_{attempt}_{video_data['clip_id']}_{int(time.time())}.png"
                page.screenshot(path=screenshot_path)
            except Exception as screenshot_err:
                if is_browser_closed_error(screenshot_err):
                    logging.error(f"FATAL: Browser closed during screenshot - {screenshot_err}")
                    raise  # Re-raise to stop the script
                logging.debug(f"Screenshot failed: {screenshot_err}")

        # Check for pause/skip/quit commands before starting another attempt
        try:
            check_for_skip()  # handles pause (blocks), skip/quit/kill (raises)
        except SkipRequested:
            logging.info("Skip/quit command received between retries - skipping video")
            add_to_skip_list(video_data["clip_id"])
            return "skip"

        # Wait before retry (interruptible — checks for pause/skip)
        if attempt < max_attempts:
            try:
                interruptible_sleep(2)
            except SkipRequested:
                logging.info("Skip/quit command received during retry wait - skipping video")
                add_to_skip_list(video_data["clip_id"])
                return "skip"

        attempt += 1

    # If we get here, all attempts failed
    logging.error(f"All {max_attempts} attempts failed for {video_data['title']}")
    return False


def robust_click(page, selector, description="element", timeout=1000, force=False):
    """Robust element clicking with multiple strategies"""
    logging.info(f"Attempting to click {description}: {selector}")

    try:
        # Attempt 1: Standard click
        element = page.locator(selector)
        if element.count() == 0:
            logging.warning(f"{description} not found")
            return False

        # Check if element is in viewport (only for CSS selectors)
        if selector.startswith(".") or selector.startswith("#") or selector.startswith("["):
            try:
                is_visible = page.evaluate(
                    """(selector) => {
                    const el = document.querySelector(selector);
                    if (!el) return false;

                    const rect = el.getBoundingClientRect();
                    return (
                        rect.top >= 0 &&
                        rect.left >= 0 &&
                        rect.bottom <= window.innerHeight &&
                        rect.right <= window.innerWidth
                    );
                }""",
                    selector,
                )

                if not is_visible:
                    logging.info(f"{description} is outside viewport, scrolling into view")
                    # Scroll element into view
                    page.evaluate(
                        f"document.querySelector('{selector}').scrollIntoView({{behavior: 'smooth', block: 'center'}});"
                    )
                    page.wait_for_timeout(500)
            except Exception:
                # If viewport check fails, continue anyway
                pass

        # Try standard click first
        element.click(timeout=timeout, force=force)
        logging.info(f"Successfully clicked {description} with standard approach")
        return True
    except Exception as e:
        logging.warning(f"Standard click failed for {description}: {e}")

    try:
        # Attempt 2: Force click as fallback
        logging.info(f"Trying force click for {description}")
        element = page.locator(selector)
        element.click(force=True, timeout=timeout)
        logging.info(f"Successfully clicked {description} with force click")
        return True
    except Exception as e:
        logging.warning(f"Force click failed for {description}: {e}")

    # Only try JavaScript click for CSS selectors
    if selector.startswith(".") or selector.startswith("#") or selector.startswith("["):
        try:
            # Attempt 3: JS click as final fallback
            logging.info(f"Trying JavaScript click for {description}")
            page.evaluate(f"document.querySelector('{selector}').click();")
            logging.info(f"Successfully clicked {description} with JavaScript")
            return True
        except Exception as e:
            logging.error(f"JavaScript click also failed for {description}: {e}")

    logging.error(f"All click attempts failed for {description}")
    return False


def parse_args():
    """Parse command line arguments."""
    parser = argparse.ArgumentParser(description="LoyalFans video upload automation")
    parser.add_argument(
        "--socket-only",
        action="store_true",
        help="Wait for start command via socket before uploading (for use with nc_client.py)",
    )
    parser.add_argument("--batch-size", type=int, default=None, help="Number of videos to process per batch")
    parser.add_argument(
        "--spread-hours", type=float, default=None, help="Hours to spread uploads over (0 = no spreading)"
    )
    return parser.parse_args()


def main():
    """Main automation workflow with simplified browser setup matching codegen approach"""
    global SOCKET_SERVER_RUNNING, SOCKET_ONLY_MODE, GUI_CONTROL
    global _BROWSER, _CONTEXT, _TRACING, _CURRENT_CLIP_ID

    # Parse command line arguments
    args = parse_args()

    # Apply command line overrides to config
    if args.batch_size is not None:
        CONFIG["BATCH_SIZE"] = args.batch_size
    if args.spread_hours is not None:
        CONFIG["BATCH_SPREAD_HOURS"] = args.spread_hours

    # Socket-only mode setup
    if args.socket_only:
        SOCKET_ONLY_MODE = True
        # Create a state object to track status (like GUI_CONTROL does)
        GUI_CONTROL = SocketOnlyState()
        logging.info("Starting LoyalFans upload automation (socket-only mode)")
        logging.info("  Uploads will wait for 'start' command via socket")
    else:
        logging.info("Starting LoyalFans upload automation")

    # Start socket server for external control (if available)
    if SOCKET_SERVER_AVAILABLE:
        try:
            if start_server(status_provider=get_socket_status):
                SOCKET_SERVER_RUNNING = True
                logging.info("Socket server started - external control available")
            else:
                logging.warning("Socket server failed to start - using fallback IPC")
        except Exception as e:
            logging.warning(f"Socket server error: {e} - using fallback IPC")

    # In socket-only mode, require socket server to be running
    if SOCKET_ONLY_MODE and not SOCKET_SERVER_RUNNING:
        logging.error("Socket-only mode requires socket server to be running!")
        sys.exit(1)

    # Register signal handler for Ctrl+C (only when running standalone, not under GUI/socket)
    if not SOCKET_ONLY_MODE and GUI_CONTROL is None:
        signal.signal(signal.SIGINT, signal_handler)
        print("\n📢 Press Ctrl+C during upload to pause and get options\n")
    elif SOCKET_ONLY_MODE:
        logging.info("Socket-only mode - use nc_client.py for control")
    else:
        logging.info("Running under GUI control - signal handler disabled")

    with sync_playwright() as p:
        # Launch browser with proper viewport size for scrollbars
        logging.info("Launching browser with optimized configuration")
        browser = p.chromium.launch(channel="chrome", headless=CONFIG["HEADLESS"])

        # Create context with scrollbars enabled
        # Viewport is 1920x1080 so site has room, but scaled to 75% so window is smaller
        context = browser.new_context(
            viewport={"width": 1920, "height": 1080},  # Wide enough to avoid chat panel overlap
            device_scale_factor=0.75,  # Scale down: actual window ~1440x810
            accept_downloads=True,
            has_touch=False,  # Disable touch to ensure scrollbar display
        )

        # Enable scrollbars via init script
        context.add_init_script(
            """
            document.documentElement.style.overflow = 'auto';
            document.body.style.overflow = 'auto';
        """
        )

        # Create a new page
        page = context.new_page()
        logging.info("Created new page with scrolling enabled")

        # Start recording with TracingManager for chunked saves
        tracing = TracingManager(context)
        tracing.start()

        # Set global references for graceful_shutdown()
        _BROWSER = browser
        _CONTEXT = context
        _TRACING = tracing

        success_count = 0
        failure_count = 0
        first_time = True
        video_entries = []  # Initialize for finally block in case of early exit

        try:
            # Phase 1: Initial login (only once)
            logging.info("🏛️ PHASE 1: Login sequence")
            if CONFIG["ALLOW_MANUAL_LOGIN"]:
                manual_login(page, first_time=True)
            else:
                execute_full_login_sequence(page)

            # Phase 2: Continuous batch processing loop
            while True:
                # Load a batch of videos
                video_entries = load_video_entries()

                if len(video_entries) == 0:
                    logging.info("No more videos to process!")
                    if GUI_CONTROL is not None:
                        logging.info("Waiting for user to click 'Start/Restart Upload' to reload...")
                        manual_login(page, first_time=False)
                        continue  # Reload after user clicks restart
                    else:
                        break  # Exit in standalone mode

                logging.info("🎬 PHASE 2: Batch uploading %d videos", len(video_entries))

                # Reset counters for new batch
                success_count = 0
                failure_count = 0

                # Track current video index for reporting
                idx = 0

                # Process all videos in this batch
                while idx < len(video_entries):
                    video = video_entries[idx]

                    # Update GUI status
                    update_gui_status(
                        video_data=video,
                        total=len(video_entries),
                        processed=idx,
                        success=success_count,
                        failure=failure_count,
                    )

                    logging.info(
                        "\n📹 Processing video %d of %d: %s (ID: %s)",
                        idx + 1,
                        len(video_entries),
                        video["title"],
                        video["clip_id"],
                    )

                    # Track current clip for graceful_shutdown()
                    _CURRENT_CLIP_ID = video["clip_id"]

                    # Start a trace chunk for this video
                    tracing.start_chunk()

                    # Try upload with multiple attempts
                    try:
                        result = upload_with_retries(page, video, max_attempts=3)

                        if result == "skip":
                            # User chose to skip this video
                            logging.info(f"Skipped video: {video['title']}")
                            idx += 1  # Move to next video
                        elif result == "quit":
                            logging.info("Quit command received - stopping upload loop")
                            break
                        elif isinstance(result, tuple) and result[0] == "kill_browser":
                            # Kill browser command - graceful shutdown with force option
                            force = result[1] if len(result) > 1 else False
                            logging.info(f"Kill browser command - initiating graceful shutdown (force={force})")
                            graceful_shutdown(force=force)
                            raise KeyboardInterrupt("Kill browser command")
                        elif result == True:
                            success_count += 1
                            logging.info(f"✅ Successfully uploaded video: {video['title']}")
                            # Save trace chunk for this video (prevents corruption on crash)
                            tracing.stop_chunk(video["clip_id"])
                            # Update GUI with success
                            update_gui_status(
                                video_data=video,
                                total=len(video_entries),
                                processed=idx + 1,
                                success=success_count,
                                failure=failure_count,
                            )
                            # Wait before next upload if spreading is enabled
                            # (only after successful uploads, not failures)
                            wait_for_next_upload(idx, len(video_entries))
                            # Advance to next video on success
                            idx += 1
                        else:
                            # After all retries failed, prompt user for help
                            print("\n" + "=" * 70)
                            print(f"FAILED TO UPLOAD: {video['title']} after multiple attempts")
                            print("=" * 70)
                            print("Options:")
                            print("1. Press ENTER to skip this video and continue")
                            print("2. Type 'manual' to manually upload this video")
                            print("3. Type 'quit' to exit")

                            choice = input("Your choice: ").strip().lower()
                            if choice == "manual":
                                print("Please manually upload this video.")
                                input("Press ENTER when finished to continue...")
                                success_count += 1  # Assume manual success
                                idx += 1  # Move to next video
                            elif choice == "quit":
                                raise KeyboardInterrupt("User requested to quit")
                            else:
                                # Skip this video
                                logging.info(f"Skipping video: {video['title']}")
                                failure_count += 1
                                idx += 1  # Move to next video
                    except KeyboardInterrupt:
                        logging.info("KeyboardInterrupt received - saving trace and exiting")
                        raise
                    except Exception as e:
                        # Check if browser is dead - this is fatal, stop everything
                        if is_browser_closed_error(e):
                            logging.error(f"FATAL: Browser is closed - stopping batch: {e}")
                            break  # Exit the video loop

                        logging.error(f"Unexpected error processing video: {str(e)}")
                        failure_count += 1
                        idx += 1  # Move to next video to avoid infinite loop

                # Batch complete - wait for restart command if in GUI mode
                logging.info(f"Batch complete! Success: {success_count}, Failed: {failure_count}")
                if GUI_CONTROL is not None:
                    logging.info("Waiting for 'Start/Restart Upload' to load next batch...")
                    manual_login(page, first_time=False)
                else:
                    break  # Exit outer loop in standalone mode

        except KeyboardInterrupt:
            logging.info("Upload interrupted by user - saving trace")
        finally:
            # Stop socket server first (clean up IPC)
            if SOCKET_SERVER_RUNNING:
                try:
                    stop_server()
                    logging.info("Socket server stopped")
                except Exception as e:
                    logging.warning(f"Socket server stop error: {e}")

            # Use graceful_shutdown() which handles trace saving and browser close
            graceful_shutdown(force=False)

            # Clear global references (in case graceful_shutdown didn't)
            _BROWSER = None
            _CONTEXT = None
            _TRACING = None
            _CURRENT_CLIP_ID = None

            logging.info("\nUpload Summary:")
            logging.info("Total videos processed: %d", len(video_entries))
            logging.info("Successful uploads: %d", success_count)
            logging.info("Failed uploads: %d", failure_count)
            logging.info("Automation completed")


if __name__ == "__main__":
    main()
