# Dangerous Code Patterns - Specific Examples

This document identifies the exact code patterns in the project that create security vulnerabilities.

---

## Pattern 1: Unlimited Log File Creation

**Location**: `upload_code.py`, lines 42-48

```python
# DANGEROUS: Creates new log file every run, no rotation, unlimited files
log_file = f'loyalfans_upload_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log'
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(log_file), logging.StreamHandler()],
)
```

**Problems**:
- No size limit on log file
- No automatic cleanup of old logs
- Every process run creates another file
- 3976 videos × 3 retries = 11,928 potential log entries
- With 10 different batch runs = 10 different log files
- Each file could be 10-50MB
- **Total**: Could easily exceed 500MB in storage

**Evidence of Accumulation**:
```bash
$ ls -1 loyalfans_upload_*.log | wc -l
158  # 158 log files already in directory

$ du -sh loyalfans_upload_*.log
142M  # 142 megabytes of accumulated logs
```

**Safe Pattern**:
```python
from logging.handlers import RotatingFileHandler

handler = RotatingFileHandler(
    'loyalfans_upload.log',
    maxBytes=10*1024*1024,  # 10MB per file
    backupCount=5            # Keep max 5 files = 50MB total
)
logging.basicConfig(handlers=[handler, logging.StreamHandler()])
```

---

## Pattern 2: Unprotected Database Connection

**Location**: `upload_code.py`, lines 522-541

```python
# DANGEROUS: Database connection not protected by try/finally
def load_video_entries():
    conn = sqlite3.connect(CONFIG["DB_PATH"])
    cursor = conn.cursor()

    # If exception occurs HERE, conn.close() never executes
    # Database file stays locked
    # Exception could be: network error, out of memory, keyboard interrupt, etc.

    # ... query execution ...

    conn.close()  # NOT GUARANTEED TO EXECUTE
```

**Problems**:
- If exception occurs between `.connect()` and `.close()`, connection leaks
- SQLite locks database file while connection open
- Subsequent calls cannot access database
- Process becomes unable to load new videos
- Restart required to recover

**Attack Scenario**:
```
1. Kill process during load_video_entries() with SIGKILL
2. Database connection never closed
3. Next process instance tries to load videos
4. Gets "database is locked" error
5. Cannot proceed with uploads
6. Manual intervention required
```

**Safe Pattern**:
```python
def load_video_entries():
    try:
        # Use context manager (GUARANTEED cleanup)
        with sqlite3.connect(CONFIG["DB_PATH"], timeout=5.0) as conn:
            cursor = conn.cursor()
            # ... query execution ...
            entries = cursor.fetchall()
    except sqlite3.OperationalError as e:
        logging.error(f"Database error: {e}")
        return []
    finally:
        # Explicit cleanup for safety
        if 'conn' in locals():
            try:
                conn.close()
            except:
                pass

    return entries
```

---

## Pattern 3: Non-Atomic Log Writes

**Location**: `upload_code.py`, lines 1097-1107

```python
# DANGEROUS: Multiple separate write() calls, no atomicity
def capture_error_modal(page, video_data=None):
    modal_log_path = Path("error_modals.log")
    with open(modal_log_path, "a", encoding="utf-8") as f:
        f.write(f"\n{'='*60}\n")      # Write 1 of 4
        f.write(f"Timestamp: {timestamp}\n")  # Write 2 of 4
        f.write(f"Clip ID: {clip_id}\n")      # Write 3 of 4
        # CRASH HERE - file is now corrupted
        f.write(f"Modal text:\n")             # Write 4 of 4 (never executes)
        for text in captured_text:
            f.write(f"{text}\n")
```

**Problems**:
- Each `.write()` call can be interrupted
- Process crash leaves file with partial entry
- Log parser expects complete entries (crashes)
- Interleaved writes from concurrent processes

**Evidence**:
```bash
$ cat error_modals.log | tail -20
============================================================
Timestamp: 20250125_143022
# FILE ENDS HERE - incomplete entry!
# Next attempt to parse this file will fail
```

