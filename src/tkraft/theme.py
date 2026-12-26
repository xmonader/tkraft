"""Look, dark mode, tokens and high-DPI support for TKraft applications (standard library only).

Generated projects copy this file next to the forms when the project theme is switched on. The
IDE imports it too, for the built-in token defaults and for validating token values.

A form attaches the theme once::

    self.theme = theme.attach(self, app_theme.CONFIG)

and user code switches it at run time::

    self.theme.set_mode("dark")      # "light", "dark" or "system"
    self.theme.set_contrast("high")  # "normal" or "high", on either ground

Windows DPI awareness has to be set before the first Tk root exists, so generated form
modules call :func:`enable_dpi_awareness` when they are imported.
"""

from __future__ import annotations

import math
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
import weakref
from collections.abc import Callable
from fractions import Fraction
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from . import paint, skin

MODES = ("light", "dark", "system")
APPEARANCES = ("light", "dark")
CONTRASTS = ("normal", "high")
REFERENCE_PREFIX = "@"
HEX_COLOR = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")
POLL_MS = 3000
COLLECT_MS = 50  # how often the main thread looks for the detector's answer

LIGHT = {
    "window": "#f6f7f9",
    "surface": "#ffffff",
    "surface_alt": "#eceef2",
    "hover": "#f3f4f7",
    "text": "#161b26",
    "text_muted": "#5a6374",
    "text_disabled": "#9aa2b1",
    "border": "#d8dce4",
    "accent": "#2563eb",
    "accent_hover": "#1d4fd0",
    "accent_soft": "#e5edfd",
    "accent_text": "#ffffff",
    "danger": "#c62828",
    "success": "#1b7f3b",
    "warning": "#a15c00",
}
DARK = {
    "window": "#111318",
    "surface": "#1a1d24",
    "surface_alt": "#272b34",
    "hover": "#22262e",
    "text": "#e8ebf1",
    "text_muted": "#a0a8b8",
    "text_disabled": "#646c7c",
    "border": "#343a46",
    "accent": "#4f8cff",
    "accent_hover": "#73a4ff",
    "accent_soft": "#1d2c4b",
    "accent_text": "#071226",  # white is too faint on this blue: 3.2 to 1
    "danger": "#ff6b6b",
    "success": "#4cc57a",
    "warning": "#f0b429",
}
# The desktops of the 1990s: grey to stand on, white to type in. They have one appearance, so light and dark are the same.
WIN95 = {
    "window": "#c0c0c0",
    "surface": "#ffffff",
    "surface_alt": "#dfdfdf",
    "hover": "#c0c0c0",  # nothing lights up under the pointer
    "text": "#000000",
    "text_muted": "#404040",
    "text_disabled": "#808080",
    "border": "#808080",
    "accent": "#000080",
    "accent_hover": "#000080",
    "accent_soft": "#dfdfdf",
    "accent_text": "#ffffff",
    "danger": "#a00000",
    "success": "#005200",
    "warning": "#5e4600",
}
# Haiku's default colours (InterfaceDefs.cpp): the panel grey of 216, the document white, the grey of a chosen row, the
# dark blue of a mark, the yellow of a window's tab. A chosen row is grey with black text; see ``paint.BEOS`` for the rest.
BEOS = {
    "window": "#d8d8d8",
    "surface": "#ffffff",
    "surface_alt": "#bebebe",
    "hover": "#e8e8e8",
    "text": "#000000",
    "text_muted": "#505050",
    "text_disabled": "#808080",
    "border": "#acacac",
    "accent": "#1b528c",
    "accent_hover": "#3366bb",
    "accent_soft": "#ffcb00",
    "accent_text": "#ffffff",
    "danger": "#b01818",
    "success": "#125c22",
    "warning": "#7a5200",
}
# High contrast in the modern style: black or white grounds, lines and text, and colours that read on them at 7 to 1.
HIGH_LIGHT = {
    "window": "#f5f5f5",
    "surface": "#ffffff",
    "surface_alt": "#e4e4e4",
    "hover": "#d6d6d6",
    "text": "#000000",
    "text_muted": "#262626",
    "text_disabled": "#555555",
    "border": "#000000",
    "accent": "#002d9c",
    "accent_hover": "#001d66",
    "accent_soft": "#cddcff",
    "accent_text": "#ffffff",
    "danger": "#800000",
    "success": "#004716",
    "warning": "#5c3700",
}
HIGH_DARK = {
    "window": "#000000",
    "surface": "#0d0d0d",
    "surface_alt": "#1f1f1f",
    "hover": "#333333",
    "text": "#ffffff",
    "text_muted": "#e6e6e6",
    "text_disabled": "#9e9e9e",
    "border": "#ffffff",
    "accent": "#9cc9ff",
    "accent_hover": "#cfe4ff",
    "accent_soft": "#0f2f5c",
    "accent_text": "#000000",
    "danger": "#ffb3b3",
    "success": "#6ee79a",
    "warning": "#ffc53d",
}
HIGH_COLORS = {"light": HIGH_LIGHT, "dark": HIGH_DARK}
ROLE_COLOURS = ("accent", "danger", "success", "warning")  # what a program may still choose in high contrast
TEXT_RATIO = 7.0
STYLES = ("modern", "win95", "beos")
STYLE_COLORS = {"win95": WIN95, "beos": BEOS}
BUILTIN_COLORS = {name: {"light": LIGHT[name], "dark": DARK[name]} for name in LIGHT}
BUILTIN_FONTS: dict[str, dict[str, Any]] = {
    "body": {"family": "", "size": 10, "weight": "normal", "italic": False},
    "heading": {"family": "", "size": 14, "weight": "bold", "italic": False},
    "caption": {"family": "", "size": 9, "weight": "normal", "italic": False},
    "mono": {"family": "", "size": 10, "weight": "normal", "italic": False},
}
BUILTIN_SPACING = {"xs": 4, "sm": 8, "md": 12, "lg": 20, "xl": 32}
FONT_WEIGHTS = ("normal", "bold")
UI_FAMILIES = {
    "win32": ("Segoe UI",),
    "darwin": ("SF Pro Text", ".AppleSystemUIFont", "Helvetica Neue"),
}
LINUX_UI_FAMILIES = ("Inter", "Noto Sans", "Cantarell", "Ubuntu", "DejaVu Sans")

