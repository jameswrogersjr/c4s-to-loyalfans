# Adversarial Review: Error Handling in LoyalFans Upload System

**Date:** 2026-01-26
**Reviewer Role:** Adversarial Security & Reliability Engineer
**Focus:** Error handling gaps, recovery strategy failures, and failure mode cascade effects

---

## Executive Summary

The current error handling implementation is **fragmented and inconsistent** across the system. While the code includes extensive try-catch blocks and logging, there are **critical gaps in:**

1. **Preview file handling** - No validation, timeout, or recovery
2. **Error taxonomy** - No systematic classification of failure types
3. **User notification** - Silent failures, unclear error messages
4. **Partial failure recovery** - No rollback for partial uploads
5. **State consistency** - No recovery mechanism after crashes
6. **Retry strategy** - Naive retry logic without backoff or circuit breaking

**Verdict:** The system will silently fail on many error conditions, leaving uploads in inconsistent states and users confused about what happened.

---

## Critical Error Handling Gaps

### 1. PREVIEW VIDEO HANDLING: Complete Vulnerability

**Location:** `upload_code.py:866-886`

#### Current Behavior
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

#### Adversarial Attacks (What Can Go Wrong)

**A1.1: Corrupted Preview File**
- **Problem:** File exists but is truncated or corrupted (0 bytes, invalid codec)
- **Current Handling:** Only checks file existence with `test_path.exists()`
- **Attack:** LoyalFans rejects corrupted file silently → upload proceeds without preview
- **User Impact:** Main video uploaded without preview, but user thinks preview was included
- **Logging Gap:** Only logs "upload completed successfully" - no verification that preview actually exists on server

**A1.2: Partial File Write During Creation**
- **Problem:** Preview file is being written while upload checks for it
- **Current Handling:** No file locking, no timestamp check
- **Attack:** Upload starts on 90% complete file → corrupt preview uploaded
- **Recovery:** None - clip already in database as processed

**A1.3: File Permissions Issues**
- **Problem:** File exists but is not readable (permissions 000)
- **Current Handling:** `test_path.exists()` returns True, but set_input_files() fails
- **Attack:** Network path becomes unmounted, file becomes inaccessible
- **Impact:** Exception caught, logged as "Failed to upload preview video" but upload continues
- **Question:** Does LoyalFans accept upload without preview? Or does entire upload fail?

**A1.4: Symlink Attack**
- **Problem:** Preview file is a symlink to sensitive file
- **Current Handling:** Follows symlink without validation
- **Attack:** Attacker creates symlink `lmedia/clip_images/test.mp4` → `/etc/passwd`
- **Risk:** Upload system reads and uploads sensitive file (if Playwright allows)
- **Validation Needed:** Resolve symlinks and validate they stay within expected directory

**A1.5: File Size Explosion**
- **Problem:** Preview file is huge (10GB video instead of MB clip)
- **Current Handling:** No file size checks
- **Attack:** Filesystem filled during upload, browser crashes, connection timeout
- **Recovery:** None - network resources exhausted

**A1.6: FFmpeg Scenarios (If Preview Is Generated)**
- **Problem:** If preview is meant to be generated from main video:
  - FFmpeg process hangs indefinitely
  - FFmpeg claims success but produces 0-byte file
  - FFmpeg crashes (OOM, segfault)
  - Output file has codec incompatibility with LoyalFans
- **Current Handling:** No preview generation code visible - preview files assumed to exist
- **Question:** How are preview files created? Are they pre-generated or on-demand?

**A1.7: Race Condition Between Upload Phases**
- **Problem:** Preview uploading happens AFTER main video upload
- **Consequence:** Main video is already in database even if preview fails
- **User Expectation:** "Preview upload failed" means don't mark as processed
- **Current Behavior:** Already marked processed on line 956 (`save_processed_clip`)
- **Impact:** User cannot retry preview without re-uploading entire main video

### 2. TIMEOUT AND HANGING SCENARIOS

**Location:** `upload_code.py:883` and various `page.wait_for_timeout()` calls

#### Critical Gaps

**A2.1: No Timeout on Preview Upload**
```python
page.wait_for_timeout(get_human_delay() * 2)  # Default 40-120ms!
logging.info("Preview video upload completed successfully")
```
- **Problem:** `wait_for_timeout()` is NOT waiting for upload to complete - it just waits for ~120ms
- **What's happening:** Code logs "completed successfully" based on timeout, not actual completion
- **Attack:** Upload still in progress when next action happens, browser confusion
- **Real behavior:** Should wait for upload progress indicator or HTTP completion