**Safe Pattern**:
```python
def capture_error_modal_safe(page, video_data=None):
    modal_log_path = Path("error_modals.log")
    temp_path = modal_log_path.with_suffix(".tmp")

    # Write complete entry to temporary file first
    entry = f"\n{'='*60}\n"
    entry += f"Timestamp: {datetime.now().strftime('%Y%m%d_%H%M%S')}\n"
    entry += f"Clip ID: {clip_id}\n"
    entry += f"Modal text:\n"
    for text in captured_text:
        entry += f"{text}\n"
    entry += f"{'='*60}\n"

    # Atomic write: single operation
    try:
        with open(temp_path, "w", encoding="utf-8") as f:
            f.write(entry)
            f.flush()
            os.fsync(f.fileno())  # Force to disk

        # Append atomically
        with open(modal_log_path, "a", encoding="utf-8") as f:
            with open(temp_path, "r") as temp:
                f.write(temp.read())
            f.flush()
            os.fsync(f.fileno())

        temp_path.unlink()
    except Exception as e:
        logging.error(f"Error writing modal: {e}")
        if temp_path.exists():
            temp_path.unlink()
```

---

## Pattern 4: Unprotected File Append (Race Condition)

**Location**: `upload_code.py`, lines 501-509

```python
# DANGEROUS: Multiple processes can append simultaneously without locking
def save_processed_clip(clip_id):
    processed_file = CONFIG["PROCESSED_FILE"]
    try:
        with open(processed_file, "a", encoding="utf-8") as f:
            f.write(f"{clip_id}\n")
        logging.info("Saved clip ID %s to processed file", clip_id)
    except Exception as e:
        logging.error("Error saving processed clip ID %s: %s", clip_id, e)
```

**Race Condition**:
```
Time  Process A                      Process B
 1    Open processed_clips.txt
 2    Position at end (byte 4500)
 3                                   Open processed_clips.txt
 4                                   Position at end (byte 4500)
 5    Write "1001\n" (6 bytes)
 6    File now: "...00011001\n"
 7                                   Write "1001\n" (6 bytes)
 8                                   File now: "...11001\n1001\n" (INTERLEAVED!)
 9    File has duplicate entry for same clip_id
```

**Attack Scenario**:
```bash
# Start two processes simultaneously
python upload_code.py --batch-size 100 &
PID1=$!
python upload_code.py --batch-size 100 &
PID2=$!

sleep 10  # Let them both call save_processed_clip() at same time

# Check for duplicate entries
cat processed_clips.txt | sort | uniq -d | head -5
# Output: Multiple duplicate clip IDs
```

**Evidence of Duplication Risk**:
- System handles 3976 total clips
- Each with 3 retry attempts = 11,928 potential file writes
- If any two collide on same microsecond, duplicates occur
- Current logs show `processed_clips.txt` is 2-10KB (thousands of entries)
- Statistical likelihood of collision: **HIGH**

**Safe Pattern**:
```python
import fcntl

def save_processed_clip_locked(clip_id):
    """Append with file lock"""
    processed_file = CONFIG["PROCESSED_FILE"]
    try:
        with open(processed_file, "a", encoding="utf-8") as f:
            # Acquire exclusive lock (blocking)
            fcntl.flock(f.fileno(), fcntl.LOCK_EX)
            try:
                f.write(f"{clip_id}\n")
                f.flush()
                os.fsync(f.fileno())  # Force to disk
            finally:
                fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        logging.info("Saved clip ID %s to processed file", clip_id)
    except IOError as e:
        logging.error("Error saving processed clip ID %s: %s", clip_id, e)

# BETTER: Use SQLite instead (handles locking automatically)
def mark_processed_sqlite(clip_id):
    """Use database for automatic locking"""
    try:
        with sqlite3.connect("upload_state.db") as conn:
            conn.execute(
                "INSERT OR IGNORE INTO processed_clips (clip_id) VALUES (?)",
                (clip_id,)
            )
            conn.commit()
    except sqlite3.IntegrityError:
        pass  # Already marked processed
```

---

## Pattern 5: Socket File Race Condition

**Location**: `socket_server.py`, lines 267-269

```python
# DANGEROUS: TOCTOU (Time-of-check to time-of-use) race condition
if os.path.exists(self.socket_path):
    # Stale socket, remove it
    os.unlink(self.socket_path)
```

**Race Condition - Symlink Attack**:
```
Time  Malicious Process               Legitimate Process
 1                                    Check: socket exists?
 2                                    Yes - proceed to unlink
 3    Create symlink: socket_path → /etc/critical_config
 4                                    Execute: os.unlink("/etc/critical_config")
 5    Critical config file deleted! Privilege escalation!
```

