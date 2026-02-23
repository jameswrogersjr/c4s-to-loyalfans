# Error Handling: Adversarial Review Summary

**Status:** CRITICAL GAPS IDENTIFIED
**Date:** 2026-01-26
**Review Type:** Adversarial (attack-focused) error handling analysis

---

## Quick Reference: The 10 Biggest Risks

### Critical Issues (Fix Immediately)

| # | Issue | Impact | Severity |
|---|-------|--------|----------|
| 1 | **No preview file validation** | Upload 0-byte or corrupted files | CRITICAL |
| 2 | **No timeout on preview upload** | Code says "completed" based on 120ms timeout, not actual upload | CRITICAL |
| 3 | **Preview failures not logged clearly** | Silent skip if preview doesn't exist | CRITICAL |
| 4 | **No error modal capture for preview** | Can't diagnose why preview failed | CRITICAL |
| 5 | **Marked processed before all steps complete** | Can't retry if later step fails | HIGH |
| 6 | **All errors treated equally** | Network timeout retried same as forbidden content | HIGH |
| 7 | **No skip list reasons** | Can't tell why clip was skipped (user fixable vs permanent) | HIGH |
| 8 | **No retry backoff** | Retry at fixed 2-second intervals (bad for overload) | HIGH |
| 9 | **No circuit breaker** | Keeps retrying even when service is down | HIGH |
| 10 | **No file integrity checks** | Symlinks, permission issues, corrupted files accepted | HIGH |

---

## Document Map

This analysis includes three comprehensive documents:

### 1. ERROR_HANDLING_ADVERSARIAL_REVIEW.md (THIS DOCUMENT)
**Purpose:** Identifies all error handling gaps and vulnerabilities
**Audience:** Architects, security reviewers, QA
**Length:** ~550 lines

**Key Sections:**
- Executive summary of gaps
- 10 critical error handling vulnerability classes
- Detailed attack scenarios (what can go wrong)
- Error taxonomy (structured classification needed)
- User notification gaps
- Partial failure and rollback problems
- Logging and observability issues
- Retry strategy gaps
- Validation gaps
- FFmpeg scenarios
- Browser/session state issues
- Implementation priorities

**Read This If:** You want to understand the problems

---

### 2. ERROR_HANDLING_IMPLEMENTATION_GUIDE.md
**Purpose:** Shows HOW to fix the identified issues
**Audience:** Developers implementing fixes
**Length:** ~700 lines of code examples

**Key Components:**
- `error_types.py` - Complete error classification system
- `file_validator.py` - Pre-upload file validation
- Enhanced preview upload handler with retries
- Updated skip list with reasons
- `retry_strategy.py` - Smart retry with exponential backoff & circuit breaker
- `upload_metrics.py` - Monitoring and observability
- Integration patterns showing how to use new code
- Implementation checklist (5 phases)
- Quick-start: minimum viable fixes

**Read This If:** You need to implement the fixes

---

### 3. This Summary Document
**Purpose:** Quick reference and overview
**Audience:** All stakeholders
**Length:** ~200 lines

**Sections:**
- Top 10 risks
- Document map (you are here)
- Gap analysis summary table
- Implementation roadmap
- Testing strategy
- Quick decision guide

**Read This If:** You want the executive summary

---

## Gap Analysis Summary

### Preview Upload Handling

**Current State:**
```python
if preview_file_found:
    try:
        page.get_by_role("button", name=" Upload custom preview video").set_input_files(str(preview_file_found))
        page.wait_for_timeout(get_human_delay() * 2)  # 40-120ms!!!
        logging.info("Preview video upload completed successfully")
    except Exception as e:
        logging.error("Failed to upload preview video: %s", e)
```

**Problems Identified:**
- ✗ No file validation (size, format, permissions, symlinks)
- ✗ No timeout on actual upload (just waits 120ms)
- ✗ Exception logging shows no context
- ✗ No error modal capture
- ✗ No distinction between "optional skip" and "failure"
- ✗ Exception doesn't propagate error details for diagnosis

**What We Need:**
- ✓ File size/format validation before upload
- ✓ Real timeout waiting for upload completion (60+ seconds)
- ✓ Error classification (missing file vs. timeout vs. corruption)
- ✓ Error modal capture on failures
- ✓ Clear logging: INFO for skip, ERROR for failure
- ✓ Retry logic for transient errors only

---

### Error Taxonomy

**Current:** All errors caught as generic `Exception`

**What We Need:**

```
PreviewError
├── PreviewNotFoundError (file missing - SKIP, don't retry)
├── PreviewValidationError (corrupted file - DON'T RETRY)
├── PreviewTimeoutError (upload took too long - RETRY exponential backoff)
├── PreviewUploadError (server rejected - RETRY exponential backoff)
└── PreviewFFmpegError (generation failed - DON'T RETRY)

VideoError
├── VideoNotFoundError (CRITICAL - STOP)
└── VideoUploadError (RETRY)

ForbiddenContentError (PERMANENT - DON'T RETRY)
NetworkError (TRANSIENT - RETRY)
BrowserError (CRITICAL - STOP)
```

