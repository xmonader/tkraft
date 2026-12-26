"""LinearGauge: the bar, the zones, the target and the ticks stand where the numbers say, both ways round."""

from __future__ import annotations

import tkinter as tk
from typing import Any

import pytest

from tkraft import look, paint, theme
from tkraft.lineargauge import LinearGauge


def show(root: tk.Tk, gauge: LinearGauge, width: int = 320, height: int = 80) -> LinearGauge:
    root.deiconify()
    root.geometry("500x400+0+0")
    gauge.place(x=10, y=10, width=width, height=height)
    root.update()
    return gauge


def tall(root: tk.Tk, **options: Any) -> LinearGauge:
    return show(root, LinearGauge(root, orientation="vertical", **options), 120, 260)


def texts(gauge: LinearGauge) -> list[str]:
    gauge.update()
    return [gauge.itemcget(item, "text") for item in gauge.find_all() if gauge.type(item) == "text"]


def box(gauge: LinearGauge, tag: str) -> tuple[int, int, int, int]:
    gauge.update()
    found = gauge.bbox(tag)
    return found if found else (0, 0, 0, 0)


def length(gauge: LinearGauge, tag: str = "bar") -> int:
    left, top, right, bottom = box(gauge, tag)
    return bottom - top if gauge.orientation == "vertical" else right - left


def test_the_bar_is_as_long_as_the_value_says(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, LinearGauge(tk_root, value=100))
    whole = length(gauge)
    assert whole > 250
    gauge.value = 50
    assert abs(length(gauge) - whole / 2) <= 2
    gauge.value = 0
    assert length(gauge) == 0


def test_a_vertical_bar_grows_from_the_foot(tk_root: tk.Tk) -> None:
    gauge = tall(tk_root, value=100, label="Tank")
    whole, foot = length(gauge), box(gauge, "bar")[3]
    gauge.value = 25
    assert abs(length(gauge) - whole / 4) <= 2 and abs(box(gauge, "bar")[3] - foot) <= 1
    assert "Tank" in texts(gauge)


def test_a_value_outside_the_range_fills_to_the_end_and_the_text_tells_the_truth(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, LinearGauge(tk_root, value=100, unit=" bar"))
    whole = length(gauge)
    gauge.value = 250
    assert length(gauge) == whole and "250 bar" in texts(gauge) and gauge.value == gauge.get() == 250
    gauge.set(-40)
    assert length(gauge) == 0 and "-40 bar" in texts(gauge)


def test_ticks_are_labelled_with_the_format(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, LinearGauge(tk_root, value=1500000, maximum=2000000, ticks=4, format=lambda v: f"{v / 1000:.0f}k"))
    assert [t for t in texts(gauge) if t.endswith("k")] == ["1500k", "0k", "500k", "1000k", "1500k", "2000k"]
    plain = show(tk_root, LinearGauge(tk_root, value=0.3, maximum=1, ticks=2, warn_at=None, danger_at=None))
    assert texts(plain) == ["0.3", "0", "0.5", "1"]
    assert texts(show(tk_root, LinearGauge(tk_root, ticks=0))) == ["0"]


def test_labels_that_would_collide_are_left_out(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, LinearGauge(tk_root, maximum=1000000, ticks=50), width=240)
    boxes = sorted(gauge.bbox(item) for item in gauge.find_withtag("ticklabel"))
    assert 2 <= len(boxes) < 51
    assert all(first[2] <= second[0] for first, second in zip(boxes, boxes[1:]))


def test_zones_and_the_target_stand_at_their_numbers(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, LinearGauge(tk_root, value=100, zones=[(0, 50, "success"), (50, 200, "#ff0000")], target=25))
    start, _top, end, _bottom = box(gauge, "bar")
    zones = gauge.find_withtag("zone")
    assert len(zones) == 2 and gauge.itemcget(zones[1], "fill") == "#ff0000"
    assert abs(gauge.coords(zones[0])[2] - (start + end) / 2) <= 2
    assert abs(gauge.coords(zones[1])[2] - end) <= 2  # cut at the end of the scale
    left, _, right, _ = box(gauge, "target")
    assert abs((left + right) / 2 - (start + (end - start) / 4)) <= 2
    gauge.target = 500
    assert abs(sum(box(gauge, "target")[::2]) / 2 - end) <= 3 and gauge.target == 500
    gauge.target = None
    assert box(gauge, "target") == (0, 0, 0, 0)


