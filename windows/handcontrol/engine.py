"""Turns hand poses into actions. A straight port of the macOS GestureEngine.

  Point (index up)              -> move the cursor
  Pinch                         -> click / pinch twice = double-click / hold = drag
  Drag a window + let go fast   -> the window gets thrown and bounces off the edges
  Two fingers up, move          -> scroll
  Open palm, swipe right/left   -> next / previous track
  Open palm, hold still         -> STOP: closes the browser tab (or minimizes the app)
  Pinch with both hands         -> pull apart to zoom in, push together to zoom out
  Snap                          -> screen turns to dust, PC locks
  Fist                          -> freeze the cursor
"""
from __future__ import annotations

import math
import time
from typing import Any, Callable, Protocol

from .hand import Hand, HandFrame, Point, Pose
from .one_euro import OneEuroFilter
from .platform_base import Platform
from .settings import Rect, Settings, Tune
from .thrower import WindowThrower


class Overlay(Protocol):
    def set_cursor(self, p: Point, pose: Pose) -> None: ...
    def set_cursor_visible(self, visible: bool) -> None: ...
    def pulse(self) -> None: ...
    def set_hold(self, progress: float | None) -> None: ...
    def show_label(self, text: str, duration: float = 1.4, force: bool = False) -> None: ...
    def snap(self, on_peak: Callable[[], None], on_done: Callable[[], None]) -> None: ...


class Sounds(Protocol):
    def play(self, name: str) -> None: ...


class SnapMic(Protocol):
    @property
    def is_running(self) -> bool: ...
    @property
    def last_click(self) -> float: ...


