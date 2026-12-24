"""What the floating and navigation components share. Standard library only.

    Sheet(frame, radius=12, shadow=6)            # the rounded panel behind a toast, a pop-up or a palette
    Ground(container, parts)                     # keeps a container and its content in the colour it stands on
    StatusIcon(parent, "warning", size=40)       # an icon on a tinted disc: info, success, warning, error, question
    FlatButton(parent, text="Undo", icon="refresh", command=undo)      # a button without a box until it is hovered

Tk widgets are opaque and an X11 window has no transparent corners, so the pixels around a rounded panel have to
be painted in the colours of whatever is behind it. ``behind`` finds those: it walks the widgets of the
window below and returns their areas and backgrounds, and the panel paints them under its picture.
"""

from __future__ import annotations

import tkinter as tk
from collections.abc import Callable, Sequence
from tkinter import ttk
from typing import Any

from . import ctl as ctl
from . import icons as icons
from . import look as look
from . import paint as paint
from . import skin as skin

Area = tuple[int, int, int, int, str]  # left, top, right, bottom, colour
KINDS = {"info": ("info", "accent"), "success": ("check", "success"), "warning": ("warning", "warning"),
         "error": ("close", "danger"), "question": ("help", "accent")}
BUTTON_KINDS = ("ghost", "soft")
_FIELD_CLASSES = ("TEntry", "TCombobox", "TSpinbox", "Treeview")
_FILLED = {"Accent": "accent", "Danger": "danger", "Soft": "accent_soft"}


def is_dark(widget: tk.Misc, colour: str) -> bool:
    red, green, blue = paint.rgb(widget, colour)
    return 0.299 * red + 0.587 * green + 0.114 * blue < 128


def classic(widget: tk.Misc) -> bool:
    """Whether the style of the widget's application draws edges of two tones (Windows 95, BeOS)."""
    return paint.shape_of(widget).classic


def chosen(widget: tk.Misc, palette: dict[str, str], menu: bool = False) -> tuple[str, str]:
    """The fill and the text colour of the chosen entry of a list in a classic style: the selection colour and the
    text that goes on it. The entry of a ``menu`` of BeOS is black on a darker grey."""
    shape = paint.shape_of(widget)
    grey = shape.chosen_menu if menu else shape.chosen
    if grey is not None:
        return look.hex_of(grey), palette["text"]
    return palette["accent"], palette["accent_text"]


def panel(widget: tk.Misc, palette: dict[str, str]) -> str:
    """The colour of a panel that lies over the window (a menu, a toast, a pop-up): the grey that everything
    stands on in a classic style, the surface colour otherwise."""
    return palette["window" if classic(widget) else "surface"]


def title_colours(widget: tk.Misc, palette: dict[str, str], active: bool = True) -> tuple[str, str]:
    """The fill and the text colour of the title of a window or a panel in a classic style. Windows 95: white on
    navy, and on dark grey when the panel is not the active one. BeOS: black on the yellow of a tab, on grey when not."""
    if paint.shape_of(widget).name == "beos":
        return (palette["accent_soft"], palette["text"]) if active else (palette["surface_alt"], palette["text"])
    return (palette["accent"] if active else look.blend(widget, palette["border"], palette["text"], 0.25)), palette["accent_text"]




def fill_of(widget: tk.Misc) -> str:
    """The colour that fills most of ``widget`` as it is drawn now, a ttk widget or a classic one."""
    if isinstance(widget, look.Backing) and widget._look is not None:
        return widget._look[0]
    if isinstance(widget, ttk.Widget):
        kind = widget.winfo_class()
        name = str(widget.cget("style")) or kind
        role = "surface" if name.endswith(look.PANEL_STYLES) else _FILLED.get(name.partition(".")[0])
        if role or name == "TButton":
            palette = look.colours(widget)
            return look.ground(widget, palette) if (role or "surface") == "surface" else palette[role]
        style = ttk.Style(widget)
        found = style.lookup(name, "fieldbackground") if kind in _FIELD_CLASSES else ""
        return str(found or style.lookup(name, "background") or look.colours(widget)["window"])
    return str(widget.cget("background"))


def _children(widget: tk.Misc) -> list[tk.Misc]:
    """The mapped children in stacking order, the lowest first."""
    found = []
    for name in widget.tk.splitlist(widget.tk.call("winfo", "children", widget._w)):  # type: ignore[attr-defined]
        try:
            child = widget.nametowidget(name)
        except KeyError:
            continue  # made by Tcl, such as the list of a combobox
        if child.winfo_ismapped() and child.winfo_toplevel() is not child:
            found.append(child)
    return found


