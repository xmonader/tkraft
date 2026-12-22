"""TileView: wrapping tiles, drawing only what shows, selection and keys, images, models."""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont

import pytest

from tkraft.model import TableModel
from tkraft.tiles import TileView, wrap_caption

_CLOCK = iter(range(1_000, 10**9, 5_000))


@pytest.fixture
def screen(tk_root: tk.Tk) -> tk.Tk:
    tk_root.deiconify()
    tk_root.geometry("700x400+0+0")
    tk_root.update()
    return tk_root


def key(widget: tk.Misc, keysym: str, state: int = 0) -> None:
    widget.focus_force()
    widget.update()
    widget.event_generate("<KeyPress>", keysym=keysym, state=state)
    widget.update()


def tiles(screen: tk.Tk, count: int = 20, **options) -> TileView:
    view = TileView(screen, items=[{"text": f"Item {n}"} for n in range(count)], **options)
    view.pack(fill="both", expand=True)
    screen.update()
    return view


def click_tile(view: TileView, index: int, state: int = 0) -> None:
    width, height = view.tile_size
    row, column = divmod(index, view.columns)
    view.canvas.event_generate("<Button-1>", x=column * width + 10, y=row * height - view._top + 10, state=state, time=next(_CLOCK))


def png(path, colour: str, size: int) -> str:
    image = tk.PhotoImage(width=size, height=size)
    image.put(colour, to=(0, 0, size, size))
    image.write(str(path), format="png")
    return str(path)


# -- captions ---------------------------------------------------------------------------------------------------------


def test_captions_wrap_at_spaces_cut_long_words_and_end_in_an_ellipsis(tk_root: tk.Tk) -> None:
    font = tkfont.Font(root=tk_root, family="DejaVu Sans", size=10)
    width = font.measure("hello world") + 2
    assert wrap_caption(font, "hello world", width) == "hello world"
    assert wrap_caption(font, "hello world again", width) == "hello world\nagain"
    cut = wrap_caption(font, "one two three four five six seven", width)
    lines = cut.split("\n")
    assert len(lines) == 2 and lines[-1].endswith("\u2026") and all(font.measure(line) <= width for line in lines)
    long_word = wrap_caption(font, "x" * 80, width)
    assert all(font.measure(line) <= width for line in long_word.split("\n")) and long_word.endswith("\u2026")
    assert wrap_caption(font, "", width) == "" and wrap_caption(font, "   ", width) == ""
    assert wrap_caption(font, "a b", 1) != ""  # a width that fits nothing still returns something


# -- flowing ---------------------------------------------------------------------------------------------------------


def test_tiles_flow_to_the_width_and_a_bar_appears_when_they_do_not_fit(screen: tk.Tk) -> None:
    view = tiles(screen, 40)
    width, height = view.tile_size
    assert view.columns == screen.winfo_width() // width or view.columns == (screen.winfo_width() - view.vbar.winfo_reqwidth()) // width
    assert view.vbar.winfo_ismapped()
    few = TileView(screen, items=["a", "b"])
    few.pack(fill="both", expand=True, side="bottom")
    view.pack_forget()
    screen.update()
    assert few.columns >= 2 and not few.vbar.winfo_ismapped()
    view.pack(fill="both", expand=True)
    screen.geometry("320x400")
    screen.update()
    narrow = view.columns
    screen.geometry("700x400")
    screen.update()
    assert view.columns > narrow


def test_only_the_visible_tiles_are_drawn(screen: tk.Tk) -> None:
    view = tiles(screen, 100_000)
    drawn = len(view.canvas.find_all())
    assert 0 < drawn < 400
    view._scroll_to(10**9)
    assert 0 < len(view.canvas.find_all()) < 400
    first, last = view.vbar.get()
    assert last == 1.0 and first > 0.99
    view._scroll_to(0)
    assert view.vbar.get()[0] == 0.0


def test_the_wheel_and_the_bar_scroll_and_see_brings_a_tile_into_view(screen: tk.Tk) -> None:
    view = tiles(screen, 200)
    view.canvas.event_generate("<Button-5>")
    assert view._top > 0
    view.canvas.event_generate("<Button-4>")
    assert view._top == 0
    view._yview("moveto", "0.5")
    assert abs(view._top - view._total_height() * 0.5) <= 1
    view.see(0)
    assert view._top == 0
    view.see(199)
    assert view._top + view.canvas.winfo_height() >= view._total_height()
    view.see(5000)  # not a tile: nothing happens


# -- selection and keys ---------------------------------------------------------------------------------------------


