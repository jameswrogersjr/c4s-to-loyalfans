# Adversarial Code Integration Review: Preview Video Handling

**Date:** 2026-01-26
**Focus:** Preview video processing integration points in `upload_code.py`
**Reviewed Code:** Lines 866-886 (preview handling in `upload_single_video()`)

---

## CRITICAL FINDINGS

### 1. MISSING PRE-PROCESSING LAYER

**Current Implementation (Lines 866-886):**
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

**ADVERSARIAL ATTACK:**
- **What if preview doesn't exist?** → Silently continues (no preprocessing)
- **What if preview is corrupted?** → Browser/LoyalFans upload fails mid-stream
- **What if preview format invalid?** → LoyalFans rejects, stops entire upload sequence
- **What if preview too large (>500MB)?** → Upload hangs, blocks batch processing
- **What if preview too long (>90s)?** → LoyalFans rejects at button click time

**Missing Component:** A pre-processing module that:
1. Validates preview existence BEFORE upload attempt
2. Validates format (must be MP4, WebM, or GIF)
3. Validates duration (≤90 seconds)
4. Validates file size (≤500MB)
5. Optionally re-encodes invalid previews
6. **Tracks which clips have been processed vs need generation**

---

### 2. INTEGRATION POINT AMBIGUITY - WHERE SHOULD PROCESSING HAPPEN?

**Question:** Should preview generation be:

#### Option A: Inline in `upload_single_video()` (WORST)
```python
def upload_single_video(page, video_data):
    # ... existing code ...

    # PRE-PROCESSING HERE?
    if not preview_exists(video_data):
        process_and_generate_preview(video_data)  # Blocking, in UI thread

    # ... continue with upload ...
```

**Problems:**
- Blocks Playwright thread during processing (1-5 seconds per video)
- GUI becomes unresponsive
- Can't be cancelled/paused (processing in progress)
- No parallel processing across batch
- Socket server status updates stall (status_provider is blocking)

#### Option B: Separate module, called per-video (MODERATE)
```python
# preview_processor.py
def ensure_preview(clip_id, video_data):
    if preview_exists(video_data):
        return  # Already have it

    # Generate preview from main video file
    main_video = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
    generate_preview(main_video)

# In upload_code.py
result = upload_with_retries(page, video, max_attempts=3)
```

**Problems:**
- Still blocks per-video in main loop
- Can't leverage batch-level optimizations
- No parallelization possible

#### Option C: Pre-batch processing stage (BEST)
```python
# Phase 0: Pre-processing (BEFORE Phase 1 login)
while True:
    video_entries = load_video_entries()

    # PHASE 0: Pre-process all previews for batch
    for video in video_entries:
        ensure_preview_exists(video)  # Non-blocking validation

    # PHASE 1: Login
    manual_login(page)

    # PHASE 2: Upload with confidence previews exist
    for video in video_entries:
        upload_single_video(page, video)  # Just upload, don't generate
```

**Advantages:**
- Validates ALL previews before starting browser
- Early failure detection
- No blocking in upload loop
- Can use multiprocessing for encoding
- Friendly GUI/socket status updates
- Batch-level error recovery

---

### 3. DIRECTORY STRUCTURE PROBLEM

**Current Assumption:**
```python
CONFIG = {
    "VIDEO_DIR": "lmedia/clips",           # Full-size videos (source)
    "SAMPLE_DIR": "lmedia/clip_images",    # Preview videos (read-only?)
    "IMAGE_DIR": "lmedia/all_by_file_name_complete_files_files",  # Thumbnails
}
```

**Critical Issue:** `lmedia/clip_images` is **READ-ONLY** in real deployment:
- Contains `.gif` and `.mp4` files (existing previews from C4S)
- Many videos may NOT have previews
- **Where do we write newly generated previews?**

**Current Code Assumption:**
"Previews already exist in `SAMPLE_DIR` with same filename stem"

**ADVERSARIAL SCENARIOS:**
1. **User migrates clips** but only copies clips, not previews
   - Code silently skips preview (no upload)
   - LoyalFans shows blank preview tile
   - User frustrated, doesn't know why