def _margin(widget: tk.Misc) -> int:
    """The room a card leaves around itself for its shadow."""
    if isinstance(widget, ttk.Frame) and str(widget.cget("style")).endswith("Card.TFrame"):
        return paint.shadow_pad(look.px(widget, skin.CARD_SHADOW))
    return 0


def behind(top: tk.Misc, x: int, y: int, width: int, height: int, skip: Sequence[tk.Misc] = ()) -> list[Area]:
    """The areas of the window ``top`` under a box given in screen coordinates, the lowest first and relative to
    the box. ``skip`` are the panels that cover them."""
    areas: list[Area] = [(0, 0, width, height, look.colours(top)["window"])]

    def visit(widget: tk.Misc, clip: tuple[int, int, int, int]) -> None:
        left, high, edge = widget.winfo_rootx() - x, widget.winfo_rooty() - y, _margin(widget)
        box = (max(clip[0], left + edge), max(clip[1], high + edge), min(clip[2], left + widget.winfo_width() - edge),
               min(clip[3], high + widget.winfo_height() - edge))
        if box[0] >= box[2] or box[1] >= box[3]:
            return
        try:
            areas.append((*box, fill_of(widget)))
        except tk.TclError:
            pass  # a widget without a background
        for child in _children(widget):
            if child not in skip:
                visit(child, box)

    visit(top, (0, 0, width, height))
    return areas


def paint_behind(canvas: tk.Canvas, areas: list[Area]) -> None:
    for left, top, right, bottom, colour in areas:
        canvas.create_rectangle(left, top, right, bottom, fill=colour, width=0)


class Sheet(tk.Canvas):
    """The rounded panel that fills ``owner`` (a frame or a window) from behind. The owner's children go on top,
    ``inset`` pixels or more from its sides. ``paint`` gives the colours, ``cover`` what lies behind the corners."""

    def __init__(self, owner: tk.Misc, radius: int = 12, shadow: int = 0) -> None:
        super().__init__(owner, highlightthickness=0, borderwidth=0, takefocus=0)
        self.radius, self.shadow = radius, look.px(owner, shadow) if shadow else 0
        self.pad = paint.shadow_pad(self.shadow)
        self.inset = self.pad + look.px(owner, 4)
        self._areas: list[Area] = []
        self._skin: tuple[str, str, str] | None = None
        self._picture: tk.PhotoImage | None = None
        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.lower(self)
        self.bind("<Configure>", lambda _event: self._draw())

    def paint(self, fill: str, border: str, relief: str = "") -> None:
        """``relief`` is what the panel is for a classic style (see ``paint``); the border is then left out."""
        self._skin = (fill, border, relief)
        self._draw()

    def cover(self, areas: list[Area]) -> None:
        if areas != self._areas:
            self._areas = areas
            self._draw()

    def _draw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        if self._skin is None or width < 2 * self.pad + 4 or height < 2 * self.pad + 4:
            return
        fill, border, relief = self._skin
        shade = 0.5 if is_dark(self, fill) else 0.2
        if relief and classic(self):
            border = ""  # the two tones are the edge
        self._picture = paint.box(self, width - 2 * self.pad, height - 2 * self.pad, look.px(self, self.radius), fill, border,
                                  look.px(self, 1), self.shadow, shade, relief=relief)
        self.delete("all")
        self.configure(background=look.colours(self)["window"])
        paint_behind(self, self._areas)
        self.create_image(0, 0, image=self._picture, anchor="nw")


_PLAIN_CLASSES = ("Frame", "Label", "Checkbutton", "Radiobutton", "Message", "Labelframe")
_PLAIN_TTK = ("TFrame", "TLabel", "TCheckbutton", "TRadiobutton")


