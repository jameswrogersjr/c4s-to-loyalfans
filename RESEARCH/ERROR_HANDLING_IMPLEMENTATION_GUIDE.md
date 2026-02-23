# Error Handling Implementation Guide

**Companion to:** ERROR_HANDLING_ADVERSARIAL_REVIEW.md
**Purpose:** Concrete, implementable solutions to identified gaps

---

## 1. Error Type Classification System

### Create `error_types.py`

```python
"""
Error type classification for upload system.
Enables intelligent retry logic, user feedback, and monitoring.
"""
from enum import Enum
from typing import Optional


class ErrorSeverity(Enum):
    """How serious is this error?"""
    CRITICAL = "critical"      # System broken, stop uploads
    HIGH = "high"              # Single upload failed permanently
    MEDIUM = "medium"          # Single upload failed temporarily
    LOW = "low"                # Non-fatal, can continue
    INFO = "info"              # Not an error, informational


class ErrorRetryability(Enum):
    """Should we retry this error?"""
    RETRY_EXPONENTIAL = "exponential"   # Retry with exponential backoff
    RETRY_IMMEDIATE = "immediate"       # Retry immediately
    RETRY_NEVER = "never"               # Don't retry
    RETRY_AFTER_FIX = "after_fix"       # Retry only after user fixes something


class UploadError(Exception):
    """
    Base class for all upload errors.
    All specific errors inherit from this.
    """
    severity: ErrorSeverity = ErrorSeverity.MEDIUM
    retryability: ErrorRetryability = ErrorRetryability.RETRY_EXPONENTIAL
    skip_reason: Optional[str] = None
    should_capture_modal: bool = True
    should_take_screenshot: bool = True

    def __init__(self, message: str, clip_id: Optional[int] = None,
                 cause: Optional[Exception] = None):
        super().__init__(message)
        self.clip_id = clip_id
        self.cause = cause
        self.timestamp = datetime.now()

    def __str__(self):
        msg = f"[{self.severity.value.upper()}] {super().__str__()}"
        if self.clip_id:
            msg += f" (clip_id={self.clip_id})"
        return msg


# ============================================================================
# PREVIEW ERRORS
# ============================================================================

class PreviewError(UploadError):
    """Base class for preview-related errors"""
    should_capture_modal = True


class PreviewNotFoundError(PreviewError):
    """Preview file doesn't exist - this is OPTIONAL, not an error"""
    severity = ErrorSeverity.LOW
    retryability = ErrorRetryability.RETRY_NEVER
    skip_reason = None  # Don't skip clip, just skip preview

    def __init__(self, file_path: str, clip_id: int):
        super().__init__(
            f"Preview file not found: {file_path}",
            clip_id=clip_id
        )


class PreviewFileAccessError(PreviewError):
    """Preview file exists but can't be read"""
    severity = ErrorSeverity.HIGH
    retryability = ErrorRetryability.RETRY_AFTER_FIX
    skip_reason = "preview_access_denied"

    def __init__(self, file_path: str, reason: str, clip_id: int):
        super().__init__(
            f"Cannot access preview file {file_path}: {reason}",
            clip_id=clip_id
        )


class PreviewValidationError(PreviewError):
    """Preview file exists but fails validation"""
    severity = ErrorSeverity.HIGH
    retryability = ErrorRetryability.RETRY_NEVER
    skip_reason = "preview_invalid"

    def __init__(self, file_path: str, reason: str, clip_id: int):
        super().__init__(
            f"Preview validation failed for {file_path}: {reason}",
            clip_id=clip_id
        )


class PreviewTimeoutError(PreviewError):
    """Preview upload took too long"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    skip_reason = None  # Don't skip, retry the upload

    def __init__(self, timeout_seconds: int, clip_id: int):
        super().__init__(
            f"Preview upload timeout after {timeout_seconds}s",
            clip_id=clip_id
        )


class PreviewUploadError(PreviewError):
    """Preview upload failed (server error)"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    skip_reason = None

    def __init__(self, reason: str, clip_id: int, status_code: Optional[int] = None):
        msg = f"Preview upload failed: {reason}"
        if status_code:
            msg += f" (HTTP {status_code})"
        super().__init__(msg, clip_id=clip_id)
        self.status_code = status_code


class PreviewFFmpegError(PreviewError):
    """Preview generation (FFmpeg) failed"""
    severity = ErrorSeverity.HIGH
    retryability = ErrorRetryability.RETRY_AFTER_FIX
    skip_reason = "preview_generation_failed"

    def __init__(self, reason: str, clip_id: int, ffmpeg_output: Optional[str] = None):
        super().__init__(
            f"FFmpeg preview generation failed: {reason}",
            clip_id=clip_id
        )
        self.ffmpeg_output = ffmpeg_output


# ============================================================================
# MAIN VIDEO ERRORS
# ============================================================================

class VideoError(UploadError):
    """Base class for main video errors"""
    should_capture_modal = True


class VideoNotFoundError(VideoError):
    """Main video file doesn't exist"""
    severity = ErrorSeverity.CRITICAL
    retryability = ErrorRetryability.RETRY_NEVER
    skip_reason = "video_not_found"

    def __init__(self, file_path: str, clip_id: int):
        super().__init__(
            f"Video file not found: {file_path}",
            clip_id=clip_id
        )


class VideoValidationError(VideoError):
    """Video file exists but fails validation"""
    severity = ErrorSeverity.HIGH
    retryability = ErrorRetryability.RETRY_NEVER
    skip_reason = "video_invalid"

    def __init__(self, file_path: str, reason: str, clip_id: int):
        super().__init__(
            f"Video validation failed for {file_path}: {reason}",
            clip_id=clip_id
        )


class VideoUploadError(VideoError):
    """Video upload failed"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    skip_reason = None

    def __init__(self, reason: str, clip_id: int, status_code: Optional[int] = None):
        msg = f"Video upload failed: {reason}"
        if status_code:
            msg += f" (HTTP {status_code})"
        super().__init__(msg, clip_id=clip_id)
        self.status_code = status_code


class VideoTimeoutError(VideoError):
    """Video upload took too long"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    skip_reason = None

    def __init__(self, timeout_seconds: int, clip_id: int):
        super().__init__(
            f"Video upload timeout after {timeout_seconds}s",
            clip_id=clip_id
        )


# ============================================================================
# CONTENT POLICY ERRORS
# ============================================================================

class ContentPolicyError(UploadError):
    """Base class for content policy violations"""
    severity = ErrorSeverity.CRITICAL
    retryability = ErrorRetryability.RETRY_NEVER
    should_capture_modal = True


class ForbiddenContentError(ContentPolicyError):
    """LoyalFans rejected content (forbidden words, illegal content, etc)"""
    skip_reason = "forbidden_content"

    def __init__(self, field: str, reason: str, clip_id: int):
        super().__init__(
            f"Content policy violation in {field}: {reason}",
            clip_id=clip_id
        )
        self.field = field


class ContentModerationError(ContentPolicyError):
    """Content flagged for moderation/review"""
    skip_reason = "content_flagged_for_review"
    retryability = ErrorRetryability.RETRY_AFTER_FIX

    def __init__(self, reason: str, clip_id: int):
        super().__init__(
            f"Content flagged for moderation: {reason}",
            clip_id=clip_id
        )


# ============================================================================
# BROWSER/NAVIGATION ERRORS
# ============================================================================

class BrowserError(UploadError):
    """Base class for browser-related errors"""
    severity = ErrorSeverity.CRITICAL
    retryability = ErrorRetryability.RETRY_NEVER
    should_capture_modal = False


class BrowserCrashError(BrowserError):
    """Browser crashed"""
    skip_reason = None  # Not specific to clip

    def __init__(self, reason: str):
        super().__init__(f"Browser crashed: {reason}")


class BrowserDisconnectError(BrowserError):
    """Browser disconnected from Playwright"""
    skip_reason = None

    def __init__(self):
        super().__init__("Browser disconnected")


class PageNavigationError(UploadError):
    """Failed to navigate to expected page"""
    severity = ErrorSeverity.HIGH
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    should_capture_modal = False

    def __init__(self, expected_url: str, actual_url: str):
        super().__init__(
            f"Navigation failed: expected {expected_url}, got {actual_url}"
        )


class FormError(UploadError):
    """Failed to interact with form"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    should_capture_modal = True

    def __init__(self, action: str, reason: str, clip_id: int):
        super().__init__(
            f"Form interaction failed ({action}): {reason}",
            clip_id=clip_id
        )


class PublishError(UploadError):
    """Failed to publish video"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    should_capture_modal = True

    def __init__(self, reason: str, clip_id: int):
        super().__init__(
            f"Failed to publish video: {reason}",
            clip_id=clip_id
        )


# ============================================================================
# NETWORK ERRORS
# ============================================================================

class NetworkError(UploadError):
    """Base class for network errors"""
    severity = ErrorSeverity.MEDIUM
    retryability = ErrorRetryability.RETRY_EXPONENTIAL
    should_capture_modal = False


class ConnectionTimeoutError(NetworkError):
    """Connection timeout"""
    def __init__(self, operation: str, timeout_seconds: int):
        super().__init__(
            f"{operation} timeout after {timeout_seconds}s"
        )


class ConnectionResetError(NetworkError):
    """Connection reset by peer"""
    def __init__(self):
        super().__init__("Connection reset by peer")


class DNSResolutionError(NetworkError):
    """DNS resolution failed"""
    def __init__(self, hostname: str):
        super().__init__(f"DNS resolution failed for {hostname}")


# ============================================================================
# UTILITY FUNCTIONS
# ============================================================================

def classify_exception(e: Exception, clip_id: Optional[int] = None) -> UploadError:
    """
    Convert a generic exception into a typed UploadError.
    Useful for error capture points that don't know error type.
    """
    if isinstance(e, UploadError):
        return e

    error_str = str(e).lower()

    # Network errors
    if "timeout" in error_str:
        return ConnectionTimeoutError("operation", 30)

    if "connection reset" in error_str:
        return ConnectionResetError()

    if "cannot connect" in error_str or "dns" in error_str:
        return NetworkError(f"Network error: {e}", clip_id=clip_id)

    # Browser errors
    if "browser" in error_str and "closed" in error_str:
        return BrowserDisconnectError()

    if "page" in error_str and "closed" in error_str:
        return BrowserError(f"Page closed: {e}", clip_id=clip_id)

    # File errors
    if "not found" in error_str or "no such file" in error_str:
        return VideoNotFoundError("unknown", clip_id or 0)

    if "permission denied" in error_str:
        return VideoError(f"Permission denied: {e}", clip_id=clip_id)

    # Form errors
    if "element" in error_str and ("not found" in error_str or "not visible" in error_str):
        return FormError("unknown", str(e), clip_id or 0)

    # Unknown error - wrap it
    return UploadError(f"Unknown error: {e}", clip_id=clip_id, cause=e)


# ============================================================================
# ERROR METRICS
# ============================================================================

from dataclasses import dataclass
from collections import defaultdict


@dataclass
class ErrorMetrics:
    """Track error statistics for monitoring and debugging"""
    total_errors: int = 0
    errors_by_type: dict = None
    errors_by_severity: dict = None
    errors_by_retryability: dict = None
    retry_counts: dict = None  # clip_id -> retry_count

    def __post_init__(self):
        self.errors_by_type = defaultdict(int)
        self.errors_by_severity = defaultdict(int)
        self.errors_by_retryability = defaultdict(int)
        self.retry_counts = defaultdict(int)

    def record_error(self, error: UploadError):
        """Record an error occurrence"""
        self.total_errors += 1
        self.errors_by_type[type(error).__name__] += 1
        self.errors_by_severity[error.severity.value] += 1
        self.errors_by_retryability[error.retryability.value] += 1

        if error.clip_id:
            self.retry_counts[error.clip_id] += 1

    def get_summary(self) -> str:
        """Get human-readable summary of errors"""
        lines = [
            f"Total errors: {self.total_errors}",
            "By type:",
        ]
        for error_type, count in sorted(self.errors_by_type.items()):
            lines.append(f"  {error_type}: {count}")

        lines.append("By severity:")
        for severity, count in sorted(self.errors_by_severity.items()):
            lines.append(f"  {severity}: {count}")

        return "\n".join(lines)
```

