"""The Windows layer, checked without Windows: exact struct layouts (Windows x64/ARM64 ABI) and
every call into user32/kernel32/dwmapi, decoded from the bytes SendInput would receive.

On Windows itself, test_win32_live.py additionally calls the real DLLs."""
from __future__ import annotations

import ctypes
import struct
from typing import Any, Callable

import pytest

from handcontrol import platform_win as pw
from handcontrol.platform_win import INPUT, KEYBDINPUT, MOUSEINPUT, MSG, POINT, RECT, Win32, WindowsPlatform


# --- ABI -------------------------------------------------------------------------------

def test_struct_sizes_match_windows_x64() -> None:
    assert ctypes.sizeof(ctypes.c_void_p) == 8, "tests assume a 64-bit Python, like Windows x64/ARM64"
    assert ctypes.sizeof(POINT) == 8
    assert ctypes.sizeof(RECT) == 16
    assert ctypes.sizeof(MOUSEINPUT) == 32
    assert ctypes.sizeof(KEYBDINPUT) == 24
    assert ctypes.sizeof(INPUT) == 40      # SendInput fails with ERROR_INVALID_PARAMETER if this is off
    assert ctypes.sizeof(MSG) == 48


def test_struct_offsets_match_windows_x64() -> None:
    assert [(n, getattr(MOUSEINPUT, n).offset) for n, _ in MOUSEINPUT._fields_] == [
        ("dx", 0), ("dy", 4), ("mouseData", 8), ("dwFlags", 12), ("time", 16), ("dwExtraInfo", 24)]
    assert [(n, getattr(KEYBDINPUT, n).offset) for n, _ in KEYBDINPUT._fields_] == [
        ("wVk", 0), ("wScan", 2), ("dwFlags", 4), ("time", 8), ("dwExtraInfo", 16)]
    assert INPUT.type.offset == 0 and INPUT.u.offset == 8
    assert [(n, getattr(MSG, n).offset) for n, _ in MSG._fields_] == [
        ("hwnd", 0), ("message", 8), ("wParam", 16), ("lParam", 24), ("time", 32), ("pt", 36), ("lPrivate", 44)]


# --- Fake DLLs -------------------------------------------------------------------------

class Fn:
    def __init__(self, name: str, dll: "FakeDLL"):
        self.name, self.dll = name, dll
        self.restype: Any = None
        self.argtypes: Any = None

    def __call__(self, *args: Any) -> Any:
        self.dll._calls.append((self.name, args))
        impl = self.dll._impls.get(self.name)   # looked up per call, so a test can swap it later
        return impl(*args) if impl else 1


class FakeDLL:
    def __init__(self, calls: list, **impls: Callable[..., Any]):
        self._calls, self._impls, self._fns = calls, impls, {}

    def __getattr__(self, name: str) -> Fn:
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._fns:
            self._fns[name] = Fn(name, self)
        return self._fns[name]


def decode(arr: Any, count: int) -> list[tuple]:
    """Read INPUT records back from raw memory, exactly as Windows would."""
    raw = ctypes.string_at(ctypes.addressof(arr), 40 * count)
    out = []
    for i in range(count):
        rec = raw[40 * i: 40 * (i + 1)]
        kind = struct.unpack_from("<I", rec, 0)[0]
        if kind == 0:
            dx, dy, data, flags = struct.unpack_from("<iiII", rec, 8)
            out.append(("mouse", dx, dy, data, flags))
        else:
            vk, scan, flags = struct.unpack_from("<HHI", rec, 8)
            out.append(("key", vk, flags))
    return out


