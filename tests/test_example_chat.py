"""The chat example: a host and guests on 127.0.0.1, and what it says when the network lets it down."""

import runpy
import socket
import tkinter as tk
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for
from tkraft import net

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "chat.py"


@pytest.fixture
def errors(monkeypatch: pytest.MonkeyPatch) -> list[Any]:
    found: list[Any] = []
    monkeypatch.setattr(tk.Tk, "report_callback_exception", lambda _root, _kind, error, _trace: found.append(error))
    return found


@pytest.fixture
def chat(tk_root: tk.Tk) -> Any:
    """Makes a chat window. Each is a window of its own: showing the withdrawn root costs two seconds on a display without a window manager."""
    program = runpy.run_path(str(EXAMPLE), run_name="example")

    def make() -> Any:
        window = program["Chat"](tk.Toplevel(tk_root))
        tk_root.update()
        return window

    return make


def unused_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def shown(window: Any) -> str:
    return window.view.get("1.0", "end")


def toasts(window: Any) -> list[str]:
    return [text for _number, _kind, text in window.toast.history]


def host_a_room(chat: Any, root: tk.Tk, name: str = "Ada") -> Any:
    host = chat()
    host.name.value, host.port.value = name, 0
    host.host_button.invoke()
    assert host.server is not None and host.server.listening and host.port.value == host.server.port != 0
    return host


def join(chat: Any, root: tk.Tk, port: int, name: str) -> Any:
    guest = chat()
    guest.name.value, guest.port.value = name, port
    guest.join_button.invoke()
    return guest


def test_a_message_crosses_both_ways_and_a_guest_who_leaves_is_noticed(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    host = host_a_room(chat, tk_root)
    guest = join(chat, tk_root, host.server.port, "Grace")
    wait_for(tk_root, lambda: guest.people == ["Ada", "Grace"] and "Grace joined" in toasts(guest))  # two messages, one after the other
    assert host.people == ["Ada", "Grace"] and "Grace joined" in toasts(host) and "Grace joined" in toasts(guest)
    assert str(guest.send_button.cget("state")) == "normal" and str(guest.join_button.cget("state")) == "disabled"

    guest.entry.value = "Hello Ada"
    guest.send_button.invoke()
    wait_for(tk_root, lambda: "Grace  Hello Ada" in shown(host) and "Grace  Hello Ada" in shown(guest))
    assert guest.entry.value == ""
    host.entry.value = "Hello Grace"
    host.entry.focus_force()  # a key goes to the field that has the focus
    tk_root.update()
    host.entry.entry.event_generate("<Return>")
    wait_for(tk_root, lambda: "Ada  Hello Grace" in shown(guest))
    assert "Ada  Hello Grace" in shown(host)

    guest.leave_button.invoke()
    assert "You left the room." in shown(guest) and guest.people == [] and str(guest.send_button.cget("state")) == "disabled"
    wait_for(tk_root, lambda: host.people == ["Ada"])
    assert "Grace left" in toasts(host) and "Grace left" in shown(host)
    assert errors == []


def test_two_guests_with_one_name_are_told_apart_and_hear_each_other(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    host = host_a_room(chat, tk_root)
    first = join(chat, tk_root, host.server.port, "Grace")
    wait_for(tk_root, lambda: len(host.people) == 2)
    second = join(chat, tk_root, host.server.port, "Grace")
    wait_for(tk_root, lambda: second.people == ["Ada", "Grace", "Grace 2"] == first.people)
    assert second.me == "Grace 2" and first.me == "Grace"
    second.entry.value = "Which Grace am I?"
    second.send_button.invoke()
    wait_for(tk_root, lambda: "Grace 2  Which Grace am I?" in shown(first))
    assert errors == []


def test_joining_where_nobody_listens_says_so_and_frees_the_window(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    port = unused_port()
    guest = join(chat, tk_root, port, "Grace")
    assert str(guest.leave_button.cget("state")) == "normal", "a connection that is being made can be given up"
    wait_for(tk_root, lambda: guest.client is None)
    assert f"Cannot connect to 127.0.0.1:{port}" in shown(guest) and any("Cannot connect" in text for text in toasts(guest))
    assert guest.status.text == "Not connected" and str(guest.join_button.cget("state")) == "normal"
    assert errors == []


def test_hosting_on_a_port_that_is_taken_says_so(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    first = host_a_room(chat, tk_root)
    second = chat()
    second.name.value, second.port.value = "Grace", first.server.port
    second.host_button.invoke()
    wait_for(tk_root, lambda: second.server is None)
    assert f"Cannot listen on 127.0.0.1:{first.server.port}" in shown(second) and "The room is open" not in shown(second)
    assert str(second.host_button.cget("state")) == "normal" and second.people == []
    assert first.server.listening and errors == []


def test_a_host_who_closes_the_room_is_missed_by_the_guest(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    host = host_a_room(chat, tk_root)
    guest = join(chat, tk_root, host.server.port, "Grace")
    wait_for(tk_root, lambda: len(guest.people) == 2)
    host.leave_button.invoke()
    wait_for(tk_root, lambda: guest.client is None)
    assert "The connection to the room was lost." in shown(guest) and guest.people == []
    guest.entry.value = "Anyone?"
    guest.send()
    assert "Host a room or join one before you write." in shown(guest) and guest.entry.value == "Anyone?"
    assert errors == []


def test_a_missing_name_and_a_bad_port_are_refused(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    window = chat()
    window.host_button.invoke()
    assert "Give yourself a name first." in shown(window) and window.server is None
    window.name.value = "Ada"
    window.port.entry.delete(0, "end")
    window.join_button.invoke()
    assert "The port is a whole number from 0 to 65535." in shown(window) and window.client is None
    window.port.value = 0
    window.join_button.invoke()
    assert "Port 0 only works for hosting." in shown(window) and window.client is None
    window.host.value = "\u2603" * 70
    window.host_button.invoke()
    assert "An address is made of plain letters" in shown(window) and window.server is None
    window.host.value = "nosuchhost.invalid"
    window.host_button.invoke()
    wait_for(tk_root, lambda: "Cannot listen on nosuchhost.invalid" in shown(window))
    assert window.server is None and errors == []


def test_a_stranger_who_does_not_speak_the_protocol_is_dropped(chat: Any, tk_root: tk.Tk, errors: list[Any]) -> None:
    host = host_a_room(chat, tk_root)
    gone: list[bool] = []
    for opening in ({"type": "say", "text": "no hello first"}, ["not", "an", "object"], {"type": "hello", "name": 7}):
        stranger = net.TcpClient(tk_root, port=host.server.port, framing="json")
        stranger.connected = lambda client, opening=opening: client.send(opening)
        stranger.disconnected = lambda _client: gone.append(True)
        stranger.connect()
    wait_for(tk_root, lambda: len(gone) == 2 and host.people == ["Ada", "Guest"])
    with socket.create_connection(("127.0.0.1", host.server.port)) as raw:  # half a surrogate pair and an invisible character in a name
        raw.sendall(b'{"type":"hello","name":"\\ud800Ada\\u200b"}\n')
        wait_for(tk_root, lambda: host.people == ["Ada", "Guest", "Ada 2"])
        raw.sendall(b'{"type":"say","text":"x \\udfff y"}\n')
        wait_for(tk_root, lambda: "Ada 2  x y" in shown(host))
    assert "no hello first" not in shown(host) and errors == []
