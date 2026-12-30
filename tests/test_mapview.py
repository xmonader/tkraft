"""MapView: coordinates, panning and zooming, fetching tiles from a function or a local server, markers and shapes."""

from __future__ import annotations

import http.server
import os
import struct
import threading
import tkinter as tk
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from driving import wait_for
from tkraft import mapview, paint, theme
from tkraft.mapview import MapView, check_png, project, unproject

PNG = paint.png(256, 256, [bytes((90, 160, 90, 255)) * 256] * 256)


def plain(z: int, x: int, y: int) -> bytes:
    return PNG


def show(master: tk.Tk, source: Any = plain, width: int = 512, height: int = 384, **options: Any) -> MapView:
    master.deiconify()
    options.setdefault("center", (0.0, 0.0))
    options.setdefault("zoom", 3)
    world = MapView(master, source, width=width, height=height, **options)
    world.pack()
    master.update()
    return world


def settle(world: MapView) -> None:
    root = world._root()
    root.update()
    wait_for(root, lambda: not world.loading)
    root.update()


def count(world: MapView, tag: str) -> int:
    return len(world.find_withtag(tag))


def drag(world: MapView, start: tuple[int, int], end: tuple[int, int]) -> None:
    world.event_generate("<ButtonPress-1>", x=start[0], y=start[1])
    world.event_generate("<B1-Motion>", x=end[0], y=end[1], state=0x100)
    world.event_generate("<ButtonRelease-1>", x=end[0], y=end[1])
    world.update()


def key(world: MapView, sequence: str) -> None:
    world.focus_force()
    world.update()
    world.event_generate(sequence)
    world.update()


