# LoyalFans Upload Automation

Automated video upload tool for migrating content to LoyalFans.com.

## Disclaimer

**This is not really a "community" project.** It is not meant for general use, but only if you have a specific need. If you want to use this project, you should be comfortable downloading it and hacking on it.

This is something I had Claude.ai build with lots of hacking from me to achieve a specific goal for a friend (uploading about 4k videos to LoyalFans previously hosted on another provider). Feel free to use it as you will.

**I make no guarantees as to the suitability, safety, or fitness of this code. It may eat your neighbor's cat.**

## What It Does

This tool automates the tedious process of uploading videos to LoyalFans.com. It was built specifically to migrate ~4,000 videos from Clips4Sale to LoyalFans, but could be adapted for similar bulk upload needs.

Features:
- **Batch processing** - Upload videos in configurable batches
- **Two TUI interfaces** - Textual (recommended) or NotCurses
- **Automatic file discovery** - Finds cover images and preview videos
- **Preview generation** - GPU-accelerated preview clip creation (AMD/Intel VAAPI)
- **Progress tracking** - Remembers what's been uploaded across sessions
- **Skip list** - Mark problematic videos to skip
- **Manual login** - You handle CAPTCHA/2FA, automation does the rest
- **Error recovery** - Auto-skip after failures, detailed logging

## How It Works

```
┌─────────────────┐     ┌─────────────┐     ┌─────────────────┐
│  C4S HTML       │     │  SQLite     │     │  LoyalFans.com  │
│  Export Files   │────▶│  Database   │────▶│  (via Playwright)│
└─────────────────┘     └─────────────┘     └─────────────────┘
   parse_clips.py          clips.db           upload_code.py
```

1. **Parse** - Extract video metadata from Clips4Sale HTML exports
2. **Store** - Save to SQLite database with titles, descriptions, prices, filenames
3. **Upload** - Automate browser to fill forms and upload files to LoyalFans

## Quick Start

```bash
# Setup
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chrome

# Run
python upload_gui.py
```

Then:
1. Set batch size
2. Click "Launch Browser"
3. Login manually in the browser
4. Navigate to your Video Store
5. Click "Start Uploads"
6. Watch it go

## Interface

```
┌──────────────────┬──────────────────────────────────────────────┐
│ Batch Size: [10] │ Browser: READY  Uploads: RUNNING             │
│                  │ Progress: 5/10  ✓3  ✗2                       │
│ 🌐 Launch Browser│────────────────────────────────────────────── │
│ ✅ Start Uploads │ === LOG ===                                   │
│ ⏸ Pause Upload   │ 03:27:08 - Uploading: Video Title            │
│ ▶ Resume Upload  │ 03:27:09 - Title filled successfully         │
│ ⏭ Skip Current   │ 03:27:10 - Cover image uploaded              │
│ 💀 Kill Browser  │ 03:27:11 - Published successfully            │
│ ❌ Quit          │                                               │
└──────────────────┴──────────────────────────────────────────────┘
```

## Requirements

- Linux (tested on Ubuntu)
- Python 3.10+
- Google Chrome
- Your video files organized in directories
- A SQLite database with video metadata

## Documentation

- [INSTALL.md](INSTALL.md) - Detailed installation instructions
- [USAGE.md](USAGE.md) - Complete usage guide
- [CLAUDE.md](CLAUDE.md) - Development notes for Claude Code

## Project Structure

```
loyalfans-upload/
├── upload_gui.py        # Textual TUI (recommended)
├── upload_nc.py         # NotCurses TUI (alternative)
├── upload_code.py       # Core upload automation
├── parse_clips.py       # C4S HTML parser
├── generate_previews.py # GPU-accelerated preview generation
├── shared_log.py        # Shared memory logging
├── clips.db             # Video metadata database
├── lmedia/
│   ├── clips/           # Video files
│   ├── clip_images/     # Preview videos (<400MB, <80s)
│   └── all_by_.../      # Thumbnail images
├── processed_clips.txt  # Tracking file
├── skip_list.txt        # Skip list
└── RESEARCH/            # Analysis and planning documents
```

## Why This Exists

A friend needed to migrate thousands of videos from one platform to another. Doing it manually would take weeks. This tool reduced that to a few days of mostly unattended operation.

It's rough around the edges, has hardcoded paths, and makes assumptions about file organization that may not match your setup. But it works (or worked, as of late 2024) for the specific use case it was built for.

## License

MIT License - See [LICENSE](LICENSE) for details.

## Built With

- [Playwright](https://playwright.dev/) - Browser automation
- [Textual](https://textual.textualize.io/) - Terminal UI
- [NotCurses](https://github.com/dankamongmen/notcurses) - Alternative terminal UI
- [Claude](https://claude.ai/) - AI pair programming
- Spite and determination
