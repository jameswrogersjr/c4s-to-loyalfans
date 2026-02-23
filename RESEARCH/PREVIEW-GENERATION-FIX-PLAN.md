# EXECUTION PLAN: Fix Critical Constraint Validation Bugs in generate_previews.py

**Created:** 2026-02-01
**Status:** IMPLEMENTED
**Authors:** Supervisor Agent + Student Agent Collaboration
**Commit:** ea4498c

---

## OVERVIEW

This plan addresses four critical bugs in `generate_previews.py`:

1. **No output validation** - Script reports success without verifying constraints
2. **CQP safety factor not adaptive** - Static 0.45 factor insufficient for bitrate variations
3. **AMD VBR lacks safety margin** - Targets source bitrate with no buffer for VBR spikes
4. **Missing bitrate fallback** - No default when ffprobe fails

### Hard Constraints (NON-NEGOTIABLE)

- ALL previews must be ≤ **400MB**
- ALL previews must be ≤ **80 seconds**
- Temp files written to `/tmp/preview_generation/` then moved to `lmedia/clip_images/`
- Failed temp files must be cleaned up

---

## DETAILED CHANGES

### CHANGE 1: Add Configuration for Retry Logic

**Location:** Lines 27-33 (after `MAX_PREVIEW_SIZE_MB`)

**Current Code:**
```python
MAX_PREVIEW_SIZE_MB = 380  # Target under 400MB with margin

# Encoder configurations: (name, device, encoder_args, supports_vbr)
# AMD GPU: supports VBR mode for precise bitrate targeting
# Intel GPU: only supports CQP mode - uses quality parameter with duration safety factor
#   CQP at qp=20 often produces ~1.6-2x source bitrate, so we reduce duration aggressively
CQP_DURATION_FACTOR = 0.45  # Safety factor for CQP encoders to stay under size limit
```

**New Code:**
```python
MAX_PREVIEW_SIZE_MB = 380  # Target under 400MB with margin
MAX_PREVIEW_SIZE_BYTES = 400 * 1024 * 1024  # Hard limit: 400MB

# Encoder configurations: (name, device, encoder_args, supports_vbr)
# AMD GPU: supports VBR mode for precise bitrate targeting
# Intel GPU: only supports CQP mode - uses quality parameter with duration safety factor
#   CQP at qp=20 often produces ~1.6-2x source bitrate, so we reduce duration aggressively
CQP_DURATION_FACTOR = 0.45  # Initial safety factor for CQP encoders
CQP_MAX_RETRIES = 3  # Maximum retry attempts for oversized CQP output
VBR_BITRATE_SAFETY_MARGIN = 0.90  # Target 90% of source bitrate for AMD (10% buffer)
VBR_FALLBACK_BITRATE_KBPS = 2000  # Default bitrate when ffprobe fails (kbps)
```

**Expected Behavior:**
- Adds explicit byte limit constant for clarity
- Configures adaptive retry mechanism for CQP
- Configures safety margin and fallback for VBR

---

### CHANGE 2: Add Constraint Validation Function

**Location:** Insert after `get_video_duration()` (after line 86)

**New Function:**
```python
def validate_constraints(file_path, max_size_bytes=MAX_PREVIEW_SIZE_BYTES, max_duration=MAX_PREVIEW_DURATION):
    """
    Validate that generated preview meets hard constraints.

    Returns: (is_valid, size_mb, actual_duration, violations)
      - is_valid: True if both constraints satisfied
      - size_mb: Actual file size in MB
      - actual_duration: Actual clip duration in seconds
      - violations: List of constraint violations (empty if valid)
    """
    violations = []

    # Check file size
    size_bytes = file_path.stat().st_size
    size_mb = size_bytes / (1024 * 1024)
    if size_bytes > max_size_bytes:
        violations.append(f"Size {size_mb:.1f}MB exceeds {max_size_bytes / (1024**2):.0f}MB limit")

    # Check duration
    actual_duration = get_video_duration(file_path)
    if actual_duration > max_duration:
        violations.append(f"Duration {actual_duration:.1f}s exceeds {max_duration}s limit")

    is_valid = len(violations) == 0
    return is_valid, size_mb, actual_duration, violations
```

