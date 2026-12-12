"""User settings (saved as JSON in %APPDATA%\\HandControl) and gesture tuning."""
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from dataclasses import dataclass
from enum import IntEnum
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def max_x(self) -> float:
        return self.x + self.w

    @property
    def max_y(self) -> float:
        return self.y + self.h

    def contains(self, px: float, py: float) -> bool:
        return self.x <= px < self.max_x and self.y <= py < self.max_y


class Reach(IntEnum):
    """How much of the camera frame maps to the whole screen.
    A smaller region means smaller hand movements cover the full screen."""

    SMALL = 0
    MEDIUM = 1
    LARGE = 2
    CUSTOM = 3

    @property
    def title(self) -> str:
        return {
            Reach.SMALL: "Small hand movements",
            Reach.MEDIUM: "Medium",
            Reach.LARGE: "Large hand movements",
            Reach.CUSTOM: "Calibrated (custom)",
        }[self]


# Region in the mirrored camera frame (0..1, origin top-left).
REACH_REGIONS = {
    Reach.SMALL: Rect(0.32, 0.33, 0.36, 0.30),
    Reach.MEDIUM: Rect(0.22, 0.25, 0.56, 0.45),
    Reach.LARGE: Rect(0.10, 0.15, 0.80, 0.67),
}


class Tune:
    """Gesture tuning. Distances are relative to palm size, so they work near or far from the camera.
    Pixel values are for a 100% (96 DPI) display; the engine multiplies them by the display scale."""

    pinch_on = 0.32           # thumb-index closer than this = pinch starts
    pinch_off = 0.48          # ...and must open past this to release (no flicker)
    snap_contact = 0.28       # thumb touching middle finger
    snap_release = 0.55       # thumb and middle finger flew apart
    snap_window = 0.45        # contact -> release must happen this fast (s)
    click_max_move = 14.0     # pinch that moves less than this (px) = click
    click_max_time = 0.35     # s
    throw_min_speed = 2200.0  # px/s at release to throw a window
    throw_max_speed = 7000.0
    swipe_min_distance = 0.16  # fraction of camera width
    swipe_window = 0.28       # s
    hold_time = 0.9           # open palm held still this long = STOP
    scroll_gain = 5500.0
    zoom_step = 1.14
    calibration_timeout = 30.0  # give up calibrating after this many seconds
    lost_frames = 9           # frames without a hand before everything is released
    release_frames = 2        # frames the fingers must look apart to end a pinch


def app_data_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / "HandControl"


DEFAULTS: dict[str, Any] = {
    "enabled": True,
    "preview": True,
    "debug": False,
    "trail": True,
    "sounds": True,
    "labels": True,
    "snap_locks": True,
    "snap_needs_sound": True,
    "invert_scroll": False,
    "palm_stop": True,
    "reach": int(Reach.MEDIUM),
    "custom_region": None,   # [x, y, w, h] or None
    "camera_index": None,    # None = automatic (first camera)
    "bubble_pos": None,      # [x, y] in screen points, or None = top-right corner
}


class Settings:
    """Attribute access to the values in DEFAULTS; every change is saved straight away."""

    def __init__(self, path: Path | None = None, persist: bool = True):
        self._path = path or (app_data_dir() / "settings.json")
        self._persist = persist
        self._data: dict[str, Any] = dict(DEFAULTS)
        if persist:
            self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, ValueError) as e:
            log.warning("Ignoring unreadable settings file %s: %s", self._path, e)
            return
        if not isinstance(raw, dict):
            return
        for key, default in DEFAULTS.items():
            if key not in raw:
                continue
            value = raw[key]
            if isinstance(default, bool):
                if isinstance(value, bool):
                    self._data[key] = value
            elif isinstance(default, int):
                if isinstance(value, int) and not isinstance(value, bool):
                    self._data[key] = value
            else:
                self._data[key] = value

    def save(self) -> None:
        if not self._persist:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(dir=self._path.parent, prefix=".settings-", suffix=".json")
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(self._data, f, indent=2)
            os.replace(tmp, self._path)
        except OSError as e:
            log.warning("Could not save settings: %s", e)

    def __getattr__(self, key: str) -> Any:
        if key.startswith("_"):
            raise AttributeError(key)
        try:
            return self._data[key]
        except KeyError:
            raise AttributeError(key) from None

    def __setattr__(self, key: str, value: Any) -> None:
        if key.startswith("_"):
            object.__setattr__(self, key, value)
            return
        if key not in DEFAULTS:
            raise AttributeError(f"unknown setting {key!r}")
        if self._data.get(key) != value:
            self._data[key] = value
            self.save()

    def toggle(self, key: str) -> bool:
        setattr(self, key, not bool(self._data[key]))
        return bool(self._data[key])

    # Reach -----------------------------------------------------------------

    @property
    def reach_mode(self) -> Reach:
        try:
            return Reach(self._data["reach"])
        except ValueError:
            return Reach.MEDIUM

    def set_reach(self, reach: Reach) -> None:
        self.reach = int(reach)

    @property
    def region(self) -> Rect:
        mode = self.reach_mode
        if mode == Reach.CUSTOM:
            r = self._data.get("custom_region")
            if isinstance(r, list) and len(r) == 4 and all(isinstance(v, (int, float)) for v in r):
                if r[2] > 0 and r[3] > 0:
                    return Rect(*map(float, r))
            return REACH_REGIONS[Reach.MEDIUM]
        return REACH_REGIONS[mode]

    def set_custom_region(self, r: Rect) -> None:
        self._data["custom_region"] = [r.x, r.y, r.w, r.h]
        self._data["reach"] = int(Reach.CUSTOM)
        self.save()