class Ground:
    """Keeps a container in the colour of what it stands on: the window, a card or a coloured frame.

    ``parts`` are the inner frames that the program fills. They get the colour of the container, and so do the plain
    frames, labels and check boxes in them, classic or ttk, when ``paint`` runs and when a part is shown. A
    background that the program chose is left alone, and so is everything inside such a frame. ``chosen`` says
    that the container was created with one. A label that is added to a part that is on show already can take
    ``look.behind(label)`` as its background."""

    def __init__(self, widget: tk.Misc, parts: Sequence[tk.Misc] = (), chosen: bool = False, repaint: Callable[[], None] | None = None) -> None:
        self.widget, self.chosen = widget, chosen
        self.parts: list[tk.Misc] = []
        self.repaint = repaint or self.paint
        self._last = ""  # the colour given out before
        widget._ground = self  # type: ignore[attr-defined]
        for part in parts:
            self.add(part)

    def add(self, part: tk.Misc) -> None:
        self.parts.append(part)
        part.bind("<Map>", lambda event: self.paint() if event.widget is part else None, add="+")

    def _plain(self) -> set[str]:
        """The backgrounds that nobody chose: Tk's own and the theme's window colour in both appearances."""
        found = {str(tk.Misc.configure(self.widget, "background")[3])}
        attached = look.theme_of(self.widget)
        if attached is not None:
            found |= {attached.palette(appearance)["window"] for appearance in ("light", "dark")}
        return found

    def paint(self) -> None:
        plain, now = self._plain(), str(self.widget.cget("background"))
        if self._last and now != self._last and now not in plain:
            self.chosen = True
        if not self.chosen:
            now = look.behind(self.widget)
            tk.Misc.configure(self.widget, background=now)
        if now not in plain or self._last not in ("", now):
            before = plain | {self._last}
            self.parts = [part for part in self.parts if part.winfo_exists()]
            for part in self.parts:
                self._spread(part, now, before)
        self._last = now

    def _spread(self, widget: tk.Misc, colour: str, before: set[str]) -> None:
        inner = getattr(widget, "_ground", None)
        if inner is not None:
            inner.repaint()
            return
        for name in ("invalidate", "restyle"):  # a component paints itself
            if callable(getattr(widget, name, None)):
                getattr(widget, name)()
                return
        if isinstance(widget, ttk.Widget):
            kind, style = widget.winfo_class(), str(widget.cget("style"))
            if kind not in _PLAIN_TTK or style not in ("", kind, f"Surface.{kind}"):
                return
            widget.configure(style=f"Surface.{kind}" if colour == look.ground(widget, look.colours(widget)) else kind)
        else:
            if widget.winfo_class() not in (*_PLAIN_CLASSES, "Canvas"):
                return
            now = str(widget.cget("background"))
            if now != colour:
                if now not in before:
                    return
                widget.configure(background=colour)
        for name in widget.tk.splitlist(widget.tk.call("winfo", "children", widget._w)):  # type: ignore[attr-defined]
            try:
                child = widget.nametowidget(name)
            except KeyError:
                continue
            if not isinstance(child, tk.Toplevel):
                self._spread(child, colour, before)


