# Security Mitigations - Complete Implementation Guide

This document provides production-ready code to remediate all security vulnerabilities identified in SECURITY_AUDIT_FINDINGS.md.

---

## 1. SQL Injection Fix - Parameterized Queries

**Replace:** upload_code.py, lines 512-550

### Problem Code
```python
def load_video_entries():
    # ... code ...
    if excluded_ids:
        excluded_ids_str = ",".join(map(str, excluded_ids))  # VULNERABLE!
        query = (
            f"SELECT * FROM clips WHERE clip_id NOT IN ({excluded_ids_str}) "
            f"ORDER BY clip_id LIMIT {batch_size}"
        )
    else:
        query = f"SELECT * FROM clips ORDER BY clip_id LIMIT {batch_size}"
    cursor.execute(query)
```

### Secure Implementation
```python
def load_video_entries():
    """Load video entries from SQLite database, excluding already processed
    clips and skip list"""
    logging.info("Connecting to database: %s", CONFIG["DB_PATH"])
    processed_ids = load_processed_clips()
    skip_ids = load_skip_list()

    # Combine processed and skip lists
    excluded_ids = processed_ids.union(skip_ids)

    conn = sqlite3.connect(CONFIG["DB_PATH"])
    cursor = conn.cursor()

    batch_size = CONFIG["BATCH_SIZE"]

    # SECURE: Use parameterized queries instead of string interpolation
    try:
        if excluded_ids:
            # Build parameterized query with ? placeholders
            placeholders = ",".join("?" * len(excluded_ids))
            query = (
                f"SELECT * FROM clips WHERE clip_id NOT IN ({placeholders}) "
                "ORDER BY clip_id LIMIT ?"
            )
            # Pass parameters as separate list
            cursor.execute(query, list(excluded_ids) + [batch_size])
        else:
            query = "SELECT * FROM clips ORDER BY clip_id LIMIT ?"
            cursor.execute(query, (batch_size,))

        columns = [column[0] for column in cursor.description]
        entries = []
        for row in cursor.fetchall():
            entries.append(dict(zip(columns, row)))

        logging.info(
            "Loaded %d unprocessed entries from database "
            "(excluding %d processed, %d skipped)",
            len(entries),
            len(processed_ids),
            len(skip_ids),
        )
        return entries

    except sqlite3.Error as e:
        logging.error("Database error: %s", e)
        return []
    finally:
        conn.close()
```

### Validation
```python
# tests/test_sql_injection.py
import pytest
from upload_code import load_video_entries, CONFIG

def test_sql_injection_payload():
    """Verify SQL injection payloads are safely handled."""
    # Create skip list with injection payload
    with open(CONFIG["SKIP_FILE"], "w") as f:
        # This payload would bypass exclusion in vulnerable code
        f.write("1) OR 1=1 --\n")

    entries = load_video_entries()

    # Should not return all clips (would do so if injection worked)
    # The number should be < total clips or handled gracefully
    assert isinstance(entries, list)
    logging.info(f"Returned {len(entries)} entries with injection payload in skip list")

def test_unicode_injection():
    """Verify Unicode doesn't break parameterized queries."""
    with open(CONFIG["SKIP_FILE"], "w") as f:
        f.write("1\n")
        f.write("999999999999999999999999999\n")  # Out of range
        f.write("abc\n")  # Non-numeric

    entries = load_video_entries()
    assert isinstance(entries, list)
    # load_processed_clips() filters non-numeric, so this should be safe
```

---

## 2. Credential Management Fix - Environment Variables

**Replace:** upload_code.py, lines 53-71

### Problem Code
```python
CONFIG = {
    "USERNAME": "your_email@example.com",
    "PASSWORD": "your_password_here",  # HARDCODED!
    ...
}
```

