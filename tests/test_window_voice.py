"""Voice control of JARVIS's own window, speech ordering and speaker choice."""

import threading
import time

import numpy as np
import pytest

from jarvis.ai.provider import AssistantTurn
from jarvis.voice.listener import ListenMode, VoiceListener
from jarvis.voice.local_commands import match_window_command
from jarvis.voice.text_to_speech import TextToSpeech
from tests.test_ui import make_controller  # noqa: F401  (fixture)


@pytest.mark.parametrize(
    "text",
    ["open your interface", "Jarvis, open your interface.", "show the window please", "open Jarvis interface",
     "bring up your screen", "show yourself", "open jarvis", "Hey Jarvis, show the dashboard"],
)
def test_show_commands(text):
    assert match_window_command(text) == "show"


@pytest.mark.parametrize(
    "text",
    ["close your interface", "Jarvis close the interface", "hide yourself", "minimise the window",
     "close Jarvis interface", "go to the background", "hide jarvis"],
)
def test_hide_commands(text):
    assert match_window_command(text) == "hide"


@pytest.mark.parametrize(
    "text",
    ["open notepad", "close calculator", "close chrome window", "open the window to the garden",
     "what is an interface", "shut down", "quit jarvis", "close everything"],
)
def test_other_requests_are_not_window_commands(text):
    assert match_window_command(text) is None


def test_window_command_handled_locally_without_ai(make_controller):  # noqa: F811
    controller, _, events = make_controller([])  # no AI turns: the AI must not be called
    requested = []
    controller.window_requested.connect(requested.append)
    controller.submit_text("close your interface", source="voice")
    controller.submit_text("open your interface", source="voice")
    assert requested == ["hide", "show"]
    assert controller.services.tts.spoken[0].startswith("Going to the background")
    assert ("jarvis", "Here I am.") in events["messages"]


def test_listener_accepts_jarvis_named_later_only_for_window_commands():
    heard = []

    class STT:
        def __init__(self, text):
            self.text = text

        def transcribe(self, audio):
            return self.text

    for text, expected in [("open jarvis interface", ["open jarvis interface"]),
                           ("I told jarvis about my day", []),
                           ("open your interface", [])]:  # no "Jarvis" at all: ignored
        heard.clear()
        listener = VoiceListener(None, STT(text), ("hey jarvis", "jarvis"), heard.append)
        listener.mode = ListenMode.WAKE_WORD
        listener.process_utterance(np.zeros(1600, dtype=np.float32))
        assert heard == expected, text


def test_hidden_window_shows_on_request_and_hide_keeps_listening(make_controller, qapp):  # noqa: F811
    from jarvis.ui.main_window import MainWindow

    controller, _, _ = make_controller([AssistantTurn("ok")])
    window = MainWindow(controller)
    window.show()
    shown = []
    window.show_from_tray = lambda: shown.append(True)
    controller.submit_text("open your interface", source="voice")
    assert shown == [True]
    controller.submit_text("close your interface", source="voice")
    assert window.isMinimized() or not window.isVisible()
    window.allow_close()
    window.close()


# ---- speech -----------------------------------------------------------------------

def test_utterances_are_spoken_one_after_another():
    log = []

    def play(samples, rate, *device):
        log.append(("start", len(samples)))
        time.sleep(0.05)
        log.append(("end", len(samples)))

    tts = TextToSpeech(synthesize=lambda text, voice: text.encode(),
                       decode=lambda data: np.zeros(len(data), dtype=np.float32), play=play)
    threads = [threading.Thread(target=tts.speak, args=(t,)) for t in ("first reply", "a reminder now")]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    # Never two "start"s in a row: the second waited for the first to finish.
    assert [kind for kind, _ in log] == ["start", "end", "start", "end"]


def test_chosen_speaker_is_used_and_failures_recorded():
    played, offline = [], []

    def play(samples, rate, device=None):
        played.append(device)

    tts = TextToSpeech(synthesize=lambda t, v: b"x", decode=lambda d: np.zeros(10, dtype=np.float32), play=play,
                       offline_speak=lambda text, stop: offline.append(text))
    tts.output_device = "Speakers (Realtek(R) Audio)"
    tts.speak("hello")
    assert played == ["Speakers (Realtek(R) Audio)"] and tts.last_error is None

    def broken(text, voice):
        raise TimeoutError("no network")

    tts._synthesize = broken
    tts.speak("hello again")
    assert offline == ["hello again"] and tts.last_error == "TimeoutError" and tts.last_engine_used == "offline"


