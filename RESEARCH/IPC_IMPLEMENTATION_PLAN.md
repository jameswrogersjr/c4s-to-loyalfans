# IPC Implementation Plan: Unix Domain Sockets vs Shared Memory Fix

**Generated:** 2026-01-06
**Status:** Planning Complete - Ready for Implementation Decision

---

## Executive Summary

Two options exist for improving the inter-process communication system:

| Option | Effort | Risk | Reliability Gain |
|--------|--------|------|------------------|
| **A: Unix Domain Sockets** | ~500 lines, 8-16 hours | Medium | High |
| **B: Fix Shared Memory** | ~50 lines, 2-4 hours | Low | Medium |

**Quick Fix Already Implemented:** The critical `last_read_idx = write_idx` bug in `shared_commands.py` line 140 has been fixed (commit `b77d392`).

---

## Part 1: Shared Memory Fix (ALREADY DONE)

The critical initialization bug has been fixed:

```python
# Before (BUG):
self.last_read_idx = write_idx  # Skips all pre-queued commands!

# After (FIXED):
self.last_read_idx = read_idx  # Resume from last processed position
```

**Remaining Optional Improvements for Shared Memory:**
1. Add `fcntl.flock()` for atomic header updates
2. Fix sequence number wrap-around handling
3. Add command acknowledgment mechanism
4. Add staleness timestamp checks

---

## Part 2: Unix Domain Sockets (OPTIONAL FUTURE WORK)

### Architecture

```
┌─────────────────┐     ┌──────────────────────────────────────┐
│  upload_gui.py  │────>│  /tmp/loyalfans_upload.sock          │
└─────────────────┘     │                                      │
                        │  ┌────────────────────────────────┐  │
┌─────────────────┐     │  │  CommandServer (daemon thread) │  │
│  upload_nc.py   │────>│  │  - select() based I/O          │  │
└─────────────────┘     │  │  - Thread-safe command queue   │  │
                        │  └────────────────────────────────┘  │
┌─────────────────┐     │              │                       │
│  monitor.py     │────>│              v                       │
└─────────────────┘     │  ┌────────────────────────────────┐  │
                        │  │  upload_code.py (main thread)  │  │
                        │  │  - Polls queue between uploads │  │
                        │  └────────────────────────────────┘  │
                        └──────────────────────────────────────┘
```

### Protocol: Length-Prefixed JSON

```
[4 bytes: length (big-endian uint32)][JSON payload]
```

**Request:**
```json
{"command": "pause|resume|skip|stop|status", "args": {}, "request_id": "uuid"}
```

**Response:**
```json
{"success": true, "request_id": "uuid", "data": {}, "error": null}
```

### New Files Required

1. **socket_server.py** (~250 lines)
   - `CommandServer` class with select()-based I/O
   - Non-blocking accept and receive
   - Thread-safe command queue
   - Automatic socket file cleanup

2. **socket_commands.py** (~150 lines)
   - `UploadCommandClient` class
   - Connect-per-command strategy
   - Timeout handling
   - Convenience functions: `pause()`, `resume()`, `skip()`, etc.

### Modifications to Existing Files

**upload_code.py:**
- Import socket server
- Start server in `main()`
- Add `process_commands()` function
- Call `process_commands()` in upload loop
- Stop server in finally block

**monitor.py:**
- Try socket client first
- Fall back to shared memory

**upload_nc.py / upload_gui.py:**
- Add socket client for external process mode
- Keep in-process queue for embedded mode

### Risk Mitigations

| Risk | Mitigation |
|------|------------|
| Socket blocking Playwright | Non-blocking I/O with `select()`, zero timeout |
| Race conditions | Thread-safe queue, locks for response handling |
| Zombie socket files | Cleanup on start (detect stale), cleanup on stop |
| Server crash | Daemon thread dies with main; client handles errors |
| Partial messages | Length-prefixed protocol ensures boundaries |
| Playwright conflicts | Socket server in separate thread, never touches Playwright |

---

## Part 3: Recommendation

### For Immediate Use: Shared Memory (Fixed)

The shared memory fix is already implemented and committed. Test it thoroughly before considering further changes.

### For Future Enhancement: Unix Domain Sockets

Consider sockets if:
- Multiple independent GUIs need to connect simultaneously
- Bidirectional real-time updates are required
- The project evolves into a long-running service
- Message queuing and guaranteed delivery become critical

---

## Part 4: Testing Checklist

### Shared Memory Fix Testing
- [ ] Send command before receiver starts - verify command received
- [ ] Receiver crashes and restarts - verify no commands skipped
- [ ] Ring buffer overflow (17+ commands) - verify available commands read
- [ ] Normal operation - verify no regression

### Socket Implementation Testing (If Implemented)
- [ ] Server starts and creates socket file
- [ ] Client connects and sends command
- [ ] Server receives and queues command
- [ ] Main thread processes command
- [ ] Response sent back to client
- [ ] Multiple clients simultaneously
- [ ] Server shutdown cleans up socket file
- [ ] Client handles server not running
- [ ] Client handles server restart

---

## Part 5: Implementation Status

| Component | Status | Commit |
|-----------|--------|--------|
| Shared memory critical fix | DONE | `b77d392` |
| Shared memory additional fixes | NOT STARTED | - |
| Socket server | NOT STARTED | - |
| Socket client | NOT STARTED | - |
| upload_code.py integration | NOT STARTED | - |
| monitor.py integration | NOT STARTED | - |
| TUI integration | NOT STARTED | - |

---

## Appendix A: Full Socket Server Code

See synthesis agent output for complete `socket_server.py` implementation (~250 lines).

Key features:
- `CommandServer` class
- `ClientConnection` class with buffered I/O
- `Command` and `CommandResponse` dataclasses
- Non-blocking select() loop
- Status provider callback
- Proper cleanup handling

## Appendix B: Full Socket Client Code

See synthesis agent output for complete `socket_commands.py` implementation (~150 lines).

Key features:
- `UploadCommandClient` class
- Connect-per-command strategy
- Length-prefixed message handling
- Convenience functions
- CLI interface for testing

## Appendix C: Risk Comparison

| Risk Category | Sockets | Shared Memory |
|---------------|---------|---------------|
| Complexity | High | Low |
| Threading Hazards | Medium | None |
| Race Conditions | Low (queue) | Low (with locks) |
| Failure Modes | Socket cleanup | Lock cleanup |
| Playwright Safety | Good | Excellent |
| Debugging | Medium | Low |
| Scalability | Excellent | Limited |
| Bidirectional | Full | Polling |
| Implementation Time | 8-16 hours | 2-4 hours |

---

*This plan synthesizes analyses from 4 independent review agents.*