2. **User regenerates previews from main videos**
   - Where do they go? Code doesn't specify
   - If `SAMPLE_DIR` is read-only, they can't be written there
   - Code must either:
     - Accept writes to `SAMPLE_DIR` (breaks isolation)
     - Use a separate `PROCESSED_PREVIEW_DIR` (new config option)

3. **Storage layout ambiguity**
   ```
   lmedia/
   ├── clips/                          # Source: full videos (3,976 files)
   ├── clip_images/                    # Existing: C4S previews (partial coverage)
   ├── all_by_file_name_complete_files_files/  # Thumbnails
   ├── processed_previews/             # NEW: Where to put generated previews?
   ├── preview_cache/                  # Or here?
   ├── clip_previews_generated/        # Or here?
   ```

---

### 4. SOCKET IPC INTEGRATION - MISSING PREVIEW COMMANDS

**Current Socket Commands** (`socket_protocol_command.py`):
```python
VALID_COMMANDS = frozenset({
    "pause",      # Pause uploads
    "resume",     # Resume from pause
    "skip",       # Skip current video
    "stop",       # Stop (like quit)
    "quit",       # Exit completely
    "status",     # Get status
    "start",      # Start batch
})
```

**CRITICAL GAP:** No preview-related commands:
- No way to tell upload_code "skip preview generation"
- No way to tell upload_code "use default preview"
- No way to tell upload_code "retry preview processing"
- No way for GUI to display "preview processing 45%" status

**Needed Commands:**
```python
VALID_COMMANDS = frozenset({
    # Existing commands...

    # NEW: Preview control
    "skip_preview",           # Skip this preview, use default
    "set_preview_dir",        # {"path": "/custom/preview/dir"}
    "preview_status",         # Request preview processing stats
    "enable_preview_gen",     # {"enabled": true/false}
})
```

**Status Data Enhancement** (`socket_protocol_response.py`):
```python
@dataclass
class StatusData:
    # ... existing fields ...

    # NEW: Preview processing info
    preview_processing_enabled: bool = False
    preview_queue_size: int = 0
    preview_current: Optional[str] = None
    preview_success_count: int = 0
    preview_fail_count: int = 0
    preview_skip_count: int = 0
```

---

### 5. BATCH SPREADING LOGIC INTERACTION

**Current Implementation (Lines 332-408):**
```python
def wait_for_next_upload(current_idx, total_count):
    """Wait between uploads if spreading is enabled."""
    delay = calculate_inter_upload_delay()  # Calculate based on batch size

    # Interruptible wait with command checking
    while remaining > 0:
        time.sleep(1.0)
        cmd = check_gui_commands()  # Check for pause/skip/quit
```

**ADVERSARIAL QUESTION:** Does preview processing time count toward spread delay?

**Scenario:**
```
CONFIG = {
    "BATCH_SIZE": 10,
    "BATCH_SPREAD_HOURS": 1,  # Spread 10 videos over 60 minutes = 6 min gap
}

Timeline:
- Video 1: upload succeeds (upload: 30s, preview: 2s total)
- Wait: 6 minutes (should sleep 6 min)
- Video 2: upload succeeds

PROBLEM: If preview processing takes 2s BEFORE we measure the upload time:
- Does the 2s count toward the 6-minute spread delay?
- Or is preview "prep work" outside the spread calculation?
```

**Current Code Behavior:**
- `wait_for_next_upload()` called AFTER successful upload
- Returns immediately if spreading disabled
- **Does NOT account for preview processing time**

**Issue:** If preview generation becomes synchronous (Option B above):
```python
# Per-video processing (Option B)
for idx, video in enumerate(video_entries):
    ensure_preview_exists(video)    # Generates preview (2-10s)
    result = upload_with_retries(page, video)  # Uploads (30-60s)
    if result == True:
        success_count += 1
        wait_for_next_upload(idx, len(video_entries))  # Waits 6 minutes

# Total time per video: prep(5s) + upload(45s) + wait(360s) = ~410s
# But CONFIG intended: 60 min / 10 videos = 360s per video
# RESULT: Spreads even WIDER than intended because preview time adds overhead
```