**A2.2: FFmpeg Hanging (If Preview Generation)**
- **Problem:** If previews are generated, FFmpeg can hang:
  - Corrupted video file causes infinite loop
  - Network filesystem goes offline mid-read
  - System OOM causes kernel to hang process
- **Current Handling:** None visible
- **Needed:** Process timeout (e.g., 30 seconds max, kill if exceeded)

**A2.3: No Validation of Output File Playability**
- **Problem:** FFmpeg reports success, file exists, but:
  - File is empty (0 bytes)
  - File is truncated (incomplete)
  - File has wrong codec (unplayable by LoyalFans)
  - File is corrupted (sector errors)
- **Current Handling:** Just check `exists()`
- **Verification Needed:**
  - File size > minimum threshold
  - File magic bytes validate format
  - Optional: ffprobe to verify streams exist

---

## Error Taxonomy: Structured Classification Needed

The system conflates many error types with undifferentiated logging. Need classification:

### Error Type Hierarchy

```
UploadError
├── PreviewError
│   ├── PreviewNotFoundError      (no file exists)
│   ├── PreviewCorruptionError    (file exists but invalid)
│   ├── PreviewTimeoutError       (generation/upload took too long)
│   ├── PreviewAccessError        (permission denied, unmounted FS)
│   ├── PreviewFFmpegError        (generation failed)
│   └── PreviewValidationError    (file fails playability check)
│
├── MainVideoError
│   ├── VideoNotFoundError
│   ├── VideoCorruptionError
│   ├── VideoUploadTimeoutError
│   └── VideoAccessError
│
├── CoverImageError
│   ├── ImageNotFoundError
│   ├── ImageCorruptionError
│   └── ImageAccessError
│
├── FormFillError
│   ├── FormElementNotFound
│   ├── FormValidationError
│   ├── ForbiddenContentError     (content policy violation)
│   └── FormTimeoutError
│
├── PublishError
│   ├── PublishFormError
│   ├── PublishTimeoutError
│   └── PublishForbiddenError
│
├── BrowserError
│   ├── BrowserCrashError
│   ├── BrowserDisconnectError
│   ├── PageNavError
│   └── AuthenticationError
│
├── NetworkError
│   ├── ConnectionTimeoutError
│   ├── ConnectionResetError
│   └── DnsResolutionError
│
└── StateError
    ├── InconsistentStateError    (recovery needed)
    ├── PartialUploadError        (some resources uploaded, some failed)
    └── RollbackNeededError       (must undo partial upload)
```

### Current Classification (What We Have)

The code has scattered exception handling:
```python
except FileNotFoundError as e:      # Only for main video, not preview
except Exception as e:               # Catch-all (BAD PRACTICE)
```

Most errors are just lumped into generic `Exception` catches with one-line logging.

---

## User Notification Gaps

### Problem: Users Don't Know What Failed

**Scenario:** Preview upload fails at 95% completion

**What User Expects to See:**
```
ERROR: Preview video upload failed for clip 12345
  File: lmedia/clip_images/test.mp4 (5.2MB)
  Reason: Connection timeout after 30 seconds
  Action: Will retry preview upload in 5 seconds...
```

**What Actually Gets Logged:**
```
ERROR: Failed to upload preview video: 500 Internal Server Error
```

The error message tells us:
- Server returned 500 error
- But WHY? (network problem? file too large? codec unsupported?)
- Should we retry? (maybe)
- Is the clip compromised? (maybe)

---

## Partial Failure and Rollback Scenarios

### A3.1: Preview Created but Upload Fails

**Current Flow:**
```
1. Main video uploaded → marked processed ✓ (line 956)
2. Cover image uploaded → logged only ✓ (line 864)
3. Preview uploaded → logged only (lines 878-886)
4. Tags added
5. Price set
6. Publish
```

**Failure Scenario:** Preview upload fails (exception at line 886)
- Main video is ALREADY uploaded
- Main video is ALREADY in LoyalFans database
- Clip is ALREADY marked as processed
- Upload continues to tags/price/publish even though preview failed

**Problem:** No way to retry preview alone or mark clip for retry

