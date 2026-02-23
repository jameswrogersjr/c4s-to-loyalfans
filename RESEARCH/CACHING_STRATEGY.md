# Robust Caching Strategy for Preview Videos

## Executive Summary

This project pre-processes 3,976 clips using static preview files (GIF/MP4/WebM) that already exist in `lmedia/clip_images/`. **There is NO dynamic preview generation happening.** However, this document designs a comprehensive caching strategy for potential future video preprocessing operations (e.g., extracting first frames, duration verification, format conversion).

**Current State:** Preview files are **static, immutable assets**. Caching is NOT currently needed but this strategy provides a foundation for when it is.

---

## Problem Statement

If the project ever needs to:
1. Extract preview frames from full-size videos
2. Verify video duration/metadata
3. Convert video formats on-the-fly
4. Generate thumbnails from video streams
5. Transcode to specific bitrates/codecs

Then processing would be expensive (CPU-intensive) and caching would be **critical**.

---

## Proposed Caching Architecture

### 1. Cache Metadata Table (SQLite)

Add a new table to `clips.db` to track cache state:

```sql
CREATE TABLE IF NOT EXISTS preview_cache (
    clip_id INTEGER PRIMARY KEY,
    source_file TEXT NOT NULL,           -- Original video path
    source_mtime INTEGER,                -- Source modification time (for invalidation)
    source_hash TEXT,                    -- SHA256 hash of source (robust invalidation)
    cache_file TEXT NOT NULL,            -- Path to cached preview
    cache_size INTEGER,                  -- Bytes on disk
    cache_created INTEGER,               -- Unix timestamp
    processing_params TEXT,              -- JSON: {duration: 80, format: "mp4", bitrate: "2000k"}
    processing_time_ms INTEGER,          -- How long processing took
    status TEXT,                         -- "success", "failed", "partial", "corrupted"
    error_message TEXT,                  -- If status != success
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    last_verified DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

### 2. Cache Location Strategy

**Structured Hierarchy:**

```
lmedia/
├── clip_images/                    (INPUT: Pre-made static previews - DO NOT CACHE HERE)
│   ├── video1.mp4
│   ├── video1.gif
│   └── video2.webm
├── .cache/                         (NEW: Cache root)
│   ├── previews/                   (Processed preview videos)
│   │   ├── by_id/                  (Clip-ID keyed)
│   │   │   ├── 12345/
│   │   │   │   ├── preview.mp4
│   │   │   │   └── metadata.json
│   │   │   └── 12346/
│   │   │       └── preview.mp4
│   │   └── by_hash/                (Content-hash keyed - deduplication)
│   │       ├── abc123def456.../
│   │       │   └── preview.mp4
│   │       └── ...
│   ├── frames/                     (Extracted frames for thumbnails)
│   │   ├── 12345_frame_0.jpg
│   │   ├── 12345_frame_1.jpg
│   │   └── ...
│   ├── metadata/                   (Video metadata cache)
│   │   ├── 12345.json              (Duration, codec, bitrate, etc.)
│   │   └── ...
│   └── cache.sqlite                (SQLite cache index)
└── clips/                          (INPUT: Full-size videos)
```

**Rationale:**
- **By ID**: Fast lookup for a specific clip
- **By Hash**: Detect identical source videos (deduplication saves disk)
- **Metadata**: Separate JSON files allow quick stat checks without parsing video
- **SQLite Index**: Central registry for cache validation

### 3. Cache Key Design

#### Option A: Filename-Based (Risky)
```python
cache_key = f"{clip_id}_{filename}_{processing_params}"
```
**Problem:** If source video changes but filename stays same, cache is stale.

#### Option B: Modification Time (Fragile)
```python
cache_key = f"{clip_id}_{mtime}_{processing_params}"
```
**Problem:** Copying files updates mtime even if content identical.

#### Option C: Content Hash (Robust) ← RECOMMENDED
```python
import hashlib

