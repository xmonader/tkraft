"""Settings: typed keys, the per-user file, atomic writes, damaged files, window place."""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tkinter as tk
from pathlib import Path

import pytest

from tkraft import settings as s

KEYS = [
    {"name": "font_size", "type": "int", "default": 12},
    {"name": "ratio", "type": "float", "default": "0.5"},
    {"name": "dark", "type": "bool", "default": False},
    {"name": "user", "type": "text", "default": "anon"},
    {"name": "recent", "type": "json", "default": "[]"},
]


@pytest.fixture
def config(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setattr(sys, "platform", "linux")
    return tmp_path / "cfg"


def make(root: tk.Tk, **options) -> s.Settings:
    options.setdefault("app_name", "Notes")
    options.setdefault("keys", KEYS)
    options.setdefault("remember_window", False)
    return s.Settings(root, **options)


# -- where the file lives ------------------------------------------------------------------------


def test_the_file_is_in_the_config_folder_under_the_app_name(config: Path) -> None:
    assert s.settings_path("Notes") == str(config / "Notes" / "settings.json")


def test_a_relative_folder_stays_the_same_when_the_program_changes_directory(tk_root: tk.Tk, tmp_path: Path, monkeypatch) -> None:
    start, later = tmp_path / "start", tmp_path / "later"
    start.mkdir()
    later.mkdir()
    monkeypatch.chdir(start)
    store = make(tk_root, folder=".")
    store["font_size"] = 14
    monkeypatch.chdir(later)
    store.save()
    assert (start / "settings.json").is_file() and list(later.iterdir()) == []


@pytest.mark.parametrize("hostile", ["../../etc", "a/b", "..", "C:\\x\\y", "", "  ", "/abs/path", "name\x00evil"])
def test_an_app_name_can_never_leave_the_config_folder(config: Path, hostile: str) -> None:
    path = Path(s.settings_path(hostile)).resolve()
    assert config.resolve() in path.parents and path.name == "settings.json"
    assert path.parent.parent == config.resolve()


def test_windows_and_macos_use_their_own_folders(monkeypatch) -> None:
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", r"C:\Users\me\AppData\Roaming")
    assert s.config_root() == r"C:\Users\me\AppData\Roaming"
    monkeypatch.setattr(sys, "platform", "darwin")
    assert s.config_root().endswith(os.path.join("Library", "Application Support"))


# -- typed keys -----------------------------------------------------------------------------------


def test_defaults_are_typed_and_values_are_checked(tk_root: tk.Tk, config: Path) -> None:
    settings = make(tk_root)
    assert [settings[k] for k in ("font_size", "ratio", "dark", "user", "recent")] == [12, 0.5, False, "anon", []]
    settings["font_size"] = 14
    settings["ratio"] = 2  # an int is a fine float
    assert settings["font_size"] == 14 and settings["ratio"] == 2.0 and isinstance(settings["ratio"], float)
    for key, bad in (("font_size", "14"), ("font_size", True), ("font_size", 1.5), ("dark", 1), ("user", 3),
                     ("ratio", float("nan")), ("recent", {1, 2})):
        with pytest.raises(s.SettingsError):
            settings[key] = bad
    with pytest.raises(KeyError):
        settings["nope"]
    with pytest.raises(KeyError):
        settings["nope"] = 1
    assert settings["font_size"] == 14  # a refused value changes nothing


def test_the_rows_are_validated(tk_root: tk.Tk, config: Path) -> None:
    for rows, message in (
        ([{"name": "a b", "type": "text"}], "plain name"),
        ([{"name": "window", "type": "text"}], "free to use"),
        ([{"name": "a", "type": "text"}, {"name": "a", "type": "int"}], "twice"),
        ([{"name": "a", "type": "date"}], "unknown type"),
        ([{"name": "a", "type": "int", "default": "x"}], "default is not a int"),
    ):
        with pytest.raises(s.SettingsError, match=message):
            s.parse_rows(rows)


def test_changed_fires_once_per_real_change_and_a_failing_handler_is_reported(tk_root: tk.Tk, config: Path, monkeypatch) -> None:
    settings = make(tk_root)
    seen: list[tuple] = []
    settings.changed = lambda st, key, value: seen.append((key, value))
    settings["user"] = "ann"
    settings["user"] = "ann"
    assert seen == [("user", "ann")]
    errors: list[type] = []
    monkeypatch.setattr(tk_root, "report_callback_exception", lambda *info: errors.append(info[0]))
    settings.changed = lambda *a: 1 / 0
    settings["user"] = "bob"
    assert errors == [ZeroDivisionError] and settings["user"] == "bob"


# -- saving and loading --------------------------------------------------------------------------


def test_save_then_load_round_trips_and_keeps_unknown_keys(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Notes"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"font_size": 20, "from_the_future": {"a": 1}}))
    settings = make(tk_root)
    assert settings["font_size"] == 20 and not settings.problems
    settings["user"] = "ann"
    settings.save()
    assert json.loads(path.read_text()) == {
        "from_the_future": {"a": 1}, "font_size": 20, "ratio": 0.5, "dark": False, "user": "ann", "recent": [],
    }
    again = make(tk_root)
    assert again["user"] == "ann" and again["font_size"] == 20


def test_autosave_writes_a_moment_after_a_change_and_on_close(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Notes"))
    settings = make(tk_root)
    settings["user"] = "late"
    assert not path.exists()
    tk_root.after(s.SAVE_DELAY_MS + 200, tk_root.quit)
    tk_root.mainloop()
    assert json.loads(path.read_text())["user"] == "late"
    settings["user"] = "last"
    tk_root.update()
    settings._window_destroyed(type("Event", (), {"widget": settings.window})())  # the destroy path saves at once
    assert json.loads(path.read_text())["user"] == "last"


def test_no_autosave_means_only_save_writes(tk_root: tk.Tk, config: Path) -> None:
    settings = make(tk_root, autosave=False)
    settings["user"] = "x"
    tk_root.after(s.SAVE_DELAY_MS + 150, tk_root.quit)
    tk_root.mainloop()
    assert not Path(settings.path).exists()


@pytest.mark.parametrize("content", ["{not json", "[1, 2]", "", "\x00\x01\x02", '"text"'])
def test_a_damaged_file_never_stops_the_program_and_is_kept(tk_root: tk.Tk, config: Path, content: str) -> None:
    path = Path(s.settings_path("Notes"))
    path.parent.mkdir(parents=True)
    path.write_text(content)
    settings = make(tk_root)
    assert settings["font_size"] == 12 and settings.problems and "could not be read" in settings.problems[0]
    assert Path(str(path) + ".bad").read_text() == content
    settings["font_size"] = 9
    settings.save()
    assert json.loads(path.read_text())["font_size"] == 9


def test_a_file_that_is_not_utf8_is_handled(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Notes"))
    path.parent.mkdir(parents=True)
    path.write_bytes(b"\xff\xfe{\xc3\x28}")
    assert make(tk_root).problems


def test_a_value_of_the_wrong_type_falls_back_to_its_default_only_for_that_key(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Notes"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"font_size": "huge", "user": "ann"}))
    settings = make(tk_root)
    assert settings["font_size"] == 12 and settings["user"] == "ann"
    assert len(settings.problems) == 1 and "font_size" in settings.problems[0]


def test_a_failed_write_leaves_the_old_file_whole_and_no_temporary_file(tk_root: tk.Tk, config: Path, monkeypatch) -> None:
    settings = make(tk_root)
    settings["user"] = "good"
    settings.save()
    before = Path(settings.path).read_text()
    settings["user"] = "never written"

    def explode(source: str, destination: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", explode)
    with pytest.raises(OSError, match="disk full"):
        settings.save()
    monkeypatch.undo()
    assert Path(settings.path).read_text() == before
    assert [p.name for p in Path(settings.path).parent.iterdir()] == ["settings.json"]


def test_a_failed_autosave_is_reported_not_raised(tk_root: tk.Tk, config: Path, monkeypatch, capsys) -> None:
    folder = Path(s.settings_path("Notes")).parent
    folder.mkdir(parents=True)
    folder.chmod(stat.S_IRUSR | stat.S_IXUSR)
    try:
        if os.access(folder, os.W_OK):
            pytest.skip("running as a user that can write anywhere")
        settings = make(tk_root)
        settings["user"] = "x"
        tk_root.after(s.SAVE_DELAY_MS + 150, tk_root.quit)
        tk_root.mainloop()
        assert "were not saved" in settings.last_error and "were not saved" in capsys.readouterr().err
    finally:
        folder.chmod(stat.S_IRWXU)


def test_reset_restores_the_defaults(tk_root: tk.Tk, config: Path) -> None:
    settings = make(tk_root)
    settings["font_size"], settings["user"] = 30, "ann"
    settings.reset("font_size")
    assert settings["font_size"] == 12 and settings["user"] == "ann"
    settings.reset()
    assert settings["user"] == "anon"


# -- the window ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rect", "screen", "expected"),
    [
        ((100, 100, 400, 300), (0, 0, 1920, 1080), (100, 100, 400, 300)),
        ((3000, 100, 400, 300), (0, 0, 1920, 1080), (1840, 100, 400, 300)),     # was on a second monitor
        ((-3000, 100, 400, 300), (0, 0, 1920, 1080), (-320, 100, 400, 300)),
        ((100, 5000, 400, 300), (0, 0, 1920, 1080), (100, 1000, 400, 300)),
        ((100, -200, 400, 300), (0, 0, 1920, 1080), (100, 0, 400, 300)),         # title bar above the top
        ((0, 0, 5000, 4000), (0, 0, 1920, 1080), (0, 0, 1920, 1080)),            # larger than the screen
        ((10, 10, 1, 1), (0, 0, 1920, 1080), (10, 10, 120, 80)),
        ((-1500, 100, 400, 300), (-1920, 0, 3840, 1080), (-1500, 100, 400, 300)),  # a monitor to the left is fine
    ],
)
def test_clamp_window(rect: tuple, screen: tuple, expected: tuple) -> None:
    assert s.clamp_window(*rect, screen) == expected


def test_the_window_place_is_remembered_between_two_programs(tmp_path: Path) -> None:
    script = """
import json, sys, tkinter as tk
from tkraft import settings as s
root = tk.Tk()
root.geometry("500x300+120+90")
settings = s.Settings(root, app_name="Remember", keys=[], remember_window=True)
root.update()
if sys.argv[1] == "first":
    root.geometry("620x410+200+150")
    root.update()
    root.update()
else:
    root.update()
    print(json.dumps([root.winfo_width(), root.winfo_height(), root.winfo_x(), root.winfo_y()]))
root.destroy()
"""
    env = {**os.environ, "XDG_CONFIG_HOME": str(tmp_path / "cfg"), "PYTHONPATH": str(Path(s.__file__).parent.parent)}

    def run(step: str) -> subprocess.CompletedProcess:
        return subprocess.run(["xvfb-run", "-a", sys.executable, "-c", script, step], env=env, capture_output=True, text=True, timeout=60)

    assert run("first").returncode == 0
    saved = json.loads((tmp_path / "cfg" / "Remember" / "settings.json").read_text())["window"]
    assert (saved["width"], saved["height"], saved["x"], saved["y"]) == (620, 410, 200, 150)
    second = run("second")
    assert second.returncode == 0, second.stderr
    assert json.loads(second.stdout.splitlines()[-1]) == [620, 410, 200, 150]


def test_a_saved_place_outside_the_screen_comes_back_on_it(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Remember"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"window": {"x": 9000, "y": -500, "width": 99999, "height": 300, "state": "normal"}}))
    settings = s.Settings(tk_root, app_name="Remember", keys=[], remember_window=True)
    tk_root.update()
    left, top, width, height = settings._screen()
    assert tk_root.winfo_width() <= width and left <= tk_root.winfo_x() <= left + width - s.GRAB_PIXELS and tk_root.winfo_y() >= top


def test_a_changed_display_density_scales_the_saved_size(tk_root: tk.Tk, config: Path) -> None:
    scaling = float(tk_root.tk.call("tk", "scaling"))
    path = Path(s.settings_path("Dpi"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"window": {"x": 10, "y": 10, "width": 400, "height": 200, "state": "normal", "scale": scaling / 2}}))
    tk_root.deiconify()
    s.Settings(tk_root, app_name="Dpi", keys=[], remember_window=True)
    tk_root.update()
    assert abs(tk_root.winfo_width() - 800) <= 2 and abs(tk_root.winfo_height() - 400) <= 2


def test_a_damaged_window_entry_is_ignored(tk_root: tk.Tk, config: Path) -> None:
    path = Path(s.settings_path("Bad"))
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"window": {"x": "left", "width": None}}))
    settings = s.Settings(tk_root, app_name="Bad", keys=[], remember_window=True)
    assert settings.restore_window() is False


def test_maximised_state_is_stored_and_the_normal_place_is_kept(tk_root: tk.Tk, config: Path, monkeypatch) -> None:
    tk_root.deiconify()
    settings = s.Settings(tk_root, app_name="Max", keys=[], remember_window=True)
    tk_root.geometry("300x200+50+60")
    tk_root.update()
    tk_root.update()
    settings._remember_window()
    normal = dict(settings._window_state)
    monkeypatch.setattr(settings, "_is_maximised", lambda: True)
    tk_root.geometry("900x700+0+0")
    tk_root.update()
    settings._remember_window()
    assert settings._window_state["state"] == "zoomed"
    assert (settings._window_state["width"], settings._window_state["height"]) == (normal["width"], normal["height"])


def test_the_size_of_a_full_screen_is_not_remembered(tk_root: tk.Tk, config: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tk_root.deiconify()
    settings = s.Settings(tk_root, app_name="Max", keys=[], remember_window=True)
    tk_root.geometry("300x200+50+60")
    tk_root.update()
    tk_root.update()
    settings._remember_window()
    normal = dict(settings._window_state)
    real = tk_root.attributes
    monkeypatch.setattr(tk_root, "attributes", lambda *names: 1 if names == ("-fullscreen",) else real(*names))
    tk_root.geometry("900x700+0+0")
    tk_root.update()
    settings._remember_window()
    assert settings._window_state == normal
