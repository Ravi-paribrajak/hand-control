"""Full-screen, click-through layer on top of everything: glowing cursor + light trail,
action labels that drop down from the top of the screen, hold-to-stop ring, click ripple,
and the snap "dust" effect. Only the parts that change are repainted."""
from __future__ import annotations

import math
import random
import time
from typing import Callable

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QImage, QPainter, QPainterPath,
                           QPaintEvent, QPen, QPixmap, QRadialGradient)
from PySide6.QtWidgets import QWidget

from .hand import Point, Pose

POSE_COLORS: dict[Pose, tuple[int, int, int]] = {
    Pose.PINCH: (255, 115, 56),
    Pose.SCROLL: (77, 255, 140),
    Pose.PALM: (199, 122, 255),
    Pose.FIST: (191, 191, 191),
    Pose.POINT: (56, 219, 255),
    Pose.NONE: (56, 219, 255),
}


def pose_color(pose: Pose, alpha: float = 1.0) -> QColor:
    r, g, b = POSE_COLORS.get(pose, POSE_COLORS[Pose.POINT])
    return QColor(r, g, b, max(0, min(255, round(alpha * 255))))


def label_font() -> QFont:
    f = QFont()
    f.setFamilies(["Segoe UI Variable Display", "Segoe UI", ".AppleSystemUIFont", "Helvetica Neue", "Arial"])
    f.setPixelSize(20)
    f.setWeight(QFont.Weight.DemiBold)
    return f


class Spring:
    """Damped spring (same constants as the macOS label: stiffness 240, damping 16, mass 1)."""

    def __init__(self, value: float = 0.0, stiffness: float = 240.0, damping: float = 16.0):
        self.value = self.target = value
        self.velocity = 0.0
        self.k, self.c = stiffness, damping

    def reset(self, value: float) -> None:
        self.value = self.target = value
        self.velocity = 0.0

    def step(self, dt: float) -> None:
        steps = max(1, int(dt / (1 / 240)))
        h = dt / steps
        for _ in range(steps):
            a = -self.k * (self.value - self.target) - self.c * self.velocity
            self.velocity += a * h
            self.value += self.velocity * h

    @property
    def settled(self) -> bool:
        return abs(self.value - self.target) < 0.3 and abs(self.velocity) < 3


