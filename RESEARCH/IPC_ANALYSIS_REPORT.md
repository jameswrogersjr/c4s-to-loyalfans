# IPC Architecture Analysis Report

**Generated:** 2026-01-06
**Purpose:** Evaluate current shared memory IPC and propose alternatives

---

## Executive Summary

The current shared memory implementation has a **critical initialization bug** that causes external commands to be silently dropped. The system uses two parallel IPC mechanisms that don't fully integrate, leading to unreliable external control.

**Recommendation:** Migrate to **Unix Domain Sockets** for reliable, bidirectional communication.

---

## Part 1: Current Implementation Analysis

### Architecture Overview

The project uses **three communication channels**:

| Channel | Direction | Type | Purpose |
|---------|-----------|------|---------|
| In-process queue | TUI -> Upload | `queue.Queue` | Commands when TUI is parent |
| Shared memory | Monitor -> Upload | `/dev/shm` mmap | External commands |
| UploadState object | Upload -> TUI | Direct memory | Status updates |
| Shared log buffer | Upload -> All | `/dev/shm` ring buffer | Real-time logs |

### Current Architecture Diagram

```
+-------------------------------------------------------------------+
|                    TUI PROCESS (upload_nc.py)                      |
|  +-------------------------------------------------------------+  |
|  | NotCurses UI                                                |  |
|  |   - do_start() -> queue.put({"action": "start"})           |  |
|  |   - do_pause() -> queue.put({"action": "pause"})           |  |
|  +-------------------------------------------------------------+  |
|              |                                    |                |
|              v (in-process queue)                 v (render)       |
|  +------------------------+       +------------------------+      |
|  | UPLOAD_STATE           |<------| Worker Thread          |      |
|  |  - current_video       |       | (upload_code.main())   |      |
|  |  - progress counters   |       |                        |      |
|  +------------------------+       +------------------------+      |
+-------------------------------------------------------------------+
                                           |
                                           | (checks shared memory too)
                                           v
+-------------------------------------------------------------------+
|                /dev/shm/loyalfans_commands (mmap)                  |
|  +-------------------------------------------------------------+  |
|  | Header: write_idx | read_idx | sequence (12 bytes)          |  |
|  | Slots: 16 x 512 bytes (circular buffer)                     |  |
|  +-------------------------------------------------------------+  |
+-------------------------------------------------------------------+
                                           ^
                                           | (sends commands)
+-------------------------------------------------------------------+
|                    MONITOR (monitor.py)                            |
|  - Tails log file for failures                                    |
|  - send_quit(reason) after N consecutive failures                 |
|  - Commands written to shared memory                              |
+-------------------------------------------------------------------+
```

### Critical Bug: Command Loss on Initialization

**Location:** `shared_commands.py`, line 140

```python
def _init_buffer(self):
    write_idx, read_idx, seq = self._read_header()
    self.last_read_idx = write_idx  # BUG: Skips all queued commands!
```

**Failure Scenario:**
1. Monitor sends "quit" command (write_idx becomes 1)
2. upload_code.py hasn't called receive_command() yet
3. When receiver initializes, it sets `last_read_idx = 1`
4. Next receive() check: `if 1 >= 1: return None`
5. Command is **silently dropped**

### Additional Issues Found

| Issue | Severity | Description |
|-------|----------|-------------|
| Per-process locks | High | `threading.Lock()` doesn't coordinate across processes |
| Ring buffer overflow | Medium | If 16+ commands queue, oldest are silently dropped |
| No delivery confirmation | Medium | Sender has no way to know if command was received |
| Silent error handling | Low | Errors logged at DEBUG level, invisible to user |
| Header race condition | Low | Multi-field writes not atomic |

### Why In-Process Queue Works But External Doesn't

The TUI (upload_gui.py, upload_nc.py) spawns upload_code.py as a **worker thread** in the same process. Commands flow through `queue.Queue` which is thread-safe and reliable.

The monitor.py runs as a **separate process** and must use shared memory. But because the receiver initializes late, commands sent before initialization are lost.