def compute_cache_key(source_path, processing_params):
    """
    Compute robust cache key using source content hash.

    Returns: {
        "source_hash": "sha256_of_full_video",
        "param_hash": "sha256_of_processing_params",
        "full_key": "combined_key"
    }
    """
    # Hash source file content
    with open(source_path, 'rb') as f:
        source_hash = hashlib.sha256(f.read()).hexdigest()

    # Hash processing parameters (must be deterministic)
    import json
    param_str = json.dumps(processing_params, sort_keys=True)
    param_hash = hashlib.sha256(param_str.encode()).hexdigest()

    # Combined key
    full_key = f"{source_hash[:16]}_{param_hash[:16]}"

    return {
        "source_hash": source_hash,
        "param_hash": param_hash,
        "full_key": full_key,
        "cache_dir": f".cache/previews/by_hash/{full_key}/"
    }
```

**Advantages:**
- Detects source changes (video replaced with different video)
- Detects parameter changes (80 sec becomes 60 sec)
- Enables deduplication (same source + params = same cache file)
- Cannot be spoofed by filename manipulation

**Cost:** First access is slow (reads entire file for hash). Solution: Cache hash in metadata table.

---

## 4. Cache Invalidation Strategy

### Invalidation Triggers

| Trigger | Detection Method | Action |
|---------|-----------------|--------|
| Source file deleted | File existence check | Delete cache entry + file |
| Source file modified | Compare `mtime` OR recompute hash | Invalidate, reprocess |
| Parameters changed | Compare JSON parameter set | Invalidate, reprocess |
| Cache file corrupted | Try to open/play cache file | Delete cache, reprocess |
| Cache file missing | File exists check | Delete DB entry, reprocess |
| Processing parameters evolve | Schema version in params JSON | Invalidate old format |

### Validation Strategy

```python
class CacheValidator:
    """Validate cache before use."""

    def is_cache_valid(self, clip_id, processing_params):
        """
        Returns (is_valid, reason)
        """
        # 1. Check if cache entry exists
        db_entry = self.db.query(
            "SELECT * FROM preview_cache WHERE clip_id = ?",
            [clip_id]
        )
        if not db_entry:
            return (False, "Cache entry not found")

        # 2. Check if source file still exists
        source_path = db_entry['source_file']
        if not Path(source_path).exists():
            self.db.delete_cache_entry(clip_id)
            return (False, "Source file deleted")

        # 3. Check if source hash still matches
        new_hash = self.compute_hash(source_path)
        if new_hash != db_entry['source_hash']:
            self.db.delete_cache_entry(clip_id)
            return (False, "Source file modified (hash mismatch)")

        # 4. Check if parameters match
        stored_params = json.loads(db_entry['processing_params'])
        if stored_params != processing_params:
            self.db.delete_cache_entry(clip_id)
            return (False, "Processing parameters changed")

        # 5. Check if cache file exists
        cache_path = Path(db_entry['cache_file'])
        if not cache_path.exists():
            self.db.delete_cache_entry(clip_id)
            return (False, "Cache file missing from disk")

        # 6. Check if cache file is readable/playable
        try:
            # Quick file integrity check
            if cache_path.stat().st_size == 0:
                raise ValueError("Cache file is empty")
            # Could add: attempt to read first frame, verify codec, etc.
            return (True, "Cache valid")
        except Exception as e:
            self.db.delete_cache_entry(clip_id)
            return (False, f"Cache file corrupted: {e}")

    def compute_hash(self, file_path):
        """Compute SHA256 of file in chunks for large files."""
        import hashlib
        h = hashlib.sha256()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                h.update(chunk)
        return h.hexdigest()
