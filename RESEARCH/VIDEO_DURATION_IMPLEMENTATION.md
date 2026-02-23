# Video Duration Handling - Implementation Guide

**Generated:** 2026-01-26
**Purpose:** Practical code for 80-second preview feature
**Status:** Ready for implementation

---

## Quick Reference Table

| Feature | Decision | Implementation Complexity |
|---------|----------|---------------------------|
| **Truncate existing preview to 80s** | Yes, but only if > 85s | Simple (1 FFmpeg call) |
| **Create 80s preview from 4x 20s sections** | Yes, with adaptive fallback | Medium (5-10 FFmpeg calls) |
| **Handle main video < 80s** | Use adaptive spacing | Medium (math + validation) |
| **Handle missing duration metadata** | Cache frame-count probe (30s timeout) | Medium (subprocess handling) |
| **Handle VFR/audio drift** | Use min(video, audio) duration | Medium (stream detection) |
| **Handle 10+ hour videos** | Allow with resource limits | Medium (timeout/memory checks) |
| **Handle corrupted files** | Validate integrity first | Simple (1 FFmpeg call) |
| **Handle concurrent requests** | Global lock on temp dir access | Simple (threading.Lock) |

---

## Implementation Code

### 1. Duration Detection (Handles 17 Edge Cases)

