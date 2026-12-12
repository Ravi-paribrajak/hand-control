"""Windows implementation: mouse, scroll, keys, media keys, windows, lock (pure ctypes, no pywin32).

All structures use fixed-size integer types so they have the exact Windows x64/ARM64 layout
(and can be unit-tested on any 64-bit OS with fake DLLs)."""
from __future__ import annotations

import ctypes
import logging
import math
import ntpath
import os
import sys
import threading
import time
from ctypes import POINTER, Structure, Union, byref, c_int, c_int32, c_size_t, c_ssize_t, c_uint16, c_uint32, c_void_p, c_wchar_p, sizeof
from typing import Any, Callable

from .settings import Rect

log = logging.getLogger(__name__)

LONG = c_int32
DWORD = c_uint32
UINT = c_uint32
WORD = c_uint16
BOOL = c_int32
ULONG_PTR = c_size_t
WPARAM = c_size_t
LPARAM = c_ssize_t
HANDLE = c_void_p
HWND = c_void_p
HRESULT = c_int32


class POINT(Structure):
    _fields_ = [("x", LONG), ("y", LONG)]


class RECT(Structure):
    _fields_ = [("left", LONG), ("top", LONG), ("right", LONG), ("bottom", LONG)]


class MOUSEINPUT(Structure):
    _fields_ = [("dx", LONG), ("dy", LONG), ("mouseData", DWORD), ("dwFlags", DWORD),
                ("time", DWORD), ("dwExtraInfo", ULONG_PTR)]


class KEYBDINPUT(Structure):
    _fields_ = [("wVk", WORD), ("wScan", WORD), ("dwFlags", DWORD), ("time", DWORD),
                ("dwExtraInfo", ULONG_PTR)]


class HARDWAREINPUT(Structure):
    _fields_ = [("uMsg", DWORD), ("wParamL", WORD), ("wParamH", WORD)]


class _INPUTUNION(Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", DWORD), ("u", _INPUTUNION)]


class MSG(Structure):
    _fields_ = [("hwnd", HWND), ("message", UINT), ("wParam", WPARAM), ("lParam", LPARAM),
                ("time", DWORD), ("pt", POINT), ("lPrivate", DWORD)]


INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
WHEEL_DELTA = 120

VK_CONTROL = 0x11
VK_W = 0x57
VK_H = 0x48
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
MEDIA_KEYS = {"next": VK_MEDIA_NEXT_TRACK, "previous": VK_MEDIA_PREV_TRACK, "play": VK_MEDIA_PLAY_PAUSE}

SM_CXSCREEN, SM_CYSCREEN = 0, 1
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SPI_GETWORKAREA = 0x0030
GA_ROOT = 2
SW_MINIMIZE = 6
SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_ASYNCWINDOWPOS = 0x1, 0x2, 0x4, 0x10, 0x4000
HWND_TOPMOST = -1
DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DESKTOP_SWITCHDESKTOP = 0x0100
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
ERROR_ALREADY_EXISTS = 183
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4

BROWSERS = {
    "chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe",
    "vivaldi.exe", "arc.exe", "zen.exe", "librewolf.exe", "waterfox.exe", "chromium.exe",
    "floorp.exe", "thorium.exe", "yandex.exe", "browser.exe",
}
# Desktop, taskbar and Start: never minimize or throw these.
SHELL_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
                 "Windows.UI.Core.CoreWindow", "NotifyIconOverflowWindow", "TopLevelWindowForOverflowXamlIsland"}
FRIENDLY_NAMES = {"explorer": "File Explorer", "msedge": "Edge", "winword": "Word", "excel": "Excel",
                  "powerpnt": "PowerPoint", "code": "VS Code", "applicationframehost": ""}


def _sig(dll: Any, name: str, restype: Any, *argtypes: Any) -> Any:
    fn = getattr(dll, name)
    fn.restype = restype
    fn.argtypes = list(argtypes)
    return fn


