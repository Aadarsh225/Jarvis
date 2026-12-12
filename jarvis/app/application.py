"""Application wiring and the UI-facing controller.

``build_services`` assembles the security layer, AI engine and voice
components. ``JarvisController`` connects them to the UI and runs slow work
(AI, speech, actions) on background threads.

The controller is the *trusted* layer. It is the only place that grants a
confirmation: from the Confirm button (UI_DIALOG) or from the user speaking
the exact confirmation phrase (VOICE_VERIFIED). The AI's output never reaches
these paths.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from PySide6.QtCore import QObject, Signal

from jarvis.ai.factory import create_provider
from jarvis.ai.tool_schema import build_tool_definitions
from jarvis.ai.conversation import ConversationEngine, EngineReply
from jarvis.ai.provider import AIProvider
from jarvis.app.config import (
    DATA_DIR, AISettings, SecurityPolicyConfig, VoiceSettings, load_dotenv, load_security_policy,
)
from jarvis.audit.audit_logger import AuditLogger
from jarvis.security.action_validator import ActionValidator
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.security.confirmation_manager import (
    ConfirmationError, ConfirmationManager, PendingConfirmation, TrustedChannel,
)
from jarvis.security.filesystem_policy import FilesystemPolicy
from jarvis.security.permission_manager import PermissionManager
from jarvis.tools.executor import ToolExecutionError, ToolExecutor, run_confirmed
from jarvis.tools.registry import Tools, register_default_tools
from jarvis.voice.local_commands import match_window_command
from jarvis.voice.listener import FOLLOW_UP_WINDOW_S, ListenerStatus, ListenMode, VoiceListener
from jarvis.voice.microphone import Microphone, MicState
from jarvis.voice.speech_to_text import SpeechToText
from jarvis.voice.text_to_speech import TextToSpeech
from jarvis.voice.wake_word import CONFIRMATION_PHRASES, _canonical, is_power_cancel, match_confirmation

AUDIT_LOG = DATA_DIR / "audit.log"
VOICE_CONFIRM_WINDOW_S = 30.0
# Spoken confirmations are refused while JARVIS talks, for this long afterwards,
# and if JARVIS itself said the phrase recently, so it can't confirm by hearing itself.
VOICE_CONFIRM_COOLDOWN_S = 1.5
SELF_SPEECH_MEMORY_S = 180.0


@dataclass
class Services:
    audit: AuditLogger
    policy: SecurityPolicyConfig
    allowlist: ApplicationAllowlist
    filesystem: FilesystemPolicy
    permissions: PermissionManager
    validator: ActionValidator
    confirmations: ConfirmationManager
    executor: ToolExecutor
    provider: AIProvider
    engine: ConversationEngine
    ai_settings: AISettings
    voice_settings: VoiceSettings
    stt: SpeechToText
    tts: TextToSpeech
    tools: Tools


def build_services(
    provider: AIProvider | None = None, audit: AuditLogger | None = None, db_path=None
) -> Services:
    load_dotenv()
    audit = audit or AuditLogger(AUDIT_LOG)
    policy = load_security_policy()
    allowlist = ApplicationAllowlist(policy.applications)
    for app_id, reason in allowlist.rejected.items():
        audit.record("allowlist_entry_rejected", app=app_id, reason=reason)
    filesystem = FilesystemPolicy.from_config(policy)
    permissions = PermissionManager()
    validator = ActionValidator(permissions, allowlist, audit)
    confirmations = ConfirmationManager(audit=audit)
    executor = ToolExecutor(audit)
    tools = register_default_tools(
        executor, allowlist, audit, **({"db_path": db_path} if db_path else {}), search_url=policy.search_url
    )
    ai_settings = AISettings.from_env()
    voice_settings = VoiceSettings.from_env()
    provider = provider or create_provider(ai_settings)
    engine = ConversationEngine(
        provider, validator, executor, confirmations.request, build_tool_definitions(), audit,
        memories_provider=tools.memory.prompt_facts,
    )
    audit.record("app_started", provider=ai_settings.provider, model=ai_settings.model)
    return Services(
        audit, policy, allowlist, filesystem, permissions, validator, confirmations, executor,
        provider, engine, ai_settings, voice_settings,
        SpeechToText(voice_settings.stt_model),
        TextToSpeech(voice_settings.tts_voice, voice_settings.tts_engine),
        tools,
    )


def _capture(fn: Callable[[], Any]) -> Any:
    try:
        return fn()
    except Exception as exc:  # delivered to the callback, never raised in a thread
        return exc


class JarvisController(QObject):
    message_added = Signal(str, str)  # role: "user" | "jarvis" | "system", text
    window_requested = Signal(str)  # "show" | "hide" (voice or typed command)
    activity_changed = Signal(str)  # idle | listening | wake | thinking | speaking
    mic_changed = Signal(bool)
    voice_status_changed = Signal(str)
    confirmation_requested = Signal(object)  # PendingConfirmation
    confirmation_closed = Signal(str)  # confirmation id
    _deliver = Signal(object, object)
    _voice_command = Signal(str)

    def __init__(self, services: Services, synchronous: bool = False, microphone: Microphone | None = None):
        super().__init__()
        self.services = services
        self.synchronous = synchronous
        self.busy = False
        self.speaking = False
        self.voice_output = True
        self._stopped = False
        self.follow_up = True  # listen for a follow-up after a spoken reply (always-listening mode)
        self._follow_up_pending = False
        self._last_source = "typed"
        self._speak_count = 0
        self._last_speech_end = float("-inf")
        self._recent_speech: deque[tuple[float, str]] = deque(maxlen=50)
        self.voice_confirm_cooldown_s = VOICE_CONFIRM_COOLDOWN_S
        self._clock = time.monotonic
        self._deliver.connect(lambda callback, result: callback(result))
        self._voice_command.connect(lambda text: self.submit_text(text, source="voice"))

        self.microphone = microphone or Microphone(audit=services.audit)
        self.microphone.on_state_change = lambda state: self.mic_changed.emit(state == MicState.ON)
        self.listener = VoiceListener(
            self.microphone,
            services.stt,
            services.voice_settings.wake_phrases,
            on_command=self._voice_command.emit,
            on_status=lambda status: self._on_listener_status(status),
        )
        self._stt_preloading = False

    # -- background work ---------------------------------------------------

    def _run(self, fn: Callable[[], Any], done: Callable[[Any], None]) -> None:
        if self.synchronous:
            done(_capture(fn))
            return
        threading.Thread(
            target=lambda: self._deliver.emit(done, _capture(fn)), daemon=True, name="jarvis-task"
        ).start()

    # -- conversation ----------------------------------------------------------

    def submit_text(self, text: str, source: str = "typed") -> None:
        text = (text or "").strip()
        if not text:
            return
        if source == "voice" and self._handle_voice_confirmation(text):
            return
        window_command = match_window_command(text)
        if window_command:
            self._handle_window_command(window_command, text, source)
            return
        if self.busy:
            self.message_added.emit("system", "Still working on your previous request...")
            return
        self.message_added.emit("user", text)
        self._last_source = source
        self.busy = True
        self.activity_changed.emit("thinking")
        self._run(lambda: self.services.engine.handle(text), self._on_reply)

    def _handle_window_command(self, command: str, text: str, source: str) -> None:
        """Show/hide JARVIS's own window. Handled locally, never sent to the AI."""
        self.message_added.emit("user", text)
        self.window_requested.emit(command)
        reply = "Here I am." if command == "show" else "Going to the background. Just say Jarvis when you need me."
        self.message_added.emit("jarvis", reply)
        self.services.audit.record("window_command", command=command, source=source)
        self._last_source = source
        self._follow_up_pending = False
        self.speak(reply)

    def _on_reply(self, reply: EngineReply | Exception) -> None:
        self.busy = False
        self.activity_changed.emit(self._idle_activity())
        if isinstance(reply, Exception):
            self.message_added.emit("system", "Something went wrong handling that request.")
            self.services.audit.record("controller_error", error=type(reply).__name__)
            return
        self.message_added.emit("jarvis", reply.text)
        for pending in reply.pending:
            self.confirmation_requested.emit(pending)
        if reply.pending and self.listener.running:
            self.listener.expect_reply(VOICE_CONFIRM_WINDOW_S)
        # Conversation: after answering a spoken request, listen briefly for a
        # follow-up without the wake word (only in always-listening mode).
        self._follow_up_pending = self.follow_up and self._last_source == "voice"
        self.speak(reply.text)
        if not self.speaking:
            self._open_follow_up()

    def _open_follow_up(self) -> None:
        if not self._follow_up_pending:
            return
        self._follow_up_pending = False
        if self.listener.running and self.listener.mode == ListenMode.WAKE_WORD:
            self.listener.expect_reply(FOLLOW_UP_WINDOW_S)
            self.voice_status_changed.emit("Go ahead, I'm still listening...")

    def reset_conversation(self) -> None:
        self.services.engine.reset()
        self.message_added.emit("system", "Started a new conversation.")

    # -- confirmations (trusted paths only) ------------------------------------

    def confirm_from_dialog(self, confirmation_id: str) -> None:
        """Called by the confirmation dialog's Confirm button."""
        self._confirm(confirmation_id, TrustedChannel.UI_DIALOG)

    def cancel_confirmation(self, confirmation_id: str) -> None:
        if self.services.confirmations.cancel(confirmation_id):
            self.message_added.emit("system", "Cancelled. Nothing was done.")
        self.confirmation_closed.emit(confirmation_id)

    def _handle_voice_confirmation(self, text: str) -> bool:
        if self.services.tools.power.scheduled is not None and is_power_cancel(text):
            self.message_added.emit("user", text)
            self.cancel_power()
            return True
        for pending in self.services.confirmations.pending():
            verdict = match_confirmation(text, pending.action)
            if verdict == "confirm":
                self.message_added.emit("user", text)
                blocked = self._voice_confirmation_blocked(pending.action)
                if blocked:
                    self.services.audit.record("voice_confirmation_refused", action=pending.action, reason=blocked)
                    self.message_added.emit(
                        "system", f"Spoken confirmation ignored ({blocked}). Use the on-screen button or say it again."
                    )
                    return True
                self._confirm(pending.confirmation_id, TrustedChannel.VOICE_VERIFIED)
                return True
            if verdict == "cancel":
                self.message_added.emit("user", text)
                self.cancel_confirmation(pending.confirmation_id)
                return True
        return False

    def _voice_confirmation_blocked(self, action: str) -> str | None:
        """Reason a spoken confirmation must be refused, or None."""
        now = self._clock()
        if self._speak_count > 0:
            return "I was still speaking"
        if now - self._last_speech_end < self.voice_confirm_cooldown_s:
            return "I had only just finished speaking"
        phrases = [_canonical(p) for p in CONFIRMATION_PHRASES.get(action, ())]
        for spoken_at, spoken in self._recent_speech:
            if now - spoken_at <= SELF_SPEECH_MEMORY_S and any(p in spoken for p in phrases):
                return "I said that phrase myself a moment ago"
        return None

    def _confirm(self, confirmation_id: str, channel: TrustedChannel) -> None:
        s = self.services
        self.confirmation_closed.emit(confirmation_id)

        def done(result: Any) -> None:
            if isinstance(result, (ConfirmationError, ToolExecutionError)):
                self.message_added.emit("system", f"Not done: {result}")
            elif isinstance(result, Exception):
                self.message_added.emit("system", "That action failed unexpectedly.")
            else:
                self.message_added.emit("jarvis", str(result))
                self.speak(str(result))
                if self.services.tools.power.scheduled is not None and self.listener.running:
                    self.listener.expect_reply(self.services.tools.power.delay_s)

        self._run(lambda: run_confirmed(s.confirmations, s.validator, s.executor, confirmation_id, channel), done)

    # -- speech output -----------------------------------------------------------

    def speak(self, text: str) -> None:
        if not self.voice_output or not text:
            return
        self._speak_count += 1
        self._recent_speech.append((self._clock(), _canonical(text)))
        self.speaking = True
        self.listener.suspend()
        self.activity_changed.emit("speaking")

        def finished(_: Any) -> None:
            # Several utterances can overlap (reply + reminder): resume the mic only
            # when the last one has finished.
            self._speak_count = max(0, self._speak_count - 1)
            if self._speak_count == 0:
                self.speaking = False
                self._last_speech_end = self._clock()
                self.listener.resume()
                self._open_follow_up()
            self.activity_changed.emit(self._idle_activity())

        def speak_and_report() -> None:
            try:
                self.services.tts.speak(text)
            except Exception as exc:
                self.services.audit.record("speech_failed", error=type(exc).__name__)
                raise
            if getattr(self.services.tts, "last_error", None):
                self.services.audit.record(
                    "speech_fallback", used=getattr(self.services.tts, "last_engine_used", None),
                    error=self.services.tts.last_error,
                )

        self._run(speak_and_report, finished)

    def cancel_power(self) -> None:
        """Cancel a scheduled shutdown/restart (banner button or spoken 'cancel')."""

        def done(result: Any) -> None:
            if isinstance(result, Exception):
                self.message_added.emit("system", f"Cancel failed: {result}")
            else:
                self.message_added.emit("jarvis", str(result))
                self.speak(str(result))

        self._run(self.services.tools.power.cancel_shutdown, done)

    def stop_speaking(self) -> None:
        self.services.tts.stop()

    # -- microphone ----------------------------------------------------------------

    def _idle_activity(self) -> str:
        if self.busy:
            return "thinking"
        if self.listener.running:
            return "wake" if self.listener.mode == ListenMode.WAKE_WORD else "listening"
        return "idle"

    def _preload_speech_model(self) -> None:
        if self.services.stt.loaded or self._stt_preloading:
            return
        self._stt_preloading = True
        self.voice_status_changed.emit("Loading speech model...")

        def done(result: Any) -> None:
            self._stt_preloading = False
            self.voice_status_changed.emit(
                "Speech model failed to load" if isinstance(result, Exception) else "Speech model ready"
            )

        self._run(self.services.stt.load, done)

    def push_to_talk(self) -> None:
        """Mic button: start listening for one utterance, or stop if already listening."""
        if self.listener.running:
            self.stop_listening()
            return
        self.stop_speaking()
        self._preload_speech_model()
        self._start_listener(ListenMode.PUSH_TO_TALK)

    def set_wake_word_mode(self, enabled: bool) -> None:
        if enabled:
            self._preload_speech_model()
            self._start_listener(ListenMode.WAKE_WORD)
        elif self.listener.running and self.listener.mode == ListenMode.WAKE_WORD:
            self.stop_listening()

    def _start_listener(self, mode: ListenMode) -> None:
        try:
            self.listener.start(mode)
        except Exception as exc:
            self.message_added.emit("system", "I couldn't open the microphone. You can type instead.")
            self.services.audit.record("microphone_error", error=type(exc).__name__)
            self.activity_changed.emit("idle")
            return
        self.activity_changed.emit(self._idle_activity())

    def set_microphone(self, name: str | None) -> None:
        """Switch microphone; restarts listening on the new one if it was on."""
        mode = self.listener.mode if self.listener.running else None
        if mode is not None:
            self.listener.stop()
        self.microphone.set_device(name)
        self.services.audit.record("microphone_changed")
        if mode is not None:
            self._start_listener(mode)

    def stop_listening(self) -> None:
        self.listener.stop()
        self.activity_changed.emit(self._idle_activity())

    def _on_listener_status(self, status: ListenerStatus) -> None:
        labels = {
            ListenerStatus.LISTENING: "Listening...",
            ListenerStatus.WAITING_FOR_WAKE_WORD: f'Say "{self.services.voice_settings.wake_phrases[0].title()}"',
            ListenerStatus.AWAITING_COMMAND: "Yes? I'm listening.",
            ListenerStatus.PROCESSING: "Recognising speech...",
            ListenerStatus.NO_SPEECH: "I didn't hear anything.",
            ListenerStatus.ERROR: "Speech recognition failed. You can type instead.",
            ListenerStatus.IDLE: "",
        }
        self.voice_status_changed.emit(labels.get(status, ""))
        if status == ListenerStatus.IDLE:
            # The listener may stop on its own (push-to-talk finished); refresh activity.
            self._deliver.emit(lambda _: self.activity_changed.emit(self._idle_activity()), None)

    # -- reminders -------------------------------------------------------------------

    reminder_due = Signal(str)

    def check_reminders(self) -> None:
        """Called periodically from the UI thread."""
        for reminder in self.services.tools.reminders.pop_due():
            prefix = f"Missed reminder (was due {reminder.due_text()})" if reminder.missed else "Reminder"
            text = f"⏰ {prefix}: {reminder.message}"
            self.message_added.emit("jarvis", text)
            self.reminder_due.emit(reminder.message)
            self.speak(f"{prefix}: {reminder.message}")

    # -- shutdown ---------------------------------------------------------------------

    def shutdown(self) -> None:
        if self._stopped:
            return
        self._stopped = True
        self.listener.stop()
        self.stop_speaking()
        self.services.confirmations.cancel_all()
        self.services.audit.record("app_stopped")

    # -- read-only info for the UI ---------------------------------------------------

    def permission_summary(self) -> str:
        s = self.services
        apps = len(s.allowlist.entries())
        folders = len(s.filesystem.allowed_roots())
        return f"{apps} apps approved, {folders} folders shared"

    def pending_confirmations(self) -> list[PendingConfirmation]:
        return self.services.confirmations.pending()
