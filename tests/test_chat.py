"""ChatView: bubbles and days, scrolling, older messages, selection and links, typing, the composer, 5 000 messages."""

from __future__ import annotations

import datetime as dt
import gc
import tkinter as tk
import weakref
from pathlib import Path
from typing import Any

import pytest

from tkraft import chat, theme
from tkraft.chat import ChatView, links_in, wrap_offsets

NOW = dt.datetime(2030, 3, 15, 14, 30)


def show(root: tk.Tk, messages: Any = (), style: str = "", mode: str = "light", contrast: str = "", height: int = 400, **options: Any) -> ChatView:
    if style:
        theme.attach(root, {"style": style, "mode": mode, **({"contrast": contrast} if contrast else {})})
    root.deiconify()
    root.geometry(f"420x{height}")
    options.setdefault("clock", lambda: NOW)
    view = ChatView(root, messages, **options)
    view.pack(fill="both", expand=True)
    root.update()
    return view


def history(count: int, **more: Any) -> list[dict[str, Any]]:
    return [{"text": f"message {number}", "author": "Ada", "time": NOW - dt.timedelta(seconds=count - number), **more} for number in range(count)]


def texts(view: ChatView, tag: str) -> list[str]:
    view.update()
    canvas = view.view
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag(tag) if canvas.type(item) == "text"]


def places(view: ChatView) -> dict[str, float]:
    """Where the text of each message in view is on the screen."""
    view.update()
    canvas = view.view
    return {canvas.itemcget(item, "text"): canvas.coords(item)[1] for item in canvas.find_withtag("text")}


def middle(view: ChatView, text: str) -> tuple[int, int, list[int]]:
    canvas = view.view
    view.update()
    item = next(item for item in canvas.find_withtag("text") if canvas.itemcget(item, "text") == text)
    box = canvas.bbox(item)
    return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2, list(box)


def pointer(view: ChatView, sequence: str, x: int, y: int, **more: Any) -> None:
    view.view.event_generate(sequence, x=x, y=y, **more)
    view.update()


def key(view: ChatView, sequence: str, widget: tk.Misc | None = None) -> None:
    widget = widget or view.view
    widget.focus_force()
    view.update()
    widget.event_generate(sequence)
    view.update()


def clipboard(view: ChatView) -> str:
    return view.clipboard_get()


def test_lines_break_at_spaces_and_line_ends_and_a_long_word_is_cut() -> None:
    def lines(text: str, width: int) -> list[str]:
        return [text[start:end] for start, end in wrap_offsets(text, width, len)]

    assert lines("one two three", 7) == ["one two", "three"]
    assert lines("one\n\ntwo", 20) == ["one", "", "two"]
    assert lines("abcdefghij kl", 4) == ["abcd", "efgh", "ij", "kl"]
    assert lines("a   b", 20) == ["a   b"]
    assert lines("", 5) == [""]
    assert "".join(lines("x" * 100_000, 50)) == "x" * 100_000


def test_links_are_found_without_the_punctuation_after_them() -> None:
    def found(text: str) -> list[str]:
        return [text[a:b] for a, b in links_in(text)]

    assert found("see https://a.org/x, or (http://b.org/y_(z)). Write mailto:a@b.org!") == ["https://a.org/x", "http://b.org/y_(z)", "mailto:a@b.org"]
    assert found("ftp://x javascript:alert(1) https:// word") == []


def test_own_and_other_messages_stand_apart_with_names_avatars_days_and_states(tk_root: tk.Tk) -> None:
    view = show(tk_root, height=600)
    view.add("yesterday", author="Ada Lovelace", time=NOW - dt.timedelta(days=1))
    view.add("today", author="Ada Lovelace")
    view.add("again", author="Ada Lovelace")
    mine = view.add("mine", own=True, status="sending")
    assert texts(view, "day") == ["Yesterday", "Today"]
    assert texts(view, "name") == ["Ada Lovelace", "Ada Lovelace"]  # one for each day; not for the one that follows closely
    assert len(view.view.find_withtag("avatar")) == 4  # two discs and two sets of initials
    canvas = view.view
    other, own = canvas.bbox(f"m{mine - 1}"), canvas.bbox(f"m{mine}")
    assert other[0] < canvas.winfo_width() / 2 < own[0] + (own[2] - own[0]) / 2 + 100 and own[2] > canvas.winfo_width() - 20 and other[0] < 60
    assert texts(view, f"m{mine}")[-1] == "14:30 \u00b7 Sending\u2026"
    view.set_status(mine, "failed")
    assert texts(view, f"m{mine}")[-1] == "14:30 \u00b7 Not sent"
    view.set_status(999, "read")
    view.remove(mine)
    view.remove(mine)
    assert [message.text for message in view.messages] == ["yesterday", "today", "again"] and view.get(mine) is None


