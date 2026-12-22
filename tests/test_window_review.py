"""What a review of the window, dock, popover, picture, carousel and chooser modules found, one test for each fault."""

from __future__ import annotations

import gc
import subprocess
import sys
import threading
import time
import tkinter as tk
import weakref
from collections.abc import Callable, Iterator
from pathlib import Path
from tkinter import ttk
from typing import Any

import pytest

from tkraft import carousel, choosers, imageview, navigation, pickers, press
from tkraft import window as parts
from tkraft.actions import Action
from tkraft.carousel import Carousel
from tkraft.choosers import FontDialog
from tkraft.docking import DockArea
from tkraft.imageview import ImageView
from tkraft.navigation import Drawer, MenuItem
from tkraft.popover import Popover, Tour
from tkraft.window import AppWindow, MenuBar

GIVE_UP = 20.0


@pytest.fixture
def screen(tk_root: tk.Tk) -> Iterator[tk.Tk]:
    """A visible window; a test fails when a callback raised."""
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    tk_root.deiconify()
    tk_root.geometry("700x500+20+20")
    tk_root.update()
    tk_root.focus_force()
    tk_root.update()
    yield tk_root
    assert errors == []


def wait(widget: tk.Misc, until: Callable[[], Any], problem: str) -> None:
    ends = time.monotonic() + GIVE_UP
    while not until():
        assert time.monotonic() < ends, problem
        widget.update()
        time.sleep(0.002)
    widget.update()


def pause(widget: tk.Misc, milliseconds: int) -> None:
    """Let everything run that is due in this time."""
    done = tk.BooleanVar(widget)
    widget.after(milliseconds, done.set, True)
    widget.wait_variable(done)
    widget.update()


def key(widget: tk.Misc, name: str) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate(f"<{name}>")
    widget.update()


def dock(screen: tk.Tk) -> DockArea:
    area = DockArea(screen, animated=False)
    area.pack(fill="both", expand=True)
    tk.Text(area.central, width=5, height=3).pack(fill="both", expand=True)
    for name, side in (("files", "left"), ("notes", "right")):
        area.add(name, name.title(), lambda body: tk.Text(body, width=5, height=3), side=side)
    screen.update()
    screen.update()
    return area


def content(area: DockArea, name: str) -> tk.Text:
    return area.body(name).winfo_children()[0]  # type: ignore[return-value]


def filled(owner: tk.Misc) -> tuple[Popover, tk.Entry]:
    popover = Popover(owner)
    entry = tk.Entry(popover.body)
    entry.pack()
    return popover, entry


def show(popover: Popover) -> None:
    popover.open()
    popover.update()
    assert popover.is_open


def menu_of(screen: tk.Tk, *items: MenuItem) -> MenuBar:
    bar = MenuBar(screen)
    bar.pack(fill="x")
    bar.add_menu("&File", items)
    screen.update()
    return bar


# -- menu bar and window ----------------------------------------------------------------------------------


def test_shortcuts_and_f10_work_in_a_panel_that_floated_before_it_had_the_keyboard(screen: tk.Tk) -> None:
    ran: list[str] = []
    bar = menu_of(screen, MenuItem("Save", lambda: ran.append("save"), shortcut="Ctrl+S"))
    area = dock(screen)
    area.float("files")
    screen.update()
    key(content(area, "files"), "Control-s")
    assert ran == ["save"]
    key(content(area, "files"), "F10")
    assert bar.active


def test_ctrl_shift_tab_is_a_shortcut_on_x11(screen: tk.Tk) -> None:
    if screen.tk.call("tk", "windowingsystem") != "x11":
        pytest.skip("only X11 gives Tab with Shift a name of its own")
    ran: list[str] = []
    menu_of(screen, MenuItem("Back", lambda: ran.append("back"), shortcut="Ctrl+Shift+Tab"), MenuItem("On", lambda: ran.append("on"), shortcut="Ctrl+Tab"))
    text = tk.Text(screen, height=3)
    text.pack()
    key(text, "Control-Shift-ISO_Left_Tab")
    key(text, "Control-Tab")
    assert ran == ["back", "on"]


def test_a_shortcut_that_fails_still_keeps_the_key_from_the_text(screen: tk.Tk) -> None:
    reported: list[type[BaseException]] = []
    screen.report_callback_exception = lambda kind, _error, _trace: reported.append(kind)  # type: ignore[method-assign,assignment]

    def broken() -> None:
        raise OSError("no such file")

    menu_of(screen, MenuItem("Open", broken, shortcut="Ctrl+O"))
    text = tk.Text(screen, height=3)
    text.pack()
    key(text, "Control-o")
    assert reported == [OSError] and text.get("1.0", "end-1c") == ""