**Needed:** Either:
- Don't mark processed until ALL parts succeed, OR
- Have separate retry queue for "missing preview" clips

### A3.2: Publish Succeeds But Tags Fail

**Current Flow:**
```
try:
    # Upload main, cover, preview
    # Add tags (lines 889-920)
    # Set price (lines 922-938)
    # Publish (lines 941-947)
    save_processed_clip(video_data["clip_id"])  # Line 956
except Exception as e:
    capture_error_modal(page, video_data)
    return False
```

**Failure Scenario:** Tag addition fails
- Exception caught at line 970
- Clip is NOT saved as processed
- Clip will be retried
- BUT main video was already uploaded!
- LoyalFans will see duplicate when retried

**Problem:** Some uploads are idempotent (if clip_id exists, update), others aren't

### A3.3: What Happens to LoyalFans Database State?

**Critical Question:** When preview upload fails:
1. Does LoyalFans API accept upload without preview? (probably yes)
2. Does video appear in store without preview? (probably yes)
3. Can user edit/add preview later? (maybe?)
4. What if retry uploads different preview? (which wins?)

**Current Assumption:** Not documented - code assumes preview is optional

---

## Logging and Observability Gaps

### A4.1: No Request Correlation IDs

**Problem:** When multiple previews fail, can't trace which failures are related
```
ERROR: Failed to upload preview video: Connection timeout
ERROR: Failed to upload preview video: Connection timeout
ERROR: Failed to upload preview video: Connection timeout
```

**Solution Needed:**
```
[req-12345] ERROR: Failed to upload preview video: Connection timeout
[req-12345]   Clip ID: 5678
[req-12345]   File: test.mp4 (5.2MB)
[req-12345]   Action: Will retry in 5 seconds...
[req-12346] INFO: Preview upload succeeded for clip 5679
```

### A4.2: Silent Skip on Preview Not Found

**Location:** `upload_code.py:877`
```python
if preview_file_found:
    # Only logs if file exists
```

**Problem:** If preview file doesn't exist, NOTHING is logged
```python
# These are silently skipped:
- lmedia/clip_images/test.mp4 (not found)
- lmedia/clip_images/test.webm (not found)
- lmedia/clip_images/test.gif (not found)

# Result: User doesn't know preview was missing
```

**Needed:** Log at INFO level when preview is skipped due to missing file

### A4.3: No Timing Metrics

**Problem:** How long did preview upload take?
```python
logging.info("Preview video upload completed successfully")
# No timing info - we don't know if 0.5s or 50s
```

**Needed:**
```python
start_time = time.time()
# ... upload ...
elapsed = time.time() - start_time
logging.info(f"Preview upload completed in {elapsed:.1f}s")
```

---

## Retry and Circuit Breaking Strategy

### A5.1: Current Retry Logic (Lines 1628-1678)

```python
def upload_with_retries(page, video_data, max_attempts=3):
    attempt = 1
    while attempt <= max_attempts:
        # Try upload
        result = upload_single_video(page, video_data)
        if result is not False:
            return True
        time.sleep(2)  # Fixed 2-second delay
        attempt += 1
    return False
```

**Problems:**
1. **No backoff:** Same retry at 2s, 4s, 6s - exponential backoff better for transient failures
2. **No differentiation:** Retries same on network error AND authorization error
3. **No circuit breaker:** Keeps retrying even if server is down
4. **Browser state unknown:** Doesn't verify if browser is still responsive
5. **No metrics:** Can't tell if retry rate is increasing (sign of systemic issue)

### A5.2: What Should Retry? What Shouldn't?

**Should Retry:**
- Transient network errors (timeout, connection reset)
- Temporary server errors (500, 503)
- Brief resource exhaustion (browser pause, CPU spike)

**Should NOT Retry:**
- File not found (configuration problem)
- Forbidden content error (clip has illegal words)
- Authentication failure (credentials invalid)
- Symlink/path traversal issues (security problem)

**Current Code:** Retries EVERYTHING equally

### A5.3: Retry Backoff Strategy Needed

```python
def get_retry_backoff(attempt, error_type):
    """Exponential backoff with jitter"""
    if error_type == "transient":
        # Fast retries for transient errors
        base_delay = 1 << attempt  # 2, 4, 8 seconds
        jitter = random.uniform(0, base_delay * 0.1)
        return base_delay + jitter
    elif error_type == "server_error":
        # Slower retries for server overload
        base_delay = 5 << attempt  # 10, 20, 40 seconds
        return base_delay
    else:
        # Don't retry unknown errors
        return None
```

