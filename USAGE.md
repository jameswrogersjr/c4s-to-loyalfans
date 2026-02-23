# Usage Guide

LoyalFans Upload Automation - Usage Instructions

> **Note**: This is not really a "community" project. It is not meant for general use, but only if you have a specific need. If you want to use this project, you should be comfortable downloading it and hacking on it. This is something I had Claude.ai build with lots of hacking from me to achieve a specific goal for a friend (uploading about 4k videos to LoyalFans previously hosted on another provider). Feel free to use it as you will. I make no guarantees as to the suitability, safety, or fitness of this code. It may eat your neighbor's cat.

## Overview

This tool automates uploading videos to LoyalFans.com from a local database. It provides two graphical interfaces:

- **Textual TUI** (`upload_gui.py`) - Recommended, easier to use
- **NotCurses TUI** (`upload_nc.py`) - VASTLY BETTER, requires additional setup

Both interfaces allow you to:
- Launch and control the browser
- Start/pause/resume uploads
- Monitor progress in real-time
- Skip problematic videos
- Process videos in configurable batches

## Quick Start

```bash
# Activate environment
source .venv/bin/activate

# Run the Textual TUI (recommended)
python upload_gui.py

# Or run the NotCurses TUI
python upload_nc.py
```

## Textual TUI (upload_gui.py)

### Interface Layout

```
┌─────────────────────────────────────────────────────────────────┐
│ LoyalFans Upload Control                                    │
├──────────────────┬──────────────────────────────────────────────┤
│ Batch Size: [10] │ Browser: READY  Uploads: RUNNING            │
│                  │ Progress: 5/10  ✓3  ✗2                       │
│ 🌐 Launch Browser│ Current: Video Title (ID: 12345)            │
│ ✅ Start Uploads │──────────────────────────────────────────────│
│ ⏸ Pause Upload   │ === LOG ===                                  │
│ ▶ Resume Upload  │ 2025-11-29 03:27:08 - Starting upload...     │
│ ⏭ Skip Current   │ 2025-11-29 03:27:09 - Title filled           │
│ 🔧 Manual Mode   │ 2025-11-29 03:27:10 - Video uploaded         │
│ ⏹ Stop After Cur │ 2025-11-29 03:27:11 - Published successfully │
│ 💀 Kill Browser  │                                              │
│ ❌ Quit          │                                              │
└──────────────────┴──────────────────────────────────────────────┘
```

### Workflow

1. **Set Batch Size**: Enter the number of videos to process per batch
2. **Launch Browser**: Click to open Chrome with LoyalFans
3. **Login Manually**: Complete login in the browser (handles CAPTCHA)
4. **Navigate to Store**: Go to your Video Store page
5. **Start Uploads**: Click to begin automated uploading

### Button Functions

| Button | Function |
|--------|----------|
| 🌐 Launch Browser | Open Chrome and navigate to LoyalFans |
| ✅ Start Uploads | Begin processing the video batch |
| ⏸ Pause Upload | Pause after current video completes |
| ▶ Resume Upload | Continue paused uploads |
| ⏭ Skip Current | Skip the current video, add to skip list |
| 🔧 Manual Mode | Take manual control in the browser |
| ⏹ Stop After Current | Stop after finishing current video |
| 💀 Kill Browser | Close the browser immediately |
| ❌ Quit | Exit the application |

### Keyboard Shortcuts

| Key | Action |
|-----|--------|
| `p` | Pause uploads |
| `r` | Resume uploads |
| `q` | Quit application |

## NotCurses TUI (upload_nc.py)

### Interface Layout

