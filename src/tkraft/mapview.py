"""MapView: a map made of Web Mercator tiles, with markers, lines and areas. Standard library only.

    world = MapView(parent, "https://tiles.your-server.net/{z}/{x}/{y}.png",
                    user_agent="TrailBook/2.1 (help@your-server.net)", attribution="Map data: OpenStreetMap contributors")
    world.add_marker(48.8584, 2.2945, "Tower", tip="Open 9:30 to 23:45")
    world.add_line([(48.85, 2.29), (48.86, 2.34)])
    world.fit()

There is no default server: the program says where the tiles come from. ``source`` is a URL template with ``{z}``,
``{x}`` and ``{y}``, or a function ``source(z, x, y)`` that returns the bytes of a 256 by 256 PNG, or None where there
is no tile. It is called on worker threads. Public servers, OpenStreetMap among them, have a usage policy: they ask for
attribution on the map and a User-Agent that names the program and a way to reach you, limit parallel requests and
forbid bulk downloads. Read the policy of the server you use; ``user_agent`` and ``attribution`` are yours to give.

Tiles are fetched on at most ``parallel`` threads, with a time limit, a size limit and retries with growing pauses, and
kept in memory and, with ``cache_dir``, on disk. A tile that fails is a plain square and is tried again when it comes
back into view or after ``reload()``. Requests for tiles that left the view are dropped.

Mouse: drag to pan, wheel to zoom at the pointer, double click to zoom in (with Shift, out), click a marker. Keys:
arrows pan, + and - zoom, Home shows everything that was added, Page Up and Page Down go from marker to marker, Enter
opens the chosen one, Escape chooses none.

Tiles are drawn pixel for pixel, so on a display with a high scale the map's own letters are small. Markers, lines and
text follow the scale.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import http.client
import math
import os
import struct
import tempfile
import threading
import time
import tkinter as tk
import urllib.error
import urllib.request
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from . import ctl as ctl
from . import look as look
from . import paint as paint
from . import tooltip as tooltips
from .thread import Dispatcher

TILE = 256
MAX_LATITUDE = 85.05112877980659  # where the square world of Web Mercator ends
EARTH = 40_075_016.686  # metres round the equator
MAX_ZOOM = 22
SIZE_LIMIT = 2 * 1024 * 1024  # bytes of one tile
MEMORY_TILES = 384
PAUSES = (0.5, 2.0)  # seconds before the second and the third attempt
LONGEST_WAIT = 30.0  # the most a server's Retry-After is followed
DISK_DAYS = 30  # a tile on disk older than this is fetched again; the old one serves while that fails
MAX_POINTS = 100_000
PAN = 80  # design pixels an arrow key moves the map
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"

Key = tuple[int, int, int]


def _degrees(value: Any, name: str, limit: float | None = None) -> float:
    number = ctl.number(value, name) if not isinstance(value, str) else math.nan
    if not math.isfinite(number) or (limit is not None and abs(number) > limit):
        raise ValueError(f"{name} must be a number" + (f" from {-limit:g} to {limit:g}" if limit else "") + f", not {value!r}")
    return number


def _coordinates(point: Any, name: str = "point") -> tuple[float, float]:
    try:
        lat, lon = point
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a (latitude, longitude) pair, not {point!r}") from None
    lat, lon = _degrees(lat, "latitude", 90), _degrees(lon, "longitude")
    if abs(lon) > 360:  # many turns round the world: huge numbers would overflow the pixels
        lon = (lon + 180) % 360 - 180
    return lat, lon


def project(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """The pixel of the whole world at ``zoom`` where a place is, from the top left corner of the map."""
    size = TILE * 2 ** zoom
    angle = math.radians(max(-MAX_LATITUDE, min(MAX_LATITUDE, lat)))
    return (lon + 180) / 360 * size, (1 - math.asinh(math.tan(angle)) / math.pi) / 2 * size


def unproject(x: float, y: float, zoom: int) -> tuple[float, float]:
    """The latitude and longitude (from -180 up to 180) of a pixel of the world."""
    size = TILE * 2 ** zoom
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * max(0.0, min(size, y)) / size))))
    return lat, (x / size * 360) % 360 - 180


def check_png(data: Any) -> bytes:
    """The bytes of a tile, or ValueError when they are not a PNG of the right size."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError(f"a tile must be bytes, not {type(data).__name__}")
    if len(data) > SIZE_LIMIT:
        raise ValueError(f"the tile is larger than {SIZE_LIMIT} bytes")
    if len(data) < 24 or bytes(data[:8]) != PNG_SIGNATURE or bytes(data[12:16]) != b"IHDR":
        raise ValueError("the tile is not a PNG picture")
    width, height = struct.unpack(">II", bytes(data[16:24]))
    if (width, height) != (TILE, TILE):  # checked before decoding: a small file can claim a huge picture
        raise ValueError(f"the tile is {width} by {height} pixels, not {TILE} by {TILE}")
    return bytes(data)


class _Permanent(Exception):
    """A failure that asking again will not mend."""


