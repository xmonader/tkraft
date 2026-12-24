"""TcpServer, TcpClient and UdpSocket. Standard library only; every event runs on the Tk thread.

    self.server.message = self.on_message           # (server, client_id, data)
    self.server.start()                             # listens on 127.0.0.1 and port ``port`` (0: the system picks; see ``port``)
    self.server.send(client_id, "hello"); self.server.broadcast("everyone")

    self.client.message = self.on_reply             # (client, data)
    self.client.connect(); self.client.send({"cmd": "ping"})

Framing says what one message is: ``lines`` (text, one per line, no newline in the value), ``bytes`` (whatever
arrives in one read, as bytes) or ``json`` (one JSON value per line; a line that is not JSON raises ``failed``
and the connection goes on). A message longer than ``max_message`` bytes closes that connection and raises
``failed``. The default host is 127.0.0.1: a server is reachable from other computers only when you set
``host`` to ``0.0.0.0`` or an address of a network card yourself. There is no encryption and no login, so do
not offer a server to a network you do not trust. Closing the window closes every socket and ends every thread.
"""

from __future__ import annotations

import collections
import json as jsonlib
import socket
import threading
import time
import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import value as values
from .thread import Dispatcher

MAX_BACKLOG = 2000  # events waiting for the Tk thread before reading pauses
ACCEPT_RETRY_SECONDS = 0.2
# What a socket raises for an address it cannot use: the system refuses it (OSError), the port does not fit
# (OverflowError), or the host is no possible name (ValueError, which includes UnicodeError, or TypeError: which of the
# two a null character gives depends on the call and on the Python version).
BAD_ADDRESS = (OSError, OverflowError, ValueError, TypeError)


def _fire(owner: Any, handler: Callable[..., Any] | None, *args: Any) -> None:
    if handler is None:
        return
    try:
        handler(owner, *args)
    except Exception:  # noqa: BLE001
        values.report_error(owner.master)


class _Component:
    def __init__(self, master: tk.Misc, name: str) -> None:
        self.master, self.name = master, name
        self._dispatcher = Dispatcher.of(master)
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self._closed = False
        self._backlog = 0
        self._dispatcher.on_close(self.close)
        master.bind("<Destroy>", self._master_destroyed, add="+")

    def _master_destroyed(self, event: Any) -> None:
        if event.widget is self.master:
            self._dispatcher.remove_close_hook(self.close)
            if not self._closed:
                self.close()

    def _start(self, target: Callable[..., None], *args: Any, label: str = "") -> threading.Thread:
        thread = threading.Thread(target=target, args=args, name=f"{type(self).__name__}:{self.name}:{label}", daemon=True)
        with self._lock:
            self._threads = [t for t in self._threads if t.is_alive()]
            self._threads.append(thread)
        thread.start()
        return thread

    def _post(self, handler: Callable[..., Any] | None, *args: Any) -> None:
        if handler is not None and not self._closed:
            with self._lock:
                self._backlog += 1
            self._dispatcher.post(lambda: self._run_posted(handler, args))

    def _run_posted(self, handler: Callable[..., Any], args: tuple[Any, ...]) -> None:
        with self._lock:
            self._backlog -= 1
        if not self._closed:
            _fire(self, handler, *args)

    def _wait_for_the_ui(self, wanted: Callable[[], bool], limit: int = MAX_BACKLOG) -> None:
        """Hold a reading thread while the Tk thread is behind and ``wanted`` still says the socket is in use."""
        while self._backlog > limit and not self._closed and wanted():
            time.sleep(0.005)

    def _join(self, seconds: float = 3.0) -> None:
        deadline = time.monotonic() + seconds
        for thread in list(self._threads):
            if thread is not threading.current_thread():
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    thread.join(remaining)

    def stop(self) -> None:
        raise NotImplementedError

    def close(self) -> None:
        """Stop for good; no event follows."""
        self._closed = True
        self.stop()


FRAMINGS = ("lines", "bytes", "json")
MAX_DATAGRAM = 65507
MAX_PENDING = 8 * 1024 * 1024  # bytes a connection may have waiting to be sent


def _check(host: Any, port: Any, framing: Any, max_message: Any) -> None:
    if not isinstance(host, str):
        raise ValueError(f"host must be text: {host!r}")
    if isinstance(port, bool) or not isinstance(port, int) or not 0 <= port <= 65535:
        raise ValueError(f"port must be a whole number from 0 to 65535: {port!r}")
    if framing not in FRAMINGS:
        raise ValueError(f"framing must be one of {', '.join(FRAMINGS)}: {framing!r}")
    if isinstance(max_message, bool) or not isinstance(max_message, int) or not 1 <= max_message <= 2**31:
        raise ValueError(f"max_message must be a positive whole number: {max_message!r}")