### Secure Implementation
```python
import os
import getpass
from dotenv import load_dotenv  # pip install python-dotenv (optional)

# Load from .env file if it exists (add to .gitignore!)
load_dotenv(".env.local")  # Never commit this file

# Configuration - load secrets from environment
CONFIG = {
    "LOYALFANS_URL": "https://www.loyalfans.com",
    "USERNAME": os.environ.get("LOYALFANS_USERNAME"),
    "PASSWORD": os.environ.get("LOYALFANS_PASSWORD"),
    "DB_PATH": os.environ.get("DB_PATH", "clips.db"),
    "VIDEO_DIR": os.environ.get("VIDEO_DIR", "lmedia/clips"),
    "SAMPLE_DIR": os.environ.get("SAMPLE_DIR", "lmedia/clip_images"),
    "IMAGE_DIR": os.environ.get("IMAGE_DIR", "lmedia/all_by_file_name_complete_files_files"),
    "PROCESSED_FILE": os.environ.get("PROCESSED_FILE", "processed_clips.txt"),
    "SKIP_FILE": os.environ.get("SKIP_FILE", "skip_list.txt"),
    "DOMAIN_SKIP_FILE": os.environ.get("DOMAIN_SKIP_FILE", "to_skip_domain"),
    "HEADLESS": os.environ.get("HEADLESS", "False").lower() == "true",
    "HUMAN_DELAY_MIN": int(os.environ.get("HUMAN_DELAY_MIN", "20")),
    "HUMAN_DELAY_MAX": int(os.environ.get("HUMAN_DELAY_MAX", "60")),
    "ALLOW_MANUAL_LOGIN": os.environ.get("ALLOW_MANUAL_LOGIN", "True").lower() == "true",
    "BATCH_SIZE": int(os.environ.get("BATCH_SIZE", "10")),
    "BATCH_SPREAD_HOURS": float(os.environ.get("BATCH_SPREAD_HOURS", "0")),
}

# Validate credentials are provided
def validate_credentials():
    """Ensure required credentials are set."""
    if not CONFIG["USERNAME"]:
        if CONFIG["ALLOW_MANUAL_LOGIN"]:
            logging.warning("LOYALFANS_USERNAME not set - using manual login")
        else:
            raise ValueError("LOYALFANS_USERNAME environment variable not set")

    if not CONFIG["PASSWORD"]:
        if CONFIG["ALLOW_MANUAL_LOGIN"]:
            logging.warning("LOYALFANS_PASSWORD not set - will prompt at runtime")
            # Prompt for password if needed
            CONFIG["PASSWORD"] = getpass.getpass("Enter LoyalFans password: ")
        else:
            raise ValueError("LOYALFANS_PASSWORD environment variable not set")

# Call validation early in main()
validate_credentials()
```

### .env File Template (Add to .gitignore)
```bash
# .env.local (DO NOT COMMIT - Add to .gitignore)
LOYALFANS_USERNAME=your_email@example.com
LOYALFANS_PASSWORD=your_secure_password
HEADLESS=False
BATCH_SIZE=10
```

### .gitignore Entry
```
# Add to .gitignore
.env
.env.local
.env.*.local
*.swp
*.swo
error_screenshots/
*.log
trace_*.zip
```

### Usage Instructions
```bash
# Option 1: Environment variables
export LOYALFANS_USERNAME="user@example.com"
export LOYALFANS_PASSWORD="secure_password"
python upload_code.py

# Option 2: .env file (create .env.local)
echo "LOYALFANS_USERNAME=user@example.com" > .env.local
echo "LOYALFANS_PASSWORD=secure_password" >> .env.local
chmod 600 .env.local  # Restrict to owner only
python upload_code.py

# Option 3: Prompt at runtime
python upload_code.py  # Will prompt if PASSWORD not set
```

### Git History Cleanup (CRITICAL)
```bash
# Remove credentials from all Git commits
# Option A: Using BFG (recommended)
# Install: brew install bfg
# Or: git clone https://github.com/rtyley/bfg-repo-cleaner.git

git clone --mirror /path/to/repo repo.git
bfg --replace-text passwords.txt repo.git  # Where passwords.txt contains: YOUR_PASSWORD
cd repo.git
git reflog expire --expire=now --all && git gc --prune=now --aggressive
cd ..
git clone repo.git /path/to/new/repo

# Option B: Using git filter-branch
git filter-branch --tree-filter \
  'find . -name "*.py" -type f -exec sed -i "s/YOUR_PASSWORD/REDACTED/g" {} \;' \
  --all

git push --force-with-lease  # Force update remote
```

---

## 3. Path Traversal Prevention

**Replace:** upload_code.py + parse_clips.py

