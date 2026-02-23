# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a **write-once, run-once** automation project for migrating video content from Clips4Sale to LoyalFans.com using a three-phase workflow:

1. **HTML parsing** (`parse_clips.py`) - Extract video metadata from C4S HTML exports
2. **SQLite storage** (`clips.db`) - Store structured data for processing
3. **Web automation** (`upload_code.py`) - Automated uploads to LoyalFans using Playwright

**Status**: The HTML parsing phase is complete with 3,976 clips in the database. The upload automation is ready for production use.

## Commands

### Environment Setup
```bash
# Activate virtual environment (REQUIRED before running any scripts)
source .venv/bin/activate

# Install dependencies (if not already installed)
pip install -r requirements.txt

# Install browser for Playwright
playwright install chrome
```

### Running Scripts
```bash
# Parse C4S HTML (already completed - do not re-run)
python parse_clips.py

# Run upload automation (limit 3 for testing)
python upload_code.py

# Run upload with Textual TUI control panel
python upload_gui.py

# Run upload with NotCurses TUI control panel
python upload_nc.py

# Generate preview clips for videos (GPU-accelerated)
python generate_previews.py           # Process all pending
python generate_previews.py 10        # Limit to first 10
python generate_previews.py --dry-run # Show what would be processed

# Generate new Playwright automation code
python playwright_codegen.py
```

### Database Operations
```bash
# View database schema
sqlite3 clips.db ".schema"

# Count total clips
sqlite3 clips.db "SELECT COUNT(*) FROM clips;"

# View sample data
sqlite3 clips.db "SELECT clip_id, title, price, filename FROM clips LIMIT 5;"
```

## Architecture

### Data Flow
```
HTML Source → parse_clips.py → clips.db → upload_code.py → LoyalFans.com
```

### Directory Structure
- `lmedia/clips/` - Full-size video files (.wmv, .mp4, etc.)
- `lmedia/clip_images/` - Preview video clips (<400MB, <80s, .mp4 format)
- `lmedia/all_by_file_name_complete_files_files/` - Thumbnail images
- `html/` - Original C4S HTML export files
- `clips.db` - SQLite database with 3,976 video entries
- `.venv/` - Python virtual environment
- `.local/` - Locally compiled NotCurses library (lib, include, bin)
- `RESEARCH/` - Analysis documents, adversarial reviews, implementation plans
- `traces/` - Per-video Playwright trace chunks (auto-saved after each upload)
- `error_screenshots/` - Screenshots captured on upload failures

### Database Schema
```sql
CREATE TABLE clips (
    clip_id INTEGER PRIMARY KEY,
    title TEXT,
    image_src TEXT,
    added_date TEXT,
    category TEXT,
    price REAL,
    duration INTEGER,
    size TEXT,
    format TEXT,
    resolution TEXT,
    filename TEXT,
    image_filename TEXT,
    description TEXT
);
```

## Configuration

### Credentials
Update the `CONFIG` dictionary in `upload_code.py`:
```python
CONFIG = {
    "USERNAME": "your_email@example.com",
    "PASSWORD": "your_password_here",
    "HEADLESS": False,  # Set True for production
    # ... other settings
}
```

### Testing Configuration
- Set `LIMIT 3` in `load_video_entries()` for testing (currently active)
- Use `HEADLESS = False` during development for visual monitoring
- Enable screenshot capture on errors by uncommenting relevant lines

## Human-like Automation Patterns

### Timing Controls
```python
# Random delays between actions
HUMAN_DELAY_MIN = 1000  # 1-3 seconds
HUMAN_DELAY_MAX = 3000

# Character-by-character typing
def type_like_human(page, selector, text):
    for char in text:
        page.type(selector, char)
        page.wait_for_timeout(random.randint(50, 150))
```

