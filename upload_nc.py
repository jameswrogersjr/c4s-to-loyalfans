#!/usr/bin/env python3
"""
NotCurses TUI for LoyalFans upload automation.
Left Panel (lp): Menu, status, progress - static
Right Panel (rp): Scrolling log output
"""

import threading
import queue
import time
import locale
from datetime import datetime, timedelta
from pathlib import Path

from notcurses.notcurses import ffi, lib
import shared_log

locale.setlocale(locale.LC_ALL, "")

# Key constants (PRETERUNICODEBASE = 1115000 = 0x110378)
NCKEY_UP = 0x11037a        # preterunicode(2)
NCKEY_DOWN = 0x11037c      # preterunicode(4)
NCKEY_DEL = 0x11037f       # preterunicode(7)
NCKEY_BACKSPACE = 0x110380 # preterunicode(8)
NCKEY_PGDOWN = 0x110381    # preterunicode(9)
NCKEY_PGUP = 0x110382      # preterunicode(10)
NCKEY_ENTER = 0x1103f1     # preterunicode(121) = 0x110378 + 121
NCKEY_TAB = 0x09
NCKEY_ESC = 0x1b
# ASCII fallback codes
ASCII_BACKSPACE = 8
ASCII_DEL = 127


class UploadState:
    def __init__(self):
        self.command_queue = queue.Queue()
        self.current_video = None
        self.current_id = None
        self.total_videos = 0
        self.processed_count = 0
        self.success_count = 0
        self.failure_count = 0
        self.is_running = True
        self.is_paused = False
        self.batch_size = 1  # Default to 1 for testing
        self.spread_hours = 0  # Hours to spread batch over (0 = no spreading)
        self.is_waiting = False  # True when waiting between uploads
        self.waiting_until = None  # datetime of next upload
        self.browser_launched = False
        self.upload_started = False
        self.batch_start_time = None  # When current batch started


UPLOAD_STATE = UploadState()


class LogBuffer:
    """Wrapper for shared memory log"""
    def __init__(self):
        self.reader = shared_log.get_reader()
        self.writer = shared_log.get_writer()

    def add(self, line):
        self.writer.write(str(line)[:500])

    def get_all(self):
        return self.reader.get_all()

    def clear(self):
        shared_log.clear_logs()


LOG_BUFFER = LogBuffer()


def calculate_batch_eta():
    """
    Calculate estimated time of batch completion.
    Returns (relative_str, absolute_str) or (None, None) if can't calculate.
    """
    state = UPLOAD_STATE

    # Need at least: upload started, total known, some progress
    if not state.upload_started or state.total_videos <= 0:
        return None, None

    remaining = state.total_videos - state.processed_count
    if remaining <= 0:
        return "Done", datetime.now().strftime("%H:%M")

    # Calculate based on spreading if enabled
    if state.spread_hours > 0 and state.total_videos > 1:
        # Use spread timing: remaining gaps * avg delay per gap
        avg_delay_seconds = (state.spread_hours * 3600) / (state.total_videos - 1)
        # Remaining delays = remaining videos - 1 (no delay after last)
        remaining_delays = max(0, remaining - 1)
        # Add ~30 seconds per upload for actual upload time
        eta_seconds = (remaining_delays * avg_delay_seconds) + (remaining * 30)
    elif state.batch_start_time and state.processed_count > 0:
        # Estimate from actual progress
        elapsed = (datetime.now() - state.batch_start_time).total_seconds()
        avg_per_video = elapsed / state.processed_count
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


def clean_text(text):
    """Remove newlines and control characters"""
    if not isinstance(text, str):
        return text
    text = text.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
    return ''.join(c if ord(c) >= 32 else ' ' for c in text)


def putstr(plane, y, x, text, max_width=None):
    """Safe string output with bounds checking"""
    text = clean_text(str(text))
    if max_width:
        text = text[:max_width]
    if text:
        lib.ncplane_putstr_yx(plane, y, x, text.encode('utf-8'))


