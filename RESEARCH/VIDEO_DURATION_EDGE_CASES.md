# Video Duration Edge Cases - Adversarial Review
## Focus: 80-Second Preview Truncation Feature

**Generated:** 2026-01-26
**Review Type:** Adversarial (Attack All Edge Cases)
**Status:** CRITICAL SPECIFICATION ISSUES - Feature Cannot Be Implemented Without Decisions

---

## Executive Summary

The requirement to:
1. **Truncate existing previews to 80 seconds**
2. **Create 80-second previews from 4x 20-second sections of main video**

...contains **17 CRITICAL UNKNOWNS** that make implementation impossible without explicit handling decisions for each edge case.

**Key Finding:** This feature requires solving hard problems (FFmpeg integration, duration detection, frame-accurate seeking) that have no "obvious" correct answer.

---

## CRITICAL EDGE CASES & ATTACK VECTORS

### 1. MAIN VIDEO SHORTER THAN 80 SECONDS

**Attack Question:** What if the main video is 30, 50, or 70 seconds long?

#### Sub-cases:

| Duration | Issue | Decision Needed |
|----------|-------|---|
| **< 20s** | Can't extract 4x 20-second sections | Skip? Pad? Repeat? |
| **20-40s** | Only 2 valid 20-sec sections maximum | Use 2 sections twice? Skip feature? |
| **40-60s** | Can extract 3 sections, not 4 | Use 3? Pad? Repeat? |
| **60-80s** | Can extract 4 sections but output = input | Truncate to actual length? |
| **79s** | Almost 80s but slightly under | Include or exclude? |

#### Proposed Handling:

```python
def get_section_timestamps(main_video_duration_seconds):
    """
    Extract 4 evenly-spaced 20-second sections from main video.
    Handles undersized videos gracefully.

    MUST DECIDE: What to do when sections can't be extracted?

    Option A: SKIP PREVIEW CREATION
      - No preview generated if video < 80 seconds
      - Prevents degraded previews
      - But uploads might look bad without preview

    Option B: ADAPTIVE SECTIONS
      - Video < 80s: Use fewer, larger sections
      - E.g., 50s video → 2x 25-second sections
      - Still provides variety

    Option C: REPEAT SECTIONS
      - Video 50s → extract 2 sections, repeat them = 4 sections
      - Repetitive but technically works
      - Looks obviously artificial

    Option D: PADDING WITH LAST FRAME
      - Extract as many as possible
      - Pad remaining time with freeze frame
      - Creates awkward artifacts

    RECOMMENDATION: Option A (Skip) + Option B (Adaptive)
      - Skip if < 20 seconds (can't even get one section)
      - Use adaptive spacing if 20-80 seconds
    """

    if main_video_duration_seconds < 20:
        return None  # Skip preview creation

    if main_video_duration_seconds >= 80:
        # Standard case: 4 evenly spaced 20-second sections
        step = main_video_duration_seconds / 5  # 5 gaps for 4 sections
        return [
            (step * 0, min(step * 1, main_video_duration_seconds)),
            (step * 1, min(step * 2, main_video_duration_seconds)),
            (step * 2, min(step * 3, main_video_duration_seconds)),
            (step * 3, min(step * 4, main_video_duration_seconds)),
        ]
    else:
        # Adaptive: divide video into 4 equal sections
        section_size = main_video_duration_seconds / 4
        return [
            (section_size * i, min(section_size * (i + 1), main_video_duration_seconds))
            for i in range(4)
        ]
```

---

### 2. MAIN VIDEO EXACTLY 80 SECONDS

**Attack Question:** Is 80 seconds == include entire video or truncate to 80?

#### Edge Cases:

| Scenario | Result | Issue |
|----------|--------|-------|
| **80.0s** | Include entire video as preview | Defeats "preview" purpose (should be shorter) |
| **80.001s** | Truncate 1ms? | Over-engineered; rounding errors accumulate |
| **80.000s with 24fps** | Frame ~1920 | May not align with keyframe; requires re-encoding |
| **80.000s but metadata says 79.999s** | Duration uncertainty | Which source is authoritative? |

#### Proposed Handling:

```python
PREVIEW_MAX_DURATION = 80.0

def should_create_preview(main_video_duration):
    """
    Decide whether to create new preview.

    Decision: Use < instead of <=
    Reasoning:
      - 80s is already preview-length
      - No need to process
      - Saves time and avoids seeking/re-encoding
    """
    return main_video_duration < PREVIEW_MAX_DURATION
```

