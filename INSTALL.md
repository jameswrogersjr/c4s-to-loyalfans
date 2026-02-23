# Installation Guide

LoyalFans Upload Automation - Installation Instructions

> **Note**: This is not really a "community" project. It is not meant for general use, but only if you have a specific need. If you want to use this project, you should be comfortable downloading it and hacking on it. This is something I had Claude.ai build with lots of hacking from me to achieve a specific goal for a friend (uploading about 4k videos to LoyalFans previously hosted on another provider). Feel free to use it as you will. I make no guarantees as to the suitability, safety, or fitness of this code. It may eat your neighbor's cat.

## System Requirements

- **OS**: Linux (tested on Ubuntu/Debian)
- **Python**: 3.10 or higher
- **Browser**: Google Chrome (not Chromium)
- **RAM**: 4GB minimum (8GB recommended for browser automation)
- **Storage**: Space for video files + ~500MB for browser data

## Quick Start

```bash
# 1. Clone or copy the project
cd /path/to/loyalfans-upload

# 2. Create virtual environment
python3 -m venv .venv
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Install Chrome browser for Playwright
playwright install chrome

# 5. Run with Textual TUI (recommended)
python upload_gui.py
```

## Detailed Installation

### Step 1: Python Virtual Environment

Create and activate a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
```

**Note**: Always activate the virtual environment before running any scripts:
```bash
source .venv/bin/activate
```

### Step 2: Install Python Dependencies

```bash
pip install -r requirements.txt
```

This installs:
- `playwright` - Browser automation
- `beautifulsoup4` - HTML parsing (for C4S data extraction)
- `textual` - Terminal UI framework (for upload_gui.py)
- `rich` - Terminal formatting

### Step 3: Install Chrome Browser

Playwright requires Chrome (not Chromium) for best compatibility:

```bash
playwright install chrome
```

### Step 4: Prepare Media Directories

Create the required directory structure for your video files:

```
lmedia/
├── clips/                                    # Full video files (.mp4, .wmv, etc.)
├── clip_images/                              # Preview videos (.mp4, .webm, .gif)
└── all_by_file_name_complete_files_files/    # Thumbnail images (.jpg, .png)
```

```bash
mkdir -p lmedia/clips lmedia/clip_images lmedia/all_by_file_name_complete_files_files
```

### Step 5: Database Setup

The database (`clips.db`) stores video metadata. If you have Clips4Sale HTML exports:

```bash
# Place your C4S HTML export files in html/ directory
mkdir -p html
# Copy your HTML files to html/

# Run the parser (only needed once)
python parse_clips.py
```

If you don't have C4S data, create an empty database:

```bash
sqlite3 clips.db "CREATE TABLE IF NOT EXISTS clips (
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
);"
```

## Optional: NotCurses TUI

The NotCurses TUI (`upload_nc.py`) provides an alternative interface but requires compiling the NotCurses C library.

### Building NotCurses

```bash
# Install build dependencies
sudo apt install build-essential cmake libncurses-dev

# Clone and build NotCurses
cd /tmp
git clone --depth 1 https://github.com/dankamongmen/notcurses.git
cd notcurses
mkdir build && cd build

# Configure - install to project's .local directory
cmake -DCMAKE_INSTALL_PREFIX=/path/to/loyalfans-upload/.local \
      -DUSE_MULTIMEDIA=none -DUSE_GPM=off -DBUILD_TESTING=off ..

# Build and install
make -j$(nproc)
make install
```

### Installing Python Bindings

```bash
cd /tmp/notcurses/cffi
source /path/to/loyalfans-upload/.venv/bin/activate
pip install .
```

### Environment Setup

Add these to your `.venv/bin/activate` script:

```bash
# At end of activate script
export LD_LIBRARY_PATH="/path/to/loyalfans-upload/.local/lib:$LD_LIBRARY_PATH"
export PKG_CONFIG_PATH="/path/to/loyalfans-upload/.local/lib/pkgconfig:$PKG_CONFIG_PATH"
```

And to the `deactivate` function:

```bash
# In deactivate function
unset LD_LIBRARY_PATH
unset PKG_CONFIG_PATH
```

## Configuration

Edit `upload_code.py` to set your credentials and paths:

```python
CONFIG = {
    "LOYALFANS_URL": "https://www.loyalfans.com",
    "USERNAME": "your_email@example.com",    # Your LoyalFans email
    "PASSWORD": "your_password",              # Your LoyalFans password
    "DB_PATH": "clips.db",
    "VIDEO_DIR": "lmedia/clips",
    "SAMPLE_DIR": "lmedia/clip_images",
    "IMAGE_DIR": "lmedia/all_by_file_name_complete_files_files",
    "HEADLESS": False,                        # Set True for background operation
    "BATCH_SIZE": 10,                         # Videos per batch
}
```

## Verification

Verify the installation:

```bash
# Activate environment
source .venv/bin/activate

# Check Python dependencies
python -c "import playwright; import textual; print('Dependencies OK')"

# Check database
sqlite3 clips.db "SELECT COUNT(*) FROM clips;"

# Check browser
playwright install --check
```

## Troubleshooting

### Browser launch fails

```bash
# Reinstall Chrome
playwright install chrome --force

# Check for missing system libraries
ldd $(which chrome) | grep "not found"
```

### Module not found errors

```bash
# Ensure virtual environment is activated
source .venv/bin/activate

# Reinstall dependencies
pip install -r requirements.txt --force-reinstall
```

### Database locked errors

```bash
# Check for lingering processes
fuser clips.db

# Kill if necessary
fuser -k clips.db
```

### NotCurses import errors

```bash
# Verify library path
echo $LD_LIBRARY_PATH

# Check library exists
ls -la .local/lib/libnotcurses*
```

## File Structure

After installation, your project should look like:

```
loyalfans-upload/
├── .venv/                    # Python virtual environment
├── .local/                   # NotCurses installation (optional)
├── lmedia/
│   ├── clips/               # Video files
│   ├── clip_images/         # Preview videos
│   └── all_by_.../          # Thumbnails
├── html/                     # C4S HTML exports (if using)
├── error_screenshots/        # Created automatically
├── clips.db                  # SQLite database
├── processed_clips.txt       # Tracking file (created automatically)
├── to_skip_domain           # Skip list (created automatically)
├── requirements.txt
├── upload_code.py           # Main upload logic
├── upload_gui.py            # Textual TUI
├── upload_nc.py             # NotCurses TUI (optional)
├── parse_clips.py           # HTML parser
├── shared_log.py            # Logging system
├── INSTALL.md               # This file
└── USAGE.md                 # Usage documentation
```

## Next Steps

See [USAGE.md](USAGE.md) for detailed usage instructions.
