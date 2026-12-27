# Installing Hand Control on your Mac

About 5 minutes. Everything runs on your Mac: no Python, no downloads, and video never leaves the machine.

## 1. What you need

- macOS 13 (Ventura) or newer, on an Apple Silicon or Intel Mac
- A camera: the built-in one, or a webcam
- Apple's Command Line Tools (the Swift compiler). Check whether you have them:

```bash
xcode-select -p
```

If that prints a path (for example `/Library/Developer/CommandLineTools`), you're set. If it prints an error, install them and click **Install** in the window that opens (about 5–10 minutes):

```bash
xcode-select --install
```

## 2. Build and install

Open **Terminal** (⌘Space, type *Terminal*) and run these one at a time:

```bash
git clone https://github.com/Ravi-paribrajak/hand-control.git
```

```bash
cd hand-control
```

```bash
chmod +x build.sh
```

```bash
./build.sh --install
```

This compiles the app (about 30 seconds), copies it to **/Applications/HandControl.app** (or `~/Applications` if your account can't write to /Applications) and opens it. A 🖐 icon appears in the menu bar; there's no Dock icon.

From now on you can open it like any app: ⌘Space, type **Hand Control**.

> Other options: `./build.sh` only builds `build/HandControl.app`; `./build.sh --run` builds and opens that copy without installing it.

## 3. Allow the 3 permissions (first launch only)

1. **Camera**: click **Allow**.
2. **Microphone**: click **Allow**. It only listens for the *click* of a finger snap, so the snap-to-lock gesture can't fire by accident. (Don't want this? Turn off **Snap Needs a Real Snap Sound** in the 🖐 menu.)
3. **Accessibility**: macOS shows a prompt. Click **Open System Settings**, then go to **Privacy & Security → Accessibility** and switch on **Hand Control**.
   Hand Control notices this and restarts itself after a second or two. That's expected.

Without Accessibility the camera bubble works, but the cursor won't move.

## 4. Try it

Sit about an arm's length from the screen, with your hand where the camera can see it (the bubble in the top-right corner shows what the camera sees).

| Do this | What happens |
|---|---|
| ☝️ Point your index finger | The cursor follows your hand |
| 🤏 Quick pinch (thumb + index) | Click |
| 🤏 Pinch and move | Drag |
| ✌️ Two fingers up, move up/down | Scroll |
| ✊ Fist | Freeze the cursor |

Full list of gestures: [README.md](README.md#gestures).

**⌃⌥H** (Control + Option + H) turns hand control on and off from anywhere. While it's off, the camera and mic are switched off too.

If the cursor needs too much (or too little) arm movement, use **🖐 menu → Reach**, or **Calibrate Reach…**.

## 5. Open it automatically at login (optional)

**System Settings → General → Login Items** (called *Login Items & Extensions* on newer macOS), click **+** under **Open at Login**, then choose **Applications → HandControl**.

## 6. Updating after you change the code

Run the same command again. It quits the running copy first, then installs and opens the new one:

```bash
./build.sh --install
```

If your Mac has an Apple Development certificate, `build.sh` signs with it and macOS keeps the permissions across rebuilds. Without one, the app is "ad-hoc" signed: after a rebuild, remove Hand Control from the Accessibility list with the **−** button and add it again.

## 7. Troubleshooting

| Problem | Fix |
|---|---|
| `xcode-select: error` or `swiftc not found` | Run `xcode-select --install`, then build again. |
| Cursor doesn't move | Accessibility isn't on. Open the 🖐 menu: if it shows **⚠️ Turn On Accessibility…**, click it and switch Hand Control on. If it's already on, select it, remove it with **−**, add it again with **+**, then reopen the app. |
| "Hand Control needs the camera" | **System Settings → Privacy & Security → Camera**, switch on Hand Control, open the app again. |
| Wrong camera (for example your iPhone) | 🖐 menu → **Camera** → pick the one you want. **Automatic** always prefers the Mac's built-in camera. |
| Snap shows "🎤 Snap needs mic access" | Allow the mic in **Privacy & Security → Microphone**, or turn off **Snap Needs a Real Snap Sound** in the menu. |
| Tab keeps closing by accident | That's the open-palm hold. Turn off **Hold Palm to Close Tab / Hide App** in the menu. |
| Snap locks the Mac while you're filming retakes | Turn off **Snap Locks the Mac** in the menu. You still get the dust effect. |
| Jittery or jumpy cursor | Use more light on your hand, avoid a bright window behind you, and keep your hand 40–80 cm from the camera. |
| Build fails with any other error | [Open an issue](https://github.com/Ravi-paribrajak/hand-control/issues) with the full Terminal output. |

## 8. Uninstall

Quit Hand Control from the 🖐 menu, then:

```bash
rm -rf /Applications/HandControl.app
```

Optionally remove its permissions and settings too:

```bash
tccutil reset All com.raviparibrajak.handcontrol
```

```bash
defaults delete com.raviparibrajak.handcontrol
```