---

## Validation and Consistency Checks

### A6.1: No File Validation Before Upload

**Current Behavior:**
```python
video_path = Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]
if not video_path.exists():
    raise FileNotFoundError(f"Video file not found: {video_path}")
# Immediately try to upload (no further validation)
```

**Missing Validations:**
1. **File size check:** Is it reasonable for a video?
   - Zero-byte files (no data)
   - Giant files (>100GB?) suspicious

2. **Magic bytes check:** Is it actually a video?
   - Uploaded JPG instead of MP4? (wrong extension)

3. **Codec compatibility:** Can LoyalFans handle this format?
   - Requires ffprobe: `ffprobe -show_streams -select_streams v test.mp4`

4. **Duration check:** Is video too short/long?
   - Duration 0 = corrupted
   - Duration > 24 hours = suspicious

### A6.2: No Preview Existence Guarantee

**Question:** Should preview be required or optional?

**Current Assumption:** Optional (no error if missing)

**But:** If user expects preview and it's not there:
- User sees blank preview thumbnail
- Clip looks broken
- User might report bug

**Needed:** Policy decision:
- Option A: Require preview (fail upload if missing)
- Option B: Optional preview (warn if missing, log clearly)
- Option C: Auto-generate from main video if missing

---

## Forbidden Content and Policy Violations

### A7.1: Detection and Handling

**Current:** Content check happens via sanitization (lines 603-632)
```python
sanitized_title = sanitize_text(video_data["title"], "title")
```

**But:** What if sanitization fails to catch something LoyalFans blocks?

**Scenario:**
1. Clip passes sanitization
2. Upload succeeds
3. LoyalFans content mod review rejects for "inappropriate content"
4. Clip is removed from store after 1-2 days
5. No API notification to system
6. System thinks clip is uploaded successfully
7. User confused why clip disappeared

**Needed:**
- Monitor for content rejection errors (error modal capture already exists)
- Distinguish "temporary rejection for review" vs "permanent violation"
- Add to separate "content_flagged.txt" list, NOT "processed_clips.txt"

### A7.2: Error Modal Capture (Lines 979-1115)

This is good:
```python
def capture_error_modal(page, video_data=None):
    """Capture text from any visible error modal"""
```

**But:** Only called from one place (line 972)
- Only called from `upload_single_video()` on exception
- Not called from `upload_with_retries()`
- Not called from cover image upload failures
- Not called from preview upload failures

**Gap:** Preview upload failures (line 886) don't capture error modal
```python
except Exception as e:
    logging.error("Failed to upload preview video: %s", e)
    # Missing: capture_error_modal(page, video_data)
```

---

## Browser State and Recovery

### A8.1: What If Browser Hangs?

**Current Handling:** `is_browser_closed_error()` (line 1614-1625)
```python
def is_browser_closed_error(error):
    """Check if an error indicates the browser/page is closed"""
    error_str = str(error).lower()
    fatal_indicators = [
        "browser has been closed",
        "target page, context or browser has been closed",
        "page has been closed",
        # ... etc
    ]
    return any(indicator in error_str for indicator in fatal_indicators)
```

**Problem:** Only handles browser CLOSED state

**What if:**
1. Browser hangs (not closed, just frozen)
   - Playwright timeout fires
   - But browser still running, consuming resources

2. Browser is unresponsive
   - Page doesn't respond to clicks
   - Network stuck but browser running

3. Browser memory leak
   - After 100 uploads, browser uses 10GB RAM
   - Next page load hangs due to GC

**Needed:** Health checks
```python
def is_browser_healthy(page):
    """Check if browser is responsive"""
    try:
        # Simple health check - evaluate JS
        result = page.evaluate("1 + 1")
        return result == 2
    except:
        return False
```

### A8.2: Page Navigation State

**Question:** What happens if page navigation fails?

**Scenario:**
1. User in middle of upload
2. Page.goto() fails (network down)
3. Current page state unknown
4. Next action might be on wrong page

