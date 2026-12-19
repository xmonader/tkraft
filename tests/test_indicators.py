"""Indicators: RadialGauge, Led, SevenSegment, Avatar, Badge and BusySpinner."""

from __future__ import annotations

import time
import tkinter as tk
from typing import Any

import pytest

from test_controls_buttons import show
from tkraft import indicators

# -- indicators ---------------------------------------------------------------------------------------------------


def test_the_gauge_clamps_its_value_and_reports_the_level(tk_root: tk.Tk) -> None:
    gauge = show(tk_root, indicators.RadialGauge(tk_root, value=10, warn_at=50, danger_at=80), 160, 110)
    assert gauge.level() == "ok"
    gauge.set(60)
    assert gauge.level() == "warn" and gauge.get() == 60
    gauge.set(500)
    assert gauge.get() == 100 and gauge.level() == "danger"
    gauge.set(-5)
    assert gauge.get() == 0
    with pytest.raises(ValueError):
        gauge.set("high")
    with pytest.raises(ValueError, match="greater than minimum"):
        indicators.RadialGauge(tk_root, minimum=5, maximum=1)
    with pytest.raises(ValueError, match="cannot be above"):
        indicators.RadialGauge(tk_root, warn_at=90, danger_at=10)


def test_a_led_toggles_by_program_and_refuses_an_unknown_colour(tk_root: tk.Tk) -> None:
    led = show(tk_root, indicators.Led(tk_root, on=False, text="Link"), 120, 24)
    seen: list[Any] = []
    led.on_change = seen.append
    led.value = True
    assert led.on is True and seen == [True]
    with pytest.raises(ValueError, match="colour must be one of"):
        indicators.Led(tk_root, colour="purple")


@pytest.mark.parametrize(
    ("value", "digits"),
    [("12.5", 4), ("-3", 3), (" 0", 2), ("HELP", 4), ("1.2.3", 3), ("8.", 2)],
)
def test_a_seven_segment_display_shows_digits_and_decimal_points(tk_root: tk.Tk, value: str, digits: int) -> None:
    display = show(tk_root, indicators.SevenSegment(tk_root, value=value, digits=digits), 140, 48)
    assert display.value == value.upper()


@pytest.mark.parametrize(("value", "digits", "message"), [("12:30", 5, "cannot show"), (".5", 3, "decimal point"), ("12345", 3, "needs 5 digits"), ("..", 3, "decimal point")])
def test_a_seven_segment_display_refuses_what_it_cannot_show(tk_root: tk.Tk, value: str, digits: int, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        indicators.SevenSegment(tk_root, value=value, digits=digits)


def test_an_avatar_shows_initials_and_a_picture_when_it_has_one(tk_root: tk.Tk, tmp_path: Any) -> None:
    assert indicators.initials("Ada Lovelace") == "AL" and indicators.initials("cher") == "C" and indicators.initials("") == "?"
    assert indicators.initials("  jean-luc   picard ") == "JP"
    plain = show(tk_root, indicators.Avatar(tk_root, person="Ada Lovelace"), 48, 48)
    kinds = {plain.type(item) for item in plain.find_all()}
    assert "text" in kinds
    picture = tmp_path / "me.png"
    image = tk.PhotoImage(width=8, height=8)
    image.put("#ff0000", to=(0, 0, 8, 8))
    image.write(str(picture), format="png")
    with_picture = show(tk_root, indicators.Avatar(tk_root, person="Ada", picture="me.png", base_dir=str(tmp_path)), 48, 48)
    assert "image" in {with_picture.type(item) for item in with_picture.find_all()}
    missing = show(tk_root, indicators.Avatar(tk_root, person="Ada Lovelace", picture="nothing.png", base_dir=str(tmp_path)), 48, 48)
    assert "text" in {missing.type(item) for item in missing.find_all()}, "a missing picture falls back to the initials"


def test_a_badge_shows_a_count_hides_at_zero_and_caps_large_numbers(tk_root: tk.Tk) -> None:
    badge = show(tk_root, indicators.Badge(tk_root, count=5), 28, 20)
    assert badge.shown_text() == "5" and not badge.hidden()
    badge.count = 150
    assert badge.shown_text() == "99+"
    badge.count = 0
    assert badge.hidden()
    with pytest.raises(ValueError):
        badge.count = -1
    with pytest.raises(ValueError, match="corner must be"):
        indicators.Badge(tk_root, corner="middle")


def test_a_badge_stays_on_the_corner_of_its_target_when_the_target_moves(tk_root: tk.Tk) -> None:
    target = tk.Button(tk_root, text="Inbox")
    target.place(x=20, y=60, width=100, height=30)
    badge = indicators.Badge(tk_root, count=3)
    badge.place(x=300, y=200, width=40, height=20)  # a designed position: attaching must replace it, not add to it
    badge.attach(target)
    tk_root.deiconify()
    tk_root.geometry("400x300+0+0")
    tk_root.update()
    first = badge.winfo_rootx() - target.winfo_rootx()
    target.place(x=150, y=100, width=100, height=30)
    tk_root.update()
    assert badge.winfo_rootx() - target.winfo_rootx() == first
    assert first > 50, "on the right side of the target"
    centre = badge.winfo_rootx() + badge.winfo_width() // 2, badge.winfo_rooty() + badge.winfo_height() // 2
    corner = target.winfo_rootx() + target.winfo_width(), target.winfo_rooty()
    assert abs(centre[0] - corner[0]) <= 2 and abs(centre[1] - corner[1]) <= 2, (centre, corner)
    badge.attach(target, "sw")
    tk_root.update()
    assert badge.winfo_rootx() - target.winfo_rootx() < 50
    with pytest.raises(ValueError, match="corner must be"):
        badge.attach(target, "top")


def test_a_busy_spinner_turns_only_while_active_and_leaves_no_timer_behind(tk_root: tk.Tk) -> None:
    spinner = show(tk_root, indicators.BusySpinner(tk_root, active=True), 32, 32)
    angle = spinner._angle
    end = time.monotonic() + 1
    while spinner._angle == angle and time.monotonic() < end:
        tk_root.update()
        time.sleep(0.01)
    assert spinner._angle != angle
    spinner.stop()
    stopped = spinner._angle
    for _ in range(10):
        tk_root.update()
        time.sleep(0.02)
    assert spinner._angle == stopped
    spinner.start()
    spinner.destroy()
    tk_root.update()
    assert not [after for after in tk_root.tk.call("after", "info") if "BusySpinner" in str(tk_root.tk.call("after", "info", after))]


def test_indicators_take_no_keyboard_focus(tk_root: tk.Tk) -> None:
    for cls in (indicators.RadialGauge, indicators.Led, indicators.SevenSegment, indicators.Avatar, indicators.Badge, indicators.BusySpinner):
        widget = cls(tk_root)
        assert str(widget.cget("takefocus")) == "0", cls.__name__
        widget.destroy()
