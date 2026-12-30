"""The Agenda's views by resource: people or rooms side by side, for a day or for each day of a week. Standard library only.

The columns are as wide as the room allows and never narrower than a title needs; with more of them than fit, the view
scrolls sideways under the fixed column of hours. Events without a resource, or with one that the agenda does not list,
get a column of their own at the end. ``agenda.py`` builds these views; they are not used on their own.
"""

from __future__ import annotations

import calendar
import datetime
from typing import Any

from . import agenda as base
from . import ctl as ctl
from . import look as look

LEAST = {"resources": 140, "resources_week": 96}  # the narrowest column, in design pixels


class ResourceView(base._Times):
    """One column for each resource of each day; ``shown`` holds the day of every column, ``keys`` its resource."""

    def __init__(self, board: Any, kind: str) -> None:
        super().__init__(board, kind)
        self.keys: list[Any] = []
        self.wide = 1  # the width of a column
        self.right = 0  # where the columns end on the widget
        self.banner = 0  # the height of the row with the days, in the week

    def days(self, day: datetime.date) -> list[datetime.date | None]:
        if self.kind == "resources":
            return [day]
        start = day.toordinal() - (day.weekday() - self.agenda.first_weekday) % 7
        return [one for one in base._days(start, 7) if one is not None]

    def step(self, day: datetime.date, by: int) -> datetime.date:
        return day + datetime.timedelta(days=by * (1 if self.kind == "resources" else 7))

    def title(self, day: datetime.date) -> str:
        if self.kind == "resources":
            return base.long_date(day)
        return base._Times(self.board, "week").title(day)

    def resources(self) -> list[Any]:
        """The resources that have a column: those of the agenda, and None when an event of the period has none of them."""
        agenda = self.agenda
        listed = [resource.id for resource in agenda.resources]
        loose = not listed or any(agenda.column_of(item.event) is None for item in agenda.visible_items())
        return [*listed, None] if loose else listed

    def columns(self) -> list[tuple[datetime.date, Any]]:
        """Every column as ``(day, resource)``, from left to right."""
        keys = self.resources()
        return [(day, key) for day in self.days(self.agenda.date) if day is not None for key in keys]

    def index_of(self, day: datetime.date, key: Any) -> int | None:
        for index, (one, resource) in enumerate(zip(self.shown, self.keys)):
            if one == day and resource == key:
                return index
        return None

    def covered(self, x: float) -> bool:
        """Whether a place lies on the column of hours, over what scrolled under it."""
        return x < self.gutter

    def limit_across(self, across: float) -> int:
        return max(0, min(round(across), self.wide * len(self.shown) - (self.right - self.gutter)))

    def scrolls(self) -> bool:
        return self.wide * len(self.shown) > self.right - self.gutter

    def show_column(self, day: datetime.date, key: Any) -> None:
        """Scroll sideways as little as needed to show a column."""
        index = self.index_of(day, key)
        if index is not None:
            left = index * self.wide
            self.board.scroll_across(min(left, max(self.board.across, left + self.wide - (self.right - self.gutter))) - self.board.across)

    # -- where things are

    def arrange(self, width: int, height: int) -> None:
        board, agenda = self.board, self.agenda
        small = board.small
        found = self.columns()
        self.shown, self.keys = [day for day, _key in found], [key for _day, key in found]
        items = agenda.visible_items()
        line = max(board.px(34), board.font(1.25).metrics("linespace") + board.px(8))
        self.banner = 0 if self.kind == "resources" else small.metrics("linespace") + board.px(8)
        heading = self.banner + line
        self.bar = max(board.px(20), small.metrics("linespace") + board.px(4))
        self.pitch = self.bar + board.px(2)
        mine: dict[Any, list[Any]] = {key: [] for key in self.keys}
        for item in items:
            mine.setdefault(agenda.column_of(item.event), []).append(item)
        stacked = [base.stack([item for item in mine[key] if item.wide], [day.toordinal()], agenda.all_day_limit) for day, key in found]
        lanes = max([1, *(lane + 1 for bars, _hidden in stacked for _item, lane, _left, _right in bars),
                     *(agenda.all_day_limit for _bars, hidden in stacked if hidden[0])])
        self.bar_top = heading + board.px(3)
        board.head = min(self.bar_top + lanes * self.pitch + board.px(4), max(heading, height - board.px(48)))
        view = max(1, height - board.head)
        self.hour = max(agenda.hour_height(board), view / 24)
        board.content = round(self.hour * 24)
        self.right = width - (board.px(14) if board.content > view else 0)
        words = [agenda.clock_text(datetime.time(hour)) for hour in (0, 10, 12, 22)] + [agenda.texts["all_day"]]
        self.gutter = min(max(small.measure(word) for word in words) + board.px(18), max(board.px(12), self.right // 3), board.px(96))
        count = len(found)
        self.wide = max(board.px(LEAST[self.kind]), (self.right - self.gutter) // count)
        if self.scrolls():
            board.content += board.px(14)  # room for the sideways bar below the last hour
        elif self.wide * count < self.right - self.gutter:  # what is left of the division goes to the columns
            self.wide = (self.right - self.gutter) / count  # type: ignore[assignment]
        board.across = self.limit_across(board.across)
        self.edges = [round(self.gutter - board.across + self.wide * index) for index in range(count + 1)]
        for index, ((day, key), (bars, hidden)) in enumerate(zip(found, stacked)):
            if self.banner and key == self.keys[0]:
                board.fixed.add(base._Block("day", self.edges[index], 0, self.edges[index + len(mine)], self.banner, day))
            left, right = self.edges[index], self.edges[index + 1]
            for item, lane, _left, _right in bars:
                top = self.bar_top + lane * self.pitch
                flat = ("l" if item.first < day.toordinal() else "") + ("r" if item.last > day.toordinal() else "")
                board.fixed.add(base._Block("event", left + (0 if "l" in flat else board.px(2)), top, right - (0 if "r" in flat else board.px(4)),
                                            top + self.bar, day, item, flat=flat, column=(day, key)))
            if hidden[0]:
                top = self.bar_top + (agenda.all_day_limit - 1) * self.pitch
                board.fixed.add(base._Block("more", left + board.px(2), top, right - board.px(4), top + self.bar, day, count=hidden[0], column=(day, key)))
            timed = [item for item in mine[key] if not item.wide and item.first <= day.toordinal() <= item.last]
            before = len(board.moving.blocks)
            self._place_day(index, timed)
            for block in board.moving.blocks[before:]:
                block.column = day, key

    def where(self, x: float, y: float, whole: bool | None = None) -> Any:
        x = max(self.gutter, min(self.right - 1, x))
        index = max(0, min(len(self.shown) - 1, int((x - self.gutter + self.board.across) // self.wide)))
        if whole is None:
            whole = y < self.board.head
        minute = max(0.0, min(base.DAY_MINUTES - 0.01, (y - self.board.head + self.board.offset) * 60 / self.hour))
        return base._Spot(self.shown[index], 0 if whole else minute, whole, self.keys[index])

    # -- drawing

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        super().draw(width, height, palette)
        board, p = self.board, palette
        top, offset, gutter = board.head, board.offset, self.gutter
        with board.layer("gutter"):  # over what scrolled to the left, under nothing
            shade = look.blend(board, p["surface"], p["window"], 0.85) if board.enabled else p["surface_alt"]
            board.rect(0, top, gutter, height, shade)
            for hour in range(1, 24):
                y = round(hour * self.hour) + top - offset
                if top < y < height:
                    board.text(gutter - board.px(10), y, self.agenda.clock_text(datetime.time(hour)), board.small, board.ink(p, "text_muted"), "e",
                               gutter - board.px(12))
            board.rect(0, 0, gutter, top - 1, p["surface"])
            if gutter > board.px(20) and self.bar_top + self.bar <= top:
                board.text(gutter - board.px(10), self.bar_top + self.bar / 2, self.agenda.texts["all_day"], board.small, board.ink(p, "text_muted"), "e",
                           gutter - board.px(12))
            board.rect(gutter, 0, gutter + 1, height, look.blend(board, p["surface"], p["border"], 0.75))
            board.rect(0, top - 1, width, top, p["border"])

    def _draw_head(self, top: int, line: str) -> None:
        board, p, agenda = self.board, self.board.palette, self.agenda
        today, width = agenda.now().date(), board.size()[0]
        for block in board.fixed.blocks:
            if block.kind == "day" and block.right > self.gutter and block.left < width:
                name = f"{calendar.day_abbr[block.day.weekday()]} {block.day.day} {calendar.month_abbr[block.day.month]}"
                left, right = max(self.gutter, block.left), min(width, block.right)
                ink = board.ink(p, "accent" if block.day == today or board.hot == block.stop else "text_muted")
                board.text((left + right) / 2, block.bottom / 2 + board.px(1), name, board.small, ink, "center", right - left - board.px(6))
                board.rect(block.left, block.bottom - 1, block.right, block.bottom, line)
        named = {resource.id: resource for resource in agenda.resources}
        middle = (self.banner + self.bar_top - board.px(3)) / 2
        font = board.font(weight="bold")
        for index, key in enumerate(self.keys):
            left, right = self.edges[index], self.edges[index + 1]
            if right <= self.gutter or left >= width:
                continue
            resource = named.get(key)
            name = agenda.texts["unassigned"] if resource is None else resource.name
            dot = board.px(10) if resource is not None and resource.colour else 0
            room = right - left - board.px(16) - (dot + board.px(6) if dot else 0)
            shown = ctl.fit_text(font, " ".join(name[:base.LONGEST].split()), int(room))
            start = (left + right - font.measure(shown) - (dot + board.px(6) if dot else 0)) / 2
            if dot:
                assert resource is not None
                colour = board.tone(resource.colour)[2] if board.enabled else p["text_disabled"]
                board.disc(start + dot / 2, middle, dot / 2, fill=colour, tags=(board.tag, "resource"))
                board.rect(left + board.px(4), self.bar_top - board.px(5), right - board.px(4), self.bar_top - board.px(3), colour)
                start += dot + board.px(6)
            board.text(start, middle, shown, font, board.ink(p), "w")
        for index, edge in enumerate(self.edges[:-1]):
            day_begins = self.banner and self.keys[index] == self.keys[0]
            board.rect(edge, 0 if day_begins else self.banner, edge + (2 if day_begins else 1), top, line)

    def _draw_now_line(self) -> tuple[int, int] | None:
        board, now = self.board, self.agenda.now()
        columns = [index for index, day in enumerate(self.shown) if day == now.date()]
        if not columns or not board.enabled:
            return None
        y = board.head - board.offset + round((now.hour * 60 + now.minute) * self.hour / 60)
        colour = board.palette["danger"]
        board.rect(self.gutter, y, self.edges[-1], y + 1, look.blend(board, board.palette["surface"], colour, 0.35))
        board.rect(self.edges[columns[0]], y - board.px(1), self.edges[columns[-1] + 1], y + board.px(1), colour)
        return (self.edges[columns[0]] + 1, y) if self.edges[columns[0]] >= self.gutter else None

    def draw_range(self, start: Any, end: Any, whole: bool, fill: str, outline: str) -> None:
        board, key = self.board, self.agenda.cursor_resource
        if whole:
            for index, day in enumerate(self.shown):
                if self.keys[index] == key and start <= base._midnight(day) < end:
                    board.panel(self.edges[index] + 1, self.bar_top - board.px(2), self.edges[index + 1], board.head - 1, board.px(4), fill, outline)
            return
        for index, top, bottom, flat in self.parts(start, end):
            if self.keys[index] == key and bottom > board.head and top < board.winfo_height():
                board.panel(self.edges[index] + 1, top, self.edges[index + 1], bottom, board.px(4), fill, outline, flat)

    def draw_ghost(self, item: Any, start: Any, end: Any, label: str, palette: dict[str, str]) -> None:
        board = self.board
        assert board.drag is not None
        key = board.drag.resource
        if item.wide:
            lane = next((block.top for block in board.fixed.blocks if block.item is item), self.bar_top)
            with board.layer("ghost_head"):
                for index, day in enumerate(self.shown):
                    if self.keys[index] == key and start < base._after(day) and end > base._midnight(day):
                        flat = ("l" if start < base._midnight(day) else "") + ("r" if end > base._after(day) else "")
                        board.draw_event(self.edges[index] + board.px(2), lane, self.edges[index + 1] - board.px(4), lane + self.bar, item, flat, "drag", label)
            return
        for index, top, bottom, flat in self.parts(start, end):
            least = max(bottom, top + board.px(20))
            if self.keys[index] == key and least > board.head and top < board.winfo_height():
                board.draw_event(self.edges[index] + board.px(2), top + 1, self.edges[index + 1] - board.px(7), least - 1, item, flat, "drag", label)
