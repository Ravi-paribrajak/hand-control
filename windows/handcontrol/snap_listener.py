"""Listens for the sharp "click" of a finger snap, so the snap gesture only fires when it's real."""
from __future__ import annotations

import logging
import threading
import time
from typing import Any, Callable

log = logging.getLogger(__name__)


class SnapListener:
    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self.clock = clock
        self._lock = threading.Lock()
        self._last_click = -1e9
        self._last_callback = 0.0
        self._noise = 0.02
        self._stream: Any = None
        self.wanted = False
        self.error: str | None = None

    @property
    def is_running(self) -> bool:
        return self._stream is not None

    @property
    def last_click(self) -> float:
        with self._lock:
            return self._last_click

    def start(self) -> None:
        self.wanted = True
        if self._stream is not None:
            return
        try:
            import sounddevice as sd

            stream = sd.InputStream(channels=1, blocksize=512, dtype="float32", callback=self._callback)
            stream.start()
        except Exception as e:   # no microphone, or blocked in Windows privacy settings
            self.error = str(e)
            log.warning("microphone unavailable: %s", e)
            return
        self.error = None
        self._stream = stream
        self._last_callback = self.clock()

    def stop(self) -> None:
        self.wanted = False
        self._close()

    def _close(self) -> None:
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def watchdog(self) -> None:
        """Call about once a second: restarts the stream if the mic went away (headset unplugged)."""
        if not self.wanted:
            return
        if self._stream is not None and self.clock() - self._last_callback > 2.0:
            log.info("microphone stream stalled; restarting")
            self._close()
        if self._stream is None:
            self.start()

    def _callback(self, indata: Any, frames: int, time_info: Any, status: Any) -> None:
        self.feed(float(abs(indata).max()) if frames else 0.0)

    def feed(self, peak: float) -> None:
        """One block of audio (its peak level, 0..1)."""
        self._last_callback = self.clock()
        if peak > max(0.12, self._noise * 6):
            with self._lock:
                self._last_click = self.clock()
        self._noise = self._noise * 0.97 + min(peak, 0.2) * 0.03
