"""
Tests for TracingManager chunked tracing functionality.

These tests verify that:
1. TracingManager can start/stop tracing
2. Chunks are saved correctly
3. Dead browser is handled gracefully
4. Multiple chunks can be saved in sequence
"""

import os
import sys
import tempfile
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, PropertyMock, patch

import pytest

# Add parent directory to path for imports
sys.path.insert(0, str(Path(__file__).parent.parent))

from upload_code import TracingManager


class MockPage:
    """Mock Playwright page object."""

    def __init__(self, alive=True):
        self.alive = alive

    def evaluate(self, script):
        if not self.alive:
            raise Exception("Target page, context or browser has been closed")
        return 2


class MockTracing:
    """Mock Playwright tracing object."""

    def __init__(self):
        self.started = False
        self.chunk_started = False
        self.saved_paths = []

    def start(self, screenshots=False, snapshots=False, sources=False):
        self.started = True

    def start_chunk(self):
        if not self.started:
            raise Exception("Tracing not started")
        self.chunk_started = True

    def stop_chunk(self, path=None):
        if not self.started:
            raise Exception("Tracing not started")
        if path:
            # Create a minimal valid zip file
            self._create_valid_zip(path)
            self.saved_paths.append(path)
        self.chunk_started = False

    def stop(self, path=None):
        if path:
            self._create_valid_zip(path)
            self.saved_paths.append(path)
        self.started = False
        self.chunk_started = False

    def _create_valid_zip(self, path):
        """Create a minimal valid zip file for testing."""
        os.makedirs(os.path.dirname(path) if os.path.dirname(path) else ".", exist_ok=True)
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("trace.json", '{"test": true}')


class MockContext:
    """Mock Playwright browser context."""

    def __init__(self, pages=None, alive=True):
        self.tracing = MockTracing()
        # Use 'is not None' to allow empty list
        self._pages = pages if pages is not None else [MockPage(alive)]
        self._alive = alive

    @property
    def pages(self):
        return self._pages


class TestTracingManagerInit:
    """Test TracingManager initialization."""

    def test_init_sets_context(self):
        context = MockContext()
        tm = TracingManager(context)
        assert tm.context is context
        assert tm.started is False
        assert tm.chunk_active is False
        assert tm.chunk_count == 0


class TestTracingManagerStart:
    """Test TracingManager.start()."""

    def test_start_enables_tracing(self):
        context = MockContext()
        tm = TracingManager(context)
        tm.start()
        assert tm.started is True
        assert context.tracing.started is True

    def test_start_is_idempotent(self):
        context = MockContext()
        tm = TracingManager(context)
        tm.start()
        tm.start()  # Second call should not fail
        assert tm.started is True


class TestTracingManagerChunks:
    """Test TracingManager chunk operations."""

    def test_start_chunk(self):
        context = MockContext()
        tm = TracingManager(context)
        tm.start()
        tm.start_chunk()
        assert tm.chunk_active is True
        assert context.tracing.chunk_started is True

    def test_start_chunk_without_start_does_nothing(self):
        context = MockContext()
        tm = TracingManager(context)
        tm.start_chunk()  # Should not fail
        assert tm.chunk_active is False

    def test_stop_chunk_saves_file(self, tmp_path):
        # Change to temp directory for test
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext()
            tm = TracingManager(context)
            tm.start()
            tm.start_chunk()
            result = tm.stop_chunk(clip_id=12345)

            assert result is not None
            assert "12345" in result
            assert tm.chunk_active is False
            assert tm.chunk_count == 1
            assert Path(result).exists()

            # Verify it's a valid zip
            with zipfile.ZipFile(result, "r") as zf:
                assert len(zf.namelist()) > 0
        finally:
            os.chdir(original_cwd)

    def test_stop_chunk_without_active_chunk_returns_none(self):
        context = MockContext()
        tm = TracingManager(context)
        tm.start()
        # Don't call start_chunk()
        result = tm.stop_chunk(clip_id=12345)
        assert result is None

    def test_multiple_chunks(self, tmp_path):
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext()
            tm = TracingManager(context)
            tm.start()

            # Save 3 chunks
            for clip_id in [100, 200, 300]:
                tm.start_chunk()
                result = tm.stop_chunk(clip_id=clip_id)
                assert result is not None
                assert Path(result).exists()

            assert tm.chunk_count == 3
        finally:
            os.chdir(original_cwd)


