"""DiffViewer: two texts compared, drawn by the real widget on a real display."""

from __future__ import annotations

import random
import time
import tkinter as tk
from typing import Any

import pytest

from tkraft import diffview, look, theme
from tkraft.diffview import DiffViewer

STYLES = ("win95", "beos")

LEFT = "alpha\nbravo\ncharlie\ndelta\necho\n"
RIGHT = "alpha\nbravo two\ncharlie\necho\nfoxtrot\n"


def numbered(count: int, changed: tuple[int, ...] = ()) -> str:
    return "".join(f"line {n}{' changed' if n in changed else ''}\n" for n in range(1, count + 1))


def make(root: tk.Tk, left: str = LEFT, right: str = RIGHT, **options: Any) -> DiffViewer:
    root.deiconify()
    root.geometry("900x420")
    viewer = DiffViewer(root, left, right, **options)
    viewer.pack(fill="both", expand=True)
    settle(root, viewer)
    return viewer


def settle(root: tk.Tk, viewer: DiffViewer, seconds: float = 30.0) -> None:
    deadline = time.monotonic() + seconds
    root.update()
    while viewer.busy:
        assert time.monotonic() < deadline, "the comparison never finished"
        root.update()
        time.sleep(0.002)
    for _ in range(3):
        root.update()


def items(viewer: DiffViewer, *tags: str) -> list[int]:
    canvas = viewer.view
    found = [set(canvas.find_withtag(tag)) for tag in tags]
    return sorted(set.intersection(*found)) if found else []


def texts(viewer: DiffViewer, *tags: str) -> list[str]:
    return [viewer.view.itemcget(item, "text") for item in items(viewer, *tags)]


def fills(viewer: DiffViewer, *tags: str) -> set[str]:
    return {viewer.view.itemcget(item, "fill") for item in items(viewer, *tags)}


def row_of(viewer: DiffViewer, text: str, side: str = "text") -> str:
    """The tag of the row that shows ``text``."""
    for item in items(viewer, "text", side):
        if viewer.view.itemcget(item, "text") == text:
            return next(tag for tag in viewer.view.gettags(item) if tag.startswith("row"))
    raise AssertionError(f"{text!r} is not drawn: {texts(viewer, 'text')}")


def middle(viewer: DiffViewer, tag: str) -> tuple[int, int]:
    box = viewer.view.bbox(tag)
    return viewer.view.winfo_width() // 3, (box[1] + box[3]) // 2


def click(viewer: DiffViewer, x: int, y: int) -> None:
    viewer.view.event_generate("<ButtonPress-1>", x=x, y=y)
    viewer.view.event_generate("<ButtonRelease-1>", x=x, y=y)
    viewer.update()


def key(viewer: DiffViewer, sequence: str) -> None:
    if viewer.focus_get() is not viewer.view:
        viewer.view.focus_force()
        viewer.update()
    viewer.view.event_generate(sequence, when="now")
    viewer.update()


# -- the comparison --------------------------------------------------------------------------------