**Expected Behavior:**
- Validates both size and duration constraints
- Returns detailed violation messages for logging
- Used after encoding to determine if retry is needed

---

### CHANGE 3: Enhanced Duration Calculation for Retries

**Location:** Replace lines 89-108 with enhanced function

**New Code:**
```python
def calculate_preview_duration(source_size_bytes, source_duration,
                                max_size_mb=MAX_PREVIEW_SIZE_MB,
                                max_duration=MAX_PREVIEW_DURATION,
                                actual_bitrate_ratio=None):
    """
    Calculate the optimal preview duration based on source video characteristics.

    Supports adaptive retry: if actual_bitrate_ratio is provided (from prior failed encode),
    adjusts calculation to account for encoder overshoot.

    Args:
        source_size_bytes: Source video file size in bytes
        source_duration: Source video duration in seconds
        max_size_mb: Maximum target size in MB (default: 380MB)
        max_duration: Maximum duration in seconds (default: 80s)
        actual_bitrate_ratio: Ratio of actual_output_bitrate / target_bitrate from failed attempt
                             Use None for initial attempt

    Returns: duration in seconds that satisfies both constraints
    """
    if source_duration <= 0:
        return max_duration

    # Calculate source bitrate (bytes per second)
    source_bitrate_bps = source_size_bytes / source_duration

    # If we're retrying after CQP overshoot, adjust ratio
    if actual_bitrate_ratio is not None and actual_bitrate_ratio > 1.0:
        # Apply ratio to recalculate: we know output is N times heavier than expected
        effective_source_bitrate = source_bitrate_bps * actual_bitrate_ratio
    else:
        effective_source_bitrate = source_bitrate_bps

    # Calculate how many seconds fit in max_size_mb at effective bitrate
    max_size_bytes = max_size_mb * 1024 * 1024
    duration_for_size = max_size_bytes / effective_source_bitrate

    # Return the minimum of size-constrained duration and max duration
    return min(duration_for_size, max_duration)
```

**Expected Behavior:**
- Backward compatible (actual_bitrate_ratio defaults to None)
- On retry, uses actual output bitrate from failed attempt to recalculate
- Ensures subsequent attempts are more conservative

---

### CHANGE 4: Refactor `generate_preview()` Function with Retry Logic

**Location:** Replace lines 117-233

**Overview of Changes:**
- Add retry loop for CQP (Intel) encoder
- Add safety margin for VBR (AMD) encoder with fallback bitrate
- Validate output against hard constraints
- Clean up temp files on failure
- Return False if hard constraints violated

**Key Logic Flow:**

1. **Calculate optimal duration** (apply CQP factor if Intel)
2. **Prepare encoder-specific bitrate** (VBR: 90% safety margin + fallback; CQP: quality-based)
3. **Run ffmpeg to temp location** (`/tmp/preview_generation/`)
4. **Validate output constraints** via `validate_constraints()`
5. **If valid:** Move to final location, return success
6. **If invalid (CQP):** Calculate actual bitrate ratio, retry with shorter duration (max 3 retries)
7. **If invalid (VBR) or max retries exceeded:** Clean up temp, return failure

**New Helper Function:**
```python
def generate_preview_retry_helper(video_path, preview_path, encoder_config,
                                   retry_count, adjusted_duration, start_time):
    """Helper function to retry preview generation with adjusted parameters."""
```

**Expected Behavior:**
- Validates output against both hard constraints (400MB, 80s)
- Returns False if constraints violated (instead of current True)
- For CQP (Intel): Retries up to 3 times with adaptive duration calculation
- For VBR (AMD): Applies 10% safety margin and uses fallback bitrate when ffprobe fails
- Always cleans up failed temp files
- Detailed logging of all constraint violations and retry attempts

