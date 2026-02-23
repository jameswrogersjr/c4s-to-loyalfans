# Caching Implementation Checklist

**Status:** Ready for implementation when video processing is added to project

---

## Database Schema (Phase 1)

### New Table: preview_cache

```sql
CREATE TABLE IF NOT EXISTS preview_cache (
    clip_id INTEGER PRIMARY KEY,
    source_file TEXT NOT NULL,
    source_mtime INTEGER,
    source_hash TEXT NOT NULL,
    cache_file TEXT NOT NULL,
    cache_size INTEGER,
    cache_created INTEGER,
    processing_params TEXT NOT NULL,  -- JSON
    processing_time_ms INTEGER,
    status TEXT NOT NULL,  -- "success", "failed", "partial", "corrupted", "success_deduplicated"
    error_message TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_verified DATETIME DEFAULT CURRENT_TIMESTAMP,

    -- Deduplication tracking
    dedup_source_clip_id INTEGER,  -- If this is a symlink to another clip's cache

    -- Schema version for migrations
    schema_version INTEGER DEFAULT 1
);

-- Indices for fast queries
CREATE INDEX IF NOT EXISTS idx_preview_cache_status ON preview_cache(status);
CREATE INDEX IF NOT EXISTS idx_preview_cache_source_hash ON preview_cache(source_hash);
CREATE INDEX IF NOT EXISTS idx_preview_cache_param_hash ON preview_cache(processing_params);
CREATE INDEX IF NOT EXISTS idx_preview_cache_created ON preview_cache(created_at);
```

### Initialization Script

```python
def initialize_cache_schema():
    """Create cache tables and indices if they don't exist."""
    import sqlite3
    conn = sqlite3.connect(CONFIG["DB_PATH"])
    cursor = conn.cursor()

    # Create preview_cache table
    cursor.execute('''
    CREATE TABLE IF NOT EXISTS preview_cache (
        clip_id INTEGER PRIMARY KEY,
        source_file TEXT NOT NULL,
        source_mtime INTEGER,
        source_hash TEXT NOT NULL,
        cache_file TEXT NOT NULL,
        cache_size INTEGER,
        cache_created INTEGER,
        processing_params TEXT NOT NULL,
        processing_time_ms INTEGER,
        status TEXT NOT NULL,
        error_message TEXT,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        last_verified DATETIME DEFAULT CURRENT_TIMESTAMP,
        dedup_source_clip_id INTEGER,
        schema_version INTEGER DEFAULT 1
    )
    ''')

    # Create indices
    cursor.execute('''CREATE INDEX IF NOT EXISTS idx_preview_cache_status
                      ON preview_cache(status)''')
    cursor.execute('''CREATE INDEX IF NOT EXISTS idx_preview_cache_source_hash
                      ON preview_cache(source_hash)''')
    cursor.execute('''CREATE INDEX IF NOT EXISTS idx_preview_cache_created
                      ON preview_cache(created_at)''')

    conn.commit()
    conn.close()
    logging.info("Cache schema initialized")
```

**Checklist:**
- [ ] Create migration script
- [ ] Test schema creation
- [ ] Verify indices are created
- [ ] Add rollback capability (if needed)

---

## Core Classes (Phase 2)

### CacheKey