class Overlay(QWidget):
    COLLAPSED_W = 120.0
    BODY_H = 46.0

    def __init__(self, to_logical: Callable[[Point], Point] = lambda p: p,
                 clock: Callable[[], float] = time.monotonic):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                 | Qt.WindowType.WindowTransparentForInput | Qt.WindowType.WindowDoesNotAcceptFocus
                 | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("Hand Control overlay")
        self.to_logical = to_logical
        self.clock = clock
        self.trail_enabled = True
        self.labels_enabled = True

        # Cursor
        self._target = QPointF()
        self._shown = QPointF()
        self._has_cursor = False
        self._visible = False
        self._alpha = 0.0
        self._pose = Pose.POINT
        self._ring_scale = 1.0
        self._hold: float | None = None
        self._ripples: list[tuple[QPointF, float]] = []
        # Trail particles: x, y, vx, vy, age
        self._sparks: list[list[float]] = []
        self._spark_carry = 0.0
        self._dots: dict[tuple[int, int, int], QPixmap] = {}

        # Label
        self._font = label_font()
        self._metrics = QFontMetricsF(self._font)
        self._text = ""
        self._last_text = ""
        self._last_text_time = -1e9
        self._phase = "hidden"   # hidden | showing | hiding
        self._w = Spring(self.COLLAPSED_W)
        self._h = Spring(0.0)
        self._label_alpha = 0.0
        self._text_alpha = 0.0
        self._text_from = 0.0
        self._fade_start = 0.0
        self._hide_at = 0.0
        self._hide_t0 = 0.0
        self._hide_from = (0.0, 0.0, 0.0)

        # Snap
        self._snap_t0: float | None = None
        self._snap_frame = 0
        self._dust = np.zeros((0, 9), dtype=np.float32)   # x y vx vy age life size r g
        self._dust_b = np.zeros(0, dtype=np.float32)
        self._dust_carry = 0.0

        self._dirty_prev = QRectF()
        self._last_tick = clock()
        self.relayout()
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    # Layout -----------------------------------------------------------------

    def relayout(self) -> None:
        screen = QGuiApplication.primaryScreen()
        g = screen.geometry()
        # One pixel short of full screen, so Windows doesn't treat us as a full-screen app
        # (that would switch on "do not disturb" and hide the taskbar).
        self.setGeometry(g.x(), g.y(), g.width(), max(g.height() - 1, 1))
        self._origin = QPointF(g.x(), g.y())

    def _local(self, p: Point) -> QPointF:
        x, y = self.to_logical(p)
        return QPointF(x - self._origin.x(), y - self._origin.y())

    # Cursor API -------------------------------------------------------------

    def set_cursor(self, p: Point, pose: Pose) -> None:
        self._target = self._local(p)
        if not self._has_cursor:
            self._shown = QPointF(self._target)
            self._has_cursor = True
        self._pose = pose
        self.set_cursor_visible(True)

    def set_cursor_visible(self, visible: bool) -> None:
        if visible == self._visible:
            return
        self._visible = visible
        if not visible:
            self._has_cursor = False

    def pulse(self) -> None:
        self._ripples.append((QPointF(self._target), self.clock()))

    def set_hold(self, progress: float | None) -> None:
        self._hold = None if progress is None else max(0.0, min(1.0, progress))

    # Label API --------------------------------------------------------------

    def show_label(self, text: str, duration: float = 1.4, force: bool = False) -> None:
        if not (self.labels_enabled or force):
            return
        now = self.clock()
        repeated = text == self._last_text and now - self._last_text_time < 1.2
        self._last_text = text
        self._last_text_time = now
        self._hide_at = now + duration
        if repeated and self._phase == "showing":
            return
        was_hidden = self._phase == "hidden" or (self._phase == "hiding" and self._label_alpha < 1)
        self._text = text
        width = min(max(self._metrics.horizontalAdvance(text) + 56, self.COLLAPSED_W), self.width() - 40)
        if was_hidden:
            self._w.reset(self.COLLAPSED_W)
            self._h.reset(0.0)
            self._text_from = 0.0
            self._fade_start = now + 0.08   # text fades in once the shape has opened up
        else:
            self._text_from = self._text_alpha
            self._fade_start = now
        self._w.target = width
        self._h.target = self.BODY_H
        self._phase = "showing"
        self._label_alpha = 1.0

    @property
    def label_text(self) -> str:
        return self._text if self._phase != "hidden" else ""

    # Snap -------------------------------------------------------------------

    def snap(self, on_peak: Callable[[], None], on_done: Callable[[], None]) -> None:
        self.set_cursor_visible(False)
        self.set_hold(None)
        self._snap_t0 = self.clock()
        self._dust = np.zeros((0, 9), dtype=np.float32)
        self._dust_b = np.zeros(0, dtype=np.float32)
        self._dust_carry = 0.0

        def done() -> None:
            self._snap_t0 = None
            self._dust = np.zeros((0, 9), dtype=np.float32)
            self._dust_b = np.zeros(0, dtype=np.float32)
            self.update()
            on_done()

        QTimer.singleShot(1700, on_peak)
        QTimer.singleShot(3600, done)

    @property
    def snapping(self) -> bool:
        return self._snap_t0 is not None

    # Animation --------------------------------------------------------------

    def _tick(self) -> None:
        now = self.clock()
        dt = min(max(now - self._last_tick, 0.0), 0.1)
        self._last_tick = now

        # Cursor fade (0.2 s) and size (0.12 s), like the macOS layers.
        self._alpha = min(1.0, self._alpha + dt / 0.2) if self._visible else max(0.0, self._alpha - dt / 0.2)
        goal = 0.65 if self._pose == Pose.PINCH else (0.8 if self._pose == Pose.FIST else 1.0)
        self._ring_scale += (goal - self._ring_scale) * min(1.0, dt / 0.04)

        prev = QPointF(self._shown)
        if self._visible:
            self._shown += (self._target - self._shown) * 0.5
        moved = math.hypot(self._shown.x() - prev.x(), self._shown.y() - prev.y())
        if self.trail_enabled and self._visible and moved > 0.8:
            self._emit_sparks(prev, self._shown, dt)
        for s in self._sparks:
            s[0] += s[2] * dt
            s[1] += s[3] * dt
            s[4] += dt
        self._sparks = [s for s in self._sparks if s[4] < 0.45]
        self._ripples = [r for r in self._ripples if now - r[1] < 0.42]

        self._tick_label(now, dt)

        if self._snap_t0 is not None:
            self._tick_dust(now - self._snap_t0, dt)
            self._snap_frame += 1
            if self._snap_frame % 2 == 0:   # 30 fps is plenty for the full-screen effect
                self.update()
            return

        dirty = self._dirty_rect()
        region = dirty.united(self._dirty_prev)
        if not region.isEmpty():
            self.update(region.toAlignedRect())
        self._dirty_prev = dirty

    def _emit_sparks(self, a: QPointF, b: QPointF, dt: float) -> None:
        self._spark_carry += 260 * dt
        n = int(self._spark_carry)
        self._spark_carry -= n
        for i in range(n):
            f = (i + 1) / n
            angle = random.uniform(0, 2 * math.pi)
            self._sparks.append([a.x() + (b.x() - a.x()) * f, a.y() + (b.y() - a.y()) * f,
                                 8 * math.cos(angle), 8 * math.sin(angle), random.uniform(0, dt)])

    def _tick_label(self, now: float, dt: float) -> None:
        if self._phase == "showing":
            self._w.step(dt)
            self._h.step(dt)
            if now >= self._fade_start:
                self._text_alpha = min(1.0, self._text_from + (now - self._fade_start) / 0.18 * (1 - self._text_from))
            if now >= self._hide_at:
                self._phase = "hiding"
                self._hide_t0 = now
                self._hide_from = (self._w.value, self._h.value, self._text_alpha)
        elif self._phase == "hiding":
            p = min(1.0, (now - self._hide_t0) / 0.3)
            e = p ** 1.7   # ease-in
            w0, h0, a0 = self._hide_from
            self._w.reset(w0 + (self.COLLAPSED_W - w0) * e)
            self._h.reset(h0 * (1 - e))
            self._text_alpha = a0 * max(0.0, 1 - (now - self._hide_t0) / 0.12)
            self._label_alpha = 1 - min(1.0, max(0.0, (now - self._hide_t0 - 0.22) / 0.1))
            if p >= 1 and self._label_alpha <= 0:
                self._phase = "hidden"
                self._last_text = ""

    def _tick_dust(self, t: float, dt: float) -> None:
        w, h = float(self.width()), float(self.height())
        if t < 1.1:
            self._dust_carry += 5000 * dt
            n = int(self._dust_carry)
            self._dust_carry -= n
            if n:
                speed = np.random.uniform(50, 230, n)
                angle = np.radians(36) + np.random.uniform(-np.pi / 6, np.pi / 6, n)
                new = np.empty((n, 9), dtype=np.float32)
                new[:, 0] = np.random.uniform(0, w, n)
                new[:, 1] = np.random.uniform(0, h, n)
                new[:, 2] = speed * np.cos(angle)
                new[:, 3] = -speed * np.sin(angle)          # up and to the right
                new[:, 4] = 0
                new[:, 5] = np.random.uniform(1.0, 2.2, n)  # lifetime
                new[:, 6] = np.random.uniform(0.1, 0.6, n)  # size
                new[:, 7] = np.clip(0.62 + np.random.uniform(-0.15, 0.15, n), 0, 1)
                new[:, 8] = np.clip(0.48 + np.random.uniform(-0.10, 0.10, n), 0, 1)
                blue = np.clip(0.36 + np.random.uniform(-0.08, 0.08, n), 0, 1).astype(np.float32)
                self._dust = np.concatenate([self._dust, new])
                self._dust_b = np.concatenate([self._dust_b, blue])
        d = self._dust
        if len(d):
            d[:, 2] += 60 * dt
            d[:, 3] -= 40 * dt
            d[:, 0] += d[:, 2] * dt
            d[:, 1] += d[:, 3] * dt
            d[:, 4] += dt
            keep = d[:, 4] < d[:, 5]
            self._dust = d[keep]
            self._dust_b = self._dust_b[keep]

    @staticmethod
    def dim_alpha(t: float) -> float:
        if t < 1.6:
            return 0.94 * (t / 1.6) ** 2
        if t < 2.9:
            return 0.94
        return 0.94 * max(0.0, 1 - (t - 2.9) / 0.6)

    # Geometry of what is drawn -----------------------------------------------

    def _label_rect(self) -> QRectF:
        if self._phase == "hidden":
            return QRectF()
        w = max(self._w.value, self._w.target)
        return QRectF(self.width() / 2 - w / 2 - 6, 0, w + 12, max(self._h.value, self.BODY_H) + 12)

    def _dirty_rect(self) -> QRectF:
        r = QRectF()
        if self._alpha > 0:
            reach = 66.0 if self._hold is not None else 40.0
            r = r.united(QRectF(self._shown.x() - reach, self._shown.y() - reach, 2 * reach, 2 * reach))
        for c, _ in self._ripples:
            r = r.united(QRectF(c.x() - 56, c.y() - 56, 112, 112))
        if self._sparks:
            xs = [s[0] for s in self._sparks]
            ys = [s[1] for s in self._sparks]
            r = r.united(QRectF(min(xs) - 12, min(ys) - 12, max(xs) - min(xs) + 24, max(ys) - min(ys) + 24))
        return r.united(self._label_rect())

    # Painting ---------------------------------------------------------------

    def _dot(self, rgb: tuple[int, int, int]) -> QPixmap:
        pix = self._dots.get(rgb)
        if pix is None:
            img = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
            img.fill(Qt.GlobalColor.transparent)
            p = QPainter(img)
            g = QRadialGradient(16, 16, 16)
            g.setColorAt(0, QColor(255, 255, 255, 255))
            g.setColorAt(0.25, QColor(*rgb, 255))
            g.setColorAt(0.6, QColor(*rgb, 90))
            g.setColorAt(1, QColor(*rgb, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(g)
            p.drawEllipse(0, 0, 32, 32)
            p.end()
            pix = QPixmap.fromImage(img)
            self._dots[rgb] = pix
        return pix

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(event.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self._snap_t0 is not None:
            self._paint_snap(p, self.clock() - self._snap_t0)
        self._paint_sparks(p)
        self._paint_ripples(p)
        self._paint_cursor(p)
        self._paint_label(p)
        p.end()

    @staticmethod
    def _glow_stroke(p: QPainter, color: QColor, width: float, draw: Callable[[], None], alpha: float) -> None:
        for extra, a in ((14, 0.06), (9, 0.11), (5, 0.2)):
            c = QColor(color)
            c.setAlphaF(a * alpha)
            p.setPen(QPen(c, width + extra, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            draw()
        c = QColor(color)
        c.setAlphaF(alpha)
        p.setPen(QPen(c, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        draw()

    def _paint_cursor(self, p: QPainter) -> None:
        if self._alpha <= 0:
            return
        c = self._shown
        color = pose_color(self._pose)
        p.setBrush(Qt.BrushStyle.NoBrush)
        r = 17 * self._ring_scale
        self._glow_stroke(p, color, 3, lambda: p.drawEllipse(c, r, r), self._alpha)
        p.setPen(Qt.PenStyle.NoPen)
        for extra, a in ((7, 0.08), (4.5, 0.16), (2.5, 0.3)):
            g = QColor(color)
            g.setAlphaF(a * self._alpha)
            p.setBrush(g)
            p.drawEllipse(c, 5 + extra, 5 + extra)
        g = QColor(color)
        g.setAlphaF(self._alpha)
        p.setBrush(g)
        p.drawEllipse(c, 5, 5)
        if self._hold is not None and self._hold > 0:
            palm = pose_color(Pose.PALM)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(c.x() - 40, c.y() - 40, 80, 80)
            span = -round(self._hold * 360 * 16)   # clockwise from 12 o'clock
            self._glow_stroke(p, palm, 5, lambda: p.drawArc(rect, 90 * 16, span), 1.0)

    def _paint_sparks(self, p: QPainter) -> None:
        if not self._sparks:
            return
        pix = self._dot(POSE_COLORS.get(self._pose, POSE_COLORS[Pose.POINT]))
        p.save()
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)
        for x, y, _, _, age in self._sparks:
            size = 32 * max(0.28 - 0.5 * age, 0.02)
            p.setOpacity(max(0.0, 1 - 2.1 * age) * self._alpha)
            p.drawPixmap(QRectF(x - size / 2, y - size / 2, size, size), pix, QRectF(0, 0, 32, 32))
        p.restore()

    def _paint_ripples(self, p: QPainter) -> None:
        now = self.clock()
        p.setBrush(Qt.BrushStyle.NoBrush)
        for c, t0 in self._ripples:
            k = min(1.0, (now - t0) / 0.4)
            e = 1 - (1 - k) ** 2   # ease-out
            color = pose_color(Pose.PINCH, 1 - e)
            p.setPen(QPen(color, 2.5))
            r = 17 * (0.6 + 2.2 * e)
            p.drawEllipse(c, r, r)

    def _label_path(self, w: float, h: float) -> QPainterPath:
        cx = self.width() / 2
        x0, x1 = cx - w / 2, cx + w / 2
        r = max(0.0, min(22.0, h / 2, w / 2))
        path = QPainterPath()
        path.moveTo(x0, -1)
        path.lineTo(x1, -1)
        path.lineTo(x1, h - r)
        path.quadTo(x1, h, x1 - r, h)
        path.lineTo(x0 + r, h)
        path.quadTo(x0, h, x0, h - r)
        path.closeSubpath()
        return path

    def _paint_label(self, p: QPainter) -> None:
        if self._phase == "hidden" or self._label_alpha <= 0:
            return
        w, h = max(self._w.value, 1.0), max(self._h.value, 0.0)
        path = self._label_path(w, h)
        p.save()
        p.setOpacity(self._label_alpha)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 255))
        p.drawPath(path)
        if self._text_alpha > 0:
            p.setClipPath(path)
            p.setOpacity(self._label_alpha * self._text_alpha)
            p.setFont(self._font)
            p.setPen(QColor(255, 255, 255))
            box = QRectF(self.width() / 2 - self._w.target / 2, 0, self._w.target, self.BODY_H)
            p.drawText(box, int(Qt.AlignmentFlag.AlignCenter), self._text)
        p.restore()

    def _paint_snap(self, p: QPainter, t: float) -> None:
        p.fillRect(self.rect(), QColor(0, 0, 0, round(self.dim_alpha(t) * 255)))
        d = self._dust
        if not len(d):
            return
        # Splat the dust into a 1/3-resolution image and let smooth scaling turn each particle into
        # a soft glowing speck. Much faster than drawing thousands of dots one by one.
        k = 3
        bw, bh = max(self.width() // k, 1), max(self.height() // k, 1)
        ix = np.floor(d[:, 0] / k).astype(np.int32)
        iy = np.floor(d[:, 1] / k).astype(np.int32)
        on = (ix >= 0) & (ix < bw) & (iy >= 0) & (iy < bh)   # dust that drifted off-screen is gone
        d, blue, ix, iy = d[on], self._dust_b[on], ix[on], iy[on]
        alpha = np.clip(1 - 0.55 * d[:, 4], 0, 1) * np.clip(d[:, 6] - 0.15 * d[:, 4], 0.05, 1) * 1.6
        idx = iy * bw + ix
        buf = np.zeros((bh * bw, 4), dtype=np.float32)
        np.add.at(buf[:, 0], idx, blue * alpha)   # B, G, R, A (premultiplied)
        np.add.at(buf[:, 1], idx, d[:, 8] * alpha)
        np.add.at(buf[:, 2], idx, d[:, 7] * alpha)
        np.add.at(buf[:, 3], idx, alpha)
        a = np.clip(buf[:, 3:4], 0, 1)
        rgb = np.minimum(buf[:, :3], a)
        out = (np.concatenate([rgb, a], axis=1) * 255).astype(np.uint8).reshape(bh, bw, 4)
        self._dust_img = np.ascontiguousarray(out)
        img = QImage(self._dust_img.data, bw, bh, bw * 4, QImage.Format.Format_ARGB32_Premultiplied)
        p.save()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.drawImage(QRectF(0, 0, bw * k, bh * k), img)
        p.restore()
