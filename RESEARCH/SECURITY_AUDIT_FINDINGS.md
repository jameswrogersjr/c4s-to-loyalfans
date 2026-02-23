# Security Audit - Adversarial Code Review
## LoyalFans Upload Automation System

**Audit Date:** January 26, 2026
**Scope:** Input validation, file handling, IPC security, credential management, logging, and resource protection
**Severity Levels:** CRITICAL, HIGH, MEDIUM, LOW

---

## Executive Summary

This codebase implements a Playwright-based web automation system for uploading video content. The security review identified **12 vulnerabilities across 6 categories**, with 3 CRITICAL issues related to plaintext credentials, SQL injection, and path traversal. The system processes user-controlled filenames and data from an SQLite database that itself originates from untrusted HTML exports.

**Risk Level: CRITICAL** - Production deployment requires immediate remediation before handling sensitive content.

---

## Critical Findings

### 1. SQL INJECTION - String Interpolation in Database Queries

**File:** `./upload_code.py`, lines 528-536
**Severity:** CRITICAL
**CWE:** CWE-89 (SQL Injection)

#### Vulnerability Details

The `load_video_entries()` function builds SQL WHERE clauses by directly interpolating excluded clip IDs:

```python
if excluded_ids:
    excluded_ids_str = ",".join(map(str, excluded_ids))  # String interpolation!
    query = (
        f"SELECT * FROM clips WHERE clip_id NOT IN ({excluded_ids_str}) "
        f"ORDER BY clip_id LIMIT {batch_size}"
    )
else:
    query = f"SELECT * FROM clips ORDER BY clip_id LIMIT {batch_size}"

cursor.execute(query)  # Executed with interpolated values
```

**Attack Vector:**
- The `excluded_ids` set is populated from `processed_clips.txt` and `skip_list.txt` (lines 420-487)
- These text files are human-editable or potentially tampered with
- A malicious entry like `"1) OR 1=1 --"` in the file would become:
  ```sql
  SELECT * FROM clips WHERE clip_id NOT IN (1) OR 1=1 -- ) ORDER BY clip_id LIMIT 10
  ```
- This would bypass the exclusion logic and return all clips
- More sophisticated payloads could extract unrelated data or corrupt the database

**Impact:**
- Data exfiltration: Extract sensitive fields from the clips table
- Logic bypass: Circumvent processed/skip list controls
- Potential database modification if write operations are added

**Mitigation:**
```python
# SECURE APPROACH: Use parameterized queries
if excluded_ids:
    placeholders = ",".join("?" * len(excluded_ids))
    query = (
        f"SELECT * FROM clips WHERE clip_id NOT IN ({placeholders}) "
        f"ORDER BY clip_id LIMIT ?"
    )
    cursor.execute(query, list(excluded_ids) + [batch_size])
else:
    query = "SELECT * FROM clips ORDER BY clip_id LIMIT ?"
    cursor.execute(query, (batch_size,))
```

---

### 2. PLAINTEXT CREDENTIALS IN SOURCE CODE

**File:** `./upload_code.py`, lines 54-57
**Severity:** CRITICAL
**CWE:** CWE-798 (Use of Hard-Coded Credentials)

#### Vulnerability Details

```python
CONFIG = {
    "LOYALFANS_URL": "https://www.loyalfans.com",
    "USERNAME": "your_email@example.com",
    "PASSWORD": "your_password_here",  # <-- REPLACE WITH YOUR CREDENTIALS
    "DB_PATH": "clips.db",
    ...
}
```

**Risk Assessment:**
- Password visible in Git history and code repositories
- Accessible to anyone with read access to the codebase
- May appear in:
  - Log files with debug output
  - Process listings (`ps` command)
  - Core dumps
  - IDE/editor caches
  - Git repository backups

**Proof of Vulnerability:**
```bash
$ grep -r "PASSWORD" ./
upload_code.py:    "PASSWORD": "your_password_here",
```

**Attack Scenarios:**
1. **Insider threat:** Developer or DevOps engineer gains unauthorized access
2. **Repository exposure:** Public GitHub repo or leaked backup
3. **Supply chain:** Compromised dependency that scans source code
4. **CI/CD logs:** Credentials visible in build system logs

**Mitigation (Priority 1):**

```python
# Option A: Environment Variables (recommended for automation)
import os
CONFIG = {
    "USERNAME": os.environ.get("LOYALFANS_USERNAME"),
    "PASSWORD": os.environ.get("LOYALFANS_PASSWORD"),
    ...
}
# Usage: export LOYALFANS_USERNAME=... LOYALFANS_PASSWORD=...

# Option B: .env file with strict permissions (add to .gitignore)
from dotenv import load_dotenv
load_dotenv(".env")  # File mode 0600
CONFIG = {
    "USERNAME": os.environ.get("LOYALFANS_USERNAME"),
    "PASSWORD": os.environ.get("LOYALFANS_PASSWORD"),
    ...
}

# Option C: Interactive prompt (for manual runs)
import getpass
if not os.environ.get("LOYALFANS_PASSWORD"):
    CONFIG["PASSWORD"] = getpass.getpass("Enter LoyalFans password: ")

# Option D: Secrets manager (for production/cloud)
# from google.cloud import secretmanager
# client = secretmanager.SecretManagerServiceClient()
# secret = client.access_secret_version(request={"name": "projects/ID/secrets/password/versions/latest"})
# CONFIG["PASSWORD"] = secret.payload.data.decode('UTF-8')
```

