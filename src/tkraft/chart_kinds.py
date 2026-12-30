"""The charts of ``chart`` that came after the first ones: the funnel, the waterfall and the box plot. Standard library only.

    plot = Funnel(chart, sheet, (left, top, right, bottom))   # fills the layers of the sheet
    plot.find(x, y)                                           # the Spot of the stage under the pointer, or None

They answer the same questions as ``chart_plot.Plane`` and ``chart_round.Pie``.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

from .chart_data import Summary, Track
from .chart_plot import REACH, Plane, Row, Spot
from .chart_round import Round
from .chart_scale import shown
from .chart_scene import Block, Disc, Hit, Path, Point, Rule, Shape, Sheet, Text

Box = tuple[int, int, int, int]
MOST_JOINED = 200  # stages above which the space between them is not shaded


class Funnel(Round):
    """The stages of a process below each other, each a centred bar as wide as its value, with the name at the left and
    the value and its share of the first stage at the right. The space between two bars is shaded, which gives the shape."""

    flip = True  # Up and Down go from stage to stage

    def _layout(self, box: tuple[float, float, float, float]) -> None:
        chart, sheet, px = self.chart, self.sheet, self.sheet.px
        left, top, right, bottom = box
        values = self.tracks[0].values
        self.stages = [index for index, value in enumerate(values)
                       if value is not None and value >= 0 and chart.label_at(index) not in chart.hidden]
        self.bars: dict[int, Box] = {}
        self.rows: dict[int, Box] = {}
        peak = max((values[index] for index in self.stages), default=0.0)
        if peak <= 0 or right - left < 20:
            return
        slot = (bottom - top) / len(self.stages)
        if slot < 1:
            sheet.add("frame", Text((left + right) / 2, (top + bottom) / 2, sheet.fit("Too many stages for this height", right - left), sheet.muted))
            return
        self.fits = True
        first = values[self.stages[0]]
        named = slot >= sheet.line * 0.9
        names = {index: sheet.fit(chart.label_at(index), (right - left) * 0.28) for index in self.stages} if named else {}
        notes = {index: sheet.fit(self._note(values[index], first), (right - left) * 0.3) for index in self.stages} if named else {}
        beside = max((sheet.measure(text) for text in names.values()), default=0)
        after = max((sheet.measure(text) for text in notes.values()), default=0)
        inner_left = round(left + (beside + px(10) if beside else 0))
        inner_right = round(right - (after + px(10) if after else 0))
        room, middle = max(2, inner_right - inner_left), (inner_left + inner_right) / 2
        gap = min(px(14), round(slot * 0.3)) if slot >= px(8) else 0
        high = min(px(44), max(1, round(slot) - gap))
        upper = round(top + max(0.0, (bottom - top - slot * len(self.stages)) / 2))
        for number, index in enumerate(self.stages):
            y0 = round(upper + number * slot + (slot - high) / 2)
            wide = max(px(2), round(room * values[index] / peak))
            x0 = round(middle - wide / 2)
            self.bars[index] = x0, y0, x0 + wide, y0 + high
            self.rows[index] = round(left), round(upper + number * slot), round(right), round(upper + (number + 1) * slot)
            sheet.add("marks", Block(x0, y0, x0 + wide, y0 + high, self._colour(index), "all", min(px(4), high / 2, wide / 2), tag="bar"))
            if named:
                y = y0 + high / 2
                sheet.add("axis", Text(inner_left - px(10), y, names[index], sheet.muted, "e"),
                          Text(inner_right + px(10), y, notes[index], sheet.colours["text"], "w"))
        if len(self.stages) <= MOST_JOINED:
            for above, below in zip(self.stages, self.stages[1:]):
                a, b = self.bars[above], self.bars[below]
                if b[1] - a[3] > 1:
                    sheet.add("marks", Shape(((a[0], a[3]), (a[2], a[3]), (b[2], b[1]), (b[0], b[1])), self._colour(above), 0.22, tag="join"))
                    edge = sheet.blend(sheet.back, self._colour(above), 0.22)  # smooth lines over the jagged sides
                    sheet.add("marks", *(Path((upper, lower), edge, px(1), tag="join") for upper, lower in (((a[0], a[3]), (b[0], b[1])),
                                                                                                           ((a[2], a[3]), (b[2], b[1])))))

    def _note(self, value: float, first: float) -> str:
        return f"{self.text(value)} ({value / first:.0%})" if first > 0 else self.text(value)

    def _colour(self, index: int) -> str:
        return self.sheet.shade(index)

    def _present(self, index: int) -> bool:
        return index in self.bars

    def inside(self, x: float, y: float) -> bool:
        return self.find(x, y) is not None

    def find(self, x: float, y: float) -> Spot | None:
        return next((Spot(index) for index, (x0, y0, x1, y1) in self.rows.items() if x0 <= x <= x1 and y0 <= y < y1), None)

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, float, str]]]:
        return self.chart.label_at(spot.index), [(self.tracks[0].name, self.tracks[0].values[spot.index], self._colour(spot.index))]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        value = self.tracks[0].values[spot.index]
        rows: list[Row] = [(self._colour(spot.index), self.tracks[0].name, self.text(value))]
        at = self.stages.index(spot.index)
        for name, other in (("Of first", self.stages[0]), ("Of previous", self.stages[max(0, at - 1)])):
            if at and self.tracks[0].values[other] > 0:
                rows.append(("", name, f"{value / self.tracks[0].values[other]:.0%}"))
        return self.chart.label_at(spot.index), rows

    def place(self, spot: Spot) -> Point:
        x0, y0, x1, y1 = self.bars.get(spot.index, (0, 0, 0, 0))
        return (x0 + x1) / 2, (y0 + y1) / 2

    def mark(self, spot: Spot) -> tuple[list[Block], list[Block]]:
        row = self.rows.get(spot.index)
        return ([Block(*row, self.sheet.blend(self.sheet.back, self.sheet.colours["text"], 0.06))] if row else []), []

    def pick(self, x: float, y: float) -> Hit | None:
        spot = self.find(x, y)
        return self.hits_of(spot)[0] if spot else None

    def hits_of(self, spot: Spot) -> list[Hit]:
        return [hit for hit in self.hits() if hit.index == spot.index]

    def hits(self) -> list[Hit]:
        if not self.fits:
            return []
        first = self.tracks[0].values[self.stages[0]]
        return [Hit("box", box, self.tracks[0].name, index, self.tracks[0].values[index],
                    lambda index=index: f"{self.chart.label_at(index)}: {self._note(self.tracks[0].values[index], first)}")
                for index, box in self.bars.items()]


STEPS = ("Increase", "Decrease", "Total")  # the kinds of bar a waterfall has


def is_total(value: Any) -> bool:
    """Whether a value of a waterfall asks for a total: ``"total"`` or ``("total", level)``."""
    if isinstance(value, (list, tuple)):
        value = value[0] if len(value) == 2 else None
    return isinstance(value, str) and value.strip().lower() == "total"


def add_up(track: Track) -> Track:
    """A series of changes as the bars of a waterfall. ``values`` become the change, or the level of a total, ``closes``
    the sum after each place and ``opens`` the sum before it, None for a total. A place without a value keeps the sum."""
    values: list[float | None] = []
    opens: list[float | None] = []
    closes: list[float | None] = []
    lows, highs, level = [], [], 0.0
    for value in track.values:
        start: float | None = level
        if isinstance(value, tuple):  # ("total", level): None for the sum so far
            level = level if value[1] is None else value[1]
            values.append(level)
            start = None
        else:
            level += value or 0.0
            values.append(value)
        opens.append(start)
        closes.append(level)
        base = 0.0 if start is None else start
        lows.append(min(base, level))
        highs.append(max(base, level))
    return Track(track.name, track.number, "bar", "left", track.colour, values, range(len(values)), stacked=True,
                 lows=lows, highs=highs, opens=opens, closes=closes)


def step_look(sheet: Sheet, step: str) -> tuple[str, str]:
    """The fill and the outline of a bar. A decrease is hollow, so that it differs from an increase in more than colour."""
    if step == "Decrease":
        danger = sheet.colours["danger"]
        return sheet.blend(sheet.back, danger, 0.16), danger
    return sheet.colours["success" if step == "Increase" else "accent"], ""


class Waterfall(Plane):
    """Each bar starts where the one before ended: increases are solid, decreases hollow, and totals stand on zero."""

    def _step_of(self, index: int) -> str:
        track = self.tracks[0]
        if track.opens[index] is None:
            return "Total"
        return "Decrease" if track.values[index] < 0 else "Increase"  # type: ignore[operator]

    def _signed(self, index: int) -> str:
        value = self.tracks[0].values[index]
        assert value is not None
        if self._step_of(index) == "Total":
            return self.text(value)
        return ("+" if value > 0 else "-" if value < 0 else "") + self.text(abs(value))

    def _box(self, index: int, wide: float) -> Box:
        track = self.tracks[0]
        middle = self.along(index)
        x0 = round(middle - wide / 2)
        top, bottom = sorted((self.across(track.lows[index]), self.across(track.highs[index])))
        _left, ceiling, _right, base = self.area
        top, bottom = max(ceiling, min(base, round(top))), max(ceiling, min(base, round(bottom)))
        return x0, int(top), x0 + max(1, round(wide)), int(max(bottom, top + 1))

    def _chosen(self, first: int, last: int) -> Sequence[int]:
        """The places to draw: all of them, or with more than pixels the highest and the lowest bar of each column."""
        track = self.tracks[0]
        present = [index for index in range(first, last) if track.values[index] is not None]
        if len(present) <= self.length:
            return present
        columns: dict[int, list[int]] = {}
        for index in present:
            columns.setdefault(int(self.along(index)), []).append(index)
        return sorted({found for part in columns.values()
                       for found in (max(part, key=track.highs.__getitem__), min(part, key=track.lows.__getitem__))})

    def _draw_marks(self) -> None:
        sheet, px, (left, top, right, base) = self.sheet, self.sheet.px, self.area
        track = self.tracks[0]
        zero = round(self.across(min(self.sides["left"].high, max(0.0, self.sides["left"].low))))
        sheet.add("marks", Rule(left, zero, right, zero, sheet.axis, tag="axis"))
        slot = 1 / self._pixel
        wide = max(1.0, min(slot * 0.7, px(48)))
        first, last = self.spread[track.name]
        chosen = self._chosen(first, last)
        before: tuple[int, int] | None = None  # the right edge of the last bar and the height of the sum after it
        for index in chosen:
            step, box = self._step_of(index), self._box(index, wide)
            x0, y0, x1, y1 = box
            fill, border = step_look(sheet, step)
            level = track.closes[index]
            down = step == "Decrease" or level < 0 and step == "Total"  # type: ignore[operator]
            if before is not None and slot >= px(6) and top <= before[1] <= base and x0 > before[0]:
                sheet.add("marks", Rule(before[0], before[1], x0, before[1], sheet.axis, tag="join"))
            before = x1, round(self.across(level))  # type: ignore[arg-type]
            if y1 - y0 < px(3) or x1 - x0 < px(5):  # too small for an outline or a round end
                sheet.add("marks", Block(x0, y0, x1, y1, border or fill, tag="bar"))
            elif border:
                sheet.add("marks", Block(x0, y0, x1, y1, fill, "all", min(px(3), (x1 - x0) / 2), border, "bar", 2))
            else:
                sheet.add("marks", Block(x0, y0, x1, y1, fill, "bottom" if down else "top", min(px(4), (x1 - x0) / 2), tag="bar"))
            self.marks.append(("box", box, track, index))
            text = self._signed(index)
            if sheet.measure(text, 0.85) <= slot - 2:
                under = down and y1 + 2 + sheet.line <= base
                y = y1 + 2 if under else y0 - 2
                sheet.add("notes", Text((x0 + x1) / 2, y, text, sheet.colours["text"], "n" if under else "s", 0.85, tag="note"))

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        track = self.tracks[0]
        step = self._step_of(spot.index)
        fill, border = step_look(self.sheet, step)
        return self.chart.position_text(track, spot.index), [(track.name, track.values[spot.index], border or fill)]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        label, [(name, _value, colour)] = self.values(spot)
        if self._step_of(spot.index) == "Total":
            return label, [(colour, "Total", self._signed(spot.index))]
        return label, [(colour, name, self._signed(spot.index)), ("", "Total so far", self.text(self.tracks[0].closes[spot.index]))]  # type: ignore[arg-type]

    def place(self, spot: Spot) -> Point:
        x0, y0, x1, y1 = self._box(spot.index, max(1.0, min(0.7 / self._pixel, self.sheet.px(48))))
        return (x0 + x1) / 2, (y0 + y1) / 2

    def _hit(self, shape: str, geometry: tuple[float, ...], track: Track, index: int) -> Hit:
        def text() -> str:
            words = f"total {self._signed(index)}" if self._step_of(index) == "Total" else self._signed(index)
            return f"{track.name}, {self.chart.position_text(track, index)}: {words}"

        return Hit("box", geometry, track.name, index, track.values[index], text)

    def pick(self, x: float, y: float) -> Hit | None:
        if not self.inside(x, y):
            return None
        slack = self.sheet.px(3)  # a change of nothing is a line of one pixel
        for _shape, place, track, index in self.marks:
            if place[0] <= x <= place[2] and place[1] - slack <= y <= place[3] + slack:
                return self._hit("box", place, track, index)
        return None

    def hits_of(self, spot: Spot) -> list[Hit]:
        track = self.tracks[0]
        if not 0 <= spot.index < len(track.values) or track.values[spot.index] is None:
            return []
        return [self._hit("box", (*self.place(spot),) * 2, track, spot.index)]


class BoxPlot(Plane):
    """A box for each series: the middle half of its values with a line at the median, whiskers, and the outliers as
    circles. A spot is the box (index 0) or one of its outliers (index 1 and up, from the lowest)."""

    zoomable = False

    def _summary(self, track: Track) -> Summary | None:
        return self.chart.summaries.get(track.name)  # type: ignore[no-any-return]

    def _colour_at(self, track: Track) -> str:
        return self.sheet.shade(track.number, track.colour)

    def _visible(self, track: Track) -> tuple[int, int]:
        return 0, len(track.values)  # the positions along the axis are those of the boxes, not of the values

    def _extent_in_view(self, track: Track, values: list[Any], whole: bool, log: bool) -> tuple[float, float] | None:
        summary = self._summary(track)
        if summary is None:
            return None
        ends = [summary.low, summary.high, *(value for _index, value in summary.outliers[:1]), *(value for _index, value in summary.outliers[-1:])]
        return min(ends), max(ends)

    def _ticks_along(self) -> tuple[list[float], list[str]]:
        slot = self.length / max(1, len(self.tracks))
        places = [self.along(number) for number in range(len(self.tracks))]
        return places, [self.sheet.fit(track.name, max(slot - self.sheet.px(8), self.sheet.px(48))) for track in self.tracks]

    @property
    def _wide(self) -> int:
        return max(3, round(min(self.length / max(1, len(self.tracks)) * 0.6, self.sheet.px(64))))

    def _outlier(self, track: Track, number: int, value: float) -> Point:
        return self.along(number), self.across(value)

    def _draw_marks(self) -> None:
        sheet, px, (left, _top, right, base) = self.sheet, self.sheet.px, self.area
        sheet.add("marks", Rule(left, base, right, base, sheet.axis, tag="axis"))
        wide, line = self._wide, max(1, px(1.5))
        for number, track in enumerate(self.tracks):
            summary = self._summary(track)
            if summary is None:
                continue
            colour = self._colour_at(track)
            middle = round(self.along(number))
            x0, x1 = middle - wide // 2, middle - wide // 2 + wide
            high, q3, median, q1, low = (round(self.across(value)) for value in (summary.high, summary.q3, summary.median, summary.q1, summary.low))
            cap = wide // 4
            sheet.add("marks", Rule(middle, high, middle, q3, colour, line, tag="whisker"), Rule(middle, q1, middle, low, colour, line, tag="whisker"),
                      Rule(middle - cap, high, middle + cap, high, colour, line, tag="whisker"),
                      Rule(middle - cap, low, middle + cap, low, colour, line, tag="whisker"))
            top, bottom = q3, max(q1, q3 + 2)
            sheet.add("marks", Block(x0, top, x1, bottom, sheet.blend(sheet.back, colour, 0.25), "all", min(px(3), wide / 2, (bottom - top) / 2), colour, "box"),
                      Rule(x0, median, x1, median, colour, max(2, px(3)), tag="median"))
            seen: set[int] = set()  # thousands of outliers cover a limited number of pixels
            for at, (_index, value) in enumerate(summary.outliers, 1):
                x, y = self._outlier(track, number, value)
                if round(y) not in seen:
                    seen.add(round(y))
                    sheet.add("marks", Disc(x, y, px(7) | 1, sheet.back, colour, max(1, px(1.5)), minor=True, tag="outlier"))
                    self.marks.append(("point", (x, y), track, at))
            self.marks.append(("box", (x0, high, x1, max(low, high + 1)), track, 0))

    def _number_of(self, name: str) -> int:
        return next((number for number, track in enumerate(self.tracks) if track.name == name), -1)

    def _under(self, x: float, y: float) -> Spot | None:
        """The outlier or the box under a place."""
        reach = self.sheet.px(REACH)
        near = [(math.dist((x, y), place), at, track) for shape, place, track, at in self.marks
                if shape == "point" and abs(place[0] - x) <= reach and abs(place[1] - y) <= reach]
        if near:
            distance, at, track = min(near, key=lambda entry: entry[0])
            if distance <= reach:
                return Spot(at, track.name)
        slack = self.sheet.px(3)
        return next((Spot(0, track.name) for shape, (*box,), track, _at in self.marks
                     if shape == "box" and box[0] <= x <= box[2] and box[1] - slack <= y <= box[3] + slack), None)

    def find(self, x: float, y: float) -> Spot | None:
        """The outlier under the pointer, else the box of the column."""
        if not self.inside(x, y) or not self.tracks:
            return None
        track = self.tracks[min(len(self.tracks) - 1, max(0, int(self.unit(x, y) + 0.5)))]
        near = self._under(x, y)
        return near or (Spot(0, track.name) if self._summary(track) else None)

    def _value(self, spot: Spot) -> tuple[int, float]:
        """The index in the series and the value of a spot; -1 and the median for the box."""
        summary = self.chart.summaries[spot.track]
        return summary.outliers[spot.index - 1] if spot.index else (-1, summary.median)

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        track = self._track(spot.track)
        if track is None:
            return "", []
        return track.name, [(track.name, self._value(spot)[1], self._colour_at(track))]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        name, [(_name, value, colour)] = self.values(spot)
        if spot.index:
            return name, [(colour, "Outlier", self.text(value))]
        summary = self.chart.summaries[name]
        rows: list[Row] = [("", "Upper whisker", self.text(summary.high)), ("", "Upper quartile", self.text(summary.q3)),
                           (colour, "Median", self.text(summary.median)), ("", "Lower quartile", self.text(summary.q1)),
                           ("", "Lower whisker", self.text(summary.low)), ("", "Values", shown(summary.count))]
        if summary.outliers:
            rows.append(("", "Outliers", shown(len(summary.outliers))))
        return name, rows

    def place(self, spot: Spot) -> Point:
        number = self._number_of(spot.track)
        return self._outlier(self.tracks[number], number, self._value(spot)[1])

    def mark(self, spot: Spot) -> tuple[list[Any], list[Any]]:
        sheet, (left, top, right, base) = self.sheet, self.area
        number = self._number_of(spot.track)
        half = (right - left) / max(1, len(self.tracks)) / 2
        middle = self.along(number)
        behind = [Block(round(max(left, middle - half)), round(top), round(min(right, middle + half)), round(base),
                        sheet.blend(sheet.back, sheet.colours["text"], 0.05))]
        if spot.index:
            x, y = self.place(spot)
            return behind, [Disc(x, y, sheet.px(13) | 1, self._colour_at(self.tracks[number]), sheet.back, sheet.px(2))]
        return behind, []

    def _hit_at(self, spot: Spot) -> Hit:
        index, value = self._value(spot)
        summary = self.chart.summaries[spot.track]

        def text() -> str:
            if spot.index:
                return f"{spot.track}, outlier: {self.text(value)}"
            return f"{spot.track}, median: {self.text(value)} (quartiles {self.text(summary.q1)} to {self.text(summary.q3)})"

        number = self._number_of(spot.track)
        place = next((box for shape, box, track, _at in self.marks if shape == "box" and track.name == spot.track), (0, 0, 0, 0))
        geometry = self._outlier(self.tracks[number], number, value) if spot.index else place
        return Hit("point" if spot.index else "box", geometry, spot.track, index, value, text)

    def pick(self, x: float, y: float) -> Hit | None:
        spot = self._under(x, y) if self.inside(x, y) else None
        return self._hit_at(spot) if spot else None

    def hits(self) -> list[Hit]:
        return [self._hit_at(Spot(at, track.name)) for _shape, _place, track, at in self.marks]

    def hits_of(self, spot: Spot) -> list[Hit]:
        summary = self.chart.summaries.get(spot.track)
        if summary is None or self._number_of(spot.track) < 0 or not 0 <= spot.index <= len(summary.outliers):
            return []
        return [self._hit_at(spot)]

    def step(self, spot: Spot | None, delta: int, turn: int = 0) -> Spot | None:
        """To the box ``delta`` further, or with ``turn`` to the next outlier or the box, downwards for a positive one."""
        names = [track.name for track in self.tracks if self._summary(track)]
        if not names:
            return None
        if spot is None or spot.track not in names:
            return Spot(0, names[0 if delta >= 0 else -1])
        if not turn:
            return Spot(0, names[min(len(names) - 1, max(0, names.index(spot.track) + delta))])
        summary = self.chart.summaries[spot.track]
        below = [at for at, (_index, value) in enumerate(summary.outliers, 1) if value < summary.median]
        order = [*below, 0, *range(len(below) + 1, len(summary.outliers) + 1)]
        here = order.index(spot.index) if spot.index in order else order.index(0)
        return Spot(order[min(len(order) - 1, max(0, here - turn))], spot.track)


__all__ = ["STEPS", "BoxPlot", "Funnel", "Waterfall", "add_up", "is_total", "step_look"]