**Solution:** Either:
1. Include preview processing in inter-upload delay calculation
2. Do all preview processing in Phase 0, BEFORE spread calculations start
3. Run preview processing in background thread, parallel to uploads (complex)

---

### 6. LOGGING SYSTEM IMPACT

**Current Logging** (`upload_code.py` lines 42-48):
```python
log_file = f'loyalfans_upload_{datetime.now().strftime("%Y%m%d_%H%M%S")}.log'
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(message)s",
    handlers=[logging.FileHandler(log_file), logging.StreamHandler()],
)
```

**Issues with Preview Processing Logging:**
1. **Where are preview generation messages logged?**
   - Separate file? (hard to correlate with upload flow)
   - Same file? (interleaved, hard to follow)

2. **Shared log module not aware of previews** (`shared_log.py`):
   - TUI doesn't know about preview processing
   - GUI can't display "Processing preview for clip 5001"
   - No way to track preview success/failure rates separately

3. **Timing information missing:**
   ```
   Current: "2026-01-26 12:34:56 - INFO - Uploading preview video: /path/to/file.mp4"
   Missing: "2026-01-26 12:34:43 - INFO - Generating preview for clip 5001 (took 5.2s)"
   ```

**Needed Enhancement:**
```python
def log_preview_event(clip_id, event, duration_ms=None, details=None):
    """Log preview-specific events for metrics."""
    msg = f"Preview[{clip_id}] {event}"
    if duration_ms:
        msg += f" ({duration_ms}ms)"
    if details:
        msg += f" - {details}"
    logging.info(msg)

    # Also update shared metrics
    if SHARED_LOG_AVAILABLE:
        shared_log.increment_counter('preview_events')
```

---

### 7. GUI CONTROL INTEGRATION - PAUSE/RESUME/SKIP DURING PROCESSING

**Critical Question:** What happens if user clicks "Skip" while processing preview?

**Current Code Flow:**
```python
# upload_code.py:725-755
def upload_single_video(page, video_data):
    cmd = check_gui_commands()  # Check ONCE at start
    if cmd["action"] == "skip":
        return 'skip'
```

**Problem:** Command check ONLY happens at start of `upload_single_video()`, but preview processing hasn't happened yet!

**Scenario:**
1. User starts batch, processing begins
2. Preview for video #7 starts generating (2-5 seconds)
3. User clicks "Skip" while preview is generating
4. Skip command stuck in queue, ignored
5. Browser upload starts, user sees video #7 uploading (surprise!)
6. Skip command finally processed too late (during upload, not preview)

**Needed Fix:**
```python
def upload_single_video(page, video_data):
    global CURRENT_VIDEO
    CURRENT_VIDEO = video_data

    update_gui_status(video_data=video_data)

    # CHECK FOR COMMANDS BEFORE PREVIEW PROCESSING
    cmd = check_gui_commands()
    if cmd:
        if cmd["action"] == "skip":
            add_to_skip_list(video_data["clip_id"])
            return 'skip'
        elif cmd["action"] == "pause":
            # Wait for resume BEFORE preview generation
            while True:
                time.sleep(0.5)
                resume_cmd = check_gui_commands()
                if resume_cmd and resume_cmd["action"] == "resume":
                    break
        elif cmd["action"] == "quit":
            return 'quit'

    # NOW generate/validate preview
    ensure_preview_exists(video_data)  # NEW: Blocking validation

    # CONTINUE with existing upload code...
```

---

### 8. CONFIGURATION OPTIONS MISSING

**Current CONFIG**:
```python
CONFIG = {
    "LOYALFANS_URL": "https://www.loyalfans.com",
    "USERNAME": "...",
    "PASSWORD": "...",
    "DB_PATH": "clips.db",
    "VIDEO_DIR": "lmedia/clips",
    "SAMPLE_DIR": "lmedia/clip_images",
    "IMAGE_DIR": "lmedia/all_by_file_name_complete_files_files",
    "PROCESSED_FILE": "processed_clips.txt",
    "SKIP_FILE": "skip_list.txt",
    "DOMAIN_SKIP_FILE": "to_skip_domain",
    "HEADLESS": False,
    "HUMAN_DELAY_MIN": 20,
    "HUMAN_DELAY_MAX": 60,
    "ALLOW_MANUAL_LOGIN": True,
    "BATCH_SIZE": 10,
    "BATCH_SPREAD_HOURS": 0,
}
```