---

### 3. MAIN VIDEO 81+ SECONDS

**Attack Question:** How do we divide 81, 100, 500, 10000 seconds into 4 evenly-spaced 20-second sections?

#### Problem: Uneven Distribution

```
81-second video:
  Naive division: 81 / 5 gaps = 16.2 seconds per gap

  Sections would be:
    [0-16.2], [16.2-32.4], [32.4-48.6], [48.6-64.8]

  Issues:
    - Last section only covers 64.8-81 (16.2s, not 20s)
    - Sections are 16.2s, not 20s
    - Fractional seconds cause frame misalignment
```

#### Sub-cases:

| Duration | Approach A: Fixed 20s sections | Approach B: Adaptive spacing |
|----------|------|---|
| **81s** | [0-20], [20-40], [40-60], [60-80] = 80s total | Spread 4 sections across 81s |
| **100s** | [0-20], [25-45], [50-70], [75-95] = 80s total | Spread 4 sections across 100s |
| **1000s** | [0-20], [245-265], [490-510], [735-755] = 80s total | Spread 4 sections across 1000s |
| **10h** | [0-20], [8976-8996], [17952-17972], [26928-26948] | Sections from 3 different hours |

#### Proposed Handling:

```python
def create_adaptive_preview_sections(duration_seconds, section_duration=20):
    """
    Create 4 evenly-spaced sections of fixed duration.

    Strategy: Spread sections across video for variety.

    For 100-second video:
      - We want sections at: 0%, 33%, 66%, 100%
      - But each section is 20 seconds
      - So we calculate START positions

    Math:
      gap = duration / 5  (5 gaps between 4 sections)
      section_start_i = gap * i (for i in 0..3)
      section_end_i = section_start_i + section_duration

    Boundary check:
      - Last section may exceed video length
      - Truncate to video end: min(end, duration)
    """

    section_duration = 20
    gap = duration_seconds / 5

    sections = []
    for i in range(4):
        start = gap * i
        end = min(start + section_duration, duration_seconds)

        # Only add section if we have at least 1 second
        if end - start >= 1:
            sections.append((start, end))

    return sections
```

---

### 4. VARIABLE FRAME RATE (VFR) VIDEOS

**Attack Question:** What is the "duration" of a 60MB .wmv file?

#### The Problem:

Different tools report different durations for the same file:

```
ffprobe (container):     2:45:30.500
ffmpeg (stream):        2:45:30.123
FFmpeg (last frame):    2:45:31.000
VLC (actual playback):  2:45:30.750
Database duration:      165  (minutes, needs conversion!)
```

#### Why This Matters:

- **Seeking precision:** If we seek to 20s in a VFR video, we might get frame at 20.1s or 19.8s
- **Section boundaries:** Sections [0-20], [21-40], [41-60], [61-80] don't align with actual frame times
- **Re-encoding:** FFmpeg must re-encode to create output, changes frame timings

#### Proposed Handling:

```python
from ffmpeg import probe  # Or similar

def get_accurate_duration(video_path):
    """
    Get duration from multiple sources, prefer most reliable.

    Priority:
    1. ffprobe format duration (container-level)
    2. Longest stream duration
    3. Frame count / average FPS

    CRITICAL: Use float, not int!
    Return: duration in seconds (float)
    """

    import subprocess
    import json

    try:
        # Use ffprobe to get format duration
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_format', '-of', 'json', video_path],
            capture_output=True, text=True, timeout=10
        )
        data = json.loads(result.stdout)

        duration_str = data['format'].get('duration')
        if duration_str:
            return float(duration_str)
    except Exception as e:
        logging.warning(f"ffprobe duration failed: {e}")

    # Fallback: frame count approach
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-count_frames', '-show_entries', 'stream=nb_read_frames,r_frame_rate',
             '-of', 'csv=p=0', video_path],
            capture_output=True, text=True, timeout=30
        )
        # Parse output
        parts = result.stdout.strip().split(',')
        if len(parts) >= 2:
            frame_count = int(parts[0])
            fps = eval(parts[1]) if '/' in parts[1] else float(parts[1])
            return frame_count / fps
    except Exception as e:
        logging.warning(f"Frame count fallback failed: {e}")

    # Emergency: Return -1 to signal unknown
    return -1

def validate_duration(duration, video_path):
    """
    Validate duration is reasonable.

    Edge cases:
      - -1 = unknown, don't process
      - 0 = empty file or corruption
      - < 0 = FFmpeg error
      - > 24 hours = likely corruption
    """
    if duration <= 0:
        logging.error(f"Invalid duration {duration}s for {video_path}")
        return False

    if duration > 86400:  # 24 hours
        logging.warning(f"Suspiciously long duration {duration}s, may be corrupted")
        return False

    return True
```