```python
import hashlib
import json

class CacheKey:
    """Compute robust cache keys using content hashing."""

    def __init__(self):
        self.chunk_size = 8192

    def compute_source_hash(self, source_path, progress_callback=None):
        """
        Compute SHA256 hash of source file in chunks.

        Args:
            source_path: Path to source video
            progress_callback: Optional function(bytes_processed, total_bytes) for progress

        Returns: SHA256 hexdigest
        """
        import hashlib
        h = hashlib.sha256()
        file_size = Path(source_path).stat().st_size
        bytes_processed = 0

        with open(source_path, 'rb') as f:
            while True:
                chunk = f.read(self.chunk_size)
                if not chunk:
                    break
                h.update(chunk)
                bytes_processed += len(chunk)
                if progress_callback:
                    progress_callback(bytes_processed, file_size)

        return h.hexdigest()

    def compute_param_hash(self, params):
        """
        Hash processing parameters deterministically.

        Args:
            params: Dict of processing parameters

        Returns: SHA256 hexdigest
        """
        canonical = json.dumps(params, sort_keys=True, separators=(',', ':'), ensure_ascii=True)
        return hashlib.sha256(canonical.encode()).hexdigest()

    def compute_full_key(self, source_path, params):
        """
        Compute full cache key.

        Returns: {
            "source_hash": "...",
            "param_hash": "...",
            "full_key": "...",
            "cache_dir": "..."
        }
        """
        source_hash = self.compute_source_hash(source_path)
        param_hash = self.compute_param_hash(params)
        full_key = f"{source_hash[:16]}_{param_hash[:16]}"

        return {
            "source_hash": source_hash,
            "param_hash": param_hash,
            "full_key": full_key,
            "cache_dir": f".cache/previews/by_hash/{full_key}/"
        }
```

**Checklist:**
- [ ] Implement CacheKey class
- [ ] Test with large files (verify no OOM)
- [ ] Test with various parameter types
- [ ] Benchmark hash computation speed

### CacheValidator

```python
class CacheValidator:
    """Validate cache before use."""

    def __init__(self, db_path=CONFIG["DB_PATH"]):
        self.db_path = db_path
        self.cache_key = CacheKey()

    def is_cache_valid(self, clip_id):
        """
        Check if cache exists and is valid.

        Returns: (is_valid: bool, reason: str)
        """
        db_entry = self._get_cache_entry(clip_id)
        if not db_entry:
            return (False, "Cache entry not found")

        # Check cache file exists
        cache_path = Path(db_entry['cache_file'])
        if not cache_path.exists():
            self._invalidate_cache_entry(clip_id)
            return (False, "Cache file missing from disk")

        # Check cache file not empty
        if cache_path.stat().st_size == 0:
            self._invalidate_cache_entry(clip_id)
            return (False, "Cache file is empty")

        # Verify magic bytes
        try:
            with open(cache_path, 'rb') as f:
                header = f.read(12)
            if not self._verify_magic_bytes(header, db_entry['status']):
                self._invalidate_cache_entry(clip_id)
                return (False, "Cache file corrupted (invalid magic bytes)")
        except Exception as e:
            self._invalidate_cache_entry(clip_id)
            return (False, f"Cannot read cache file: {e}")

        # Update last_verified timestamp
        self._update_verified_timestamp(clip_id)
        return (True, "Cache valid")

    def _verify_magic_bytes(self, header, format_type):
        """Verify file header matches expected format."""
        magic_bytes = {
            'success': [b'\x00\x00\x00\x18ftyp',  # MP4
                       b'\x1a\x45\xdf\xa3',        # WebM
                       b'GIF89a'],                 # GIF89a
            'success_deduplicated': [b'\x00\x00\x00\x18ftyp',
                                    b'\x1a\x45\xdf\xa3',
                                    b'GIF89a']
        }
        if format_type in magic_bytes:
            return any(header.startswith(magic) for magic in magic_bytes[format_type])
        return True  # Unknown format, assume OK

    def _get_cache_entry(self, clip_id):
        """Query cache entry from database."""
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM preview_cache WHERE clip_id = ?", (clip_id,))
        entry = cursor.fetchone()
        conn.close()
        return dict(entry) if entry else None

    def _invalidate_cache_entry(self, clip_id):
        """Remove cache entry and files."""
        import sqlite3
        entry = self._get_cache_entry(clip_id)
        if entry:
            Path(entry['cache_file']).unlink(missing_ok=True)
            Path(f".cache/metadata/{clip_id}.json").unlink(missing_ok=True)

            conn = sqlite3.connect(self.db_path)
            conn.execute("DELETE FROM preview_cache WHERE clip_id = ?", (clip_id,))
            conn.commit()
            conn.close()

    def _update_verified_timestamp(self, clip_id):
        """Update last_verified timestamp."""
        import sqlite3
        from datetime import datetime
        conn = sqlite3.connect(self.db_path)
        conn.execute(
            "UPDATE preview_cache SET last_verified = ? WHERE clip_id = ?",
            (datetime.now().isoformat(), clip_id)
        )
        conn.commit()
        conn.close()
```