class Win32:
    """Thin typed wrapper around the DLL functions we use. Pass fakes to test without Windows."""

    def __init__(self, user32: Any = None, kernel32: Any = None, dwmapi: Any = None):
        if user32 is None:
            windll = getattr(ctypes, "WinDLL")
            user32 = windll("user32", use_last_error=True)
            kernel32 = windll("kernel32", use_last_error=True)
            try:
                dwmapi = windll("dwmapi")
            except OSError:
                dwmapi = None
        self.user32, self.kernel32, self.dwmapi = user32, kernel32, dwmapi
        u, k = user32, kernel32
        self.SendInput = _sig(u, "SendInput", UINT, UINT, POINTER(INPUT), c_int)
        self.GetSystemMetrics = _sig(u, "GetSystemMetrics", c_int, c_int)
        self.GetCursorPos = _sig(u, "GetCursorPos", BOOL, POINTER(POINT))
        self.WindowFromPoint = _sig(u, "WindowFromPoint", HWND, POINT)
        self.GetAncestor = _sig(u, "GetAncestor", HWND, HWND, UINT)
        self.GetWindowRect = _sig(u, "GetWindowRect", BOOL, HWND, POINTER(RECT))
        self.SetWindowPos = _sig(u, "SetWindowPos", BOOL, HWND, HWND, c_int, c_int, c_int, c_int, UINT)
        self.IsZoomed = _sig(u, "IsZoomed", BOOL, HWND)
        self.IsIconic = _sig(u, "IsIconic", BOOL, HWND)
        self.IsWindowVisible = _sig(u, "IsWindowVisible", BOOL, HWND)
        self.GetForegroundWindow = _sig(u, "GetForegroundWindow", HWND)
        self.GetWindowThreadProcessId = _sig(u, "GetWindowThreadProcessId", DWORD, HWND, POINTER(DWORD))
        self.GetClassNameW = _sig(u, "GetClassNameW", c_int, HWND, c_wchar_p, c_int)
        self.GetWindowTextW = _sig(u, "GetWindowTextW", c_int, HWND, c_wchar_p, c_int)
        self.ShowWindow = _sig(u, "ShowWindow", BOOL, HWND, c_int)
        self.LockWorkStation = _sig(u, "LockWorkStation", BOOL)
        self.SystemParametersInfoW = _sig(u, "SystemParametersInfoW", BOOL, UINT, UINT, c_void_p, UINT)
        self.GetDoubleClickTime = _sig(u, "GetDoubleClickTime", UINT)
        self.RegisterHotKey = _sig(u, "RegisterHotKey", BOOL, HWND, c_int, UINT, UINT)
        self.UnregisterHotKey = _sig(u, "UnregisterHotKey", BOOL, HWND, c_int)
        self.GetMessageW = _sig(u, "GetMessageW", BOOL, POINTER(MSG), HWND, UINT, UINT)
        self.PostThreadMessageW = _sig(u, "PostThreadMessageW", BOOL, DWORD, UINT, WPARAM, LPARAM)
        self.OpenInputDesktop = _sig(u, "OpenInputDesktop", HANDLE, DWORD, BOOL, DWORD)
        self.SwitchDesktop = _sig(u, "SwitchDesktop", BOOL, HANDLE)
        self.CloseDesktop = _sig(u, "CloseDesktop", BOOL, HANDLE)
        self.OpenProcess = _sig(k, "OpenProcess", HANDLE, DWORD, BOOL, DWORD)
        self.QueryFullProcessImageNameW = _sig(k, "QueryFullProcessImageNameW", BOOL, HANDLE, DWORD, c_wchar_p, POINTER(DWORD))
        self.CloseHandle = _sig(k, "CloseHandle", BOOL, HANDLE)
        self.CreateMutexW = _sig(k, "CreateMutexW", HANDLE, c_void_p, BOOL, c_wchar_p)
        self.GetCurrentThreadId = _sig(k, "GetCurrentThreadId", DWORD)
        self.GetDpiForSystem = self._optional(u, "GetDpiForSystem", UINT)
        self.SetProcessDpiAwarenessContext = self._optional(u, "SetProcessDpiAwarenessContext", BOOL, HANDLE)
        self.DwmGetWindowAttribute = (
            self._optional(dwmapi, "DwmGetWindowAttribute", HRESULT, HWND, DWORD, c_void_p, DWORD)
            if dwmapi is not None else None)

    @staticmethod
    def _optional(dll: Any, name: str, restype: Any, *argtypes: Any) -> Any:
        try:
            return _sig(dll, name, restype, *argtypes)
        except AttributeError:   # older Windows
            return None


