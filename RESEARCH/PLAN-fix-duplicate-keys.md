# Fix Duplicate Key Events in NotCurses TUI Clients

**Status: COMPLETED** - 2026-01-31

## Problem Statement

When running `upload_nc.py` in Kitty or Alacritty terminals, key presses are being duplicated. This occurs because modern terminals with extended keyboard protocol support send both **PRESS** and **RELEASE** events for each key action. The current code processes both events, causing each key action to fire twice.

## Root Cause Analysis

### NotCurses Event Types

From the NotCurses header (`.local/include/notcurses/notcurses.h:1195-1198`):

```c
typedef enum {
  NCTYPE_UNKNOWN,  // 0 - legacy/fallback
  NCTYPE_PRESS,    // 1 - key pressed down
  NCTYPE_REPEAT,   // 2 - key held down (auto-repeat)
  NCTYPE_RELEASE,  // 3 - key released
} ncintype_e;
```

The `ncinput` struct contains an `evtype` field that indicates which type of event occurred:

```c
typedef struct ncinput {
  uint32_t id;       // key code
  int y, x;          // coordinates
  bool alt, shift, ctrl;
  ncintype_e evtype; // EVENT TYPE - CRITICAL FOR FILTERING
  int ypx, xpx;
} ncinput;
```

### Terminal Behavior

| Terminal | Behavior |
|----------|----------|
| Kitty | Sends NCTYPE_PRESS on key down, NCTYPE_RELEASE on key up |
| Alacritty | Same as Kitty |
| xterm/gnome-terminal | May only send NCTYPE_UNKNOWN (legacy) |

### Current Code Status

**`nc_client.py`** - Already fixed at lines 1644-1669:
```python
def handle_input(self):
    ni = ffi.new("ncinput *")
    max_events = 50

    for _ in range(max_events):
        key = lib.notcurses_get_nblock(self.nc, ni)
        if key == 0 or key == ffi.cast("uint32_t", -1):
            break

        # Filter out key release events (fixes double-keypress in Kitty)
        if ni.evtype == 3:  # NCTYPE_RELEASE
            continue

        # Filter out key repeat events (Kitty sends these rapidly)
        if ni.evtype == 2:  # NCTYPE_REPEAT
            continue

        action = self.input_handler.handle_key(key)
        if action:
            self.process_action(action)
```

**`upload_nc.py`** - NOT fixed, stores key values without checking evtype:
```python
def handle_input(self):
    ni = ffi.new("ncinput *")
    pending_keys = []
    max_drain = 20

    while len(pending_keys) < max_drain:
        key = lib.notcurses_get_nblock(self.nc, ni)
        if key == 0 or key == ffi.cast("uint32_t", -1):
            break
        pending_keys.append(key)  # BUG: ignores evtype entirely
    ...
```

## Solution

Filter events by `evtype` before processing. Only process:
- `NCTYPE_UNKNOWN` (0) - legacy terminals that don't report event type
- `NCTYPE_PRESS` (1) - actual key press events

Skip:
- `NCTYPE_REPEAT` (2) - key held down (auto-repeat, optional)
- `NCTYPE_RELEASE` (3) - key release events

### Decision: REPEAT Events

For `REPEAT` events, there are two valid approaches:

1. **Filter out REPEAT** - Cleaner, prevents accidental rapid actions
2. **Allow REPEAT** - Enables "hold key to scroll" behavior

Recommendation: **Filter out REPEAT** for safety. Users can press keys multiple times if they want repeated actions. This matches what `nc_client.py` does.

## Implementation

### Changes to `upload_nc.py`

Modify the `handle_input()` method in the `TUI` class (around line 585):

**Before:**
```python
def handle_input(self):
    ni = ffi.new("ncinput *")

    # Drain input queue to prevent key bounce
    pending_keys = []
    max_drain = 20

    while len(pending_keys) < max_drain:
        key = lib.notcurses_get_nblock(self.nc, ni)
        if key == 0 or key == ffi.cast("uint32_t", -1):
            break
        pending_keys.append(key)

    if not pending_keys:
        return
    ...
```

**After:**
```python
def handle_input(self):
    ni = ffi.new("ncinput *")

    # Drain input queue, filtering by event type
    # NCTYPE values: UNKNOWN=0, PRESS=1, REPEAT=2, RELEASE=3
    pending_keys = []
    max_drain = 20

    while len(pending_keys) < max_drain:
        key = lib.notcurses_get_nblock(self.nc, ni)
        if key == 0 or key == ffi.cast("uint32_t", -1):
            break

        # Filter out RELEASE and REPEAT events (Kitty/Alacritty send both)
        # Only process UNKNOWN (legacy) and PRESS events
        if ni.evtype == 3 or ni.evtype == 2:  # RELEASE or REPEAT
            continue

        pending_keys.append(key)

    if not pending_keys:
        return
    ...
```

### Add Constants (Optional but Recommended)

Add event type constants near the existing key constants (around line 20):

```python
# Event type constants (ncintype_e enum)
NCTYPE_UNKNOWN = 0
NCTYPE_PRESS = 1
NCTYPE_REPEAT = 2
NCTYPE_RELEASE = 3
```

Then the filter becomes more readable:
```python
if ni.evtype == NCTYPE_RELEASE or ni.evtype == NCTYPE_REPEAT:
    continue
```

## Files to Modify

| File | Status | Action |
|------|--------|--------|
| `upload_nc.py` | NEEDS FIX | Add evtype filtering in `handle_input()` |
| `nc_client.py` | ALREADY FIXED | No changes needed |
| `test_nc_panels.py` | CHECK | May need update if it tests input handling |

## Testing Strategy

1. **Run in Kitty terminal**: Press each menu key once, verify single action
2. **Run in Alacritty terminal**: Same test
3. **Run in xterm/gnome-terminal**: Verify legacy behavior still works
4. **Test held keys**: Hold arrow key, verify no repeated navigation
5. **Test text input mode**: Type numbers for batch size, verify no duplicates

### Test Commands
```bash
# Activate venv first
source .venv/bin/activate

# Run upload_nc.py
python upload_nc.py

# Test sequence:
# 1. Press 'j' once - should move menu down once
# 2. Press 'k' once - should move menu up once
# 3. Press '1' - should trigger Launch Browser
# 4. Press 'b' - should enter batch input mode
# 5. Type '100' - should show "100" not "110000" etc.
```

## Risk Assessment

| Risk | Mitigation |
|------|------------|
| Legacy terminals might not work | NCTYPE_UNKNOWN (0) is explicitly allowed |
| Some users want key repeat | Can add config option later if requested |
| Breaking text input | Text input processes each key in loop, filter applies before append |

## Summary

The fix is minimal and surgical:
1. Add 3 lines of evtype filtering code in `upload_nc.py:handle_input()`
2. Optionally add 4 constant definitions for readability
3. Test in Kitty/Alacritty to confirm fix

This matches the already-working implementation in `nc_client.py`.

---

## Resolution

**Fixed 2026-01-31**

Applied the evtype filter to `upload_nc.py:handle_input()` at line 598-601:

```python
# Filter out RELEASE and REPEAT events (Kitty/Alacritty send both)
# NCTYPE values: UNKNOWN=0, PRESS=1, REPEAT=2, RELEASE=3
if ni.evtype == 3 or ni.evtype == 2:
    continue
```

**Verified working** in Kitty terminal - single keypresses now produce single actions.
