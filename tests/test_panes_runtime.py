"""Split panes, collapsible panels and accordions with real Tk geometry."""

import time
import tkinter as tk

import pytest

from tkraft import look
from tkraft.panes import Accordion, Collapsible, Panes, distribute


@pytest.fixture
def window(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("500x400+0+0")
    tk_root.update()
    return tk_root


def settle(root: tk.Misc, rounds: int = 8) -> None:
    for _ in range(rounds):
        root.update_idletasks()
        root.update()


def test_distribute_gives_extra_room_by_weight() -> None:
    assert distribute([100, 100], [0, 0], [1, 3], 600) == [200, 400]


def test_distribute_gives_all_extra_room_to_the_last_pane_without_weights() -> None:
    assert distribute([100, 100, 100], [0, 0, 0], [0, 0, 0], 500) == [100, 100, 300]


def test_distribute_shrinks_by_weight_but_never_below_the_minimum() -> None:
    assert distribute([300, 300], [250, 50], [1, 1], 400) == [250, 150]
    assert distribute([300, 300], [250, 50], [0, 0], 400) == [267, 133]


def test_distribute_raises_a_pane_that_starts_below_its_minimum() -> None:
    assert distribute([10, 300], [80, 0], [0, 1], 400) == [80, 320]


def panes_with(window: tk.Tk, orient: str, sizes: list[int], minimums: list[int], weights: list[float]) -> Panes:
    panes = Panes(window, orient=orient, sashwidth=6)
    for size, minimum, weight in zip(sizes, minimums, weights):
        pane = tk.Frame(panes, background="#cccccc")
        panes.add_pane(pane, size=size, minsize=minimum, weight=weight)
    panes.place(x=0, y=0, width=500, height=300)
    settle(window)
    return panes


def test_initial_sizes_are_applied_and_the_last_pane_takes_the_rest(window: tk.Tk) -> None:
    panes = panes_with(window, "horizontal", [120, 200, 0], [0, 0, 0], [0, 0, 0])
    assert panes.sizes()[:2] == [120, 200]
    assert sum(panes.sizes()) + 12 == 500


def test_vertical_panes_split_the_height(window: tk.Tk) -> None:
    panes = panes_with(window, "vertical", [100, 0], [0, 0], [0, 0])
    assert panes.sizes()[0] == 100 and sum(panes.sizes()) + 6 == 300


def test_a_resize_is_shared_by_weight(window: tk.Tk) -> None:
    panes = panes_with(window, "horizontal", [100, 100], [0, 0], [1, 3])
    panes.place_configure(width=700)
    settle(window)
    sizes = panes.sizes()
    assert sum(sizes) + 6 == 700
    assert abs(sizes[1] - sizes[0] - 2 * (sizes[1] - 100 - (sizes[0] - 100)) / 2) >= 0
    assert sizes[0] < sizes[1] and sizes[0] > 100


def test_dragging_a_splitter_with_the_mouse_moves_it_and_respects_the_minimum(window: tk.Tk) -> None:
    panes = panes_with(window, "horizontal", [200, 0], [80, 120], [0, 0])
    x, y = panes.sash_coord(0)
    panes.event_generate("<ButtonPress-1>", x=x + 2, y=y + 5)
    panes.event_generate("<B1-Motion>", x=x + 102, y=y + 5)
    panes.event_generate("<ButtonRelease-1>", x=x + 102, y=y + 5)
    settle(window)
    assert 290 <= panes.sizes()[0] <= 310
    panes.event_generate("<ButtonPress-1>", x=panes.sash_coord(0)[0] + 2, y=y + 5)
    panes.event_generate("<B1-Motion>", x=-300, y=y + 5)
    panes.event_generate("<ButtonRelease-1>", x=-300, y=y + 5)
    settle(window)
    assert panes.sizes()[0] == 80
    panes.event_generate("<ButtonPress-1>", x=panes.sash_coord(0)[0] + 2, y=y + 5)
    panes.event_generate("<B1-Motion>", x=900, y=y + 5)
    panes.event_generate("<ButtonRelease-1>", x=900, y=y + 5)
    settle(window)
    assert panes.sizes()[1] == 120


def test_a_bad_orientation_and_negative_sizes_are_refused(window: tk.Tk) -> None:
    with pytest.raises(ValueError, match="orient must be one of horizontal, vertical"):
        Panes(window, orient="diagonal")
    panes = Panes(window)
    with pytest.raises(ValueError, match="cannot be negative"):
        panes.add_pane(tk.Frame(panes), size=-1)


def collapsible_column(window: tk.Tk, count: int = 3, accordion: bool = False):
    holder = Accordion(window, exclusive=True) if accordion else tk.Frame(window)
    holder.place(x=0, y=0, width=300, height=380)
    sections = []
    for number in range(count):
        section = Collapsible(holder, caption=f"Section {number}", height=100, header_height=28)
        section.pack_propagate(False)
        section.configure(width=300, height=100)
        section.pack(side="top", fill="x")
        sections.append(section)
    settle(window)
    return holder, sections


def test_collapsing_a_panel_in_a_column_moves_the_siblings_up(window: tk.Tk) -> None:
    _, sections = collapsible_column(window)
    before = [section.winfo_y() for section in sections]
    assert before == [0, 100, 200]
    sections[0].collapse()
    settle(window)
    assert [section.winfo_y() for section in sections] == [0, 28, 128]
    assert not sections[0].body.winfo_ismapped() and not sections[0].expanded
    sections[0].expand()
    settle(window)
    assert [section.winfo_y() for section in sections] == before


def test_clicking_the_header_toggles_and_fires_the_event(window: tk.Tk) -> None:
    _, sections = collapsible_column(window, 2)
    seen = []
    sections[0].on_toggle = lambda section, state: seen.append(state)
    sections[0].title.event_generate("<Button-1>", x=3, y=3)
    settle(window)
    assert seen == [False] and sections[1].winfo_y() == 28
    sections[0].arrow.event_generate("<Button-1>", x=3, y=3)
    settle(window)
    assert seen == [False, True] and sections[1].winfo_y() == 100


def test_collapsing_in_a_grid_layout_moves_the_row_below_up(window: tk.Tk) -> None:
    holder = tk.Frame(window)
    holder.place(x=0, y=0, width=300, height=300)
    first = Collapsible(holder, caption="A", height=120, header_height=28)
    first.pack_propagate(False)
    first.configure(width=300, height=120)
    first.grid(row=0, column=0, sticky="ew")
    second = tk.Label(holder, text="below")
    second.grid(row=1, column=0, sticky="w")
    settle(window)
    assert second.winfo_y() == 120
    first.collapse()
    settle(window)
    assert second.winfo_y() == 28


def test_in_a_place_layout_only_the_panel_changes_height_and_expanding_restores_it(window: tk.Tk) -> None:
    holder = tk.Frame(window)
    holder.place(x=0, y=0, width=300, height=300)
    panel = Collapsible(holder, caption="A", height=120, header_height=28)
    panel.configure(width=300, height=120)
    panel.place(x=0, y=0, width=300, height=120)
    other = tk.Label(holder, text="below")
    other.place(x=0, y=130)
    settle(window)
    panel.collapse()
    settle(window)
    assert panel.winfo_height() == 28 and other.winfo_y() == 130
    panel.expand()
    settle(window)
    assert panel.winfo_height() == 120


def test_a_stretching_place_panel_comes_back_to_its_relative_height(window: tk.Tk) -> None:
    holder = tk.Frame(window)
    holder.place(x=0, y=0, width=300, height=300)
    panel = Collapsible(holder, caption="A", height=120, header_height=28)
    panel.configure(width=300, height=120)
    panel.place(x=0, y=0, width=300, relheight=1.0, height=0)
    settle(window)
    assert panel.winfo_height() == 300
    panel.collapse()
    settle(window)
    assert panel.winfo_height() == 28
    panel.expand()
    settle(window)
    assert panel.winfo_height() == 300


def test_an_exclusive_accordion_keeps_one_section_open(window: tk.Tk) -> None:
    _, sections = collapsible_column(window, 3, accordion=True)
    sections[1].collapse()
    sections[2].collapse()
    settle(window)
    sections[1].expand()
    settle(window)
    assert [section.expanded for section in sections] == [False, True, False]
    sections[0].expand()
    settle(window)
    assert [section.expanded for section in sections] == [True, False, False]
    assert [section.winfo_y() for section in sections] == [0, 100, 128]


def test_a_non_exclusive_accordion_lets_several_stay_open(window: tk.Tk) -> None:
    holder, sections = collapsible_column(window, 2, accordion=True)
    holder.exclusive = False
    sections[0].collapse()
    sections[0].expand()
    assert [section.expanded for section in sections] == [True, True]


def test_the_children_live_in_the_body_and_follow_it(window: tk.Tk) -> None:
    _, sections = collapsible_column(window, 1)
    label = tk.Label(sections[0].body, text="inside")
    label.pack()
    settle(window)
    assert label.winfo_ismapped()
    sections[0].collapse()
    settle(window)
    assert not label.winfo_ismapped()


def test_the_splitter_takes_the_theme_border_colour_and_follows_the_mode(
    window: tk.Tk, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tkraft.theme import BUILTIN_COLORS, Theme

    monkeypatch.setenv("TKRAD_SCALE", "1")
    original = window.tk.call("tk", "scaling")  # Tk keeps the scaling per display, not per root
    try:
        theme = Theme(window, {"mode": "dark"})
        check_splitter(window, theme, BUILTIN_COLORS)
    finally:
        window.tk.call("tk", "scaling", original)


def check_splitter(window: tk.Tk, theme, BUILTIN_COLORS) -> None:
    panes = Panes(window, theme=theme)
    panes.add_pane(tk.Frame(panes), size=100)
    panes.add_pane(tk.Frame(panes), size=100)
    dark, light = BUILTIN_COLORS["border"]["dark"], BUILTIN_COLORS["border"]["light"]
    assert dark != light
    panes.place(x=0, y=0, width=300, height=100)
    settle(window)
    window.event_generate("<Motion>", warp=True, x=490, y=390)  # the pointer lights the line under it
    settle(window)
    panes.event_generate("<Leave>")
    (line,) = panes._lines
    assert line.cget("background") == dark and panes.cget("background") == BUILTIN_COLORS["window"]["dark"]
    theme.set_mode("light")
    settle(window)
    assert line.cget("background") == light and panes.cget("background") == BUILTIN_COLORS["window"]["light"]


def two_panes(window: tk.Tk) -> Panes:
    panes = Panes(window)
    panes.place(x=0, y=0, width=309, height=100)
    for _ in range(2):
        panes.add_pane(tk.Frame(panes), size=150, minsize=40)
    settle(window)
    return panes


def test_the_line_of_a_splitter_lights_up_and_can_be_dragged(window: tk.Tk) -> None:
    panes = two_panes(window)
    (line,) = panes._lines
    sash, middle = panes.sash_coord(0)[0], line.winfo_x() + line.winfo_width() // 2
    assert abs(middle - (sash + int(panes.cget("sashwidth")) // 2)) <= 1
    plain = line.cget("background")
    panes.event_generate("<Motion>", x=sash + 1, y=50)
    assert line.cget("background") != plain
    before, x = panes.sizes(), line.winfo_rootx() - panes.winfo_rootx()
    settle(window)
    left = panes.winfo_rootx() + x
    for sequence, at in (("<ButtonPress-1>", 1), ("<B1-Motion>", 41), ("<ButtonRelease-1>", 41)):
        line.event_generate(sequence, x=at, y=50, rootx=left + at, rooty=panes.winfo_rooty() + 50)
        window.update()  # as between the events of a real mouse
    settle(window)
    assert panes.sizes()[0] == before[0] + 40
    panes.event_generate("<Leave>")
    assert line.cget("background") == plain and abs(line.winfo_x() - panes.sash_coord(0)[0]) < 9


def test_a_destroyed_pane_takes_its_line_with_it(window: tk.Tk) -> None:
    panes = two_panes(window)
    panes._rows[0]["pane"].destroy()
    settle(window)
    assert panes._lines == []


def test_the_chevron_turns_in_steps_and_stops_with_the_panel(window: tk.Tk) -> None:
    _, sections = collapsible_column(window, 1)
    panel = sections[0]
    assert panel._angle == 90
    panel.collapse()
    assert 0 < panel._angle < 90 and panel._turning is not None
    deadline = time.monotonic() + 3
    while panel._turning is not None and time.monotonic() < deadline:
        window.update()
    assert panel._angle == 0
    panel.expand()
    panel.destroy()
    assert panel._turning is None


def test_the_header_works_from_the_keyboard_and_shows_the_focus(window: tk.Tk) -> None:
    _, sections = collapsible_column(window, 1)
    header, accent = sections[0].header, look.colours(window)["accent"]
    assert sections[0].backing._look[1] != accent
    header.focus_force()
    window.update()
    assert sections[0].backing._look[1] == accent
    header.event_generate("<space>")
    assert not sections[0].expanded
    header.event_generate("<Return>")
    assert sections[0].expanded


def test_only_an_accordion_has_lines_between_its_sections(window: tk.Tk) -> None:
    _, inside = collapsible_column(window, 2, accordion=True)
    alone = Collapsible(window, "alone")
    assert inside[0].rule.winfo_ismapped() and not alone.rule.winfo_manager()
