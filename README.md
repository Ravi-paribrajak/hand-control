# Hand Control — control your Mac with your hand

A native macOS menu bar app (Swift + Apple Vision). It uses the built-in camera, runs fully on-device, and needs no Python, MediaPipe or other installs.

**On Windows?** There's a Windows version with the same gestures in the [windows](windows/) folder; see [windows/README.md](windows/README.md).

## Install

Step-by-step guide with troubleshooting: **[INSTALL.md](INSTALL.md)**. The short version:

```bash
cd ~/Desktop/Personal-Projects-2026/December-2026/Mac_Hand_Control
chmod +x build.sh
./build.sh --install
```

That builds the app, installs it in /Applications and opens it. You need Xcode or the Command Line Tools (`xcode-select --install`). `./build.sh --run` builds and opens without installing; `./build.sh` only builds.

### First launch: 3 permissions
1. **Camera**: say Allow when asked.
2. **Accessibility**: System Settings → Privacy & Security → Accessibility → turn on **Hand Control**. The app restarts itself once it sees the permission. Without this, the cursor won't move.
3. **Microphone**: only used to hear the *click* of a finger snap, so the snap-to-lock gesture can't fire by accident. You can turn this off in the menu.

> If you rebuild and gestures stop working, remove Hand Control from the Accessibility list and add it again (ad-hoc signed builds look like a "new app" to macOS). If you have an Apple Development certificate, `build.sh` uses it automatically and this stops happening.

## Gestures

| Gesture | Action | Label shown |
|---|---|---|
| ☝️ Point (index finger up) | Move the cursor | — |
| 🤏 Quick pinch | Click | ripple |
| 🤏🤏 Pinch twice fast | Double-click | ripple |
| 🤏 Pinch + move | Drag (windows, files, sliders) | 🤏 Drag |
| 🚀 Drag a window by its title bar, release while moving fast | Window gets **thrown** and bounces off the screen edges | 🚀 Thrown |
| ✌️ Index + middle up, move hand up/down | Scroll (Reels, pages) | ✌️ Scroll |
| 🖐 Open palm, swipe right / left | Next / previous track (Spotify, Music, YouTube) | ⏭ Next track |
| ✋ Open palm, hold still ~1 s | **STOP**: closes the browser tab (or hides the app if it's not a browser). Can be turned off in the menu | ✋ Stop doomscrolling |
| 🤏 + 🤏 Pinch with both hands, pull apart / push together | Zoom in / out (⌘= / ⌘−) | 🔍 Zoom |
| 🫰 Snap (thumb + middle finger, index pointing out) | The screen turns to dust, then the Mac **locks** | 🫰 Snap |
| ✊ Fist | Freeze the cursor | — |

**⌃⌥H** turns hand control on/off from anywhere. While it's off (or the Mac is locked or asleep) the camera and mic are off too. The 🖐 menu bar icon has every toggle.

## Changes from the version in the video

- **Clean camera bubble**: a rounded floating preview with a neon hand skeleton. Its colour changes with each gesture (cyan = point, orange = pinch, green = scroll, purple = palm). It's mirrored like a selfie, and there's **no fps or debug text** unless you turn on *Show Debug Info*.
- **Visible cursor**: a big glowing ring with a light trail, so viewers can see what your hand is controlling even from a phone camera.
- **Action labels**: Dynamic Island style. The black notch itself grows down into a label for each action (text always below the notch, menu bar left visible), then shrinks back. Viewers connect gesture → result without sound. On screens without a notch it hangs from the top edge.
- **Sound effect for every gesture**: pinch tick, click pop, whoosh on throw, and more.
- **Smoother tracking**: a One Euro filter removes jitter when your hand is still while keeping the cursor fast when you move. The cursor follows your knuckles, not your fingertip, so it doesn't jump when you pinch.
- **"Wow" actions** to film: throwing windows, skipping songs, closing Reels, two-hand zoom, and Thanos-snap-to-lock.

## Tuning

- **Reach** (menu): *Small* means less arm movement covers the whole screen. **Calibrate Reach…** asks you to pinch at the top-left, then the bottom-right of where your hand feels comfortable.
- **Camera**: *Automatic* uses the Mac's built-in camera first, so an iPhone on a tripod (Continuity Camera) isn't picked up by accident. Pick a webcam here if you prefer.
- **Invert Scroll** if scroll goes the wrong way for you.
- **Snap Locks the Mac**: turn off while filming retakes. You still get the full dust effect without locking.
- Thresholds are in `Sources/Settings.swift` → `Tune` (pinch sensitivity, throw speed, hold time, etc.).

## Custom sounds

Put files in `Sounds/` named after the action, then rebuild. Each one replaces the built-in macOS sound:

`grab` `click` `whoosh` `next` `previous` `scroll` `zoom` `stop` `snap` `done` (`.wav`, `.mp3`, `.aiff`, `.m4a`, `.caf`)

For example, `Sounds/whoosh.wav` and `Sounds/snap.wav` (a cinematic "dust" sound works well here).

---

# Filming plan (for more reach)

**Goal:** the payoff in the first second, one new action every 2–3 seconds, ending on a punchline that loops.

### Setup
- Phone on a **tripod behind your shoulder**: your hand and the full screen both in frame, steady, no reframing.
- Even better: a **split screen**. A screen recording (⌘⇧5) on top keeps the cursor and labels crisp, with phone footage of your hand on the bottom.
- Turn screen brightness up, avoid window glare, and clear the desk (no play mat in the shot).
- Before recording: hide the menu bar clutter, use a clean wallpaper, open Spotify (playing), a browser with Instagram Reels, and a couple of windows.
- Export **1080×1920**, not 720p.

### Shot list (~15–20 s)
| Time | Action | On-screen text |
|---|---|---|
| 0–2 s | Pinch a window and **throw** it; it bounces | "I deleted my trackpad." |
| 2–5 s | Point and click around, cursor trail visible | "My MacBook now obeys my hand" |
| 5–8 s | ✌️ Scroll Reels | — |
| 8–10 s | ✋ Hold palm, **Stop doomscrolling**, tab closes | "Anti-doomscroll gesture" |
| 10–12 s | 🖐 Swipe, next song | — |
| 12–14 s | Two-hand zoom on a photo | — |
| 14–17 s | 🫰 **Snap**, screen turns to dust, Mac locks | "Apple didn't build this. So I did." |
| End | Cut right as the screen goes black so it **loops** into the first frame | — |

### Hooks to test (Instagram Trial Reels: post 2 versions to non-followers first)
- "I deleted my trackpad."
- "Apple didn't build this, so I did."
- "I can lock my Mac with a Thanos snap."
- "My MacBook now obeys my hand 🖐"

### Caption and pinned comment
- Caption: "Send this to the friend who still uses a mouse."
- Pinned comment: "Comment HAND and I'll send you the code."

### Turn it into a series
"Day 1 of controlling my Mac without touching it": hand → voice → face → lid taps.
