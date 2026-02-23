# Preview Integration Quick Reference

## Problem Statement

Lines 866-886 in `upload_code.py` contain incomplete preview handling:

```python
# Upload preview video if found
preview_path = Path(CONFIG["SAMPLE_DIR"]) / video_data["filename"]
preview_extensions = [".mp4", ".webm", ".gif"]
preview_file_found = None

for ext in preview_extensions:
    test_path = preview_path.with_suffix(ext)
    if test_path.exists():
        preview_file_found = test_path
        break

if preview_file_found:
    logging.info("Uploading preview video: %s", preview_file_found)
    try:
        page.get_by_role(
            "button", name=" Upload custom preview video"
        ).set_input_files(str(preview_file_found))
        page.wait_for_timeout(get_human_delay() * 2)
        logging.info("Preview video upload completed successfully")
    except Exception as e:
        logging.error("Failed to upload preview video: %s", e)
```

**Core Issues:**
1. No preview generation/validation
2. Silent failure on upload error
3. No error recovery
4. No socket/GUI integration
5. No config options
6. No state tracking

## 10 Critical Integration Questions

### 1. Where Should Processing Happen?
- **Current:** Inline in `upload_single_video()` → BLOCKS UPLOAD LOOP
- **Recommended:** Phase 0 (before login) → validates/generates all previews beforehand

### 2. What Directory for Generated Previews?
- **Current:** `lmedia/clip_images` (read-only, existing C4S previews)
- **Missing:** Output directory for generated previews
- **Solution:** Add `CONFIG["PREVIEW_OUTPUT_DIR"] = "lmedia/processed_previews"`

### 3. How to Handle Missing Previews?
- **Current:** Silent skip (no preview uploaded)
- **Problem:** Videos upload without previews → poor LoyalFans appearance
- **Solution:** Either generate or fail fast with user notification

### 4. Socket Commands for Preview Control?
- **Current:** No preview-related commands
- **Missing:** `skip_preview`, `use_default`, `retry_preview`, `preview_status`
- **Impact:** GUI can't control preview behavior

### 5. Does Batch Spreading Account for Preview Time?
- **Current:** `wait_for_next_upload()` only measures upload time
- **Problem:** 5-10 second preview generation per video adds unaccounted overhead
- **Impact:** Batch spreads wider than configured hours

### 6. Can GUI Skip/Pause During Preview Generation?
- **Current:** Command check at upload start (too late if preview is synchronous)
- **Problem:** User clicks "Skip" while preview generating, command queued but ignored
- **Solution:** Check commands at preview phase boundary

### 7. How to Track Preview Generation State?
- **Current:** No tracking file
- **Missing:** `preview_status.txt` with: clip_id, status, path, size, date, duration
- **Impact:** Can't resume on failure, no retry logic

### 8. What Config Options Are Missing?
- `PREVIEW_GENERATION_ENABLED` (bool)
- `PREVIEW_OUTPUT_DIR` (str)
- `PREVIEW_DURATION_SECONDS` (int, default 10, max 90)
- `PREVIEW_VIDEO_CODEC` (str, default "h264")
- `PREVIEW_AUDIO_ENABLED` (bool)
- `PREVIEW_RESOLUTION_WIDTH` (int, default 1280)
- `PREVIEW_BITRATE_KBPS` (int, default 500)
- `PREVIEW_TIMEOUT_SECONDS` (int, default 30)
- `FFMPEG_PATH` (str, default "/usr/bin/ffmpeg")
- `FFMPEG_THREADS` (int, default 2)
- `PREVIEW_TRACKING_FILE` (str, default "preview_status.txt")
- `PREVIEW_PROCESSING_MODE` (str, default "phase0_only")

### 9. How Does Error Handling Work Currently?
- **Current:** Exception caught at line 886, logged, but IGNORED
- **Problem:** Upload continues without preview, breaking the upload
- **Evidence:** Exception handling doesn't call return/raise, just logs
- **Solution:** Either retry, skip video, or prompt user

### 10. Does Logging Show Preview Metrics?
- **Current:** Mixed with upload log, no separate metrics
- **Missing:** Preview success rate, avg generation time, failures
- **Impact:** Can't debug preview issues from logs alone

## The 7 Missing Modules

### 1. `preview_validator.py`
**Purpose:** Validate existing preview files
**Functions:**
- `validate_preview_format(path)` → bool
- `validate_preview_duration(path)` → (bool, int_seconds)
- `validate_preview_size(path)` → (bool, int_bytes)
- `find_preview_file(clip_id, video_data)` → Path or None

### 2. `preview_generator.py`
**Purpose:** Generate missing previews from source video
**Functions:**
- `has_ffmpeg()` → bool
- `generate_preview(source_video, output_path, duration)` → bool
- `extract_keyframe(source_video, output_path, timestamp)` → bool
- `validate_generated_preview(path)` → bool
**Requires:** FFmpeg binary

### 3. `preview_config.py`
**Purpose:** Centralize preview configuration
**Provides:** All 12+ preview-related config options

### 4. `preview_tracking.py`
**Purpose:** Track which previews have been generated
**File:** `preview_status.txt`
**Functions:**
- `load_preview_status()` → Dict[clip_id, status]
- `save_preview_status(clip_id, status, path, duration)`
- `is_preview_generated(clip_id)` → bool
- `mark_preview_failed(clip_id, reason)`