def get_last_error() -> int:
    fn = getattr(ctypes, "get_last_error", None)
    return int(fn()) if fn else 0


class WindowsPlatform:
    """Implements platform_base.Platform with real Windows input."""

    def __init__(self, win32: Win32 | None = None, own_pid: int | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.w = win32 or Win32()
        self.own_pid = os.getpid() if own_pid is None else own_pid
        self.clock = clock
        self._wheel_rest = 0.0
        self.blocked_inputs = 0   # SendInput refused (e.g. an admin window has focus)

    # Screen ---------------------------------------------------------------

    def screen_bounds(self) -> Rect:
        """Primary monitor in physical pixels (the process is per-monitor DPI aware)."""
        g = self.w.GetSystemMetrics
        return Rect(0, 0, max(g(SM_CXSCREEN), 1), max(g(SM_CYSCREEN), 1))

    def virtual_screen(self) -> Rect:
        g = self.w.GetSystemMetrics
        return Rect(g(SM_XVIRTUALSCREEN), g(SM_YVIRTUALSCREEN),
                    max(g(SM_CXVIRTUALSCREEN), 1), max(g(SM_CYVIRTUALSCREEN), 1))

    def work_area(self) -> Rect:
        r = RECT()
        if self.w.SystemParametersInfoW(SPI_GETWORKAREA, 0, byref(r), 0):
            return Rect(r.left, r.top, max(r.right - r.left, 1), max(r.bottom - r.top, 1))
        return self.screen_bounds()

    def scale(self) -> float:
        if self.w.GetDpiForSystem is not None:
            dpi = self.w.GetDpiForSystem()
            if dpi:
                return dpi / 96.0
        return 1.0

    def cursor_pos(self) -> tuple[float, float]:
        p = POINT()
        if self.w.GetCursorPos(byref(p)):
            return (float(p.x), float(p.y))
        b = self.screen_bounds()
        return (b.w / 2, b.h / 2)

    # Mouse ----------------------------------------------------------------

    def _absolute(self, p: tuple[float, float]) -> tuple[int, int]:
        """Screen pixel -> 0..65535 across the whole virtual desktop (all monitors)."""
        v = self.virtual_screen()
        nx = round((p[0] - v.x) * 65535 / max(v.w - 1, 1))
        ny = round((p[1] - v.y) * 65535 / max(v.h - 1, 1))
        return (min(max(nx, 0), 65535), min(max(ny, 0), 65535))

    def _mouse(self, flags: int, dx: int = 0, dy: int = 0, data: int = 0) -> INPUT:
        i = INPUT(type=INPUT_MOUSE)
        i.mi = MOUSEINPUT(dx, dy, data & 0xFFFFFFFF, flags, 0, 0)
        return i

    def _key(self, vk: int, up: bool, extended: bool = False) -> INPUT:
        i = INPUT(type=INPUT_KEYBOARD)
        flags = (KEYEVENTF_KEYUP if up else 0) | (KEYEVENTF_EXTENDEDKEY if extended else 0)
        i.ki = KEYBDINPUT(vk, 0, flags, 0, 0)
        return i

    def _send(self, *inputs: INPUT) -> int:
        arr = (INPUT * len(inputs))(*inputs)
        sent = int(self.w.SendInput(len(inputs), arr, sizeof(INPUT)))
        if sent != len(inputs):
            self.blocked_inputs += 1
            if self.blocked_inputs in (1, 10, 100):
                log.warning("SendInput delivered %d of %d events (error %d). Windows blocks input to "
                            "apps running as administrator unless Hand Control runs as administrator too.",
                            sent, len(inputs), get_last_error())
        return sent

    def _move_input(self, p: tuple[float, float]) -> INPUT:
        nx, ny = self._absolute(p)
        return self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)

    def move(self, p: tuple[float, float], dragging: bool) -> None:
        self._send(self._move_input(p))

    def mouse_down(self, p: tuple[float, float]) -> None:
        self._send(self._move_input(p), self._mouse(MOUSEEVENTF_LEFTDOWN))

    def mouse_up(self, p: tuple[float, float]) -> None:
        self._send(self._move_input(p), self._mouse(MOUSEEVENTF_LEFTUP))

    def scroll(self, points: float) -> None:
        """points > 0 scrolls up (content moves down), like the macOS version.
        Browsers scroll about 100 px per 120 wheel units, and accept smaller steps for smooth scrolling."""
        total = points * 1.2 + self._wheel_rest
        delta = int(max(-480, min(480, round(total))))
        self._wheel_rest = 0.0 if abs(total) > 480 else total - delta
        if delta:
            self._send(self._mouse(MOUSEEVENTF_WHEEL, data=delta))

    # Keyboard -------------------------------------------------------------

    def zoom(self, zoom_in: bool) -> None:
        """Ctrl + mouse wheel: zooms in browsers, Photos, Office, File Explorer and most apps."""
        delta = WHEEL_DELTA if zoom_in else -WHEEL_DELTA
        self._send(self._key(VK_CONTROL, False), self._mouse(MOUSEEVENTF_WHEEL, data=delta),
                   self._key(VK_CONTROL, True))

    def media(self, key: str) -> None:
        vk = MEDIA_KEYS[key]
        self._send(self._key(vk, False, extended=True), self._key(vk, True, extended=True))

    def close_tab(self) -> None:
        self._send(self._key(VK_CONTROL, False), self._key(VK_W, False),
                   self._key(VK_W, True), self._key(VK_CONTROL, True))

    def lock_screen(self) -> None:
        if not self.w.LockWorkStation():
            log.warning("LockWorkStation failed (error %d)", get_last_error())

    # Apps and windows -----------------------------------------------------

    def _class_name(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        n = self.w.GetClassNameW(hwnd, buf, 256)
        return buf.value[:n] if n > 0 else ""

    def _title(self, hwnd: int) -> str:
        buf = ctypes.create_unicode_buffer(256)
        n = self.w.GetWindowTextW(hwnd, buf, 256)
        return buf.value[:n] if n > 0 else ""

    def _pid(self, hwnd: int) -> int:
        pid = DWORD(0)
        self.w.GetWindowThreadProcessId(hwnd, byref(pid))
        return int(pid.value)

    def process_name(self, hwnd: int) -> str:
        """Lower-case exe name of the process that owns hwnd, e.g. "chrome.exe"."""
        pid = self._pid(hwnd)
        if not pid:
            return ""
        h = self.w.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = DWORD(1024)
            if not self.w.QueryFullProcessImageNameW(h, 0, buf, byref(size)):
                return ""
            return ntpath.basename(buf.value[: size.value]).lower()   # Windows path rules on any OS
        finally:
            self.w.CloseHandle(h)

    def frontmost_is_browser(self) -> bool:
        hwnd = self.w.GetForegroundWindow()
        return bool(hwnd) and self.process_name(hwnd) in BROWSERS

    def minimize_frontmost(self) -> str | None:
        hwnd = self.w.GetForegroundWindow()
        if not hwnd or self._class_name(hwnd) in SHELL_CLASSES or self._pid(hwnd) == self.own_pid:
            return None
        exe = self.process_name(hwnd)
        stem = exe[:-4] if exe.endswith(".exe") else exe
        name = FRIENDLY_NAMES.get(stem, stem.capitalize()) or self._title(hwnd)[:40] or "app"
        self.w.ShowWindow(hwnd, SW_MINIMIZE)
        return name

    def window_at(self, p: tuple[float, float]) -> int | None:
        """Top-level window under a point that can be thrown, or None."""
        hwnd = self.w.WindowFromPoint(POINT(int(p[0]), int(p[1])))
        if not hwnd:
            return None
        root = self.w.GetAncestor(hwnd, GA_ROOT) or hwnd
        if (self._pid(root) == self.own_pid or self._class_name(root) in SHELL_CLASSES
                or not self.w.IsWindowVisible(root) or self.w.IsIconic(root) or self.w.IsZoomed(root)):
            return None
        return int(root)

    def _frame_offsets(self, hwnd: int) -> tuple[RECT, RECT]:
        """(GetWindowRect, visible frame). On Windows 10/11 the window rect includes invisible
        resize borders; bouncing should use the visible frame."""
        outer = RECT()
        self.w.GetWindowRect(hwnd, byref(outer))
        visible = RECT()
        fn = self.w.DwmGetWindowAttribute
        if fn is None or fn(hwnd, DWMWA_EXTENDED_FRAME_BOUNDS, byref(visible), sizeof(RECT)) != 0:
            visible = outer
        return outer, visible

    def window_rect(self, window: Any) -> Rect | None:
        if not window:
            return None
        outer = RECT()
        if not self.w.GetWindowRect(window, byref(outer)):
            return None
        _, v = self._frame_offsets(window)
        return Rect(v.left, v.top, v.right - v.left, v.bottom - v.top)

    def move_window(self, window: Any, x: float, y: float) -> None:
        outer, visible = self._frame_offsets(window)
        nx = round(x) - (visible.left - outer.left)
        ny = round(y) - (visible.top - outer.top)
        # Async: a frozen app can't freeze our cursor (like the 0.25 s AX timeout on macOS).
        self.w.SetWindowPos(window, None, nx, ny, 0, 0,
                            SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS)

    def keep_on_top(self, hwnd: int) -> None:
        self.w.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)

    # Session --------------------------------------------------------------

    def session_locked(self) -> bool:
        """True while the lock screen (or a UAC prompt) owns the input desktop."""
        h = self.w.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
        if not h:
            return True
        try:
            return not self.w.SwitchDesktop(h)
        finally:
            self.w.CloseDesktop(h)