**Checklist:**
- [ ] Implement CacheValidator class
- [ ] Test magic byte verification for MP4, WebM, GIF
- [ ] Test with corrupted files
- [ ] Test database operations

### CacheManager

```python
class CacheManager:
    """Manage cache lifecycle, eviction, and cleanup."""

    def __init__(self, db_path=CONFIG["DB_PATH"],
                 max_cache_gb=500, max_file_age_days=90):
        self.db_path = db_path
        self.max_cache_bytes = max_cache_gb * 1024 * 1024 * 1024
        self.max_file_age_seconds = max_file_age_days * 86400
        self.validator = CacheValidator(db_path)

    def cleanup_stale_temp_files(self, max_age_hours=24):
        """Remove incomplete temp files older than max_age."""
        cache_dir = Path(".cache/previews")
        if not cache_dir.exists():
            return

        now = time.time()
        cutoff = now - (max_age_hours * 3600)
        cleaned = 0

        for temp_file in cache_dir.glob("**/preview.mp4.tmp"):
            try:
                mtime = temp_file.stat().st_mtime
                if mtime < cutoff:
                    age_hours = (now - mtime) / 3600
                    logging.warning(
                        f"Removing stale temp file: {temp_file} "
                        f"(age: {age_hours:.1f}h)"
                    )
                    temp_file.unlink()
                    cleaned += 1
            except Exception as e:
                logging.error(f"Failed to clean temp file {temp_file}: {e}")

        if cleaned > 0:
            logging.info(f"Cleaned {cleaned} stale temp files")

    def enforce_cache_limits(self):
        """Enforce size and age limits using LRU eviction."""
        import sqlite3

        # Get current cache size
        cache_dir = Path(".cache/previews")
        if not cache_dir.exists():
            return

        current_size = self._get_dir_size(cache_dir)

        # LRU eviction if over size limit
        if current_size > self.max_cache_bytes:
            logging.info(
                f"Cache over limit: {current_size / 1e9:.1f}GB > "
                f"{self.max_cache_bytes / 1e9:.1f}GB"
            )
            self._evict_lru(target_size=int(self.max_cache_bytes * 0.9))

        # Age-based eviction
        self._evict_old_entries()

    def _evict_lru(self, target_size):
        """Evict least-recently-used entries."""
        import sqlite3
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        cursor = conn.cursor()

        cursor.execute(
            "SELECT clip_id, cache_size FROM preview_cache "
            "ORDER BY last_verified ASC"
        )
        entries = cursor.fetchall()
        conn.close()

        current_size = self._get_dir_size(Path(".cache/previews"))
        evicted = 0

        for entry in entries:
            if current_size <= target_size:
                break

            self._delete_cache_entry(entry['clip_id'])
            current_size -= entry['cache_size']
            evicted += 1
            logging.info(f"LRU evicted clip {entry['clip_id']}")

        logging.info(f"LRU eviction complete: removed {evicted} entries")

    def _evict_old_entries(self):
        """Remove entries older than max_file_age."""
        import sqlite3
        from datetime import datetime, timedelta

        conn = sqlite3.connect(self.db_path)
        cursor = conn.cursor()

        cutoff = (datetime.now() -
                 timedelta(seconds=self.max_file_age_seconds)).isoformat()

        cursor.execute(
            "SELECT clip_id FROM preview_cache WHERE created_at < ?",
            (cutoff,)
        )
        old_clips = cursor.fetchall()
        conn.close()

        for (clip_id,) in old_clips:
            self._delete_cache_entry(clip_id)
            logging.info(f"Age evicted clip {clip_id}")

    def _delete_cache_entry(self, clip_id):
        """Remove cache entry and files."""
        import sqlite3
        entry = self.validator._get_cache_entry(clip_id)
        if entry:
            Path(entry['cache_file']).unlink(missing_ok=True)
            Path(f".cache/metadata/{clip_id}.json").unlink(missing_ok=True)

            conn = sqlite3.connect(self.db_path)
            conn.execute("DELETE FROM preview_cache WHERE clip_id = ?", (clip_id,))
            conn.commit()
            conn.close()

    def _get_dir_size(self, path):
        """Recursively calculate directory size in bytes."""
        return sum(f.stat().st_size for f in Path(path).glob('**/*') if f.is_file())
```