def encode(data: Any, framing: str) -> bytes:
    """The bytes to put on the wire for one message."""
    if framing == "bytes":
        return bytes(data) if isinstance(data, (bytes, bytearray, memoryview)) else str(data).encode("utf-8")
    if framing == "json":
        text = jsonlib.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = data.decode("utf-8", errors="replace") if isinstance(data, (bytes, bytearray)) else str(data)
        if "\n" in text or "\r" in text:
            raise ValueError("a line message cannot contain a line break")
    return text.encode("utf-8") + b"\n"


class _Framer:
    """Cuts a byte stream into messages."""

    def __init__(self, framing: str, max_message: int) -> None:
        self.framing, self.max_message = framing, max_message
        self.buffer = b""

    def feed(self, block: bytes) -> list[Any]:
        """Messages completed by ``block``. A value that is an Exception is a bad message to report."""
        if self.framing == "bytes":
            return [block]
        *complete, self.buffer = (self.buffer + block).split(b"\n")
        if len(self.buffer) > self.max_message + 1:  # one more is room for the \r of a line break
            raise OverflowError
        found: list[Any] = []
        for raw in complete:
            line = raw.rstrip(b"\r")
            if len(line) > self.max_message:
                raise OverflowError
            if not line:
                continue  # a blank line is no message; a peer cannot make events out of nothing
            if self.framing == "lines":
                found.append(line.decode("utf-8", errors="replace"))
            else:
                try:
                    found.append(jsonlib.loads(line.decode("utf-8")))
                except (ValueError, RecursionError) as error:
                    found.append(ValueError(f"A message is not valid JSON: {error}"))
        return found


class _Connection:
    def __init__(self, ident: int, sock: socket.socket, address: Any, framing: str, max_message: int) -> None:
        self.ident, self.sock, self.address = ident, sock, address
        self.framer = _Framer(framing, max_message)
        self.outbox: collections.deque[bytes] = collections.deque()
        self.pending = 0  # bytes in ``outbox``
        self.wake = threading.Condition()
        self.writer = False  # whether the thread that sends has been started
        self.open = True

    def enqueue(self, payload: bytes, limit: int) -> bool:
        """Queue ``payload`` for the writer thread; False when the connection is closed or too far behind."""
        with self.wake:
            if not self.open or self.pending + len(payload) > limit:
                return False
            self.outbox.append(payload)
            self.pending += len(payload)
            self.wake.notify()
            return True

    def next_payload(self) -> bytes | None:
        with self.wake:
            while not self.outbox and self.open:
                self.wake.wait(0.5)
            if not self.open:
                return None
            payload = self.outbox.popleft()
            self.pending -= len(payload)
            return payload

    def close(self) -> None:
        with self.wake:
            self.open = False
            self.wake.notify_all()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


class _Stream(_Component):
    """What a server and a client share: reading a connection on its own thread and sending to it."""

    max_message = 1_048_576
    framing = "lines"

    def _read_loop(self, connection: _Connection, on_message: Callable[[Any], None], on_error: Callable[[str], None]) -> str:
        """Read until the peer leaves or something is wrong; the reason it ended."""
        while connection.open and not self._closed:
            try:
                block = connection.sock.recv(65536)
            except OSError:
                return "closed"
            if not block:
                return "closed"
            try:
                messages = connection.framer.feed(block)
            except OverflowError:
                on_error(f"A message is longer than max_message ({self.max_message} bytes); the connection was closed.")
                return "too_long"
            for message in messages:
                if isinstance(message, Exception):
                    on_error(str(message))
                else:
                    on_message(message)
                self._wait_for_the_ui(lambda: connection.open)
        return "closed"

    def _send(self, connection: _Connection, data: Any) -> bool:
        """Queue one message. The Tk thread never waits for a peer: a thread per connection does the sending, and a
        peer that stops reading (more than ``max_pending`` bytes waiting) is disconnected."""
        payload = encode(data, self.framing)
        if len(payload) > self.max_message + 1:
            raise ValueError(f"The message is longer than max_message ({self.max_message} bytes)")
        if not connection.enqueue(payload, max(MAX_PENDING, 2 * self.max_message)):
            connection.close()
            return False
        if not connection.writer:
            connection.writer = True
            self._start(self._write_loop, connection, label=f"write{connection.ident}")
        return True

    def _write_loop(self, connection: _Connection) -> None:
        while True:
            payload = connection.next_payload()
            if payload is None or self._closed:
                return
            try:
                connection.sock.sendall(payload)
            except OSError:
                connection.close()
                return


