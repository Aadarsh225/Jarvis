"""Always-listening, conversation follow-up, preferences, start-with-Windows, single instance."""

import json

import pytest

from jarvis.ai.provider import AssistantTurn
from jarvis.app.autostart import STARTUP_ARG, Autostart, AutostartError
from jarvis.app.preferences import Preferences
from jarvis.app.single_instance import SingleInstance
from jarvis.voice.listener import FOLLOW_UP_WINDOW_S, ListenMode, VoiceListener
from tests.test_ui import make_controller  # noqa: F401  (fixture)


class FakeListener:
    """Stands in for the real microphone listener."""

    def __init__(self, mode=ListenMode.WAKE_WORD, running=True):
        self.mode = mode
        self.running = running
        self.windows = []
        self.suspended = False

    def expect_reply(self, window_s):
        self.windows.append(window_s)

    def suspend(self):
        self.suspended = True

    def resume(self):
        self.suspended = False

    def stop(self):
        self.running = False


# ---- conversation follow-up -------------------------------------------------

def test_spoken_reply_opens_follow_up_after_speaking(make_controller):  # noqa: F811
    controller, _, _ = make_controller([AssistantTurn("It's sunny.")])
    controller.listener = FakeListener()
    controller.submit_text("what's the weather", source="voice")
    assert controller.listener.windows == [FOLLOW_UP_WINDOW_S]
    assert controller.listener.suspended is False  # mic resumed after speaking


def test_no_follow_up_for_typed_messages(make_controller):  # noqa: F811
    controller, _, _ = make_controller([AssistantTurn("Hello.")])
    controller.listener = FakeListener()
    controller.submit_text("hello", source="typed")
    assert controller.listener.windows == []


def test_no_follow_up_when_disabled_or_not_always_listening(make_controller):  # noqa: F811
    controller, _, _ = make_controller([AssistantTurn("One."), AssistantTurn("Two.")])
    controller.follow_up = False
    controller.listener = FakeListener()
    controller.submit_text("first", source="voice")
    assert controller.listener.windows == []

    controller.follow_up = True
    controller.listener = FakeListener(mode=ListenMode.PUSH_TO_TALK, running=False)
    controller.submit_text("second", source="voice")
    assert controller.listener.windows == []


def test_follow_up_works_with_voice_output_off(make_controller):  # noqa: F811
    controller, _, _ = make_controller([AssistantTurn("Done.")])
    controller.voice_output = False
    controller.listener = FakeListener()
    controller.submit_text("do it", source="voice")
    assert controller.listener.windows == [FOLLOW_UP_WINDOW_S]


def test_follow_up_never_bypasses_confirmation(make_controller):  # noqa: F811
    """A follow-up only skips the wake word. Shutdown still needs a real confirmation."""
    from tests.test_ui import shutdown_turns

    controller, ran, events = make_controller(shutdown_turns())
    controller.listener = FakeListener()
    controller.submit_text("shut down", source="voice")
    assert ran == [] and len(events["confirmations"]) == 1


def test_expect_reply_never_shortens_an_open_window():
    now = [100.0]
    listener = VoiceListener(None, None, ("jarvis",), lambda t: None, clock=lambda: now[0])
    listener.expect_reply(30)
    listener.expect_reply(8)
    now[0] = 120.0
    assert listener.awaiting_reply  # the 30 s confirmation window still open
    now[0] = 131.0
    assert not listener.awaiting_reply


def test_shutdown_is_idempotent(make_controller):  # noqa: F811
    controller, _, _ = make_controller([])
    controller.listener = FakeListener()
    controller.shutdown()
    controller.shutdown()  # Windows session end + aboutToQuit may both call it


# ---- preferences ----------------------------------------------------------------

def test_preferences_round_trip(tmp_path):
    path = tmp_path / "preferences.json"
    prefs = Preferences.load(path)
    assert prefs.always_listen is False and prefs.follow_up is True
    prefs.update(always_listen=True, follow_up=False)
    again = Preferences.load(path)
    assert again.always_listen is True and again.follow_up is False


@pytest.mark.parametrize("content", ["not json", "[1,2]", '{"always_listen": "yes", "evil": true}'])
def test_bad_preferences_file_is_ignored(tmp_path, content):
    path = tmp_path / "preferences.json"
    path.write_text(content, encoding="utf-8")
    prefs = Preferences.load(path)
    assert prefs.always_listen is False and not hasattr(prefs, "evil")


def test_unknown_preference_rejected(tmp_path):
    prefs = Preferences.load(tmp_path / "p.json")
    with pytest.raises(ValueError):
        prefs.update(run_as_admin=True)
    with pytest.raises(ValueError):
        prefs.update(path=True)