def test_it_stays_at_the_end_only_while_the_reader_is_there(tk_root: tk.Tk) -> None:
    view = show(tk_root, history(40))
    assert view.at_end and "message 39" in texts(view, "text")
    view.add("newest", author="Ada")
    assert "newest" in texts(view, "text")
    view.view.scroll("moveto", "0.3")
    view.update()
    assert not view.at_end
    before = places(view)
    view.add("while reading", author="Ada")
    view.add("and another", author="Ada")
    assert places(view) == before
    assert texts(view, "missed") == ["2 new messages \u2193"]
    box = view.view.bbox("missed")
    pointer(view, "<ButtonPress-1>", (box[0] + box[2]) // 2, (box[1] + box[3]) // 2)
    assert view.at_end and "and another" in texts(view, "text") and not view.view.find_withtag("missed")
    view.view.scroll("moveto", "0.3")
    view.add("my own", own=True)
    assert view.at_end and "my own" in texts(view, "text")


def test_a_few_messages_sit_at_the_bottom(tk_root: tk.Tk) -> None:
    view = show(tk_root, history(1))
    assert places(view)["message 0"] > view.view.winfo_height() - 100


def test_older_messages_come_in_above_without_moving_the_view(tk_root: tk.Tk) -> None:
    asked: list[int] = []
    view = show(tk_root, history(30), on_load_older=lambda: asked.append(1))
    assert asked == []
    view.view.scroll("moveto", "0")
    for _ in range(5):
        view.update()
    assert asked == [1] and texts(view, "loading") == ["Loading older messages\u2026"]
    before = places(view)
    view.prepend([{"text": f"older {n}", "author": "Ada", "time": NOW - dt.timedelta(days=2)} for n in range(20)])
    after = places(view)
    shared = set(before) & set(after)
    assert len(shared) >= 3 and {name: after[name] for name in shared} == {name: before[name] for name in shared}
    assert [message.text for message in view.messages][:2] == ["older 0", "older 1"] and asked == [1]
    view.view.scroll("moveto", "0")
    for _ in range(5):
        view.update()
    assert asked == [1, 1]
    view.prepend([], more=False)
    view.view.scroll("moveto", "0")
    view.update()
    assert asked == [1, 1] and not view.view.find_withtag("loading")


def test_nothing_older_does_not_ask_again_until_the_reader_scrolls(tk_root: tk.Tk) -> None:
    asked: list[int] = []
    view = show(tk_root, on_load_older=lambda: (asked.append(1), view.prepend([])))
    tk_root.update()
    for _ in range(10):
        view.update()
    assert asked == [1]


def test_a_loader_that_fails_is_reported_and_can_be_tried_again(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _k, error, _t: errors.append(error))

    def fail() -> None:
        raise OSError("offline")

    view = show(tk_root, history(30), on_load_older=fail)
    for count in (1, 2):
        view.view.scroll("moveto", "0")
        for _ in range(5):
            view.update()
        assert [str(error) for error in errors] == ["offline"] * count


def test_resizing_keeps_the_message_being_read(tk_root: tk.Tk) -> None:
    view = show(tk_root, [{"text": f"message {n} " + "with a few more words " * 3, "author": "A"} for n in range(30)])
    view.view.scroll("moveto", "0.5")
    view.update()
    first = view.view._anchor()
    tk_root.geometry("300x400")
    tk_root.update()
    tk_root.update()
    assert view.view._anchor() == first


def test_dragging_selects_text_and_ctrl_c_copies_it(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.add("hello wonderful world", author="Ada")
    view.add("second message", author="Bo")
    _x, y, box = middle(view, "hello wonderful world")
    pointer(view, "<ButtonPress-1>", box[0] + 1, y)
    pointer(view, "<B1-Motion>", box[2], y, state=0x100)
    pointer(view, "<ButtonRelease-1>", box[2], y)
    assert view.selected_text() == "hello wonderful world"
    assert view.view.find_withtag("selected")
    key(view, "<Control-c>")
    assert clipboard(view) == "hello wonderful world"
    _x, y2, box2 = middle(view, "second message")
    pointer(view, "<ButtonPress-1>", box[0] + 1, y, time=10_000)
    pointer(view, "<B1-Motion>", box2[2], y2, state=0x100)
    assert view.selected_text() == "Ada: hello wonderful world\nBo: second message"
    key(view, "<Escape>")
    assert view.selected_text() == ""
    key(view, "<Control-a>")
    assert view.selected_text().endswith("Bo: second message")


def test_double_click_takes_a_word_and_three_the_message(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.add("alpha beta gamma", author="Ada")
    _x, y, box = middle(view, "alpha beta gamma")
    font = view.view.font()
    x = box[0] + font.measure("alpha be")
    for number, wanted in enumerate(("", "beta", "alpha beta gamma")):
        pointer(view, "<ButtonPress-1>", x, y, time=1000 + number * 100)
        pointer(view, "<ButtonRelease-1>", x, y)
        assert view.selected_text() == wanted


def test_a_click_on_a_link_opens_it_and_a_drag_over_it_does_not(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    view = show(tk_root, on_link=opened.append)
    view.add("go to https://example.org/a now", author="Ada")
    x, y, box = middle(view, "https://example.org/a")
    pointer(view, "<ButtonPress-1>", x, y, time=100)
    pointer(view, "<ButtonRelease-1>", x, y)
    assert opened == ["https://example.org/a"]
    pointer(view, "<ButtonPress-1>", x, y, time=200)  # the second click of a double click selects
    pointer(view, "<ButtonRelease-1>", x, y)
    assert opened == ["https://example.org/a"] and view.selected_text()
    pointer(view, "<ButtonPress-1>", box[0] + 1, y, time=5000)
    pointer(view, "<B1-Motion>", box[2], y, state=0x100)
    pointer(view, "<ButtonRelease-1>", box[2], y)
    assert opened == ["https://example.org/a"] and view.selected_text() == "https://example.org/a"


def test_the_keys_walk_the_messages_open_links_and_copy(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    view = show(tk_root, history(30), on_link=opened.append)
    view.add("two https://a.org and https://b.org", author="Ada")
    view.add("last", author="Ada")
    key(view, "<Down>")
    assert view.view.current == view.messages[-1].id and view.view.find_withtag("ring")
    key(view, "<Up>")
    key(view, "<Right>")
    key(view, "<Right>")
    key(view, "<Return>")
    assert opened == ["https://b.org"]
    key(view, "<Control-c>")
    assert clipboard(view) == "two https://a.org and https://b.org"
    key(view, "<Home>")
    assert not view.at_end and "message 0" in texts(view, "text")
    key(view, "<End>")
    assert view.at_end
    key(view, "<Prior>")
    assert not view.at_end
    key(view, "<Next>")
    assert view.at_end


def test_right_click_offers_copy(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.add("copy me", author="Ada")
    x, y, _box = middle(view, "copy me")
    pointer(view, "<ButtonPress-3>", x, y, rootx=view.winfo_rootx() + x, rooty=view.winfo_rooty() + y)
    assert view.view.menu.is_open
    view.view.menu.close()
    view.view.menu.items[0].command()
    assert clipboard(view) == "copy me"


def test_the_typing_line_names_who_writes(tk_root: tk.Tk) -> None:
    view = show(tk_root, history(30))
    view.typing = "Ada"
    assert texts(view, "typing_text") == ["Ada is typing"] and view.at_end
    view.typing = ["Ada", "Bo"]
    assert texts(view, "typing_text") == ["Ada and Bo are typing"]
    view.typing = ["Ada", "Bo", "Cy"]
    assert texts(view, "typing_text") == ["Several people are typing"] and view.typing == ["Ada", "Bo", "Cy"]
    view.typing = []
    view.update()
    assert not view.view.find_withtag("typing") and view.view._dots is None


def test_the_composer_sends_with_enter_and_the_button(tk_root: tk.Tk) -> None:
    sent: list[str] = []
    accept = [True]

    def send(text: str) -> bool:
        sent.append(text)
        return accept[0]

    view = show(tk_root, on_send=send)
    assert view.send_button.state == "disabled"
    view.composer.text.focus_force()
    view.composer.text.insert("end", "hi")
    view.update()
    assert view.send_button.state == "normal"
    view.composer.text.event_generate("<Return>")
    view.update()
    assert sent == ["hi"] and view.composer.value == ""
    view.composer.value = "   "
    view.send()
    assert sent == ["hi"] and view.send_button.state == "disabled"
    accept[0] = False
    view.composer.value = "keep me"
    view.update()
    view.send_button.invoke()
    assert sent[-1] == "keep me" and view.composer.value == "keep me"


def test_disabled_ignores_the_user(tk_root: tk.Tk) -> None:
    sent, opened = [], []
    view = show(tk_root, on_send=sent.append, on_link=opened.append)
    view.add("https://a.org", author="Ada")
    view.composer.value = "text"
    view.set_enabled(False)
    view.update()
    view.send()
    x, y, _box = middle(view, "https://a.org")
    pointer(view, "<ButtonPress-1>", x, y)
    pointer(view, "<ButtonRelease-1>", x, y)
    key(view, "<Return>")
    assert sent == [] and opened == [] and view.send_button.state == "disabled" and view.composer.state == "disabled"
    view.add("still arrives")
    assert "still arrives" in texts(view, "text")


def test_odd_text_is_shown_and_a_removed_message_cannot_be_dragged(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _k, error, _t: errors.append(error))
    view = show(tk_root)
    view.add("smile \U0001F600 nul \x00 end\r\ntab\there", author="\U0001F600")
    number = view.add("to be removed", author="Ada")
    assert {"smile \U0001F600 nul \ufffd end", "tab    here"} <= set(texts(view, "text"))
    _x, y, box = middle(view, "to be removed")
    pointer(view, "<ButtonPress-1>", box[0] + 1, y)
    view.view.event_generate("<ButtonRelease-1>", x=box[0] + 1, y=y)
    view.remove(number)
    view.view.event_generate("<ButtonPress-1>", x=box[0] + 1, y=y)
    view.view.event_generate("<B1-Motion>", x=box[2], y=y, state=0x100)
    view.update()
    assert errors == []


def test_without_a_composer(tk_root: tk.Tk) -> None:
    view = show(tk_root, composer=False)
    assert view.composer is None
    view.send()
    view.focus_set()
    assert texts(view, "empty") == ["No messages yet"]
    view.clear()


def test_five_thousand_messages_draw_only_what_is_near(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    view = show(tk_root, history(5000))
    assert len(view.view.find_withtag("bubble")) < 200 and len(view.view.find_withtag("text")) < 20
    wrapped: list[str] = []
    real = chat.wrap_offsets
    monkeypatch.setattr(chat, "wrap_offsets", lambda text, width, measure: wrapped.append(text) or real(text, width, measure))
    view.add("one more", author="Ada")
    view.view.scroll("moveto", "0.5")
    view.update()
    assert wrapped == ["one more"]  # the others are not measured again
    shown = texts(view, "text")
    assert any(text.startswith("message 2") for text in shown) and len(shown) < 20
    view.view.scroll("moveto", "0")
    assert "message 0" in texts(view, "text")


def test_a_huge_message_is_cut_on_screen_and_copied_whole(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    text = "word " * 20_000
    number = view.add(text, author="Ada")
    view.update()
    assert len(view.view._shapes[number].lines) < 1000
    view.view.current = number
    view.copy()
    assert clipboard(view) == text


def test_a_picture_that_is_missing_or_broken_shows_the_initials(tk_root: tk.Tk, tmp_path: Path) -> None:
    broken = tmp_path / "broken.png"
    broken.write_bytes(b"not a picture")
    view = show(tk_root)
    view.add("a", author="Ada", picture=str(broken))
    view.add("b", author="Bo", picture=str(tmp_path / "none.png"))
    assert "A" in texts(view, "avatar") and "B" in texts(view, "avatar")
    good = tmp_path / "good.png"
    image = tk.PhotoImage(master=tk_root, width=8, height=8)
    image.put("#ff0000", to=(0, 0, 8, 8))
    image.write(str(good), format="png")
    view.clear()
    view.add("c", author="Cy", picture=str(good))
    view.update()
    assert any(view.view.type(item) == "image" for item in view.view.find_withtag("avatar")) and texts(view, "avatar") == []


@pytest.mark.parametrize("wrong", [None, "", "   ", 5, {"text": "a", "colour": "red"}, {"text": "a", "status": "gone"}, {"text": "a", "time": "noon"}])
def test_wrong_messages_are_refused(tk_root: tk.Tk, wrong: Any) -> None:
    with pytest.raises(ValueError):
        ChatView(tk_root, [wrong])


def test_wrong_arguments(tk_root: tk.Tk) -> None:
    for options in ({"on_send": 1}, {"state": "off"}, {"clock": 3}):
        with pytest.raises(ValueError):
            ChatView(tk_root, **options)
    view = ChatView(tk_root)
    with pytest.raises(ValueError):
        view.set_status(1, "lost")


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "light", ""), ("modern", "dark", ""), ("win95", "light", ""), ("beos", "light", ""), ("modern", "dark", "high")])
def test_styles(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch, style: str, mode: str, contrast: str) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _k, error, _t: errors.append(error))
    view = show(tk_root, history(5) + [{"text": "see https://a.org", "own": True, "status": "read"}], style, mode, contrast)
    view.typing = "Ada"
    view.select_all()
    view.update()
    theme.get(tk_root).set_mode("dark" if mode == "light" else "light")
    tk_root.update()
    assert view.view.find_withtag("bubble") and errors == []


def test_a_destroyed_view_leaves_nothing_behind(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda _k, error, _t: errors.append(error))
    theme.attach(tk_root, {})
    view = show(tk_root, history(3))
    view.typing = "Ada"
    view.update()
    reference = weakref.ref(view.view)
    view.destroy()
    del view
    for _ in range(5):
        tk_root.update()
        tk_root.after(100)
    gc.collect()
    assert reference() is None and errors == []


def test_a_malformed_address_from_somebody_does_not_break_the_view(tk_root: tk.Tk) -> None:
    text = "see http://[abc or http://a]b and https://example.org"
    assert [text[start:end] for start, end in links_in(text)] == ["https://example.org"]
    view = show(tk_root, [{"text": text, "author": "Eve"}])
    assert "".join(texts(view, "link")) == "https://example.org"


def test_an_address_that_is_cut_off_on_screen_is_not_a_link(tk_root: tk.Tk) -> None:
    opened: list[str] = []
    view = show(tk_root, on_link=opened.append)
    number = view.add("x " * 4995 + "https://example.org/a/very/long/path", author="Eve")
    view.update()
    key(view, "<Up>")
    assert view.view.current == number
    key(view, "<Return>")
    assert opened == []


def test_a_new_message_that_is_taken_back_is_no_longer_counted(tk_root: tk.Tk) -> None:
    view = show(tk_root, history(40))
    view.view.scroll("moveto", "0.2")
    view.update()
    first, second = view.add("one", author="Ada"), view.add("two", author="Ada")
    view.remove(view.messages[0].id)  # an old one: the count stays
    assert view.view.missed == 2
    view.remove(second)
    assert view.view.missed == 1
    view.remove(first)
    assert view.view.missed == 0 and not texts(view, "missed")


def test_copying_several_messages_keeps_colons_and_indentation(tk_root: tk.Tk) -> None:
    view = show(tk_root, [{"text": ":-) first"}, {"text": "    indented"}, {"text": "last", "author": "Ada"}])
    view.select_all()
    assert view.selected_text() == ":-) first\n    indented\nAda: last"


def test_half_a_surrogate_pair_in_a_message_is_replaced(tk_root: tk.Tk) -> None:
    view = show(tk_root)
    view.add("bad \ud800 text", author="Eve \udfff")
    view.add("pair \ud83d\ude00", own=True)
    assert "bad \ufffd text" in texts(view, "text")
    assert view.messages[0].author == "Eve \ufffd" and view.messages[1].text == "pair \U0001f600"
    view.typing = "Eve \udfff"
    view.update()
    view.select_all()
    view.copy()
    assert "bad \ufffd text" in tk_root.clipboard_get()
