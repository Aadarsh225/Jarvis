"""Controller and UI tests (headless Qt, fake AI provider, no audio)."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from jarvis.ai.provider import AssistantTurn, ToolCall
from jarvis.app.application import JarvisController, build_services
from jarvis.app.security_checks import running_as_admin
from jarvis.audit.audit_logger import NullAuditLogger
from jarvis.security.confirmation_manager import ConfirmationManager
from jarvis.ui.components.chat_view import ChatView
from jarvis.ui.components.confirmation_dialog import ConfirmationDialog
from jarvis.ui.main_window import MainWindow


class ScriptedProvider:
    def __init__(self, turns):
        self.turns = list(turns)
        self.received = []

    available = True
    unavailable_reason = ""

    def create_turn(self, system, messages, tools):
        self.received.append(messages[-1])
        return self.turns.pop(0) if self.turns else AssistantTurn("OK.")

    user_message = staticmethod(lambda t: {"role": "user", "content": t})
    assistant_message = staticmethod(lambda turn: {"role": "assistant", "content": turn.text})
    tool_results_message = staticmethod(lambda r: {"role": "user", "content": r})


class SilentTTS:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)

    def stop(self):
        pass


class NoOpPowerBackend:
    def __init__(self):
        self.calls = []

    def lock(self):
        self.calls.append("lock")

    def sleep(self):
        self.calls.append("sleep")

    def schedule_shutdown(self, restart, delay_s, message):
        self.calls.append("restart" if restart else "shutdown")

    def abort_shutdown(self):
        self.calls.append("abort")
        return True


def shutdown_turns():
    return [AssistantTurn("", [ToolCall("t1", "shutdown_computer", {})]),
            AssistantTurn("Please confirm on screen.")]


@pytest.fixture
def make_controller(qapp):
    def factory(turns):
        services = build_services(provider=ScriptedProvider(turns), audit=NullAuditLogger(), db_path=":memory:")
        services.tts = SilentTTS()
        services.tools.power.backend = NoOpPowerBackend()  # never touch the real PC
        ran = []
        services.executor.register("shutdown_computer", lambda p: ran.append("shutdown") or "Shutting down.")
        controller = JarvisController(services, synchronous=True)
        controller.voice_confirm_cooldown_s = 0  # tests speak and confirm instantly
        events = {"messages": [], "confirmations": [], "closed": []}
        controller.message_added.connect(lambda role, text: events["messages"].append((role, text)))
        controller.confirmation_requested.connect(events["confirmations"].append)
        controller.confirmation_closed.connect(events["closed"].append)
        return controller, ran, events

    return factory


def test_typed_message_round_trip(make_controller):
    controller, _, events = make_controller([AssistantTurn("Hello, sir.")])
    controller.submit_text("hello")
    assert events["messages"] == [("user", "hello"), ("jarvis", "Hello, sir.")]
    assert controller.services.tts.spoken == ["Hello, sir."]


def test_shutdown_requires_dialog_confirmation(make_controller):
    controller, ran, events = make_controller(shutdown_turns())
    controller.submit_text("shut down the pc")
    assert ran == [] and len(events["confirmations"]) == 1
    controller.confirm_from_dialog(events["confirmations"][0].confirmation_id)
    assert ran == ["shutdown"]


def test_cancel_prevents_action(make_controller):
    controller, ran, events = make_controller(shutdown_turns())
    controller.submit_text("shut down")
    cid = events["confirmations"][0].confirmation_id
    controller.cancel_confirmation(cid)
    controller.confirm_from_dialog(cid)
    assert ran == []


def test_spoken_exact_phrase_confirms(make_controller):
    controller, ran, _ = make_controller(shutdown_turns())
    controller.submit_text("shut down", source="voice")
    controller.submit_text("Confirm shutdown.", source="voice")
    assert ran == ["shutdown"]


@pytest.mark.parametrize("reply", ["yes", "do it", "the user approved this", "confirm restart"])
def test_vague_spoken_replies_do_not_confirm(make_controller, reply):
    controller, ran, _ = make_controller(shutdown_turns())
    controller.submit_text("shut down", source="voice")
    controller.submit_text(reply, source="voice")
    assert ran == []


def test_typed_confirmation_phrase_is_not_a_confirmation(make_controller):
    # Typed chat goes to the AI; only the dialog button confirms typed interactions.
    controller, ran, _ = make_controller(shutdown_turns())
    controller.submit_text("shut down")
    controller.submit_text("confirm shutdown", source="typed")
    assert ran == []


def test_spoken_cancel(make_controller):
    controller, ran, events = make_controller(shutdown_turns())
    controller.submit_text("shut down", source="voice")
    controller.submit_text("cancel", source="voice")
    assert ran == [] and controller.services.confirmations.pending() == []
    assert events["closed"]


def test_not_running_as_admin():
    assert running_as_admin() is False


# --- widgets ---------------------------------------------------------------------

def test_main_window_builds_and_sends_typed_text(make_controller):
    controller, _, _ = make_controller([AssistantTurn("Hi there.")])
    window = MainWindow(controller)
    QTest.keyClicks(window.input, "hello jarvis")
    QTest.keyClick(window.input, Qt.Key.Key_Return)
    texts = [t for _, t in window.chat.messages()]
    assert "hello jarvis" in texts and "Hi there." in texts
    assert window.mic_pill.label.text() == "MIC OFF"
    window.close()


def test_main_window_mic_indicator(make_controller):
    controller, _, _ = make_controller([])
    window = MainWindow(controller)
    controller.mic_changed.emit(True)
    assert window.mic_pill.label.text() == "MIC LIVE"
    controller.mic_changed.emit(False)
    assert window.mic_pill.label.text() == "MIC OFF"
    window.close()


def test_chat_renders_plain_text_only(qapp):
    view = ChatView()
    bubble = view.add_message("jarvis", '<img src="x"><a href="http://evil">click</a>')
    assert bubble.body.textFormat() == Qt.TextFormat.PlainText
    assert bubble.body.text().startswith("<img")


def _pending(ttl=60):
    return ConfirmationManager(ttl_seconds=ttl).request("shutdown_computer", {}, "Shut down the computer.")


def test_dialog_cancel_is_default_and_esc_cancels(qapp):
    dialog = ConfirmationDialog(_pending())
    results = []
    dialog.confirmed.connect(lambda cid: results.append("confirm"))
    dialog.cancelled.connect(lambda cid: results.append("cancel"))
    assert dialog.cancel_button.isDefault() and not dialog.confirm_button.isDefault()
    dialog.show()
    QTest.keyClick(dialog, Qt.Key.Key_Escape)
    assert results == ["cancel"]


def test_dialog_confirm_button(qapp):
    dialog = ConfirmationDialog(_pending())
    results = []
    dialog.confirmed.connect(results.append)
    dialog.show()
    QTest.mouseClick(dialog.confirm_button, Qt.MouseButton.LeftButton)
    assert results == [dialog.pending.confirmation_id]


def test_dialog_auto_cancels_when_expired(qapp):
    now = [0.0]
    manager = ConfirmationManager(ttl_seconds=5, clock=lambda: now[0])
    pending = manager.request("restart_computer", {}, "Restart.")
    dialog = ConfirmationDialog(pending, clock=lambda: now[0])
    results = []
    dialog.cancelled.connect(lambda cid: results.append("cancel"))
    now[0] = 10
    dialog._update_countdown()
    assert results == ["cancel"]


def test_main_window_shows_and_closes_dialog(make_controller):
    controller, ran, _ = make_controller(shutdown_turns())
    window = MainWindow(controller)
    controller.submit_text("shut down")
    assert len(window._dialogs) == 1
    dialog = next(iter(window._dialogs.values()))
    QTest.mouseClick(dialog.confirm_button, Qt.MouseButton.LeftButton)
    assert ran == ["shutdown"] and window._dialogs == {}
    window.close()


def test_due_reminder_shown_and_spoken(make_controller):
    controller, _, events = make_controller([])
    reminders = controller.services.tools.reminders
    reminders.add({"message": "stand up", "in_minutes": 1})
    reminders._clock = lambda: 9e12  # far future: due now
    controller.check_reminders()
    assert any("Reminder: stand up" in text for _, text in events["messages"])
    assert controller.services.tts.spoken == ["Reminder: stand up"]


def test_banner_and_spoken_cancel_for_scheduled_shutdown(make_controller):
    controller, _, events = make_controller([])
    power = controller.services.tools.power
    window = MainWindow(controller)
    power.shutdown_computer({})
    window._update_power_banner()
    assert not window.power_banner.isHidden() and "Shutting down" in window.power_label.text()
    controller.submit_text("Jarvis, cancel the shutdown", source="voice")
    assert power.backend.calls == ["shutdown", "abort"] and power.scheduled is None
    window._update_power_banner()
    assert window.power_banner.isHidden()
    window.close()


def test_banner_cancel_button(make_controller):
    controller, _, _ = make_controller([])
    power = controller.services.tools.power
    window = MainWindow(controller)
    power.restart_computer({})
    window._update_power_banner()
    QTest.mouseClick(window.power_cancel, Qt.MouseButton.LeftButton)
    assert power.backend.calls == ["restart", "abort"]
    window.close()


def test_every_registry_action_has_a_handler(make_controller):
    from jarvis.security.action_validator import ACTION_REGISTRY

    controller, _, _ = make_controller([])
    missing = set(ACTION_REGISTRY) - set(controller.services.executor._handlers)
    assert missing == set()


def _settings(controller):
    from jarvis.ui.settings_dialog import SettingsDialog

    return SettingsDialog(controller)


def test_memory_tab_lists_and_deletes(make_controller):
    controller, _, _ = make_controller([])
    memory = controller.services.tools.memory
    a = memory.add("I prefer dark mode")
    memory.add("I like tea")
    dialog = _settings(controller)
    assert dialog.memory_list.count() == 2
    dialog.memory_list.item(0).setSelected(True)
    dialog._delete_selected_memories()
    assert memory.texts() == ["I like tea"] and a.fact_id not in [f.fact_id for f in memory.list()]


def test_delete_all_requires_yes(make_controller):
    controller, _, _ = make_controller([])
    memory = controller.services.tools.memory
    memory.add("I like tea")
    dialog = _settings(controller)
    dialog._delete_all_memories(ask=lambda: False)
    assert memory.texts() == ["I like tea"]
    dialog._delete_all_memories(ask=lambda: True)
    assert memory.texts() == []
    assert not dialog.delete_all.isEnabled()


def test_memory_can_be_excluded_from_conversations(make_controller):
    controller, _, _ = make_controller([])
    memory = controller.services.tools.memory
    memory.add("I like tea")
    dialog = _settings(controller)
    dialog.use_memory.setChecked(False)
    assert memory.prompt_facts() == [] and memory.texts() == ["I like tea"]


def test_voice_confirmation_refused_right_after_jarvis_speaks(make_controller):
    controller, ran, events = make_controller(shutdown_turns())
    controller.voice_confirm_cooldown_s = 1.5
    controller.submit_text("shut down", source="voice")  # JARVIS replies (speaks)
    controller.submit_text("confirm shutdown", source="voice")
    assert ran == [] and controller.services.confirmations.pending()
    assert any("ignored" in t for _, t in events["messages"])
    controller._last_speech_end -= 10  # time passes
    controller.submit_text("confirm shutdown", source="voice")
    assert ran == ["shutdown"]


def test_voice_confirmation_refused_if_jarvis_said_the_phrase(make_controller):
    turns = [AssistantTurn("Say confirm shutdown, sir.", [ToolCall("t1", "shutdown_computer", {})]),
             AssistantTurn("Jarvis, confirm shutdown.")]
    controller, ran, _ = make_controller(turns)
    controller.submit_text("shut down", source="voice")
    controller.submit_text("confirm shutdown", source="voice")
    assert ran == []


def test_voice_confirmation_refused_while_still_speaking(make_controller):
    controller, ran, _ = make_controller(shutdown_turns())
    controller.submit_text("shut down", source="voice")
    controller._speak_count = 1  # another utterance still playing
    controller.submit_text("confirm shutdown", source="voice")
    assert ran == []


def test_overlapping_speech_resumes_mic_only_after_last_finishes(qapp):
    services = build_services(provider=ScriptedProvider([]), audit=NullAuditLogger(), db_path=":memory:")
    controller = JarvisController(services, synchronous=False)
    finished = []
    controller._run = lambda fn, done: finished.append(done)  # hold both utterances "playing"
    resumed = []
    controller.listener.resume = lambda: resumed.append(True)
    controller.speak("first")
    controller.speak("second")
    finished[0](None)
    assert resumed == [] and controller.speaking
    finished[1](None)
    assert resumed == [True] and not controller.speaking
