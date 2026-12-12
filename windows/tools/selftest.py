"""Checks this PC can run Hand Control: Python, packages, the hand-tracking model, camera,
microphone, screen and tray. Changes nothing. Run:  .venv\\Scripts\\python tools\\selftest.py"""
from __future__ import annotations

import platform
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

results: list[tuple[str, bool, str]] = []


def check(name: str, fn, required: bool = True) -> None:
    try:
        detail = fn() or ""
        results.append((name, True, detail))
        print(f"  OK    {name}: {detail}")
    except Exception as e:   # noqa: BLE001 - report every problem, don't stop at the first
        results.append((name, not required, str(e)))
        print(f"  {'FAIL' if required else 'WARN'}  {name}: {e}")


def python() -> str:
    if sys.version_info < (3, 12):
        raise RuntimeError(f"Python {platform.python_version()} is too old, install Python 3.13")
    return f"{platform.python_version()} {platform.machine()} on {platform.platform()}"


def packages() -> str:
    from importlib.metadata import version
    names = ["mediapipe", "opencv-contrib-python", "PySide6-Essentials", "sounddevice", "numpy"]
    return ", ".join(f"{n} {version(n)}" for n in names)


def model() -> str:
    import numpy as np
    from handcontrol.resources import asset
    from handcontrol.tracker import Landmarker
    t = time.perf_counter()
    m = Landmarker(asset("hand_landmarker.task"))
    load = time.perf_counter() - t
    blank = np.zeros((360, 640, 3), dtype=np.uint8)
    m.detect(blank, 0.0)
    t = time.perf_counter()
    for i in range(1, 11):
        m.detect(blank, i / 30)
    per = (time.perf_counter() - t) / 10
    m.close()
    return f"loaded in {load:.1f} s, {per * 1000:.0f} ms per frame"


def cameras() -> str:
    from handcontrol.tracker import open_camera
    found = []
    for i in range(3):
        cap = open_camera(i)
        if cap is None:
            continue
        ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            found.append(f"camera {i + 1}: {frame.shape[1]}x{frame.shape[0]}")
    if not found:
        raise RuntimeError("no camera found. Windows Settings > Privacy & security > Camera: turn on "
                           "'Let desktop apps access your camera', and close other apps using it")
    return "; ".join(found)


def microphone() -> str:
    import sounddevice as sd
    dev = sd.query_devices(kind="input")
    return f"{dev['name']} (only used for the snap gesture)"


def screen() -> str:
    if sys.platform != "win32":
        return "skipped (not Windows)"
    from handcontrol.platform_win import WindowsPlatform
    p = WindowsPlatform()
    s, wa = p.screen_bounds(), p.work_area()
    return f"{s.w}x{s.h} px, scale {p.scale():.2f}, work area {wa.w}x{wa.h}, locked={p.session_locked()}"


def tray() -> str:
    from PySide6.QtWidgets import QApplication, QSystemTrayIcon
    app = QApplication.instance() or QApplication([])  # noqa: F841 - keep it alive
    if not QSystemTrayIcon.isSystemTrayAvailable():
        raise RuntimeError("no system tray")
    return f"available ({len(QApplication.screens())} screen(s))"


def main() -> int:
    print("Hand Control self-test\n")
    check("Python", python)
    check("Packages", packages)
    check("Hand-tracking model", model)
    check("Camera", cameras)
    check("Microphone", microphone, required=False)
    check("System tray", tray)   # starts Qt, which switches this process to real pixels
    check("Screen", screen)
    failed = [name for name, ok, _ in results if not ok]
    print("\nAll good: run run.bat" if not failed else f"\nProblems: {', '.join(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