```

---

## 5. Cache Lifecycle Management

### Disk Space Accounting

For 3,976 clips:

**Current situation (no processing):**
- `clip_images/` contains pre-made files: ~2.2 MB (from earlier inspection)
- This is negligible

**If full preview extraction is needed:**
- Assume 30-50 MB per generated preview (HD MP4)
- 3,976 clips × 50 MB = ~200 GB
- Plus 30% for redundancy/temp files = ~260 GB needed

**Cache eviction strategy:**

```python
class CacheManager:
    def __init__(self, max_cache_size_gb=500, max_file_age_days=90):
        self.max_cache_size = max_cache_size_gb * 1024 * 1024 * 1024
        self.max_file_age = max_file_age_days

    def enforce_cache_limits(self):
        """Keep cache under size and age limits."""
        cache_dir = Path(".cache/previews")
        current_size = self.get_dir_size(cache_dir)

        if current_size > self.max_cache_size:
            # LRU eviction: remove least-recently-used
            entries = self.db.query(
                "SELECT * FROM preview_cache ORDER BY last_verified ASC"
            )
            for entry in entries:
                if current_size <= self.max_cache_size * 0.9:
                    break
                self.delete_cache_entry(entry['clip_id'])
                current_size -= entry['cache_size']
                logging.info(f"Evicted cache for clip {entry['clip_id']} (LRU)")

        # Remove old entries
        cutoff = time.time() - (self.max_file_age * 86400)
        old_entries = self.db.query(
            "SELECT * FROM preview_cache WHERE last_verified < ?",
            [cutoff]
        )
        for entry in old_entries:
            self.delete_cache_entry(entry['clip_id'])
            logging.info(f"Purged stale cache for clip {entry['clip_id']} "
                        f"(age: {self.max_file_age} days)")

    def delete_cache_entry(self, clip_id):
        """Remove cache entry and files."""
        entry = self.db.query(
            "SELECT * FROM preview_cache WHERE clip_id = ?",
            [clip_id]
        )
        if entry:
            # Remove cache file
            Path(entry['cache_file']).unlink(missing_ok=True)
            # Remove metadata
            Path(f".cache/metadata/{clip_id}.json").unlink(missing_ok=True)
            # Remove DB entry
            self.db.execute(
                "DELETE FROM preview_cache WHERE clip_id = ?",
                [clip_id]
            )
            logging.info(f"Deleted cache for clip {clip_id}")

    def get_dir_size(self, path):
        """Recursively calculate directory size."""
        return sum(f.stat().st_size for f in Path(path).glob('**/*') if f.is_file())
```

---

## 6. Partial Cache Handling

### Scenario: Crash During Processing

**Problem:** FFmpeg starts writing cache file but crashes. Cache is incomplete.

**Solution: Atomic Writes**

```python
def write_preview_atomically(clip_id, video_processor):
    """
    Write cache file atomically using temp file + rename.
    """
    cache_dir = Path(f".cache/previews/by_id/{clip_id}")
    cache_dir.mkdir(parents=True, exist_ok=True)

    # Write to temp file
    temp_file = cache_dir / "preview.mp4.tmp"

    try:
        # Process video, write to temp file
        video_processor.process(temp_file)

        # Verify temp file integrity
        if temp_file.stat().st_size == 0:
            raise ValueError("Temp file is empty")

        # Atomically move to final location
        final_file = cache_dir / "preview.mp4"
        temp_file.rename(final_file)

        logging.info(f"Cache write successful for clip {clip_id}")
        return final_file

    except Exception as e:
        # Cleanup incomplete temp file
        temp_file.unlink(missing_ok=True)
        logging.error(f"Cache write failed for clip {clip_id}: {e}")
        raise