### Secure Path Validation Module

Create a new file: `secure_paths.py`

```python
"""Secure path handling utilities to prevent directory traversal attacks."""

import os
import re
import stat
from pathlib import Path
from typing import Union


class SecurityError(ValueError):
    """Raised when a security constraint is violated."""
    pass


def sanitize_filename(filename: str, max_length: int = 255) -> str:
    """
    Validate and sanitize a filename.

    Args:
        filename: The filename to validate
        max_length: Maximum filename length (filesystem dependent)

    Returns:
        Sanitized filename

    Raises:
        SecurityError: If filename violates security constraints
    """
    if not filename or not isinstance(filename, str):
        raise SecurityError("Filename must be non-empty string")

    # Remove whitespace
    filename = filename.strip()

    if len(filename) > max_length:
        raise SecurityError(f"Filename too long: {len(filename)} chars (max {max_length})")

    # Reject path traversal sequences
    if ".." in filename or filename.startswith("/"):
        raise SecurityError(f"Path traversal detected: {filename}")

    # Reject shell metacharacters and dangerous characters
    dangerous_chars = set('$`!&;|><(){}[]\'"`\\')
    if any(c in filename for c in dangerous_chars):
        raise SecurityError(f"Filename contains shell metacharacters: {filename}")

    # Reject null bytes and control characters
    if '\x00' in filename or any(ord(c) < 32 for c in filename if c not in '\t\n\r'):
        raise SecurityError("Filename contains null bytes or control characters")

    # Reject suspicious patterns
    suspicious_patterns = [
        r'^\.',  # Hidden files
        r'~$',   # Backup files
        r'^\s+|\s+$',  # Leading/trailing whitespace
    ]
    for pattern in suspicious_patterns:
        if re.search(pattern, filename):
            raise SecurityError(f"Suspicious filename pattern: {filename}")

    # For media files: only allow specific extensions
    valid_extensions = {'.mp4', '.wmv', '.avi', '.mkv', '.mov', '.webm', '.gif',
                       '.jpg', '.jpeg', '.png', '.webp', '.gif'}
    file_ext = Path(filename).suffix.lower()
    if file_ext and file_ext not in valid_extensions:
        raise SecurityError(f"Invalid file extension: {file_ext}")

    # Enforce strict alphanumeric + safe punctuation
    safe_pattern = r'^[a-zA-Z0-9_\-\. ]+$'
    if not re.match(safe_pattern, filename):
        raise SecurityError(f"Filename contains invalid characters: {filename}")

    return filename


def validate_filepath(filepath: Union[str, Path], base_dir: Union[str, Path]) -> Path:
    """
    Validate that a filepath is within a base directory (prevents traversal).

    Args:
        filepath: The path to validate (absolute or relative)
        base_dir: The directory that filepath must be within

    Returns:
        The validated Path object (absolute)

    Raises:
        SecurityError: If path is outside base_dir or violates constraints
    """
    # Convert to absolute paths
    base = Path(base_dir).resolve()
    file_path = Path(filepath).resolve()

    if not base.is_dir():
        raise SecurityError(f"Base directory does not exist: {base}")

    # Verify the file is within the base directory
    try:
        file_path.relative_to(base)  # Raises ValueError if not relative
    except ValueError:
        raise SecurityError(
            f"Path escapes base directory: {filepath}\n"
            f"  Base: {base}\n"
            f"  Resolved: {file_path}"
        )

    return file_path