def test_the_colour_follows_the_thresholds(tk_root: tk.Tk) -> None:
    look_ = theme.attach(tk_root, {"mode": "light"})
    gauge = show(tk_root, LinearGauge(tk_root, value=10))
    assert gauge.level() == "ok"
    gauge.value = 75
    assert gauge.level() == "warn"
    gauge.value = 95
    assert gauge.level() == "danger"
    calm = show(tk_root, LinearGauge(tk_root, value=95, warn_at=None, danger_at=None))
    assert calm.level() == "ok"
    look_.set_mode("dark")
    tk_root.update()
    assert str(calm.cget("background")) == look_.palette()["window"]


def test_value_changes_are_told_once(tk_root: tk.Tk) -> None:
    gauge = LinearGauge(tk_root)
    seen: list[float] = []
    gauge.on_change = seen.append
    gauge.value = 5
    gauge.value = 5
    gauge.set(500)
    assert seen == [5.0, 500.0] and str(gauge.cget("takefocus")) == "0"


def test_a_disabled_gauge_is_grey(tk_root: tk.Tk) -> None:
    look_ = theme.attach(tk_root, {"mode": "light"})
    gauge = show(tk_root, LinearGauge(tk_root, value=40, label="Load"))
    item = gauge.find_withtag("valuetext")[0]
    assert gauge.itemcget(item, "fill") == look_.palette()["text"]
    gauge.configure(state="disabled")
    tk_root.update()
    assert gauge.itemcget(gauge.find_withtag("valuetext")[0], "fill") == look_.palette()["text_disabled"]


def test_it_draws_at_any_size(tk_root: tk.Tk) -> None:
    errors: list[Any] = []
    tk_root.report_callback_exception = lambda *args: errors.append(args)  # type: ignore[method-assign]
    for orientation in ("horizontal", "vertical"):
        for width, height in ((1, 1), (12, 12), (30, 400), (400, 20)):
            gauge = show(tk_root, LinearGauge(tk_root, value=55, orientation=orientation, label="x", zones=[(0, 10, "danger")], target=3),
                         width, height)
            gauge.destroy()
    assert errors == []


def test_bad_arguments_name_themselves(tk_root: tk.Tk) -> None:
    cases: list[tuple[dict[str, Any], str]] = [
        ({"minimum": 5, "maximum": 5}, "maximum"), ({"minimum": -1e308, "maximum": 1e308}, "maximum"), ({"value": float("nan")}, "value"),
        ({"target": float("inf")}, "target"), ({"ticks": -1}, "ticks"), ({"ticks": 1000}, "ticks"), ({"orientation": "up"}, "orientation"),
        ({"warn_at": 90, "danger_at": 10}, "warn_at"), ({"zones": [(5, 1, "danger")]}, "zones"), ({"zones": [(1, 5, "no such")]}, "zones"),
        ({"zones": [(1, 5)]}, "zones"), ({"format": "{}"}, "format"),
    ]
    for options, word in cases:
        with pytest.raises(ValueError, match=word):
            LinearGauge(tk_root, **options)
    gauge = LinearGauge(tk_root)
    for wrong in (float("nan"), "7", True, None):
        with pytest.raises(ValueError, match="value"):
            gauge.value = wrong
    assert gauge.value == 0


def test_no_zones_may_be_said_with_none(tk_root: tk.Tk) -> None:
    assert LinearGauge(tk_root, zones=None).zones == []


@pytest.mark.parametrize("mode", ["light", "dark"])
def test_zones_and_the_empty_track_are_seen_in_high_contrast(tk_root: tk.Tk, mode: str) -> None:
    theme.attach(tk_root, {"contrast": "high", "mode": mode})
    gauge = show(tk_root, LinearGauge(tk_root, value=10, zones=[(0, 50, "yellow"), (50, 100, "navy")]))
    page = gauge.backdrop()
    for item in gauge.find_withtag("zone"):
        assert ratio(gauge, gauge.itemcget(item, "fill"), page) >= 3, gauge.itemcget(item, "fill")
    palette = look.colours(gauge)
    assert ratio(gauge, look.faint(gauge, palette, palette["surface_alt"]), page) >= 3
    left, top, right, bottom = gauge.bbox("bar")
    image = [item for item in gauge.find_all() if gauge.type(item) == "image" and "bar" not in gauge.gettags(item)][0]
    name = gauge.itemcget(image, "image")
    wide, high = int(gauge.tk.call("image", "width", name)), int(gauge.tk.call("image", "height", name))
    track = "#{:02x}{:02x}{:02x}".format(*map(int, gauge.tk.call(name, "get", wide // 2, high // 2)))
    assert ratio(gauge, track, page) >= 3


def ratio(widget: tk.Misc, first: str, second: str) -> float:
    return theme.contrast_ratio(*(look.hex_of(paint.rgb(widget, colour)) for colour in (first, second)))