def test_web_mercator_and_back() -> None:
    assert project(0, 0, 0) == (128, 128)
    assert project(85.05112877980659, -180, 0) == pytest.approx((0, 0), abs=1e-6)
    assert project(90, 0, 0)[1] == pytest.approx(0, abs=1e-6)  # the pole is clamped to the edge of the map
    # the tile of Greenwich at level 10 from the OpenStreetMap wiki's formula
    x, y = project(51.4779, -0.0015, 10)
    assert (int(x // 256), int(y // 256)) == (511, 340)
    assert unproject(*project(48.8584, 2.2945, 12), 12) == pytest.approx((48.8584, 2.2945))


def test_coordinates_and_pixels(tk_root: tk.Tk) -> None:
    world = show(tk_root, center=(48.0, 2.0), zoom=6)
    assert world.to_pixels(48.0, 2.0) == pytest.approx((256, 192), abs=1)
    assert world.to_coordinates(*world.to_pixels(50.0, 4.0)) == pytest.approx((50.0, 4.0), abs=0.05)
    assert world.value == pytest.approx((48.0, 2.0), abs=0.05)


def test_dragging_moves_the_map_with_the_pointer(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    seen: list[tuple[float, float]] = []
    world.on_change = seen.append
    drag(world, (200, 200), (150, 180))
    assert world.to_pixels(0, 0) == pytest.approx((206, 172), abs=1)
    assert seen and seen[-1] == world.value


def test_wheel_zooms_at_the_pointer(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    place = world.to_coordinates(400, 100)
    world.event_generate("<Button-4>", x=400, y=100)
    world.update()
    assert world.zoom == 4 and world.to_pixels(*place) == pytest.approx((400, 100), abs=1.5)
    world.event_generate("<Button-5>", x=400, y=100)
    world.update()
    assert world.zoom == 3 and world.to_pixels(*place) == pytest.approx((400, 100), abs=2)


def test_keys_pan_and_zoom_and_levels_have_ends(tk_root: tk.Tk) -> None:
    world = show(tk_root, min_zoom=2, max_zoom=4)
    key(world, "<Right>")
    assert world.to_pixels(0, 0)[0] == pytest.approx(256 - 80, abs=1)
    key(world, "<Down>")
    assert world.to_pixels(0, 0)[1] == pytest.approx(192 - 80, abs=1)
    for _ in range(3):
        key(world, "<plus>")
    assert world.zoom == 4
    for _ in range(3):
        key(world, "<minus>")
    assert world.zoom == 2
    with pytest.raises(ValueError, match="zoom"):
        world.zoom = 5


def test_the_date_line_wraps_and_the_poles_stop(tk_root: tk.Tk) -> None:
    world = show(tk_root, center=(0, 179.9), zoom=4)
    assert world.to_pixels(0, -179.9)[0] == pytest.approx(256 + 0.2 / 360 * 4096, abs=1)  # just east of it, not a world away
    world.pan(200, 0)
    assert -180 <= world.value[1] < -160
    settle(world)
    assert {key[1] for key in world._tiles} >= {0, 15}
    world.pan(0, -100000)
    assert world.to_pixels(85.05112877980659, 0)[1] == pytest.approx(0, abs=1)
    world.pan(0, 100000)
    assert world.to_pixels(-85.05112877980659, 0)[1] == pytest.approx(384, abs=1)


def test_a_small_world_repeats_sideways_and_is_centred(tk_root: tk.Tk) -> None:
    calls: list[tuple[int, int, int]] = []

    def source(z: int, x: int, y: int) -> bytes:
        calls.append((z, x, y))
        return PNG

    world = show(tk_root, source, zoom=0)
    settle(world)
    assert calls == [(0, 0, 0)] and count(world, "tile") >= 2
    assert world.to_pixels(0, 0)[1] == pytest.approx(192, abs=1)
    world.add_marker(0, 0)
    world.update()
    assert count(world, "marker") >= 2  # one on each copy of the world


def test_only_tiles_in_view_are_fetched_on_worker_threads_within_the_limit(tk_root: tk.Tk) -> None:
    lock, now, most, calls, names = threading.Lock(), [0], [0], [], set()
    gate = threading.Event()

    def source(z: int, x: int, y: int) -> bytes:
        with lock:
            now[0] += 1
            most[0] = max(most[0], now[0])
            calls.append((z, x, y))
            names.add(threading.current_thread() is threading.main_thread())
        gate.wait(10)
        with lock:
            now[0] -= 1
        return PNG

    world = show(tk_root, source, center=(0, 0), zoom=8, parallel=3)
    wait_for(tk_root, lambda: now[0] == 3)
    assert count(world, "waiting") == len(world._visible()) and world.loading
    world.set_view((40, 100))  # far away: what waited is dropped
    tk_root.update()
    gate.set()
    settle(world)
    assert most[0] == 3 and names == {False}
    there = {key for key, _x, _y in world._visible()}
    assert there <= set(calls) and len(calls) == len(there) + 3 == len(set(calls))
    assert count(world, "tile") == len(there) and count(world, "square") == 0
    before = len(calls)
    world.pan(1, 1)
    settle(world)
    assert set(calls[before:]) <= {key for key, _x, _y in world._visible()}


def test_a_failed_tile_is_a_plain_square_and_is_tried_again_when_it_returns(tk_root: tk.Tk) -> None:
    broken = [True]

    def source(z: int, x: int, y: int) -> bytes | None:
        if broken[0]:
            raise RuntimeError("no disk")
        return PNG if x % 2 else None

    told: list[str] = []
    world = show(tk_root, source)
    world.on_tile_error = lambda z, x, y, why: told.append(why)
    world.reload()
    settle(world)
    assert count(world, "failed") == len(world._visible()) and count(world, "tile") == 0
    assert set(world.tile_errors.values()) == {"no disk"} and "no disk" in told
    broken[0] = False
    world.reload()
    settle(world)
    assert count(world, "tile") and count(world, "empty") and not count(world, "failed") and world.tile_errors == {}


@pytest.mark.parametrize(("data", "words"), [
    (b"<html>", "not a PNG"), (PNG[:16] + struct.pack(">II", 60000, 60000) + PNG[24:], "60000 by 60000"),
    (PNG + bytes(mapview.SIZE_LIMIT), "larger than"), ("text", "must be bytes")])
def test_what_is_not_a_tile_is_refused_before_it_is_decoded(data: Any, words: str) -> None:
    with pytest.raises(ValueError, match=words):
        check_png(data)


def test_a_tile_cut_short_fails_at_decoding(tk_root: tk.Tk) -> None:
    world = show(tk_root, lambda z, x, y: PNG[:60])
    settle(world)
    assert count(world, "failed") and "cannot be read" in next(iter(world.tile_errors.values()))


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []
        self.answers: list[tuple[int, dict[str, str], bytes]] = []  # used up first; then a good tile
        super().__init__(("127.0.0.1", 0), Handler)

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/{{z}}/{{x}}/{{y}}.png"


class Handler(http.server.BaseHTTPRequestHandler):
    server: Server

    def do_GET(self) -> None:
        self.server.asked.append((self.path, self.headers.get("User-Agent", "")))
        status, headers, body = self.server.answers.pop(0) if self.server.answers else (200, {}, PNG)
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[Server]:
    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mapview, "PAUSES", (0.01, 0.02))
    made = Server()
    threading.Thread(target=made.serve_forever, args=(0.05,), daemon=True).start()
    yield made
    made.shutdown()
    made.server_close()


def one_tile(master: tk.Tk, server: Server, **options: Any) -> MapView:
    """A map whose view is one tile."""
    options.setdefault("parallel", 1)
    world = show(master, server.address, 200, 200, zoom=1, center=(66.5, -90), user_agent="TkraftTests/1.0", **options)
    settle(world)
    return world


def test_tiles_come_from_the_address_with_the_user_agent(tk_root: tk.Tk, server: Server) -> None:
    world = one_tile(tk_root, server)
    assert server.asked == [("/1/0/0.png", "TkraftTests/1.0")] and count(world, "tile") == 1


@pytest.mark.parametrize(("status", "tries"), [(500, 3), (429, 3), (404, 1), (403, 1)])
def test_retries_are_for_failures_that_may_pass(tk_root: tk.Tk, server: Server, status: int, tries: int) -> None:
    server.answers = [(status, {}, b"")] * 3
    world = one_tile(tk_root, server)
    assert len(server.asked) == tries and world.tile_errors == {(1, 0, 0): f"HTTP {status}"}


def test_a_second_try_that_works_shows_the_tile(tk_root: tk.Tk, server: Server) -> None:
    server.answers = [(503, {}, b""), (200, {"Content-Length": "99999"}, PNG[:100])]
    world = one_tile(tk_root, server)
    assert len(server.asked) == 3 and count(world, "tile") == 1 and world.tile_errors == {}


@pytest.mark.parametrize("target", ["file:///etc/passwd", "ftp://127.0.0.1/x", "data:image/png;base64,AAAA"])
def test_a_redirect_leaves_http_only_for_https(tk_root: tk.Tk, server: Server, target: str) -> None:
    server.answers = [(302, {"Location": target}, b"")]
    world = one_tile(tk_root, server)
    # urllib itself refuses file and data addresses with the bare status; ftp reaches the check of this module
    words = "not http or https" if target.startswith("ftp") else "HTTP 302"
    assert len(server.asked) == 1 and words in world.tile_errors[(1, 0, 0)] and count(world, "tile") == 0


def test_an_answer_over_the_size_limit_is_refused(tk_root: tk.Tk, server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mapview, "SIZE_LIMIT", 100)
    world = one_tile(tk_root, server)
    assert "larger than 100" in world.tile_errors[(1, 0, 0)] and len(server.asked) == 1


def test_a_server_that_does_not_answer_times_out(tk_root: tk.Tk, monkeypatch: pytest.MonkeyPatch) -> None:
    import socket

    for name in ("http_proxy", "HTTP_PROXY", "all_proxy", "ALL_PROXY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(mapview, "PAUSES", ())
    with socket.socket() as silent:
        silent.bind(("127.0.0.1", 0))
        silent.listen(8)
        world = show(tk_root, f"http://127.0.0.1:{silent.getsockname()[1]}/{{z}}/{{x}}/{{y}}", 200, 200, zoom=1, center=(66.5, -90),
                     user_agent="t", timeout=0.2)
        settle(world)
        assert "timed out" in world.tile_errors[(1, 0, 0)]


def test_the_disk_cache_serves_and_a_stale_tile_is_fetched_again(tk_root: tk.Tk, server: Server, tmp_path: Path) -> None:
    one_tile(tk_root, server, cache_dir=tmp_path).destroy()
    stored = list(tmp_path.rglob("*.png"))
    assert len(stored) == 1 and stored[0].read_bytes() == PNG and not list(tmp_path.rglob("*.part"))
    one_tile(tk_root, server, cache_dir=tmp_path).destroy()
    assert len(server.asked) == 1
    os.utime(stored[0], (0, 0))
    server.answers = [(404, {}, b"")]
    world = one_tile(tk_root, server, cache_dir=tmp_path)
    assert len(server.asked) == 2 and count(world, "tile") == 1  # the old one serves while the server fails
    world.destroy()
    stored[0].write_bytes(b"rubbish")
    world = one_tile(tk_root, server, cache_dir=tmp_path)
    assert len(server.asked) == 3 and stored[0].read_bytes() == PNG


@pytest.mark.parametrize(("source", "options", "words"), [
    (None, {}, "source must be"), ("file:///tmp/{z}/{x}/{y}", {"user_agent": "a"}, "http or https"),
    ("https://host/{z}/{x}", {"user_agent": "a"}, "with"), ("https://host/{z}/{x}/{y}", {}, "user_agent"),
    ("https://host/{z}/{x}/{y}", {"user_agent": "a\nb"}, "user_agent"), (plain, {"cache_dir": "x"}, "cache_dir"),
    (plain, {"parallel": 0}, "parallel"), (plain, {"timeout": 0}, "timeout"), (plain, {"zoom": 30}, "zoom"),
    (plain, {"center": (91, 0)}, "latitude"), (plain, {"center": 5}, "center"), (plain, {"attribution": None}, "attribution")])
def test_bad_arguments(tk_root: tk.Tk, source: Any, options: dict[str, Any], words: str) -> None:
    with pytest.raises(ValueError, match=words):
        MapView(tk_root, source, **options)


def test_bad_markers_and_shapes(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    for call, words in ((lambda: world.add_marker(float("nan"), 0), "latitude"), (lambda: world.add_marker(0, None), "longitude"),
                        (lambda: world.add_line([(0, 0)]), "points"), (lambda: world.add_polygon([(0, 0), (1, 1)]), "points"),
                        (lambda: world.add_line([(0, 0), (1, 1)], width=0), "width"),
                        (lambda: world.add_marker(0, 0, colour="no such"), "colour"), (lambda: world.remove("x"), "not on this map")):
        with pytest.raises(ValueError, match=words):
            call()
    assert world.markers == [] and world.shapes == []


def test_clicking_a_marker_and_going_through_them_with_the_keys(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    first = world.add_marker(0, 0, "Here", tip="the first")
    far = world.add_marker(60, 100, "There")
    opened: list[Any] = []
    world.on_activate = opened.append
    world.update()
    drag(world, (256, 192), (257, 192))  # a shaky click is a click
    assert opened == [first] and world.chosen is first and world.value == pytest.approx((0, 0), abs=0.01)
    drag(world, (100, 100), (100, 100))
    assert opened == [first]
    key(world, "<Next>")
    assert world.chosen is far and world.value == pytest.approx((60, 100), abs=0.1)  # brought into view
    key(world, "<Return>")
    key(world, "<Next>")
    assert opened == [first, far] and world.chosen is first
    assert world._about is first and first.tip == "the first"
    key(world, "<Escape>")
    assert world.chosen is None
    world.remove(first)
    world.update()
    assert world.markers == [far]


def test_labels_lines_and_areas_are_drawn(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    world.add_marker(0, 0, "Here")
    world.add_line([(0, -20), (10, 20)])
    world.add_polygon([(-10, -10), (-10, 10), (-25, 0)], colour="#ff0000")
    world.update()
    assert "Here" in [world.itemcget(i, "text") for i in world.find_withtag("label") if world.type(i) == "text"]
    assert count(world, "shape") == 3  # a line, and the filling and edge of the area
    fill = world.shapes[1]._drawn[2][0]
    x, y = world.to_pixels(-15, 0)
    left, top = world._corner()
    assert fill[0].transparency_get(int(x + left - fill[1]), int(y + top - fill[2])) is False
    world.clear()
    world.update()
    assert count(world, "shape") == count(world, "marker") == 0


def test_a_line_over_the_date_line_takes_the_short_way(tk_root: tk.Tk) -> None:
    world = show(tk_root, center=(0, 180), zoom=4)
    line = world.add_line([(0, 170), (0, -170)])
    world.update()
    assert line.points[1][1] - line.points[0][1] == pytest.approx(20)
    assert line._drawn is not None
    image = line._drawn[2][0][0]
    assert image.width() < 300  # 20 degrees of 4096 pixels, not 340


def test_a_long_line_at_a_deep_level_is_drawn_only_near_the_view(tk_root: tk.Tk) -> None:
    world = show(tk_root, center=(0, 0), zoom=18, max_zoom=18)
    line = world.add_line([(-50, -80), (50, 80)])
    world.update()
    assert line._drawn is not None
    image = line._drawn[2][0][0]
    assert image.width() <= 1100 and image.height() <= 800
    drawn = line._drawn
    world.pan(20, 20)
    world.update()
    assert line._drawn is drawn  # a small pan uses the same picture


def test_fit_shows_everything_also_across_the_date_line(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    world.add_marker(10, 170)
    world.add_marker(-10, -170)
    world.fit()
    assert abs(world.value[1]) == pytest.approx(180, abs=0.5) and world.zoom >= 4
    for marker in world.markers:
        x, y = world.to_pixels(marker.lat, marker.lon)
        assert 30 <= x <= 482 and 30 <= y <= 354
    deeper = world.zoom
    key(world, "<Home>")
    assert world.zoom == deeper
    world.fit([(0, 0)])
    assert world.zoom == 14
    world.fit([])
    assert world.zoom == 14


def test_fit_before_the_window_is_shown_uses_the_size_it_gets(tk_root: tk.Tk) -> None:
    world = MapView(tk_root, plain)
    world.add_marker(10, 10)
    world.add_marker(-10, -10)
    world.fit()
    tk_root.geometry("1200x900")
    tk_root.deiconify()
    world.pack(fill="both", expand=True)
    tk_root.update()
    assert world.zoom == 5


def test_attribution_and_scale_are_always_on_top(tk_root: tk.Tk) -> None:
    words = "Map data: the makers of this map, who want to be named"
    world = show(tk_root, attribution=words, width=200, height=200)
    world.add_marker(*world.to_coordinates(180, 190), label="over")
    world.update()
    items = world.find_all()
    text = world.find_withtag("attribution")[0]
    assert world.itemcget(text, "text") == words
    assert items.index(text) > max(items.index(i) for i in world.find_withtag("marker"))
    left, top, right, bottom = world.bbox(text)
    assert left >= 0 and right <= 200 and bottom <= 200
    assert world.bbox("scale-back")[3] <= top + 1  # it moved up out of the way
    assert world.itemcget(world.find_withtag("scale-text")[0], "text") == "1000 km"


def test_disabled_does_not_move(tk_root: tk.Tk) -> None:
    world = show(tk_root, state="disabled")
    marker = world.add_marker(0, 0)
    opened: list[Any] = []
    world.on_activate = opened.append
    drag(world, (200, 200), (100, 100))
    drag(world, (256, 192), (256, 192))
    world.event_generate("<Button-4>", x=10, y=10)
    key(world, "<Right>")
    assert world.zoom == 3 and world.value == pytest.approx((0, 0), abs=0.01) and opened == [] and count(world, "veil") == 1
    world.configure(state="normal")
    drag(world, (256, 192), (256, 192))
    assert opened == [marker]


@pytest.mark.parametrize(("style", "mode", "contrast"), [("modern", "dark", "normal"), ("win95", "light", "normal"),
                                                         ("beos", "light", "normal"), ("modern", "light", "high")])
def test_styles_scale_and_a_clean_end_with_requests_on_the_way(tk_root: tk.Tk, style: str, mode: str, contrast: str) -> None:
    errors: list[BaseException] = []
    tk_root.report_callback_exception = lambda kind, error, trace: errors.append(error)  # type: ignore[method-assign]
    tk_root.tk.call("tk", "scaling", 2.0)
    theme.attach(tk_root, {"style": style, "mode": mode, "contrast": contrast})
    gate = threading.Event()

    def source(z: int, x: int, y: int) -> bytes:
        gate.wait(10)
        return PNG

    world = show(tk_root, source, attribution="map")
    world.add_marker(0, 0, "a")
    world.add_polygon([(0, 0), (10, 10), (0, 10)])
    world.update()
    theme.get(tk_root).set_mode("light")
    world.destroy()
    gate.set()
    for thread in threading.enumerate():
        if thread.name == "mapview-tiles":
            thread.join(10)
            assert not thread.is_alive()
    for _ in range(10):
        tk_root.update()
    assert errors == []


def test_the_body_of_a_redirect_is_never_read() -> None:
    """urllib reads all of a redirect's body into memory before it follows: a hostile one has no end."""
    import io
    import urllib.request

    body = io.BytesIO(b"x" * 100)
    request = urllib.request.Request("http://127.0.0.1/1.png")
    mapview._Redirects().redirect_request(request, body, 302, "Found", {}, "http://127.0.0.1/2.png")
    assert body.closed


def test_longitudes_of_many_turns_are_taken_round_the_world(tk_root: tk.Tk) -> None:
    world = show(tk_root)
    marker = world.add_marker(0.0, 1e308)
    assert -180 <= marker.lon <= 360
    world.set_view((0.0, -1e308))
    world.update()
    assert -180 <= world.value[1] <= 180
    assert world.add_marker(0.0, 190.0).lon == 190.0


def test_a_cache_that_cannot_be_cleared_does_not_ask_for_ever(tk_root: tk.Tk, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A stored tile that Tk cannot decode, in a folder that is read only."""
    bad = PNG[:33] + b"\0" * 40
    world = show(tk_root, "http://127.0.0.1:9/{z}/{x}/{y}.png", user_agent="test", cache_dir=tmp_path, zoom=0, width=256, height=256)
    assert world._web is not None
    stored = world._web.file((0, 0, 0))
    assert stored is not None
    stored.parent.mkdir(parents=True)
    stored.write_bytes(bad)

    def read_only(*_a: Any, **_k: Any) -> None:
        raise PermissionError(13, "read only")

    monkeypatch.setattr(Path, "unlink", read_only)
    world.reload()
    wait_for(tk_root, lambda: (0, 0, 0) in world.tile_errors)
