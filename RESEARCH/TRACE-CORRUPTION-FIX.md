# Trace File Corruption Analysis and Fix

**Date:** 2026-01-31
**Status:** IMPLEMENTED AND TESTED

## Problem Statement

Playwright trace files are being corrupted (incomplete ZIP archives with missing central directory). This happens when the browser dies or is closed before `tracing.stop()` can complete.

Example corrupted file: `trace_20260131_144056.zip` (65MB, valid header but no central directory)

## Root Cause Analysis

### Current Shutdown Sequence (upload_code.py:2000-2018)

```python
finally:
    # Stop socket server first
    if SOCKET_SERVER_RUNNING:
        stop_server()

    # Stop recording and save trace
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        context.tracing.stop(path=f"trace_{timestamp}.zip")  # FAILS IF BROWSER DEAD
        logging.info("Session recording saved")
    except Exception as e:
        logging.error(f"Failed to save trace: {e}")

    context.close()
    browser.close()
```

### Why Corruption Happens

1. **Browser closes externally** (user closes window, crash, killed)
2. **Code detects browser death** via `is_browser_closed_error()`
3. **Loop breaks** and execution reaches `finally` block
4. **`tracing.stop()` called** but browser connection is dead
5. **Trace file incomplete** - ZIP written incrementally, but central directory never written

The Playwright trace is built incrementally during the session. `tracing.stop()` needs a live browser connection to:
1. Finalize trace data in browser
2. Transfer remaining data from browser to file
3. Write ZIP central directory to close the file properly

**If the browser is dead, step 1 fails and the ZIP is left incomplete.**

## Solution: Chunked Tracing

Playwright supports incremental trace saving via `start_chunk()` and `stop_chunk()`.

