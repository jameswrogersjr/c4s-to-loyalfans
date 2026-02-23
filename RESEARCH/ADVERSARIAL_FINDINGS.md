# Adversarial Review Findings - Unix Domain Socket IPC

**Generated:** 2026-01-06
**Reviewed By:** 6 Independent Adversarial Agents
**Status:** CRITICAL ISSUES FOUND - Plan Requires Major Revision

---

## Executive Summary

The original implementation plan contained **11 CRITICAL** and **23 HIGH** severity vulnerabilities across protocol design, server implementation, client implementation, integration, error handling, and security domains.

**Verdict:** The original plan would have resulted in:
- File descriptor leaks crashing the process
- Denial of service via connection exhaustion
- Any local user able to control uploads (security)
- Race conditions causing lost commands
- Silent failures masking errors

---

## Critical Issues (Must Fix)

| # | Component | Issue | Impact |
|---|-----------|-------|--------|
| 1 | Client | Socket not closed on exception | FD leak → crash after ~1000 errors |
| 2 | Server | Unbounded client connections | DoS via connection exhaustion |
| 3 | Server | Buffer not cleared on invalid length | Infinite loop, memory growth |
| 4 | Server | select() with closed socket race | Data sent to wrong client |
| 5 | Protocol | Request ID truncated to 8 chars | Response delivered to wrong request |
| 6 | Integration | TUI updates state AND sends command | Race condition, state desync |
| 7 | Integration | status_data undefined on exception | NameError crash |
| 8 | Security | World-writable socket (0o666) | Any user can control process |
| 9 | Error | Partial message corrupts buffer | Connection becomes unusable |
| 10 | Protocol | No required field validation | Malformed commands accepted |
| 11 | Integration | Commands lost in manual_login() | quit/pause commands ignored |

---

## High Severity Issues (Should Fix)

| # | Component | Issue |
|---|-----------|-------|
| 1 | Server | Unbounded recv_buffer growth |
| 2 | Server | Unbounded send_buffer growth |
| 3 | Server | No idle client timeout (Slowloris) |
| 4 | Server | Connect storm DoS |
| 5 | Server | Symlink attack on socket path |
| 6 | Server | Blocking status_provider blocks Playwright |
| 7 | Client | TOCTOU race in exists() check |
| 8 | Client | is_server_running() only checks file existence |
| 9 | Client | Cannot distinguish error types |
| 10 | Protocol | Unicode normalization attack |
| 11 | Protocol | Nested JSON structure attack |
| 12 | Protocol | No request ID verification |
| 13 | Protocol | Empty command accepted |
| 14 | Protocol | Null values in args not handled |
| 15 | Protocol | No backward compatibility |
| 16 | Integration | Command priority race (socket vs shared memory) |
| 17 | Integration | Commands lost during Playwright waits |
| 18 | Error | Bare Exception catches everywhere |
| 19 | Error | Status provider errors return empty success |
| 20 | Error | Errors logged at DEBUG level |
| 21 | Security | No authentication mechanism |
| 22 | Security | FD exhaustion attack |
| 23 | Security | Memory exhaustion attack |

---

## Hardening Requirements

### Protocol Hardening
1. Use full UUID (not truncated)
2. Add required field validation
3. Restrict args to simple types (no deep nesting)
4. Add ASCII-only command validation
5. Verify request_id in response

### Server Hardening
1. MAX_CLIENTS limit (10)
2. MAX_RECV_BUFFER limit (16KB)
3. MAX_SEND_BUFFER limit (64KB)
4. Idle connection timeout (30s)
5. Rate limiting on accept (10/second)
6. Socket permissions 0o600 (owner only)
7. Check for symlink before unlink
8. Validate FDs before select()
9. Clear buffer on invalid message
10. Wrap status_provider in timeout warning

### Client Hardening
1. Use `finally` block to always close socket
2. Separate connect vs operation timeouts
3. Verify response request_id matches
4. Check server connectivity, not just file existence
5. Explicit exception types with clear messages

### Integration Hardening
1. TUI should NOT update local state when using socket
2. Initialize status_data before try block
3. Handle all commands in manual_login(), not just start/quit
4. Clear shared memory when socket processes command
5. Log with request correlation IDs

### Error Handling Hardening
1. Specific exception types, not bare Exception
2. Log errors at WARNING/ERROR, not DEBUG
3. Include context in error messages
4. Add command/response counters for monitoring

---

## Implementation Decision: Simplified Approach

Given the complexity and risks identified, the hardened implementation will:

1. **Keep it simple** - Avoid over-engineering while fixing critical issues
2. **Defense in depth** - Multiple layers of protection
3. **Fail safely** - Errors should disconnect, not corrupt state
4. **Log everything** - Full context for debugging
5. **Test thoroughly** - Cover adversarial cases

---

## Files to Create

1. `socket_protocol.py` - Hardened protocol with validation
2. `socket_server.py` - Hardened server with all protections
3. `socket_client.py` - Hardened client with proper cleanup

---

*This document synthesizes findings from 6 independent adversarial review agents.*
