"""Checks against the real Windows APIs. Skipped everywhere else.

Safe on your own PC: clicks, drags, scrolling, Ctrl+W and minimize only go to a throw-away window
this file opens (checked to be in front first), and the mouse goes back where it was. Nothing locks,
closes or minimizes your own windows. Keep your hands off the mouse for the few seconds it takes."""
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
    POINT, HotkeyThread, SingleInstance, Win32, WindowsPlatform, autostart_command, set_dpi_aware)
from handcontrol.settings import Rect  # noqa: E402
from handcontrol.thrower import WindowThrower  # noqa: E402

VK_SHIFT = 0x10

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def win32() -> Win32:
    w = Win32()
    set_dpi_aware(w)   # real pixels, like the app (Qt does it there)
    return w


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
    import os, time
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QApplication, QWidget

    def say(*a): print(*a, flush=True)

    class W(QWidget):
        def mousePressEvent(self, e): say("press")
        def mouseReleaseEvent(self, e): say("release")
        def mouseDoubleClickEvent(self, e): say("double")
        def mouseMoveEvent(self, e): say("dragmove")     # only sent while a button is held
        def wheelEvent(self, e):
            ctrl = bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier)
            say("zoom" if ctrl else "wheel", e.angleDelta().y())
        def keyPressEvent(self, e):
            if e.key() == Qt.Key.Key_W and e.modifiers() & Qt.KeyboardModifier.ControlModifier: say("ctrl+w")

    app = QApplication([])
    w = W(); w.setWindowTitle("HandControl live test"); w.setGeometry(220, 240, 420, 300)
    w.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint); w.show()
    # In a .venv, python.exe starts the real Python as a second process: report that one's id.
    say(int(w.winId()), os.getpid())
    t = time.time()
    while time.time() - t < 40:
        app.processEvents(); time.sleep(0.005)
""")


class OtherApp:
    """A small window in another process that reports the input it receives."""

    def __init__(self, plat: WindowsPlatform):
        self.plat = plat
        self.proc = subprocess.Popen([sys.executable, "-c", CHILD], stdout=subprocess.PIPE, text=True,
                                     env=real_desktop_env())
        assert self.proc.stdout is not None
        self.hwnd, self.pid = map(int, self.proc.stdout.readline().split())
        self.events: list[str] = []
        threading.Thread(target=self._read, daemon=True).start()
        time.sleep(0.6)

    def _read(self) -> None:
        for line in self.proc.stdout:   # type: ignore[union-attr]
            self.events.append(line.strip())

    def rect(self) -> Rect:
        r = self.plat.window_rect(self.hwnd)
        assert r is not None
        return r

    def centre(self) -> tuple[float, float]:
        r = self.rect()
        return (r.x + r.w / 2, r.y + r.h / 2)

    def check_nothing_covers_it(self) -> None:
        x, y = self.centre()
        hit = self.plat.w.WindowFromPoint(POINT(int(x), int(y)))
        root = self.plat.w.GetAncestor(hit, 2) if hit else None
        if root != self.hwnd:
            listing = "\n  ".join(windows_on_screen(self.plat))
            who = "nothing"
            if root:    # system screens such as Start aren't in the listing, so name it here
                who = (f"{root} {self.plat.process_name(root)} class={self.plat._class_name(root)!r} "
                       f"title={self.plat._title(root)!r} {self.plat.window_rect(root)}")
            raise AssertionError(f"test window {self.hwnd} is covered at {x:.0f},{y:.0f} by {who}. "
                                 f"Normal windows, front to back:\n  {listing}")

    def wait_for(self, *wanted: str, seconds: float = 3) -> None:
        deadline = time.time() + seconds
        while time.time() < deadline:
            if all(w in self.events for w in wanted):
                return
            time.sleep(0.02)
        raise AssertionError(f"wanted {wanted}, the window got {self.events}")

    def bring_to_front(self) -> None:
        """Click it, then make sure it really has the keyboard before any key is sent."""
        self.check_nothing_covers_it()     # never click someone else's window
        self.plat.mouse_down(self.centre())
        self.plat.mouse_up(self.centre())
        self.wait_for("press", "release")
        assert self.plat.w.GetForegroundWindow() == self.hwnd, "test window isn't in front"
        time.sleep(0.6)      # longer than a double-click
        self.events.clear()


def windows_on_screen(plat: WindowsPlatform) -> list[str]:
    """Visible top-level windows, front to back: says what is in the way when a test can't click."""
    found: list[str] = []
    proc_type = ctypes.WINFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p)   # type: ignore[attr-defined]

    def visit(hwnd: int, _: object) -> int:
        if plat.w.IsWindowVisible(hwnd):
            r = plat.window_rect(hwnd)
            if r is not None and r.w > 1 and r.h > 1:
                ex = plat.w.user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20) & 0xFFFFFFFF
                found.append(f"{hwnd} {plat.process_name(hwnd)} class={plat._class_name(hwnd)!r} "
                             f"title={plat._title(hwnd)!r} at {r.x},{r.y} {r.w}x{r.h} exstyle={ex:#x}")
        return 1

    plat.w.user32.EnumWindows(proc_type(visit), 0)
    return found