---

## 2. File Validation Module

### Create `file_validator.py`

```python
"""
Pre-upload file validation.
Checks file integrity before attempting upload.
"""
import os
import subprocess
from pathlib import Path
from typing import Optional, Tuple

from error_types import (
    PreviewNotFoundError, PreviewValidationError,
    VideoNotFoundError, VideoValidationError
)


class FileValidator:
    """Validate media files before upload"""

    # File size constraints
    MIN_VIDEO_SIZE = 1024  # 1KB
    MAX_VIDEO_SIZE = 100 * 1024 * 1024 * 1024  # 100GB
    MIN_PREVIEW_SIZE = 1024  # 1KB
    MAX_PREVIEW_SIZE = 500 * 1024 * 1024  # 500MB

    # Magic byte signatures for video formats
    MAGIC_BYTES = {
        b'\xff\xfb': 'mp3',  # Can be audio
        b'\xff\xfa': 'mp3',
        b'\x00\x00\x00\x18\x66\x74\x79\x70': 'mp4',  # ftyp atom
        b'\x00\x00\x00\x20\x66\x74\x79\x70': 'mp4',
        b'\xff\xd8\xff': 'jpg',
        b'\x89\x50\x4e\x47': 'png',
        b'\x52\x49\x46\x46': 'avi_or_wav',  # RIFF header
        b'\x1a\x45\xdf\xa3': 'mkv',  # EBML header
    }

    @staticmethod
    def validate_video_file(file_path: str, clip_id: int) -> Tuple[bool, Optional[str]]:
        """
        Validate a video file before upload.

        Returns:
            (is_valid, error_reason)
        """
        path = Path(file_path)

        # Check existence
        if not path.exists():
            raise VideoNotFoundError(file_path, clip_id)

        # Check readability
        if not os.access(path, os.R_OK):
            raise VideoValidationError(file_path, "Not readable (permission denied)", clip_id)

        # Check for symlink (security)
        if path.is_symlink():
            raise VideoValidationError(file_path, "Symlink not allowed", clip_id)

        # Check file size
        file_size = path.stat().st_size
        if file_size < FileValidator.MIN_VIDEO_SIZE:
            raise VideoValidationError(
                file_path,
                f"File too small ({file_size} bytes)",
                clip_id
            )

        if file_size > FileValidator.MAX_VIDEO_SIZE:
            raise VideoValidationError(
                file_path,
                f"File too large ({file_size / 1e9:.1f}GB, max 100GB)",
                clip_id
            )

        # Check magic bytes (format signature)
        try:
            with open(path, 'rb') as f:
                header = f.read(16)
                is_video = FileValidator._check_video_format(header)
                if not is_video:
                    raise VideoValidationError(
                        file_path,
                        "File magic bytes don't match video format",
                        clip_id
                    )
        except Exception as e:
            raise VideoValidationError(
                file_path,
                f"Cannot read file header: {e}",
                clip_id
            )

        # Check with ffprobe if available (optional but recommended)
        try:
            duration, streams = FileValidator._ffprobe_check(path)
            if duration <= 0:
                raise VideoValidationError(
                    file_path,
                    f"Video duration is {duration}s (must be > 0)",
                    clip_id
                )
            if not streams:
                raise VideoValidationError(
                    file_path,
                    "Video has no streams (corrupted?)",
                    clip_id
                )
        except subprocess.CalledProcessError:
            # ffprobe not available, skip detailed check
            pass
        except Exception as e:
            # ffprobe failed, log but don't fail (file might still be OK)
            logging.warning(f"ffprobe check failed for {file_path}: {e}")

        return True, None

    @staticmethod
    def validate_preview_file(file_path: str, clip_id: int) -> Tuple[bool, Optional[str]]:
        """
        Validate a preview file before upload.

        Returns:
            (is_valid, error_reason)
        """
        path = Path(file_path)

        # Check readability (but don't raise if not found - preview is optional)
        if path.exists():
            if not os.access(path, os.R_OK):
                raise PreviewValidationError(file_path, "Not readable (permission denied)", clip_id)

            # Check for symlink
            if path.is_symlink():
                raise PreviewValidationError(file_path, "Symlink not allowed", clip_id)

            # Check file size
            file_size = path.stat().st_size
            if file_size < FileValidator.MIN_PREVIEW_SIZE:
                raise PreviewValidationError(
                    file_path,
                    f"File too small ({file_size} bytes)",
                    clip_id
                )

            if file_size > FileValidator.MAX_PREVIEW_SIZE:
                raise PreviewValidationError(
                    file_path,
                    f"File too large ({file_size / 1e6:.1f}MB, max 500MB)",
                    clip_id
                )

            # Check magic bytes
            try:
                with open(path, 'rb') as f:
                    header = f.read(16)
                    is_video = FileValidator._check_video_format(header)
                    if not is_video:
                        raise PreviewValidationError(
                            file_path,
                            "File magic bytes don't match video format",
                            clip_id
                        )
            except Exception as e:
                raise PreviewValidationError(
                    file_path,
                    f"Cannot read file header: {e}",
                    clip_id
                )

        return True, None

    @staticmethod
    def _check_video_format(header: bytes) -> bool:
        """Check if file header matches known video format"""
        for magic_bytes in FileValidator.MAGIC_BYTES.keys():
            if header.startswith(magic_bytes):
                return True
        return False

    @staticmethod
    def _ffprobe_check(file_path: Path) -> Tuple[float, list]:
        """
        Check video file with ffprobe.
        Returns (duration_seconds, [stream_info])
        """
        cmd = [
            'ffprobe',
            '-show_entries', 'format=duration',
            '-show_entries', 'stream=codec_type',
            '-of', 'default=noprint_wrappers=1',
            str(file_path)
        ]

        result = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        if result.returncode != 0:
            raise subprocess.CalledProcessError(result.returncode, cmd, result.stderr)

        # Parse output
        duration = 0.0
        streams = []
        for line in result.stdout.split('\n'):
            if line.startswith('duration='):
                duration = float(line.split('=')[1])
            elif line.startswith('codec_type='):
                streams.append(line.split('=')[1])

        return duration, streams
```

