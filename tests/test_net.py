"""TCP and UDP helpers deliver framed messages on the Tk thread."""

from __future__ import annotations

import time
import tkinter as tk

from tkraft.net import TcpClient, TcpServer, UdpSocket, encode


def pump(root: tk.Tk, until, timeout: float = 3.0) -> None:
    deadline = time.monotonic() + timeout
    while not until() and time.monotonic() < deadline:
        root.update()
        time.sleep(0.01)
    assert until()


def test_encode_refuses_a_line_break_in_line_framing() -> None:
    try:
        encode("a\nb", "lines")
    except ValueError as error:
        assert "line break" in str(error)
    else:
        raise AssertionError("a line message with a break was accepted")
    assert encode({"ok": True}, "json") == b'{"ok":true}\n'


def test_tcp_client_and_server_exchange_a_line(tk_root: tk.Tk) -> None:
    received: list[tuple[int, str]] = []
    replies: list[str] = []
    server = TcpServer(tk_root, port=0, framing="lines")
    server.message = lambda _server, client_id, data: received.append((client_id, data))
    assert server.start()
    client = TcpClient(tk_root, port=server.port, framing="lines")
    client.message = lambda _client, data: replies.append(data)
    client.connect()
    pump(tk_root, lambda: client.is_connected and bool(server.clients))
    assert client.send("ping")
    pump(tk_root, lambda: bool(received))
    assert received[0][1] == "ping"
    server.send(received[0][0], "pong")
    pump(tk_root, lambda: bool(replies))
    assert replies == ["pong"]
    client.close()
    server.close()
    tk_root.update()


def test_udp_socket_receives_its_own_datagram(tk_root: tk.Tk) -> None:
    got: list[tuple[str, tuple[str, int]]] = []
    sock = UdpSocket(tk_root, port=0, framing="lines")
    sock.message = lambda _sock, data, address: got.append((data, address))
    assert sock.start()
    sock.send_to("hello", "127.0.0.1", sock.port)
    pump(tk_root, lambda: bool(got))
    assert got[0][0] == "hello"
    sock.close()
