"""Runs the real hand tracker + gesture engine over a video file and prints what would happen.
No mouse is moved. Handy to check tracking on recorded footage, on any OS.

  python tools/replay.py path/to/video.mp4 [--no-mirror] [--start 8 --end 20]
"""
from __future__ import annotations

import argparse
import collections
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from handcontrol.engine import GestureEngine  # noqa: E402
from handcontrol.hand import Hand, HandFrame, Pose, dedupe_hands  # noqa: E402
from handcontrol.platform_base import DryRunPlatform  # noqa: E402
from handcontrol.resources import asset  # noqa: E402
from handcontrol.settings import Rect, Settings  # noqa: E402
from handcontrol.tracker import INFER_WIDTH, Landmarker  # noqa: E402


class _Overlay:
    def __init__(self, log: list) -> None:
        self.log = log
        self.now = 0.0

    def set_cursor(self, p, pose) -> None: ...
    def set_cursor_visible(self, visible) -> None: ...
    def set_hold(self, progress) -> None: ...

    def pulse(self) -> None:
        self.log.append((self.now, "ripple"))

    def show_label(self, text, duration=1.4, force=False) -> None:
        self.log.append((self.now, f"label {text!r}"))

    def snap(self, on_peak, on_done) -> None:
        self.log.append((self.now, "snap effect"))
        on_peak()
        on_done()


class _Sounds:
    def play(self, name: str) -> None: ...


class _Mic:
    is_running = True
    last_click = 1e18   # pretend every snap was heard


@dataclass
class Replay:
    frames: int = 0
    with_hand: int = 0
    poses: list[tuple[float, Pose, int, float | None]] = field(default_factory=list)   # t, pose, hands, pinch
    actions: list[tuple[float, str]] = field(default_factory=list)


def replay(video: str, mirror: bool = True, start: float = 0.0, end: float = 1e9) -> Replay:
    import cv2

    cap = cv2.VideoCapture(video)
    if not cap.isOpened():
        raise SystemExit(f"can't open {video}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
    if start:
        cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000)
    out = Replay()
    log: list = []
    platform = DryRunPlatform(Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040))
    platform.windows = {}
    overlay = _Overlay(log)
    clock = [0.0]
    engine = GestureEngine(platform, overlay, _Sounds(), Settings(persist=False), clock=lambda: clock[0])
    engine.snap_mic = _Mic()
    marker = Landmarker(asset("hand_landmarker.task"))
    i = 0
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        t = start + i / fps
        i += 1
        if t > end:
            break
        clock[0] = overlay.now = t
        h, w = frame.shape[:2]
        small = cv2.resize(frame, (INFER_WIDTH, round(h * INFER_WIDTH / w))) if w > INFER_WIDTH else frame
        lms = marker.detect(cv2.cvtColor(small, cv2.COLOR_BGR2RGB), t)
        hands = dedupe_hands([Hand.from_landmarks(lm, w / h, mirror=mirror) for lm in lms])
        n_before = len(platform.events)
        engine.process(HandFrame(hands, t))
        for e in platform.events[n_before:]:
            if e[0] != "move":
                log.append((t, " ".join(map(str, e))))
        out.frames += 1
        out.with_hand += bool(hands)
        pi = engine.primary_index
        out.poses.append((t, engine.pose, len(hands), hands[pi].pinch_ratio if hands and pi is not None else None))
    marker.close()
    out.actions = log
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("--no-mirror", action="store_true")
    ap.add_argument("--start", type=float, default=0.0)
    ap.add_argument("--end", type=float, default=1e9)
    a = ap.parse_args()
    r = replay(a.video, mirror=not a.no_mirror, start=a.start, end=a.end)
    print(f"{r.frames} frames, hand found in {r.with_hand} ({100 * r.with_hand / max(r.frames, 1):.0f}%)")
    by_second: dict[int, collections.Counter] = collections.defaultdict(collections.Counter)
    for t, pose, n, _ in r.poses:
        by_second[int(t)][pose.value if n else "-"] += 1
    for s in sorted(by_second):
        print(f"  {s:3d}s  " + ", ".join(f"{k} {v}" for k, v in by_second[s].most_common()))
    print("actions:")
    for t, what in r.actions:
        print(f"  {t:6.2f}s  {what}")


if __name__ == "__main__":
    main()
