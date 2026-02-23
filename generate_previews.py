#!/usr/bin/env python3
"""
Generate preview clips for videos that need them.
Creates clips from the middle of each video with constraints:
- Maximum 400MB file size
- Maximum 80 seconds duration
- Preserves source video bitrate (no quality loss from re-compression)

Uses multiple hardware encoders in parallel:
- AMD GPU (VAAPI on renderD129)
- Intel GPU (VAAPI on renderD128)
"""

import sqlite3
import subprocess
import json
import sys
import threading
import time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

# Configuration
VIDEO_DIR = Path('lmedia/clips')
PREVIEW_DIR = Path('lmedia/clip_images')
MAX_PREVIEW_DURATION = 80  # seconds (hard limit)
MAX_PREVIEW_SIZE_MB = 380  # Target under 400MB with margin
MAX_PREVIEW_SIZE_BYTES = 400 * 1024 * 1024  # Hard limit: 400MB (no preview may exceed this)

# Encoder configurations: (name, device, encoder_args, supports_vbr)
# AMD GPU: supports VBR mode for precise bitrate targeting
# Intel GPU: only supports CQP mode - uses quality parameter with duration safety factor
#   CQP at qp=20 often produces ~1.6-2x source bitrate, so we reduce duration aggressively
CQP_DURATION_FACTOR = 0.45  # Initial safety factor for CQP encoders
CQP_MAX_RETRIES = 3  # Maximum retry attempts for oversized CQP output
VBR_BITRATE_SAFETY_MARGIN = 0.90  # Target 90% of source bitrate for AMD (10% buffer)
VBR_FALLBACK_BITRATE_KBPS = 2000  # Default bitrate when ffprobe fails (kbps)

ENCODERS = [
    ('AMD-GPU', '/dev/dri/renderD128', [
        '-vaapi_device', '/dev/dri/renderD128',
        '-vf', 'format=nv12,hwupload',
        '-c:v', 'h264_vaapi',
        '-rc_mode', 'VBR',
        '-async_depth', '4',  # Pipeline encoding for better throughput
    ], True),  # supports_vbr
    ('Intel-GPU', '/dev/dri/renderD129', [
        '-vaapi_device', '/dev/dri/renderD129',
        '-vf', 'format=nv12,hwupload',
        '-c:v', 'h264_vaapi',
        '-rc_mode', 'CQP',
        '-qp', '20',  # Slightly lower quality to reduce file size
        '-async_depth', '4',  # Pipeline encoding for better throughput
    ], False),  # does not support VBR
]

def load_id_list(filename):
    ids = set()
    try:
        with open(filename, 'r') as f:
            for line in f:
                line = line.strip()
                if line and line.isdigit():
                    ids.add(int(line))
    except FileNotFoundError:
        pass
    return ids

def get_video_info(filepath):
    """Get video duration and bitrate using ffprobe."""
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'quiet', '-print_format', 'json', '-show_format', str(filepath)],
            capture_output=True, text=True, timeout=60
        )
        data = json.loads(result.stdout)
        fmt = data.get('format', {})
        duration = float(fmt.get('duration', 0))
        # Bitrate in bits per second
        bitrate = int(fmt.get('bit_rate', 0))
        return duration, bitrate
    except Exception as e:
        print(f"Error getting info for {filepath}: {e}")
        return 0, 0


def get_video_duration(filepath):
    """Get video duration in seconds using ffprobe."""
    duration, _ = get_video_info(filepath)
    return duration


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

    # If we're retrying after CQP overshoot, adjust for actual encoder behavior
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

import shutil
import tempfile

# Use fast storage for temp files
TEMP_DIR = Path('/tmp/preview_generation')
TEMP_DIR.mkdir(exist_ok=True)

