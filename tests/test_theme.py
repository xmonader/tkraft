"""The runtime theme module: appearance, tokens, scaling and repainting."""

import tkinter as tk
from collections.abc import Iterator
from tkinter import ttk

import pytest

from tkraft import theme as theme_module
from tkraft.theme import DARK, LIGHT, Theme, ThemeError, attach, contrast_ratio


@pytest.fixture(autouse=True)
def fixed_scale(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Pin the scale, and give back Tk's scaling: Tk keeps it per display, not per root."""
    monkeypatch.setenv("TKRAD_SCALE", "1")
    probe = tk.Tk()
    original = probe.tk.call("tk", "scaling")
    probe.destroy()
    yield
    probe = tk.Tk()
    probe.tk.call("tk", "scaling", original)
    probe.destroy()


def settle(root: tk.Tk, theme: Theme) -> None:
    """Run one follow-system poll and wait until its answer has been applied."""
    import time

    theme._poll()
    deadline = time.monotonic() + 3
    while theme._worker is not None and time.monotonic() < deadline:
        root.update()
        time.sleep(0.005)
    assert theme._worker is None, "the poll never finished"


def make(tk_root: tk.Tk, **config: object) -> Theme:
    return Theme(tk_root, {"mode": "light", **config})


def test_palettes_have_the_same_tokens_and_readable_text() -> None:
    assert LIGHT.keys() == DARK.keys()
    for palette in (LIGHT, DARK):
        for background in ("window", "surface", "surface_alt"):
            assert contrast_ratio(palette["text"], palette[background]) >= 4.5, background
        assert contrast_ratio(palette["accent_text"], palette["accent"]) >= 4.5
        assert contrast_ratio(palette["text_muted"], palette["window"]) >= 4.5


def test_new_classic_widgets_take_the_light_palette(tk_root: tk.Tk) -> None:
    make(tk_root)
    button, entry = tk.Button(tk_root), tk.Entry(tk_root)
    assert str(button.cget("background")) == LIGHT["surface_alt"]
    assert str(entry.cget("background")) == LIGHT["surface"]
    assert str(entry.cget("selectbackground")) == LIGHT["accent"]


def test_explicit_option_beats_the_theme(tk_root: tk.Tk) -> None:
    make(tk_root)
    label = tk.Label(tk_root, background="#123456")
    assert str(label.cget("background")) == "#123456"


def test_set_mode_repaints_existing_windows_but_not_explicit_colours(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    other = tk.Toplevel(tk_root)
    plain = tk.Label(other)
    explicit = tk.Label(tk_root, background="#123456")
    frame = tk.Frame(tk_root)
    theme.set_mode("dark")
    assert str(plain.cget("background")) == DARK["window"]
    assert str(frame.cget("background")) == DARK["window"]
    assert str(explicit.cget("background")) == "#123456"
    assert str(other.cget("background")) == DARK["window"]
    theme.set_mode("light")
    assert str(plain.cget("background")) == LIGHT["window"]


def test_widgets_created_after_a_switch_use_the_new_palette(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    theme.set_mode("dark")
    assert str(tk.Entry(tk_root).cget("background")) == DARK["surface"]


def test_ttk_styles_follow_the_mode(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    style = ttk.Style(tk_root)
    assert style.lookup("TFrame", "background") == LIGHT["window"]
    theme.set_mode("dark")
    assert style.lookup("TFrame", "background") == DARK["window"]
    assert style.lookup("Treeview", "fieldbackground") == DARK["surface"]


def test_bound_tokens_follow_the_mode_and_explicit_values_stay(tk_root: tk.Tk) -> None:
    theme = Theme(
        tk_root,
        {"mode": "light", "colors": {"brand": {"light": "#aa0000", "dark": "#ff8888"}}},
    )
    label = tk.Label(tk_root)
    theme.bind(label, background="brand", foreground="text")
    assert str(label.cget("background")) == "#aa0000"
    theme.set_mode("dark")
    assert str(label.cget("background")) == "#ff8888"
    assert str(label.cget("foreground")) == DARK["text"]


def test_project_colour_overrides_a_builtin_token(tk_root: tk.Tk) -> None:
    theme = Theme(tk_root, {"mode": "dark", "colors": {"accent": {"dark": "#00ff00"}}})
    assert theme.colour("accent") == "#00ff00"
    assert theme.colour("accent_text") == DARK["accent_text"]
    assert str(tk.Text(tk_root).cget("selectbackground")) == "#00ff00"


def test_unknown_tokens_and_modes_fail_loudly(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    with pytest.raises(ThemeError, match="Unknown colour token 'nope'"):
        theme.colour("nope")
    with pytest.raises(ThemeError, match="Unknown font token"):
        theme.font("nope")
    with pytest.raises(ThemeError, match="Unknown spacing token"):
        theme.space("nope")
    with pytest.raises(ThemeError, match="mode must be one of"):
        theme.set_mode("sepia")


def test_system_mode_follows_the_detector_and_polls(tk_root: tk.Tk, monkeypatch) -> None:
    answers = ["light"]
    theme = Theme(tk_root, {"mode": "system"}, detector=lambda: answers[0])
    assert theme.appearance == "light"
    answers[0] = "dark"
    seen: list[str] = []
    theme.on_change(seen.append)
    settle(tk_root, theme)
    assert theme.appearance == "dark" and theme.mode == "system"
    assert seen == ["dark"]
    theme.set_mode("light")
    answers[0] = "dark"
    settle(tk_root, theme)  # not in system mode any more: the answer is ignored
    assert theme.appearance == "light"


def test_unknown_system_answer_means_light(tk_root: tk.Tk) -> None:
    assert Theme(tk_root, {"mode": "system"}, detector=lambda: "").appearance == "light"


def test_attach_shares_one_theme_per_application(tk_root: tk.Tk) -> None:
    first = attach(tk_root, {"mode": "dark"})
    second = attach(tk.Toplevel(tk_root), {"mode": "light"})
    assert first is second and second.appearance == "dark"
    assert theme_module.get(tk_root) is first


def test_font_tokens_are_named_fonts_that_update_live(tk_root: tk.Tk) -> None:
    theme = Theme(tk_root, {"mode": "light", "fonts": {"heading": {"size": 20}}})
    heading = theme.font("heading")
    assert heading.actual("size") == 20 and heading.actual("weight") == "bold"
    label = tk.Label(tk_root, font=heading)
    heading.configure(size=30)
    assert tk_root.tk.call("font", "actual", label.cget("font"), "-size") == 30


def test_stock_fonts_become_the_body_font(tk_root: tk.Tk) -> None:
    from tkinter import font

    theme = make(tk_root)
    stock = font.nametofont("TkDefaultFont", root=tk_root)
    assert stock.actual("family") == theme.font("body").actual("family")
    assert stock.actual("size") == 10


# ---- scaling ----

def test_scale_follows_the_override_and_sets_tk_scaling(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setenv("TKRAD_SCALE", "2")
    theme = make(tk_root)
    assert theme.scale == 2.0
    assert float(tk_root.tk.call("tk", "scaling")) == pytest.approx(96 * 2 / 72, rel=0.01)
    assert theme.px(10) == 20 and theme.px(-3) == -6 and theme.px(0) == 0


def test_dpi_off_keeps_scale_one(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setenv("TKRAD_SCALE", "2")
    assert make(tk_root, dpi=False).scale == 1.0


@pytest.mark.parametrize("bad", ["abc", "0", "9"])
def test_bad_scale_override_is_an_error(tk_root: tk.Tk, monkeypatch, bad: str) -> None:
    monkeypatch.setenv("TKRAD_SCALE", bad)
    with pytest.raises(ThemeError, match="TKRAFT_SCALE"):
        make(tk_root)


@pytest.mark.parametrize(
    ("value", "scale", "expected"),
    [(10, 1.5, 15), (5, 1.5, 8), (-5, 1.5, -8), (1, 0.5, 1), (0, 2, 0), (3, 1.25, 4)],
)
def test_scaled_rounds_half_away_from_zero(value: float, scale: float, expected: int) -> None:
    assert theme_module.scaled(value, scale) == expected


def test_place_scales_pixels_not_relative_arguments(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setenv("TKRAD_SCALE", "2")
    theme = make(tk_root)
    tk_root.geometry("400x300")
    tk_root.deiconify()
    frame = tk.Frame(tk_root)
    theme.place(frame, x=-20, y=10, relx=1, rely=0, width=60, relwidth=0, height=-30, relheight=1)
    tk_root.update()
    info = frame.place_info()
    assert (info["x"], info["y"], info["width"], info["height"]) == ("-40", "20", "120", "-60")
    assert (info["relx"], info["relheight"]) == ("1", "1")


def test_size_is_scaled_and_kept_on_screen(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setenv("TKRAD_SCALE", "2")
    theme = make(tk_root)
    assert theme.size(100, 100) == "200x200"
    huge = theme.size(5000, 5000)
    width, height = (int(part) for part in huge.split("x"))
    assert width <= tk_root.winfo_screenwidth() and height < tk_root.winfo_screenheight()


@pytest.mark.parametrize(("scale", "size"), [(2.0, (20, 10)), (1.5, (15, 8)), (1.0, (10, 5)),
                                             (0.5, (5, 3)), (1.25, (12, 6))])
def test_images_scale_to_the_dpi_factor(tk_root: tk.Tk, scale: float, size: tuple[int, int]) -> None:
    image = tk.PhotoImage(master=tk_root, width=10, height=5)
    image.put("#ff0000", to=(0, 0, 10, 5))
    result = theme_module.scale_image(image, scale)
    assert (result.width(), result.height()) == pytest.approx(size, abs=1)
    assert result.get(0, 0)[:3] == (255, 0, 0)


# ---- Windows DPI awareness (the branches only: not run on Windows) ----

class FakeDll:
    def __init__(self, shcore: object = None, user32: object = None) -> None:
        if shcore is not None:
            self.shcore = shcore
        self.user32 = user32 or type("U", (), {"SetProcessDPIAware": lambda self: 1})()


def test_dpi_awareness_is_a_noop_off_windows() -> None:
    assert theme_module.enable_dpi_awareness(platform="linux", windll=object()) is False


def test_dpi_awareness_uses_shcore_first() -> None:
    calls: list[int] = []
    shcore = type("S", (), {"SetProcessDpiAwareness": lambda self, level: calls.append(level)})()
    assert theme_module.enable_dpi_awareness("win32", FakeDll(shcore)) is True
    assert calls == [1]


def test_dpi_awareness_already_set_counts_as_set() -> None:
    def denied(self: object, level: int) -> None:
        raise OSError("access denied")

    shcore = type("S", (), {"SetProcessDpiAwareness": denied})()
    assert theme_module.enable_dpi_awareness("win32", FakeDll(shcore)) is True


def test_dpi_awareness_falls_back_to_user32() -> None:
    assert theme_module.enable_dpi_awareness("win32", FakeDll(shcore=None)) is True


def test_dpi_awareness_reports_total_failure() -> None:
    user32 = type("U", (), {"SetProcessDPIAware": lambda self: 0})()
    assert theme_module.enable_dpi_awareness("win32", FakeDll(user32=user32)) is False


# ---- drawn check and radio indicators (X11) ----

def test_indicator_pixels_draw_box_mark_and_transparent_corners() -> None:
    palette = theme_module.LIGHT
    unchecked = theme_module.indicator_pixels(16, "check", False, palette)
    checked = theme_module.indicator_pixels(16, "check", True, palette)
    assert unchecked[0][0] == "" and unchecked[8][8] == palette["surface"]
    assert unchecked[8][0] == palette["border"]
    assert checked[8][0] == palette["accent"] and checked[2][2] == palette["accent"]
    assert palette["accent_text"] in {pixel for row in checked for pixel in row}
    radio = theme_module.indicator_pixels(16, "radio", True, palette)
    assert radio[8][8] == palette["accent"] and radio[0][0] == ""
    assert theme_module.indicator_pixels(16, "radio", False, palette)[8][8] == palette["surface"]


def test_indicator_is_drawn_scaled_themed_and_repainted(tk_root: tk.Tk, monkeypatch) -> None:
    monkeypatch.setenv("TKRAD_SCALE", "2")
    theme = make(tk_root)
    check = tk.Checkbutton(tk_root, text="Option")
    theme.indicator(check)
    assert not int(check.cget("indicatoron"))
    image = str(check.cget("image"))
    assert tk_root.tk.call("image", "height", image) == 32
    assert str(check.cget("selectcolor")) == str(check.cget("background")) == LIGHT["window"]
    light_on = tk_root.tk.call(str(check.cget("selectimage")), "get", 12, 16)
    theme.set_mode("dark")
    assert str(check.cget("selectcolor")) == str(check.cget("background")) == DARK["window"]
    assert tk_root.tk.call(str(check.cget("selectimage")), "get", 12, 16) != light_on
    explicit = tk.Radiobutton(tk_root, text="x", background="#123456")
    theme.indicator(explicit)
    assert str(explicit.cget("selectcolor")) == "#123456"


def test_indicator_rejects_other_widgets(tk_root: tk.Tk) -> None:
    with pytest.raises(ThemeError, match="Checkbutton and Radiobutton"):
        make(tk_root).indicator(tk.Label(tk_root))


# ---- review fixes ----

def test_kept_options_survive_a_mode_switch_even_when_equal_to_a_theme_colour(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    white = tk.Entry(tk_root, background=LIGHT["surface"])  # explicit, and the same as the theme's
    plain = tk.Entry(tk_root)
    theme.keep(white, "background")
    theme.set_mode("dark")
    assert str(white.cget("background")) == LIGHT["surface"]
    assert str(plain.cget("background")) == DARK["surface"]


def test_a_failing_listener_does_not_stop_later_listeners_or_system_polling(tk_root: tk.Tk) -> None:
    answers = ["light"]
    theme = Theme(tk_root, {"mode": "system"}, detector=lambda: answers[0])
    reported: list[str] = []
    tk_root.report_callback_exception = lambda kind, value, trace: reported.append(str(value))
    seen: list[str] = []

    def boom(_appearance: str) -> None:
        raise RuntimeError("listener boom")

    theme.on_change(boom)
    theme.on_change(seen.append)
    answers[0] = "dark"
    settle(tk_root, theme)
    assert reported == ["listener boom"] and seen == ["dark"]
    assert theme._poll_job is not None  # still polling
    answers[0] = "light"
    settle(tk_root, theme)
    assert theme.appearance == "light"


@pytest.mark.parametrize("scale", ["1", "1.5", "2"])
def test_notebook_tab_strip_matches_the_designers_tab_height(
    tk_root: tk.Tk, monkeypatch, scale: str
) -> None:
    monkeypatch.setenv("TKRAD_SCALE", scale)
    theme = make(tk_root)
    notebook = ttk.Notebook(tk_root, width=200, height=100)
    page = tk.Frame(notebook)
    notebook.add(page, text="Tab")
    notebook.pack()
    tk_root.deiconify()
    tk_root.update()
    assert abs(page.winfo_y() - theme.px(theme_module.NOTEBOOK_TAB_HEIGHT)) <= 2


@pytest.mark.parametrize("value", ["#fff\n", "#2563eb\n", "#12345", "red"])
def test_hex_colour_check_rejects_trailing_newlines(value: str) -> None:
    assert theme_module.HEX_COLOR.fullmatch(value) is None


# ---- follow-system polling runs the detector off the Tk thread --------------------------


def pump(root: tk.Tk, until, seconds: float = 3.0) -> bool:
    import time

    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        root.update()
        if until():
            return True
        time.sleep(0.01)
    return False


def test_poll_runs_the_detector_off_the_main_thread_and_never_blocks_it(tk_root: tk.Tk) -> None:
    import threading
    import time

    release = threading.Event()
    threads: list[int] = []
    answers = ["light"]

    def slow() -> str:
        threads.append(threading.get_ident())
        if len(threads) > 1:
            release.wait(5)
        return answers[0]

    theme = Theme(tk_root, {"mode": "system"}, detector=slow)
    answers[0] = "dark"
    started = time.monotonic()
    theme._poll()
    assert time.monotonic() - started < 0.3, "the poll waited for the detector"
    assert pump(tk_root, lambda: len(threads) > 1, 1)
    assert threads[1] != threading.get_ident()
    assert theme.appearance == "light"  # nothing arrived yet
    release.set()
    assert pump(tk_root, lambda: theme.appearance == "dark")


def test_polls_do_not_overlap(tk_root: tk.Tk) -> None:
    import threading

    release = threading.Event()
    calls: list[int] = []

    def slow() -> str:
        calls.append(1)
        if len(calls) > 1:
            release.wait(5)
        return "light"

    theme = Theme(tk_root, {"mode": "system"}, detector=slow)
    theme._poll()
    theme._poll()
    theme._poll()
    pump(tk_root, lambda: False, 0.2)
    assert len(calls) == 2  # one at start-up, one worker for all three polls
    release.set()
    assert pump(tk_root, lambda: theme._worker is None)
    theme._poll()
    assert pump(tk_root, lambda: len(calls) == 3)


def test_leaving_system_mode_discards_an_answer_still_in_flight(tk_root: tk.Tk) -> None:
    import threading

    release = threading.Event()
    calls: list[int] = []

    def slow() -> str:
        calls.append(1)
        if len(calls) > 1:
            release.wait(5)
        return "dark"

    theme = Theme(tk_root, {"mode": "system"}, detector=slow)
    theme._poll()
    pump(tk_root, lambda: len(calls) > 1, 1)
    theme.set_mode("light")
    release.set()
    pump(tk_root, lambda: theme._worker is None, 1)
    pump(tk_root, lambda: False, 0.3)
    assert theme.appearance == "light"


def test_destroying_the_root_while_the_detector_runs_is_clean(monkeypatch) -> None:
    import threading

    release = threading.Event()
    calls: list[int] = []

    def slow() -> str:
        calls.append(1)
        if len(calls) > 1:
            release.wait(5)
        return "dark"

    root = tk.Tk()
    root.withdraw()
    theme = Theme(root, {"mode": "system"}, detector=slow)
    theme._poll()
    pump(root, lambda: len(calls) > 1, 1)
    worker = theme._worker
    assert worker is not None
    root.destroy()
    release.set()
    worker.join(3)
    assert not worker.is_alive()
    assert theme._poll_job is None and theme._collect_job is None


# ---- relief edges follow the theme's border colour --------------------------------------


@pytest.mark.parametrize("relief", ["groove", "ridge", "sunken", "raised"])
def test_edge_replaces_a_3d_relief_by_a_ring_in_the_border_colour(tk_root: tk.Tk, relief: str) -> None:
    theme = make(tk_root)
    frame = tk.Frame(tk_root, relief=relief, borderwidth=2)
    theme.edge(frame)
    assert str(frame.cget("relief")) == "flat" and int(frame.cget("highlightthickness")) == 2
    assert str(frame.cget("highlightbackground")) == LIGHT["border"]
    theme.set_mode("dark")
    assert str(frame.cget("highlightbackground")) == DARK["border"]
    assert str(frame.cget("highlightcolor")) == DARK["border"]


def test_edge_leaves_a_flat_or_borderless_widget_alone(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    flat = tk.Frame(tk_root, relief="flat", borderwidth=3)
    bare = tk.Frame(tk_root, relief="groove", borderwidth=0)
    for widget in (flat, bare):
        before = {name: str(widget.cget(name)) for name in ("relief", "borderwidth", "highlightthickness")}
        theme.edge(widget)
        assert {name: str(widget.cget(name)) for name in before} == before


def test_edge_works_for_label_frames_and_labels(tk_root: tk.Tk) -> None:
    theme = make(tk_root)
    group = tk.LabelFrame(tk_root, text="Group")
    label = tk.Label(tk_root, text="x", relief="sunken", borderwidth=1)
    theme.edge(group)
    theme.edge(label)
    assert str(group.cget("relief")) == "flat" and int(group.cget("highlightthickness")) == 2
    assert str(label.cget("relief")) == "flat" and int(label.cget("highlightthickness")) == 1


def test_scale_thumb_has_no_3d_edge(tk_root: tk.Tk) -> None:
    make(tk_root)
    assert str(tk.Scale(tk_root).cget("sliderrelief")) == "flat"
