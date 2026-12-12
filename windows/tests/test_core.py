"""Hand geometry, One Euro filter, settings and the window thrower."""
from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from handgen import make_hand
from handcontrol.hand import INDEX_TIP, WRIST, Hand, dedupe_hands
from handcontrol.one_euro import OneEuroFilter
from handcontrol.platform_base import DryRunPlatform
from handcontrol.settings import REACH_REGIONS, Reach, Rect, Settings
from handcontrol.thrower import WindowThrower


@pytest.mark.parametrize("pose,up", [("point", 1), ("scroll", 2), ("palm", 4), ("fist", 0)])
def test_fingers_up(pose: str, up: int) -> None:
    assert make_hand(pose).fingers_up == up


def test_pinch_ratio_ignores_distance_from_camera() -> None:
    near = make_hand("pinch", size=0.35)
    far = make_hand("pinch", size=0.08, center=(0.2, 0.3))
    assert near.pinch_ratio == pytest.approx(far.pinch_ratio, rel=1e-6)
    assert near.pinch_ratio < 0.32 < make_hand("point").pinch_ratio


def test_from_landmarks_mirrors_like_a_selfie() -> None:
    lms = [SimpleNamespace(x=0.1 + i * 0.01, y=0.5) for i in range(21)]
    h = Hand.from_landmarks(lms, aspect=16 / 9)
    assert h.points[WRIST][0] == pytest.approx(0.9)
    assert Hand.from_landmarks(lms, 16 / 9, mirror=False).points[INDEX_TIP][0] == pytest.approx(0.18)


def test_hand_needs_21_points() -> None:
    with pytest.raises(ValueError):
        Hand([(0, 0)] * 20, 1.0)


def test_one_euro_smooths_jitter_but_follows_moves() -> None:
    f = OneEuroFilter(1.0, 0.015)
    t, out = 0.0, []
    for i in range(60):   # still hand with +-3 px jitter
        t += 1 / 30
        out.append(f(500 + (3 if i % 2 else -3), t))
    assert max(out[30:]) - min(out[30:]) < 2.5
    for _ in range(15):   # fast move of 600 px
        t += 1 / 30
        last = f(1100, t)
    assert last > 1050
    f.reset()
    assert f(7, t + 1) == 7


def test_settings_persist_and_survive_bad_files(tmp_path) -> None:
    path = tmp_path / "settings.json"
    s = Settings(path)
    s.invert_scroll = True
    s.set_custom_region(Rect(0.2, 0.2, 0.5, 0.4))
    again = Settings(path)
    assert again.invert_scroll is True
    assert again.reach_mode == Reach.CUSTOM and again.region == Rect(0.2, 0.2, 0.5, 0.4)
    path.write_text("{not json")
    assert Settings(path).invert_scroll is False
    path.write_text(json.dumps({"enabled": "yes", "reach": 99, "sounds": False}))
    bad = Settings(path)
    assert bad.enabled is True and bad.sounds is False
    assert bad.reach_mode == Reach.MEDIUM, "unknown reach falls back to medium"
    with pytest.raises(AttributeError):
        bad.nope = 1


def test_custom_reach_without_region_falls_back() -> None:
    s = Settings(persist=False)
    s.set_reach(Reach.CUSTOM)
    assert s.region == REACH_REGIONS[Reach.MEDIUM]


def test_thrower_bounces_inside_work_area_and_caps_speed() -> None:
    p = DryRunPlatform(Rect(0, 0, 1920, 1080), Rect(0, 0, 1920, 1032))
    p.windows[1] = Rect(100, 100, 400, 300)
    t = WindowThrower(p)
    started = []
    t.on_start = lambda: started.append(True)
    assert t.fling(1, -50000, 30000)
    assert started
    assert (t.vx ** 2 + t.vy ** 2) ** 0.5 == pytest.approx(7000)
    hit_left = hit_bottom = False
    now = 0.0
    while t.active:
        now += 1 / 60
        t.tick(now)
        r = p.windows[1]
        assert 0 <= r.x and r.max_x <= 1920 and 0 <= r.y and r.max_y <= 1032
        hit_left |= r.x == 0
        hit_bottom |= r.max_y == 1032
        assert now < 10
    assert hit_left and hit_bottom


def test_thrower_ignores_vanished_window() -> None:
    p = DryRunPlatform(Rect(0, 0, 1920, 1080))
    assert not WindowThrower(p).fling("gone", 3000, 0)


def test_dedupe_drops_a_second_fit_of_the_same_hand() -> None:
    real = make_hand("pinch", size=0.2, center=(0.5, 0.55))
    ghost = make_hand("palm", size=0.15, center=(0.51, 0.56))     # MediaPipe's duplicate
    other = make_hand("pinch", size=0.18, center=(0.2, 0.55))     # a genuine second hand
    kept = dedupe_hands([ghost, real, other])
    assert real in kept and other in kept and ghost not in kept
    assert dedupe_hands([]) == []