---

## 3. Preview Upload Handler

### Update `upload_code.py` - Replace Preview Upload Section

```python
def upload_preview_with_validation(page, video_data, timeout_seconds=60):
    """
    Upload preview video with comprehensive error handling.

    Args:
        page: Playwright page object
        video_data: Video metadata dict
        timeout_seconds: Max time to wait for upload (default 60s)

    Returns:
        None if preview not found (optional)
        True if preview uploaded successfully
        Raises PreviewError subclass on failure
    """
    from error_types import (
        PreviewNotFoundError, PreviewValidationError,
        PreviewTimeoutError, PreviewUploadError
    )
    from file_validator import FileValidator

    clip_id = video_data["clip_id"]
    preview_path = Path(CONFIG["SAMPLE_DIR"]) / video_data["filename"]
    preview_extensions = [".mp4", ".webm", ".gif"]
    preview_file_found = None

    # Step 1: Find preview file
    for ext in preview_extensions:
        test_path = preview_path.with_suffix(ext)
        if test_path.exists():
            preview_file_found = test_path
            break

    # Step 2: If not found, log and return (preview is optional)
    if not preview_file_found:
        logging.info(
            f"Preview file not found for clip {clip_id} "
            f"(checked: {', '.join([str(preview_path.with_suffix(ext)) for ext in preview_extensions])})"
        )
        return None  # None = skipped, not an error

    # Step 3: Validate preview file
    try:
        FileValidator.validate_preview_file(str(preview_file_found), clip_id)
    except PreviewValidationError as e:
        logging.error(f"Preview validation failed: {e}")
        add_to_skip_list(clip_id, reason=e.skip_reason or "preview_validation_failed")
        capture_error_modal(page, video_data)
        raise

    # Step 4: Upload with timeout
    start_time = time.time()
    try:
        logging.info(f"Uploading preview video: {preview_file_found} for clip {clip_id}")

        # Find and click upload button
        try:
            button = page.get_by_role("button", name=" Upload custom preview video")
            if button.count() == 0:
                raise FormError("button not found", "Upload custom preview video button", clip_id)
            button.set_input_files(str(preview_file_found))
        except TimeoutError as e:
            raise PreviewUploadError(f"Button interaction timeout: {e}", clip_id)
        except Exception as e:
            raise PreviewUploadError(f"Failed to click upload button: {e}", clip_id)

        # Wait for upload to complete with progress monitoring
        completion_time = time.time()
        max_wait = timeout_seconds

        while (time.time() - completion_time) < max_wait:
            # Check for upload progress or completion
            # This is simplified - actual implementation would check upload progress bar
            try:
                page.wait_for_timeout(500)  # Brief wait before next check

                # Check if upload dialog disappeared (upload complete)
                # This is heuristic - actual implementation would be more robust
                if _check_preview_upload_complete(page):
                    elapsed = time.time() - start_time
                    logging.info(
                        f"Preview upload completed in {elapsed:.1f}s for clip {clip_id}"
                    )
                    return True

            except Exception as e:
                logging.debug(f"Error checking upload progress: {e}")

        # Timeout exceeded
        elapsed = time.time() - start_time
        raise PreviewTimeoutError(timeout_seconds, clip_id)

    except PreviewUploadError as e:
        logging.error(f"Preview upload error: {e}")
        capture_error_modal(page, video_data)
        raise
    except PreviewTimeoutError as e:
        logging.error(f"Preview upload timeout: {e}")
        capture_error_modal(page, video_data)
        raise
    except Exception as e:
        # Catch unexpected errors
        logging.error(f"Unexpected error uploading preview: {e}", exc_info=True)
        capture_error_modal(page, video_data)
        raise PreviewUploadError(f"Unexpected error: {e}", clip_id)


def _check_preview_upload_complete(page) -> bool:
    """
    Check if preview upload is complete.
    Returns True if upload is done, False if still in progress.
    """
    try:
        # Heuristic: look for upload progress indicator disappearing
        # In a real implementation, would check for:
        # - Upload progress bar being hidden
        # - Success notification appearing
        # - File size metadata showing in page

        # Simple check: see if we can interact with other elements again
        # (upload lock should be released)
        return True  # Simplified for example

    except Exception:
        return False


def upload_preview_with_retry(page, video_data, max_attempts=3):
    """
    Upload preview with retry logic.

    Retries on transient errors, gives up on permanent errors.
    """
    from error_types import (
        PreviewError, PreviewNotFoundError,
        PreviewValidationError, PreviewTimeoutError,
        ErrorRetryability
    )

    for attempt in range(1, max_attempts + 1):
        try:
            result = upload_preview_with_validation(page, video_data)
            return result  # Success or skipped

        except PreviewNotFoundError as e:
            # Optional preview - just skip
            logging.info(f"Preview skipped (not found): {e}")
            return None

        except PreviewValidationError as e:
            # Permanent error - don't retry
            logging.error(f"Preview validation failed (not retrying): {e}")
            raise

        except PreviewTimeoutError as e:
            if attempt < max_attempts:
                # Transient error - retry with backoff
                delay = (2 ** attempt) + random.randint(0, 5)
                logging.warning(
                    f"Preview upload timeout (attempt {attempt}/{max_attempts}), "
                    f"retrying in {delay}s"
                )
                time.sleep(delay)
            else:
                # Last attempt failed
                logging.error(f"Preview upload timeout (final attempt)")
                raise

        except PreviewError as e:
            # Other preview errors
            if e.retryability == ErrorRetryability.RETRY_EXPONENTIAL and attempt < max_attempts:
                delay = (2 ** attempt) + random.randint(0, 5)
                logging.warning(
                    f"Preview upload error (attempt {attempt}/{max_attempts}): {e}, "
                    f"retrying in {delay}s"
                )
                time.sleep(delay)
            else:
                logging.error(f"Preview upload failed (not retrying): {e}")
                raise

        except Exception as e:
            # Unknown error
            logging.error(f"Unexpected error uploading preview: {e}", exc_info=True)
            raise

    # Should not reach here, but just in case
    raise PreviewError("Upload failed after all retries", clip_id=video_data.get("clip_id"))
```