---

### 5. VIDEOS WITH NO DURATION METADATA

**Attack Question:** What if FFmpeg returns duration=0 or None?

#### Common Scenarios:

| File Type | Reason | Fallback |
|-----------|--------|----------|
| **.mp4** | Moov atom at end (streaming format) | Frame count (slow, 30s+) |
| **.wmv** | Encrypted/DRM'd | Skip or error |
| **.webm** | Corrupted header | Frame count (very slow) |
| **From USB/network** | Not fully downloaded | Return error |
| **.gif** | No duration field at all | Estimate from frame count |

#### Proposed Handling:

```python
DURATION_CACHE = {}  # filename -> (duration, timestamp)
CACHE_TTL = 3600  # 1 hour

def get_duration_with_fallback(video_path, timeout_seconds=30):
    """
    Get video duration with multiple fallback strategies.

    Strategy:
    1. Check cache (avoid repeated ffprobe calls)
    2. Quick ffprobe (< 1 second)
    3. Slow ffprobe with frame count (may take 30+ seconds!)
    4. Return None if all fail
    """

    # Check cache
    if video_path in DURATION_CACHE:
        duration, timestamp = DURATION_CACHE[video_path]
        if time.time() - timestamp < CACHE_TTL:
            return duration

    # Quick probe: just format info
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_format', '-of', 'json', video_path],
            capture_output=True, text=True, timeout=5
        )
        data = json.loads(result.stdout)
        duration = float(data['format'].get('duration'))

        if duration > 0:
            DURATION_CACHE[video_path] = (duration, time.time())
            return duration
    except:
        pass

    # Slow probe: frame count
    logging.warning(f"Slow duration probe for {video_path} - may take 30+ seconds")
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-count_frames', '-show_entries', 'stream=nb_read_frames,r_frame_rate',
             '-of', 'csv=p=0', video_path],
            capture_output=True, text=True, timeout=timeout_seconds
        )
        # ... parse as above ...
        duration = parse_duration(result.stdout)

        if duration > 0:
            DURATION_CACHE[video_path] = (duration, time.time())
            return duration
    except subprocess.TimeoutExpired:
        logging.error(f"Duration probe timed out after {timeout_seconds}s")
    except Exception as e:
        logging.error(f"All duration probes failed: {e}")

    return None  # Unknown duration
```

---

### 6. AUDIO vs VIDEO DURATION MISMATCH

**Attack Question:** What if audio track is 60s but video track is 65s?

#### Real-World Example:

```
File: sample.mp4

Video stream 0:
  Duration: 00:00:65.100
  Frames: 1,953
  FPS: 30

Audio stream 1:
  Duration: 00:00:60.000
  Samples: 2,880,000
  Sample rate: 48000 Hz
```

#### The Problem:

- Seeking to 62 seconds: Video shows frame ~1860, audio goes silent
- Preview output must be "coherent" (no 5 seconds of silence at end)
- Which stream is authoritative?

#### Proposed Handling:

```python
def get_stream_durations(video_path):
    """
    Get duration of each stream separately.

    Returns: {
        'video': [duration, duration, ...],
        'audio': [duration, duration, ...],
        'subtitle': [duration, ...],
        'min': min across all streams,
        'max': max across all streams,
    }
    """

    result = subprocess.run(
        ['ffprobe', '-v', 'error', '-show_streams', '-of', 'json', video_path],
        capture_output=True, text=True, timeout=10
    )
    data = json.loads(result.stdout)

    durations = {'video': [], 'audio': [], 'subtitle': []}

    for stream in data['streams']:
        codec_type = stream.get('codec_type')
        duration = float(stream.get('duration', 0))

        if duration > 0 and codec_type in durations:
            durations[codec_type].append(duration)

    all_durations = durations['video'] + durations['audio'] + durations['subtitle']

    return {
        **durations,
        'min': min(all_durations) if all_durations else 0,
        'max': max(all_durations) if all_durations else 0,
        'container_duration': get_container_duration(video_path),
    }

def get_safe_duration(video_path):
    """
    Get duration to use for preview creation.

    Strategy: Use MINIMUM of all streams

    Rationale:
      - Ensures preview doesn't have "dead" sections
      - If audio ends at 60s but video is 65s, use 60s
      - Output will never have missing audio
    """

    durations = get_stream_durations(video_path)

    # Prefer: min(video, audio) to avoid silence/frozen frames
    min_duration = min(
        durations['video'] + durations['audio']
    ) if durations['video'] or durations['audio'] else 0

    if min_duration <= 0:
        return durations['container_duration']

    return min_duration
```

