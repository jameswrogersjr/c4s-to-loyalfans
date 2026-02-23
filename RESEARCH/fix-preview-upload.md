# Investigation: Preview Video Upload Failure

**Date:** 2026-01-31
**Branch:** fix-preview-upload
**Status:** FIXED - See LOYALFANS-UPLOAD-FLOW.md for full solution

## Executive Summary

The preview video upload logic has a **critical timing bug** that causes false failure reports. The wait time after upload is 40-120ms, which is far too short for video uploads. Additionally, there's no actual detection of upload completion - all uploads use blind timeouts.

---

## 1. Code Analysis: Main Video vs Preview Video Upload

### Main Video Upload (lines 843-860)

```python
logging.info("Uploading main video file: %s", video_path)
try:
    # Find the file input element for video upload
    page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))
    logging.info("Main video upload initiated successfully")
except Exception as e1:
    logging.warning("First video upload method failed: %s", e1)
    try:
        # Fallback: use button role selector
        page.get_by_role("button", name="Upload Video").set_input_files(str(video_path))
        logging.info("Main video upload initiated successfully using button selector")
    except Exception as e2:
        logging.error("Failed to upload video file: %s", e2)
        raise

# Wait for upload to process
page.wait_for_timeout(2000)
```

**Characteristics:**
- Uses direct `input[type="file"]` selector (more reliable)
- Has fallback to button role selector
- Logs "initiated" not "completed" - accurate terminology
- Wait time: **2000ms (2 seconds)**
- Re-raises exception on failure (stops the upload)

### Preview Video Upload (lines 884-892)

```python
if preview_file_found:
    logging.info("Uploading preview video: %s", preview_file_found)
    try:
        page.get_by_role("button", name=" Upload custom preview video").set_input_files(str(preview_file_found))
        logging.info("Preview video upload initiated successfully using button selector")
        page.wait_for_timeout(get_human_delay() * 2)
        logging.info("Preview video upload completed successfully")
    except Exception as e:
        logging.error("Failed to upload preview video: %s", e)
```

**Characteristics:**
- Only uses button role selector (no fallback)
- Note: Button name has leading space: `" Upload custom preview video"`
- Logs "completed successfully" after wait - **misleading**
- Wait time: **`get_human_delay() * 2` = 40-120ms** ← **CRITICAL BUG**
- Does NOT re-raise exception (continues on failure)

---

## 2. The Timing Bug Explained

### Current Configuration
```python
CONFIG = {
    "HUMAN_DELAY_MIN": 20,  # milliseconds
    "HUMAN_DELAY_MAX": 60,  # milliseconds
}

def get_human_delay():
    return random.randint(CONFIG["HUMAN_DELAY_MIN"], CONFIG["HUMAN_DELAY_MAX"])
```

### Wait Time Calculation
- `get_human_delay() * 2` = (20-60) * 2 = **40-120 milliseconds**
- Main video wait: **2000 milliseconds** (50x longer!)

### Why This Matters
Preview videos in `lmedia/clip_images/` are typically:
- **Size:** 150-400 MB
- **Upload time:** 30-120+ seconds depending on connection

Waiting only 40-120ms is **completely insufficient**. The code moves on before the upload has even started transferring data.

---

## 3. Why Preview Uploads "Fail" But Actually Succeed

### The `set_input_files()` Behavior

Playwright's `set_input_files()` is a **synchronous file selection** operation, not an upload operation. It:
1. Locates the file input element
2. Sets the file(s) to be uploaded
3. Returns immediately

The actual HTTP upload happens **asynchronously** in the background via JavaScript/XHR.

### What's Happening

1. `set_input_files()` succeeds (file is selected)
2. Browser starts uploading in background
3. Code waits 40-120ms (upload barely started)
4. Code logs "completed successfully"
5. Code moves on to next step
6. Upload continues in background (actually works!)

### Why Errors Are Logged

The error is likely triggered by:
- The button selector not finding the element immediately
- Timing issues with the page state
- The leading space in `" Upload custom preview video"` being fragile

Even when an error IS logged, the upload may have already been initiated and continues in the background.

---

## 4. Can We Detect Upload Completion?

### Yes! Several approaches:

#### Option A: Wait for Progress Indicator to Disappear
```python
# Wait for upload progress to complete
page.wait_for_selector('.upload-progress', state='hidden', timeout=300000)
```

#### Option B: Wait for Thumbnail/Preview to Appear
```python
# Wait for preview thumbnail to be rendered
page.wait_for_selector('.preview-thumbnail img', state='visible', timeout=300000)
```

#### Option C: Wait for State Change in Upload Area
```python
# Wait for "Upload complete" text or checkmark
page.wait_for_selector('[data-upload-status="complete"]', timeout=300000)
```

#### Option D: Monitor Network Activity
```python
# Wait for specific upload request to complete
with page.expect_response(lambda r: 'upload' in r.url and r.status == 200):
    page.get_by_role("button", name="Upload...").set_input_files(str(file_path))
```

#### Option E: Poll for File Size/Duration Display
```python
# Wait for file metadata to appear (indicates processing complete)
page.wait_for_selector('text=/\\d+:\\d+/', timeout=300000)  # Duration like "1:30"
```

### Recommended Approach

