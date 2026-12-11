"""Animated waveform bar driven by mic level or speech output."""

from __future__ import annotations

import math
from collections import deque
from typing import Callable

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from jarvis.ui import styles

BARS = 48


class WaveformWidget(QWidget):
    def __init__(self, level_source: Callable[[], float] | None = None, parent=None):
        super().__init__(parent)
        self.setFixedHeight(56)
        self._level_source = level_source or (lambda: 0.0)
        self._mode = "idle"
        self._history: deque[float] = deque([0.0] * BARS, maxlen=BARS)
        self._t = 0.0
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(40)

    def set_mode(self, mode: str) -> None:
        self._mode = mode

    def _tick(self) -> None:
        if not self.isVisible():
            return
        self._t += 0.25
        if self._mode in ("listening", "wake"):
            value = min(1.0, self._level_source() * 14)
        elif self._mode == "speaking":
            value = 0.35 + 0.45 * abs(math.sin(self._t * 1.7) * math.sin(self._t * 0.6 + 1))
        elif self._mode == "thinking":
            value = 0.15 + 0.1 * math.sin(self._t * 2)
        else:
            value = 0.04
        self._history.append(value)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        w, h = self.width(), self.height()
        slot = w / BARS
        bar_w = max(2.0, slot * 0.55)
        color = QColor(styles.AMBER if self._mode == "thinking" else styles.CYAN)
        center = (BARS - 1) / 2
        for i in range(BARS):
            # Newest value in the middle, older values spreading outwards (symmetric).
            distance = abs(i - center) / center
            value = self._history[BARS - 1 - int(distance * (BARS - 1))]
            bh = max(2.0, value * (h - 6))
            color.setAlphaF(0.35 + 0.65 * value)
            p.setBrush(color)
            p.drawRoundedRect(QRectF(i * slot + (slot - bar_w) / 2, (h - bh) / 2, bar_w, bh), 1.5, 1.5)
        p.end()
