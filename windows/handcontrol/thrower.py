"""Flings a window with momentum after a fast drag, bouncing off the screen edges."""
from __future__ import annotations

import math
from typing import Any, Callable

from .platform_base import Platform
from .settings import Tune


class WindowThrower:
    BOUNCE = 0.55
    FRICTION = 0.06   # keeps 6% of its speed after one second

    def __init__(self, platform: Platform):
        self.platform = platform
        self.window: Any = None
        self.x = self.y = 0.0
        self.w = self.h = 0.0
        self.vx = self.vy = 0.0
        self._last: float | None = None
        self.on_start: Callable[[], None] | None = None   # app starts its 60 Hz timer here

    @property
    def active(self) -> bool:
        return self.window is not None

    def fling(self, window: Any, vx: float, vy: float) -> bool:
        self.stop()
        r = self.platform.window_rect(window)
        if r is None:
            return False
        scale = self.platform.scale()
        speed = math.hypot(vx, vy)
        cap = Tune.throw_max_speed * scale
        k = cap / speed if speed > cap else 1.0
        self.window = window
        self.x, self.y, self.w, self.h = r.x, r.y, r.w, r.h
        self.vx, self.vy = vx * k, vy * k
        self._last = None
        if self.on_start:
            self.on_start()
        return True

    def stop(self) -> None:
        self.window = None
        self._last = None

    def tick(self, now: float) -> None:
        if self.window is None:
            return
        dt = 1 / 60 if self._last is None else min(max(now - self._last, 0.0), 0.05)
        self._last = now
        b = self.platform.work_area()   # stays above the taskbar

        self.x += self.vx * dt
        self.y += self.vy * dt
        if self.w < b.w:
            if self.x < b.x:
                self.x = b.x
                self.vx = -self.vx * self.BOUNCE
            if self.x + self.w > b.max_x:
                self.x = b.max_x - self.w
                self.vx = -self.vx * self.BOUNCE
        if self.h < b.h:
            if self.y < b.y:
                self.y = b.y
                self.vy = -self.vy * self.BOUNCE
            if self.y + self.h > b.max_y:
                self.y = b.max_y - self.h
                self.vy = -self.vy * self.BOUNCE

        friction = self.FRICTION ** dt
        self.vx *= friction
        self.vy *= friction
        window = self.window
        self.platform.move_window(window, self.x, self.y)
        if math.hypot(self.vx, self.vy) < 40 * self.platform.scale():
            self.stop()