# Classic Tk widgets, by Tk class: option -> colour token. These are the options the theme owns.
COLOR_RULES: dict[str, tuple[tuple[str, str], ...]] = {
    "Tk": (("background", "window"),),
    "Toplevel": (("background", "window"),),
    "Frame": (("background", "window"),),
    "Labelframe": (("background", "window"), ("foreground", "text")),
    "Label": (("background", "window"), ("foreground", "text"),
              ("disabledforeground", "text_disabled")),
    "Button": (
        ("background", "surface_alt"), ("foreground", "text"),
        ("activebackground", "border"), ("activeforeground", "text"),
        ("disabledforeground", "text_disabled"),
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Menubutton": (
        ("background", "surface_alt"), ("foreground", "text"),
        ("activebackground", "border"), ("activeforeground", "text"),
        ("disabledforeground", "text_disabled"),
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Checkbutton": (
        ("background", "window"), ("foreground", "text"), ("selectcolor", "surface"),
        ("activebackground", "window"), ("activeforeground", "text"),
        ("disabledforeground", "text_disabled"),
    ),
    "Radiobutton": (
        ("background", "window"), ("foreground", "text"), ("selectcolor", "surface"),
        ("activebackground", "window"), ("activeforeground", "text"),
        ("disabledforeground", "text_disabled"),
    ),
    "Entry": (
        ("background", "surface"), ("foreground", "text"), ("insertbackground", "text"),
        ("selectbackground", "accent"), ("selectforeground", "accent_text"),
        ("disabledbackground", "surface_alt"), ("readonlybackground", "surface_alt"),
        ("disabledforeground", "text_disabled"),
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Spinbox": (
        ("background", "surface"), ("foreground", "text"), ("insertbackground", "text"),
        ("selectbackground", "accent"), ("selectforeground", "accent_text"),
        ("disabledbackground", "surface_alt"), ("readonlybackground", "surface_alt"),
        ("disabledforeground", "text_disabled"), ("buttonbackground", "surface_alt"),
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Text": (
        ("background", "surface"), ("foreground", "text"), ("insertbackground", "text"),
        ("selectbackground", "accent"), ("selectforeground", "accent_text"),
        ("inactiveselectbackground", "accent"),  # or a match found from another window is white on Tk's light grey
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Listbox": (
        ("background", "surface"), ("foreground", "text"),
        ("selectbackground", "accent"), ("selectforeground", "accent_text"),
        ("disabledforeground", "text_disabled"),
        ("highlightbackground", "border"), ("highlightcolor", "accent"),
    ),
    "Canvas": (
        ("background", "surface"), ("highlightbackground", "border"),
        ("highlightcolor", "accent"), ("selectbackground", "accent"),
        ("selectforeground", "accent_text"),
    ),
    "Scale": (
        ("background", "window"), ("foreground", "text"), ("troughcolor", "border"),
        ("activebackground", "accent"), ("highlightbackground", "window"),
    ),
    "Menu": (
        ("background", "surface"), ("foreground", "text"),
        ("activebackground", "accent"), ("activeforeground", "accent_text"),
        ("disabledforeground", "text_disabled"), ("selectcolor", "accent"),
    ),
}
# Sizes the theme sets once, in design pixels (scaled by the DPI factor).
STATIC_RULES: dict[str, tuple[tuple[str, int | str], ...]] = {
    "Button": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Menubutton": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Entry": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Spinbox": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Text": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Listbox": (("relief", "flat"), ("borderwidth", 0), ("highlightthickness", 1)),
    "Checkbutton": (("highlightthickness", 0),),
    "Radiobutton": (("highlightthickness", 0),),
    "Scale": (
        ("relief", "flat"), ("sliderrelief", "flat"), ("borderwidth", 0),
        ("highlightthickness", 0), ("sliderlength", 28), ("width", 14),
    ),
    "Menu": (("relief", "flat"), ("borderwidth", 0)),
}
SCALED_STATIC = {"borderwidth", "highlightthickness", "sliderlength", "width"}


def _database_name(option: str) -> str:
    """The option-database spelling of a widget option (``selectbackground`` -> ``selectBackground``)."""
    if option == "inactiveselectbackground":
        return "inactiveSelectBackground"  # two capitals: the rule below finds one
    return re.sub(
        r"(?<=.)(background|foreground|color|thickness|width|length|relief)$",
        lambda match: match.group(1).capitalize(),
        option,
    )


def ring(widget: tk.Misc, colour: str) -> bool:
    """Swap a 3D relief for a flat ring of ``colour``; False when there is no border to draw."""
    relief = str(widget.cget("relief"))
    width = int(float(str(widget.cget("borderwidth"))))
    if relief == "flat" or width <= 0:
        return False
    widget.configure(
        relief="flat", borderwidth=0, highlightthickness=width,
        highlightbackground=colour, highlightcolor=colour,
    )
    return True


def hold_font(root: tk.Misc, font: Any) -> None:
    """Keep ``font`` open. Tk closes a font that no widget uses, and measuring text then opens it again on
    every call, which takes about 50 ms. A hidden canvas with one text item per font uses them all."""
    root = root._root()
    holder = root.__dict__.get("_tkrad_fonts")
    if holder is None:
        holder = root.__dict__["_tkrad_fonts"] = tk.Canvas(root, width=1, height=1)
    if not holder.find_withtag(f"font-{font}"):
        holder.create_text(0, 0, text="x", font=font, tags=(f"font-{font}",))


class ThemeError(ValueError):
    """A theme configuration or token is invalid."""


def is_reference(value: object) -> bool:
    """Whether a property value is a token reference such as ``@accent``."""
    return isinstance(value, str) and value.startswith(REFERENCE_PREFIX) and len(value) > 1


def reference_name(value: str) -> str:
    return value[len(REFERENCE_PREFIX):]


