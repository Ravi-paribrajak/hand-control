"""Gesture engine scenarios with synthetic hands, a fake clock and a recording platform."""
from __future__ import annotations

import pytest

from fakes import Clock, FakeMic, FakeOverlay, FakeSounds
from handgen import make_hand
from handcontrol.engine import GestureEngine
from handcontrol.hand import HandFrame, Pose
from handcontrol.platform_base import DryRunPlatform
from handcontrol.settings import Reach, Rect, Settings, Tune

DT = 1 / 30


class Rig:
    def __init__(self, scale: float = 1.0):
        self.clock = Clock()
        self.platform = DryRunPlatform(Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1040), scale=scale)
        self.overlay = FakeOverlay()
        self.sounds = FakeSounds()
        self.settings = Settings(persist=False)
        self.engine = GestureEngine(self.platform, self.overlay, self.sounds, self.settings, self.clock)
        self.mic = FakeMic()
        self.engine.snap_mic = self.mic

    def feed(self, *hands, frames: int = 1, dt: float = DT) -> None:
        for _ in range(frames):
            self.clock.t += dt
            self.engine.process(HandFrame(list(hands), self.clock.t))

    def glide(self, pose: str, start: tuple[float, float], end: tuple[float, float], frames: int) -> None:
        for i in range(1, frames + 1):
            f = i / frames
            c = (start[0] + (end[0] - start[0]) * f, start[1] + (end[1] - start[1]) * f)
            self.feed(make_hand(pose, center=c))

    def kinds(self, *names: str) -> list[tuple]:
        return [e for e in self.platform.events if e[0] in names]


@pytest.fixture
def rig() -> Rig:
    return Rig()


def test_point_moves_cursor_after_two_frame_debounce(rig: Rig) -> None:
    rig.feed(make_hand("point"))
    assert rig.engine.pose == Pose.NONE          # one frame isn't enough to switch pose
    rig.feed(make_hand("point"))
    assert rig.engine.pose == Pose.POINT
    rig.glide("point", (0.5, 0.55), (0.3, 0.55), 20)
    moves = rig.kinds("move")
    assert moves, "pointing must move the mouse"
    xs = [m[1] for m in moves]
    assert xs[-1] < xs[0] - 300, "moving the hand to the left of the selfie view moves the cursor left"
    assert all(m[3] is False for m in moves), "no button held while pointing"
    assert rig.overlay.visible


def test_cursor_maps_reach_region_to_whole_screen(rig: Rig) -> None:
    rig.settings.set_reach(Reach.MEDIUM)
    r = rig.settings.region
    # The knuckle anchor sits a bit above the hand centre; aim it at the region's corners.
    hand = make_hand("point", center=(0.5, 0.5))
    off = (hand.anchor[0] - 0.5, hand.anchor[1] - 0.5)
    for _ in range(40):
        rig.feed(make_hand("point", center=(r.x - off[0] - 0.05, r.y - off[1] - 0.05)))
    x, y = rig.engine.cursor
    assert x < 2 and y < 2, "beyond the top-left of the reach region clamps to the screen corner"
    for _ in range(60):
        rig.feed(make_hand("point", center=(r.max_x - off[0] + 0.05, r.max_y - off[1] + 0.05)))
    x, y = rig.engine.cursor
    assert x > 1915 and y > 1075