class _Later(Exception):
    """A failure worth another try, after at least ``wait`` seconds."""

    def __init__(self, message: str, wait: float = 0.0) -> None:
        super().__init__(message)
        self.wait = wait


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request: Any, stream: Any, code: int, message: str, headers: Any, newurl: str) -> Any:
        if urlsplit(newurl).scheme.lower() not in ("http", "https"):
            raise _Permanent(f"the server sends on to {newurl!r}, which is not http or https")
        stream.close()  # urllib would read all of this body into memory, and it has no limit
        return super().redirect_request(request, stream, code, message, headers, newurl)


def _opener() -> urllib.request.OpenerDirector:
    """urllib with http and https only: its usual opener would also read files, ftp and data addresses."""
    opener = urllib.request.OpenerDirector()
    for handler in (urllib.request.ProxyHandler(), urllib.request.UnknownHandler(), urllib.request.HTTPHandler(),
                    urllib.request.HTTPSHandler(), urllib.request.HTTPDefaultErrorHandler(), _Redirects(),
                    urllib.request.HTTPErrorProcessor()):
        opener.add_handler(handler)
    return opener


class _Web:
    """Tiles from a URL template, with the disk cache."""

    def __init__(self, template: str, user_agent: str, timeout: float, cache_dir: Path | None) -> None:
        self.template, self.user_agent, self.timeout = template, user_agent, timeout
        self.folder = None if cache_dir is None else cache_dir / hashlib.sha256(template.encode()).hexdigest()[:16]
        self.opener = _opener()
        self.disk_problem = ""

    def file(self, key: Key) -> Path | None:
        return None if self.folder is None else self.folder / str(key[0]) / str(key[1]) / f"{key[2]}.png"

    def _stored(self, key: Key) -> tuple[bytes | None, bool]:
        """What the disk holds and whether it is still fresh."""
        path = self.file(key)
        if path is None:
            return None, False
        try:
            with open(path, "rb") as handle:
                data = handle.read(SIZE_LIMIT + 1)
            return check_png(data), time.time() - path.stat().st_mtime < DISK_DAYS * 86400
        except (OSError, ValueError):
            return None, False

    def _store(self, key: Key, data: bytes) -> None:
        path = self.file(key)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".part")
            try:
                with os.fdopen(handle, "wb") as out:
                    out.write(data)
                os.replace(temporary, path)  # a reader never sees half a tile
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        except OSError as error:  # a full or read only disk: the map still works
            self.disk_problem = f"tiles are not kept on disk: {error}"

    def __call__(self, key: Key) -> bytes:
        stored, fresh = self._stored(key)
        if stored is not None and fresh:
            return stored
        try:
            data = self._ask(key)
        except (_Permanent, _Later):
            if stored is not None:
                return stored
            raise
        self._store(key, data)
        return data

    def _ask(self, key: Key) -> bytes:
        z, x, y = key
        url = self.template.replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
        request = urllib.request.Request(url, headers={"User-Agent": self.user_agent})
        deadline = time.monotonic() + self.timeout
        try:
            with self.opener.open(request, timeout=self.timeout) as answer:
                parts, total = [], 0
                while True:
                    part = answer.read1(65536)
                    if not part:
                        break
                    total += len(part)
                    if total > SIZE_LIMIT:
                        raise _Permanent(f"the tile is larger than {SIZE_LIMIT} bytes")
                    if time.monotonic() > deadline:  # a server that sends a byte now and then
                        raise _Later("the server is too slow")
                    parts.append(part)
                length = answer.headers.get("Content-Length")
                if length and length.isdigit() and total < int(length):
                    raise _Later("the answer was cut short")
        except urllib.error.HTTPError as error:
            error.close()
            if error.code == 429 or error.code >= 500:
                wait = error.headers.get("Retry-After", "")
                raise _Later(f"HTTP {error.code}", min(LONGEST_WAIT, float(wait)) if wait.isdigit() else 0.0) from None
            raise _Permanent(f"HTTP {error.code}") from None
        except (OSError, http.client.HTTPException) as error:
            raise _Later(str(getattr(error, "reason", error) or type(error).__name__)) from None
        except ValueError as error:
            raise _Permanent(str(error)) from None
        try:
            return check_png(b"".join(parts))
        except ValueError as error:
            raise _Permanent(str(error)) from None


class _Loader:
    """A queue of wanted tiles and up to ``parallel`` threads that fetch them. A thread ends when the queue is empty."""

    def __init__(self, fetch: Callable[[Key], bytes | None], parallel: int, done: Callable[[Key, bytes | None, str], Any]) -> None:
        self.fetch, self.parallel, self.done = fetch, parallel, done
        self.condition = threading.Condition()
        self.queue: collections.deque[Key] = collections.deque()
        self.wanted: set[Key] = set()
        self.busy: set[Key] = set()  # taken by a thread, or finished and not yet seen by the window
        self.threads = 0
        self.closed = False

    def want(self, keys: Sequence[Key]) -> None:
        """Fetch these, in this order; what was waiting and is not among them is forgotten."""
        with self.condition:
            if self.closed:
                return
            self.wanted = set(keys)
            self.queue = collections.deque(key for key in keys if key not in self.busy)
            self.condition.notify_all()
            start = min(self.parallel - self.threads, len(self.queue))
            self.threads += max(0, start)
        for _ in range(start):
            threading.Thread(target=self._work, name="mapview-tiles", daemon=True).start()

    def finished(self, key: Key) -> None:
        with self.condition:
            self.busy.discard(key)

    def close(self) -> None:
        with self.condition:
            self.closed = True
            self.queue.clear()
            self.wanted = set()
            self.condition.notify_all()

    def _work(self) -> None:
        while True:
            with self.condition:
                if self.closed or not self.queue:
                    self.threads -= 1
                    return
                key = self.queue.popleft()
                self.busy.add(key)
            self._one(key)

    def _dropped(self, key: Key) -> bool:
        return self.closed or key not in self.wanted

    def _one(self, key: Key) -> None:
        for pause in (*PAUSES, None):
            try:
                self.done(key, self.fetch(key), "")
                return
            except _Later as error:
                if pause is None:
                    self.done(key, None, str(error))
                    return
                with self.condition:
                    if self.condition.wait_for(lambda: self._dropped(key), timeout=max(pause, error.wait)):
                        break
            except Exception as error:  # noqa: BLE001 - whatever a source raises, the tile has failed
                self.done(key, None, str(error) or type(error).__name__)
                return
        self.done(key, None, "dropped")