def _mix(first: str, second: str, amount: float) -> str:
    """``#rrggbb`` colours mixed: 0 is all first, 1 is all second."""
    pairs = ((int(first[i:i + 2], 16), int(second[i:i + 2], 16)) for i in (1, 3, 5))
    return "#{:02x}{:02x}{:02x}".format(*(round(a + (b - a) * amount) for a, b in pairs))


def readable(colour: str, grounds: list[str], ratio: float = TEXT_RATIO) -> str:
    """``colour`` (``#rrggbb``), darkened or lightened just enough to reach ``ratio`` to 1 on every one of ``grounds``.
    Where not even black or white reaches it, the one of the two that comes nearest."""
    def worst(ink: str) -> float:
        return min(contrast_ratio(ink, ground) for ground in grounds)

    towards = max(("#000000", "#ffffff"), key=worst)
    for step in range(20):
        shifted = _mix(colour, towards, step / 20) if step else colour
        if worst(shifted) >= ratio:
            return shifted
    return towards


def _high_tokens(colors: dict[str, dict[str, str]], given: dict[str, Any], resolve: Callable[[str], str]) -> dict[str, dict[str, str]]:
    """The high-contrast colours of a program that configured ``colors``. Grounds, text and lines are the built-in ones.
    Its accent, danger, success and warning are kept, shifted until they read. Tokens of its own stay as they are."""
    made = {name: {way: HIGH_COLORS[way][name] for way in APPEARANCES} for name in HIGH_LIGHT}
    for name, pair in colors.items():
        if name not in made:
            made[name] = pair
    for way in APPEARANCES:
        base = HIGH_COLORS[way]
        grounds = [base[name] for name in ("window", "surface", "surface_alt", "hover")]
        chosen = {name: resolve(colors[name][way]) for name in ROLE_COLOURS if name in given and way in colors[name]}
        if "accent" in chosen:
            soft = _mix(base["surface"], chosen["accent"], 0.2)
            accent = readable(chosen["accent"], [*grounds, soft])
            ink = max(("#000000", "#ffffff"), key=lambda colour: contrast_ratio(colour, accent))
            made["accent_soft"][way] = soft
            made["accent"][way] = accent
            made["accent_text"][way] = ink
            made["accent_hover"][way] = readable(_mix(accent, base["text"], 0.3), [ink])
        for name in ROLE_COLOURS[1:]:
            made[name][way] = readable(chosen.get(name, base[name]), [*grounds, made["accent_soft"][way]])
    return made


def _hex_only(colour: str) -> str:
    if not HEX_COLOR.match(colour):
        raise ThemeError(f"High contrast needs a colour like #2563eb here, not {colour!r}")
    return colour if len(colour) == 7 else "#" + "".join(character * 2 for character in colour[1:])


def merged_tokens(config: dict[str, Any] | None, resolve: Callable[[str], str] = _hex_only) -> dict[str, dict[str, Any]]:
    """Built-in tokens with the project's overrides and additions applied.

    Returns ``{"colors": ..., "fonts": ..., "spacing": ...}``; colours map to
    ``{"light": ..., "dark": ...}``. With ``contrast`` set to ``high`` (modern style only) they are the high-contrast ones;
    ``resolve`` then turns a configured colour into ``#rrggbb``, which it must be when none is given.
    """
    config = config or {}
    classic = STYLE_COLORS.get(config.get("style", "modern"))
    colors = {name: dict(pair) if classic is None else {"light": classic[name], "dark": classic[name]} for name, pair in BUILTIN_COLORS.items()}
    for name, pair in config.get("colors", {}).items():
        merged = {**colors.get(name, {}), **pair}
        for given, other in (APPEARANCES, APPEARANCES[::-1]):
            if given in merged:
                merged.setdefault(other, merged[given])  # a token with one colour has it in both appearances
        colors[name] = merged
    if classic is None and config.get("contrast") == "high":
        colors = _high_tokens(colors, config.get("colors", {}), resolve)
    fonts = {name: dict(spec) for name, spec in BUILTIN_FONTS.items()}
    for name, spec in config.get("fonts", {}).items():
        fonts[name] = {**fonts.get(name, BUILTIN_FONTS["body"]), **spec}
    spacing = {**BUILTIN_SPACING, **config.get("spacing", {})}
    return {"colors": colors, "fonts": fonts, "spacing": spacing}


