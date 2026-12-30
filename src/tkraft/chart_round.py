"""The round charts of ``chart``: pie, donut and radar. They answer the same questions as ``chart_plot.Plane``.
Standard library only.

    plot = Pie(chart, sheet, (left, top, right, bottom))
    plot.find(x, y)      # the Spot of the wedge under the pointer, or None
"""

from __future__ import annotations

import math
from typing import Any

from .chart_data import Track, extent
from .chart_plot import REACH, Row, Spot, Values
from .chart_scale import nice_ticks, shown, tick_labels, ticks_inside
from .chart_scene import Disc, Hit, Path, Point, Shape, Sheet, Text, Wheel


class Round:
    """What pies and radars share: no axes to zoom along, and one spot for each label."""

    zoomable = False
    flip = False  # whether Up and Down go through the labels, and not Left and Right

    def __init__(self, chart: Any, sheet: Sheet, box: tuple[float, float, float, float]) -> None:
        self.chart, self.sheet = chart, sheet
        self.tracks: list[Track] = chart.tracks
        self.area = (0.0, 0.0, 0.0, 0.0)
        self.centre, self.radius = (0.0, 0.0), 0.0
        self.fits = False
        self._layout(box)

    def _layout(self, box: tuple[float, float, float, float]) -> None:
        raise NotImplementedError

    def _present(self, index: int) -> bool:
        raise NotImplementedError

    def inside(self, x: float, y: float) -> bool:
        return self.fits and math.dist((x, y), self.centre) <= self.radius

    def text(self, value: float) -> str:
        custom = self.chart.axes["y"].format
        return str(custom(value)) if custom is not None else shown(value)

    def step(self, spot: Spot | None, delta: int, turn: int = 0) -> Spot | None:
        """The next label with something to show, round and round."""
        count, index = self.chart.count, spot.index if spot else -1 if delta >= 0 else self.chart.count
        for _attempt in range(count):
            index = (index + (delta or 1)) % count
            if self._present(index):
                return Spot(index)
        return spot


class Pie(Round):
    """One wedge for each label of the first series, or a ring of them."""

    def _layout(self, box: tuple[float, float, float, float]) -> None:
        chart, sheet = self.chart, self.sheet
        left, top, right, bottom = box
        self.values_shown = [0.0 if chart.label_at(index) in chart.hidden else max(0.0, value or 0.0) for index, value in enumerate(self.tracks[0].values)]
        self.total = sum(self.values_shown)
        size = round(min(right - left, bottom - top))
        if size < 20 or self.total <= 0:
            return
        self.fits = True
        x, y = round((left + right - size) / 2), round(top + (bottom - top - size) / 2)
        self.centre, self.radius = (x + size / 2, y + size / 2), size / 2
        self.hole = size * 0.31 if chart.kind == "donut" else 0.0
        self.wedges: list[tuple[int, float, float]] = []  # the index of the label, first and last angle
        start = 0.0
        for index, value in enumerate(self.values_shown):
            if value > 0:
                extent_ = 360.0 * value / self.total
                self.wedges.append((index, start, start + extent_))
                start += extent_
        parts = tuple((first, last, self._colour(index)) for index, first, last in self.wedges)
        sheet.add("marks", Wheel(x, y, size, self.hole, parts, sheet.px(2), sheet.back))
        if self.hole > sheet.px(30):
            middle_x, middle_y = self.centre
            room = self.hole * 1.7
            factor = next((factor for factor in (1.5, 1.2, 1.0) if sheet.measure(self.text(self.total), factor, "bold") <= room), 0.8)
            sheet.add("frame", Text(middle_x, middle_y, self.text(self.total), sheet.colours["text"], "s", factor, "bold", tag="total"),
                      Text(middle_x, middle_y + sheet.px(2), sheet.fit(self.tracks[0].name, room), sheet.muted, "n"))

    def _colour(self, index: int) -> str:
        return self.sheet.shade(index)

    def _present(self, index: int) -> bool:
        return self.values_shown[index] > 0

    def find(self, x: float, y: float) -> Spot | None:
        if not self.fits or not self.hole <= math.dist((x, y), self.centre) <= self.radius:
            return None
        angle = math.degrees(math.atan2(x - self.centre[0], self.centre[1] - y)) % 360
        return Spot(next((index for index, first, last in self.wedges if first <= angle <= last), self.wedges[-1][0]))

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        return self.chart.label_at(spot.index), [(self.tracks[0].name, self.values_shown[spot.index], self._colour(spot.index))]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        label, values = self.values(spot)
        return label, [(colour, name, f"{self.text(value)} ({value / self.total:.0%})") for name, value, colour in values]

    def place(self, spot: Spot) -> Point:
        for index, first, last in self.wedges:
            if index == spot.index:
                angle, away = math.radians((first + last) / 2), (self.radius + self.hole) / 2
                return self.centre[0] + away * math.sin(angle), self.centre[1] - away * math.cos(angle)
        return self.centre

    def mark(self, spot: Spot) -> tuple[list[Any], list[Any]]:
        return [], []

    def pick(self, x: float, y: float) -> Hit | None:
        spot = self.find(x, y)
        return self.hits_of(spot)[0] if spot else None

    def hits_of(self, spot: Spot) -> list[Hit]:
        return [hit for hit in self.hits() if hit.index == spot.index]

    def hits(self) -> list[Hit]:
        """The wedges; the angles of the geometry are counted the way Tk does it, from the right and against the clock."""
        if not self.fits:
            return []
        return [Hit("wedge", (*self.centre, self.radius, 90.0 - first, first - last, self.hole), self.tracks[0].name, index, self.values_shown[index],
                    lambda index=index: f"{self.chart.label_at(index)}: {self.text(self.values_shown[index])} ({self.values_shown[index] / self.total:.0%})")
                for index, first, last in self.wedges]


