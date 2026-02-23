# Plan: Configurable Batch Spreading Over Time

## Overview

Run a batch of uploads spread over a configurable time period, with **random waits between successful uploads only**.

## Behavior

1. User configures: batch size (e.g., 10 videos) and spread time (e.g., 5 hours)
2. System calculates average delay: `spread_hours / batch_size`
3. After each **successful upload**: wait a random time (±25% of average)
4. After **failed/skipped uploads**: proceed immediately (no delay)

## Example

- 10 videos, 5 hours → average 30 min between successes
- Actual waits: randomly 22-38 minutes each time
- If upload #3 fails, immediately try #4 (no wait)

## Configuration

### New Config Variable

**File**: `upload_code.py` (lines 25-40)

```python
CONFIG = {
    # ... existing fields ...
    "BATCH_SIZE": 10,
    "BATCH_SPREAD_HOURS": 0,  # NEW: Hours to spread batch over (0 = no spreading)
}
```

### New UploadState Field

**Files**: `upload_gui.py` (lines 20-35), `upload_nc.py` (lines 34-47)

```python
class UploadState:
    def __init__(self):
        # ... existing fields ...
        self.batch_size = 10
        self.spread_hours = 0  # NEW: Hours to spread batch over
```

## Delay Calculation

**Logic** (in `upload_code.py`):

The delay is **randomized** around the calculated average to appear more human-like.

```python
import random

def calculate_inter_upload_delay(batch_size, spread_hours):
    """
    Calculate a randomized delay between uploads to spread batch over time.

    The delay is randomized within ±25% of the calculated average to appear
    more natural and avoid detection patterns.

    Args:
        batch_size: Number of videos in batch
        spread_hours: Hours to spread uploads over

    Returns:
        Randomized delay in seconds (0 if no spreading)
    """
    if spread_hours <= 0 or batch_size <= 1:
        return 0

    total_seconds = spread_hours * 3600
    # Average delay between uploads (n videos = n-1 gaps)
    avg_delay = total_seconds / (batch_size - 1)

    # Randomize ±25% around the average
    min_delay = avg_delay * 0.75
    max_delay = avg_delay * 1.25
    return random.uniform(min_delay, max_delay)
```

**Example calculations** (showing range):
| Batch Size | Spread Hours | Avg Delay | Actual Range |
|------------|--------------|-----------|--------------|
| 10 | 5 | 33.3 min | 25-42 min |
| 10 | 2 | 13.3 min | 10-17 min |
| 5 | 1 | 15 min | 11-19 min |
| 20 | 8 | 25.3 min | 19-32 min |
| 1 | any | 0 | 0 (no delay) |

## Implementation Changes

### 1. `upload_code.py`

**Add to CONFIG** (line ~39):
```python
"BATCH_SPREAD_HOURS": 0,  # Hours to spread batch over (0 = disabled)
```

**Add delay function** (after line ~128):
```python
def calculate_inter_upload_delay():
    """Calculate delay between uploads based on spread settings."""
    spread_hours = CONFIG.get("BATCH_SPREAD_HOURS", 0)
    batch_size = CONFIG.get("BATCH_SIZE", 10)

    if spread_hours <= 0 or batch_size <= 1:
        return 0

    total_seconds = spread_hours * 3600
    return total_seconds / (batch_size - 1)


def wait_for_next_upload(current_idx, total_count):
    """Wait between uploads if spreading is enabled."""
    delay = calculate_inter_upload_delay()
    if delay <= 0 or current_idx >= total_count - 1:
        return  # No delay needed

    # Log the wait
    delay_minutes = delay / 60
    next_time = datetime.now() + timedelta(seconds=delay)
    logging.info(
        f"⏳ Spreading uploads: waiting {delay_minutes:.1f} minutes "
        f"(next upload at {next_time.strftime('%H:%M:%S')})"
    )

    # Update GUI with wait status
    if GUI_CONTROL is not None:
        GUI_CONTROL.waiting_until = next_time
        GUI_CONTROL.is_waiting = True

    # Interruptible wait (check for pause/skip/quit every second)
    remaining = delay
    while remaining > 0:
        sleep_chunk = min(remaining, 1.0)
        time.sleep(sleep_chunk)
        remaining -= sleep_chunk

        # Check for GUI commands during wait
        cmd = check_gui_commands()
        if cmd:
            if cmd["action"] == "skip":
                logging.info("Skip command - ending wait early")
                break
            elif cmd["action"] in ("quit", "kill_browser"):
                logging.info("Quit command during wait")
                raise KeyboardInterrupt("User requested quit during wait")
            elif cmd["action"] == "pause":
                # Handle pause during wait
                logging.info("Paused during spread wait")
                handle_pause_command()

    if GUI_CONTROL is not None:
        GUI_CONTROL.is_waiting = False
        GUI_CONTROL.waiting_until = None
```

