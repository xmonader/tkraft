"""Regressions in the controls: each test failed before the defect it names was fixed."""

import datetime
import gc
import tkinter as tk
import weakref
from collections.abc import Callable
from pathlib import Path
from tkinter import ttk
from typing import Any

import pytest

from tkraft import (
    buttons,
    ctl,
    fields,
    indicators,
    input,
    look,
    lookup,
    model,
    pickers,
    search,
    sliders,
    theme,
    validate,
    value,
)


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.geometry("500x400+0+0")
    tk_root.deiconify()
    tk_root.update()
    return tk_root


@pytest.fixture
def failures(screen: tk.Tk) -> list[str]:
    """What Tk reports from callbacks and from jobs whose command is gone."""
    found: list[str] = []
    screen.report_callback_exception = lambda _kind, error, _trace: found.append(str(error))  # type: ignore[assignment]
    screen.tk.createcommand("report_background", lambda message, _options=None: found.append(message))
    screen.tk.eval("interp bgerror {} report_background")
    return found


def show(widget: Any, width: int = 240, height: int = 40) -> Any:
    widget.place(x=10, y=10, width=width, height=height)
    widget.update()
    return widget


def wait(widget: tk.Misc, milliseconds: int) -> None:
    done = tk.BooleanVar(widget)
    widget.after(milliseconds, done.set, True)
    widget.wait_variable(done)


def focus(widget: tk.Misc) -> None:
    widget.focus_force()
    widget.update()


def press(widget: tk.Misc, *keys: str) -> None:
    focus(widget)
    for name in keys:
        widget.event_generate(f"<{name}>")
        widget.update()


def leave(widget: tk.Misc) -> None:
    other = tk.Entry(widget.winfo_toplevel())
    other.pack(side="bottom")
    focus(other)


# -- ImageBox ------------------------------------------------------------------------------------------------------


@pytest.fixture
def picture(screen: tk.Tk, tmp_path: Path) -> str:
    image = tk.PhotoImage(master=screen, width=30, height=20)
    image.put("#ff0000", to=(0, 0, 30, 20))
    image.write(str(tmp_path / "p.png"), format="png")
    return str(tmp_path / "p.png")


def test_an_image_box_shows_its_picture_instead_of_its_icon(screen: tk.Tk, picture: str) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    box = lookup.ImageBox(screen, icon="search")
    box.pack()
    screen.update()
    icon = str(box.cget("image"))
    box.value = picture
    assert str(box.cget("image")) == str(box._image) != icon
    attached.set_mode("dark")
    screen.update()
    box.configure(foreground="#123456")
    assert str(box.cget("image")) == str(box._image)
    box.value = ""
    assert str(box.cget("image")) not in ("", str(box._image))


def test_an_image_box_keeps_the_colours_it_was_given(screen: tk.Tk, picture: str) -> None:
    box = lookup.ImageBox(screen, bg="#ff0000", foreground="#00ff00")
    assert (str(box.cget("background")), str(box.cget("foreground"))) == ("#ff0000", "#00ff00")
    later = lookup.ImageBox(screen)
    later.configure(background="#0000ff")
    later.value = picture
    later.set_enabled(False)
    assert str(later.cget("background")) == "#0000ff"


