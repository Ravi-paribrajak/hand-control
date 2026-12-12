"""Test doubles for the overlay, sounds, mic and clock."""
from __future__ import annotations

from typing import Callable


class Clock:
    def __init__(self, t: float = 100.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


class FakeOverlay:
    def __init__(self) -> None:
        self.labels: list[str] = []
        self.cursor = None
        self.visible = False
        self.pulses = 0
        self.hold: float | None = None
        self.max_hold = 0.0
        self.snaps: list[tuple[Callable[[], None], Callable[[], None]]] = []

    def set_cursor(self, p, pose) -> None:
        self.cursor = (p, pose)
        self.visible = True

    def set_cursor_visible(self, visible: bool) -> None:
        self.visible = visible

    def pulse(self) -> None:
        self.pulses += 1

    def set_hold(self, progress) -> None:
        self.hold = progress
        if progress is not None:
            self.max_hold = max(self.max_hold, progress)

    def show_label(self, text: str, duration: float = 1.4, force: bool = False) -> None:
        self.labels.append(text)

    def snap(self, on_peak, on_done) -> None:
        self.snaps.append((on_peak, on_done))


class FakeSounds:
    def __init__(self) -> None:
        self.played: list[str] = []

    def play(self, name: str) -> None:
        self.played.append(name)


class FakeMic:
    def __init__(self, running: bool = True) -> None:
        self.is_running = running
        self.last_click = -1e9
