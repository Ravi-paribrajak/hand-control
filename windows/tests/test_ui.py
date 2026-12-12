"""Overlay, camera bubble and the whole app, rendered with Qt's offscreen platform (no real windows).
Set SNAPSHOT_DIR to also save the rendered images for a visual check."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

pytest.importorskip("PySide6")
from PySide6.QtCore import QPoint  # noqa: E402
from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from fakes import Clock  # noqa: E402
from handgen import make_hand  # noqa: E402
from handcontrol.hand import Pose  # noqa: E402
from handcontrol.overlay import Overlay  # noqa: E402
from handcontrol.preview import PreviewBubble  # noqa: E402
from handcontrol.settings import Settings  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOTS = os.environ.get("SNAPSHOT_DIR")


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    return QApplication.instance() or QApplication([])


def run_ticks(ov: Overlay, clock: Clock, seconds: float) -> None:
    for _ in range(int(seconds * 60)):
        clock.t += 1 / 60
        ov._tick()


def render(widget, name: str) -> QImage:
    img = widget.grab().toImage().convertToFormat(QImage.Format.Format_ARGB32)
    if SNAPSHOTS:
        bg = QImage(img.size(), QImage.Format.Format_ARGB32)
        bg.fill(QColor(70, 82, 110))
        p = QPainter(bg)
        p.drawImage(0, 0, img)
        p.end()
        Path(SNAPSHOTS).mkdir(parents=True, exist_ok=True)
        bg.save(str(Path(SNAPSHOTS) / f"{name}.png"))
    return img


def alpha_at(img: QImage, x: float, y: float) -> int:
    return img.pixelColor(int(x), int(y)).alpha()


def test_overlay_is_click_through_and_on_top(qapp) -> None:
    from PySide6.QtCore import Qt
    ov = Overlay()
    flags = ov.windowFlags()
    assert flags & Qt.WindowType.WindowTransparentForInput
    assert flags & Qt.WindowType.WindowStaysOnTopHint
    assert flags & Qt.WindowType.Tool, "no taskbar button, not in Alt+Tab"
    screen = qapp.primaryScreen().geometry()
    assert ov.width() == screen.width() and ov.height() == screen.height() - 1


def test_cursor_label_and_trail_render(qapp) -> None:
    clock = Clock()
    ov = Overlay(clock=clock)
    ov.resize(800, 600)
    ov.set_cursor((300, 300), Pose.POINT)
    run_ticks(ov, clock, 0.3)
    for i in range(12):                      # moving: leaves a light trail
        ov.set_cursor((300 + 20 * i, 300 + 8 * i), Pose.POINT)
        run_ticks(ov, clock, 1 / 30)
    ov.show_label("⏭  Next track")
    run_ticks(ov, clock, 0.5)
    img = render(ov, "overlay_cursor_label_trail")
    cx, cy = ov._shown.x(), ov._shown.y()
    assert alpha_at(img, cx + 17, cy) > 150, "ring drawn around the cursor"
    assert alpha_at(img, cx, cy) > 200, "bright core"
    assert alpha_at(img, cx + 40, cy + 40) < 40, "clear between ring and nothing"
    assert alpha_at(img, 400, 20) == 255, "black label hanging from the top centre"
    assert alpha_at(img, 400, 70) == 0, "label is only 46 px tall"
    assert alpha_at(img, 20, 20) == 0, "rest of the screen untouched"
    assert ov.label_text == "⏭  Next track"
    run_ticks(ov, clock, 1.6)
    assert ov.label_text == "", "label hides itself"
    assert alpha_at(ov.grab().toImage(), 400, 20) == 0


def test_label_repeats_extend_instead_of_restarting(qapp) -> None:
    clock = Clock()
    ov = Overlay(clock=clock)
    ov.show_label("🔍  Zoom in")
    run_ticks(ov, clock, 1.0)
    ov.show_label("🔍  Zoom in")
    run_ticks(ov, clock, 1.0)
    assert ov.label_text == "🔍  Zoom in"
    ov.labels_enabled = False
    ov.show_label("other")
    assert ov.label_text == "🔍  Zoom in", "labels can be turned off..."
    ov.show_label("Calibrate", force=True)
    assert ov.label_text == "Calibrate", "...except instructions"


def test_pinch_ripple_and_hold_ring(qapp) -> None:
    clock = Clock()
    ov = Overlay(clock=clock)
    ov.resize(800, 600)
    ov.set_cursor((400, 300), Pose.PINCH)
    run_ticks(ov, clock, 0.3)
    ov.pulse()
    run_ticks(ov, clock, 0.12)
    img = render(ov, "overlay_pinch_ripple")
    c = img.pixelColor(400 + 11, 300)   # ring shrinks to 65% when pinching
    assert c.alpha() > 150 and c.red() > c.blue(), "orange while pinching"
    ov.set_cursor((400, 300), Pose.PALM)
    ov.set_hold(0.6)
    run_ticks(ov, clock, 0.2)
    img = render(ov, "overlay_hold_ring")
    assert alpha_at(img, 400 + 40, 300) > 150, "hold ring at 3 o'clock (25%) is drawn"
    assert alpha_at(img, 400 - 40, 300) < 60, "...and at 9 o'clock (75%) not yet"


def test_snap_dust_effect_runs_and_calls_back(qapp) -> None:
    clock = Clock()
    ov = Overlay(clock=clock)
    ov.resize(800, 600)
    events = []
    ov.snap(lambda: events.append("peak"), lambda: events.append("done"))
    run_ticks(ov, clock, 1.0)
    assert len(ov._dust) > 3000
    img = render(ov, "overlay_snap_dust")
    assert alpha_at(img, 400, 300) >= round(Overlay.dim_alpha(1.0) * 255) - 2, "screen darkening (ease-in)"
    assert Overlay.dim_alpha(0) == 0 and Overlay.dim_alpha(2.0) == pytest.approx(0.94) and Overlay.dim_alpha(3.6) == 0
    deadline = 4.5
    while len(events) < 2 and deadline > 0:   # the real Qt timers fire the callbacks
        qapp.processEvents()
        import time
        time.sleep(0.05)
        deadline -= 0.05
    assert events == ["peak", "done"]
    assert not ov.snapping


def test_preview_bubble_draws_camera_and_skeleton(qapp) -> None:
    import numpy as np
    s = Settings(persist=False)
    bubble = PreviewBubble(s)
    frame = np.zeros((396, 704, 3), dtype=np.uint8)
    frame[:, :, 1] = 90
    hands = [make_hand("pinch", center=(0.45, 0.5), size=0.3), make_hand("palm", center=(0.8, 0.5), size=0.25)]
    bubble.update_frame(frame, hands, 0, Pose.PINCH, "30 fps · pinch · pinch 0.04")
    img = render(bubble, "preview_bubble_synthetic")
    m = PreviewBubble.MARGIN
    assert img.pixelColor(m + 5, m + 100).green() >= 80, "camera image fills the bubble"
    assert alpha_at(img, m + 1, m + 1) < 255, "rounded corner"
    tip = hands[0].points[4]
    x = m + (tip[0]) * PreviewBubble.W
    y = m + (PreviewBubble.H - PreviewBubble.W / (16 / 9)) / 2 + tip[1] * (PreviewBubble.W / (16 / 9))
    c = img.pixelColor(int(x), int(y))
    assert c.red() > 200 and c.green() < 200, "orange fingertip dot on the primary hand"


def test_preview_remembers_dragged_position(qapp) -> None:
    s = Settings(persist=False)
    bubble = PreviewBubble(s)
    s.bubble_pos = [50, 60]
    bubble.place()
    assert (bubble.x(), bubble.y()) == (50, 60)
    s.bubble_pos = [99999, 99999]      # that monitor is gone
    bubble.place()
    assert bubble.x() < 99999


def test_tray_icon_draws(qapp) -> None:
    from handcontrol.app import tray_icon
    on = tray_icon(True).pixmap(32, 32).toImage()
    off = tray_icon(False).pixmap(32, 32).toImage()
    assert on.pixelColor(16, 16).blue() > 200 and off.pixelColor(16, 16).blue() < 200


VIDEO = ROOT.parent / "Video-9174.mp4"


@pytest.mark.skipif(not VIDEO.exists(), reason="Video-9174.mp4 not found")
def test_whole_app_runs_on_video(tmp_path: Path) -> None:
    """Starts the real app (tray, overlay, bubble, tracker thread, engine) on the demo video in
    dry-run mode, lets it run, and checks what it would have done."""
    events = tmp_path / "events.txt"
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPDATA=str(tmp_path), PYTHONIOENCODING="utf-8",
               HOME=str(tmp_path), XDG_CONFIG_HOME=str(tmp_path))   # keep the log out of the real profile
    proc = subprocess.run(
        [sys.executable, "-m", "handcontrol", "--video", str(VIDEO), "--no-mirror", "--dry-run", "--no-loop",
         "--settings", str(tmp_path / "settings.json"), "--event-log", str(events), "--exit-after", "24", "--debug"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    log_text = proc.stdout + proc.stderr
    assert proc.returncode == 0, log_text[-3000:]
    assert "Traceback" not in log_text and "unhandled error" not in log_text, log_text[-3000:]
    assert "tracker: ready" in log_text
    lines = events.read_text().splitlines()
    kinds = [line.split()[1] for line in lines]
    # Live playback drops frames whenever the UI is busy, so exact timings vary from run to run
    # (test_real_footage.py checks every frame deterministically). Here: the pipeline works.
    assert "-> open palm" in log_text and "-> pinch" in log_text
    assert kinds.count("down") >= 3 and kinds.count("down") == kinds.count("up"), lines
    assert "zoom" not in kinds and "lock" not in kinds
