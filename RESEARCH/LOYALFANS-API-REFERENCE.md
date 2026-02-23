# LoyalFans API Reference

**Date:** 2026-01-31
**Source:** Network trace analysis of upload sessions
**Status:** Documented from observed behavior

---

## 1. Base URL

```
https://www.loyalfans.com/api/
```

All API calls include `?ngsw-bypass=true` query parameter (Angular Service Worker bypass).

---

## 2. Authentication

Session-based authentication via cookies. Login establishes session, subsequent requests include session cookie automatically.

---

## 3. Video Upload API

### 3.1 Initialize Upload Session

```http
POST /api/v2/videos-store?ngsw-bypass=true
```

**Purpose:** Initialize a new video upload session before S3 upload begins.

**Timing:** Called when user navigates to "New Video" form.

---

### 3.2 S3 Multipart Upload

```http
PUT https://endsun-s3adt-vu.s3-accelerate.amazonaws.com/{key}?partNumber={n}&uploadId={id}
```

**Purpose:** Upload video chunks directly to S3 using multipart upload.

**Parameters:**
| Parameter | Description |
|-----------|-------------|
| `key` | Unique file identifier (base64-encoded) |
| `partNumber` | Chunk number (1, 2, 3, ...) |
| `uploadId` | S3 multipart upload session ID |

**Chunk Size:** ~10MB per chunk

**Example:** 237MB video = 358 PUT requests

---

### 3.3 Upload Completion Signal (CRITICAL)

```http
POST /api/v2/upload/video/encode/data?ngsw-bypass=true
```

**Purpose:** Signal that S3 upload is complete, trigger server-side encoding.

**Timing:** Called automatically by browser after all S3 chunks uploaded.

**Response:** `200 OK`

**CRITICAL:** This API call signals that:
1. Main video upload is complete
2. Server has received all chunks
3. UI should reveal cover/preview upload inputs

**This is the signal we must wait for before uploading cover/preview.**

---

### 3.4 Duration Report

```http
POST /api/v2/upload/video/adt/duration?ngsw-bypass=true
```

**Purpose:** Report video duration to server after client-side analysis.

**Timing:** Called after video metadata is processed.

---

### 3.5 Create Video Post

```http
POST /api/v1/post/create-post/video?ngsw-bypass=true
```

**Purpose:** Create the actual video post entry in the system.

**Timing:** Called when user clicks "Post to Video Store" button.

**Response:** `200 OK` with post details.

---

## 4. Complete Upload Timeline

```
T+0ms      User clicks "New Video"
T+100ms    POST /api/v2/videos-store (init session)
T+200ms    User fills form (title, description, price)
T+500ms    User selects video file
T+600ms    PUT s3://...?partNumber=1 (first chunk)
T+700ms    PUT s3://...?partNumber=2
...        (continues for all chunks)
T+60000ms  PUT s3://...?partNumber=358 (last chunk)
T+61000ms  POST /api/v2/upload/video/encode/data ← COMPLETION SIGNAL
T+61100ms  DOM updates: cover/preview inputs appear
T+61200ms  User uploads cover image (optional)
T+62000ms  User uploads preview video (optional)
T+63000ms  POST /api/v2/upload/video/encode/data (for preview)
T+64000ms  POST /api/v2/upload/video/adt/duration
T+65000ms  User clicks "Post to Video Store"
T+65100ms  POST /api/v1/post/create-post/video
T+65200ms  Success dialog shown
```

---

## 5. Detection Patterns for Playwright

### Wait for Main Video Upload Complete

```python
with page.expect_response(
    lambda r: 'upload/video/encode/data' in r.url and r.status == 200,
    timeout=600000  # 10 minutes
) as response_info:
    page.locator('input[type="file"][accept*="video"]').set_input_files(str(video_path))

# Main video is now fully uploaded
```

### Wait for Preview Upload Complete

```python
with page.expect_response(
    lambda r: 'upload/video/encode/data' in r.url and r.status == 200,
    timeout=300000  # 5 minutes
) as response_info:
    page.locator('input.upload-input[accept*="gif"]').set_input_files(str(preview_path))

# Preview is now fully uploaded
```

### Wait for Post Creation

```python
with page.expect_response(
    lambda r: 'post/create-post/video' in r.url and r.status == 200,
    timeout=30000
) as response_info:
    page.get_by_role("button", name="Post to Video Store").click()

# Post has been created
```

---

## 6. Error Handling

### Timeout Scenarios

| Scenario | Cause | Recovery |
|----------|-------|----------|
| S3 upload timeout | Large file, slow network | Increase timeout, retry |
| encode/data not called | Upload interrupted | Check S3 upload status |
| Post creation fails | Validation error | Check form fields |

### Common HTTP Status Codes

| Status | Meaning |
|--------|---------|
| 200 | Success |
| 401 | Session expired, re-login required |
| 413 | File too large |
| 500 | Server error |

---

## 7. DOM Elements by State

### Before Main Video Upload

```
Available:
- input[type="file"][accept*="video"]  (main video input)
- textarea (title, description)
- textbox (price, tags)

NOT Available:
- input.upload-input[accept*="image"]  (cover image)
- input.upload-input[accept*="gif"]    (preview video)
```

### After Main Video Upload (encode/data returns 200)

```
Available:
- input.upload-input[accept*="image"]  (cover image) ← NOW EXISTS
- input.upload-input[accept*="gif"]    (preview video) ← NOW EXISTS
- All previous elements
```

---

## 8. File Input Selectors

| Upload Type | Selector | Accept Attribute |
|-------------|----------|------------------|
| Main Video | `input[type="file"][accept*="video"]` | `video/mp4,video/x-m4v,video/*` |
| Cover Image | `input.upload-input[accept*="image"]` | `image/*, .heic` |
| Preview Video | `input.upload-input[accept*="gif"]` | `video/*,image/gif` |

---

## 9. Rate Limiting

No explicit rate limiting observed, but recommended:
- Wait 2-5 seconds between video posts
- Spread batch uploads over time (CONFIG["BATCH_SPREAD_HOURS"])
- Don't exceed 50 uploads per session

---

## 10. Session Persistence

- Sessions persist across browser restarts (cookies stored in `chrome_user_data/`)
- Session timeout: ~24 hours of inactivity
- Re-login required if session expires