```

---

## 7. Deduplication Strategy

### Scenario: Same source video, multiple clip IDs

**Problem:** Two clips with identical source file would generate identical cache. Wastes 50 MB.

**Solution: Content Hash + Symlink**

```python
def cache_preview_with_dedup(clip_id, source_path, processing_params):
    """
    Cache with deduplication via content hash.
    """
    # Compute cache key
    key = compute_cache_key(source_path, processing_params)

    # Check if this exact (source, params) combo is already cached
    existing = self.db.query(
        "SELECT * FROM preview_cache WHERE source_hash = ? AND param_hash = ?",
        [key['source_hash'], key['param_hash']]
    )

    if existing:
        # Create symlink from clip_id directory to shared cache
        clip_dir = Path(f".cache/previews/by_id/{clip_id}")
        clip_dir.mkdir(parents=True, exist_ok=True)

        symlink_path = clip_dir / "preview.mp4"
        canonical_path = Path(existing[0]['cache_file'])

        symlink_path.symlink_to(canonical_path.relative_to(clip_dir.parent.parent.parent))

        logging.info(f"Clip {clip_id}: Using deduplicated cache (points to clip {existing[0]['clip_id']})")

        # Update DB with reference
        self.db.insert_preview_cache({
            'clip_id': clip_id,
            'source_file': source_path,
            'source_hash': key['source_hash'],
            'cache_file': symlink_path,
            'status': 'success_deduplicated',
            # ...
        })

        return symlink_path

    else:
        # First time seeing this (source, params) combo
        # Process normally and store in by_hash directory
        hash_dir = Path(f".cache/previews/by_hash/{key['full_key']}")
        hash_dir.mkdir(parents=True, exist_ok=True)

        cache_file = hash_dir / "preview.mp4"

        # Process video
        # ...

        # Store in canonical location
        # Create symlink from clip_id directory
        clip_dir = Path(f".cache/previews/by_id/{clip_id}")
        clip_dir.mkdir(parents=True, exist_ok=True)

        symlink_path = clip_dir / "preview.mp4"
        symlink_path.symlink_to(cache_file.relative_to(clip_dir.parent.parent.parent))

        # Update DB
        self.db.insert_preview_cache({...})

        return symlink_path
```

**Benefits:**
- Save 50 MB per duplicate clip
- For 3,976 clips, could save 100+ GB if ~20% are duplicates

---

## 8. Cache Corruption Detection

### Strategies

1. **File Size Check**
   ```python
   if cache_path.stat().st_size == 0:
       raise ValueError("Cache file is empty")
   ```

2. **Magic Bytes**
   ```python
   def verify_cache_magic_bytes(cache_path, expected_format):
       """Verify file header matches expected format."""
       with open(cache_path, 'rb') as f:
           header = f.read(12)

       magic_bytes = {
           'mp4': b'\x00\x00\x00\x18ftyp',
           'webm': b'\x1a\x45\xdf\xa3',
           'gif': b'GIF89a',
       }

       if expected_format in magic_bytes:
           return header.startswith(magic_bytes[expected_format])
       return False
   ```

3. **Duration Verification**
   ```python
   def verify_preview_duration(cache_path, expected_duration_sec):
       """Quick check that preview is valid duration."""
       import subprocess
       try:
           result = subprocess.run([
               'ffprobe', '-v', 'error',
               '-show_entries', 'format=duration',
               '-of', 'default=noprint_wrappers=1:nokey=1:nokey=1',
               str(cache_path)
           ], capture_output=True, text=True, timeout=5)

           actual_duration = float(result.stdout.strip())

           # Allow 5% tolerance
           if abs(actual_duration - expected_duration_sec) > expected_duration_sec * 0.05:
               raise ValueError(
                   f"Duration mismatch: expected {expected_duration_sec}s, "
                   f"got {actual_duration}s"
               )
           return True
       except Exception as e:
           logging.error(f"Duration verification failed: {e}")
           return False
   ```

4. **CRC/Checksum**
   ```python
   def verify_cache_checksum(cache_path):
       """Compute checksum of cache file."""
       import zlib
       with open(cache_path, 'rb') as f:
           return zlib.crc32(f.read())
   ```

---

## 9. Integration with upload_code.py

### Finding Preview File (Enhanced)

```python
def find_preview_video(video_data, use_cache=True):
    """
    Find preview video with cache awareness.

    Returns: Path to preview (either cached or original)
    """
    clip_id = video_data["clip_id"]
    filename = video_data["filename"]

    # Try cache first
    if use_cache:
        cache_path = Path(f".cache/previews/by_id/{clip_id}/preview.mp4")
        if cache_path.exists():
            try:
                # Validate cache before use
                validator = CacheValidator()
                is_valid, reason = validator.is_cache_valid(clip_id, {})
                if is_valid:
                    logging.info(f"Using cached preview for {filename}")
                    return cache_path
                else:
                    logging.warning(f"Cache invalid: {reason}, falling back to original")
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

---

## 10. Cache Monitoring & Metrics

### Logging