def test_click_selects_ctrl_toggles_and_shift_extends(screen: tk.Tk) -> None:
    view = tiles(screen, 20, selectmode="extended")
    seen: list[list[int]] = []
    view.on_select = seen.append
    click_tile(view, 2)
    assert view.selection == [2] and seen == [[2]] and view.selected_items == [{"text": "Item 2", "image": ""}]
    click_tile(view, 5, state=0x4)
    assert view.selection == [2, 5]
    click_tile(view, 0, state=0x1)
    assert view.selection == [0, 1, 2, 3, 4, 5]
    width, height = view.tile_size
    view.canvas.event_generate("<Button-1>", x=5, y=height * 40, time=next(_CLOCK))  # empty space clears
    assert view.selection == []
    browse = tiles(screen, 20)
    click_tile(browse, 1)
    click_tile(browse, 3, state=0x4)
    assert browse.selection == [3]
    none = tiles(screen, 20, selectmode="none")
    click_tile(none, 1)
    assert none.selection == []


def test_arrows_home_end_and_pages_move_the_cursor_over_the_tiles(screen: tk.Tk) -> None:
    view = tiles(screen, 100)
    cols = view.columns
    key(view.canvas, "Right")
    assert view.selection == [0]
    key(view.canvas, "Right")
    key(view.canvas, "Down")
    assert view.selection == [1 + cols]
    key(view.canvas, "Left")
    key(view.canvas, "Up")
    assert view.selection == [0]
    key(view.canvas, "Left")
    assert view.selection == [0]  # the first tile is the end
    key(view.canvas, "End")
    assert view.selection == [99] and view._top > 0
    key(view.canvas, "Home")
    assert view.selection == [0] and view._top == 0
    key(view.canvas, "Next")
    rows = view.canvas.winfo_height() // view.tile_size[1]
    assert view.selection == [rows * cols]
    key(view.canvas, "Prior")
    assert view.selection == [0]


def test_enter_and_double_click_activate_and_escape_clears(screen: tk.Tk) -> None:
    view = tiles(screen, 10)
    seen: list[int] = []
    view.on_activate = seen.append
    key(view.canvas, "Right")
    key(view.canvas, "Return")
    assert seen == [0]
    width, height = view.tile_size
    start = next(_CLOCK)
    for offset in (0, 50):
        view.canvas.event_generate("<Button-1>", x=width + 10, y=10, time=start + offset)
    assert seen == [0, 1] and view.selection == [1]
    key(view.canvas, "Escape")
    assert view.selection == []


def test_extended_keys_space_toggles_and_ctrl_a_selects_all(screen: tk.Tk) -> None:
    view = tiles(screen, 10, selectmode="extended")
    key(view.canvas, "Right")
    key(view.canvas, "Right", 0x1)
    assert view.selection == [0, 1]
    key(view.canvas, "Right", 0x4)  # Ctrl moves the cursor only
    assert view.selection == [0, 1] and view.cursor == 2
    key(view.canvas, "space")
    assert view.selection == [0, 1, 2]
    key(view.canvas, "a", 0x4)
    assert len(view.selection) == 10


def test_the_value_is_the_selection_and_a_disabled_view_ignores_input(screen: tk.Tk) -> None:
    view = tiles(screen, 5, selectmode="extended")
    view.value = [1, 3]
    assert view.value == [1, 3]
    with pytest.raises(ValueError, match="not in the view"):
        view.value = [9]
    view.set_enabled(False)
    click_tile(view, 0)
    key(view.canvas, "Right")
    assert view.selection == [1, 3]
    with pytest.raises(ValueError, match="selectmode"):
        TileView(screen, selectmode="x")
    with pytest.raises(ValueError, match="tile_width"):
        TileView(screen, tile_width=5)
    with pytest.raises(TypeError, match="does not take"):
        TileView(screen, colour="red")
    with pytest.raises(TypeError, match="caption or a dict"):
        TileView(screen, items=[3])


# -- pictures ---------------------------------------------------------------------------------------------------------


def test_pictures_load_when_their_tile_shows_and_big_ones_shrink(screen: tk.Tk, tmp_path) -> None:
    small = png(tmp_path / "small.png", "#ff0000", 20)
    big = png(tmp_path / "big.png", "#00ff00", 200)
    loaded: list[str] = []

    def loader(path: str) -> tk.PhotoImage:
        loaded.append(path)
        return tk.PhotoImage(master=screen, file=path)

    items = [{"text": "small", "image": small}, {"text": "big", "image": big}] + [{"text": f"x{n}", "image": small} for n in range(2000)]
    view = TileView(screen, items=items, icon_size=48, loader=loader)
    view.pack(fill="both", expand=True)
    screen.update()
    assert len(loaded) < 200  # not 2002 files
    assert view._pictures[1].width() <= 48 and view._pictures[1].width() >= 24  # 200 px shrunk by 5
    assert view._pictures[0].width() == 20  # a small one is left alone
    before = len(loaded)
    view._draw()
    assert len(loaded) == before  # kept, not loaded again


