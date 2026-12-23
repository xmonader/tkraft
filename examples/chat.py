"""A chat over the local network: one program hosts a room or joins one, with net, toast, cards, fields and indicators.

Every message is one JSON object on a line. A guest sends ``{"type": "hello", "name": ...}`` once and then
``{"type": "say", "text": ...}``. The host sends ``say`` (with the ``name`` of the speaker), ``people`` (the ``names``
in the room and ``you``, the name the guest goes by) and ``notice`` (a ``text`` such as "Ada joined") to every guest.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import tkinter as tk
from tkinter import ttk

from tkraft import cards, feedback, fields, indicators, look, net, press, scroll, theme, toast

LONGEST_NAME, LONGEST_TEXT = 24, 2000  # characters; what a stranger sends is cut to these
LONGEST_MESSAGE = 16_384  # bytes of one line on the wire
MOST_LINES = 1000  # messages kept in the window


def short(value: Any, limit: int) -> str:
    """What a peer sent as one line of text of at most ``limit`` characters; anything that is not text is empty.

    Characters that cannot be printed are left out: Tk cannot show half of a surrogate pair, and a name with an invisible
    character in it would pass for the name of someone else."""
    if not isinstance(value, str):
        return ""
    return " ".join("".join(c for c in value if c.isprintable() or c.isspace()).split())[:limit]


class Chat:
    """One chat window. It is either idle, the host of a room (``server``) or a guest in one (``client``)."""

    def __init__(self, window: tk.Tk | tk.Toplevel) -> None:
        self.window = window
        self.server: net.TcpServer | None = None
        self.client: net.TcpClient | None = None
        self.me = ""
        self.guests: dict[int, str] = {}  # the host's list: connection number to name
        self.people: list[str] = []
        self.toast = toast.Toast(window, position="top_right")  # the bottom is where one writes
        window.title("TKraft chat")
        gap = self.gap = look.px(window, 8)

        room = cards.Card(window, title="Room", subtitle="Host one, or join one that is open")
        room.pack(side="left", fill="y", padx=(gap, 0), pady=gap)
        self.name = self.field(room.body, "Your name", fields.LabeledEntry(room.body, placeholder="Ada", icon="user"))
        self.host = self.field(room.body, "Address", fields.LabeledEntry(room.body, clear_button=False))
        self.host.value = "127.0.0.1"
        self.port = self.field(room.body, "Port (0 lets the system pick one when you host)",
                               fields.NumberEntry(room.body, mode="integer", value=5000, minimum=0, maximum=65535, justify="left"))
        row = ttk.Frame(room.body, style="Surface.TFrame")
        row.pack(fill="x", pady=(2 * gap, gap))
        self.host_button = press.Button(row, "Host", self.host_room, kind="accent")
        self.join_button = press.Button(row, "Join", self.join_room)
        self.leave_button = press.Button(row, "Leave", self.leave)
        for button in (self.host_button, self.join_button, self.leave_button):
            button.pack(side="left", padx=(0, gap))
        self.status = indicators.Led(room.body, text="Not connected", width=look.px(window, 260))
        self.status.pack(anchor="w")
        feedback.Alert(room.body, "Not private", "There is no encryption and no login. Anyone who can reach the port can read "
                       "and write here, so host only on a network you trust.", kind="warning", width=look.px(window, 280)).pack(fill="x", pady=gap)
        people = cards.Card(window, title="People")
        people.pack(side="right", fill="y", padx=(0, gap), pady=gap)
        self.roster = ttk.Frame(people.body, style="Surface.TFrame", width=look.px(window, 170))
        self.roster.pack(fill="both", expand=True)

        talk = cards.Card(window, title="Messages")
        talk.pack(side="left", fill="both", expand=True, padx=gap, pady=gap)
        line = ttk.Frame(talk.body, style="Surface.TFrame")
        line.pack(side="bottom", fill="x", pady=(gap, 0))
        self.send_button = press.Button(line, "Send", self.send, kind="accent", icon="arrow_up")
        self.send_button.pack(side="right", padx=(gap, 0))
        self.entry = fields.LabeledEntry(line, placeholder="Write a message and press Enter")
        self.entry.pack(fill="x")
        self.entry.entry.bind("<Return>", lambda _event: self.send())
        holder = scroll.ScrollHost(talk.body, "vertical")
        holder.pack(fill="both", expand=True)
        self.view = tk.Text(holder, wrap="word", state="disabled", borderwidth=0, highlightthickness=0, font="TkDefaultFont", width=40, height=10, padx=gap, pady=gap)
        holder.attach(self.view)
        look.follow(self.view, self.colour_view)
        self.colour_view()
        self.show_state()

    def field(self, parent: tk.Misc, caption: str, entry: Any) -> Any:
        ttk.Label(parent, text=caption, style="Muted.TLabel").pack(anchor="w", pady=(self.gap, self.gap // 2))
        entry.pack(fill="x")
        return entry

    def colour_view(self) -> None:
        colours = look.colours(self.view)
        self.view.configure(background=colours["surface"], foreground=colours["text"])
        self.view.tag_configure("name", foreground=colours["accent"], font=look.font(self.view, weight="bold"))
        self.view.tag_configure("notice", foreground=colours["text_muted"])
        self.view.tag_configure("problem", foreground=colours["danger"])

    # -- what the window shows --------------------------------------------------------------

    @property
    def in_room(self) -> bool:
        return self.server is not None or self.client is not None

    def show_state(self) -> None:
        hosting = self.server is not None and self.server.listening
        joined = self.client is not None and self.client.is_connected
        if hosting:
            self.status.text, self.status.colour = f"Hosting on {self.server.host}, port {self.server.port}", "success"
        elif self.client is not None:
            where = f"{self.client.host}, port {self.client.port}"
            self.status.text, self.status.colour = (f"In the room at {where}", "success") if joined else (f"Connecting to {where}", "warning")
        else:
            self.status.text = "Not connected"
        self.status.value = hosting or self.client is not None
        self.status.invalidate()  # the text and the colour are plain attributes: draw them
        for control in (self.name, self.host, self.port, self.host_button, self.join_button):
            control.configure(state="disabled" if self.in_room else "normal")
        self.leave_button.configure(state="normal" if self.in_room else "disabled")
        self.send_button.configure(state="normal" if hosting or joined else "disabled")

    def show_people(self, names: list[str]) -> None:
        self.people = names
        for row in self.roster.winfo_children():
            row.destroy()
        for name in names:
            row = ttk.Frame(self.roster, style="Surface.TFrame")
            row.pack(fill="x", pady=(self.gap // 2, 0))
            size = look.px(self.window, 28)
            indicators.Avatar(row, name, width=size, height=size).pack(side="left", padx=(0, self.gap))
            ttk.Label(row, text=f"{name} (you)" if name == self.me else name, style="Surface.TLabel").pack(side="left")

    def write(self, text: str, tag: str = "", name: str = "") -> None:
        self.view.configure(state="normal")
        if name:
            self.view.insert("end", f"{name}  ", "name")
        self.view.insert("end", text + "\n", tag)
        if int(self.view.index("end-1c").split(".")[0]) > MOST_LINES:
            self.view.delete("1.0", "2.0")
        self.view.configure(state="disabled")
        self.view.see("end")

    def notice(self, text: str) -> None:
        self.write(text, "notice")
        self.toast.info(text)

    def problem(self, text: str) -> None:
        self.write(text, "problem")
        self.toast.error(text)

    # -- hosting, joining and leaving -------------------------------------------------------

    def address(self, hosting: bool) -> tuple[str, int] | None:
        """The address and port in the fields, or None after saying what is wrong with them."""
        self.me, host, port = short(self.name.value, LONGEST_NAME), self.host.value.strip(), self.port.value
        wrong = ("Give yourself a name first." if not self.me else "Give the address of the room, such as 127.0.0.1." if not host
                 else "An address is made of plain letters, digits, dots, colons and hyphens." if not host.isascii() or " " in host
                 else "The port is a whole number from 0 to 65535." if not isinstance(port, int) or not 0 <= port <= 65535
                 else "Port 0 only works for hosting. Ask the host for the port of the room." if port == 0 and not hosting else "")
        if wrong:
            self.problem(wrong)
            return None
        return host, port

    def host_room(self) -> None:
        where = self.address(hosting=True)
        if where is None or self.in_room:
            return
        server = self.server = net.TcpServer(self.window, host=where[0], port=where[1], framing="json", max_message=LONGEST_MESSAGE)
        server.message, server.client_disconnected, server.failed = self.from_guest, self.guest_gone, self.server_failed
        if server.start():
            self.port.value = server.port
            self.show_people([self.me])
            self.write(f"The room is open on port {server.port}. Give the address and the port to your guests.", "notice")
        self.show_state()  # a server that could not start says why in server_failed, a moment later

    def server_failed(self, server: net.TcpServer, message: str) -> None:
        self.problem(message)
        if not server.listening:  # the port is taken, or the address is not one of this computer
            self.leave(quietly=True)

    def join_room(self) -> None:
        where = self.address(hosting=False)
        if where is None or self.in_room:
            return
        client = self.client = net.TcpClient(self.window, host=where[0], port=where[1], framing="json", max_message=LONGEST_MESSAGE)
        client.connected, client.message = self.joined, self.from_host
        client.disconnected, client.failed = self.host_gone, self.client_failed
        client.connect()  # in the background: the window stays alive while an address does not answer
        self.show_state()

    def joined(self, client: net.TcpClient) -> None:
        client.send({"type": "hello", "name": self.me})
        self.show_state()

    def client_failed(self, client: net.TcpClient, message: str) -> None:
        self.problem(message)
        if not client.is_connected:  # nobody listens there
            self.leave(quietly=True)

    def host_gone(self, _client: net.TcpClient) -> None:
        self.problem("The connection to the room was lost.")
        self.leave(quietly=True)

    def leave(self, quietly: bool = False) -> None:
        for connection in (self.server, self.client):
            if connection is not None:
                connection.close()  # no event follows a close
        was_in_room, self.server, self.client = self.in_room, None, None
        self.guests.clear()
        self.show_people([])
        if was_in_room and not quietly:
            self.write("You left the room.", "notice")
        self.show_state()

    # -- messages -----------------------------------------------------------------------------

    def send(self) -> None:
        text = short(self.entry.value, LONGEST_TEXT)
        if not text:
            return
        if self.server is not None:
            self.relay(self.me, text)
        elif self.client is None or not self.client.send({"type": "say", "text": text}):
            self.problem("Host a room or join one before you write.")
            return
        self.entry.value = ""

    def relay(self, name: str, text: str) -> None:
        """Host: show a message here and pass it to every guest (the one who wrote it sees it come back)."""
        self.write(text, name=name)
        for guest in self.guests:
            self.server.send(guest, {"type": "say", "name": name, "text": text})

    def announce(self, text: str) -> None:
        """Host: tell everyone who is here now and what happened."""
        self.show_people([self.me, *self.guests.values()])
        self.notice(text)
        for guest in list(self.guests):
            self.server.send(guest, {"type": "people", "names": self.people, "you": self.guests[guest]})
            self.server.send(guest, {"type": "notice", "text": text})

    def from_guest(self, server: net.TcpServer, guest: int, data: Any) -> None:
        kind = data.get("type") if isinstance(data, dict) else None
        if kind == "hello" and guest not in self.guests:
            name = short(data.get("name"), LONGEST_NAME) or "Guest"
            taken = {self.me, *self.guests.values()}
            self.guests[guest] = name if name not in taken else next(f"{name} {n}" for n in range(2, len(taken) + 3) if f"{name} {n}" not in taken)
            self.announce(f"{self.guests[guest]} joined")
        elif kind == "say" and guest in self.guests and short(data.get("text"), LONGEST_TEXT):
            self.relay(self.guests[guest], short(data.get("text"), LONGEST_TEXT))
        else:
            server.disconnect(guest)  # not this program, or one that talks before it says hello

    def guest_gone(self, _server: net.TcpServer, guest: int) -> None:
        name = self.guests.pop(guest, "")
        if name:
            self.announce(f"{name} left")

    def from_host(self, _client: net.TcpClient, data: Any) -> None:
        kind = data.get("type") if isinstance(data, dict) else None
        if kind == "say":
            self.write(short(data.get("text"), LONGEST_TEXT), name=short(data.get("name"), LONGEST_NAME))
        elif kind == "notice":
            self.notice(short(data.get("text"), LONGEST_TEXT))
        elif kind == "people" and isinstance(data.get("names"), list):
            self.me = short(data.get("you"), LONGEST_NAME) or self.me  # the host renames a guest whose name is taken
            self.show_people([short(name, LONGEST_NAME) for name in data["names"][:100]])


def main() -> None:
    root = tk.Tk()
    kit = theme.attach(root, {"mode": "system"})
    root.geometry(kit.size(1040, 600))
    root.chat = Chat(root)  # type: ignore[attr-defined]  # for scripts that drive the window
    root.mainloop()


if __name__ == "__main__":
    main()
