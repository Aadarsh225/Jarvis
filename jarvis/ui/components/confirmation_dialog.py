"""Confirmation dialog for sensitive actions.

Cancel is the default button, so pressing Enter or Esc never confirms. The
dialog closes itself when the confirmation expires.
"""

from __future__ import annotations

import time

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from jarvis.security.confirmation_manager import PendingConfirmation
from jarvis.ui import styles
from jarvis.voice.wake_word import CONFIRMATION_PHRASES

_TITLES = {
    "shutdown_computer": "Shut down the computer?",
    "restart_computer": "Restart the computer?",
    "sleep_computer": "Put the computer to sleep?",
    "remember": "Save to memory?",
}


class ConfirmationDialog(QDialog):
    confirmed = Signal(str)
    cancelled = Signal(str)

    def __init__(self, pending: PendingConfirmation, parent=None, clock=time.monotonic):
        super().__init__(parent)
        self.pending = pending
        self._clock = clock
        self._resolved = False
        self.setWindowTitle("JARVIS - Confirmation required")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        title = QLabel(_TITLES.get(pending.action, "Confirm this action?"))
        title.setStyleSheet(f"color: {styles.AMBER}; font-size: 14pt; font-weight: 600;")
        summary = QLabel()
        summary.setTextFormat(Qt.TextFormat.PlainText)
        summary.setText(pending.summary)
        summary.setWordWrap(True)
        phrases = CONFIRMATION_PHRASES.get(pending.action)
        voice_hint = QLabel(
            f'Or say "{phrases[0]}" (wake-word mode), or "cancel".' if phrases else ""
        )
        voice_hint.setStyleSheet(f"color: {styles.TEXT_DIM};")
        self.countdown = QLabel()
        self.countdown.setStyleSheet(f"color: {styles.TEXT_DIM}; font-family: {styles.MONO_FAMILY};")

        self.cancel_button = QPushButton("Cancel")
        self.confirm_button = QPushButton("Confirm")
        danger = pending.action in ("shutdown_computer", "restart_computer", "sleep_computer")
        self.confirm_button.setObjectName("Danger" if danger else "Primary")
        self.cancel_button.setDefault(True)
        self.cancel_button.setAutoDefault(True)
        self.confirm_button.setAutoDefault(False)
        self.cancel_button.clicked.connect(self._cancel)
        self.confirm_button.clicked.connect(self._confirm)

        buttons = QHBoxLayout()
        buttons.addWidget(self.countdown)
        buttons.addStretch(1)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.confirm_button)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(12)
        layout.addWidget(title)
        layout.addWidget(summary)
        layout.addWidget(voice_hint)
        layout.addLayout(buttons)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._update_countdown)
        self._timer.start(250)
        self._update_countdown()
        self.cancel_button.setFocus()

    def _remaining(self) -> float:
        return max(0.0, self.pending.expires_at - self._clock())

    def _update_countdown(self) -> None:
        remaining = self._remaining()
        self.countdown.setText(f"expires in {int(remaining)}s")
        if remaining <= 0:
            self._cancel()

    def _confirm(self) -> None:
        if self._resolved:
            return
        self._resolved = True
        self._timer.stop()
        self.confirmed.emit(self.pending.confirmation_id)
        self.accept()

    def _cancel(self) -> None:
        if self._resolved:
            return
        self._resolved = True
        self._timer.stop()
        self.cancelled.emit(self.pending.confirmation_id)
        self.reject()

    def close_externally(self) -> None:
        """Closed because the confirmation was resolved elsewhere (e.g. by voice)."""
        self._resolved = True
        self._timer.stop()
        self.reject()

    def reject(self) -> None:
        # Esc / window close button count as Cancel.
        if not self._resolved:
            self._cancel()
            return
        super().reject()
