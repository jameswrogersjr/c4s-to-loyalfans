# Adversarial Review: Cache Implementation Vulnerabilities

**Focus:** Attacking cache logic to find weaknesses before implementation

**Threat Model:** Malicious local user with filesystem access OR corrupted cache state from crashes

---

## Critical Issues (MUST FIX)

### 1. TOCTOU Race: Cache Validation → Use

**Attack Vector:**
```
Thread A: Validates cache (hash matches, file exists)
Thread B: Deletes source file
Thread A: Uses cache file
          ↑ Can still succeed, BUT if cache validation includes
            "source file must exist", this violates precondition
```

**Current Design Weakness:**
```python
# Validator checks source exists
if not Path(source_path).exists():
    return (False, "Source file deleted")

# Then later, cache is used WITHOUT re-checking source
cache_file = retrieve_cache(clip_id)
```

**Exploit:**
1. Start uploading clip 1000 times concurrently
2. Each thread validates cache
3. After validation, delete source file
4. Threads use cache, unaware source is gone
5. If later code checks "source must exist", crash

**Fix:**
- Cache validation should be **stateless check only**
- Don't make decisions based on source file existence
- Source existence is upload concern, not cache concern
- Separate "cache integrity" from "source availability"

```python
def is_cache_valid(self, clip_id, processing_params):
    """
    Returns (is_valid, reason).
    ONLY checks cache itself, not source file.
    """
    db_entry = self.db.query("SELECT * FROM preview_cache WHERE clip_id = ?", [clip_id])
    if not db_entry:
        return (False, "Cache entry not found")

    # Check CACHE FILE, not source
    cache_path = Path(db_entry['cache_file'])
    if not cache_path.exists():
        self.invalidate_cache_entry(clip_id)
        return (False, "Cache file missing")

    # Check CACHE FILE is readable
    try:
        if cache_path.stat().st_size == 0:
            return (False, "Cache file is empty")
        # Verify magic bytes
        with open(cache_path, 'rb') as f:
            header = f.read(12)
        if not self.verify_magic_bytes(header, db_entry['format']):
            return (False, "Cache file corrupted (bad magic)")
        return (True, "Cache valid")
    except Exception as e:
        return (False, f"Cache file unreadable: {e}")
```

---

### 2. Hash Collision Exploitation

**Attack Vector:**
Attacker crafts TWO different videos with identical SHA256 hash (theoretically impossible but...).

**Practical Exploit:**
1. Two different source files (video A: 500 MB, video B: 100 MB)
2. Attacker truncates A to 100 MB, modifies 1 byte
3. By extreme coincidence (1 in 2^256), they hash the same
4. Uploading B would use A's cache
5. Wrong video gets uploaded

**Likelihood:** ~0 (cryptographically secure)

**Fix:**
- Accept SHA256 is sufficient for deduplication
- If paranoid: dual-hash (SHA256 + BLAKE3)
- Log hash every time for audit trail

**Recommendation:** Not worth extra complexity for this project. SHA256 is good enough.

---

### 3. Symlink Attack: Attacker Points Symlink to Root

**Attack Vector:**
```
lmedia/.cache/previews/by_id/12345/preview.mp4 → /root/secret.txt (symlink)
```

When code does:
```python
cache_file = Path(".cache/previews/by_id/12345/preview.mp4")
with open(cache_file) as f:
    data = f.read()  # Reads /root/secret.txt!
```

**Exploit:**
1. Create symlink pointing to sensitive file
2. Code thinks it's reading a video file
3. Actually leaks /etc/passwd or config files

**Fix:**

```python
def safely_open_cache(cache_path):
    """
    Open cache file safely, rejecting symlinks to other dirs.
    """
    # Resolve symlink to real path
    real_path = cache_path.resolve()

    # Check that real path is still within cache directory
    cache_root = Path(".cache/previews").resolve()
    if not real_path.is_relative_to(cache_root):
        raise SecurityError(
            f"Symlink escape detected: {cache_path} → {real_path} "
            f"(not under {cache_root})"
        )

    # Check path is not world-writable
    if real_path.stat().st_mode & 0o002:
        raise SecurityError(f"Cache file is world-writable: {real_path}")

    return open(real_path, 'rb')
```

---

