"""Settings panel: voice, permissions, approved applications, privacy."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QTabWidget, QVBoxLayout, QWidget,
)

from jarvis.app.application import AUDIT_LOG, JarvisController
from jarvis.app.autostart import Autostart, AutostartError
from jarvis.app.config import LOCAL_POLICY
from jarvis.app.preferences import Preferences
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
    def __init__(
        self,
        controller: JarvisController,
        parent=None,
        preferences: Preferences | None = None,
        autostart: Autostart | None = None,
    ):
        super().__init__(parent)
        self.controller = controller
        self.preferences = preferences or Preferences()
        self.autostart = autostart
        self.setWindowTitle("JARVIS - Settings")
        self.setMinimumSize(680, 560)
        self.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)

        tabs = QTabWidget()
        tabs.addTab(self._general_tab(), "General")
        tabs.addTab(self._permissions_tab(), "Permissions")
        tabs.addTab(self._memory_tab(), "Memory")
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

        self.follow_up = QCheckBox("Conversation mode: after I answer, listen ~8 s for a follow-up without \"Jarvis\"")
        self.follow_up.setChecked(self.preferences.follow_up)
        self.follow_up.toggled.connect(self._set_follow_up)
        layout.addWidget(self.follow_up)

        self.start_with_windows = QCheckBox("Start JARVIS automatically when I sign in to Windows")
        self.start_with_windows.setToolTip(
            "Adds a JARVIS shortcut to your personal Startup folder. JARVIS then starts in the tray. "
            "No administrator rights or registry changes."
        )
        self.start_with_windows.setEnabled(self.autostart is not None)
        self.start_with_windows.setChecked(bool(self.autostart and self.autostart.is_enabled()))
        self.start_with_windows.toggled.connect(self._set_autostart)
        layout.addWidget(self.start_with_windows)

        mic_row = QHBoxLayout()
        mic_row.addWidget(QLabel("Microphone:"))
        self.microphone = QComboBox()
        self.microphone.setMinimumWidth(360)
        self._fill_microphones()
        self.microphone.currentIndexChanged.connect(self._set_microphone)
        mic_row.addWidget(self.microphone, 1)
        layout.addLayout(mic_row)

        speaker_row = QHBoxLayout()
        speaker_row.addWidget(QLabel("Speaker:"))
        self.speaker = QComboBox()
        self.speaker.setMinimumWidth(360)
        self._fill_speakers()
        self.speaker.currentIndexChanged.connect(self._set_speaker)
        speaker_row.addWidget(self.speaker, 1)
        test = QPushButton("Test")
        test.clicked.connect(lambda: self.controller.speak("This is how I sound on this speaker."))
        speaker_row.addWidget(test)
        layout.addLayout(speaker_row)
        layout.addSpacing(8)
        for line in (
            f"AI: {s.ai_settings.provider_label}, model {s.ai_settings.model}  (effort: {s.ai_settings.effort})",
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

    def _fill_microphones(self) -> None:
        from jarvis.voice.microphone import default_input_name, list_input_devices

        try:
            names = list_input_devices()
            default = default_input_name()
        except Exception:
            names, default = [], "unknown"
        self.microphone.addItem(f"Windows default ({default})", "")
        for name in names:
            self.microphone.addItem(name, name)
        current = self.preferences.microphone
        if current and self.microphone.findData(current) < 0:
            self.microphone.addItem(f"{current} (not connected)", current)
        self.microphone.setCurrentIndex(max(0, self.microphone.findData(current)))

    def _fill_speakers(self) -> None:
        from jarvis.voice.text_to_speech import default_output_name, list_output_devices

        try:
            names = list_output_devices()
            default = default_output_name()
        except Exception:
            names, default = [], "unknown"
        self.speaker.addItem(f"Windows default ({default})", "")
        for name in names:
            self.speaker.addItem(name, name)
        current = self.preferences.speaker
        if current and self.speaker.findData(current) < 0:
            self.speaker.addItem(f"{current} (not connected)", current)
        self.speaker.setCurrentIndex(max(0, self.speaker.findData(current)))

    def _set_speaker(self, _index: int) -> None:
        name = self.speaker.currentData() or ""
        self.preferences.update(speaker=name)
        self.controller.services.tts.output_device = name or None

    def _set_microphone(self, _index: int) -> None:
        name = self.microphone.currentData() or ""
        self.preferences.update(microphone=name)
        self.controller.set_microphone(name or None)

    def _set_follow_up(self, on: bool) -> None:
        self.controller.follow_up = on
        self.preferences.update(follow_up=on)

    def _set_autostart(self, on: bool) -> None:
        if self.autostart is None:
            return
        try:
            self.autostart.set_enabled(on)
        except AutostartError as exc:
            QMessageBox.warning(self, "JARVIS", str(exc))
            self.start_with_windows.blockSignals(True)
            self.start_with_windows.setChecked(self.autostart.is_enabled())
            self.start_with_windows.blockSignals(False)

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

    def _memory_tab(self) -> QWidget:
        memory = self.controller.services.tools.memory
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.addWidget(_note(
            "Facts you approved for JARVIS to remember. They are stored only on this PC "
            f"and sent to {self.controller.services.ai_settings.provider_label} as context. "
            "Conversation history is never saved to disk."
        ))
        self.use_memory = QCheckBox("Use saved memories in conversations")
        self.use_memory.setChecked(memory.use_in_conversations)
        self.use_memory.toggled.connect(lambda on: setattr(memory, "use_in_conversations", on))
        layout.addWidget(self.use_memory)
        self.memory_list = QListWidget()
        self.memory_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        layout.addWidget(self.memory_list, 1)
        self.delete_selected = QPushButton("Delete selected")
        self.delete_selected.clicked.connect(self._delete_selected_memories)
        self.delete_all = QPushButton("Delete all memories")
        self.delete_all.setObjectName("Danger")
        self.delete_all.clicked.connect(self._delete_all_memories)
        row = QHBoxLayout()
        row.addWidget(self.delete_selected)
        row.addStretch(1)
        row.addWidget(self.delete_all)
        layout.addLayout(row)
        self._reload_memories()
        return page

    def _reload_memories(self) -> None:
        self.memory_list.clear()
        facts = self.controller.services.tools.memory.list()
        for fact in facts:
            item = QListWidgetItem(fact.text)
            item.setData(Qt.ItemDataRole.UserRole, fact.fact_id)
            self.memory_list.addItem(item)
        if not facts:
            empty = QListWidgetItem("No memories saved. Say \"remember that ...\" to add one.")
            empty.setFlags(Qt.ItemFlag.NoItemFlags)
            self.memory_list.addItem(empty)
        self.delete_selected.setEnabled(bool(facts))
        self.delete_all.setEnabled(bool(facts))

    def _delete_selected_memories(self) -> None:
        memory = self.controller.services.tools.memory
        for item in self.memory_list.selectedItems():
            fact_id = item.data(Qt.ItemDataRole.UserRole)
            if fact_id is not None:
                memory.delete(fact_id)
        self._reload_memories()

    def _delete_all_memories(self, _checked: bool = False, ask=None) -> None:
        ask = ask or (lambda: QMessageBox.question(
            self, "Delete all memories",
            "Permanently delete everything JARVIS remembers? This can't be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) == QMessageBox.StandardButton.Yes)
        if ask():
            self.controller.services.tools.memory.clear()
            self._reload_memories()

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
        ai = self.controller.services.ai_settings
        page = QWidget()
        layout = QVBoxLayout(page)
        for line in (
            "• The microphone is only on while the red MIC LIVE indicator shows.",
            "• Speech is recognised offline; audio is never saved or uploaded.",
            f"• What you type or say is sent to {ai.provider_label} to answer. No files are ever attached.",
            *(
                ["• On Gemini's free tier, Google may use what you send to improve its products. "
                 "Don't share office or personal details."]
                if ai.provider == "gemini" else []
            ),
            "• With the natural voice, JARVIS's reply text is sent to Microsoft's speech service.",
            "• JARVIS cannot access databases, browse files or run commands.",
            f"• Security decisions are logged to {AUDIT_LOG} (secrets are redacted).",
        ):
            layout.addWidget(_note(line))
        layout.addStretch(1)
        return page