def test_an_image_box_without_colours_follows_the_theme(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    box = lookup.ImageBox(screen)
    for mode in ("dark", "light", "dark"):
        attached.set_mode(mode)
        screen.update()
        assert str(box.cget("background")) == attached.colour("surface")
    box.configure(state="disabled")
    assert not box.enabled and str(box.cget("background")) == attached.colour("surface_alt")


# -- pickers -------------------------------------------------------------------------------------------------------


def test_leaving_a_lookup_keeps_the_id_of_a_name_that_differs_only_in_case(screen: tk.Tk) -> None:
    table = model.TableModel(rows=[{"id": 1, "name": "Bob"}, {"id": 2, "name": "bob"}])
    box = show(lookup.LookupCombo(screen, model=table, key="id", text="name"))
    box.value = 2
    seen: list[Any] = []
    box.on_change = seen.append
    focus(box.entry)
    leave(box)
    assert box.value == 2 and seen == []


def test_enter_picks_the_item_that_was_typed_in_full(screen: tk.Tk) -> None:
    box = show(pickers.AutoCombobox(screen, items=["Pineapple", "Pine"]))
    press(box.entry, "P", "i", "n", "e")
    assert box.shown == ["Pineapple", "Pine"] and box.active == "Pine"
    press(box.entry, "Return")
    assert box.value == "Pine"


def test_a_key_that_edits_nothing_does_not_open_the_list(screen: tk.Tk) -> None:
    box = show(pickers.AutoCombobox(screen, items=["Pineapple", "Pine"], value="Pine"))
    press(box.entry, "Home")
    assert not box.is_open
    press(box.entry, "Return")
    assert box.value == "Pine"


@pytest.mark.parametrize("make", [pickers.DateField, pickers.AutoCombobox])
def test_disabling_a_picker_closes_its_popup_and_keeps_it_closed(screen: tk.Tk, make: Callable[..., Any]) -> None:
    field = show(make(screen, **({"items": ["a", "b"]} if make is pickers.AutoCombobox else {})))
    field.button.event_generate("<Button-1>")
    screen.update()
    assert field._popup is not None and field._popup.is_open
    field.set_enabled(False)
    assert field._popup is None
    field.button.event_generate("<Button-1>")
    screen.update()
    assert field._popup is None


@pytest.mark.parametrize("make", [pickers.DateField, pickers.AutoCombobox])
def test_state_and_set_enabled_of_a_picker_agree(screen: tk.Tk, make: Callable[..., Any]) -> None:
    field = make(screen, state="disabled")
    field.set_enabled(True)
    assert (field.cget("state"), str(field.entry.cget("state")), field.enabled) == ("normal", "normal", True)
    field.set_enabled(False)
    field.configure(state="readonly")
    assert (field["state"], field.enabled) == ("readonly", True)
    field.configure(state="disabled")
    field.set_enabled(True)
    assert field["state"] == "readonly"


def test_passing_through_a_date_field_keeps_the_seconds_its_format_hides(screen: tk.Tk) -> None:
    moment = datetime.datetime(2030, 1, 5, 13, 45, 30)
    field = show(pickers.DateField(screen, mode="datetime", value=moment))
    seen: list[Any] = []
    field.on_change = seen.append
    press(field.entry, "Left")
    leave(field)
    assert field.value == moment and seen == []


# -- the value helpers ---------------------------------------------------------------------------------------------


def test_a_shared_variable_can_be_written_after_a_watched_entry_is_destroyed(screen: tk.Tk) -> None:
    shared = tk.StringVar(screen)
    entry = tk.Entry(screen, textvariable=shared)
    value.watch(entry, lambda: None)
    input.attach_placeholder(entry, "Name")
    entry.destroy()
    shared.set("x")
    assert shared.get() == "x" and shared.trace_info() == []


def test_enabling_leaves_a_read_only_entry_read_only(screen: tk.Tk) -> None:
    plain, number = tk.Entry(screen, state="readonly"), fields.NumberEntry(screen, state="readonly")
    labelled = fields.LabeledEntry(screen, state="readonly")
    for widget, entry in ((plain, plain), (number, number), (labelled, labelled.entry)):
        value.set_enabled(widget, True)
        assert str(entry.cget("state")) == "readonly"
        value.set_enabled(widget, False)
        value.set_enabled(widget, False)
        assert str(entry.cget("state")) == "disabled"
        value.set_enabled(widget, True)
        assert str(entry.cget("state")) == "readonly"


@pytest.mark.parametrize("make", [tk.Scale, ttk.Scale])
def test_watching_a_scale_keeps_its_own_command(screen: tk.Tk, make: Callable[..., Any]) -> None:
    moved: list[float] = []
    heard: list[bool] = []
    scale = make(screen, from_=0, to=100, command=lambda position: moved.append(float(position)))
    scale.pack()
    screen.update()
    value.watch(scale, lambda: heard.append(True))
    scale.set(9)
    screen.update()
    assert moved == [9.0] and heard == [True]


@pytest.mark.parametrize("make", [tk.Checkbutton, ttk.Checkbutton])
def test_a_check_button_is_read_and_written_with_its_own_values(screen: tk.Tk, make: Callable[..., Any]) -> None:
    choice = tk.StringVar(screen, value="none")
    button = make(screen, variable=choice, onvalue="yes", offvalue="none")
    assert value.read(button) is False
    value.write(button, True)
    assert choice.get() == "yes" and value.read(button) is True
    value.write(button, False)
    assert choice.get() == "none"
    flag = tk.BooleanVar(screen, value=True)
    assert value.read(make(screen, variable=flag)) is True


# -- what a destroyed control leaves behind -------------------------------------------------------------------------

MAKERS: list[Callable[[tk.Misc], Any]] = [
    buttons.Switch, buttons.SplitButton, buttons.ButtonGroup, buttons.LinkLabel, sliders.RangeSlider, sliders.Dial,
    sliders.Rating, indicators.Led, indicators.Badge, indicators.BusySpinner, search.SearchBox, search.TagInput,
    search.Breadcrumb, pickers.DateField, pickers.TimeField, pickers.ColorField, pickers.AutoCombobox, pickers.MonthCalendar, fields.ShortcutEntry,
    fields.LabeledEntry, fields.PickerField, lookup.ImageBox,
    lambda master: fields.NumberEntry(master, placeholder="0"),
    lambda master: fields.RadioGroup(master, items=["a", "b"]),
    lambda master: fields.CheckGroup(master, items=["a", "b"]),
]


@pytest.mark.parametrize("themed", [False, True])
def test_a_destroyed_control_is_collected_with_its_commands_and_listeners(screen: tk.Tk, themed: bool) -> None:
    attached = theme.attach(screen, {"mode": "light"}) if themed else None

    def commands() -> int:
        names = screen.tk.splitlist(screen.tk.call("info", "commands"))
        return len([name for name in names if not str(name).startswith("pyimage")])  # paint keeps a limited number of images

    def cycle(make: Callable[[tk.Misc], Any]) -> weakref.ref[Any]:
        widget = make(screen)
        widget.pack()
        screen.update()
        widget.destroy()
        return weakref.ref(widget)

    for make in MAKERS:
        cycle(make)  # the first one may fill a cache
    screen.update()
    gc.collect()
    listeners = len(attached._listeners) if attached is not None else 0
    before = commands()
    kept = [cycle(make) for make in MAKERS]
    screen.update()
    gc.collect()
    assert [type(found).__name__ for ref in kept if (found := ref()) is not None] == []
    assert commands() <= before
    if attached is not None:
        assert len(attached._listeners) == listeners


def test_a_validator_does_not_outlive_its_form(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    before = len(attached._listeners)
    form = tk.Toplevel(screen)
    validate.Validator(form)
    form.destroy()
    assert len(attached._listeners) == before


def test_a_control_destroyed_with_work_pending_reports_nothing(screen: tk.Tk, failures: list[str]) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    switch = show(buttons.Switch(screen))
    switch.toggle()
    assert switch._animation is not None
    switch.destroy()
    tags = show(search.TagInput(screen))
    focus(tags.entry)
    leave(tags)
    tags.destroy()
    themed = [show(fields.LabeledEntry(screen)), show(fields.PickerField(screen)), show(buttons.Switch(screen))]
    attached.set_mode("dark")
    for widget in themed:
        widget.destroy()
    box = show(pickers.AutoCombobox(screen, items=["a"]))
    focus(box.entry)
    box.entry.event_generate("<a>")
    box.destroy()
    wait(screen, 200)
    assert failures == []


# -- drawn controls ------------------------------------------------------------------------------------------------


def test_a_disabled_dial_or_rating_takes_a_value_from_the_program_only(screen: tk.Tk) -> None:
    dial = show(sliders.Dial(screen, value=10, state="disabled"), 96, 96)
    rating = show(sliders.Rating(screen, value=1, state="disabled"))
    for widget in (dial, rating):
        press(widget, "End", "Right", "Home")
    assert (dial.value, rating.value) == (10, 1)
    dial.value, rating.value = 50, 4
    assert (dial.value, rating.value) == (50, 4)


def test_a_rating_ignores_a_superscript_digit(screen: tk.Tk) -> None:
    rating = sliders.Rating(screen, value=3)
    event = tk.Event()
    for event.char in ("\u00b2", "", "x"):
        rating._digit(event)
    assert rating.value == 3
    event.char = "2"
    rating._digit(event)
    assert rating.value == 2


@pytest.mark.parametrize("x", [-30, 390])
def test_a_rating_ignores_a_release_beside_the_stars(screen: tk.Tk, x: int) -> None:
    rating = show(sliders.Rating(screen, value=3), 400, 28)
    rating.event_generate("<ButtonPress-1>", x=50, y=10)
    rating.event_generate("<ButtonRelease-1>", x=x, y=10)
    assert rating.value == 3


@pytest.mark.parametrize("make", [buttons.Switch, buttons.SplitButton, buttons.ButtonGroup, sliders.Rating])
def test_disabling_a_control_under_the_pointer_ends_its_hover_look(screen: tk.Tk, make: Callable[..., Any]) -> None:
    widget = show(make(screen), 130, 28)
    resting = widget._hover
    widget.event_generate("<Motion>", x=20, y=10)
    assert widget._hover != resting and str(widget.cget("cursor")) == "hand2"
    widget.configure(state="disabled")
    assert widget._hover == resting and str(widget.cget("cursor")) == ""
    widget.configure(state="normal")
    widget.event_generate("<Motion>", x=21, y=10)
    assert str(widget.cget("cursor")) == "hand2"


def test_the_maximum_is_reachable_when_the_steps_do_not_land_on_it(screen: tk.Tk) -> None:
    slider = show(sliders.RangeSlider(screen, minimum=0, maximum=10, low=0, high=9, step=3))
    assert slider.maximum == 10
    slider.value = (0, 10)
    assert slider.value == (0, 10)
    dial = show(sliders.Dial(screen, minimum=0, maximum=10, value=0, step=3), 96, 96)
    press(dial, "End")
    assert dial.value == 10
    press(dial, "Down")
    assert dial.value == 6


def test_a_button_group_takes_back_a_value_that_holds_a_comma(screen: tk.Tk) -> None:
    group = buttons.ButtonGroup(screen, items=["Yes, always", "No"])
    group.choose(0)
    group.value = group.value
    assert group.value == "Yes, always"
    many = buttons.ButtonGroup(screen, items=["a", "b", "c"], mode="multi")
    many.value = {"c", "a"}
    assert many.value == ["a", "c"]
    many.value = "a, b"
    assert many.value == ["a", "b"]


def test_a_badge_refuses_a_colour_that_does_not_exist(screen: tk.Tk) -> None:
    with pytest.raises(ValueError, match="nonsense"):
        indicators.Badge(screen, count=3, colour="nonsense")
    for colour in ("danger", "accent", "#336699", "navy"):
        indicators.Badge(screen, count=3, colour=colour)


@pytest.mark.parametrize(
    "make", [buttons.Switch, search.SearchBox, search.TagInput, pickers.DateField, pickers.MonthCalendar]
)
def test_configure_answers_like_tk(screen: tk.Tk, make: Callable[..., Any]) -> None:
    widget = make(screen, state="disabled")
    assert widget.configure("width")[0] == "width" and len(widget.configure("width")) == 5
    assert widget.configure("state")[4] == widget.configure()["state"][4] == widget["state"] == "disabled"
    assert "state" in widget.keys()
    assert widget.configure(state="normal") is None and widget["state"] == "normal"


def test_cutting_a_long_text_measures_it_a_few_times() -> None:
    class Font:
        calls = 0

        def measure(self, text: str) -> int:
            self.calls += 1
            return 7 * len(text)

    font = Font()
    assert ctl.fit_text(font, "x" * 5000, 100) == "x" * 13 + "\u2026"
    assert font.calls < 20
    cut = [ctl.fit_text(Font(), "abc", width) for width in (0, 6, 7, 14, 20, 21)]
    assert cut == ["", "", "", "a\u2026", "a\u2026", "abc"]


def test_the_chips_of_a_tag_input_change_colour_with_the_theme(screen: tk.Tk) -> None:
    attached = theme.attach(screen, {"mode": "light"})
    tags = show(search.TagInput(screen, tags=["x"]))
    attached.set_mode("dark")
    screen.update()
    label, cross = (part for part in tags._chips[0].winfo_children() if isinstance(part, tk.Label))
    assert str(label.cget("foreground")) == attached.colour("accent")
    assert str(cross.cget("foreground")) == attached.colour("accent")
    cross.event_generate("<Enter>")
    assert str(cross.cget("foreground")) == look.colours(screen)["danger"]


# -- shortcuts and validation ----------------------------------------------------------------------------------------


def test_a_shortcut_with_a_digit_is_a_key_and_not_a_mouse_button(screen: tk.Tk) -> None:
    sequence = fields.sequence_of("Ctrl+1")
    assert sequence == "<Control-Key-1>" and fields.shortcut_of(sequence) == "Ctrl+1"
    entry = tk.Entry(screen)
    entry.pack()
    pressed: list[bool] = []
    entry.bind(sequence, lambda _e: pressed.append(True))
    focus(entry)
    entry.event_generate("<Control-Button-1>")
    assert pressed == []
    entry.event_generate("<Control-Key-1>")
    assert pressed == [True]
    with pytest.raises(ValueError, match="not a shortcut"):
        fields.sequence_of("Ctrl+hello world")


def test_new_rules_replace_the_old_message_and_free_the_button(screen: tk.Tk) -> None:
    form = validate.Validator(screen)
    entry, button = tk.Entry(screen), tk.Button(screen)
    entry.pack()
    form.guard(button)
    form.add(entry, required=True)
    form.validate_all()
    label = form.fields[0]._label
    assert label is not None and str(button.cget("state")) == "disabled"
    form.add(entry, required=False)
    assert not label.winfo_exists() and str(button.cget("state")) == "normal"
    form.add(entry, required=True)
    assert str(button.cget("state")) == "disabled"
    form.drop(entry)
    assert form.fields == [] and str(button.cget("state")) == "normal"


def test_destroying_the_only_invalid_field_frees_the_button(screen: tk.Tk) -> None:
    form = validate.Validator(screen)
    entry, button = tk.Entry(screen), tk.Button(screen)
    form.add(entry, required=True)
    form.guard(button)
    assert str(button.cget("state")) == "disabled"
    entry.destroy()
    screen.update()
    assert str(button.cget("state")) == "normal"


def test_closing_a_form_does_not_announce_it_as_valid(screen: tk.Tk) -> None:
    window = tk.Toplevel(screen)
    form = validate.Validator(window)
    form.add(tk.Entry(window), required=True)
    form.changed()
    told: list[bool] = []
    form.on_change(lambda: told.append(form.valid))
    window.destroy()
    screen.update()
    assert told == []


# -- typing, placeholders and layout -------------------------------------------------------------------------------


def test_a_comma_closes_the_suggestions_of_the_tag_it_ends(screen: tk.Tk) -> None:
    tags = show(search.TagInput(screen, suggestions=["python", "pytest"]))
    press(tags.entry, "p", "y")
    assert tags._popup is not None
    press(tags.entry, "comma")
    assert tags.value == ["py"] and tags._popup is None


def test_disabling_a_search_box_drops_the_search_that_was_due(screen: tk.Tk) -> None:
    box = show(search.SearchBox(screen, search_on="change", delay=30))
    searched: list[str] = []
    box.on_search = searched.append
    box.value = "abc"
    box.configure(state="disabled")
    wait(screen, 100)
    assert searched == []


def test_a_placeholder_has_the_background_of_the_disabled_entry(screen: tk.Tk) -> None:
    makers = (fields.LabeledEntry, fields.PickerField, fields.NumberEntry, fields.ShortcutEntry)
    for make in makers:
        field = make(screen, placeholder="hint")
        field.apply_palette({"surface": "#ffffff", "surface_alt": "#cccccc"})
        for enabled, colour in ((False, "#cccccc"), (True, "#ffffff")):
            field.set_enabled(enabled)
            assert str(field.entry._tkrad_placeholder.label.cget("background")) == colour
    for make in (pickers.DateField, pickers.AutoCombobox):
        field = make(screen, placeholder="hint")
        field.apply_palette({"surface": "#ffffff", "surface_alt": "#cccccc"})
        for state, colour in (("disabled", "#cccccc"), ("normal", "#ffffff"), ("readonly", "#cccccc")):
            field.configure(state=state)
            assert str(field._hint.label.cget("background")) == colour


def test_the_calendar_keys_work_after_limits_that_exclude_the_cursor(screen: tk.Tk) -> None:
    calendar = show(pickers.MonthCalendar(screen), 300, 260)
    first = datetime.date.today() + datetime.timedelta(days=100)
    calendar.set_limits(minimum=first)
    assert calendar.cursor == first and calendar.month == (first.year, first.month) and calendar.value is None
    press(calendar, "Right")
    assert calendar.value == first + datetime.timedelta(days=1)


def test_a_number_too_long_for_a_field_is_a_value_error(screen: tk.Tk) -> None:
    field = fields.NumberEntry(screen, value=5)
    with pytest.raises(ValueError, match="too many digits"):
        field.value = 1e100
    assert field.value == 5


@pytest.mark.parametrize("manager", ["pack", "grid", "place"])
def test_a_control_comes_back_in_the_container_it_was_hidden_in(screen: tk.Tk, manager: str) -> None:
    container = tk.Frame(screen)
    container.pack()
    first, second = tk.Label(screen, text="1"), tk.Label(screen, text="2")
    for label in (first, second):
        getattr(label, manager)(in_=container)
    value.set_visible(first, False)
    value.set_visible(first, True)
    assert getattr(first, f"{manager}_info")()["in"] is container
    if manager == "pack":
        assert container.pack_slaves() == [first, second]


@pytest.mark.parametrize("at", [50, 100])
def test_handles_that_meet_can_be_dragged_apart(screen: tk.Tk, at: int) -> None:
    slider = show(sliders.RangeSlider(screen, low=at, high=at))
    x = round(slider._coordinate(at))
    slider.event_generate("<ButtonPress-1>", x=x, y=18)
    slider.event_generate("<B1-Motion>", x=round(slider._coordinate(20)), y=18)
    slider.event_generate("<ButtonRelease-1>", x=x, y=18)
    assert slider.value == (20, at) and slider.active == "low"


def test_a_loop_may_drop_every_field(tk_root: tk.Tk) -> None:
    from tkraft.validate import Validator

    rules = Validator(tk_root)
    for _ in range(4):
        rules.add(tk.Entry(tk_root), required=True)
    for field in rules.fields:
        rules.drop(field.widget)
    assert rules.fields == [] and rules.valid


def test_read_only_is_remembered_for_one_disable_only(tk_root: tk.Tk) -> None:
    from tkraft import value

    entry = tk.Entry(tk_root, state="readonly")
    value.set_enabled(entry, False)
    value.set_enabled(entry, True)
    assert entry.cget("state") == "readonly"
    entry.configure(state="normal")
    entry.configure(state="disabled")
    value.set_enabled(entry, True)
    assert entry.cget("state") == "normal"


@pytest.mark.parametrize(("colors", "expected"), [({}, sliders.GOLD), ({"warning": {"light": "#0000ff", "dark": "#0000ff"}}, "#0000ff")])
def test_rating_stars_are_gold_unless_the_theme_has_its_own_warning_colour(tk_root: tk.Tk, colors: dict, expected: str) -> None:
    tk_root.deiconify()
    theme.attach(tk_root, {"mode": "light", "colors": colors})
    rating = sliders.Rating(tk_root, value=5)
    rating.pack()
    tk_root.update()
    star = rating._pictures[0]
    assert "#{:02x}{:02x}{:02x}".format(*star.get(star.width() // 2, 15)) == expected


@pytest.mark.parametrize("how", ["enter", "click", "typed"])
def test_a_combobox_may_be_destroyed_by_its_own_on_change(screen: tk.Tk, how: str) -> None:
    errors: list[BaseException] = []
    screen.report_callback_exception = lambda _kind, error, _trace: errors.append(error)  # type: ignore[method-assign,assignment]
    box = show(pickers.AutoCombobox(screen, items=["Pineapple", "Pine"]))
    box.entry.focus_force()
    screen.update()
    box.on_change = lambda _value: box.destroy()
    if how == "typed":
        box.entry.insert(0, "pine")
    else:
        box.open_list()
        screen.update()
    if how == "click":
        box._clicked(0)
    else:
        if how == "enter":
            box.entry.event_generate("<KeyPress>", keysym="Down")
        box.entry.event_generate("<KeyPress>", keysym="Return")
    screen.update()
    assert not box.winfo_exists() and errors == []