**Needed:**
```python
def verify_page_state(page):
    """Verify we're on expected page"""
    expected_url = "https://www.loyalfans.com/store"
    max_redirects = 3

    for attempt in range(max_redirects):
        if expected_url in page.url:
            return True
        page.goto(expected_url)
        time.sleep(1)

    raise RuntimeError(f"Cannot reach {expected_url}")
```

---

## Session State and Persistence

### A9.1: What If Server Crashes Mid-Upload?

**Current Behavior:**
1. Clip marked as processed → stored in processed_clips.txt
2. Main video uploaded to LoyalFans
3. Preview upload fails → exception
4. Clip never retried (already in processed list)

**Problem:** System crashes or restart before "processed" write
- processed_clips.txt not flushed to disk
- System restarts
- Clip retried, causing duplicate in LoyalFans

**Needed:** Flush after each write
```python
def save_processed_clip(clip_id):
    """Save a processed clip ID with guaranteed persistence"""
    processed_file = CONFIG["PROCESSED_FILE"]
    try:
        with open(processed_file, "a", encoding="utf-8") as f:
            f.write(f"{clip_id}\n")
            f.flush()  # CRITICAL: force to disk
            os.fsync(f.fileno())  # CRITICAL: sync filesystem
```

### A9.2: Transaction Semantics Needed

**Ideal behavior:**
```
1. Upload main video
2. Upload preview
3. Upload cover image
4. Fill metadata
5. Publish
6. Mark processed  ← Only after ALL succeed
```

**Current behavior:**
```
1. Upload main video → marked processed immediately (line 956)
2. Upload preview (may fail, but already marked processed)
3. Upload cover image (may fail, but already marked processed)
```

---

## FFmpeg Specific Scenarios (If Applicable)

### A10.1: FFmpeg Process Management

**Questions to Answer:**
1. Are previews pre-generated or created on-demand?
2. If on-demand, what's the current implementation?
3. What happens if FFmpeg:
   - Hangs (corrupted input)
   - Crashes (OOM)
   - Produces invalid output
   - Takes > 5 minutes
   - Needs disk space but filesystem full

### A10.2: Resource Exhaustion

**Scenario:** Creating 1000 previews from 1000 videos
- Each FFmpeg process uses 500MB RAM
- Disk fills up during creation
- Network filesystem goes down during reads

**Needed:**
- Per-process timeout (30 seconds)
- Resource monitoring (disk space > 5GB available?)
- Process cleanup on timeout (kill -9)
- Fallback (skip preview if generation fails?)

---

## Recommended Error Handling Architecture

### Phase 1: Classify All Errors

Create `error_types.py`:
```python
class UploadError(Exception):
    """Base class for upload errors"""
    is_retryable = False
    is_user_fixable = False
    is_preview_related = False

class PreviewNotFoundError(UploadError):
    """Preview file missing - optional, skip"""
    is_retryable = False
    is_user_fixable = True  # User can add preview

class PreviewCorruptionError(UploadError):
    """Preview file invalid"""
    is_retryable = False
    is_user_fixable = True

class PreviewTimeoutError(UploadError):
    """Preview upload took too long"""
    is_retryable = True  # Network issue
    is_preview_related = True

class ForbiddenContentError(UploadError):
    """Content policy violation"""
    is_retryable = False
    is_user_fixable = True  # User must fix content
```

### Phase 2: Instrument All Operations

```python
def upload_preview_with_telemetry(page, preview_path):
    """Upload preview with comprehensive error handling"""
    start_time = time.time()

    try:
        # Pre-upload validation
        validate_preview_file(preview_path)

        # Perform upload
        page.get_by_role("button", name=" Upload custom preview video").set_input_files(str(preview_path))

        # Wait for completion (not just timeout!)
        wait_for_preview_upload_completion(page, timeout=60)

        # Post-upload validation
        verify_preview_exists_on_server(page)

        elapsed = time.time() - start_time
        logging.info(f"Preview upload succeeded in {elapsed:.1f}s")
        return True

    except FileNotFoundError as e:
        logging.warning(f"Preview file not found: {preview_path} - skipping")
        return None  # None = skipped, not failed

    except PreviewCorruptionError as e:
        logging.error(f"Preview file corrupted: {e}")
        add_to_skip_list(video_id, reason="corrupted_preview")
        return False  # Don't retry

    except PreviewTimeoutError as e:
        logging.error(f"Preview upload timeout: {e}")
        raise  # Will be caught by retry logic

    except Exception as e:
        logging.error(f"Unexpected preview error: {e}")
        capture_error_modal(page, video_data)
        raise
```

