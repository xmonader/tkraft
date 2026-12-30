"""The numbers behind ``chart``: the options of a series, stacking, binning, and fewer points for large data.
Standard library only, and nothing here needs a display.

    Series([4, 6, 5], kind="line", axis="right", colour="#257de0")
    thin_runs(xs, values, 0, len(xs), True, start, per_pixel, 600)   # the points that 600 columns of pixels can show
    Nearest([(10.0, 20.0, "a")]).find(12, 21, 8)                     # "a", without a look at far points
"""

from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .chart_scale import nice_ticks

MARKS = ("line", "bar", "area", "point")
AXES = ("left", "right")
Values = list[Any]  # a float or None for every position
MOST_BINS = 200


@dataclass
class Series:
    """Values with options of their own, where ``set_data`` takes a plain list.

    ``kind`` is ``line``, ``bar``, ``area`` or ``point`` (the kind of the chart decides without one), ``axis`` is ``left`` or
    ``right``, ``colour`` a colour of the theme or of Tk. ``x`` gives a line or scatter series its own positions and ``sizes``
    makes bubbles of its points.
    """

    values: Sequence[Any]
    kind: str | None = None
    axis: str = "left"
    colour: str = ""
    x: Sequence[Any] | None = None
    sizes: Sequence[Any] | None = None

    def __post_init__(self) -> None:
        if self.kind is not None and self.kind not in MARKS:
            raise ValueError(f"kind of a series must be one of {', '.join(MARKS)}, not {self.kind!r}")
        if self.axis not in AXES:
            raise ValueError(f"axis of a series must be left or right, not {self.axis!r}")
        for name, given in (("x", self.x), ("sizes", self.sizes)):
            if given is not None and len(given) != len(self.values):
                raise ValueError(f"{name} of a series has {len(given)} entries for {len(self.values)} values")


@dataclass
class Track:
    """One series as it is drawn: positions in rising order (but for points) and a number or None for each."""

    name: str
    number: int  # its place among the series: decides the colour
    mark: str
    axis: str
    colour: str
    values: Values
    xs: Any  # a range for labels, else a list of floats
    own: bool = False  # whether the positions are its own
    whole: bool = True  # no gaps
    sizes: Values | None = None
    order: list[int] | None = None  # the index each value was given at, when that is not its place here
    lows: Values = field(default_factory=list)  # the lower and upper edge of stacked bars and areas, and of candles
    highs: Values = field(default_factory=list)
    opens: Values = field(default_factory=list)
    closes: Values = field(default_factory=list)
    stacked: bool = False

    def given(self, index: int) -> int:
        return self.order[index] if self.order is not None else index


def extent(values: Values, first: int, last: int, whole: bool, positive: bool = False) -> tuple[float, float] | None:
    """The smallest and largest number of a stretch, or None when it has none."""
    part = values[first:last]
    if not whole:
        part = [value for value in part if value is not None]
    if positive:
        part = [value for value in part if value > 0]
    return (min(part), max(part)) if part else None


def stack(tracks: Sequence[Track], share: bool) -> None:
    """Give each track the lower and upper edge of its part. Values below zero pile up below the axis; with ``share``
    the parts of a label are percentages of all of them without their signs."""
    if not tracks:
        return
    count = len(tracks[0].values)
    up, down = [0.0] * count, [0.0] * count
    scale: list[float] = [1.0] * count
    if share:
        for index, column in enumerate(zip(*(track.values for track in tracks))):
            total = sum(abs(value) for value in column if value is not None)
            scale[index] = 100.0 / total if total else 0.0
    for track in tracks:
        lows, highs = [], []
        for index, value in enumerate(track.values):
            part = (value or 0.0) * scale[index]
            if part >= 0:
                lows.append(up[index])
                up[index] += part
                highs.append(up[index])
            else:
                highs.append(down[index])
                down[index] += part
                lows.append(down[index])
        track.lows, track.highs, track.stacked = lows, highs, True


# -- fewer points -------------------------------------------------------------------------


