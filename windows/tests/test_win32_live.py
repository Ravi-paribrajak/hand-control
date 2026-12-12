"""Checks against the real Windows APIs. Skipped everywhere else.

Safe on your own PC: the mouse goes back where it was, the only key sent is Shift, and the test
window is a throw-away one this file opens. Nothing locks, closes or minimizes your windows."""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

if sys.platform != "win32":
    pytest.skip("needs real Windows", allow_module_level=True)

from handcontrol.platform_win import (  # noqa: E402
    HotkeyThread, SingleInstance, Win32, WindowsPlatform, autostart_command)

VK_SHIFT = 0x10

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def win32() -> Win32:
    return Win32()


@pytest.fixture(scope="module")
def plat(win32: Win32) -> WindowsPlatform:
    return WindowsPlatform(win32)


def test_every_dll_function_was_found(win32: Win32) -> None:
    missing = [name for name, value in vars(win32).items() if value is None and name[0].isupper()]
    assert missing == [] or set(missing) <= {"SetProcessDpiAwarenessContext", "GetDpiForSystem"}, missing


def test_struct_sizes_match_the_real_abi() -> None:
    from handcontrol import platform_win as pw
    expected = {"INPUT": 40, "MOUSEINPUT": 32, "KEYBDINPUT": 24, "MSG": 48} if ctypes.sizeof(ctypes.c_void_p) == 8 \
        else {"INPUT": 28, "MOUSEINPUT": 24, "KEYBDINPUT": 16, "MSG": 28}
    for name, size in expected.items():
        assert ctypes.sizeof(getattr(pw, name)) == size, name


def test_screen_geometry(plat: WindowsPlatform) -> None:
    s, wa = plat.screen_bounds(), plat.work_area()
    assert s.w >= 640 and s.h >= 480
    assert s.contains(wa.x + 1, wa.y + 1) and wa.w <= s.w and wa.h <= s.h
    assert 0.5 <= plat.scale() <= 5


def test_mouse_moves_and_comes_back(plat: WindowsPlatform) -> None:
    if plat.session_locked():
        pytest.skip("the screen is locked")
    start = plat.cursor_pos()
    s = plat.screen_bounds()
    target = (s.x + s.w // 2 + 37, s.y + s.h // 2 + 23)
    try:
        plat.move(target, dragging=False)
        time.sleep(0.05)
        got = plat.cursor_pos()
        assert abs(got[0] - target[0]) <= 1 and abs(got[1] - target[1]) <= 1, (got, target)
        assert plat.blocked_inputs == 0
    finally:
        plat.move(start, dragging=False)


def test_a_harmless_key_is_accepted(plat: WindowsPlatform) -> None:
    assert plat._send(plat._key(VK_SHIFT, False), plat._key(VK_SHIFT, True)) == 2


def test_session_is_not_locked_while_testing(plat: WindowsPlatform) -> None:
    assert plat.session_locked() is False


def test_foreground_queries_do_not_crash(plat: WindowsPlatform) -> None:
    assert isinstance(plat.frontmost_is_browser(), bool)


CHILD = textwrap.dedent("""
    import sys, time
    from PySide6.QtWidgets import QApplication, QWidget
    app = QApplication([])
    w = QWidget(); w.setWindowTitle("HandControl live test"); w.setGeometry(220, 240, 420, 300); w.show()
    print(int(w.winId()), flush=True)
    t = time.time()
    while time.time() - t < 30:
        app.processEvents(); time.sleep(0.01)
""")


def real_desktop_env(**extra: str) -> dict[str, str]:
    """conftest.py puts Qt in offscreen mode for the UI tests; these child processes need the
    real desktop."""
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env


@pytest.fixture
def other_window():
    proc = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True, env=real_desktop_env())
    try:
        hwnd = int(proc.stdout.readline())   # type: ignore[union-attr]
        time.sleep(0.6)
        yield hwnd, proc.pid
    finally:
        proc.kill()


def test_find_and_throw_a_window_of_another_app(plat: WindowsPlatform, other_window) -> None:
    hwnd, pid = other_window
    assert plat._pid(hwnd) == pid
    assert plat.process_name(hwnd) in ("python.exe", "pythonw.exe")
    r = plat.window_rect(hwnd)
    assert r is not None and r.w > 200 and r.h > 150
    centre = (r.x + r.w / 2, r.y + r.h / 2)
    found = plat.window_at(centre)
    assert found in (hwnd, None)  # None only if another always-on-top window covers that spot
    plat.move_window(hwnd, r.x + 90, r.y + 40)
    deadline = time.time() + 2
    while time.time() < deadline:   # SWP_ASYNCWINDOWPOS: the other app moves it itself
        r2 = plat.window_rect(hwnd)
        if r2 and (r2.x, r2.y) == (r.x + 90, r.y + 40):
            break
        time.sleep(0.05)
    assert r2 is not None and (r2.x, r2.y) == (r.x + 90, r.y + 40), "visible frame lands exactly where asked"
    assert (r2.w, r2.h) == (r.w, r.h)