### Phase 3: Implement Retry Logic

```python
def upload_with_smart_retries(page, video_data):
    """Upload with error classification and smart retries"""
    max_attempts = {
        "transient": 3,
        "server": 2,
        "user_fixable": 1,  # Don't retry user fixable errors
    }

    for attempt in range(max_attempts["transient"]):
        try:
            result = upload_single_video(page, video_data)
            return result

        except PreviewTimeoutError as e:
            # Transient error - exponential backoff
            delay = (2 ** attempt) + random.randint(0, 5)
            logging.warning(f"Preview timeout, retrying in {delay}s...")
            time.sleep(delay)

        except ForbiddenContentError as e:
            # Don't retry - user must fix
            logging.error(f"Content violation - skipping: {e}")
            add_to_skip_list(video_data["clip_id"], reason="forbidden_content")
            return False

        except FileNotFoundError as e:
            # Config problem - don't retry
            logging.error(f"File configuration error: {e}")
            add_to_skip_list(video_data["clip_id"], reason="missing_file")
            return False

        except Exception as e:
            logging.error(f"Unknown error: {e}")
            raise
```

### Phase 4: Add Observability

```python
class UploadMetrics:
    """Track upload metrics for health monitoring"""
    preview_success_count = 0
    preview_skip_count = 0
    preview_error_count = 0
    preview_timeout_count = 0
    preview_avg_duration = 0

    def log_metrics(self):
        total_previews = sum([
            self.preview_success_count,
            self.preview_skip_count,
            self.preview_error_count,
        ])

        success_rate = (self.preview_success_count / total_previews * 100
                        if total_previews > 0 else 0)

        logging.info(f"Preview metrics: {success_rate:.1f}% success, "
                    f"{self.preview_timeout_count} timeouts")
```

---

## Skip List Semantics

### Current Implementation (Lines 490-498)

```python
def add_to_skip_list(clip_id):
    """Add a clip ID to the skip list file"""
    skip_file = CONFIG["SKIP_FILE"]
    try:
        with open(skip_file, "a", encoding="utf-8") as f:
            f.write(f"{clip_id}\n")
```

### Problem: No Reason Field

**Current:** Skip list just has clip IDs
```
12345
12346
12347
```

**Question:** Why were they skipped?
- User chose to skip?
- Preview file missing?
- Forbidden content?
- Network timeout?
- File corrupted?

**Solution:** Add reason field
```
12345: forbidden_content (therapist)
12346: preview_not_found
12347: user_skip (manual)
12348: network_timeout (will retry later)
12349: file_corrupted
```

### Needed: Separate Queues

```python
CONFIG = {
    # Processed (done)
    "PROCESSED_FILE": "processed_clips.txt",

    # Skipped (permanent failures)
    "SKIP_FILE": "skip_list.txt",

    # Retry queue (temporary failures, will retry)
    "RETRY_FILE": "retry_queue.txt",

    # Content flagged (under review/rejected by mods)
    "FLAGGED_FILE": "flagged_content.txt",

    # Missing resources (config problem)
    "MISSING_FILE": "missing_resources.txt",
}
```

---

## Implementation Priorities

### Critical (Must Fix)

1. **Add preview file validation**
   - Check file size (> 0, < 100MB)
   - Verify magic bytes (is it actually video?)
   - Don't upload zero-byte files

2. **Add error modal capture to preview failures**
   - Line 886 should call capture_error_modal()

3. **Distinguish transient from permanent errors**
   - Timeout vs. forbidden content vs. file not found
   - Different retry strategies for each

4. **Add skip list reason field**
   - Why was this clip skipped?

5. **Fix upload timing check**
   - Don't just wait arbitrary timeout
   - Verify upload actually completed

### High (Should Fix)

6. **Add preview upload timeout**
   - Max 60 seconds to upload
   - Kill if exceeds

7. **Add logging for skipped previews**
   - Log at INFO when preview file not found
   - Include clip ID and file path

8. **Add health checks**
   - Is browser still responsive?
   - Is page still on correct URL?

9. **Implement circuit breaker**
   - If 10 preview timeouts in a row, stop trying
   - Wait 5 minutes before retry

10. **Add retry backoff**
    - Exponential backoff for transient errors
    - Jitter to prevent thundering herd