class TcpServer(_Stream):
    client_connected: Callable[..., Any] | None = None      # (server, client_id, address)
    message: Callable[..., Any] | None = None               # (server, client_id, data)
    client_disconnected: Callable[..., Any] | None = None   # (server, client_id)
    failed: Callable[..., Any] | None = None                # (server, message)

    def __init__(self, master: tk.Misc, name: str = "", host: str = "127.0.0.1", port: int = 0, framing: str = "lines",
                 max_clients: int = 50, max_message: int = 1_048_576, active: bool = False) -> None:
        _check(host, port, framing, max_message)
        if isinstance(max_clients, bool) or not isinstance(max_clients, int) or not 1 <= max_clients <= 10000:
            raise ValueError(f"max_clients must be from 1 to 10000: {max_clients!r}")
        super().__init__(master, name)
        self.host, self.port, self.framing = host, port, framing
        self.max_clients, self.max_message = max_clients, max_message
        self._listener: socket.socket | None = None
        self._connections: dict[int, _Connection] = {}
        self._next = 1
        if active:
            self.start()

    @property
    def listening(self) -> bool:
        return self._listener is not None

    @property
    def clients(self) -> list[int]:
        return sorted(self._connections)

    def start(self) -> bool:
        """Begin listening; ``port`` then holds the real port. False (and ``failed``) when it cannot."""
        if self._listener is not None or self._closed:
            return False
        listener = socket.socket(socket.AF_INET6 if ":" in self.host else socket.AF_INET, socket.SOCK_STREAM)
        try:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.host, self.port))
            listener.listen(min(self.max_clients, 128))
            listener.settimeout(0.2)
        except BAD_ADDRESS as error:
            listener.close()
            self._post(self.failed, f"Cannot listen on {self.host}:{self.port}: {error}")
            return False
        self._listener = listener
        self.port = listener.getsockname()[1]
        self._start(self._accept, listener, label="accept")
        return True

    def _accept(self, listener: socket.socket) -> None:
        failing = False
        while self._listener is listener and not self._closed:
            try:
                sock, address = listener.accept()
            except TimeoutError:
                continue
            except OSError as error:
                if self._listener is not listener or self._closed:
                    return
                # Out of file descriptors, or a peer that left at once: the next connection may work.
                if not failing:
                    failing = True
                    self._post(self.failed, f"Cannot accept a connection, trying again: {error}")
                time.sleep(ACCEPT_RETRY_SECONDS)
                continue
            failing = False
            with self._lock:
                full = len(self._connections) >= self.max_clients
                ident = self._next
                self._next += 1
                if not full:
                    sock.settimeout(None)
                    connection = _Connection(ident, sock, address, self.framing, self.max_message)
                    self._connections[ident] = connection
            if full:
                sock.close()
                self._post(self.failed, f"A connection from {address[0]} was refused: max_clients is {self.max_clients}.")
                continue
            self._post(self.client_connected, ident, address)
            self._start(self._serve, connection, label=f"client{ident}")

    def _serve(self, connection: _Connection) -> None:
        ident = connection.ident
        self._read_loop(connection, lambda data: self._post(self.message, ident, data),
                        lambda text: self._post(self.failed, f"client {ident}: {text}"))
        connection.close()
        with self._lock:
            self._connections.pop(ident, None)
        self._post(self.client_disconnected, ident)

    def send(self, client_id: int, data: Any) -> bool:
        """Send one message; False when that client has gone."""
        connection = self._connections.get(client_id)
        return connection is not None and connection.open and self._send(connection, data)

    def broadcast(self, data: Any) -> int:
        """Send to every client; the number reached."""
        return sum(1 for ident in self.clients if self.send(ident, data))

    def disconnect(self, client_id: int) -> None:
        """Drop a client at once; messages to it that are still waiting to be sent are lost."""
        connection = self._connections.get(client_id)
        if connection is not None:
            connection.close()

    def stop(self) -> None:
        """Stop listening and drop every client."""
        listener, self._listener = self._listener, None
        if listener is not None:
            try:
                listener.close()
            except OSError:
                pass
        for connection in list(self._connections.values()):
            connection.close()
        self._join()