**Combine visibility check with reasonable timeout:**
```python
# Set the file
page.get_by_role("button", name="Upload preview").set_input_files(str(preview_path))

# Wait for upload indicator to appear then disappear, or element state change
try:
    # First wait for upload to start (progress appears)
    page.wait_for_selector('.upload-progress, .uploading', state='visible', timeout=5000)
    # Then wait for it to finish (progress disappears)
    page.wait_for_selector('.upload-progress, .uploading', state='hidden', timeout=300000)
except:
    # Fallback: just wait a reasonable time based on file size
    file_size_mb = preview_path.stat().st_size / (1024 * 1024)
    wait_seconds = max(30, file_size_mb * 0.5)  # ~0.5 sec per MB minimum
    page.wait_for_timeout(wait_seconds * 1000)
```

---

## 5. Summary of Issues

| Issue | Severity | Description |
|-------|----------|-------------|
| Wait time too short | **CRITICAL** | 40-120ms vs needed 30-120+ seconds |
| No upload completion detection | HIGH | Uses blind timeout instead of checking state |
| Misleading "completed" log | MEDIUM | Logs success before upload actually completes |
| No fallback selector | LOW | Main video has fallback, preview doesn't |
| Leading space in selector | LOW | `" Upload custom preview video"` is fragile |
| Doesn't re-raise on failure | LOW | Silently continues, may cause downstream issues |

---

## 6. Recommended Fixes

### Fix 1: Immediate - Increase Wait Time
```python
# MINIMUM: Use same wait as main video, or longer
page.wait_for_timeout(30000)  # 30 seconds minimum
```

### Fix 2: Better - Size-Based Wait
```python
file_size_mb = preview_file_found.stat().st_size / (1024 * 1024)
wait_ms = max(30000, int(file_size_mb * 500))  # 0.5 sec per MB, min 30 sec
page.wait_for_timeout(wait_ms)
```

### Fix 3: Best - Detect Upload Completion
Requires investigation of LoyalFans UI to identify:
- Upload progress indicator selectors
- Completion state indicators
- Thumbnail appearance selectors

### Fix 4: Add Fallback Selector
```python
try:
    page.get_by_role("button", name=" Upload custom preview video").set_input_files(...)
except:
    # Fallback to input element
    page.locator('input[type="file"][accept*="video"]').nth(1).set_input_files(...)
```

---

## 7. Options for Proceeding

### Option A: Quick Fix (Low Risk)
- Change wait time from `get_human_delay() * 2` to fixed 60000ms (60 sec)
- Keeps existing logic, just fixes the critical timing bug
- **Estimated time:** 5 minutes

### Option B: Size-Based Wait (Medium Risk)
- Calculate wait time based on file size
- More adaptive, handles varying file sizes
- **Estimated time:** 15 minutes

### Option C: Proper Completion Detection (Higher Risk)
- Investigate LoyalFans UI to find completion indicators
- Implement proper wait-for-completion logic
- Most robust but requires UI research
- **Estimated time:** 1-2 hours

### Option D: All of the Above
- Implement completion detection with size-based timeout as fallback
- Most robust solution
- **Estimated time:** 2-3 hours

---

## 8. Trace Analysis Findings (2026-01-31)

### Upload Architecture Discovered

From analyzing Playwright trace files (`trace_20260107_182021.zip`), the upload flow is:

1. **File Selection**: `set_input_files()` triggers the browser's file selection
2. **S3 Multipart Upload**: Files upload to `endsun-s3adt-vu.s3-accelerate.amazonaws.com`
   - Uses `partNumber` and `uploadId` query params
   - Each part is ~10MB chunk
3. **Completion Signal**: After all parts uploaded:
   - `POST /api/v2/upload/video/encode/data` - Server acknowledges upload complete
4. **Video Post Creation**:
   - `POST /api/v1/post/create-post/video` - Creates the video post entry

### Key API Endpoints

| Endpoint | Method | Purpose |
|----------|--------|---------|
| `https://endsun-s3adt-vu.s3-accelerate.amazonaws.com/...?partNumber=N&uploadId=...` | PUT | Upload chunk N |
| `https://www.loyalfans.com/api/v2/upload/video/encode/data` | POST | **Upload completion signal** |
| `https://www.loyalfans.com/api/v1/post/create-post/video` | POST | Create video post |

### Best Detection Method

**Monitor for the `/api/v2/upload/video/encode/data` API call:**

```python
# OPTIMAL: Wait for upload completion API call
def upload_with_completion_detection(page, file_path, timeout_ms=300000):
    """Upload file and wait for completion signal."""
    try:
        with page.expect_response(
            lambda r: 'upload/video/encode/data' in r.url and r.status == 200,
            timeout=timeout_ms
        ) as response_info:
            page.get_by_role("button", name=" Upload custom preview video").set_input_files(str(file_path))

        response = response_info.value
        logging.info(f"Upload completed with status {response.status}")
        return True
    except TimeoutError:
        logging.error("Upload timed out waiting for completion signal")
        return False
```

### Trace Evidence

From the trace, each successful upload shows this pattern:
```
1. setInputFiles action → starts upload
2. Multiple PUT requests to s3-accelerate (partNumber=1,2,3...)
3. POST /api/v2/upload/video/encode/data (status 200) → **COMPLETION**
4. POST /api/v1/post/create-post/video (status 200) → post created
```

### Current Status

- **Quick fix applied**: Wait time increased to 5000ms (5 seconds)
- **Recommended**: Implement network-based completion detection using `expect_response()`
- **Fallback**: Keep 5-second timeout for resilience

---

## 9. Questions for Decision

1. Do you want to proceed with the quick fix first to unblock uploads?
2. Should we investigate the LoyalFans UI to find proper completion indicators?
3. Is the leading space in `" Upload custom preview video"` correct, or should we verify?
4. Should preview upload failures stop the entire upload, or continue (current behavior)?
5. **NEW**: Should we implement network-based completion detection using `expect_response()`?