### Medium (Should Consider)

11. **FFmpeg process management**
    - If previews are generated: timeout, resource limits
    - Validate output file is playable

12. **Partial failure recovery**
    - Mark clips with "missing preview" for retry
    - Allow retry of just preview without full reupload

13. **Browser health monitoring**
    - Periodic page.evaluate() to verify responsiveness
    - Restart browser after N uploads

14. **Correlation IDs**
    - Add request_id to all log messages
    - Makes multi-video debugging easier

15. **Metrics and monitoring**
    - Track preview success rate
    - Track timeout rate
    - Alert on degradation

---

## Testing Strategy for Error Scenarios

### Unit Tests Needed

```python
def test_preview_file_not_found():
    """Skipping when preview doesn't exist should log INFO"""
    # Should NOT log ERROR, should NOT fail upload

def test_preview_file_zero_bytes():
    """Zero-byte preview file should fail validation"""
    # Should NOT upload, should log ERROR

def test_preview_file_corrupted():
    """Corrupted video file should fail ffprobe check"""
    # Should NOT upload, should add to skip_list

def test_preview_upload_timeout():
    """Timeout during preview upload should retry"""
    # Should retry with backoff, not fail immediately

def test_preview_upload_succeeds_but_form_fails():
    """Preview uploads but next form action fails"""
    # Should mark clip with "preview_uploaded, form_failed"
    # Should NOT mark as processed

def test_forbidden_content_in_preview_name():
    """Preview file named 'therapist.mp4' should fail"""
    # LoyalFans might reject based on filename

def test_browser_unresponsive_during_preview():
    """Browser becomes unresponsive mid-preview upload"""
    # Should detect, log, restart browser if possible
```

### Integration Tests Needed

```python
def test_full_upload_with_preview_failure():
    """Simulate preview upload failure mid-process"""
    # Verify: error modal captured
    # Verify: clip NOT marked processed
    # Verify: main video NOT uploaded
    # Verify: user informed of failure

def test_network_timeout_during_preview():
    """Simulate timeout during preview upload"""
    # Verify: retries with backoff
    # Verify: exponential backoff increases delay
    # Verify: circuit breaker activates after N failures
```

---

## Monitoring and Alerting

### Key Metrics to Track

```
preview_upload_success_rate       # Should be > 95%
preview_upload_timeout_rate       # Should be < 1%
preview_upload_avg_duration_ms    # Should be 5-30s
preview_file_not_found_rate       # Should be < 5% (missing files)
preview_validation_failure_rate   # Should be < 1% (corrupted files)

browser_crash_rate                # Should be 0%
browser_restart_count             # Should be low
```

### Alert Conditions

```python
if preview_timeout_rate > 0.05:  # > 5% timeouts
    alert("Preview upload timeouts elevated")

if preview_validation_failure_rate > 0.02:  # > 2% corrupted
    alert("High preview corruption rate - check source files")

if browser_crash_count > 10:
    alert("Browser instability - restart server")
```

---

## Conclusion

The current error handling is **inconsistent and incomplete**, with major gaps in:

1. **Validation** - No file integrity checks before upload
2. **Differentiation** - All errors treated equally
3. **Recovery** - No rollback or partial failure handling
4. **Observation** - Silent failures, unclear error messages
5. **Retry** - Naive retry logic without backoff

**High-Risk Areas:**
- Preview upload (lines 866-886): No validation, no timeout, no modal capture
- Error handling (lines 970-977): Catches all exceptions equally
- Retry logic (lines 1628-1678): No backoff, no differentiation

**Recommendation:** Implement staged fix:
1. Add validation and error classification (Phase 1-2)
2. Add smart retry logic and circuit breaker (Phase 3)
3. Add monitoring and alerting (Phase 4)

This will transform the system from "hope for the best" to "detect and recover from failures gracefully."

---

## References

- **Relevant Code Locations:**
  - Preview handling: `upload_code.py:866-886`
  - Error capture: `upload_code.py:979-1115`
  - Retry logic: `upload_code.py:1628-1678`
  - Skip list: `upload_code.py:490-498`

- **Standards:**
  - RFC 7231: HTTP Semantics and Content (idempotency)
  - AWS: "Error Handling Strategies in Distributed Systems"
  - Chaos Engineering: "Failure Analysis and Recovery Patterns"
