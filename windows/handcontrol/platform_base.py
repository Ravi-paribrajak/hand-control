"""What the gesture engine needs from the operating system, plus a dry-run version.

All coordinates are physical screen pixels, origin top-left of the primary monitor.
"""
from __future__ import annotations

import logging
from typing import Any, Callable, Protocol

from .settings import Rect

log = logging.getLogger(__name__)

Point = tuple[float, float]


class Platform(Protocol):
    def screen_bounds(self) -> Rect: ...
    def work_area(self) -> Rect: ...
    def scale(self) -> float: ...
    def cursor_pos(self) -> Point: ...

    def move(self, p: Point, dragging: bool) -> None: ...
    def mouse_down(self, p: Point) -> None: ...
    def mouse_up(self, p: Point) -> None: ...
    def scroll(self, points: float) -> None: ...
    def zoom(self, zoom_in: bool) -> None: ...
    def media(self, key: str) -> None: ...          # "next" | "previous" | "play"
    def close_tab(self) -> None: ...
    def lock_screen(self) -> None: ...

    def frontmost_is_browser(self) -> bool: ...
    def minimize_frontmost(self) -> str | None: ...  # name of the minimized app, or None

    def window_at(self, p: Point) -> Any: ...       # opaque window handle, or None
    def window_rect(self, window: Any) -> Rect | None: ...
    def move_window(self, window: Any, x: float, y: float) -> None: ...


class DryRunPlatform:
    """Records what would be sent instead of moving the real mouse.

    Used by the tests, on macOS/Linux, and on Windows with --dry-run (handy for filming
    the overlay without the app clicking things)."""

    def __init__(self, screen: Rect, work: Rect | None = None, scale: float = 1.0,
                 on_event: Callable[[tuple[Any, ...]], None] | None = None):
        self._screen = screen
        self._work = work or screen
        self._scale = scale
        self.cursor: Point = (screen.x + screen.w / 2, screen.y + screen.h / 2)
        self.events: list[tuple[Any, ...]] = []
        self.on_event = on_event
        self.browser = True
        self.frontmost_name = "Notepad"
        self.windows: dict[Any, Rect] = {}
        self.button_down = False

    def _record(self, *event: Any) -> None:
        self.events.append(event)
        if self.on_event:
            self.on_event(event)
        if event[0] != "move":
            log.debug("dry-run %s", event)

    def screen_bounds(self) -> Rect:
        return self._screen

    def work_area(self) -> Rect:
        return self._work

    def scale(self) -> float:
        return self._scale

    def cursor_pos(self) -> Point:
        return self.cursor

    def move(self, p: Point, dragging: bool) -> None:
        self.cursor = p
        self._record("move", round(p[0]), round(p[1]), dragging)

    def mouse_down(self, p: Point) -> None:
        self.cursor = p
        self.button_down = True
        self._record("down", round(p[0]), round(p[1]))

    def mouse_up(self, p: Point) -> None:
        self.cursor = p
        self.button_down = False
        self._record("up", round(p[0]), round(p[1]))

    def scroll(self, points: float) -> None:
        self._record("scroll", round(points, 1))

    def zoom(self, zoom_in: bool) -> None:
        self._record("zoom", "in" if zoom_in else "out")

    def media(self, key: str) -> None:
        self._record("media", key)

    def close_tab(self) -> None:
        self._record("close_tab")

    def lock_screen(self) -> None:
        self._record("lock")

    def frontmost_is_browser(self) -> bool:
        return self.browser

    def minimize_frontmost(self) -> str | None:
        self._record("minimize", self.frontmost_name)
        return self.frontmost_name

    def window_at(self, p: Point) -> Any:
        for handle, r in reversed(list(self.windows.items())):
            if r.contains(*p):
                return handle
        return None

    def window_rect(self, window: Any) -> Rect | None:
        return self.windows.get(window)

    def move_window(self, window: Any, x: float, y: float) -> None:
        r = self.windows.get(window)
        if r is not None:
            self.windows[window] = Rect(x, y, r.w, r.h)
        self._record("move_window", window, round(x), round(y))
