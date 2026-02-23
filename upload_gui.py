#!/usr/bin/env python3
"""
Textual TUI control panel for LoyalFans upload automation.
Provides live log viewing and interactive controls.
"""

import threading
import queue
import time
from pathlib import Path
from datetime import datetime

from textual.app import App, ComposeResult
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.widgets import Header, Footer, Button, Static, TextArea, Input, Label
from textual.binding import Binding


# Shared state between GUI and upload script
class UploadState:
    """Thread-safe state shared between GUI and upload worker"""
    def __init__(self):
        self.command_queue = queue.Queue()  # GUI -> Worker commands
        self.status_queue = queue.Queue()   # Worker -> GUI status updates
        self.current_video = None
        self.current_id = None
        self.total_videos = 0
        self.processed_count = 0
        self.success_count = 0
        self.failure_count = 0
        self.is_running = True
        self.is_paused = False
        self.batch_size = 10  # Default batch size
        self.spread_hours = 0  # Hours to spread batch over (0 = no spreading)
        self.is_waiting = False  # True when waiting between uploads
        self.waiting_until = None  # datetime of next upload
        self.browser_launched = False  # Browser not launched until user requests
        self.upload_started = False    # Uploads not started until user requests


UPLOAD_STATE = UploadState()
WORKER_THREAD = None  # Global worker thread reference


class StatusPanel(Static):
    """Display current upload status"""

    def on_mount(self) -> None:
        """Set up periodic updates"""
        self.set_interval(0.5, self.update_status)

    def update_status(self) -> None:
        """Update the status display"""
        # Browser status
        if UPLOAD_STATE.browser_launched:
            browser_status = "[green]●READY[/green]"
        else:
            browser_status = "[dim]○Off[/dim]"

        # Upload status
        if UPLOAD_STATE.upload_started:
            if UPLOAD_STATE.is_paused:
                upload_status = "[yellow]⏸PAUSED[/yellow]"
            elif UPLOAD_STATE.is_waiting:
                upload_status = "[yellow]⏳WAIT[/yellow]"
            else:
                upload_status = "[green]▶RUN[/green]"
        else:
            upload_status = "[dim]○Idle[/dim]"

        # Waiting countdown
        wait_info = ""
        if UPLOAD_STATE.is_waiting and UPLOAD_STATE.waiting_until:
            wait_delta = UPLOAD_STATE.waiting_until - datetime.now()
            wait_mins = max(0, wait_delta.total_seconds() / 60)
            wait_info = f" [yellow]⏳ Next upload in {wait_mins:.1f} min[/yellow]"

        if UPLOAD_STATE.current_video:
            video_short = str(UPLOAD_STATE.current_video)[:40] + "..." if len(str(UPLOAD_STATE.current_video)) > 40 else UPLOAD_STATE.current_video
            status_text = f"""[cyan]Browser:[/cyan]{browser_status} [cyan]Uploads:[/cyan]{upload_status} [cyan]Progress:[/cyan]{UPLOAD_STATE.processed_count}/{UPLOAD_STATE.total_videos} [green]✓{UPLOAD_STATE.success_count}[/green] [red]✗{UPLOAD_STATE.failure_count}[/red]{wait_info}
[cyan]Current:[/cyan] {video_short} (ID:{UPLOAD_STATE.current_id})"""
        else:
            status_text = f"""[cyan]Browser:[/cyan]{browser_status} [cyan]Uploads:[/cyan]{upload_status}{wait_info} [dim]| 1.Launch → 2.Login → 3.Start[/dim]"""

        self.update(status_text)


class ConfigPanel(Vertical):
    """Configuration inputs"""

    def compose(self) -> ComposeResult:
        yield Label("Batch Size:")
        yield Input(value="10", placeholder="10", id="batch_size_input")
        yield Label("Spread (hrs):")
        yield Input(value="0", placeholder="0", id="spread_hours_input")