### 4. Race: Concurrent Writes to Same Cache

**Attack Vector:**
```
Process A: ffmpeg writing clip 1000's preview
Process B: Also processing clip 1000
           ↓ Both write to same file
           File corruption, partially written data
```

**Exploit:**
1. Start 10 uploads in parallel
2. Two hit cache miss for same clip simultaneously
3. Both call `write_preview_atomically()`
4. Both write to `.tmp` file
5. Both `rename()` (last one wins, overwrites)
6. File is corrupted from concurrent writes

**Current Design Weakness:**
No file locking! Atomic rename doesn't prevent concurrent writers to temp file.

**Fix:**

```python
import fcntl
import os

def write_preview_atomically_with_locking(clip_id, video_processor):
    """
    Write cache file with filesystem locking.
    """
    cache_dir = Path(f".cache/previews/by_id/{clip_id}")
    cache_dir.mkdir(parents=True, exist_ok=True)

    lock_file = cache_dir / "preview.lock"
    temp_file = cache_dir / "preview.mp4.tmp"
    final_file = cache_dir / "preview.mp4"

    # Exclusive lock - only one process can hold it
    with open(lock_file, 'w') as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            # Re-check cache exists (another process may have written it)
            if final_file.exists():
                logging.info(f"Cache created by another process for clip {clip_id}")
                return final_file

            # Now safe to write (we hold exclusive lock)
            temp_file.unlink(missing_ok=True)
            video_processor.process(temp_file)

            # Atomic rename
            temp_file.rename(final_file)
            logging.info(f"Cache write successful for clip {clip_id}")
            return final_file

        except Exception as e:
            temp_file.unlink(missing_ok=True)
            logging.error(f"Cache write failed for clip {clip_id}: {e}")
            raise
        finally:
            # Lock released when context exits
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
```

---

### 5. Parameter Hash Collision: Different Params Same Hash

**Attack Vector:**
Two different processing parameters hash to same value:
- Params A: `{"duration": 80, "format": "mp4", "bitrate": "2000k"}`
- Params B: `{"bitrate": "2000k", "format": "mp4", "duration": 80}`  (JSON key order)

If not careful with JSON serialization, these might hash differently BUT be treated as same.

**Fix:**

```python
def compute_param_hash(params):
    """
    Hash parameters consistently.
    - Sort keys alphabetically
    - Convert to canonical JSON
    - Use deterministic encoder
    """
    import json
    canonical = json.dumps(params, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
    return hashlib.sha256(canonical.encode()).hexdigest()

def is_params_equal(params1, params2):
    """
    Params are equal if their canonical hashes match.
    """
    return compute_param_hash(params1) == compute_param_hash(params2)
```

---

## High Severity Issues (SHOULD FIX)

### 6. Unbound Buffer: Missing Cleanup on Error

**Problem:**
If video processing fails midway:
```python
try:
    with open(temp_file, 'wb') as f:
        processor.write_frames(f)  # Crashes halfway
except Exception:
    temp_file.unlink()  # ✓ Cleaned up
```

But what if:
```python
temp_file = cache_dir / "preview.mp4.tmp"
processor.write_to_temp_file(temp_file)  # No exception, but incomplete
```

**Exploit:**
1. Process crashes/OOM during encoding
2. Temp file is left incomplete (e.g., 500 MB of 1000 MB)
3. Next run doesn't delete it (doesn't know it's incomplete)
4. Disk fills up with incomplete cache files

**Fix:**

```python
def cleanup_stale_temp_files(max_age_hours=24):
    """
    Remove temp files older than max_age (likely abandoned).
    """
    cache_dir = Path(".cache/previews")
    now = time.time()
    cutoff = now - (max_age_hours * 3600)

    for temp_file in cache_dir.glob("**/preview.mp4.tmp"):
        mtime = temp_file.stat().st_mtime
        if mtime < cutoff:
            logging.warning(
                f"Removing stale temp file: {temp_file} "
                f"(age: {(now - mtime) / 3600:.1f} hours)"
            )
            temp_file.unlink()
```

Call at startup:
```python
def main():
    cleanup_stale_temp_files()
    # ... rest of upload code
```

---

### 7. Directory Traversal: Attacker Controls Cache Path