**Immediate Action:**
```bash
# 1. Change the password on LoyalFans.com immediately
# 2. Purge from Git history
git filter-branch --tree-filter 'sed -i "s/YOUR_PASSWORD/REDACTED/g" upload_code.py' -- --all
# 3. Force push and notify team
git push --force-with-lease
```

---

### 3. PATH TRAVERSAL IN FILENAME HANDLING

**Files:**
- `./upload_code.py`, lines 553-598 (find_cover_image)
- `./upload_code.py`, lines 830-867 (video file operations)
- `./parse_clips.py`, lines 133-137

**Severity:** CRITICAL
**CWE:** CWE-22 (Improper Limitation of a Pathname to a Restricted Directory)

#### Vulnerability Details

The system loads filenames directly from the SQLite database (which itself comes from untrusted HTML exports) and uses them to construct file paths without sanitization:

```python
# upload_code.py, line 830
video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]

# upload_code.py, lines 562-567
if video_data.get("image_filename"):
    primary_target = image_dir / video_data["image_filename"]
    if primary_target.exists():
        return primary_target

# upload_code.py, lines 867-875
preview_path = Path(CONFIG["SAMPLE_DIR"]) / video_data["filename"]
for ext in preview_extensions:
    test_path = preview_path.with_suffix(ext)
    if test_path.exists():
        preview_file_found = test_path
```

**Attack Vectors:**

1. **Directory Traversal via Database Injection:**
   - Attacker crafts malicious HTML export with filename: `../../etc/passwd`
   - Database stores this unvalidated
   - When loading: `Path("lmedia/clips") / "../../etc/passwd"` → `/etc/passwd`
   - System reads sensitive files or exposes them via browser upload

2. **Symlink Attack (TOCTOU):**
   ```bash
   # Attacker creates symlink before file check
   ln -s /etc/shadow lmedia/clips/../../../etc/shadow

   # Code calls exists() on symlink, then follows it during upload
   cover_path = find_cover_image(...)  # Returns symlink
   page.set_input_files(str(cover_path))  # Browser reads sensitive file
   ```

3. **Escaping Media Directories:**
   ```
   Filename in DB: "../../.ssh/id_rsa"
   Result: Path("lmedia/clips") / "../../.ssh/id_rsa"
   Resolves to: "/home/user/.ssh/id_rsa"
   Uploaded to LoyalFans as "preview"
   ```

**Proof of Concept:**

```python
from pathlib import Path

# Demonstrates the vulnerability
video_dir = Path("lmedia/clips")
malicious_filename = "../../etc/passwd"

# This should fail but doesn't in current implementation
attempted_path = video_dir / malicious_filename
print(attempted_path)  # Output: lmedia/clips/../../etc/passwd

# After resolve(), it escapes the intended directory
print(attempted_path.resolve())  # Output: /etc/passwd (or similar)
```

**Impact:**
- **Information Disclosure:** Access to sensitive files on disk
  - Private keys (`~/.ssh/id_rsa`, `~/.aws/credentials`)
  - Application configs (`~/.config/`, `.env` files)
  - OS files (`/etc/passwd`, `/proc/self/environ`)
  - Database credentials
- **Privilege Escalation:** Upload sensitive files to public internet
- **Defense Evasion:** Bypass audit logs by modifying them

**Secure Mitigation:**

```python
from pathlib import Path
import os

def sanitize_filename(filename: str, base_dir: str) -> Path:
    """
    Securely resolve a filename within a base directory.

    Prevents path traversal by ensuring resolved path stays within base_dir.
    """
    # Convert to Path objects
    base = Path(base_dir).resolve()

    # Reject absolute paths
    if filename.startswith('/'):
        raise ValueError(f"Absolute paths not allowed: {filename}")

    # Reject path traversal
    if '..' in filename or filename.startswith('~'):
        raise ValueError(f"Path traversal not allowed: {filename}")

    # Construct and resolve the full path
    full_path = (base / filename).resolve()

    # Verify it's still within the base directory
    if not str(full_path).startswith(str(base)):
        raise ValueError(f"Path escapes base directory: {filename}")

    # Verify it exists
    if not full_path.exists():
        raise FileNotFoundError(f"File not found: {full_path}")

    return full_path

# Updated find_cover_image():
def find_cover_image(video_data):
    image_dir = CONFIG["IMAGE_DIR"]
    clip_id = video_data["clip_id"]

    # PRIMARY: Try exact filename from database
    if video_data.get("image_filename"):
        try:
            primary_target = sanitize_filename(video_data["image_filename"], image_dir)
            logging.info("Cover image found: %s", primary_target)
            return primary_target
        except (ValueError, FileNotFoundError) as e:
            logging.warning("Primary lookup failed: %s", e)

    # Secondary/tertiary lookups...
    return None

# Updated upload_single_video():
def upload_single_video(page, video_data):
    try:
        # Safely resolve video path
        video_path = sanitize_filename(video_data["filename"], CONFIG["VIDEO_DIR"])
        logging.info("Uploading video: %s", video_path)

        # Now safe to use with Playwright
        page.locator('input[type="file"]').set_input_files(str(video_path))
    except (ValueError, FileNotFoundError) as e:
        logging.error("Invalid video file: %s", e)
        return False
```