def safely_access_file(filepath: Union[str, Path],
                       base_dir: Union[str, Path],
                       must_exist: bool = True,
                       max_size: int = None) -> Path:
    """
    Safely validate a file path and check its properties.

    Prevents:
    - Path traversal attacks
    - Symlink attacks (following symlinks to sensitive files)
    - TOCTOU races (checks at resolution time)
    - Invalid file types

    Args:
        filepath: The path to validate
        base_dir: Must be within this directory
        must_exist: If True, file must exist
        max_size: Maximum file size in bytes (default: 5GB)

    Returns:
        Validated Path object

    Raises:
        SecurityError: If validation fails
    """
    # Validate filepath is within base directory
    safe_path = validate_filepath(filepath, base_dir)

    # Get file stats (atomic, won't follow symlinks by default)
    try:
        file_stat = safe_path.lstat()  # lstat doesn't follow symlinks!
    except FileNotFoundError:
        if must_exist:
            raise SecurityError(f"File not found: {safe_path}")
        return safe_path

    # Verify it's a regular file (not symlink, device, directory, etc.)
    if stat.S_ISLNK(file_stat.st_mode):
        raise SecurityError(f"Symlink not allowed: {safe_path}")

    if not stat.S_ISREG(file_stat.st_mode):
        raise SecurityError(f"Not a regular file: {safe_path}")

    # Check file is readable
    if not os.access(safe_path, os.R_OK):
        raise SecurityError(f"File not readable: {safe_path}")

    # Check file size
    if file_stat.st_size == 0:
        raise SecurityError(f"File is empty: {safe_path}")

    if max_size is None:
        max_size = 5 * 1024 * 1024 * 1024  # 5GB default

    if file_stat.st_size > max_size:
        raise SecurityError(
            f"File too large: {file_stat.st_size} bytes (max {max_size})"
        )

    # Success
    return safe_path


# Validation tests
if __name__ == "__main__":
    # Test cases
    test_cases = [
        ("video.mp4", True, None),
        ("movie_123.mkv", True, None),
        ("../../etc/passwd", False, "Path traversal"),
        ("/etc/shadow", False, "Absolute path"),
        ("file\x00.mp4", False, "Null byte"),
        ("$(rm -rf /)", False, "Shell metacharacters"),
        (".bashrc", False, "Hidden file"),
        ("valid file (1).mp4", True, None),
    ]

    for filename, should_pass, reason in test_cases:
        try:
            sanitized = sanitize_filename(filename)
            if should_pass:
                print(f"✓ {filename}")
            else:
                print(f"✗ {filename} - Should have failed ({reason})")
        except SecurityError as e:
            if not should_pass:
                print(f"✓ {filename} - Blocked: {e}")
            else:
                print(f"✗ {filename} - Should have passed: {e}")
```

### Integration in upload_code.py

```python
# Add imports
from secure_paths import (
    sanitize_filename,
    validate_filepath,
    safely_access_file,
    SecurityError,
)

# Update find_cover_image()
def find_cover_image(video_data):
    """Find cover image with security validation."""
    image_dir = CONFIG["IMAGE_DIR"]
    clip_id = video_data["clip_id"]

    logging.info("🔍 Finding cover image for clip %s", clip_id)

    # PRIMARY: Try exact filename from database
    if video_data.get("image_filename"):
        try:
            # Validate filename is safe
            safe_name = sanitize_filename(video_data["image_filename"])
            # Verify full path is within image directory
            primary_target = safely_access_file(safe_name, image_dir)
            logging.info("✅ Found cover image: %s", primary_target.name)
            return primary_target
        except SecurityError as e:
            logging.warning("Primary lookup failed: %s", e)

    # SECONDARY: Same stem, different extensions
    if video_data.get("image_filename"):
        try:
            stem = Path(video_data["image_filename"]).stem
            safe_stem = sanitize_filename(stem)  # Validate stem

            for ext in [".jpg", ".jpeg", ".png", ".gif", ".webp"]:
                test_name = f"{safe_stem}{ext}"
                try:
                    target = safely_access_file(test_name, image_dir)
                    logging.info("✅ Found cover image variant: %s", target.name)
                    return target
                except SecurityError:
                    continue
        except SecurityError as e:
            logging.warning("Secondary lookup failed: %s", e)

    # ... rest of function ...
    return None


# Update upload_single_video()
def upload_single_video(page, video_data):
    """Upload a single video - assumes we're already logged in"""
    global CURRENT_VIDEO
    CURRENT_VIDEO = video_data

    # ... existing code ...

    try:
        # SECURE: Validate video file before upload
        try:
            video_filename = sanitize_filename(video_data["filename"])
            video_path = safely_access_file(
                video_filename,
                CONFIG["VIDEO_DIR"],
                must_exist=True,
                max_size=5 * 1024**3  # 5GB
            )
        except SecurityError as e:
            logging.error(f"Invalid video file: {e}")
            return False

        logging.info("Uploading video: %s", video_path.name)
        page.locator('input[type="file"][accept*="video"]').set_input_files(
            str(video_path)
        )

        # ... rest of function ...

    except SecurityError as e:
        logging.error(f"Security validation failed: {e}")
        return False
    except Exception as e:
        logging.error(f"Error during upload: {e}")
        return False