**MISSING CONFIG OPTIONS FOR PREVIEW HANDLING:**

| Option | Type | Purpose | Default | Notes |
|--------|------|---------|---------|-------|
| `PREVIEW_GENERATION_ENABLED` | bool | Enable/disable preview generation | False | Requires FFmpeg |
| `PREVIEW_OUTPUT_DIR` | str | Where to write generated previews | "lmedia/processed_previews" | Must be writable |
| `PREVIEW_DURATION_SECONDS` | int | Duration of generated preview | 10 | LoyalFans max: 90s |
| `PREVIEW_VIDEO_CODEC` | str | Codec for re-encoding | "h264" | Options: h264, vp9 |
| `PREVIEW_AUDIO_ENABLED` | bool | Include audio in preview | True | Smaller without audio |
| `PREVIEW_RESOLUTION_WIDTH` | int | Width of generated preview | 1280 | Source or lower |
| `PREVIEW_BITRATE_KBPS` | int | Bitrate for encoding | 500 | Affects file size |
| `PREVIEW_TRACKING_FILE` | str | Track which clips have previews | "preview_generated.txt" | For resuming |
| `PREVIEW_PROCESSING_MODE` | str | How to generate | "phase0_only" | Options: phase0_only, on_demand, background |
| `PREVIEW_TIMEOUT_SECONDS` | int | Max time per preview generation | 30 | Abort if exceeds |
| `FFMPEG_PATH` | str | Path to FFmpeg binary | "/usr/bin/ffmpeg" | Must be installed |
| `FFMPEG_THREADS` | int | Parallel encoding threads | 2 | CPU usage control |

---

### 9. TRACKING WHICH CLIPS NEED PREVIEW GENERATION

**Current System:**
```python
CONFIG = {
    "PROCESSED_FILE": "processed_clips.txt",  # Track uploaded clips
    "SKIP_FILE": "skip_list.txt",             # Track failed clips
}
```

**Missing:** File to track which clips have preview files vs need generation

**Adversarial Scenario:**
```
Session 1:
- Load clips 1-10
- Preview for clips 1-7 exist in SAMPLE_DIR
- Skip clips 8-10 (no preview)
- Upload clips 1-7
- Exit

Session 2 (next day):
- Load clips 1-10 again (clips 1-7 already processed)
- Check for previews: clips 1-7 still exist
- Upload clips 1-7 again? No, already in processed_clips.txt
- But now attempt to load clips 8-10
- Still no preview for 8-10
- Skip again? Or force generate?

PROBLEM: No way to know "we tried to generate preview for clip 8 already"
```

**Needed Tracking File:**
```
# preview_status.txt
clip_id,status,path,size_bytes,generated_date,generation_duration_ms

5001,exists,lmedia/clip_images/file1.mp4,45000000,2026-01-20,0
5002,generated,lmedia/processed_previews/file2.mp4,3500000,2026-01-26,4523
5003,failed_timeout,None,-1,2026-01-26,30000
5004,missing_source,None,-1,2026-01-26,0
5005,skipped_manual,None,-1,2026-01-26,0
```

---

### 10. ERROR HANDLING - WHAT IF PREVIEW GENERATION FAILS?