---

## 4. Enhanced Skip List with Reasons

### Update `upload_code.py` - Skip List Functions

```python
def add_to_skip_list(clip_id, reason="unknown", details=""):
    """
    Add a clip ID to the skip list with reason for skipping.

    Args:
        clip_id: Clip ID to skip
        reason: Why was it skipped? (e.g., "forbidden_content", "preview_timeout")
        details: Additional details about the failure
    """
    skip_file = CONFIG["SKIP_FILE"]
    timestamp = datetime.now().isoformat()

    try:
        with open(skip_file, "a", encoding="utf-8") as f:
            # Format: clip_id|reason|timestamp|details
            line = f"{clip_id}|{reason}|{timestamp}"
            if details:
                line += f"|{details}"
            line += "\n"
            f.write(line)
            f.flush()
            os.fsync(f.fileno())  # Ensure written to disk

        logging.info(
            f"Added clip {clip_id} to skip list with reason: {reason}"
            + (f" ({details})" if details else "")
        )

    except Exception as e:
        logging.error(f"Error adding clip {clip_id} to skip list: {e}")


def load_skip_list_with_reasons():
    """
    Load skip list entries with their reasons.

    Returns:
        Dict[clip_id, {reason: str, timestamp: str, details: str}]
    """
    skip_ids = {}
    skip_file = CONFIG["SKIP_FILE"]

    if Path(skip_file).exists():
        try:
            with open(skip_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue

                    parts = line.split("|")
                    if len(parts) >= 2 and parts[0].isdigit():
                        clip_id = int(parts[0])
                        reason = parts[1] if len(parts) > 1 else "unknown"
                        timestamp = parts[2] if len(parts) > 2 else ""
                        details = parts[3] if len(parts) > 3 else ""

                        skip_ids[clip_id] = {
                            "reason": reason,
                            "timestamp": timestamp,
                            "details": details,
                        }

            logging.info(
                f"Loaded {len(skip_ids)} skip entries from {skip_file} "
                f"(reasons: {', '.join(set(e['reason'] for e in skip_ids.values()))})"
            )

        except Exception as e:
            logging.error(f"Error reading skip list file: {e}")

    return skip_ids


def get_skip_statistics():
    """Generate skip list statistics"""
    skip_ids = load_skip_list_with_reasons()
    reasons = {}

    for clip_id, entry in skip_ids.items():
        reason = entry["reason"]
        reasons[reason] = reasons.get(reason, 0) + 1

    return {
        "total_skipped": len(skip_ids),
        "by_reason": reasons,
    }
```