def test_an_empty_viewer_has_no_differences(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    assert (viewer.mode, viewer.context, viewer.counts, viewer.change_count, viewer.current_change) == ("side", 3, (0, 0), 0, -1)
    assert viewer.status == "No differences"
    assert viewer.next_change() is False and viewer.previous_change() is False


def test_it_counts_the_added_and_removed_lines(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    assert viewer.counts == (2, 2) and viewer.change_count == 3
    assert viewer.status == "3 changes, 2 added, 2 removed"
    assert (viewer.left, viewer.right) == (LEFT, RIGHT)


def test_texts_that_differ_only_in_line_endings_say_so(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "a\r\nb\r\n", "a\nb")
    assert viewer.change_count == 0 and viewer.status == "Only line endings differ"


@pytest.mark.parametrize("seed", range(4))
def test_the_opcodes_of_a_large_text_rebuild_both_sides(seed: int) -> None:
    pick = random.Random(seed)
    words = ["", "}", "{", "return"] + [f"name_{n}" for n in range(4000)]
    a = [pick.choice(words) for _ in range(6000)]
    b = list(a)
    for _ in range(80):
        at = pick.randrange(len(b))
        b[at : at + pick.randrange(4)] = [pick.choice(words) for _ in range(pick.randrange(4))]
    codes = diffview.opcodes(a, b)
    assert [i for code in codes for i in (code[1], code[2])][0] == 0
    assert (codes[-1][2], codes[-1][4]) == (len(a), len(b))
    for before, after in zip(codes, codes[1:]):
        assert (before[2], before[4]) == (after[1], after[3]) and (before[0] == "equal") != (after[0] == "equal")
    for tag, i1, i2, j1, j2 in codes:
        if tag == "equal":
            assert a[i1:i2] == b[j1:j2]
        else:
            assert tag == ("replace" if i2 > i1 and j2 > j1 else "delete" if i2 > i1 else "insert")
    assert sum(code[2] - code[1] for code in codes if code[0] == "equal") > 5500, "nearly everything is unchanged"


def test_changed_characters_are_found_inside_a_line() -> None:
    assert diffview.changed_spans("total = 10", "total = 25") == ([(8, 10)], [(8, 10)])
    assert diffview.changed_spans("bravo", "bravo two") == ([], [(5, 9)])
    assert diffview.changed_spans("Ab  cd", "ab cX", ignore_whitespace=True, ignore_case=True) == ([(5, 6)], [(4, 5)])


# -- side by side and unified ----------------------------------------------------------------------


def test_side_by_side_shows_numbered_lines_and_marks_each_kind(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    colours = viewer.mark_colours()
    assert texts(viewer, "text", "left") == ["alpha", "bravo", "charlie", "delta", "echo"]
    assert texts(viewer, "text", "right") == ["alpha", "bravo two", "charlie", "echo", "foxtrot"]
    assert texts(viewer, "number", "left") == ["1", "2", "3", "4", "5"]
    assert texts(viewer, "number", "right") == ["1", "2", "3", "4", "5"]
    changed, removed, added = row_of(viewer, "bravo two", "right"), row_of(viewer, "delta", "left"), row_of(viewer, "foxtrot", "right")
    assert fills(viewer, changed, "line", "left") == fills(viewer, changed, "line", "right") == {colours["changed"]}
    assert fills(viewer, removed, "line", "left") == {colours["removed"]} and fills(viewer, removed, "line", "right") == {colours["empty"]}
    assert fills(viewer, added, "line", "right") == {colours["added"]} and fills(viewer, added, "line", "left") == {colours["empty"]}
    assert texts(viewer, changed, "symbol") == ["~", "~"] and texts(viewer, removed, "symbol") == ["-"] and texts(viewer, added, "symbol") == ["+"]
    assert fills(viewer, row_of(viewer, "alpha", "left"), "line") == set(), "an unchanged line has no mark"


def test_the_strong_mark_covers_the_changed_characters_only(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "total = 10\n", "total = 25\n")
    canvas, font = viewer.view, viewer.code_font
    for side in ("left", "right"):
        (strong,) = items(viewer, "strong", side)
        (text,) = items(viewer, "text", side)
        start = canvas.coords(text)[0]
        assert canvas.coords(strong)[0] == start + font.measure("total = ")
        assert canvas.coords(strong)[2] == start + font.measure("total = 25")
        assert canvas.itemcget(strong, "fill") == viewer.mark_colours()["changed_strong"]


def test_unified_shows_signs_and_hunk_headings(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, mode="unified")
    assert texts(viewer, "text") == ["@@ -1,5 +1,5 @@", "alpha", "bravo", "bravo two", "charlie", "delta", "echo", "foxtrot"]
    assert texts(viewer, "symbol") == ["-", "+", "-", "+"]
    colours = viewer.mark_colours()
    assert fills(viewer, row_of(viewer, "bravo"), "line") == {colours["removed"]}
    assert fills(viewer, row_of(viewer, "bravo two"), "line") == {colours["added"]}


def test_hunks_far_apart_get_a_heading_each(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(40), numbered(40, (5, 30)), mode="unified")
    headings = [text for text in texts(viewer, "text") if text.startswith("@@")]
    assert headings == ["@@ -2,7 +2,7 @@", "@@ -27,7 +27,7 @@"]


def test_the_mode_switches_at_run_time(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    seen: list[str] = []
    viewer.bind("<<ModeChanged>>", lambda _event: seen.append(viewer.mode), add="+")
    viewer.mode = "unified"
    settle(tk_root, viewer)
    assert "@@ -1,5 +1,5 @@" in texts(viewer, "text") and seen == ["unified"]
    group = viewer.mode_buttons
    group.event_generate("<ButtonRelease-1>", x=group.winfo_width() // 4, y=group.winfo_height() // 2)
    settle(tk_root, viewer)
    assert viewer.mode == "side" and texts(viewer, "text", "left")[0] == "alpha" and seen == ["unified", "side"]


# -- folding ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("mode", ["side", "unified"])
def test_long_unchanged_runs_fold_and_open_on_a_click(tk_root: tk.Tk, mode: str) -> None:
    viewer = make(tk_root, numbered(30), numbered(30, (15,)), mode=mode)
    assert [text for text in texts(viewer, "text") if "unchanged" in text] == ["11 unchanged lines", "12 unchanged lines"]
    assert "line 1" not in texts(viewer, "text") and "line 12" in texts(viewer, "text")
    tag = row_of(viewer, "11 unchanged lines")
    click(viewer, *middle(viewer, tag))
    assert "line 1" in texts(viewer, "text") and "11 unchanged lines" not in texts(viewer, "text")
    key(viewer, "<End>")
    assert "12 unchanged lines" in texts(viewer, "text"), "the other fold stays"
    key(viewer, "<Home>")
    viewer.fold_all()
    viewer.update()
    assert "11 unchanged lines" in texts(viewer, "text")


def test_the_keyboard_opens_a_fold(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(30), numbered(30, (15,)))
    key(viewer, "<Home>")
    key(viewer, "<Return>")
    assert texts(viewer, "text", "left")[0] == "line 1"


def test_context_sets_how_much_stays_and_none_folds_nothing(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(12), numbered(12, (6,)), context=0)
    assert texts(viewer, "text", "left") == ["line 6"]
    assert [t for t in texts(viewer, "text") if "unchanged" in t] == ["5 unchanged lines", "6 unchanged lines"]
    viewer.context = None
    viewer.update()
    assert texts(viewer, "text", "left") == [f"line {n}" for n in range(1, 13)]
    viewer.context = 5
    viewer.update()
    assert not [t for t in texts(viewer, "text") if "unchanged" in t], "one hidden line is not worth a row"


def test_the_divider_of_the_panes_does_not_cross_a_fold_row(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(30), numbered(30, (15,)))
    assert items(viewer, row_of(viewer, "line 14", "left"), "divider")
    fold = viewer.view.bbox(row_of(viewer, "11 unchanged lines"))
    for line in items(viewer, "divider"):
        assert viewer.view.coords(line)[1] >= fold[3] - 2 or viewer.view.coords(line)[3] <= fold[1] + 2


# -- moving between changes ------------------------------------------------------------------------


@pytest.mark.parametrize("forward, back", [("<F8>", "<Shift-F8>"), ("<Alt-Down>", "<Alt-Up>")])
def test_keys_go_to_the_next_and_the_previous_change(tk_root: tk.Tk, forward: str, back: str) -> None:
    viewer = make(tk_root, numbered(400), numbered(400, (10, 200, 390)))
    seen: list[int] = []
    viewer.bind("<<CurrentChanged>>", lambda _event: seen.append(viewer.current_change), add="+")
    key(viewer, forward)
    assert viewer.current_change == 0 and "line 10 changed" in texts(viewer, "text", "right")
    key(viewer, forward)
    assert viewer.current_change == 1 and "line 200 changed" in texts(viewer, "text", "right")
    assert items(viewer, "current"), "the current change has a bar beside it"
    key(viewer, forward)
    key(viewer, forward)
    assert viewer.current_change == 2, "it stops at the last one"
    key(viewer, back)
    assert viewer.current_change == 1 and seen == [0, 1, 2, 1]


def test_the_methods_move_too_and_report_the_ends(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    assert viewer.previous_change() is False
    assert [viewer.next_change() for _ in range(4)] == [True, True, True, False]
    assert viewer.current_change == 2
    viewer.update()
    assert items(viewer, row_of(viewer, "foxtrot", "right"), "current")
    assert viewer.previous_change() is True and viewer.current_change == 1


def test_the_arrow_keys_scroll_down_and_sideways(tk_root: tk.Tk) -> None:
    long = "0123456789" * 30
    viewer = make(tk_root, long + "\n" + numbered(200), long + "\n" + numbered(200), context=None)
    key(viewer, "<End>")
    assert texts(viewer, "text", "left")[-1] == "line 200"
    key(viewer, "<Home>")
    assert texts(viewer, "text", "left")[0].startswith("0123456789")
    key(viewer, "<Right>")
    assert texts(viewer, "text", "left")[0].startswith("456789")
    key(viewer, "<Left>")
    assert texts(viewer, "text", "left")[0].startswith("0123456789")
    key(viewer, "<Next>")
    assert "line 1" not in texts(viewer, "text", "left")
    key(viewer, "<Prior>")
    assert "line 1" in texts(viewer, "text", "left")
    viewer.view.event_generate("<Button-5>")
    viewer.update()
    assert "line 1" not in texts(viewer, "text", "left"), "the wheel scrolls"


def test_the_scroll_bar_follows_and_moves_the_view(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(500), numbered(500), context=None)
    assert viewer.bar.get()[0] == 0.0
    viewer.tk.call(viewer.bar.cget("command"), "moveto", "0.5")
    viewer.update()
    assert texts(viewer, "number", "left")[0] == "251" and viewer.bar.get()[0] == pytest.approx(0.5)


# -- ignoring, copying -----------------------------------------------------------------------------


@pytest.mark.parametrize("option, right", [("ignore_whitespace", "  a   b\nc\n"), ("ignore_case", "A B\nC\n")])
def test_white_space_and_case_can_be_ignored(tk_root: tk.Tk, option: str, right: str) -> None:
    viewer = make(tk_root, "a b\nc\n", right)
    assert viewer.change_count == 1
    setattr(viewer, option, True)
    settle(tk_root, viewer)
    assert viewer.change_count == 0 and getattr(viewer, option) is True
    box = viewer.checks[option]
    assert box.value is True
    box.event_generate("<ButtonPress-1>", x=8, y=8)
    box.event_generate("<ButtonRelease-1>", x=8, y=8)
    settle(tk_root, viewer)
    assert viewer.change_count == 1 and getattr(viewer, option) is False


def test_either_side_can_be_copied(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    assert viewer.copy("left") == LEFT and viewer.clipboard_get() == LEFT
    assert viewer.copy("right") == RIGHT and viewer.clipboard_get() == RIGHT
    viewer.copy_buttons["left"].invoke()
    assert viewer.clipboard_get() == LEFT
    viewer.copy_buttons["right"].invoke()
    assert viewer.clipboard_get() == RIGHT


def test_control_c_copies_the_side_that_was_chosen(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    key(viewer, "<Control-Left>")
    key(viewer, "<Control-c>")
    assert viewer.clipboard_get() == LEFT
    key(viewer, "<Control-Right>")
    key(viewer, "<Control-c>")
    assert viewer.clipboard_get() == RIGHT
    click(viewer, 40, 8)
    key(viewer, "<Control-c>")
    assert viewer.clipboard_get() == LEFT, "a click in a pane chooses it"


# -- the map strip ---------------------------------------------------------------------------------


def test_the_map_shows_where_the_changes_are_and_jumps_there(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(1000), numbered(1000, (900,)), context=None)
    strip = viewer.strip
    (mark,) = strip.find_withtag("mark")
    height = strip.winfo_height()
    assert strip.coords(mark)[1] == pytest.approx(height * 899 / 1000, abs=3)
    assert strip.itemcget(mark, "fill") == look.colours(viewer)["warning"]
    strip.event_generate("<ButtonPress-1>", x=4, y=int(strip.coords(mark)[1]))
    viewer.update()
    assert "line 900 changed" in texts(viewer, "text", "right")
    strip.event_generate("<B1-Motion>", x=4, y=0, state=0x100)
    viewer.update()
    assert texts(viewer, "number", "left")[0] == "1"


# -- large texts -----------------------------------------------------------------------------------


def test_two_texts_of_50000_lines_are_compared_off_the_window_thread(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    ready: list[bool] = []
    viewer.bind("<<DiffReady>>", lambda _event: ready.append(True), add="+")
    left, right = numbered(50_000), numbered(50_000, tuple(range(100, 50_000, 500)))
    began = time.monotonic()
    viewer.set_texts(left, right)
    assert time.monotonic() - began < 0.5 and viewer.busy and viewer.status == "Comparing..."
    settle(tk_root, viewer)
    assert ready == [True] and viewer.counts == (100, 100) and viewer.change_count == 100
    viewer.context = None
    viewer.update()
    assert len(viewer.view.find_all()) < 400, "only the lines in view are drawn"
    began = time.monotonic()
    key(viewer, "<End>")
    assert texts(viewer, "number", "left")[-1] == "50000" and time.monotonic() - began < 1.0


def test_a_newer_text_wins_over_a_comparison_that_is_still_running(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    viewer.set_texts(numbered(30_000), numbered(30_000, (3,)))
    viewer.set_texts("one\n", "two\n")
    settle(tk_root, viewer)
    for _ in range(50):
        tk_root.update()
        time.sleep(0.01)
    assert texts(viewer, "text") == ["one", "two"] and viewer.counts == (1, 1)


def test_a_result_that_arrives_late_is_not_shown(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    viewer.set_texts(numbered(3000), numbered(3000, (3,)))
    worker = viewer.task._thread
    assert worker is not None
    worker.join(30)  # finished, and its result waits for the event loop
    viewer.set_texts("one\n", "two\n")
    for _ in range(20):
        tk_root.update()
        time.sleep(0.01)
    assert texts(viewer, "text") == ["one", "two"] and viewer.counts == (1, 1)


def test_of_two_large_requests_only_the_second_is_shown(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    ready: list[tuple[int, int]] = []
    viewer.bind("<<DiffReady>>", lambda _event: ready.append(viewer.counts), add="+")
    viewer.set_texts(numbered(30_000), numbered(30_000, (3,)))
    viewer.set_texts(numbered(20_000), numbered(20_000, (3, 9)))
    settle(tk_root, viewer)
    assert ready == [(2, 2)] and viewer.change_count == 2


def test_it_can_be_destroyed_while_it_compares(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    errors: list[Any] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda *args: errors.append(args))
    viewer = make(tk_root, "", "")
    viewer.set_texts(numbered(30_000), numbered(30_000, (3,)))
    viewer.destroy()
    for _ in range(60):
        tk_root.update()
        time.sleep(0.01)
    assert errors == []


# -- the variable, disabled, bad input -------------------------------------------------------------


def test_a_variable_holds_the_mode(tk_root: tk.Tk) -> None:
    mode = tk.StringVar(tk_root, value="unified")
    viewer = make(tk_root, mode_variable=mode)
    assert viewer.mode == "unified" and viewer.mode_buttons.value == "Unified"
    mode.set("side")
    settle(tk_root, viewer)
    assert viewer.mode == "side" and viewer.mode_buttons.value == "Side by side"
    mode.set("sideways")
    assert viewer.mode == "side", "a value that is no mode changes nothing"
    viewer.mode = "unified"
    assert mode.get() == "unified"
    empty = tk.StringVar(tk_root)
    DiffViewer(tk_root, mode_variable=empty)
    assert empty.get() == "side"


def test_a_disabled_viewer_ignores_the_mouse_and_the_keyboard(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(300), numbered(300, (150,)), state="disabled")
    colours = look.colours(viewer)
    assert viewer.cget("state") == "disabled" and int(viewer.view.cget("takefocus")) == 0
    assert fills(viewer, "text") == {colours["text_disabled"]}
    before = texts(viewer, "text")
    for sequence in ("<F8>", "<Next>", "<Return>"):
        key(viewer, sequence)
    click(viewer, *middle(viewer, row_of(viewer, "146 unchanged lines")))
    viewer.view.event_generate("<Button-5>")
    viewer.strip.event_generate("<ButtonPress-1>", x=4, y=viewer.strip.winfo_height() - 4)
    viewer.update()
    assert texts(viewer, "text") == before and viewer.current_change == -1
    assert {w.cget("state") for w in (viewer.mode_buttons, *viewer.checks.values(), *viewer.copy_buttons.values())} == {"disabled"}
    viewer.configure(state="normal")
    viewer.update()
    assert viewer.mode_buttons.cget("state") == "normal" and int(viewer.view.cget("takefocus")) == 1
    key(viewer, "<F8>")
    assert viewer.current_change == 0


@pytest.mark.parametrize("options, error, named", [
    ({"left": None}, TypeError, "left"), ({"right": b"x"}, TypeError, "right"), ({"mode": "both"}, ValueError, "mode"),
    ({"context": -1}, ValueError, "context"), ({"context": 2.5}, ValueError, "context"), ({"tab_width": 0}, ValueError, "tab_width"),
    ({"state": "readonly"}, ValueError, "state"), ({"mode_variable": "side"}, ValueError, "mode_variable"),
])
def test_bad_arguments_are_refused(tk_root: tk.Tk, options: dict[str, Any], error: type[Exception], named: str) -> None:
    with pytest.raises(error, match=named):
        DiffViewer(tk_root, **options)


def test_bad_values_are_refused_later_too(tk_root: tk.Tk) -> None:
    viewer = make(tk_root)
    with pytest.raises(TypeError, match="right"):
        viewer.set_texts("a", 3)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="side"):
        viewer.copy("middle")
    with pytest.raises(ValueError, match="mode"):
        viewer.mode = "x"
    with pytest.raises(ValueError, match="context"):
        viewer.context = True
    assert (viewer.left, viewer.right, viewer.mode, viewer.context) == (LEFT, RIGHT, "side", 3)


def test_tabs_and_control_characters_are_shown_as_text(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "\ta\x00b\n", "\ta\x00b\n", tab_width=2)
    assert texts(viewer, "text", "left") == ["  a\u00b7b"]


# -- styles ----------------------------------------------------------------------------------------


def attach(root: tk.Tk, style: str, **options: Any) -> None:
    theme.attach(root, {"style": style, **options})


@pytest.mark.parametrize("style, mode", [("modern", "light"), ("modern", "dark"), ("win95", "light"), ("beos", "light")])
def test_text_reads_on_every_mark(tk_root: tk.Tk, style: str, mode: str) -> None:
    attach(tk_root, style, mode=mode)
    viewer = make(tk_root)
    palette, colours = look.colours(viewer), viewer.mark_colours()
    for name in ("added", "added_strong", "removed", "removed_strong", "changed", "changed_strong"):
        assert theme.contrast_ratio(palette["text"], colours[name]) >= 4.5, name
    for kind in ("added", "removed", "changed"):
        assert colours[kind] != palette["surface"] and colours[f"{kind}_strong"] != colours[kind]
    assert theme.contrast_ratio(palette["text_muted"], colours["gutter"]) >= 4.5


@pytest.mark.parametrize("style", STYLES)
def test_the_view_is_a_white_box_that_lies_in(tk_root: tk.Tk, style: str) -> None:
    attach(tk_root, style)
    viewer = make(tk_root)
    palette = look.colours(viewer)
    assert viewer.view.cget("background") == palette["surface"] and viewer.backing.relief == "sunken"
    painted = [viewer.backing.itemcget(item, "fill") for item in viewer.backing.find_all()]
    assert painted[-1] == palette["surface"], "white inside"
    focus = look.style_colour(viewer, "focus", palette["accent"])
    assert focus not in painted, "no outline at rest"
    viewer.view.focus_force()
    viewer.update()
    assert focus in [viewer.backing.itemcget(item, "fill") for item in viewer.backing.find_all()]


@pytest.mark.parametrize("style", STYLES)
def test_a_fold_row_is_a_grey_button_and_nothing_lights_up(tk_root: tk.Tk, style: str) -> None:
    attach(tk_root, style)
    viewer = make(tk_root, numbered(30), numbered(30, (15,)))
    tag = row_of(viewer, "11 unchanged lines")
    assert items(viewer, tag, "raised") and not items(viewer, tag, "pressed")
    x, y = middle(viewer, tag)
    drawn = [(viewer.view.type(i), viewer.view.itemcget(i, "fill") if viewer.view.type(i) != "image" else "") for i in viewer.view.find_all()]
    viewer.view.event_generate("<Motion>", x=x, y=y)
    viewer.update()
    assert [(viewer.view.type(i), viewer.view.itemcget(i, "fill") if viewer.view.type(i) != "image" else "") for i in viewer.view.find_all()] == drawn
    viewer.view.event_generate("<ButtonPress-1>", x=x, y=y)
    viewer.update()
    assert items(viewer, tag, "pressed")
    viewer.view.event_generate("<ButtonRelease-1>", x=x, y=y + 200)
    viewer.update()
    assert items(viewer, tag, "raised"), "released elsewhere, it does not open"


def test_the_modern_fold_row_lights_up_under_the_pointer(tk_root: tk.Tk) -> None:
    attach(tk_root, "modern")
    viewer = make(tk_root, numbered(30), numbered(30, (15,)))
    tag = row_of(viewer, "11 unchanged lines")
    rest = fills(viewer, tag, "fold")
    x, y = middle(viewer, tag)
    viewer.view.event_generate("<Motion>", x=x, y=y)
    viewer.update()
    assert fills(viewer, tag, "fold") != rest


@pytest.mark.parametrize("style", STYLES)
def test_the_cursor_row_is_marked_as_a_chosen_row(tk_root: tk.Tk, style: str) -> None:
    attach(tk_root, style)
    viewer = make(tk_root)
    key(viewer, "<Home>")
    key(viewer, "<Down>")
    fill, ink = look.chosen(viewer, look.colours(viewer), True)
    tag = row_of(viewer, "bravo", "left")
    assert fills(viewer, tag, "cursor") == {fill} and fills(viewer, tag, "number") == {ink}
    assert fills(viewer, tag, "line") == {viewer.mark_colours()["changed"]}, "the mark stays readable"


def test_it_is_redrawn_when_the_style_changes(tk_root: tk.Tk) -> None:
    attach(tk_root, "modern")
    viewer = make(tk_root)
    theme.get(tk_root).set_style("win95")
    settle(tk_root, viewer)
    assert viewer.view.cget("background") == look.colours(viewer)["surface"] == "#ffffff"
    assert {viewer.backing.type(item) for item in viewer.backing.find_all()} == {"rectangle"}, "the box around it is classic too"
    assert fills(viewer, "line", "left") >= {viewer.mark_colours()["removed"]}


def test_a_large_repetitive_text_keeps_what_did_not_change() -> None:
    a = ["{", "value", "}"] * 4000
    b = list(a)
    b[10], b[-10] = "first edit", "last edit"  # no line occurs exactly once on both sides
    changed = [code for code in diffview.opcodes(a, b) if code[0] != "equal"]
    assert [(code[1], code[2], code[3], code[4]) for code in changed] == [(10, 11, 10, 11), (11990, 11991, 11990, 11991)]


# -- long lines, wide characters and what stays in place -------------------------------------------


def marked_lines(viewer: DiffViewer) -> set[str]:
    """The rows and sides that have a strong mark."""
    found = set()
    for item in items(viewer, "strong"):
        tags = viewer.view.gettags(item)
        found.add(" ".join(tag for tag in tags if tag.startswith("row") or tag in ("left", "right")))
    return found


def wait_for_marks(root: tk.Tk, viewer: DiffViewer, count: int) -> None:
    deadline = time.monotonic() + 30.0
    while len(marked_lines(viewer)) < count:
        assert time.monotonic() < deadline, f"only {len(marked_lines(viewer))} of {count} lines got their marks"
        root.update()
        time.sleep(0.002)


def test_scrolling_long_repetitive_lines_does_not_wait_for_every_character_mark(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    pick = random.Random(1)
    left, right = ("".join("".join(pick.choice("ab") for _ in range(1000)) + "\n" for _ in range(90)) for _ in range(2))
    viewer = make(tk_root, left, right)
    key(viewer, "<Home>")
    compared: list[int] = []  # a comparison takes the whole time a redraw may spend, by a clock that only comparisons move
    spans = diffview.changed_spans
    monkeypatch.setattr(diffview, "changed_spans", lambda *given: compared.append(1) or spans(*given))
    monkeypatch.setattr(diffview.time, "monotonic", lambda: len(compared) * 2 * diffview.MARK_TIME)
    viewer.view.event_generate("<Next>")
    viewer.update_idletasks()  # the redraw, without the delayed comparisons that follow it
    assert len(compared) == 1, f"Page Down compared {len(compared)} lines before it was shown"
    monkeypatch.undo()
    shown = len(texts(viewer, "number", "left"))
    wait_for_marks(tk_root, viewer, 2 * (shown - 1))  # the last row may be cut off, both panes of the others are marked


def test_the_end_of_a_line_of_wide_characters_can_be_scrolled_into_view(tk_root: tk.Tk) -> None:
    line = "".join(chr(0x4E00 + n) for n in range(200))
    viewer = make(tk_root, line + "\n", line + "!\n")
    viewer.xview("moveto", "1.0")
    viewer.update()
    (item,) = items(viewer, "text", "right")
    shown = viewer.view.itemcget(item, "text")
    assert shown.endswith("!")
    assert viewer.view.coords(item)[0] + viewer.code_font.measure(shown) <= viewer.view.winfo_width(), "the end is past the pane"
    assert viewer.across.get()[1] == pytest.approx(1.0)


def test_the_current_change_keeps_its_place_when_a_large_text_is_compared_again(tk_root: tk.Tk) -> None:
    base = [f"line {n}" for n in range(3000)]
    other = list(base)
    for n in range(100, 3000, 100):
        other[n] = base[n].upper() if n < 2000 else f"changed {n}"
    viewer = make(tk_root, "\n".join(base), "\n".join(other))
    viewer.ignore_case = True
    assert viewer.busy
    for _ in range(3):
        viewer.next_change()  # in the old result, which stays on the screen
    settle(tk_root, viewer)
    assert viewer.change_count == 10 and viewer.current_change == -1
    assert "200 unchanged lines" not in texts(viewer, "text") and "line 0" not in texts(viewer, "text", "left")
    assert int(texts(viewer, "number", "left")[-1]) < 2200, "the view did not jump far ahead"
    assert viewer.next_change() is True
    viewer.update()
    assert viewer.current_change == 0 and "changed 2000" in texts(viewer, "text", "right")


def test_a_current_change_that_survives_a_new_comparison_stays_current(tk_root: tk.Tk) -> None:
    base = [f"line {n}" for n in range(3000)]
    other = list(base)
    other[100] = base[100].upper()
    other[1500], other[2500] = "changed 1500", "changed 2500"
    viewer = make(tk_root, "\n".join(base), "\n".join(other))
    viewer.ignore_case = True
    viewer.next_change()
    viewer.next_change()  # to the change at line 1500, while the comparison runs
    settle(tk_root, viewer)
    assert viewer.change_count == 2 and viewer.current_change == 0
    assert "changed 1500" in texts(viewer, "text", "right")


@pytest.mark.parametrize("left, right", [("x\ty\n", "x   y\n"), ("a\x01\n", "a\x02\n")])
def test_tabs_and_control_characters_that_differ_are_marked(tk_root: tk.Tk, left: str, right: str) -> None:
    viewer = make(tk_root, left, right)
    canvas, font = viewer.view, viewer.code_font
    assert viewer.change_count == 1
    for side in ("left", "right"):
        strong = items(viewer, "strong", side)
        assert len(strong) == 1, f"no mark on the {side}"
        (text,) = items(viewer, "text", side)
        shown = canvas.itemcget(text, "text")
        start = canvas.coords(text)[0]
        first, last = (1, len(shown) - 1) if "\t" in left else (1, 2)  # the gap between x and y, or the second character
        assert canvas.coords(strong[0])[0] == start + font.measure(shown[:first])
        assert canvas.coords(strong[0])[2] == start + font.measure(shown[:last])


def cursor_numbers(viewer: DiffViewer) -> set[str]:
    """The line numbers of the row of the cursor."""
    rows = {tag for item in items(viewer, "cursor") for tag in viewer.view.gettags(item) if tag.startswith("row")}
    return {text for row in rows for text in texts(viewer, row, "number")}


@pytest.mark.parametrize("first, second", [("side", "unified"), ("unified", "side")])
def test_a_mode_switch_keeps_the_line_of_the_cursor(tk_root: tk.Tk, first: str, second: str) -> None:
    viewer = make(tk_root, numbered(60), numbered(60, (2, 3)), context=None, mode=first)
    key(viewer, "<Home>")
    for _ in range(20):
        if cursor_numbers(viewer) == {"9"}:
            break
        key(viewer, "<Down>")
    assert cursor_numbers(viewer) == {"9"}
    assert texts(viewer, "number")[0] == "1"
    viewer.mode = second
    settle(tk_root, viewer)
    assert cursor_numbers(viewer) == {"9"}
    assert texts(viewer, "number")[0] == "1", "the view stays where it was"


def test_a_mode_switch_stays_at_the_same_place(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(200), numbered(200, (5, 6, 7, 8, 9, 10)), context=None)
    viewer.yview("scroll", "99", "units")
    viewer.update()
    assert texts(viewer, "number")[0] == "100"
    viewer.mode = "unified"
    settle(tk_root, viewer)
    assert texts(viewer, "number")[0] == "100"


def test_sideways_scrolling_stops_at_the_end_of_the_longest_line(tk_root: tk.Tk) -> None:
    long = "0123456789" * 30
    viewer = make(tk_root, long + "\n", long + "\n")
    viewer.xview("moveto", "1.0")
    viewer.update()
    end = texts(viewer, "text", "left")
    assert end[0] and long.endswith(end[0])
    key(viewer, "<Right>")
    assert texts(viewer, "text", "left") == end


def test_new_texts_fold_again_what_was_opened(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(30), numbered(30, (15,)))
    key(viewer, "<Home>")
    key(viewer, "<Return>")
    assert "11 unchanged lines" not in texts(viewer, "text")
    viewer.set_texts(numbered(30), numbered(30, (15,)))
    viewer.update()
    assert "11 unchanged lines" in texts(viewer, "text")


def test_a_small_comparison_cancels_the_one_that_is_running(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, "", "")
    cancelled: list[bool] = []
    viewer.task.cancelled = lambda _run: cancelled.append(True)
    viewer.set_texts(numbered(30_000), numbered(30_000, (3,)))
    viewer.set_texts("one\n", "two\n")
    deadline = time.monotonic() + 30.0
    while viewer.task.running:
        assert time.monotonic() < deadline, "the worker never stopped"
        tk_root.update()
        time.sleep(0.002)
    assert cancelled == [True]


def test_hunks_one_line_apart_share_a_heading(tk_root: tk.Tk) -> None:
    viewer = make(tk_root, numbered(40), numbered(40, (5, 13)), mode="unified")
    assert [text for text in texts(viewer, "text") if text.startswith("@@")] == ["@@ -2,15 +2,15 @@"]
