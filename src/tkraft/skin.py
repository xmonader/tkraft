"""The look of the ttk widgets: rounded, smooth and in the theme's colours. Standard library only.

ttk can draw an element from a picture that is cut in nine and stretched. ``install(theme)`` makes
those pictures with ``paint`` and builds the layouts from them, so a plain ``ttk.Button`` looks like
the rest of the library. Changing the appearance repaints the same pictures; no widget is touched.

Styles beyond the ttk names:

    Accent.TButton  Danger.TButton  Ghost.TButton  Soft.TButton     # kinds of button
    Card.TFrame     a raised panel: rounded, bordered, with a soft shadow
    Panel.TFrame    the same without the shadow
    Field.TFrame    the box around an entry; ``frame.state(["focus"])`` lights it up
    Surface.TFrame, Surface.TLabel, Muted.TLabel, Title.TLabel, Caption.TLabel    # content of a card
"""

from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import paint

RADIUS = 8  # of buttons, fields and menus, in design pixels
CARD_RADIUS = 12
CONTROL_HEIGHT = 34  # buttons and fields line up in a row
CARD_SHADOW = 10
MIDDLE = 48  # the stretched part of a picture: larger means fewer tiles on a large widget


class Skin:
    """The pictures and layouts of one theme."""

    def __init__(self, theme: Any) -> None:
        self.theme = theme
        self.style = ttk.Style(theme.root)
        self.pictures: dict[str, tk.PhotoImage] = {}

    # -- pictures ---------------------------------------------------------------------------------------

    def _put(self, name: str, data: bytes) -> tk.PhotoImage:
        """Make the picture, or give the one that widgets already show its new pixels."""
        found = self.pictures.get(name)
        if found is None:
            found = self.pictures[name] = tk.PhotoImage(master=self.theme.root, data=data, format="png")
        else:
            found.configure(data=data, format="png")
        return found

    def _box(self, name: str, radius: float, fill: str = "", border: str = "", border_width: float = 1, shadow: int = 0,
             middle: int = MIDDLE, corners: str = "all", relief: str = "") -> tk.PhotoImage:
        """``relief`` is what the box is for a classic style (see ``paint``). There a border is left out unless it says
        something: a plain line around an edge of two tones is drawn only when it is thicker than one pixel or ``relief`` is empty."""
        root, px = self.theme.root, self.theme.px
        edge = px(radius) * 2 + middle
        shade = 0.45 if self.theme.appearance == "dark" else 0.13
        if self.classic and relief and border_width <= 1:
            border = ""
        return self._put(name, paint.box_png(
            edge, edge, px(radius) if radius else 0, paint.rgb(root, fill) if fill else None, paint.rgb(root, border) if border else None,
            max(1, border_width * self.theme.scale), px(shadow) if shadow else 0, shade, corners, relief, self.theme.shape, self.unit))

    @property
    def classic(self) -> bool:
        return bool(self.theme.shape.classic)

    def role(self, name: str, fallback: str) -> str:
        """The colour the style gives to a role (see ``paint.Shape``), or ``fallback``."""
        colour = getattr(self.theme.shape, name)
        return "#{:02x}{:02x}{:02x}".format(*colour) if colour is not None else fallback

    @property
    def ground(self) -> str:
        """The colour of a panel that holds controls (see ``look.ground``)."""
        return self.theme.palette()["window" if self.theme.shape.grey else "surface"]

    @property
    def unit(self) -> int:
        """The thickness of one line of a classic edge."""
        return max(1, round(self.theme.scale))

    def _element(self, name: str, default: tk.PhotoImage, *states: Any, border: int, padding: Any = 0, sticky: str = "nsew",
                 size: tuple[int, int] | None = None) -> None:
        if name in self._made:
            return  # its pictures have new pixels already
        self._made.add(name)
        options: dict[str, Any] = {"border": border, "padding": padding, "sticky": sticky}
        width, height = size or (border * 2, border * 2)
        self.style.element_create(name, "image", default, *states, width=width, height=height, **options)

    # -- widgets ----------------------------------------------------------------------------------------

    def install(self) -> None:
        self._made = set(self.style.element_names())
        self._line = tkfont.nametofont("TkDefaultFont", root=self.theme.root).metrics("linespace")  # the body font, which is open already
        self._buttons()
        self._fields()
        self._toggles()
        self._bars()
        self._panels()
        self._tabs()
        self._trees()

    def _buttons(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        blend = self.theme.blend
        disabled = blend(p["surface_alt"], p["window"], 0.4)
        kinds = {  # fill, hover, pressed, border, text
            "": (p["surface"], p["hover"], p["surface_alt"], p["border"], p["text"]),
            "Accent": (p["accent"], p["accent_hover"], blend(p["accent_hover"], "#000000", 0.12), "", p["accent_text"]),
            "Danger": (p["danger"], blend(p["danger"], "#000000", 0.1), blend(p["danger"], "#000000", 0.2), "", p["accent_text"]),  # white in light mode, ink in dark
            "Soft": (p["accent_soft"], blend(p["accent_soft"], p["accent"], 0.1), blend(p["accent_soft"], p["accent"], 0.2), "", p["accent"]),
            "Ghost": ("", p["surface_alt"], p["border"], "", p["text"]),
        }
        if self.classic:  # every button is a grey one that stands out; the main one has a dark line around it
            face = disabled = p["window"]
            kinds = {"": (face, face, face, "", p["text"]), "Accent": (face, face, face, self.role("main", p["text"]), p["text"]),
                     "Danger": (face, face, face, "", p["danger"]), "Soft": (face, face, face, "", p["accent"]), "Ghost": ("", face, face, "", p["text"])}
        for kind, (fill, hover, pressed, border, text) in kinds.items():
            key = kind or "Plain"
            up = "raised" if fill else ""  # a ghost button stands out only under the pointer
            line = 2 if self.classic and border else 1  # more than one pixel: a classic style draws it around the edge
            normal = self._box(f"{key}.normal", RADIUS, fill, border, line, relief=up)
            over = self._box(f"{key}.hover", RADIUS, hover, border, line, relief="raised")
            down = self._box(f"{key}.pressed", RADIUS, pressed, border, line, relief="pressed")
            off = self._box(f"{key}.disabled", RADIUS, disabled if kind != "Ghost" else "", relief=up)
            ring = p["accent"] if kind != "Accent" and not self.classic else self.role("focus", p["text"])
            thick = 3 if self.theme.shape.contrast else 2
            if self.theme.shape.contrast and kind == "Accent":
                ring = p["text"]  # the button is filled with the accent: a ring of it would not show
            focus = self._box(f"{key}.focus", RADIUS, fill, ring, thick, relief="raised")
            focus_over = self._box(f"{key}.focushover", RADIUS, hover, ring, thick, relief="raised")
            self._element(
                f"{key}.button", normal, ("disabled", off), ("pressed", "!disabled", down), ("active", "focus", focus_over), ("active", over),
                ("focus", focus), border=px(RADIUS))
            for base in ("TButton", "TMenubutton"):
                name = f"{kind}.{base}" if kind else base
                inner: list[Any] = [(f"{base[1:]}.label", {"sticky": "nsew"})]
                if base == "TMenubutton":
                    inner = [("Chevron.arrow", {"side": "right", "sticky": ""}), ("Menubutton.label", {"side": "left", "expand": True, "sticky": "nsew"})]
                style.layout(name, [(f"{key}.button", {"sticky": "nsew", "children": [
                    (f"{base[1:]}.padding", {"sticky": "nsew", "children": inner})]})])
                side = px(14)
                style.configure(name, padding=(side, self._pad(), px(4) if base == "TMenubutton" else side, self._pad()), foreground=text, background=p["window"], anchor="center", relief="flat")
                style.map(name, foreground=[("disabled", p["text_disabled"])], background=[])

    def _pad(self) -> int:
        """The vertical padding that makes a control ``CONTROL_HEIGHT`` tall with the theme's font."""
        return max(1, (self.theme.px(CONTROL_HEIGHT) - self._line) // 2)

    def _fields(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        normal = self._box("field.normal", RADIUS, p["surface"], p["border"], relief="sunken")
        over = self._box("field.hover", RADIUS, p["surface"], self.theme.blend(p["border"], p["text_muted"], 0.45), relief="sunken")
        focus = self._box("field.focus", RADIUS, p["surface"], self.role("focus", p["accent"]), 3 if self.theme.shape.contrast else 2, relief="sunken")
        wrong = self._box("field.invalid", RADIUS, p["surface"], p["danger"], 1.5, relief="sunken")
        off = self._box("field.disabled", RADIUS, p["surface_alt"], p["border"], relief="sunken")
        states = (("disabled", off), ("invalid", wrong), ("focus", focus), ("readonly", off), ("active", over))
        self._element("Round.field", normal, *states, border=px(RADIUS))
        chevron = self._chevron("chevron", p["text_muted"], down=True)
        self._element("Chevron.arrow", chevron, ("disabled", self._chevron("chevron.off", p["text_disabled"], down=True)), border=0, sticky="",
                      size=(chevron.width(), chevron.height()))
        up = self._chevron("chevron.up", p["text_muted"], down=False, size=9)
        small = self._chevron("chevron.down", p["text_muted"], down=True, size=9)
        self._element("Chevron.uparrow", up, border=0, sticky="", size=(up.width(), up.height()))
        self._element("Chevron.downarrow", small, border=0, sticky="", size=(small.width(), small.height()))
        area = ("Entry.textarea", {"sticky": "nsew"})
        style.layout("TEntry", [("Round.field", {"sticky": "nsew", "children": [("Entry.padding", {"sticky": "nsew", "children": [area]})]})])
        style.layout("TCombobox", [("Round.field", {"sticky": "nsew", "children": [
            ("Chevron.arrow", {"side": "right", "sticky": "ns"}),
            ("Combobox.padding", {"sticky": "nsew", "expand": True, "children": [("Combobox.textarea", {"sticky": "nsew"})]})]})])
        style.layout("TSpinbox", [("Round.field", {"sticky": "nsew", "children": [
            ("null", {"side": "right", "sticky": "", "children": [
                ("Chevron.uparrow", {"side": "top", "sticky": "e"}), ("Chevron.downarrow", {"side": "bottom", "sticky": "e"})]}),
            ("Spinbox.padding", {"sticky": "nsew", "children": [("Spinbox.textarea", {"sticky": "nsew"})]})]})])
        for name in ("TEntry", "TCombobox", "TSpinbox"):
            style.configure(name, padding=(px(10), self._pad()), background=p["window"], foreground=p["text"], insertcolor=p["text"])
            style.map(name, foreground=[("disabled", p["text_disabled"])], background=[], bordercolor=[],
                      selectbackground=[("!focus", p["surface_alt"])], selectforeground=[("!focus", p["text"])])
        style.layout("Field.TFrame", [("Round.field", {"sticky": "nsew"})])
        style.configure("Field.TFrame", background=p["window"], padding=(px(10), px(2)))

    def _chevron(self, name: str, colour: str, down: bool, size: int = 14) -> tk.PhotoImage:
        """The small arrow of a drop-down, with room at its right."""
        px, root = self.theme.px, self.theme.root
        box, gap = px(size), px(10)
        flat, deep = (0.38, 0.62) if down else (0.62, 0.38)
        points = [(box * 0.24, box * flat), (box * 0.5, box * deep), (box * 0.76, box * flat)]
        return self._put(name, paint.strokes_png(root, box + gap, box, [(points, max(1.4, 1.5 * self.theme.scale), colour)]))

    def _toggles(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        size, gap = px(18), px(8)
        soft = self.theme.blend(p["border"], p["text_muted"], 0.45)
        for kind, name in (("check", "TCheckbutton"), ("radio", "TRadiobutton")):
            def make(key: str, fill: str, border: str, mark: str = "", width: float = 1.4, kind: str = kind) -> tk.PhotoImage:
                return self._put(f"{kind}.{key}", paint.toggle_png(self.theme.root, size, gap, kind, fill, border, width * self.theme.scale, mark))

            on, tick = p["accent"], p["accent_text"]
            if self.classic:  # a white box that lies in, with a dark mark
                on, tick = p["surface"], self.role("mark", p["text"])
            normal = make("off", p["surface"], soft)
            self._element(
                f"{kind}.indicator", normal,
                ("disabled", "selected", make("on.disabled", *((p["surface_alt"], p["border"], p["text_disabled"]) if self.classic else (p["text_disabled"], p["text_disabled"], p["surface"])))),
                ("disabled", make("off.disabled", p["surface_alt"], p["border"])),
                ("alternate", make("mixed", on, on, f"-{tick}")),
                ("selected", "active", make("on.hover", on if self.classic else p["accent_hover"], p["accent_hover"], tick)),
                ("selected", "focus", make("on.focus", on, p["text"], tick, 3 if self.theme.shape.contrast else 2)),
                ("selected", make("on", on, on, tick)),
                ("focus", make("off.focus", p["surface"], on, "", 3 if self.theme.shape.contrast else 2)), ("active", make("off.hover", p["hover"], on)),
                border=0, sticky="w", size=(size + gap, size))
            style.layout(name, [(f"{name[1:]}.padding", {"sticky": "nsew", "children": [
                (f"{kind}.indicator", {"side": "left", "sticky": ""}), (f"{name[1:]}.label", {"side": "left", "sticky": "nsew"})]})])
            for style_name, back in ((name, p["window"]), (f"Surface.{name}", self.ground)):
                style.configure(style_name, background=back, foreground=p["text"], padding=(0, px(4)))
                style.map(style_name, background=[], foreground=[("disabled", p["text_disabled"])])

    def _bars(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        thick = px(8)
        track = self._box("bar.track", 4, p["surface_alt"], middle=24, relief="sunken")
        fill = self._box("bar.fill", 4, self.role("bar", p["accent"]), middle=24)
        self._element("Round.trough", track, border=px(4), size=(thick, thick))
        self._element("Round.pbar", fill, border=px(4), size=(thick, thick))
        for way, sticky in (("Horizontal", "nsw"), ("Vertical", "ews")):
            style.layout(f"{way}.TProgressbar", [("Round.trough", {"sticky": "nsew", "children": [
                ("Round.pbar", {"side": "left" if way == "Horizontal" else "bottom", "sticky": sticky})]})])
        style.configure("TProgressbar", background=p["window"], thickness=thick)

        knob = px(18)
        shade = max(2, px(3))

        def handle(key: str, border: str, width: float) -> tk.PhotoImage:
            if self.classic:  # a small button to drag
                return self._put(f"scale.{key}", paint.box_png(knob, knob, 0, paint.rgb(self.theme.root, p["window"]), None, 1, shade, 0.0, "all",
                                                             "raised", self.theme.shape, self.unit))
            return self._put(f"scale.{key}", paint.box_png(
                knob, knob, knob / 2, paint.rgb(self.theme.root, "#ffffff" if self.theme.appearance == "light" else p["text"]),
                paint.rgb(self.theme.root, border), width * self.theme.scale, shade, 0.25))

        normal = handle("normal", p["accent"], 2)
        self._element("Round.slider", normal, ("disabled", handle("off", p["text_disabled"], 2)), ("pressed", handle("down", p["accent_hover"], 5)),
                      ("focus", handle("focus", p["accent_hover"], 4)), ("active", handle("hover", p["accent_hover"], 3)),
                      border=0, sticky="", size=(normal.width(), normal.height()))
        for way in ("Horizontal", "Vertical"):
            thin = "ew" if way == "Horizontal" else "ns"
            self._put(f"scale.track.{way}", paint.track_png(self.theme.root, px(4), normal.width(), way == "Horizontal", p["border"]))
            self._element(f"{way}.Round.line", self.pictures[f"scale.track.{way}"], border=px(3), sticky=thin,
                          size=(px(6), normal.height()) if way == "Horizontal" else (normal.width(), px(6)))
            style.layout(f"{way}.TScale", [(f"{way}.Round.line", {"sticky": "nsew", "children": [
                ("Round.slider", {"side": "left" if way == "Horizontal" else "top", "sticky": ""})]})])
        style.configure("TScale", background=p["window"])

        wide = px(12)
        resting = self.theme.blend(p["border"], p["text_muted"], 0.25)
        for way in ("Horizontal", "Vertical"):
            flat = way == "Horizontal"

            def thumb(key: str, colour: str, inset: float, flat: bool = flat, way: str = way) -> tk.PhotoImage:
                return self._put(f"thumb.{way}.{key}", paint.thumb_png(self.theme.root, wide, px(28), max(1, px(inset)), flat, colour))

            self._element(f"{way}.Round.thumb", thumb("normal", resting, 3), ("disabled", thumb("off", p["window"], 3)),
                          ("pressed", thumb("down", p["text_muted"], 2)), ("active", thumb("hover", p["text_disabled"], 2)),
                          border=px(6), size=(px(28), wide) if flat else (wide, px(28)))
            style.layout(f"{way}.TScrollbar", [(f"{way}.Scrollbar.trough", {"sticky": "nsew", "children": [
                (f"{way}.Round.thumb", {"expand": True, "sticky": "nsew"})]})])
            if self.classic:
                self._classic_bar(way, px(14))
            style.configure(f"{way}.TScrollbar", troughcolor=p["surface_alt"] if self.classic else p["window"], background=p["window"], bordercolor=p["window"], lightcolor=p["window"],
                            darkcolor=p["window"], borderwidth=0, relief="flat", troughrelief="flat")
            style.map(f"{way}.TScrollbar", background=[])

    def _classic_bar(self, way: str, wide: int) -> None:
        """A scroll bar with an arrow button at each end and a raised thumb as wide as the trough. The names of the parts end in
        what the bindings of ttk look for: ``uparrow``, ``thumb`` and so on."""
        p, root, shape, flat = self.theme.palette(), self.theme.root, self.theme.shape, way == "Horizontal"
        grey, edge = paint.rgb(root, p["window"]), 3 * self.unit + 1
        long = max(2 * edge, self.theme.px(10))  # ttk keeps this much for the thumb, also when that leaves no room for the arrows

        def block(key: str, width: int, height: int, relief: str, fill: Any = grey) -> tk.PhotoImage:
            return self._put(f"classic.{way}.{key}", paint.box_png(width, height, 0, fill, None, 1, 0, 0.0, "all", relief, shape, self.unit, not flat))

        def arrow(key: str, colour: str, forward: bool) -> tk.PhotoImage:
            picture, deep = block(key, wide, wide, "raised"), max(3, round(wide / 4))
            first = (wide - deep) // 2
            for step in range(deep):  # a triangle, one line after the other: it is one pixel wide at its tip
                at = first + (deep - 1 - step if forward else step)
                low, high = (wide - 1) // 2 - step, (wide - 1) // 2 + step + 1
                picture.put(colour, to=(at, low, at + 1, high) if flat else (low, at, high, at + 1))
            return picture

        size = (long, wide) if flat else (wide, long)
        self._element(f"{way}.Classic.thumb", block("thumb", *size, "raised"), border=edge, size=size)
        ends = ("leftarrow", "rightarrow") if flat else ("uparrow", "downarrow")
        for name in ends:
            forward = name == ends[1]
            self._element(f"{way}.Classic.{name}", arrow(name, p["text"], forward), ("disabled", arrow(f"{name}.off", p["text_disabled"], forward)),
                          border=0, sticky="", size=(wide, wide))
        way_of_it = f"{way}.Scrollbar.trough"
        if shape.trough:
            way_of_it = f"{way}.Classic.trough"
            self._element(way_of_it, block("trough", *size, "trough"), border=edge, size=(wide, wide))
        self.style.layout(f"{way}.TScrollbar", [(way_of_it, {"sticky": "nsew", "children": [
            (f"{way}.Classic.{ends[0]}", {"side": "left" if flat else "top", "sticky": ""}),
            (f"{way}.Classic.{ends[1]}", {"side": "right" if flat else "bottom", "sticky": ""}),
            (f"{way}.Classic.thumb", {"expand": True, "sticky": "nsew"})]})])

    def _panels(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        pad = paint.shadow_pad(px(CARD_SHADOW))
        edge = self.theme.blend(p["border"], p["surface"], 0.35)
        self._element("Card.panel", self._box("card", CARD_RADIUS, self.ground, edge, shadow=CARD_SHADOW, middle=96, relief="group"),
                      border=pad + px(CARD_RADIUS), padding=pad)
        self._element("Panel.panel", self._box("panel", CARD_RADIUS, self.ground, p["border"], middle=96, relief="group"), border=px(CARD_RADIUS), padding=1)
        for name, inner in (("Card", pad + px(16)), ("Panel", px(16))):
            style.layout(f"{name}.TFrame", [(f"{name}.panel", {"sticky": "nsew"})])
            style.configure(f"{name}.TFrame", background=p["window"], padding=inner)
        self._element("Group.border", self._box("group", CARD_RADIUS, "", p["border"], middle=96), border=px(CARD_RADIUS), padding=px(6))
        style.layout("TLabelframe", [("Group.border", {"sticky": "nsew"})])
        style.configure("TLabelframe", background=p["window"], padding=px(8))
        style.configure("TLabelframe.Label", background=p["window"], foreground=p["text_muted"], font="TkHeadingFont")
        style.configure("Surface.TFrame", background=self.ground)
        fonts = {"Title": self.theme.font("heading"), "Caption": self.theme.font("caption"), "Muted": "TkDefaultFont", "Surface": "TkDefaultFont"}
        for name, font in fonts.items():
            colour = p["text_muted"] if name in ("Caption", "Muted") else p["text"]
            style.configure(f"{name}.TLabel", background=self.ground, foreground=colour, font=font)
            style.map(f"{name}.TLabel", background=[("disabled", self.ground)])
        style.layout("TSeparator", [("Separator.line", {"sticky": "nsew"})])
        self._put("rule", paint.box_png(16, 16, 0, paint.rgb(self.theme.root, p["border"])))
        self._element("Separator.line", self.pictures["rule"], border=0, size=(max(1, px(1)), max(1, px(1))))

    def _tabs(self) -> None:
        """Text on the window, the selected tab underlined in the accent colour."""
        p, px, style = self.theme.palette(), self.theme.px, self.style
        root = self.theme.root

        def tab(key: str, line: str, thick: float) -> tk.PhotoImage:
            if self.classic:  # a raised tab; the chosen one is told by the colour of its text, in BeOS by its lighter face
                face = paint.rgb(root, p["window"])
                if self.theme.shape.grey and key != "selected":
                    face = paint.tint(face, 1.17)
                return self._put(f"tab.{key}", paint.box_png(48, px(24), px(4), face, None, 1, 0, 0.0, "top", "raised",
                                                             self.theme.shape, self.unit))
            return self._put(f"tab.{key}", paint.underline_png(root, 48, px(24), max(1, px(thick)), line, p["window"]))

        self._element("Line.tab", tab("normal", p["border"], 1), ("selected", tab("selected", p["accent"], 2)),
                      ("active", tab("hover", p["text_disabled"], 2)), border=(px(2), px(4)), size=(px(8), px(12)))
        style.layout("TNotebook", [("Notebook.client", {"sticky": "nsew"})])
        style.layout("TNotebook.Tab", [("Line.tab", {"sticky": "nsew", "children": [
            ("Notebook.padding", {"sticky": "nsew", "children": [("Notebook.label", {"sticky": ""})]})]})])
        style.configure("TNotebook", background=p["window"], borderwidth=0, bordercolor=p["window"], lightcolor=p["window"], darkcolor=p["window"],
                        tabmargins=0)
        style.configure("TNotebook.Tab", background=p["window"], foreground=p["text_muted"], padding=(px(16), px(8)), borderwidth=0, font="TkDefaultFont")
        style.map("TNotebook.Tab", background=[], expand=[], padding=[], lightcolor=[], bordercolor=[],
                  foreground=[("disabled", p["text_disabled"]), ("selected", p["text"] if self.theme.shape.grey else p["accent"]), ("active", p["text"])])

    def _trees(self) -> None:
        p, px, style = self.theme.palette(), self.theme.px, self.style
        row = max(px(32), self._line + px(12))
        style.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])
        style.configure("Treeview", background=p["surface"], fieldbackground=p["surface"], foreground=p["text"], rowheight=row, borderwidth=0)
        chosen, on_chosen = (p["accent"], p["accent_text"]) if self.classic or self.theme.shape.contrast else (p["accent_soft"], p["text"])  # as the drawn lists do
        if self.theme.shape.chosen is not None:
            chosen, on_chosen = self.role("chosen", chosen), p["text"]
        style.map("Treeview", background=[("selected", chosen)], foreground=[("disabled", p["text_disabled"]), ("selected", on_chosen)])
        style.configure("Treeview.Cell", padding=(max(0, px(8) - 4), 0))  # Tk adds 4 pixels: the text stands below its heading
        style.configure("Treeview.Heading", background=p["surface"], foreground=p["text_muted"], font="TkHeadingFont", relief="flat",
                        padding=(px(8), px(7)), borderwidth=0, bordercolor=p["surface"], lightcolor=p["surface"], darkcolor=p["surface"])
        style.map("Treeview.Heading", background=[("active", p["hover"])], foreground=[("active", p["text"])])


def install(theme: Any) -> None:
    """Draw the ttk widgets of ``theme`` anew; called when it is attached and when its appearance changes."""
    skin = getattr(theme, "_skin", None)
    if skin is None:
        skin = theme._skin = Skin(theme)
    skin.install()


__all__ = ["CARD_RADIUS", "CARD_SHADOW", "CONTROL_HEIGHT", "RADIUS", "Skin", "install"]