def contrast_ratio(first: str, second: str) -> float:
    """WCAG contrast ratio of two ``#rrggbb`` colours (1 to 21)."""

    def luminance(color: str) -> float:
        digits = color.lstrip("#")
        if len(digits) == 3:
            digits = "".join(character * 2 for character in digits)
        channels = [int(digits[index:index + 2], 16) / 255 for index in (0, 2, 4)]
        linear = [
            value / 12.92 if value <= 0.03928 else ((value + 0.055) / 1.055) ** 2.4
            for value in channels
        ]
        return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]

    lighter, darker = sorted((luminance(first), luminance(second)), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


# ---- Windows DPI awareness -------------------------------------------------------------


def enable_dpi_awareness(platform: str | None = None, windll: Any = None) -> bool:
    """Make the process DPI aware on Windows; do nothing elsewhere.

    Must run before the first Tk root is created, or Windows keeps bitmap-scaling the window.
    ``platform`` and ``windll`` exist so the branches can be tested off Windows. Returns whether
    awareness is now set.
    """
    if (sys.platform if platform is None else platform) != "win32":
        return False
    if windll is None:
        import ctypes

        windll = getattr(ctypes, "windll", None)
        if windll is None:
            return False
    try:
        windll.shcore.SetProcessDpiAwareness(1)  # system DPI aware: what Tk 8.6 supports
        return True
    except OSError:
        # E_ACCESSDENIED: awareness was already set (manifest or an earlier call), which is fine.
        return True
    except AttributeError:
        pass  # Windows 7 and older: no shcore.dll function, use the older call
    try:
        return bool(windll.user32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


def _xft_dpi(display: str = "") -> float | None:
    """The X server's Xft.dpi resource, which desktop environments set for HiDPI screens."""
    try:
        result = subprocess.run(
            ["xrdb", *(["-display", display] if display else []), "-query"], capture_output=True, text=True, timeout=2, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"^Xft\.dpi:\s*([0-9.]+)", result.stdout, re.MULTILINE)
    return float(match.group(1)) if match else None


def detect_scale(root: tk.Misc) -> float:
    """The DPI scale factor: 1.0 is 96 dpi, 2.0 is 192 dpi.

    ``TKRAFT_SCALE`` overrides everything (useful for testing and for users who want a size).
    ``TKRAD_SCALE`` is still accepted.
    """
    override = os.environ.get("TKRAFT_SCALE", "").strip() or os.environ.get("TKRAD_SCALE", "").strip()
    if override:
        try:
            value = float(override)
        except ValueError as error:
            raise ThemeError(f"TKRAFT_SCALE must be a number, not {override!r}") from error
        if not 0.5 <= value <= 4:
            raise ThemeError(f"TKRAFT_SCALE must be between 0.5 and 4, not {override!r}")
        return value
    if sys.platform == "win32":
        value = root.winfo_fpixels("1i") / 96
    elif sys.platform == "darwin":
        return 1.0  # Tk on macOS works in points; the system scales them
    else:
        dpi = _xft_dpi(str(root.winfo_screen()))
        gdk = os.environ.get("GDK_SCALE", "").strip()
        if dpi:
            value = dpi / 96
        elif gdk.isdigit():
            value = float(gdk)
        else:
            # No desktop setting: use what the X server reports (Tk's own idea of the screen's
            # dpi, which is 96 on most setups and 192 on a display started with -dpi 192).
            # Never below 1.0, so a server that reports a low dpi does not shrink the app, and
            # in quarter steps, because a small screen's size in millimetres is only rounded
            # (a 640 pixel wide Xvfb reports 99 dpi, which must not scale a window by 4 percent).
            value = max(1.0, round(root.winfo_fpixels("1i") / 96 * 4) / 4)
    return min(4.0, max(0.5, round(value, 2)))


def scaled(value: float, scale: float) -> int:
    """``value`` design pixels at ``scale``, rounded half away from zero."""
    scaled_value = value * scale
    return int(scaled_value + 0.5) if scaled_value >= 0 else -int(-scaled_value + 0.5)


def scale_image(image: tk.PhotoImage, scale: float) -> tk.PhotoImage:
    """A copy of ``image`` enlarged by ``scale`` (Tk can only zoom and subsample by integers)."""
    ratio = Fraction(scale).limit_denominator(4)
    if ratio == 1:
        return image
    result = image.zoom(ratio.numerator) if ratio.numerator > 1 else image
    if ratio.denominator > 1:
        result = result.subsample(ratio.denominator)
    return result


# ---- System appearance -----------------------------------------------------------------


def _run(command: list[str]) -> str:
    try:
        result = subprocess.run(
            command, capture_output=True, text=True, timeout=2, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout if result.returncode == 0 else ""


def detect_system_mode() -> str:
    """``"dark"`` when the operating system prefers dark apps, otherwise ``"light"``."""
    if sys.platform == "win32":
        import winreg

        try:
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                return "light" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] else "dark"
        except OSError:
            return "light"  # key missing on old Windows versions: they have no dark mode
    if sys.platform == "darwin":
        return "dark" if "dark" in _run(["defaults", "read", "-g", "AppleInterfaceStyle"]).lower() else "light"
    if "dark" in os.environ.get("GTK_THEME", "").lower():
        return "dark"
    scheme = _run(["gsettings", "get", "org.gnome.desktop.interface", "color-scheme"]).lower()
    if scheme:
        return "dark" if "dark" in scheme else "light"
    return "dark" if "dark" in _run(
        ["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"]
    ).lower() else "light"


def _set_titlebar_dark(window: tk.Misc, dark: bool) -> bool:
    """Ask Windows 10/11 for a dark title bar. Not run off Windows; returns whether it was set."""
    if sys.platform != "win32":
        return False
    import ctypes

    try:
        window.update_idletasks()
        handle = ctypes.windll.user32.GetParent(window.winfo_id())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, and its pre-20H1 number
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                handle, attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                return True
    except (AttributeError, OSError):
        return False
    return False


# ---- Check and radio indicators (X11) -----------------------------------------------------


def _distance_to_segments(x: float, y: float, points: list[tuple[float, float]]) -> float:
    best = float("inf")
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        best = min(best, math.hypot(x - (x1 + t * dx), y - (y1 + t * dy)))
    return best


def indicator_pixels(
    size: int, shape: str, checked: bool, palette: dict[str, str]
) -> list[list[str]]:
    """Rows of ``#rrggbb`` colours (``""`` is transparent) for a check box or a radio button."""
    border_width = max(1.0, size / 14)
    accent, surface = palette["accent"], palette["surface"]
    outline = accent if checked else palette["border"]
    fill = accent if checked and shape == "check" else surface
    mark = [(0.24 * size, 0.54 * size), (0.43 * size, 0.72 * size), (0.76 * size, 0.30 * size)]
    rows: list[list[str]] = []
    for row in range(size):
        pixels: list[str] = []
        for column in range(size):
            x, y = column + 0.5, row + 0.5
            if shape == "radio":
                edge = math.hypot(x - size / 2, y - size / 2) - (size / 2 - 0.5)
            else:
                radius = size * 0.22
                inner = size / 2 - radius
                edge = math.hypot(max(abs(x - size / 2) - inner, 0), max(abs(y - size / 2) - inner, 0)) - radius
            if edge > 0.5:
                pixels.append("")
            elif edge > -border_width:
                pixels.append(outline)
            elif shape == "check" and checked and _distance_to_segments(x, y, mark) < size * 0.07:
                pixels.append(palette["accent_text"])
            elif shape == "radio" and checked and math.hypot(x - size / 2, y - size / 2) < size * 0.2:
                pixels.append(accent)
            else:
                pixels.append(fill)
        rows.append(pixels)
    return rows


# ---- The theme -------------------------------------------------------------------------


def _same_color(widget: tk.Misc, first: str, second: str) -> bool:
    if first == second:
        return True
    try:
        return widget.winfo_rgb(first) == widget.winfo_rgb(second)
    except tk.TclError:
        return False  # not a colour (an empty option): compared as text above


class Theme:
    """The theme of one Tk application: palette, fonts, DPI scale and live repainting."""

    def __init__(
        self,
        root: tk.Tk,
        config: dict[str, Any] | None = None,
        detector: Callable[[], str] = detect_system_mode,
    ) -> None:
        config = config or {}
        mode = config.get("mode", "system")
        if mode not in MODES:
            raise ThemeError(f"Theme mode must be one of {', '.join(MODES)}, not {mode!r}")
        self._config = dict(config)
        self.root = root
        self._contrast = self._check_contrast(config.get("contrast", "normal"))
        self.shape = self._shape_for(self._check_style(config.get("style", "modern")))
        root.__dict__["_tkrad_shape"] = self.shape  # paint reads it for every box
        tokens = merged_tokens(config, self._resolve_colour)
        self.colors: dict[str, dict[str, str]] = tokens["colors"]
        self.font_specs: dict[str, dict[str, Any]] = tokens["fonts"]
        self.spacing: dict[str, int] = tokens["spacing"]
        self.scale = detect_scale(root) if config.get("dpi", True) else 1.0
        self._detector = detector
        self._mode = mode
        self._listeners: list[Callable[[str], None]] = []
        self._bound: weakref.WeakKeyDictionary[tk.Misc, dict[str, str]] = (
            weakref.WeakKeyDictionary()
        )
        self._fonts: dict[str, tkfont.Font] = {}
        self._kept: weakref.WeakKeyDictionary[tk.Misc, set[str]] = weakref.WeakKeyDictionary()
        self._indicators: weakref.WeakKeyDictionary[tk.Misc, str] = weakref.WeakKeyDictionary()
        self._indicator_images: dict[str, tk.PhotoImage] = {}
        self._poll_job: str | None = None
        self._collect_job: str | None = None
        self._worker: threading.Thread | None = None
        self._answers: queue.Queue[tuple[int, str, BaseException | None]] = queue.Queue()
        self._generation = 0  # bumped when an answer in flight must be ignored
        self.appearance = self._resolve(mode)
        self._apply_scaling()
        self._families: dict[str, str] = {}
        self._setup_fonts()
        self._setup_ttk()
        self._setup_options()
        self._style_tree(None)
        self._schedule_poll()
        root.bind("<Destroy>", self._on_root_destroy, add="+")

    # -- modes ---------------------------------------------------------------------------

    @property
    def mode(self) -> str:
        """The chosen mode: ``light``, ``dark`` or ``system``."""
        return self._mode

    @staticmethod
    def _check_style(style: Any) -> str:
        if style not in STYLES:
            raise ThemeError(f"Theme style must be one of {', '.join(STYLES)}, not {style!r}")
        return str(style)

    @property
    def style(self) -> str:
        """The look of the shapes and the colours that go with it: ``modern``, ``win95`` or ``beos``."""
        return self.shape.name

    @staticmethod
    def _check_contrast(contrast: Any) -> str:
        if contrast not in CONTRASTS:
            raise ThemeError(f"Theme contrast must be one of {', '.join(CONTRASTS)}, not {contrast!r}")
        return str(contrast)

    @property
    def contrast(self) -> str:
        """The chosen contrast: ``normal`` or ``high``. Like the mode it rests while a classic style is shown."""
        return self._contrast

    def set_contrast(self, contrast: str) -> None:
        """Switch to ``normal`` or ``high`` contrast and repaint every open window. The mode says on which ground,
        light or dark. In ``win95`` and ``beos`` the choice is kept and counts again in the modern style."""
        if self._check_contrast(contrast) == self._contrast:
            return
        previous, lines = self.palette(), self._focus_line()
        config = {**self._config, "contrast": contrast}
        classic = self.shape.classic
        colors = self.colors if classic else merged_tokens(config, self._resolve_colour)["colors"]  # a bad colour raises here
        self._config, self._contrast = config, contrast
        if not classic:
            self.shape = self.root.__dict__["_tkrad_shape"] = self._shape_for(self.style)
            self.colors = colors
            self._repaint(previous, lines)

    def _shape_for(self, style: str) -> paint.Shape:
        return paint.HIGH_CONTRAST if style == "modern" and self._contrast == "high" else paint.SHAPES[style]

    def _resolve_colour(self, colour: str) -> str:
        try:
            return "#{:02x}{:02x}{:02x}".format(*(part >> 8 for part in self.root.winfo_rgb(colour)))
        except tk.TclError as error:
            raise ThemeError(f"Theme colour {colour!r} is not a colour") from error

    def _focus_line(self) -> int:
        """The thickness of the focus line of a classic Tk widget."""
        return self.px(3 if self.shape.contrast else 1)

    def set_style(self, style: str) -> None:
        """Switch to another style and repaint every open window. ``win95`` and ``beos`` have one appearance:
        the mode is kept and counts again in the modern style."""
        if self._check_style(style) == self.style:
            return
        previous, lines = self.palette(), self._focus_line()
        config = {**self._config, "style": style}
        colors = merged_tokens(config, self._resolve_colour)["colors"]  # a bad colour raises here, with nothing changed
        self._config, self.colors = config, colors
        self.shape = self.root.__dict__["_tkrad_shape"] = self._shape_for(style)
        self._cancel_poll()
        self.appearance = self._resolve(self._mode)
        self._repaint(previous, lines)
        self._schedule_poll()

    def _resolve(self, mode: str) -> str:
        if self.shape.classic:
            return "light"
        if mode == "system":
            detected = self._detector()
            return detected if detected in APPEARANCES else "light"
        return mode

    def set_mode(self, mode: str) -> None:
        """Switch to ``light``, ``dark`` or ``system`` and repaint every open window."""
        if mode not in MODES:
            raise ThemeError(f"Theme mode must be one of {', '.join(MODES)}, not {mode!r}")
        appearance = self._resolve(mode)  # asks the system: a detector that fails leaves the mode as it was
        self._mode = mode
        self._cancel_poll()
        self._change_appearance(appearance)
        self._schedule_poll()

    def toggle(self) -> str:
        """Flip between light and dark (leaving ``system``) and return the new mode."""
        self.set_mode("dark" if self.appearance == "light" else "light")
        return self._mode

    def on_change(self, callback: Callable[[str], None]) -> None:
        """Call ``callback(appearance)`` after the theme repaints, with ``light`` or ``dark``."""
        self._listeners.append(callback)

    def _schedule_poll(self) -> None:
        if self._mode == "system" and self._poll_job is None and not self.shape.classic:  # a classic style has one appearance
            self._poll_job = self.root.after(POLL_MS, self._poll)

    def _cancel_poll(self) -> None:
        self._generation += 1  # an answer still being fetched belongs to the old mode
        if self._poll_job is not None:
            self.root.after_cancel(self._poll_job)
            self._poll_job = None
        # _collect keeps running: it must still drain that answer and free the worker slot

    def _on_root_destroy(self, event: tk.Event) -> None:
        if event.widget is self.root:
            self._generation += 1
            self._poll_job = self._collect_job = None  # Tk cancels its own timers on destroy

    def _poll(self) -> None:
        """Ask the system for its appearance without waiting for the answer.

        The detector may run slow commands, so it runs on a worker thread. The worker only
        puts its answer on a queue; ``_collect`` reads it on the Tk thread, the one thread that
        may touch widgets. A poll that finds a worker still running does nothing.
        """
        self._poll_job = None
        if self._mode != "system" or self._worker is not None:
            return
        generation = self._generation
        self._worker = threading.Thread(
            target=self._detect, args=(generation,), name="tkrad-theme-detector", daemon=True
        )
        self._worker.start()
        self._collect_job = self.root.after(COLLECT_MS, self._collect)

    def _detect(self, generation: int) -> None:
        try:
            self._answers.put((generation, self._detector(), None))
        except Exception as error:  # noqa: BLE001 - handed to the Tk thread and reported there
            self._answers.put((generation, "", error))

    def _collect(self) -> None:
        self._collect_job = None
        try:
            generation, detected, error = self._answers.get_nowait()
        except queue.Empty:
            self._collect_job = self.root.after(COLLECT_MS, self._collect)
            return
        self._worker = None
        if generation != self._generation or self._mode != "system":
            self._schedule_poll()
            return
        try:
            if error is not None:
                self.root.report_callback_exception(type(error), error, error.__traceback__)
            else:
                self._change_appearance(detected if detected in APPEARANCES else "light")
        finally:
            self._schedule_poll()

    def _change_appearance(self, appearance: str) -> None:
        if appearance == self.appearance:
            return
        previous = self.palette()
        self.appearance = appearance
        self._repaint(previous)

    def _repaint(self, previous: dict[str, str], lines: int = 0) -> None:
        """Give every window the present colours and shapes; ``previous`` is the palette they have now."""
        appearance = self.appearance
        self._setup_ttk()
        self._setup_options()
        self._style_tree(previous, lines)
        for listener in list(self._listeners):
            try:
                listener(appearance)
            except Exception:  # noqa: BLE001 - one broken listener must not stop the others
                self.root.report_callback_exception(*sys.exc_info())

    # -- tokens --------------------------------------------------------------------------

    def palette(self, appearance: str | None = None) -> dict[str, str]:
        chosen = appearance or self.appearance
        return {name: pair[chosen] for name, pair in self.colors.items() if chosen in pair}

    def window_colours(self) -> set[str]:
        """The window colour on either ground and in either contrast: a widget may still show one that was just left."""
        return {colour for contrast in CONTRASTS
                for colour in merged_tokens({**self._config, "contrast": contrast}, self._resolve_colour)["colors"]["window"].values()}

    def colour(self, name: str) -> str:
        """The current colour of a token. ``ground`` is the colour of a panel that holds controls (see ``look.ground``)."""
        if name == "ground" and name not in self.colors:
            name = "window" if self.shape.grey else "surface"
        try:
            return self.colors[name][self.appearance]
        except KeyError:
            raise ThemeError(
                f"Unknown colour token {name!r}; known tokens: {', '.join(sorted(self.colors))}"
            ) from None

    color = colour

    def space(self, name: str) -> int:
        """A spacing token in screen pixels (already scaled)."""
        try:
            return self.px(self.spacing[name])
        except KeyError:
            raise ThemeError(
                f"Unknown spacing token {name!r}; known tokens: {', '.join(sorted(self.spacing))}"
            ) from None

    def font(self, name: str) -> tkfont.Font:
        """The named font of a token; changing it with ``.configure`` updates every widget."""
        if name not in self.font_specs:
            raise ThemeError(
                f"Unknown font token {name!r}; known tokens: {', '.join(sorted(self.font_specs))}"
            )
        if name not in self._fonts:
            self._fonts[name] = tkfont.Font(
                root=self.root, name=f"TkRad_{name}", exists=False, **self._font_options(name)
            )
        return self._fonts[name]

    def keep(self, widget: tk.Misc, *options: str) -> None:
        """Never repaint these options of ``widget``: they hold a colour you chose, even when it
        happens to equal one of the theme's colours (white on a light theme, for example)."""
        self._kept.setdefault(widget, set()).update(options)

    def edge(self, widget: tk.Misc) -> None:
        """Draw a widget's 3D relief (groove, ridge, sunken, raised) as a ring in the border colour.

        Tk derives the light and dark edges of a relief from the background, which gives bright
        grey lines on a dark theme and cannot follow a colour token. The ring takes the same
        space as the border it replaces. A flat relief or a zero border draws nothing, so a relief
        the user set to flat stays flat; the ring follows the mode like any bound colour.
        """
        if ring(widget, self.colour("border")):
            self.bind(widget, highlightbackground="border", highlightcolor="border")

    def bind(self, widget: tk.Misc, **options: str) -> None:
        """Keep ``option=token`` colours on ``widget`` and update them when the mode changes."""
        for option, token in options.items():
            widget.configure(**{option: self.colour(token)})
        self._bound.setdefault(widget, {}).update(options)

    # -- scaling -------------------------------------------------------------------------

    def px(self, value: float) -> int:
        """A design-time pixel size on this screen."""
        return scaled(value, self.scale)

    def size(self, width: int, height: int) -> str:
        """A ``WxH`` geometry for a design-time window size, kept inside the screen."""
        screen_width, screen_height = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        return (
            f"{min(self.px(width), screen_width)}x"
            f"{min(self.px(height), max(1, screen_height - self.px(64)))}"
        )

    def place(self, widget: tk.Misc, **options: float) -> None:
        """``widget.place`` with the pixel arguments scaled; relative arguments are unchanged."""
        for name in ("x", "y", "width", "height"):
            if name in options:
                options[name] = self.px(options[name])
        widget.place(**options)

    def scale_image(self, image: tk.PhotoImage) -> tk.PhotoImage:
        return scale_image(image, self.scale)

    def _apply_scaling(self) -> None:
        """Make Tk's points-to-pixels factor match the scale so fonts and sizes agree."""
        if sys.platform != "darwin":
            self.root.tk.call("tk", "scaling", 96 * self.scale / 72)

    # -- fonts ---------------------------------------------------------------------------

    def _ui_family(self) -> str:
        installed = {name.lower(): name for name in tkfont.families(self.root)}
        candidates = UI_FAMILIES.get(sys.platform, LINUX_UI_FAMILIES)
        for candidate in candidates:
            if candidate.lower() in installed:
                return installed[candidate.lower()]
        return str(tkfont.nametofont("TkDefaultFont", root=self.root).actual("family"))

    def _font_options(self, name: str) -> dict[str, Any]:
        spec = self.font_specs[name]
        family = spec.get("family")
        if not family:
            kind = "mono" if name == "mono" else "ui"
            if kind not in self._families:  # Tk needs about 20 ms for each answer, and it stays the same
                self._families[kind] = self._ui_family() if kind == "ui" else str(tkfont.nametofont("TkFixedFont", root=self.root).cget("family"))
            family = self._families[kind]
        return {
            "family": family,
            "size": spec["size"],
            "weight": spec.get("weight", "normal"),
            "slant": "italic" if spec.get("italic") else "roman",
        }

    def _setup_fonts(self) -> None:
        body = self._font_options("body")
        for system in (
            "TkDefaultFont", "TkTextFont", "TkMenuFont", "TkIconFont", "TkTooltipFont",
            "TkCaptionFont", "TkSmallCaptionFont",
        ):
            tkfont.nametofont(system, root=self.root).configure(**body)
        tkfont.nametofont("TkHeadingFont", root=self.root).configure(**{**body, "weight": "bold"})
        tkfont.nametofont("TkFixedFont", root=self.root).configure(**self._font_options("mono"))
        for name in self.font_specs:
            self.font(name)
        hold_font(self.root, "TkDefaultFont")  # what every screen measures; others open when used

    # -- ttk -----------------------------------------------------------------------------

    def _setup_ttk(self) -> None:
        style = ttk.Style(self.root)
        if "tkrad" not in style.theme_names():
            style.theme_create("tkrad", parent="clam")
        style.theme_use("tkrad")
        p = self.palette()
        style.configure(
            ".", background=p["window"], foreground=p["text"], fieldbackground=p["surface"],
            bordercolor=p["border"], darkcolor=p["border"], lightcolor=p["border"],
            troughcolor=p["surface_alt"], focuscolor=p["accent"], selectbackground=p["accent"],
            selectforeground=p["accent_text"], insertcolor=p["text"], font="TkDefaultFont",
        )
        style.map(
            ".", foreground=[("disabled", p["text_disabled"])],
            background=[("disabled", p["window"])],
        )
        style.configure("TLabel", background=p["window"], foreground=p["text"])
        style.configure("TFrame", background=p["window"])
        skin.install(self)

    def blend(self, first: str, second: str, amount: float) -> str:
        """``first`` mixed with ``second``: 0 is all first, 1 is all second."""
        mixed = [round(a + (b - a) * amount) for a, b in zip(paint.rgb(self.root, first), paint.rgb(self.root, second))]
        return "#{:02x}{:02x}{:02x}".format(*mixed)

    # -- classic Tk widgets --------------------------------------------------------------

    def _setup_options(self) -> None:
        """Defaults for classic widgets created from now on (the option database)."""
        palette = self.palette()
        for widget_class, rules in COLOR_RULES.items():
            for option, token in rules:
                self.root.option_add(f"*{widget_class}.{_database_name(option)}", palette[token], 60)
        for widget_class, rules in STATIC_RULES.items():
            for option, value in rules:
                if option in SCALED_STATIC:
                    value = self.px(int(value))
                if option == "highlightthickness" and value:
                    value = self._focus_line()
                self.root.option_add(f"*{widget_class}.{_database_name(option)}", value, 60)
        # The drop-down list of a Combobox is a classic Listbox inside a popup window.
        self.root.option_add("*TCombobox*Listbox.background", palette["surface"], 60)
        self.root.option_add("*TCombobox*Listbox.foreground", palette["text"], 60)
        self.root.option_add("*TCombobox*Listbox.selectBackground", palette["accent"], 60)
        self.root.option_add("*TCombobox*Listbox.selectForeground", palette["accent_text"], 60)

    def _walk(self, widget: tk.Misc) -> list[tk.Misc]:
        found = [widget]
        for child in widget.winfo_children():
            found.extend(self._walk(child))
        return found

    def _style_tree(self, previous: dict[str, str] | None, lines: int = 0) -> None:
        """Repaint existing widgets; only options still holding the previous theme value change. When the
        theme is attached there is no previous one: widgets whose colours are all Tk's own defaults change.

        A colour set explicitly differs from the previous theme value, so it is left alone, and one
        that happens to be equal is protected with :meth:`keep` (generated forms call it).
        Token-bound colours are always refreshed.
        """
        current = self.palette()
        for widget in self._walk(self.root):
            try:
                widget_class = "Tk" if widget is self.root else widget.winfo_class()  # Tk(className=...) renames it
                kept = self._kept.get(widget, ())
                unchanged: dict[str, str] = {}
                styled = False
                for option, token in COLOR_RULES.get(widget_class, ()):
                    if option in kept:
                        continue
                    try:
                        value = str(widget.cget(option))
                        old = previous[token] if previous is not None else str(tk.Misc.configure(widget, option)[3])
                    except tk.TclError:
                        continue  # this Tk version's widget has no such option
                    if value and old and _same_color(widget, value, old):
                        unchanged[option] = current[token]
                    elif value != old:
                        styled = True
                # Black text the program put on its own yellow must not turn white: a default beside a
                # chosen colour was chosen too.
                if unchanged and not (previous is None and styled):
                    widget.configure(**unchanged)
                if lines and lines != self._focus_line() and ("highlightthickness", 1) in STATIC_RULES.get(widget_class, ()):
                    if int(str(widget.cget("highlightthickness"))) == lines:
                        widget.configure(highlightthickness=self._focus_line())
                if isinstance(widget, ttk.Combobox):
                    self._style_drop_down(widget, previous)
                if widget.winfo_toplevel() is widget:
                    _set_titlebar_dark(widget, self.appearance == "dark")
            except tk.TclError:
                continue  # the widget was destroyed while the tree was walked
        for widget, bindings in list(self._bound.items()):
            try:
                widget.configure(**{option: self.colour(token) for option, token in bindings.items()})
            except tk.TclError:
                continue  # destroyed bound widget; the weak map drops it later
        for widget, kind in list(self._indicators.items()):
            try:
                self._paint_indicator(widget, kind)
            except tk.TclError:
                continue  # destroyed widget
        # Images of the other appearance are in use until the repaint above; drop them now.
        self._indicator_images = {
            key: image
            for key, image in self._indicator_images.items()
            if key.startswith(f"{self.style}-{self.appearance}-{self.shape.contrast}-")
        }

    def _style_drop_down(self, box: ttk.Combobox, previous: dict[str, str] | None) -> None:
        """Repaint the list of a Combobox that was opened before; Tcl made it, so the tree walk misses it."""
        listbox, call = f"{box}.popdown.f.l", box.tk.call
        if not int(call("winfo", "exists", listbox)):
            return
        for option, token in COLOR_RULES["Listbox"]:
            value = str(call(listbox, "cget", f"-{option}"))
            old = previous[token] if previous is not None else str(call(listbox, "configure", f"-{option}")[3])
            if value and old and _same_color(box, value, old):
                call(listbox, "configure", f"-{option}", self.colour(token))

    def indicator(self, widget: tk.Misc) -> None:
        """Draw the box of a Checkbutton or Radiobutton with the theme's colours and scale.

        Only on X11: Tk draws a fixed-size box there that neither follows the theme nor the DPI
        scale. Windows and macOS draw native indicators that already scale, so nothing is done.
        """
        if self.root.tk.call("tk", "windowingsystem") != "x11":
            return
        kind = widget.winfo_class()
        if kind not in {"Checkbutton", "Radiobutton"}:
            raise ThemeError(f"indicator() is for Checkbutton and Radiobutton, not {kind}")
        widget.configure(
            indicatoron=False, compound="left", relief="flat", overrelief="flat",
            offrelief="flat", borderwidth=0, highlightthickness=0,
        )
        self._indicators[widget] = kind
        self._paint_indicator(widget, kind)

    def _indicator_image(self, shape: str, checked: bool) -> tk.PhotoImage:
        key = f"{self.style}-{self.appearance}-{self.shape.contrast}-{shape}-{checked}"
        if key not in self._indicator_images:
            size, gap = max(12, self.px(16)), self.px(6)
            image = tk.PhotoImage(master=self.root, width=size + gap, height=size)
            rows = indicator_pixels(size, shape, checked, self.palette())
            image.put(" ".join("{" + " ".join(pixel or "#000000" for pixel in row) + "}" for row in rows))
            for y, row in enumerate(rows):
                for x, pixel in enumerate(row):
                    if not pixel:
                        image.transparency_set(x, y, True)
            for y in range(size):
                for x in range(size, size + gap):
                    image.transparency_set(x, y, True)
            self._indicator_images[key] = image
        return self._indicator_images[key]

    def _paint_indicator(self, widget: tk.Misc, kind: str) -> None:
        shape = "check" if kind == "Checkbutton" else "radio"
        background = str(widget.cget("background"))
        widget.configure(
            image=self._indicator_image(shape, False),
            selectimage=self._indicator_image(shape, True),
            selectcolor=background,
            activebackground=background,
        )

    def apply(self, window: tk.Misc | None = None) -> None:
        """Set the dark title bar of a window created after the theme (Windows only)."""
        _set_titlebar_dark(window or self.root, self.appearance == "dark")


def attach(window: tk.Misc, config: dict[str, Any] | None = None) -> Theme:
    """The theme of the window's application, created on first use.

    Forms of one application share one theme; later calls return it (their config is ignored).
    """
    root = window._root()
    existing = getattr(root, "_tkrad_theme", None)
    if existing is not None:
        existing.apply(window)
        return existing
    theme = Theme(root, config)
    root._tkrad_theme = theme  # type: ignore[attr-defined]
    waiting = root.__dict__.pop("_tkrad_waiting", [])  # what was made before there was a theme: see look.follow
    for join in list(waiting):
        join()
    waiting.clear()
    return theme


def get(window: tk.Misc) -> Theme | None:
    """The theme attached to the window's application, if any."""
    return getattr(window._root(), "_tkrad_theme", None)


__all__ = [
    "CONTRASTS", "STYLES", "Theme", "ThemeError", "attach", "get", "enable_dpi_awareness", "detect_scale",
    "detect_system_mode", "scale_image", "merged_tokens", "is_reference", "contrast_ratio", "readable"
]
