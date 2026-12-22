"""Menu bar, status bar, application window and splash screen, driven with real Tk events."""

from __future__ import annotations

import json
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from tkraft import theme
from tkraft import window as parts
from tkraft.actions import Action
from tkraft.feedback import ProgressBar
from tkraft.navigation import MenuItem
from tkraft.settings import Settings
from tkraft.window import ActionItem, AppWindow, MenuBar, RadioItem, SplashScreen, StatusBar


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x500+0+0")
    tk_root.update()
    tk_root.focus_force()
    tk_root.update()
    return tk_root


def pump(root: tk.Misc, until: Callable[[], Any] = lambda: False, seconds: float = 3.0) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end and not until():
        root.update()
        time.sleep(0.005)


def make_bar(window: tk.Tk) -> tuple[MenuBar, tk.Text, list[Any]]:
    ran: list[Any] = []
    bar = MenuBar(window)
    bar.pack(fill="x")
    bar.add_menu("&File", [MenuItem("Open", lambda: ran.append("open"), icon="folder", shortcut="Ctrl+O"),
                           MenuItem("Recent", items=[MenuItem("a.txt", lambda: ran.append("a"), shortcut="Ctrl+1"), MenuItem("b.txt", lambda: ran.append("b"))]),
                           MenuItem("Print", lambda: ran.append("print"), enabled=False, shortcut="Ctrl+P")])
    bar.add_menu("&Edit", [MenuItem("Delete", lambda: ran.append("delete"), shortcut="Delete"), MenuItem("Find", lambda: ran.append("find"), shortcut="F3")])
    bar.add_menu("&Off", [MenuItem("x", lambda: ran.append("x"), shortcut="Ctrl+J")], enabled=False)
    bar.add_menu("&View", [MenuItem("Zoom", lambda: ran.append("zoom"), shortcut="Ctrl++")])
    text = tk.Text(window, height=4)
    text.pack(fill="both", expand=True)
    window.update()
    text.focus_force()
    window.update()
    return bar, text, ran


def key(window: tk.Tk, *names: str) -> None:
    """Press keys where the keyboard is, as the user does."""
    for name in names:
        holder = window.tk.call("focus")
        window.tk.call("event", "generate", holder, f"<{name}>")
        window.update()


def open_names(bar: MenuBar) -> list[str]:
    return [menu.text for menu in (*bar.menus, bar._more) if menu.is_open]


# -- menu bar ------------------------------------------------------------------------------------------------


def test_f10_and_alt_alone_go_to_the_bar_and_back(window: tk.Tk) -> None:
    bar, text, _ = make_bar(window)
    key(window, "F10")
    assert bar.active and window.focus_get() is bar.menus[0]._title
    key(window, "F10")
    assert not bar.active and window.focus_get() is text
    key(window, "KeyPress-Alt_L", "KeyRelease-Alt_L")
    assert bar.active
    key(window, "Right", "Right")
    assert window.focus_get() is bar.menus[3]._title, "the disabled menu is skipped"
    key(window, "Escape")
    assert window.focus_get() is text


def test_alt_with_another_key_does_not_go_to_the_bar_even_if_the_widget_keeps_the_key(window: tk.Tk) -> None:
    bar, text, _ = make_bar(window)
    text.bind("<Alt-Key-x>", lambda _event: "break")
    key(window, "KeyPress-Alt_L", "Alt-Key-x", "KeyRelease-Alt_L")
    assert not bar.active