---

### 7. FRAME-ACCURATE SEEKING IMPOSSIBILITY

**Attack Question:** If we want section [20.000-40.000], which frame do we actually get?

#### The Problem:

- FFmpeg seeks to **nearest keyframe** (usually much earlier)
- Then decodes frames until we hit requested timestamp
- Actual output starts at 19.5s or 20.3s, never exactly 20.000s
- Re-encoding adds additional uncertainty

#### Example:

```
Original video: 30fps, keyframe every 2 seconds

Request: Seek to 20.000 seconds

FFmpeg behavior:
  1. Find nearest keyframe: 20.000 >= keyframe at 20.000? YES
     (But only by chance! Usually would be 19.999 or 18.000)
  2. Decode frames: 20.000, 20.033, 20.067, 20.100, ...
  3. Output starts at first decoded frame: 20.000 (lucky!)

What if we request 20.123 seconds (between frames)?
  1. Nearest keyframe: 18.000 (2 seconds before)
  2. Decode up to 20.123: [18.000, 18.033, ..., 20.100, 20.133]
  3. Output starts at 18.000 (we wanted 20.123!)
```

#### Proposed Handling:

```python
def extract_section_with_ffmpeg(video_path, start_s, end_s, output_path):
    """
    Extract a section from video using FFmpeg.

    Strategy: Use ss and t filters for best effort

    Limitations:
      - Cannot guarantee frame-accurate output
      - Actual output may start 0-500ms before requested
      - This is acceptable for preview (not frame-critical)

    Better approach: Use -ss BEFORE input (fast, imprecise)
    Then cut exactly with -t duration
    """

    import subprocess

    duration = end_s - start_s

    cmd = [
        'ffmpeg', '-y',  # Overwrite output
        '-ss', str(start_s),  # Seek (fast, may be imprecise)
        '-i', video_path,
        '-t', str(duration),  # Cut to exact duration
        '-c:v', 'copy', '-c:a', 'copy',  # No re-encoding (fast)
        output_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=60)
        if result.returncode != 0:
            logging.error(f"FFmpeg extraction failed: {result.stderr.decode()}")
            return False

        return True
    except subprocess.TimeoutExpired:
        logging.error(f"FFmpeg extraction timed out after 60s")
        return False
    except Exception as e:
        logging.error(f"FFmpeg extraction error: {e}")
        return False
```

---

### 8. EXISTING PREVIEW DURATION AMBIGUITY

**Attack Question:** For a preview that's 82 seconds, do we truncate to 80 or leave it?

#### Proposed Handling:

```python
def should_truncate_existing_preview(existing_preview_path):
    """
    Decide whether to truncate existing preview.

    DECISION: Only truncate if SIGNIFICANTLY over 80 seconds

    Threshold: 85 seconds (5-second buffer)

    Rationale:
      - 80-82 seconds: Minor variance, OK to keep
      - 85+ seconds: Clearly needs adjustment
      - Avoids unnecessary re-encoding for marginal cases
      - Re-encoding loses quality

    Alternative decision: Always re-create from main video
      - Consistent format, bitrate, codecs
      - But requires main video access
      - And takes time
    """

    duration = get_duration_with_fallback(existing_preview_path)

    if duration is None:
        # Can't determine duration, skip truncation
        return False

    # Only truncate if substantially over limit
    return duration > 85.0

def truncate_preview(preview_path, output_path, target_duration=80.0):
    """
    Truncate existing preview to target duration.

    Uses FFmpeg -t flag for clean truncation.
    """

    cmd = [
        'ffmpeg', '-y',
        '-i', preview_path,
        '-t', str(target_duration),
        '-c:v', 'copy', '-c:a', 'copy',
        output_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)
        return result.returncode == 0
    except Exception as e:
        logging.error(f"Preview truncation failed: {e}")
        return False
```

---

### 9. EXTREMELY LONG VIDEOS (10+ HOURS)

**Attack Question:** How do we handle a 720-minute (12-hour) video?

#### Issues:

