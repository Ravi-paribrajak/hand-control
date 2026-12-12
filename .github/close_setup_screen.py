"""GitHub's Windows 11 ARM machines start with a full-screen first-run page ("Microsoft account"),
and closing it can bring up another system screen. Windows keeps those above every normal window, so
they swallow clicks. Clear them so the live input tests can run.
Only for GitHub's throw-away machines: it refuses to do anything elsewhere."""
import ctypes
import os
import subprocess
import sys
import time

if os.environ.get("GITHUB_ACTIONS") != "true":
    sys.exit("only for GitHub Actions")
sys.path.insert(0, os.getcwd())      # run from windows/
from handcontrol.platform_win import GA_ROOT, POINT, WindowsPlatform  # noqa: E402

VK_ESCAPE = 0x1B
POINTS = [(430, 406), (520, 446), (250, 270), (620, 550), (512, 100)]   # where the tests open and drag windows

plat = WindowsPlatform()


def normal_windows():
    """Every ordinary top-level window. System screens (Start, first-run pages) are left out by Windows."""
    found = set()
    proc = ctypes.WINFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p)
    callback = proc(lambda hwnd, _: found.add(hwnd) or 1)
    plat.w.user32.EnumWindows(callback, 0)
    return found


def system_screen():
    """A system screen covering one of the test points, as (pid, process, class, title, rect), or None."""
    normal = normal_windows()
    for x, y in POINTS:
        hit = plat.w.WindowFromPoint(POINT(x, y))
        root = plat.w.GetAncestor(hit, GA_ROOT) if hit else None
        if root and root not in normal:
            return plat._pid(root), plat.process_name(root), plat._class_name(root), plat._title(root), plat.window_rect(root)
    return None


clear_since = None
tried_escape = set()
deadline = time.time() + 45
while time.time() < deadline:
    found = system_screen()
    if found is None:
        clear_since = clear_since or time.time()
        if time.time() - clear_since > 4:     # and it stays clear
            print("desktop is clear")
            sys.exit(0)
        time.sleep(0.5)
        continue
    clear_since = None
    pid, name = found[0], found[1]
    if pid not in tried_escape:
        print("pressing Esc on:", found, flush=True)
        tried_escape.add(pid)
        plat._send(plat._key(VK_ESCAPE, False), plat._key(VK_ESCAPE, True))
    elif name == "explorer.exe":
        sys.exit(f"explorer.exe itself covers the desktop: {found}")
    else:
        print("closing:", found, flush=True)
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], check=False)
    time.sleep(2)
sys.exit(f"still covered by {system_screen()}")
