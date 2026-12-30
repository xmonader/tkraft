"""NotificationCentre: order and days, unread count, actions, the limit, threads, toasts, keys and clicks."""

from __future__ import annotations

import datetime as dt
import gc
import threading
import tkinter as tk
import weakref
from typing import Any

import pytest

from tkraft import look, theme, toast
from tkraft.notifications import NotificationCentre, day_label

NOW = dt.datetime(2030, 3, 15, 14, 30)


def show(root: tk.Tk, style: str = "", mode: str = "light", contrast: str = "", height: int = 500, **options: Any) -> NotificationCentre:
    if style:
        theme.attach(root, {"style": style, "mode": mode, **({"contrast": contrast} if contrast else {})})
    root.deiconify()
    root.geometry(f"400x{height}")
    options.setdefault("clock", lambda: NOW)
    centre = NotificationCentre(root, **options)
    centre.pack(fill="both", expand=True)
    root.update()
    return centre


def texts(centre: NotificationCentre, tag: str) -> list[str]:
    centre.update()
    canvas = centre.history
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag(tag) if canvas.type(item) == "text"]


def click(centre: NotificationCentre, tag: str, index: int = 0) -> None:
    centre.update()
    canvas = centre.history
    box = canvas.bbox(canvas.find_withtag(tag)[index])
    x, y = (box[0] + box[2]) // 2, (box[1] + box[3]) // 2
    canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    canvas.event_generate("<ButtonRelease-1>", x=x, y=y)
    canvas.update()


def key(centre: NotificationCentre, sequence: str) -> None:
    centre.history.focus_force()
    centre.update()
    centre.history.event_generate(sequence)
    centre.update()


def test_the_day_headings() -> None:
    today = NOW.date()
    assert day_label(today, today) == "Today"
    assert day_label(dt.date(2030, 3, 14), today) == "Yesterday"
    assert day_label(dt.date(2030, 3, 12), today) == "Tuesday 12 March"
    assert day_label(dt.date(2029, 12, 31), today) == "Monday 31 December 2029"


def test_entries_stand_by_day_and_the_newest_first(tk_root: tk.Tk) -> None:
    centre = show(tk_root, height=900)
    assert texts(centre, "all") == ["No notifications"]
    centre.post("old", time=NOW - dt.timedelta(days=3))
    centre.post("now")
    centre.post("yesterday", time=NOW - dt.timedelta(days=1))
    centre.post("earlier", time=NOW - dt.timedelta(hours=2))
    assert [entry.title for entry in centre.entries] == ["now", "earlier", "yesterday", "old"]
    assert texts(centre, "day") == ["Today", "Yesterday", "Tuesday 12 March"]
    assert texts(centre, "title") == ["now", "earlier", "yesterday", "old"]
    assert texts(centre, "time")[:2] == ["14:30", "12:30"]


def test_the_clock_decides_the_day_after_a_refresh(tk_root: tk.Tk) -> None:
    now = [NOW]
    centre = show(tk_root, clock=lambda: now[0])
    centre.post("one")
    now[0] += dt.timedelta(days=1)
    centre.refresh()
    assert texts(centre, "day") == ["Yesterday"]


