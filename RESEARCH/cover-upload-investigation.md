# Cover Image Upload Investigation
# Extracted from trace_20260107_182021.zip
# Date: 2026-01-31
# Status: FIXED - Root cause was timing, not selectors. See LOYALFANS-UPLOAD-FLOW.md

## 1. All setInputFiles Actions in Trace


## 2. DOM Analysis - File Input Elements

Found file inputs in snapshot for: https://www.loyalfans.com/store

```
ted"}, ["LABEL", {"_ngcontent-ng-c1511096145": "", "class": "file-upload"}, ["I", {"_ngcontent-ng-c1511096145": "", "class": "lf-plus"}], ["SPAN", {"_ngcontent-ng-c1511096145": ""}, "Upload Video"], ["INPUT", {"__playwright_value_": "", "_ngcontent-ng-c1511096145": "", "type": "file", "ng2fileselect": "", "accept": "video/mp4,video/x-m4v,video/*"}]], ["LABEL", {"_ngcontent-ng-c1511096145": "", "cl
```


## 3. Network Analysis - Upload Endpoints

- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200
- `POST https://www.loyalfans.com/api/v2/upload/video/encode/data?ngsw-bypass=true` → 200

## 4. Summary of Findings

### What Works:
- Main video upload: `input[type="file"][accept*="video"]` selector

### What Fails:
- Cover image upload: `button[name=" Upload custom cover"]` selector
- Error: 'Node is not an HTMLInputElement'

### Root Cause:
- Playwright's set_input_files() requires an actual <input type="file"> element
- The button selector finds a styled button, not the hidden file input

### Next Steps:
- Need to identify the actual <input type="file"> element for cover images
- May need to inspect live DOM during upload to find correct selector
- Alternative: Use Playwright's filechooser event to handle custom upload buttons

## 5. Detailed DOM Analysis - All File Inputs

### All INPUT type=file elements with context:

Found 0 INPUT type=file elements

## 6. ACTUAL FILE INPUT ELEMENTS (from DOM snapshots)

From trace analysis of call@47 (cover upload attempt), the page has THREE file inputs:

### 1. Main Video Input
```
accept='video/mp4,video/x-m4v,video/*'
Selector: input[type="file"][accept*="video"]
```

### 2. Cover Image Input  
```
accept='image/*, .heic'
class='upload-input'
name='file'
Selector: input[type="file"][accept*="image"][class="upload-input"]
   - OR -  input.upload-input[accept*="image"]
```

### 3. Preview Video Input
```
accept='video/*,image/gif'
class='upload-input'  
name='file'
Selector: input[type="file"][accept*="gif"]
   - OR -  input.upload-input[accept*="gif"]
```

## 7. CORRECT SELECTORS

| Upload Type | CORRECT Selector | Notes |
|-------------|------------------|-------|
| Main Video  | `input[type="file"][accept*="video"]` | Currently works ✓ |
| Cover Image | `input.upload-input[accept*="image"]` | Need to update |
| Preview Video | `input.upload-input[accept*="gif"]` | Need to update |

## 8. WHY BUTTON SELECTORS FAIL

The button selectors (e.g., `button[name=" Upload custom cover"]`) find styled 
button elements that VISUALLY trigger file selection, but Playwright's 
`set_input_files()` requires the actual `<input type="file">` element.

The Angular app uses:
- Hidden `<input type="file">` elements with class "upload-input"
- Visible styled buttons/labels that trigger the hidden inputs via JavaScript

## 9. RECOMMENDED CODE CHANGES

### Cover Image Upload:
```python
# OLD (fails):
page.get_by_role("button", name=" Upload custom cover").set_input_files(...)

# NEW (should work):
page.locator('input.upload-input[accept*="image"]').set_input_files(...)
```

### Preview Video Upload:
```python
# OLD (works but could be more specific):
page.get_by_role("button", name=" Upload custom preview video").set_input_files(...)

# NEW (more reliable):
page.locator('input.upload-input[accept*="gif"]').set_input_files(...)
```
