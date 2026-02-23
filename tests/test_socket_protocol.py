"""
Tests for socket_protocol.py - Protocol definitions and validation.

TDD Phase: RED - All tests should fail initially (module doesn't exist).
"""
import json
import os
import struct

import pytest


# =============================================================================
# Section 1: Constants Tests
# =============================================================================

class TestProtocolConstants:
    """Tests for protocol constants."""

    def test_socket_path_contains_uid(self):
        """Socket path must be user-specific to prevent cross-user attacks."""
        from socket_protocol import SOCKET_PATH
        assert str(os.getuid()) in SOCKET_PATH

    def test_socket_path_length_valid(self):
        """Unix socket paths must be <= 104 chars."""
        from socket_protocol import SOCKET_PATH
        assert len(SOCKET_PATH) <= 104

    def test_header_size_is_4(self):
        """Length prefix is 4-byte big-endian uint32."""
        from socket_protocol import HEADER_SIZE
        assert HEADER_SIZE == 4

    def test_max_message_size_reasonable(self):
        """8KB is enough for commands, prevents memory attacks."""
        from socket_protocol import MAX_MESSAGE_SIZE
        assert MAX_MESSAGE_SIZE == 8192

    def test_valid_commands_is_frozenset(self):
        """Commands must be immutable to prevent runtime modification."""
        from socket_protocol import VALID_COMMANDS
        assert isinstance(VALID_COMMANDS, frozenset)

    def test_valid_commands_contains_required(self):
        """All required commands must be present."""
        from socket_protocol import VALID_COMMANDS
        required = {"pause", "resume", "skip", "stop", "quit", "status", "start"}
        assert required <= VALID_COMMANDS


# =============================================================================
# Section 2: Wire Format Tests
# =============================================================================

class TestPackMessage:
    """Tests for pack_message function."""

    def test_pack_message_adds_length_prefix(self):
        """Packed message starts with 4-byte big-endian length."""
        from socket_protocol import pack_message, HEADER_SIZE
        data = b"hello"
        packed = pack_message(data)
        assert packed[:4] == struct.pack('>I', 5)
        assert packed[4:] == b"hello"
        assert len(packed) == HEADER_SIZE + 5

    def test_pack_message_empty(self):
        """Empty message has length 0, total size is header only."""
        from socket_protocol import pack_message, HEADER_SIZE
        packed = pack_message(b"")
        assert packed == struct.pack('>I', 0)
        assert len(packed) == HEADER_SIZE

    def test_pack_message_at_max_boundary(self):
        """Message exactly at MAX_MESSAGE_SIZE should succeed."""
        from socket_protocol import pack_message, HEADER_SIZE, MAX_MESSAGE_SIZE
        data = b"x" * MAX_MESSAGE_SIZE
        packed = pack_message(data)
        assert len(packed) == HEADER_SIZE + MAX_MESSAGE_SIZE

    def test_pack_message_rejects_oversized(self):
        """Messages > MAX_MESSAGE_SIZE must raise ValueError."""
        from socket_protocol import pack_message, MAX_MESSAGE_SIZE
        data = b"x" * (MAX_MESSAGE_SIZE + 1)
        with pytest.raises(ValueError, match="too large"):
            pack_message(data)


class TestUnpackHeader:
    """Tests for unpack_header function."""

    def test_unpack_header_valid(self):
        """Valid 4-byte header returns correct length."""
        from socket_protocol import unpack_header
        header = struct.pack('>I', 100)
        assert unpack_header(header) == 100

    def test_unpack_header_zero_length(self):
        """Zero length is valid (empty message)."""
        from socket_protocol import unpack_header
        header = struct.pack('>I', 0)
        assert unpack_header(header) == 0

    def test_unpack_header_max_length_valid(self):
        """Exactly MAX_MESSAGE_SIZE is valid."""
        from socket_protocol import unpack_header, MAX_MESSAGE_SIZE
        header = struct.pack('>I', MAX_MESSAGE_SIZE)
        assert unpack_header(header) == MAX_MESSAGE_SIZE

    def test_unpack_header_wrong_size_short(self):
        """Header < 4 bytes raises ValueError."""
        from socket_protocol import unpack_header
        with pytest.raises(ValueError, match="must be 4 bytes"):
            unpack_header(b"abc")

    def test_unpack_header_wrong_size_long(self):
        """Header > 4 bytes raises ValueError."""
        from socket_protocol import unpack_header
        with pytest.raises(ValueError, match="must be 4 bytes"):
            unpack_header(b"abcde")

    def test_unpack_header_oversized_length(self):
        """Length > MAX_MESSAGE_SIZE raises ValueError."""
        from socket_protocol import unpack_header, MAX_MESSAGE_SIZE
        header = struct.pack('>I', MAX_MESSAGE_SIZE + 1)
        with pytest.raises(ValueError, match="exceeds max"):
            unpack_header(header)


