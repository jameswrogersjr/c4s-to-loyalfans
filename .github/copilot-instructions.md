# AI Agent Instructions for LoyalFans Upload Automation
## Important rules:
1. Always make sure the code you suggest is syntactically correct and runs without errors.
2. Always make sure the venv is activated before running any scripts.
## Project Overview
This project is a write once, run once script automating video content migration to LoyalFans.com using a three-phase workflow:
1. HTML parsing and data extraction (`parse_clips.py`)
2. SQLite database storage (`clips.db`)
3. Automated web uploads (`upload_code.py`)

## Key Architecture Components

### Data Flow
- HTML Source → Parser → SQLite DB → Upload Automation
- The HTML Source has already been parsed to extract relevant video metadata into sqlite database: clips.db
- Media files are organized in `lmedia/` with specific subdirectories:
  - `clips/`: Full-size video files
  - `clip_images/`: Sample video clips (prefer .mp4)
  - `all_by_file_name_complete_files_files/`: Thumbnails

### Database Schema
Core table `clips` with fields:
```sql
clip_id, title, image_src, added_date, category, price,
duration, size, format, resolution, filename, image_filename,
description
```

## Development Workflow

### Environment Setup
1. Python dependencies: `playwright`, `beautifulsoup4`, `sqlite3`
2. Configure `upload_code.py` with your credentials:
   ```python
   CONFIG = {
       "USERNAME": "your_email@example.com",
       "PASSWORD": "your_password_here",
       # Other settings...
   }
   ```

### Testing Guidelines
- Set `CONFIG["HEADLESS"] = False` during development for visual monitoring
- Use `LIMIT 3` in database queries during testing (see `load_video_entries()`)
- Monitor upload progress through browser automation steps

## Project-Specific Patterns

### Human-like Automation
- Random delays between actions (`HUMAN_DELAY_MIN/MAX`)
- Character-by-character typing with random intervals
```python
# Example usage:
type_like_human(page, selector, text)
```

### Error Handling Conventions
- File existence checks before uploads
- Upload completion verification via selectors
- Screenshot capture on failures (currently commented)
- Logging for debugging, checkpoint, audit trails

### Critical Integration Points
1. HTML Parsing: Uses BeautifulSoup4 with specific class selectors
2. Web Automation: Playwright with explicit wait strategies
3. Database: SQLite for intermediate storage

## Working with the Codebase

### Common Operations
- Parse new content: `python parse_clips.py`
  - Content is already parsed into `clips.db` and does not need to be re-run
- Start uploads: `python upload_code.py`
- Debug failed uploads: Check log output and uncomment screenshot captures

### Key Files
- `parse_clips.py`: HTML parsing and database population
- `upload_code.py`: Web automation core
- `AAA-notes.md`: Manual process documentation and selectors

### Database Access
```python
conn = sqlite3.connect('clips.db')
cursor = conn.cursor()
# Use parameterized queries for safety
cursor.execute("SELECT * FROM clips WHERE clip_id = ?", (id,))
```

### Next steps
- Implement logging for better traceability
- Add error handling and retry mechanisms
- Implement support for video preview and cover image uploads