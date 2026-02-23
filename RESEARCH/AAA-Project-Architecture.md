# LoyalFans Upload Automation - Project Architecture

**Project Status**: Production Ready
**Database**: 3,976 clips parsed and ready
**Purpose**: One-time migration from Clips4Sale to LoyalFans

---

## Table of Contents

1. [Architecture Overview](#architecture-overview)
2. [System Components](#system-components)
3. [Data Flow](#data-flow)
4. [Execution Path](#execution-path)
5. [File Structure](#file-structure)
6. [Database Schema](#database-schema)
7. [Upload Workflow](#upload-workflow)
8. [Skip List System](#skip-list-system)
9. [Error Handling](#error-handling)
10. [Project Evolution](#project-evolution)
11. [Known Issues & Solutions](#known-issues--solutions)
12. [Usage Guide](#usage-guide)

---

## Architecture Overview

This is a **three-phase automation pipeline** for migrating video content from Clips4Sale to LoyalFans.com.

```mermaid
graph TB
    A[HTML Exports from C4S] --> B[Phase 1: Parse HTML]
    B --> C[clips.db SQLite]
    C --> D[Phase 2: Filter & Skip]
    D --> E[Phase 3: Automated Upload]
    E --> F[LoyalFans Video Store]

    G[Media Files] --> E
    H[Preview Videos] --> E
    I[Cover Images] --> E

    style B fill:#90EE90
    style C fill:#87CEEB
    style E fill:#FFD700
    style F fill:#98FB98
```

### Design Principles

- **Write-Once, Run-Once**: Single-purpose migration tool
- **Human-like Automation**: Random delays, character-by-character typing
- **Defensive Processing**: Skip lists, manual intervention checkpoints
- **Comprehensive Logging**: Full audit trail with screenshots
- **Resumable Operations**: Track processed clips, handle interruptions

---

## System Components

### Core Scripts

```mermaid
graph LR
    A[parse_clips.py] -->|Writes| B[(clips.db)]
    B -->|Reads| C[upload_code.py]
    C -->|Uses| D[Playwright Browser]
    C -->|Logs| E[Log Files]
    C -->|Errors| F[Screenshots]
    C -->|Tracks| G[processed_clips.txt]
    C -->|Skips| H[to_skip_domain]

    style A fill:#E6F3FF
    style C fill:#FFE6E6
    style B fill:#F0F0F0
```

| Component | Purpose | Status |
|-----------|---------|--------|
| `parse_clips.py` | HTML parsing → SQLite | ✅ Complete (3,976 clips) |
| `upload_code.py` | Automated LoyalFans upload | ✅ Production ready |
| `playwright_codegen.py` | Code generation helper | 🔧 Development tool |
| `clips.db` | Central data repository | ✅ Populated |
| `to_skip_domain` | Domain reference skip list | ✅ 127 clips identified |
| `processed_clips.txt` | Upload tracking | 🔄 Runtime generated |

---

## Data Flow

### Phase 1: HTML Parsing (Completed)

```mermaid
sequenceDiagram
    participant HTML as HTML Files
    participant Parser as parse_clips.py
    participant BS4 as BeautifulSoup
    participant DB as clips.db

    HTML->>Parser: Read HTML exports
    Parser->>BS4: Parse HTML structure
    BS4->>Parser: Extract clip metadata
    Parser->>Parser: Clean & validate data
    Parser->>DB: INSERT OR REPLACE
    DB-->>Parser: Confirm insertion

    Note over Parser,DB: 3,976 clips processed
```

**Extracted Fields**:
- Clip ID, Title, Category
- Price, Duration, Size, Format, Resolution
- Filenames (video, preview, thumbnail)
- Description text
- Added date

### Phase 2: Filter & Skip (Domain References)

```mermaid
graph TD
    A[All Clips: 3,976] --> B{Has Domain<br/>Reference?}
    B -->|Yes: 127| C[to_skip_domain]
    B -->|No: 3,849| D[Available for Upload]

    C --> E[Manual Review Required]
    D --> F[Automated Upload Queue]

    style C fill:#FFCCCB
    style D fill:#90EE90
    style E fill:#FFE4B5
    style F fill:#87CEEB
```

**Domain Analysis**:
- **Total with domains**: 127 clips (3.2%)
- **Top domains**: theback40foot.com (28), bigfootbbw.com (21), anglefoot.com (18)
- **Action**: Excluded from automation to comply with TOS

### Phase 3: Automated Upload

```mermaid
sequenceDiagram
    participant Script as upload_code.py
    participant DB as clips.db
    participant Browser as Playwright
    participant LF as LoyalFans.com

    Script->>DB: Load unprocessed clips
    DB-->>Script: Return video entries

    Script->>Browser: Launch Chrome
    Browser->>LF: Navigate & Login

    loop For each video
        Script->>Browser: Fill form fields
        Browser->>LF: Upload video file
        Browser->>LF: Upload cover image
        Browser->>LF: Upload preview video
        Browser->>LF: Set price & tags
        Browser->>LF: Publish to store
        LF-->>Script: Success confirmation
        Script->>Script: Mark as processed
    end

    Script->>Browser: Save trace & close
```

---

## Execution Path

### Main Upload Flow

```mermaid
flowchart TD
    Start([Start upload_code.py]) --> LoadConfig[Load CONFIG]
    LoadConfig --> LoadSkip[Load Skip Lists]
    LoadSkip --> LoadDB[Query Database]
    LoadDB --> LaunchBrowser[Launch Playwright Chrome]

    LaunchBrowser --> CheckAuth{Already<br/>Authenticated?}
    CheckAuth -->|Yes| StoreNav[Navigate to Store]
    CheckAuth -->|No| LoginFlow[Execute Login Sequence]

    LoginFlow --> ManualOption{Manual<br/>Login?}
    ManualOption -->|Yes| ManualLogin[Manual Login Mode]
    ManualOption -->|No| AutoLogin[Automated Login]

    ManualLogin --> StoreNav
    AutoLogin --> CAPTCHA{CAPTCHA<br/>Detected?}
    CAPTCHA -->|Yes| HandleCAPTCHA[Manual CAPTCHA Solve]
    CAPTCHA -->|No| StoreNav
    HandleCAPTCHA --> StoreNav

    StoreNav --> UploadLoop{More<br/>Videos?}

    UploadLoop -->|Yes| FillForm[Fill Title & Description]
    FillForm --> UploadVideo[Upload Main Video]
    UploadVideo --> UploadCover[Upload Cover Image]
    UploadCover --> UploadPreview[Upload Preview Video]
    UploadPreview --> SetPrice[Set Price & Tags]
    SetPrice --> Publish[Publish to Store]
    Publish --> SaveProgress[Save to processed_clips.txt]
    SaveProgress --> UploadLoop

    UploadLoop -->|No| SaveTrace[Save Playwright Trace]
    SaveTrace --> Summary[Log Summary Report]
    Summary --> End([End])

    style Start fill:#90EE90
    style End fill:#90EE90
    style CAPTCHA fill:#FFB6C1
    style ManualLogin fill:#FFE4B5
    style Publish fill:#87CEEB
```

### Error Handling Flow

```mermaid
flowchart TD
    Error([Error Detected]) --> Screenshot[Capture Screenshot]
    Screenshot --> LogError[Log Error Details]
    LogError --> ErrorType{Error Type}

    ErrorType -->|CAPTCHA| ManualSolve[Prompt Manual Solve]
    ErrorType -->|File Not Found| SkipClip[Add to Skip List]
    ErrorType -->|Network| RetryLogic[Retry with Backoff]
    ErrorType -->|User Interrupt| InterruptMenu[Show Options Menu]

    InterruptMenu --> UserChoice{User Choice}
    UserChoice -->|Continue| Resume[Resume Upload]
    UserChoice -->|Manual| ManualMode[Manual Completion]
    UserChoice -->|Skip| SkipClip
    UserChoice -->|Quit| Exit([Exit Program])

    ManualSolve --> Resume
    ManualMode --> MarkSuccess{Upload<br/>Successful?}
    MarkSuccess -->|Yes| SaveClip[Save to Processed]
    MarkSuccess -->|No| SkipClip

    SaveClip --> Continue([Continue])
    SkipClip --> Continue
    Resume --> Continue
    RetryLogic --> Continue

    style Error fill:#FFCCCB
    style Screenshot fill:#FFE4B5
    style Continue fill:#90EE90
    style Exit fill:#D3D3D3
```

---

## File Structure

### Directory Layout

```
loyalfans-upload/
├── Core Scripts
│   ├── parse_clips.py              # HTML parser (Phase 1)
│   ├── upload_code.py              # Upload automation (Phase 3)
│   └── playwright_codegen.py       # Dev tool for recording
│
├── Data Storage
│   ├── clips.db                    # SQLite database (3,976 entries)
│   ├── processed_clips.txt         # Uploaded clip IDs
│   ├── to_skip_domain              # 127 clips with domain refs
│   └── skip_list.txt               # Legacy skip list
│
├── Media Directories
│   └── lmedia/
│       ├── clips/                  # Main video files (.wmv, .mp4)
│       ├── clip_images/            # Preview videos (.mp4)
│       ├── all_by_file_name_.../   # Cover images (.jpg)
│       └── clips_previews/         # (unused)
│
├── Source Data
│   └── html/                       # Original C4S HTML exports
│
├── Runtime Output
│   ├── error_screenshots/          # Debug screenshots
│   ├── loyalfans_upload_*.log      # Timestamped logs
│   └── trace_*.zip                 # Playwright session traces
│
└── Documentation
    ├── CLAUDE.md                   # AI assistant instructions
    ├── AAA-Project-Architecture.md # This document
    └── *.md                        # Various notes
```

### Media File Mapping

```mermaid
graph LR
    A[Database Record] --> B[Video File]
    A --> C[Preview Video]
    A --> D[Cover Image]

    B --> B1[lmedia/clips/<br/>filename]
    C --> C1[lmedia/clip_images/<br/>filename.mp4]
    D --> D1[lmedia/all_by_file_name_.../<br/>image_filename]

    D --> D2[Fallback 1:<br/>stem + .jpg/.png]
    D --> D3[Fallback 2:<br/>image_src path]
    D --> D4[Fallback 3:<br/>thumb_[clip_id].jpg]

    style A fill:#87CEEB
    style B1 fill:#90EE90
    style C1 fill:#FFE4B5
    style D1 fill:#FFB6C1
    style D2 fill:#E0E0E0
    style D3 fill:#E0E0E0
    style D4 fill:#E0E0E0
```

---

## Database Schema

### Entity Relationship Diagram

```mermaid
erDiagram
    CLIPS {
        INTEGER clip_id PK "Primary Key"
        TEXT title "Video title"
        TEXT image_src "Thumbnail path"
        TEXT added_date "Original publish date"
        TEXT category "C4S category"
        REAL price "Price in USD"
        INTEGER duration "Duration in minutes"
        TEXT size "File size string"
        TEXT format "Video format (wmv/mp4)"
        TEXT resolution "Video resolution"
        TEXT filename "Main video filename"
        TEXT image_filename "Cover image filename"
        TEXT description "Full description"
    }
```

### Sample Query Patterns

```sql
-- Get all unprocessed, non-skipped clips
SELECT * FROM clips
WHERE clip_id NOT IN (
    SELECT clip_id FROM processed_clips
    UNION
    SELECT clip_id FROM to_skip_domain
)
ORDER BY clip_id
LIMIT 100;

-- Find clips with domain references
SELECT clip_id, title, description
FROM clips
WHERE description LIKE '%www.%'
   OR description LIKE '%.com%';

-- Get clips by category
SELECT category, COUNT(*) as count
FROM clips
GROUP BY category
ORDER BY count DESC;
```

### Database Statistics

| Metric | Value |
|--------|-------|
| Total Clips | 3,976 |
| With Domain References | 127 (3.2%) |
| Available for Upload | 3,849 |
| Average Price | ~$4.99 |
| Date Range | 2008-2025 |

---

## Upload Workflow

### Form Filling Sequence

```mermaid
sequenceDiagram
    participant S as Script
    participant F as Form Fields
    participant V as Video Upload
    participant I as Image Upload
    participant P as Publish

    Note over S,P: Assumes already logged in and on store page

    S->>F: Click "New Video" button
    F-->>S: Form appears

    S->>F: Fill title (sanitized)
    S->>F: Fill description + date
    S->>V: Upload main video file
    V-->>S: Upload progress

    S->>I: Upload cover image
    Note over I: Roman Legion search:<br/>1. Exact filename<br/>2. Alternate extensions<br/>3. image_src path<br/>4. Fallback thumb_ID.jpg
    I-->>S: Cover uploaded

    S->>I: Upload preview video
    Note over I: Check for .mp4, .webm, .gif
    I-->>S: Preview uploaded

    S->>F: Add tag: "c4s"
    S->>F: Add tag: category
    S->>F: Set price

    S->>P: Click "Post to Video Store"
    P->>P: Confirmation dialog
    S->>P: Click "Ok"
    P-->>S: Success!

    S->>S: Save clip_id to processed_clips.txt
```

### Text Sanitization

The script automatically sanitizes forbidden words to comply with platform policies:

```mermaid
graph LR
    A[Original Text] --> B{Contains<br/>Forbidden Words?}
    B -->|Yes| C[Regex Replace]
    B -->|No| E[Use As-Is]
    C --> D[Log Replacement]
    D --> E
    E --> F[Upload to Platform]

    style C fill:#FFB6C1
    style D fill:#FFE4B5
    style F fill:#90EE90
```

**Forbidden Words Mapping**:
```python
FORBIDDEN_WORDS = {
    "pharmacist": "Health Prof",
    "pharma": "Health Prof",
    "pharmacy": "Health Prof",
    "pharmaceutical": "Health Prof",
}
```

### Human-like Automation

To avoid detection, the script implements:

1. **Random Delays**: 20-60ms between actions
2. **Character-by-Character Typing**: 10-50ms per character
3. **Mouse Movements**: Hover before click
4. **Anti-Detection**: `--disable-blink-features=AutomationControlled`

```mermaid
graph LR
    A[Action Required] --> B[Random Delay<br/>20-60ms]
    B --> C[Hover Over Element]
    C --> D[Random Pre-click<br/>300-700ms]
    D --> E[Execute Click]
    E --> F[Post-action Delay]

    style A fill:#87CEEB
    style E fill:#90EE90
```

---

## Skip List System

### Architecture

```mermaid
graph TB
    A[Upload Start] --> B[Load Skip Lists]
    B --> C[to_skip_domain<br/>127 clips]
    B --> D[processed_clips.txt<br/>Runtime tracking]

    C --> E[Combine Exclusions]
    D --> E

    E --> F[SQL Query with<br/>NOT IN clause]
    F --> G[Filtered Results]

    G --> H{File Exists?}
    H -->|No| I[Add to skip_list.txt]
    H -->|Yes| J[Process Upload]

    I --> K[Log Skip Reason]
    J --> L[Mark Processed]

    style C fill:#FFCCCB
    style D fill:#87CEEB
    style G fill:#90EE90
    style I fill:#FFE4B5
```

### Skip List Types

| File | Purpose | Count | Auto-Generated |
|------|---------|-------|----------------|
| `to_skip_domain` | Domain references in description | 127 | ✅ Yes (query-based) |
| `processed_clips.txt` | Successfully uploaded clips | Variable | ✅ Yes (runtime) |
| `skip_list.txt` | Manual skips & errors | Variable | ✅ Yes (errors) |

### Domain Skip List Generation

The `to_skip_domain` file was generated using:

```sql
SELECT clip_id FROM clips
WHERE description LIKE '%www.%'
   OR description LIKE '%.com%'
   OR description LIKE '%.net%'
   OR description LIKE '%.org%'
ORDER BY clip_id;
```

**Rationale**: External domain references may violate LoyalFans TOS or require manual description editing.

---

## Error Handling

### Screenshot & Trace System

```mermaid
graph TD
    A[Error Occurs] --> B[Capture Screenshot]
    B --> C[Generate Filename]
    C --> D[error_screenshots/<br/>error_type_clipID_timestamp.png]

    A --> E[Log Error Details]
    E --> F[Console Output]
    E --> G[Log File]

    A --> H{Session Recording?}
    H -->|Yes| I[Save Playwright Trace]
    I --> J[trace_timestamp.zip]

    style A fill:#FFCCCB
    style D fill:#FFE4B5
    style J fill:#87CEEB
```

### Error Categories

| Category | Detection | Response | Recovery |
|----------|-----------|----------|----------|
| **CAPTCHA** | Iframe detection, error text | Manual solve prompt | Wait for user completion |
| **File Not Found** | Path validation | Skip & log | Add to skip_list.txt |
| **Network Error** | Page content scan | Retry with backoff | Manual intervention option |
| **Element Not Found** | Playwright timeout | Force click, JS fallback | Screenshot + manual |
| **User Interrupt** | Ctrl+C signal | Options menu | Continue/Manual/Skip/Quit |

### Interrupt Handling (Ctrl+C)

```mermaid
stateDiagram-v2
    [*] --> Uploading
    Uploading --> Interrupted: Ctrl+C

    Interrupted --> OptionsMenu: Show menu
    OptionsMenu --> Continue: User choice 'c'
    OptionsMenu --> Manual: User choice 'm'
    OptionsMenu --> Skip: User choice 's'
    OptionsMenu --> Quit: User choice 'q'

    Continue --> Uploading
    Manual --> ManualUpload: User completes in browser
    ManualUpload --> Success: Mark processed
    ManualUpload --> Failed: Ask next action
    Success --> Uploading
    Failed --> Skip
    Failed --> Quit

    Skip --> AddToSkipList: Save clip_id
    AddToSkipList --> Uploading
    Quit --> [*]
```

---

## Project Evolution

### Git History Timeline

```mermaid
gitGraph
    commit id: "Initial setup"
    commit id: "Parse 3,976 clips"
    branch feature-upload
    commit id: "Basic upload flow"
    commit id: "Add CAPTCHA handling"
    commit id: "Implement session persist"
    commit id: "Add Roman Legion image search"
    checkout main
    merge feature-upload
    commit id: "Optimize UI performance"
    commit id: "Clean slate browser"
    commit id: "Fix navigation issues"
    commit id: "Smart nav + user controls" tag: "v1.0-production"
```

### Key Milestones

| Date | Commit | Description |
|------|--------|-------------|
| Early Sept | `42915fb` | Initial automation with clip tracking |
| Sept 6 | `3cf3e1c` | VSCode workspace setup |
| Sept 14 | `3a73c46` | Comprehensive CAPTCHA handling |
| Sept 19 | `9dfe483` | **Roman Legion cover image system** |
| Sept 20 | `853941b` | "Everything works" stable build |
| Sept 21 | `a692576` | UI optimization and supremacy |
| Oct 4 | `dc52ef5` | Consistent uploads, cover image issues |
| Oct 10 | `5dc954b` | **Production ready** - Smart nav + controls |

### Problem → Solution Evolution

```mermaid
graph TD
    A[Initial Problems] --> B[CAPTCHA Blocking]
    A --> C[Cover Images Not Found]
    A --> D[Navigation Failures]
    A --> E[Session Timeouts]

    B --> B1[Multi-detector CAPTCHA scan]
    B --> B2[Manual intervention prompts]
    B --> B3[Network error detection]

    C --> C1[Roman Legion Search]
    C --> C2[4-level fallback system]
    C --> C3[Stem + extension variants]

    D --> D1[Smart session detection]
    D --> D2[Imperial Intelligence]
    D --> D3[Already logged in skip]

    E --> E1[Trace recording]
    E --> E2[Session persistence]
    E --> E3[Manual login option]

    style A fill:#FFCCCB
    style B1 fill:#90EE90
    style C1 fill:#90EE90
    style D1 fill:#90EE90
    style E1 fill:#90EE90
```

---

## Known Issues & Solutions

### 1. Cover Image Upload Inconsistency

**Status**: Partially Resolved

**Issue**: Cover images sometimes fail to upload despite file existence.

**Root Cause**:
- Timing issues with form state
- File input selector changes
- Browser element interception

**Solution Implemented**:
```python
def find_cover_image(video_data):
    """Roman Legion approach: Multiple assault vectors"""
    # 1. Primary: Exact filename from DB
    # 2. Secondary: Same stem, different extensions
    # 3. Tertiary: image_src pattern
    # 4. Final: Fallback thumb_{clip_id}.jpg
```

**Mitigation**: Manual review queue for failed uploads

---

### 2. CAPTCHA Detection

**Status**: Fully Handled

**Issue**: LoyalFans reCAPTCHA blocks automated login.

**Solution Stack**:
1. Enhanced CAPTCHA detection (12 selectors)
2. Network error detection
3. Manual intervention checkpoints
4. Fallback to manual login mode

```mermaid
graph LR
    A[CAPTCHA Detected] --> B[Take Screenshot]
    B --> C[Pause Automation]
    C --> D[Prompt User]
    D --> E[Wait for Solve]
    E --> F[Resume Automation]

    style A fill:#FFB6C1
    style D fill:#FFE4B5
    style F fill:#90EE90
```

---

### 3. Navigation Regression

**Status**: Resolved (Oct 10)

**Issue**: "New Video" button not found after previous uploads.

**Root Cause**:
- UI state changes after publish
- Modal backdrops interfering
- Chat box element interception

**Solution**:
```python
# Smart form detection
if upload_form.is_visible():
    # Already on upload page
    proceed_with_upload()
else:
    # Navigate to New Video
    click_new_video_button()
```

---

### 4. Session Persistence

**Status**: Optimized (Imperial Intelligence)

**Issue**: Redundant logins when already authenticated.

**Solution**:
```python
def detect_session_status(page):
    """Check if already logged in"""
    # Look for authenticated indicators
    # Skip login if session active
    # Fall back to full sequence if needed
```

**Performance Gain**: 30-60 seconds saved per run

---

## Usage Guide

### Prerequisites

```bash
# Install dependencies
pip install playwright beautifulsoup4

# Install browser
playwright install chrome

# Activate virtual environment
source .venv/bin/activate
```

### Phase 1: Parse HTML (Already Complete)

```bash
# ⚠️ DO NOT RE-RUN - Data already parsed
python parse_clips.py
```

**Output**: `clips.db` with 3,976 entries

---

### Phase 2: Generate Skip Lists (Already Complete)

```bash
# Domain reference skip list generated
# File: to_skip_domain (127 clips)
```

---

### Phase 3: Run Upload Automation

```bash
# Default: Process up to 100 clips
python upload_code.py
```

**Configuration** (`upload_code.py`):
```python
CONFIG = {
    "USERNAME": "your_email@example.com",
    "PASSWORD": "your_password_here",
    "HEADLESS": False,          # Set True for background
    "ALLOW_MANUAL_LOGIN": True, # Recommended for CAPTCHA
}
```

### Monitoring Upload Progress

```mermaid
graph LR
    A[Terminal Output] --> B[Real-time Logs]
    C[Log File] --> D[loyalfans_upload_TIMESTAMP.log]
    E[Screenshots] --> F[error_screenshots/]
    G[Trace Files] --> H[trace_TIMESTAMP.zip]

    style B fill:#90EE90
    style D fill:#87CEEB
    style F fill:#FFE4B5
    style H fill:#FFB6C1
```

**Key Indicators**:
- ✅ "Successfully published" = Upload complete
- 🔍 "Loaded X skip clip IDs" = Skip list active
- 🚨 "CAPTCHA detected" = Manual intervention needed
- 📸 "Screenshot saved" = Error occurred

---

### Database Queries

```bash
# View database schema
sqlite3 clips.db ".schema"

# Count total clips
sqlite3 clips.db "SELECT COUNT(*) FROM clips;"

# Check processed count
wc -l processed_clips.txt

# View clips with specific category
sqlite3 clips.db "SELECT title FROM clips WHERE category='FOOT FETISH' LIMIT 10;"

# Find expensive clips
sqlite3 clips.db "SELECT title, price FROM clips WHERE price > 10 ORDER BY price DESC;"
```

---

### Debugging Failed Uploads

1. **Check Screenshots**:
   ```bash
   ls -lt error_screenshots/ | head
   ```

2. **Review Logs**:
   ```bash
   tail -f loyalfans_upload_*.log
   ```

3. **Inspect Trace**:
   ```bash
   playwright show-trace trace_TIMESTAMP.zip
   ```

4. **Verify Files Exist**:
   ```bash
   sqlite3 clips.db "SELECT filename FROM clips WHERE clip_id=XXXXX;"
   ls -la lmedia/clips/filename.wmv
   ```

---

## Advanced Topics

### Adding Custom Skip Lists

```bash
# Create custom skip list
sqlite3 clips.db "SELECT clip_id FROM clips WHERE duration < 2" > short_videos.txt

# Update CONFIG in upload_code.py
CONFIG["SKIP_FILE"] = "short_videos.txt"
```

### Modifying Upload Limits

```python
# In load_video_entries() function (line 160)
query = "... ORDER BY clip_id LIMIT 100"  # Change limit here
```

### Custom Text Sanitization

```python
# Add to FORBIDDEN_WORDS dict (line 45)
FORBIDDEN_WORDS = {
    "custom_word": "Replacement",
    # ... existing mappings
}
```

---

## Architecture Diagrams Summary

This document includes 20+ Mermaid diagrams covering:

✅ **System Architecture**: Component relationships
✅ **Data Flow**: Phase 1 → 2 → 3 pipeline
✅ **Execution Paths**: Main flow + error handling
✅ **State Machines**: Upload states, interrupts
✅ **Sequence Diagrams**: Upload workflow, authentication
✅ **Entity Relationships**: Database schema
✅ **File Mapping**: Media file discovery
✅ **Git History**: Project evolution
✅ **Error Handling**: Recovery strategies

---

## Quick Reference Card

| Task | Command |
|------|---------|
| **Activate Environment** | `source .venv/bin/activate` |
| **Run Upload** | `python upload_code.py` |
| **Check Progress** | `wc -l processed_clips.txt` |
| **View Logs** | `tail -f loyalfans_upload_*.log` |
| **Count Remaining** | `sqlite3 clips.db "SELECT COUNT(*) FROM clips WHERE clip_id NOT IN (SELECT clip_id FROM processed_clips.txt)"` |
| **Debug Trace** | `playwright show-trace trace_*.zip` |
| **List Errors** | `ls -lt error_screenshots/` |
| **DB Console** | `sqlite3 clips.db` |

---

## Contact & Support

**Project Type**: One-time migration automation
**Maintenance**: Not required post-migration
**Documentation**: This file + `CLAUDE.md`
**AI Assistant**: Claude Code (Anthropic)

---

*For the Glory of the Empire! For the Glory of Rome! For the Glory of Automation!* ⚔️

**Document Version**: 1.0
**Last Updated**: 2025-10-10
**Status**: Production Ready