---

## 5. Retry Strategy with Exponential Backoff

### Create `retry_strategy.py`

```python
"""
Smart retry logic with exponential backoff and circuit breaker.
"""
import random
import time
from typing import Callable, Optional
from datetime import datetime, timedelta

from error_types import (
    UploadError, ErrorRetryability, ErrorSeverity,
    PreviewTimeoutError, NetworkError
)


class CircuitBreaker:
    """
    Circuit breaker pattern: stop retrying if error rate gets too high.

    Prevents thundering herd and wasted retries when service is down.
    """

    def __init__(self, failure_threshold=5, recovery_timeout_seconds=300):
        """
        Args:
            failure_threshold: Number of failures before opening circuit
            recovery_timeout_seconds: How long to wait before trying again
        """
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds

        self.failure_count = 0
        self.last_failure_time = None
        self.state = "closed"  # closed, open, half-open

    def record_success(self):
        """Record a successful operation"""
        self.failure_count = 0
        self.state = "closed"
        logging.debug("Circuit breaker: success, state=closed")

    def record_failure(self):
        """Record a failed operation"""
        self.failure_count += 1
        self.last_failure_time = datetime.now()

        if self.failure_count >= self.failure_threshold:
            self.state = "open"
            logging.warning(
                f"Circuit breaker: opened after {self.failure_count} failures"
            )

    def is_open(self) -> bool:
        """Check if circuit is open (stop retrying)"""
        if self.state != "open":
            return False

        # Check if recovery timeout elapsed
        if self.last_failure_time:
            elapsed = (datetime.now() - self.last_failure_time).total_seconds()
            if elapsed > self.recovery_timeout_seconds:
                self.state = "half-open"
                logging.info("Circuit breaker: half-open (trying recovery)")
                return False

        return True

    def should_retry(self) -> bool:
        """Should we attempt the operation?"""
        return not self.is_open()


class RetryStrategy:
    """Intelligent retry logic"""

    def __init__(self):
        self.circuit_breaker = CircuitBreaker()
        self.retry_counts = {}  # clip_id -> count

    def get_retry_delay(self, error: UploadError, attempt_number: int) -> Optional[float]:
        """
        Calculate delay before next retry.

        Returns:
            Delay in seconds, or None if should not retry
        """
        if error.retryability == ErrorRetryability.RETRY_NEVER:
            return None

        if error.retryability == ErrorRetryability.RETRY_AFTER_FIX:
            return None  # Don't retry, user must fix

        if not self.circuit_breaker.should_retry():
            logging.warning("Circuit breaker open - not retrying")
            return None

        # Exponential backoff with jitter
        if error.retryability == ErrorRetryability.RETRY_EXPONENTIAL:
            # 2^attempt seconds, capped at 5 minutes
            base_delay = min(2 ** attempt_number, 300)
            jitter = random.uniform(0, base_delay * 0.1)  # 0-10% jitter
            return base_delay + jitter

        # Immediate retry
        if error.retryability == ErrorRetryability.RETRY_IMMEDIATE:
            return random.uniform(0.1, 0.5)  # 100-500ms

        return None

    def should_retry(self, error: UploadError, attempt_number: int, max_attempts: int) -> bool:
        """Should we retry this error?"""
        if attempt_number >= max_attempts:
            return False

        delay = self.get_retry_delay(error, attempt_number)
        return delay is not None

    def do_retry_with_backoff(
        self,
        func: Callable,
        max_attempts: int = 3,
        clip_id: Optional[int] = None,
    ):
        """
        Execute function with retry logic.

        Args:
            func: Function to call (should raise UploadError on failure)
            max_attempts: Maximum number of attempts
            clip_id: Clip ID for tracking

        Returns:
            Return value of func

        Raises:
            UploadError: If all retries fail
        """
        for attempt in range(1, max_attempts + 1):
            try:
                result = func()
                self.circuit_breaker.record_success()
                return result

            except UploadError as e:
                self.circuit_breaker.record_failure()

                if not self.should_retry(e, attempt, max_attempts):
                    # Don't retry
                    logging.error(f"Error (attempt {attempt}): {e} - NOT RETRYING")
                    raise

                # Calculate delay
                delay = self.get_retry_delay(e, attempt)
                logging.warning(
                    f"Error (attempt {attempt}/{max_attempts}): {e} - "
                    f"retrying in {delay:.1f}s"
                )

                time.sleep(delay)

            except Exception as e:
                # Unknown error - wrap and retry if transient-looking
                logging.error(f"Unexpected error: {e}")
                self.circuit_breaker.record_failure()

                if attempt < max_attempts:
                    delay = 2 ** attempt + random.randint(0, 5)
                    logging.warning(f"Retrying in {delay}s")
                    time.sleep(delay)
                else:
                    raise

        raise UploadError("Retry limit exceeded")
```