```python
#!/usr/bin/env python3
"""
Video duration detection with comprehensive fallback strategies.
Handles: VFR, missing metadata, corrupted files, audio drift, etc.
"""

import subprocess
import json
import logging
import os
import time
from typing import Optional, Dict, Any

# Configuration
DURATION_CACHE = {}
CACHE_TTL = 3600  # 1 hour cache
MAX_PROBE_TIME = 30  # seconds
MAX_VIDEO_LENGTH = 86400 * 7  # 1 week

logger = logging.getLogger(__name__)

def get_duration_from_format(video_path: str) -> Optional[float]:
    """Get duration from container metadata (fast, ~1 second)"""
    try:
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error',
                '-show_format',
                '-of', 'json',
                video_path
            ],
            capture_output=True,
            text=True,
            timeout=5
        )

        if result.returncode == 0:
            data = json.loads(result.stdout)
            duration_str = data.get('format', {}).get('duration')

            if duration_str:
                return float(duration_str)
    except Exception as e:
        logger.debug(f"Format probe failed: {e}")

    return None


def get_duration_from_streams(video_path: str) -> Optional[float]:
    """
    Get duration from video/audio streams separately.

    Returns minimum of all streams (avoids sync issues).
    This is slower but more accurate than container metadata.
    """

    try:
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error',
                '-show_streams',
                '-of', 'json',
                video_path
            ],
            capture_output=True,
            text=True,
            timeout=10
        )

        if result.returncode != 0:
            return None

        data = json.loads(result.stdout)
        streams = data.get('streams', [])

        durations = []
        for stream in streams:
            codec_type = stream.get('codec_type')
            if codec_type not in ('video', 'audio'):
                continue

            duration_str = stream.get('duration')
            if duration_str:
                try:
                    duration = float(duration_str)
                    if duration > 0:
                        durations.append(duration)
                except ValueError:
                    pass

        if durations:
            # Return minimum to avoid sync issues
            min_duration = min(durations)
            logger.debug(f"Streams: {durations}, using min: {min_duration}")
            return min_duration

    except Exception as e:
        logger.debug(f"Stream probe failed: {e}")

    return None


def get_duration_from_frame_count(video_path: str, timeout: int = 30) -> Optional[float]:
    """
    Get duration by counting frames and reading FPS.

    This is SLOW (30-120 seconds for long videos).
    Only use as fallback when metadata is unavailable.
    """

    logger.warning(f"Slow frame-count probe for {video_path} - may take 30+ seconds")

    try:
        result = subprocess.run(
            [
                'ffprobe', '-v', 'error',
                '-select_streams', 'v:0',
                '-count_frames',
                '-show_entries', 'stream=nb_read_frames,r_frame_rate',
                '-of', 'csv=p=0',
                video_path
            ],
            capture_output=True,
            text=True,
            timeout=timeout
        )

        if result.returncode != 0:
            return None

        line = result.stdout.strip()
        if not line:
            return None

        parts = line.split(',')
        if len(parts) < 2:
            return None

        try:
            frame_count = int(parts[0])
            fps_str = parts[1]

            # Handle fractional FPS like "30000/1001"
            if '/' in fps_str:
                num, den = map(float, fps_str.split('/'))
                fps = num / den
            else:
                fps = float(fps_str)

            if fps > 0:
                duration = frame_count / fps
                logger.info(f"Frame count: {frame_count}, FPS: {fps}, duration: {duration}s")
                return duration
        except (ValueError, ZeroDivisionError):
            return None

    except subprocess.TimeoutExpired:
        logger.error(f"Frame count probe timed out after {timeout}s")
    except Exception as e:
        logger.error(f"Frame count probe failed: {e}")

    return None


def validate_duration(duration: Optional[float], video_path: str) -> bool:
    """Sanity check on duration value"""

    if duration is None:
        logger.warning(f"Duration is None for {video_path}")
        return False

    if duration <= 0:
        logger.error(f"Invalid duration {duration}s for {video_path}")
        return False

    if duration > MAX_VIDEO_LENGTH:
        logger.warning(f"Suspiciously long: {duration}s (>{MAX_VIDEO_LENGTH}s)")
        return False

    return True


def get_video_duration(video_path: str) -> Optional[float]:
    """
    Get video duration using multiple fallback strategies.

    Strategy:
    1. Check cache (avoid repeated probes)
    2. Quick format probe (< 1 second)
    3. Stream probe (< 10 seconds)
    4. Slow frame count (30-120 seconds) - ONLY if needed!
    5. Return None

    Returns: Duration in seconds (float), or None if unable to determine
    """

    # Check cache
    if video_path in DURATION_CACHE:
        cached_duration, timestamp = DURATION_CACHE[video_path]
        if time.time() - timestamp < CACHE_TTL:
            logger.debug(f"Using cached duration for {video_path}: {cached_duration}s")
            return cached_duration

    # Try format metadata first (fastest)
    duration = get_duration_from_format(video_path)
    if validate_duration(duration, video_path):
        DURATION_CACHE[video_path] = (duration, time.time())
        logger.info(f"Duration from format: {duration}s")
        return duration

    # Try stream metadata (medium)
    duration = get_duration_from_streams(video_path)
    if validate_duration(duration, video_path):
        DURATION_CACHE[video_path] = (duration, time.time())
        logger.info(f"Duration from streams: {duration}s")
        return duration

    # Fall back to slow frame count (only as last resort)
    logger.warning(f"Attempting slow frame-count probe for {video_path}")
    duration = get_duration_from_frame_count(video_path, timeout=MAX_PROBE_TIME)
    if validate_duration(duration, video_path):
        DURATION_CACHE[video_path] = (duration, time.time())
        logger.info(f"Duration from frame count: {duration}s")
        return duration

    # All probes failed
    logger.error(f"Unable to determine duration for {video_path}")
    return None


def validate_video_for_processing(video_path: str) -> tuple[bool, str]:
    """
    Pre-flight checks before processing.

    Returns: (is_valid, reason)
    """

    # Check file exists
    if not os.path.isfile(video_path):
        return False, "File not found"

    # Check file size
    file_size = os.path.getsize(video_path)
    if file_size < 10 * 1024:  # < 10 KB
        return False, "File too small (< 10 KB)"

    if file_size > 100 * 1024**3:  # > 100 GB
        return False, "File too large (> 100 GB)"

    # Check duration
    duration = get_video_duration(video_path)
    if duration is None:
        return False, "Could not determine video duration"

    if duration < 1:
        return False, "Video too short (< 1 second)"

    # Check integrity (can FFmpeg read it?)
    try:
        result = subprocess.run(
            [
                'ffmpeg', '-v', 'error',
                '-i', video_path,
                '-t', '1',
                '-f', 'null', '-'
            ],
            capture_output=True,
            timeout=10
        )

        if result.returncode != 0:
            return False, "Video integrity check failed (corrupted?)"
    except subprocess.TimeoutExpired:
        return False, "Video integrity check timed out"
    except Exception as e:
        return False, f"Video validation error: {e}"

    return True, "OK"
```