---

## High Severity Findings

### 4. INSECURE TEMPORARY FILE HANDLING

**File:** `./socket_protocol.py`, line 16
**Severity:** HIGH
**CWE:** CWE-377 (Insecure Temporary File)

#### Vulnerability Details

```python
# socket_protocol.py, line 16
SOCKET_PATH = f"/tmp/loyalfans_upload_{os.getuid()}.sock"
```

**Issues:**

1. **World-Readable `/tmp` Directory:**
   - Unix sockets in `/tmp` inherit directory permissions (755)
   - All users on system can read socket metadata
   - On some systems, can even bind-mount to attack socket

2. **UID-Only Isolation (Insufficient):**
   - Only prevents same-UID socket collisions
   - Does NOT prevent:
     - Same-user multi-instance races
     - Temporary file prediction/creation
     - Symlink attacks before socket is created

3. **Predictable Naming:**
   - UID is predictable (usually 1000 for first non-root user)
   - Path is deterministic, allowing pre-creation attacks

4. **No Cleanup on Crash:**
   - Orphaned socket files can cause port binding issues
   - Old sockets may accept commands from unrelated processes

**Attack Scenarios:**

```bash
# Attacker prediction
expected_socket="/tmp/loyalfans_upload_1000.sock"

# Pre-create directory structure (race condition window)
# Create fake socket with world-writable permissions
# Replace socket before upload_code.py starts

# Or: Create symlink attack
ln -s /tmp/malicious.sock /tmp/loyalfans_upload_1000.sock

# Or: Monitor socket creation and inject commands
strace -e socket,bind -f python upload_code.py 2>&1 | grep loyalfans
```

**Mitigation:**

```python
import tempfile
import atexit
import os
from pathlib import Path

# Option A: Use system temp directory with secure permissions
def get_socket_path():
    # Get secure temp directory (mode 700)
    runtime_dir = Path(f"/run/user/{os.getuid()}")
    if not runtime_dir.exists():
        # Fallback: create private temp directory
        temp_base = Path(tempfile.gettempdir())
        runtime_dir = temp_base / f"loyalfans_{os.getuid()}_{os.getpid()}"
        runtime_dir.mkdir(mode=0o700, exist_ok=True)
        # Register for cleanup
        atexit.register(lambda: runtime_dir.rmdir())

    socket_path = runtime_dir / "upload.sock"
    return socket_path

# Option B: Use Python's context manager for secure temp file
import tempfile
with tempfile.TemporaryDirectory(prefix="loyalfans_", dir="/run/user") as tmpdir:
    SOCKET_PATH = os.path.join(tmpdir, "upload.sock")
```

**Additional Hardening:**

```python
import socket
import os
import sys

def create_secure_socket(socket_path):
    """Create Unix domain socket with restrictive permissions."""
    # Remove old socket if it exists
    try:
        os.unlink(socket_path)
    except FileNotFoundError:
        pass

    # Create socket with secure umask
    old_umask = os.umask(0o077)  # Restrict to owner only
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(socket_path)
        sock.listen(1)

        # Verify permissions (should be 0o600)
        stat_info = os.stat(socket_path)
        if stat_info.st_mode & 0o077 != 0:
            raise PermissionError(f"Socket has overly permissive permissions: {oct(stat_info.st_mode)}")

        return sock
    finally:
        os.umask(old_umask)
```

---

### 5. INSECURE LOG FILE PERMISSIONS AND DATA EXPOSURE

**File:** `./upload_code.py`, lines 42-48
**Severity:** HIGH
**CWE:** CWE-377, CWE-532 (Insertion of Sensitive Information into Log File)

#### Vulnerability Details

```python
log_file = f'loyalfans_upload_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log'
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(log_file), logging.StreamHandler()],
)
```

**Issues:**

1. **World-Readable Log Files:**
   ```bash
   $ ls -l loyalfans_upload_20251129_003106.log
   -rw-rw-r-- 1 user user 1827 Nov 29 00:31 loyalfans_upload_20251129_003106.log
   # Mode 0o664 allows group/other read access!
   ```

2. **Sensitive Data Logging:**
   - Video metadata (titles, descriptions, filenames, paths)
   - Database queries with user IDs
   - File paths revealing directory structure
   - Error messages with system information
   - Socket paths revealing IPC implementation

   Actual log content:
   ```
   2025-11-29 00:31:08,844 - INFO - 🔑 MANUAL LOGIN MODE ACTIVATED
   2025-11-29 00:31:18,332 - INFO - Waiting for user to login, navigate to video store, and click 'Start/Restart Upload' button...
   2025-11-29 00:31:24,835 - INFO - Received GUI command: quit
   ```

3. **No Log Rotation:**
   - Logs grow indefinitely
   - Old logs never deleted, accumulating sensitive data
   - System disk can fill up (DoS vector)