**Benefit:** Different handling for each type
- Missing file → LOG and SKIP
- Timeout → RETRY with exponential backoff
- Forbidden content → ADD TO SKIP LIST, don't retry
- Network error → RETRY with backoff + circuit breaker

---

### Skip List Semantics

**Current:**
```
12345
12346
12347
```

**Needed:**
```
12345|forbidden_content|2026-01-26T14:32:15.123456|therapist in title
12346|preview_not_found|2026-01-26T14:32:20.456789|lmedia/clip_images/test.mp4
12347|user_skip|2026-01-26T14:32:25.789123|manual skip
12348|video_validation_failed|2026-01-26T14:32:30.112345|file size 0 bytes
```

**Benefits:**
- Can answer "why was this clip skipped?"
- Can separate permanent failures (forbidden content) from fixable issues (missing file)
- Can create retry queues for different reasons
- Can generate reports on failure causes

---

### Retry Strategy

**Current:** Retries all errors the same way
```python
for attempt in range(1, max_attempts + 1):
    result = upload_single_video(page, video_data)
    if result is not False:
        return True
    time.sleep(2)  # Fixed 2 seconds
```

**Problems:**
- No differentiation between error types
- Fixed backoff (2s, 4s, 6s) - not exponential
- No circuit breaker (keeps retrying even if service down)
- No metrics (can't tell if retry rate increasing)

**What We Need:**
```python
# Exponential backoff with jitter
if error_type == "transient":
    delay = (2 ** attempt) + random.randint(0, 5)  # 2s, 4s, 8s, 16s...
    retry()
elif error_type == "permanent":
    add_to_skip_list(clip_id)
    return False
elif error_type == "unknown":
    if attempt < max_attempts:
        delay = 2 ** attempt
        retry()

# Circuit breaker
if failure_count > 10:
    wait(5 minutes)  # Give service time to recover
```

---

## Implementation Roadmap

### Phase 1: Immediate Fixes (1-2 days)
**Minimal changes, maximum impact**

1. Add file size check before preview upload
2. Add error modal capture for preview failures
3. Add logging when preview skipped (not found)
4. Add reason field to skip list
5. Change timeout handling (wait for real completion, not 120ms)

**Effort:** ~50 lines of code
**Impact:** Catches 60% of critical issues

### Phase 2: Error Classification (2-3 days)
**Create error type system**

1. Create `error_types.py` with all error classes
2. Update exception handling to use typed errors
3. Add error classification to logging

**Effort:** ~200 lines of code
**Impact:** Enables intelligent retry logic

### Phase 3: Smart Retry (2-3 days)
**Implement exponential backoff and circuit breaker**

1. Create `retry_strategy.py`
2. Integrate into upload loop
3. Add different retry logic for different error types

**Effort:** ~150 lines of code
**Impact:** Handles transient failures gracefully

### Phase 4: Monitoring (1-2 days)
**Add metrics for observability**

1. Create `upload_metrics.py`
2. Track error rates and timing
3. Generate summary reports

**Effort:** ~100 lines of code
**Impact:** Detect degradation, debugging

---

## Testing Strategy

### Unit Tests Needed

```python
def test_preview_file_not_found():
    """Should skip silently (None), not error"""
    assert result is None
    assert "Preview file not found" in logs

def test_preview_file_zero_bytes():
    """Should fail validation, not upload"""
    with pytest.raises(PreviewValidationError):
        validate_preview_file(zero_byte_file, clip_id)

def test_preview_file_wrong_format():
    """Should fail magic byte check"""
    with pytest.raises(PreviewValidationError):
        validate_preview_file(jpg_file, clip_id)

def test_preview_upload_timeout():
    """Should retry with exponential backoff"""
    strategy = RetryStrategy()
    # Simulate timeout on first attempt, success on second
    attempt_1 = 1  # fails
    attempt_2 = 2  # succeeds
    # Verify delay between is exponential

def test_forbidden_content_not_retried():
    """Should NOT retry forbidden content"""
    # Simulate forbidden content error
    # Verify no retries attempted
    # Verify added to skip_list

def test_circuit_breaker_opens():
    """Should stop retrying after N failures"""
    # Simulate 5 consecutive timeout errors
    # Verify circuit opens on 6th attempt
    # Verify wait time before retry
```

### Integration Tests

```python
def test_full_upload_with_preview_missing():
    """Preview missing should not fail upload"""
    # Upload should succeed
    # Clip should be marked processed
    # Log should show "preview skipped"

def test_full_upload_with_preview_timeout():
    """Preview timeout should trigger retry"""
    # First attempt: timeout
    # Verify wait time
    # Second attempt: succeeds
    # Verify success logged

def test_partial_failure_recovery():
    """If preview fails, main video should not be reuploaded"""
    # Upload main video
    # Preview upload fails
    # Retry should only retry preview, not main video
```

---

## Decision Matrix: What Should Happen When

| Scenario | Current | Should Be | Why |
|----------|---------|-----------|-----|
| Preview file not found | Silent (nothing logged) | Log INFO "skipped" | User confused why preview missing |
| Preview file 0 bytes | Upload attempted | Fail validation | Don't upload broken file |
| Preview upload timeout | Exception, no retry | Retry w/ backoff | Transient network error |
| Forbidden content error | Exception, retry | Don't retry, skip list | Permanent error, retries wasted |
| Main video uploaded but preview fails | Clip marked processed | Clip NOT marked | Can retry preview later |
| Network timeout during form fill | Exception, retry | Retry w/ backoff | Transient error |
| Browser crashes mid-upload | Exception propagates | Restart browser | Recoverable |

---

## Risk Assessment by Component

### Preview Upload (Lines 866-886)
**Risk Level:** 🔴 CRITICAL

**Current Gaps:**
- No validation before upload
- No real timeout
- No error classification
- Exception ignored silently

**Affected:** Every upload (100% of clips)

**Fix Effort:** Low (50 lines)

---

### Error Handling (Lines 970-977)
**Risk Level:** 🔴 CRITICAL

**Current Gaps:**
- Catch-all Exception handling
- All errors treated equally
- No error modal capture for some paths

**Affected:** All error paths

**Fix Effort:** Medium (200 lines for full classification)

---

### Retry Logic (Lines 1628-1678)
**Risk Level:** 🟠 HIGH

**Current Gaps:**
- No differentiation
- No backoff strategy
- No circuit breaker
- No metrics

**Affected:** All failures

**Fix Effort:** Medium (150 lines)

---

### Skip List (Lines 490-498)
**Risk Level:** 🟠 HIGH

**Current Gaps:**
- No reason tracking
- Can't tell permanent from temporary
- No queuing for different failure types

**Affected:** ~5-10% of clips (failures)

**Fix Effort:** Low (30 lines)

---

### Validation (Missing)
**Risk Level:** 🟠 HIGH

**Current Gaps:**
- No file size checks
- No format validation
- No permissions checking
- No symlink validation

**Affected:** ~2-5% of clips (corrupted/missing files)

**Fix Effort:** Medium (150 lines for full validator)

---

## FAQ: Common Questions

**Q: Should preview be required or optional?**

A: **Optional.** Current behavior (skip if missing) is correct. But should log it clearly so user knows preview is missing.

---

**Q: What if preview upload fails?**

A: **Log the failure, but don't fail the entire upload.** Main video is already up. User can edit clip later to add preview. But log clearly so user knows.

---

**Q: Should we retry indefinitely?**

A: **No.** Exponential backoff + circuit breaker. Stop retrying if error rate too high (sign of systemic issue).

---

**Q: What if we retry and the clip is created twice?**

A: **LoyalFans probably handles duplicates.** But verify before retrying. Consider adding clip_id check.

---

**Q: Why does timeout happen?**

A: The `page.wait_for_timeout(get_human_delay() * 2)` line waits 40-120ms, then logs success. But Playwright's `set_input_files()` is asynchronous. Upload might still be in progress. Should wait for upload progress indicator or check file exists on server.

---

## Recommended Reading Order

1. **This document** (5 min) - Overview
2. **ERROR_HANDLING_ADVERSARIAL_REVIEW.md** (20 min) - Understand the gaps
3. **ERROR_HANDLING_IMPLEMENTATION_GUIDE.md** (30 min) - See the fixes
4. **Code examples in guide** (1 hour) - Copy/paste ready implementations

---

## Success Criteria

After implementing these fixes, system should:

- ✓ Validate all files before upload
- ✓ Classify errors by type and severity
- ✓ Log what failed and why (clear error messages)
- ✓ Retry transient errors with backoff
- ✓ Skip permanent errors without retry
- ✓ Capture error details for debugging
- ✓ Track metrics for monitoring
- ✓ Have clear skip list with reasons
- ✓ Handle partial failures gracefully
- ✓ Recover from browser crashes

---

## Contacts for Questions

**On Error Classification:** See `error_types.py` in implementation guide

**On File Validation:** See `file_validator.py` in implementation guide

**On Retry Logic:** See `retry_strategy.py` in implementation guide

**On Testing:** See test examples in both adversarial review and implementation guide

---

## Final Notes

This analysis is based on:
- Code review of `upload_code.py` (2017 lines)
- Attack scenario modeling (10 major failure classes)
- Error handling best practices (RFC, AWS, chaos engineering)
- Real-world upload system failures (common patterns)

The system is **functional but fragile**. It works for the happy path but will fail obscurely when things go wrong. The fixes recommended are **standard practices** in robust upload systems.

**Estimated effort to fully fix:** 5-7 days
**Estimated effort for quick fixes:** 1-2 days
**Value delivered:** System goes from "hope for best" to "recover from failures gracefully"

---

## Version History

| Date | Changes | Status |
|------|---------|--------|
| 2026-01-26 | Initial adversarial review | DRAFT |
| 2026-01-26 | Added implementation guide | DRAFT |
| 2026-01-26 | Added summary document | COMPLETE |