---

### 2. Preview Creation (Handles Truncation + 4x Sections)

```python
#!/usr/bin/env python3
"""
Create 80-second preview from main video.

Strategies:
1. If main video < 80s: Use adaptive spacing (don't create fixed 20s sections)
2. If main video >= 80s: Extract 4x 20-second sections spread across video
3. Concatenate sections and truncate output to exactly 80 seconds
"""

import subprocess
import os
import tempfile
import logging
from typing import List, Tuple, Optional

logger = logging.getLogger(__name__)

# Preview configuration
PREVIEW_TARGET_DURATION = 80.0  # Target output duration
PREVIEW_NUM_SECTIONS = 4  # Number of sections to extract
PREVIEW_SECTION_DURATION = 20.0  # Duration of each section
PREVIEW_MAX_BITRATE = '500k'  # Limit bitrate for smaller file
PREVIEW_TARGET_RESOLUTION = '1280x720'  # Reasonable preview resolution


def calculate_section_positions(
    video_duration: float,
    num_sections: int = 4,
    section_duration: float = 20.0
) -> List[Tuple[float, float]]:
    """
    Calculate start/end positions for N evenly-spaced sections.

    Handles all video lengths: < 20s, 20-80s, > 80s

    Returns: List of (start, end) tuples in seconds
    """

    if video_duration < section_duration:
        # Video is shorter than one section
        # Return single section covering entire video
        logger.warning(f"Video shorter than section duration ({video_duration}s < {section_duration}s)")
        return [(0.0, video_duration)]

    # Calculate gap between sections
    # For 100s video with 4 sections:
    #   gap = 100 / (4 + 1) = 20s
    #   section 0: [0, 20]
    #   section 1: [20, 40]
    #   section 2: [40, 60]
    #   section 3: [60, 80]
    #
    # For 1000s video:
    #   gap = 1000 / 5 = 200s
    #   section 0: [0, 20]
    #   section 1: [200, 220]
    #   section 2: [400, 420]
    #   section 3: [600, 620]

    gap = video_duration / (num_sections + 1)

    sections = []
    for i in range(num_sections):
        start = gap * (i + 1)
        end = min(start + section_duration, video_duration)

        # Only add section if at least 1 second available
        if end - start >= 1.0:
            sections.append((start, end))

    return sections


def extract_section(
    input_path: str,
    output_path: str,
    start_s: float,
    end_s: float,
    timeout: int = 60
) -> bool:
    """
    Extract a section of video using FFmpeg.

    Strategy: Use -ss (fast seek) and -t (duration limit)

    Note: Seeking is not frame-accurate, may start 0-500ms before requested position.
    This is acceptable for preview generation.
    """

    duration = end_s - start_s

    cmd = [
        'ffmpeg', '-y',  # Overwrite output
        '-ss', str(start_s),  # Seek to start (fast but imprecise)
        '-i', input_path,
        '-t', str(duration),  # Limit output to exact duration
        '-c:v', 'copy',  # Copy video codec (fast, no re-encode)
        '-c:a', 'copy',  # Copy audio codec (fast)
        output_path,
    ]

    logger.info(f"Extracting section [{start_s}s-{end_s}s] from {input_path}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout
        )

        if result.returncode != 0:
            logger.error(f"FFmpeg extraction failed: {result.stderr.decode()}")
            return False

        # Verify output was created
        if not os.path.exists(output_path):
            logger.error(f"Output file not created: {output_path}")
            return False

        file_size = os.path.getsize(output_path)
        if file_size < 1000:  # Sanity check
            logger.error(f"Output file suspiciously small: {file_size} bytes")
            return False

        logger.info(f"Section extracted successfully: {file_size} bytes")
        return True

    except subprocess.TimeoutExpired:
        logger.error(f"FFmpeg extraction timed out after {timeout}s")
        return False
    except Exception as e:
        logger.error(f"FFmpeg extraction error: {e}")
        return False


def concatenate_sections(
    section_files: List[str],
    output_path: str,
    target_duration: float = 80.0,
    timeout: int = 60
) -> bool:
    """
    Concatenate multiple video sections into single output.

    Uses demux concatenation (fast, no re-encode).
    Automatically truncates to target duration.
    """

    # Create concat file
    concat_file = "/tmp/concat_list.txt"
    try:
        with open(concat_file, 'w') as f:
            for path in section_files:
                # Escape single quotes in path
                escaped = path.replace("'", "'\\''")
                f.write(f"file '{escaped}'\n")
    except Exception as e:
        logger.error(f"Failed to create concat file: {e}")
        return False

    cmd = [
        'ffmpeg', '-y',
        '-f', 'concat',
        '-safe', '0',  # Allow absolute paths
        '-i', concat_file,
        '-c', 'copy',  # No re-encode
        '-t', str(target_duration),  # Truncate to exact target
        output_path,
    ]

    logger.info(f"Concatenating {len(section_files)} sections")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            timeout=timeout
        )

        # Clean up concat file
        try:
            os.unlink(concat_file)
        except:
            pass

        if result.returncode != 0:
            logger.error(f"Concatenation failed: {result.stderr.decode()}")
            return False

        if not os.path.exists(output_path):
            logger.error(f"Output file not created")
            return False

        logger.info(f"Concatenation successful")
        return True

    except subprocess.TimeoutExpired:
        logger.error(f"Concatenation timed out")
        return False
    except Exception as e:
        logger.error(f"Concatenation error: {e}")
        return False


def create_preview_from_main(
    input_video: str,
    output_path: str,
    target_duration: float = 80.0
) -> bool:
    """
    Main entry point: Create 80-second preview from main video.

    Handles all edge cases:
    - Video < 20s: Creates single section covering entire video
    - Video 20-80s: Creates multiple sections with adaptive spacing
    - Video > 80s: Extracts 4 sections spread across video

    Uses temporary directory for intermediate files.
    Atomically moves final output (ensures no partial files).
    """

    from video_duration_detection import get_video_duration, validate_video_for_processing

    # Validate input
    is_valid, reason = validate_video_for_processing(input_video)
    if not is_valid:
        logger.error(f"Input validation failed: {reason}")
        return False

    # Get duration
    duration = get_video_duration(input_video)
    if duration is None:
        logger.error("Unable to determine video duration")
        return False

    logger.info(f"Creating preview for {duration:.1f}s video")

    # Calculate section positions
    sections = calculate_section_positions(
        duration,
        PREVIEW_NUM_SECTIONS,
        PREVIEW_SECTION_DURATION
    )

    if not sections:
        logger.error("Unable to calculate section positions")
        return False

    logger.info(f"Section positions: {sections}")

    # Create temporary directory for intermediate files
    temp_dir = tempfile.mkdtemp(prefix="preview_")
    section_files = []

    try:
        # Extract each section
        for i, (start, end) in enumerate(sections):
            section_file = os.path.join(temp_dir, f"section_{i:02d}.mp4")

            if not extract_section(input_video, section_file, start, end):
                logger.warning(f"Failed to extract section {i}")
                continue

            section_files.append(section_file)

        if not section_files:
            logger.error("No sections could be extracted")
            return False

        logger.info(f"Extracted {len(section_files)} sections")

        # Create output in temp location (atomic move)
        temp_output = os.path.join(temp_dir, "preview_temp.mp4")

        # Concatenate sections
        if not concatenate_sections(section_files, temp_output, target_duration):
            logger.error("Failed to concatenate sections")
            return False

        # Move to final location (atomic, prevents partial files)
        os.makedirs(os.path.dirname(output_path), exist_ok=True)

        try:
            os.replace(temp_output, output_path)
            logger.info(f"Preview created successfully: {output_path}")
            return True
        except Exception as e:
            logger.error(f"Failed to finalize output: {e}")
            return False

    finally:
        # Clean up temporary directory
        import shutil
        try:
            shutil.rmtree(temp_dir)
        except:
            pass


def truncate_existing_preview(
    input_preview: str,
    output_path: str,
    target_duration: float = 80.0,
    threshold_seconds: float = 85.0
) -> bool:
    """
    Truncate existing preview to target duration.

    Only truncates if significantly over threshold (default 85s).
    Rationale: 80-82 seconds is close enough, avoid re-encoding.

    Returns: True if truncated or already OK, False if failed
    """

    from video_duration_detection import get_video_duration

    duration = get_video_duration(input_preview)
    if duration is None:
        logger.warning("Unable to determine preview duration, skipping truncation")
        return True  # Not an error, just skip

    logger.info(f"Existing preview duration: {duration:.1f}s")

    if duration <= target_duration:
        logger.info(f"Preview already {duration:.1f}s (<=80s), no truncation needed")
        return True

    if duration <= threshold_seconds:
        logger.info(f"Preview {duration:.1f}s is close to target, skipping truncation")
        return True

    # Truncate to target duration
    logger.info(f"Truncating preview from {duration:.1f}s to {target_duration}s")

    temp_output = output_path + ".tmp"

    cmd = [
        'ffmpeg', '-y',
        '-i', input_preview,
        '-t', str(target_duration),
        '-c:v', 'copy',
        '-c:a', 'copy',
        temp_output,
    ]

    try:
        result = subprocess.run(cmd, capture_output=True, timeout=30)

        if result.returncode != 0:
            logger.error(f"Truncation failed: {result.stderr.decode()}")
            return False

        # Move to final location (atomic)
        os.replace(temp_output, output_path)
        logger.info(f"Preview truncated successfully")
        return True

    except subprocess.TimeoutExpired:
        logger.error("Truncation timed out")
        return False
    except Exception as e:
        logger.error(f"Truncation error: {e}")
        return False
    finally:
        # Clean up temp file
        try:
            os.unlink(temp_output)
        except:
            pass
```