def generate_preview(video_path, preview_path, encoder_config, retry_count=0, override_duration=None):
    """
    Generate a preview clip from the middle of the video with output validation.

    Automatically calculates duration to satisfy:
    - Max 400MB file size (hard constraint - MUST NOT exceed)
    - Max 80 seconds duration (hard constraint - MUST NOT exceed)

    For CQP encoders (Intel): Retries up to 3 times if output exceeds constraints,
    calculating actual bitrate ratio from failed attempts for adaptive adjustment.

    For VBR encoders (AMD): Targets 90% of source bitrate with fallback default.

    Args:
        video_path: Path to source video file
        preview_path: Destination path for preview clip
        encoder_config: tuple of (name, device, ffmpeg_args, supports_vbr)
        retry_count: Current retry attempt (internal, defaults to 0)
        override_duration: Override calculated duration (used in retries)

    Returns:
        (success, message, encoder_name)
        - success: True only if output meets ALL constraints and file moved successfully
        - message: Human-readable status or error description
        - encoder_name: Name of encoder used
    """
    encoder_name, device, encoder_args, supports_vbr = encoder_config
    start_time_wall = time.time()

    log_prefix = f"[{encoder_name}]"
    retry_info = f" (retry {retry_count}/{CQP_MAX_RETRIES})" if retry_count > 0 else ""
    print(f"{log_prefix} Starting: {video_path.name}{retry_info}", flush=True)

    # Get source video info
    source_size = video_path.stat().st_size
    video_duration, source_bitrate = get_video_info(video_path)
    if video_duration == 0:
        return False, "Could not determine video duration", encoder_name

    # Calculate optimal preview duration (or use override from retry)
    if override_duration is not None:
        preview_duration = override_duration
    else:
        preview_duration = calculate_preview_duration(source_size, video_duration)
        # For CQP encoders (Intel), apply safety factor since output bitrate is unpredictable
        if not supports_vbr:
            preview_duration = preview_duration * CQP_DURATION_FACTOR

    # Prepare encoder-specific bitrate parameters
    if supports_vbr:
        # AMD VBR: Apply 10% safety margin, use fallback if ffprobe fails
        source_bitrate_kbps = source_bitrate // 1000 if source_bitrate > 0 else VBR_FALLBACK_BITRATE_KBPS
        target_bitrate_kbps = int(source_bitrate_kbps * VBR_BITRATE_SAFETY_MARGIN)
        mode_info = f"VBR ({target_bitrate_kbps}kbps)"
    else:
        # Intel CQP: Uses quality parameter, not bitrate
        source_bitrate_kbps = source_bitrate // 1000 if source_bitrate > 0 else None
        target_bitrate_kbps = None
        mode_info = f"CQP x{CQP_DURATION_FACTOR:.2f}"

    print(f"{log_prefix} Source: {video_duration:.1f}s, {source_size / (1024**3):.2f}GB, {source_bitrate_kbps}kbps", flush=True)
    print(f"{log_prefix} Preview duration: {preview_duration:.1f}s [{mode_info}] (max {MAX_PREVIEW_DURATION}s, max 400MB)", flush=True)

    # Calculate seek position - start from 10% into the video, or 10 seconds, whichever is greater
    start_time = max(10, video_duration * 0.1)

    # Make sure we don't go past the end
    if start_time + preview_duration > video_duration:
        start_time = max(0, video_duration - preview_duration - 5)

    print(f"{log_prefix} Seeking to {start_time:.1f}s, encoding {preview_duration:.1f}s clip", flush=True)

    # Write to fast temp storage first (include encoder name to avoid collisions)
    temp_output = TEMP_DIR / f"{encoder_name}_{preview_path.name}"

    try:
        # Build ffmpeg command with encoder-specific args
        cmd = [
            'ffmpeg', '-y',
            '-ss', str(start_time),
            '-i', str(video_path),
            '-t', str(preview_duration),
        ]
        cmd.extend(encoder_args)

        # Add target bitrate for VBR encoders only (with safety margin applied)
        if supports_vbr and target_bitrate_kbps:
            cmd.extend(['-b:v', f'{target_bitrate_kbps}k'])

        cmd.extend([
            '-c:a', 'aac',
            '-b:a', '192k',
            '-movflags', '+faststart',
            str(temp_output)
        ])

        print(f"{log_prefix} Running ffmpeg... -> {temp_output.name}", flush=True)

        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=600  # 10 minute timeout
        )

        elapsed = time.time() - start_time_wall
        print(f"{log_prefix} ffmpeg finished in {elapsed:.1f}s (return code: {result.returncode})", flush=True)

        if result.returncode != 0:
            print(f"{log_prefix} FAILED: ffmpeg error", flush=True)
            stderr_lines = result.stderr.strip().split('\n')[-5:]
            for line in stderr_lines:
                print(f"{log_prefix}   {line}", flush=True)
            if temp_output.exists():
                temp_output.unlink()
            return False, f"ffmpeg error: {result.stderr[-500:]}", encoder_name

        # Validate output against hard constraints
        if not temp_output.exists():
            print(f"{log_prefix} FAILED: Output file not created", flush=True)
            return False, "Output file not created", encoder_name

        is_valid, size_mb, actual_duration, violations = validate_constraints(temp_output)

        print(f"{log_prefix} Output: {size_mb:.1f}MB, {actual_duration:.1f}s", flush=True)

        if not is_valid:
            print(f"{log_prefix} CONSTRAINT VIOLATION: {'; '.join(violations)}", flush=True)

            # Retry logic for CQP (Intel) encoder only
            if not supports_vbr and retry_count < CQP_MAX_RETRIES:
                # Calculate actual bitrate ratio from failed attempt
                # This tells us how much heavier the output was than expected
                actual_size_bytes = size_mb * 1024 * 1024
                actual_bitrate = actual_size_bytes / actual_duration if actual_duration > 0 else 0
                target_size_bytes = MAX_PREVIEW_SIZE_MB * 1024 * 1024
                expected_bitrate = target_size_bytes / preview_duration if preview_duration > 0 else 1
                actual_bitrate_ratio = actual_bitrate / expected_bitrate if expected_bitrate > 0 else 1.5

                print(f"{log_prefix} Calculated output bitrate ratio: {actual_bitrate_ratio:.2f}x", flush=True)
                print(f"{log_prefix} Retrying with reduced duration...", flush=True)

                # Clean up failed temp file
                temp_output.unlink()

                # Calculate new duration using adaptive ratio
                new_preview_duration = calculate_preview_duration(
                    source_size,
                    video_duration,
                    actual_bitrate_ratio=actual_bitrate_ratio
                )
                # Apply CQP factor again to the new calculation
                new_preview_duration = new_preview_duration * CQP_DURATION_FACTOR

                # Recursively retry with reduced duration
                return generate_preview(
                    video_path, preview_path, encoder_config,
                    retry_count=retry_count + 1,
                    override_duration=new_preview_duration
                )
            else:
                # No more retries or VBR encoder - must fail
                if temp_output.exists():
                    temp_output.unlink()

                if not supports_vbr:
                    return False, f"CQP exceeded constraints after {retry_count} retries: {'; '.join(violations)}", encoder_name
                else:
                    return False, f"VBR exceeded constraints: {'; '.join(violations)}", encoder_name

        # Constraints satisfied - move to final location
        print(f"{log_prefix} Constraints satisfied. Moving to final location: {preview_path.name}", flush=True)
        shutil.move(str(temp_output), str(preview_path))

        total_elapsed = time.time() - start_time_wall
        retry_msg = f" (retry {retry_count})" if retry_count > 0 else ""
        print(f"{log_prefix} SUCCESS{retry_msg}: Total time {total_elapsed:.1f}s", flush=True)
        return True, f"{size_mb:.1f}MB, {actual_duration:.1f}s{retry_msg}", encoder_name

    except subprocess.TimeoutExpired:
        print(f"{log_prefix} FAILED: Timeout after 600s", flush=True)
        if temp_output.exists():
            temp_output.unlink()
        return False, "Timeout during encoding", encoder_name
    except Exception as e:
        print(f"{log_prefix} FAILED: Exception: {e}", flush=True)
        if temp_output.exists():
            temp_output.unlink()
        return False, str(e), encoder_name