Reference: [Playwright Tracing API](https://playwright.dev/python/docs/api/class-tracing)

### How It Works

```python
# Start tracing once
context.tracing.start(screenshots=True, snapshots=True, sources=True)

# For each logical unit of work:
context.tracing.start_chunk()
# ... do work ...
context.tracing.stop_chunk(path=f"trace_video_{clip_id}.zip")  # Complete, valid ZIP
```

Each `stop_chunk()` creates a **complete, valid ZIP file**. Even if the browser dies later, all previous chunks are safe.

## Recommended Implementation

### Option A: Chunk Per Video (Recommended)

Save a trace chunk after each successful video upload:

```python
# In main() - start tracing once
context.tracing.start(screenshots=True, snapshots=True, sources=True)

# Before each video upload
context.tracing.start_chunk()

# After successful upload
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
context.tracing.stop_chunk(path=f"trace_{video['clip_id']}_{timestamp}.zip")
logging.info(f"Trace chunk saved for video {video['clip_id']}")
```

**Pros:**
- Each video has its own complete trace
- No data loss on browser crash
- Easy to debug specific video uploads

**Cons:**
- Many small trace files
- Need cleanup strategy

### Option B: Chunk Per Batch

Save a trace chunk after each batch completes:

```python
# After batch loop completes
if success_count > 0:
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    context.tracing.stop_chunk(path=f"trace_batch_{timestamp}.zip")
    context.tracing.start_chunk()  # Start new chunk for next batch
```

**Pros:**
- Fewer files
- Still protects against browser crash between batches

**Cons:**
- Lose current batch data if crash mid-batch

### Option C: Time-Based Chunks

Save a chunk every N minutes:

```python
last_chunk_time = time.time()
CHUNK_INTERVAL = 300  # 5 minutes

# In main loop
if time.time() - last_chunk_time > CHUNK_INTERVAL:
    context.tracing.stop_chunk(path=f"trace_chunk_{timestamp}.zip")
    context.tracing.start_chunk()
    last_chunk_time = time.time()
```

## Additional Safeguards

### 1. Check Browser State Before Stop

```python
def safe_tracing_stop(context, path):
    """Stop tracing only if browser is alive."""
    try:
        # Quick browser health check
        context.pages[0].evaluate("1+1")  # Will throw if dead
        context.tracing.stop(path=path)
        return True
    except Exception as e:
        logging.error(f"Cannot save trace - browser dead: {e}")
        return False
```

### 2. Final Stop Only If Not Chunking

If using chunks, the final `tracing.stop()` should be optional:

```python
finally:
    try:
        # Only stop if we haven't been chunking (or want final partial)
        context.tracing.stop(path=f"trace_final_{timestamp}.zip")
    except Exception:
        logging.warning("Final trace stop failed - chunks already saved")
```

### 3. Graceful Shutdown Handler

Intercept shutdown signals to save trace before browser closes:

```python
import signal

def graceful_shutdown(signum, frame):
    global context
    logging.info("Shutdown signal received - saving trace")
    try:
        context.tracing.stop_chunk(path=f"trace_emergency_{timestamp}.zip")
    except:
        pass
    sys.exit(0)

signal.signal(signal.SIGTERM, graceful_shutdown)
signal.signal(signal.SIGINT, graceful_shutdown)  # Ctrl+C
```

## User Actions to Avoid Corruption

1. **Don't close the browser window manually** - use the TUI's Quit command
2. **Don't kill the process with SIGKILL (kill -9)** - use SIGTERM (kill) or Ctrl+C
3. **Wait for "Session recording saved" log message** before assuming trace is complete

## Implementation Priority

1. **Immediate**: Add per-video chunked tracing (Option A)
2. **Secondary**: Add browser health check before final stop
3. **Nice-to-have**: Add graceful shutdown signal handler

## Files to Modify

- `upload_code.py`: Add chunked tracing around video upload loop

## Code Changes Required

### Location: upload_code.py, around line 1869

**Before:**
```python
context.tracing.start(screenshots=True, snapshots=True, sources=True)
```

**After:**
```python
context.tracing.start(screenshots=True, snapshots=True, sources=True)
# Note: Using chunked tracing - call start_chunk() before each video
```

### Location: upload_code.py, in video upload loop (around line 1930)

**Add after successful upload:**
```python
if result == True:
    success_count += 1
    logging.info(f"Successfully uploaded video: {video['title']}")

    # Save trace chunk for this video
    try:
        chunk_ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        context.tracing.stop_chunk(path=f"traces/video_{video['clip_id']}_{chunk_ts}.zip")
        context.tracing.start_chunk()
        logging.info(f"Trace chunk saved for video {video['clip_id']}")
    except Exception as e:
        logging.warning(f"Failed to save trace chunk: {e}")
```

### Location: upload_code.py, finally block (around line 2012)

**Modify to:**
```python
# Stop recording - may fail if browser dead, but chunks already saved
timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
try:
    # Check if browser is alive
    if len(context.pages) > 0:
        try:
            context.pages[0].evaluate("1")
            context.tracing.stop(path=f"trace_final_{timestamp}.zip")
            logging.info("Final trace saved")
        except:
            logging.info("Browser dead - trace chunks already saved")
    else:
        logging.info("No pages - trace chunks already saved")
except Exception as e:
    logging.warning(f"Trace finalization skipped: {e}")
```

## Sources

- [Playwright Tracing API (Python)](https://playwright.dev/python/docs/api/class-tracing)
- [Playwright Trace Viewer](https://playwright.dev/python/docs/trace-viewer)

---

## Implementation Summary (2026-01-31)

All recommended fixes have been implemented:

### TracingManager Class (upload_code.py)

```python
class TracingManager:
    """Manages Playwright tracing with chunked saves to prevent corruption."""

    def start(self)           # Start tracing session
    def start_chunk(self)     # Start a new trace chunk before video
    def stop_chunk(clip_id)   # Save chunk after successful upload
    def stop_chunk_forced()   # Force save chunk (for shutdown)
    def stop(self)            # Save final trace (checks browser alive)
    def _is_browser_alive()   # Check if browser connection is alive
```

### graceful_shutdown() Function (upload_code.py)

```python
def graceful_shutdown(force=False):
    """
    Gracefully shutdown browser, saving traces first.

    1. Saves current trace chunk (forced if force=True)
    2. Attempts graceful browser close (3s timeout)
    3. Retries once if first attempt times out
    4. Force kills Chrome if both attempts fail
    """
```

### Global References

```python
_BROWSER = None       # Browser instance for graceful_shutdown()
_CONTEXT = None       # Context instance
_TRACING = None       # TracingManager instance
_CURRENT_CLIP_ID = None  # Current video being processed
```

### Kill Browser Command

The `kill_browser` command now:
1. Calls `graceful_shutdown(force=False)` by default
2. Supports `{"action": "kill_browser", "force": True}` for immediate shutdown
3. Saves trace chunk before closing browser
4. Retries graceful close, then force kills if needed

### Test Coverage

20 tests in `tests/test_tracing_manager.py`:
- TracingManager initialization
- Start/stop tracing
- Chunk operations (start, stop, multiple)
- Dead browser handling
- Forced stop functionality
- Integration scenarios (full workflow, crash recovery)

### Files Modified

| File | Changes |
|------|---------|
| `upload_code.py` | Added TracingManager, graceful_shutdown(), global refs, kill_browser handling |
| `upload_nc.py` | Updated do_kill_browser() with force option and messaging |
| `.gitignore` | Added `traces/` directory |
| `tests/test_tracing_manager.py` | 20 comprehensive tests |

### Commits

1. `73796c5` - Add TracingManager for chunked trace saves
2. `34a016c` - Add graceful_shutdown() with trace preservation
3. `b3de632` - Fix trace saving and browser shutdown during login quit

---

## Bug Fixes (2026-02-01)

### Critical Lesson: Don't Modify asyncio Event Loop Policy

**BROKEN APPROACH:** An attempt was made to suppress `TargetClosedError` warnings by installing a custom asyncio event loop policy before `sync_playwright()`:

```python
# THIS BREAKS PLAYWRIGHT - DO NOT DO THIS
class _SuppressTargetClosedPolicy(asyncio.DefaultEventLoopPolicy):
    def new_event_loop(self):
        loop = super().new_event_loop()
        loop.set_exception_handler(custom_handler)
        return loop

asyncio.set_event_loop_policy(_SuppressTargetClosedPolicy())  # BREAKS BROWSER STARTUP
```

**Result:** Browser failed to start/function correctly. Playwright's sync API relies on specific asyncio behavior internally.

**Lesson:** Never modify the global asyncio event loop policy when using Playwright. The `TargetClosedError` warnings during shutdown are cosmetic and should be tolerated rather than suppressed via asyncio hacks.

### Issues Found

After implementing the tracing system, several bugs were discovered when quitting during the login phase:

| Issue | Symptom | Root Cause |
|-------|---------|------------|
| No trace saved on quit during login | "Could not save trace chunk" | `start_chunk()` only called in video loop, never at startup |
| "Browser not responding" false positive | Trace not saved even though browser alive | `sys.exit(0)` corrupted Playwright's internal state |
| `video_entries` NameError | Crash in finally block | Variable referenced before assignment when quitting during login |

### Fixes Applied

#### Fix 1: Fallback to `stop_chunk_forced()` in `graceful_shutdown()`

**Before:** If `stop_chunk()` returned `None` (no active chunk), nothing was saved.

**After:** Always try `stop_chunk_forced()` as fallback, which handles both cases:
- Active chunk → saves via `stop_chunk()`
- No active chunk → saves via `stop()` (final trace)

```python
# graceful_shutdown() now does:
result = _TRACING.stop_chunk(clip_id)
if result is None:
    # No active chunk - try forced save which handles this case
    result = _TRACING.stop_chunk_forced(clip_id)
```

#### Fix 2: Replace `sys.exit(0)` with `raise KeyboardInterrupt`

**Before:** `manual_login()` called `sys.exit(0)` on quit command, which corrupted Playwright's internal state before the finally block ran.

**After:** Raises `KeyboardInterrupt` which properly propagates to the exception handler, ensuring `graceful_shutdown()` runs with browser still alive.

```python
# manual_login() now does:
elif cmd and cmd["action"] == "quit":
    logging.info("Received quit command during login")
    raise KeyboardInterrupt("Quit command during login")
```

#### Fix 3: Initialize `video_entries` before try block

**Before:** `video_entries` only assigned inside the video processing loop, causing NameError in finally block when quitting during login.

**After:** Initialize to empty list before try block.

```python
video_entries = []  # Initialize for finally block in case of early exit
try:
    # ... login and video processing ...
```

### Commit

`b3de632` - Fix trace saving and browser shutdown during login quit