class ActionPanel(Vertical):
    """Action buttons"""

    def compose(self) -> ComposeResult:
        yield Button("Launch", id="btn_launch", variant="primary")
        yield Button("Start", id="btn_start", variant="success", disabled=True)
        yield Button("Pause", id="btn_pause", variant="primary", disabled=True)
        yield Button("Resume", id="btn_resume", variant="success", disabled=True)
        yield Button("Skip", id="btn_skip", variant="warning", disabled=True)
        yield Button("Manual", id="btn_manual", variant="default", disabled=True)
        yield Button("Stop", id="btn_stop", variant="error", disabled=True)
        yield Button("Kill", id="btn_kill", variant="error", disabled=True)
        yield Button("Quit", id="btn_quit", variant="error")


class ControlPanel(Vertical):
    """Combined control panel - kept for button state management"""

    def on_mount(self) -> None:
        """Set up periodic button state updates"""
        self.set_interval(0.3, self.update_button_states)

    def update_button_states(self) -> None:
        """Enable/disable buttons based on current state"""
        global WORKER_THREAD

        # Check if worker thread died (browser killed externally)
        if WORKER_THREAD is not None and not WORKER_THREAD.is_alive():
            if UPLOAD_STATE.browser_launched:
                UPLOAD_STATE.browser_launched = False
                UPLOAD_STATE.upload_started = False
                UPLOAD_STATE.is_paused = False
            WORKER_THREAD = None

        browser_launched = UPLOAD_STATE.browser_launched
        upload_started = UPLOAD_STATE.upload_started

        # Launch button - disable if already launched
        self.app.query_one("#btn_launch", Button).disabled = browser_launched

        # Start button - enable only if browser launched
        self.app.query_one("#btn_start", Button).disabled = not browser_launched

        # These require uploads to be started
        self.app.query_one("#btn_pause", Button).disabled = not upload_started
        self.app.query_one("#btn_resume", Button).disabled = not upload_started
        self.app.query_one("#btn_skip", Button).disabled = not upload_started
        self.app.query_one("#btn_stop", Button).disabled = not upload_started

        # Manual mode and Kill browser - enable if browser launched
        self.app.query_one("#btn_manual", Button).disabled = not browser_launched
        self.app.query_one("#btn_kill", Button).disabled = not browser_launched

    def on_button_pressed(self, event: Button.Pressed) -> None:
        """Handle button clicks"""
        global WORKER_THREAD
        button_id = event.button.id

        if button_id == "btn_launch":
            if UPLOAD_STATE.browser_launched:
                self.app.notify("⚠️ Browser already launched", severity="warning")
                return

            # Get batch size from input field
            batch_input = self.app.query_one("#batch_size_input", Input)
            try:
                batch_size = int(batch_input.value)
                if batch_size < 1:
                    batch_size = 10
                UPLOAD_STATE.batch_size = batch_size
            except ValueError:
                UPLOAD_STATE.batch_size = 10

            # Get spread hours from input field
            spread_input = self.app.query_one("#spread_hours_input", Input)
            try:
                spread_hours = float(spread_input.value)
                if spread_hours < 0:
                    spread_hours = 0
                UPLOAD_STATE.spread_hours = spread_hours
            except ValueError:
                UPLOAD_STATE.spread_hours = 0

            # Start the worker thread (launches browser)
            WORKER_THREAD = threading.Thread(target=run_upload_worker, daemon=True)
            WORKER_THREAD.start()
            UPLOAD_STATE.browser_launched = True
            self.app.notify("🌐 Launching browser... Please login manually", severity="information")

        elif button_id == "btn_start":
            if not UPLOAD_STATE.browser_launched:
                self.app.notify("❌ Launch browser first!", severity="error")
                return

            # Get batch size from input field
            batch_input = self.app.query_one("#batch_size_input", Input)
            try:
                batch_size = int(batch_input.value)
                if batch_size < 1:
                    self.app.notify("❌ Batch size must be at least 1", severity="error")
                    return
                UPLOAD_STATE.batch_size = batch_size
            except ValueError:
                self.app.notify("❌ Invalid batch size - using default (10)", severity="error")
                UPLOAD_STATE.batch_size = 10

            # Get spread hours from input field
            spread_input = self.app.query_one("#spread_hours_input", Input)
            try:
                spread_hours = float(spread_input.value)
                if spread_hours < 0:
                    spread_hours = 0
                UPLOAD_STATE.spread_hours = spread_hours
            except ValueError:
                UPLOAD_STATE.spread_hours = 0

            UPLOAD_STATE.upload_started = True
            UPLOAD_STATE.command_queue.put({"action": "start"})
            spread_msg = f", spread: {UPLOAD_STATE.spread_hours:.1f}h" if UPLOAD_STATE.spread_hours > 0 else ""
            self.app.notify(f"✅ Starting uploads (batch: {UPLOAD_STATE.batch_size}{spread_msg})", severity="information")

        elif button_id == "btn_pause":
            if not UPLOAD_STATE.upload_started:
                self.app.notify("⚠️ No upload in progress", severity="warning")
                return
            UPLOAD_STATE.command_queue.put({"action": "pause"})
            UPLOAD_STATE.is_paused = True
            self.app.notify("⏸ Upload paused", severity="warning")

        elif button_id == "btn_resume":
            if not UPLOAD_STATE.upload_started:
                self.app.notify("⚠️ No upload in progress", severity="warning")
                return
            UPLOAD_STATE.command_queue.put({"action": "resume"})
            UPLOAD_STATE.is_paused = False
            self.app.notify("▶ Upload resumed", severity="information")

        elif button_id == "btn_skip":
            if not UPLOAD_STATE.upload_started:
                self.app.notify("⚠️ No upload in progress", severity="warning")
                return
            UPLOAD_STATE.command_queue.put({"action": "skip"})
            self.app.notify("⏭ Skipping current video", severity="warning")

        elif button_id == "btn_manual":
            UPLOAD_STATE.command_queue.put({"action": "manual"})
            self.app.notify("🔧 Switching to manual mode", severity="information")

        elif button_id == "btn_stop":
            if not UPLOAD_STATE.upload_started:
                self.app.notify("⚠️ No upload in progress", severity="warning")
                return
            UPLOAD_STATE.command_queue.put({"action": "stop"})
            self.app.notify("⏹ Will stop after current video", severity="warning")

        elif button_id == "btn_kill":
            if not UPLOAD_STATE.browser_launched:
                self.app.notify("⚠️ No browser running", severity="warning")
                return
            UPLOAD_STATE.command_queue.put({"action": "kill_browser"})
            UPLOAD_STATE.browser_launched = False
            UPLOAD_STATE.upload_started = False
            UPLOAD_STATE.is_paused = False
            self.app.notify("💀 Killing browser...", severity="warning")

        elif button_id == "btn_quit":
            UPLOAD_STATE.command_queue.put({"action": "quit"})
            UPLOAD_STATE.is_running = False
            self.app.notify("❌ Quitting...", severity="error")
            self.app.exit()


