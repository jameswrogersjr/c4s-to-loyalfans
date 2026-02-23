"""
Socket Server - Unix Domain Socket server for upload control IPC.

This module implements the server side of the Unix Domain Socket IPC
for controlling the upload automation process.
"""
import errno
import os
import select
import socket
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Any

from socket_protocol import (
    Command,
    Response,
    ValidationError,
    SOCKET_PATH,
    pack_message,
    unpack_header,
    HEADER_SIZE,
    MAX_MESSAGE_SIZE,
)


# =============================================================================
# Constants
# =============================================================================

MAX_RECV_BUFFER = 16384
MAX_SEND_BUFFER = 65536
IDLE_TIMEOUT = 30.0

# Server limits
MAX_CLIENTS = 10
ACCEPT_RATE_LIMIT = 10
ACCEPT_RATE_WINDOW = 1.0

# Action commands that return to the caller (not handled internally)
ACTION_COMMANDS = frozenset({"pause", "resume", "skip", "stop", "quit", "start"})


# =============================================================================
# ClientConnection Class
# =============================================================================

class ClientConnection:
    """
    Manages a single client connection with non-blocking I/O.

    Handles message framing, buffering, and connection state tracking
    for a Unix domain socket client.
    """

    def __init__(self, sock, client_id: int):
        """
        Initialize a client connection.

        Args:
            sock: The socket object for this connection.
            client_id: Unique identifier for this client.
        """
        self.sock = sock
        self.client_id = client_id

        # Set socket to non-blocking mode
        self.sock.setblocking(False)

        # Initialize buffers
        self.recv_buffer = b""
        self.send_buffer = b""

        # Track connection state
        self.last_activity = time.monotonic()
        self._corrupted = False

    def receive_message(self) -> Optional[bytes]:
        """
        Attempt to receive a complete message from the client.

        Returns:
            - Complete message bytes if a full message is available
            - b"" (empty bytes) if connection closed, corrupted, or protocol error
            - None if message is incomplete (need more data)
        """
        # If connection is marked corrupted, return close signal
        if self._corrupted:
            return b""

        # Try to read more data from socket
        try:
            data = self.sock.recv(4096)
            if data == b"":
                # Connection closed by peer
                return b""
            self.recv_buffer += data
            self.last_activity = time.monotonic()
        except BlockingIOError:
            # No data available right now, that's OK
            pass
        except OSError:
            # Connection error
            return b""

        # Check for buffer overflow attack
        if len(self.recv_buffer) > MAX_RECV_BUFFER:
            self._corrupted = True
            return b""

        # Try to parse a complete message
        # Need at least HEADER_SIZE bytes to read length
        if len(self.recv_buffer) < HEADER_SIZE:
            return None

        # Read message length from header
        try:
            msg_length = unpack_header(self.recv_buffer[:HEADER_SIZE])
        except ValueError:
            # Invalid header (length exceeds MAX_MESSAGE_SIZE)
            self._corrupted = True
            return b""

        # Check if we have the complete message
        total_length = HEADER_SIZE + msg_length
        if len(self.recv_buffer) < total_length:
            return None

        # Extract the message and update buffer
        message = self.recv_buffer[HEADER_SIZE:total_length]
        self.recv_buffer = self.recv_buffer[total_length:]
        self.last_activity = time.monotonic()

        return message

    def queue_response(self, response: Response) -> bool:
        """
        Queue a response to be sent to the client.

        Args:
            response: The Response object to send.

        Returns:
            True if response was queued successfully.
            False if queueing would overflow the send buffer.
        """
        # Serialize the response
        packed = pack_message(response.to_json())

        # Check if adding this would overflow the buffer
        if len(self.send_buffer) + len(packed) > MAX_SEND_BUFFER:
            return False

        self.send_buffer += packed
        return True

    def flush_send(self) -> bool:
        """
        Attempt to send queued data to the client.

        Returns:
            True if no connection error occurred (even if data remains).
            False if there was a connection error.
        """
        if not self.send_buffer:
            return True

        try:
            bytes_sent = self.sock.send(self.send_buffer)
            self.send_buffer = self.send_buffer[bytes_sent:]
            self.last_activity = time.monotonic()
            return True
        except BlockingIOError:
            # Socket buffer full, try again later - not an error
            return True
        except OSError:
            # Connection error
            return False

    def has_pending_send(self) -> bool:
        """
        Check if there is data waiting to be sent.

        Returns:
            True if send_buffer contains data, False otherwise.
        """
        return len(self.send_buffer) > 0

    def is_idle(self, timeout: float = IDLE_TIMEOUT) -> bool:
        """
        Check if the connection has been idle for longer than timeout.

        Args:
            timeout: Idle timeout in seconds.

        Returns:
            True if connection has been idle > timeout seconds.
        """
        return (time.monotonic() - self.last_activity) > timeout

    def close(self):
        """
        Close the connection and clean up resources.
        """
        self.recv_buffer = b""
        self.send_buffer = b""
        try:
            self.sock.close()
        except OSError:
            pass