def test_quick_pinch_clicks_in_place(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.platform.events.clear()
    rig.feed(make_hand("pinch"), frames=3)
    rig.feed(make_hand("point"), frames=3)
    downs, ups = rig.kinds("down"), rig.kinds("up")
    assert len(downs) == 1 and len(ups) == 1
    assert downs[0][1:] == ups[0][1:], "a click releases exactly where it pressed"
    assert rig.overlay.pulses == 1
    assert rig.sounds.played.count("click") == 1 and "grab" in rig.sounds.played


def test_double_pinch_lands_on_same_pixel_even_if_hand_drifts(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.feed(make_hand("point"), frames=2)
    rig.feed(make_hand("point", center=(0.503, 0.552)), frames=1)   # a few pixels of drift
    rig.feed(make_hand("pinch", center=(0.503, 0.552)), frames=2)
    rig.feed(make_hand("point", center=(0.503, 0.552)), frames=2)
    downs = rig.kinds("down")
    assert len(downs) == 2
    assert downs[0][1:] == downs[1][1:], "Windows only sees a double-click if both presses match"


def test_slow_second_pinch_is_not_snapped(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.feed(make_hand("point"), frames=20)                         # well over the double-click time
    rig.glide("point", (0.5, 0.55), (0.51, 0.55), 3)
    rig.feed(make_hand("pinch", center=(0.51, 0.55)), frames=2)
    downs = rig.kinds("down")
    assert downs[0][1:] != downs[1][1:]


def test_pinch_and_move_drags(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.glide("pinch", (0.5, 0.55), (0.62, 0.55), 15)
    rig.feed(make_hand("point", center=(0.62, 0.55)), frames=3)
    moves = rig.kinds("move")
    assert any(m[3] for m in moves), "moves while pinched are drags (button held)"
    down, up = rig.kinds("down")[0], rig.kinds("up")[0]
    assert up[1] - down[1] > 200, "the drag ends where the hand went"
    assert "🤏  Drag" in rig.overlay.labels
    assert rig.overlay.pulses == 0, "a drag is not a click"


def test_small_jitter_during_pinch_does_not_drag(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=1)
    for dx in (0.001, -0.001, 0.0015, 0.0):
        rig.feed(make_hand("pinch", center=(0.5 + dx, 0.55)))
    drags = [m for m in rig.kinds("move") if m[3]]
    assert len({(m[1], m[2]) for m in drags}) == 1, "mouse stays pinned while the pinch is a click"


def test_pinch_hysteresis_holds_between_thresholds(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.feed(make_hand("half_pinch"), frames=5)    # 0.40: above pinch_on, below pinch_off
    assert rig.engine.pose == Pose.PINCH
    assert not rig.kinds("up")
    rig.feed(make_hand("point"), frames=Tune.release_frames)
    assert rig.kinds("up")


def test_one_noisy_open_frame_does_not_break_a_drag(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.glide("pinch", (0.5, 0.55), (0.55, 0.55), 5)
    rig.feed(make_hand("point", center=(0.55, 0.55)))   # landmarks glitch for one frame
    rig.glide("pinch", (0.55, 0.55), (0.6, 0.55), 5)
    assert len(rig.kinds("down")) == 1 and not rig.kinds("up")
    rig.feed(make_hand("point", center=(0.6, 0.55)), frames=2)
    assert len(rig.kinds("up")) == 1


def test_fast_window_drag_throws_and_bounces(rig: Rig) -> None:
    p = rig.platform
    p.windows["notepad"] = Rect(700, 300, 600, 400)
    rig.feed(make_hand("point"), frames=6)
    rig.feed(make_hand("pinch"), frames=2)
    assert rig.engine._pinch_window == "notepad"
    # Windows moves the window while the title bar is dragged; the fake platform has to do it.
    start_cursor = rig.engine.cursor
    for i in range(1, 9):
        rig.feed(make_hand("pinch", center=(0.5 + 0.035 * i, 0.55)))
        dx = rig.engine.cursor[0] - start_cursor[0]
        p.windows["notepad"] = Rect(700 + dx, 300, 600, 400)
    for i in (9, 10):   # the hand opens while still moving
        rig.feed(make_hand("point", center=(0.5 + 0.035 * i, 0.55)))
    assert "🚀  Thrown" in rig.overlay.labels
    assert "whoosh" in rig.sounds.played
    thrower = rig.engine.thrower
    assert thrower.active and thrower.vx > 0
    t, rightmost = 0.0, 0.0
    work = p.work_area()
    while thrower.active and t < 5:
        t += 1 / 60
        thrower.tick(t)
        r = p.windows["notepad"]
        assert work.x <= r.x and r.max_x <= work.max_x and work.y <= r.y and r.max_y <= work.max_y
        rightmost = max(rightmost, r.max_x)
    assert rightmost == work.max_x, "flew into the right edge (and bounced back)"
    assert p.windows["notepad"].max_x < work.max_x
    assert not thrower.active, "friction stops it"


def test_slow_window_drag_does_not_throw(rig: Rig) -> None:
    p = rig.platform
    p.windows["w"] = Rect(700, 300, 600, 400)
    rig.feed(make_hand("point"), frames=6)
    rig.feed(make_hand("pinch"), frames=2)
    start = rig.engine.cursor
    for i in range(1, 30):
        rig.feed(make_hand("pinch", center=(0.5 + 0.004 * i, 0.55)))
        p.windows["w"] = Rect(700 + rig.engine.cursor[0] - start[0], 300, 600, 400)
    rig.feed(make_hand("point", center=(0.5 + 0.004 * 29, 0.55)), frames=2)
    assert not rig.engine.thrower.active


def test_two_fingers_scroll_and_invert(rig: Rig) -> None:
    rig.feed(make_hand("scroll"), frames=3)
    assert rig.engine.pose == Pose.SCROLL
    assert "✌️  Scroll" in rig.overlay.labels
    rig.glide("scroll", (0.5, 0.55), (0.5, 0.65), 6)          # hand moves down
    down_scrolls = [e[1] for e in rig.kinds("scroll")]
    assert down_scrolls and all(v > 0 for v in down_scrolls)
    rig.platform.events.clear()
    rig.settings.invert_scroll = True
    rig.glide("scroll", (0.5, 0.65), (0.5, 0.75), 6)
    assert all(e[1] < 0 for e in rig.kinds("scroll"))
    assert not rig.kinds("move"), "scrolling doesn't move the cursor"


def test_palm_swipes_skip_tracks(rig: Rig) -> None:
    rig.feed(make_hand("palm", center=(0.4, 0.55)), frames=12)
    rig.glide("palm", (0.4, 0.55), (0.65, 0.55), 6)            # fast swipe to the right
    assert rig.kinds("media") == [("media", "next")]
    rig.feed(make_hand("palm", center=(0.65, 0.55)), frames=30)
    rig.glide("palm", (0.65, 0.55), (0.4, 0.55), 6)
    assert rig.kinds("media")[-1] == ("media", "previous")
    assert "⏭  Next track" in rig.overlay.labels and "⏮  Previous track" in rig.overlay.labels


def test_slow_palm_drift_is_not_a_swipe(rig: Rig) -> None:
    rig.feed(make_hand("palm"), frames=3)
    rig.glide("palm", (0.4, 0.55), (0.6, 0.55), 60)            # same distance over 2 s
    assert not rig.kinds("media")


def test_hold_palm_closes_browser_tab(rig: Rig) -> None:
    rig.platform.browser = True
    rig.feed(make_hand("palm"), frames=3)
    rig.feed(make_hand("palm"), frames=int(Tune.hold_time / DT) + 3)
    assert rig.kinds("close_tab") == [("close_tab",)]
    assert rig.overlay.max_hold >= 0.9
    assert "✋  Stop doomscrolling — tab closed" in rig.overlay.labels
    rig.feed(make_hand("palm"), frames=30)                     # 1 s more: 2 s cool-down
    assert len(rig.kinds("close_tab")) == 1


def test_hold_palm_minimizes_other_apps(rig: Rig) -> None:
    rig.platform.browser = False
    rig.platform.frontmost_name = "Spotify"
    rig.feed(make_hand("palm"), frames=40)
    assert rig.kinds("minimize") == [("minimize", "Spotify")]
    assert "✋  Stop — Spotify minimized" in rig.overlay.labels


def test_hold_palm_can_be_turned_off(rig: Rig) -> None:
    rig.settings.palm_stop = False
    rig.feed(make_hand("palm"), frames=60)
    assert not rig.kinds("close_tab", "minimize")


def test_two_hand_zoom_and_no_stray_click_after(rig: Rig) -> None:
    left, right = (0.35, 0.55), (0.65, 0.55)
    rig.feed(make_hand("point", center=right), frames=5)
    rig.feed(make_hand("pinch", center=left), make_hand("pinch", center=right), frames=2)
    assert "🔍  Zoom" in rig.overlay.labels
    for i in range(1, 8):                                      # pull apart
        rig.feed(make_hand("pinch", center=(0.35 - 0.02 * i, 0.55)), make_hand("pinch", center=(0.65 + 0.02 * i, 0.55)))
    assert ("zoom", "in") in rig.platform.events
    for i in range(1, 12):                                     # push together
        rig.feed(make_hand("pinch", center=(0.21 + 0.02 * i, 0.55)), make_hand("pinch", center=(0.79 - 0.02 * i, 0.55)))
    assert ("zoom", "out") in rig.platform.events
    rig.platform.events.clear()
    # Let go with one hand while the other is still pinched: that must NOT click or drag.
    rig.feed(make_hand("pinch", center=(0.6, 0.55)), frames=5)
    assert not rig.kinds("down")
    rig.feed(make_hand("point", center=(0.6, 0.55)), frames=3)   # open the hand...
    rig.feed(make_hand("pinch", center=(0.6, 0.55)), frames=2)   # ...then a new pinch clicks again
    assert rig.kinds("down")


def test_snap_with_mic_click_locks(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=4)
    rig.feed(make_hand("snap_contact"), frames=2)
    rig.mic.last_click = rig.clock.t + DT     # the click is heard with the next frame
    rig.feed(make_hand("snap_release"))
    assert rig.overlay.snaps, "snap effect started"
    assert "🫰  Snap" in rig.overlay.labels and "snap" in rig.sounds.played
    on_peak, on_done = rig.overlay.snaps[0]
    on_peak()
    assert rig.kinds("lock") == [("lock",)]
    rig.platform.events.clear()
    rig.feed(make_hand("point"), frames=3)
    assert not rig.kinds("move"), "nothing happens while the dust effect runs"
    on_done()
    rig.feed(make_hand("point"), frames=3)
    assert rig.kinds("move")


def test_snap_heard_a_moment_after_the_frame(rig: Rig) -> None:
    rig.feed(make_hand("snap_contact"), frames=2)
    rig.feed(make_hand("snap_release"))
    assert not rig.overlay.snaps, "waits for the sound"
    rig.mic.last_click = rig.clock.t + 0.01
    rig.feed(make_hand("snap_release"))
    assert rig.overlay.snaps


def test_silent_snap_does_nothing(rig: Rig) -> None:
    rig.feed(make_hand("snap_contact"), frames=2)
    rig.feed(make_hand("snap_release"), frames=20)
    assert not rig.overlay.snaps


def test_snap_without_mic_explains(rig: Rig) -> None:
    rig.mic.is_running = False
    rig.feed(make_hand("snap_contact"), frames=2)
    rig.feed(make_hand("snap_release"))
    assert not rig.overlay.snaps
    assert any("needs mic" in label for label in rig.overlay.labels)


def test_snap_without_mic_check_and_effect_only(rig: Rig) -> None:
    rig.settings.snap_needs_sound = False
    rig.settings.snap_locks = False
    rig.mic.is_running = False
    rig.feed(make_hand("snap_contact"), frames=2)
    rig.feed(make_hand("snap_release"))
    assert rig.overlay.snaps
    rig.overlay.snaps[0][0]()
    assert not rig.kinds("lock"), "effect only"


def test_fist_freezes_cursor(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("fist"), frames=3)
    assert rig.engine.pose == Pose.FIST
    rig.platform.events.clear()
    rig.glide("fist", (0.5, 0.55), (0.3, 0.4), 10)
    assert not rig.kinds("move", "down")


def test_losing_the_hand_releases_the_mouse(rig: Rig) -> None:
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=2)
    rig.glide("pinch", (0.5, 0.55), (0.6, 0.55), 5)
    rig.feed(frames=Tune.lost_frames - 1)
    assert not rig.kinds("up"), "a short dropout keeps the drag"
    rig.feed()
    assert rig.kinds("up"), "a real loss lets go"
    assert not rig.overlay.visible


def test_calibration_sets_custom_reach(rig: Rig) -> None:
    rig.engine.start_calibration()
    assert rig.engine.is_calibrating
    rig.feed(make_hand("pinch", center=(0.3, 0.3)), frames=3)   # still pinched from before: ignored
    assert rig.engine._calibration_step == 1
    rig.feed(make_hand("point", center=(0.3, 0.3)), frames=2)
    rig.feed(make_hand("pinch", center=(0.3, 0.3)), frames=2)
    assert rig.engine._calibration_step == 2
    rig.feed(make_hand("point", center=(0.7, 0.7)), frames=2)
    rig.feed(make_hand("pinch", center=(0.7, 0.7)), frames=2)
    assert not rig.engine.is_calibrating
    assert rig.settings.reach_mode == Reach.CUSTOM
    r = rig.settings.region
    assert 0.35 < r.w < 0.45 and 0.35 < r.h < 0.45
    assert "✅  Calibrated" in rig.overlay.labels
    assert not rig.kinds("down"), "calibration pinches never click"


def test_calibration_times_out(rig: Rig) -> None:
    rig.engine.start_calibration()
    rig.clock.t += Tune.calibration_timeout + 1
    rig.feed(make_hand("point"))
    assert not rig.engine.is_calibrating
    assert "Calibration cancelled" in rig.overlay.labels


def test_disabled_does_nothing(rig: Rig) -> None:
    rig.settings.enabled = False
    rig.feed(make_hand("point"), frames=10)
    rig.feed(make_hand("pinch"), frames=5)
    assert rig.platform.events == []


def test_thresholds_scale_with_display_dpi() -> None:
    """At 150% scaling the same hand motion is 1.5x more pixels; clicks must still be clicks."""
    rig = Rig(scale=1.5)
    rig.platform._screen = Rect(0, 0, 2880, 1620)
    rig.feed(make_hand("point"), frames=5)
    rig.feed(make_hand("pinch"), frames=1)
    rig.feed(make_hand("pinch", center=(0.5035, 0.55)), frames=2)   # ~18 px at 150%
    rig.feed(make_hand("point", center=(0.5035, 0.55)), frames=2)
    assert rig.overlay.pulses == 1