### 5. Socket Protocol Extensions
**File:** `socket_protocol_command.py` + `socket_protocol_response.py`
**Changes:**
- Add commands: skip_preview, use_default_preview, preview_status
- Add StatusData fields: preview_processing_enabled, preview_queue_size, preview_current, preview_success_count, preview_fail_count, preview_skip_count

### 6. `preview_processor.py`
**Purpose:** Phase 0 orchestrator - validate/generate all previews before login
**Workflow:**
1. Load batch of video entries
2. For each: validate/generate preview
3. Track results
4. Report to GUI
5. Return batch ready for upload

### 7. Enhanced `shared_log.py`
**Purpose:** Add preview metrics to TUI
**New metrics:**
- preview_events counter
- preview_success_rate
- preview_avg_generation_time
- preview_failures_list

## Recommended Architecture

```
PHASE 0: Pre-Processing (BEFORE login)
├── Load video entries for batch
├── validate_or_generate_preview(each video)
│   ├── Check if preview exists
│   ├── If not: generate from source video
│   └── Track result (success/fail/skip)
├── Report preview status to GUI/socket
└── Save preview_status.txt

PHASE 1: Login (unchanged)
├── manual_login(page)
└── smart_login_and_navigate_to_store(page)

PHASE 2: Upload (simplified, previews guaranteed)
├── For each video in batch:
│   ├── Check GUI commands (pause/skip/quit)
│   ├── upload_single_video(page, video)
│   │   └── Preview guaranteed to exist or marked skip
│   └── wait_for_next_upload()  [accounts for preview time]
```

## Three Implementation Options

| Aspect | Option A: Validate Only | Option B: Generate (Recommended) | Option C: On-Demand (Worst) |
|--------|---|---|---|
| When | Phase 0 | Phase 0 | Per-video in loop |
| What | Check previews | Generate missing | Generate on upload |
| Blocking | No | No (parallel) | Yes (blocks loop) |
| FFmpeg | Not needed | Required | Required |
| Complexity | Low | Medium | High |
| GUI Impact | Minimal | Medium (progress) | High (freezes) |
| Error Recovery | Easy | Medium | Hard |

**Recommendation:** Option B (Phase 0 generation)
- All preview work outside upload loop
- Parallel processing with FFmpeg
- Early failure detection
- Full GUI status integration
- Predictable batch timing

## Key Files to Modify

| File | Lines | Change | Priority |
|------|-------|--------|----------|
| `upload_code.py` | 54-71 | Add 12 CONFIG options | CRITICAL |
| `upload_code.py` | 1779 | Add Phase 0 before login | CRITICAL |
| `upload_code.py` | 866-886 | Simplify (preview guaranteed) | HIGH |
| `upload_code.py` | 1870 | Account preview time in spreading | MEDIUM |
| `socket_protocol_command.py` | 15 | Add preview commands | HIGH |
| `socket_protocol_response.py` | ~95 | Add preview status fields | HIGH |
| `shared_log.py` | - | Add preview metrics | MEDIUM |

## Success Criteria

- [ ] All 3,976 videos have preview validated before upload attempt
- [ ] Users can control preview behavior via socket/GUI
- [ ] Failed preview generation doesn't break uploads
- [ ] Preview state tracked (can resume on failure)
- [ ] Preview time accounted for in batch spreading
- [ ] Batch preprocess time visible to users
- [ ] Zero silent failures (all errors surfaced)

## Critical Error Cases

**Case 1: Source video missing**
- Current: Crash at upload
- Better: Detect in Phase 0, skip with warning

**Case 2: Preview format invalid**
- Current: Upload fails, user sees error
- Better: Validate in Phase 0, re-encode or skip

**Case 3: Preview too large (>500MB)**
- Current: Browser timeout, batch stalls
- Better: Detect in Phase 0, reject or re-encode

**Case 4: FFmpeg not installed**
- Current: Crash during generation
- Better: Check on startup, disable preview generation with warning

**Case 5: SAMPLE_DIR read-only**
- Current: Permission error writing generated preview
- Better: Use separate `PREVIEW_OUTPUT_DIR` with write permissions

## References

- **Detailed Analysis:** `/PREVIEW_INTEGRATION_ADVERSARIAL_REVIEW.md` (623 lines)
- **Executive Summary:** `/PREVIEW_INTEGRATION_FINDINGS.txt` (563 lines)
- **Current Code:** `upload_code.py:866-886`
- **Socket Protocol:** `socket_protocol_command.py`, `socket_protocol_response.py`

## Next Steps

1. **Decision:** Validate-only or generate previews? (affects FFmpeg dependency)
2. **Design:** Directory structure for generated previews
3. **Architecture:** Phase 0 processing workflow
4. **Socket:** Extend commands and status data
5. **Config:** Add 12 new config options
6. **Implementation:** Create the 7 missing modules
7. **Integration:** Refactor `upload_code.py` main() loop
8. **Testing:** Cover all 5 critical error cases

---

**Status:** Architectural gaps identified, recommendations provided, awaiting product decision on preview handling strategy.