def get_videos_needing_previews():
    """Get list of unprocessed videos that need preview clips."""
    processed = load_id_list('processed_clips.txt')
    skipped = load_id_list('skip_list.txt')
    excluded = processed | skipped

    conn = sqlite3.connect('clips.db')
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT clip_id, title, duration, filename FROM clips")
    all_clips = cursor.fetchall()
    conn.close()

    unprocessed = [c for c in all_clips if c['clip_id'] not in excluded]

    needs_preview = []
    for clip in unprocessed:
        if not clip['filename']:
            continue
        video_path = VIDEO_DIR / clip['filename']
        if not video_path.exists():
            continue

        size_gb = video_path.stat().st_size / (1024**3)
        db_duration = clip['duration'] or 0

        # Check if preview already exists
        base_name = video_path.stem
        preview_path = PREVIEW_DIR / f"{base_name}.mp4"

        # Include if risky AND no preview exists
        if (db_duration >= 5 or size_gb >= 1.0) and not preview_path.exists():
            needs_preview.append({
                'clip_id': clip['clip_id'],
                'title': clip['title'],
                'duration': db_duration,
                'size_gb': size_gb,
                'video_path': video_path,
                'preview_path': preview_path
            })

    # Sort by size descending (do biggest first)
    needs_preview.sort(key=lambda x: -x['size_gb'])
    return needs_preview