def runs_of(xs: Any, values: Values, first: int, last: int) -> list[list[tuple[int, float, float]]]:
    """The values as runs of ``(index, x, value)`` without a gap in them."""
    runs: list[list[tuple[int, float, float]]] = [[]]
    for index in range(first, last):
        value = values[index]
        if value is None:
            if runs[-1]:
                runs.append([])
        else:
            runs[-1].append((index, xs[index], value))
    return [run for run in runs if run]


def columns(xs: Any, first: int, last: int, start: float, width: float, count: int) -> Iterable[tuple[int, int]]:
    """The stretch of indexes in each of ``count`` columns that are ``width`` wide, from ``start`` on. What is before and
    after them goes with the first and the last one. Empty columns are left out."""
    at = first
    for number in range(count):
        end = last if number == count - 1 else bisect_left(xs, start + (number + 1) * width, at, last)
        if end > at:
            yield at, end
            at = end


def thin_runs(xs: Any, values: Values, first: int, last: int, whole: bool, start: float, width: float, count: int) -> list[list[tuple[int, float, float]]]:
    """Like ``runs_of`` with at most four points per column: the first, the lowest, the highest and the last one. A line
    through them covers the same pixels. A gap is kept when it fills a column."""
    runs: list[list[tuple[int, float, float]]] = [[]]
    for begin, end in columns(xs, first, last, start, width, count):
        part = values[begin:end]
        if whole:
            keep = {0, part.index(min(part)), part.index(max(part)), len(part) - 1}
        else:
            present = [place for place, value in enumerate(part) if value is not None]
            if not present:
                runs.append([])
                continue
            keep = {present[0], min(present, key=part.__getitem__), max(present, key=part.__getitem__), present[-1]}
        runs[-1].extend((begin + place, xs[begin + place], part[place]) for place in sorted(keep))
    return [run for run in runs if run]


def largest(values: Values, spans: Iterable[tuple[int, int]]) -> list[int]:
    """The index of the highest value in each stretch and, when there are values below zero, that of the lowest: together
    their bars cover all the others. Stretches without a value are left out."""
    found = []
    for begin, end in spans:
        present = [index for index in range(begin, end) if values[index] is not None]
        if not present:
            continue
        top, bottom = max(present, key=values.__getitem__), min(present, key=values.__getitem__)
        found += [bottom] if values[top] <= 0 else [top] if values[bottom] >= 0 else sorted((top, bottom))
    return found


def closest(xs: Any, x: float) -> int | None:
    """The index of the position nearest to ``x`` in a rising list."""
    if not len(xs):
        return None
    after = bisect_left(xs, x)
    if after == 0:
        return 0
    if after == len(xs):
        return after - 1
    return after if xs[after] - x < x - xs[after - 1] else after - 1


