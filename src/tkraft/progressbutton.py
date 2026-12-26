"""A button whose face fills as its work advances. Standard library only.

    upload = ProgressButton(parent, "Upload", working_text="Uploading {percent}%", done_text="Uploaded")
    upload.command = lambda: (upload.start(), send_in_the_background())
    upload.cancel = stop_sending              # a press while working calls this
    upload.progress = 0.4                     # from 0 to 1
    upload.done()                             # or upload.fail()

It is a ``press.Button`` with four phases: ``idle``, ``working``, ``done`` and ``failed``. ``done`` and ``failed`` go
back to ``idle`` after ``reset_after`` milliseconds, on ``reset()``, or with the next press. While working, a press
calls ``cancel`` if there is one and does nothing otherwise; ``command`` does not run.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable
from typing import Any

from . import ctl as ctl
from . import indicators as indicators
from . import look as look
from . import paint as paint
from . import press as press
from . import theme as theme_api

PHASES = ("idle", "working", "done", "failed")
TINT = 0.35  # how far the filled part goes from the empty one towards its colour, where the text still reads


def label(value: Any, name: str) -> Any:
    """Text, or a function of the progress that gives it; None is no text."""
    if value is None or isinstance(value, str) or callable(value):
        return value or ""
    raise ValueError(f"{name} must be text or a function, not {value!r}")


def _percent(done: float) -> int:
    """The whole percents reached. 0.29 is 29, although 0.29 * 100 is a little less, and 100 is only for the work done."""
    return 100 if done >= 1 else min(99, int(done * 100 + 1e-9))


def delay(value: Any, name: str) -> int:
    return ctl.whole(value, name, 0)


class ProgressButton(press.Button):
    """A push button that shows the progress of what it started. See the module text."""

    working_text = press.Option(label)
    done_text = press.Option(press.words)
    failed_text = press.Option(press.words)
    reset_after = press.Option(delay)
    cancel = press.Option(press.handler)

    def __init__(self, master: tk.Misc, text: str = "", command: Callable[[], Any] | None = None, cancel: Callable[[], Any] | None = None,
                 working_text: str | Callable[[float], str] = "", done_text: str = "Done", failed_text: str = "Failed",
                 reset_after: int = 2000, **options: Any) -> None:
        self._phase, self._progress = "idle", 0.0
        self._reset_job: str | None = None
        self.cancel, self.working_text, self.done_text, self.failed_text = cancel, working_text, done_text, failed_text
        self.reset_after = reset_after
        super().__init__(master, text, command, **options)
        self.listen("<Destroy>", lambda event: self._stop_waiting() if event.widget is self else None)

    # -- the work ---------------------------------------------------------------------------------------

    @property
    def phase(self) -> str:
        """``idle``, ``working``, ``done`` or ``failed``."""
        return self._phase

    @property
    def progress(self) -> float:
        """How far the work is, from 0 to 1. Setting it outside ``working`` does nothing, so that a late report of
        cancelled work does not bring the button back."""
        return self._progress

    @progress.setter
    def progress(self, fraction: Any) -> None:
        number = max(0.0, min(1.0, ctl.number(fraction, "progress")))
        if self._phase == "working":
            self._move(number)

    value = progress

    def _move(self, number: float) -> None:
        if number != self._progress:
            self._progress = number
            self.invalidate()
            self._changed()

    def _enter(self, phase: str, progress: float) -> None:
        self._stop_waiting()
        self._phase = phase
        self.held = ""  # a button under the pointer must not finish a press that began in another phase
        self._set_hot("")
        self.invalidate()
        if phase in ("done", "failed") and self.reset_after:
            self._reset_job = look.later(self, self.reset, self.reset_after)
        self._move(progress)  # last: on_change may destroy the button

    def start(self) -> None:
        """Begin the work at 0."""
        self._enter("working", 0.0)

    def done(self) -> None:
        """Show that the work succeeded."""
        self._enter("done", 1.0)

    def fail(self) -> None:
        """Show that the work failed; the filled part stays where it was."""
        self._enter("failed", self._progress)

    def reset(self) -> None:
        """Back to ``idle``."""
        self._enter("idle", 0.0)

    def _stop_waiting(self) -> None:
        if self._reset_job is not None:
            look.cancel_later(self, self._reset_job)
            self._reset_job = None

    def invoke(self) -> Any:
        """What a press does: ``cancel`` while working, otherwise ``command`` (after leaving an end state)."""
        if not self.enabled or self.loading:
            return None
        if self._phase == "working":
            return self.cancel() if self.cancel is not None else None
        if self._phase != "idle":
            self.reset()
        return super().invoke() if look.alive(self) else None

    def part_at(self, x: int, y: int) -> str:
        return "" if self._phase == "working" and self.cancel is None else super().part_at(x, y)

    # -- drawing ------------------------------------------------------------------------------------------

    def _shown_text(self, progress: float | None = None, phase: str = "") -> str:
        """The text of a phase, the present one unless told otherwise."""
        phase = phase or self._phase
        done = self._progress if progress is None else progress
        if phase == "done":
            return self.done_text
        if phase == "failed":
            return self.failed_text
        if phase == "working" and self.working_text:
            if callable(self.working_text):
                return str(self.working_text(done))
            return self.working_text.replace("{percent}", str(_percent(done)))
        return self.text

    def _icon_of(self, phase: str) -> str:
        if phase == "working":
            return "close" if self.cancel is not None else self.icon
        return {"done": "check", "failed": "error"}.get(phase, self.icon)

    def _shades(self, palette: dict[str, str]) -> tuple[str, str, str]:
        """The colours of the empty part, of the filled part and of the text while the button is not idle. The text is
        the same on both, so the filled part is only as strong as it can be with the text still easy to read."""
        empty = palette["window"] if self.classic else palette["surface"]
        ink = palette["text"] if self.enabled else palette["text_disabled"]
        role = {"done": "success", "failed": "danger"}.get(self._phase, "accent")
        tone = indicators.status_colour(self, palette, role) if self.enabled else palette["text_disabled"]
        amount, full = TINT, ""
        readable = 7 if paint.shape_of(self).contrast else 4.5
        while amount > 0.05:
            full = look.blend(self, empty, tone, amount)
            if not self.enabled or theme_api.contrast_ratio(self._hex(ink), self._hex(full)) >= readable:
                break
            amount -= 0.05
        return empty, full, ink

    def _hex(self, colour: str) -> str:
        return look.hex_of(paint.rgb(self, colour))

    def _wide(self, shown: str, icon: str) -> int:
        _height, side, factor, picture, _radius = press.SIZES[self.size_name]
        text = self.font(factor).measure(shown) if shown else 0
        extra = self.px(picture) if icon or self.loading else 0
        return text + extra + (self.px(8) if text and extra else 0) + 2 * self.px(side)

    def natural(self, width: int) -> tuple[int, int]:
        """Room for the widest of the four phases, so the button does not change its width while it works."""
        wide = max(self._wide(self._shown_text(progress, phase), self._icon_of(phase))
                   for phase in PHASES for progress in (0.0, 1.0))
        return max(self.tall(), wide), self.tall()

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        if self._phase == "idle":
            super().draw(width, height, palette)
            return
        _height, side, factor, picture, radius = press.SIZES[self.size_name]
        self._arc = None  # the spinner of a loading button is not drawn here: it must not replace another picture
        empty, full, ink = self._shades(palette)
        focus = look.style_colour(self, "focus", palette["text"]) if self.classic else palette["accent"]
        outline = focus if self.ringed else "" if self.classic else palette["border"]
        line = look.focus_width(self) if self.ringed else self.px(1)
        self.round_rect(0, 0, width, height, self.px(radius), fill=empty, outline=outline, width=line,
                        tags="ring" if self.ringed else "", relief="raised")
        self._fill(width, height, self.px(radius), full, palette)
        self._label(width, height, ink, self._tone(palette, ink))

    def _tone(self, palette: dict[str, str], ink: str) -> str:
        """The colour of the check and error marks."""
        role = {"done": "success", "failed": "danger"}.get(self._phase)
        return indicators.status_colour(self, palette, role) if role and self.enabled else ink

    def _fill(self, width: int, height: int, radius: float, colour: str, palette: dict[str, str]) -> None:
        """The filled part: the left end of a box as large as the face, so that its corners are those of the button, with
        a stronger line along its foot."""
        edge = press.classic_inset(self) if self.classic else look.focus_width(self) if self.ringed else self.px(1)
        inside_w, inside_h = width - 2 * edge, height - 2 * edge
        shown = round(inside_w * self._progress)
        if shown < 1 or inside_h < 1:
            return
        face = paint.box(self, inside_w, inside_h, max(0, radius - edge), colour)
        part = tk.PhotoImage(master=self, width=shown, height=inside_h)
        self.tk.call(part, "copy", face, "-from", 0, 0, shown, inside_h)
        role = {"done": "success", "failed": "danger"}.get(self._phase, "accent")
        line = indicators.status_colour(self, palette, role) if self.enabled else palette["text_disabled"]
        foot = self.px(3)
        under = paint.box(self, inside_w, inside_h, max(0, radius - edge), line)
        self.tk.call(part, "copy", under, "-from", 0, inside_h - foot, shown, inside_h, "-to", 0, inside_h - foot)
        self.stamp(part, edge, edge, tags="progress")

    def _label(self, width: int, height: int, ink: str, mark: str) -> None:
        _height, side, factor, picture, _radius = press.SIZES[self.size_name]
        font, size, icon = self.font(factor), self.px(picture), self._icon_of(self._phase)
        extra = size if icon else 0
        text = self._shown_text()
        gap = self.px(8) if text and extra else 0
        shown = ctl.fit_text(font, text, width - extra - gap - 2 * self.px(min(side, 8)))
        wide = font.measure(shown) if shown else 0
        gap = gap if shown else 0
        left = (width - wide - extra - gap) / 2
        first = self.icon_side == "left"
        icon_x, text_x = (left, left + extra + gap) if first else (left + wide + gap, left)
        if shown:
            self.create_text(round(text_x), height / 2, text=shown, font=font, fill=ink, anchor="w")
        if icon:
            self.picture(icon, icon_x + size / 2, height / 2, size, mark)


__all__ = ["PHASES", "ProgressButton"]