def test_an_empty_menu_bar_can_be_narrower_than_its_margins(screen: tk.Tk) -> None:
    bar = MenuBar(screen)
    bar.place(x=0, y=0, width=8, height=30)
    screen.update()
    screen.update()
    assert bar.hidden == []


def test_an_action_lets_go_of_the_menu_bars_that_are_gone(screen: tk.Tk) -> None:
    save = Action(screen, "&Save", shortcut="<Control-s>")
    gone: list[weakref.ref[MenuBar]] = []
    for _ in range(4):
        bar = MenuBar(screen)
        bar.add_menu("&File", [save])
        screen.update()
        bar.destroy()
        gone.append(weakref.ref(bar))
        del bar
    screen.update()
    gc.collect()
    assert [ref() for ref in gone[:-1]] == [None, None, None], "only the last one may wait for the next change of the action"


def test_full_screen_follows_what_the_window_manager_does(screen: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    app = AppWindow(screen, "Notes")
    screen.update()
    shown = {"full": False, "obeys": True}
    plain = screen.attributes

    def attributes(*names: Any) -> Any:
        if names[0] != "-fullscreen" or len(names) == 1:
            return plain(*names)
        if shown["obeys"]:
            shown["full"] = names[1]
        return None

    monkeypatch.setattr(screen, "attributes", attributes)
    monkeypatch.setattr(parts, "_is_full", lambda _window: shown["full"])
    shown["full"] = True  # the user pressed the key of the desktop
    assert app.full_screen
    key(screen, "F11")
    assert not shown["full"] and not app.full_screen
    key(screen, "F11")
    assert shown["full"] and app.full_screen
    shown["full"] = False
    assert not app.full_screen
    shown["obeys"] = False  # it takes the desktop a moment
    app.full_screen = True
    assert app.full_screen


# -- dock panels ------------------------------------------------------------------------------------------------


def test_the_window_manager_cannot_close_a_panel_that_is_not_closable(screen: tk.Tk) -> None:
    area = dock(screen)
    area.add("fixed", "Fixed", side="bottom", closable=False)
    screen.update()
    for name, mode in (("fixed", "docked"), ("files", "hidden")):
        area.float(name)
        screen.update()
        screen.tk.call(*screen.tk.splitlist(area.panel(name).wm_protocol("WM_DELETE_WINDOW")))
        screen.update()
        assert area.mode(name) == mode


@pytest.mark.parametrize("act", ["hide", "auto_hide", "dock"])
def test_a_panel_that_the_program_moves_during_a_drag_ends_the_drag(screen: tk.Tk, act: str) -> None:
    area = dock(screen)
    text = content(area, "notes")
    text.focus_force()
    screen.update()
    tags = text.bindtags()
    header = area._header_of("files")
    assert header is not None
    header.event_generate("<ButtonPress-1>", x=20, y=10)
    header.event_generate("<B1-Motion>", x=200, y=150)
    screen.update()
    assert area._drag is not None and area._drag.chip is not None and text.bindtags() != tags
    chip = area._drag.chip
    area.dock("files", "bottom") if act == "dock" else getattr(area, act)("files")
    screen.update()
    assert area._drag is None and not chip.winfo_exists() and text.bindtags() == tags
    assert area.mode("files") == {"hide": "hidden", "auto_hide": "auto", "dock": "docked"}[act]


# -- popover ------------------------------------------------------------------------------------------------------


def test_a_popover_in_a_floating_window_outlives_a_list_that_hands_the_keyboard_to_the_main_window(screen: tk.Tk) -> None:
    outside = tk.Entry(screen)
    outside.pack()
    floating = tk.Toplevel(screen)
    floating.transient(screen)
    owner = press.Button(floating, "Open")
    owner.pack(padx=40, pady=40)
    screen.update()
    popover = Popover(owner)
    field = pickers.DateField(popover.body)
    field.pack()
    show(popover)
    field.open_popup()
    screen.update()
    key(field.entry, "Escape")
    outside.focus_force()  # what a window manager does a moment after the list has gone
    pause(screen, 500)
    assert popover.is_open and str(screen.tk.call("focus")) == str(field.entry)
    outside.focus_force()  # and this is the user, who goes on in the main window
    wait(screen, lambda: not popover.is_open, "the popover stayed")
    assert screen.focus_get() is outside


def test_a_popover_whose_panel_floats_closes_and_leaves_the_drawer_to_escape(screen: tk.Tk) -> None:
    area = dock(screen)
    owner = press.Button(area.body("files"), "Open")
    owner.pack(side="bottom")
    drawer = Drawer(screen, size=120, animated=False)
    drawer.open()
    screen.update()
    popover, _entry = filled(owner)
    show(popover)
    area.float("files")
    wait(screen, lambda: not popover.is_open, "the popover stayed where its owner was")
    assert navigation._floats(screen) == [drawer.panel]
    key(drawer.close_button, "Escape")
    assert not drawer.is_open


def test_a_popover_closed_after_its_owner_moved_to_another_window_leaves_nothing_behind(screen: tk.Tk) -> None:
    area = dock(screen)
    popover, _entry = filled(content(area, "files"))
    show(popover)
    area.float("files")
    popover.close()  # before any event tells it
    assert navigation._floats(screen) == []


def scrolled(screen: tk.Tk) -> tuple[tk.Canvas, press.Button]:
    canvas = tk.Canvas(screen, width=300, height=200, scrollregion=(0, 0, 300, 1000), highlightthickness=0)
    canvas.pack()
    page = tk.Frame(canvas, width=300, height=1000)
    canvas.create_window(0, 0, window=page, anchor="nw")
    owner = press.Button(page, "Open")
    owner.place(x=100, y=100)
    screen.update()
    return canvas, owner


def test_a_popover_follows_its_owner_when_the_page_scrolls_and_closes_when_it_is_out_of_view(screen: tk.Tk) -> None:
    canvas, owner = scrolled(screen)
    popover, _entry = filled(owner)
    show(popover)
    away = popover.winfo_rooty() - owner.winfo_rooty()
    before = popover.winfo_rooty()
    canvas.yview_moveto(0.05)
    wait(screen, lambda: popover.winfo_rooty() != before, "the popover stayed behind")
    assert popover.is_open and popover.winfo_rooty() - owner.winfo_rooty() == away
    canvas.yview_moveto(0.5)
    wait(screen, lambda: not popover.is_open, "the popover stayed without its owner")


@pytest.mark.parametrize("hidden", ["owner", "page"])
def test_a_popover_closes_when_its_owner_is_hidden(screen: tk.Tk, hidden: str) -> None:
    book = ttk.Notebook(screen)
    book.pack(fill="both", expand=True)
    pages = [ttk.Frame(book), ttk.Frame(book)]
    for page in pages:
        book.add(page, text="Page")
    owner = press.Button(pages[0], "Open")
    owner.pack()
    screen.update()
    popover, _entry = filled(owner)
    show(popover)
    owner.pack_forget() if hidden == "owner" else book.select(pages[1])
    wait(screen, lambda: not popover.is_open, "the popover points at nothing")


def test_a_tour_goes_on_when_its_widget_is_scrolled_or_put_elsewhere(screen: tk.Tk) -> None:
    canvas, owner = scrolled(screen)
    ends: list[bool] = []
    tour = Tour(screen, [(owner, "Open")])
    tour.on_end = ends.append
    tour.start()
    screen.update()
    canvas.yview_moveto(0.5)
    screen.update()
    screen.update()
    assert tour.running and tour.popover is not None and tour.popover.is_open and ends == []


def test_a_popover_closes_when_another_program_takes_the_keyboard(screen: tk.Tk) -> None:
    owner = press.Button(screen, "Open")
    owner.pack()
    screen.update()
    popover, _entry = filled(owner)
    show(popover)
    script = "import tkinter as tk\nroot = tk.Tk()\nroot.geometry('200x100+750+400')\nroot.update()\nroot.focus_force()\nroot.after(60000, root.destroy)\nroot.mainloop()"
    other = subprocess.Popen([sys.executable, "-c", script])
    try:
        wait(screen, lambda: str(screen.tk.call("focus")) == "", "the other program never had the keyboard")
        wait(screen, lambda: not popover.is_open, "the popover stayed above the other program")
        assert str(screen.tk.call("focus")) == "", "it takes nothing back"
    finally:
        other.kill()
        other.wait()


# -- pictures -----------------------------------------------------------------------------------------------------


def photo(screen: tk.Tk, width: int = 400, height: int = 300) -> tk.PhotoImage:
    made = tk.PhotoImage(master=screen, width=width, height=height)
    made.put("#ff0000", to=(0, 0, width, height))
    return made


def view_of(screen: tk.Tk, source: Any = None) -> ImageView:
    view = ImageView(screen, source, width=300, height=200)
    view.pack()
    screen.update()
    return view


def test_a_picture_leaves_keys_with_ctrl_or_alt_to_the_program(screen: tk.Tk) -> None:
    view, ran = view_of(screen, photo(screen)), []
    bar = menu_of(screen, MenuItem("Find", lambda: ran.append("find"), shortcut="Ctrl+F"))
    screen.bind("<Control-r>", lambda _event: ran.append("reload"))
    view.zoom = 2
    key(view.stage, "Control-f")
    key(view.stage, "Control-r")
    assert ran == ["find", "reload"] and view.turns == 0 and view.zoom == 2
    key(view.stage, "Alt-f")
    assert bar.menus[0].is_open


def test_shift_and_not_caps_lock_turns_a_picture_left(screen: tk.Tk) -> None:
    view = view_of(screen, photo(screen))
    for name, state, turns in (("R", 0x2, 1), ("r", 0x3, 0), ("r", 0, 1), ("R", 0x1, 0)):
        view.stage.focus_force()
        view.stage.event_generate("<KeyPress>", keysym=name, state=state)
        screen.update()
        assert view.turns == turns, (name, state)


def test_the_wheel_during_a_drag_does_not_make_the_picture_jump(screen: tk.Tk) -> None:
    view = view_of(screen, photo(screen))
    view.zoom = 4
    screen.update()
    view.stage.event_generate("<ButtonPress-1>", x=150, y=100)
    view.stage.event_generate("<B1-Motion>", x=120, y=80)
    view.stage.event_generate("<Button-4>", x=120, y=80)
    left, top = view.offset
    view.stage.event_generate("<B1-Motion>", x=118, y=80)
    assert view.offset == (left + 2, top)


@pytest.mark.parametrize("pillow", [True, False])
def test_a_zoom_that_is_set_while_the_file_loads_is_reported(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, pillow: bool) -> None:
    if pillow:
        pytest.importorskip("PIL")
    else:
        monkeypatch.setattr(imageview, "has_pillow", lambda: False)
    photo(screen).write(str(tmp_path / "red.png"), format="png")
    view, seen = view_of(screen), []
    view.on_zoom = seen.append
    view.source = tmp_path / "red.png"
    view.zoom = 1.9
    wait(screen, lambda: not view.loading, "the picture never came")
    wanted = 1.9 if pillow else 2.0  # Tk has whole steps only
    assert view.zoom == wanted and seen == [wanted] and view.percent.text == f"{wanted:.0%}"
    assert view.shown_size == (round(400 * wanted), round(300 * wanted))


def test_on_load_may_destroy_the_view(screen: tk.Tk) -> None:
    view = view_of(screen)
    view.on_load = lambda _problem: view.destroy()
    view.source = photo(screen)
    assert not view.winfo_exists()


# -- carousel ------------------------------------------------------------------------------------------------------


def slides_of(screen: tk.Tk, items: Any, **options: Any) -> Carousel:
    slides = Carousel(screen, items, animated=False, width=300, height=200, **options)
    slides.pack()
    screen.update()
    screen.update()
    return slides


def test_without_controls_the_keyboard_does_not_stay_in_a_slide_that_left(screen: tk.Tk) -> None:
    entries: list[tk.Entry] = []

    def build(slide: tk.Frame) -> None:
        entries.append(tk.Entry(slide))
        entries[-1].pack()

    slides = slides_of(screen, [build, build], controls=False)
    entries[0].focus_force()
    screen.update()
    slides.next()
    screen.update()
    holder = screen.focus_get()
    assert holder is not None and holder.winfo_viewable() and holder is not entries[0]
    assert holder.tk_focusNext() is entries[1], "Tab goes on in the new slide"


def test_a_slide_function_cannot_change_the_carousel(screen: tk.Tk) -> None:
    def plain(_slide: tk.Frame) -> None:
        pass

    acts: list[Callable[[], Any]] = [lambda: slides.next(), lambda: setattr(slides, "items", [plain])]
    slides = slides_of(screen, [plain, lambda _slide: acts[0](), plain])
    for _ in range(2):
        with pytest.raises(RuntimeError, match="while the function of a slide runs"):
            slides.next()
        assert slides.value == 0 and slides.count == 3 and list(slides._slides) == [0]
        acts.pop(0)
        acts.append(lambda: None)
    slides.next()
    assert slides.value == 1


def test_a_large_picture_is_read_beside_the_event_loop(screen: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    image = pytest.importorskip("PIL.Image")
    image.new("RGB", (3000, 2000), "#ff0000").save(tmp_path / "large.png")
    photo(screen, 40, 30).write(str(tmp_path / "small.png"), format="png")
    threads: list[threading.Thread] = []
    go_on = threading.Event()
    read = imageview.read_with_pillow

    def slow(path: str) -> Any:
        threads.append(threading.current_thread())
        if threads[-1] is not threading.main_thread():
            go_on.wait(GIVE_UP)
        return read(path)

    monkeypatch.setattr(imageview, "read_with_pillow", slow)
    slides = slides_of(screen, [tmp_path / "small.png", tmp_path / "large.png", tmp_path / "large.png"])
    slides.next()
    screen.update()
    slide = slides._slides[1]
    assert isinstance(slide, carousel._PictureSlide)
    wait(screen, lambda: len(threads) == 2, "nobody read the picture")
    assert threads[0] is threading.main_thread() and threads[1] is not threading.main_thread()
    assert slide.picture is None and slide.itemcget("loading", "text")
    slides.next()  # it left before it was read
    slides.previous()
    screen.update()
    go_on.set()
    slide = slides._slides[1]
    assert isinstance(slide, carousel._PictureSlide)
    wait(screen, lambda: slide.picture is not None, "the picture never came")
    screen.update()
    assert slide._pictures[0].get(150, 80) == (255, 0, 0) and not slide.find_withtag("loading")
    assert len(threads) == 3, "a slide that left before its turn is not read"


# -- choosers -----------------------------------------------------------------------------------------------------


def ask(screen: tk.Tk, dialog: FontDialog, act: Callable[[Any], Any]) -> Any:
    """Open the dialog and run ``act(window)`` once it is on the screen; what fails there fails the test."""
    failed: list[BaseException] = []

    def drive() -> None:
        window = next((child for child in screen.winfo_children() if isinstance(child, choosers._FontWindow) and child.winfo_viewable()), None)
        if window is None:
            screen.after(10, drive)
            return
        try:
            act(window)
        except BaseException as error:
            failed.append(error)
        if window.winfo_exists():
            window.cancel()

    screen.after(10, drive)
    result = dialog.execute()
    if failed:
        raise failed[0]
    return result


@pytest.mark.parametrize("initial", ["{No Such Font} 12 bold", ("No Such Font", 12, "bold"), "-family {No Such Font} -size 12 -weight bold"])
def test_the_font_dialog_returns_the_name_it_was_given_until_another_is_chosen(screen: tk.Tk, initial: Any) -> None:
    assert ask(screen, FontDialog(screen, initialfont=initial), lambda window: window.accept()) == ("No Such Font", 12, "bold")

    def click(window: Any) -> None:
        rows = window.list.rows
        box = rows.row_box(rows.current)
        assert box is not None and rows.rows[rows.current] == window.family != "No Such Font"
        rows.event_generate("<ButtonPress-1>", x=20, y=box[1] + 5)
        window.accept()

    def search(window: Any) -> None:
        window.search.entry.insert(0, window.family)
        window.update()
        window.accept()

    for choose in (click, search):
        found = ask(screen, FontDialog(screen, initialfont=initial), choose)[0]
        assert found in choosers.font_families(screen), "the family that was shown in its place, chosen by the user"


def test_the_font_dialog_refuses_ok_while_no_font_matches(screen: tk.Tk) -> None:
    def act(window: Any) -> None:
        window.search.entry.insert(0, "nothing like it")
        window.update()
        assert window.list.rows.rows == []
        window.accept()
        assert window.winfo_exists() and window.notice.cget("text")
        window.search.clear()
        window.update()
        assert window.list.rows.rows and not window.notice.cget("text")
        window.accept()

    assert ask(screen, FontDialog(screen), act) is not None


def test_a_number_with_many_zeros_before_it_is_still_out_of_range() -> None:
    read = choosers._whole(0, 255)
    assert read("0000000000255") == 255
    for text in ("0000000009999", "9" * 5000):
        with pytest.raises(ValueError):
            read(text)