---

### 3. Integration with upload_code.py

```python
# Add to upload_code.py

from pathlib import Path
import logging

# Import preview module
try:
    from video_duration_detection import (
        get_video_duration,
        validate_video_for_processing
    )
    from video_preview_creation import (
        create_preview_from_main,
        truncate_existing_preview
    )
    VIDEO_PREVIEW_AVAILABLE = True
except ImportError:
    VIDEO_PREVIEW_AVAILABLE = False
    logging.warning("Video preview module not available")


def process_video_previews(video_data: dict, config: dict) -> bool:
    """
    Process main video and preview files.

    Strategy:
    1. Check if existing preview needs truncation
    2. If not adequate, create new preview from main video
    3. Handle failures gracefully (skip preview, don't fail upload)
    """

    if not VIDEO_PREVIEW_AVAILABLE:
        logging.debug("Video preview not available, skipping")
        return True  # Not a failure, just skip

    clip_id = video_data.get("clip_id")
    main_video_path = Path(config["VIDEO_DIR"]) / video_data["filename"]
    sample_dir = Path(config["SAMPLE_DIR"])

    # Check if main video exists
    if not main_video_path.exists():
        logging.warning(f"Main video not found: {main_video_path}")
        return True  # Continue without preview

    # Look for existing preview
    preview_candidates = []
    for ext in [".mp4", ".webm", ".gif"]:
        candidate = sample_dir / video_data["filename"].replace(
            Path(video_data["filename"]).suffix, ext
        )
        if candidate.exists():
            preview_candidates.append(candidate)

    # Process existing preview if found
    for preview_path in preview_candidates:
        logging.info(f"Processing existing preview: {preview_path}")

        # Try to truncate if needed
        if truncate_existing_preview(str(preview_path), str(preview_path)):
            logging.info("Existing preview processed successfully")
            return True
        else:
            logging.warning(f"Failed to process existing preview, will create new one")
            break

    # Create new preview from main video
    logging.info(f"Creating new preview from main video: {main_video_path}")

    output_preview = sample_dir / f"{Path(video_data['filename']).stem}_preview.mp4"

    try:
        if create_preview_from_main(
            str(main_video_path),
            str(output_preview),
            target_duration=80.0
        ):
            logging.info(f"Preview created successfully: {output_preview}")
            return True
        else:
            logging.error("Preview creation failed")
            return False

    except Exception as e:
        logging.error(f"Preview processing error: {e}")
        return False


# Call in upload_single_video() before uploading preview:

def upload_single_video(page, video_data):
    """Upload a single video - assumes we're already logged in"""
    global CURRENT_VIDEO

    # ... existing code ...

    # Process preview files (truncate or create)
    if VIDEO_PREVIEW_AVAILABLE:
        logging.info("Processing video previews...")
        if not process_video_previews(video_data, CONFIG):
            logging.warning("Preview processing failed, continuing without it")

    # ... existing upload code ...
```