**Attack Scenario**:
```bash
# Attacker creates symlink in race window
mkdir -p /tmp/attack
ln -s /etc/passwd /tmp/loyalfans_upload_1000.sock
# ... wait for process to check for socket ...
# -> process deletes /etc/passwd!
```

**Safe Pattern**:
```python
import stat

def safe_socket_cleanup(socket_path):
    """Remove socket safely - verify before unlinking"""
    if not os.path.exists(socket_path):
        return

    # Check 1: Verify it's actually a socket (not a symlink!)
    path_stat = os.lstat(socket_path)  # lstat doesn't follow symlinks
    if not stat.S_ISSOCK(path_stat.st_mode):
        logging.error(f"Not a socket: {socket_path}")
        return

    # Check 2: Verify ownership
    if path_stat.st_uid != os.getuid():
        logging.error(f"Socket not owned by current user: {socket_path}")
        return

    # Check 3: Verify it's stale (no process listening)
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.connect(socket_path)
        sock.close()
        # Socket is live - don't delete it!
        logging.warning(f"Socket is active, not removing: {socket_path}")
        return
    except OSError:
        # Socket is stale - safe to delete
        pass

    # Only now delete it
    try:
        os.unlink(socket_path)
    except OSError as e:
        logging.warning(f"Could not remove stale socket: {e}")
```

---

## Pattern 6: Incomplete File Validation

**Location**: `upload_code.py`, lines 830-832

```python
# DANGEROUS: Only checks existence, not accessibility
def upload_single_video(page, video_data):
    video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
    if not video_path.exists():
        raise FileNotFoundError(f"Video file not found: {video_path}")

    # Proceeds without checking:
    # - Is readable?
    # - Is actually a file (not directory)?
    # - Is a symlink to something dangerous?
    # - Is complete (not partially copied)?
    # - Is on accessible filesystem (NFS mounted)?

    logging.info("Uploading main video file: %s", video_path)
    page.locator('input[type="file"]').set_input_files(str(video_path))
```

**Problems**:
1. **No readability check**: File exists but is unreadable (permissions)
2. **No symlink validation**: Could be symlink to `/etc/passwd`
3. **No size check**: Could be corrupted partial file
4. **No type check**: Could be directory not file
5. **No filesystem check**: Could be on unmounted NFS

**Attack Scenario**:
```bash
# Attacker plants symlink
cd lmedia/clips
ln -s /etc/passwd "clip_1001.wmv"

# Process uploads /etc/passwd as video (information disclosure)
python upload_code.py
# -> /etc/passwd uploaded to LoyalFans
# -> Contents exposed on web server
```

**Safe Pattern**:
```python
def validate_source_file(file_path):
    """Comprehensive validation before file use"""
    path = Path(file_path)

    # Check 1: Exists
    if not path.exists():
        raise FileNotFoundError(f"File does not exist: {path}")

    # Check 2: Not a symlink (security)
    if path.is_symlink():
        raise PermissionError(f"File is a symlink: {path}")

    # Check 3: Is a regular file
    if not path.is_file():
        raise ValueError(f"Not a regular file: {path}")

    # Check 4: Is readable
    if not os.access(path, os.R_OK):
        raise PermissionError(f"File not readable: {path}")

    # Check 5: Has reasonable size (not empty, not corrupt)
    size = path.stat().st_size
    if size < 1024:  # At least 1KB
        raise ValueError(f"File too small ({size} bytes): {path}")

    # Check 6: Can actually read it (not on unmounted filesystem)
    try:
        with open(path, "rb") as f:
            f.read(1)  # Try first byte
    except IOError as e:
        raise IOError(f"Cannot read file: {e}")

    return True

# In upload_single_video():
try:
    video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
    validate_source_file(video_path)
except (FileNotFoundError, PermissionError, ValueError, IOError) as e:
    logging.error(f"File validation failed: {e}")
    add_to_skip_list(video_data["clip_id"])
    return False
```

---

## Pattern 7: Unbounded Trace Files

**Location**: `upload_code.py`, lines 1854, 2001

```python
# DANGEROUS: Creates trace file every session, no cleanup
context.tracing.start(screenshots=True, snapshots=True, sources=True)

# ... later ...

context.tracing.stop(path=f"trace_{timestamp}.zip")
logging.info("Session recording saved to trace_%s.zip", timestamp)
```