def test_own_windows_are_never_thrown(plat: WindowsPlatform) -> None:
    hwnd = plat.w.GetForegroundWindow()
    mine = WindowsPlatform(plat.w, own_pid=plat._pid(hwnd)) if hwnd else None
    if mine is None:
        pytest.skip("no foreground window")
    assert mine.minimize_frontmost() is None


def test_single_instance(win32: Win32) -> None:
    name = f"Local\\HandControl.Test.{os.getpid()}"
    first = SingleInstance(win32, name)
    second = SingleInstance(win32, name)
    assert not first.already_running and second.already_running
    win32.CloseHandle(first.handle)
    win32.CloseHandle(second.handle)


def test_hotkey_thread_starts_and_stops(win32: Win32) -> None:
    from handcontrol.platform_win import MOD_ALT, MOD_CONTROL, MOD_NOREPEAT
    t = HotkeyThread(win32, lambda: None, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, 0x7E)   # Ctrl+Alt+F15
    t.start()
    assert t.ready.wait(2)
    t.stop()
    t.join(2)
    assert not t.is_alive()


def test_autostart_is_only_offered_for_the_exe() -> None:
    assert autostart_command() is None   # running from source: no "Start with Windows" entry


def test_mediapipe_runs_natively() -> None:
    import numpy as np
    from handcontrol.resources import asset
    from handcontrol.tracker import Landmarker
    m = Landmarker(asset("hand_landmarker.task"))
    blank = np.zeros((360, 640, 3), dtype=np.uint8)
    assert m.detect(blank, 0.0) == [] and m.detect(blank, 0.04) == []
    m.close()


def test_camera_probe_never_hangs() -> None:
    from handcontrol.tracker import open_camera
    result: list = []
    t = threading.Thread(target=lambda: result.append(open_camera(0)), daemon=True)
    t.start()
    t.join(20)
    assert not t.is_alive(), "opening the camera hung"
    cap = result[0]
    if cap is not None:
        cap.release()


def test_sounds_and_microphone_fail_gracefully() -> None:
    from handcontrol.settings import Settings
    from handcontrol.snap_listener import SnapListener
    from handcontrol.sounds import SoundPlayer
    SoundPlayer(Settings(persist=False)).play("pinch")
    mic = SnapListener()
    mic.start()
    time.sleep(0.3)
    mic.stop()


def make_video(path: Path, seconds: float = 3.0) -> Path:
    import cv2
    import numpy as np
    out = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), 30, (640, 360))
    for i in range(int(seconds * 30)):
        frame = np.full((360, 640, 3), 40 + i % 50, dtype=np.uint8)
        out.write(frame)
    out.release()
    return path


def run_app(cmd: list[str], tmp_path: Path) -> str:
    events = tmp_path / "events.txt"
    proc = subprocess.run(cmd + ["--video", str(make_video(tmp_path / "blank.mp4")), "--dry-run", "--no-loop",
                                 "--settings", str(tmp_path / "s.json"), "--event-log", str(events),
                                 "--exit-after", "6"],
                          cwd=ROOT, env=real_desktop_env(APPDATA=str(tmp_path)), capture_output=True,
                          encoding="utf-8", errors="replace", timeout=120)
    log = (tmp_path / "HandControl" / "handcontrol.log").read_text(encoding="utf-8")
    assert proc.returncode == 0, log[-3000:] + proc.stderr[-2000:]
    assert "tracker: ready" in log and "Traceback" not in log, log[-3000:]
    return log


def test_whole_app_starts_with_real_windows_ui(tmp_path: Path) -> None:
    """Real tray icon, overlay and bubble on the real desktop, fed by a blank video."""
    run_app([sys.executable, "-m", "handcontrol"], tmp_path)


EXE = ROOT / "dist" / "HandControl" / "HandControl.exe"


@pytest.mark.skipif(not EXE.exists(), reason="build.bat hasn't been run")
def test_built_exe_starts(tmp_path: Path) -> None:
    run_app([str(EXE)], tmp_path)
