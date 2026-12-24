"""LookupCombo (shows a name, holds its id) and ImageBox (shows a picture from a path or a record). Standard library only.

    self.customer = LookupCombo(self, model=self.customers.model, key="id", text="name")
    self.customer.value = 2          # shows "Bob"
    self.customer.value              # 2, the id of the name now shown; None when nothing is chosen

The list comes from any model (a Query, a MemoryTable, a table you filled yourself). Two rows with the
same name are told apart by their id: "John" and "John (7)". When the model reloads the chosen id stays
if its row is still there, and the box empties if it is not; the id is remembered, so the name comes back
if a later list holds it. ``hold_value(id)`` sets an id that need not be in the list yet, and ``reloading``
is true while the box follows its model, which is no choice of the user's. ``strict`` (the default) accepts only names
in the list; ``value`` is None or the id, so the control works with the batch 6 binding and validation
(``bind``, ``validate``) like any other value control.
"""

from __future__ import annotations

import tkinter as tk
from typing import Any

from . import icons as icons
from . import look as look
from . import model as models
from . import pickers as pickers


class LookupCombo(pickers.AutoCombobox):
    def __init__(self, master: tk.Misc, model: Any = None, key: str = "", text: str = "", **options: Any) -> None:
        options.pop("column", None)
        options.pop("items", None)
        options.pop("value", None)
        self._ids: list[Any] = []
        self._by_label: dict[str, Any] = {}
        self._wanted: Any = None
        self.reloading = False
        self.key = key
        self.text_column = text
        super().__init__(master, **options)
        if model is not None:
            self.model = model

    # -- the list ------------------------------------------------------------------------------------------------
    def _model_changed(self, change: models.Change) -> None:
        source = self.model
        keep = self._wanted
        if source is None or not source.columns:
            self._ids = []
            labels: list[str] = []
        else:
            key = models.first_key(source, self.key)
            shown = models.first_key(source, self.text_column) if self.text_column else (
                source.columns[1].key if len(source.columns) > 1 else key
            )
            self._ids = [source.value(index, key) for index in range(source.count())]
            labels = []
            seen: set[str] = set()
            for index, identifier in enumerate(self._ids):
                label = source.text(index, shown)
                if label in seen:
                    label = f"{label} ({identifier})"
                seen.add(label)
                labels.append(label)
        self._by_label = dict(zip(labels, self._ids))
        self.items = labels
        before, self.reloading = self.reloading, True
        try:
            self._set_id(keep, quiet=True)
        finally:
            self.reloading = before

    def _set_id(self, identifier: Any, quiet: bool = False) -> None:
        label = ""
        if identifier is not None:
            for text, found in self._by_label.items():
                if found == identifier or str(found) == str(identifier):
                    label = text
                    break
        before = self.value
        silent = self._silent
        if quiet:
            self._silent += 1
        try:
            self._accept(label, wanted=identifier)
        finally:
            self._silent = silent
        if quiet and before != self.value:
            self._changed()

    def _accept(self, text: str, **wanted: Any) -> None:
        # The id to show: the one given, else (the user chose or emptied the box) the one of the new name.
        if "wanted" in wanted:
            self._wanted = wanted["wanted"]
        elif text != self._value:
            self._wanted = self._by_label.get(text)
        super()._accept(text)

    def hold_value(self, identifier: Any) -> None:
        """Show the name of ``identifier``. An id the list does not have leaves the box empty, without an
        error, and its name appears once the list holds it."""
        self._set_id(None if identifier == "" else identifier)

    # -- the value: an id --------------------------------------------------------------------------------------------
    @property
    def value(self) -> Any:
        return self._by_label.get(self._value)

    @value.setter
    def value(self, identifier: Any) -> None:
        if identifier in ("", None):
            self._set_id(None)
            return
        if self._by_label and not any(str(found) == str(identifier) for found in self._ids):
            raise ValueError(f"{identifier!r} is not in the list")
        self._set_id(identifier)

    @property
    def label(self) -> str:
        """The name shown."""
        return self._value

    def _canonical(self, text: str) -> str | None:
        return super()._canonical(text)