class TUI:
    def __init__(self):
        self.nc = None
        self.stdplane = None
        self.lp = None  # Left panel
        self.rp = None  # Right panel
        self.running = True
        self.rows = 0
        self.cols = 0
        self.lp_width = 0
        self.rp_width = 0

        # Menu state
        self.menu_index = 0
        self.menu_items = [
            ("Launch Browser", "1", self.do_launch),
            ("Start Uploads", "2", self.do_start),
            ("Pause", "3", self.do_pause),
            ("Resume", "4", self.do_resume),
            ("Skip Video", "5", self.do_skip),
            ("Stop After Current", "6", self.do_stop),
            ("Kill Browser", "7", self.do_kill_browser),
            ("Clear Log", "8", self.do_clear_log),
            ("Quit", "Q", self.do_quit),
        ]

        # Batch size input mode
        self.batch_input_mode = False
        self.batch_input_buffer = ""

        # Spread hours input mode
        self.spread_input_mode = False
        self.spread_input_buffer = ""

        # Log scroll
        self.log_scroll = 0
        self.auto_scroll = True  # Follow new content unless user scrolls up
        self.worker = None

        # Track if left panel needs redraw
        self.lp_dirty = True
        self.last_status = None

    def start(self):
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

        # Create panels - left for menu/status, right for log
        self.lp_width = 38
        self.rp_width = self.cols - self.lp_width

        # Left panel (menu/status)
        lp_opts = ffi.new("ncplane_options *")
        lp_opts.y = 0
        lp_opts.x = 0
        lp_opts.rows = self.rows
        lp_opts.cols = self.lp_width
        lp_opts.flags = 0
        self.lp = lib.ncplane_create(self.stdplane, lp_opts)
        lib.ncplane_set_scrolling(self.lp, 0)

        # Right panel (log)
        rp_opts = ffi.new("ncplane_options *")
        rp_opts.y = 0
        rp_opts.x = self.lp_width
        rp_opts.rows = self.rows
        rp_opts.cols = self.rp_width
        rp_opts.flags = 0
        self.rp = lib.ncplane_create(self.stdplane, rp_opts)
        lib.ncplane_set_scrolling(self.rp, 0)

        # Initialize log - load previous log file if exists
        shared_log.clear_logs()
        self.load_previous_log()
        LOG_BUFFER.add("=== Session Started ===")
        LOG_BUFFER.add("Log loaded. Awaiting commands...")

    def load_previous_log(self):
        """Load the most recent log file into the log buffer"""
        log_files = sorted(Path(".").glob("loyalfans_upload_*.log"))
        if not log_files:
            return

        latest_log = log_files[-1]
        try:
            with open(latest_log, "r", errors="replace") as f:
                lines = f.readlines()
                # Load last 200 lines to avoid overwhelming the buffer
                for line in lines[-200:]:
                    clean_line = line.strip()
                    if clean_line:
                        LOG_BUFFER.add(clean_line)
            LOG_BUFFER.add(f"[Loaded {min(len(lines), 200)} lines from {latest_log.name}]")
        except Exception as e:
            LOG_BUFFER.add(f"[Could not load previous log: {e}]")

    def stop(self):
        if self.nc:
            lib.notcurses_stop(self.nc)

    def get_status_tuple(self):
        """Get current status as tuple for change detection"""
        return (
            UPLOAD_STATE.browser_launched,
            UPLOAD_STATE.upload_started,
            UPLOAD_STATE.is_paused,
            UPLOAD_STATE.is_waiting,
            UPLOAD_STATE.waiting_until,
            UPLOAD_STATE.processed_count,
            UPLOAD_STATE.total_videos,
            UPLOAD_STATE.success_count,
            UPLOAD_STATE.failure_count,
            UPLOAD_STATE.current_video,
            UPLOAD_STATE.batch_size,
            UPLOAD_STATE.spread_hours,
            self.menu_index,
            self.batch_input_mode,
            self.batch_input_buffer,
            self.spread_input_mode,
            self.spread_input_buffer,
        )

    def draw_left_panel(self):
        """Draw left panel - menu and status"""
        p = self.lp
        w = self.lp_width
        lib.ncplane_erase(p)

        y = 0

        # Header
        lib.ncplane_set_fg_rgb8(p, 0, 255, 255)
        putstr(p, y, 1, "=== LOYALFANS UPLOAD ===", w - 2)
        y += 2

        # Status section
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        putstr(p, y, 1, "STATUS", w - 2)
        y += 1

        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        putstr(p, y, 1, "Browser:")
        if UPLOAD_STATE.browser_launched:
            lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
            putstr(p, y, 11, "READY")
        else:
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            putstr(p, y, 11, "not started")
        y += 1

        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        putstr(p, y, 1, "Uploads:")
        if UPLOAD_STATE.upload_started:
            if UPLOAD_STATE.is_paused:
                lib.ncplane_set_fg_rgb8(p, 255, 165, 0)
                putstr(p, y, 11, "PAUSED")
            else:
                lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
                putstr(p, y, 11, "RUNNING")
        else:
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            putstr(p, y, 11, "idle")
        y += 2

        # Batch size (editable)
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        putstr(p, y, 1, "Batch Size:")
        if self.batch_input_mode:
            lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
            if self.batch_input_buffer:
                lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
                putstr(p, y, 13, f"[{self.batch_input_buffer}_]")
                hint_x = 13 + len(self.batch_input_buffer) + 4
            else:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                putstr(p, y, 13, f"[_]")
                hint_x = 17
            lib.ncplane_set_bg_default(p)
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            putstr(p, y, hint_x, "Enter/Esc")
        else:
            lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
            putstr(p, y, 13, str(UPLOAD_STATE.batch_size))
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            putstr(p, y, 13 + len(str(UPLOAD_STATE.batch_size)) + 1, "(B to edit)")
        y += 1

        # Spread hours (editable)
        lib.ncplane_set_fg_rgb8(p, 200, 200, 200)
        putstr(p, y, 1, "Spread hrs:")
        if self.spread_input_mode:
            lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
            if self.spread_input_buffer:
                lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
                putstr(p, y, 13, f"[{self.spread_input_buffer}_]")
                hint_x = 13 + len(self.spread_input_buffer) + 4
            else:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                putstr(p, y, 13, f"[_]")
                hint_x = 17
            lib.ncplane_set_bg_default(p)
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            putstr(p, y, hint_x, "Enter/Esc")
        else:
            lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
            spread_str = f"{UPLOAD_STATE.spread_hours:.1f}" if UPLOAD_STATE.spread_hours > 0 else "0"
            putstr(p, y, 13, spread_str)
            lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
            putstr(p, y, 13 + len(spread_str) + 1, "(S to edit)")
        y += 1

        # Waiting status
        if UPLOAD_STATE.is_waiting and UPLOAD_STATE.waiting_until:
            from datetime import datetime
            wait_delta = UPLOAD_STATE.waiting_until - datetime.now()
            wait_mins = max(0, wait_delta.total_seconds() / 60)
            lib.ncplane_set_fg_rgb8(p, 255, 200, 0)
            putstr(p, y, 1, f"Next: {wait_mins:.1f} min")
            y += 1

        y += 1

        # Progress
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        putstr(p, y, 1, "PROGRESS", w - 2)
        y += 1

        lib.ncplane_set_fg_rgb8(p, 0, 200, 255)
        putstr(p, y, 1, f"Videos: {UPLOAD_STATE.processed_count}/{UPLOAD_STATE.total_videos}")
        y += 1

        lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
        putstr(p, y, 1, f"Success: {UPLOAD_STATE.success_count}")
        lib.ncplane_set_fg_rgb8(p, 255, 80, 80)
        putstr(p, y, 16, f"Failed: {UPLOAD_STATE.failure_count}")
        y += 1

        # Batch ETA
        eta_rel, eta_abs = calculate_batch_eta()
        if eta_rel and eta_abs:
            lib.ncplane_set_fg_rgb8(p, 180, 180, 255)
            putstr(p, y, 1, f"Batch ETA: {eta_rel} ({eta_abs})")
            y += 1
        y += 1

        # Current video
        if UPLOAD_STATE.current_video:
            lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
            putstr(p, y, 1, "CURRENT VIDEO", w - 2)
            y += 1
            lib.ncplane_set_fg_rgb8(p, 255, 255, 255)
            title = str(UPLOAD_STATE.current_video)[:w - 3]
            putstr(p, y, 1, title)
            y += 1
            if UPLOAD_STATE.current_id:
                lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
                putstr(p, y, 1, f"ID: {UPLOAD_STATE.current_id}")
            y += 2

        # Separator
        lib.ncplane_set_fg_rgb8(p, 60, 60, 60)
        putstr(p, y, 0, "-" * w)
        y += 1

        # Menu header
        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        putstr(p, y, 1, "MENU (Up/Dn + Enter, or hotkey)", w - 2)
        y += 1

        # Menu items
        for i, (label, hotkey, _) in enumerate(self.menu_items):
            if y >= self.rows - 1:
                break

            # Check availability
            avail = True
            if "Start" in label and not UPLOAD_STATE.browser_launched:
                avail = False
            elif label in ["Pause", "Resume", "Skip Video", "Stop After Current"]:
                if not UPLOAD_STATE.upload_started:
                    avail = False
            elif label == "Kill Browser" and not UPLOAD_STATE.browser_launched:
                avail = False

            # Format: [hotkey] Label
            display = f"[{hotkey}] {label}"

            # Highlight selected
            if i == self.menu_index:
                lib.ncplane_set_bg_rgb8(p, 40, 40, 80)
                lib.ncplane_set_fg_rgb8(p, 255, 255, 255)
                for x in range(w):
                    lib.ncplane_putstr_yx(p, y, x, b" ")
                putstr(p, y, 1, f"> {display}")
                lib.ncplane_set_bg_default(p)
            else:
                if not avail:
                    lib.ncplane_set_fg_rgb8(p, 60, 60, 60)
                elif "Quit" in label:
                    lib.ncplane_set_fg_rgb8(p, 200, 80, 80)
                elif label in ["Launch Browser", "Start Uploads", "Resume"]:
                    lib.ncplane_set_fg_rgb8(p, 0, 200, 0)
                elif label in ["Pause", "Stop After Current", "Skip Video"]:
                    lib.ncplane_set_fg_rgb8(p, 200, 150, 0)
                else:
                    lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
                putstr(p, y, 1, f"  {display}")

            y += 1

        # Help/Legend section at bottom
        help_start = self.rows - 11
        if y < help_start:
            y = help_start

        lib.ncplane_set_fg_rgb8(p, 60, 60, 60)
        putstr(p, y, 0, "-" * w)
        y += 1

        lib.ncplane_set_fg_rgb8(p, 150, 150, 150)
        putstr(p, y, 1, "KEYS")
        y += 1

        lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
        putstr(p, y, 1, "B  Edit batch size")
        y += 1
        putstr(p, y, 1, "S  Edit spread hours")
        y += 1
        putstr(p, y, 1, "1-8  Menu hotkeys")
        y += 1
        putstr(p, y, 1, "Up/Dn  Navigate menu")
        y += 1
        putstr(p, y, 1, "[/]  Scroll log 10 lines")
        y += 1
        putstr(p, y, 1, "-/+  Scroll log 1 line")
        y += 1
        putstr(p, y, 1, "G  Jump to bottom")
        y += 1
        putstr(p, y, 1, "Q  Quit")

        lib.ncplane_set_fg_default(p)
        lib.ncplane_set_bg_default(p)

    def draw_right_panel(self):
        """Draw right panel - scrolling log"""
        p = self.rp
        w = self.rp_width
        lib.ncplane_erase(p)

        # Header
        lib.ncplane_set_fg_rgb8(p, 255, 255, 0)
        putstr(p, 0, 1, "=== LOG ===", w - 2)

        # Read log lines
        LOG_BUFFER.reader.read_new()
        lines = LOG_BUFFER.get_all()

        content_height = self.rows - 2  # Header + footer
        max_scroll = max(0, len(lines) - content_height)

        # Auto-scroll to bottom when following new content
        if self.auto_scroll:
            self.log_scroll = max_scroll

        # Clamp scroll
        self.log_scroll = max(0, min(self.log_scroll, max_scroll))

        # Re-enable auto-scroll if user reached the bottom
        if self.log_scroll >= max_scroll:
            self.auto_scroll = True

        # Draw lines
        for i in range(content_height):
            y = i + 1
            idx = self.log_scroll + i

            if idx < len(lines):
                line = clean_text(lines[idx])[:w - 2]

                # Color based on content
                if "ERROR" in line or "FAIL" in line or "❌" in line:
                    lib.ncplane_set_fg_rgb8(p, 255, 80, 80)
                elif "WARNING" in line:
                    lib.ncplane_set_fg_rgb8(p, 255, 200, 0)
                elif "SUCCESS" in line or "✅" in line:
                    lib.ncplane_set_fg_rgb8(p, 0, 255, 0)
                elif "INFO" in line:
                    lib.ncplane_set_fg_rgb8(p, 0, 200, 255)
                elif line.startswith("="):
                    lib.ncplane_set_fg_rgb8(p, 0, 255, 255)
                else:
                    lib.ncplane_set_fg_rgb8(p, 180, 180, 180)

                putstr(p, y, 1, line)

        # Scroll indicator
        lib.ncplane_set_fg_rgb8(p, 100, 100, 100)
        if len(lines) > content_height:
            pct = int((self.log_scroll / max(1, max_scroll)) * 100) if max_scroll > 0 else 100
            putstr(p, self.rows - 1, 1, f"[Line {self.log_scroll + 1}/{len(lines)}, {pct}%]")
        else:
            putstr(p, self.rows - 1, 1, f"[{len(lines)} lines]")

        lib.ncplane_set_fg_default(p)

    def render(self):
        """Render both panels"""
        # Check if worker thread died (browser killed externally)
        if self.worker is not None and not self.worker.is_alive():
            if UPLOAD_STATE.browser_launched:
                UPLOAD_STATE.browser_launched = False
                UPLOAD_STATE.upload_started = False
                UPLOAD_STATE.is_paused = False
                LOG_BUFFER.add("[INFO] Browser process ended")
            self.worker = None

        current_status = self.get_status_tuple()
        if self.lp_dirty or current_status != self.last_status:
            self.draw_left_panel()
            self.last_status = current_status
            self.lp_dirty = False

        self.draw_right_panel()
        lib.notcurses_render(self.nc)

    def handle_input(self):
        ni = ffi.new("ncinput *")

        # Drain input queue to prevent key bounce
        # Collect all pending keys, then process them appropriately
        pending_keys = []
        max_drain = 20  # Safety limit

        while len(pending_keys) < max_drain:
            key = lib.notcurses_get_nblock(self.nc, ni)
            if key == 0 or key == ffi.cast("uint32_t", -1):
                break

            # Filter out RELEASE and REPEAT events (Kitty/Alacritty send both)
            # NCTYPE values: UNKNOWN=0, PRESS=1, REPEAT=2, RELEASE=3
            if ni.evtype == 3 or ni.evtype == 2:
                continue

            pending_keys.append(key)

        if not pending_keys:
            return

        # In text input modes, process ALL keys (for typing)
        # In normal mode, only process the LAST key (debounce navigation)
        if self.batch_input_mode or self.spread_input_mode:
            # Process each key for text input
            for key in pending_keys:
                self._process_single_key(key)
        else:
            # Only process last key for navigation (debounce)
            self._process_single_key(pending_keys[-1])

    def _process_single_key(self, key):
        """Process a single key input."""

        # Batch input mode handling
        if self.batch_input_mode:
            # Enter - confirm (check all possible Enter key codes)
            if key in (NCKEY_ENTER, 13, 10, ord('\r'), ord('\n')):
                if self.batch_input_buffer:
                    try:
                        new_size = int(self.batch_input_buffer)
                        if new_size >= 1:
                            UPLOAD_STATE.batch_size = new_size
                            LOG_BUFFER.add(f"[INFO] Batch size set to {new_size}")
                        else:
                            LOG_BUFFER.add("[ERROR] Batch size must be >= 1")
                    except ValueError:
                        LOG_BUFFER.add("[ERROR] Invalid batch size")
                else:
                    LOG_BUFFER.add("[INFO] Batch size unchanged")
                self.batch_input_mode = False
                self.batch_input_buffer = ""
                self.lp_dirty = True
                return
            # Escape - cancel
            elif key == NCKEY_ESC or key == 27:
                self.batch_input_mode = False
                self.batch_input_buffer = ""
                LOG_BUFFER.add("[INFO] Batch edit cancelled")
                self.lp_dirty = True
                return
            # Backspace/Delete - remove last character
            elif key in (NCKEY_BACKSPACE, NCKEY_DEL, ASCII_BACKSPACE, ASCII_DEL):
                if self.batch_input_buffer:
                    self.batch_input_buffer = self.batch_input_buffer[:-1]
                self.lp_dirty = True
                return
            # Digits - append
            elif ord('0') <= key <= ord('9'):
                if len(self.batch_input_buffer) < 5:  # Max 99999
                    self.batch_input_buffer += chr(key)
                self.lp_dirty = True
                return
            else:
                return  # Ignore other keys in batch input mode

        # Spread input mode handling
        if self.spread_input_mode:
            # Enter - confirm
            if key in (NCKEY_ENTER, 13, 10, ord('\r'), ord('\n')):
                if self.spread_input_buffer:
                    try:
                        new_spread = float(self.spread_input_buffer)
                        if new_spread >= 0:
                            UPLOAD_STATE.spread_hours = new_spread
                            LOG_BUFFER.add(f"[INFO] Spread hours set to {new_spread:.1f}")
                        else:
                            LOG_BUFFER.add("[ERROR] Spread hours must be >= 0")
                    except ValueError:
                        LOG_BUFFER.add("[ERROR] Invalid spread hours")
                else:
                    LOG_BUFFER.add("[INFO] Spread hours unchanged")
                self.spread_input_mode = False
                self.spread_input_buffer = ""
                self.lp_dirty = True
                return
            # Escape - cancel
            elif key == NCKEY_ESC or key == 27:
                self.spread_input_mode = False
                self.spread_input_buffer = ""
                LOG_BUFFER.add("[INFO] Spread edit cancelled")
                self.lp_dirty = True
                return
            # Backspace/Delete - remove last character
            elif key in (NCKEY_BACKSPACE, NCKEY_DEL, ASCII_BACKSPACE, ASCII_DEL):
                if self.spread_input_buffer:
                    self.spread_input_buffer = self.spread_input_buffer[:-1]
                self.lp_dirty = True
                return
            # Digits and decimal point - append
            elif ord('0') <= key <= ord('9') or key == ord('.'):
                if len(self.spread_input_buffer) < 6:  # Max 999.99
                    # Only allow one decimal point
                    if key == ord('.') and '.' in self.spread_input_buffer:
                        return
                    self.spread_input_buffer += chr(key)
                self.lp_dirty = True
                return
            else:
                return  # Ignore other keys in spread input mode

        # Normal mode - Global keys
        if key == ord('q') or key == ord('Q'):
            self.do_quit()
            return

        if key == ord('b') or key == ord('B'):
            self.batch_input_mode = True
            self.batch_input_buffer = ""  # Start empty so user can type fresh
            self.lp_dirty = True
            return

        if key == ord('s') or key == ord('S'):
            self.spread_input_mode = True
            self.spread_input_buffer = ""  # Start empty so user can type fresh
            self.lp_dirty = True
            return

        # Hotkeys for menu items (only check if key is in ASCII range)
        if key < 128:
            for i, (label, hotkey, fn) in enumerate(self.menu_items):
                if chr(key).upper() == hotkey.upper():
                    self.menu_index = i
                    fn()
                    self.lp_dirty = True
                    return

        # Navigation
        if key == NCKEY_UP or key == ord('k'):
            self.menu_index = (self.menu_index - 1) % len(self.menu_items)
            self.lp_dirty = True
        elif key == NCKEY_DOWN or key == ord('j'):
            self.menu_index = (self.menu_index + 1) % len(self.menu_items)
            self.lp_dirty = True
        elif key in (NCKEY_ENTER, 13, 10, ord('\r'), ord('\n')):
            _, _, fn = self.menu_items[self.menu_index]
            fn()
            self.lp_dirty = True
        elif key == NCKEY_PGUP or key == ord('['):
            self.log_scroll = max(0, self.log_scroll - 10)
            self.auto_scroll = False  # User scrolled up, stop auto-scroll
        elif key == NCKEY_PGDOWN or key == ord(']'):
            self.log_scroll += 10
            # Re-enable auto-scroll if user scrolls to bottom
            # (will be clamped in draw_right_panel, check there)
        elif key == ord('-') or key == ord('_'):
            # Single line scroll up
            self.log_scroll = max(0, self.log_scroll - 1)
            self.auto_scroll = False
        elif key == ord('=') or key == ord('+'):
            # Single line scroll down
            self.log_scroll += 1
        elif key == ord('g') or key == ord('G'):
            # Jump to bottom and re-enable auto-scroll
            self.auto_scroll = True

    # === Actions ===
    def do_launch(self):
        if UPLOAD_STATE.browser_launched:
            LOG_BUFFER.add("[WARNING] Browser already running")
            return
        spread_msg = f", spread: {UPLOAD_STATE.spread_hours:.1f}h" if UPLOAD_STATE.spread_hours > 0 else ""
        LOG_BUFFER.add(f"[INFO] Launching browser (batch: {UPLOAD_STATE.batch_size}{spread_msg})...")
        self.worker = threading.Thread(target=worker_main, daemon=True)
        self.worker.start()
        UPLOAD_STATE.browser_launched = True

    def do_start(self):
        if not UPLOAD_STATE.browser_launched:
            LOG_BUFFER.add("[ERROR] Launch browser first!")
            return
        UPLOAD_STATE.upload_started = True
        UPLOAD_STATE.batch_start_time = datetime.now()
        UPLOAD_STATE.command_queue.put({"action": "start"})
        spread_msg = f", spread: {UPLOAD_STATE.spread_hours:.1f}h" if UPLOAD_STATE.spread_hours > 0 else ""
        LOG_BUFFER.add(f"[INFO] Starting uploads (batch: {UPLOAD_STATE.batch_size}{spread_msg})")

    def do_pause(self):
        if not UPLOAD_STATE.upload_started:
            LOG_BUFFER.add("[WARNING] Nothing to pause")
            return
        UPLOAD_STATE.is_paused = True
        UPLOAD_STATE.command_queue.put({"action": "pause"})
        LOG_BUFFER.add("[INFO] Paused")

    def do_resume(self):
        if not UPLOAD_STATE.upload_started:
            LOG_BUFFER.add("[WARNING] Nothing to resume")
            return
        UPLOAD_STATE.is_paused = False
        UPLOAD_STATE.command_queue.put({"action": "resume"})
        LOG_BUFFER.add("[INFO] Resumed")

    def do_skip(self):
        if not UPLOAD_STATE.upload_started:
            LOG_BUFFER.add("[WARNING] Nothing to skip")
            return
        UPLOAD_STATE.command_queue.put({"action": "skip"})
        LOG_BUFFER.add("[WARNING] Skipping current video")

    def do_stop(self):
        if not UPLOAD_STATE.upload_started:
            LOG_BUFFER.add("[WARNING] Nothing to stop")
            return
        UPLOAD_STATE.command_queue.put({"action": "stop"})
        LOG_BUFFER.add("[WARNING] Stopping after current video")

    def do_kill_browser(self, force=False):
        if not UPLOAD_STATE.browser_launched:
            LOG_BUFFER.add("[WARNING] No browser running")
            return
        # Send kill_browser command with force option
        # force=True skips graceful shutdown attempts and force-kills immediately
        UPLOAD_STATE.command_queue.put({"action": "kill_browser", "force": force})
        if force:
            LOG_BUFFER.add("[WARNING] Force killing browser (skipping graceful shutdown)...")
        else:
            LOG_BUFFER.add("[INFO] Gracefully shutting down browser (saving trace)...")
        # Reset states
        UPLOAD_STATE.browser_launched = False
        UPLOAD_STATE.upload_started = False
        UPLOAD_STATE.is_paused = False

    def do_clear_log(self):
        LOG_BUFFER.clear()
        self.log_scroll = 0
        LOG_BUFFER.add("[INFO] Log cleared")

    def do_quit(self):
        # Send quit command to worker
        UPLOAD_STATE.command_queue.put({"action": "quit"})
        UPLOAD_STATE.is_running = False
        self.running = False

    def run(self):
        try:
            self.start()
            while self.running:
                self.handle_input()
                self.render()
                time.sleep(0.033)
        except KeyboardInterrupt:
            UPLOAD_STATE.command_queue.put({"action": "quit"})
            UPLOAD_STATE.is_running = False
        finally:
            # Wait for worker thread to finish to avoid EPIPE errors
            if self.worker is not None and self.worker.is_alive():
                LOG_BUFFER.add("[INFO] Waiting for browser to close...")
                self.draw_right_panel()
                lib.notcurses_render(self.nc)
                self.worker.join(timeout=5.0)  # Wait up to 5 seconds
            self.stop()


