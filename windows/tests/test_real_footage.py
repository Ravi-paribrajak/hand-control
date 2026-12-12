"""Real MediaPipe on real footage: Video-9174.mp4 (in the project folder) shows a webcam view of
an open palm held up (~8-12 s) and then pinch-drags (~13-20 s), with only one hand in view.

Skipped when the video isn't there (e.g. on a fresh clone)."""
from __future__ import annotations

import sys
import threading
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
VIDEO = ROOT.parent / "Video-9174.mp4"
sys.path.insert(0, str(ROOT / "tools"))

pytestmark = pytest.mark.skipif(not VIDEO.exists(), reason="Video-9174.mp4 not found")


@pytest.fixture(scope="module")
def run():
    from replay import replay
    # The footage is a screen recording of a selfie preview: already mirrored.
    return replay(str(VIDEO), mirror=False)


def kinds(run, name: str) -> list:
    return [(t, a) for t, a in run.actions if a.split()[0] == name]


def test_hand_is_tracked_while_in_view(run) -> None:
    in_view = [p for p in run.poses if 11.0 <= p[0] <= 20.0]
    found = sum(1 for p in in_view if p[2] > 0)
    assert found / len(in_view) > 0.75, f"hand found in only {found}/{len(in_view)} frames"
    before = [p for p in run.poses if p[0] < 7.5]
    assert sum(1 for p in before if p[2] > 0) / len(before) < 0.05, "no hands hallucinated in the intro"


def test_held_palm_is_recognised_and_stops(run) -> None:
    palm = [p for p in run.poses if 11.0 <= p[0] < 12.0 and p[2]]
    assert sum(1 for p in palm if p[1].value == "open palm") / len(palm) > 0.8
    stops = kinds(run, "close_tab")
    assert len(stops) == 1 and 11.0 < stops[0][0] < 13.0


def test_pinch_drags_are_recognised(run) -> None:
    downs, ups = kinds(run, "down"), kinds(run, "up")
    assert len(downs) >= 4, run.actions
    assert len(downs) == len(ups), "every press is released: the button never gets stuck"
    assert all(13.0 < t < 21.0 for t, _ in downs), "presses only happen during the pinch section"
    assert sum(1 for _, a in run.actions if "Drag" in a) >= 4


def test_no_false_actions_with_one_hand(run) -> None:
    for name in ("zoom", "media", "lock", "scroll"):
        assert not kinds(run, name), f"unexpected {name}: {kinds(run, name)}"
    assert not any("Zoom" in a for _, a in run.actions), "duplicate MediaPipe hands must not zoom"


def test_tracker_thread_end_to_end(tmp_path: Path) -> None:
    """The real Tracker class (thread, pacing, model, preview frames) on a 3 s clip."""
    import cv2
    from handcontrol.resources import asset
    from handcontrol.tracker import PREVIEW_HEIGHT, Tracker

    clip = tmp_path / "clip.mp4"
    cap = cv2.VideoCapture(str(VIDEO))
    fps = cap.get(cv2.CAP_PROP_FPS)
    cap.set(cv2.CAP_PROP_POS_MSEC, 15000)
    writer = None
    for _ in range(int(3 * fps)):
        ok, frame = cap.read()
        assert ok
        if writer is None:
            h, w = frame.shape[:2]
            writer = cv2.VideoWriter(str(clip), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
        writer.write(frame)
    writer.release()

    frames, statuses = [], []
    done = threading.Event()

    def on_status(s: str) -> None:
        statuses.append(s)
        if s == "video_ended":
            done.set()

    tracker = Tracker(asset("hand_landmarker.task"), on_frame=lambda f: (frames.append(f), tracker.frame_done()),
                      on_status=on_status, video=str(clip), mirror=False, loop_video=False)
    t0 = time.monotonic()
    tracker.start()
    tracker.set_running(True)
    assert done.wait(20), statuses
    elapsed = time.monotonic() - t0
    tracker.stop()
    assert statuses[0] == "ready"
    assert elapsed > 2.5, "a video plays in real time, like a camera"
    assert len(frames) > 0.8 * 3 * fps, f"{len(frames)} frames processed"
    with_hand = [f for f in frames if f.hands]
    assert len(with_hand) > 0.6 * len(frames)
    img = frames[-1].image
    assert img.shape[0] == PREVIEW_HEIGHT and img.shape[2] == 3
    times = [f.time for f in frames]
    assert times == sorted(times)