**Insert delay call** (after line ~1394, after successful upload ONLY):
```python
# Inside the `elif result == True:` block, after idx += 1
# This ensures delay only happens after SUCCESS, not after failures/skips
wait_for_next_upload(idx, len(video_entries))
```

**Do NOT add delay after**:
- Failed uploads (line ~1404: `failure_count += 1; idx += 1`)
- Skipped uploads (line ~1368: `idx += 1`)
- Auto-skipped uploads after retries (line ~1404)

**Read spread_hours from GUI** (around line ~832):
```python
if cmd and cmd["action"] == "start":
    CONFIG["BATCH_SIZE"] = GUI_CONTROL.batch_size
    CONFIG["BATCH_SPREAD_HOURS"] = getattr(GUI_CONTROL, 'spread_hours', 0)
    logging.info(
        "Received start command - batch: %d, spread: %.1f hours",
        CONFIG["BATCH_SIZE"],
        CONFIG["BATCH_SPREAD_HOURS"]
    )
```

### 2. `upload_gui.py`

**Add to UploadState** (line ~33):
```python
self.batch_size = 10
self.spread_hours = 0  # NEW
self.is_waiting = False  # NEW: True when waiting between uploads
self.waiting_until = None  # NEW: datetime of next upload
```

**Add input field in ControlPanel.compose()** (after line ~81):
```python
yield Label("Batch Size (videos to load):")
yield Input(value="10", placeholder="10", id="batch_size_input")
yield Label("Spread Over (hours, 0=fast):")  # NEW
yield Input(value="0", placeholder="0", id="spread_hours_input")  # NEW
```

**Add validation in on_button_pressed** (around line ~140, ~160):
```python
# After batch_size validation, add:
spread_input = self.query_one("#spread_hours_input", Input)
try:
    spread_hours = float(spread_input.value)
    if spread_hours < 0:
        spread_hours = 0
    UPLOAD_STATE.spread_hours = spread_hours
except ValueError:
    UPLOAD_STATE.spread_hours = 0
```

**Update status display in StatusPanel** (around line ~60):
```python
# Add waiting status display
if UPLOAD_STATE.is_waiting and UPLOAD_STATE.waiting_until:
    wait_delta = UPLOAD_STATE.waiting_until - datetime.now()
    wait_mins = max(0, wait_delta.total_seconds() / 60)
    status_text += f"\n[yellow]⏳ Next upload in {wait_mins:.1f} min[/yellow]"
```

### 3. `upload_nc.py`

**Add to UploadState** (line ~45):
```python
self.batch_size = 1
self.spread_hours = 0  # NEW
self.is_waiting = False  # NEW
self.waiting_until = None  # NEW
```

**Add to status display in draw_left_panel()** (around line ~279):
```python
# After batch size display:
y += 1
putstr(p, y, 2, "Spread hrs:")
putstr(p, y, 13, f"{UPLOAD_STATE.spread_hours:.1f}")
if not self.spread_input_mode:
    putstr(p, y, 13 + len(f"{UPLOAD_STATE.spread_hours:.1f}") + 1, "(S to edit)")
```

