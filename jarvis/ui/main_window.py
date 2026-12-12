"""JARVIS main window."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QAction, QColor, QIcon, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit, QMainWindow, QMenu, QPushButton,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

from jarvis.app.application import JarvisController
from jarvis.app.autostart import Autostart
from jarvis.app.preferences import Preferences
from jarvis.security.confirmation_manager import PendingConfirmation
from jarvis.ui import styles
from jarvis.ui.components.chat_view import ChatView
from jarvis.ui.components.confirmation_dialog import ConfirmationDialog
from jarvis.ui.components.reactor import ReactorWidget
from jarvis.ui.components.status_pill import StatusPill
from jarvis.ui.components.waveform import WaveformWidget
from jarvis.ui.settings_dialog import SettingsDialog

ACTIVITY_LABELS = {
    "idle": "STANDING BY",
    "wake": "AWAITING WAKE WORD",
    "listening": "LISTENING",
    "thinking": "PROCESSING",
    "speaking": "SPEAKING",
}


def tray_icon_image(live: bool) -> QIcon:
    """A small arc-reactor dot: red while the microphone is on, cyan otherwise."""
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    color = QColor(styles.RED if live else styles.CYAN)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(10, 16, 24))
    painter.drawEllipse(2, 2, 60, 60)
    painter.setBrush(color)
    painter.drawEllipse(14, 14, 36, 36)
    painter.setBrush(QColor(255, 255, 255, 200))
    painter.drawEllipse(26, 26, 12, 12)
    painter.end()
    return QIcon(pixmap)


def _force_to_front(window) -> None:
    """Windows won't let a background app take focus, so briefly make it topmost.

    Only JARVIS's own window is touched, at the user's request ("open your interface").
    """
    import sys

    if sys.platform != "win32":
        return
    try:
        import ctypes

        user32 = ctypes.windll.user32
        hwnd = int(window.winId())
        flags = 0x0001 | 0x0002 | 0x0040  # SWP_NOSIZE | SWP_NOMOVE | SWP_SHOWWINDOW
        user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, flags)  # HWND_TOPMOST
        user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, flags)  # HWND_NOTOPMOST: back to normal stacking
        user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


def _panel() -> QFrame:
    frame = QFrame()
    frame.setObjectName("Panel")
    return frame


class MainWindow(QMainWindow):
    def __init__(
        self,
        controller: JarvisController,
        preferences: Preferences | None = None,
        autostart: Autostart | None = None,
    ):
        super().__init__()
        self.controller = controller
        self.preferences = preferences or Preferences()
        self.autostart = autostart
        self._quitting = False
        self._tray_hint_shown = False
        controller.follow_up = self.preferences.follow_up
        if self.preferences.microphone:
            controller.microphone.set_device(self.preferences.microphone)
        controller.services.tts.output_device = self.preferences.speaker or None
        self._silence_warned = False
        self._mic_reopened = False
        self._dialogs: dict[str, ConfirmationDialog] = {}
        self.setWindowTitle("J.A.R.V.I.S")
        self.resize(1180, 760)
        self.setMinimumSize(940, 620)
        self.setStyleSheet(styles.STYLESHEET)

        root = QWidget()
        outer = QVBoxLayout(root)
        outer.setContentsMargins(18, 14, 18, 18)
        outer.setSpacing(14)
        outer.addLayout(self._build_header())

        body = QHBoxLayout()
        body.setSpacing(14)
        body.addWidget(self._build_left_panel(), 4)
        body.addWidget(self._build_chat_panel(), 7)
        outer.addLayout(body, 1)
        self.setCentralWidget(root)

        c = controller
        c.message_added.connect(self.chat.add_message)
        c.activity_changed.connect(self._on_activity)
        c.mic_changed.connect(self._on_mic)
        c.voice_status_changed.connect(self.voice_status.setText)
        c.confirmation_requested.connect(self.show_confirmation)
        c.confirmation_closed.connect(self._close_confirmation)

        QShortcut(QKeySequence("Ctrl+M"), self, activated=c.push_to_talk)
        QShortcut(QKeySequence("Esc"), self, activated=c.stop_speaking)

        self._clock_timer = QTimer(self)
        self._clock_timer.timeout.connect(self._update_clock)
        self._clock_timer.start(1000)
        self._update_clock()
        self._reminder_timer = QTimer(self)
        self._reminder_timer.timeout.connect(c.check_reminders)
        self._reminder_timer.start(5000)
        c.reminder_due.connect(self._on_reminder)
        c.window_requested.connect(self._on_window_request)
        self.tray = self._build_tray()
        self.setWindowIcon(tray_icon_image(False))
        self._on_mic(False)
        self._on_activity("idle")
        self._refresh_status()
        self._greet()
        if self.preferences.always_listen:
            QTimer.singleShot(0, lambda: self.wake_toggle.setChecked(True))

    # -- layout ---------------------------------------------------------------

    def _build_header(self) -> QHBoxLayout:
        title = QLabel("J.A.R.V.I.S")
        title.setObjectName("Title")
        subtitle = QLabel("Just A Rather Very Intelligent System")
        subtitle.setObjectName("Subtitle")
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(title)
        titles.addWidget(subtitle)

        self.mic_pill = StatusPill()
        self.ai_pill = StatusPill()
        self.security_pill = StatusPill()
        self.clock = QLabel()
        self.clock.setObjectName("Clock")
        self.clock.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        settings = QPushButton("⚙  Settings")
        settings.clicked.connect(self.open_settings)

        header = QHBoxLayout()
        header.addLayout(titles)
        header.addStretch(1)
        for widget in (self.mic_pill, self.ai_pill, self.security_pill):
            header.addWidget(widget)
        header.addSpacing(12)
        header.addWidget(self.clock)
        header.addSpacing(12)
        header.addWidget(settings)
        return header

    def _build_left_panel(self) -> QFrame:
        panel = _panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(18, 18, 18, 18)
        level = lambda: self.controller.microphone.level  # noqa: E731
        self.reactor = ReactorWidget(level)
        self.reactor.setToolTip("Click to stop speaking")
        self.reactor.clicked.connect(self.controller.stop_speaking)
        self.activity_label = QLabel()
        self.activity_label.setObjectName("ActivityLabel")
        self.activity_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.waveform = WaveformWidget(level)
        self.voice_status = QLabel()
        self.voice_status.setObjectName("VoiceStatus")
        self.voice_status.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.mic_button = QPushButton("🎙")
        self.mic_button.setObjectName("MicButton")
        self.mic_button.setToolTip("Push to talk (Ctrl+M)")
        self.mic_button.clicked.connect(self.controller.push_to_talk)
        self.wake_toggle = QCheckBox("Always listening")
        self.wake_toggle.setToolTip(
            f'Keep the microphone on and respond whenever you say '
            f'"{self.controller.services.voice_settings.wake_phrases[0].title()}". '
            "The red MIC LIVE light and tray icon show while the mic is on. Remembered across restarts."
        )
        self.wake_toggle.toggled.connect(self._set_always_listen)
        controls = QHBoxLayout()
        controls.addStretch(1)
        controls.addWidget(self.mic_button)
        controls.addSpacing(14)
        controls.addWidget(self.wake_toggle)
        controls.addStretch(1)

        layout.addWidget(self.reactor, 1)
        layout.addWidget(self.activity_label)
        layout.addWidget(self.waveform)
        layout.addWidget(self.voice_status)
        layout.addSpacing(6)
        layout.addLayout(controls)
        return panel

    def _build_chat_panel(self) -> QFrame:
        panel = _panel()
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(16, 16, 16, 16)
        self.power_banner = QFrame()
        self.power_banner.setStyleSheet(
            f"background: #3a0d14; border: 1px solid {styles.RED}; border-radius: 10px;"
        )
        banner_row = QHBoxLayout(self.power_banner)
        banner_row.setContentsMargins(14, 8, 8, 8)
        self.power_label = QLabel()
        self.power_label.setStyleSheet("color: #ffd6da; font-weight: 600; border: none;")
        self.power_cancel = QPushButton("Cancel")
        self.power_cancel.setObjectName("Danger")
        self.power_cancel.clicked.connect(self.controller.cancel_power)
        banner_row.addWidget(self.power_label, 1)
        banner_row.addWidget(self.power_cancel)
        self.power_banner.hide()
        layout.addWidget(self.power_banner)
        self._power_timer = QTimer(self)
        self._power_timer.timeout.connect(self._update_power_banner)
        self._power_timer.start(250)

        self.chat = ChatView()
        self.input = QLineEdit()
        self.input.setPlaceholderText("Type a message or command... (Enter to send)")
        self.input.setMaxLength(2000)
        self.input.returnPressed.connect(self.send_typed)
        send = QPushButton("Send")
        send.setObjectName("Primary")
        send.clicked.connect(self.send_typed)
        row = QHBoxLayout()
        row.addWidget(self.input, 1)
        row.addWidget(send)
        layout.addWidget(self.chat, 1)
        layout.addLayout(row)
        return panel

    def _build_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(tray_icon_image(False), self)
        menu = QMenu(self)
        show = QAction("Show JARVIS", menu)
        show.triggered.connect(self.show_from_tray)
        self.tray_listen = QAction("Always listening", menu, checkable=True)
        self.tray_listen.toggled.connect(self.wake_toggle.setChecked)
        quit_action = QAction("Quit JARVIS", menu)
        quit_action.triggered.connect(self.quit_app)
        menu.addAction(show)
        menu.addAction(self.tray_listen)
        menu.addSeparator()
        menu.addAction(quit_action)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.show_from_tray()
            if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick)
            else None
        )
        tray.setToolTip("JARVIS - mic off")
        tray.show()
        return tray

    def show_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        _force_to_front(self)

    def start_in_tray(self) -> None:
        """Started at sign-in: stay in the tray (or minimised if there is no tray)."""
        if self.tray is None:
            self.showMinimized()
            return
        listening = self.preferences.always_listen
        self.tray.showMessage(
            "JARVIS is ready",
            'Say "Hey Jarvis" to talk to me.' if listening else "Click the tray icon to open JARVIS.",
            QSystemTrayIcon.MessageIcon.Information,
            4000,
        )

    def allow_close(self) -> None:
        """Let the next close really close (used for Quit and Windows shutdown)."""
        self._quitting = True

    def quit_app(self) -> None:
        self._quitting = True
        self.close()
        QApplication.quit()

    def _set_always_listen(self, on: bool) -> None:
        self.controller.set_wake_word_mode(on)
        if self.preferences.always_listen != on:
            self.preferences.update(always_listen=on)
        if self.tray is not None and self.tray_listen.isChecked() != on:
            self.tray_listen.blockSignals(True)
            self.tray_listen.setChecked(on)
            self.tray_listen.blockSignals(False)

    def _on_window_request(self, command: str) -> None:
        """Voice: "Jarvis, open/close your interface". Hiding keeps JARVIS listening."""
        if command == "show":
            self.show_from_tray()
        elif self.tray is not None:
            self.hide()
        else:
            self.showMinimized()

    def _on_reminder(self, message: str) -> None:
        QApplication.alert(self)
        if self.tray is not None and not self.isVisible():
            self.tray.showMessage("JARVIS reminder", message, QSystemTrayIcon.MessageIcon.Information, 10000)

    # -- behaviour -----------------------------------------------------------------

    def _greet(self) -> None:
        if self.controller.services.provider.available:
            self.chat.add_message("jarvis", "Good day. All systems are online. How can I help?")
        else:
            self.chat.add_message("system", self.controller.services.provider.unavailable_reason)

    def send_typed(self) -> None:
        text = self.input.text()
        self.input.clear()
        self.controller.submit_text(text, source="typed")

    def _update_power_banner(self) -> None:
        power = self.controller.services.tools.power
        scheduled = power.scheduled
        if scheduled is None:
            self.power_banner.hide()
            return
        import time as _time

        remaining = max(0, int(scheduled.deadline - _time.monotonic()))
        verb = "Restarting" if scheduled.restart else "Shutting down"
        self.power_label.setText(f"⚠  {verb} in {remaining} s. Save your work, or cancel now.")
        self.power_banner.show()

    def _update_clock(self) -> None:
        now = datetime.now()
        self.clock.setText(f"{now:%H:%M:%S}\n{now:%a %d %b %Y}")
        self._check_silent_microphone()

    def _check_silent_microphone(self) -> None:
        mic = self.controller.microphone
        if mic.seems_silent and not self._mic_reopened:
            # First try a fresh device list (a headset may have (re)connected).
            self._mic_reopened = True
            try:
                mic.reopen()
            except Exception:
                pass
            return
        if mic.seems_silent and not self._silence_warned:
            self._silence_warned = True
            warning = (
                f'⚠ I can\'t hear anything from "{mic.device_name}". It is probably muted: check the '
                "mic-mute key on your keyboard and Windows Settings → System → Sound → Input. "
                "Or choose another microphone in ⚙ Settings → General."
            )
            self.voice_status.setText(warning)
            self.chat.add_message("system", warning)
            if self.tray is not None and not self.isVisible():
                self.tray.showMessage("JARVIS can't hear you", warning, QSystemTrayIcon.MessageIcon.Warning, 8000)
        elif not mic.seems_silent and mic.silent_seconds == 0.0:
            if self._silence_warned:
                self.voice_status.setText("Microphone is working again.")
            self._silence_warned = False
            self._mic_reopened = False

    def _refresh_status(self) -> None:
        if self.controller.services.provider.available:
            self.ai_pill.set_status("AI ONLINE", styles.GREEN)
        else:
            self.ai_pill.set_status("AI OFFLINE", styles.AMBER)
        self.security_pill.set_status("🛡 SECURE", styles.CYAN)
        self.security_pill.setToolTip(
            self.controller.permission_summary() + ". Database, shell, code and file access are blocked."
        )

    def _on_mic(self, live: bool) -> None:
        if live:
            self.mic_pill.set_status("MIC LIVE", styles.RED)
        else:
            self.mic_pill.set_status("MIC OFF", styles.TEXT_DIM)
        self.mic_button.setProperty("live", "true" if live else "false")
        self.mic_button.style().unpolish(self.mic_button)
        self.mic_button.style().polish(self.mic_button)
        if self.tray is not None:
            self.tray.setIcon(tray_icon_image(live))
            self.tray.setToolTip("JARVIS - MIC LIVE (listening)" if live else "JARVIS - mic off")
        self.setWindowIcon(tray_icon_image(live))
        if not live and self.wake_toggle.isChecked():
            self.wake_toggle.blockSignals(True)
            self.wake_toggle.setChecked(self.controller.listener.running)
            self.wake_toggle.blockSignals(False)

    def _on_activity(self, activity: str) -> None:
        self.reactor.set_state(activity)
        self.waveform.set_mode(activity)
        self.activity_label.setText(ACTIVITY_LABELS.get(activity, activity.upper()))

    def show_confirmation(self, pending: PendingConfirmation) -> None:
        if not self.isVisible() or self.isMinimized():
            self.show_from_tray()  # a confirmation must always be on screen
        dialog = ConfirmationDialog(pending, self)
        dialog.confirmed.connect(self.controller.confirm_from_dialog)
        dialog.cancelled.connect(self.controller.cancel_confirmation)
        dialog.finished.connect(lambda _: self._dialogs.pop(pending.confirmation_id, None))
        self._dialogs[pending.confirmation_id] = dialog
        dialog.open()  # window-modal, non-blocking

    def _close_confirmation(self, confirmation_id: str) -> None:
        dialog = self._dialogs.pop(confirmation_id, None)
        if dialog is not None:
            dialog.close_externally()

    def open_settings(self) -> None:
        SettingsDialog(self.controller, self, self.preferences, self.autostart).exec()
        self._refresh_status()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.tray is not None and not self._quitting:
            # Keep running in the tray; "Quit JARVIS" in the tray menu exits.
            event.ignore()
            self.hide()
            if not self._tray_hint_shown:
                self._tray_hint_shown = True
                self.tray.showMessage(
                    "JARVIS is still running",
                    "I'm in the tray. Right-click the icon and choose Quit JARVIS to exit.",
                    QSystemTrayIcon.MessageIcon.Information,
                    4000,
                )
            return
        self.controller.shutdown()
        if self.tray is not None:
            self.tray.hide()
        super().closeEvent(event)
