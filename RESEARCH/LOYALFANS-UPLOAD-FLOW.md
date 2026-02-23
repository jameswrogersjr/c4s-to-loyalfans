# LoyalFans Upload Flow - Complete Technical Analysis

**Date:** 2026-01-31
**Source:** Trace analysis of `traces/trace_25266109_20260131_152612.zip`
**Status:** ROOT CAUSE IDENTIFIED

---

## Executive Summary

**THE BUG:** Cover image and preview video uploads fail because we attempt them BEFORE the main video upload completes. The DOM elements for cover/preview don't exist until AFTER the main video is fully uploaded to S3 and the `encode/data` API is called.

**THE FIX:** Wait for the `POST /api/v2/upload/video/encode/data` response BEFORE attempting cover/preview uploads.

---

## 1. LoyalFans API Sequence

From network trace analysis, a complete video upload follows this sequence:

| Order | Timestamp | Endpoint | Method | Purpose |
|-------|-----------|----------|--------|---------|
| 1 | 43484ms | `/api/v2/videos-store` | POST | Initialize upload session |
| 2 | 89352ms+ | `endsun-s3adt-vu.s3-accelerate.amazonaws.com` | PUT x358 | Upload video chunks (~10MB each) |
| 3 | 126201ms | `/api/v2/upload/video/encode/data` | POST | **MAIN VIDEO COMPLETE** |
| 4 | - | - | - | *DOM updates: cover/preview inputs appear* |
| 5 | - | S3 | PUT | Upload cover image (optional) |
| 6 | - | S3 | PUT | Upload preview video (optional) |
| 7 | 159635ms | `/api/v2/upload/video/adt/duration` | POST | Report video duration |
| 8 | 161450ms | `/api/v1/post/create-post/video` | POST | Create video post entry |

### Key Insight

The `encode/data` API call at step 3 is the **completion signal** for the main video upload. The Angular UI only renders the cover/preview upload inputs AFTER this signal.

---

## 2. DOM Elements

### Main Video Input (Always Present)

```html
<input type="file"
       ng2fileselect=""
       accept="video/mp4,video/x-m4v,video/*">
```

**Selector:** `input[type="file"][accept*="video"]`
**Status:** Works correctly

### Cover Image Input (Appears After Main Upload Completes)

```html
<input type="file"
       name="file"
       class="upload-input"
       accept="image/*, .heic">
```

**Selector:** `input.upload-input[accept*="image"]`
**Status:** FAILS - element doesn't exist when we try to use it

### Preview Video Input (Appears After Main Upload Completes)

```html
<input type="file"
       name="file"
       class="upload-input"
       accept="video/*,image/gif">
```

**Selector:** `input.upload-input[accept*="gif"]`
**Status:** FAILS initially, works on retry (after waiting longer)

---

## 3. The Bug - Detailed Timeline

From trace `trace_25266109_20260131_152612.zip`:

```
[89352ms]  call@44: Main video setInputFiles - SUCCESS (file selected)
[89352ms]  S3 uploads BEGIN (358 PUT requests)
[91407ms]  call@46: waitForTimeout(2000ms) - SUCCESS
[91429ms]  call@48: Cover image setInputFiles - STARTS
                    Selector: input.upload-input[accept*="image"]
                    Element DOES NOT EXIST in DOM!
[121448ms] call@48: Cover image - TIMEOUT after 30s
[121502ms] call@50: expect_response(encode/data) - STARTS
[121513ms] call@54: Preview setInputFiles - STARTS
                    Selector: input.upload-input[accept*="gif"]
[126201ms] encode/data API returns 200 (MAIN VIDEO DONE!)
[151598ms] call@54: Preview - TIMEOUT after 30s
[151632ms] call@56: Preview retry setInputFiles - STARTS
[151908ms] call@50: expect_response - SUCCESS (finally!)
[152676ms] call@56: Preview retry - SUCCESS (element exists now!)
```

### Root Cause

**Line 1181 in upload_code.py:**
```python
page.wait_for_timeout(2000)  # Only 2 seconds!
```

We wait 2 seconds after selecting the main video, then immediately try to upload cover/preview. But the S3 upload takes **60+ seconds**. The DOM elements don't exist for another 35 seconds.

---

## 4. DOM Snapshot Evidence

Searching all frame-snapshots for `upload-input` class:

| Snapshot | Size | upload-input Present |
|----------|------|---------------------|
| before@call@48 (cover attempt) | 9 chars | **NO** |
| after@call@48 (cover timeout) | 4946 chars | **NO** |
| after@call@50 (encode/data complete) | 31778 chars | **YES** |
| input@call@56 (preview retry) | 3514 chars | **YES** (works) |

The `upload-input` elements ONLY appear in snapshots after `call@50` succeeds - which is waiting for the `encode/data` API response.

---

## 5. Current Code Flow (Buggy)

