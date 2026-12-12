"""Voice control of JARVIS's own window, speech ordering and speaker choice."""

import threading
import time

import numpy as np
import pytest

from jarvis.ai.provider import AssistantTurn
from jarvis.voice.listener import ListenMode, VoiceListener
from jarvis.voice.text_to_speech import TextToSpeech
from tests.test_ui import make_controller  # noqa: F401  (fixture)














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


# ---- launched by the .bat only; closing the window quits ------------------------------

def test_no_start_with_windows_or_voice_window_control_code():
    from pathlib import Path

    assert not Path("jarvis/app/autostart.py").exists()
    assert not Path("jarvis/voice/local_commands.py").exists()
    main = Path("main.py").read_text(encoding="utf-8")
    assert "--startup" not in main and "setQuitOnLastWindowClosed(True)" in main


def test_open_interface_is_an_ordinary_request(make_controller):  # noqa: F811
    controller, _, events = make_controller([AssistantTurn("I can't do that.")])
    controller.submit_text("open your interface", source="voice")
    assert ("jarvis", "I can't do that.") in events["messages"]  # went to the AI like any request


def test_closing_the_window_quits_and_closes_the_mic(make_controller, qapp):  # noqa: F811
    from jarvis.ui.main_window import MainWindow

    controller, _, _ = make_controller([])
    stopped = []
    controller.shutdown = lambda: stopped.append(True)
    window = MainWindow(controller)
    window.show()
    window.close()
    assert stopped == [True] and not window.isVisible()