---

## VALIDATION TEST CASES

### Test Case 1: VBR Encoder with Fallback Bitrate

**Scenario:** ffprobe fails to detect bitrate (returns 0)

**Expected:**
- `target_bitrate_kbps = VBR_FALLBACK_BITRATE_KBPS = 2000`
- ffmpeg command includes `-b:v 1800k` (2000 * 0.90)
- Output should be constrained to 400MB

### Test Case 2: CQP First Attempt Overshoots

**Scenario:** CQP encodes at 1.8x expected bitrate, exceeds 400MB on first try

**Expected:**
- `validate_constraints()` detects violation
- Retry 1: `actual_bitrate_ratio = 1.8`, new duration reduced proportionally
- If still violated after 3 retries: returns False with violation list
- Temp file cleaned up

### Test Case 3: VBR with Safety Margin

**Scenario:** Source bitrate = 5000kbps, calculates valid preview

**Expected:**
- `target_bitrate_kbps = int(5000 * 0.90) = 4500`
- Duration calculation uses source_size, not target bitrate
- Output ≤ 400MB, ≤ 80s

### Test Case 4: Hard Constraint Enforcement

**Scenario:** Any valid preview should never exceed 400MB or 80s

**Expected:**
- All successful previews in `lmedia/clip_images/` meet constraints
- No preview file exists if generation failed
- Temp files in `/tmp/preview_generation/` cleaned up

**Verification:**
```bash
# After successful run:
for file in lmedia/clip_images/*.mp4; do
  size_mb=$(stat -c%s "$file" | awk '{print $1 / 1024 / 1024}')
  duration=$(ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1:nokey=1 "$file")
  echo "$file: ${size_mb}MB, ${duration}s"
done
```

---

## INTEGRATION POINTS

### Interaction with `upload_code.py`

- Lines 1262-1275 in upload_code.py receive VALIDATED previews
- No oversized/overlong previews will reach LoyalFans
- Preview upload failure becomes rare (only if network/site issue, not size issue)

### Interaction with tracking files

- `processed_clips.txt` and `skip_list.txt` remain unchanged
- Failed previews return False, not added to processed_clips.txt
- Can be retried in next run

---

## SUMMARY OF CODE CHANGES

| Component | Lines | Change | Impact |
|-----------|-------|--------|--------|
| Configuration | 27-35 | Add constraint limits and retry config | Enables adaptive retry and safety margins |
| New Function | After 86 | `validate_constraints()` | Validates all outputs before moving |
| Duration Calc | 89-108 | Add `actual_bitrate_ratio` parameter | Supports adaptive retry |
| Main Function | 117-233 | Complete refactor with validation loop | Enforces hard constraints, implements retry |
| Helper | New | `generate_preview_retry_helper()` | Handles CQP retries with adaptive duration |

**Estimated Changes:**
- Total additions: ~250 lines
- Total modifications: ~120 lines
- Total deletions: ~40 lines (replaced)

---

## ROLLBACK PLAN

If issues arise:
1. Revert to previous version of `generate_previews.py`
2. Previews in `lmedia/clip_images/` remain (are cumulative)
3. Restart with limited number to validate fix: `python generate_previews.py 5`

---

## CONFIRMATION CHECKLIST

Before implementation:
- [ ] Review all code changes
- [ ] Confirm temp directory usage (`/tmp/preview_generation/`)
- [ ] Confirm move destination (`lmedia/clip_images/`)
- [ ] Approve hard constraint limits (400MB, 80s)
- [ ] Approve retry mechanism (3 retries for CQP)

---

## NEXT STEPS

1. User reviews and approves this plan
2. Implement changes to `generate_previews.py`
3. Run limited test: `python generate_previews.py 5`
4. Validate all outputs meet constraints
5. Run full batch if tests pass