COLOUR_OPTIONS = {"background": "background", "bg": "background", "foreground": "foreground", "fg": "foreground"}


class _BoxIcon(icons.Icon):
    """The icon of an empty ``ImageBox``: a theme or colour change must not draw it over a picture."""

    def refresh(self) -> None:
        if self.widget._image is None and self.widget._source is None:  # type: ignore[attr-defined]
            super().refresh()


class ImageBox(tk.Label):
    """A picture shown from a file path (``value``), scaled down to fit ``max_width`` by ``max_height``.
    PNG, GIF and PPM load with tkinter alone; JPEG and WebP need Pillow. A path that cannot be read
    shows ``missing_text`` (or the reason, such as the Pillow message).

    ``fit`` (none, stretch, contain, cover, centre, tile) draws the picture into the box the layout gives
    the control and again whenever that box changes; empty keeps the older scale-down behaviour. ``icon``
    (a name from ``icons``) is shown at ``icon_size`` in ``icon_color`` (the foreground when empty)
    while there is no picture. The background and foreground come from the theme unless you set them."""

    def __init__(self, master: tk.Misc, value: str = "", max_width: int = 160, max_height: int = 160,
                 missing_text: str = "(no image)", base_dir: str = "", fit: str = "", icon: str = "",
                 icon_size: int = 24, icon_color: str = "", **options: Any) -> None:
        super().__init__(master, **options)
        self._own_colours = {COLOUR_OPTIONS[name] for name in options if name in COLOUR_OPTIONS}
        if max_width < 1 or max_height < 1:
            raise ValueError("max_width and max_height must be at least 1")
        if fit not in {"", "none", "stretch", "contain", "cover", "centre", "tile"}:
            raise ValueError(f"unknown fit {fit!r}: choose none, stretch, contain, cover, centre or tile")
        self.max_width, self.max_height = max_width, max_height
        self.missing_text = missing_text
        self.base_dir = base_dir
        self.fit = fit
        self.icon, self.icon_size, self.icon_color = icon, icon_size, icon_color
        self._image: tk.PhotoImage | None = None
        self._source: Any = None
        self._drawn_box: tuple[int, int] = (0, 0)
        self._path = ""
        self._watchers: list[Any] = []
        self.on_change: Any = None
        self.error = ""
        self._render_job: str | None = None
        self._enabled = True
        if fit:
            self.bind("<Configure>", self._resized, add="+")
        look.follow(self, self._show)
        self.value = value

    def configure(self, cnf: Any = None, **options: Any) -> Any:  # type: ignore[override]
        if isinstance(cnf, str):
            return super().configure(cnf)
        options = {**(cnf or {}), **options}
        if not options:
            return super().configure()
        result = super().configure(**options)
        themed = look.colours(self).values()  # the theme repaints widgets through configure too: that is no choice
        self._own_colours |= {
            COLOUR_OPTIONS[name] for name, colour in options.items() if name in COLOUR_OPTIONS and colour not in themed
        }
        if "state" in options:
            self._enabled = str(options["state"]) != "disabled"
            self._show()
        return result

    config = configure  # type: ignore[assignment]

    def _paint(self, foreground: str, **options: Any) -> None:
        """Set ``options`` and the theme's colours, except a colour that was chosen for this control."""
        theme = look.theme_of(self)
        chosen = self._own_colours | set(theme._bound.get(self, ()) if theme is not None else ())
        palette = look.colours(self)
        colours = {"background": palette["surface" if self._enabled else "surface_alt"], "foreground": foreground}
        options.update({name: colour for name, colour in colours.items() if name not in chosen})
        super().configure(**options)

    def watch(self, callback: Any) -> None:
        if callback not in self._watchers:
            self._watchers.append(callback)

    def unwatch(self, callback: Any) -> None:
        if callback in self._watchers:
            self._watchers.remove(callback)

    @property
    def value(self) -> str:
        return self._path

    @value.setter
    def value(self, path: Any) -> None:
        text = "" if path is None else str(path)
        self._path, self.error, self._image, self._source = text, "", None, None
        if text and (self.fit or self._needs_pillow(text) or self._scale() != 1.0):
            self._open(text)
        elif text:
            self._open_native(text)
        self._show()
        for callback in list(self._watchers):
            callback()
        if self.on_change is not None:
            self.on_change(self._path)

    # -- loading -----------------------------------------------------------------------

    def _full_path(self, text: str) -> str:
        import os

        return text if os.path.isabs(text) or not self.base_dir else os.path.join(self.base_dir, text)

    @staticmethod
    def _imaging() -> Any:
        from . import imaging as imaging
        return imaging

    def _needs_pillow(self, text: str) -> bool:
        return text.lower().endswith((".jpg", ".jpeg", ".jpe", ".webp"))

    def _open_native(self, text: str) -> None:
        try:
            picture = tk.PhotoImage(master=self, file=self._full_path(text))
            factor = max(1, -(-picture.width() // self.max_width), -(-picture.height() // self.max_height))
            self._image = picture.subsample(factor) if factor > 1 else picture
        except tk.TclError as error:
            self.error = str(error)

    def _open(self, text: str) -> None:
        imaging = self._imaging()
        try:
            self._source = imaging.open_picture(self, self._full_path(text))
        except imaging.ImagingError as error:
            self.error = imaging.describe_failure(error)

    def _scale(self) -> float:
        from . import theme as theme_api
        theme = theme_api.get(self)
        return float(getattr(theme, "scale", 1.0)) if theme is not None else 1.0

    # -- drawing -----------------------------------------------------------------------

    def _resized(self, event: Any) -> None:
        box = (event.width, event.height)
        if self._source is not None and box != self._drawn_box and self._render_job is None:
            self._render_job = look.later(self, self._render_now)

    def _render_now(self) -> None:
        self._render_job = None
        if self._source is not None:
            self._show()

    def _show(self) -> None:
        if self._source is not None:
            width, height = self.winfo_width(), self.winfo_height()
            if self.fit:
                if width < 2 or height < 2:
                    self._drawn_box = (0, 0)
                    return  # drawn when the layout gives the box a size
                self._drawn_box = (width, height)
                self._image = self._source.render(self.fit, width, height, self._scale())
                super().configure(image=self._image, text="", width=1, height=1, compound="center")
                return
            scale = self._scale()  # a scaled app draws the picture, and its size limit, at the window scale
            factor = min(1.0, self.max_width / self._source.width, self.max_height / self._source.height) * scale
            box = (max(1, round(self._source.width * factor)), max(1, round(self._source.height * factor)))
            self._image = self._source.render("stretch", box[0], box[1], 1.0, at_most=True)
        palette = look.colours(self)
        if self._image is not None:
            self._paint(palette["text"], image=self._image, text="", width=0, height=0)
            return
        if self.icon:
            self._show_icon()
            return
        reason = self.error if (self.fit or "Pillow" in self.error) else ""
        muted = palette["text_muted" if self._enabled else "text_disabled"]
        self._paint(muted, image="", text=reason or self.missing_text, width=0, height=0)

    def _show_icon(self) -> None:
        if getattr(self, "_tkrad_icon", None) is None:
            self._tkrad_icon = _BoxIcon(self, self.icon, size=self.icon_size, colour=self.icon_color)
        super().configure(image="", text="", width=0, height=0)  # the picture it showed is already deleted
        self._tkrad_icon.refresh()

    @property
    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self.configure(state="normal" if enabled else "disabled")


__all__ = ["ImageBox", "LookupCombo"]