def real_desktop_env(**extra: str) -> dict[str, str]:
    """conftest.py puts Qt in offscreen mode for the UI tests; these child processes need the
    real desktop."""
    env = {k: v for k, v in os.environ.items() if k != "QT_QPA_PLATFORM"}
    env.update(PYTHONIOENCODING="utf-8", **extra)
    return env


@pytest.fixture
def other(plat: WindowsPlatform):
    if plat.session_locked():
        pytest.skip("the screen is locked")
    mouse = plat.cursor_pos()
    app = OtherApp(plat)
    try:
        yield app
    finally:
        app.proc.kill()
        plat.move(mouse, dragging=False)


def test_find_and_move_a_window_of_another_app(plat: WindowsPlatform, other: OtherApp) -> None:
    assert plat._pid(other.hwnd) == other.pid
    assert plat.process_name(other.hwnd) in ("python.exe", "pythonw.exe")
    r = other.rect()
    assert r.w > 200 and r.h > 150
    other.check_nothing_covers_it()
    assert plat.window_at(other.centre()) == other.hwnd
    plat.move_window(other.hwnd, r.x + 90, r.y + 40)
    deadline = time.time() + 2
    while time.time() < deadline:   # SWP_ASYNCWINDOWPOS: the other app moves it itself
        r2 = other.rect()
        if (r2.x, r2.y) == (r.x + 90, r.y + 40):
            break
        time.sleep(0.05)
    assert (r2.x, r2.y) == (r.x + 90, r.y + 40), "visible frame lands exactly where asked"
    assert (r2.w, r2.h) == (r.w, r.h)


def test_thrown_window_bounces_inside_the_screen(plat: WindowsPlatform, other: OtherApp) -> None:
    start, area = other.rect(), plat.work_area()
    thrower = WindowThrower(plat)
    assert thrower.fling(other.hwnd, 3000 * plat.scale(), -1800 * plat.scale())
    seen = []
    deadline = time.monotonic() + 5
    while thrower.active and time.monotonic() < deadline:
        thrower.tick(time.monotonic())
        time.sleep(1 / 60)
        seen.append(other.rect())
    assert not thrower.active, "it comes to rest"
    assert max(abs(r.x - start.x) for r in seen) > 100, "it really flew"
    for r in seen:
        assert r.x >= area.x - 1 and r.y >= area.y - 1 and r.max_x <= area.max_x + 1 and r.max_y <= area.max_y + 1
    assert (seen[-1].w, seen[-1].h) == (start.w, start.h)


def test_click_double_click_and_drag_arrive(plat: WindowsPlatform, other: OtherApp) -> None:
    other.bring_to_front()
    c = other.centre()
    for _ in range(2):
        plat.mouse_down(c)
        plat.mouse_up(c)
        time.sleep(0.05)
    other.wait_for("press", "double", "release")
    time.sleep(0.6)
    other.events.clear()
    plat.mouse_down(c)
    for i in range(1, 11):
        plat.move((c[0] + 5 * i, c[1] + 3 * i), dragging=True)
        time.sleep(0.01)
    plat.mouse_up((c[0] + 50, c[1] + 30))
    other.wait_for("press", "dragmove", "release")
    assert other.events[0] == "press" and other.events[-1] == "release"


def test_scroll_zoom_and_close_tab_arrive(plat: WindowsPlatform, other: OtherApp) -> None:
    other.bring_to_front()
    plat._wheel_rest = 0.0
    plat.scroll(100)
    other.wait_for("wheel 120")
    plat.scroll(-50)
    other.wait_for("wheel -60")
    plat.zoom(True)
    other.wait_for("zoom 120")
    plat.zoom(False)
    other.wait_for("zoom -120")
    assert plat.w.GetForegroundWindow() == other.hwnd
    plat.close_tab()
    other.wait_for("ctrl+w")
    assert plat.blocked_inputs == 0


def test_minimize_frontmost_but_never_our_own(plat: WindowsPlatform, other: OtherApp) -> None:
    other.bring_to_front()
    mine = WindowsPlatform(plat.w, own_pid=other.pid)    # pretend that window is Hand Control's
    assert mine.window_at(other.centre()) is None
    assert mine.minimize_frontmost() is None and not plat.w.IsIconic(other.hwnd)
    assert plat.frontmost_is_browser() is False
    assert plat.w.GetForegroundWindow() == other.hwnd
    assert plat.minimize_frontmost() == "Python"
    deadline = time.time() + 2
    while not plat.w.IsIconic(other.hwnd) and time.time() < deadline:
        time.sleep(0.02)
    assert plat.w.IsIconic(other.hwnd)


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