# =============================================================================
# Section 3: Command Dataclass Tests
# =============================================================================

class TestCommandValidation:
    """Tests for Command validation - focus on BEHAVIOR."""

    def test_command_requires_command_field(self):
        """Command without 'command' field raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="required"):
            Command.from_json(b'{"args": {}}')

    def test_command_rejects_unknown_command(self):
        """Unknown command raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="unknown command"):
            Command.from_json(b'{"command": "hack"}')

    def test_command_normalizes_case(self):
        """Commands are normalized to lowercase."""
        from socket_protocol import Command
        cmd = Command.from_json(b'{"command": "PAUSE"}')
        assert cmd.command == "pause"

    def test_command_rejects_non_ascii(self):
        """Non-ASCII commands rejected (Unicode attack prevention)."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="ASCII"):
            Command.from_json(b'{"command": "p\xc3\xa1use"}')

    def test_command_rejects_empty_string(self):
        """Empty command string rejected."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="required"):
            Command.from_json(b'{"command": ""}')

    def test_command_args_default_empty(self):
        """Missing args defaults to empty dict."""
        from socket_protocol import Command
        cmd = Command.from_json(b'{"command": "pause"}')
        assert cmd.args == {}

    def test_command_args_null_becomes_empty(self):
        """Explicit null args treated as empty dict."""
        from socket_protocol import Command
        cmd = Command.from_json(b'{"command": "pause", "args": null}')
        assert cmd.args == {}

    def test_command_request_id_is_full_uuid(self):
        """Request ID must be full UUID (36 chars), not truncated."""
        from socket_protocol import Command
        cmd = Command(command="pause")
        assert len(cmd.request_id) == 36
        assert "-" in cmd.request_id

    def test_command_accepts_2_level_nested_args(self):
        """Args nested exactly 2 levels are allowed."""
        from socket_protocol import Command
        two_deep = {"a": {"b": "ok"}}
        cmd = Command(command="pause", args=two_deep)
        assert cmd.args == two_deep

    def test_command_rejects_3_level_nested_args(self):
        """Args nested exactly 3 levels raise ValidationError."""
        from socket_protocol import Command, ValidationError
        three_deep = {"a": {"b": {"c": "too deep"}}}
        with pytest.raises(ValidationError, match="nested too deep"):
            Command(command="pause", args=three_deep)

    def test_command_rejects_huge_string_in_args(self):
        """String > 1000 chars in args raises ValidationError."""
        from socket_protocol import Command, ValidationError
        huge = {"reason": "x" * 1001}
        with pytest.raises(ValidationError, match="string too long"):
            Command(command="pause", args=huge)