### Upload Workflow
1. Login with manual intervention (handles CAPTCHA)
2. Navigate to Video Store → New Video
3. Fill title, description, tags (C4S + category)
4. Set price from database
5. Upload main video file and wait for completion
6. Upload preview video (.mp4 from clip_images/)
7. Upload cover image from thumbnails directory
8. Publish to Video Store

## Important Development Notes

### Critical Implementation Details
- **Login Process**: Uses manual intervention (`input()`) to handle CAPTCHA and 2FA
- **File Validation**: Checks file existence before upload attempts
- **Upload Timing**: Waits for upload completion before proceeding
- **Error Handling**: Screenshots saved on failures with timestamp
- **Session Recording**: Playwright trace files saved for debugging

### Browser Configuration
```python
browser = p.chromium.launch(
    channel="chrome",  # Use Chrome, not Chromium
    headless=CONFIG["HEADLESS"],
    args=['--disable-blink-features=AutomationControlled']
)
```

### Logging and Monitoring
- Comprehensive logging to timestamped files
- Upload progress tracking with success/failure counts
- Trace recording for session replay and debugging
- Error screenshots with clip ID and timestamp

### Tracing and Trace Preservation

The upload automation uses Playwright's tracing feature with **chunked saves** to prevent corruption:

```python
# TracingManager class handles all tracing
tracing = TracingManager(context)
tracing.start()

# Before each video upload
tracing.start_chunk()

# After successful upload - saves complete trace chunk
tracing.stop_chunk(clip_id)  # Creates traces/trace_{clip_id}_{timestamp}.zip
```

**Key features:**
- **Chunked tracing**: Each successful video upload saves a complete trace file to `traces/`
- **Corruption prevention**: Even if browser crashes, all previous chunks are valid ZIP files
- **Graceful shutdown**: `graceful_shutdown()` function saves trace before browser close
- **Dead browser detection**: Checks if browser is alive before attempting trace operations

**Trace file locations:**
- Per-video chunks: `traces/trace_{clip_id}_{timestamp}.zip`
- Final trace: `trace_{timestamp}.zip` (root directory)

### Graceful Shutdown

The `graceful_shutdown(force=False)` function handles clean browser termination:

1. **Saves current trace chunk** (tries `stop_chunk()`, falls back to `stop_chunk_forced()`)
2. **Attempts graceful browser close** with 3-second timeout
3. **Retries once** if first attempt times out
4. **Force kills Chrome processes** if both graceful attempts fail

**Usage from TUI:**
- Press `7` (Kill Browser) for graceful shutdown
- Press `Q` (Quit) during login or upload for clean exit
- The `force` option can be passed programmatically: `{"action": "kill_browser", "force": True}`

**Important:** Quitting during login properly saves trace data via `stop_chunk_forced()` fallback.

### Critical Warning: asyncio and Playwright

**DO NOT** modify the global asyncio event loop policy when using Playwright:

```python
# THIS BREAKS PLAYWRIGHT - NEVER DO THIS
asyncio.set_event_loop_policy(custom_policy)
```

Playwright's sync API relies on specific asyncio internals. Modifying the event loop policy will break browser startup. The `TargetClosedError` warnings during shutdown are cosmetic and should be tolerated.

## Working with the Codebase

### Making Changes to Upload Logic
1. Review existing selectors in `playwright_codegen.py` (recorded automation)
2. Test changes with `HEADLESS = False` and `LIMIT 3`
3. Verify file path configurations match your media directory structure
4. Check upload completion detection logic

### Debugging Failed Uploads
1. Check log files (`loyalfans_upload_YYYYMMDD_HHMMSS.log`)
2. Review error screenshots (`error_CLIPID_TIMESTAMP.png`)
3. Examine trace files (`trace_YYYYMMDD_HHMMSS.zip`) in Playwright Inspector

### Database Operations
- Use parameterized queries for safety
- Database connection is opened/closed for each operation
- `INSERT OR REPLACE` used to handle duplicate entries during parsing

## Key Dependencies