```
┌──────────────────────────────┬──────────────────────────────────────┐
│ === LOYALFANS UPLOAD ===     │ === LOG ===                          │
│                              │                                      │
│ STATUS                       │ 2025-11-29 03:27:08 - Starting...    │
│ Browser: READY               │ 2025-11-29 03:27:09 - Login done     │
│ Uploads: RUNNING             │ 2025-11-29 03:27:10 - Uploading...   │
│                              │                                      │
│ Batch Size: 10 (B to edit)   │                                      │
│                              │                                      │
│ PROGRESS                     │                                      │
│ Videos: 5/10                 │                                      │
│ Success: 3    Failed: 2      │                                      │
│                              │                                      │
│ CURRENT VIDEO                │                                      │
│ Video Title Here             │                                      │
│ ID: 12345                    │                                      │
│                              │                                      │
│ ─────────────────────────────│                                      │
│ MENU (Up/Dn + Enter)         │                                      │
│ > [1] Launch Browser         │                                      │
│   [2] Start Uploads          │                                      │
│   [3] Pause                  │                                      │
│   [4] Resume                 │                                      │
│   [5] Skip Video             │                                      │
│   [6] Stop After Current     │                                      │
│   [7] Kill Browser           │                                      │
│   [8] Clear Log              │                                      │
│   [Q] Quit                   │                                      │
│                              │ [Line 45/200, 22%]                   │
└──────────────────────────────┴──────────────────────────────────────┘
```

### Keyboard Controls

| Key | Action |
|-----|--------|
| `1-8` | Direct menu hotkeys |
| `Up/Down` or `j/k` | Navigate menu |
| `Enter` | Select menu item |
| `B` | Edit batch size |
| `PgUp/PgDn` | Scroll log |
| `G` | Jump to log bottom |
| `Q` | Quit |

### Batch Size Input

1. Press `B` to enter edit mode
2. Type the desired number (1-99999)
3. Press `Enter` to confirm or `Esc` to cancel

## Upload Process

### Phase 1: Login

1. Browser launches and navigates to LoyalFans
2. **You must login manually** (handles CAPTCHA/2FA)
3. Navigate to your Video Store page
4. Click "Start Uploads" when ready

### Phase 2: Batch Upload

For each video in the batch:

1. Clicks "New Video" button
2. Fills in title (sanitized for forbidden words)
3. Fills in description with original publish date
4. Uploads main video file
5. Uploads cover image (auto-detected)
6. Uploads preview video (if available)
7. Adds tags (C4S + category)
8. Sets price from database
9. Publishes to Video Store

### Phase 3: Batch Complete

After completing a batch:
- Status returns to "idle"
- Click "Start Uploads" to load and process the next batch
- Repeat until all videos are uploaded

## File Discovery

### Video Files

The system looks for video files in `lmedia/clips/` matching the filename in the database.

### Cover Images

Cover images are searched using multiple strategies ("Roman Legion" approach):

1. **Primary**: Exact filename from database `image_filename`
2. **Secondary**: Same stem with alternate extensions (.jpg, .jpeg, .png, .gif)
3. **Tertiary**: Pattern from `image_src` field
4. **Fallback**: `thumb_{clip_id}.jpg`

### Preview Videos

Preview videos are searched in `lmedia/clip_images/` with extensions:
- `.mp4` (preferred)
- `.webm`
- `.gif`

## Tracking Files

### processed_clips.txt

Contains clip IDs that have been successfully uploaded. One ID per line:

```
1234567
1234568
1234569
```

These clips are excluded from future batches.

### to_skip_domain

Contains clip IDs to skip (problematic videos). One ID per line:

```
9876543
9876544
```

Add IDs manually or use "Skip Current" during upload.

## Log Files

Log files are created in the project directory:

```
loyalfans_upload_20251129_032708.log
```

Format: `loyalfans_upload_YYYYMMDD_HHMMSS.log`

Logs include:
- Upload progress and status
- Error messages and screenshots
- File discovery results
- GUI commands received

## Error Handling

### Screenshot on Error

When an error occurs, a screenshot is saved to `error_screenshots/`:

```
error_screenshots/debug_navigation_12345.png
error_screenshots/form_error_12345.png
error_screenshots/attempt_1_12345_1732854321.png
```

### Auto-Skip on Failure

In GUI mode, after 3 failed attempts:
- Video is automatically added to skip list
- Processing continues with next video
- Failure is counted in statistics

### Manual Recovery

If automation gets stuck:
1. Click "Pause" to halt automation
2. Fix the issue manually in the browser
3. Click "Resume" to continue