```python
class CacheMetrics:
    """Track cache performance."""

    def __init__(self):
        self.hits = 0
        self.misses = 0
        self.corruptions = 0
        self.invalidations = 0
        self.processing_times = []

    def log_hit(self, clip_id):
        self.hits += 1
        logging.info(f"Cache HIT: clip {clip_id} "
                    f"(hit rate: {self.hit_rate():.1%})")

    def log_miss(self, clip_id):
        self.misses += 1
        logging.info(f"Cache MISS: clip {clip_id} "
                    f"(hit rate: {self.hit_rate():.1%})")

    def log_corruption(self, clip_id):
        self.corruptions += 1
        logging.error(f"Cache CORRUPTION: clip {clip_id}")

    def hit_rate(self):
        total = self.hits + self.misses
        return self.hits / total if total > 0 else 0

    def log_processing_time(self, duration_ms):
        self.processing_times.append(duration_ms)

    def print_summary(self):
        print(f"""
        === CACHE METRICS ===
        Hits:              {self.hits}
        Misses:            {self.misses}
        Hit Rate:          {self.hit_rate():.1%}
        Corruptions:       {self.corruptions}
        Invalidations:     {self.invalidations}
        Avg Processing:    {sum(self.processing_times) / len(self.processing_times) if self.processing_times else 0:.0f}ms
        """)
```

---

## 11. Edge Cases & Failure Modes

| Scenario | Handling |
|----------|----------|
| **Disk full during write** | Atomic write fails, temp file cleaned, falls back to no-cache |
| **Symlink target deleted** | Symlink becomes orphaned, next validation deletes it |
| **Concurrent writes** | Use file locking (fcntl) to serialize access |
| **Cache on network drive** | Add slower timeout for stat checks |
| **Source file on USB (slow)** | Hash computation with progress indicator |
| **Video codec unsupported** | Mark in DB with error_message, don't retry forever |
| **Memory pressure** | Cache manager evicts old entries automatically |
| **Stale NFS handles** | Retry with exponential backoff |

---

## 12. Implementation Roadmap

### Phase 1: Foundation (Week 1)
- [ ] Add `preview_cache` table to schema
- [ ] Implement `CacheValidator` class
- [ ] Implement `CacheManager` class
- [ ] Add database schema migration

### Phase 2: Core Logic (Week 2)
- [ ] Implement `compute_cache_key()` with content hash
- [ ] Add atomic write function
- [ ] Integrate cache checks into `find_preview_video()`
- [ ] Add basic metrics logging

### Phase 3: Advanced Features (Week 3)
- [ ] Implement deduplication with symlinks
- [ ] Add corruption detection (magic bytes + duration)
- [ ] Implement LRU eviction
- [ ] Add cache cleanup daemon

### Phase 4: Testing & Hardening (Week 4)
- [ ] Adversarial testing (concurrent access, disk full, etc.)
- [ ] Performance benchmarks
- [ ] Cache hit rate analysis
- [ ] Documentation

---

## 13. Recommendations for Current Project

### Right Now (No Changes Needed)
The project currently uses **static pre-made preview files** with no generation overhead. Caching is not necessary.

### When Video Generation is Added
Follow this architecture to avoid:
- Reprocessing the same clip 100 times
- Detecting modifications and stale caches
- Running out of disk space
- Corruption due to concurrent writes
- Losing track of what's cached where

### Key Decisions
1. **Use content hash** (SHA256), not filenames or mtimes
2. **Store in SQLite** for centralized registry
3. **Structured directories** (by_id + by_hash) for flexibility
4. **Atomic writes** (temp file + rename) to prevent corruption
5. **Symlinks** for deduplication of identical sources
6. **Validation on every access** (cheap: hash lookup in DB, full recomputation only if needed)

---

## References

- [SHA256 performance characteristics](https://en.wikipedia.org/wiki/SHA-2)
- [Atomic file operations](https://man7.org/linux/man-pages/man2/rename.2.html)
- [SQLite WAL mode](https://www.sqlite.org/wal.html) for concurrent access
- [LRU cache eviction](https://en.wikipedia.org/wiki/Cache_replacement_policies#Least_recently_used_(LRU))