class LogViewer(ScrollableContainer):
    """Right side scrolling log viewer with text selection"""

    def compose(self) -> ComposeResult:
        yield TextArea(id="log_display", read_only=True)

    def on_mount(self) -> None:
        """Set up log tailing"""
        self.log_widget = self.query_one("#log_display", TextArea)
        self.log_widget.load_text("LoyalFans Upload Control Panel\nWaiting for upload to start...\n\n")

        # Start tailing the log file
        self.set_interval(0.2, self.tail_log)

        # Track last position in log file
        self.last_position = 0
        self.log_file = None
        self.log_lines = []

    def tail_log(self) -> None:
        """Tail the log file and display new lines"""
        # Find the most recent log file
        log_files = sorted(Path(".").glob("loyalfans_upload_*.log"))
        if not log_files:
            return

        current_log = log_files[-1]

        # If log file changed, reset position
        if self.log_file != current_log:
            self.log_file = current_log
            self.last_position = 0

        try:
            with open(self.log_file, "r") as f:
                f.seek(self.last_position)
                new_lines = f.readlines()
                self.last_position = f.tell()

                if new_lines:
                    for line in new_lines:
                        self.log_lines.append(line.rstrip())

                    # Keep last 500 lines
                    if len(self.log_lines) > 500:
                        self.log_lines = self.log_lines[-500:]

                    # Check if at bottom before updating
                    try:
                        at_bottom = self.log_widget.scroll_y >= self.log_widget.max_scroll_y - 2
                    except:
                        at_bottom = True

                    # Update the text area
                    self.log_widget.load_text("\n".join(self.log_lines))

                    # Only auto-scroll if was at bottom
                    if at_bottom:
                        self.log_widget.scroll_end(animate=False)
        except Exception as e:
            pass  # Silently ignore file read errors