---

## Part 2: Alternative IPC Methods Comparison

### Method Comparison Matrix

| Method | Reliability | Latency | Bidirectional | External Deps | Complexity |
|--------|-------------|---------|---------------|---------------|------------|
| **Unix Sockets** | 9/10 | <5ms | Full | None | Medium |
| **Redis** | 9/10 | <5ms | Full | redis-server | Medium |
| **SQLite Queue** | 7/10 | 1-5s | Full | None | Medium |
| **Named Pipes** | 6/10 | 10-100ms | Needs 2 | None | Low |
| **multiprocessing.Queue** | 8/10 | <5ms | Full | None | Low* |
| **File Signaling** | 4/10 | 1-5s | Needs 2 | None | Low |
| **Unix Signals** | 3/10 | <1ms | One-way | None | Low |
| **DBus** | 7/10 | 10-50ms | Full | dbus-daemon | High |

*multiprocessing.Queue requires parent process to create queue before forking - not suitable if scripts start independently.

### Detailed Analysis

#### Option 1: Unix Domain Sockets (RECOMMENDED)

**How it works:**
- upload_code.py creates socket server at `/tmp/loyalfans.sock`
- TUI and monitor connect as clients
- Bidirectional JSON messages over TCP-like stream

**Pros:**
- True bidirectional with confirmation
- Connection-aware (detects disconnects)
- Scales to multiple clients
- No polling needed (blocking recv with select)
- No external dependencies

**Cons:**
- Linux/Mac only (not Windows)
- Socket file needs cleanup on crash
- Requires threading for multiple clients

**Sample architecture:**
```
upload_code.py (server)
    |
    +-- /tmp/loyalfans.sock
         |
         +-- upload_nc.py (client 1)
         +-- monitor.py (client 2)
         +-- external tools (client N)
```

#### Option 2: Redis Message Queue

**How it works:**
- Redis server runs as separate daemon
- Commands pushed to `loyalfans:commands` list
- Status published to `loyalfans:status` channel

**Pros:**
- Professional-grade reliability
- Persistent (survives crashes)
- CLI tools for debugging (`redis-cli`)
- Pub/Sub for broadcasts

**Cons:**
- External service dependency
- Overkill for simple use case
- Requires redis-server running

#### Option 3: SQLite Command Queue

**How it works:**
- Shared SQLite database (`ipc.db`)
- Commands table with `processed` flag
- Status table with key-value pairs

**Pros:**
- Already using SQLite (clips.db)
- ACID transactions prevent corruption
- Queryable history
- Survives crashes

**Cons:**
- Polling still required (~1 second latency)
- Not real-time
- More complex than needed

#### Option 4: Fix Current Shared Memory

**Changes needed:**
1. Initialize `last_read_idx = 0` always (not `write_idx`)
2. Add cross-process locking (file lock or semaphore)
3. Add command acknowledgment mechanism
4. Add sequence gap detection and logging

**Pros:**
- Minimal code changes
- Already implemented (mostly)
- Zero-copy performance

**Cons:**
- Still no connection awareness
- Still no delivery confirmation
- Fundamental design limits

---

## Part 3: Requirements for Any Solution

### Critical Requirements (Must Have)

1. **Non-blocking command check** - Cannot block upload loop
2. **Order preservation** - FIFO command processing
3. **Multi-process support** - Works with independent processes
4. **Graceful degradation** - Falls back if IPC unavailable
5. **Interruptible waits** - Commands can interrupt sleep()

### Important Requirements (Should Have)

6. **Delivery confirmation** - Sender knows command was received
7. **Connection awareness** - Detect if receiver crashed
8. **Bidirectional** - Commands AND status on same channel
9. **Debugging tools** - Inspect queue state externally
10. **Crash recovery** - Persist pending commands

### Command Types to Support