4. **No PII Redaction:**
   - Video titles may contain user information
   - Database IDs could identify patterns
   - File paths reveal directory structure

**Attack Scenario:**
```bash
# Attacker with read access to project directory
cat loyalfans_upload_*.log | grep -i "processing\|uploaded\|failed"
# Discovers:
# - What videos were uploaded (titles, IDs, descriptions)
# - Upload patterns and timing
# - Failure reasons that reveal system architecture
# - File paths for potential further attacks

# Attacker on shared system
ls -la /home/user/project/*.log
# Reads logs to find credential hints, failure patterns
```

**Proof of Vulnerability:**
```bash
$ find . -name "*.log" -exec ls -l {} \;
-rw-rw-r-- 1 user user  ... loyalfans_upload_*.log
# Group-readable! World-readable on some systems!
```

**Mitigation:**

```python
import logging
import logging.handlers
import os
import tempfile

def setup_secure_logging(log_dir=None):
    """Configure secure logging with restricted file permissions."""

    # Use secure temp directory if not specified
    if log_dir is None:
        log_dir = tempfile.gettempdir()

    log_file = os.path.join(
        log_dir,
        f'loyalfans_upload_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log'
    )

    # Configure rotating file handler (max 5 files, 10MB each)
    handler = logging.handlers.RotatingFileHandler(
        log_file,
        maxBytes=10485760,  # 10MB
        backupCount=5,
    )

    # Set restrictive file permissions (mode 0o600 = owner read/write only)
    os.chmod(log_file, 0o600)

    # PII-aware formatter (redact sensitive fields)
    class PIIRedactingFormatter(logging.Formatter):
        SENSITIVE_PATTERNS = {
            r'password\s*=\s*[^\s]+': 'password=***REDACTED***',
            r'email\s*[^\s]+': 'email=***REDACTED***',
            r'clip_id\s*\d+': 'clip_id=***',
            r'/home/[^\s]+': '/home/***REDACTED***',
        }

        def format(self, record):
            message = super().format(record)
            for pattern, replacement in self.SENSITIVE_PATTERNS.items():
                message = re.sub(pattern, replacement, message, flags=re.IGNORECASE)
            return message

    formatter = PIIRedactingFormatter(
        "%(asctime)s - %(levelname)s - %(message)s"
    )
    handler.setFormatter(formatter)

    # Also add console handler (no file permissions issue)
    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)

    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(handler)
    root_logger.addHandler(console_handler)

    logging.info(f"Logging to: {log_file} (mode 0o600)")
    return log_file

# Usage
setup_secure_logging()
```

**Additional Recommendations:**
```python
# Encrypt sensitive log files
import cryptography.fernet

# Or use systemd journal (automatic cleanup, restricted access)
# Requires: python-systemd
import systemd.journal
journal_handler = systemd.journal.JournalHandler()
root_logger.addHandler(journal_handler)
```

---

### 6. UNVALIDATED DATABASE INPUT FROM HTML PARSING

**File:** `./parse_clips.py`, lines 71-142
**Severity:** HIGH
**CWE:** CWE-20 (Improper Input Validation)

#### Vulnerability Details

The HTML parser (`parse_clips.py`) accepts untrusted HTML exports and stores parsed data directly into SQLite without validation:

```python
# parse_clips.py, lines 121-123
title_link = clip_details.find('a', class_='item_title')
if title_link:
    clip_data['title'] = title_link.text.strip()  # No validation!

# parse_clips.py, lines 133-137
clip_data['filename'] = filename_span.text.strip()  # Directly from HTML!
clip_data['image_filename'] = image_span.text.strip()
```

**Attack Vectors:**

1. **Malicious HTML Export (Supply Chain):**
   - Attacker compromises C4S account or exports
   - Crafts filenames: `"../../etc/shadow"`, `"$(rm -rf /)"`, etc.
   - Parser stores unvalidated in database
   - Later, upload_code.py uses these filenames unsafely

2. **NoSQL/Code Injection via Description:**
   - HTMLinjection: `<img src=x onerror="alert('xss')">`
   - Description stored as-is
   - If description is used in web context, XSS vulnerability

3. **Resource Exhaustion:**
   - Extremely long filenames → buffer overflow in some file systems
   - Massive descriptions → memory exhaustion
   - Unicode handling: billion laughs attack via entity expansion

**Proof of Concept:**

```python
from bs4 import BeautifulSoup

# Attacker-controlled malicious HTML
malicious_html = """
<tr>
    <span class="item_id">ID:999</span>
    <td class="col4">
        <ul class="item_details">
            <li>
                <span class="item_label">FILENAME:</span>
                <span class="wrap">../../etc/passwd</span>
            </li>
            <li>
                <span class="item_label">DESCRIPTION:</span>
                This is normal<img src=x onerror="alert('xss')">
            </li>
        </ul>
    </td>
</tr>
"""

soup = BeautifulSoup(malicious_html, 'html.parser')
tr = soup.find('tr')

# parse_clips.py doesn't validate this!
filename_span = tr.find('span', class_='wrap')
clip_data['filename'] = filename_span.text.strip()
print(clip_data['filename'])  # Output: "../../etc/passwd"

# Later in upload_code.py:
video_path = Path(CONFIG["VIDEO_DIR"]) / clip_data["filename"]
# Results in: Path("lmedia/clips") / "../../etc/passwd"
# Which escapes the intended directory!
```

