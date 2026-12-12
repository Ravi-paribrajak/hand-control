"""Synthetic hands for tests: 21 landmarks in a believable layout for each pose.

Shapes are defined in "geo" units (palm size = 1, wrist at the origin, fingers pointing up)
and placed on a 16:9 camera frame."""
from __future__ import annotations

from handcontrol.hand import Hand

ASPECT = 16 / 9

MCP = {"index": (-0.35, -0.95), "middle": (0.0, -1.0), "ring": (0.3, -0.95), "pinky": (0.55, -0.85)}


def finger(name: str, extended: bool, curl_depth: float = 0.55) -> list[tuple[float, float]]:
    x, y = MCP[name]
    if extended:
        return [(x, y), (x - 0.03, y - 0.45), (x - 0.05, y - 0.75), (x - 0.07, y - 1.0)]
    # Curled: up a little, then folded back into the palm.
    return [(x, y), (x, y - 0.35), (x + 0.02, y - 0.15), (x + 0.03, -curl_depth)]


def make_hand(pose: str, center: tuple[float, float] = (0.5, 0.55), size: float = 0.2,
              aspect: float = ASPECT) -> Hand:
    ext = {
        "point": dict(index=True),
        "scroll": dict(index=True, middle=True),
        "palm": dict(index=True, middle=True, ring=True, pinky=True),
        "fist": {},
        "pinch": dict(middle=True, ring=True, pinky=True),   # "OK" sign
        "pinch_closed": {},
        "snap_contact": dict(index=True),
        "snap_release": dict(index=True),
        "half_pinch": dict(middle=True, ring=True, pinky=True),
    }[pose]
    pts: dict[int, tuple[float, float]] = {0: (0.0, 0.0)}
    thumb = [(-0.25, -0.2), (-0.5, -0.4), (-0.65, -0.6), (-0.75, -0.8)]
    names = ["index", "middle", "ring", "pinky"]
    for i, name in enumerate(names):
        for j, p in enumerate(finger(name, ext.get(name, False))):
            pts[5 + 4 * i + j] = p
    if pose in ("pinch", "pinch_closed"):
        thumb[3] = (-0.55, -1.22)
        pts[8] = (-0.57, -1.25)          # index tip meets the thumb
        pts[7] = (-0.5, -1.35)
        pts[6] = (-0.42, -1.3)
    elif pose == "half_pinch":            # between the on and off thresholds
        thumb[3] = (-0.55, -1.0)
        pts[8] = (-0.57, -1.4)
        pts[7] = (-0.5, -1.45)
        pts[6] = (-0.42, -1.3)
    elif pose == "snap_contact":
        pts[10], pts[11], pts[12] = (0.0, -1.3), (-0.2, -1.35), (-0.4, -1.25)   # middle bent onto the thumb
        thumb[3] = (-0.42, -1.22)
    elif pose == "snap_release":
        thumb[3] = (-0.95, -1.2)          # thumb flew out, middle finger slapped into the palm
    elif pose == "fist":
        thumb[3] = (0.0, -1.05)
    elif pose == "point":
        thumb[3] = (-0.3, -0.75)
    for k, p in enumerate(thumb):
        pts[1 + k] = p
    cx, cy = center
    points = [(cx + gx * size / aspect, cy + 0.5 * size + gy * size) for gx, gy in (pts[i] for i in range(21))]
    return Hand(points, aspect)