- **playwright**: Web automation and browser control
- **beautifulsoup4**: HTML parsing for C4S data extraction
- **sqlite3**: Built-in Python database operations
- **Chrome browser**: Required for Playwright automation (not Chromium)
- **textual**: TUI framework for `upload_gui.py` control panel
- **notcurses**: Alternative TUI framework for `upload_nc.py` control panel (installed locally in `.local/`)

## Preview Generation (generate_previews.py)

Generates preview clips from source videos with **hard constraint enforcement**:
- **Maximum file size**: 400MB (HARD LIMIT - no preview may exceed this)
- **Maximum duration**: 80 seconds (HARD LIMIT - no preview may exceed this)
- **Quality**: Preserves source video bitrate (with safety margins)

### Constraint Validation

Every generated preview is validated BEFORE being moved to final location:
- `validate_constraints()` checks both size and duration
- Files exceeding limits are rejected (function returns False)
- Temp files in `/tmp/preview_generation/` are always cleaned up on failure

### GPU Encoders

Uses dual GPU VAAPI acceleration:

| GPU | Device | Mode | Notes |
|-----|--------|------|-------|
| AMD | `/dev/dri/renderD128` | VBR | 90% of source bitrate (10% safety margin) |
| Intel | `/dev/dri/renderD129` | CQP | Quality-based, adaptive retry up to 3 times |

### Adaptive Retry (Intel CQP)

Intel CQP mode produces unpredictable bitrate. If output exceeds 400MB:
1. Calculate actual bitrate ratio from failed attempt
2. Recalculate duration using adaptive ratio
3. Retry up to 3 times with progressively shorter durations
4. Fail if constraints still violated after 3 retries

### Configuration
```python
MAX_PREVIEW_DURATION = 80           # seconds (hard limit)
MAX_PREVIEW_SIZE_MB = 380           # target size for calculations
MAX_PREVIEW_SIZE_BYTES = 400MB      # hard limit for validation
CQP_DURATION_FACTOR = 0.45          # initial safety factor for Intel CQP
CQP_MAX_RETRIES = 3                 # max retry attempts for CQP
VBR_BITRATE_SAFETY_MARGIN = 0.90    # AMD targets 90% of source bitrate
VBR_FALLBACK_BITRATE_KBPS = 2000    # fallback when ffprobe fails
```

### How Duration is Calculated
1. Get source video bitrate: `source_size / source_duration`
2. Calculate max duration for size limit: `380MB / source_bitrate`
3. Use minimum of: `min(calculated_duration, 80s)`
4. For Intel CQP: multiply by 0.45 safety factor
5. For AMD VBR: target 90% of source bitrate
6. **After encoding**: Validate actual output meets constraints
7. **If violation (CQP)**: Retry with adaptive duration based on actual bitrate ratio

## NotCurses Setup

The NotCurses TUI library is compiled locally and installed in `.local/`. The virtual environment activation scripts automatically configure:

- `LD_LIBRARY_PATH` - Points to `.local/lib/` for runtime library loading
- `PKG_CONFIG_PATH` - Points to `.local/lib/pkgconfig/` for building extensions

These are set on `source .venv/bin/activate` and restored on `deactivate`.

### Rebuilding NotCurses (if needed)
```bash
# Clone and build
cd /tmp
git clone --depth 1 https://github.com/dankamongmen/notcurses.git
cd notcurses
mkdir build && cd build
cmake -DCMAKE_INSTALL_PREFIX=/path/to/project/.local \
      -DUSE_MULTIMEDIA=none -DUSE_GPM=off -DBUILD_TESTING=off ..
make -j8
make install

# Install Python bindings
cd ../cffi
source /path/to/project/.venv/bin/activate
pip install .
```

## Credentials and Security

**WARNING**: Credentials are currently hardcoded in `upload_code.py`. This is acceptable for a write-once script but should be externalized for any ongoing use.

The script includes automation detection countermeasures but LoyalFans may implement additional protections over time.