# =============================================================================
# PollingSocketServer Class
# =============================================================================

class PollingSocketServer:
    """
    Non-blocking Unix Domain Socket server using select() for I/O multiplexing.

    This server is designed to be polled from an event loop, not run in its
    own thread. Call check_once() regularly to process connections and commands.
    """

    def __init__(
        self,
        socket_path: str,
        status_provider: Optional[Callable[[], Any]] = None
    ):
        """
        Initialize the server.

        Args:
            socket_path: Path for the Unix domain socket file
            status_provider: Callable that returns current status (for "status" command)
        """
        self.socket_path = socket_path
        self.status_provider = status_provider

        self._server_socket: Optional[socket.socket] = None
        self._clients: Dict[int, ClientConnection] = {}
        self._next_client_id = 1
        self._running = False

        # Rate limiting for accepts
        self._accept_times: List[float] = []

        # Statistics
        self.stats = {
            'connections_accepted': 0,
            'connections_rejected': 0,
            'connections_closed': 0,
            'commands_received': 0,
        }

    @property
    def is_running(self) -> bool:
        """Check if server is currently running."""
        return self._running

    def start(self) -> bool:
        """
        Start the server.

        Creates the socket, binds, and starts listening.

        Returns:
            True on success, False on any error
        """
        # Idempotent - if already started, just return True
        if self._running:
            return True

        # Validate socket path length (Unix limit is typically 104-108)
        if len(self.socket_path) > 104:
            return False

        # Security check: reject symlinks
        if os.path.islink(self.socket_path):
            return False

        # Handle existing socket file
        if os.path.exists(self.socket_path):
            # Test if socket is in use
            if self._socket_is_active(self.socket_path):
                return False
            else:
                # Stale socket, remove it
                try:
                    os.unlink(self.socket_path)
                except OSError:
                    return False

        # Check parent directory exists
        parent_dir = Path(self.socket_path).parent
        if not parent_dir.exists():
            return False

        try:
            # Create socket
            self._server_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

            # Bind to path
            self._server_socket.bind(self.socket_path)

            # Set permissions to owner-only (0600)
            os.chmod(self.socket_path, 0o600)

            # Start listening
            self._server_socket.listen(5)

            # Set non-blocking
            self._server_socket.setblocking(False)

            self._running = True
            return True

        except OSError:
            self._cleanup_socket()
            return False

    def stop(self, drain_timeout: float = 1.0) -> None:
        """
        Stop the server.

        Closes all client connections and removes the socket file.

        Args:
            drain_timeout: Time to wait for pending sends (currently unused)
        """
        if not self._running:
            return

        self._running = False

        # Close all client connections
        for client in list(self._clients.values()):
            client.close()
            self.stats['connections_closed'] += 1
        self._clients.clear()

        # Close and cleanup server socket
        self._cleanup_socket()

    def check_once(self) -> Optional[Dict]:
        """
        Poll for connections and commands (non-blocking).

        Returns:
            - Dict with action info if an action command received
            - None if no action command (status handled internally, or no command)
        """
        if not self._running or self._server_socket is None:
            return None

        # Build lists for select
        read_list = [self._server_socket]
        write_list = []

        for client in self._clients.values():
            read_list.append(client.sock)
            if client.has_pending_send():
                write_list.append(client.sock)

        # Non-blocking select with timeout=0
        try:
            readable, writable, _ = select.select(read_list, write_list, [], 0)
        except OSError as e:
            if e.errno == errno.EINTR:
                # Interrupted by signal, retry
                try:
                    readable, writable, _ = select.select(read_list, write_list, [], 0)
                except OSError:
                    return None
            else:
                return None

        # Handle new connections
        # Always try to accept - even if select didn't show server socket as readable,
        # there might be a just-arrived connection (race condition with connect())
        self._accept_new_connection()

        # Flush pending sends to writable clients
        for sock in writable:
            client = self._find_client_by_socket(sock)
            if client:
                client.flush_send()

        # Track sockets that have new data available from select()
        readable_socks = set(readable)
        readable_socks.discard(self._server_socket)

        # Process messages from ALL clients (not just those in readable)
        # This handles: 1) newly accepted clients, 2) buffered data from previous recv
        action_result = None
        clients_to_remove = []

        for client in list(self._clients.values()):
            # Try to read new data if socket was readable OR if there might be buffered data
            has_buffered_data = len(client.recv_buffer) > 0
            should_try_recv = client.sock in readable_socks or has_buffered_data

            if not should_try_recv:
                # Also try newly accepted clients (not in original select list)
                # by attempting a non-blocking recv
                should_try_recv = True

            if should_try_recv:
                # Try to receive and process messages
                while True:
                    msg = client.receive_message()

                    if msg == b"":
                        # Connection closed
                        clients_to_remove.append(client.client_id)
                        break
                    elif msg is None:
                        # No complete message yet
                        break
                    else:
                        # Process the message
                        self.stats['commands_received'] += 1
                        result = self._process_message(client, msg)
                        if result is not None:
                            # Return immediately on action command - subsequent
                            # commands will be processed on next check_once()
                            # But first, try to flush any pending responses
                            for c in self._clients.values():
                                if c.has_pending_send():
                                    c.flush_send()
                            # Clean up idle clients before returning
                            self._cleanup_idle_clients()
                            return result

        # Clean up disconnected clients
        for client_id in clients_to_remove:
            if client_id in self._clients:
                self._clients[client_id].close()
                del self._clients[client_id]
                self.stats['connections_closed'] += 1

        # Flush any newly queued responses (from status commands)
        for client in self._clients.values():
            if client.has_pending_send():
                client.flush_send()

        # Clean up idle clients
        self._cleanup_idle_clients()

        return action_result

    def _accept_new_connection(self) -> None:
        """Accept new client connections with rate limiting."""
        # Rate limiting - prune old entries
        now = time.monotonic()
        self._accept_times = [t for t in self._accept_times if now - t < ACCEPT_RATE_WINDOW]

        # Accept multiple pending connections (kernel backlog may have several)
        while True:
            # Rate limit check - but we still need to reject excess connections
            rate_limited = len(self._accept_times) >= ACCEPT_RATE_LIMIT

            try:
                client_sock, _ = self._server_socket.accept()
            except (BlockingIOError, OSError):
                # No more pending connections
                return

            # Check client limit FIRST - always reject excess even if rate limited
            if len(self._clients) >= MAX_CLIENTS:
                client_sock.close()
                self.stats['connections_rejected'] += 1
                continue  # Keep draining backlog to reject excess connections

            # Now check rate limit for accepting (not rejecting)
            if rate_limited:
                # Rate limited - reject this connection too
                client_sock.close()
                self.stats['connections_rejected'] += 1
                return  # Stop accepting when rate limited

            self._accept_times.append(now)

            # Create client connection
            client_id = self._next_client_id
            self._next_client_id += 1

            client = ClientConnection(client_sock, client_id)
            self._clients[client_id] = client
            self.stats['connections_accepted'] += 1

    def _process_message(self, client: ClientConnection, msg: bytes) -> Optional[Dict]:
        """
        Process a received message.

        Args:
            client: The client that sent the message
            msg: Raw message bytes

        Returns:
            Dict for action commands, None for status/invalid
        """
        try:
            cmd = Command.from_json(msg)
        except ValidationError as e:
            # Send error response
            response = Response.error("unknown", str(e))
            client.queue_response(response)
            return None

        if cmd.command == "status":
            # Handle status internally
            data = {}
            if self.status_provider:
                try:
                    status_data = self.status_provider()
                    if hasattr(status_data, 'to_dict'):
                        data = status_data.to_dict()
                    elif isinstance(status_data, dict):
                        data = status_data
                    else:
                        data = {}
                except Exception as e:
                    # status_provider raised exception - send error response
                    response = Response.error(cmd.request_id, f"Status provider error: {e}")
                    client.queue_response(response)
                    return None

            response = Response.ok(cmd.request_id, "Status retrieved", data)
            client.queue_response(response)
            return None

        elif cmd.command in ACTION_COMMANDS:
            # Send ACK and return to caller
            response = Response.ok(cmd.request_id, f"Command {cmd.command} received")
            client.queue_response(response)

            # Build result dict - args in separate key to prevent injection
            # (malicious args like {"action": "evil"} can't overwrite command)
            result = {
                'action': cmd.command,
                'request_id': cmd.request_id,
            }
            # Merge args but protect reserved keys
            for key, value in cmd.args.items():
                if key not in ('action', 'request_id'):
                    result[key] = value
            return result

        else:
            # Unknown command (shouldn't happen if validation works)
            response = Response.error(cmd.request_id, f"Unknown command: {cmd.command}")
            client.queue_response(response)
            return None

    def _find_client_by_socket(self, sock: socket.socket) -> Optional[ClientConnection]:
        """Find ClientConnection by socket object."""
        for client in self._clients.values():
            if client.sock is sock:
                return client
        return None

    def _cleanup_idle_clients(self) -> None:
        """Remove clients that have been idle too long."""
        idle_clients = [
            client_id for client_id, client in self._clients.items()
            if client.is_idle()
        ]

        for client_id in idle_clients:
            client = self._clients.pop(client_id, None)
            if client:
                client.close()
                self.stats['connections_closed'] += 1

    def _cleanup_socket(self) -> None:
        """Clean up server socket and file."""
        if self._server_socket:
            try:
                self._server_socket.close()
            except OSError:
                pass
            self._server_socket = None

        # Remove socket file
        try:
            if os.path.exists(self.socket_path):
                os.unlink(self.socket_path)
        except OSError:
            pass

    def _socket_is_active(self, path: str) -> bool:
        """Test if a socket file is actively in use."""
        test_sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        test_sock.settimeout(0.1)
        try:
            test_sock.connect(path)
            test_sock.close()
            return True
        except (ConnectionRefusedError, OSError, socket.timeout):
            return False
        finally:
            try:
                test_sock.close()
            except OSError:
                pass


