"""Scrolling chat transcript. Messages are rendered as plain text only, so
model output can never inject HTML, links or images into the UI."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from jarvis.ui import styles

_BUBBLE = {
    "user": (styles.PANEL_ALT, styles.CYAN_DIM, "YOU"),
    "jarvis": ("#071a26", styles.CYAN, "JARVIS"),
    "system": ("transparent", styles.BORDER, "SYSTEM"),
}


class MessageBubble(QFrame):
    def __init__(self, role: str, text: str, parent=None):
        super().__init__(parent)
        bg, border, label = _BUBBLE.get(role, _BUBBLE["system"])
        self.role = role
        self.setObjectName("Bubble")
        self.setStyleSheet(
            f"#Bubble {{ background: {bg}; border: 1px solid {border}; border-radius: 12px; }}"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 8, 14, 10)
        layout.setSpacing(3)
        header = QLabel(f"{label}  ·  {datetime.now():%H:%M}")
        header.setStyleSheet(f"color: {styles.TEXT_DIM}; font-size: 8pt; letter-spacing: 2px;")
        self.body = QLabel()
        self.body.setTextFormat(Qt.TextFormat.PlainText)
        self.body.setText(text)
        self.body.setWordWrap(True)
        self.body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        if role == "system":
            self.body.setStyleSheet(f"color: {styles.TEXT_DIM}; font-style: italic;")
        layout.addWidget(header)
        layout.addWidget(self.body)


class ChatView(QScrollArea):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        container = QWidget()
        container.setObjectName("ChatContainer")
        container.setStyleSheet("#ChatContainer { background: transparent; }")
        self._layout = QVBoxLayout(container)
        self._layout.setContentsMargins(6, 6, 10, 6)
        self._layout.setSpacing(10)
        self._layout.addStretch(1)
        self.setWidget(container)

    def add_message(self, role: str, text: str) -> MessageBubble:
        bubble = MessageBubble(role, text)
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        if role == "user":
            row.addStretch(1)
            row.addWidget(bubble, 6)
        else:
            row.addWidget(bubble, 6)
            row.addStretch(1)
        wrapper = QWidget()
        wrapper.setStyleSheet("background: transparent;")
        wrapper.setLayout(row)
        self._layout.addWidget(wrapper)
        QTimer.singleShot(30, self._scroll_to_bottom)
        return bubble

    def messages(self) -> list[tuple[str, str]]:
        return [(b.role, b.body.text()) for b in self.findChildren(MessageBubble)]

    def clear(self) -> None:
        while self._layout.count() > 1:
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _scroll_to_bottom(self) -> None:
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())
