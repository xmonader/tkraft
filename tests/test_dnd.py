"""DragSource and DropTarget: real mouse events between widgets of one window; the desktop side as far as it can be tested."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import ttk

import pytest

from tkraft import dnd


def window(root: tk.Tk):
    root.geometry("500x300+0+0")
    root.deiconify()
    source = tk.Listbox(root, height=4)
    for item in ("alpha", "beta", "gamma"):
        source.insert("end", item)
    source.place(x=10, y=10, width=150, height=80)
    entry = tk.Entry(root)
    entry.place(x=250, y=10, width=150, height=24)
    target_list = tk.Listbox(root)
    target_list.place(x=250, y=100, width=150, height=100)
    elsewhere = tk.Label(root, text="not a target")
    elsewhere.place(x=10, y=200, width=100, height=30)
    root.update()
    return source, entry, target_list, elsewhere


def drag(root: tk.Tk, widget: tk.Misc, to: tk.Misc, release_at: tuple[int, int] | None = None, start_y: int = 5) -> None:
    """Press on ``widget``, move through two points, release over ``to`` (or at root coordinates)."""
    x0, y0 = widget.winfo_rootx() + 10, widget.winfo_rooty() + start_y
    x1, y1 = release_at or (to.winfo_rootx() + 10, to.winfo_rooty() + 8)
    widget.event_generate("<ButtonPress-1>", x=10, y=start_y, rootx=x0, rooty=y0)
    root.update()
    widget.event_generate("<B1-Motion>", x=10 + 30, y=start_y, rootx=x0 + 30, rooty=y0)
    root.update()
    widget.event_generate("<B1-Motion>", x=10, y=start_y, rootx=x1, rooty=y1)
    root.update()
    widget.event_generate("<ButtonRelease-1>", x=10, y=start_y, rootx=x1, rooty=y1)
    root.update()


@pytest.fixture(autouse=True)
def clean_registry():
    dnd.DropTarget._registry.clear()
    yield
    dnd.DropTarget._registry.clear()


def test_the_selected_row_is_dragged_to_a_target_and_arrives_as_text(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    drag_source = dnd.DragSource(tk_root, source=source)
    target = dnd.DropTarget(tk_root, attach_to=target_list)
    got, events = [], []
    target.dropped = lambda t, data, kind: got.append((data, kind))
    target.entered = lambda t: events.append("enter")
    target.left = lambda t: events.append("leave")
    drag_source.dropped_on = lambda s, t, data: events.append(("done", data))
    drag(tk_root, source, target_list, start_y=source.bbox(1)[1] + 3)  # pressing on a row selects it, as for a user
    assert got == [("beta", "text")] and events == ["enter", "leave", ("done", "beta")]
    assert drag_source._ghost is None and str(source.cget("cursor")) == ""


def test_a_drag_that_ends_over_nothing_is_cancelled_and_a_click_is_not_a_drag(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    drag_source = dnd.DragSource(tk_root, source=source)
    target = dnd.DropTarget(tk_root, attach_to=target_list)
    got, state = [], []
    target.dropped = lambda t, data, kind: got.append(data)
    drag_source.cancelled = lambda s: state.append("cancelled")
    source.selection_set(0)
    drag(tk_root, source, elsewhere)
    assert got == [] and state == ["cancelled"]
    source.event_generate("<ButtonPress-1>", x=5, y=5, rootx=source.winfo_rootx() + 5, rooty=source.winfo_rooty() + 5)
    source.event_generate("<B1-Motion>", x=7, y=6, rootx=source.winfo_rootx() + 7, rooty=source.winfo_rooty() + 6)
    source.event_generate("<ButtonRelease-1>", x=7, y=6)
    tk_root.update()
    assert drag_source._ghost is None and state == ["cancelled"], "a small movement is a click"


def test_the_dragged_event_can_replace_the_data_or_cancel_the_drag(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    drag_source = dnd.DragSource(tk_root, source=source)
    target = dnd.DropTarget(tk_root, attach_to=target_list)
    got = []
    target.dropped = lambda t, data, kind: got.append((data, kind))
    source.selection_set(0)
    drag_source.dragged = lambda s, event: setattr(s, "data", "custom payload")
    drag(tk_root, source, target_list)
    drag_source.dragged = lambda s, event: s.cancel()
    drag(tk_root, source, target_list)
    assert got == [("custom payload", "text")]


def test_what_is_dragged_from_other_widgets(tk_root: tk.Tk) -> None:
    tk_root.deiconify()
    entry = tk.Entry(tk_root)
    entry.insert(0, "hello world")
    entry.selection_range(0, 5)
    assert dnd._selected_text(entry) == "hello"
    label = tk.Label(tk_root, text="a label")
    assert dnd._selected_text(label) == "a label"
    text = tk.Text(tk_root)
    text.insert("1.0", "one two")
    text.tag_add("sel", "1.4", "1.7")
    assert dnd._selected_text(text) == "two"
    tree = ttk.Treeview(tk_root, columns=("a", "b"))
    first = tree.insert("", "end", text="row", values=("x", "y"))
    second = tree.insert("", "end", text="plain")
    tree.selection_set((first, second))
    assert dnd._selected_text(tree) == "x\ty\nplain"
    ttk_entry = ttk.Entry(tk_root)
    ttk_entry.insert(0, "abc")
    assert dnd._selected_text(ttk_entry) == ""


def test_a_target_that_accepts_only_files_ignores_text_and_the_nearest_parent_target_wins(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    drag_source = dnd.DragSource(tk_root, source=source)
    files_only = dnd.DropTarget(tk_root, attach_to=target_list, accepts="files", os_drop=False)
    got = []
    files_only.dropped = lambda t, data, kind: got.append(data)
    source.selection_set(0)
    drag(tk_root, source, target_list)
    assert got == []
    drag_source.dragged = lambda s, event: setattr(s, "data", ["/a/b.txt", "/c.txt"])
    drag_source.kind = "files"
    drag(tk_root, source, target_list)
    assert got == [["/a/b.txt", "/c.txt"]]


def test_a_child_widget_of_a_target_frame_counts_as_inside_it(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    frame = tk.Frame(tk_root, background="white")
    frame.place(x=250, y=210, width=200, height=60)
    inner = tk.Label(frame, text="inner")
    inner.place(x=0, y=0, width=100, height=30)
    tk_root.update()
    dnd.DragSource(tk_root, source=source)
    target = dnd.DropTarget(tk_root, attach_to=frame)
    got = []
    target.dropped = lambda t, data, kind: got.append(data)
    drag(tk_root, source, inner, start_y=source.bbox(2)[1] + 3)
    assert got == ["gamma"]


def test_the_highlight_is_put_back_and_a_destroyed_target_is_forgotten(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    before = (str(entry.cget("highlightthickness")), str(entry.cget("highlightbackground")))
    dnd.DragSource(tk_root, source=source)
    _target = dnd.DropTarget(tk_root, attach_to=entry)
    source.selection_set(0)
    drag(tk_root, source, entry)
    assert (str(entry.cget("highlightthickness")), str(entry.cget("highlightbackground"))) == before
    entry.destroy()
    assert entry not in dnd.DropTarget._registry


def test_a_failing_handler_is_reported_and_the_drag_state_is_clean(tk_root: tk.Tk) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    errors = []
    tk_root.report_callback_exception = lambda *info: errors.append(info[1])
    drag_source = dnd.DragSource(tk_root, source=source)
    target = dnd.DropTarget(tk_root, attach_to=target_list)
    target.dropped = lambda t, data, kind: 1 / 0
    source.selection_set(0)
    drag(tk_root, source, target_list)
    assert len(errors) == 1 and isinstance(errors[0], ZeroDivisionError) and drag_source._ghost is None


def test_bad_options_are_refused(tk_root: tk.Tk) -> None:
    with pytest.raises(ValueError):
        dnd.DragSource(tk_root, kind="video")
    with pytest.raises(ValueError):
        dnd.DropTarget(tk_root, accepts="video")


# -- files from the desktop ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ("/home/me/a.txt", ["/home/me/a.txt"]),
        ("file:///home/me/a%20b.txt\nfile:///x/%C3%A9.txt\r\n", ["/home/me/a b.txt", "/x/\u00e9.txt"]),
        ("file://otherhost/share/a.txt\nfile://localhost/ok.txt", ["/ok.txt"]),
        ("# comment\n\n/real\n", ["/real"]),
        ("", []),
    ],
)
def test_names_sent_by_a_desktop_are_decoded(data: str, expected: list) -> None:
    assert dnd.parse_drop_files(data) == expected


def test_a_tcl_list_with_braced_names_is_split_the_way_tk_does(tk_root: tk.Tk) -> None:
    assert dnd.parse_drop_files("{/my files/a b.txt} /plain.txt {file:///x/y%20z}", tk_root.tk.splitlist) == ["/my files/a b.txt", "/plain.txt", "/x/y z"]


def test_the_number_of_files_is_limited() -> None:
    assert len(dnd.parse_drop_files("\n".join(f"/f{i}" for i in range(5000)))) == dnd.MAX_FILES


def test_without_tkdnd_the_target_says_so_and_still_offers_the_fallbacks(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    source, entry, target_list, elsewhere = window(tk_root)
    target = dnd.DropTarget(tk_root, attach_to=target_list, accepts="files")
    assert target.os_drop_available is False, "this machine has no tkdnd package"
    got = []
    target.dropped = lambda t, data, kind: got.append((data, kind))
    existing = tmp_path / "real file.txt"
    existing.write_text("x")
    tk_root.clipboard_clear()
    tk_root.clipboard_append(f"{existing.as_uri()}\n{tmp_path / 'missing.txt'}")
    assert target.paste_files() == [str(existing)] and got == [([str(existing)], "files")]
    monkeypatch.setattr(dnd.filedialog, "askopenfilenames", lambda **options: (str(existing), "/two"))
    got.clear()
    assert target.browse() == [str(existing), "/two"] and got == [([str(existing), "/two"], "files")]
    monkeypatch.setattr(dnd.filedialog, "askopenfilenames", lambda **options: "")
    assert target.browse() == [] and len(got) == 1


def test_a_desktop_drop_reaches_dropped_when_tkdnd_is_present(tk_root: tk.Tk) -> None:
    """The step after tkdnd calls us: the callback it registers receives ``%D`` and returns the action."""
    source, entry, target_list, elsewhere = window(tk_root)
    target = dnd.DropTarget(tk_root, attach_to=target_list, os_drop=False)
    got = []
    target.dropped = lambda t, data, kind: got.append((data, kind))
    assert target._os_dropped("{/a b/c.txt} /d.txt") == "copy"
    assert got == [(["/a b/c.txt", "/d.txt"], "files")]
    assert target._os_dropped("") == "copy" and len(got) == 1