class World:
    """A pretend desktop: monitors, windows, processes."""

    def __init__(self) -> None:
        self.calls: list = []
        self.sent: list[list[tuple]] = []
        self.metrics = {0: 1920, 1: 1080, 76: 0, 77: 0, 78: 1920, 79: 1080}
        self.work = (0, 0, 1920, 1032)
        self.dpi = 96
        self.cursor = (640, 360)
        self.windows: dict[int, dict] = {}
        self.foreground = 0
        self.at_point = 0
        self.processes = {111: r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                          222: r"C:\Users\me\AppData\Roaming\Spotify\Spotify.exe",
                          333: r"C:\Windows\explorer.exe"}
        self.own_pid = 999
        self.desktop_ok = True
        self.send_limit: int | None = None

        def send(n: int, arr: Any, size: int) -> int:
            assert size == 40
            self.sent.append(decode(arr, n))
            return n if self.send_limit is None else min(n, self.send_limit)

        def get_rect(hwnd: Any, ref: Any) -> int:
            w = self.windows.get(hwnd)
            if not w:
                return 0
            r = ref._obj
            r.left, r.top, r.right, r.bottom = w["outer"]
            return 1

        def dwm(hwnd: Any, attr: int, ref: Any, size: int) -> int:
            w = self.windows.get(hwnd)
            if attr != 9 or not w or size != 16:
                return -1
            r = ref._obj
            r.left, r.top, r.right, r.bottom = w["visible"]
            return 0

        def pid_of(hwnd: Any, ref: Any) -> int:
            ref._obj.value = self.windows.get(hwnd, {}).get("pid", 0)
            return 1

        def class_name(hwnd: Any, buf: Any, n: int) -> int:
            name = self.windows.get(hwnd, {}).get("cls", "")
            buf.value = name
            return len(name)

        def title(hwnd: Any, buf: Any, n: int) -> int:
            t = self.windows.get(hwnd, {}).get("title", "")
            buf.value = t
            return len(t)

        def open_process(access: int, inherit: bool, pid: int) -> int:
            assert access == 0x1000, "least privilege: PROCESS_QUERY_LIMITED_INFORMATION"
            return 5000 + pid if pid in self.processes else 0

        def image_name(h: int, flags: int, buf: Any, size_ref: Any) -> int:
            path = self.processes[h - 5000]
            buf.value = path
            size_ref._obj.value = len(path)
            return 1

        def spi(action: int, ui: int, ref: Any, win_ini: int) -> int:
            assert action == 0x30
            r = ref._obj
            r.left, r.top, r.right, r.bottom = self.work
            return 1

        def cursor(ref: Any) -> int:
            ref._obj.x, ref._obj.y = self.cursor
            return 1

        self.user32 = FakeDLL(
            self.calls,
            SendInput=send,
            GetSystemMetrics=lambda i: self.metrics[i],
            GetCursorPos=cursor,
            WindowFromPoint=lambda pt: self.at_point,
            GetAncestor=lambda h, flag: self.windows.get(h, {}).get("root", h),
            GetWindowRect=get_rect,
            SetWindowPos=lambda *a: 1,
            IsZoomed=lambda h: int(self.windows.get(h, {}).get("max", False)),
            IsIconic=lambda h: 0,
            IsWindowVisible=lambda h: 1,
            GetForegroundWindow=lambda: self.foreground,
            GetWindowThreadProcessId=pid_of,
            GetClassNameW=class_name,
            GetWindowTextW=title,
            ShowWindow=lambda h, cmd: 1,
            LockWorkStation=lambda: 1,
            SystemParametersInfoW=spi,
            GetDoubleClickTime=lambda: 500,
            GetDpiForSystem=lambda: self.dpi,
            OpenInputDesktop=lambda *a: 77 if self.desktop_ok else 0,
            SwitchDesktop=lambda h: 1,
            CloseDesktop=lambda h: 1,
        )
        self.kernel32 = FakeDLL(self.calls, OpenProcess=open_process, QueryFullProcessImageNameW=image_name,
                                CloseHandle=lambda h: 1, GetCurrentThreadId=lambda: 4242)
        self.dwmapi = FakeDLL(self.calls, DwmGetWindowAttribute=dwm)
        self.win32 = Win32(self.user32, self.kernel32, self.dwmapi)
        self.platform = WindowsPlatform(self.win32, own_pid=self.own_pid)

    def add_window(self, hwnd: int, pid: int, visible: tuple, border: int = 7, cls: str = "Chrome_WidgetWin_1",
                   **extra: Any) -> None:
        l, t, r, b = visible
        self.windows[hwnd] = dict(pid=pid, cls=cls, visible=visible,
                                  outer=(l - border, t, r + border, b + border), **extra)

    def names(self) -> list[str]:
        return [c[0] for c in self.calls]


@pytest.fixture
def world() -> World:
    return World()


# --- Mouse ----------------------------------------------------------------------------

ABS_MOVE = 0x0001 | 0x8000 | 0x4000


def test_prototypes_are_declared(world: World) -> None:
    fn = world.user32.SendInput
    assert fn.restype is pw.UINT and fn.argtypes[1]._type_ is INPUT
    assert world.user32.WindowFromPoint.argtypes == [POINT], "POINT is passed by value"
    assert world.user32.SetWindowPos.argtypes[0] is pw.HWND