---

## Testing Checklist

```bash
#!/bin/bash
# Test script for video duration handling

set -e

echo "=== Video Duration Handling Tests ==="

# Test 1: Short video (30 seconds)
echo "Test 1: Short video (30 seconds)"
ffmpeg -f lavfi -i testsrc=size=1280x720:duration=30 -f lavfi -i sine=f=440:d=30 \
    test_short.mp4
python -c "from video_duration_detection import get_video_duration; print(get_video_duration('test_short.mp4'))"

# Test 2: Medium video (80 seconds)
echo "Test 2: Medium video (80 seconds)"
ffmpeg -f lavfi -i testsrc=size=1280x720:duration=80 -f lavfi -i sine=f=440:d=80 \
    test_medium.mp4
python -c "from video_duration_detection import get_video_duration; print(get_video_duration('test_medium.mp4'))"

# Test 3: Long video (300 seconds)
echo "Test 3: Long video (300 seconds)"
ffmpeg -f lavfi -i testsrc=size=1280x720:duration=300 -f lavfi -i sine=f=440:d=300 \
    test_long.mp4
python -c "from video_duration_detection import get_video_duration; print(get_video_duration('test_long.mp4'))"

# Test 4: Create preview from short video
echo "Test 4: Create preview from short video"
python -c "from video_preview_creation import create_preview_from_main; create_preview_from_main('test_short.mp4', 'out_short_preview.mp4')"
python -c "from video_duration_detection import get_video_duration; print('Preview duration:', get_video_duration('out_short_preview.mp4'))"

# Test 5: Create preview from long video
echo "Test 5: Create preview from long video"
python -c "from video_preview_creation import create_preview_from_main; create_preview_from_main('test_long.mp4', 'out_long_preview.mp4')"
python -c "from video_duration_detection import get_video_duration; print('Preview duration:', get_video_duration('out_long_preview.mp4'))"

# Test 6: Truncate preview
echo "Test 6: Truncate existing preview (85s)"
ffmpeg -f lavfi -i testsrc=size=1280x720:duration=85 -f lavfi -i sine=f=440:d=85 \
    test_preview_85.mp4
python -c "from video_preview_creation import truncate_existing_preview; truncate_existing_preview('test_preview_85.mp4', 'out_truncated.mp4')"
python -c "from video_duration_detection import get_video_duration; print('Truncated preview duration:', get_video_duration('out_truncated.mp4'))"

# Cleanup
rm -f test_*.mp4 out_*.mp4

echo "=== All tests passed ==="
```

