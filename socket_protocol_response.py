"""
Socket protocol response types for Unix Domain Socket IPC.

This module implements:
- ResultStatus: Enum for result status codes
- Response: Server response dataclass
- Result: Client-side response wrapper
- StatusData: Upload status information
"""
import json
from dataclasses import dataclass, field, asdict
from enum import Enum
from typing import Dict, Optional, Any


class ResultStatus(Enum):
    """Status codes for Result objects."""
    SUCCESS = "success"
    ERROR = "error"
    TIMEOUT = "timeout"
    CONNECTION_ERROR = "connection_error"
    VALIDATION_ERROR = "validation_error"


@dataclass
class Response:
    """Server response to a command."""
    success: bool
    request_id: str
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_json(self) -> bytes:
        """Serialize response to JSON bytes.

        Uses default=str to handle datetime objects.
        Raises ValueError/TypeError on circular references.
        """
        return json.dumps({
            "success": self.success,
            "request_id": self.request_id,
            "message": self.message,
            "data": self.data,
            "error": self.error
        }, default=str).encode('utf-8')

    @classmethod
    def ok(cls, request_id: str, message: str, data: Optional[Dict[str, Any]] = None) -> "Response":
        """Create a successful response."""
        return cls(
            success=True,
            request_id=request_id,
            message=message,
            data=data if data is not None else {}
        )

    @classmethod
    def error(cls, request_id: str, error: str, message: str = "") -> "Response":
        """Create a failure response."""
        return cls(
            success=False,
            request_id=request_id,
            message=message,
            error=error
        )


@dataclass
class Result:
    """Client-side wrapper for server responses."""
    status: ResultStatus
    success: bool
    request_id: Optional[str] = None
    message: str = ""
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    @classmethod
    def from_response(cls, data: bytes, expected_request_id: Optional[str] = None) -> "Result":
        """Parse response bytes and validate.

        Args:
            data: JSON bytes from server
            expected_request_id: If provided, validate request_id matches

        Returns:
            Result object with appropriate status
        """
        try:
            parsed = json.loads(data.decode('utf-8'))
        except (json.JSONDecodeError, UnicodeDecodeError) as e:
            return cls(
                status=ResultStatus.VALIDATION_ERROR,
                success=False,
                error=f"Invalid JSON: {e}"
            )

        # Extract fields from parsed response
        success = parsed.get("success", False)
        request_id = parsed.get("request_id")
        message = parsed.get("message", "")
        response_data = parsed.get("data", {})
        error = parsed.get("error")

        # Check for request_id mismatch
        if expected_request_id is not None and request_id != expected_request_id:
            return cls(
                status=ResultStatus.VALIDATION_ERROR,
                success=False,
                request_id=request_id,
                message=message,
                data=response_data,
                error=f"Request ID mismatch: expected {expected_request_id}, got {request_id}"
            )

        # Determine status based on success field
        if success:
            status = ResultStatus.SUCCESS
        else:
            status = ResultStatus.ERROR

        return cls(
            status=status,
            success=success,
            request_id=request_id,
            message=message,
            data=response_data,
            error=error
        )

    @classmethod
    def connection_error(cls, error: str) -> "Result":
        """Create a connection error result."""
        return cls(
            status=ResultStatus.CONNECTION_ERROR,
            success=False,
            error=error
        )

    @classmethod
    def timeout_error(cls, phase: str) -> "Result":
        """Create a timeout error result."""
        return cls(
            status=ResultStatus.TIMEOUT,
            success=False,
            error=f"Timeout during {phase}"
        )

    @property
    def is_connection_error(self) -> bool:
        """Check if this is a connection error."""
        return self.status == ResultStatus.CONNECTION_ERROR

    @property
    def is_timeout(self) -> bool:
        """Check if this is a timeout error."""
        return self.status == ResultStatus.TIMEOUT


@dataclass
class StatusData:
    """Upload status information."""
    state: str = "idle"
    browser_launched: bool = False
    upload_started: bool = False
    is_paused: bool = False
    is_waiting: bool = False
    current_video: Optional[str] = None
    current_id: Optional[int] = None
    total_videos: int = 0
    processed_count: int = 0
    success_count: int = 0
    failure_count: int = 0
    batch_size: int = 10
    spread_hours: float = 0.0
    waiting_until: Optional[str] = None  # ISO format datetime string for next upload
    batch_start_time: Optional[str] = None  # ISO format datetime string

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary."""
        return asdict(self)