class StatusIcon(tk.Canvas):
    """The icon of a message on a disc tinted in its colour."""

    def __init__(self, master: tk.Misc, kind: str = "info", size: int = 32) -> None:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
        self.kind, self.across = kind, look.px(master, size)
        super().__init__(master, width=self.across, height=self.across, highlightthickness=0, borderwidth=0, takefocus=0)
        self._pictures: list[tk.PhotoImage] = []
        look.follow(self, self.refresh)
        self.refresh()

    @property
    def colour(self) -> str:
        return look.colours(self)[KINDS[self.kind][1]]

    def refresh(self) -> None:
        back = fill_of(self.master)
        self.configure(background=back)
        self.delete("all")
        tint = look.blend(self, back, self.colour, 0.2 if is_dark(self, back) else 0.12)
        glyph = round(self.across * 0.56)
        glyph += (self.across - glyph) % 2  # the same number of pixels on both sides
        ink = self.colour
        if classic(self):  # a plain disc in the colour of the message with a white mark, as on a message box of the time
            tint, ink = self.colour, look.colours(self)["accent_text"]
        self._pictures = [paint.disc(self, self.across, tint), icons.image(self, KINDS[self.kind][0], glyph, ink)]
        for picture in self._pictures:
            self.create_image(self.across // 2, self.across // 2, image=picture)


class FlatButton(ctl.Control):
    """An icon, a text or both, on a box that shows under the pointer (``ghost``) or always (``soft``). It is as
    wide as its content. Space and Enter press it. A ``checked`` button keeps the colours of a chosen one."""

    def __init__(self, master: tk.Misc, text: str = "", icon: str = "", command: Callable[[], Any] | None = None,
                 kind: str = "ghost", size: int = 34, icon_size: int = 16, state: str = "normal", **options: Any) -> None:
        if kind not in BUTTON_KINDS:
            raise ValueError(f"kind must be one of {', '.join(BUTTON_KINDS)}, not {kind!r}")
        if icon and icon not in icons.names():
            raise ValueError(f"icon must be the name of an icon, not {icon!r}")
        self.text, self.icon, self.command, self.kind = str(text), icon, command, kind
        self.icon_size = icon_size
        self._size, self._checked, self._over, self._down = size, False, False, False
        super().__init__(master, state=state, **options)
        self._fit()
        self.listen("<Enter>", lambda _event: self._set_over(True))
        self.listen("<Leave>", lambda _event: self._set_over(False))
        self.listen("<ButtonPress-1>", lambda _event: self._set_down(True))
        self.listen("<ButtonRelease-1>", self._released)
        for key in ("<space>", "<Return>", "<KP_Enter>"):
            self.listen(key, self._key)

    def _fit(self) -> None:
        high = self.px(self._size)
        wide = high
        if self.text:
            wide = self.font().measure(self.text) + 2 * self.px(12)
            if self.icon:
                wide += self.px(self.icon_size) + self.px(6)
        super().configure(width=min(wide, self.winfo_screenwidth()), height=high)

    def set_text(self, text: str) -> None:
        self.text = str(text)
        self._fit()
        self.invalidate()

    @property
    def value(self) -> bool:
        return self._checked

    @property
    def checked(self) -> bool:
        return self._checked

    @checked.setter
    def checked(self, checked: Any) -> None:
        self._checked = bool(checked)
        self.invalidate()

    def invoke(self) -> None:
        """Press the button."""
        if self.enabled and self.command is not None:
            self.command()

    def _take_focus(self, _event: tk.Event) -> None:
        """A click leaves the keyboard where it is, as with any push button."""

    def _set_over(self, over: bool) -> None:
        self._over = over
        self.configure(cursor="hand2" if over and self.enabled else "")
        self.invalidate()

    def _set_down(self, down: bool) -> None:
        self._down = down and self.enabled
        self.invalidate()

    def _released(self, event: tk.Event) -> None:
        pressed, inside = self._down, 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height()
        self._set_down(False)
        if pressed and inside:
            self.invoke()

    def _key(self, _event: tk.Event) -> str:
        self.invoke()
        return "break"

    def _apply_enabled(self) -> None:
        if not self.enabled:
            self._down = False
            super().configure(cursor="")

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        back, radius = self.backdrop(), self.px(8 if self._size >= 30 else 6)
        ink = "text" if self.text else "text_muted"
        fill, strength = "", 0.14 if self._down else 0.07
        if self._checked or self.kind == "soft":
            fill, ink = palette["accent_soft"], "accent"
        if self.enabled and (self._over or self._down):
            fill = look.blend(self, fill or back, palette["accent" if fill else "text"], strength)
            ink = "text" if ink == "text_muted" else ink
        if self.classic:
            ink = self._classic_face(width, height, palette, radius)
        elif fill:
            self.round_rect(0, 0, width, height, radius, fill=fill if self.enabled else palette["surface_alt"])
        colour, glyph = self.ink(palette, ink), self.px(self.icon_size)
        middle, left = height / 2, (width - glyph) / 2 if not self.text else self.px(12)
        if self.icon:
            shown = icons.image(self, self.icon, glyph, colour)
            self.stamp(shown, left, (height - glyph) / 2)
            left += glyph + self.px(6)
        if self.text:
            room = width - left - self.px(8)
            self.create_text(left, middle, text=ctl.fit_text(self.font(), self.text, room), anchor="w", font=self.font(), fill=colour)
        self.ring(0, 0, width, height, palette, radius)


    def _classic_face(self, width: int, height: int, palette: dict[str, str], radius: float) -> str:
        """The button of a toolbar on the old desktops: flat until the pointer is on it, then raised, pressed in while
        held, and lying in while checked. A ``soft`` one is always raised. Returns the role of its text colour."""
        down = self._down and self.enabled
        if self._checked:
            self.round_rect(0, 0, width, height, radius, fill=palette["surface_alt"], relief="sunken")
        elif down:
            self.round_rect(0, 0, width, height, radius, fill=palette["window"], relief="pressed")
        elif self.kind == "soft" or (self._over and self.enabled):
            self.round_rect(0, 0, width, height, radius, fill=palette["window"], relief="raised")
        return "text"


__all__ = ["Area", "FlatButton", "Ground", "KINDS", "Sheet", "StatusIcon", "behind", "chosen", "classic", "fill_of", "is_dark", "paint_behind",
           "panel", "title_colours"]
