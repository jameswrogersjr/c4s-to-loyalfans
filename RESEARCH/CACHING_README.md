# Cache Strategy Documentation

Three comprehensive documents have been created to guide caching implementation:

## Documents

### 1. CACHING_STRATEGY.md
**Main design document** covering the complete caching architecture.

- **Problem Analysis**: Why caching is critical for video processing
- **Architecture**: Directory structure, cache keys, metadata tracking
- **Cache Key Design**: Content-hash-based (robust vs. filename/mtime-based)
- **Invalidation Strategy**: How to detect stale cache
- **Deduplication**: Save disk space for identical sources
- **Corruption Detection**: Magic bytes, checksums, integrity verification
- **Integration**: How to hook into upload_code.py
- **Lifecycle Management**: Disk space limits, LRU eviction, age-based cleanup
- **Monitoring**: Metrics and performance tracking
- **Edge Cases**: Handling failures and unusual scenarios

**Key Decisions:**
- Use content hash (SHA256) for robust cache keys
- Store metadata in SQLite for centralized registry
- Use symlinks for deduplication
- Atomic writes (temp file + rename) prevent corruption
- Validate cache on every access

**For:** Understanding the complete strategy and rationale

---

### 2. CACHING_ADVERSARIAL_REVIEW.md
**Security and robustness review** identifying potential attacks and failures.

Analyzes 12 critical/high severity issues:

**Critical (MUST FIX):**
1. TOCTOU race: Cache validation → use gap
2. Hash collision exploitation
3. Symlink escape attacks
4. Concurrent writes to same cache
5. Parameter hash collisions

**High Severity (SHOULD FIX):**
6. Unbound buffer on write failure
7. Directory traversal via clip_id
8. Partial deduplication failures
9. Too aggressive invalidation
10. No concurrent access limits

**Plus:**
- Medium severity issues (audit trail, schema versioning)
- Test cases for each vulnerability
- Recommended fixes and code examples

**For:** Hardening the implementation against adversarial scenarios

---

### 3. CACHING_IMPLEMENTATION_CHECKLIST.md
**Step-by-step implementation guide** with code templates.

Organized in phases:
- **Phase 1**: Database schema (SQLite table + indices)
- **Phase 2**: Core classes (CacheKey, CacheValidator, CacheManager)
- **Phase 3**: Cache write operations (atomic write, deduplication)
- **Phase 4**: Integration (update find_preview_video, main())
- **Phase 5**: Testing (unit tests, integration tests, performance tests)

Includes:
- Complete SQL schema
- Full Python class implementations
- Integration code snippets
- Test cases with assertions
- Performance benchmarks
- Deployment and rollback procedures

**For:** Actually implementing the caching system

---

## Quick Start: Read in Order

1. **First**: CACHING_STRATEGY.md - understand the design
2. **Second**: CACHING_ADVERSARIAL_REVIEW.md - know the pitfalls
3. **Third**: CACHING_IMPLEMENTATION_CHECKLIST.md - implement it

---

## Current Project Status

**Important:** This project currently does NOT generate preview videos.

- Preview files are pre-made static assets in `lmedia/clip_images/`
- Formats: GIF, MP4, WebM (already exist for each clip)
- Total size: ~2.2 MB (negligible)
- No processing overhead

**Caching is NOT needed right now.**

These documents provide a foundation for when the project evolves to:
- Extract frames from full-size videos
- Generate preview clips on-the-fly
- Convert formats dynamically
- Verify video metadata
- Create thumbnails

---

## Key Metrics

For potential future implementation with 3,976 clips:

| Metric | Value |
|--------|-------|
| Expected cache size (50MB per clip) | ~200 GB |
| Processing time (FFmpeg MP4 extract) | ~10 seconds per clip |
| Total processing (first run) | ~11 hours |
| Cache hit rate (ideal) | >95% |
| Typical cache speedup | 100x-1000x |

---

## Architecture Overview

```
lmedia/
├── clip_images/              (INPUT: Pre-made static previews)
│   ├── video1.mp4
│   ├── video1.gif
│   └── video2.webm
├── .cache/                   (OUTPUT: Generated previews, only if processing added)
│   ├── previews/
│   │   ├── by_id/           (Fast access by clip_id)
│   │   │   ├── 12345/
│   │   │   │   ├── preview.mp4     (actual file)
│   │   │   │   └── preview.lock    (write lock)
│   │   │   └── 12346/
│   │   │       └── preview.mp4     (symlink to by_hash for dedup)
│   │   └── by_hash/         (Deduplication pool)
│   │       ├── abc123def456/
│   │       │   └── preview.mp4     (canonical storage)
│   │       └── ...
│   ├── metadata/            (Video metadata cache)
│   │   ├── 12345.json
│   │   └── ...
│   └── cache.sqlite         (SQLite index)
└── clips/                   (INPUT: Full-size videos)
```

---

## Decision Points

| Question | Answer | Why |
|----------|--------|-----|
| Cache key based on? | Content hash (SHA256) | Detects any source change |
| Where to store metadata? | SQLite table | Centralized registry, fast queries |
| How to prevent corruption? | Atomic writes (temp + rename) | Crash-safe |
| Deduplication? | Symlinks in by_hash | Saves disk for identical sources |
| Invalidation? | Hash mismatch, params changed, file missing | Catches all staleness |
| Eviction? | LRU + age-based | Keeps disk under control |
| Validation? | On every access | Catches corruption early |

---

## Security Highlights

- **No directory traversal**: Validate clip_id is integer only
- **No symlink escapes**: Reject symlinks pointing outside cache
- **Safe concurrent writes**: File locking (fcntl) prevents races
- **Crash recovery**: Atomic writes, temp file cleanup
- **Audit trail**: All operations logged to database

---

## Testing Strategy

- Unit tests: Each class in isolation
- Integration tests: Full cache workflow
- Performance tests: Cache speedup vs. processing
- Adversarial tests: Corruption, concurrent access, path attacks
- Coverage target: >90% code coverage

---

## References

- CACHING_STRATEGY.md: Complete design rationale
- CACHING_ADVERSARIAL_REVIEW.md: Security hardening
- CACHING_IMPLEMENTATION_CHECKLIST.md: Code templates and procedures