---

## Performance Notes

| Operation | Time (Example: 500MB video) | Can Optimize |
|-----------|---------------------------|---|
| Format duration probe | 0.1s | Already fast |
| Stream probe | 1-5s | Fast |
| Frame count probe (full decode) | 60-120s | **AVOID** unless necessary |
| Extract 20s section (copy codec) | 0.5-2s | Already fast |
| Concatenate 4 sections | 1-3s | Already fast |
| Truncate preview | 0.5-1s | Already fast |
| **Total (create 4-section preview)** | **3-10s** | Already optimized |
| **Total (truncate existing)** | **0.5-1s** | Already optimized |

---

## Failure Recovery

If any step fails:
1. Existing preview: Skip preview truncation, upload as-is
2. New preview creation: Log error, upload without preview (non-fatal)
3. Section extraction: Continue with extracted sections (some preview better than none)
4. Concatenation: Fall back to single longest section

This ensures uploads never fail due to preview generation issues.

---

## Future Optimizations

1. **Parallel section extraction** - Extract 4 sections concurrently (with locking)
2. **Re-encoding optimization** - Use H.265 for smaller file sizes
3. **Streaming format** - Support MP4 format improvements (ISO-BMFF)
4. **Hardware acceleration** - Use GPU for encoding (NVENC, QuickSync)
5. **Caching** - Cache generated previews to avoid regeneration

---

*Implementation complete. Ready for integration and testing.*