Or use "Manual Mode" to take full control.

## Database Operations

### View Video Count

```bash
sqlite3 clips.db "SELECT COUNT(*) FROM clips;"
```

### View Sample Data

```bash
sqlite3 clips.db "SELECT clip_id, title, price, filename FROM clips LIMIT 5;"
```

### Check Remaining Videos

```bash
# Count unprocessed videos
sqlite3 clips.db "SELECT COUNT(*) FROM clips WHERE clip_id NOT IN (
    SELECT CAST(clip_id AS INTEGER) FROM (
        SELECT clip_id FROM processed_clips_view
    )
);"
```

### Add Video Manually

```bash
sqlite3 clips.db "INSERT INTO clips (clip_id, title, price, filename, description)
VALUES (99999, 'My Video', 9.99, 'myvideo.mp4', 'Video description');"
```

## Configuration Options

Edit `CONFIG` in `upload_code.py`:

| Option | Description | Default |
|--------|-------------|---------|
| `LOYALFANS_URL` | Site URL | `https://www.loyalfans.com` |
| `USERNAME` | Login email | (set yours) |
| `PASSWORD` | Login password | (set yours) |
| `DB_PATH` | Database file | `clips.db` |
| `VIDEO_DIR` | Video files directory | `lmedia/clips` |
| `SAMPLE_DIR` | Preview videos directory | `lmedia/clip_images` |
| `IMAGE_DIR` | Thumbnails directory | `lmedia/all_by_file_name_...` |
| `PROCESSED_FILE` | Processed tracking file | `processed_clips.txt` |
| `SKIP_FILE` | Skip list file | `to_skip_domain` |
| `HEADLESS` | Run browser hidden | `False` |
| `HUMAN_DELAY_MIN` | Min delay (ms) | `20` |
| `HUMAN_DELAY_MAX` | Max delay (ms) | `60` |
| `BATCH_SIZE` | Default batch size | `10` |

## Forbidden Words

The system automatically sanitizes titles and descriptions, replacing forbidden words:

| Forbidden | Replacement |
|-----------|-------------|
| pharmacist | Health Prof |
| pharma | Health Prof |
| pharmacy | Health Prof |
| pharmaceutical | Health Prof |

Add more in the `FORBIDDEN_WORDS` dict in `upload_code.py`.

## Tips and Best Practices

### Optimal Batch Size

- **Small batches (5-10)**: Better for monitoring, easier to recover from errors
- **Large batches (50+)**: More efficient but harder to monitor

### Network Stability

- Use a stable internet connection
- Avoid running during peak hours
- Consider a wired connection for large uploads

### Browser Session

- Keep the browser window visible (not minimized)
- Don't interact with the browser during uploads
- Let automation complete each step

### Resuming After Interruption

1. Check `processed_clips.txt` for last successful upload
2. The next run automatically skips processed clips
3. Add problematic clips to `to_skip_domain` if needed

### Debugging Issues

1. Check the log file for error messages
2. Review screenshots in `error_screenshots/`
3. Try with `HEADLESS = False` to watch the browser
4. Reduce batch size to isolate problem videos

## Standalone Mode

You can also run the upload script directly without a TUI:

```bash
python upload_code.py
```

In standalone mode:
- Press `Ctrl+C` during upload for options menu
- Prompts appear in terminal for user input
- No real-time log viewer

## Troubleshooting

### "New Video button not found"

- Ensure you're on the Video Store page
- Check if LoyalFans UI has changed
- Try refreshing the page before starting

### "Upload form did not appear"

- Wait longer for page to load
- Check for popups blocking the form
- Clear browser cache if persistent

### "Failed to upload cover image"

- Verify image file exists in IMAGE_DIR
- Check image format (JPG, PNG supported)
- File permissions must allow reading

### "Chat box interfering"

- The system auto-closes chat boxes
- If persistent, manually close before starting

### Browser crashes

- Increase system RAM
- Close other applications
- Try smaller batch sizes

## Support

For issues or feature requests, check the project repository or contact the maintainer.