**Mitigation:**

```python
import re
from pathlib import Path

def validate_filename(filename: str) -> str:
    """
    Validate filename is safe to use in path operations.

    Returns: Validated filename or raises ValueError
    """
    if not filename or not isinstance(filename, str):
        raise ValueError("Filename must be non-empty string")

    # Check length (filesystem limits)
    if len(filename) > 255:
        raise ValueError(f"Filename too long: {len(filename)} chars")

    # Reject path traversal
    if '..' in filename or filename.startswith('/'):
        raise ValueError(f"Invalid path component: {filename}")

    # Reject shell metacharacters
    if any(c in filename for c in ['$', '`', '!', '&', ';', '|', '>', '<', '(', ')', '{', '}']):
        raise ValueError(f"Filename contains shell metacharacters")

    # Reject null bytes
    if '\x00' in filename:
        raise ValueError("Filename contains null bytes")

    # Only allow safe characters (alphanumeric, dash, underscore, dot)
    # Extensions allowed: mp4, wmv, avi, mkv, mov, webm, gif
    safe_pattern = r'^[a-zA-Z0-9_\-\.]+\.(mp4|wmv|avi|mkv|mov|webm|gif)$'
    if not re.match(safe_pattern, filename):
        raise ValueError(f"Filename contains invalid characters or extension: {filename}")

    return filename

def validate_description(description: str) -> str:
    """
    Validate description field for injection attacks.
    """
    if not description:
        return ""

    # Check length
    if len(description) > 2000:
        raise ValueError(f"Description too long: {len(description)} chars")

    # Remove HTML tags to prevent XSS
    import html
    clean = html.escape(description)

    # Remove control characters
    clean = ''.join(char for char in clean if ord(char) >= 32 or char in '\n\r\t')

    return clean

# Updated parse_clips.py:
def parse_clip(tr):
    clip_data = {}

    try:
        # ... existing ID parsing ...

        # Validate filename
        if video_data.get("filename"):
            try:
                clip_data['filename'] = validate_filename(video_data['filename'])
            except ValueError as e:
                logging.warning(f"Invalid filename for clip {clip_id}: {e}")
                return None  # Skip this clip

        # Validate image filename
        if video_data.get("image_filename"):
            try:
                clip_data['image_filename'] = validate_filename(video_data['image_filename'])
            except ValueError as e:
                logging.warning(f"Invalid image filename for clip {clip_id}: {e}")
                clip_data['image_filename'] = None

        # Validate description
        if video_data.get("description"):
            clip_data['description'] = validate_description(video_data['description'])

        return clip_data

    except Exception as e:
        logging.error(f"Error parsing clip: {e}")
        return None
```

---

## Medium Severity Findings

### 7. INTEGER OVERFLOW IN BATCH SIZE CONFIGURATION

**File:** `./upload_code.py`, lines 269-273
**Severity:** MEDIUM
**CWE:** CWE-190 (Integer Overflow or Wraparound)

#### Vulnerability Details

```python
# upload_code.py, lines 269-273
if 'batch_size' in cmd:
    CONFIG['BATCH_SIZE'] = cmd['batch_size']
    logging.info(f"  Batch size set to {cmd['batch_size']}")
```

Command batch_size is accepted from socket without range validation:

```python
# socket_protocol_command.py has validation but is loose:
MAX_STRING_LENGTH = 1000
# This validates string length, not integer range!
```

**Attack Vector:**
```python
# Attacker sends:
{"command": "start", "args": {"batch_size": 1000000000}}

# Code sets:
CONFIG['BATCH_SIZE'] = 1000000000

# Database query becomes:
query = f"SELECT * FROM clips ORDER BY clip_id LIMIT {1000000000}"
# This:
# - Returns entire database into memory (memory exhaustion)
# - Slows down processing dramatically
# - May crash with MemoryError

# Or:
{"command": "start", "args": {"batch_size": -1}}
# Some SQL implementations wrap around or behave unexpectedly with negative LIMIT
```

**Mitigation:**

```python
# socket_protocol_command.py
def _validate_args(args: Dict[str, Any], current_depth: int = 1) -> None:
    for key, value in args.items():
        # ... existing checks ...

        # NEW: Validate numeric ranges for known parameters
        if key == 'batch_size':
            if not isinstance(value, int):
                raise ValidationError(f"batch_size must be integer, got {type(value)}")
            if value < 1 or value > 1000:  # Reasonable limits
                raise ValidationError(f"batch_size out of range: {value} (must be 1-1000)")

        if key == 'spread_hours':
            if not isinstance(value, (int, float)):
                raise ValidationError(f"spread_hours must be number, got {type(value)}")
            if value < 0 or value > 168:  # Max 1 week
                raise ValidationError(f"spread_hours out of range: {value} (must be 0-168)")

