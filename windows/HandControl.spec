# PyInstaller recipe for HandControl.exe. build.bat runs:  pyinstaller --noconfirm HandControl.spec
# Output: dist\HandControl\HandControl.exe (a folder build: starts fast, no unpacking on every launch).
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs

WINDOWS = sys.platform == "win32"

a = Analysis(
    ["run_handcontrol.py"],
    pathex=["."],
    # MediaPipe loads its engine (mediapipe/tasks/c/libmediapipe.dll) with ctypes at runtime,
    # which PyInstaller can't see by itself.
    binaries=collect_dynamic_libs("mediapipe"),
    datas=[("handcontrol/assets", "handcontrol/assets")] + collect_data_files("mediapipe"),
    hiddenimports=["mediapipe.tasks.c"],
    # matplotlib is only used by MediaPipe's plotting helpers, which the app replaces with a stub
    # (see tracker.import_mediapipe). Leaving it out saves ~40 MB and a slow first start.
    excludes=["matplotlib", "tkinter", "IPython", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="HandControl",
    console=not WINDOWS,          # a tray app: no console window on Windows
    icon="handcontrol/assets/icon.ico" if WINDOWS else None,
    version="version_info.txt" if WINDOWS else None,
    upx=False,                    # UPX-packed exes trigger antivirus false alarms
)
coll = COLLECT(exe, a.binaries, a.datas, name="HandControl", upx=False)
