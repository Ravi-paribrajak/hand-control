"""Hand Control for Windows: system-tray app that wires camera -> gestures -> mouse/keyboard."""
from __future__ import annotations

import argparse
import functools
import logging
import logging.handlers
import os
import sys
import time
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QObject, QRectF, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QMessageBox, QSystemTrayIcon

from . import __version__
from .engine import GestureEngine
from .hand import HandFrame
from .overlay import Overlay
from .platform_base import DryRunPlatform, Platform
from .preview import PreviewBubble
from .resources import asset
from .settings import Reach, Rect, Settings, app_data_dir
from .snap_listener import SnapListener
from .sounds import SoundPlayer
from .tracker import Tracker

log = logging.getLogger("handcontrol")
IS_WINDOWS = sys.platform == "win32"
HOTKEY_TEXT = "Ctrl+Alt+H"


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="HandControl", description="Control your PC with hand gestures.")
    ap.add_argument("--video", help="use a video file instead of the camera (for testing and demos)")
    ap.add_argument("--no-loop", action="store_true", help="with --video: stop at the end instead of looping")
    ap.add_argument("--no-mirror", action="store_true", help="the source is already mirrored (selfie view)")
    ap.add_argument("--dry-run", action="store_true", help="show everything but don't move the real mouse")
    ap.add_argument("--settings", type=Path, help="settings file to use (default: %%APPDATA%%\\HandControl)")
    ap.add_argument("--exit-after", type=float, help="quit after this many seconds (for automated tests)")
    ap.add_argument("--event-log", type=Path, help="write every action as a line of text (for tests)")
    ap.add_argument("--debug", action="store_true", help="verbose log")
    return ap.parse_args(argv)


def setup_logging(debug: bool) -> Path:
    folder = app_data_dir()
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "handcontrol.log"
    handlers: list[logging.Handler] = [logging.handlers.RotatingFileHandler(path, maxBytes=1_000_000, backupCount=1,
                                                                            encoding="utf-8")]
    if sys.stderr is not None:   # pythonw / the windowed .exe have no console
        if hasattr(sys.stderr, "reconfigure"):   # a cp1252 console must not choke on an emoji
            sys.stderr.reconfigure(errors="backslashreplace")
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.DEBUG if debug else logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    def hook(kind: type[BaseException], value: BaseException, tb: Any) -> None:
        log.error("unhandled error", exc_info=(kind, value, tb))

    sys.excepthook = hook   # an error in one frame must never take the app down
    return path


def tray_icon(on: bool) -> QIcon:
    """A glowing ring, like the on-screen cursor. Grey while paused."""
    icon = QIcon()
    for size in (16, 20, 24, 32, 48, 64, 256):
        pix = QPixmap(size, size)
        pix.fill(QColor(0, 0, 0, 0))
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(56, 219, 255) if on else QColor(150, 150, 150)
        s = size / 32
        glow = QColor(color)
        glow.setAlphaF(0.35)
        p.setPen(QPen(glow, 6.5 * s))
        ring = QRectF(5.5 * s, 5.5 * s, 21 * s, 21 * s)
        p.drawEllipse(ring)
        p.setPen(QPen(color, 3.2 * s))
        p.drawEllipse(ring)
        p.setPen(QPen(color, 0))
        p.setBrush(color)
        p.drawEllipse(QRectF(12.5 * s, 12.5 * s, 7 * s, 7 * s))
        p.end()
        icon.addPixmap(pix)
    return icon


class Bridge(QObject):
    """Delivers events from worker threads to the UI thread."""
    frame = Signal(object)
    status = Signal(str)
    hotkey = Signal()


class EventLog:
    def __init__(self, path: Path | None, clock: Callable[[], float]):
        self.f = open(path, "w", encoding="utf-8") if path else None
        self.clock = clock
        self.t0 = clock()

    def __call__(self, event: tuple[Any, ...]) -> None:
        if self.f and event[0] != "move":
            self.f.write(f"{self.clock() - self.t0:8.3f} {' '.join(map(str, event))}\n")
            self.f.flush()