def test_in_memory_preferences_never_write(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    Preferences().update(always_listen=True)
    assert list(tmp_path.iterdir()) == []


# ---- start with Windows ------------------------------------------------------------

def test_autostart_creates_and_removes_only_its_own_shortcut(tmp_path):
    other = tmp_path / "Other app.lnk"
    other.write_bytes(b"x")
    auto = Autostart(folder=tmp_path)
    assert not auto.is_enabled()
    link = auto.enable()
    assert auto.is_enabled() and link.name == "JARVIS.lnk"
    raw = link.read_bytes()

    def contains(text):
        return text.encode("utf-16-le") in raw or text.encode("ascii") in raw

    assert contains("pythonw.exe") and contains("main.py") and contains(STARTUP_ARG)
    auto.disable()
    assert not auto.is_enabled() and other.exists()


def test_autostart_refuses_broken_install(tmp_path):
    with pytest.raises(AutostartError):
        Autostart(folder=tmp_path, root=tmp_path / "missing").enable()


def test_autostart_has_no_registry_or_task_scheduler_code():
    from pathlib import Path

    source = Path("jarvis/app/autostart.py").read_text(encoding="utf-8").lower()
    for forbidden in ("winreg", "schtasks", "subprocess", "\\currentversion\\run", "wscript.shell"):
        assert forbidden not in source


# ---- single instance -------------------------------------------------------------------

def test_second_instance_detected():
    first = SingleInstance("Local\\JARVIS-test-single-instance")
    second = SingleInstance("Local\\JARVIS-test-single-instance")
    try:
        assert first.already_running is False and second.already_running is True
    finally:
        second.release()
        first.release()
    third = SingleInstance("Local\\JARVIS-test-single-instance")
    assert third.already_running is False
    third.release()


# ---- window ------------------------------------------------------------------------------

def test_always_listen_preference_applied_and_saved(make_controller, tmp_path, qapp):  # noqa: F811
    from PySide6.QtWidgets import QApplication

    from jarvis.ui.main_window import MainWindow

    controller, _, _ = make_controller([])
    modes = []
    controller.set_wake_word_mode = modes.append  # don't open the real microphone
    path = tmp_path / "preferences.json"
    path.write_text(json.dumps({"always_listen": True}), encoding="utf-8")
    window = MainWindow(controller, Preferences.load(path))
    QApplication.processEvents()
    assert window.wake_toggle.isChecked() and modes == [True]
    window.wake_toggle.setChecked(False)
    assert json.loads(path.read_text(encoding="utf-8"))["always_listen"] is False
    window.allow_close()
    window.close()


def test_tray_icon_images_render(qapp):
    from jarvis.ui.main_window import tray_icon_image

    assert not tray_icon_image(True).isNull() and not tray_icon_image(False).isNull()


# ---- microphone choice and silence warning ------------------------------------------

def test_silent_microphone_detected():
    import numpy as np

    from tests.test_voice import make_mic

    mic, streams = make_mic([])
    mic.start()
    callback = streams[0].callback
    for _ in range(60):  # 6 s of near-silence
        callback(np.zeros((1600, 1), dtype=np.float32), 1600, None, None)
    assert mic.seems_silent
    callback((np.ones((1600, 1)) * 0.05).astype(np.float32), 1600, None, None)
    assert not mic.seems_silent and mic.silent_seconds == 0.0


def test_quiet_room_is_not_reported_as_silent():
    import numpy as np

    from tests.test_voice import make_mic

    mic, streams = make_mic([])
    mic.start()
    rng = np.random.default_rng(0)
    for _ in range(80):  # a real quiet room: RMS around 0.003
        streams[0].callback((rng.standard_normal((1600, 1)) * 0.003).astype(np.float32), 1600, None, None)
    assert not mic.seems_silent


def test_chosen_microphone_is_passed_to_the_stream(monkeypatch):
    import jarvis.voice.microphone as microphone

    opened = []
    monkeypatch.setattr(microphone, "find_input_device", lambda name: 7 if name == "USB Mic" else None)
    monkeypatch.setattr(microphone, "default_input_rate", lambda device=None: 48000)

    class Stream:
        def start(self): pass
        def stop(self): pass
        def close(self): pass

    def factory(rate, blocksize, callback, device=None):
        opened.append((rate, device))
        return Stream()

    mic = microphone.Microphone(stream_factory=factory, device="USB Mic")
    mic.start()
    mic.stop()
    mic.set_device(None)
    mic.start()
    assert opened == [(48000, 7), (48000, None)]


def test_microphone_preference_validated(tmp_path):
    prefs = Preferences.load(tmp_path / "p.json")
    prefs.update(microphone="Microphone (Realtek(R) Audio)")
    assert Preferences.load(tmp_path / "p.json").microphone == "Microphone (Realtek(R) Audio)"
    for bad in (123, "x" * 300, "bad\nname"):
        with pytest.raises(ValueError):
            prefs.update(microphone=bad)


def test_switching_microphone_restarts_listening(make_controller):  # noqa: F811
    controller, _, _ = make_controller([])
    events = []

    class Listener(FakeListener):
        def stop(self):
            events.append("stop")
            self.running = False

    controller.listener = Listener()
    controller._start_listener = lambda mode: events.append(("start", mode))
    controller.set_microphone("Microphone (Realtek(R) Audio)")
    assert controller.microphone.device == "Microphone (Realtek(R) Audio)"
    assert events == ["stop", ("start", ListenMode.WAKE_WORD)]