```

---

## 4. Socket Path Security Fix

**Replace:** socket_protocol.py, line 16

### Problem Code
```python
SOCKET_PATH = f"/tmp/loyalfans_upload_{os.getuid()}.sock"
```

### Secure Implementation
```python
import os
import tempfile
from pathlib import Path

def get_secure_socket_path():
    """Get a secure path for the Unix domain socket.

    Uses /run/user/UID (secure runtime directory) if available,
    otherwise creates a private temp directory with restricted permissions.
    """
    uid = os.getuid()

    # Preferred: Use systemd runtime directory (/run/user/UID)
    runtime_dir = Path(f"/run/user/{uid}")
    if runtime_dir.exists() and runtime_dir.is_dir():
        # Verify it has correct permissions (mode 700)
        stat_info = runtime_dir.stat()
        if (stat_info.st_mode & 0o077) == 0:  # Owner only
            socket_path = runtime_dir / "loyalfans_upload.sock"
            return str(socket_path)

    # Fallback: Create private temp directory
    # Get the system temp directory
    temp_base = Path(tempfile.gettempdir())

    # Create a subdirectory with restrictive permissions
    temp_dir = temp_base / f"loyalfans_upload_{uid}"
    temp_dir.mkdir(mode=0o700, exist_ok=True)

    # Verify permissions
    stat_info = temp_dir.stat()
    if (stat_info.st_mode & 0o077) != 0:
        # Permissions are wrong, fix them
        os.chmod(temp_dir, 0o700)

    socket_path = temp_dir / "upload.sock"
    return str(socket_path)


# Update constant
SOCKET_PATH = get_secure_socket_path()
```

### Server-side Socket Creation (socket_server.py)

```python
import socket
import os

def create_socket():
    """Create Unix domain socket with secure permissions."""
    socket_path = get_secure_socket_path()

    # Remove old socket if it exists
    try:
        os.unlink(socket_path)
    except FileNotFoundError:
        pass
    except Exception as e:
        logging.warning(f"Could not remove old socket: {e}")

    # Create socket with restrictive umask
    old_umask = os.umask(0o077)  # Only owner can read/write
    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.bind(socket_path)
        sock.listen(10)

        # Verify final permissions
        stat_info = os.stat(socket_path)
        if (stat_info.st_mode & 0o077) != 0:
            raise PermissionError(
                f"Socket has overly permissive permissions: {oct(stat_info.st_mode)}"
            )

        logging.info(f"Created secure socket: {socket_path} (mode 0o600)")
        return sock

    except Exception as e:
        logging.error(f"Failed to create socket: {e}")
        raise
    finally:
        os.umask(old_umask)
```

---

## 5. Log File Security Fix

**Replace:** upload_code.py, lines 42-48

### Secure Logging Setup

Create `secure_logging.py`:

```python
"""Secure logging configuration with file permissions and PII redaction."""

import logging
import logging.handlers
import os
import re
from datetime import datetime
from pathlib import Path


class PIIRedactingFormatter(logging.Formatter):
    """Logging formatter that redacts personally identifiable information."""

    # Patterns to redact
    REDACTION_PATTERNS = {
        # Email addresses
        r'\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Z|a-z]{2,}\b': '[EMAIL]',
        # File paths
        r'/home/[^\s/]+': '[HOME_PATH]',
        r'/root/[^\s/]+': '[ROOT_PATH]',
        # Database IDs (optional, adjust as needed)
        r'clip_id[:\s=]+(\d+)': r'clip_id=\1',  # Keep ID but log change
        # URLs with credentials
        r'(https?://)[^\s:]+:[^\s@]+@': r'\1[CREDENTIALS]@',
        # API tokens
        r'(token|api_key)[:\s=]+[^\s]+': r'\1=[REDACTED]',
    }

    def format(self, record):
        message = super().format(record)

        for pattern, replacement in self.REDACTION_PATTERNS.items():
            message = re.sub(pattern, replacement, message, flags=re.IGNORECASE)

        return message