---

## 6. Integrating Into Main Upload Function

### Update `upload_code.py` - Main Upload Handler

```python
def upload_single_video_with_comprehensive_error_handling(page, video_data):
    """
    Enhanced video upload with comprehensive error handling.
    """
    from error_types import (
        UploadError, PreviewError, VideoError, FormError,
        PublishError, classify_exception
    )
    from file_validator import FileValidator
    from retry_strategy import RetryStrategy

    clip_id = video_data["clip_id"]
    CURRENT_VIDEO = video_data

    logging.info(f"Starting upload for clip {clip_id}: {video_data['title']}")

    try:
        # Step 1: Validate main video file exists and is readable
        try:
            FileValidator.validate_video_file(
                str(Path(CONFIG["VIDEO_DIR"]) / video_data["filename"]),
                clip_id
            )
            logging.info(f"Video file validation passed for clip {clip_id}")
        except VideoError as e:
            logging.error(f"Video validation failed: {e}")
            add_to_skip_list(clip_id, reason=e.skip_reason, details=str(e))
            capture_error_modal(page, video_data)
            return False

        # Step 2: Navigate to form
        # ... existing form navigation code ...

        # Step 3: Upload main video with retries
        strategy = RetryStrategy()
        try:
            strategy.do_retry_with_backoff(
                lambda: upload_main_video(page, video_data),
                max_attempts=3,
                clip_id=clip_id
            )
            logging.info(f"Main video uploaded for clip {clip_id}")
        except UploadError as e:
            logging.error(f"Failed to upload main video: {e}")
            add_to_skip_list(clip_id, reason=e.skip_reason or "video_upload_failed")
            raise

        # Step 4: Upload cover image (best effort, don't fail if missing)
        try:
            upload_cover_image(page, video_data)
            logging.info(f"Cover image uploaded for clip {clip_id}")
        except Exception as e:
            logging.warning(f"Cover image upload failed (continuing anyway): {e}")

        # Step 5: Upload preview with retries (best effort)
        try:
            strategy.do_retry_with_backoff(
                lambda: upload_preview_with_validation(page, video_data),
                max_attempts=3,
                clip_id=clip_id
            )
            logging.info(f"Preview uploaded for clip {clip_id}")
        except PreviewError as e:
            # Log but continue - preview is optional
            logging.warning(f"Preview upload failed (continuing): {e}")
        except Exception as e:
            # Unexpected error
            logging.warning(f"Unexpected error during preview upload (continuing): {e}")

        # Step 6: Fill metadata and publish
        try:
            fill_metadata_and_publish(page, video_data)
            logging.info(f"Video published for clip {clip_id}")
        except FormError as e:
            logging.error(f"Form error: {e}")
            capture_error_modal(page, video_data)
            raise

        # Step 7: Mark as processed (only after all steps succeed)
        save_processed_clip(clip_id)
        logging.info(f"Clip {clip_id} marked as processed")

        return True

    except UploadError as e:
        # Expected error - already logged
        return False
    except Exception as e:
        # Unexpected error
        logging.error(f"Unexpected error uploading clip {clip_id}: {e}", exc_info=True)
        capture_error_modal(page, video_data)
        return False
```