class Marker:
    """A place on the map, made by ``MapView.add_marker``."""

    def __init__(self, lat: float, lon: float, label: str, tip: str, colour: str, data: Any) -> None:
        self.lat, self.lon, self.label, self.tip, self.colour, self.data = lat, lon, label, tip, colour, data

    def __repr__(self) -> str:
        return f"Marker({self.lat:g}, {self.lon:g}, {self.label!r})"


class Shape:
    """A line or an area, made by ``add_line`` or ``add_polygon``."""

    def __init__(self, points: list[tuple[float, float]], closed: bool, colour: str, width: float, fill: bool) -> None:
        self.points, self.closed, self.colour, self.width, self.fill = points, closed, colour, width, fill
        self._drawn: tuple[Any, tuple[float, float, float, float], list[tuple[tk.PhotoImage, float, float]]] | None = None


def _unwrapped(points: Sequence[tuple[float, float]]) -> list[tuple[float, float]]:
    """Longitudes changed by whole turns, so that each step takes the short way round the world."""
    out: list[tuple[float, float]] = []
    for lat, lon in points:
        if out:
            lon = out[-1][1] + (lon - out[-1][1] + 180) % 360 - 180
        out.append((lat, lon))
    return out


def _clip(a: tuple[float, float], b: tuple[float, float], box: tuple[float, float, float, float]) -> tuple[Any, Any] | None:
    """The part of a segment inside a rectangle."""
    (x0, y0), (x1, y1) = a, b
    low, high, dx, dy = 0.0, 1.0, x1 - x0, y1 - y0
    for step, room in ((-dx, x0 - box[0]), (dx, box[2] - x0), (-dy, y0 - box[1]), (dy, box[3] - y0)):
        if step == 0:
            if room < 0:
                return None
        elif step < 0:
            low = max(low, room / step)
        else:
            high = min(high, room / step)
    if low > high:
        return None
    return (x0 + low * dx, y0 + low * dy), (x0 + high * dx, y0 + high * dy)


def _fill_png(width: int, height: int, points: Sequence[tuple[float, float]], colour: tuple[int, int, int], alpha: int) -> bytes:
    """An area as a picture, whole runs at a time: smoothing every pixel in Python takes seconds for a large one."""
    edges = [(a, b) for a, b in zip(points, [*points[1:], points[0]]) if a[1] != b[1]]
    pixel, empty = bytes((*colour, alpha)), bytes(width * 4)
    starts: list[list[Any]] = [[] for _ in range(height)]
    for a, b in edges:
        top, bottom = sorted((a[1], b[1]))
        for row in range(max(0, math.ceil(top - 0.5)), min(height, math.ceil(bottom - 0.5))):
            starts[row].append(a[0] + (row + 0.5 - a[1]) * (b[0] - a[0]) / (b[1] - a[1]))
    rows = []
    for crossings in starts:
        if not crossings:
            rows.append(empty)
            continue
        line = bytearray(empty)
        crossings.sort()
        for left, right in zip(crossings[::2], crossings[1::2]):
            first, last = max(0, round(left)), min(width, round(right))
            if last > first:
                line[first * 4:last * 4] = pixel * (last - first)
        rows.append(bytes(line))
    return paint.png(width, height, rows)