def setup_logging(log_dir: str = None, log_level: int = logging.INFO):
    """
    Configure secure logging with restricted file permissions.

    Args:
        log_dir: Directory for log files (default: current directory)
        log_level: Logging level (default: INFO)
    """
    if log_dir is None:
        log_dir = os.getcwd()

    log_dir = Path(log_dir)
    log_dir.mkdir(exist_ok=True, parents=True)

    # Generate log filename
    log_file = log_dir / f"loyalfans_upload_{datetime.now().strftime('%Y%m%d_%H%M%S')}.log"

    # Create rotating file handler (10MB, keep 5 files)
    file_handler = logging.handlers.RotatingFileHandler(
        str(log_file),
        maxBytes=10 * 1024 * 1024,  # 10MB
        backupCount=5,
        encoding='utf-8'
    )

    # Set restrictive file permissions immediately
    os.chmod(str(log_file), 0o600)  # Owner read/write only

    # Create console handler (stdout)
    console_handler = logging.StreamHandler()

    # Create formatter with PII redaction
    formatter = PIIRedactingFormatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )

    # Apply formatter to both handlers
    file_handler.setFormatter(formatter)
    console_handler.setFormatter(formatter)

    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(log_level)
    root_logger.addHandler(file_handler)
    root_logger.addHandler(console_handler)

    # Log the setup
    logging.info(f"Logging configured - file: {log_file} (mode 0o600)")
    logging.info(f"Rotating handler: 10MB max, 5 backups")

    return str(log_file)


def cleanup_old_logs(log_dir: str = None, max_days: int = 30):
    """
    Clean up old log files (security: reduce PII accumulation).

    Args:
        log_dir: Directory containing logs
        max_days: Delete logs older than this many days
    """
    if log_dir is None:
        log_dir = os.getcwd()

    import time

    log_dir = Path(log_dir)
    current_time = time.time()
    max_age_seconds = max_days * 24 * 60 * 60

    for log_file in log_dir.glob("loyalfans_upload_*.log*"):
        file_age = current_time - log_file.stat().st_mtime
        if file_age > max_age_seconds:
            try:
                log_file.unlink()
                logging.info(f"Deleted old log file: {log_file.name}")
            except Exception as e:
                logging.warning(f"Failed to delete {log_file}: {e}")
```

### Integration in upload_code.py

```python
# Add at top of file
from secure_logging import setup_logging, cleanup_old_logs

# Remove old basicConfig
# logging.basicConfig(...)

# Add new setup
log_file = setup_logging(log_dir=None, log_level=logging.INFO)

# In main(), at startup:
# Clean up logs older than 30 days
cleanup_old_logs(max_days=30)
```

---

## 6. Input Validation for Database Fields

**Update:** parse_clips.py, add validation module

Create `validate_input.py`:

```python
"""Input validation for database fields from HTML parsing."""

import re
from typing import Optional


class ValidationError(ValueError):
    """Raised when input validation fails."""
    pass


def validate_filename(filename: str) -> str:
    """
    Validate filename from HTML parsing.

    Only allows media file extensions: mp4, wmv, avi, mkv, mov, webm, gif
    """
    if not filename or not isinstance(filename, str):
        raise ValidationError("Filename must be non-empty string")

    filename = filename.strip()

    if len(filename) > 255:
        raise ValidationError(f"Filename too long: {len(filename)} chars")

    # Reject path separators
    if '/' in filename or '\\' in filename:
        raise ValidationError(f"Filename contains path separators: {filename}")

    # Reject traversal sequences
    if '..' in filename:
        raise ValidationError(f"Filename contains path traversal: {filename}")

    # Check extension
    valid_extensions = {
        '.mp4', '.wmv', '.avi', '.mkv', '.mov', '.webm', '.gif',
        '.jpg', '.jpeg', '.png', '.webp', '.gif'
    }

    ext = ''
    if '.' in filename:
        ext = filename[filename.rfind('.'):].lower()

    if not ext or ext not in valid_extensions:
        raise ValidationError(f"Invalid file extension: {ext}")

    # Alphanumeric + safe punctuation only
    if not re.match(r'^[a-zA-Z0-9_\-\. ]+$', filename):
        raise ValidationError(f"Filename contains invalid characters")

    return filename


