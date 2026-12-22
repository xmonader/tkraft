"""Defects found by review in the containers, dialogs and display widgets."""

import threading
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

import pytest

from tkraft import (
    actions,
    chart,
    codeview,
    dialogs,
    dnd,
    icons,
    imaging,
    look,
    markdown,
    pages,
    panes,
    scroll,
    shapes,
    theme,
    toast,
    tooltip,
    undo,
)
from tkraft import help as help_module
from tkraft.find import FindReplace, Searcher, build_pattern


@pytest.fixture
def shown(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("400x300+0+0")
    tk_root.update()
    return tk_root


@pytest.fixture
def background_errors(shown: tk.Tk) -> list[str]:
    """What Tk reports from callbacks that no longer have a widget."""
    found: list[str] = []
    shown.tk.createcommand("bgerror", lambda message: found.append(message))
    return found


# -- find and replace --------------------------------------------------------------------------------


def test_find_keys_leave_the_text_alone(shown: tk.Tk) -> None:
    text = tk.Text(shown)
    text.pack()
    text.insert("1.0", "hello world")
    text.mark_set("insert", "1.5")
    finder = FindReplace(shown, attach_to=text)
    text.tag_add("sel", "1.0", "1.4")
    text.focus_force()
    shown.update()
    text.event_generate("<Control-f>")
    assert finder._vars["find"].get() == "hell"
    text.focus_force()
    text.event_generate("<Control-h>")
    assert text.get("1.0", "end-1c") == "hello world"


def test_find_keys_leave_a_text_that_is_no_longer_attached(shown: tk.Tk) -> None:
    first, second = tk.Text(shown), tk.Text(shown)
    finder = FindReplace(shown, attach_to=first)
    finder.attach_to = second
    assert not first.bind("<Control-h>")
    assert second.bind("<Control-h>")


def test_replace_all_beside_an_embedded_image(shown: tk.Tk) -> None:
    text = tk.Text(shown)
    text.insert("1.0", "ab foo cd")
    picture = tk.PhotoImage(master=shown, width=4, height=4)
    text.image_create("1.0", image=picture)
    assert Searcher(text).replace_all(build_pattern("foo", False, False, False), "X") == 1
    assert text.get("1.0", "end-1c") == "ab X cd"
    assert text.image_names()


def test_replace_looks_at_the_text_around_the_selection(shown: tk.Tk) -> None:
    text = tk.Text(shown)
    text.insert("1.0", "foobar foobar")
    finder = FindReplace(shown, attach_to=text, regex=True)
    finder.query, finder.replacement = r"foo(?=bar)", "X"
    for _ in range(3):
        finder.replace()
    assert text.get("1.0", "end-1c") == "Xbar Xbar"

    text.replace("1.0", "end", "category cat")
    text.tag_add("sel", "1.0", "1.3")
    assert not Searcher(text).replace_selection(build_pattern("cat", False, True, False), "DOG")


# -- actions and dialogs -----------------------------------------------------------------------------


def test_shift_does_not_run_the_unshifted_shortcut(shown: tk.Tk) -> None:
    ran: list[str] = []
    undo = actions.Action(shown, "Undo", "<Control-z>")
    undo.command = lambda: ran.append("undo")
    shown.focus_force()
    shown.update()
    shown.event_generate("<Control-Z>", state=0x4 | 0x1)
    assert ran == []
    shown.event_generate("<Control-Z>", state=0x4 | 0x2)  # Caps Lock
    assert ran == ["undo"]


def answer(root: tk.Misc, script: Callable[[Any], None]) -> Any:
    def window() -> Any:
        return next((w for w in root.winfo_children() if isinstance(w, dialogs._InputWindow)), None)

    def rescue() -> None:  # a script that fails must not leave the modal loop running for ever
        if window() is not None:
            window().dismiss()

    root.after(100, lambda: script(window()))
    timer = root.after(3000, rescue)
    try:
        return dialogs.InputDialog(root, initial="abc").execute()
    finally:
        root.after_cancel(timer)


def test_input_dialog_starts_in_its_field(shown: tk.Tk) -> None:
    focused: list[Any] = []

    def script(window: Any) -> None:
        focused.append((window.focus_get(), window.field))
        window.cancel()

    answer(shown, script)
    assert focused[0][0] is focused[0][1]


def test_enter_on_cancel_cancels(shown: tk.Tk) -> None:
    seen: list[bool] = []

    def script(window: Any) -> None:
        window.cancel_button.focus_force()
        window.update()
        window.cancel_button.event_generate("<Return>")
        seen.append(window._closed)

    assert answer(shown, script) is None
    assert seen == [True]


def test_a_dialog_gives_the_grab_back_to_the_modal_window_below(shown: tk.Tk) -> None:
    outer = tk.Toplevel(shown)
    outer.wait_visibility()
    outer.grab_set()
    answer(outer, lambda window: window.cancel())
    assert outer.grab_current() is outer
    outer.grab_release()


def test_popups_stay_on_the_screen(shown: tk.Tk) -> None:
    wide, high = shown.winfo_screenwidth(), shown.winfo_screenheight()
    shown.geometry(f"120x60+{wide - 120}+{high - 60}")
    label = tk.Label(shown, text="here")
    label.pack(side="bottom", anchor="e")
    shown.update()
    tip = tooltip.Tooltip(label, "a fairly long explanation of this label")
    tip.show()
    dialog = dialogs._Modal(shown, "Working")
    ttk.Label(dialog.body, text="a message that is wider than its owner").pack()
    dialog.popup()
    shown.update()
    for window in (tip._tip, dialog):
        assert window.winfo_rootx() + window.winfo_width() <= wide
        assert window.winfo_rooty() + window.winfo_height() <= high
    dialog.dismiss()


# -- charts, theme and pictures ----------------------------------------------------------------------


@pytest.mark.parametrize("high", [0.004, 1e-11, 0.125])
def test_small_values_get_ticks_that_can_be_told_apart(high: float) -> None:
    ticks = chart.nice_ticks(0, high)
    assert ticks[0] <= 0 and ticks[-1] >= high * (1 - 1e-9)
    labels = chart.tick_labels(ticks)
    assert len(set(labels)) == len(ticks) > 2


def test_chart_draws_very_small_values(shown: tk.Tk) -> None:
    plot = chart.Chart(shown, width=300, height=200)
    plot.pack()
    plot.set_data(["a"], {"s": [1e-11]})
    shown.update()
    assert chart.shown(0.004) == "0.004"


def test_an_open_combobox_list_follows_the_mode(shown: tk.Tk) -> None:
    attached = theme.attach(shown, {"mode": "light"})
    box = ttk.Combobox(shown, values=["a"])
    popdown = shown.tk.call("ttk::combobox::PopdownWindow", box)
    attached.set_mode("dark")
    assert str(shown.tk.call(f"{popdown}.f.l", "cget", "-background")) == attached.colour("surface")


def test_pictures_reach_far_beyond_eight_times_their_size() -> None:
    zoom, subsample = imaging.ratio(400, 10, at_least=True)
    assert zoom / subsample >= 40
    zoom, subsample = imaging.ratio(50, 5000, at_most=True)
    assert 0 < zoom / subsample <= 0.01


def test_matching_bracket_shows_on_the_current_line(shown: tk.Tk) -> None:
    order = codeview.CodeEditor(shown, value="f(x)").text.tag_names()
    assert order.index("bracket") > order.index("currentline")


# -- containers --------------------------------------------------------------------------------------


def test_destroyed_panes_and_sections_are_forgotten(shown: tk.Tk) -> None:
    split = panes.Panes(shown)
    kept = [tk.Frame(split) for _ in range(3)]
    for pane in kept:
        split.add_pane(pane)
    split.pack(fill="both", expand=True)
    shown.update()
    kept[0].destroy()
    assert len(split.sizes()) == 2
    stack = panes.Accordion(shown)
    first, second = panes.Collapsible(stack, "a"), panes.Collapsible(stack, "b")
    second.collapse()
    first.destroy()
    second.expand()
    assert stack.sections == [second]


def test_expanding_restores_how_the_panel_was_sized(shown: tk.Tk) -> None:
    holder = tk.Frame(shown, width=200, height=200)
    holder.pack()
    placed = panes.Collapsible(holder, "placed")
    placed.place(relwidth=1, relheight=1)
    shown.update()
    placed.collapse()
    shown.update()
    placed.expand()
    shown.update()
    assert placed.winfo_height() == 200
    packed = panes.Collapsible(shown, "packed")
    packed.pack(fill="x")
    shown.update()
    packed.collapse()
    packed.expand()
    for number in range(5):
        tk.Label(packed.body, text=str(number)).pack()
    shown.geometry("400x700")
    shown.update()
    assert packed.winfo_height() >= packed.body.winfo_reqheight() + packed.header_height


@pytest.mark.parametrize("make", ["tabs", "scroll", "toast", "follow"])
def test_nothing_runs_for_a_destroyed_widget(shown: tk.Tk, background_errors: list[str], make: str) -> None:
    window = tk.Toplevel(shown)
    if make == "tabs":
        pages.DocumentTabs(window)._layout_later()
    elif make == "scroll":
        scroll.ScrollFrame(window)
    elif make == "toast":
        toast.Toast(window).show("hello", duration=30)
    else:
        attached = theme.attach(shown, {"mode": "light"})
        look.follow(tk.Frame(window), lambda: None)
        attached.set_mode("dark")
    window.destroy()
    shown.after(80, shown.quit)
    shown.mainloop()
    assert background_errors == []


# -- help --------------------------------------------------------------------------------------------


def test_an_old_timer_does_not_close_a_new_help_box(shown: tk.Tk) -> None:
    helper = help_module.ContextHelp(shown)
    helper.show_popup(shown, "one", 0, 0)
    job = helper._popup_job
    helper.hide_popup()
    helper.show_popup(shown, "two", 0, 0)
    assert job not in shown.tk.splitlist(shown.tk.call("after", "info"))
    assert helper._popup_job is not None


@pytest.mark.parametrize("link", ["other%20page.md", "other page.md#details", "other%20page.md?x=1#details"])
def test_help_links_with_anchors_and_escapes_open(shown: tk.Tk, tmp_path: Path, link: str) -> None:
    (tmp_path / "other page.md").write_text("# Other", encoding="utf-8")
    helper = help_module.ContextHelp(shown, folder=str(tmp_path), format="md")
    helper._follow_link(link, tmp_path)
    assert len(helper._viewers) == 1


def test_escaped_help_links_stay_in_the_help_folder(shown: tk.Tk, tmp_path: Path) -> None:
    folder = tmp_path / "help"
    folder.mkdir()
    (tmp_path / "secret.md").write_text("no", encoding="utf-8")
    helper = help_module.ContextHelp(shown, folder=str(folder), format="md")
    helper._follow_link("%2e%2e/secret.md", folder)
    assert helper._viewers == []


# -- actions and undo --------------------------------------------------------------------------------


def test_a_ttk_button_with_an_image_can_be_linked(shown: tk.Tk) -> None:
    picture = tk.PhotoImage(master=shown, width=4, height=4)
    button = ttk.Button(shown, text="x", image=picture)
    actions.Action(shown, "Save").link_button(button)
    assert button.cget("text") == "Save" and str(picture) in str(button.cget("image"))


def test_a_linked_button_has_one_tooltip(shown: tk.Tk) -> None:
    button = tk.Button(shown, text="x")
    own = tooltip.Tooltip(button, "own")
    action = actions.Action(shown, "Save", tooltip="shared")
    action.link_button(button)
    assert button._tkrad_tooltip is own and own.text() == "shared"
    action.tooltip = ""
    assert own.text() == "own"


def test_a_shortcut_on_a_digit_key_reads_without_the_word_key() -> None:
    assert actions.describe_shortcut("<Control-Key-1>") == "Ctrl+1"
    assert actions.describe_shortcut("<Control-Shift-s>") == "Ctrl+Shift+S"


@pytest.mark.parametrize("before, typed", [("one\ntwo\nthree", "x"), ("a\U0001f600b\nc", "\U0001f601"), ("aaa", "a")])
def test_undo_in_a_text_changes_only_what_was_typed(shown: tk.Tk, before: str, typed: str) -> None:
    text = tk.Text(shown)
    text.insert("1.0", before)
    text.tag_add("mark", "1.0", "1.1")
    manager = undo.UndoManager(shown, bind_keys=False)
    manager.attach(text)
    text.insert("1.end", typed)
    manager.sync(text)
    after = text.get("1.0", "end-1c")
    manager.undo()
    assert text.get("1.0", "end-1c") == before
    assert text.index("insert") == text.index("1.end")
    assert [str(index) for index in text.tag_ranges("mark")] == ["1.0", "1.1"]
    manager.redo()
    assert text.get("1.0", "end-1c") == after


def test_an_ampersand_in_a_step_name_is_shown(shown: tk.Tk) -> None:
    action = actions.Action(shown, "Undo")
    button = tk.Button(shown)
    action.link_button(button)
    manager = undo.UndoManager(shown, undo_action=action, bind_keys=False)
    manager.record("Cut & paste", lambda: None, lambda: None)
    assert button.cget("text") == "Undo Cut & paste"


# -- more dialogs and find ---------------------------------------------------------------------------


def test_a_value_and_a_message_from_a_worker_both_arrive(shown: tk.Tk) -> None:
    dialog = dialogs.ProgressDialog(shown)
    dialog.show()

    def work() -> None:
        dialog.update(80)
        dialog.update(message="nearly")

    worker = threading.Thread(target=work)
    worker.start()
    worker.join()
    deadline = time.monotonic() + 3
    while dialog._label.cget("text") != "nearly" and time.monotonic() < deadline:
        shown.update()
        time.sleep(0.01)
    assert dialog._label.cget("text") == "nearly" and float(dialog._bar.cget("value")) == 80
    dialog.close()


def test_a_progress_dialog_closes_with_its_owner(shown: tk.Tk) -> None:
    owner = tk.Toplevel(shown)
    dialog = dialogs.ProgressDialog(owner)
    dialog.show()
    owner.destroy()
    assert not dialog.is_open
    dialog.update(5, "late")
    dialog.close()


def test_limits_are_written_out(shown: tk.Tk) -> None:
    dialog = dialogs.InputDialog(shown, kind="number", minimum=1234567, maximum=2345678.5)
    with pytest.raises(ValueError, match=r"at least 1234567\."):
        dialog.parse("0")
    with pytest.raises(ValueError, match=r"at most 2345678\.5\."):
        dialog.parse("9999999")


def test_the_find_window_follows_the_component_and_the_mode(shown: tk.Tk) -> None:
    attached = theme.attach(shown, {"mode": "light"})
    text = tk.Text(shown)
    text.insert("1.0", "aaa bbb")
    finder = FindReplace(shown, attach_to=text)
    finder.query = "aaa"
    finder.show(replace=True)
    finder.query, finder.replacement = "bbb", "ccc"
    assert finder.find_next() and text.get("sel.first", "sel.last") == "bbb"
    status = next(
        child for child in finder._window.winfo_children()[0].winfo_children()
        if child.winfo_class() == "TLabel" and str(child.cget("textvariable")) == str(finder._vars["status"])
    )
    attached.set_mode("dark")
    assert str(status.cget("foreground")) == attached.colour("text_muted")
    finder.close()
    assert (finder.query, finder.replacement) == ("bbb", "ccc")


def test_enter_presses_the_focused_button_of_the_find_window(shown: tk.Tk) -> None:
    finder = FindReplace(shown, attach_to=tk.Text(shown))
    finder.show()
    button = finder._buttons["close"]
    button.focus_force()
    shown.update()
    button.event_generate("<Return>")
    assert finder._window is None


def test_the_cursor_follows_a_replacement_with_an_emoji(shown: tk.Tk) -> None:
    text = tk.Text(shown)
    text.insert("1.0", "foo foo")
    text.tag_add("sel", "1.0", "1.3")
    assert Searcher(text).replace_selection(build_pattern("foo"), "\U0001f600x")
    assert text.get("1.0", "insert") == "\U0001f600x"


# -- drag, icons -------------------------------------------------------------------------------------


def test_a_drag_gives_the_source_its_cursor_back(shown: tk.Tk) -> None:
    label = tk.Label(shown, text="drag me", cursor="fleur")
    label.pack()
    shown.update()
    dnd.DragSource(shown, source=label)
    label.event_generate("<ButtonPress-1>", rootx=10, rooty=10)
    label.event_generate("<B1-Motion>", rootx=60, rooty=60)
    assert str(label.cget("cursor")) == "hand2"
    label.event_generate("<ButtonRelease-1>", rootx=60, rooty=60)
    assert str(label.cget("cursor")) == "fleur"


def test_an_icon_follows_item_assignment(shown: tk.Tk) -> None:
    button = tk.Button(shown, text="x")
    icon = icons.attach(button, "plus")
    before = icon._shown
    button["state"] = "disabled"
    assert icon._shown is not before


def test_an_icon_on_a_ttk_button_uses_its_style(shown: tk.Tk) -> None:
    attached = theme.attach(shown, {"mode": "dark"})
    button = ttk.Button(shown, text="x")
    icon = icons.attach(button, "plus")
    before = icon._shown
    assert icon.current_colour() == (attached.colour("text"), 1.0)
    button.state(["disabled"])
    assert icon.current_colour() == (attached.colour("text_disabled"), 1.0)
    assert icon._shown is not before


# -- markdown and code -------------------------------------------------------------------------------


def test_only_separate_hashes_close_a_heading() -> None:
    assert markdown.parse_blocks("# Learn C#\n## Closed ##") == [("heading", (1, "Learn C#")), ("heading", (2, "Closed"))]


def test_backticks_that_close_on_the_line_do_not_open_a_block() -> None:
    assert markdown.parse_blocks("```x``` is code\n\nNext") == [("paragraph", "```x``` is code"), ("paragraph", "Next")]
    assert markdown.parse_inline("```x``` is code") == [("code", (), "x"), ("text", (), " is code")]
    assert markdown.parse_blocks("````py\nx\n````") == [("code", ("x", "`py"))]


def test_rendering_again_leaves_no_commands_behind(shown: tk.Tk) -> None:
    view = markdown.MarkdownView(shown, "[a](http://one.example) [b](http://two.example)")
    count = len(shown.tk.splitlist(shown.tk.call("info", "commands")))
    for _ in range(10):
        view.set_markdown("[a](http://one.example) [b](http://two.example)")
    assert len(shown.tk.splitlist(shown.tk.call("info", "commands"))) == count


def test_a_click_opens_the_link_under_the_pointer(shown: tk.Tk) -> None:
    opened: list[str] = []
    view = markdown.MarkdownView(shown, "[aaaa](http://one.example) [bbbb](http://two.example)", on_link=opened.append)
    view.pack()
    shown.update()
    x, y, wide, high = view.bbox("1.6")
    view.event_generate("<Motion>", x=x + wide // 2, y=y + high // 2)
    view.event_generate("<Button-1>", x=x + wide // 2, y=y + high // 2)
    assert opened == ["http://two.example"]


def test_a_mode_switch_keeps_the_place_and_the_selection_visible(shown: tk.Tk) -> None:
    attached = theme.attach(shown, {"mode": "light"})
    view = markdown.MarkdownView(shown, "`code`\n\n" + "line\n\n" * 200)
    view.pack(fill="both", expand=True)
    shown.update()
    view.yview("100.0")
    shown.update()
    top = view.index("@0,0")
    attached.set_mode("dark")
    shown.update()
    assert view.index("@0,0") == top != "1.0"
    order = view.tag_names()
    assert order.index("sel") > max(order.index("code"), order.index("codeblock"))


def test_tab_over_a_selection_indents_from_where_it_started(shown: tk.Tk) -> None:
    editor = codeview.CodeEditor(shown, value="abc")
    editor.text.tag_add("sel", "1.0", "1.3")
    editor.text.mark_set("insert", "1.3")
    editor._tab(None)
    assert editor.value == "    "


@pytest.mark.parametrize("line, deeper", [
    ("if c == '#':", True), ('if c == "\\"#":', True), ("if c:  # don't", True), ("x = 1  # note:", False), ("x = ':'", False),
])
def test_a_hash_inside_a_string_is_not_a_comment(line: str, deeper: bool) -> None:
    assert codeview.indent_after(line, "    ") == ("    " if deeper else "")


def test_the_wheel_over_the_line_numbers_scrolls_the_text_too(shown: tk.Tk) -> None:
    if shown.tk.call("tk", "windowingsystem") != "x11":
        pytest.skip("Button-5 is the wheel on X11 only")
    editor = codeview.CodeEditor(shown, value="x\n" * 200)
    editor.pack(fill="both", expand=True)
    shown.update()
    editor.gutter.event_generate("<Button-5>")
    shown.update()
    assert editor.text.yview()[0] > 0
    assert editor.gutter.yview()[0] == pytest.approx(editor.text.yview()[0], abs=0.002)


# -- more containers, shapes and charts --------------------------------------------------------------


def tabs_with_two_pages(root: tk.Tk) -> tuple[pages.DocumentTabs, list[tk.Frame]]:
    docs = pages.DocumentTabs(root)
    docs.pack(fill="both", expand=True)
    made = [tk.Frame(docs) for _ in range(2)]
    docs.add(made[0], "Pinned", closable=False)
    docs.add(made[1], "Other")
    root.update()
    return docs, made


def test_middle_click_leaves_a_pinned_tab(shown: tk.Tk) -> None:
    docs, made = tabs_with_two_pages(shown)
    for page in made:
        docs._label_of(page).event_generate(f"<Button-{docs._middle}>", x=2, y=2)
    assert docs.pages == [made[0]]


def test_document_tabs_work_from_the_keyboard(shown: tk.Tk) -> None:
    docs, made = tabs_with_two_pages(shown)
    docs.tabs.focus_force()
    shown.update()
    assert str(docs._label_of(made[1]).cget("foreground")) == look.colours(docs)["accent"]
    docs.tabs.event_generate("<Left>")
    assert docs.current is made[0]
    docs.tabs.event_generate("<Delete>")
    assert docs.pages == made
    docs.tabs.event_generate("<Right>")
    docs.tabs.event_generate("<Right>")
    assert docs.current is made[1]
    docs.tabs.event_generate("<Delete>")
    assert docs.pages == [made[0]]


def test_a_dialog_owned_by_a_scrolled_widget_does_not_scroll_it(shown: tk.Tk) -> None:
    frame = scroll.ScrollFrame(shown)
    frame.pack(fill="both", expand=True)
    for number in range(100):
        tk.Label(frame.body, text=str(number)).pack()
    dialog = tk.Toplevel(frame.body)
    dialog.geometry("200x100+500+500")
    entry = tk.Entry(dialog)
    entry.pack()
    dialog.wait_visibility()
    shown.update()
    entry.focus_force()
    shown.update()
    assert frame.canvas.yview()[0] == 0
    entry.event_generate("<Button-5>" if shown.tk.call("tk", "windowingsystem") == "x11" else "<MouseWheel>")
    assert frame.canvas.yview()[0] == 0


def test_a_scroll_frame_knows_the_short_name_of_background(shown: tk.Tk) -> None:
    frame = scroll.ScrollFrame(shown)
    frame.configure(bg="red")
    assert {str(part.cget("background")) for part in (frame, frame.body, frame.canvas)} == {"red"}


def test_a_pane_added_later_gets_its_size(shown: tk.Tk) -> None:
    split = panes.Panes(shown)
    split.pack(fill="both", expand=True)
    for size in (100, 100):
        split.add_pane(tk.Frame(split), size)
    shown.update()
    split.add_pane(tk.Frame(split), 150)
    shown.update()
    shown.update()
    assert split.sizes()[2] == 150 and min(split.sizes()) > 20


def test_a_separator_asks_for_its_thickness_only(shown: tk.Tk) -> None:
    flat, upright = shapes.Separator(shown, thickness=2), shapes.Separator(shown, orient="vertical")
    assert flat.winfo_reqheight() == 2 and upright.winfo_reqwidth() == 1


def test_shape_colours_can_be_set_as_items(shown: tk.Tk) -> None:
    shape, rule = shapes.Shape(shown), shapes.Separator(shown)
    shape["fill"] = "red"
    rule["colour"] = "blue"
    assert (shape.fill, rule.colour) == ("red", "blue")


def test_long_category_labels_do_not_overlap(shown: tk.Tk) -> None:
    plot = chart.Chart(shown)
    plot.place(x=0, y=0, width=400, height=300)
    plot.set_data([f"Department of Transportation {number}" for number in range(8)], {"s": [1] * 8})
    shown.update()
    boxes = [plot.bbox(item) for item in plot.find_all()
             if plot.type(item) == "text" and plot.itemcget(item, "text").startswith("Department")]
    assert boxes and all(left[2] <= right[0] for left, right in zip(boxes, boxes[1:]))


def test_a_token_with_one_colour_has_it_in_both_modes(shown: tk.Tk) -> None:
    attached = theme.attach(shown, {"mode": "light", "colors": {"brand": {"light": "#123456"}}})
    label = tk.Label(shown)
    attached.bind(label, foreground="brand")
    attached.set_mode("dark")
    assert str(label.cget("foreground")) == "#123456"


def test_a_small_picture_fills_a_large_box(shown: tk.Tk, tmp_path: Path) -> None:
    picture = tk.PhotoImage(master=shown, width=10, height=10)
    picture.put("red", to=(0, 0, 10, 10))
    path = tmp_path / "small.png"
    picture.write(str(path), format="png")
    drawn = imaging.Source(shown, str(path)).render("stretch", 400, 400)
    assert not any(drawn.transparency_get(x, x) for x in range(400))


def test_covering_a_box_with_a_strip_shows_its_middle(shown: tk.Tk, tmp_path: Path) -> None:
    strip = tk.PhotoImage(master=shown, width=300, height=2)
    strip.put("red", to=(0, 0, 300, 2))
    strip.put("blue", to=(149, 0, 151, 2))
    path = tmp_path / "strip.png"
    strip.write(str(path), format="png")
    source = imaging.Source(shown, str(path))
    box = (200, 200)
    scaled, _x, _y = source._scaled_photo(imaging.plan("cover", (300, 2), box), box)
    assert scaled.width() <= 400
    drawn = source.render("cover", *box)
    assert drawn.get(100, 100) == (0, 0, 255) and drawn.get(0, 0) == (0, 0, 255)


def test_the_field_has_the_keyboard_as_soon_as_the_dialog_is_up(shown: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    focused: list[str] = []
    popup = dialogs._InputWindow.popup

    def watched(window: Any) -> None:
        popup(window)
        focused.append(str(window.tk.call("focus")) == str(window.field))  # no event has run since

    monkeypatch.setattr(dialogs._InputWindow, "popup", watched)
    answer(shown, lambda window: window.cancel())
    assert focused == [True]
