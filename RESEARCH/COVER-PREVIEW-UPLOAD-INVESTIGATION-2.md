# Cover/Preview Upload Investigation - Phase 2

**Date:** 2026-01-31
**Status:** IMPLEMENTED - 2026-02-01

## Current Understanding

### The Problems

1. **Cover Image Upload FAILS 100%**
   - Error: "strict mode violation: locator resolved to 2 elements"
   - Current selector: `input.upload-input[accept*="image"]`

2. **Preview Video Upload FAILS ~90%**
   - Error: "Timeout 30000ms exceeded waiting for locator"
   - Current selector: `input.upload-input[accept*="gif"]`

### Root Cause Analysis

#### Cover Image Issue

The selector `input.upload-input[accept*="image"]` matches TWO elements:

| Element | Accept Attribute | Why It Matches |
|---------|------------------|----------------|
| Cover Input | `image/*, .heic` | Contains "image" ✓ |
| Preview Input | `video/*,image/gif` | Also contains "image" (in "image/gif") ✓ |

**This is a selector specificity problem, not a timing problem.**

#### Preview Video Issue

From trace analysis:
- call@710: `input.upload-input[accept*="gif"]` → SUCCESS
- call@716: `input.upload-input[accept*="gif"]` → TIMEOUT

The same selector works sometimes and fails other times. This suggests a **timing or state issue**.

### DOM Structure (from trace)

```html
<!-- Cover Image Input -->
<span>Upload custom cover</span>
<input type="file" class="upload-input" accept="image/*, .heic" name="file">

<!-- Preview Video Input -->
<span> Upload custom preview video </span>
<input type="file" class="upload-input" accept="video/*,image/gif" name="file">
```

### playwright_codegen.py Approach (lines 29-34)

```python
# This is what worked when recording manually:
page.get_by_role("button", name=" Upload custom cover").set_input_files("thumb.jpg")
page.get_by_role("button", name=" Upload custom preview video").set_input_files("preview.mp4")
```

The codegen uses **button role with text**, not direct input selectors.

## Potential Solutions

### Option 1: Use `accept^="image"` (starts-with)
```python
# Cover: starts with "image"
page.locator('input.upload-input[accept^="image"]').set_input_files(...)

# Preview: starts with "video"
page.locator('input.upload-input[accept^="video"]').set_input_files(...)
```

**Pros:** Simple change
**Cons:** Fragile if accept attributes change

### Option 2: Use `.first`
```python
page.locator('input.upload-input[accept*="image"]').first.set_input_files(...)
```

**Pros:** Works if cover input is always first
**Cons:** Order-dependent, fragile

### Option 3: Use button role (playwright_codegen approach)
```python
page.get_by_role("button", name=" Upload custom cover").set_input_files(...)
page.get_by_role("button", name=" Upload custom preview video").set_input_files(...)
```

**Pros:** Matches what worked in recording
**Cons:** Depends on button text not changing

### Option 4: Use text-based parent locator
```python
page.locator('text="Upload custom cover"').locator('xpath=../input[type="file"]').set_input_files(...)
```

**Pros:** Very specific
**Cons:** More complex

## Timeline from Latest Log

```
18:51:59 Main video upload completed (API status: 200)
18:52:00 Uploading cover image: thumb_25324647.jpg
18:52:03 Cover image upload failed: strict mode violation (2 elements)
18:52:03 Uploading preview video (222.2 MB)
18:52:04 Preview upload initiated
18:57:03 Network-based detection failed (5min timeout)
18:57:03 Falling back to 5000ms timeout
18:57:34 Failed to upload preview: 30s timeout on locator
```

## Key Observations

1. **Main video uploads are FAST** - 1-2GB uploads complete in 50-70 seconds (~30-40 MB/s)

2. **The encode/data API signal works** - Main video completion detection is working

3. **Cover/preview inputs DO exist** after main video completes (verified in DOM snapshots)

4. **The selector is the problem**, not timing (for cover image)

5. **Preview timing is still unclear** - need more trace analysis

## Agent Investigation Results (COMPLETED)

### Finding 1: Cover Image - Selector Matches 2 Elements

The selector `input.upload-input[accept*="image"]` matches BOTH inputs because:
- Cover: `accept="image/*, .heic"` - contains "image" ✓
- Preview: `accept="video/*,image/gif"` - contains "image" in "image/gif" ✓