def test_image_list_references_and_missing_files(screen: tk.Tk, tmp_path) -> None:
    class Lists(dict):
        pass

    icon = tk.PhotoImage(master=screen, width=16, height=16)
    view = TileView(
        screen, items=[{"text": "a", "image": "image:icons/save"}, {"text": "b", "image": str(tmp_path / "nope.png")}, {"text": "c"}],
        lists={"icons": {"save": icon}},
    )
    view.pack(fill="both", expand=True)
    screen.update()
    assert view._pictures[0] is icon and view._pictures[1] is None and view._pictures[2] is None
    broken = TileView(screen, items=[{"text": "a", "image": "image:icons/gone"}], lists={"icons": {}})
    broken.pack()
    screen.update()
    assert broken._pictures[0] is None


# -- a model -----------------------------------------------------------------------------------------------------------


def test_tiles_follow_a_model(screen: tk.Tk) -> None:
    model = TableModel(rows=[{"title": "ann", "icon": ""}, {"title": "bo", "icon": ""}, {"title": "cy", "icon": ""}])
    view = TileView(screen, model=model, caption="title", image="icon", selectmode="extended")
    view.pack(fill="both", expand=True)
    screen.update()
    assert [item["text"] for item in view.items] == ["ann", "bo", "cy"]
    view.select(1)
    view.select(2, toggle=True)
    model.insert(0, {"title": "zed", "icon": ""})
    assert [i["text"] for i in view.items] == ["zed", "ann", "bo", "cy"] and view.selection == [2, 3]
    model.set_value(2, "title", "bob")
    assert view.items[2]["text"] == "bob"
    model.remove(1)
    assert [i["text"] for i in view.items] == ["zed", "bob", "cy"] and view.selection == [1, 2]
    model.remove(1)
    assert view.selection == [1] and view.cursor == -1 or view.selection == [1]
    model.reset([{"title": "only", "icon": ""}])
    assert [i["text"] for i in view.items] == ["only"] and view.selection == []
    view.destroy()
    assert model._subscribers == []


def test_a_model_picture_column_gives_the_tile_its_image(screen: tk.Tk, tmp_path) -> None:
    path = png(tmp_path / "a.png", "#0000ff", 30)
    model = TableModel(rows=[{"name": "a", "file": path}])
    view = TileView(screen, model=model, caption="name", image="file")
    view.pack()
    screen.update()
    assert view._pictures[0].width() == 30
    model.set_value(0, "file", "")
    assert view._pictures.get(0) is None


def test_the_colours_follow_the_palette(screen: tk.Tk) -> None:
    view = tiles(screen, 3)
    view.apply_palette({"surface": "#101820", "text": "#eeeeee", "accent": "#5b9bff", "accent_text": "#000000"})
    assert str(view.canvas.cget("background")) == "#101820"
    view.select(0)
    captions = {view.canvas.itemcget(item, "fill") for item in view.canvas.find_all() if view.canvas.type(item) == "text"}
    assert captions == {"#eeeeee"}
    fill, edge, _width = view._box(0, view._colours_now(), False)
    assert edge == "#5b9bff" and fill not in ("", "#101820")


def test_the_tile_under_the_pointer_is_shaded_and_only_two_tiles_are_drawn_again(screen: tk.Tk) -> None:
    view = tiles(screen, 40)
    width, height = view.tile_size
    before = set(view.canvas.find_all())
    view.canvas.event_generate("<Motion>", x=view._margin + width + 20, y=20)
    assert view._hovered == 1 and len(before - set(view.canvas.find_all())) == len(view.canvas.find_withtag("tile1")) - 1
    view.canvas.event_generate("<Leave>")
    assert view._hovered == -1
    view.set_enabled(False)
    view.canvas.event_generate("<Motion>", x=view._margin + 20, y=20)
    assert view._hovered == -1


def test_tiles_share_the_whole_width(screen: tk.Tk) -> None:
    view = tiles(screen, 40, tile_width=150)
    width, _height = view.tile_size
    assert width >= 150 and view.canvas.winfo_width() - view.columns * width < view.columns + 24


def test_an_empty_view_says_so(screen: tk.Tk) -> None:
    view = tiles(screen, 0, shadow=True)
    assert view._empty_label.winfo_ismapped()
    view.items = ["one"]
    screen.update()
    assert not view._empty_label.winfo_ismapped()