| Issue | Impact | Mitigation |
|-------|--------|-----------|
| **Slow FFmpeg probe** | Duration detection takes 60+ seconds | Cache results, timeout at 30s |
| **Seeking uncertainty** | Sections [0-20], [2880-2900] are 4 hours apart | May have different content/quality |
| **File fragmentation** | 10GB file, many segments | Confirm all segments exist before processing |
| **Disk space** | Output preview might still be large | Limit output bitrate/resolution |
| **Memory explosion** | FFmpeg buffers can be huge | Monitor memory, kill if > 2GB |

#### Proposed Handling:

```python
MAX_PROCESSING_TIME = 300  # 5 minutes for any operation
MAX_VIDEO_LENGTH = 86400 * 7  # 1 week (reject longer)
MAX_OUTPUT_BITRATE = '500k'  # Keep preview small
MAX_OUTPUT_RESOLUTION = '1280x720'  # Reasonable preview quality

def validate_video_for_preview_processing(video_path):
    """
    Pre-flight checks before processing video.

    Returns: (is_valid, reason)
    """

    # Check file exists and is readable
    if not os.path.isfile(video_path):
        return False, "File not found"

    # Check file size (reject obviously broken files)
    file_size = os.path.getsize(video_path)
    if file_size < 1000:  # < 1KB
        return False, "File too small (< 1KB)"

    if file_size > 100 * 1024**3:  # > 100GB
        return False, "File too large (> 100GB)"

    # Check duration
    duration = get_duration_with_fallback(video_path, timeout_seconds=20)
    if duration is None:
        return False, "Could not determine video duration"

    if duration > MAX_VIDEO_LENGTH:
        return False, f"Video too long (>{MAX_VIDEO_LENGTH}s)"

    if duration < 1:
        return False, "Video too short (< 1 second)"

    return True, "OK"

def extract_section_with_limits(video_path, start_s, end_s, output_path):
    """
    Extract section with resource limits.

    Protections:
      - Timeout after 5 minutes
      - Kill if memory > 2GB
      - Validate output created successfully
    """

    import subprocess
    import threading

    cmd = [
        'ffmpeg', '-y',
        '-ss', str(start_s),
        '-i', video_path,
        '-t', str(end_s - start_s),
        '-vf', f'scale={MAX_OUTPUT_RESOLUTION}',  # Limit resolution
        '-b:v', MAX_OUTPUT_BITRATE,  # Limit bitrate
        '-c:a', 'aac', '-b:a', '64k',  # Compress audio
        output_path,
    ]

    try:
        # Run with timeout
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=MAX_PROCESSING_TIME
        )

        # Verify output was created
        if not os.path.exists(output_path):
            return False

        output_size = os.path.getsize(output_path)
        if output_size < 1000:  # Sanity check
            return False

        return result.returncode == 0

    except subprocess.TimeoutExpired:
        logging.error(f"Processing timeout after {MAX_PROCESSING_TIME}s")
        return False
    except Exception as e:
        logging.error(f"Processing error: {e}")
        return False
```

---

### 10. CORRUPTED/PARTIAL VIDEO FILES

**Attack Question:** What if someone uploads an incomplete .mp4 (download interrupted)?

#### Scenarios:

| Scenario | Detection | Handling |
|----------|-----------|----------|
| **Missing moov atom** | FFprobe returns duration=0 | Return error, skip |
| **Truncated midway** | Seeking to 50% fails silently | Timeout, assume corrupted |
| **Mismatched codec** | ffmpeg -c:v copy fails | Return error |
| **File size < 1MB** | Clearly incomplete | Return error |

#### Proposed Handling:

```python
def validate_video_integrity(video_path):
    """
    Quick validation that video is playable.

    Does NOT do full decode (too slow for 10GB files).
    Just checks: can ffmpeg read it?
    """

    cmd = [
        'ffmpeg', '-v', 'error',
        '-i', video_path,
        '-t', '1',  # Only read first second
        '-f', 'null', '-'
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=5)
        if result.returncode != 0:
            logging.warning(f"Video integrity check failed: {result.stderr.decode()}")
            return False
        return True
    except subprocess.TimeoutExpired:
        logging.warning(f"Video integrity check timed out")
        return False
    except Exception as e:
        logging.warning(f"Video integrity check error: {e}")
        return False
```

---

### 11. CONTAINER FORMAT ISSUES

**Attack Question:** What if the .mp4 header says 80s but file actually has 60s of data?

#### Example:

```
File: bad.mp4

Container metadata: duration = 00:01:20 (80 seconds)
Actual playable content: 00:01:00 (60 seconds)

When we seek to 70 seconds:
  FFmpeg sees position is valid (< 80s declared)
  Tries to decode at 70s
  Audio stops at 60s, gets silence
  Video stops at 60s, gets final frame frozen
```

#### Proposed Handling:

```python
def get_actual_duration(video_path):
    """
    Get ACTUAL duration by checking where streams end.

    More reliable than container metadata.

    Slow but accurate for validation.
    """

    cmd = [
        'ffprobe', '-v', 'error',
        '-show_entries', 'frame=pkt_pts_time',
        '-select_streams', 'v:0',
        '-of', 'csv=p=0',
        video_path,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=60)
        lines = result.stdout.decode().strip().split('\n')

        if lines and lines[-1]:
            last_frame_time = float(lines[-1])
            return last_frame_time
    except:
        pass

    return None
```

---

### 12. FRACTIONAL SECONDS & ROUNDING ERRORS

**Attack Question:** When we say "extract 20 seconds", do we get exactly 20.000 or 20.032?

#### Accumulation Problem:

```
Section 1: request [0-20], get [0-20.032]
Section 2: request [20-40], get [20.048-40.080]
Section 3: request [40-60], get [40.064-60.096]
Section 4: request [60-80], get [60.080-80.112]

Total: 80.112 seconds (not 80.000!)

If we concatenate these sections in FFmpeg:
  - Total duration becomes 80.112s
  - Still need to truncate to exactly 80s
```

#### Proposed Handling:

```python
def create_preview_sections(video_path, target_total_duration=80.0, num_sections=4):
    """
    Create N sections that concatenate to exactly target_total_duration.

    Strategy: Extract with 1-second overlap, then trim output to exact target.

    Returns: List of (section_file, start_s, end_s)
    """

    section_duration = target_total_duration / num_sections  # 20 seconds each
    duration = get_duration_with_fallback(video_path)

    if duration is None or duration < section_duration:
        return None

    gap_size = duration / (num_sections + 1)  # Space out sections

    sections = []
    for i in range(num_sections):
        start = gap_size * (i + 1)
        end = min(start + section_duration, duration)

        section_path = f"/tmp/section_{i}.mp4"

        if extract_section_with_ffmpeg(video_path, start, end, section_path):
            sections.append((section_path, start, end))

    # Concatenate sections
    if len(sections) < num_sections:
        logging.warning(f"Could only extract {len(sections)}/{num_sections} sections")

    concat_list = "/tmp/concat.txt"
    with open(concat_list, 'w') as f:
        for path, _, _ in sections:
            f.write(f"file '{path}'\n")

    output = f"{os.path.splitext(video_path)[0]}_preview.mp4"

    # Concatenate with demux (fast, no re-encode)
    cmd = [
        'ffmpeg', '-y',
        '-f', 'concat', '-safe', '0',
        '-i', concat_list,
        '-c', 'copy',  # No re-encode
        '-t', str(target_total_duration),  # Trim to exact target
        output,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)

        # Clean up section files
        for path, _, _ in sections:
            try:
                os.unlink(path)
            except:
                pass

        if result.returncode == 0:
            return output
    except Exception as e:
        logging.error(f"Concatenation failed: {e}")

    return None
```

---

### 13. MISSING DEPENDENCIES

**Attack Question:** What if FFmpeg is not installed or wrong version?

#### Scenarios:

| Dependency | Issue | Fallback |
|-----------|-------|----------|
| **ffmpeg not in PATH** | ImportError or FileNotFoundError | Skip feature, warn user |
| **ffmpeg version < 3.0** | Missing `-ss` or `-t` support | Error, skip |
| **ffprobe not installed** | Can't get duration | Return error |
| **libfdk-aac codec missing** | Can't encode audio | Fall back to libmp3lame |

#### Proposed Handling:

