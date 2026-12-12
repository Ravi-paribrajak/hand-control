# Hand Control for Windows

Control your Windows PC with hand gestures in front of the webcam. It's the same app as the Mac version: same gestures, glowing cursor, camera bubble, labels, sounds and snap-to-dust. Everything runs on your PC, and the video never leaves it.

**Needs:**
- Windows 10 (version 21H2 or newer) or Windows 11
- a 64-bit PC: Intel/AMD, or ARM such as Snapdragon laptops
- a webcam

## Install (about 10 minutes)

### 1. Install Python (once)

Open **Terminal** or **PowerShell** (press Start, type *Terminal*) and run:

```bash
winget install Python.Python.3.13
```

Or download Python 3.13 from [python.org](https://www.python.org/downloads/) and tick **Add python.exe to PATH** during setup. Python 3.12 and 3.14 also work.

### 2. Set up Hand Control

1. Copy this whole `windows` folder to the PC, for example to `Documents\HandControl`.
2. Double-click **`setup.bat`**.

   It creates a private `.venv` folder, installs what the app needs (about 400 MB, a few minutes), then runs a quick check of your camera, microphone and screen. It should end with **All good**.
3. Double-click **`run.bat`**.

   A ring icon appears in the **system tray** (bottom-right; it may be hidden under the **^** arrow). Drag it onto the taskbar to keep it visible.

### 3. Allow camera and microphone (first launch only)

- **Camera:** if the bubble stays dark, open **Settings → Privacy & security → Camera**. Turn on **Camera access** and **Let desktop apps access your camera**. The tray menu has a shortcut to this page when the camera is blocked.
- **Microphone:** in the same place, under **Microphone**. The mic only listens for the click of a finger snap, so the snap gesture can't fire by accident. If you don't want this, turn off **Snap Needs a Real Snap Sound** in the tray menu.

## Gestures

| Gesture | Action on Windows | Label shown |
|---|---|---|
| ☝️ Point (index finger up) | Move the cursor | — |
| 🤏 Quick pinch | Click | ripple |
| 🤏🤏 Pinch twice fast | Double-click | ripple |
| 🤏 Pinch + move | Drag (windows, files, sliders) | 🤏 Drag |
| 🚀 Drag a window by its title bar, let go while moving fast | The window is **thrown** and bounces off the screen edges | 🚀 Thrown |
| ✌️ Index + middle up, move hand up/down | Scroll | ✌️ Scroll |
| 🖐 Open palm, swipe right / left | Next / previous track (Spotify, YouTube, any media player) | ⏭ Next track |
| ✋ Open palm, hold still ~1 s | **STOP**: in a browser it closes the tab (Ctrl+W); in any other app it minimizes the window | ✋ Stop |
| 🤏 + 🤏 Pinch with both hands, pull apart / push together | Zoom in / out (Ctrl + mouse wheel) | 🔍 Zoom |
| 🫰 Snap (thumb + middle finger, index pointing out) | The screen turns to dust, then the PC **locks** (like Win+L) | 🫰 Snap |
| ✊ Fist | Freeze the cursor | — |

**Ctrl+Alt+H** turns hand control on and off from anywhere. While it's off, or the PC is locked, the camera and mic are off too.

Click the tray icon for every toggle:
- camera bubble, labels, glow trail, sounds
- palm stop, snap lock, invert scroll
- **Reach** (how much arm movement covers the screen) and **Calibrate Reach…**
- camera choice
- **Start with Windows** (in the built .exe only)
- Quit

Tips:
- Sit about an arm's length from the screen, with your hand where the bubble can see it.
- Light your hand well and avoid a bright window behind you.
- Drag the camera bubble anywhere; it remembers where you put it.

## Make a real app: HandControl.exe (optional)

Double-click **`build.bat`**. It runs all the tests, builds **`dist\HandControl\HandControl.exe`**, checks that the .exe starts, and zips it as **`dist\HandControl-windows.zip`**.

The .exe runs without Python, so the zip can be copied to any 64-bit Windows PC of the same kind (Intel/AMD or ARM). Unzip it and run `HandControl.exe`. The tray menu then offers **Start with Windows**.

The .exe isn't code-signed, so the first time you open it Windows SmartScreen may say *"Windows protected your PC"*. Click **More info → Run anyway**. The first start can also take 10–20 seconds while antivirus scans it; later starts take about a second.

**Start automatically without the .exe:** press **Win+R**, type `shell:startup`, press Enter, and put a shortcut to `run.bat` in that folder.

## Troubleshooting

| Problem | Fix |
|---|---|
| `setup.bat` says Python wasn't found | Install it (step 1), close the window and run `setup.bat` again. 32-bit Python doesn't work; install the 64-bit one. |
| Bubble is dark / "Camera unavailable" | Camera privacy settings (see above). Close other apps that use the camera (Teams, Zoom, the Camera app). Pick another camera in the tray menu → **Camera**. |
| Cursor doesn't move in one app only | That app runs **as administrator** (Task Manager, some installers and games). Windows doesn't let normal apps control it. To control it too, right-click `run.bat` → **Run as administrator**. |
| Nothing happens when I run `run.bat` | Look under the **^** tray arrow. If it isn't there, run `.venv\Scripts\python -m handcontrol --debug` in this folder to see the error. |
| Ctrl+Alt+H does nothing | Another app already uses that shortcut. The log says so. Use the tray menu instead. |
| Tabs or windows close by accident | That's the palm hold. Turn off **Hold Palm to Close Tab / Minimize App**. |
| Snap locks the PC while filming retakes | Turn off **Snap Locks the PC**. You still get the dust effect. |
| Jittery cursor | More light on your hand, and keep it 40–80 cm from the camera. |
| Anything else | The log is at `%APPDATA%\HandControl\handcontrol.log` (paste that into File Explorer's address bar). Settings are in the same folder. |

Custom sounds: put WAV files with the same names as in `handcontrol\assets\sounds` (`click.wav`, `snap.wav` …) into `%APPDATA%\HandControl\sounds`.

## Uninstall

1. Tray icon → **Quit**. If you turned on **Start with Windows**, turn it off first.
2. Delete this folder, and `%APPDATA%\HandControl` for the settings and log.

## How it was tested

**On real Windows (12 December 2026).** GitHub's Windows machines ran `setup.bat`, `test.bat` and `build.bat` on Intel/AMD with Python 3.12, 3.13 and 3.14, and on Windows 11 ARM with Python 3.13. All four passed:
- 95 tests passed and 7 were skipped (counts from the two Python 3.13 logs). Six of the skipped tests need the demo video, which isn't uploaded. The seventh starts the built `.exe`, and `build.bat` runs it after building.
- `HandControl.exe` was built and started.

**Not tested on Windows yet.** Those machines have no camera or microphone, so nobody has used the app there with a real hand. Also untested:
- how well hand tracking works with your webcam and lighting
- the finger-snap sound check through a real microphone
- really locking the PC, and skipping tracks in a real music player
- more than one monitor

**On a Mac.** These checks run without Windows:

- **Gesture engine (about 30 scenarios):** click, double-click, drag, throw, scroll, swipes, palm stop, two-hand zoom, snap, fist, calibration, losing the hand mid-drag. Synthetic hands drive the real engine.
- **Real footage:** the demo video (`Video-9174.mp4`) runs through real MediaPipe hand tracking and the engine. The open palm is recognised and the pinch-drags become matched mouse down/up pairs, with no false zooms or swipes. This caught two real bugs: duplicate hands and pinch flicker.
- **Windows layer:** every Win32 call (SendInput mouse/keys/wheel, media keys, window finding/moving with DWM frame bounds, minimize, lock detection, hotkey, single instance) runs against a fake Windows. The fake checks the exact bytes and the 64-bit struct layouts (INPUT = 40 bytes, and so on).
- **UI:** the overlay, labels, hold ring, snap dust and camera bubble are rendered off-screen and pixel-checked. The whole app runs end to end on the demo video in dry-run mode.
- **Packaging:**
  - all packages resolve for Windows x64 and ARM64 on Python 3.12–3.14
  - the code type-checks as Windows (`mypy --platform win32`)
  - the PyInstaller build works and the built app runs

The tests that need real Windows are in **`tests\test_win32_live.py`**. It runs automatically in `test.bat` and `build.bat`, and is safe on your own PC:
- the mouse really moves and goes back
- clicks, double-clicks, drags, scrolling, Ctrl + wheel zoom and Ctrl+W arrive in another app's window
- that window can be moved, thrown (it bounces inside the screen) and minimized
- hotkey and single instance work
- MediaPipe's native DLL runs
- the camera probe doesn't hang
- the real app and the built .exe start

**`.github/workflows/windows.yml`** (in the main project folder) runs setup.bat, test.bat and build.bat on Windows (Intel/AMD and ARM) with GitHub Actions, and keeps the built Intel/AMD .exe as a download.

Developer commands (in this folder):

```bash
.venv\Scripts\python -m pytest tests -v
```

```bash
.venv\Scripts\python tools\replay.py ..\Video-9174.mp4 --no-mirror
```

```bash
.venv\Scripts\python -m handcontrol --video ..\Video-9174.mp4 --no-mirror --dry-run
```

`--video` feeds a video file instead of the camera. `--dry-run` shows the cursor and labels but doesn't touch the real mouse or keyboard.