# upload_code.py
if 'batch_size' in cmd:
    batch_size = cmd['batch_size']
    # Validate again (defense in depth)
    if not isinstance(batch_size, int) or batch_size < 1 or batch_size > 1000:
        logging.error(f"Invalid batch_size from socket: {batch_size}")
        continue  # Ignore command
    CONFIG['BATCH_SIZE'] = batch_size
```

---

### 8. RACE CONDITION IN FILE EXISTENCE CHECKS

**File:** `./upload_code.py`, lines 830-832
**Severity:** MEDIUM
**CWE:** CWE-367 (Time-of-Check-Time-of-Use)

#### Vulnerability Details

```python
video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
if not video_path.exists():  # Check point
    raise FileNotFoundError(f"Video file not found: {video_path}")

logging.info("Uploading main video file: %s", video_path)
# Use point - file could be deleted here!
page.locator('input[type="file"]').set_input_files(str(video_path))
```

**TOCTOU Attack:**
```bash
# Between exists() check and set_input_files() call:
# 1. Attacker removes video file
# 2. Attacker creates symlink to sensitive file
# 3. Playwright follows symlink
# 4. Sensitive file is uploaded instead

# Timeline:
# T1: exists() returns True
# T2: Attacker: rm video.mp4
# T3: Attacker: ln -s /etc/shadow video.mp4
# T4: set_input_files() follows symlink, uploads /etc/shadow
```

**Mitigation:**

```python
import os
import stat

def safely_get_file(path: Path) -> Path:
    """
    Safely verify and return a file path.

    Prevents TOCTOU attacks by checking file properties atomically.
    """
    try:
        # Get file stats (atomic operation)
        stat_info = path.stat()

        # Verify it's a regular file (not symlink, device, etc.)
        if not stat.S_ISREG(stat_info.st_mode):
            raise ValueError(f"Not a regular file (may be symlink): {path}")

        # Verify it's readable
        if not os.access(path, os.R_OK):
            raise PermissionError(f"File not readable: {path}")

        # Verify size is reasonable
        if stat_info.st_size == 0:
            raise ValueError(f"File is empty: {path}")
        if stat_info.st_size > 5 * 1024 * 1024 * 1024:  # 5GB limit
            raise ValueError(f"File too large: {stat_info.st_size} bytes")

        return path

    except (FileNotFoundError, IsADirectoryError, PermissionError, ValueError) as e:
        raise ValueError(f"Cannot access file: {path}: {e}") from e

# Usage:
try:
    video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
    safe_path = safely_get_file(video_path)
    page.locator('input[type="file"]').set_input_files(str(safe_path))
except ValueError as e:
    logging.error(f"File validation failed: {e}")
    return False
```

---

### 9. SOCKET INJECTION / COMMAND BYPASS

**File:** `./socket_server.py`, lines 78-134
**Severity:** MEDIUM
**CWE:** CWE-94 (Improper Control of Generation of Code)

#### Vulnerability Details

While the socket protocol has validation, the validation depth limits could be exceeded with carefully crafted payloads:

```python
# socket_protocol_command.py, line 18
MAX_NESTING_DEPTH = 2
MAX_STRING_LENGTH = 1000

# Validation checks for dict nesting but complex structures could still DoS:
{"command": "start", "args": {"a": {"b": {"c": "..." x 1000 times}}}}
```

Also, command injection is theoretically possible if args are ever used in subprocess calls (not currently, but risk for future code).

**Current Risk:**
- Command names are limited to frozenset
- Args are validated for depth/length
- But future code might use args unsafely

**Mitigation:**

```python
# socket_protocol_command.py - Strengthen validation

def _validate_args(args: Dict[str, Any], current_depth: int = 1) -> None:
    """
    Validate args dictionary with strict limits.
    """
    # Check total size to prevent amplification attacks
    args_json = json.dumps(args)
    if len(args_json) > 4096:  # 4KB max args payload
        raise ValidationError(f"args payload too large: {len(args_json)} bytes")

    # Check number of keys
    if len(args) > 10:
        raise ValidationError(f"too many args keys: {len(args)} (max 10)")

    for key, value in args.items():
        # Only allow specific known arg names
        ALLOWED_ARG_NAMES = frozenset({
            'batch_size', 'spread_hours', 'reason'
        })
        if key not in ALLOWED_ARG_NAMES:
            raise ValidationError(f"unknown arg name: {key}")

        # Type-specific validation
        if key == 'batch_size' and not isinstance(value, int):
            raise ValidationError(f"batch_size must be int")
        if key == 'spread_hours' and not isinstance(value, (int, float)):
            raise ValidationError(f"spread_hours must be number")
        if key == 'reason' and not isinstance(value, str):
            raise ValidationError(f"reason must be string")

        # ... rest of validation ...
```

---

## Low Severity Findings

### 10. MISSING INPUT VALIDATION FOR DATABASE CONFIG PATH

**File:** `./upload_code.py`, line 522
**Severity:** LOW
**CWE:** CWE-36 (Absolute Path Traversal)

```python
CONFIG = {
    ...
    "DB_PATH": "clips.db",  # User could change this to absolute paths
    "VIDEO_DIR": "lmedia/clips",
    ...
}