class MapView(ctl.Control):
    """A map from tiles. See the module text."""

    default_size = (480, 320)

    def __init__(
        self,
        master: tk.Misc,
        source: str | Callable[[int, int, int], bytes | None],
        center: tuple[float, float] = (20.0, 0.0),
        zoom: int = 2,
        min_zoom: int = 0,
        max_zoom: int = 19,
        attribution: str = "",
        user_agent: str = "",
        cache_dir: str | os.PathLike[str] | None = None,
        parallel: int = 2,
        timeout: float = 10.0,
        state: str = "normal",
        **options: Any,
    ) -> None:
        lowest = ctl.whole(min_zoom, "min_zoom", 0, MAX_ZOOM)
        highest = ctl.whole(max_zoom, "max_zoom", lowest, MAX_ZOOM)
        self.min_zoom, self.max_zoom = lowest, highest
        self._zoom = ctl.whole(zoom, "zoom", lowest, highest)
        lat, lon = _coordinates(center, "center")
        if not isinstance(attribution, str):
            raise ValueError(f"attribution must be text, not {attribution!r}")
        parallel = ctl.whole(parallel, "parallel", 1, 16)
        timeout = ctl.number(timeout, "timeout")
        if not 0 < timeout <= 300:
            raise ValueError(f"timeout must be more than 0 and at most 300 seconds, not {timeout!r}")
        self._web: _Web | None = None
        if isinstance(source, str):
            parts = urlsplit(source)
            if parts.scheme.lower() not in ("http", "https") or not parts.netloc or not all(f"{{{n}}}" in source for n in "zxy"):
                raise ValueError(f"source must be an http or https address with {{z}}, {{x}} and {{y}}, or a function, not {source!r}")
            if not isinstance(user_agent, str) or not user_agent.strip() or any(ord(c) < 32 or ord(c) > 126 for c in user_agent):
                raise ValueError(f"user_agent must name your program in plain letters, not {user_agent!r}")
            folder = None if cache_dir is None else Path(cache_dir).expanduser()
            self._web = _Web(source, user_agent, timeout, folder)
            fetch: Callable[[Key], bytes | None] = self._web
        elif callable(source):
            if cache_dir is not None:
                raise ValueError("cache_dir is for a source that is an address; a function keeps its own tiles")
            function = source

            def fetch(key: Key) -> bytes | None:
                try:
                    data = function(*key)
                    return None if data is None else check_png(data)
                except OSError as error:
                    raise _Later(str(error)) from None

        else:
            raise ValueError(f"source must be an address or a function (z, x, y), not {source!r}")
        self.attribution = attribution
        self.markers: list[Marker] = []
        self.shapes: list[Shape] = []
        self.on_activate: Callable[[Marker], Any] | None = None
        self.on_tile_error: Callable[[int, int, int, str], Any] | None = None
        self._x, self._y = project(lat, lon, self._zoom)  # the world pixel in the middle of the view
        self._tiles: collections.OrderedDict[Key, tk.PhotoImage | None] = collections.OrderedDict()  # None: no tile here
        self._failed: dict[Key, str] = {}
        self._chosen: Marker | None = None
        self._about: Marker | None = None  # the marker the tip is about
        self._grab: tuple[int, int, float, float] | None = None
        self._moved = False
        self._refit: list[tuple[float, float]] | None = None
        self._size = (0, 0)
        super().__init__(master, state=state, **options)
        self._dispatcher = Dispatcher.of(self)
        self._loader = _Loader(fetch, parallel, lambda key, data, error: self._dispatcher.post(self._tile_done, key, data, error))
        self._tip = tooltips.Tooltip(self, lambda: self._about.tip if self._about is not None else "", area=self._tip_area)
        for sequence, call in (("<ButtonPress-1>", self._press), ("<B1-Motion>", self._drag), ("<ButtonRelease-1>", self._release),
                               ("<Double-Button-1>", self._double), ("<Motion>", self._motion), ("<Leave>", lambda _e: self._point(None)),
                               ("<MouseWheel>", self._wheel), ("<Button-4>", self._wheel), ("<Button-5>", self._wheel),
                               ("<Key>", self._key), ("<Configure>", self._resized)):
            self.listen(sequence, call)
        self.listen("<Destroy>", self._closed)
        self._clamp()

    # -- where things are -----------------------------------------------------------------------------------------

    def _view_size(self) -> tuple[int, int]:
        width, height = self.winfo_width(), self.winfo_height()
        if width < 4 or height < 4:
            width, height = int(self.cget("width")), int(self.cget("height"))
        return width, height

    def _world(self) -> int:
        return TILE * 2 ** self._zoom

    def _clamp(self) -> None:
        """Keep the view on the world: round it goes sideways, and stops at the poles."""
        size, height = self._world(), self._view_size()[1]
        self._x %= size
        self._y = size / 2 if size <= height else max(height / 2, min(size - height / 2, self._y))

    def _corner(self) -> tuple[int, int]:
        """The world pixel at the top left of the view."""
        width, height = self._view_size()
        return round(self._x - width / 2), round(self._y - height / 2)

    def to_pixels(self, lat: float, lon: float) -> tuple[float, float]:
        """Where a place is on the widget (the copy nearest to the middle), which may be outside the view."""
        lat, lon = _coordinates((lat, lon))
        x, y = project(lat, lon, self._zoom)
        size = self._world()
        x = self._x + (x - self._x + size / 2) % size - size / 2
        left, top = self._corner()
        return x - left, y - top

    def to_coordinates(self, x: float, y: float) -> tuple[float, float]:
        """The latitude and longitude of a point of the widget."""
        left, top = self._corner()
        return unproject(left + ctl.number(x, "x"), top + ctl.number(y, "y"), self._zoom)

    # -- the view ---------------------------------------------------------------------------------------------------

    @property
    def value(self) -> tuple[float, float]:
        """The latitude and longitude in the middle."""
        return unproject(self._x, self._y, self._zoom)

    @value.setter
    def value(self, center: tuple[float, float]) -> None:
        self.set_view(center)

    @property
    def zoom(self) -> int:
        return self._zoom

    @zoom.setter
    def zoom(self, zoom: int) -> None:
        self.set_view(zoom=zoom)

    def set_view(self, center: tuple[float, float] | None = None, zoom: int | None = None) -> None:
        """Show the place ``center`` at the level ``zoom``; what is not given stays."""
        new = self._zoom if zoom is None else ctl.whole(zoom, "zoom", self.min_zoom, self.max_zoom)
        lat, lon = self.value if center is None else _coordinates(center, "center")
        self._refit = None
        self._go(*project(lat, lon, new), new)

    def _go(self, x: float, y: float, zoom: int) -> None:
        before = (self._x, self._y, self._zoom)
        self._x, self._y, self._zoom = x, y, zoom
        self._clamp()
        if (self._x, self._y, self._zoom) != before:
            self._tip.hide()
            self.invalidate()
            self._changed()

    def pan(self, dx: float, dy: float) -> None:
        """Move the view by screen pixels: positive is east and south."""
        self._refit = None
        self._go(self._x + ctl.number(dx, "dx"), self._y + ctl.number(dy, "dy"), self._zoom)

    def zoom_at(self, x: float, y: float, zoom: int) -> None:
        """Change the level and keep the place under the widget point ``x``, ``y`` where it is."""
        zoom = max(self.min_zoom, min(self.max_zoom, zoom))
        if zoom == self._zoom:
            return
        left, top = self._corner()
        factor = 2 ** (zoom - self._zoom)
        width, height = self._view_size()
        self._refit = None
        self._go((left + x) * factor - x + width / 2, (top + y) * factor - y + height / 2, zoom)

    def fit(self, points: Iterable[tuple[float, float]] | None = None, padding: int = 32) -> None:
        """Show all of ``points``, or without them every marker, line and area, as large as they fit."""
        if points is None:
            found = [(m.lat, m.lon) for m in self.markers] + [p for shape in self.shapes for p in shape.points]
        else:
            found = [_coordinates(point) for point in points]
        padding = ctl.whole(padding, "padding", 0)
        if not found:
            return
        lons = sorted(lon % 360 for _lat, lon in found)
        gaps = [(lons[(i + 1) % len(lons)] - lon) % 360 for i, lon in enumerate(lons)]
        widest = max(range(len(lons)), key=gaps.__getitem__)  # the view is what is left of the widest empty stretch
        west = lons[(widest + 1) % len(lons)]
        span = (lons[widest] - west) % 360
        top = project(max(lat for lat, _lon in found), 0, 0)[1]
        bottom = project(min(lat for lat, _lon in found), 0, 0)[1]
        width, height = self._view_size()
        room = max(1, width - 2 * self.px(padding)), max(1, height - 2 * self.px(padding))
        zoom = min(self.max_zoom, 14) if len(set(found)) == 1 else self.max_zoom
        zoom = max(zoom, self.min_zoom)
        while zoom > self.min_zoom and (span / 360 * TILE * 2 ** zoom > room[0] or (bottom - top) * 2 ** zoom > room[1]):
            zoom -= 1
        size = TILE * 2 ** zoom
        waiting = found if self.winfo_width() < 4 else None
        self._go(((west + span / 2 + 180) % 360) / 360 * size, (top + bottom) / 2 * 2 ** zoom, zoom)
        self._refit = waiting  # asked before the widget had its size: fit again when it has one

    def _resized(self, event: tk.Event) -> None:
        if (event.width, event.height) == self._size:
            return
        self._size = (event.width, event.height)
        if self._refit is not None:
            self.fit(self._refit)
            self._refit = None
        self._clamp()
        self.invalidate()

    # -- markers and shapes -----------------------------------------------------------------------------------------

    def add_marker(self, lat: float, lon: float, label: str = "", tip: str = "", colour: str = "accent", data: Any = None) -> Marker:
        lat, lon = _coordinates((lat, lon))
        marker = Marker(lat, lon, str(label), str(tip), self._checked_colour(colour), data)
        self.markers.append(marker)
        self.invalidate()
        return marker

    def add_line(self, points: Iterable[tuple[float, float]], colour: str = "accent", width: float = 3) -> Shape:
        return self._add_shape(points, False, colour, width, False)

    def add_polygon(self, points: Iterable[tuple[float, float]], colour: str = "accent", width: float = 2, fill: bool = True) -> Shape:
        return self._add_shape(points, True, colour, width, bool(fill))

    def _add_shape(self, points: Iterable[Any], closed: bool, colour: str, width: float, fill: bool) -> Shape:
        found = [_coordinates(point) for point in points]
        least = 3 if closed else 2
        if not least <= len(found) <= MAX_POINTS:
            raise ValueError(f"points must be {least} to {MAX_POINTS} places, not {len(found)}")
        width = ctl.number(width, "width")
        if not 0 < width <= 40:
            raise ValueError(f"width must be more than 0 and at most 40, not {width!r}")
        shape = Shape(_unwrapped(found), closed, self._checked_colour(colour), width, fill)
        self.shapes.append(shape)
        self.invalidate()
        return shape

    def _checked_colour(self, colour: str) -> str:
        if colour in look.colours(self):
            return colour
        try:
            self.winfo_rgb(colour)
        except (tk.TclError, TypeError):
            raise ValueError(f"colour must be a role of the theme or a colour Tk knows, not {colour!r}") from None
        return colour

    def remove(self, item: Marker | Shape) -> None:
        if isinstance(item, Marker) and item in self.markers:
            self.markers.remove(item)
            if item is self._chosen:
                self._chosen = None
            if item is self._about:
                self._point(None)
        elif isinstance(item, Shape) and item in self.shapes:
            self.shapes.remove(item)
        else:
            raise ValueError(f"not on this map: {item!r}")
        self.invalidate()

    def clear(self) -> None:
        """Take away all markers, lines and areas."""
        self._point(None)
        self._chosen = None
        self.markers.clear()
        self.shapes.clear()
        self.invalidate()

    @property
    def chosen(self) -> Marker | None:
        return self._chosen

    @property
    def tile_errors(self) -> dict[Key, str]:
        """Why each tile that failed did, by ``(z, x, y)``."""
        return dict(self._failed)

    @property
    def loading(self) -> bool:
        """Whether tiles in view are still on the way."""
        return any(key not in self._tiles and key not in self._failed for key, _x, _y in self._visible())

    # -- tiles ------------------------------------------------------------------------------------------------------

    def _visible(self) -> list[tuple[Key, int, int]]:
        """The tiles in view and where each stands on the widget."""
        width, height = self._view_size()
        left, top = self._corner()
        count = 2 ** self._zoom
        return [((self._zoom, column % count, row), column * TILE - left, row * TILE - top)
                for row in range(max(0, top // TILE), min(count, (top + height - 1) // TILE + 1))
                for column in range(left // TILE, (left + width - 1) // TILE + 1)]

    def reload(self) -> None:
        """Forget the tiles and ask for them again."""
        self._tiles.clear()
        self._failed.clear()
        self.invalidate()

    def _tile_done(self, key: Key, data: bytes | None, error: str) -> None:
        if not look.alive(self):
            return
        self._loader.finished(key)
        if error == "dropped":
            self.invalidate()  # asked for again if it has come back into view
            return
        image = None
        if not error and data is not None:
            try:
                image = tk.PhotoImage(master=self, data=data, format="png")
            except tk.TclError as problem:
                error = f"the tile cannot be read: {problem}"
                path = None if self._web is None else self._web.file(key)
                if path is not None:
                    with contextlib.suppress(OSError):
                        path.unlink(missing_ok=True)
        if error:
            self._failed[key] = error
            if self.on_tile_error is not None:
                self.on_tile_error(*key, error)
        else:
            self._tiles[key] = image
            while len(self._tiles) > max(MEMORY_TILES, 2 * len(self._visible())):
                self._tiles.popitem(last=False)
        if look.alive(self):
            self.invalidate()

    # -- drawing ----------------------------------------------------------------------------------------------------

    def _ink_of(self, colour: str, palette: dict[str, str]) -> str:
        found = palette.get(colour) or colour
        return look.legible(self, found, [palette["surface"]], 3.0) if self.enabled else palette["text_disabled"]

    def draw(self, width: int, height: int, palette: dict[str, str]) -> None:
        self._clamp()
        self._draw_tiles(palette)
        for shape in self.shapes:
            self._draw_shape(shape, width, height, palette)
        for marker in self.markers:
            self._draw_marker(marker, width, height, palette)
        if not self.enabled:
            veil = paint.png(width, height, [bytes((*paint.rgb(self, palette["surface"]), 128)) * width] * height)
            self.stamp(tk.PhotoImage(master=self, data=veil, format="png"), 0, 0, tags="veil")
        self._draw_marks(width, height, palette)
        if self._focused and self.enabled:
            thick = look.focus_width(self)
            self.create_rectangle(thick // 2, thick // 2, width - (thick + 1) // 2, height - (thick + 1) // 2, width=thick,
                                  outline=look.style_colour(self, "focus", palette["accent"]), tags="ring")

    def _draw_tiles(self, palette: dict[str, str]) -> None:
        wanted: list[tuple[float, Key]] = []
        visible = self._visible()
        width, height = self._view_size()
        seen = {key for key, _x, _y in visible}
        self._failed = {key: why for key, why in self._failed.items() if key in seen}  # tried again when it returns
        for key, x, y in visible:
            image = self._tiles.get(key)
            if image is not None:
                self._tiles.move_to_end(key)
                self.stamp(image, x, y, tags="tile")
                continue
            state = "failed" if key in self._failed else "empty" if key in self._tiles else "waiting"
            self.create_rectangle(x, y, x + TILE - 1, y + TILE - 1, fill=palette["surface_alt"], outline=palette["border"],
                                  tags=("square", state))
            if state == "waiting":
                wanted.append((math.hypot(x + TILE / 2 - width / 2, y + TILE / 2 - height / 2), key))
        self._loader.want(list(dict.fromkeys(key for _far, key in sorted(wanted))))

    def _render(self, shape: Shape, ring: list[tuple[float, float]], region: tuple[float, float, float, float],
                colour: str) -> list[tuple[tk.PhotoImage, float, float]]:
        """Pictures of the part of a shape inside ``region``, each with its place in world pixels."""
        thick = max(1.0, shape.width * self.px(100) / 100)
        line = [*ring, ring[0]] if shape.closed else ring
        parts = [part for a, b in zip(line, line[1:]) if (part := _clip(a, b, region)) is not None]
        made: list[tuple[tk.PhotoImage, float, float]] = []
        left = max(region[0], min(p[0] for p in ring) - thick)
        top = max(region[1], min(p[1] for p in ring) - thick)
        wide = math.ceil(min(region[2], max(p[0] for p in ring) + thick) - left)
        high = math.ceil(min(region[3], max(p[1] for p in ring) + thick) - top)
        if wide <= 0 or high <= 0:
            return made
        left, top = math.floor(left), math.floor(top)
        if shape.fill:
            data = _fill_png(wide, high, [(x - left, y - top) for x, y in ring], paint.rgb(self, colour), 70)
            made.append((tk.PhotoImage(master=self, data=data, format="png"), left, top))
        if parts:
            strokes = [([(a[0] - left, a[1] - top), (b[0] - left, b[1] - top)], thick, colour) for a, b in parts]
            joined = [strokes[0]]
            for points, _thick, _colour in strokes[1:]:  # one line where one segment goes on into the next
                if joined[-1][0][-1] == points[0]:
                    joined[-1][0].append(points[1])
                else:
                    joined.append((points, thick, colour))
            data = paint.png(wide, high, []) if not joined else paint.strokes_png(self, wide, high, joined)
            made.append((tk.PhotoImage(master=self, data=data, format="png"), left, top))
        return made

    def _draw_shape(self, shape: Shape, width: int, height: int, palette: dict[str, str]) -> None:
        colour = self._ink_of(shape.colour, palette)
        size = self._world()
        ring: list[tuple[float, float]] = []
        for lat, lon in shape.points:
            x, y = project(lat, lon, self._zoom)
            if not ring or abs(x - ring[-1][0]) >= 1 or abs(y - ring[-1][1]) >= 1:  # nearer points draw the same pixels
                ring.append((x, y))
        if len(ring) < 2:
            return
        west, east = min(p[0] for p in ring), max(p[0] for p in ring)
        left, top = self._corner()
        for turn in range(math.floor((left - east) / size), math.ceil((left + width - west) / size) + 1):
            view = (left - turn * size, top, left - turn * size + width, top + height)
            if view[2] < west - 40 or view[0] > east + 40:
                continue
            drawn = shape._drawn
            key = (self._zoom, colour, turn, self.px(100))
            if drawn is None or drawn[0] != key or not (
                    drawn[1][0] <= view[0] and drawn[1][1] <= view[1] and drawn[1][2] >= view[2] and drawn[1][3] >= view[3]):
                region = (view[0] - width // 2, view[1] - height // 2, view[2] + width // 2, view[3] + height // 2)
                drawn = shape._drawn = (key, region, self._render(shape, ring, region, colour))
            for image, x, y in drawn[2]:
                self.stamp(image, x + turn * size - left, y - top, tags="shape")

    def _marker_places(self, marker: Marker) -> list[tuple[float, float]]:
        """Where a marker is on the widget: more than once when the world is narrower than the view."""
        x, y = project(marker.lat, marker.lon, self._zoom)
        size, width = self._world(), self._view_size()[0]
        left, top = self._corner()
        reach = self.px(20)
        return [(x + turn * size - left, y - top)
                for turn in range(math.ceil((left - reach - x) / size), math.floor((left + width + reach - x) / size) + 1)]

    def _draw_marker(self, marker: Marker, width: int, height: int, palette: dict[str, str]) -> None:
        colour = self._ink_of(marker.colour, palette)
        radius = self.px(9 if marker is self._chosen else 7)
        for x, y in self._marker_places(marker):
            if not -radius < y < height + radius:
                continue
            if marker is self._chosen:
                self.disc(x, y, radius + self.px(4), outline=self._ink_of("text", palette), width=self.px(2), tags="chosen")
            self.disc(x, y, radius, fill=colour, outline="#ffffff", width=self.px(2), tags="marker", shadow=self.px(2))
            if marker.label:
                font = self.font(0.9)
                text = ctl.fit_text(font, marker.label, self.px(200))
                left, half = x + radius + self.px(5), font.metrics("linespace") // 2 + self.px(2)
                self.round_rect(left, y - half, left + font.measure(text) + self.px(12), y + half, self.px(6), fill=palette["surface"],
                                outline=palette["border"], tags="label")
                self.create_text(left + self.px(6), y, text=text, anchor="w", font=font, fill=self.ink(palette), tags="label")

    def _scale(self) -> tuple[int, str]:
        """The length of the scale bar in pixels and what it stands for."""
        metres = EARTH * math.cos(math.radians(self.value[0])) / self._world()  # for one pixel, at the middle
        longest = metres * self.px(100)
        power = 10 ** math.floor(math.log10(longest))
        length = next(step * power for step in (5, 2, 1) if step * power <= longest)
        words = f"{length / 1000:g} km" if length >= 1000 else f"{length:g} m"
        return round(length / metres), words

    def _draw_marks(self, width: int, height: int, palette: dict[str, str]) -> None:
        """The attribution and the scale bar, above everything."""
        small, pad = self.font(0.85), self.px(5)
        bottom = height
        if self.attribution:
            text = self.create_text(width - pad, height - pad, text=self.attribution, anchor="se", justify="right", font=small,
                                    fill=palette["text"], width=max(1, width - 2 * pad), tags="attribution")
            x0, y0, _x1, _y1 = self.bbox(text)
            back = self.create_rectangle(x0 - pad, y0 - pad // 2, width, height, fill=palette["surface"], width=0, tags="attribution-back")
            self.tag_lower(back, text)
            bottom = y0 - pad
        long, words = self._scale()
        room = max(long, small.measure(words)) + 2 * pad
        if self.attribution:
            clear = self.bbox("attribution-back")[0] > room + pad
            bottom = height if clear else bottom
        top = bottom - small.metrics("linespace") - self.px(14)
        self.create_rectangle(pad, top, pad + room, bottom - pad, fill=palette["surface"], width=0, tags="scale-back")
        y = bottom - pad - self.px(5)
        self.create_line(2 * pad, y - self.px(4), 2 * pad, y, 2 * pad + long, y, 2 * pad + long, y - self.px(5), fill=palette["text"],
                         width=self.px(1), tags="scale")
        self.create_text(2 * pad, top + self.px(2), text=words, anchor="nw", font=small, fill=palette["text"], tags="scale-text")

    # -- the pointer and the keys -------------------------------------------------------------------------------------

    def marker_at(self, x: float, y: float) -> Marker | None:
        """The topmost marker at a widget point."""
        reach = self.px(11)
        for marker in reversed(self.markers):
            if any(math.hypot(x - mx, y - my) <= reach for mx, my in self._marker_places(marker)):
                return marker
        return None

    def _tip_area(self) -> tuple[int, int, int, int]:
        if self._about is None:
            return (0, 0, 1, 1)
        x, y = self.to_pixels(self._about.lat, self._about.lon)
        reach = self.px(9)
        return round(x) - reach, round(y) - reach, 2 * reach, 2 * reach

    def _point(self, marker: Marker | None) -> None:
        if marker is not self._about:
            self._about = marker
            self.configure(cursor="hand2" if marker is not None else "")
            self._tip.restart()

    def _motion(self, event: tk.Event) -> None:
        if self.enabled and self._grab is None:
            self._point(self.marker_at(event.x, event.y))

    def _press(self, event: tk.Event) -> None:
        if self.enabled:
            self._grab, self._moved = (event.x, event.y, self._x, self._y), False
            self._tip.hide()

    def _drag(self, event: tk.Event) -> None:
        if self._grab is None or not self.enabled:
            return
        x, y, at_x, at_y = self._grab
        if not self._moved and abs(event.x - x) + abs(event.y - y) <= self.px(3):
            return  # a shaky click is still a click
        self._moved, self._refit = True, None
        self._go(at_x + x - event.x, at_y + y - event.y, self._zoom)

    def _release(self, event: tk.Event) -> None:
        grab, self._grab = self._grab, None
        if grab is None or self._moved or not self.enabled:
            return
        marker = self.marker_at(event.x, event.y)
        if marker is not None:
            self._chosen = marker
            self.invalidate()
            if self.on_activate is not None:
                self.on_activate(marker)

    def _double(self, event: tk.Event) -> None:
        if self.enabled and self.marker_at(event.x, event.y) is None:
            self.zoom_at(event.x, event.y, self._zoom + (-1 if int(event.state) & 0x1 else 1))

    def _wheel(self, event: tk.Event) -> str | None:
        if not self.enabled:
            return None
        self.zoom_at(event.x, event.y, self._zoom + (1 if event.num == 4 or event.delta > 0 else -1))
        return "break"

    def _key(self, event: tk.Event) -> str | None:
        if not self.enabled or (isinstance(event.state, int) and event.state & 0x4):
            return None
        key, step = event.keysym, self.px(PAN)
        moves = {"Left": (-step, 0), "Right": (step, 0), "Up": (0, -step), "Down": (0, step)}
        width, height = self._view_size()
        if key in moves:
            self.pan(*moves[key])
        elif key in ("plus", "equal", "KP_Add"):
            self.zoom_at(width / 2, height / 2, self._zoom + 1)
        elif key in ("minus", "KP_Subtract"):
            self.zoom_at(width / 2, height / 2, self._zoom - 1)
        elif key == "Home":
            self.fit()
        elif key in ("Prior", "Next") and self.markers:
            back = key == "Prior"
            at = self.markers.index(self._chosen) if self._chosen in self.markers else (0 if back else -1)
            self._choose(self.markers[(at + (-1 if back else 1)) % len(self.markers)])
        elif key in ("Return", "KP_Enter", "space") and self._chosen is not None:
            if self.on_activate is not None:
                self.on_activate(self._chosen)
        elif key == "Escape" and self._chosen is not None:
            self._chosen = self._about = None
            self._tip.hide()
            self.invalidate()
        else:
            return None
        return "break"

    def _choose(self, marker: Marker) -> None:
        self._chosen = marker
        x, y = self.to_pixels(marker.lat, marker.lon)
        width, height = self._view_size()
        margin = self.px(24)
        if not (margin <= x <= width - margin and margin <= y <= height - margin):
            self.set_view((marker.lat, marker.lon))
        self.invalidate()
        self._about = marker
        self._tip.restart()

    def _closed(self, event: tk.Event) -> None:
        if event.widget is self:
            self._loader.close()
            self._tiles.clear()


__all__ = ["MapView", "Marker", "Shape", "project", "unproject", "check_png"]