class UploadControlApp(App):
    """Main Textual application"""

    CSS = """
    Screen {
        background: $surface;
    }

    #left_panel {
        width: 20;
        background: $panel;
        border-right: solid $primary;
    }

    ConfigPanel {
        height: auto;
        padding: 0 1;
        border-bottom: solid $primary;
    }

    ConfigPanel Label {
        margin: 0;
        color: $text;
    }

    ConfigPanel Input {
        width: 100%;
        margin: 0 0 1 0;
    }

    ActionPanel {
        height: 1fr;
        padding: 0;
    }

    ActionPanel Button {
        width: 100%;
        height: auto;
        min-height: 1;
        margin: 0;
        padding: 0;
    }

    ActionPanel Button:disabled {
        background: $surface;
        color: $text-disabled;
        opacity: 0.4;
    }

    ControlPanel {
        width: 0;
        height: 0;
    }

    #right_panel {
        width: 1fr;
    }

    StatusPanel {
        height: 4;
        background: $boost;
        border: solid $primary;
        padding: 0 1;
        margin: 0;
    }

    LogViewer {
        background: $surface;
        padding: 0;
        height: 1fr;
    }

    #log_display {
        background: $surface;
        border: solid $primary;
        height: 100%;
        width: 100%;
    }
    """

    BINDINGS = [
        Binding("b", "focus_batch", "Batch", show=True),
        Binding("s", "focus_spread", "Spread", show=True),
        Binding("p", "pause", "Pause", show=True),
        Binding("r", "resume", "Resume", show=True),
        Binding("k", "skip", "Skip", show=True),
        Binding("q", "quit", "Quit", show=True),
    ]

    def compose(self) -> ComposeResult:
        """Create the layout - left column (config + actions), right column (status + log)"""
        yield Header(show_clock=True)
        with Horizontal():
            with Vertical(id="left_panel"):
                yield ConfigPanel()
                yield ActionPanel()
            yield ControlPanel()  # Hidden, but handles button state updates
            with Vertical(id="right_panel"):
                yield StatusPanel()
                yield LogViewer()
        yield Footer()

    def action_focus_batch(self) -> None:
        """Focus the batch size input"""
        self.query_one("#batch_size_input", Input).focus()

    def action_focus_spread(self) -> None:
        """Focus the spread hours input"""
        self.query_one("#spread_hours_input", Input).focus()

    def action_pause(self) -> None:
        """Keyboard shortcut for pause"""
        UPLOAD_STATE.command_queue.put({"action": "pause"})
        UPLOAD_STATE.is_paused = True

    def action_resume(self) -> None:
        """Keyboard shortcut for resume"""
        UPLOAD_STATE.command_queue.put({"action": "resume"})
        UPLOAD_STATE.is_paused = False

    def action_skip(self) -> None:
        """Skip current video"""
        if UPLOAD_STATE.upload_started:
            UPLOAD_STATE.command_queue.put({"action": "skip"})

    def action_quit(self) -> None:
        """Quit the application"""
        UPLOAD_STATE.command_queue.put({"action": "quit"})
        UPLOAD_STATE.is_running = False
        self.exit()


def run_upload_worker():
    """
    Run the upload script in a background thread.
    """
    import upload_code

    # Set the GUI control object
    upload_code.GUI_CONTROL = UPLOAD_STATE

    # Set the batch size and spread hours from GUI state
    upload_code.CONFIG["BATCH_SIZE"] = UPLOAD_STATE.batch_size
    upload_code.CONFIG["BATCH_SPREAD_HOURS"] = UPLOAD_STATE.spread_hours

    try:
        # Run the main upload function
        upload_code.main()
    except Exception as e:
        import logging
        logging.error(f"Upload worker error: {e}")
    finally:
        UPLOAD_STATE.is_running = False
        UPLOAD_STATE.browser_launched = False
        UPLOAD_STATE.upload_started = False
        UPLOAD_STATE.is_paused = False


def main():
    """Launch the TUI control panel"""
    # Don't auto-start worker - wait for user to click "Launch Browser"
    # Run the Textual app
    app = UploadControlApp()
    app.run()


if __name__ == "__main__":
    main()
