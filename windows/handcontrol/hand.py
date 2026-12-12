"""One detected hand, built from MediaPipe's 21 hand landmarks.

Points are normalized 0..1, mirrored like a selfie, origin top-left (same as the macOS app).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Sequence

Point = tuple[float, float]


class Pose(str, Enum):
    NONE = "none"
    POINT = "point"
    PINCH = "pinch"
    SCROLL = "two fingers"
    PALM = "open palm"
    FIST = "fist"


# MediaPipe landmark indices.
WRIST = 0
THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP = 1, 2, 3, 4
INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP = 5, 6, 7, 8
MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP = 9, 10, 11, 12
RING_MCP, RING_PIP, RING_DIP, RING_TIP = 13, 14, 15, 16
PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP = 17, 18, 19, 20

BONES: list[list[int]] = [
    [WRIST, THUMB_CMC, THUMB_MCP, THUMB_IP, THUMB_TIP],
    [WRIST, INDEX_MCP, INDEX_PIP, INDEX_DIP, INDEX_TIP],
    [WRIST, MIDDLE_MCP, MIDDLE_PIP, MIDDLE_DIP, MIDDLE_TIP],
    [WRIST, RING_MCP, RING_PIP, RING_DIP, RING_TIP],
    [WRIST, PINKY_MCP, PINKY_PIP, PINKY_DIP, PINKY_TIP],
    [INDEX_MCP, MIDDLE_MCP, RING_MCP, PINKY_MCP],
]
TIPS = [THUMB_TIP, INDEX_TIP, MIDDLE_TIP, RING_TIP, PINKY_TIP]


class Hand:
    """points: 21 (x, y) pairs in selfie view. aspect: camera width / height."""

    __slots__ = ("points", "aspect")

    def __init__(self, points: Sequence[Point], aspect: float):
        if len(points) != 21:
            raise ValueError(f"a hand needs 21 points, got {len(points)}")
        self.points: list[Point] = [(float(x), float(y)) for x, y in points]
        self.aspect = float(aspect)

    @classmethod
    def from_landmarks(cls, landmarks: Sequence[Any], aspect: float, mirror: bool = True) -> "Hand":
        """MediaPipe landmarks (origin top-left, camera view) -> selfie view."""
        return cls([((1.0 - lm.x) if mirror else lm.x, lm.y) for lm in landmarks], aspect)

    def distance(self, a: int, b: int) -> float:
        """Distance with x scaled by the aspect ratio, so both axes count the same."""
        (ax, ay), (bx, by) = self.points[a], self.points[b]
        return math.hypot((ax - bx) * self.aspect, ay - by)

    @property
    def palm_size(self) -> float:
        return max(self.distance(WRIST, MIDDLE_MCP), 0.01)

    def _extended(self, tip: int, pip: int) -> bool:
        return self.distance(WRIST, tip) > self.distance(WRIST, pip) * 1.12

    @property
    def index_up(self) -> bool:
        return self._extended(INDEX_TIP, INDEX_PIP)

    @property
    def middle_up(self) -> bool:
        return self._extended(MIDDLE_TIP, MIDDLE_PIP)

    @property
    def ring_up(self) -> bool:
        return self._extended(RING_TIP, RING_PIP)

    @property
    def little_up(self) -> bool:
        return self._extended(PINKY_TIP, PINKY_PIP)

    @property
    def fingers_up(self) -> int:
        return sum((self.index_up, self.middle_up, self.ring_up, self.little_up))

    @property
    def pinch_ratio(self) -> float:
        """Thumb-index distance relative to palm size."""
        return self.distance(THUMB_TIP, INDEX_TIP) / self.palm_size

    @property
    def snap_ratio(self) -> float:
        """Thumb-middle distance relative to palm size (snap)."""
        return self.distance(THUMB_TIP, MIDDLE_TIP) / self.palm_size

    def _average(self, joints: Sequence[int]) -> Point:
        n = len(joints)
        return (sum(self.points[j][0] for j in joints) / n, sum(self.points[j][1] for j in joints) / n)

    @property
    def anchor(self) -> Point:
        """Knuckles: drives the cursor. Unlike the fingertip, it doesn't jump when you pinch."""
        return self._average((INDEX_MCP, MIDDLE_MCP))

    @property
    def palm_center(self) -> Point:
        return self._average((WRIST, INDEX_MCP, MIDDLE_MCP, PINKY_MCP))

    @property
    def index_tip(self) -> Point:
        return self.points[INDEX_TIP]

    @property
    def wrist(self) -> Point:
        return self.points[WRIST]


def dedupe_hands(hands: list[Hand]) -> list[Hand]:
    """MediaPipe sometimes reports the same hand twice (a second, slightly smaller fit on top of
    the first). Two "hands" that share a palm would trigger the two-hand zoom by accident, so
    keep only the bigger one."""
    kept: list[Hand] = []
    for h in sorted(hands, key=lambda h: -h.palm_size):
        cx, cy = h.palm_center
        if all(math.hypot((cx - k.palm_center[0]) * h.aspect, cy - k.palm_center[1]) > 0.5 * k.palm_size
               for k in kept):
            kept.append(h)
    return kept


@dataclass
class HandFrame:
    hands: list[Hand]
    time: float
    fps: float = 0.0
    image: Any = None  # mirrored RGB preview image (numpy array), or None
    extra: dict[str, Any] = field(default_factory=dict)