**Add waiting status** (in status section):
```python
if UPLOAD_STATE.is_waiting and UPLOAD_STATE.waiting_until:
    y += 1
    wait_delta = UPLOAD_STATE.waiting_until - datetime.now()
    wait_mins = max(0, wait_delta.total_seconds() / 60)
    putstr(p, y, 2, f"Next upload: {wait_mins:.1f} min", max_width=self.lp_width - 4)
```

**Add input handling** (similar to batch_input_mode):
```python
# Add spread_input_mode and spread_input_buffer
# Handle 'S' key to enter spread input mode
# Handle digit input and Enter to confirm
```

**Update worker_main()** (line ~712):
```python
upload_code.CONFIG["BATCH_SIZE"] = UPLOAD_STATE.batch_size
upload_code.CONFIG["BATCH_SPREAD_HOURS"] = UPLOAD_STATE.spread_hours  # NEW
```

## UI Display Examples

### Textual TUI (upload_gui.py)

```
┌─ Control Panel ─────────────────┐
│ Batch Size (videos to load):    │
│ [10                          ]  │
│ Spread Over (hours, 0=fast):    │
│ [2                           ]  │  ← NEW
│ [🌐 Launch Browser]             │
│ [✅ Start Uploads ]             │
└─────────────────────────────────┘

┌─ Status ────────────────────────┐
│ Browser: Ready                  │
│ Uploads: Running                │
│ Progress: 3/10 (2 ok, 1 fail)   │
│ ⏳ Next upload in 12.4 min      │  ← NEW (shown during wait)
└─────────────────────────────────┘
```

### NotCurses TUI (upload_nc.py)

```
╔══ Upload Control ══╗
║ Batch:    10       ║
║ Spread:   2.0 hrs  ║  ← NEW
║ Status:   Waiting  ║
║ Next:     12.4 min ║  ← NEW
╚════════════════════╝

Keys: B=batch, S=spread, ...  ← NEW key binding
```

## Edge Cases

1. **spread_hours = 0**: No delay, upload as fast as possible (current behavior)
2. **batch_size = 1**: No delay needed (only one upload)
3. **User skips during wait**: End wait early, proceed to next upload
4. **User pauses during wait**: Pause the wait timer, resume when unpaused
5. **User quits during wait**: Exit cleanly
6. **Spread time less than expected upload time**: Log warning, proceed anyway
7. **Failed upload**: No delay, immediately proceed to next video
8. **Multiple failures in a row**: No delays accumulate, keeps trying quickly
9. **Last successful upload**: No delay after final video in batch

## Logging

```
[INFO] Starting batch: 10 videos, spread over 2.0 hours (avg delay: 13.3 min)
[INFO] ✅ Successfully uploaded video: My Video Title
[INFO] ⏳ Spreading uploads: waiting 11.7 minutes (next upload at 14:32:45)
[INFO] Wait complete, proceeding with next upload
[INFO] ❌ Upload failed: Another Video - proceeding immediately (no delay on failure)
```

## Testing

1. Set batch_size=3, spread_hours=0.1 (6 minutes) → expect 3-minute delays
2. Verify skip command ends wait early
3. Verify pause works during wait
4. Verify quit works during wait
5. Verify progress display updates during wait

## Files Modified

| File | Changes |
|------|---------|
| `upload_code.py` | Add CONFIG variable, delay calculation, wait function, delay call |
| `upload_gui.py` | Add UploadState field, input field, status display |
| `upload_nc.py` | Add UploadState field, display, input handling |

## Estimated Effort

| Task | Time |
|------|------|
| CONFIG and delay logic in upload_code.py | 30 min |
| Interruptible wait implementation | 45 min |
| Textual GUI changes | 30 min |
| NotCurses GUI changes | 45 min |
| Testing | 30 min |
| **Total** | **~3 hours** |
