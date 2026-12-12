"""Small floating camera bubble with a neon hand skeleton. Mirrored like a selfie.
Drag it anywhere; it remembers where you left it."""
from __future__ import annotations

from typing import Any

from PySide6.QtCore import QPoint, QPointF, QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QGuiApplication, QImage, QMouseEvent, QPainter, QPainterPath,
                           QPaintEvent, QPen)
from PySide6.QtWidgets import QWidget

from .hand import BONES, TIPS, Hand, Pose
from .overlay import pose_color
from .settings import Settings


class PreviewBubble(QWidget):
    W, H = 352, 198
    MARGIN = 14        # room for the soft shadow
    RADIUS = 20

    def __init__(self, settings: Settings):
        flags = (Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool
                 | Qt.WindowType.WindowDoesNotAcceptFocus | Qt.WindowType.NoDropShadowWindowHint)
        super().__init__(None, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_MacAlwaysShowToolWindow)
        self.setWindowTitle("Hand Control camera")
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.settings = settings
        m = self.MARGIN
        self.resize(self.W + 2 * m, self.H + 2 * m)
        self._image: QImage | None = None
        self._frame: Any = None
        self._hands: list[Hand] = []
        self._primary: int | None = None
        self._pose = Pose.NONE
        self._debug: str | None = None
        self._drag: QPoint | None = None
        self._font = QFont()
        self._font.setFamilies(["Cascadia Mono", "Consolas", "Menlo", "Courier New"])
        self._font.setPixelSize(11)
        self.place()

    # Position -----------------------------------------------------------------

    def place(self) -> None:
        avail = QGuiApplication.primaryScreen().availableGeometry()
        default = QPoint(avail.right() - self.width() - 18 + self.MARGIN, avail.top() + 18 - self.MARGIN)
        pos = self.settings.bubble_pos
        if isinstance(pos, list) and len(pos) == 2:
            p = QPoint(int(pos[0]), int(pos[1]))
            # The saved spot must still be on a screen (a monitor may have been unplugged).
            inner = QRectF(p.x() + self.MARGIN, p.y() + self.MARGIN, self.W, self.H).toRect()
            if any(s.availableGeometry().intersects(inner) for s in QGuiApplication.screens()):
                self.move(p)
                return
        self.move(default)

    def mousePressEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = e.globalPosition().toPoint() - self.pos()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._drag is not None:
            self.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if self._drag is not None:
            self._drag = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self.settings.bubble_pos = [self.x(), self.y()]

    # Content ------------------------------------------------------------------

    def update_frame(self, image: Any, hands: list[Hand], primary: int | None, pose: Pose,
                     debug: str | None) -> None:
        if image is not None:
            self._frame = image   # keep the numpy buffer alive while QImage points at it
            h, w = image.shape[:2]
            self._image = QImage(image.data, w, h, image.strides[0], QImage.Format.Format_RGB888)
        self._hands, self._primary, self._pose, self._debug = hands, primary, pose, debug
        self.update()

    def _video_rect(self, aspect: float) -> QRectF:
        """Aspect-fill: a 4:3 webcam in this 16:9 bubble loses a little top and bottom."""
        w, h = float(self.W), float(self.H)
        vw, vh = w, w / max(aspect, 0.01)
        if vh < h:
            vh, vw = h, h * aspect
        return QRectF(self.MARGIN + (w - vw) / 2, self.MARGIN + (h - vh) / 2, vw, vh)

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        m = self.MARGIN
        bubble = QRectF(m, m, self.W, self.H)

        # Soft shadow.
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(m, 0, -2):
            p.setBrush(QColor(0, 0, 0, 7))
            p.drawRoundedRect(bubble.adjusted(-i, -i + 4, i, i + 4), self.RADIUS + i, self.RADIUS + i)

        clip = QPainterPath()
        clip.addRoundedRect(bubble, self.RADIUS, self.RADIUS)
        p.setClipPath(clip)
        p.fillRect(bubble, QColor(0, 0, 0))
        aspect = 16 / 9
        if self._image is not None and not self._image.isNull():
            aspect = self._image.width() / max(self._image.height(), 1)
            p.drawImage(self._video_rect(aspect), self._image)
        elif self._hands:
            aspect = self._hands[0].aspect

        video = self._video_rect(aspect)

        def place(pt: tuple[float, float]) -> QPointF:
            return QPointF(video.x() + pt[0] * video.width(), video.y() + pt[1] * video.height())

        primary_color = pose_color(self._pose if self._pose != Pose.NONE else Pose.POINT)
        for i, hand in enumerate(self._hands):
            main = i == self._primary
            color = primary_color if main else QColor(255, 255, 255, 140)
            for chain in BONES:
                pts = [place(hand.points[j]) for j in chain]
                for width, a in ((9, 0.18), (5.5, 0.3)) if main else ((7, 0.12),):
                    g = QColor(color)
                    g.setAlphaF(a)
                    p.setPen(QPen(g, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                    p.drawPolyline(pts)
                p.setPen(QPen(color, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.drawPolyline(pts)
            if main:
                p.setPen(Qt.PenStyle.NoPen)
                for j in TIPS:
                    c = place(hand.points[j])
                    g = QColor(color)
                    g.setAlphaF(0.3)
                    p.setBrush(g)
                    p.drawEllipse(c, 7, 7)
                    p.setBrush(color)
                    p.drawEllipse(c, 4, 4)

        if self._debug:
            p.setFont(self._font)
            p.setPen(QColor(0, 0, 0, 160))
            p.drawText(QPointF(m + 13, m + self.H - 11), self._debug)
            p.setPen(QColor(255, 255, 255))
            p.drawText(QPointF(m + 12, m + self.H - 12), self._debug)

        # Thin glass edge on top of everything.
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(255, 255, 255, 56), 1.5))
        p.drawRoundedRect(bubble.adjusted(0.75, 0.75, -0.75, -0.75), self.RADIUS, self.RADIUS)
        p.end()
