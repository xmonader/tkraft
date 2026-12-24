"""Defects found while writing the example programs, each driven through the public interface."""

from __future__ import annotations

import socket
import time
import tkinter as tk

import pytest

from tkraft import (
    actions,
    cards,
    codeview,
    dnd,
    fields,
    find,
    help,
    i18n,
    markdown,
    model,
    navigation,
    net,
    records,
    richtext,
    table,
    theme,
    tray,
    validate,
)


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_a_validation_message_on_a_card_has_the_cards_surface_behind_it(tk_root: tk.Tk, mode: str) -> None:
    kit = theme.attach(tk_root, {"mode": mode})
    card = cards.Card(tk_root, title="Account")
    card.pack(padx=20, pady=20)
    name = fields.LabeledEntry(card.body)
    name.pack(pady=(0, 30))
    form = validate.Validator(card.body)
    field = form.add(name, required=True)

    assert not form.validate_all()
    tk_root.update()

    assert kit.colour("surface") != kit.colour("window")
    assert field._label is not None
    assert str(field._label.cget("background")) == kit.colour("surface")

    kit.toggle()
    tk_root.update()

    assert kit.mode != mode
    assert str(field._label.cget("background")) == kit.colour("surface")


def orders(root: tk.Tk, **rules: dict[str, object]) -> table.MemoryTable:
    columns = [{"key": "item", **rules.get("item", {})}, {"key": "qty", "type": "int", **rules.get("qty", {})}]
    made = table.MemoryTable(root, "orders", columns=columns, rows=[{"item": "Tea", "qty": 2}, {"item": "Milk", "qty": 1}])
    made.refused = []  # type: ignore[attr-defined]
    made.on_error = lambda _source, error: made.refused.append(error)  # type: ignore[attr-defined]
    return made


