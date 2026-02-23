"""
Command dataclass and ValidationError for socket_protocol.py.

This module implements the Command dataclass for Unix Domain Socket IPC,
including validation, JSON parsing, and security measures.
"""

import json
import uuid
from dataclasses import dataclass, field
from typing import Any, Dict


# Valid commands - must be a frozenset for immutability
VALID_COMMANDS = frozenset({"pause", "resume", "skip", "stop", "quit", "status", "start"})

# Validation constants
MAX_NESTING_DEPTH = 2
MAX_STRING_LENGTH = 1000


class ValidationError(ValueError):
    """Raised when command validation fails."""
    pass


def _validate_args(args: Dict[str, Any], current_depth: int = 1) -> None:
    """
    Validate args dictionary for nesting depth and string length.

    Args:
        args: Dictionary to validate
        current_depth: Current nesting level (1 = top level of args)

    Raises:
        ValidationError: If nesting too deep or string too long
    """
    for key, value in args.items():
        # Check string length for keys
        if isinstance(key, str) and len(key) > MAX_STRING_LENGTH:
            raise ValidationError(f"string too long: key exceeds {MAX_STRING_LENGTH} chars")

        # Check values
        if isinstance(value, str):
            if len(value) > MAX_STRING_LENGTH:
                raise ValidationError(f"string too long: value exceeds {MAX_STRING_LENGTH} chars")
        elif isinstance(value, dict):
            # Check nesting depth - if we're at depth 2 and find another dict, that's depth 3
            if current_depth >= MAX_NESTING_DEPTH:
                raise ValidationError(f"nested too deep: max depth is {MAX_NESTING_DEPTH}")
            # Recurse into nested dict
            _validate_args(value, current_depth + 1)
        elif isinstance(value, (list, tuple)):
            # Check items in sequences
            for item in value:
                if isinstance(item, str) and len(item) > MAX_STRING_LENGTH:
                    raise ValidationError(f"string too long: value exceeds {MAX_STRING_LENGTH} chars")
                elif isinstance(item, dict):
                    if current_depth >= MAX_NESTING_DEPTH:
                        raise ValidationError(f"nested too deep: max depth is {MAX_NESTING_DEPTH}")
                    _validate_args(item, current_depth + 1)


def _generate_request_id() -> str:
    """Generate a full UUID (36 chars) for request identification."""
    return str(uuid.uuid4())


@dataclass
class Command:
    """
    Represents a command sent over the Unix Domain Socket.

    Attributes:
        command: The command name (lowercase, must be in VALID_COMMANDS)
        args: Optional arguments dictionary (max 2 levels deep)
        request_id: Unique identifier for request/response matching (full UUID)
    """
    command: str
    args: Dict[str, Any] = field(default_factory=dict)
    request_id: str = field(default_factory=_generate_request_id)

    def __post_init__(self) -> None:
        """Validate command after initialization."""
        # Validate command is not empty
        if not self.command:
            raise ValidationError("command field is required")

        # Validate command is ASCII only
        try:
            self.command.encode('ascii')
        except UnicodeEncodeError:
            raise ValidationError("command must be ASCII only")

        # Normalize to lowercase
        self.command = self.command.lower()

        # Validate command is known
        if self.command not in VALID_COMMANDS:
            raise ValidationError(f"unknown command: {self.command}")

        # Handle null args (convert to empty dict)
        if self.args is None:
            object.__setattr__(self, 'args', {})

        # Validate args structure
        if self.args:
            _validate_args(self.args)

    @classmethod
    def from_json(cls, data: bytes) -> "Command":
        """
        Parse a Command from JSON bytes.

        Args:
            data: Raw JSON bytes to parse

        Returns:
            Validated Command instance

        Raises:
            ValidationError: If JSON is invalid, wrong type, or command validation fails
        """
        # Decode UTF-8
        try:
            text = data.decode('utf-8')
        except UnicodeDecodeError:
            raise ValidationError("invalid UTF-8 encoding")

        # Parse JSON
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            raise ValidationError("invalid JSON")

        # Validate it's an object (dict)
        if not isinstance(parsed, dict):
            raise ValidationError("JSON must be an object")

        # Extract and validate command field
        if 'command' not in parsed:
            raise ValidationError("command field is required")

        command = parsed.get('command')
        if not isinstance(command, str):
            raise ValidationError("command must be a string")

        # Extract args (default to empty dict, handle null)
        args = parsed.get('args')
        if args is None:
            args = {}
        elif not isinstance(args, dict):
            raise ValidationError("args must be an object")

        # Extract request_id if provided
        request_id = parsed.get('request_id')
        if request_id is not None:
            return cls(command=command, args=args, request_id=request_id)
        else:
            return cls(command=command, args=args)

    def to_json(self) -> bytes:
        """
        Serialize the Command to JSON bytes.

        Returns:
            JSON-encoded bytes representing the command.
        """
        data = {
            "command": self.command,
            "args": self.args,
            "request_id": self.request_id,
        }
        return json.dumps(data).encode('utf-8')