class Nearest:
    """Finds the point nearest to a place. Points are sorted into square cells, and of those on one pixel the last is
    kept, so a search looks at a limited number of them however many there are."""

    CELL = 16

    def __init__(self, points: Iterable[tuple[float, float, Any]]) -> None:
        cells: dict[tuple[int, int], dict[tuple[int, int], tuple[float, float, Any]]] = {}
        size = self.CELL
        for point in points:
            across, down = int(point[0]), int(point[1])
            cell = across // size, down // size
            if cell in cells:
                cells[cell][across, down] = point
            else:
                cells[cell] = {(across, down): point}
        self._cells = cells

    def near(self, x: float, y: float, reach: float) -> Iterable[tuple[float, float, Any]]:
        """The points in the cells that a circle around (x, y) touches."""
        size = self.CELL
        for column in range(int((x - reach) // size), int((x + reach) // size) + 1):
            for row in range(int((y - reach) // size), int((y + reach) // size) + 1):
                yield from self._cells.get((column, row), {}).values()

    def find(self, x: float, y: float, reach: float) -> Any:
        """What came with the nearest point within ``reach``, or None."""
        best, found = reach, None
        for across, down, item in self.near(x, y, reach):
            distance = math.hypot(across - x, down - y)
            if distance <= best:
                best, found = distance, item
        return found


# -- box plot -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Summary:
    """What a box plot shows of one series. ``low`` and ``high`` are the ends of the whiskers, ``outliers`` the
    ``(index, value)`` pairs beyond them in rising order of the values."""

    low: float
    q1: float
    median: float
    q3: float
    high: float
    count: int
    outliers: tuple[tuple[int, float], ...]


def quantile(ordered: Sequence[float], part: float) -> float:
    """The value below which ``part`` of a rising list lies, interpolated linearly between the two values around the place
    ``part * (n - 1)``: the method of ``statistics.quantiles(method="inclusive")``."""
    place = part * (len(ordered) - 1)
    at = int(place)
    after = min(at + 1, len(ordered) - 1)
    return ordered[at] + (ordered[after] - ordered[at]) * (place - at)


def summarize(values: Values, positive: bool = False) -> Summary | None:
    """Quartiles, whiskers and outliers of the numbers in ``values``, or None when there are none. A whisker ends at the
    farthest value within 1.5 times the interquartile range of the box. With ``positive`` only values above zero count."""
    found = sorted((value, index) for index, value in enumerate(values) if value is not None and (value > 0 or not positive))
    if not found:
        return None
    ordered = [value for value, _index in found]
    q1, median, q3 = (quantile(ordered, part) for part in (0.25, 0.5, 0.75))
    reach = 1.5 * (q3 - q1)
    first, last = bisect_left(ordered, q1 - reach), bisect_right(ordered, q3 + reach)
    outliers = tuple((index, value) for value, index in (*found[:first], *found[last:]))
    # Between values that lie far apart a quartile can be beyond the last value inside: the whisker then has no length.
    return Summary(min(ordered[first], q1), q1, median, q3, max(ordered[last - 1], q3), len(ordered), outliers)


# -- histogram ----------------------------------------------------------------------------


def bin_edges(values: Sequence[float], bins: int | Sequence[float] | None) -> list[float]:
    """The limits of the bins: those given, ``bins`` equal ones, or a round width that suits the spread of the values."""
    if bins is not None and not isinstance(bins, int):
        return [float(edge) for edge in bins]
    low, high = min(values), max(values)
    if isinstance(bins, int):
        if high <= low:
            low, high = low - 0.5, high + 0.5
        return [low + (high - low) * number / bins for number in range(bins)] + [high]
    ordered, count = sorted(values), len(values)
    middle = ordered[int(count * 0.75)] - ordered[int(count * 0.25)]
    width = 2 * middle / count ** (1 / 3)
    wanted = math.ceil((high - low) / width) if width > 0 else math.ceil(math.log2(count) + 1)
    edges = nice_ticks(low, high, max(1, min(MOST_BINS, wanted)))
    return [min(edges[0], low), *edges[1:-1], max(edges[-1], high)]  # a tick can be a rounding error short of the last value


def count_in_bins(values: Sequence[float], edges: Sequence[float]) -> list[float]:
    """How many values each bin holds. A value on a limit is in the bin above it, on the last one in the last bin."""
    counts, last = [0.0] * (len(edges) - 1), len(edges) - 2
    low, high = edges[0], edges[-1]
    for value in values:
        if low <= value <= high:
            counts[min(last, bisect_right(edges, value) - 1)] += 1
    return counts


def check_bins(bins: Any) -> None:
    """Raise ``ValueError`` unless ``bins`` is None, a count, or rising limits."""
    if bins is None:
        return
    if isinstance(bins, int) and not isinstance(bins, bool):
        if 1 <= bins <= 10_000:
            return
    elif isinstance(bins, (list, tuple)) and len(bins) > 1 and all(isinstance(edge, (int, float)) and math.isfinite(edge) for edge in bins):
        if all(a < b for a, b in zip(bins, bins[1:])):
            return
    raise ValueError(f"bins must be a number from 1 to 10000 or a rising list of limits, not {bins!r}")


__all__ = ["AXES", "MARKS", "Nearest", "Series", "Summary", "Track", "bin_edges", "check_bins", "closest", "columns", "count_in_bins", "extent", "largest",
           "quantile", "runs_of", "stack", "summarize", "thin_runs"]
