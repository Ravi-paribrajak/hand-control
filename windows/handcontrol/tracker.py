"""Camera (or video file) + MediaPipe hand landmarks, on a background thread."""
from __future__ import annotations

import logging
import sys
import threading
import time
import types
from pathlib import Path
from typing import Any, Callable

from .hand import Hand, HandFrame, dedupe_hands

log = logging.getLogger(__name__)

INFER_WIDTH = 640          # MediaPipe crops the hand anyway; a smaller frame is faster
PREVIEW_HEIGHT = 396       # 2x the bubble height, sharp on high-DPI screens


def import_mediapipe() -> tuple[Any, Any, Any]:
    """MediaPipe's vision package imports matplotlib for a 3D plotting helper we never use.
    Loading it costs ~0.6 s, and on the very first run matplotlib builds a font cache that can
    delay the camera by up to a minute. A stand-in module is enough for that import."""
    stubbed = "matplotlib" not in sys.modules
    if stubbed:
        mpl = types.ModuleType("matplotlib")
        mpl.__path__ = []  # type: ignore[attr-defined]
        pyplot = types.ModuleType("matplotlib.pyplot")
        mpl.pyplot = pyplot  # type: ignore[attr-defined]
        sys.modules["matplotlib"] = mpl
        sys.modules["matplotlib.pyplot"] = pyplot
    try:
        import mediapipe as mp
        from mediapipe.tasks.python import vision
        from mediapipe.tasks.python.core.base_options import BaseOptions
    finally:
        if stubbed:   # anything else that wants the real matplotlib can still import it
            sys.modules.pop("matplotlib.pyplot", None)
            sys.modules.pop("matplotlib", None)
    return mp, vision, BaseOptions


class Landmarker:
    """MediaPipe HandLandmarker in VIDEO mode (needs strictly increasing timestamps)."""

    def __init__(self, model_path: Path, max_hands: int = 2):
        mp, vision, BaseOptions = import_mediapipe()

        self._mp = mp
        # Load from memory: MediaPipe can't open paths with non-ASCII characters on Windows
        # (e.g. a user name with an accent).
        options = vision.HandLandmarkerOptions(
            base_options=BaseOptions(model_asset_buffer=Path(model_path).read_bytes()),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=max_hands,
            min_hand_detection_confidence=0.5,
            min_hand_presence_confidence=0.5,
            min_tracking_confidence=0.5,
        )
        self._landmarker = vision.HandLandmarker.create_from_options(options)
        self._last_ms = -1

    def detect(self, rgb: Any, t: float) -> list[Any]:
        ms = max(int(t * 1000), self._last_ms + 1)
        self._last_ms = ms
        image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb)
        return list(self._landmarker.detect_for_video(image, ms).hand_landmarks)

    def close(self) -> None:
        self._landmarker.close()


def open_camera(index: int) -> Any:
    import cv2

    if sys.platform == "win32":
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY]   # DirectShow opens fastest
    else:
        backends = [cv2.CAP_ANY]
    for backend in backends:
        cap = cv2.VideoCapture(index, backend)
        if not cap.isOpened():
            cap.release()
            continue
        if backend == getattr(cv2, "CAP_DSHOW", -1):
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter.fourcc(*"MJPG"))   # 30 fps at 720p on most webcams
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        ok, _ = cap.read()
        if ok:
            log.info("camera %d opened with backend %s", index, cap.getBackendName())
            return cap
        cap.release()
    return None