**Current Code (Lines 877-886):**
```python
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

**CRITICAL ISSUE:** Exception is caught but upload continues anyway!

```python
# Line 886 logs error, but...
# Line 941 continues: page.get_by_role("button", name="Post to Video Store").click()
```

**Scenario:**
```
1. Preview upload fails (e.g., network error, format rejection)
2. Exception caught, logged, IGNORED
3. User POST TO VIDEO STORE without preview
4. Video uploaded successfully but WITHOUT preview
5. User blames the tool ("why no preview?")
6. Tool silently succeeded (from upload_code perspective)
```

**Better Handling:**
```python
if preview_file_found:
    try:
        page.get_by_role(
            "button", name=" Upload custom preview video"
        ).set_input_files(str(preview_file_found))
        page.wait_for_timeout(get_human_delay() * 2)
        logging.info("Preview upload successful")
    except Exception as e:
        logging.error("Preview upload failed: %s", e)

        # Ask user what to do
        print(f"\n{'='*60}")
        print(f"Preview upload failed for: {video_data['title']}")
        print(f"Error: {e}")
        print(f"{'='*60}")
        print("Options:")
        print("  c - Continue without preview")
        print("  r - Retry preview upload")
        print("  s - Skip this video entirely")
        print("  q - Quit")

        choice = input("Your choice: ").strip().lower()
        if choice == 'r':
            # Retry logic...
            pass
        elif choice == 's':
            return 'skip'
        elif choice == 'q':
            raise KeyboardInterrupt("User quit after preview error")
        # else 'c': continue without preview (implicit)
```

---

## SUMMARY TABLE: INTEGRATION POINT ANALYSIS

| Integration Point | Current Status | Issues | Criticality |
|---|---|---|---|
| **File path resolution** | Inline at lines 867-875 | No preprocessing, silent failure | CRITICAL |
| **Directory structure** | CONFIG["SAMPLE_DIR"] | Read-only assumption, no output dir | HIGH |
| **Socket IPC commands** | No preview commands | Can't control preview behavior | HIGH |
| **Status reporting** | Only upload progress | No preview progress visible to TUI/GUI | MEDIUM |
| **Batch spreading** | After upload only | Doesn't account for preview time | MEDIUM |
| **GUI pause/resume/skip** | Checked once at upload start | Too late for preview cancel | HIGH |
| **Logging system** | Inline to main log | No preview metrics/timeline | MEDIUM |
| **Error handling** | Exception caught, ignored | Silent failure, broken uploads | CRITICAL |
| **Configuration** | No preview options | Can't customize behavior | HIGH |
| **Tracking state** | No preview state file | Can't resume, no retry info | MEDIUM |

---

## RECOMMENDED ARCHITECTURE

### PHASE 0: Pre-Processing (BEFORE login)
```
load_video_entries()
  ↓
validate_preview_existence()
  ├─ Check: preview exists in SAMPLE_DIR?
  ├─ Check: preview format valid (mp4/webm/gif)?
  ├─ Check: preview duration ≤90s?
  ├─ Check: preview size ≤500MB?
  └─ Action: Generate missing/invalid previews OR mark skip
  ↓
save_preview_status(tracking_file)
  ↓
report_preview_issues_to_gui()
```

### PHASE 1: Login (unchanged)
```
smart_login_and_navigate_to_store(page)
```

### PHASE 2: Upload (with confidence previews exist)
```
for video in video_entries:
  check_gui_commands()  # Pause/skip/resume
  upload_single_video(page, video)  # Simplified, preview guaranteed to exist
  wait_for_next_upload()
```

---

## IMPLEMENTATION MODULES NEEDED

1. **`preview_validator.py`** - Validate existing previews
2. **`preview_generator.py`** - Generate missing previews (requires FFmpeg)
3. **`preview_config.py`** - Preview-specific configuration
4. **`preview_tracking.py`** - Track preview generation status
5. **Enhanced `socket_protocol_*.py`** - Add preview commands and status fields
6. **Enhanced `shared_log.py`** - Add preview metrics reporting

---

## CONCLUSION

The current preview handling at lines 866-886 is a **symptom of deeper architectural issues**:

1. **No preprocessing phase** - assumes previews always exist
2. **No directory structure** for generated previews
3. **No socket IPC support** for preview operations
4. **No configuration options** for preview behavior
5. **No tracking** of preview generation attempts
6. **No error recovery** for preview upload failures
7. **No GUI integration** for preview progress
8. **No batch optimization** that accounts for preview time

**Recommendation:** Before implementing preview generation, design a complete preview handling system that integrates cleanly with:
- IPC (socket commands + status)
- Configuration (all preview options)
- Tracking (resume on restart)
- Logging (metrics + timeline)
- GUI (progress + control)
- Batch logic (timing accounting)

The inline approach at lines 866-886 should be refactored into a Phase 0 pre-processing stage that validates/generates ALL previews before any browser automation begins.