def test_alt_and_a_letter_opens_a_menu_and_the_arrows_go_on(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    seen: list[str] = []
    text.bind("<FocusIn>", lambda _event: seen.append("in"))
    key(window, "Alt-Key-f")
    assert open_names(bar) == ["&File"] and bar.menus[0]._drop._levels[0][1].active == 0
    key(window, "Right")
    assert open_names(bar) == ["&Edit"]
    key(window, "Right")
    assert open_names(bar) == ["&View"]
    key(window, "Right", "Left", "Left")
    assert open_names(bar) == ["&Edit"]
    key(window, "Alt-Key-v")
    assert open_names(bar) == ["&View"]
    assert seen == [], "the text does not get the keyboard between two menus"
    key(window, "Escape")
    assert open_names(bar) == [] and not bar.active and window.focus_get() is text and ran == []


def test_a_submenu_opens_with_right_and_an_item_runs(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    key(window, "Alt-Key-f", "Down", "Right", "Down", "Return")
    assert ran == ["b"] and not bar.active and window.focus_get() is text
    key(window, "Alt-Key-f", "Down", "Right", "Right")
    assert open_names(bar) == ["&Edit"], "Right in a submenu goes to the next menu"


def test_keys_typed_before_the_menu_has_the_keyboard_belong_to_the_menu(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    for name in ("Alt-Key-f", "Key-Down", "Key-Right", "Key-Return"):  # without letting the desktop act in between
        text.event_generate(f"<{name}>")
    window.update()
    assert ran == ["a"] and text.get("1.0", "end-1c") == "" and window.focus_get() is text


def test_the_mouse_opens_switches_and_closes(window: tk.Tk) -> None:
    bar, text, _ = make_bar(window)
    file, edit, off, view = (menu._title for menu in bar.menus)
    edit.event_generate("<Enter>")
    assert open_names(bar) == [], "hovering alone opens nothing"
    file.event_generate("<ButtonPress-1>", x=5, y=5)
    file.event_generate("<ButtonRelease-1>", x=5, y=5)
    window.update()
    assert open_names(bar) == ["&File"]
    view.event_generate("<Enter>")
    window.update()
    assert open_names(bar) == ["&View"]
    off.event_generate("<Enter>")
    window.update()
    assert open_names(bar) == ["&View"]
    view.event_generate("<ButtonPress-1>", x=5, y=5)
    window.update()
    assert open_names(bar) == [] and window.focus_get() is text


def test_dragging_from_the_title_to_an_item_runs_it(window: tk.Tk) -> None:
    bar, _, ran = make_bar(window)
    title = bar.menus[0]._title
    title.event_generate("<ButtonPress-1>", x=5, y=5)
    window.update()
    panel = bar.menus[0]._drop._levels[0][1]
    x, y = panel.winfo_rootx() + 30, panel.winfo_rooty() + panel.tops()[0] + 5
    where = {"x": x - title.winfo_rootx(), "y": y - title.winfo_rooty(), "rootx": x, "rooty": y}
    title.event_generate("<B1-Motion>", **where)
    assert panel.active == 0
    title.event_generate("<ButtonRelease-1>", **where)
    assert ran == ["open"]


def test_shortcuts_run_once_and_before_the_text_sees_them(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    key(window, "Control-Key-o")
    text.event_generate("<Key>", keysym="O", state=0x6)  # with Caps Lock
    key(window, "Control-Key-1", "F3", "Control-Key-plus")
    assert ran == ["open", "open", "a", "find", "zoom"]
    assert text.get("1.0", "end-1c") == "", "Tk's own Ctrl+O would add a line"
    key(window, "Control-Shift-Key-O", "Control-Alt-Key-o", "Control-F3")
    assert len(ran) == 5, "other modifiers are another shortcut"
    bar.menus[0].items[0].enabled = False
    key(window, "Control-Key-p", "Control-Key-j", "Control-Key-o")
    assert len(ran) == 5, "neither a disabled item nor one of a disabled menu"


def test_a_key_that_edits_is_left_to_a_text(window: tk.Tk) -> None:
    _, text, ran = make_bar(window)
    text.insert("1.0", "abc")
    text.mark_set("insert", "1.0")
    key(window, "Delete")
    assert ran == [] and text.get("1.0", "end-1c") == "bc"
    window.focus_force()
    window.update()
    key(window, "Delete")
    assert ran == ["delete"]


def test_shortcuts_wait_while_a_dialog_holds_the_input(window: tk.Tk) -> None:
    _, _, ran = make_bar(window)
    dialog = tk.Toplevel(window)
    window.update()
    dialog.grab_set()
    key(window, "Control-Key-o")
    assert ran == []
    dialog.destroy()
    window.focus_force()
    window.update()
    key(window, "Control-Key-o")
    assert ran == ["open"]


def test_an_action_runs_once_and_shows_its_state(window: tk.Tk) -> None:
    bar, _, _ = make_bar(window)
    ran: list[str] = []
    save = Action(window, "&Save", shortcut="<Control-s>", checkable=True)
    save.command = lambda: ran.append("save")
    menu = bar.add_menu("&Tools", [ActionItem(save, icon="save"), "-", save])
    key(window, "Control-Key-s")
    assert ran == ["save"], "the action binds the key in the window as well"
    menu.open()
    shown = menu._drop.items[0]
    assert shown is not None and (shown.text, shown.shortcut, shown.icon, shown.on) == ("Save", "Ctrl+S", "save", True)
    bar.close()
    save.shortcut = "<Control-g>"
    key(window, "Control-Key-g", "Control-Key-s")
    assert ran == ["save", "save"], "the new keys count and the old ones do not"
    save.enabled = False
    key(window, "Control-Key-g")
    assert len(ran) == 2
    bar.remove_menu(menu)
    save.enabled = True
    save.shortcut = "<Control-h>"  # an action outlives the menu
    assert menu not in bar.menus


def test_check_and_radio_items(window: tk.Tk) -> None:
    bar, _, _ = make_bar(window)
    wrap, size = tk.BooleanVar(window, False), tk.IntVar(window, 10)
    told: list[int] = []
    menu = bar.add_menu("&Look", [MenuItem("Wrap", checked=wrap, shortcut="Ctrl+W"), RadioItem("Small", variable=size, value=10),
                                  RadioItem("Large", lambda: told.append(size.get()), variable=size, value=14, shortcut="Ctrl+L")])
    key(window, "Control-Key-w", "Control-Key-l")
    assert wrap.get() is True and size.get() == 14 and told == [14]
    key(window, "Alt-Key-l", "Down")
    assert [item.on for item in menu._drop.items if item] == [True, False, True]
    key(window, "Return")
    assert size.get() == 10
    with pytest.raises(ValueError, match="variable"):
        RadioItem("Small")


def test_titles_that_do_not_fit_are_in_the_more_menu(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    assert bar.hidden == [] and not bar._more._title.winfo_ismapped()
    window.geometry("110x400")
    pump(window, lambda: len(bar.hidden) == 3)
    assert [menu.text for menu in bar.hidden] == ["&Edit", "&Off", "&View"]
    more = bar._more._title
    assert more.winfo_x() + more.winfo_width() <= bar.winfo_width()
    key(window, "F10", "Left", "Down")
    assert open_names(bar) == ["More"] and [item.text for item in bar._more._drop.items if item] == ["Edit", "Off", "View"]
    key(window, "Right")
    assert open_names(bar) == ["&Edit"]
    key(window, "Left")
    assert open_names(bar) == ["More"]
    key(window, "Escape")
    assert window.focus_get() is text
    key(window, "Alt-Key-v", "Return")
    assert ran == ["zoom"] and window.focus_get() is text
    window.geometry("700x400")
    pump(window, lambda: not bar.hidden)
    assert not more.winfo_ismapped() and bar.menus[3]._title.winfo_ismapped()


def test_an_empty_menu_does_not_stop_the_arrows(window: tk.Tk) -> None:
    bar, _, _ = make_bar(window)
    bar.menus[1].items = []
    key(window, "Alt-Key-f", "Right")
    assert open_names(bar) == [] and window.focus_get() is bar.menus[1]._title
    key(window, "Right", "Down")
    assert open_names(bar) == ["&View"]


def test_bad_menus_are_named(window: tk.Tk) -> None:
    bar, _, _ = make_bar(window)
    before = len(bar.winfo_children())
    deep = MenuItem("a", items=[MenuItem("b", items=[MenuItem("c")])])
    for items, word in (([5], "items"), ("abc", "items"), ([deep], "one level"), ([MenuItem("a", icon="nonsense")], "icon"),
                        ([MenuItem("a", shortcut="Hyper+Q")], "Hyper"), ([MenuItem("a", shortcut="Ctrl+Nokey")], "Nokey"), ([MenuItem("a", shortcut="Ctrl+")], "shortcut")):
        with pytest.raises(ValueError, match=word):
            bar.add_menu("Bad", items)
    with pytest.raises(ValueError, match="text"):
        bar.add_menu(" ")
    assert len(bar.menus) == 4 and len(bar.winfo_children()) == before


def test_the_bar_goes_away_with_a_menu_open_and_leaves_no_keys(window: tk.Tk) -> None:
    bar, text, ran = make_bar(window)
    key(window, "Alt-Key-f")
    bar.destroy()
    window.update()
    text.focus_force()
    window.update()
    key(window, "Control-Key-o", "F10", "Alt-Key-f", "KeyPress-Alt_L", "KeyRelease-Alt_L")
    assert ran == []


def test_an_item_may_destroy_the_window(window: tk.Tk) -> None:
    top = tk.Toplevel(window)
    bar = MenuBar(top)
    bar.pack(fill="x")
    bar.add_menu("&File", [MenuItem("Close", top.destroy, shortcut="Ctrl+W")])
    top.update()
    top.focus_force()
    top.update()
    top.event_generate("<Control-Key-w>")
    window.update()
    assert not top.winfo_exists()


def test_the_open_bar_follows_the_theme(window: tk.Tk) -> None:
    attached = theme.attach(window, {"mode": "light"})
    bar, _, _ = make_bar(window)
    status = StatusBar(window, grip=True)
    status.pack(fill="x")
    status.add_panel("Ready")
    key(window, "Alt-Key-f")
    attached.set_mode("dark")
    pump(window, seconds=0.2)
    assert bar.cget("background") == status.cget("background") == bar.menus[0]._title.cget("background") == attached.colour("window")


# -- status bar ------------------------------------------------------------------------------------------------


def status_bar(window: tk.Tk) -> StatusBar:
    bar = StatusBar(window, grip=True)
    bar.pack(side="bottom", fill="x")
    return bar


def texts(canvas: tk.Canvas) -> list[str]:
    return [canvas.itemcget(item, "text") for item in canvas.find_all() if canvas.type(item) == "text"]


def test_panels_are_fixed_fitted_or_stretch(window: tk.Tk) -> None:
    bar = status_bar(window)
    ready, fixed, fitted = bar.add_panel("Ready", width="stretch"), bar.add_panel("Ln 1", width=110), bar.add_panel("UTF-8", icon="globe")
    progress = bar.add_widget(ProgressBar(bar, 40), width=120)
    window.update()
    assert fixed.winfo_width() == 110 and progress.winfo_width() == 120
    assert ready.winfo_width() > 300
    before = fitted.winfo_width()
    fitted.text = "UTF-16 little endian"
    window.update()
    assert fitted.winfo_width() > before
    assert progress.winfo_x() + 120 <= bar._grip.winfo_x()  # type: ignore[union-attr]
    window.geometry("260x300")
    pump(window, lambda: bar.hidden)
    assert ready.winfo_ismapped() and progress in bar.hidden and not progress.winfo_ismapped()
    progress.destroy()
    window.geometry("700x300")
    pump(window, lambda: not bar.hidden)
    assert fitted.winfo_ismapped()


def test_a_long_text_is_cut_and_shown_as_a_tooltip(window: tk.Tk) -> None:
    bar = status_bar(window)
    panel = bar.add_panel("word " * 4000, width="stretch")
    window.update()
    shown, = texts(panel)
    assert shown.endswith("\u2026") and panel._cut and panel._tkrad_tooltip.text() == panel.text  # type: ignore[attr-defined]
    panel.text = None
    window.update()
    assert panel.text == "" and panel._tkrad_tooltip.text() == ""  # type: ignore[attr-defined]


def test_a_message_passes_and_the_present_text_comes_back(window: tk.Tk) -> None:
    bar = status_bar(window)
    side, ready = bar.add_panel("Side"), bar.add_panel("Ready", width="stretch")
    bar.show_message("Saved", 60_000)
    window.update()
    assert texts(ready) == ["Saved"] and texts(side) == ["Side"] and ready.text == "Ready"
    ready.text = "Editing"
    window.update()
    assert texts(ready) == ["Saved"]
    bar.show_message("Saved", 1)
    pump(window, lambda: texts(ready) == ["Editing"])
    assert texts(ready) == ["Editing"]
    bar.show_message("First", 40)
    bar.show_message("Second", 0)
    pump(window, seconds=0.15)
    assert texts(ready) == ["Second"], "the time of the first message does not end the second"
    bar.clear_message()
    window.update()
    assert texts(ready) == ["Editing"]
    bar.show_message("Gone", 30)
    ready.destroy()
    pump(window, seconds=0.1)
    with pytest.raises(ValueError, match="timeout_ms"):
        bar.show_message("x", -1)


def test_a_bar_without_panels_shows_a_message(window: tk.Tk) -> None:
    bar = status_bar(window)
    bar.show_message("Hello", 0)
    window.update()
    assert texts(bar.panels[0]) == ["Hello"]


def test_panels_with_a_command_work_with_mouse_and_keys(window: tk.Tk) -> None:
    ran: list[str] = []
    bar = status_bar(window)
    bar.add_panel("Plain")
    first, second = (bar.add_panel(name, command=lambda name=name: ran.append(name)) for name in ("a", "b"))
    off = bar.add_panel("c", command=lambda: ran.append("c"), state="disabled")
    window.update()
    for panel in (first, off):
        panel.event_generate("<ButtonPress-1>", x=4, y=4)
        panel.event_generate("<ButtonRelease-1>", x=4, y=4)
    assert ran == ["a"]
    assert [str(panel.cget("takefocus")) for panel in bar.panels] == ["0", "1", "0", "0"]
    first.focus_force()
    window.update()
    key(window, "Right", "Right", "space")
    assert ran == ["a", "b"] and window.focus_get() is second
    for width in (0, "wide", True, 1.5):
        with pytest.raises(ValueError, match="width"):
            bar.add_panel("x", width=width)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="widget"):
        bar.add_widget(tk.Label(window))


def test_the_grip_resizes_down_to_the_minimum(window: tk.Tk) -> None:
    bar = status_bar(window)
    window.minsize(300, 200)
    window.update()
    grip = bar._grip
    assert grip is not None
    before = window.focus_get()
    grip.event_generate("<ButtonPress-1>", x=5, y=5, rootx=600, rooty=400)
    assert window.focus_get() is before
    grip.event_generate("<B1-Motion>", x=5, y=5, rootx=640, rooty=430)
    pump(window, lambda: window.winfo_width() == 740)
    assert (window.winfo_width(), window.winfo_height()) == (740, 530)
    grip.event_generate("<B1-Motion>", x=5, y=5, rootx=-900, rooty=-900)
    pump(window, lambda: window.winfo_width() == 300)
    assert (window.winfo_width(), window.winfo_height()) == (300, 200)


# -- application window ----------------------------------------------------------------------------------------------


def test_the_parts_are_stacked_and_absent_ones_take_no_room(tk_root: tk.Tk) -> None:
    app = AppWindow(tk_root, "Notes", size=(600, 400), min_size=(300, 200))
    tk_root.deiconify()
    tk_root.update()
    assert app.body.winfo_height() == 400 and tk_root.minsize() == (300, 200)
    app.status_bar.add_panel("Ready")
    app.toolbar.add_button("save", "Save")
    app.menu_bar.add_menu("&File", [MenuItem("New")])
    tk.Frame(app.body, width=2000, height=2000).pack()
    tk_root.update()
    tops = [part.winfo_rooty() for part in (app.menu_bar, app.toolbar, app.body, app.status_bar)]
    assert tops == sorted(tops) and len(set(tops)) == 4
    assert tk_root.winfo_width() == 600 and app.status_bar.winfo_rooty() + app.status_bar.winfo_height() == tk_root.winfo_rooty() + 400


def test_the_title_marks_unsaved_work(tk_root: tk.Tk) -> None:
    app = AppWindow(tk_root, "Notes")
    app.modified = True
    assert tk_root.title() == "* Notes" and app.title == "Notes"
    app.title = "Letter"
    assert tk_root.title() == "* Letter"
    app.modified = False
    assert tk_root.title() == "Letter"


def test_on_close_can_keep_the_window_open(tk_root: tk.Tk) -> None:
    top = tk.Toplevel(tk_root)
    app = AppWindow(top, "Notes")
    asked: list[Any] = []

    def ask() -> bool:
        asked.append(app.close())  # the user presses the X again while the question is open
        return len(asked) > 1

    app.on_close = ask
    handler = top.protocol("WM_DELETE_WINDOW")
    top.tk.call(handler)
    assert top.winfo_exists() and asked == [False]
    app.on_close = lambda: 1 / 0
    with pytest.raises(ZeroDivisionError):
        app.close()
    assert top.winfo_exists(), "a failed question does not lose the work"
    app.on_close = ask
    assert app.close() is True and not top.winfo_exists() and app.close() is False


def test_the_place_is_remembered_and_stays_on_the_screen(tk_root: tk.Tk, tmp_path: Path) -> None:
    def start() -> tuple[tk.Toplevel, AppWindow]:
        top = tk.Toplevel(tk_root)
        app = AppWindow(top, "Notes", settings=Settings(top, app_name="Notes", folder=str(tmp_path)), size=(500, 350), min_size=(200, 150))
        top.update()
        return top, app

    top, app = start()
    assert (top.winfo_width(), top.winfo_height()) == (500, 350)
    top.geometry("420x310+60+40")
    top.update()
    app.close()
    top, app = start()
    assert top.geometry() == "420x310+60+40"
    app.close()
    file = tmp_path / "settings.json"
    file.write_text(json.dumps({"window": {"x": 90000, "y": -5000, "width": 99999, "height": 300}}))
    top, app = start()
    assert 0 <= top.winfo_rootx() < top.winfo_screenwidth() and top.winfo_rooty() >= 0 and top.winfo_width() <= top.winfo_screenwidth()


def test_f11_fills_the_screen_and_that_size_is_not_remembered(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(tk_root, app_name="Notes", folder=str(tmp_path))
    app = AppWindow(tk_root, "Notes", settings=settings, size=(500, 350))
    tk_root.deiconify()
    tk_root.update()
    asked: list[Any] = []
    plain = tk_root.attributes
    monkeypatch.setattr(tk_root, "attributes", lambda *names: asked.append(names[1]) if len(names) == 2 else plain(*names))
    tk_root.focus_force()
    tk_root.update()
    tk_root.event_generate("<F11>")
    assert app.full_screen and asked == [True]
    tk_root.geometry("1000x700+0+0")  # what a window manager does; the test display has none
    tk_root.update()
    assert tk_root.winfo_width() == 1000 and settings.to_dict()["window"]["width"] == 500
    tk_root.event_generate("<F11>")
    tk_root.geometry("520x360+0+0")
    tk_root.update()
    assert not app.full_screen and asked == [True, False] and settings.to_dict()["window"]["width"] == 520


def test_bad_window_arguments_are_named(tk_root: tk.Tk, tmp_path: Path) -> None:
    other = Settings(tk.Toplevel(tk_root), app_name="x", folder=str(tmp_path))
    for options, word in (({"size": (0, 5)}, "size"), ({"min_size": 5}, "min_size"), ({"settings": other}, "settings")):
        with pytest.raises(ValueError, match=word):
            AppWindow(tk_root, "Notes", **options)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="window"):
        AppWindow(tk.Frame(tk_root), "Notes")  # type: ignore[arg-type]


# -- splash screen -----------------------------------------------------------------------------------------------------------


def test_the_splash_screen_shows_each_step_without_mainloop(tk_root: tk.Tk) -> None:
    picture = tk.PhotoImage(master=tk_root, width=40, height=40)
    splash = SplashScreen(tk_root, "Notes", image=picture, min_ms=0)
    window = splash.window
    assert window.winfo_viewable() and window.overrideredirect()
    assert abs(window.winfo_rootx() + window.winfo_width() / 2 - window.winfo_screenwidth() / 2) <= 1
    splash.update("Reading", 0.5)
    assert "Reading" in texts(splash._panel) and splash._bar.shown == 0.5
    splash.update(fraction=1)
    assert "Reading" in texts(splash._panel) and splash._bar.shown == 1.0
    splash.update("long " * 500)
    assert splash.window.winfo_width() == 420
    for fraction in (1.5, -0.1, float("nan"), "half"):
        with pytest.raises(ValueError, match="fraction"):
            splash.update("x", fraction)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="image"):
        SplashScreen(tk_root, "Notes", image=5)  # type: ignore[arg-type]
    splash.close()
    assert not splash.is_open
    splash.update("late", 0.1)
    splash.close()


def test_the_splash_screen_stays_for_its_minimum_time(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    waits: list[Any] = []
    real = parts.look.later
    gone: list[bool] = []
    splash = SplashScreen(tk_root, "Notes", min_ms=60_000, on_close=lambda: gone.append(True))
    monkeypatch.setattr(parts.look, "later", lambda widget, call, delay="idle": waits.append((call, delay)) if delay != "idle" else real(widget, call))
    splash.close()
    splash.close()
    waits = [wait for wait in waits if wait[1] > 1000]
    assert splash.is_open and gone == [] and len(waits) == 1 and 0 < waits[0][1] <= 60_001
    waits[0][0]()
    assert not splash.is_open and gone == [True]


def test_the_program_may_end_under_the_splash_screen(tk_root: tk.Tk) -> None:
    gone: list[bool] = []
    splash = SplashScreen(tk_root, "Notes", min_ms=60_000, on_close=lambda: gone.append(True))
    splash.close()
    tk_root.after_idle(tk_root.destroy)
    splash.update("Working", 0.3)
    assert not splash.is_open and gone == []
    splash.update("Still working", 0.6)
    splash.close()