**Attack Vector:**
```python
clip_id = get_user_input()  # "../../etc/passwd"
cache_dir = Path(f".cache/previews/by_id/{clip_id}")
```

Attacker provides `clip_id = "../../../etc"` and can write to `/etc`.

**Fix:**

```python
def validate_clip_id(clip_id):
    """
    Clip ID must be integer only.
    """
    try:
        clip_id_int = int(clip_id)
        if clip_id_int < 1 or clip_id_int > 9999999:
            raise ValueError("Clip ID out of valid range")
        return clip_id_int
    except (ValueError, TypeError):
        raise ValueError(f"Invalid clip ID: {clip_id}")

# Use validated ID
clip_id = validate_clip_id(video_data["clip_id"])
cache_dir = Path(f".cache/previews/by_id/{clip_id}")
```

---

### 8. Partial Deduplication Failure

**Problem:**
Deduplication code assumes symlink is perfect:
```python
symlink_path.symlink_to(canonical_path)  # What if this fails?
```

If symlink creation fails, clip_id directory exists but is empty. Next time:
- Validation sees directory exists
- But cache file missing
- Invalidates entry
- Tries to reprocess

**Exploit:**
1. Fill disk before symlink can be created
2. Symlink creation fails
3. Code falls back to reprocessing (wastes cycles)
4. Cache system becomes ineffective

**Fix:**

```python
def safe_create_symlink(source, target):
    """
    Create symlink with validation.
    """
    try:
        # Check source exists and is readable
        if not source.exists():
            raise FileNotFoundError(f"Source does not exist: {source}")

        # Try to create symlink
        target.parent.mkdir(parents=True, exist_ok=True)
        target.symlink_to(source)

        # Verify symlink works
        with open(target, 'rb') as f:
            f.read(1)  # Try to read first byte

        logging.info(f"Symlink created: {target} → {source}")
        return True

    except Exception as e:
        logging.error(f"Symlink creation failed: {e}")
        target.unlink(missing_ok=True)  # Clean up partial symlink
        raise
```

---

### 9. Cache Invalidation Too Aggressive

**Problem:**
Every parameter change invalidates cache:
```python
if stored_params != processing_params:
    invalidate()  # Delete everything!
```

If you change duration from 80s to 75s, all 3,976 clips are invalidated.

**Better Approach:**
```python
def should_invalidate(old_params, new_params):
    """
    Only invalidate if critical params changed.
    Allow minor tweaks to non-critical params.
    """
    critical = ["duration", "format", "codec", "bitrate"]
    for key in critical:
        if old_params.get(key) != new_params.get(key):
            return True  # Critical param changed, invalidate
    return False  # Minor changes only, keep cache
```

---

### 10. No Concurrent Access Limit

**Problem:**
Multiple upload threads all trying to validate/compute hashes simultaneously:
```
Thread 1: read source file to compute hash (opens in 'rb' mode)
Thread 2: delete source file
Thread 3: write source file (replace with different video)
Thread 1: hash computation reads garbage
```

**Fix:**

```python
def get_source_hash_safely(source_path):
    """
    Compute source hash with read lock.
    """
    # Open in read mode (multiple readers OK, writers blocked)
    with open(source_path, 'rb') as f:
        # Try to get a shared (read) lock
        try:
            fcntl.flock(f.fileno(), fcntl.LOCK_SH)  # Non-blocking would be better
        except IOError:
            # Can't get lock, source is being modified
            raise RuntimeError(f"Source file is locked: {source_path}")

        try:
            return hashlib.sha256(f.read()).hexdigest()
        finally:
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
```

---

## Medium Severity Issues (NICE TO FIX)

### 11. No Audit Trail for Cache Operations

**Problem:**
If cache silently corrupts, no way to debug:
- Who accessed it?
- When did it become corrupted?
- Was it ever valid?

**Solution:**

```python
def log_cache_operation(operation, clip_id, status, details=None):
    """
    Log cache operations for audit trail.
    """
    audit_log = Path(".cache/audit.log")
    timestamp = datetime.now().isoformat()

    entry = {
        "timestamp": timestamp,
        "operation": operation,  # "read", "write", "validate", "evict"
        "clip_id": clip_id,
        "status": status,  # "success", "failed", "partial"
        "details": details or {}
    }

    import json
    with open(audit_log, 'a') as f:
        f.write(json.dumps(entry) + "\n")
```