| Command | Parameters | Response Expected |
|---------|------------|-------------------|
| start | batch_size, spread_hours | ack |
| pause | reason | ack + current state |
| resume | - | ack |
| skip | - | ack + skipped video |
| stop | - | ack |
| quit | reason | ack (best effort) |
| status | - | full state dump |

---

## Part 4: Recommendations

### Primary Recommendation: Unix Domain Sockets

**Why:**
- Solves all reliability issues
- True async (no polling)
- Bidirectional with confirmation
- Multiple client support
- No external dependencies

**Migration path:**
1. Implement socket server in upload_code.py (alongside existing)
2. Update monitor.py to use socket client
3. Update TUI to use socket for external commands
4. Keep in-process queue for thread communication
5. Remove shared memory code when stable

### Alternative: Fix Shared Memory

If sockets are too complex, fix the existing implementation:

```python
# shared_commands.py fix
def _init_buffer(self):
    write_idx, read_idx, seq = self._read_header()
    # FIX: Always start from read_idx in header, not write_idx
    self.last_read_idx = read_idx  # Use the ACTUAL read position
```

Plus add file-based locking:
```python
import fcntl
with open("/tmp/loyalfans_commands.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    # ... write to shared memory ...
    fcntl.flock(lock, fcntl.LOCK_UN)
```

### Not Recommended

- **Signals** - Too limited, no data transfer
- **DBus** - Overkill, complex setup
- **File polling** - Too slow, race conditions
- **multiprocessing.Queue** - Requires coordinated startup

---

## Part 5: Implementation Sketch (Unix Sockets)

### Server (upload_code.py)

```python
import socket
import json
import threading
import select

class CommandServer:
    def __init__(self, socket_path="/tmp/loyalfans.sock"):
        self.socket_path = socket_path
        self.sock = None
        self.clients = []
        self.command_queue = queue.Queue()

    def start(self):
        # Cleanup old socket
        try:
            os.unlink(self.socket_path)
        except OSError:
            pass

        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.socket_path)
        self.sock.listen(5)
        self.sock.setblocking(False)

        # Start listener thread
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while True:
            readable, _, _ = select.select([self.sock] + self.clients, [], [], 1.0)
            for s in readable:
                if s is self.sock:
                    conn, _ = self.sock.accept()
                    self.clients.append(conn)
                else:
                    try:
                        data = s.recv(4096)
                        if data:
                            cmd = json.loads(data.decode())
                            self.command_queue.put(cmd)
                            s.sendall(json.dumps({"status": "ok"}).encode())
                        else:
                            self.clients.remove(s)
                            s.close()
                    except:
                        self.clients.remove(s)

    def get_command(self):
        try:
            return self.command_queue.get_nowait()
        except queue.Empty:
            return None

    def broadcast_status(self, status):
        msg = json.dumps(status).encode()
        for client in self.clients[:]:
            try:
                client.sendall(msg)
            except:
                self.clients.remove(client)
```

### Client (monitor.py)

```python
class CommandClient:
    def __init__(self, socket_path="/tmp/loyalfans.sock"):
        self.socket_path = socket_path
        self.sock = None

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.connect(self.socket_path)

    def send_command(self, action, **kwargs):
        cmd = {"action": action, **kwargs}
        self.sock.sendall(json.dumps(cmd).encode())
        response = self.sock.recv(4096)
        return json.loads(response.decode())

    def send_quit(self, reason):
        return self.send_command("quit", reason=reason)
```

---

## Conclusion

The current shared memory implementation has fundamental flaws that cause commands to be silently dropped. The recommended solution is **Unix Domain Sockets** which provides:

- Guaranteed message delivery
- Bidirectional communication
- Connection awareness
- Multiple client support
- No external dependencies

A simpler fix to the shared memory code is possible but won't address all reliability concerns.

---

## Appendix: Files Analyzed

- `upload_code.py` - Main upload automation
- `upload_nc.py` - NotCurses TUI
- `upload_gui.py` - Textual TUI
- `monitor.py` - Watchdog/failure detector
- `shared_commands.py` - Shared memory command queue
- `shared_log.py` - Shared memory log buffer
