"""
Socket Protocol - Unix Domain Socket IPC protocol definitions.

This module provides the wire format and constants for communicating
between the upload automation process and external control clients.
"""
import os
import struct


# =============================================================================
# Protocol Constants
# =============================================================================

# Socket path includes UID to prevent cross-user attacks
SOCKET_PATH = f"/tmp/loyalfans_upload_{os.getuid()}.sock"

# Length prefix is 4-byte big-endian uint32
HEADER_SIZE = 4

# 8KB is enough for commands, prevents memory attacks
MAX_MESSAGE_SIZE = 8192

# Valid commands (immutable to prevent runtime modification)
VALID_COMMANDS = frozenset({
    "pause",
    "resume",
    "skip",
    "stop",
    "quit",
    "status",
    "start",
})


# =============================================================================
# Wire Format Functions
# =============================================================================

def pack_message(data: bytes) -> bytes:
    """
    Pack a message with a 4-byte big-endian length prefix.

    Args:
        data: The message payload as bytes.

    Returns:
        The packed message with length header prepended.

    Raises:
        ValueError: If message exceeds MAX_MESSAGE_SIZE.
    """
    if len(data) > MAX_MESSAGE_SIZE:
        raise ValueError(f"Message too large: {len(data)} bytes (max {MAX_MESSAGE_SIZE})")

    header = struct.pack('>I', len(data))
    return header + data


def unpack_header(data: bytes) -> int:
    """
    Extract message length from a 4-byte big-endian header.

    Args:
        data: Exactly 4 bytes of header data.

    Returns:
        The message length as an integer.

    Raises:
        ValueError: If header is not exactly 4 bytes, malformed, or length exceeds max.
    """
    if len(data) != HEADER_SIZE:
        raise ValueError(f"Header must be 4 bytes, got {len(data)}")

    try:
        length = struct.unpack('>I', data)[0]
    except struct.error as e:
        raise ValueError(f"Malformed header: {e}")

    if length > MAX_MESSAGE_SIZE:
        raise ValueError(f"Message length {length} exceeds max {MAX_MESSAGE_SIZE}")

    return length


# =============================================================================
# Command Types (from socket_protocol_command.py)
# =============================================================================
from socket_protocol_command import Command, ValidationError

# =============================================================================
# Response Types (from socket_protocol_response.py)
# =============================================================================
from socket_protocol_response import Response, Result, ResultStatus, StatusData