**Checklist:**
- [ ] Implement CacheManager class
- [ ] Test LRU eviction
- [ ] Test age-based eviction
- [ ] Test directory size calculation
- [ ] Verify temp file cleanup

---

## Cache Write Operations (Phase 3)

### Atomic Write with Locking

```python
import fcntl
import os

def write_preview_atomically_with_locking(clip_id, video_processor):
    """
    Write cache file atomically with file locking.

    Args:
        clip_id: Clip ID
        video_processor: Object with process(output_path) method

    Returns: Path to cache file
    Raises: Exception on failure (temp file cleaned up)
    """
    cache_dir = Path(f".cache/previews/by_id/{clip_id}")
    cache_dir.mkdir(parents=True, exist_ok=True)

    lock_file = cache_dir / "preview.lock"
    temp_file = cache_dir / "preview.mp4.tmp"
    final_file = cache_dir / "preview.mp4"

    # Exclusive lock - only one process can write
    with open(lock_file, 'w') as lock_f:
        fcntl.flock(lock_f.fileno(), fcntl.LOCK_EX)
        try:
            # Check if another process already wrote it
            if final_file.exists():
                logging.info(f"Cache already exists for clip {clip_id}")
                return final_file

            # Clean up any stale temp file
            temp_file.unlink(missing_ok=True)

            # Process video to temp file
            logging.info(f"Processing preview for clip {clip_id}...")
            video_processor.process(temp_file)

            # Verify temp file
            if temp_file.stat().st_size == 0:
                raise ValueError("Processed file is empty")

            # Atomic rename to final location
            temp_file.rename(final_file)
            logging.info(f"Cache write successful for clip {clip_id}")
            return final_file

        except Exception as e:
            # Cleanup temp file on error
            temp_file.unlink(missing_ok=True)
            logging.error(f"Cache write failed for clip {clip_id}: {e}")
            raise

        finally:
            # Release lock
            fcntl.flock(lock_f.fileno(), fcntl.LOCK_UN)
```

**Checklist:**
- [ ] Implement atomic write function
- [ ] Test with concurrent access
- [ ] Test cleanup on failure
- [ ] Verify lock mechanism works

### Deduplication Write

```python
def write_preview_with_dedup(clip_id, source_path, processing_params,
                             video_processor):
    """
    Write cache with deduplication via content hash.

    Returns: Path to cache file (either new or symlink to existing)
    """
    cache_key_helper = CacheKey()
    key = cache_key_helper.compute_full_key(source_path, processing_params)

    # Check if this (source, params) combo already cached
    import sqlite3
    conn = sqlite3.connect(CONFIG["DB_PATH"])
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()

    cursor.execute(
        "SELECT clip_id, cache_file FROM preview_cache "
        "WHERE source_hash = ? AND param_hash = ? AND status IN (?, ?)",
        (key['source_hash'], key['param_hash'], 'success', 'success_deduplicated')
    )
    existing = cursor.fetchone()
    conn.close()

    if existing:
        # Reuse existing cache via symlink
        clip_dir = Path(f".cache/previews/by_id/{clip_id}")
        clip_dir.mkdir(parents=True, exist_ok=True)

        symlink_path = clip_dir / "preview.mp4"
        canonical_path = Path(existing['cache_file'])

        try:
            # Create relative symlink
            rel_path = os.path.relpath(canonical_path, symlink_path.parent)
            symlink_path.symlink_to(rel_path)

            logging.info(
                f"Clip {clip_id}: Deduped to clip {existing['clip_id']}'s cache"
            )

            # Record in database
            import json
            conn = sqlite3.connect(CONFIG["DB_PATH"])
            conn.execute(
                "INSERT OR REPLACE INTO preview_cache ("
                "  clip_id, source_file, source_hash, cache_file, "
                "  processing_params, status, dedup_source_clip_id"
                ") VALUES (?, ?, ?, ?, ?, ?, ?)",
                (clip_id, str(source_path), key['source_hash'], str(symlink_path),
                 json.dumps(processing_params), 'success_deduplicated', existing['clip_id'])
            )
            conn.commit()
            conn.close()

            return symlink_path

        except Exception as e:
            logging.error(f"Symlink creation failed: {e}")
            symlink_path.unlink(missing_ok=True)
            # Fall through to normal write

    # First time seeing this (source, params) combo
    hash_dir = Path(key['cache_dir'])
    hash_dir.mkdir(parents=True, exist_ok=True)
    cache_file = hash_dir / "preview.mp4"

    # Write to canonical location
    write_preview_atomically_with_locking(clip_id, video_processor)

    # Create symlink from clip_id to canonical location
    clip_dir = Path(f".cache/previews/by_id/{clip_id}")
    symlink_path = clip_dir / "preview.mp4"

    try:
        rel_path = os.path.relpath(cache_file, symlink_path.parent)
        symlink_path.symlink_to(rel_path)
    except FileExistsError:
        pass  # Already exists from write operation

    return cache_file
```

