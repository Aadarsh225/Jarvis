"""Circular voice-activity indicator ("arc reactor")."""

from __future__ import annotations

import math
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QSizePolicy, QWidget

from jarvis.ui import styles

# Rotation speed (degrees per frame) and glow per activity state.
_STATE = {
    "idle": (0.4, 0.35, styles.CYAN),
    "wake": (0.8, 0.5, styles.CYAN),
    "listening": (1.6, 0.8, styles.CYAN),
    "thinking": (4.0, 0.7, styles.AMBER),
    "speaking": (1.2, 0.9, styles.CYAN),
}


class ReactorWidget(QWidget):
    clicked = Signal()

    def __init__(self, level_source: Callable[[], float] | None = None, parent=None):
        super().__init__(parent)
        self.setMinimumSize(220, 220)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._level_source = level_source or (lambda: 0.0)
        self._state = "idle"
        self._angle = 0.0
        self._phase = 0.0
        self._level = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(33)  # ~30 fps; cheap QPainter drawing

    @property
    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        self._state = state if state in _STATE else "idle"
        self.update()

    def mousePressEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        self.clicked.emit()

    def _tick(self) -> None:
        if not self.isVisible():
            return
        speed, _, _ = _STATE[self._state]
        self._angle = (self._angle + speed) % 360
        self._phase += 0.08
        target = 0.0
        if self._state in ("listening", "wake"):
            target = min(1.0, self._level_source() * 12)
        elif self._state == "speaking":
            target = 0.45 + 0.35 * abs(math.sin(self._phase * 2.3))
        self._level += (target - self._level) * 0.3
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        _, glow, color_hex = _STATE[self._state]
        color = QColor(color_hex)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 16
        c = QPointF(self.width() / 2, self.height() / 2)
        r = side / 2

        # Soft glow
        pulse = 0.5 + 0.5 * math.sin(self._phase)
        g = QRadialGradient(c, r)
        core = QColor(color)
        core.setAlphaF(min(1.0, 0.18 + 0.25 * glow * pulse + 0.4 * self._level))
        edge = QColor(color)
        edge.setAlphaF(0.0)
        g.setColorAt(0.0, core)
        g.setColorAt(0.55, QColor(color.red(), color.green(), color.blue(), 25))
        g.setColorAt(1.0, edge)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawEllipse(c, r, r)

        # Outer tick ring
        tick_pen = QPen(QColor(styles.CYAN_DIM), 1.4)
        p.setPen(tick_pen)
        for i in range(72):
            a = math.radians(i * 5)
            inner = r * (0.93 if i % 6 else 0.88)
            p.drawLine(
                QPointF(c.x() + inner * math.cos(a), c.y() + inner * math.sin(a)),
                QPointF(c.x() + r * 0.97 * math.cos(a), c.y() + r * 0.97 * math.sin(a)),
            )

        # Rotating arc segments
        def arc(radius: float, width: float, start: float, span: float, alpha: float) -> None:
            col = QColor(color)
            col.setAlphaF(alpha)
            pen = QPen(col, width)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            rect = QRectF(c.x() - radius, c.y() - radius, radius * 2, radius * 2)
            p.drawArc(rect, int(start * 16), int(span * 16))

        for k in range(3):
            arc(r * 0.80, 5, self._angle + k * 120, 70, 0.85)
        for k in range(4):
            arc(r * 0.68, 2.5, -self._angle * 1.6 + k * 90, 45, 0.6)

        # Level ring (voice amplitude)
        ring = r * (0.50 + 0.10 * self._level)
        arc(ring, 3 + 5 * self._level, 0, 360, 0.35 + 0.5 * self._level)

        # Core
        core_g = QRadialGradient(c, r * 0.32)
        bright = QColor("#e8fbff")
        bright.setAlphaF(0.75 + 0.25 * self._level)
        core_g.setColorAt(0.0, bright)
        core_g.setColorAt(0.5, color)
        dark = QColor(color)
        dark.setAlphaF(0.0)
        core_g.setColorAt(1.0, dark)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(core_g)
        p.drawEllipse(c, r * 0.32, r * 0.32)
        p.end()