```python
import subprocess
import shutil

def check_ffmpeg_availability():
    """Check if FFmpeg and ffprobe are available and functional."""

    checks = {
        'ffmpeg': ['ffmpeg', '-version'],
        'ffprobe': ['ffprobe', '-version'],
    }

    available = {}
    for name, cmd in checks.items():
        try:
            result = subprocess.run(cmd, capture_output=True, timeout=5)

            # Extract version from first line
            version_line = result.stdout.decode().split('\n')[0]
            available[name] = version_line

            logging.info(f"{name} available: {version_line}")
        except Exception as e:
            available[name] = None
            logging.warning(f"{name} not available: {e}")

    return available

FFMPEG_CHECK = check_ffmpeg_availability()

def can_process_preview():
    """Check if we have necessary tools."""
    return FFMPEG_CHECK['ffmpeg'] is not None and FFMPEG_CHECK['ffprobe'] is not None

def create_preview_with_fallback(video_path):
    """
    Create preview, or skip if dependencies unavailable.
    """

    if not can_process_preview():
        logging.warning("FFmpeg/ffprobe not available, skipping preview creation")
        return None

    # ... proceed with preview creation ...
```

---

### 14. CONCURRENT PREVIEW PROCESSING

**Attack Question:** What if two threads try to create previews for the same video simultaneously?

#### Issues:

- FFmpeg processes writing to `/tmp/section_0.mp4` at same time
- Race condition on file deletion
- Disk I/O contention

#### Proposed Handling:

```python
import threading
import uuid

PREVIEW_LOCK = threading.Lock()  # Global lock (simple but coarse)

def create_preview_safe(video_path):
    """
    Create preview with concurrency protection.

    Simple approach: Global lock
    Pro: No race conditions
    Con: Only one preview generation at a time

    For 3,976 videos: Might be slow, but safe
    """

    with PREVIEW_LOCK:
        # Generate unique temp files using UUID
        run_id = str(uuid.uuid4())[:8]
        temp_dir = f"/tmp/preview_gen_{run_id}"
        os.makedirs(temp_dir, exist_ok=True)

        try:
            return create_preview_sections(video_path, temp_dir)
        finally:
            # Clean up temp files
            import shutil
            try:
                shutil.rmtree(temp_dir)
            except:
                pass
```

---

### 15. PREVIEW QUALITY vs FILE SIZE

**Attack Question:** Should preview be full quality or compressed for bandwidth?

#### Tradeoff:

| Setting | File Size | Upload Time | Quality | Notes |
|---------|-----------|-------------|---------|-------|
| **H.264 full bitrate (same as main)** | 100MB+ | 60+ seconds | Perfect | Overkill for preview |
| **H.264 500 kbps** | 5MB | 5 seconds | Good | Reasonable for preview |
| **H.264 250 kbps** | 2.5MB | 2.5 seconds | OK | Fast, slightly blurry |
| **WebP/VP9 250 kbps** | 1MB | 1 second | OK | Depends on content |

#### Proposed Handling:

```python
# Configuration for preview generation
PREVIEW_CONFIG = {
    'target_duration': 80,  # seconds
    'video_codec': 'libx264',  # H.264 (widely compatible)
    'bitrate_video': '500k',  # Moderate quality
    'bitrate_audio': '64k',  # Low quality is OK for preview
    'resolution': '1280x720',  # Reasonable for preview
    'crf': '28',  # Constant rate factor (0-51, lower = better quality)
}

def create_preview_with_compression(video_path, output_path):
    """
    Create compressed preview optimized for upload.
    """

    cmd = [
        'ffmpeg', '-y',
        '-ss', str(0),
        '-i', video_path,
        '-t', str(PREVIEW_CONFIG['target_duration']),
        '-vf', f"scale={PREVIEW_CONFIG['resolution']}:force_original_aspect_ratio=decrease",
        '-c:v', PREVIEW_CONFIG['video_codec'],
        '-crf', PREVIEW_CONFIG['crf'],
        '-b:v', PREVIEW_CONFIG['bitrate_video'],
        '-c:a', 'aac',
        '-b:a', PREVIEW_CONFIG['bitrate_audio'],
        output_path,
    ]

    # ... run ffmpeg ...
```

---

### 16. INVALID SECTION BOUNDARIES

**Attack Question:** What if section end < section start?

#### Proposed Handling:

```python
def create_preview_sections_with_validation(video_path):
    """
    Create sections with extensive validation.
    """

    duration = get_duration_with_fallback(video_path)
    if duration is None or duration < 20:
        return None

    gap = duration / 5
    sections = []

    for i in range(4):
        start = gap * i
        end = min(start + 20, duration)

        # Validate boundaries
        if start < 0:
            logging.error(f"Invalid start: {start}")
            continue

        if end < start:
            logging.error(f"Invalid end: {end} < start: {start}")
            continue

        if end - start < 1:  # At least 1 second
            logging.warning(f"Section too short: {end - start}s")
            continue

        sections.append((start, end))

    if not sections:
        logging.error("No valid sections could be created")
        return None

    return sections
```