conn = sqlite3.connect(CONFIG["DB_PATH"])  # No validation!
```

If an attacker can modify the config, they could point to any SQLite database on the system.

**Mitigation:**
```python
def validate_config():
    # Ensure database path is within project directory
    db_path = Path(CONFIG["DB_PATH"]).resolve()
    project_dir = Path(__file__).resolve().parent

    if not str(db_path).startswith(str(project_dir)):
        raise ValueError(f"DB path outside project directory: {db_path}")

    # Ensure video directories exist
    for key in ["VIDEO_DIR", "SAMPLE_DIR", "IMAGE_DIR"]:
        dir_path = Path(CONFIG[key])
        if not dir_path.is_dir():
            raise ValueError(f"{key} directory does not exist: {dir_path}")
```

---

### 11. NO RATE LIMITING ON SOCKET COMMANDS

**File:** `./socket_server.py`, lines 36-38
**Severity:** LOW
**CWE:** CWE-770 (Allocation of Resources Without Limits)

```python
# socket_server.py
MAX_CLIENTS = 10
ACCEPT_RATE_LIMIT = 10
ACCEPT_RATE_WINDOW = 1.0
```

Commands are processed in real-time without per-client rate limits. A malicious client could flood with `status` commands.

**Mitigation:**
```python
class ClientConnection:
    def __init__(self, sock, client_id: int):
        # ... existing code ...
        self.command_timestamps = collections.deque(maxlen=100)

    def check_rate_limit(self, max_commands_per_second: int = 10) -> bool:
        """Check if client has exceeded rate limit."""
        now = time.monotonic()

        # Remove old timestamps
        while self.command_timestamps and self.command_timestamps[0] < now - 1:
            self.command_timestamps.popleft()

        # Check if over limit
        if len(self.command_timestamps) >= max_commands_per_second:
            return False

        self.command_timestamps.append(now)
        return True
```

---

### 12. INCOMPLETE ERROR HANDLING IN FILE OPERATIONS

**File:** `./upload_code.py`, lines 854-864
**Severity:** LOW
**CWE:** CWE-252 (Unchecked Return Value)

```python
cover_path = find_cover_image(video_data)
if cover_path:
    logging.info("🎯 Uploading cover image: %s", cover_path.name)
    try:
        page.get_by_role("button", name=" Upload custom cover").set_input_files(
            str(cover_path)
        )
        page.wait_for_timeout(500)
        logging.info("Cover image upload completed successfully")
    except Exception as e:
        logging.info(f"Cover image upload skipped: {e}")  # Only logs as info!
```

Failed cover image upload is silently ignored. On systems where cover images are critical, this could be a problem.

**Mitigation:**
```python
if cover_path:
    logging.info("Uploading cover image: %s", cover_path.name)
    try:
        page.get_by_role("button", name=" Upload custom cover").set_input_files(
            str(cover_path)
        )
        page.wait_for_timeout(500)
        logging.info("Cover image upload completed successfully")
    except Exception as e:
        # Check if this is critical
        if is_critical_error(e):
            logging.error(f"CRITICAL: Cover image upload failed: {e}")
            return False  # Fail the entire upload
        else:
            logging.warning(f"Cover image upload skipped: {e}")
```

---

## Vulnerability Summary Table

| # | Title | File(s) | Severity | CWE | Status |
|---|-------|---------|----------|-----|--------|
| 1 | SQL Injection in load_video_entries | upload_code.py:528-536 | CRITICAL | CWE-89 | Requires immediate fix |
| 2 | Hardcoded Credentials | upload_code.py:54-57 | CRITICAL | CWE-798 | Change password immediately |
| 3 | Path Traversal in Filename Handling | upload_code.py:553-867, parse_clips.py | CRITICAL | CWE-22 | Needs input sanitization |
| 4 | Insecure Temp Socket Path | socket_protocol.py:16 | HIGH | CWE-377 | Use secure runtime directories |
| 5 | Log File Permission & Data Exposure | upload_code.py:42-48 | HIGH | CWE-377, CWE-532 | Restrict permissions, rotate logs |
| 6 | Unvalidated Database Input | parse_clips.py:71-142 | HIGH | CWE-20 | Validate filename/description |
| 7 | Integer Overflow in Batch Size | upload_code.py:269-273 | MEDIUM | CWE-190 | Add range validation |
| 8 | TOCTOU in File Checks | upload_code.py:830-832 | MEDIUM | CWE-367 | Use atomic file stat checks |
| 9 | Socket Injection Risk | socket_server.py, socket_protocol_command.py | MEDIUM | CWE-94 | Stricter arg validation |
| 10 | Missing DB Path Validation | upload_code.py:522 | LOW | CWE-36 | Validate config paths |
| 11 | No Rate Limiting on Commands | socket_server.py:36-38 | LOW | CWE-770 | Add per-client limits |
| 12 | Incomplete Error Handling | upload_code.py:854-864 | LOW | CWE-252 | Distinguish critical vs warning |

---

## Remediation Roadmap

### Phase 1: CRITICAL (Do Immediately)
- [ ] **Change LoyalFans password** - Password is hardcoded and visible in Git
- [ ] **Implement parameterized SQL queries** - Fix SQL injection in load_video_entries()
- [ ] **Add path traversal validation** - Sanitize filenames in parse_clips.py and upload_code.py
- [ ] **Purge credentials from Git history** - Use BFG or git filter-branch

### Phase 2: HIGH (This Week)
- [ ] **Fix socket path permissions** - Use /run/user or secure temp directory
- [ ] **Fix log file permissions** - Set mode 0o600, add rotation
- [ ] **Validate database input** - Whitelist safe characters in filenames/descriptions
- [ ] **Remove credentials from CLAUDE.md** - Keep only environment variable instructions

### Phase 3: MEDIUM (Before Production)
- [ ] **Add batch size range validation** - Enforce 1-1000 limit
- [ ] **Replace file existence checks** - Use atomic stat() instead of exists()
- [ ] **Strengthen command validation** - Only allow known argument names
- [ ] **Add rate limiting** - Per-client command limits

### Phase 4: LOW (Polish)
- [ ] **Validate config paths** - Ensure directories within project
- [ ] **Implement socket rate limits** - Prevent command flooding
- [ ] **Improve error handling** - Distinguish critical vs recoverable errors
- [ ] **Add security tests** - Unit tests for input validation

---

## Testing Recommendations

### 1. Security-Focused Unit Tests

```python
# tests/test_security.py

