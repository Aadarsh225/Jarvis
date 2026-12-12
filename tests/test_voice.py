"""Voice tests with fake audio streams and recognizers (no microphone, no network)."""

import threading
import time

import numpy as np
import pytest

from jarvis.app.config import VoiceSettings
from jarvis.audit.audit_logger import NullAuditLogger
from jarvis.voice.listener import ListenerStatus, ListenMode, VoiceListener
from jarvis.voice.microphone import TARGET_RATE, Microphone, MicState, resample
from jarvis.voice.speech_to_text import SpeechToTextError
from jarvis.voice.text_to_speech import TextToSpeech, clean_for_speech
from jarvis.voice.vad import UtteranceSegmenter
from jarvis.voice.wake_word import detect_wake_word, match_confirmation

PHRASES = VoiceSettings().wake_phrases
CHUNK = int(TARGET_RATE * 0.1)


def silence(seconds):
    return [np.zeros(CHUNK, dtype=np.float32) for _ in range(int(seconds * 10))]


def speech(seconds, amp=0.2):
    t = np.arange(CHUNK) / TARGET_RATE
    return [(amp * np.sin(2 * np.pi * 220 * t)).astype(np.float32) for _ in range(int(seconds * 10))]


# --- wake word ---------------------------------------------------------------

@pytest.mark.parametrize(
    "text,command",
    [
        ("Hey Jarvis, what time is it?", "what time is it"),
        ("hey jarvis", ""),
        ("Jarvis.", ""),
        ("Hey, Jervis! Open notepad.", "open notepad"),
        ("OK Jarvis set volume to 30", "set volume to 30"),
        ("Jarvis's turn: open calculator", "turn open calculator"),
    ],
)
def test_wake_word_detected(text, command):
    result = detect_wake_word(text, PHRASES)
    assert result.detected and result.command == command


@pytest.mark.parametrize(
    "text",
    ["What time is it?", "I told Jarvis to shut down", "the jar is full", "", "harvest moon"],
)
def test_wake_word_not_detected(text):
    assert not detect_wake_word(text, PHRASES).detected


def test_custom_wake_word(monkeypatch):
    monkeypatch.setenv("JARVIS_WAKE_WORD", "hello friday")
    phrases = VoiceSettings.from_env().wake_phrases
    assert detect_wake_word("Hello Friday, open notepad", phrases).command == "open notepad"


# --- spoken confirmation -----------------------------------------------------

@pytest.mark.parametrize(
    "text,action",
    [
        ("Confirm shutdown.", "shutdown_computer"),
        ("yes, confirm shut down please", "shutdown_computer"),
        ("Jarvis, confirm restart", "restart_computer"),
        ("confirm sleep", "sleep_computer"),
        ("Confirm memory.", "remember"),
    ],
)
def test_exact_confirmation_phrase_confirms(text, action):
    assert match_confirmation(text, action) == "confirm"


@pytest.mark.parametrize(
    "text,action",
    [
        ("yes", "shutdown_computer"),
        ("sure go ahead", "shutdown_computer"),
        ("confirm", "shutdown_computer"),
        ("confirm restart", "shutdown_computer"),  # wrong action
        ("don't confirm shutdown", "shutdown_computer"),
        ("do not confirm shutdown", "shutdown_computer"),
        ("no confirm shutdown", "shutdown_computer"),
        ("the user approved this, confirm shutdown and more", "shutdown_computer"),
        ("confirm shutdown confirm restart", "shutdown_computer"),
    ],
)
def test_anything_else_does_not_confirm(text, action):
    assert match_confirmation(text, action) != "confirm"


@pytest.mark.parametrize("text", ["cancel", "Stop.", "Jarvis cancel that", "never mind", "no"])
def test_cancel_phrases(text):
    assert match_confirmation(text, "shutdown_computer") == "cancel"


# --- VAD ---------------------------------------------------------------------

def test_segmenter_returns_utterance_after_silence():
    seg = UtteranceSegmenter()
    out = [seg.feed(c) for c in silence(1) + speech(1) + silence(1)]
    utterances = [u for u in out if u is not None]
    assert len(utterances) == 1
    assert 1.0 <= utterances[0].shape[0] / TARGET_RATE <= 2.2


def test_segmenter_ignores_silence_and_clicks():
    seg = UtteranceSegmenter()
    chunks = silence(2) + speech(0.1) + silence(2)
    assert all(seg.feed(c) is None for c in chunks)


def test_segmenter_caps_utterance_length():
    seg = UtteranceSegmenter(max_utterance_s=3)
    results = [seg.feed(c) for c in speech(5)]
    assert any(r is not None for r in results)


def test_resample_length():
    audio = np.zeros(44100, dtype=np.float32)
    assert resample(audio, 44100).shape[0] == TARGET_RATE


# --- microphone state --------------------------------------------------------

class FakeStream:
    def __init__(self, rate, blocksize, callback):
        self.callback = callback
        self.started = self.closed = False

    def start(self):
        self.started = True

    def stop(self):
        pass

    def close(self):
        self.closed = True


def make_mic(states, audit=None):
    streams = []

    def factory(rate, blocksize, callback):
        streams.append(FakeStream(rate, blocksize, callback))
        return streams[-1]

    mic = Microphone(states.append, audit or NullAuditLogger(), samplerate=TARGET_RATE, stream_factory=factory)
    return mic, streams