class TcpClient(_Stream):
    connected: Callable[..., Any] | None = None      # (client)
    message: Callable[..., Any] | None = None        # (client, data)
    disconnected: Callable[..., Any] | None = None   # (client)
    failed: Callable[..., Any] | None = None         # (client, message)

    def __init__(self, master: tk.Misc, name: str = "", host: str = "127.0.0.1", port: int = 0, framing: str = "lines",
                 timeout: float = 5.0, max_message: int = 1_048_576) -> None:
        _check(host, port, framing, max_message)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 600:
            raise ValueError(f"timeout must be above 0 and at most 600 seconds: {timeout!r}")
        super().__init__(master, name)
        self.host, self.port, self.framing, self.timeout, self.max_message = host, port, framing, float(timeout), max_message
        self._connection: _Connection | None = None
        self._attempt = 0

    @property
    def is_connected(self) -> bool:
        connection = self._connection
        return connection is not None and connection.open

    def connect(self) -> None:
        """Connect in the background; ``connected`` or ``failed`` follows."""
        if self._closed or self.is_connected:
            return
        self._attempt += 1
        self._start(self._run, self._attempt, label="connect")

    def _run(self, attempt: int) -> None:
        try:
            if "\0" in self.host:  # some versions of Python look up only what stands before it
                raise ValueError("host name must not contain null characters")
            sock = socket.create_connection((self.host, self.port), timeout=self.timeout)
        except BAD_ADDRESS as error:
            self._post(self.failed, f"Cannot connect to {self.host}:{self.port}: {error}")
            return
        sock.settimeout(None)
        connection = _Connection(0, sock, (self.host, self.port), self.framing, self.max_message)
        if self._closed or attempt != self._attempt:
            connection.close()
            return
        self._connection = connection
        self._post(self.connected)
        self._read_loop(connection, lambda data: self._post(self.message, data), lambda text: self._post(self.failed, text))
        connection.close()
        if self._connection is connection:
            self._connection = None
        self._post(self.disconnected)

    def send(self, data: Any) -> bool:
        """Send one message; False when not connected."""
        connection = self._connection
        return connection is not None and connection.open and self._send(connection, data)

    def disconnect(self) -> None:
        """Close the connection at once; messages that are still waiting to be sent are lost."""
        self._attempt += 1  # a connect still in progress is dropped when it finishes
        connection = self._connection
        if connection is not None:
            connection.close()

    def stop(self) -> None:
        """Disconnect and wait for the threads to end."""
        self.disconnect()
        self._join()


class UdpSocket(_Component):
    message: Callable[..., Any] | None = None   # (socket, data, address)
    failed: Callable[..., Any] | None = None    # (socket, message)

    def __init__(self, master: tk.Misc, name: str = "", host: str = "127.0.0.1", port: int = 0, framing: str = "lines",
                 broadcast: bool = False, active: bool = False) -> None:
        _check(host, port, framing, MAX_DATAGRAM)
        super().__init__(master, name)
        self.host, self.port, self.framing, self.broadcast = host, port, framing, bool(broadcast)
        self._sock: socket.socket | None = None
        if active:
            self.start()

    @property
    def listening(self) -> bool:
        return self._sock is not None

    def start(self) -> bool:
        if self._sock is not None or self._closed:
            return False
        sock = socket.socket(socket.AF_INET6 if ":" in self.host else socket.AF_INET, socket.SOCK_DGRAM)
        try:
            if self.broadcast:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            sock.bind((self.host, self.port))
            sock.settimeout(0.2)
        except BAD_ADDRESS as error:
            sock.close()
            self._post(self.failed, f"Cannot open {self.host}:{self.port}: {error}")
            return False
        self._sock = sock
        self.port = sock.getsockname()[1]
        self._start(self._receive, sock, label="receive")
        return True

    def _receive(self, sock: socket.socket) -> None:
        while self._sock is sock and not self._closed:
            try:
                block, address = sock.recvfrom(MAX_DATAGRAM + 1)
            except TimeoutError:
                continue
            except OSError:
                return
            try:
                data = self._decode(block)
            except (ValueError, RecursionError) as error:
                self._post(self.failed, f"A datagram from {address[0]} is not valid {self.framing}: {error}")
            else:
                self._post(self.message, data, address)
            self._wait_for_the_ui(lambda: self._sock is sock)  # the system drops what does not fit its buffer

    def _decode(self, block: bytes) -> Any:
        if self.framing == "bytes":
            return block
        text = block.decode("utf-8", errors="replace")
        return jsonlib.loads(text) if self.framing == "json" else text.rstrip("\r\n")

    def send_to(self, data: Any, host: str, port: int) -> bool:
        """Send one datagram; False when it cannot be sent."""
        sock = self._sock
        if sock is None:
            return False
        payload = encode(data, self.framing)
        payload = payload if self.framing == "bytes" else payload[:-1]
        if len(payload) > MAX_DATAGRAM:
            raise ValueError(f"A datagram can hold at most {MAX_DATAGRAM} bytes")
        try:
            sock.sendto(payload, (host, int(port)))
            return True
        except BAD_ADDRESS:
            return False

    def stop(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
        self._join()


__all__ = ["TcpClient", "TcpServer", "UdpSocket", "encode"]