def test_a_bound_text_field_of_the_library_posts_when_it_loses_focus(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    source = orders(tk_root)
    events: list[str] = []
    source.subscribe(events.append)
    item = fields.LabeledEntry(tk_root)
    amount = fields.NumberEntry(tk_root, mode="integer")
    item.pack()
    amount.pack()
    records.bind_field(item, source, "item")
    records.bind_field(amount, source, "qty")
    item.entry.focus_force()
    tk_root.update()

    item.entry.insert("end", "s")
    tk_root.update()

    assert "post" not in events  # typing waits
    assert source.modified and source.model.value(0, "item") == "Tea" and source.field("item") == "Teas"

    amount.entry.focus_force()
    tk_root.update()

    assert events.count("post") == 1 and not source.modified
    assert source.model.value(0, "item") == "Teas"

    amount.entry.delete(0, "end")
    amount.entry.insert(0, "7")
    tk_root.update()

    assert events.count("post") == 1 and source.model.value(0, "qty") == 2

    item.entry.focus_force()
    tk_root.update()

    assert events.count("post") == 2 and source.model.value(0, "qty") == 7 and not source.modified


def test_a_bound_text_field_of_the_library_takes_the_focus_back_when_the_post_is_refused(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    source = orders(tk_root)
    source._write = lambda: (_ for _ in ()).throw(model.EditRefused("The store said no."))  # type: ignore[method-assign]
    item, other = fields.LabeledEntry(tk_root), tk.Entry(tk_root)
    item.pack()
    other.pack()
    records.bind_field(item, source, "item")
    item.entry.focus_force()
    tk_root.update()
    item.entry.insert("end", "s")

    other.focus_force()
    tk_root.update()
    tk_root.update()

    assert [str(error) for error in source.refused] == ["The store said no."]  # type: ignore[attr-defined]
    assert item.value == "Teas" and source.modified
    assert tk_root.focus_get() is item.entry


RULES = {"item": {"required": True, "heading": "Item"}, "qty": {"minimum": 1, "heading": "Quantity"}}


def test_a_post_that_breaks_a_column_rule_is_refused_and_says_why(tk_root: tk.Tk) -> None:
    source = orders(tk_root, **RULES)

    source.set_field("qty", -5)

    assert not source.post()
    assert source.model.value(0, "qty") == 2 and source.field("qty") == -5 and source.modified  # what was typed stays
    assert [type(error) for error in source.refused] == [records.RecordError]  # type: ignore[attr-defined]
    assert source.error == "Quantity: Must be at least 1."
    assert not source.next() and source.current == 0  # the move is refused too, so the edit is not lost

    source.set_field("qty", 4)

    assert source.post() and source.model.value(0, "qty") == 4 and source.error == ""

    source.set_field("item", "  ")

    assert not source.post() and source.model.value(0, "item") == "Tea"
    assert source.error == f"Item: {validate.REQUIRED_MESSAGE}"


def test_a_post_checks_only_what_was_changed_in_a_row_that_is_stored(tk_root: tk.Tk) -> None:
    source = orders(tk_root, **RULES)
    source.model.set_value(1, "item", "")  # a file can hold a row that breaks a rule

    source.select(1)
    source.set_field("qty", 9)

    assert source.post() and source.model.value(1, "qty") == 9


def test_a_new_row_is_checked_in_every_column_before_it_is_stored(tk_root: tk.Tk) -> None:
    source = orders(tk_root, **RULES)
    source.append()

    source.set_field("qty", 3)

    assert not source.post() and source.inserting and source.model.count() == 3
    assert source.error == f"Item: {validate.REQUIRED_MESSAGE}"
    assert not source.select(0) and source.current == 2

    source.set_field("item", "Rice")

    assert source.select(0) and source.rows[2] == {"item": "Rice", "qty": 3}


def test_a_new_row_that_nobody_filled_is_dropped_when_the_current_row_moves(tk_root: tk.Tk) -> None:
    for rules in ({}, RULES):
        source = orders(tk_root, **rules)
        events: list[str] = []
        source.subscribe(events.append)

        assert source.append() and source.inserting and source.model.count() == 3
        assert source.select(0)

        assert source.rows == [{"item": "Tea", "qty": 2}, {"item": "Milk", "qty": 1}]
        assert source.current == 0 and not source.modified and not source.inserting
        assert source.refused == [] and "post" not in events  # type: ignore[attr-defined]

        assert source.append() and source.append()  # the second drops the first

        assert source.model.count() == 3 and source.current == 2 and source.inserting


def test_a_new_row_that_was_given_values_is_stored(tk_root: tk.Tk) -> None:
    source = orders(tk_root, **RULES)

    assert source.append(item="Rice", qty=2) and source.select(0)

    assert source.rows[2] == {"item": "Rice", "qty": 2}


def test_bound_controls_fill_a_new_row_field_by_field_and_it_is_stored_when_it_is_left(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    rules = {"item": {"required": True}, "qty": {"required": True, "minimum": 1}}
    source = orders(tk_root, **rules)
    item, amount = fields.LabeledEntry(tk_root), tk.Entry(tk_root)
    item.pack()
    amount.pack()
    records.bind_field(item, source, "item")
    records.bind_field(amount, source, "qty")
    source.append()
    item.entry.focus_force()
    tk_root.update()

    amount.focus_force()  # through the first field without typing
    tk_root.update()
    item.entry.focus_force()
    tk_root.update()
    item.entry.insert(0, "Rice")
    amount.focus_force()  # the quantity is still missing: leaving the first field must not ask for it
    tk_root.update()
    tk_root.update()

    assert source.refused == [] and tk_root.focus_get() is amount  # type: ignore[attr-defined]
    assert source.inserting and source.model.value(2, "item") is None

    amount.insert(0, "6")
    item.entry.focus_force()
    tk_root.update()

    assert source.refused == [] and source.inserting  # type: ignore[attr-defined]
    assert source.select(0) and source.rows[2] == {"item": "Rice", "qty": 6}


@pytest.fixture
def second_window(tk_root: tk.Tk) -> tuple[tk.Toplevel, list[BaseException]]:
    """A window that is not the root, and the errors the application's error path received."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign]
    window = tk.Toplevel(tk_root)
    window.geometry("500x300+0+0")
    tk_root.update()
    return window, errors


def broken(*_arguments: object) -> None:
    raise RuntimeError("handler failed")


def test_a_failing_network_handler_under_a_second_window_is_reported_as_itself(second_window, tk_root: tk.Tk) -> None:
    window, errors = second_window
    server = net.TcpServer(window, port=0)
    server.client_connected = broken
    assert server.start()
    client = net.TcpClient(tk_root, port=server.port)
    client.connect()
    end = time.monotonic() + 3
    while not errors and time.monotonic() < end:
        tk_root.update()
    client.close()
    server.stop()

    assert [repr(error) for error in errors] == ["RuntimeError('handler failed')"]


def test_a_failing_drag_or_drop_handler_under_a_second_window_is_reported_as_itself(second_window, tk_root: tk.Tk) -> None:
    window, errors = second_window
    dnd.DropTarget._registry.clear()
    rows, entry = tk.Listbox(window, height=4), tk.Entry(window)
    rows.insert("end", "alpha")
    rows.place(x=10, y=10, width=150, height=80)
    entry.place(x=250, y=10, width=150, height=24)
    tk_root.update()
    source = dnd.DragSource(window, source=rows)
    target = dnd.DropTarget(window, attach_to=entry)
    target.dropped = broken
    source.dropped_on = broken
    rows.selection_set(0)
    try:
        x0, y0, x1, y1 = rows.winfo_rootx() + 10, rows.winfo_rooty() + 5, entry.winfo_rootx() + 10, entry.winfo_rooty() + 8
        for sequence, x, y in (("<ButtonPress-1>", x0, y0), ("<B1-Motion>", x0 + 30, y0), ("<B1-Motion>", x1, y1), ("<ButtonRelease-1>", x1, y1)):
            rows.event_generate(sequence, x=10, y=5, rootx=x, rooty=y)
            tk_root.update()
    finally:
        dnd.DropTarget._registry.clear()

    assert [repr(error) for error in errors] == ["RuntimeError('handler failed')"] * 2


def test_failing_handlers_of_help_tray_and_translator_under_a_second_window_are_reported_as_themselves(second_window) -> None:
    window, errors = second_window
    guide = help.ContextHelp(window, bind_keys=False)
    guide.failed = broken
    guide.help_for(None)
    notifier = tray.Notifier(window)
    notifier.platform = "a system without notifications"
    notifier.failed = broken
    notifier.notify("Saved")
    icon = tray.TrayIcon(window)
    icon.available = False
    icon.unavailable = broken
    icon.show()
    translator = i18n.Translator(window)
    translator.language_changed = broken
    translator.set_language("de")

    assert [repr(error) for error in errors] == ["RuntimeError('handler failed')"] * 4


def pump(root: tk.Tk, until: object, seconds: float = 3.0) -> None:
    end = time.monotonic() + seconds
    while not until() and time.monotonic() < end:  # type: ignore[operator]
        root.update()
        time.sleep(0.01)


IMPOSSIBLE_HOSTS = ["☃" * 70, "tea\x00pot"]  # a label too long to encode, and a null character


@pytest.mark.parametrize("host", IMPOSSIBLE_HOSTS, ids=["label too long", "null character"])
@pytest.mark.parametrize("kind", [net.TcpServer, net.UdpSocket])
def test_a_host_name_that_cannot_be_encoded_fails_the_start_the_way_other_bad_addresses_do(tk_root: tk.Tk, kind: type, host: str) -> None:
    said: list[str] = []
    listener = kind(tk_root, host=host, port=0)
    listener.failed = lambda _owner, message: said.append(message)

    assert listener.start() is False

    pump(tk_root, lambda: said)
    assert len(said) == 1 and said[0].startswith(("Cannot listen on ", "Cannot open "))
    assert not listener.listening


@pytest.mark.parametrize("host", IMPOSSIBLE_HOSTS, ids=["label too long", "null character"])
def test_a_host_name_that_cannot_be_encoded_fails_a_connect_and_a_datagram(tk_root: tk.Tk, host: str) -> None:
    said: list[str] = []
    client = net.TcpClient(tk_root, host=host, port=9, timeout=1)
    client.failed = lambda _owner, message: said.append(message)
    client.connect()
    pump(tk_root, lambda: said)
    assert len(said) == 1 and said[0].startswith("Cannot connect to ") and not client.is_connected
    sender = net.UdpSocket(tk_root, port=0)
    assert sender.start()
    try:
        assert sender.send_to("hello", host, 9) is False
        assert sender.send_to("hello", "127.0.0.1", sender.port) is True
    finally:
        sender.stop()


def test_a_value_error_from_a_lookup_fails_a_connect(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    """Newer Python says ValueError for a host with a null character, where older ones say TypeError."""
    def refuse(*_args: object, **_kwargs: object) -> None:
        raise ValueError("getaddrinfo() host must not contain null characters")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    said: list[str] = []
    client = net.TcpClient(tk_root, host="tea\x00pot", port=9, timeout=1)
    client.failed = lambda _owner, message: said.append(message)
    client.connect()
    pump(tk_root, lambda: said)
    assert len(said) == 1 and said[0].startswith("Cannot connect to ") and not client.is_connected


def test_a_host_name_with_a_null_character_does_not_reach_what_stands_before_it(tk_root: tk.Tk) -> None:
    listener = socket.create_server(("127.0.0.1", 0))
    said: list[str] = []
    client = net.TcpClient(tk_root, host="127.0.0.1\x00elsewhere", port=listener.getsockname()[1], timeout=1)
    client.failed = lambda _owner, message: said.append(message)
    client.connected = lambda _owner: said.append("connected")
    try:
        client.connect()
        pump(tk_root, lambda: said)
        assert len(said) == 1 and said[0].startswith("Cannot connect to ") and not client.is_connected
    finally:
        client.stop()
        listener.close()


def page_of(view: tk.Misc) -> tk.Text:
    """The Tk text of a view: the view itself, or the one it holds."""
    return view if isinstance(view, tk.Text) else view.text  # type: ignore[attr-defined,return-value]


@pytest.mark.parametrize("mode", ["light", "dark"])
@pytest.mark.parametrize("make", [
    lambda root: markdown.MarkdownView(root, "one two three"),
    lambda root: codeview.CodeEditor(root, value="one two three\n"),
    lambda root: richtext.RichTextEditor(root),
], ids=["markdown", "code", "rich text"])
def test_a_selection_keeps_the_theme_colours_while_another_window_has_the_keyboard(tk_root: tk.Tk, make, mode: str) -> None:
    kit = theme.attach(tk_root, {"mode": mode})
    view = make(tk_root)
    view.pack()
    tk_root.update()
    page = page_of(view)

    assert str(page.cget("selectbackground")) == kit.colour("accent")
    assert str(page.cget("inactiveselectbackground")) == kit.colour("accent")

    kit.toggle()
    tk_root.update()

    assert str(page.cget("inactiveselectbackground")) == kit.colour("accent")


def test_a_match_found_from_the_find_window_is_shown_in_the_selection_colours(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    view = markdown.MarkdownView(tk_root, "one two three")
    view.pack()
    tk_root.update()
    finder = find.FindReplace(tk_root, attach_to=view)
    finder.query = "two"

    assert finder.find_next()
    tk_root.update()

    assert view.tag_ranges("sel")
    assert str(view.cget("inactiveselectbackground")) == str(view.cget("selectbackground")) == kit.colour("accent")


@pytest.fixture
def bar(tk_root: tk.Tk) -> navigation.Toolbar:
    theme.attach(tk_root, {"mode": "light"})
    tk_root.deiconify()
    made = navigation.Toolbar(tk_root)
    made.pack(fill="x")
    tk_root.update()
    return made


def test_a_toolbar_button_linked_to_an_action_follows_it_and_runs_it(tk_root: tk.Tk, bar: navigation.Toolbar) -> None:
    ran: list[str] = []
    action = actions.Action(tk_root, "&Save", shortcut="<Control-s>", enabled=False)
    action.command = lambda: ran.append("save")
    button = bar.add_button("folder", "Store", command=lambda: ran.append("the button's own"))

    action.link_tool(button)

    assert button.text == "Save" and button.icon == "folder" and not button.enabled
    button.invoke()
    assert ran == []

    action.enabled = True
    action.text = "Save &all"
    action.image = "save"
    button.invoke()

    assert button.enabled and button.text == "Save all" and button.icon == "save"
    assert ran == ["save"]  # the action's handler, not the button's own command

    action.text, action.image = "", ""

    assert button.text == "Store" and button.icon == "folder"  # its own come back when the action has none
    action.image = tk.PhotoImage(master=tk_root, width=1, height=1)  # a picture is for Tk buttons: the icon stays
    assert button.icon == "folder"


def test_a_toolbar_button_without_a_text_stays_an_icon_and_says_the_caption_in_its_tooltip(tk_root: tk.Tk, bar: navigation.Toolbar) -> None:
    action = actions.Action(tk_root, "&Undo", shortcut="<Control-z>")
    button = bar.add_button("undo", tooltip="Take the last step back")
    wide = button.winfo_reqwidth()

    action.link_tool(button)

    assert button.text == "" and button.winfo_reqwidth() == wide
    assert button._tkrad_tooltip.text() == "Undo (Ctrl+Z)" and button.hint == "Undo"

    action.text = "Undo Draw line"
    assert button._tkrad_tooltip.text() == "Undo Draw line (Ctrl+Z)" and button.hint == "Undo Draw line"
    action.tooltip = "Back one step"
    assert button._tkrad_tooltip.text() == "Back one step"
    action.tooltip, action.text = "", ""
    assert button._tkrad_tooltip.text() == "Take the last step back" and button.hint == "Take the last step back"


def test_a_toolbar_toggle_linked_to_a_checkable_action_shows_and_changes_its_checked_state(tk_root: tk.Tk, bar: navigation.Toolbar) -> None:
    seen: list[bool] = []
    action = actions.Action(tk_root, "Grid", checkable=True, checked=True)
    action.command = lambda: seen.append(action.checked)
    toggle = bar.add_toggle("eye", "Grid")

    action.link_tool(toggle)

    assert toggle.checked
    toggle.invoke()
    assert seen == [False] and not toggle.checked and not action.checked
    action.checked = True
    assert toggle.checked


def test_the_link_of_a_toolbar_button_ends_when_the_button_is_destroyed(tk_root: tk.Tk, bar: navigation.Toolbar) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign]
    action = actions.Action(tk_root, "Undo")
    button = bar.add_button("undo", "Undo")
    action.link_tool(button)
    assert len(action._links) == 1

    button.destroy()
    tk_root.update()
    action.enabled = False
    action.text = "Undo more"
    tk_root.update()

    assert action._links == [] and errors == []


def test_a_plain_text_widget_keeps_the_selection_colours_without_the_focus(tk_root: tk.Tk) -> None:
    kit = theme.attach(tk_root, {"mode": "light"})
    text = tk.Text(tk_root)
    text.pack()
    tk_root.update()
    assert str(text.cget("inactiveselectbackground")) == kit.palette()["accent"]
    kit.set_mode("dark")
    tk_root.update()
    assert str(text.cget("inactiveselectbackground")) == kit.palette()["accent"]