def test_move_maps_corners_to_absolute_range(world: World) -> None:
    p = world.platform
    p.move((0, 0), dragging=False)
    p.move((1919, 1079), dragging=False)
    p.move((959.5, 539.5), dragging=False)
    assert world.sent == [[("mouse", 0, 0, 0, ABS_MOVE)], [("mouse", 65535, 65535, 0, ABS_MOVE)],
                          [("mouse", 32768, 32768, 0, ABS_MOVE)]]


def test_move_with_second_monitor_on_the_left(world: World) -> None:
    world.metrics.update({76: -2560, 78: 2560 + 1920, 79: 1440})
    world.platform.move((0, 0), dragging=False)
    (_, dx, dy, _, _), = world.sent[0]
    assert dx == round(2560 * 65535 / (4480 - 1)) and dy == 0


def test_click_sends_move_then_button_atomically(world: World) -> None:
    p = world.platform
    p.mouse_down((100, 200))
    p.mouse_up((100, 200))
    down, up = world.sent
    assert [e[4] for e in down] == [ABS_MOVE, 0x0002]
    assert [e[4] for e in up] == [ABS_MOVE, 0x0004]
    assert down[0][1:3] == up[0][1:3]


def test_scroll_converts_points_to_wheel_units(world: World) -> None:
    p = world.platform
    p.scroll(100)
    p.scroll(-100)
    assert world.sent[0] == [("mouse", 0, 0, 120, 0x0800)]
    assert world.sent[1] == [("mouse", 0, 0, (-120) & 0xFFFFFFFF, 0x0800)], "negative = two's complement"


def test_scroll_keeps_fractions_and_caps_bursts(world: World) -> None:
    p = world.platform
    for _ in range(10):
        p.scroll(0.6)       # 0.72 wheel units each: nothing is lost
    total = sum(e[3] for batch in world.sent for e in batch)
    assert total == 7
    world.sent.clear()
    p.scroll(10_000)
    assert world.sent == [[("mouse", 0, 0, 480, 0x0800)]]


# --- Keyboard --------------------------------------------------------------------------

def test_zoom_is_ctrl_plus_wheel(world: World) -> None:
    world.platform.zoom(True)
    world.platform.zoom(False)
    zin, zout = world.sent
    assert zin == [("key", 0x11, 0), ("mouse", 0, 0, 120, 0x0800), ("key", 0x11, 0x2)]
    assert zout[1][3] == (-120) & 0xFFFFFFFF


def test_media_keys_are_extended_keys(world: World) -> None:
    world.platform.media("next")
    world.platform.media("previous")
    assert world.sent == [[("key", 0xB0, 0x1), ("key", 0xB0, 0x3)], [("key", 0xB1, 0x1), ("key", 0xB1, 0x3)]]


def test_close_tab_is_ctrl_w(world: World) -> None:
    world.platform.close_tab()
    assert world.sent == [[("key", 0x11, 0), ("key", 0x57, 0), ("key", 0x57, 2), ("key", 0x11, 2)]]


def test_lock(world: World) -> None:
    world.platform.lock_screen()
    assert "LockWorkStation" in world.names()


def test_blocked_input_is_logged_once(world: World, caplog: pytest.LogCaptureFixture) -> None:
    world.send_limit = 0   # e.g. an admin window is focused (UIPI)
    for _ in range(5):
        world.platform.move((5, 5), dragging=False)
    assert world.platform.blocked_inputs == 5
    assert sum("administrator" in r.message for r in caplog.records) == 1


# --- Screen ----------------------------------------------------------------------------

def test_screen_work_area_scale_cursor(world: World) -> None:
    p = world.platform
    assert (p.screen_bounds().w, p.screen_bounds().h) == (1920, 1080)
    assert p.work_area().h == 1032
    world.dpi = 144
    assert p.scale() == 1.5
    assert p.cursor_pos() == (640.0, 360.0)


# --- Apps and windows -------------------------------------------------------------------

def test_browser_detection(world: World) -> None:
    world.add_window(10, 111, (0, 0, 800, 600))
    world.add_window(20, 222, (0, 0, 800, 600), cls="Chrome_WidgetWin_0")
    world.foreground = 10
    assert world.platform.frontmost_is_browser()
    world.foreground = 20
    assert not world.platform.frontmost_is_browser()
    assert ("CloseHandle", (5111,)) in world.calls, "process handles are closed"


def test_minimize_frontmost_names_the_app(world: World) -> None:
    world.add_window(20, 222, (0, 0, 800, 600))
    world.foreground = 20
    assert world.platform.minimize_frontmost() == "Spotify"
    assert ("ShowWindow", (20, 6)) in world.calls


