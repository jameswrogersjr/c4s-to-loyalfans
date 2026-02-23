"""
Socket Client - Unix Domain Socket client for upload control.

This module provides a client for sending control commands to the
upload automation process via Unix Domain Sockets.
"""
import os
import socket
import struct
from pathlib import Path
from typing import Any, Dict, Optional

from socket_protocol import (
    Command,
    Result,
    SOCKET_PATH,
    HEADER_SIZE,
    MAX_MESSAGE_SIZE,
    pack_message,
)


# =============================================================================
# Default Configuration
# =============================================================================

DEFAULT_CONNECT_TIMEOUT = 2.0
DEFAULT_OPERATION_TIMEOUT = 10.0


# =============================================================================
# UploadControlClient Class
# =============================================================================

class UploadControlClient:
    """
    Client for controlling the upload automation via Unix Domain Sockets.

    This client is designed for one-shot operations: each command creates
    a new connection, sends the command, waits for response, and closes.
    This ensures clean resource management and simple error handling.
    """

    def __init__(
        self,
        socket_path: Optional[str] = None,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT,
        operation_timeout: float = DEFAULT_OPERATION_TIMEOUT,
    ):
        """
        Initialize the client.

        Args:
            socket_path: Path to Unix domain socket. Defaults to SOCKET_PATH.
            connect_timeout: Timeout in seconds for establishing connection.
            operation_timeout: Timeout in seconds for command+response cycle.

        Raises:
            ValueError: If timeouts are not positive numbers.
        """
        if connect_timeout <= 0:
            raise ValueError("connect_timeout must be positive")
        if operation_timeout <= 0:
            raise ValueError("operation_timeout must be positive")

        self._socket_path = socket_path if socket_path is not None else SOCKET_PATH
        self._connect_timeout = connect_timeout
        self._operation_timeout = operation_timeout

    @property
    def socket_path(self) -> str:
        """Return the socket path."""
        return self._socket_path

    @property
    def connect_timeout(self) -> float:
        """Return the connect timeout."""
        return self._connect_timeout

    @property
    def operation_timeout(self) -> float:
        """Return the operation timeout."""
        return self._operation_timeout

    # =========================================================================
    # Public Command Methods
    # =========================================================================

    def pause(self, reason: Optional[str] = None) -> Result:
        """
        Pause the upload automation.

        Args:
            reason: Optional reason for pausing.

        Returns:
            Result indicating success or failure.
        """
        args = {}
        if reason is not None:
            args["reason"] = reason
        return self._send_command("pause", args)

    def resume(self) -> Result:
        """
        Resume the upload automation.

        Returns:
            Result indicating success or failure.
        """
        return self._send_command("resume")

    def skip(self) -> Result:
        """
        Skip the current video.

        Returns:
            Result indicating success or failure.
        """
        return self._send_command("skip")

    def stop(self) -> Result:
        """
        Stop the current batch (finish current video then stop).

        Returns:
            Result indicating success or failure.
        """
        return self._send_command("stop")

    def quit(self) -> Result:
        """
        Quit the automation entirely.

        Returns:
            Result indicating success or failure.
        """
        return self._send_command("quit")

    def start(
        self,
        batch_size: Optional[int] = None,
        spread_hours: Optional[float] = None,
    ) -> Result:
        """
        Start or restart the automation.

        Args:
            batch_size: Number of videos to process in this batch.
            spread_hours: Hours to spread uploads over.

        Returns:
            Result indicating success or failure.
        """
        args = {}
        if batch_size is not None:
            args["batch_size"] = batch_size
        if spread_hours is not None:
            args["spread_hours"] = spread_hours
        return self._send_command("start", args)

    def get_status(self) -> Result:
        """
        Get current status from the server.

        Returns:
            Result with status data on success.
        """
        return self._send_command("status")

    def is_server_running(self, verify: bool = False) -> bool:
        """
        Check if the server is running.

        Args:
            verify: If True, actually try to connect. If False, just check
                    if the socket file exists.

        Returns:
            True if server appears to be running, False otherwise.
        """
        # Fast check: just see if socket file exists
        if not Path(self._socket_path).exists():
            return False

        if not verify:
            return True

        # Full verification: try to connect
        sock = None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(0.5)  # Quick check
            sock.connect(self._socket_path)
            return True
        except (OSError, socket.error):
            return False
        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    # =========================================================================
    # Internal Methods
    # =========================================================================

    def _send_command(
        self,
        command: str,
        args: Optional[Dict[str, Any]] = None,
    ) -> Result:
        """
        Send a command and wait for response.

        This method handles the entire command lifecycle:
        1. Create socket
        2. Connect with timeout
        3. Send command
        4. Wait for response with timeout
        5. Parse response
        6. Close socket

        Args:
            command: The command name.
            args: Optional command arguments.

        Returns:
            Result indicating success or failure.
        """
        args = args or {}
        sock = None

        try:
            # Create command
            cmd = Command(command=command, args=args)
            request_id = cmd.request_id

            # Create socket
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)

            # Connect with timeout
            sock.settimeout(self._connect_timeout)
            try:
                sock.connect(self._socket_path)
            except FileNotFoundError:
                return Result.connection_error(f"Socket not found: {self._socket_path}")
            except ConnectionRefusedError:
                return Result.connection_error("Connection refused - server not running?")
            except socket.timeout:
                return Result.connection_error("Connection timed out")
            except OSError as e:
                return Result.connection_error(f"Connection failed: {e}")

            # Send command
            try:
                message = pack_message(cmd.to_json())
                sock.sendall(message)
            except socket.error as e:
                return Result.connection_error(f"Send failed: {e}")

            # Receive response with operation timeout
            sock.settimeout(self._operation_timeout)
            try:
                response_data = self._recv_message(sock)
                if response_data is None:
                    return Result.timeout_error("response")
                if response_data == b"":
                    return Result.connection_error("Server closed connection")
            except socket.timeout:
                return Result.timeout_error("response")
            except socket.error as e:
                return Result.connection_error(f"Receive failed: {e}")

            # Parse response
            return Result.from_response(response_data, expected_request_id=request_id)

        except Exception as e:
            return Result.connection_error(f"Unexpected error: {e}")

        finally:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass

    def _recv_message(self, sock: socket.socket) -> Optional[bytes]:
        """
        Receive a length-prefixed message from socket.

        Args:
            sock: Connected socket with timeout already set.

        Returns:
            Message bytes, empty bytes on EOF, or None on timeout/error.
        """
        # Read header
        header = self._recv_exact(sock, HEADER_SIZE)
        if header is None:
            return None
        if len(header) == 0:
            return b""
        if len(header) < HEADER_SIZE:
            return None

        # Parse length
        try:
            length = struct.unpack('>I', header)[0]
        except struct.error:
            return None  # Malformed header
        if length > MAX_MESSAGE_SIZE:
            return None

        if length == 0:
            return b""

        # Read body
        body = self._recv_exact(sock, length)
        if body is None or len(body) < length:
            return None

        return body

    def _recv_exact(self, sock: socket.socket, num_bytes: int) -> Optional[bytes]:
        """
        Receive exactly num_bytes from socket.

        Args:
            sock: Socket to receive from.
            num_bytes: Number of bytes to receive.

        Returns:
            Received bytes, or None on timeout, or empty on EOF.
        """
        data = b""
        while len(data) < num_bytes:
            try:
                chunk = sock.recv(num_bytes - len(data))
                if not chunk:
                    # EOF - return what we have (may be partial)
                    return data if data else b""
                data += chunk
            except socket.timeout:
                return None
            except socket.error:
                return None
        return data