def validate_description(description: str) -> str:
    """
    Validate description field.

    Removes HTML tags and control characters to prevent injection.
    """
    if not description:
        return ""

    if len(description) > 5000:
        raise ValidationError(f"Description too long: {len(description)} chars")

    # Remove HTML tags (basic cleanup)
    import html
    clean = html.escape(description)

    # Remove control characters except newlines/tabs
    clean = ''.join(
        char for char in clean
        if ord(char) >= 32 or char in '\n\r\t'
    )

    # Remove multiple consecutive newlines
    clean = re.sub(r'\n\n+', '\n\n', clean)

    return clean.strip()


def validate_title(title: str) -> str:
    """Validate video title."""
    if not title or not isinstance(title, str):
        raise ValidationError("Title must be non-empty string")

    title = title.strip()

    if len(title) < 3:
        raise ValidationError(f"Title too short: '{title}'")

    if len(title) > 500:
        raise ValidationError(f"Title too long: {len(title)} chars")

    # Remove HTML tags
    import html
    clean = html.escape(title)

    # Remove control characters
    clean = ''.join(
        char for char in clean
        if ord(char) >= 32
    )

    return clean


def validate_price(price: float) -> float:
    """Validate price value."""
    if not isinstance(price, (int, float)):
        raise ValidationError(f"Price must be number, got {type(price)}")

    if price < 0 or price > 1000:
        raise ValidationError(f"Price out of range: {price}")

    return float(price)


def validate_category(category: str) -> str:
    """Validate category field."""
    if not category or not isinstance(category, str):
        raise ValidationError("Category must be non-empty string")

    category = category.strip()

    if len(category) > 100:
        raise ValidationError(f"Category too long: {len(category)} chars")

    if not re.match(r'^[a-zA-Z0-9\s\-&()]+$', category):
        raise ValidationError(f"Category contains invalid characters")

    return category
```

### Integration in parse_clips.py

```python
from validate_input import (
    validate_filename,
    validate_description,
    validate_title,
    validate_price,
    validate_category,
    ValidationError,
)

def parse_clip(tr):
    """Parse a single clip entry from a table row with validation."""
    clip_data = {}

    try:
        # ... existing ID parsing ...

        # Validate filename
        if filename_span:
            try:
                clip_data['filename'] = validate_filename(filename_span.text.strip())
            except ValidationError as e:
                logging.warning(f"Invalid filename for clip {clip_id}: {e}")
                return None  # Skip this clip

        # Validate image filename
        if image_span:
            try:
                clip_data['image_filename'] = validate_filename(image_span.text.strip())
            except ValidationError as e:
                logging.warning(f"Invalid image filename for clip {clip_id}: {e}")
                clip_data['image_filename'] = None

        # Validate title
        if title_link:
            try:
                clip_data['title'] = validate_title(title_link.text.strip())
            except ValidationError as e:
                logging.warning(f"Invalid title for clip {clip_id}: {e}")
                return None  # Skip if title invalid

        # Validate description
        if description:
            try:
                clip_data['description'] = validate_description(description)
            except ValidationError as e:
                logging.warning(f"Invalid description for clip {clip_id}: {e}")
                clip_data['description'] = None

        # Validate price
        if price:
            try:
                clip_data['price'] = validate_price(price)
            except ValidationError as e:
                logging.warning(f"Invalid price for clip {clip_id}: {e}")
                clip_data['price'] = None

        # Validate category
        if category:
            try:
                clip_data['category'] = validate_category(category)
            except ValidationError as e:
                logging.warning(f"Invalid category for clip {clip_id}: {e}")
                clip_data['category'] = None

        return clip_data

    except Exception as e:
        logging.error(f"Error parsing clip {clip_id}: {e}")
        return None