def test_minimize_never_touches_desktop_taskbar_or_itself(world: World) -> None:
    world.add_window(30, 333, (0, 0, 1920, 1080), cls="Progman")
    world.add_window(31, 333, (0, 1032, 1920, 1080), cls="Shell_TrayWnd")
    world.add_window(32, world.own_pid, (0, 0, 300, 200))
    for hwnd in (30, 31, 32, 0):
        world.foreground = hwnd
        assert world.platform.minimize_frontmost() is None
    assert "ShowWindow" not in world.names()


def test_explorer_gets_a_friendly_name(world: World) -> None:
    world.add_window(40, 333, (0, 0, 800, 600), cls="CabinetWClass")
    world.foreground = 40
    assert world.platform.minimize_frontmost() == "File Explorer"


def test_window_at_finds_top_level_window(world: World) -> None:
    world.add_window(50, 222, (100, 100, 900, 700))
    world.windows[51] = dict(root=50)            # a child control inside it
    world.at_point = 51
    assert world.platform.window_at((300, 300)) == 50


def test_window_at_skips_unthrowable(world: World) -> None:
    world.add_window(60, 222, (0, 0, 1920, 1032), max=True)
    world.add_window(61, 333, (0, 0, 1920, 1080), cls="WorkerW")
    world.add_window(62, world.own_pid, (0, 0, 352, 198))
    for hwnd in (60, 61, 62, 0):
        world.at_point = hwnd
        assert world.platform.window_at((10, 10)) is None


def test_window_rect_uses_visible_frame_and_move_compensates_borders(world: World) -> None:
    world.add_window(70, 222, (100, 50, 900, 650), border=7)
    p = world.platform
    r = p.window_rect(70)
    assert (r.x, r.y, r.w, r.h) == (100, 50, 800, 600)
    p.move_window(70, 0, 0)
    name, args = [c for c in world.calls if c[0] == "SetWindowPos"][-1]
    assert args[2:4] == (-7, 0), "invisible 7 px border is outside the screen so the visible edge touches it"
    flags = args[6]
    assert flags & pw.SWP_ASYNCWINDOWPOS and flags & pw.SWP_NOSIZE and flags & pw.SWP_NOACTIVATE


def test_window_rect_without_dwm(world: World) -> None:
    world.add_window(71, 222, (100, 50, 900, 650), border=7)
    world.win32.DwmGetWindowAttribute = None
    r = world.platform.window_rect(71)
    assert (r.x, r.w) == (93, 814)


def test_session_locked(world: World) -> None:
    assert not world.platform.session_locked()
    world.desktop_ok = False
    assert world.platform.session_locked()


# --- Hotkey and single instance --------------------------------------------------------------

def test_hotkey_thread_calls_back_and_unregisters(world: World) -> None:
    messages = iter([pw.WM_HOTKEY, 0x0113, pw.WM_HOTKEY, None])

    def get_message(ref: Any, hwnd: Any, lo: int, hi: int) -> int:
        m = next(messages)
        if m is None:
            return 0          # WM_QUIT
        ref._obj.message = m
        return 1

    world.user32._impls["GetMessageW"] = get_message
    world.user32._impls["RegisterHotKey"] = lambda h, i, mods, vk: 1
    hits = []
    t = pw.HotkeyThread(world.win32, lambda: hits.append(1))
    t.start()
    t.join(2)
    assert hits == [1, 1]
    reg = [c for c in world.calls if c[0] == "RegisterHotKey"][0][1]
    assert reg[2] == pw.MOD_CONTROL | pw.MOD_ALT | pw.MOD_NOREPEAT and reg[3] == ord("H")
    assert "UnregisterHotKey" in world.names()
    t.stop()
    assert ("PostThreadMessageW", (4242, pw.WM_QUIT, 0, 0)) in world.calls


def test_hotkey_taken_by_another_app(world: World) -> None:
    world.user32._impls["RegisterHotKey"] = lambda *a: 0
    t = pw.HotkeyThread(world.win32, lambda: None)
    t.start()
    t.join(2)
    assert not t.registered and "GetMessageW" not in world.names()


def test_single_instance(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    world.kernel32._impls["CreateMutexW"] = lambda *a: 1234
    monkeypatch.setattr(pw, "get_last_error", lambda: pw.ERROR_ALREADY_EXISTS)
    assert pw.SingleInstance(world.win32).already_running
    monkeypatch.setattr(pw, "get_last_error", lambda: 0)
    assert not pw.SingleInstance(world.win32).already_running