class Radar(Round):
    """A closed line for each series around a centre, with one spoke for each label."""

    def _layout(self, box: tuple[float, float, float, float]) -> None:
        chart, sheet = self.chart, self.sheet
        left, top, right, bottom = box
        count = chart.count
        if count < 3:
            sheet.add("frame", Text((left + right) / 2, (top + bottom) / 2, sheet.fit("A radar chart needs three labels or more", right - left), sheet.muted))
            return
        most = (right - left) * 0.26
        names = [sheet.fit(chart.label_at(index), most) for index in range(count)]
        side = max(sheet.measure(name) for name in names)
        gap = sheet.px(8)
        self.radius = min((right - left) / 2 - side - gap, (bottom - top) / 2 - sheet.line - gap)
        self.centre = (left + right) / 2, (top + bottom) / 2
        if self.radius < 20:
            return
        self.fits = True
        self.scale = self._measure()
        self._web(names, gap)
        self._shapes()

    def _measure(self) -> Values:
        settings = self.chart.axes["y"]
        found = [part for track in self.tracks if (part := extent(track.values, 0, len(track.values), track.whole))]
        low, high = min([0.0, *(low for low, _high in found)]), max([0.0, *(high for _low, high in found)])
        low, high = low if settings.minimum is None else settings.minimum, high if settings.maximum is None else settings.maximum
        if high <= low:
            high = low + 1.0
        target = max(1, min(5, int(self.radius / (self.sheet.line * 1.3))))
        ticks = nice_ticks(low, high, target)
        low, high = low if settings.minimum is not None else ticks[0], high if settings.maximum is not None else ticks[-1]
        if settings.minimum is not None or settings.maximum is not None:
            ticks = ticks_inside(low, high, target)
        texts = [str(settings.format(tick)) for tick in ticks] if settings.format is not None else tick_labels(ticks)
        return Values(low, high, ticks, texts, False)

    def _at(self, index: float, value: float) -> Point:
        away = self.radius * min(1.0, max(0.0, self.scale.part(value)))
        angle = 2 * math.pi * index / self.chart.count
        return self.centre[0] + away * math.sin(angle), self.centre[1] - away * math.cos(angle)

    def _web(self, names: list[str], gap: int) -> None:
        sheet, count = self.sheet, self.chart.count
        if self.chart.grid_lines:
            for tick in self.scale.ticks:
                if tick > self.scale.low:
                    sheet.add("grid", Path(tuple(self._at(index, tick) for index in range(count)), sheet.rule, sheet.px(1), closed=True, tag="grid"))
            sheet.add("grid", *(Path((self.centre, self._at(index, self.scale.high)), sheet.rule, sheet.px(1), tag="grid") for index in range(count)))
        taken: list[tuple[float, float, float, float]] = []
        for index, name in enumerate(names):
            angle = 2 * math.pi * index / count
            right, up = math.sin(angle), math.cos(angle)
            x, y = self.centre[0] + (self.radius + gap) * right, self.centre[1] - (self.radius + gap) * up
            wide = sheet.measure(name)
            across = "" if abs(right) < 0.05 else "w" if right > 0 else "e"
            left = x - wide / 2 if not across else x if across == "w" else x - wide
            middle = y - sheet.line / 2 * up
            box = left, middle - sheet.line / 2, left + wide, middle + sheet.line / 2
            if any(box[0] < other[2] + 4 and other[0] < box[2] + 4 and box[1] < other[3] and other[1] < box[3] for other in taken):
                continue
            taken.append(box)
            sheet.add("axis", Text(x, middle, name, sheet.muted, across or "center"))
        for tick, text in zip(self.scale.ticks, self.scale.texts):
            if tick > self.scale.low:
                x, y = self._at(0, tick)
                sheet.add("notes", Text(x + sheet.px(4), y, text, sheet.muted, "w", 0.75))

    def _shapes(self) -> None:
        sheet = self.sheet
        lines, dots = [], []
        for track in self.tracks:
            colour = sheet.shade(track.number, track.colour)
            points = tuple(self._at(index, value) for index, value in enumerate(track.values) if value is not None)
            if len(points) > 2:
                sheet.add("marks", Shape(points, colour, 0.2 if len(self.tracks) == 1 else 0.12))
            if len(points) > 1:
                lines.append(Path(points, colour, sheet.px(2), closed=len(points) > 2))
            if self.chart.count <= 24:
                dots += [Disc(x, y, sheet.px(9) | 1, colour, sheet.back, sheet.px(3) / 2, len(points) > 1) for x, y in points]
        sheet.add("marks", *lines, *dots)

    def _present(self, index: int) -> bool:
        return any(track.values[index] is not None for track in self.tracks)

    def find(self, x: float, y: float) -> Spot | None:
        if not self.fits or math.dist((x, y), self.centre) > self.radius + self.sheet.px(REACH):
            return None
        index = round(math.atan2(x - self.centre[0], self.centre[1] - y) / (2 * math.pi) * self.chart.count) % self.chart.count
        return Spot(index) if self._present(index) else None

    def values(self, spot: Spot) -> tuple[str, list[tuple[str, Any, str]]]:
        return self.chart.label_at(spot.index), [(track.name, track.values[spot.index], self.sheet.shade(track.number, track.colour))
                                                 for track in self.tracks if track.values[spot.index] is not None]

    def tip(self, spot: Spot) -> tuple[str, list[Row]]:
        label, values = self.values(spot)
        return label, [(colour, name, self.text(value)) for name, value, colour in values]

    def place(self, spot: Spot) -> Point:
        values = [track.values[spot.index] for track in self.tracks if track.values[spot.index] is not None]
        return self._at(spot.index, values[0]) if values else self.centre

    def mark(self, spot: Spot) -> tuple[list[Any], list[Any]]:
        front = [Disc(*self._at(spot.index, value), self.sheet.px(13) | 1, colour, self.sheet.back, self.sheet.px(3) / 2) for _name, value, colour in self.values(spot)[1]]
        return [Path((self.centre, self._at(spot.index, self.scale.high)), self.sheet.axis, self.sheet.px(1))], front

    def pick(self, x: float, y: float) -> Hit | None:
        spot = self.find(x, y)
        near = [(math.dist(hit.geometry, (x, y)), number, hit) for number, hit in enumerate(self.hits_of(spot))] if spot else []
        best = min(near, default=None)
        return best[2] if best and best[0] <= self.sheet.px(REACH) else None

    def hits_of(self, spot: Spot) -> list[Hit]:
        found = []
        for track in self.tracks:
            value = track.values[spot.index]
            if value is not None:
                found.append(Hit("point", self._at(spot.index, value), track.name, spot.index, value,
                                 lambda track=track, value=value: f"{track.name}, {self.chart.label_at(spot.index)}: {self.text(value)}"))
        return found

    def hits(self) -> list[Hit]:
        return [hit for index in range(self.chart.count) for hit in self.hits_of(Spot(index))] if self.fits else []


__all__ = ["Pie", "Radar", "Round"]
