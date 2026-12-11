"""Settings panel: voice, permissions, approved applications, privacy."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from jarvis.app.application import AUDIT_LOG, JarvisController
from jarvis.app.config import LOCAL_POLICY
from jarvis.security.permission_manager import FORBIDDEN, Permission
from jarvis.ui import styles

PERMISSION_LABELS = {
    Permission.TIME: "Tell the time and date",
    Permission.REMINDERS: "Set reminders",
    Permission.APP_LAUNCH: "Open approved applications",
    Permission.APP_CLOSE: "Close applications JARVIS opened",
    Permission.VOLUME: "Control system volume",
    Permission.LOCK_SCREEN: "Lock the screen",
    Permission.POWER: "Sleep / shut down / restart (always asks first)",
    Permission.WEB_SEARCH: "Open web searches in the browser",
    Permission.MEMORY_WRITE: "Propose facts to remember (always asks first)",
    Permission.FILE_READ: "Read files in folders you approve",
}

FORBIDDEN_LABELS = {
    Permission.SHELL_EXEC: "Run shell / terminal commands",
    Permission.CODE_EXEC: "Execute code",
    Permission.DATABASE_ACCESS: "Access databases (PostgreSQL, MongoDB, ...)",
    Permission.NETWORK_SCAN: "Scan the network or ports",
    Permission.ADMIN_ELEVATION: "Use administrator rights",
    Permission.SECURITY_SETTINGS: "Change security / antivirus / firewall settings",
    Permission.FILE_DELETE: "Delete files",
}


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    label.setStyleSheet(f"color: {styles.TEXT_DIM};")
    return label


class SettingsDialog(QDialog):
    def __init__(self, controller: JarvisController, parent=None):
        super().__init__(parent)
        self.controller = controller
        self.setWindowTitle("JARVIS - Settings")
        self.setMinimumSize(680, 560)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        tabs = QTabWidget()
        tabs.addTab(self._general_tab(), "General")
        tabs.addTab(self._permissions_tab(), "Permissions")
        tabs.addTab(self._apps_tab(), "Applications")
        tabs.addTab(self._privacy_tab(), "Privacy")

        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)

        layout = QVBoxLayout(self)
        layout.addWidget(tabs)
        layout.addLayout(bottom)

    def _general_tab(self) -> QWidget:
        s = self.controller.services
        page = QWidget()
        layout = QVBoxLayout(page)
        self.voice_output = QCheckBox("Speak replies aloud")
        self.voice_output.setChecked(self.controller.voice_output)
        self.voice_output.toggled.connect(lambda on: setattr(self.controller, "voice_output", on))
        layout.addWidget(self.voice_output)
        layout.addSpacing(8)
        for line in (
            f"AI model: {s.ai_settings.model}  (effort: {s.ai_settings.effort})",
            f"AI status: {'connected' if s.provider.available else 'not configured'}",
            f"Wake phrase: \"{s.voice_settings.wake_phrases[0]}\"",
            f"Speech recognition: offline Whisper ({s.voice_settings.stt_model})",
            f"Voice: {s.voice_settings.tts_voice} via {'edge-tts (online)' if s.voice_settings.tts_engine == 'edge' else 'Windows voices (offline)'}",
        ):
            layout.addWidget(QLabel(line))
        layout.addSpacing(8)
        layout.addWidget(_note("Change these in the .env file (see .env.example) and restart JARVIS."))
        new_chat = QPushButton("Start a new conversation")
        new_chat.clicked.connect(self.controller.reset_conversation)
        layout.addWidget(new_chat, alignment=Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
        return page

    def _permissions_tab(self) -> QWidget:
        pm = self.controller.services.permissions
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_note("Allowed capabilities (changes apply until JARVIS restarts):"))
        self.permission_boxes: dict[Permission, QCheckBox] = {}
        for permission, label in PERMISSION_LABELS.items():
            box = QCheckBox(label)
            box.setChecked(pm.is_enabled(permission))
            box.toggled.connect(lambda on, p=permission: pm.enable(p) if on else pm.disable(p))
            self.permission_boxes[permission] = box
            layout.addWidget(box)
        layout.addSpacing(10)
        layout.addWidget(_note("Permanently blocked - JARVIS can never do these:"))
        for permission in sorted(FORBIDDEN, key=lambda p: p.value):
            box = QCheckBox("🔒  " + FORBIDDEN_LABELS.get(permission, permission.value))
            box.setChecked(False)
            box.setEnabled(False)
            layout.addWidget(box)
        layout.addStretch(1)
        return page

    def _apps_tab(self) -> QWidget:
        allowlist = self.controller.services.allowlist
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_note("Approved applications:"))
        apps = QListWidget()
        for entry in allowlist.entries():
            aliases = f"  (also: {', '.join(entry.aliases)})" if entry.aliases else ""
            apps.addItem(f"{entry.name}{aliases}")
        layout.addWidget(apps)
        if allowlist.rejected:
            layout.addWidget(_note("Rejected entries (not launchable):"))
            rejected = QListWidget()
            for app_id, reason in allowlist.rejected.items():
                rejected.addItem(f"{app_id}: {reason}")
            layout.addWidget(rejected)
        layout.addWidget(_note(
            f"To approve more apps, add them to {LOCAL_POLICY.name} in the config folder "
            "(see README). Database tools, terminals and script interpreters are always refused."
        ))
        return page

    def _privacy_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        for line in (
            "• The microphone is only on while the red MIC LIVE indicator shows.",
            "• Speech is recognised offline; audio is never saved or uploaded.",
            "• What you type or say is sent to Claude to answer. No files are ever attached.",
            "• With the natural voice, JARVIS's reply text is sent to Microsoft's speech service.",
            "• JARVIS cannot access databases, browse files or run commands.",
            f"• Security decisions are logged to {AUDIT_LOG} (secrets are redacted).",
        ):
            layout.addWidget(_note(line))
        layout.addStretch(1)
        return page