```python
# upload_code.py lines 1164-1193

# 1. Select main video file
page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))

# 2. Wait only 2 seconds (BUG: upload takes 60+ seconds!)
page.wait_for_timeout(2000)

# 3. Try to upload cover (FAILS - element doesn't exist yet)
page.locator('input.upload-input[accept*="image"]').set_input_files(str(cover_path))

# 4. Try to upload preview (FAILS initially)
upload_preview_video(page, preview_file_found)
```

---

## 6. Recommended Fix

### Option A: Wait for encode/data API (Recommended)

```python
# After selecting main video file, wait for upload to complete
logging.info("Uploading main video file: %s", video_path)

try:
    with page.expect_response(
        lambda r: 'upload/video/encode/data' in r.url and r.status == 200,
        timeout=600000  # 10 minutes for large videos
    ) as response_info:
        page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))
        logging.info("Main video upload initiated, waiting for S3 upload to complete...")

    logging.info(f"Main video upload completed (API status: {response_info.value.status})")

except Exception as e:
    logging.error(f"Main video upload failed: {e}")
    raise

# NOW the cover/preview inputs should exist in DOM
# Upload cover image...
page.locator('input.upload-input[accept*="image"]').set_input_files(str(cover_path))
```

### Option B: Wait for element visibility

```python
# After selecting main video, wait for cover input to appear
page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))
logging.info("Main video upload initiated...")

# Wait for cover input to become available (signals upload complete)
page.locator('input.upload-input[accept*="image"]').wait_for(state='attached', timeout=600000)
logging.info("Main video upload completed, cover input available")

# Now upload cover
page.locator('input.upload-input[accept*="image"]').set_input_files(str(cover_path))
```

### Option C: Hybrid approach (Most Robust)

```python
# Start main video upload with network monitoring
try:
    with page.expect_response(
        lambda r: 'upload/video/encode/data' in r.url and r.status == 200,
        timeout=600000
    ):
        page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))
        logging.info("Uploading main video to S3...")

    logging.info("Main video S3 upload complete")

except TimeoutError:
    logging.warning("Network detection timed out, waiting for DOM element...")
    # Fallback: wait for element
    page.locator('input.upload-input[accept*="image"]').wait_for(state='attached', timeout=60000)

# Verify cover input exists before trying to use it
if page.locator('input.upload-input[accept*="image"]').count() > 0:
    page.locator('input.upload-input[accept*="image"]').set_input_files(str(cover_path))
else:
    logging.warning("Cover input not found after main video upload")
```

---

## 7. Why Preview Sometimes Works

Looking at the log:

```
Video 1 (25266109): Preview FAILS then fallback works
Video 2 (25270829): Preview SUCCEEDS immediately
Video 3 (25291779): Preview FAILS then fallback works
```

For Video 2, by the time we tried preview, enough time had passed (from cover timeout + retry delays) that the main video had finished uploading. The timing is inconsistent because it depends on:

1. Video file size (affects S3 upload time)
2. Network speed
3. How long the cover timeout takes

---

## 8. Files to Modify

| File | Lines | Change |
|------|-------|--------|
| `upload_code.py` | 1164-1181 | Add network-based wait for main video completion |
| `upload_code.py` | 1183-1193 | Remove timeout, rely on element existence |
| `upload_code.py` | 582-637 | Update `upload_preview_video()` - may not need network detection if main video already waited |

---

## 9. Test Scenarios

After implementing the fix, verify:

1. **Large video (500MB+):** Main video upload takes 2+ minutes, cover/preview should wait
2. **Small video (50MB):** Quick upload, cover/preview should work immediately after
3. **Network interruption:** Timeout should trigger gracefully
4. **Missing cover image:** Should skip gracefully, not affect preview
5. **Missing preview video:** Should skip gracefully, video still publishes

---

## 10. Success Criteria

- [ ] Cover image uploads succeed (currently 0% success rate)
- [ ] Preview video uploads succeed on first attempt (currently ~50%)
- [ ] No hardcoded wait times for main video (use API signal)
- [ ] Large videos (1GB+) upload without timeout
- [ ] Graceful fallback if API detection fails

---

## Appendix: Raw Data

### Trace File Structure
- `trace.trace`: 1311 entries (actions, snapshots, logs)
- `trace.network`: 1501 entries (HTTP requests/responses)

### S3 Upload Pattern
- Endpoint: `https://endsun-s3adt-vu.s3-accelerate.amazonaws.com/`
- Method: PUT with `partNumber` and `uploadId` query params
- Chunk size: ~10MB
- 358 chunks for ~237MB video

### Network Detection Endpoints
- Main video complete: `POST /api/v2/upload/video/encode/data`
- Duration report: `POST /api/v2/upload/video/adt/duration`
- Post creation: `POST /api/v1/post/create-post/video`