# =============================================================================
# Module-Level Convenience Functions (Singleton Pattern)
# =============================================================================

# Global singleton instance
_server_instance: Optional[PollingSocketServer] = None


def start_server(
    socket_path: Optional[str] = None,
    status_provider: Optional[Callable[[], Any]] = None,
) -> bool:
    """
    Start the global socket server instance.

    Args:
        socket_path: Path to socket file. Defaults to SOCKET_PATH.
        status_provider: Callable that returns status data for status queries.

    Returns:
        True if server started successfully, False otherwise.
    """
    global _server_instance

    if _server_instance is not None:
        # Already running
        return True

    path = socket_path if socket_path is not None else SOCKET_PATH
    _server_instance = PollingSocketServer(
        socket_path=path,
        status_provider=status_provider,
    )

    if _server_instance.start():
        return True
    else:
        _server_instance = None
        return False


def stop_server() -> None:
    """Stop the global socket server instance."""
    global _server_instance

    if _server_instance is not None:
        _server_instance.stop()
        _server_instance = None


def check_for_command() -> Optional[Dict]:
    """
    Check for pending commands (non-blocking).

    Returns:
        Command dict if command pending, None otherwise.
    """
    global _server_instance

    if _server_instance is None:
        return None

    return _server_instance.check_once()


def get_server() -> Optional[PollingSocketServer]:
    """Get the global server instance (for advanced use)."""
    global _server_instance
    return _server_instance
