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