class GestureEngine:
    def __init__(self, platform: Platform, overlay: Overlay, sounds: Sounds, settings: Settings,
                 clock: Callable[[], float] = time.monotonic):
        self.platform = platform
        self.overlay = overlay
        self.sounds = sounds
        self.settings = settings
        self.clock = clock
        self.thrower = WindowThrower(platform)
        self.snap_mic: SnapMic | None = None

        self.pose = Pose.NONE
        self.primary_index: int | None = None
        self._candidate = Pose.NONE
        self._candidate_count = 0
        self._primary_wrist: Point | None = None
        self._missing = 0

        self._fx = OneEuroFilter(1.0, 0.015)
        self._fy = OneEuroFilter(1.0, 0.015)
        self.cursor: Point = (0.0, 0.0)
        self._cursor_ready = False

        # Pinch / drag / throw
        self._pinching = False
        self._drag_unlocked = False   # the mouse stays where you pinched until you clearly move
        self._pinch_latch = False     # after zoom/calibration, a still-closed pinch must open first
        self._open_frames = 0         # frames the pinch has looked open (one noisy frame doesn't end a drag)
        self._pinch_start: Point = (0.0, 0.0)    # where the button went down
        self._pinch_origin: Point = (0.0, 0.0)   # where the hand was (drag distance is measured from here)
        self._pinch_start_time = 0.0
        self._last_press: tuple[Point, float] = ((-1e9, -1e9), -1e9)
        self._pinch_window: Any = None
        self._pinch_window_start: Point | None = None
        self._max_drag = 0.0
        self._announced_drag = False
        self._drag_samples: list[tuple[Point, float]] = []

        # Scroll
        self._scroll_last_y: float | None = None

        # Open palm
        self._palm_samples: list[tuple[Point, float]] = []
        self._hold_start: float | None = None
        self._last_swipe = -1e9
        self._last_stop = -1e9

        # Zoom
        self._zooming = False
        self._zoom_base: float | None = None

        # Snap
        self._snap_armed_at: float | None = None
        self._pending_snap: float | None = None
        self._last_snap = -1e9
        self.snapping = False

        # Calibration
        self._calibration_step = 0
        self._calibration_started = 0.0
        self._calibration_top_left: Point | None = None
        self._calibration_latch = False

    @property
    def is_calibrating(self) -> bool:
        return self._calibration_step > 0

    @property
    def _scale(self) -> float:
        return self.platform.scale()

    # Frame ---------------------------------------------------------------

    def process(self, frame: HandFrame) -> None:
        t = frame.time
        if not self.settings.enabled or self.snapping:
            return

        if self._pending_snap is not None:
            pending = self._pending_snap
            mic = self.snap_mic
            if mic is not None and mic.last_click > pending - 0.45:
                self._pending_snap = None
                self._fire_snap()
                return
            if t - pending > 0.45:
                self._pending_snap = None

        if self._calibration_step > 0 and t - self._calibration_started > Tune.calibration_timeout:
            self.cancel_calibration()

        hands = frame.hands
        if not hands:
            self._missing += 1
            self.primary_index = None
            if self._missing == Tune.lost_frames:
                self.release_all()
                self.overlay.set_cursor_visible(False)
                self._cursor_ready = False
                self._fx.reset()
                self._fy.reset()
            return
        self._missing = 0

        if self._pinch_latch and all(h.pinch_ratio > Tune.pinch_off for h in hands):
            self._pinch_latch = False
        if not self._cursor_ready:
            # Start from wherever the mouse is now, so the glow ring never flashes in a corner.
            self.cursor = self.platform.cursor_pos()
            self._cursor_ready = True

        if self._calibration_step == 0 and self._handle_zoom(hands):
            self.primary_index = None
            return

        index = self._pick_primary(hands)
        self.primary_index = index
        hand = hands[index]
        self._primary_wrist = hand.wrist

        if self._calibration_step > 0:
            self._calibrate(hand)
            return

        if self._detect_snap(hand, t):
            return

        # Pose with a 2-frame debounce (pinch already has hysteresis, so it switches instantly).
        raw = self._classify(hand)
        nxt = self.pose
        if raw == Pose.PINCH or self.pose == Pose.PINCH or raw == self.pose:
            nxt = raw
            self._candidate = raw
            self._candidate_count = 0
        elif raw == self._candidate:
            self._candidate_count += 1
            if self._candidate_count >= 2:
                nxt = raw
        else:
            self._candidate = raw
            self._candidate_count = 1

        if nxt in (Pose.POINT, Pose.PINCH):
            tx, ty = self._map(hand.anchor)
            self.cursor = (self._fx(tx, t), self._fy(ty, t))
        if nxt != self.pose:
            self._pose_changed(self.pose, nxt, t)
            self.pose = nxt
        if self.pose == Pose.PINCH:
            self._update_drag(t)
        pointer = self._pointer
        if self.pose in (Pose.POINT, Pose.PINCH):
            self.platform.move(pointer, dragging=self._pinching)
        self.overlay.set_cursor(pointer, self.pose)

        if self.pose == Pose.SCROLL:
            self._update_scroll(hand)
        elif self.pose == Pose.PALM:
            self._update_palm(hand, t)

    @property
    def _pointer(self) -> Point:
        """During a pinch the mouse stays put until you clearly start dragging, so a quick
        pinch clicks exactly where you aimed instead of making a tiny accidental drag."""
        return self._pinch_start if self._pinching and not self._drag_unlocked else self.cursor

    def _classify(self, h: Hand) -> Pose:
        pinch_now = h.pinch_ratio < (Tune.pinch_off if self._pinching else Tune.pinch_on)
        if self._pinching:
            # MediaPipe's fingertips jitter more than Apple Vision's: a single frame where the
            # fingers look apart must not drop a drag halfway, so letting go takes 2 frames.
            self._open_frames = 0 if pinch_now else self._open_frames + 1
            if not pinch_now and self._open_frames < Tune.release_frames:
                pinch_now = True
        if pinch_now and not self._pinch_latch:
            return Pose.PINCH
        up = h.fingers_up
        if up == 0:
            return Pose.FIST
        if up == 4:
            return Pose.PALM
        if h.index_up and h.middle_up and not h.ring_up and not h.little_up:
            return Pose.SCROLL
        return Pose.POINT

    def _pose_changed(self, old: Pose, new: Pose, t: float) -> None:
        if old == Pose.PINCH:
            self._end_pinch(t)
        if old == Pose.SCROLL:
            self._scroll_last_y = None
        if old == Pose.PALM:
            self._palm_samples.clear()
            self._hold_start = None
            self.overlay.set_hold(None)
        if new == Pose.PINCH:
            self._begin_pinch(t)
        elif new == Pose.SCROLL:
            self.overlay.show_label("✌️  Scroll")
            self.sounds.play("scroll")

    def _pick_primary(self, hands: list[Hand]) -> int:
        if len(hands) == 1:
            return 0
        prev = self._primary_wrist
        if prev is not None:
            return min(range(len(hands)),
                       key=lambda i: math.hypot(hands[i].wrist[0] - prev[0], hands[i].wrist[1] - prev[1]))
        # First time: the hand on the right side of the selfie view (usually your right hand).
        return max(range(len(hands)), key=lambda i: hands[i].wrist[0])

    def _map(self, p: Point) -> Point:
        """Camera point (mirrored, 0..1, top-left) -> screen point (physical pixels)."""
        r = self.settings.region
        u = min(max((p[0] - r.x) / max(r.w, 0.01), 0.0), 1.0)
        v = min(max((p[1] - r.y) / max(r.h, 0.01), 0.0), 1.0)
        b = self.platform.screen_bounds()
        return (b.x + u * (b.w - 1), b.y + v * (b.h - 1))

    # Pinch -> click / drag / throw ----------------------------------------

    def _begin_pinch(self, t: float) -> None:
        self._pinching = True
        self._open_frames = 0
        start = self.cursor
        # Pinch twice quickly = double-click. Windows only counts it when both presses land within
        # a few pixels, so the second press reuses the first one's spot if the hand drifted a bit.
        (lx, ly), lt = self._last_press
        if t - lt < 0.4 and math.hypot(start[0] - lx, start[1] - ly) < 20 * self._scale:
            start = (lx, ly)
        self._last_press = (start, t)
        self._pinch_start = start
        self._pinch_origin = self.cursor
        self._pinch_start_time = t
        self._drag_unlocked = False
        self._max_drag = 0.0
        self._announced_drag = False
        self._drag_samples = [(self.cursor, t)]
        self.thrower.stop()
        self._pinch_window = self.platform.window_at(self.cursor)
        rect = self.platform.window_rect(self._pinch_window) if self._pinch_window is not None else None
        self._pinch_window_start = (rect.x, rect.y) if rect else None
        self.platform.mouse_down(start)
        self.sounds.play("grab")

    def _update_drag(self, t: float) -> None:
        if not self._pinching:
            return
        self._drag_samples.append((self.cursor, t))
        self._drag_samples = [s for s in self._drag_samples if t - s[1] <= 0.12]
        moved = math.hypot(self.cursor[0] - self._pinch_origin[0], self.cursor[1] - self._pinch_origin[1])
        self._max_drag = max(self._max_drag, moved)
        if self._max_drag >= Tune.click_max_move * self._scale:
            self._drag_unlocked = True
        if self._max_drag > 60 * self._scale and not self._announced_drag:
            self._announced_drag = True
            self.overlay.show_label("🤏  Drag")

    def _release_mouse(self) -> None:
        if not self._pinching:
            return
        at = self._pointer
        self._pinching = False
        self.platform.mouse_up(at)

    def _end_pinch(self, t: float) -> None:
        if not self._pinching:
            return
        self._release_mouse()

        duration = t - self._pinch_start_time
        if self._max_drag < Tune.click_max_move * self._scale and duration < Tune.click_max_time:
            self.overlay.pulse()
            self.sounds.play("click")
            return

        # Did this drag actually move a window? Then a fast release throws it.
        window, start = self._pinch_window, self._pinch_window_start
        if window is None or start is None:
            return
        now = self.platform.window_rect(window)
        if now is None or math.hypot(now.x - start[0], now.y - start[1]) <= 20 * self._scale:
            return
        if len(self._drag_samples) < 2:
            return
        (p0, t0), (p1, t1) = self._drag_samples[0], self._drag_samples[-1]
        dt = t1 - t0
        if dt <= 0.02:
            return
        vx, vy = (p1[0] - p0[0]) / dt, (p1[1] - p0[1]) / dt
        if math.hypot(vx, vy) > Tune.throw_min_speed * self._scale:
            if self.thrower.fling(window, vx, vy):
                self.overlay.show_label("🚀  Thrown")
                self.sounds.play("whoosh")

    # Two fingers -> scroll ------------------------------------------------

    def _update_scroll(self, h: Hand) -> None:
        y = h.anchor[1]
        last = self._scroll_last_y
        self._scroll_last_y = y
        if last is None:
            return
        dy = (y - last) * Tune.scroll_gain
        if abs(dy) < 1.5:
            return
        if self.settings.invert_scroll:
            dy = -dy
        self.platform.scroll(dy)

    # Open palm -> swipe for tracks, hold to STOP --------------------------

    def _update_palm(self, h: Hand, t: float) -> None:
        c = h.palm_center
        self._palm_samples.append((c, t))
        self._palm_samples = [s for s in self._palm_samples if t - s[1] <= Tune.swipe_window]
        first = self._palm_samples[0][0]
        dx = c[0] - first[0]
        dy = c[1] - first[1]

        if abs(dx) > Tune.swipe_min_distance and abs(dx) > abs(dy) * 1.8 and t - self._last_swipe > 0.8:
            self._last_swipe = t
            self._hold_start = None
            self.overlay.set_hold(None)
            self._palm_samples.clear()
            if dx > 0:
                self.platform.media("next")
                self.overlay.show_label("⏭  Next track")
                self.sounds.play("next")
            else:
                self.platform.media("previous")
                self.overlay.show_label("⏮  Previous track")
                self.sounds.play("previous")
            return

        if not self.settings.palm_stop:
            return
        still = math.hypot(dx * h.aspect, dy) < 0.035
        if not still or t - self._last_swipe < 0.6 or t - self._last_stop < 2:
            self._hold_start = None
            self.overlay.set_hold(None)
            return
        started = self._hold_start if self._hold_start is not None else t
        self._hold_start = started
        progress = (t - started) / Tune.hold_time
        self.overlay.set_hold(progress)
        if progress >= 1:
            self._last_stop = t
            self._hold_start = None
            self.overlay.set_hold(None)
            self._perform_stop()

    def _perform_stop(self) -> None:
        self.sounds.play("stop")
        if self.platform.frontmost_is_browser():
            self.platform.close_tab()
            self.overlay.show_label("✋  Stop doomscrolling — tab closed")
        else:
            name = self.platform.minimize_frontmost()
            if name:
                self.overlay.show_label(f"✋  Stop — {name} minimized")

    # Two hands pinched -> zoom --------------------------------------------

    def _handle_zoom(self, hands: list[Hand]) -> bool:
        # Both hands must clearly pinch to start zooming (so a relaxed second hand can't hijack
        # a one-hand drag), then may relax a little without dropping out.
        threshold = Tune.pinch_off if self._zooming else Tune.pinch_on
        pinched = [h for h in hands if h.pinch_ratio < threshold]
        if len(pinched) < 2:
            if self._zooming:
                self._zooming = False
                self._zoom_base = None
                self._pinch_latch = True   # the hand that's still pinched must open before it clicks
            return False
        a, b = pinched[0].index_tip, pinched[1].index_tip
        distance = math.hypot((a[0] - b[0]) * pinched[0].aspect, a[1] - b[1])

        if not self._zooming or self._zoom_base is None:
            self.release_all()   # let go of any drag, scroll or palm hold
            self._zooming = True
            self._zoom_base = distance
            self.overlay.show_label("🔍  Zoom")
            self.sounds.play("zoom")
            return True
        if distance > self._zoom_base * Tune.zoom_step:
            self.platform.zoom(True)
            self._zoom_base = distance
            self.overlay.show_label("🔍  Zoom in")
        elif distance < self._zoom_base / Tune.zoom_step:
            self.platform.zoom(False)
            self._zoom_base = distance
            self.overlay.show_label("🔎  Zoom out")
        return True

    # Snap -> dust -> lock -------------------------------------------------

    def _detect_snap(self, h: Hand, t: float) -> bool:
        contact = h.snap_ratio < Tune.snap_contact and h.pinch_ratio > Tune.pinch_off
        if contact:
            self._snap_armed_at = t
            return False
        armed = self._snap_armed_at
        if armed is None:
            return False
        if t - armed > Tune.snap_window:
            self._snap_armed_at = None
            return False
        # Thumb and middle finger flew apart and the middle finger slapped down into the palm.
        if not (h.snap_ratio > Tune.snap_release and not h.middle_up and t - self._last_snap > 3):
            return False
        self._snap_armed_at = None
        if self.settings.snap_needs_sound:
            # The setting promises the snap needs a real sound. If the mic isn't available, don't
            # silently skip that check (a false snap can lock the PC). Say why instead.
            mic = self.snap_mic
            if mic is None or not mic.is_running:
                self.overlay.show_label("🎤  Snap needs mic access, or turn off the mic check in the menu",
                                        duration=3, force=True)
                return False
            if mic.last_click > t - 0.45:
                self._fire_snap()
                return True
            self._pending_snap = t   # the click sound may arrive a moment after the video frame
            return False
        self._fire_snap()
        return True

    def _fire_snap(self) -> None:
        self._last_snap = self.clock()
        self.release_all()
        self.snapping = True
        self.sounds.play("snap")
        self.overlay.show_label("🫰  Snap", duration=1.6)
        lock = self.settings.snap_locks

        def on_peak() -> None:
            if lock:
                self.platform.lock_screen()

        def on_done() -> None:
            self.snapping = False
            self._last_snap = self.clock()

        self.overlay.snap(on_peak, on_done)

    # Calibration ----------------------------------------------------------

    def start_calibration(self) -> None:
        self.release_all()
        self._calibration_step = 1
        self._calibration_started = self.clock()
        self._calibration_top_left = None
        self._calibration_latch = True   # wait for the hand to open first
        self.overlay.set_cursor_visible(False)
        self.overlay.show_label("Calibrate: point at the TOP-LEFT corner and pinch",
                                duration=Tune.calibration_timeout, force=True)

    def cancel_calibration(self) -> None:
        """Also called on timeout, so a forgotten calibration can't leave the cursor stuck."""
        if self._calibration_step == 0:
            return
        self._calibration_step = 0
        self._calibration_top_left = None
        self._pinch_latch = True
        self.overlay.show_label("Calibration cancelled", force=True)

    def _calibrate(self, h: Hand) -> None:
        ratio = h.pinch_ratio
        if ratio > Tune.pinch_off:
            self._calibration_latch = False
        if ratio >= Tune.pinch_on or self._calibration_latch:
            return
        self._calibration_latch = True

        if self._calibration_step == 1:
            self._calibration_top_left = h.anchor
            self._calibration_step = 2
            self._calibration_started = self.clock()
            self.sounds.play("click")
            self.overlay.show_label("Now the BOTTOM-RIGHT corner and pinch",
                                    duration=Tune.calibration_timeout, force=True)
        elif self._calibration_top_left is not None:
            a, b = self._calibration_top_left, h.anchor
            region = Rect(min(a[0], b[0]), min(a[1], b[1]), abs(b[0] - a[0]), abs(b[1] - a[1]))
            self._calibration_step = 0
            self._pinch_latch = True   # this pinch shouldn't also click
            if region.w > 0.08 and region.h > 0.06:
                self.settings.set_custom_region(region)
                self._fx.reset()
                self._fy.reset()
                self.sounds.play("done")
                self.overlay.show_label("✅  Calibrated", force=True)
            else:
                self.overlay.show_label("Too small — choose Calibrate again and move further", force=True)

    # Reset ----------------------------------------------------------------

    def release_all(self) -> None:
        self._release_mouse()
        self.pose = Pose.NONE
        self._candidate = Pose.NONE
        self._candidate_count = 0
        self._hold_start = None
        self._palm_samples.clear()
        self.overlay.set_hold(None)
        if self._zooming:
            self._pinch_latch = True
        self._zooming = False
        self._zoom_base = None
        self._scroll_last_y = None
        self._snap_armed_at = None
