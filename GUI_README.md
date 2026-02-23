# LoyalFans Upload TUI Control Panel

A beautiful terminal-based control panel for managing the LoyalFans upload automation.

## Features

- **Live Log Viewing**: Watch the upload process in real-time with color-coded logs
- **Interactive Controls**: Pause, resume, skip videos, or switch to manual mode with button clicks
- **Status Dashboard**: See current video, progress, success/failure counts
- **No Signal Issues**: Browser window stays open when you use controls (no more Ctrl+C killing the browser!)

## Installation

The Textual library is already installed in your virtual environment.

## Usage

### Starting the GUI

```bash
source .venv/bin/activate
python upload_gui.py
```

### Control Buttons

- **⏸ Pause Upload**: Pause the current upload process
- **▶ Resume Upload**: Resume after pausing
- **⏭ Skip Current Video**: Skip the current video and move to the next
- **🔧 Manual Mode**: Stop automation and let you complete the current upload manually
- **⏹ Stop After Current**: Finish the current video and then stop
- **❌ Quit Immediately**: Stop everything and exit

### Keyboard Shortcuts

- `p` - Pause
- `r` - Resume
- `q` - Quit

### Layout

```
┌─────────────────────────────────────────────────────────────┐
│ LoyalFans Upload Control Panel              [Clock]         │
├─────────────────────────────────────────────────────────────┤
│ Current Video: Mature Feet 62                               │
│ Video ID: 1412957                                           │
│ Progress: 4/100 videos                                      │
│ ✅ Success: 3  ❌ Failed: 0                                  │
│ Status: ▶ RUNNING                                            │
├──────────────┬──────────────────────────────────────────────┤
│              │ Log Output                                   │
│  ⏸ Pause     ├──────────────────────────────────────────────┤
│  ▶ Resume    │ 2025-10-10 21:37:33 - INFO - Starting...    │
│  ⏭ Skip      │ 2025-10-10 21:37:36 - INFO - Uploading...   │
│  🔧 Manual   │ 2025-10-10 21:37:40 - INFO - Success!       │
│  ⏹ Stop      │ ...                                          │
│  ❌ Quit     │                                              │
│              │ [Auto-scrolling log view]                   │
│              │                                              │
└──────────────┴──────────────────────────────────────────────┘
```

## How It Works

1. The GUI runs in the main terminal window
2. The upload script runs in a background thread
3. Commands are sent via thread-safe queues
4. The browser window stays open regardless of what buttons you click
5. Logs are tailed in real-time from the log file

## Benefits Over Ctrl+C

- **Browser stays open**: Clicking buttons doesn't kill the Playwright browser
- **Visual feedback**: See exactly what's happening in real-time
- **Easier control**: Click buttons instead of remembering keyboard shortcuts
- **Status at a glance**: See progress, counts, and current video all in one place

## Troubleshooting

### GUI doesn't start
Make sure Textual is installed:
```bash
pip install textual
```

### Log not updating
The GUI tails the most recent `loyalfans_upload_*.log` file. Make sure the upload script is creating log files.

### Browser closes when clicking buttons
This shouldn't happen! If it does, check that `upload_code.GUI_CONTROL` is being set properly.