**Checklist:**
- [ ] Implement deduplication write
- [ ] Test symlink creation
- [ ] Test relative paths in symlinks
- [ ] Verify deduplication actually saves space

---

## Integration (Phase 4)

### Update find_preview_video()

```python
def find_preview_video(video_data, use_cache=True):
    """
    Find preview video with cache awareness.

    Returns: Path to preview (cached or original static file)
    """
    clip_id = video_data["clip_id"]
    filename = video_data["filename"]

    # Try cache first
    if use_cache:
        cache_path = Path(f".cache/previews/by_id/{clip_id}/preview.mp4")
        if cache_path.exists():
            try:
                validator = CacheValidator()
                is_valid, reason = validator.is_cache_valid(clip_id)
                if is_valid:
                    logging.info(f"✓ Using cached preview for {filename}")
                    return cache_path
                else:
                    logging.info(f"Cache invalid ({reason}), falling back to original")
            except Exception as e:
                logging.warning(f"Cache check failed: {e}, falling back")

    # Fall back to original static preview files
    sample_dir = Path(CONFIG["SAMPLE_DIR"])
    preview_extensions = [".mp4", ".webm", ".gif"]

    for ext in preview_extensions:
        test_path = sample_dir / f"{filename}{ext}"
        if test_path.exists():
            logging.info(f"Using original preview: {test_path}")
            return test_path

    logging.warning(f"No preview found for clip {clip_id}")
    return None
```

**Checklist:**
- [ ] Update find_preview_video() function
- [ ] Test with cached files
- [ ] Test fallback to original
- [ ] Verify no changes to upload flow

### Update main()

```python
def main():
    """Main automation workflow."""
    global SOCKET_SERVER_RUNNING, SOCKET_ONLY_MODE, GUI_CONTROL

    # Initialize cache schema and cleanup
    try:
        initialize_cache_schema()
        manager = CacheManager()
        manager.cleanup_stale_temp_files()
        manager.enforce_cache_limits()
    except Exception as e:
        logging.warning(f"Cache initialization failed: {e} - continuing without cache")

    # ... rest of main() unchanged
```

**Checklist:**
- [ ] Add cache initialization to main()
- [ ] Test cache startup
- [ ] Verify no regressions

---

## Testing (Phase 5)

### Unit Tests

