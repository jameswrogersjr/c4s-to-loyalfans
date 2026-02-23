"""
Tests for upload_main_video() function.

These tests verify that:
1. Main video upload waits for encode/data API response via polling loop
2. Fallback mechanism works when network detection times out
3. File not found raises appropriate error
4. SkipRequested is raised when skip command is received during upload wait
"""

import sys
import time
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from upload_code import upload_main_video, SkipRequested


class MockResponse:
    """Mock Playwright response object."""

    def __init__(self, url, status=200):
        self.url = url
        self.status = status


class MockLocator:
    """Mock Playwright locator object."""

    def __init__(self, count=1, should_fail=False, fail_message="Locator failed"):
        self._count = count
        self._should_fail = should_fail
        self._fail_message = fail_message
        self.files_set = None

    def count(self):
        return self._count

    def set_input_files(self, files):
        if self._should_fail:
            raise Exception(self._fail_message)
        self.files_set = files


class MockPage:
    """Mock Playwright page object with on()/remove_listener() support."""

    def __init__(self, locator_should_fail=False, fire_response_after_ms=None):
        """
        Args:
            locator_should_fail: If True, locator().set_input_files() raises
            fire_response_after_ms: If set, fires a mock upload response after
                                     this many milliseconds (simulates async upload)
        """
        self.locator_should_fail = locator_should_fail
        self.fire_response_after_ms = fire_response_after_ms
        self.locator_calls = []
        self.wait_for_timeout_calls = []
        self.get_by_role_calls = []
        self._locator = MockLocator(should_fail=locator_should_fail)
        self._button_locator = MockLocator()
        self._listeners = {}  # event -> [callbacks]
        self._fire_thread = None

    def locator(self, selector):
        self.locator_calls.append(selector)
        # When set_input_files is called, fire response after delay if configured
        original_set = self._locator.set_input_files

        def patched_set(files):
            original_set(files)
            if self.fire_response_after_ms is not None:
                self._schedule_response_fire()

        self._locator.set_input_files = patched_set
        return self._locator

    def get_by_role(self, role, name=None):
        self.get_by_role_calls.append((role, name))
        return self._button_locator

    def wait_for_timeout(self, timeout):
        self.wait_for_timeout_calls.append(timeout)

    def on(self, event, callback):
        """Register an event listener."""
        if event not in self._listeners:
            self._listeners[event] = []
        self._listeners[event].append(callback)

    def remove_listener(self, event, callback):
        """Remove an event listener."""
        if event in self._listeners:
            self._listeners[event] = [cb for cb in self._listeners[event] if cb is not callback]

    def _schedule_response_fire(self):
        """Fire a mock response event after configured delay."""
        def fire():
            time.sleep(self.fire_response_after_ms / 1000.0)
            response = MockResponse(
                "https://www.loyalfans.com/api/v2/upload/video/encode/data", 200
            )
            for cb in self._listeners.get("response", []):
                cb(response)

        self._fire_thread = threading.Thread(target=fire, daemon=True)
        self._fire_thread.start()

    def fire_response_now(self):
        """Manually fire a mock upload response (for test control)."""
        response = MockResponse(
            "https://www.loyalfans.com/api/v2/upload/video/encode/data", 200
        )
        for cb in self._listeners.get("response", []):
            cb(response)


class TestUploadMainVideoSuccess:
    """Test successful upload scenarios."""

    def test_upload_detects_response_via_listener(self, tmp_path):
        """Test that upload detects completion via page.on('response') listener."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        # Fire response 100ms after set_input_files
        page = MockPage(fire_response_after_ms=100)

        result = upload_main_video(page, video_file, timeout_ms=5000)

        assert result is True
        assert 'input[type="file"][accept*="video"]' in page.locator_calls
        assert page._locator.files_set == str(video_file)

    def test_upload_uses_correct_selector(self, tmp_path):
        """Test that the correct selector is used for main video input."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=50)
        upload_main_video(page, video_file, timeout_ms=5000)

        assert page.locator_calls[0] == 'input[type="file"][accept*="video"]'

    def test_upload_waits_after_completion(self, tmp_path):
        """Test that upload waits 500ms after completion for DOM update."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=50)
        upload_main_video(page, video_file, timeout_ms=5000)

        # Should wait 500ms after API response
        assert 500 in page.wait_for_timeout_calls

    def test_listener_is_cleaned_up(self, tmp_path):
        """Test that response listener is removed after upload."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=50)
        upload_main_video(page, video_file, timeout_ms=5000)

        # After completion, the listener should have been removed
        assert len(page._listeners.get("response", [])) == 0