class TestCommandJsonParsing:
    """Tests for Command JSON parsing edge cases."""

    def test_command_rejects_json_string(self):
        """JSON that's just a string raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError):
            Command.from_json(b'"just a string"')

    def test_command_rejects_json_array(self):
        """JSON array raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError):
            Command.from_json(b'[1, 2, 3]')

    def test_command_rejects_wrong_type_command(self):
        """Non-string command field raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError):
            Command.from_json(b'{"command": 123}')

    def test_command_rejects_wrong_type_args(self):
        """Non-dict args field raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError):
            Command.from_json(b'{"command": "pause", "args": "not a dict"}')

    def test_command_from_json_truncated(self):
        """Truncated JSON raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="invalid JSON"):
            Command.from_json(b'{"command": "pause"')

    def test_command_from_json_invalid_utf8(self):
        """Invalid UTF-8 raises ValidationError."""
        from socket_protocol import Command, ValidationError
        with pytest.raises(ValidationError, match="UTF-8"):
            Command.from_json(b'\xff\xfe')


# =============================================================================
# Section 4: Response Dataclass Tests
# =============================================================================

class TestResponse:
    """Tests for Response class."""

    def test_response_ok_creates_success(self):
        """Response.ok() creates successful response."""
        from socket_protocol import Response
        resp = Response.ok("req-123", "Done", {"key": "value"})
        assert resp.success is True
        assert resp.request_id == "req-123"
        assert resp.message == "Done"
        assert resp.data == {"key": "value"}

    def test_response_error_creates_failure(self):
        """Response.error() creates failure response."""
        from socket_protocol import Response
        resp = Response.error("req-123", "Something failed")
        assert resp.success is False
        assert resp.error == "Something failed"

    def test_response_to_json_serializes(self):
        """to_json() produces valid JSON bytes."""
        from socket_protocol import Response
        resp = Response.ok("req-123", "OK")
        data = resp.to_json()
        parsed = json.loads(data)
        assert parsed["success"] is True
        assert parsed["request_id"] == "req-123"

    def test_response_to_json_handles_datetime(self):
        """to_json() handles datetime via default=str."""
        from datetime import datetime
        from socket_protocol import Response
        dt = datetime(2026, 1, 6, 12, 34, 56)
        resp = Response.ok("req-123", "OK", {"time": dt})
        data = resp.to_json()
        parsed = json.loads(data)
        assert "2026-01-06" in parsed["data"]["time"]

    def test_response_to_json_circular_reference(self):
        """to_json() fails cleanly on circular references (not infinite loop)."""
        from socket_protocol import Response
        data = {}
        data["self"] = data  # Circular
        resp = Response.ok("req-123", "OK", data)
        with pytest.raises((ValueError, TypeError)):
            resp.to_json()


# =============================================================================
# Section 5: Result Dataclass Tests
# =============================================================================

class TestResult:
    """Tests for Result class (client-side response wrapper)."""

    def test_result_from_response_success(self):
        """from_response() parses successful response."""
        from socket_protocol import Result, ResultStatus
        data = b'{"success": true, "request_id": "req-123", "message": "OK", "data": {}, "error": null}'
        result = Result.from_response(data, expected_request_id="req-123")
        assert result.success is True
        assert result.status == ResultStatus.SUCCESS

    def test_result_from_response_failure(self):
        """from_response() parses failure response."""
        from socket_protocol import Result, ResultStatus
        data = b'{"success": false, "request_id": "req-123", "message": "", "data": {}, "error": "Failed"}'
        result = Result.from_response(data)
        assert result.success is False
        assert result.status == ResultStatus.ERROR

    def test_result_from_response_request_id_mismatch(self):
        """Mismatched request_id returns validation error."""
        from socket_protocol import Result, ResultStatus
        data = b'{"success": true, "request_id": "wrong-id", "message": "OK", "data": {}, "error": null}'
        result = Result.from_response(data, expected_request_id="req-123")
        assert result.success is False
        assert result.status == ResultStatus.VALIDATION_ERROR
        assert "mismatch" in result.error.lower()

    def test_result_from_response_invalid_json(self):
        """Invalid JSON returns validation error."""
        from socket_protocol import Result, ResultStatus
        result = Result.from_response(b"not json")
        assert result.success is False
        assert result.status == ResultStatus.VALIDATION_ERROR

    def test_result_ignores_extra_fields(self):
        """Result parsing ignores unknown fields for forward compatibility."""
        from socket_protocol import Result
        data = b'{"success": true, "request_id": "req-123", "message": "OK", "data": {}, "error": null, "future_field": "ignored"}'
        result = Result.from_response(data)
        assert result.success is True

    def test_result_connection_error_factory(self):
        """connection_error() creates proper result."""
        from socket_protocol import Result, ResultStatus
        result = Result.connection_error("Server down")
        assert result.success is False
        assert result.status == ResultStatus.CONNECTION_ERROR
        assert result.is_connection_error is True

    def test_result_timeout_error_factory(self):
        """timeout_error() creates proper result."""
        from socket_protocol import Result, ResultStatus
        result = Result.timeout_error("response")
        assert result.success is False
        assert result.status == ResultStatus.TIMEOUT
        assert result.is_timeout is True


# =============================================================================
# Section 6: StatusData Dataclass Tests
# =============================================================================

class TestStatusData:
    """Tests for StatusData class."""

    def test_status_data_defaults(self):
        """StatusData has sensible defaults."""
        from socket_protocol import StatusData
        status = StatusData()
        assert status.state == "idle"
        assert status.browser_launched is False
        assert status.is_paused is False
        assert status.current_video is None

    def test_status_data_to_dict(self):
        """to_dict() returns complete dictionary."""
        from socket_protocol import StatusData
        status = StatusData(state="running", current_video="test.mp4")
        d = status.to_dict()
        assert d["state"] == "running"
        assert d["current_video"] == "test.mp4"
        assert "browser_launched" in d
        assert "is_paused" in d