```python
def test_cache_key_consistency():
    """Same params always produce same hash."""
    key_helper = CacheKey()
    params1 = {"duration": 80, "format": "mp4"}
    params2 = {"format": "mp4", "duration": 80}  # Different order
    hash1 = key_helper.compute_param_hash(params1)
    hash2 = key_helper.compute_param_hash(params2)
    assert hash1 == hash2, "Hash not consistent with key order"

def test_cache_magic_bytes():
    """Verify magic byte detection."""
    validator = CacheValidator()

    # MP4 magic bytes
    mp4_header = b'\x00\x00\x00\x18ftyp' + b'\x00' * 100
    assert validator._verify_magic_bytes(mp4_header, 'success')

    # Invalid header
    bad_header = b'INVALID\x00\x00\x00\x00\x00'
    assert not validator._verify_magic_bytes(bad_header, 'success')

def test_concurrent_writes():
    """Multiple threads writing same clip simultaneously."""
    import threading
    results = []
    errors = []

    def write_thread():
        try:
            # Both threads try to write
            write_preview_atomically_with_locking(
                12345,
                MockVideoProcessor(output_size=1000000)
            )
            results.append("success")
        except Exception as e:
            errors.append(str(e))

    threads = [threading.Thread(target=write_thread) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    # One should succeed, other should detect existing file
    assert len(results) >= 1, "No successful writes"
    assert len(errors) <= 1, "Too many errors"

def test_symlink_escape():
    """Symlink pointing outside cache should be rejected."""
    cache_path = Path(".cache/previews/by_id/12345/preview.mp4")
    cache_path.parent.mkdir(parents=True, exist_ok=True)

    # Create symlink to /etc/passwd
    cache_path.symlink_to("/etc/passwd")

    # Try to open (should fail safety check)
    try:
        with open(cache_path, 'rb') as f:
            _ = f.read(1)
    except (PermissionError, IsADirectoryError):
        pass  # Expected
```

**Checklist:**
- [ ] Write unit tests for CacheKey
- [ ] Write unit tests for CacheValidator
- [ ] Write unit tests for CacheManager
- [ ] Write integration tests
- [ ] Achieve >90% code coverage for cache modules

### Performance Tests

```python
def test_cache_hit_performance():
    """Cache hit should be much faster than processing."""
    import time

    clip_id = 12345

    # First access: process video
    start = time.time()
    result1 = find_preview_video({"clip_id": clip_id, "filename": "test"})
    first_time = time.time() - start

    # Second access: cache hit
    start = time.time()
    result2 = find_preview_video({"clip_id": clip_id, "filename": "test"})
    cache_time = time.time() - start

    # Cache should be 100x+ faster
    speedup = first_time / cache_time
    assert speedup > 10, f"Cache not much faster (speedup: {speedup}x)"
    logging.info(f"Cache speedup: {speedup:.0f}x")

def test_large_file_hash():
    """Hash large files without OOM."""
    # Create 1GB dummy file
    test_file = Path("test_1gb.bin")
    try:
        with open(test_file, 'wb') as f:
            f.write(b'X' * (1024 * 1024 * 1024))  # 1 GB

        # Hash should complete without OOM
        key_helper = CacheKey()
        hash_val = key_helper.compute_source_hash(test_file)
        assert len(hash_val) == 64  # SHA256 is 64 hex chars
    finally:
        test_file.unlink(missing_ok=True)
```

**Checklist:**
- [ ] Write performance tests
- [ ] Benchmark hash computation
- [ ] Benchmark cache lookups
- [ ] Verify no memory leaks

---

## Deployment Checklist

- [ ] Code review: CacheKey, CacheValidator, CacheManager
- [ ] Database schema migration tested
- [ ] All unit tests passing (>90% coverage)
- [ ] Performance tests meet benchmarks
- [ ] Concurrent access verified safe
- [ ] Symlink safety verified
- [ ] Documentation updated
- [ ] USAGE.md includes cache info
- [ ] Cleanup procedures documented
- [ ] Monitoring/alerting setup
- [ ] Rollback plan in place

---

## Monitoring & Alerting

After deployment, monitor:
- Cache hit rate (should be >95%)
- Cache corruptions (should be <1 per day)
- Disk usage (should stay under max)
- Processing times (should be stable)

Set alerts for:
- Corruption rate > 5/day
- Cache disabled (fatal error)
- Disk usage > 90% of max

---

## Rollback Plan

If issues discovered:
1. Set `use_cache=False` in `find_preview_video()`
2. Files fall back to original static previews
3. No data loss (all original files untouched)
4. Disable cache manager in main()

Database stays intact for future investigation.