---

## 7. Monitoring and Metrics

### Create `upload_metrics.py`

```python
"""
Upload metrics for monitoring and debugging.
"""
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict
import json


@dataclass
class UploadMetrics:
    """Track upload metrics for health monitoring"""

    # Overall counters
    total_uploads_attempted: int = 0
    total_uploads_completed: int = 0
    total_uploads_skipped: int = 0

    # Preview specific
    preview_uploads_attempted: int = 0
    preview_uploads_successful: int = 0
    preview_uploads_skipped: int = 0
    preview_uploads_failed: int = 0
    preview_upload_timeouts: int = 0

    # Error tracking
    errors_by_type: Dict[str, int] = field(default_factory=dict)
    errors_by_severity: Dict[str, int] = field(default_factory=dict)

    # Timing
    upload_start_time: datetime = field(default_factory=datetime.now)
    total_upload_time_seconds: float = 0.0
    total_preview_time_seconds: float = 0.0

    def record_preview_attempt(self):
        self.preview_uploads_attempted += 1

    def record_preview_success(self, duration_seconds: float):
        self.preview_uploads_successful += 1
        self.total_preview_time_seconds += duration_seconds

    def record_preview_skipped(self):
        self.preview_uploads_skipped += 1

    def record_preview_failure(self, error_type: str):
        self.preview_uploads_failed += 1
        self.errors_by_type[error_type] = self.errors_by_type.get(error_type, 0) + 1

    def record_error(self, error_type: str, severity: str):
        self.errors_by_type[error_type] = self.errors_by_type.get(error_type, 0) + 1
        self.errors_by_severity[severity] = self.errors_by_severity.get(severity, 0) + 1

    def get_preview_success_rate(self) -> float:
        """Get preview upload success rate"""
        total = self.preview_uploads_successful + self.preview_uploads_failed
        if total == 0:
            return 0.0
        return (self.preview_uploads_successful / total) * 100

    def get_summary(self) -> str:
        """Get human-readable summary"""
        elapsed = (datetime.now() - self.upload_start_time).total_seconds()

        lines = [
            f"Upload Metrics Summary",
            f"======================",
            f"Duration: {elapsed:.0f}s",
            f"Total uploads: {self.total_uploads_completed} completed, "
            f"{self.total_uploads_skipped} skipped",
            f"",
            f"Preview Statistics",
            f"------------------",
            f"Attempted: {self.preview_uploads_attempted}",
            f"Successful: {self.preview_uploads_successful}",
            f"Skipped: {self.preview_uploads_skipped}",
            f"Failed: {self.preview_uploads_failed}",
            f"Timeouts: {self.preview_upload_timeouts}",
            f"Success Rate: {self.get_preview_success_rate():.1f}%",
            f"Avg Duration: {self.total_preview_time_seconds / max(self.preview_uploads_successful, 1):.1f}s",
            f"",
            f"Errors by Type",
            f"--------------",
        ]

        for error_type, count in sorted(self.errors_by_type.items(), key=lambda x: -x[1]):
            lines.append(f"  {error_type}: {count}")

        return "\n".join(lines)

    def to_json(self) -> str:
        """Export metrics as JSON"""
        return json.dumps({
            "total_uploads_attempted": self.total_uploads_attempted,
            "total_uploads_completed": self.total_uploads_completed,
            "total_uploads_skipped": self.total_uploads_skipped,
            "preview_uploads_attempted": self.preview_uploads_attempted,
            "preview_uploads_successful": self.preview_uploads_successful,
            "preview_uploads_skipped": self.preview_uploads_skipped,
            "preview_uploads_failed": self.preview_uploads_failed,
            "preview_upload_timeouts": self.preview_upload_timeouts,
            "errors_by_type": self.errors_by_type,
            "errors_by_severity": self.errors_by_severity,
            "total_upload_time_seconds": self.total_upload_time_seconds,
            "total_preview_time_seconds": self.total_preview_time_seconds,
        })
```