class LogRedirector:
    """Redirects stdout/stderr to LOG_BUFFER"""
    def __init__(self, prefix=""):
        self.prefix = prefix
        self.buffer = ""

    def write(self, text):
        if text:
            self.buffer += text
            # Process complete lines
            while '\n' in self.buffer:
                line, self.buffer = self.buffer.split('\n', 1)
                if line.strip():
                    LOG_BUFFER.add(f"{self.prefix}{line.strip()}")

    def flush(self):
        if self.buffer.strip():
            LOG_BUFFER.add(f"{self.prefix}{self.buffer.strip()}")
            self.buffer = ""


def worker_main():
    import sys
    import logging

    # Custom handler that writes to our LOG_BUFFER
    class LogBufferHandler(logging.Handler):
        def emit(self, record):
            msg = self.format(record)
            LOG_BUFFER.add(msg)

    # Clear ALL existing handlers to prevent accumulation on relaunch
    logging.root.handlers.clear()

    # Add only our custom handler
    handler = LogBufferHandler()
    handler.setFormatter(logging.Formatter('%(message)s'))
    logging.root.addHandler(handler)
    logging.root.setLevel(logging.INFO)

    # Redirect stdout/stderr for any print() calls
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    sys.stdout = LogRedirector("")
    sys.stderr = LogRedirector("")

    try:
        import upload_code

        # Also clear any handlers that upload_code might have added during import
        logging.root.handlers.clear()
        logging.root.addHandler(handler)

        upload_code.GUI_CONTROL = UPLOAD_STATE
        upload_code.CONFIG["BATCH_SIZE"] = UPLOAD_STATE.batch_size
        upload_code.CONFIG["BATCH_SPREAD_HOURS"] = UPLOAD_STATE.spread_hours
        upload_code.main()
    except Exception as e:
        LOG_BUFFER.add(f"[ERROR] {e}")
    finally:
        # Restore stdout/stderr
        sys.stdout = old_stdout
        sys.stderr = old_stderr
        # Clean up our handler to prevent accumulation on next launch
        logging.root.handlers.clear()
        UPLOAD_STATE.browser_launched = False


def main():
    TUI().run()


if __name__ == "__main__":
    main()