def test_a_time_with_a_zone_can_stand_beside_one_without(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    centre.post("zoned", time=dt.datetime(2030, 3, 15, 9, tzinfo=dt.UTC))
    centre.post("plain")
    assert all(entry.time.tzinfo is None for entry in centre.entries) and len(centre.entries) == 2


def test_unread_count_drives_a_badge_and_reading_lowers_it(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    counts: list[int] = []
    centre.on_change = counts.append
    first = centre.post("a")
    second = centre.post("b")
    centre.update()
    assert counts == [1, 2] and centre.value == 2 and len(centre.history.find_withtag("dot")) == 2
    centre.mark_read(first)
    centre.mark_read(first)
    centre.mark_read(12345)
    assert counts == [1, 2, 1] and centre.get(first).read and not centre.get(second).read
    centre.mark_read(first, False)
    centre.read_button.invoke()
    centre.update()
    assert counts[-1] == 0 and not centre.history.find_withtag("dot")
    assert centre.read_button.state == "disabled"
    centre.clear_button.invoke()
    assert centre.entries == [] and centre.clear_button.state == "disabled"


def test_clicking_opens_runs_an_action_or_removes(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    opened, ran = [], []
    centre.on_open = lambda entry: opened.append((entry.title, entry.read))
    a = centre.post("first", "text", time=NOW - dt.timedelta(minutes=1))
    b = centre.post("second", actions=[("Retry", lambda: ran.append(1)), ("Details", lambda: ran.append(2))])
    click(centre, "action", 3)  # the text of the second button
    assert ran == [2] and centre.get(b).read and opened == []
    click(centre, f"e{a}")
    assert opened == [("first", True)] and centre.unread == 0
    click(centre, f"x{a}")
    assert [entry.id for entry in centre.entries] == [b]
    with pytest.raises(ValueError):
        centre.activate(b, 5)
    centre.activate(99)


def test_the_keys_move_press_mark_and_remove(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    opened, ran = [], []
    centre.on_open = lambda entry: opened.append(entry.title)
    for name in ("c", "b"):
        centre.post(name, time=NOW - dt.timedelta(minutes=ord(name)))
    centre.post("a", actions=[("One", lambda: ran.append("one")), ("Two", lambda: ran.append("two"))], time=NOW)
    key(centre, "<Down>")
    key(centre, "<Return>")
    assert opened == ["b"]
    key(centre, "<Up>")
    key(centre, "<Right>")
    key(centre, "<Right>")
    key(centre, "<Right>")
    assert centre.history.find_withtag("ring")
    key(centre, "<space>")
    assert ran == ["two"]
    key(centre, "<m>")
    assert not centre.entries[0].read
    key(centre, "<End>")
    key(centre, "<Delete>")
    assert [entry.title for entry in centre.entries] == ["a", "b"] and centre.history.current == centre.entries[-1].id
    key(centre, "<Home>")
    key(centre, "<Delete>")
    key(centre, "<Delete>")
    key(centre, "<Delete>")
    assert centre.entries == []


def test_a_disabled_centre_ignores_the_user_but_takes_posts(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    opened: list[Any] = []
    centre.on_open = opened.append
    centre.post("a")
    centre.set_enabled(False)
    centre.post("b")
    click(centre, "title")
    key(centre, "<Delete>")
    assert opened == [] and len(centre.entries) == 2 and centre.read_button.state == centre.clear_button.state == "disabled"
    centre.configure(state="normal")
    assert centre.read_button.state == "normal"


def test_only_the_limit_is_kept_the_oldest_go(tk_root: tk.Tk) -> None:
    centre = show(tk_root, limit=3)
    for number in range(10):
        centre.post(f"n{number}")
    centre.post("ancient", time=NOW - dt.timedelta(days=9))
    assert [entry.title for entry in centre.entries] == ["n9", "n8", "n7"] and centre.unread == 3


def test_only_what_is_in_view_is_drawn_and_it_scrolls(tk_root: tk.Tk) -> None:
    centre = show(tk_root, limit=2000, height=300)
    for number in range(2000):
        centre.post(f"entry {number}")
    centre.update()
    assert len(centre.history.find_withtag("title")) < 10 and centre.bar.winfo_ismapped()
    centre.history.scroll("moveto", "1.0")
    centre.update()
    assert "entry 0" in texts(centre, "title")
    centre.history.scroll("moveto", "0")
    key(centre, "<End>")
    assert "entry 0" in texts(centre, "title")


def test_a_new_entry_does_not_move_what_is_being_read(tk_root: tk.Tk) -> None:
    centre = show(tk_root, height=300)
    for number in range(20):
        centre.post(f"entry {number}", time=NOW - dt.timedelta(minutes=30 - number))
    centre.history.scroll("moveto", "0.5")
    centre.update()

    def places() -> dict[str, float]:
        canvas = centre.history
        return {canvas.itemcget(item, "text"): canvas.coords(item)[1] for item in canvas.find_withtag("title")}

    before = places()
    centre.post("new")
    centre.update()
    after = places()
    assert {name: after[name] for name in before if name in after} == {name: before[name] for name in before if name in after}
    assert len(set(before) & set(after)) >= 2


def test_long_text_is_shortened_and_kept_whole(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    centre.post("x" * 5000, "y " * 5000)
    assert len(texts(centre, "title")[0]) <= 201 and len(texts(centre, "text")[0]) <= 601
    assert len(centre.entries[0].text) == 10_000


@pytest.mark.parametrize(("options", "message"), [
    (dict(title=""), "title or a text"), (dict(title=None), "title or a text"), (dict(title="a", kind="bad"), "kind"),
    (dict(title="a", actions=[("x", 1)]), "actions"), (dict(title="a", actions=[("x", print)] * 4), "actions"),
    (dict(title="a", time="noon"), "datetime"),
])
def test_wrong_posts_are_refused(tk_root: tk.Tk, options: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        show(tk_root).post(**options)


@pytest.mark.parametrize("options", [dict(limit=0), dict(limit=True), dict(clock=5), dict(toast="yes"), dict(state="off")])
def test_wrong_options_are_refused(tk_root: tk.Tk, options: dict[str, Any]) -> None:
    with pytest.raises(ValueError):
        NotificationCentre(tk_root, **options)


def test_posting_from_threads(tk_root: tk.Tk) -> None:
    centre = show(tk_root, limit=500)
    numbers: list[int] = []

    def work() -> None:
        numbers.extend(centre.post("from a thread") for _ in range(50))

    workers = [threading.Thread(target=work) for _ in range(4)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    assert centre.entries == []  # nothing is done on the worker's thread
    for _ in range(500):
        tk_root.update()
        if len(centre.entries) == 200:
            break
        tk_root.after(5)
    assert len(centre.entries) == 200 and len(set(numbers)) == 200 == centre.unread
    late = threading.Thread(target=lambda: centre.post("late"))
    centre.destroy()
    late.start()
    late.join()
    for _ in range(20):
        tk_root.update()
        tk_root.after(5)


def test_a_toast_shows_each_new_entry_and_leads_to_it(tk_root: tk.Tk) -> None:
    toaster = toast.Toast(tk_root, animated=False, duration=0)
    centre = show(tk_root, toast=toaster)
    ran: list[int] = []
    number = centre.post("Title", "Body", kind="error", actions=[("Retry", lambda: ran.append(1))])
    centre.post("Only a title", toast=False)
    tk_root.update()
    assert [(kind, text) for _n, kind, text in toaster.history] == [("error", "Body")]
    item = toaster._shown[0]
    assert item.title == "Title" and item.action is not None
    item.action[1]()
    assert ran == [1] and centre.get(number).read


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "light", ""), ("modern", "dark", ""), ("win95", "light", ""), ("beos", "light", ""), ("modern", "dark", "high")])
def test_styles(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, style: str, mode: str, contrast: str) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _k, error, _t: errors.append(error))
    centre = show(tk_root, style, mode, contrast)
    centre.post("a", "b", actions=[("Go", print)])
    centre.update()
    assert str(centre.caption.cget("foreground")) == look.colours(centre)["text"]
    theme.get(tk_root).set_mode("dark" if mode == "light" else "light")
    tk_root.update()
    assert str(centre.caption.cget("foreground")) == look.colours(centre)["text"] and errors == []


def test_a_destroyed_centre_is_freed(tk_root: tk.Tk) -> None:
    theme.attach(tk_root, {})
    centre = show(tk_root)
    centre.post("a")
    reference = weakref.ref(centre)
    centre.destroy()
    del centre
    for _ in range(5):
        tk_root.update()
    gc.collect()
    assert reference() is None


def test_half_a_surrogate_pair_in_a_notification_is_replaced(tk_root: tk.Tk) -> None:
    centre = show(tk_root)
    centre.post("bad \ud800 title", "text \udfff", actions=[("go \udc00", lambda: None)])
    assert texts(centre, "title") == ["bad \ufffd title"]
    assert texts(centre, "text") == ["text \ufffd"]
    assert "go \ufffd" in texts(centre, "action")