class Tracker:
    """Calls on_frame(HandFrame) from the worker thread for every processed frame, and
    on_status(str) with "ready", "no_camera", "camera_lost", "video_ended" or "error: ...".

    A frame is only sent once the previous one was handled (call frame_done()), so a busy UI
    never builds up a queue of stale frames: the cursor always follows the newest frame."""

    def __init__(self, model_path: Path, on_frame: Callable[[HandFrame], None],
                 on_status: Callable[[str], None] = lambda s: None,
                 camera_index: int | None = None, video: str | None = None, mirror: bool = True,
                 loop_video: bool = True, clock: Callable[[], float] = time.monotonic,
                 with_preview: bool = True):
        self.model_path = model_path
        self.on_frame = on_frame
        self.on_status = on_status
        self.camera_index = camera_index
        self.video = video
        self.mirror = mirror
        self.loop_video = loop_video
        self.clock = clock
        self.with_preview = with_preview
        self.fps = 0.0
        self._wake = threading.Event()
        self._consumed = threading.Event()
        self._consumed.set()
        self._running = False
        self._quit = False
        self._reopen = False
        self._thread: threading.Thread | None = None

    # Control (any thread) -------------------------------------------------

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="tracker", daemon=True)
            self._thread.start()

    def set_running(self, on: bool) -> None:
        """Pausing releases the camera, so the camera light goes off."""
        self._running = on
        self._wake.set()

    def select_camera(self, index: int | None) -> None:
        self.camera_index = index
        self._reopen = True
        self._wake.set()

    def frame_done(self) -> None:
        self._consumed.set()

    def stop(self, timeout: float = 3.0) -> None:
        self._quit = True
        self._running = False
        self._wake.set()
        self._consumed.set()
        if self._thread is not None:
            self._thread.join(timeout)
            self._thread = None

    # Worker ---------------------------------------------------------------

    def _open(self) -> tuple[Any, float]:
        import cv2

        if self.video:
            cap = cv2.VideoCapture(self.video)
            if not cap.isOpened():
                return None, 0.0
            return cap, cap.get(cv2.CAP_PROP_FPS) or 30.0
        return open_camera(self.camera_index or 0), 0.0

    def _run(self) -> None:
        import cv2

        try:
            landmarker = Landmarker(self.model_path)
        except Exception as e:   # broken install, missing model...
            log.exception("could not load the hand model")
            self.on_status(f"error: {e}")
            return

        cap: Any = None
        video_fps = 0.0
        failures = 0
        next_open = 0.0
        last_t = 0.0
        frame_clock = 0.0
        reported_missing = False
        try:
            while not self._quit:
                if not self._running or self._reopen:
                    if cap is not None:
                        cap.release()
                        cap = None
                    self._reopen = False
                    if not self._running:
                        self.fps = 0.0
                        self._wake.wait(0.5)
                        self._wake.clear()
                        continue

                if cap is None:
                    if self.clock() < next_open:
                        self._wake.wait(0.2)
                        self._wake.clear()
                        continue
                    cap, video_fps = self._open()
                    if cap is None:
                        next_open = self.clock() + 2.0   # try again (camera unplugged, used by another app...)
                        if not reported_missing:
                            reported_missing = True
                            self.on_status("no_camera")
                        continue
                    reported_missing = False
                    failures = 0
                    self.on_status("ready")
                    frame_clock = self.clock()

                ok, frame = cap.read()
                if not ok or frame is None:
                    if self.video:
                        if self.loop_video:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            continue
                        self.on_status("video_ended")
                        self._running = False
                        continue
                    failures += 1
                    if failures >= 15:   # e.g. after sleep, or the camera was unplugged
                        log.warning("camera stopped sending frames; reopening")
                        self.on_status("camera_lost")
                        cap.release()
                        cap = None
                        next_open = self.clock() + 1.0
                    else:
                        time.sleep(0.03)
                    continue
                failures = 0

                if self.video and video_fps > 0:
                    # Play a file in real time, like a camera would deliver it.
                    frame_clock += 1.0 / video_fps
                    delay = frame_clock - self.clock()
                    if delay > 0:
                        time.sleep(delay)
                    else:
                        frame_clock = self.clock()

                t = self.clock()
                if last_t:
                    instant = 1.0 / max(t - last_t, 1e-3)
                    self.fps = instant if self.fps == 0 else self.fps * 0.9 + instant * 0.1
                last_t = t

                h, w = frame.shape[:2]
                small = frame
                if w > INFER_WIDTH:
                    small = cv2.resize(frame, (INFER_WIDTH, round(h * INFER_WIDTH / w)), interpolation=cv2.INTER_AREA)
                rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB)
                landmarks = landmarker.detect(rgb, t)
                hands = dedupe_hands([Hand.from_landmarks(lm, aspect=w / h, mirror=self.mirror) for lm in landmarks])

                if not self._consumed.is_set():
                    continue   # the UI is still busy with the previous frame: drop this one
                preview = None
                if self.with_preview:
                    pw = round(w * PREVIEW_HEIGHT / h)
                    preview = cv2.resize(frame, (pw, PREVIEW_HEIGHT), interpolation=cv2.INTER_AREA)
                    if self.mirror:
                        preview = cv2.flip(preview, 1)
                    preview = cv2.cvtColor(preview, cv2.COLOR_BGR2RGB)
                self._consumed.clear()
                self.on_frame(HandFrame(hands=hands, time=t, fps=self.fps, image=preview))
        except Exception as e:
            log.exception("tracker crashed")
            self.on_status(f"error: {e}")
        finally:
            if cap is not None:
                cap.release()
            landmarker.close()