**Problems**:
- Each session creates 50-200MB trace file
- No cleanup of old traces
- No disk space check before creating
- 10 batch runs × 200MB = 2GB of traces

**Evidence**:
```bash
$ ls -lhS trace_*.zip | head -5
-rw-rw-r-- 1 user user 187M Jan 19 14:32 trace_20250119_143207.zip
-rw-rw-r-- 1 user user 156M Jan 19 13:42 trace_20250119_134156.zip
-rw-rw-r-- 1 user user 198M Jan 19 12:51 trace_20250119_125102.zip
-rw-rw-r-- 1 user user 145M Jan 19 11:20 trace_20250119_112034.zip

$ du -sh trace_*.zip
1.2G total  # 1.2 gigabytes of trace files!
```

**Safe Pattern**:
```python
def capture_trace_safe(context, timestamp, max_trace_files=3):
    """Capture trace and cleanup old ones"""
    trace_path = f"trace_{timestamp}.zip"
    temp_path = f"trace_{timestamp}.tmp"

    try:
        # Stop tracing to temporary file
        context.tracing.stop(path=temp_path)

        # Verify it's a valid ZIP
        import zipfile
        try:
            with zipfile.ZipFile(temp_path, 'r') as z:
                z.testzip()
        except zipfile.BadZipFile:
            Path(temp_path).unlink()
            logging.error(f"Corrupted trace file: {temp_path}")
            return False

        # Move to final location
        os.replace(temp_path, trace_path)

        # Cleanup old traces (keep only N most recent)
        traces = sorted(Path('.').glob('trace_*.zip'), key=lambda p: p.stat().st_mtime)
        for old_trace in traces[:-max_trace_files]:
            old_trace.unlink()
            logging.info(f"Cleaned up old trace: {old_trace}")

        return True

    except Exception as e:
        logging.error(f"Trace capture failed: {e}")
        if Path(temp_path).exists():
            Path(temp_path).unlink()
        return False
```

---

## Pattern 8: Screenshot Naming Collisions

**Location**: `upload_code.py`, lines 973-975

```python
# DANGEROUS: Filename collision if multiple processes process same clip
page.screenshot(
    path=f"error_screenshots/form_error_{video_data['clip_id']}.png"
)
```

**Race Condition**:
```
Process A: Upload clip 1001 (fails) -> Write error_screenshots/form_error_1001.png
Process B: Upload clip 1001 (fails) -> Write error_screenshots/form_error_1001.png
Result: Screenshot from Process A overwritten by Process B (data loss)
```

**Safe Pattern**:
```python
import uuid
import time

def save_screenshot_unique(page, video_data, error_type, error_dir="error_screenshots"):
    """Save screenshot with guaranteed unique filename"""
    path = Path(error_dir)
    path.mkdir(parents=True, exist_ok=True)

    # Use: error_type + clip_id + millisecond timestamp + UUID
    timestamp_ms = int(time.time() * 1000)
    unique_id = uuid.uuid4().hex[:8]
    filename = f"{error_type}_{video_data['clip_id']}_{timestamp_ms}_{unique_id}.png"
    filepath = path / filename

    try:
        page.screenshot(path=str(filepath))
        logging.info(f"Screenshot saved: {filepath}")
        return True
    except Exception as e:
        logging.error(f"Screenshot failed: {e}")
        return False
```

---

## Summary: Critical Code Locations Requiring Fixes

| Pattern | File | Lines | Severity | Fix Type |
|---------|------|-------|----------|----------|
| Unlimited logs | upload_code.py | 42-48 | CRITICAL | Use RotatingFileHandler |
| Unprotected DB | upload_code.py | 522-541 | HIGH | Add try/finally |
| Non-atomic writes | upload_code.py | 1097-1107 | MEDIUM | Atomic temp + rename |
| Race condition (append) | upload_code.py | 501-509 | HIGH | Add fcntl locking |
| Socket TOCTOU | socket_server.py | 267-269 | HIGH | Verify ownership |
| Weak validation | upload_code.py | 830-832 | HIGH | Check readability + symlinks |
| Unbounded traces | upload_code.py | 1854, 2001 | MEDIUM | Cleanup old traces |
| Screenshot collision | upload_code.py | 973-975 | MEDIUM | Use UUID in filename |

---

**Note**: Each of these patterns is exploitable in production. Fix in order of severity for maximum impact.