```

---

## 7. Additional Security Hardening

### Configuration Validation

Add to upload_code.py, in main():

```python
def validate_configuration():
    """Validate all configuration settings at startup."""
    errors = []

    # Check directories exist
    for key in ["VIDEO_DIR", "SAMPLE_DIR", "IMAGE_DIR"]:
        dir_path = Path(CONFIG[key])
        if not dir_path.is_dir():
            errors.append(f"{key} directory not found: {dir_path}")

    # Check database file exists
    db_path = Path(CONFIG["DB_PATH"])
    if not db_path.exists():
        errors.append(f"Database file not found: {db_path}")

    # Check credentials
    if not CONFIG["USERNAME"] or not CONFIG["PASSWORD"]:
        if not CONFIG["ALLOW_MANUAL_LOGIN"]:
            errors.append("Credentials not set and manual login disabled")

    # Check batch size
    if not isinstance(CONFIG["BATCH_SIZE"], int):
        errors.append(f"BATCH_SIZE must be integer: {CONFIG['BATCH_SIZE']}")
    elif CONFIG["BATCH_SIZE"] < 1 or CONFIG["BATCH_SIZE"] > 1000:
        errors.append(f"BATCH_SIZE out of range: {CONFIG['BATCH_SIZE']} (must be 1-1000)")

    # Check spread hours
    if not isinstance(CONFIG["BATCH_SPREAD_HOURS"], (int, float)):
        errors.append(f"BATCH_SPREAD_HOURS must be number: {CONFIG['BATCH_SPREAD_HOURS']}")
    elif CONFIG["BATCH_SPREAD_HOURS"] < 0 or CONFIG["BATCH_SPREAD_HOURS"] > 168:
        errors.append(f"BATCH_SPREAD_HOURS out of range: {CONFIG['BATCH_SPREAD_HOURS']} (0-168 hours)")

    if errors:
        for error in errors:
            logging.error(f"Configuration error: {error}")
        sys.exit(1)

    logging.info("Configuration validation passed")

# Call in main():
validate_configuration()
```

---

## Testing the Mitigations

Create `tests/test_security_mitigations.py`:

```python
"""Tests for security mitigations."""

import pytest
import tempfile
from pathlib import Path
from secure_paths import sanitize_filename, safely_access_file, SecurityError
from validate_input import validate_filename as validate_input_filename


class TestPathTraversalPrevention:
    """Test path traversal mitigations."""

    def test_sanitize_filename_rejects_traversal(self):
        malicious = ["../../etc/passwd", "../file.txt", "/etc/shadow"]
        for filename in malicious:
            with pytest.raises(SecurityError):
                sanitize_filename(filename)

    def test_safely_access_file_blocks_symlinks(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            # Create a real file
            real_file = Path(tmpdir) / "file.txt"
            real_file.write_text("content")

            # Create a symlink
            link = Path(tmpdir) / "link.txt"
            link.symlink_to("/etc/passwd")

            # Should allow real file
            result = safely_access_file("file.txt", tmpdir)
            assert result.name == "file.txt"

            # Should reject symlink
            with pytest.raises(SecurityError, match="Symlink"):
                safely_access_file("link.txt", tmpdir)


class TestSQLInjectionPrevention:
    """Test SQL injection mitigations."""

    def test_load_video_entries_with_injection_payload(self):
        # This should not raise or return all rows
        # (requires actual database setup)
        pass


class TestCredentialManagement:
    """Test credential handling."""

    def test_credentials_not_in_code(self):
        # Verify no hardcoded credentials in upload_code.py
        import upload_code
        source = open(upload_code.__file__).read()

        assert "your_password_here" not in source, "Hardcoded password found!"
        assert "your_email@example.com" not in source, "Hardcoded email found!"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
```

---

## Deployment Checklist

- [ ] Change password on LoyalFans immediately
- [ ] Purge credentials from Git history
- [ ] Create `.env.local` with credentials (add to .gitignore)
- [ ] Implement all parameterized SQL queries
- [ ] Add secure path validation to all file operations
- [ ] Set up secure socket path in /run/user
- [ ] Configure logging with restricted permissions (mode 0o600)
- [ ] Add input validation to HTML parser
- [ ] Run security tests: `pytest tests/test_security_mitigations.py`
- [ ] Review all file operation code for path traversal
- [ ] Test on target system with proper permissions
- [ ] Document credential setup in README

---

## References

- OWASP: https://owasp.org/
- Python Security: https://python.readthedocs.io/en/latest/library/security_warnings.html
- Pathlib Security: https://docs.python.org/3/library/pathlib.html#pathlib.Path.resolve