class TestUploadMainVideoFileNotFound:
    """Test file not found scenarios."""

    def test_raises_error_for_missing_file(self):
        """Test that FileNotFoundError is raised for missing file."""
        page = MockPage()

        with pytest.raises(FileNotFoundError) as exc_info:
            upload_main_video(page, "/nonexistent/path/video.mp4")

        assert "Video file not found" in str(exc_info.value)

    def test_raises_error_with_path_in_message(self):
        """Test that error message includes the file path."""
        page = MockPage()
        bad_path = "/nonexistent/path/video.mp4"

        with pytest.raises(FileNotFoundError) as exc_info:
            upload_main_video(page, bad_path)

        assert bad_path in str(exc_info.value)


class TestUploadMainVideoTimeout:
    """Test timeout scenarios."""

    def test_fallback_on_timeout(self, tmp_path):
        """Test that fallback method is used when polling loop times out."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        # No response fired = timeout
        page = MockPage(fire_response_after_ms=None)

        # Use very short timeout so test doesn't hang
        # Patch interruptible_sleep and check_for_skip to avoid real delays
        with patch("upload_code.check_for_skip"), \
             patch("upload_code.interruptible_sleep"):
            result = upload_main_video(page, video_file, timeout_ms=100)

        # Should fall through to fallback
        assert result is True
        assert ("button", "Upload Video") in page.get_by_role_calls

    def test_fallback_failure_returns_false(self, tmp_path):
        """Test that False is returned when both methods fail."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=None)
        # Make button locator also fail
        page._button_locator = MockLocator(
            should_fail=True, fail_message="Button not found"
        )

        with patch("upload_code.check_for_skip"), \
             patch("upload_code.interruptible_sleep"):
            result = upload_main_video(page, video_file, timeout_ms=100)

        assert result is False


class TestUploadMainVideoSkip:
    """Test that skip commands interrupt the upload wait."""

    def test_skip_during_polling_raises(self, tmp_path):
        """Test that SkipRequested is raised when skip command arrives during wait."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=None)  # never completes

        # Make check_for_skip raise SkipRequested on second call
        call_count = [0]

        def mock_check():
            call_count[0] += 1
            if call_count[0] >= 2:
                raise SkipRequested("Skip command received")

        with patch("upload_code.check_for_skip", side_effect=mock_check):
            with pytest.raises(SkipRequested):
                upload_main_video(page, video_file, timeout_ms=60000)

        # Listener should still be cleaned up
        assert len(page._listeners.get("response", [])) == 0

    def test_skip_during_fallback_raises(self, tmp_path):
        """Test that SkipRequested propagates from fallback interruptible_sleep."""
        video_file = tmp_path / "test_video.mp4"
        video_file.write_bytes(b"fake video content" * 1000)

        page = MockPage(fire_response_after_ms=None)

        with patch("upload_code.check_for_skip"), \
             patch("upload_code.interruptible_sleep", side_effect=SkipRequested("skip")):
            with pytest.raises(SkipRequested):
                upload_main_video(page, video_file, timeout_ms=100)


class TestUploadMainVideoIntegration:
    """Integration-style tests simulating real usage patterns."""

    def test_full_successful_upload_flow(self, tmp_path):
        """Test complete successful upload flow."""
        video_file = tmp_path / "my_video.mp4"
        video_file.write_bytes(b"video data" * 10000)

        page = MockPage(fire_response_after_ms=50)

        result = upload_main_video(page, video_file, timeout_ms=5000)

        assert result is True
        assert len(page.locator_calls) == 1
        assert page._locator.files_set == str(video_file)
        assert 500 in page.wait_for_timeout_calls

    def test_upload_with_path_object(self, tmp_path):
        """Test upload works with Path object as well as string."""
        video_file = tmp_path / "path_video.mp4"
        video_file.write_bytes(b"video data" * 1000)

        page = MockPage(fire_response_after_ms=50)

        # Pass Path object
        result = upload_main_video(page, video_file, timeout_ms=5000)
        assert result is True

        # Also works with string
        page2 = MockPage(fire_response_after_ms=50)
        result2 = upload_main_video(page2, str(video_file), timeout_ms=5000)
        assert result2 is True


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
