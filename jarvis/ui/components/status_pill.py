"""Small status indicator: coloured dot + label."""

from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from jarvis.ui import styles


class StatusPill(QFrame):
    def __init__(self, text: str = "", color: str = styles.TEXT_DIM, parent=None):
        super().__init__(parent)
        self.setObjectName("Pill")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 12, 4)
        layout.setSpacing(7)
        self.dot = QLabel("●")
        self.label = QLabel()
        layout.addWidget(self.dot)
        layout.addWidget(self.label)
        self.set_status(text, color)

    def set_status(self, text: str, color: str) -> None:
        self.label.setText(text)
        self.dot.setStyleSheet(f"color: {color}; font-size: 9pt;")
        self.label.setStyleSheet(f"color: {color}; font-size: 8.5pt; letter-spacing: 1.5px;")
        self.setStyleSheet(
            f"#Pill {{ background: {styles.PANEL}; border: 1px solid {color}; border-radius: 12px; }}"
        )
