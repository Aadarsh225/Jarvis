"""Voice listener: microphone -> utterances -> transcript -> command callback.

Modes:
- PUSH_TO_TALK: the mic opens for one utterance and then closes.
- WAKE_WORD: the mic stays open (the indicator shows this) and only utterances
  starting with the wake phrase are acted on. Everything else is transcribed
  locally and discarded immediately.

The listener can be suspended while JARVIS speaks so it doesn't hear itself.
"""

from __future__ import annotations

import threading
import time
from enum import Enum
from typing import Callable

import numpy as np

from jarvis.voice.microphone import Microphone
from jarvis.voice.speech_to_text import SpeechToText, SpeechToTextError
from jarvis.voice.vad import UtteranceSegmenter
from jarvis.voice.local_commands import match_window_command, mentions_jarvis
from jarvis.voice.wake_word import detect_wake_word

PTT_SILENCE_TIMEOUT_S = 8.0
FOLLOW_UP_WINDOW_S = 8.0


class ListenMode(str, Enum):
    PUSH_TO_TALK = "push_to_talk"
    WAKE_WORD = "wake_word"


class ListenerStatus(str, Enum):
    IDLE = "idle"
    LISTENING = "listening"  # push-to-talk, waiting for speech
    WAITING_FOR_WAKE_WORD = "waiting_for_wake_word"
    AWAITING_COMMAND = "awaiting_command"  # heard the wake word, listening for the command
    PROCESSING = "processing"
    NO_SPEECH = "no_speech"
    ERROR = "error"


class VoiceListener:
    def __init__(
        self,
        microphone: Microphone,
        stt: SpeechToText,
        wake_phrases: tuple[str, ...],
        on_command: Callable[[str], None],
        on_status: Callable[[ListenerStatus], None] | None = None,
        segmenter_factory: Callable[[], UtteranceSegmenter] = UtteranceSegmenter,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.mic = microphone
        self.stt = stt
        self.wake_phrases = wake_phrases
        self.on_command = on_command
        self.on_status = on_status or (lambda status: None)
        self._segmenter_factory = segmenter_factory
        self._clock = clock
        self.mode: ListenMode | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._suspended = threading.Event()
        self._awaiting_until: float | None = None

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self, mode: ListenMode) -> None:
        self.stop()
        self.mode = mode
        self._stop.clear()
        self._awaiting_until = None
        self.mic.start()
        self._thread = threading.Thread(target=self._run, name="jarvis-voice", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=3)
        self.mic.stop()
        if thread is not None:
            self.on_status(ListenerStatus.IDLE)

    def suspend(self) -> None:
        """Ignore audio (e.g. while JARVIS is speaking)."""
        self._suspended.set()

    def resume(self) -> None:
        self.mic.clear()
        self._suspended.clear()

    def expect_reply(self, window_s: float = FOLLOW_UP_WINDOW_S) -> None:
        """Accept the next utterance without the wake word (e.g. 'confirm shutdown').

        Never shortens a window that is already open.
        """
        until = self._clock() + window_s
        if self._awaiting_until is None or until > self._awaiting_until:
            self._awaiting_until = until

    @property
    def awaiting_reply(self) -> bool:
        return self._awaiting_until is not None and self._clock() <= self._awaiting_until

    def _idle_status(self) -> ListenerStatus:
        return ListenerStatus.LISTENING if self.mode == ListenMode.PUSH_TO_TALK else ListenerStatus.WAITING_FOR_WAKE_WORD

    def _run(self) -> None:
        segmenter = self._segmenter_factory()
        self.on_status(self._idle_status())
        started = self._clock()
        try:
            while not self._stop.is_set():
                chunk = self.mic.read(timeout=0.2)
                if chunk is None:
                    continue
                if self._suspended.is_set():
                    segmenter.reset()
                    continue
                utterance = segmenter.feed(chunk)
                if utterance is not None:
                    keep_going = self.process_utterance(utterance)
                    if not keep_going:
                        break
                    segmenter.reset()
                    started = self._clock()
                elif (
                    self.mode == ListenMode.PUSH_TO_TALK
                    and not segmenter.in_speech
                    and self._clock() - started > PTT_SILENCE_TIMEOUT_S
                ):
                    self.on_status(ListenerStatus.NO_SPEECH)
                    break
        finally:
            if not self._stop.is_set():
                # Finished on our own (push-to-talk done): close the mic.
                self._thread = None
                self.mic.stop()
                self.on_status(ListenerStatus.IDLE)

    def process_utterance(self, audio: np.ndarray) -> bool:
        """Handle one utterance. Returns False when listening should end."""
        self.on_status(ListenerStatus.PROCESSING)
        try:
            text = self.stt.transcribe(audio)
        except SpeechToTextError:
            self.on_status(ListenerStatus.ERROR)
            return self.mode == ListenMode.WAKE_WORD
        finally:
            del audio  # nothing is kept

        if self.mode == ListenMode.PUSH_TO_TALK:
            if text:
                self.on_command(text)
            else:
                self.on_status(ListenerStatus.NO_SPEECH)
            return False

        # Wake-word mode
        if self._awaiting_until is not None and self._clock() <= self._awaiting_until:
            self._awaiting_until = None
            if text:
                self.on_command(text)
            self.on_status(self._idle_status())
            return True

        result = detect_wake_word(text, self.wake_phrases)
        if result.detected and result.command:
            self.on_command(result.command)
            self.on_status(self._idle_status())
        elif result.detected:
            self.expect_reply()
            self.on_status(ListenerStatus.AWAITING_COMMAND)
        elif mentions_jarvis(text) and match_window_command(text):
            # "Open Jarvis interface" / "close Jarvis": names JARVIS, just not first.
            self.on_command(text)
            self.on_status(self._idle_status())
        else:
            self.on_status(self._idle_status())  # not for us: discarded
        return True