**This is a selector specificity bug, not a timing bug.**

### Finding 2: Preview Timeout - Form Navigation

Timeline analysis revealed:
- **call@710** at 2796738ms: SUCCESS (form was open)
- **5 MINUTE GAP** (300,024ms)
- **call@716** at 3096762ms: TIMEOUT (form was CLOSED)

DOM snapshot before call@716 showed **chat interface instead of upload form**. The user/browser navigated away during the wait.

**The preview selector itself is correct when form exists. The bug is in the fallback logic trying to re-upload to a closed form.**

### Finding 3: playwright_codegen Uses Different Approach

The working recorded automation uses role-based selectors:
```python
page.get_by_role("button", name=" Upload custom cover").set_input_files(...)
page.get_by_role("button", name=" Upload custom preview video").set_input_files(...)
```

This avoids ambiguity because button text is unique per upload type.

## Root Cause Summary

| Issue | Root Cause | Fix |
|-------|-----------|-----|
| Cover upload fails | Selector matches 2 elements | Use role-based selector |
| Preview timeout | Fallback tries to upload to closed form | Don't retry if first attempt succeeded |

## Recommended Fix

### For Cover Image
```python
# INSTEAD OF:
page.locator('input.upload-input[accept*="image"]').set_input_files(...)

# USE:
page.get_by_role("button", name=" Upload custom cover").locator('input[name="file"]').set_input_files(...)
```

### For Preview Video
```python
# INSTEAD OF:
page.locator('input.upload-input[accept*="gif"]').set_input_files(...)

# USE:
page.get_by_role("button", name=" Upload custom preview video").locator('input[name="file"]').set_input_files(...)
```

### For Preview Fallback
The current fallback logic is flawed:
1. First attempt (with expect_response): setInputFiles SUCCEEDS but expect_response TIMES OUT waiting for API
2. Fallback: tries setInputFiles AGAIN on a form that may be closed or already has file selected

**Fix:** Don't retry setInputFiles in fallback. If first setInputFiles succeeded but network detection failed, just wait longer or skip - don't try to re-upload.

## Next Steps

1. ~~Update cover image selector to use role-based approach~~ ✅ DONE
2. ~~Update preview video selector to use role-based approach~~ ✅ DONE
3. ~~Fix preview fallback logic - don't re-upload if first attempt succeeded~~ ✅ DONE
4. Test with real uploads
5. Update tests

---

## Implementation Summary (2026-02-01)

### Changes Made to upload_code.py

#### 1. Cover Image Upload (lines 1237-1248)

**Before:**
```python
cover_input = page.locator('input.upload-input[accept*="image"]')
if cover_input.count() > 0:
    cover_input.set_input_files(str(cover_path))
```

**After:**
```python
page.get_by_role("button", name=" Upload custom cover").set_input_files(str(cover_path))
```

Uses the same role-based selector from playwright_codegen.py that was proven to work during recording.

#### 2. Preview Video Upload (lines 654-720)

**Before:**
```python
preview_selector = 'input.upload-input[accept*="gif"]'
# ... used in both try and except blocks
```

**After:**
```python
preview_button = page.get_by_role("button", name=" Upload custom preview video")
# ... used with file_selected tracking
```

#### 3. Preview Fallback Logic Fix

**Before:** The fallback always retried `set_input_files()` even if first attempt succeeded:
```python
except Exception as e:
    page.locator(preview_selector).set_input_files(str(file_path))  # WRONG!
    page.wait_for_timeout(fallback_ms)
```

**After:** Track whether file selection succeeded and only retry if it didn't:
```python
file_selected = False
try:
    with page.expect_response(...):
        preview_button.set_input_files(str(file_path))
        file_selected = True  # Track success
except Exception as e:
    if file_selected:
        # File already selected - DON'T retry, just wait
        page.wait_for_timeout(fallback_ms)
    else:
        # File selection failed - retry once
        preview_button.set_input_files(str(file_path))
```

### Expected Results

| Issue | Before | After |
|-------|--------|-------|
| Cover upload | 0% success (2-element ambiguity) | Should work (unique selector) |
| Preview upload | ~50% success (fallback bug) | Should be ~100% |
| Preview timeout | Retry on closed form | Only retry if needed |