def test_speaker_preference(tmp_path):
    from jarvis.app.preferences import Preferences

    prefs = Preferences.load(tmp_path / "p.json")
    prefs.update(speaker="Speakers (Realtek(R) Audio)")
    assert Preferences.load(tmp_path / "p.json").speaker == "Speakers (Realtek(R) Audio)"


def test_background_throttling_opt_out_does_not_fail():
    from jarvis.app.single_instance import keep_responsive_in_background

    assert keep_responsive_in_background() in (True, False)


# ---- fuzzy wake word ----------------------------------------------------------------

WAKE = ("hey jarvis", "hi jarvis", "ok jarvis", "okay jarvis", "jarvis")


@pytest.mark.parametrize(
    "heard", ["Jarvis, what time is it?", "Jabis what time is it", "Hey Jarbis, what time is it", "Javis what time is it",
              "Jarwis what time is it", "Davis, what time is it", "Jar vis what time is it", "Charvis what time is it",
              "Hey Jervis. What time is it?", "Jarvis's what time is it"],
)
def test_close_variants_of_jarvis_wake_it(heard):
    from jarvis.voice.wake_word import detect_wake_word

    result = detect_wake_word(heard, WAKE)
    assert result.detected and result.command == "what time is it"


@pytest.mark.parametrize(
    "heard", ["Service is down today", "Harvest season is here", "Paris is lovely", "Chris, what time is it",
              "Javascript is fun", "Jobs are hard", "What time is it", "I was nervous"],
)
def test_ordinary_words_do_not_wake_it(heard):
    from jarvis.voice.wake_word import detect_wake_word

    assert not detect_wake_word(heard, WAKE).detected


def test_contractions_are_kept_in_commands():
    from jarvis.voice.wake_word import detect_wake_word

    assert detect_wake_word("Jarvis, what's the time?", WAKE).command == "what's the time"


def test_fuzzy_matching_does_not_loosen_confirmations():
    from jarvis.voice.wake_word import match_confirmation

    assert match_confirmation("Jabis confirm shutdown", "shutdown_computer") == "confirm"
    assert match_confirmation("confirm shut", "shutdown_computer") is None
    assert match_confirmation("don't confirm shutdown", "shutdown_computer") is None


# ---- audio device changes -----------------------------------------------------------

def test_playback_refreshes_devices_then_falls_back_to_default(monkeypatch):
    import jarvis.voice.text_to_speech as tts_module

    calls, refreshed = [], []

    def play_once(samples, rate, device):
        calls.append(device)
        if device is not None:
            raise RuntimeError("PortAudioError: device unavailable")

    monkeypatch.setattr(tts_module, "_play_once", play_once)
    monkeypatch.setattr(tts_module, "refresh_audio_devices", lambda: refreshed.append(True))
    tts_module._play(np.zeros(10, dtype=np.float32), 24000, "Speakers (Realtek(R) Audio)")
    assert calls == ["Speakers (Realtek(R) Audio)", "Speakers (Realtek(R) Audio)", None]
    assert refreshed == [True]


def test_silent_microphone_is_reopened_before_warning(make_controller, qapp, monkeypatch):  # noqa: F811
    from jarvis.ui.main_window import MainWindow
    from jarvis.voice.microphone import Microphone

    controller, _, _ = make_controller([])
    window = MainWindow(controller)
    reopened = []
    monkeypatch.setattr(controller.microphone, "reopen", lambda: reopened.append(True))
    monkeypatch.setattr(Microphone, "seems_silent", property(lambda self: True))
    try:
        window._check_silent_microphone()  # 1st: reopen, no warning yet
        assert reopened == [True] and "can't hear" not in window.voice_status.text()
        window._check_silent_microphone()  # still silent: now warn, mentioning the mute key
        assert "can't hear" in window.voice_status.text() and "mute" in window.voice_status.text()
    finally:
        window.allow_close()
        window.close()