class HandControlApp:
    def __init__(self, qapp: QApplication, args: argparse.Namespace, platform: Platform | None = None,
                 win32: Any = None):
        self.qapp = qapp
        self.args = args
        self.clock = time.monotonic
        self.settings = Settings(args.settings) if args.settings else Settings()
        self.win32 = win32
        self.events = EventLog(args.event_log, self.clock)
        self.screen_locked = False
        self.camera_state = "starting"
        self.mic_warned = False

        screen = QGuiApplication.primaryScreen()
        if platform is None:
            if IS_WINDOWS and not args.dry_run:
                from .platform_win import WindowsPlatform
                platform = WindowsPlatform(win32)
            else:
                g = screen.geometry()
                a = screen.availableGeometry()
                platform = DryRunPlatform(Rect(g.x(), g.y(), g.width(), g.height()),
                                          Rect(a.x(), a.y(), a.width(), a.height()), on_event=self.events)
        self.platform = platform
        self._wrap_platform_for_log()

        self.overlay = Overlay(self._to_logical, self.clock)
        self.overlay.trail_enabled = self.settings.trail
        self.overlay.labels_enabled = self.settings.labels
        self.sounds = SoundPlayer(self.settings)
        self.engine = GestureEngine(self.platform, self.overlay, self.sounds, self.settings, self.clock)
        self.snap = SnapListener(self.clock)
        self.engine.snap_mic = self.snap
        self.preview = PreviewBubble(self.settings)

        self.throw_timer = QTimer()
        self.throw_timer.setInterval(16)
        self.throw_timer.timeout.connect(self._throw_tick)
        self.engine.thrower.on_start = self.throw_timer.start

        self.bridge = Bridge()
        self.bridge.frame.connect(self._on_frame)
        self.bridge.status.connect(self._on_status)
        self.bridge.hotkey.connect(self.toggle_enabled)
        self.tracker = Tracker(asset("hand_landmarker.task"), on_frame=self.bridge.frame.emit,
                               on_status=self.bridge.status.emit, camera_index=self.settings.camera_index,
                               video=args.video, mirror=not args.no_mirror, loop_video=not args.no_loop,
                               clock=self.clock)

        self.tray = QSystemTrayIcon(tray_icon(self.settings.enabled))
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._build_menu)
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(self._tray_clicked)
        self._update_tray()
        self.tray.show()

        self.hotkey = None
        if IS_WINDOWS and win32 is not None:
            from .platform_win import HotkeyThread
            self.hotkey = HotkeyThread(win32, self.bridge.hotkey.emit)
            self.hotkey.start()

        self.slow_timer = QTimer()
        self.slow_timer.setInterval(1000)
        self.slow_timer.timeout.connect(self._every_second)
        self.slow_timer.start()

        screen.geometryChanged.connect(lambda *_: self._relayout())
        qapp.primaryScreenChanged.connect(lambda *_: self._relayout())
        qapp.aboutToQuit.connect(self.shutdown)

        self.overlay.show()
        self.tracker.start()
        self.update_capture()
        self.overlay.show_label("🖐  Point to move · pinch to click", duration=2.5)
        if args.exit_after:
            QTimer.singleShot(int(args.exit_after * 1000), qapp.quit)

    # Coordinates --------------------------------------------------------------

    def _to_logical(self, p: tuple[float, float]) -> tuple[float, float]:
        """Platform (physical pixels) -> Qt (device-independent pixels) on the primary screen."""
        if isinstance(self.platform, DryRunPlatform):
            return p
        g = QGuiApplication.primaryScreen().geometry()
        b = self.platform.screen_bounds()
        f = b.w / max(g.width(), 1)
        return (g.x() + (p[0] - b.x) / f, g.y() + (p[1] - b.y) / f)

    def _relayout(self) -> None:
        self.overlay.relayout()
        self.preview.place()

    def _wrap_platform_for_log(self) -> None:
        """With --event-log, also record what the real Windows platform sends."""
        if self.args.event_log is None or isinstance(self.platform, DryRunPlatform):
            return
        plat = self.platform
        for name in ("mouse_down", "mouse_up", "scroll", "zoom", "media", "close_tab", "lock_screen",
                     "minimize_frontmost"):
            original = getattr(plat, name)

            def wrapper(*a: Any, _n: str = name, _f: Any = original) -> Any:
                self.events((_n, *a))
                return _f(*a)
            setattr(plat, name, wrapper)

    # Frames -------------------------------------------------------------------

    def _on_frame(self, frame: HandFrame) -> None:
        try:
            before = self.engine.pose
            self.engine.process(frame)
            if self.engine.pose != before:
                log.debug("pose %s -> %s (%d hands)", before.value, self.engine.pose.value, len(frame.hands))
            if self.settings.preview and self.preview.isVisible():
                debug = None
                if self.settings.debug:
                    debug = f"{round(frame.fps)} fps · {self.engine.pose.value}"
                    i = self.engine.primary_index
                    if i is not None and i < len(frame.hands):
                        debug += f" · pinch {frame.hands[i].pinch_ratio:.2f}"
                self.preview.update_frame(frame.image, frame.hands, self.engine.primary_index, self.engine.pose, debug)
        finally:
            self.tracker.frame_done()

    def _on_status(self, status: str) -> None:
        log.info("tracker: %s", status)
        previous, self.camera_state = self.camera_state, status
        if status == "no_camera" and previous != "no_camera":
            msg = ("Can't open the camera. Close other apps using it, and check Settings → Privacy & security → "
                   "Camera → \"Let desktop apps access your camera\".")
            self.overlay.show_label("📷  Can't open the camera — see the tray icon", duration=5, force=True)
            self.tray.showMessage("Hand Control", msg, QSystemTrayIcon.MessageIcon.Warning, 10000)
        elif status.startswith("error"):
            self.tray.showMessage("Hand Control", f"Hand tracking stopped: {status[7:]}",
                                  QSystemTrayIcon.MessageIcon.Critical, 10000)
        elif status == "video_ended" and self.args.exit_after is None:
            self.overlay.show_label("Video finished", force=True)

    def _throw_tick(self) -> None:
        self.engine.thrower.tick(self.clock())
        if not self.engine.thrower.active:
            self.throw_timer.stop()

    def _every_second(self) -> None:
        if IS_WINDOWS and hasattr(self.platform, "session_locked"):
            locked = bool(self.platform.session_locked())  # type: ignore[attr-defined]
            if locked != self.screen_locked:
                self.screen_locked = locked
                log.info("session %s", "locked" if locked else "unlocked")
                self.update_capture()
            if hasattr(self.platform, "keep_on_top") and not locked:
                # The taskbar and Start menu also sit on top; take the top spot back.
                self.platform.keep_on_top(int(self.overlay.winId()))  # type: ignore[attr-defined]
        self.snap.watchdog()

    # State --------------------------------------------------------------------

    def update_capture(self) -> None:
        """Camera, mic and bubble run only while hand control is on and the PC is unlocked,
        so the camera light goes off when it's paused or locked."""
        run = self.settings.enabled and not self.screen_locked
        self.tracker.set_running(run)
        self.preview.setVisible(run and self.settings.preview)
        if run and self.settings.snap_needs_sound:
            self.snap.start()
        else:
            self.snap.stop()
        if not run:
            self.engine.release_all()
            self.overlay.set_cursor_visible(False)

    def toggle_enabled(self) -> None:
        on = self.settings.toggle("enabled")
        if not on:
            self.engine.cancel_calibration()
        self.update_capture()
        self._update_tray()
        self.overlay.show_label("🖐  Hand Control on" if on else "⏸  Hand Control off", force=True)

    def _update_tray(self) -> None:
        on = self.settings.enabled
        self.tray.setIcon(tray_icon(on))
        self.tray.setToolTip(f"Hand Control: {'on' if on else 'paused'} ({HOTKEY_TEXT})")

    def _tray_clicked(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:   # left click: same menu as right click
            self.menu.popup(QCursor.pos())

    # Menu ---------------------------------------------------------------------

    def _action(self, menu: QMenu, text: str, handler: Callable[[], object], checked: bool | None = None,
                enabled: bool = True) -> QAction:
        a = QAction(text, menu)
        if checked is not None:
            a.setCheckable(True)
            a.setChecked(checked)
        a.setEnabled(enabled)
        a.triggered.connect(lambda *_: handler())
        menu.addAction(a)
        return a

    def _toggle(self, key: str, after: Callable[[], None] | None = None) -> Callable[[], None]:
        def run() -> None:
            self.settings.toggle(key)
            if after:
                after()
        return run

    def _build_menu(self) -> None:
        m, s = self.menu, self.settings
        m.clear()
        if self.camera_state == "no_camera":
            self._action(m, "⚠️ Camera unavailable — open camera privacy settings…", self._open_camera_settings)
            m.addSeparator()
        self._action(m, f"Hand Control On\t{HOTKEY_TEXT}", self.toggle_enabled, s.enabled)
        m.addSeparator()
        self._action(m, "Show Camera Bubble", self._toggle("preview", self.update_capture), s.preview)
        self._action(m, "Show Action Labels", self._toggle("labels", self._apply_overlay_settings), s.labels)
        self._action(m, "Glow Cursor Trail", self._toggle("trail", self._apply_overlay_settings), s.trail)
        self._action(m, "Sound Effects", self._toggle("sounds"), s.sounds)
        m.addSeparator()
        self._action(m, "Hold Palm to Close Tab / Minimize App", self._toggle("palm_stop"), s.palm_stop)
        self._action(m, "Snap Locks the PC (off = effect only)", self._toggle("snap_locks"), s.snap_locks)
        self._action(m, "Snap Needs a Real Snap Sound (mic)", self._toggle("snap_needs_sound", self.update_capture),
                     s.snap_needs_sound)
        self._action(m, "Invert Scroll", self._toggle("invert_scroll"), s.invert_scroll)
        m.addSeparator()

        reach = m.addMenu("Reach")
        for r in Reach:
            if r == Reach.CUSTOM and s.custom_region is None:
                continue
            self._action(reach, r.title, functools.partial(s.set_reach, r), s.reach_mode == r)
        if self.engine.is_calibrating:
            self._action(m, "Cancel Calibration", self.engine.cancel_calibration)
        else:
            self._action(m, "Calibrate Reach…", self.engine.start_calibration, enabled=s.enabled)

        camera = m.addMenu("Camera")
        if self.args.video:
            self._action(camera, f"Video file: {Path(self.args.video).name}", lambda: None, True, enabled=False)
        else:
            self._action(camera, "Automatic (first camera)", lambda: self._select_camera(None), s.camera_index is None)
            camera.addSeparator()
            for i in range(4):
                self._action(camera, f"Camera {i + 1}", functools.partial(self._select_camera, i), s.camera_index == i)

        if IS_WINDOWS:
            from .platform_win import autostart_command, autostart_enabled, set_autostart
            if autostart_command():
                on = autostart_enabled()
                self._action(m, "Start with Windows", lambda: set_autostart(not on), on)
        self._action(m, "Show Debug Info", self._toggle("debug"), s.debug)
        self._action(m, "Open Settings Folder", lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(app_data_dir()))))
        m.addSeparator()
        self._action(m, f"Quit Hand Control (v{__version__})", self.qapp.quit)

    def _apply_overlay_settings(self) -> None:
        self.overlay.trail_enabled = self.settings.trail
        self.overlay.labels_enabled = self.settings.labels

    def _select_camera(self, index: int | None) -> None:
        self.settings.camera_index = index
        self.camera_state = "starting"
        self.tracker.select_camera(index)

    def _open_camera_settings(self) -> None:
        if IS_WINDOWS:
            os.startfile("ms-settings:privacy-webcam")  # type: ignore[attr-defined,unused-ignore]

    # Quit ---------------------------------------------------------------------

    def shutdown(self) -> None:
        log.info("quitting")
        self.engine.release_all()
        self.engine.thrower.stop()
        if self.hotkey is not None:
            self.hotkey.stop()
        self.snap.stop()
        self.tracker.stop()
        self.tray.hide()


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv if argv is not None else sys.argv[1:])
    log_path = setup_logging(args.debug)
    log.info("Hand Control %s starting (Python %s, %s)", __version__, sys.version.split()[0], sys.platform)

    win32 = None
    instance = None
    qapp = QApplication(sys.argv[:1])   # Qt makes the process per-monitor DPI aware
    qapp.setQuitOnLastWindowClosed(False)
    qapp.setApplicationName("Hand Control")
    qapp.setWindowIcon(tray_icon(True))

    if IS_WINDOWS:
        from .platform_win import SingleInstance, Win32
        win32 = Win32()
        instance = SingleInstance(win32)
        if instance.already_running and not args.video:
            QMessageBox.information(None, "Hand Control",
                                    "Hand Control is already running.\n\nLook for the ring icon in the "
                                    "system tray (bottom-right, maybe under the ^ arrow).")
            return 0

    if not QSystemTrayIcon.isSystemTrayAvailable():
        log.warning("no system tray available")
    try:
        controller = HandControlApp(qapp, args, win32=win32)
    except Exception:
        log.exception("could not start")
        QMessageBox.critical(None, "Hand Control", f"Hand Control could not start.\n\nDetails are in:\n{log_path}")
        return 1
    code = qapp.exec()
    del controller, instance
    return code