---

### 12. No Cache Versioning

**Problem:**
If cache schema changes (add new field, change hash algorithm), old cache is orphaned:
```
Old cache entry: {source_hash: "abc123", cache_file: ".../preview.mp4"}
New schema: {source_hash: "abc123", param_hash: "def456", cache_file: "..."}
                                    ↑ MISSING!
```

**Fix:**

```sql
ALTER TABLE preview_cache ADD COLUMN schema_version INTEGER DEFAULT 1;
```

```python
CACHE_SCHEMA_VERSION = 2

def migrate_cache_entry(entry):
    """
    Migrate cache entry to new schema version.
    """
    if entry['schema_version'] < CACHE_SCHEMA_VERSION:
        logging.info(f"Migrating cache for clip {entry['clip_id']}")
        # Re-compute missing fields
        entry['param_hash'] = compute_param_hash(entry['processing_params'])
        entry['schema_version'] = CACHE_SCHEMA_VERSION
        self.db.update_cache_entry(entry)
```

---

## Detection & Monitoring

### Cache Poisoning Detection

```python
def detect_cache_poisoning():
    """
    Detect anomalies suggesting cache poisoning:
    - Sudden increase in evictions
    - Many failed validations
    - Many corruptions
    """
    metrics = self.get_metrics()

    if metrics['corruptions_per_hour'] > 5:
        logging.critical(
            f"HIGH CORRUPTION RATE: {metrics['corruptions_per_hour']} "
            f"corruptions/hour - possible disk issue or attack"
        )
        # Option 1: Flush entire cache
        # Option 2: Alert admin
        # Option 3: Disable caching temporarily

    if metrics['invalidations_per_hour'] > 10:
        logging.warning(
            f"HIGH INVALIDATION RATE: {metrics['invalidations_per_hour']} "
            f"invalidations/hour - possibly expected if params changed"
        )
```

---

## Recommendations

### Must Implement
1. ✓ File locking for concurrent writes (CRITICAL)
2. ✓ Validate clip_id to prevent directory traversal (CRITICAL)
3. ✓ Check symlink escape attacks (HIGH)
4. ✓ Separate cache validation from source existence (CRITICAL)
5. ✓ Cleanup stale temp files (HIGH)

### Should Implement
6. Audit trail for cache operations
7. Schema versioning for migrations
8. Concurrent access limits on source files
9. Cache poisoning detection

### Nice to Have
10. Dual-hash (SHA256 + BLAKE3) for paranoia
11. Per-clip cache access logging
12. Cache coherency verification

### Not Worth It
- Defending against SHA256 collisions (cryptographically impossible)
- Defending against disk bit-flips (use proper RAID)

---

## Test Cases to Add

```python
def test_cache_symlink_escape():
    """Attacker creates symlink pointing outside cache dir."""
    # Create symlink to /etc/passwd
    # Try to open it
    # Should raise SecurityError, not leak file

def test_concurrent_writes_same_cache():
    """Two threads write to same clip simultaneously."""
    # Both call write_preview_atomically()
    # File should not be corrupted
    # One should win, other should detect file already exists

def test_temp_file_cleanup():
    """Stale temp files are cleaned up."""
    # Create temp file with old mtime
    # Call cleanup_stale_temp_files()
    # Should be deleted

def test_cache_invalidation_critical_params():
    """Only critical params invalidate cache."""
    # Change minor param (like timeout)
    # Cache should remain valid
    # Change critical param (like duration)
    # Cache should be invalidated

def test_symlink_source_deleted():
    """Symlink target is deleted, symlink becomes orphaned."""
    # Create symlink → source
    # Delete source
    # Try to use cache
    # Should detect and cleanup

def test_directory_traversal_clip_id():
    """Attacker provides clip_id='../../etc/passwd'."""
    # Should reject with ValueError
    # Should not create/access files outside cache dir
```

---

## Conclusion

The proposed caching strategy is **solid** but needs careful implementation around:
1. **Concurrency** - Use file locking
2. **Path safety** - Validate all user inputs
3. **Symlink safety** - Reject escapes
4. **Crash recovery** - Clean up temp files

With these protections, the cache system can safely handle 3,976+ clips without corruption or security issues.