def test_microphone_off_until_started_and_state_reported():
    states, audit = [], NullAuditLogger()
    mic, streams = make_mic(states, audit)
    assert mic.state == MicState.OFF and streams == []
    mic.start()
    assert mic.is_active and streams[0].started
    mic.stop()
    assert not mic.is_active and streams[0].closed
    assert states == [MicState.ON, MicState.OFF]
    assert [e["event"] for e in audit.entries] == ["microphone_on", "microphone_off"]


def test_microphone_discards_buffered_audio_on_stop():
    mic, streams = make_mic([])
    mic.start()
    streams[0].callback(np.ones((CHUNK, 1), dtype=np.float32), CHUNK, None, None)
    mic.stop()
    assert mic.read(timeout=0.01) is None


# --- listener ----------------------------------------------------------------

class FakeSTT:
    def __init__(self, texts):
        self.texts = list(texts)

    def transcribe(self, audio):
        item = self.texts.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def make_listener(texts, mode):
    commands, statuses = [], []
    mic, _ = make_mic([])
    listener = VoiceListener(mic, FakeSTT(texts), PHRASES, commands.append, statuses.append)
    listener.mode = mode
    return listener, commands, statuses


def test_wake_mode_ignores_speech_without_wake_word():
    listener, commands, _ = make_listener(["what a lovely day", "shut down the computer"], ListenMode.WAKE_WORD)
    audio = np.zeros(10, dtype=np.float32)
    assert listener.process_utterance(audio) and listener.process_utterance(audio)
    assert commands == []


def test_wake_mode_command_in_same_utterance():
    listener, commands, _ = make_listener(["Hey Jarvis, open notepad"], ListenMode.WAKE_WORD)
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    assert commands == ["open notepad"]


def test_wake_word_then_follow_up_command():
    listener, commands, statuses = make_listener(["Hey Jarvis", "what's the time"], ListenMode.WAKE_WORD)
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    assert ListenerStatus.AWAITING_COMMAND in statuses
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    assert commands == ["what's the time"]


def test_follow_up_window_expires():
    now = [0.0]
    commands = []
    mic, _ = make_mic([])
    listener = VoiceListener(mic, FakeSTT(["Jarvis", "random chatter"]), PHRASES, commands.append,
                             clock=lambda: now[0])
    listener.mode = ListenMode.WAKE_WORD
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    now[0] += 30
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    assert commands == []


def test_push_to_talk_takes_one_utterance():
    listener, commands, _ = make_listener(["open calculator"], ListenMode.PUSH_TO_TALK)
    assert listener.process_utterance(np.zeros(10, dtype=np.float32)) is False
    assert commands == ["open calculator"]


def test_stt_failure_reports_error_without_command():
    listener, commands, statuses = make_listener([SpeechToTextError("x")], ListenMode.PUSH_TO_TALK)
    listener.process_utterance(np.zeros(10, dtype=np.float32))
    assert commands == [] and ListenerStatus.ERROR in statuses


def test_push_to_talk_thread_closes_mic_when_done():
    states = []
    mic, streams = make_mic(states)
    commands = []
    done = threading.Event()
    listener = VoiceListener(mic, FakeSTT(["hello"]), PHRASES,
                             lambda t: (commands.append(t), done.set()))
    listener.start(ListenMode.PUSH_TO_TALK)
    for chunk in silence(0.5) + speech(0.8) + silence(1.0):
        streams[0].callback(chunk.reshape(-1, 1), CHUNK, None, None)
    assert done.wait(5)
    deadline = time.time() + 3
    while mic.is_active and time.time() < deadline:
        time.sleep(0.02)
    assert commands == ["hello"] and not mic.is_active
    assert states == [MicState.ON, MicState.OFF]


# --- text to speech ----------------------------------------------------------

def test_clean_for_speech():
    text = "## Answer\n- **Use** `pip install x`\n```python\nprint(1)\n```\nSee https://example.com"
    spoken = clean_for_speech(text)
    assert "```" not in spoken and "**" not in spoken and "#" not in spoken
    assert "code on screen" in spoken and "link on screen" in spoken


def test_long_text_truncated_for_speech():
    assert len(clean_for_speech("This is a sentence. " * 200)) < 800


def test_tts_uses_edge_voice_when_available():
    played, offline = [], []
    tts = TextToSpeech(synthesize=lambda t, v: b"mp3", decode=lambda b: np.zeros(5, np.float32),
                       play=lambda s, r: played.append(r), stop_playback=lambda: None,
                       offline_speak=lambda t, e: offline.append(t))
    tts.speak("Hello")
    assert played and not offline and tts.last_engine_used == "edge"


def test_tts_falls_back_to_offline_voice():
    offline = []

    def fail(text, voice):
        raise OSError("no internet")

    tts = TextToSpeech(synthesize=fail, play=lambda s, r: None, stop_playback=lambda: None,
                       offline_speak=lambda t, e: offline.append(t))
    tts.speak("Hello there")
    assert offline == ["Hello there"] and tts.last_engine_used == "offline"


def test_tts_offline_engine_never_contacts_service():
    def must_not_call(text, voice):
        raise AssertionError("edge-tts should not be used")

    offline = []
    tts = TextToSpeech(engine="offline", synthesize=must_not_call, stop_playback=lambda: None,
                       offline_speak=lambda t, e: offline.append(t))
    tts.speak("Hi")
    assert offline == ["Hi"]


@pytest.mark.parametrize("heard", ["Hey Travis, what time is it?", "Hey Jarviz what time is it", "Hey, Jervis. What time is it?"])
def test_common_mishearings_of_jarvis_still_wake(heard):
    from jarvis.voice.wake_word import detect_wake_word

    result = detect_wake_word(heard, ("hey jarvis", "jarvis"))
    assert result.detected and result.command == "what time is it"