class TestTracingManagerStop:
    """Test TracingManager.stop() final save."""

    def test_stop_saves_final_trace(self, tmp_path):
        original_cwd = os.getcwd()
        os.chdir(tmp_path)

        try:
            context = MockContext(alive=True)
            tm = TracingManager(context)
            tm.start()
            result = tm.stop()

            assert result is not None
            assert Path(result).exists()
            assert tm.started is False
        finally:
            os.chdir(original_cwd)

    def test_stop_handles_dead_browser(self):
        # Browser is dead (no pages or page.evaluate fails)
        context = MockContext(pages=[MockPage(alive=False)])
        tm = TracingManager(context)
        tm.start()
        tm.chunk_count = 5  # Simulate 5 chunks saved

        result = tm.stop()

        # Should return None (can't save) but not crash
        assert result is None
        assert tm.started is False

    def test_stop_handles_empty_pages(self):
        context = MockContext(pages=[])
        tm = TracingManager(context)
        tm.start()

        result = tm.stop()

        assert result is None
        assert tm.started is False

    def test_stop_without_start_returns_none(self):
        context = MockContext()
        tm = TracingManager(context)
        # Don't call start()
        result = tm.stop()
        assert result is None


class TestTracingManagerBrowserAlive:
    """Test browser alive detection."""

    def test_is_browser_alive_with_live_page(self):
        context = MockContext(pages=[MockPage(alive=True)])
        tm = TracingManager(context)
        assert tm._is_browser_alive() is True

    def test_is_browser_alive_with_dead_page(self):
        context = MockContext(pages=[MockPage(alive=False)])
        tm = TracingManager(context)
        assert tm._is_browser_alive() is False

    def test_is_browser_alive_with_no_pages(self):
        context = MockContext(pages=[])
        tm = TracingManager(context)
        assert tm._is_browser_alive() is False


class TestTracingManagerIntegration:
    """Integration tests simulating real usage patterns."""

    def test_full_workflow(self, tmp_path):
        """Test a complete workflow: start, multiple chunks, stop."""
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext(alive=True)
            tm = TracingManager(context)

            # Start tracing
            tm.start()
            assert tm.started

            # Process 3 videos
            saved_traces = []
            for clip_id in [1001, 1002, 1003]:
                tm.start_chunk()
                # ... simulate video upload ...
                path = tm.stop_chunk(clip_id=clip_id)
                saved_traces.append(path)

            # Verify chunks saved
            assert tm.chunk_count == 3
            for path in saved_traces:
                assert Path(path).exists()
                with zipfile.ZipFile(path, "r") as zf:
                    assert len(zf.namelist()) > 0

            # Stop tracing
            final = tm.stop()
            assert final is not None
            assert Path(final).exists()

        finally:
            os.chdir(original_cwd)

    def test_crash_recovery_scenario(self, tmp_path):
        """Test that chunks are preserved even when final stop fails."""
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext(alive=True)
            tm = TracingManager(context)
            tm.start()

            # Save some chunks
            tm.start_chunk()
            chunk1 = tm.stop_chunk(clip_id=1001)
            tm.start_chunk()
            chunk2 = tm.stop_chunk(clip_id=1002)

            # Simulate browser crash
            context._pages = [MockPage(alive=False)]

            # Final stop should handle gracefully
            final = tm.stop()
            assert final is None  # Can't save final trace

            # But chunks are preserved!
            assert Path(chunk1).exists()
            assert Path(chunk2).exists()
            assert tm.chunk_count == 2

        finally:
            os.chdir(original_cwd)


class TestTracingManagerForcedStop:
    """Test TracingManager.stop_chunk_forced() method."""

    def test_forced_stop_saves_chunk(self, tmp_path):
        """Test forced stop saves the current chunk."""
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext(alive=True)
            tm = TracingManager(context)
            tm.start()
            tm.start_chunk()

            result = tm.stop_chunk_forced(clip_id=99999)

            assert result is not None
            assert "99999" in result
            assert "forced" in result
            assert Path(result).exists()
        finally:
            os.chdir(original_cwd)

    def test_forced_stop_without_active_chunk_saves_final(self, tmp_path):
        """Test forced stop without active chunk saves final trace."""
        original_cwd = os.getcwd()
        os.chdir(tmp_path)
        os.makedirs("traces", exist_ok=True)

        try:
            context = MockContext(alive=True)
            tm = TracingManager(context)
            tm.start()
            # Don't start a chunk

            result = tm.stop_chunk_forced(clip_id=88888)

            assert result is not None
            assert Path(result).exists()
            assert tm.started is False  # Final stop should clear started flag
        finally:
            os.chdir(original_cwd)

    def test_forced_stop_without_start_returns_none(self):
        """Test forced stop without starting returns None."""
        context = MockContext()
        tm = TracingManager(context)
        # Don't call start()

        result = tm.stop_chunk_forced(clip_id=77777)
        assert result is None


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