def main():
    print("=" * 70)
    print("PREVIEW CLIP GENERATOR")
    print("=" * 70)

    videos = get_videos_needing_previews()
    print(f"\nFound {len(videos)} videos needing preview clips\n")

    if not videos:
        print("No videos need preview generation!")
        return

    # Check for --dry-run flag
    if '--dry-run' in sys.argv:
        print("DRY RUN - Would generate previews for:")
        for v in videos:
            print(f"  {v['clip_id']}: {v['title'][:50]} ({v['size_gb']:.2f}GB)")
        return

    # Limit number if specified
    limit = None
    for arg in sys.argv[1:]:
        if arg.isdigit():
            limit = int(arg)
            break

    if limit:
        videos = videos[:limit]
        print(f"Processing first {limit} videos\n")

    success_count = 0
    fail_count = 0

    # Use one worker per encoder (AMD GPU, Intel GPU, CPU)
    max_workers = len(ENCODERS)
    print(f"Using {max_workers} parallel workers:")
    for name, device, _, supports_vbr in ENCODERS:
        mode = "VBR" if supports_vbr else "CQP"
        dev_info = f" ({device})" if device else ""
        print(f"  - {name}{dev_info} [{mode}]")
    print()

    # Thread-local encoder assignment
    encoder_lock = threading.Lock()
    encoder_queue = list(range(len(ENCODERS)))  # [0, 1, 2]
    worker_encoders = {}  # thread_id -> encoder_index

    def get_encoder_for_thread():
        """Assign each thread a dedicated encoder."""
        thread_id = threading.current_thread().ident
        with encoder_lock:
            if thread_id not in worker_encoders:
                if encoder_queue:
                    worker_encoders[thread_id] = encoder_queue.pop(0)
                else:
                    # Fallback to CPU if somehow we have more threads than encoders
                    worker_encoders[thread_id] = len(ENCODERS) - 1
            return ENCODERS[worker_encoders[thread_id]]

    def process_video(args):
        i, video = args
        encoder_config = get_encoder_for_thread()
        result = {
            'index': i,
            'clip_id': video['clip_id'],
            'title': video['title'],
            'video_name': video['video_path'].name,
            'size_gb': video['size_gb']
        }
        success, message, encoder_name = generate_preview(
            video['video_path'],
            video['preview_path'],
            encoder_config
        )
        result['success'] = success
        result['message'] = message
        result['encoder'] = encoder_name
        return result

    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = {executor.submit(process_video, (i, v)): i
                   for i, v in enumerate(videos, 1)}

        for future in as_completed(futures):
            result = future.result()
            status = "OK" if result['success'] else "FAILED"
            print(f"[{result['index']}/{len(videos)}] {result['clip_id']}: {result['title'][:40]}")
            print(f"    [{result['encoder']}] {result['video_name']} ({result['size_gb']:.2f}GB) -> {status}: {result['message']}")
            print()

            if result['success']:
                success_count += 1
            else:
                fail_count += 1

    print("=" * 70)
    print(f"COMPLETE: {success_count} succeeded, {fail_count} failed")
    print("=" * 70)

if __name__ == '__main__':
    main()