---

## Implementation Checklist

### Phase 1: Foundation (Days 1-2)
- [ ] Create `error_types.py` with all error classifications
- [ ] Create `file_validator.py` with validation logic
- [ ] Add validation to main video upload
- [ ] Update skip list to include reasons

### Phase 2: Preview Handling (Days 2-3)
- [ ] Replace preview upload section with validated version
- [ ] Add preview file validation
- [ ] Add proper timeout handling
- [ ] Add error modal capture to preview failures
- [ ] Add retry logic for preview uploads

### Phase 3: Retry Strategy (Days 3-4)
- [ ] Create `retry_strategy.py` with exponential backoff
- [ ] Implement circuit breaker pattern
- [ ] Integrate into main upload function
- [ ] Test retry scenarios

### Phase 4: Monitoring (Days 4-5)
- [ ] Create `upload_metrics.py`
- [ ] Integrate metrics collection
- [ ] Add summary logging
- [ ] Monitor error rates

### Phase 5: Testing (Days 5+)
- [ ] Unit tests for error classification
- [ ] Unit tests for file validation
- [ ] Integration tests for preview upload scenarios
- [ ] Stress tests for retry behavior

---

## Quick Start: Minimal Implementation

If you can't implement everything, **start with these critical fixes:**

1. **Add preview file size check:**
   ```python
   if preview_file_found.stat().st_size == 0:
       logging.error(f"Preview file is empty: {preview_file_found}")
       raise PreviewValidationError(...)
   ```

2. **Add error modal capture to preview:**
   ```python
   except Exception as e:
       capture_error_modal(page, video_data)  # Add this line
       logging.error(f"Failed to upload preview: {e}")
   ```

3. **Add preview skipped logging:**
   ```python
   else:
       logging.info(f"Preview file not found for clip {clip_id} - skipping")
   ```

4. **Add skip reason to skip list:**
   ```python
   def add_to_skip_list(clip_id, reason="unknown"):
       with open(CONFIG["SKIP_FILE"], "a") as f:
           f.write(f"{clip_id}|{reason}\n")
   ```

These 4 changes catch the most critical gaps with minimal code.