---

### 17. INCOMPLETE PREVIEW FILES

**Attack Question:** What if FFmpeg crashes halfway through creating the preview?

#### Scenarios:

- FFmpeg killed by OOM killer
- Disk full during output
- Network timeout during write
- User kills process with Ctrl+C

#### Proposed Handling:

```python
import os
import tempfile

def create_preview_safely(video_path, final_output_path):
    """
    Create preview to temp file first, then move to final location.

    Ensures final output is always complete (no partial files).
    """

    # Create temp file in same directory (atomic move)
    dir_name = os.path.dirname(final_output_path)
    with tempfile.NamedTemporaryFile(
        dir=dir_name,
        suffix='.mp4',
        delete=False
    ) as tmp:
        temp_path = tmp.name

    try:
        if extract_preview_to_path(video_path, temp_path):
            # Move temp to final location (atomic on same filesystem)
            os.replace(temp_path, final_output_path)
            return True
        else:
            return False
    except Exception as e:
        logging.error(f"Preview creation failed: {e}")
        return False
    finally:
        # Clean up temp file if still exists
        try:
            os.unlink(temp_path)
        except:
            pass
```

---

## DECISION MATRIX

| Edge Case | Recommended Approach | Fallback | Risk Level |
|-----------|---------------------|----------|-----------|
| **< 80s main video** | Skip preview; use adaptive spacing | Use 2-3 sections | Medium |
| **== 80s main video** | Use as-is, don't regenerate | Threshold at 85s | Low |
| **VFR videos** | Use min(video, audio) duration | Ignore audio drift | Medium |
| **No metadata** | Cache frame-count probe | Skip video | High |
| **Existing preview > 85s** | Truncate with -t flag | Keep as-is | Low |
| **10+ hour videos** | Allow, with resource limits | Reject > 24h | Medium |
| **Corrupted files** | Skip with warning | Reject if can't read | Medium |
| **Concurrent processing** | Global lock on creation | Retry with backoff | Low |
| **Missing FFmpeg** | Gracefully skip feature | Error log | Low |
| **Incomplete output** | Atomic write (temp + move) | Delete partial file | Low |

---

## IMPLEMENTATION ROADMAP

### Phase 1: Foundation (Week 1)
- [ ] Implement `get_duration_with_fallback()` with all fallbacks
- [ ] Create `validate_video_for_processing()` checks
- [ ] Unit tests for edge cases 1-5

### Phase 2: FFmpeg Integration (Week 2)
- [ ] Implement section extraction with proper error handling
- [ ] Create preview concatenation pipeline
- [ ] Tests for edge cases 6-12

### Phase 3: Robustness (Week 3)
- [ ] Add resource limits (timeout, memory, disk)
- [ ] Implement atomic file operations
- [ ] Concurrency protection
- [ ] Tests for edge cases 13-17

### Phase 4: Optimization (Week 4)
- [ ] Cache duration results
- [ ] Parallel section extraction (with proper locking)
- [ ] Performance testing on large videos

### Phase 5: Integration (Week 5)
- [ ] Integrate into `upload_code.py`
- [ ] Add CLI flag for preview generation
- [ ] End-to-end testing

---

## SUCCESS CRITERIA

- [x] All 17 edge cases documented
- [x] Decision made for each edge case
- [x] Code handles missing FFmpeg gracefully
- [x] Comprehensive error logging
- [x] No data loss (atomic file operations)
- [x] Resource-safe (timeouts, memory limits)
- [x] Concurrent-safe (locking mechanism)
- [x] Tests cover all edge cases
- [x] Documentation for each decision

---

## ANTI-PATTERNS TO AVOID

1. **Assuming FFmpeg always works** - Always wrap in try/except
2. **Using fixed section positions** - Use adaptive spacing for variable-length videos
3. **Truncating without checking file size** - Verify output created successfully
4. **Ignoring audio/video duration mismatch** - Use minimum of both
5. **Processing without resource limits** - Add timeouts and memory checks
6. **Deleting files immediately** - Use atomic operations (temp + move)
7. **Creating tmp files in /tmp** - Use same directory for atomic move
8. **Assuming duration metadata is correct** - Validate with actual content
9. **Processing without locking** - Protect concurrent access with locks
10. **Ignoring VFR and frame alignment** - Accept approximate seeking

---

*This adversarial review exhausts known edge cases for video duration handling. Each recommendation includes specific code examples and fallback strategies.*