def set_dpi_aware(win32: Win32) -> None:
    """Qt does this itself; call it only for tools that run without Qt."""
    if win32.SetProcessDpiAwarenessContext is not None:
        win32.SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)


class SingleInstance:
    """Named mutex: a second copy of the app sees ERROR_ALREADY_EXISTS."""

    def __init__(self, win32: Win32, name: str = "Local\\HandControl.SingleInstance"):
        self.handle = win32.CreateMutexW(None, False, name)
        self.already_running = get_last_error() == ERROR_ALREADY_EXISTS


class HotkeyThread(threading.Thread):
    """Ctrl+Alt+H from anywhere. RegisterHotKey on a thread with its own message loop."""

    def __init__(self, win32: Win32, callback: Callable[[], None],
                 modifiers: int = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, vk: int = VK_H):
        super().__init__(name="hotkey", daemon=True)
        self.w, self.callback, self.modifiers, self.vk = win32, callback, modifiers, vk
        self.thread_id = 0
        self.registered = False
        self.ready = threading.Event()

    def run(self) -> None:
        self.thread_id = int(self.w.GetCurrentThreadId())
        self.registered = bool(self.w.RegisterHotKey(None, 1, self.modifiers, self.vk))
        self.ready.set()
        if not self.registered:
            log.warning("Ctrl+Alt+H is taken by another app (error %d)", get_last_error())
            return
        msg = MSG()
        try:
            while self.w.GetMessageW(byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    try:
                        self.callback()
                    except Exception:   # never let the hotkey thread die
                        log.exception("hotkey callback failed")
        finally:
            self.w.UnregisterHotKey(None, 1)

    def stop(self) -> None:
        if self.thread_id:
            self.w.PostThreadMessageW(self.thread_id, WM_QUIT, 0, 0)


def autostart_command() -> str | None:
    """The command for "Start with Windows", or None when running from source."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    return None


def set_autostart(enabled: bool, name: str = "HandControl") -> bool:
    import winreg  # type: ignore[import-not-found,unused-ignore]

    cmd = autostart_command()
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_SET_VALUE) as key:
            if enabled and cmd:
                winreg.SetValueEx(key, name, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, name)
                except FileNotFoundError:
                    pass
        return True
    except OSError as e:
        log.warning("Could not change Start with Windows: %s", e)
        return False


def autostart_enabled(name: str = "HandControl") -> bool:
    import winreg  # type: ignore[import-not-found,unused-ignore]

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run") as key:
            winreg.QueryValueEx(key, name)
            return True
    except OSError:
        return False
