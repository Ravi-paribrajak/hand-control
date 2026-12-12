"""GitHub's Windows 11 ARM machines start with a full-screen first-run page ("Microsoft account")
that sits above every normal window and swallows clicks. Close it so the live input tests can run.
Only for GitHub's throw-away machines: it refuses to do anything elsewhere."""
import os
import subprocess
import sys
import time

if os.environ.get("GITHUB_ACTIONS") != "true":
    sys.exit("only for GitHub Actions")
sys.path.insert(0, os.getcwd())      # run from windows/
from handcontrol.platform_win import GA_ROOT, POINT, WindowsPlatform  # noqa: E402

NEVER_CLOSE = {"explorer.exe", "python.exe", "wsl.exe", "cmd.exe", "conhost.exe", "openconsole.exe",
               "windowsterminal.exe", "hosted-compute-agent", "hosted-compute-agent.exe",
               "runner.listener.exe", "runner.worker.exe"}

plat = WindowsPlatform()
screen = plat.screen_bounds()


def cover():
    """The full-screen window in front, as (pid, process, class, title), or None."""
    hit = plat.w.WindowFromPoint(POINT(int(screen.w // 2), int(screen.h // 2)))
    root = plat.w.GetAncestor(hit, GA_ROOT) if hit else None
    r = plat.window_rect(root) if root else None
    if r is None or r.w < screen.w or r.h < screen.h:
        return None
    return plat._pid(root), plat.process_name(root), plat._class_name(root), plat._title(root)


for attempt in range(6):
    found = cover()
    if found is None or found[1] in NEVER_CLOSE:
        print("in front:", found or "no full-screen window", "- nothing to close")
        break
    print("closing full-screen setup page:", found, flush=True)
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(found[0])], check=False)
    time.sleep(2)
else:
    sys.exit("the setup page keeps coming back")