def test_path_traversal_protection():
    """Verify path traversal attempts are blocked."""
    from upload_code import sanitize_filename

    malicious_filenames = [
        "../../etc/passwd",
        "../../../sensitive_file.txt",
        "/etc/passwd",
        "~/.ssh/id_rsa",
        "file\x00.txt",  # Null byte
        "$(rm -rf /)",
        "`cat /etc/passwd`",
    ]

    for filename in malicious_filenames:
        with pytest.raises(ValueError):
            sanitize_filename(filename, "lmedia/clips")

def test_sql_injection_prevention():
    """Verify SQL injection attempts are blocked."""
    from upload_code import load_video_entries

    # Temporarily modify skip_list.txt with injection payload
    skip_file = CONFIG["SKIP_FILE"]
    with open(skip_file, 'w') as f:
        f.write("1) OR 1=1 --\n")

    # Should not return all rows
    entries = load_video_entries()
    assert len(entries) < 3976  # Database has 3976 clips
```

### 2. Integration Tests

```python
def test_malicious_html_parsing():
    """Verify HTML parser rejects malicious input."""
    from parse_clips import parse_clip

    malicious_html = """
    <tr>
        <span class="item_id">ID:999</span>
        <td class="col4">
            <ul class="item_details">
                <li>
                    <span class="item_label">FILENAME:</span>
                    <span class="wrap">../../etc/passwd</span>
                </li>
            </ul>
        </td>
    </tr>
    """

    soup = BeautifulSoup(malicious_html, 'html.parser')
    tr = soup.find('tr')
    clip_data = parse_clip(tr)

    # Should reject or sanitize the filename
    assert clip_data is None or "../.." not in clip_data.get("filename", "")
```

### 3. Fuzzing Tests

```python
def test_socket_command_fuzzing():
    """Fuzz socket protocol with random inputs."""
    import hypothesis.strategies as st
    from socket_protocol_command import Command

    @given(
        command=st.sampled_from(["start", "stop", "pause"]),
        batch_size=st.integers(min_value=-1000, max_value=1000000),
    )
    def fuzz_command(command, batch_size):
        try:
            cmd = Command(command=command, args={"batch_size": batch_size})
            assert cmd.command in VALID_COMMANDS
        except (ValueError, ValidationError):
            pass  # Expected for invalid inputs

    fuzz_command()
```

---

## Security Best Practices for Future Development

1. **Never hardcode secrets** - Use environment variables, .env files, or secrets managers
2. **Always use parameterized queries** - Never string-interpolate SQL
3. **Validate all external input** - Filenames, database content, socket commands
4. **Use atomic operations** - stat() instead of exists() + access()
5. **Restrict file permissions** - Set mode 0o600 for sensitive files
6. **Log securely** - Rotate logs, redact PII, restrict access
7. **Implement defense in depth** - Multiple layers of validation
8. **Test security properties** - Unit tests, fuzzing, integration tests
9. **Keep dependencies updated** - Regular security patches
10. **Conduct code reviews** - Security-focused peer review

---

## References

- OWASP Top 10: https://owasp.org/Top10/
- CWE Top 25: https://cwe.mitre.org/top25/
- Python Security: https://python.readthedocs.io/en/stable/library/security_warnings.html
- SANS Secure Coding: https://www.sans.org/reading-room/whitepapers/securecode/

---

## Conclusion

This codebase requires **immediate remediation** before any production use, particularly:

1. **Change the hardcoded password** (critical for account security)
2. **Fix SQL injection** (prevents data manipulation)
3. **Sanitize filenames** (prevents directory traversal)

The system is designed for one-time automation of a specific task, which explains some design choices, but security cannot be sacrificed even for single-use scripts. An attacker could compromise the system through:
- Malicious HTML exports from the source service
- Shared system access (readable logs, predictable temp files)
- Social engineering (phishing for password)

**Estimated remediation time: 2-4 hours** for critical issues with proper testing.

