"""Energy-based voice activity detection: splits a mic stream into utterances."""

from __future__ import annotations

from collections import deque

import numpy as np

from jarvis.voice.microphone import TARGET_RATE


def rms(chunk: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0


class UtteranceSegmenter:
    """Feed 16 kHz chunks; returns a full utterance once speech is followed by silence."""

    def __init__(
        self,
        min_threshold: float = 0.012,
        noise_multiplier: float = 3.0,
        end_silence_s: float = 0.8,
        min_speech_s: float = 0.3,
        max_utterance_s: float = 15.0,
        pre_roll_s: float = 0.3,
        rate: int = TARGET_RATE,
    ):
        self.min_threshold = min_threshold
        self.noise_multiplier = noise_multiplier
        self.end_silence_s = end_silence_s
        self.min_speech_s = min_speech_s
        self.max_utterance_s = max_utterance_s
        self.rate = rate
        self._pre_roll: deque[np.ndarray] = deque()
        self._pre_roll_s = pre_roll_s
        self._noise = min_threshold / noise_multiplier
        self.reset()

    def reset(self) -> None:
        self._active = False
        self._chunks: list[np.ndarray] = []
        self._speech_s = 0.0
        self._silence_s = 0.0
        self._total_s = 0.0
        self._pre_roll.clear()

    @property
    def threshold(self) -> float:
        return max(self.min_threshold, self._noise * self.noise_multiplier)

    @property
    def in_speech(self) -> bool:
        return self._active

    def feed(self, chunk: np.ndarray) -> np.ndarray | None:
        duration = chunk.shape[0] / self.rate
        level = rms(chunk)
        loud = level >= self.threshold

        if not self._active:
            if loud:
                self._active = True
                self._chunks = list(self._pre_roll)
                self._pre_roll.clear()
                self._chunks.append(chunk)
                self._speech_s = duration
                self._total_s = duration
                self._silence_s = 0.0
            else:
                # Track background noise so the threshold adapts to the room.
                self._noise = 0.95 * self._noise + 0.05 * level
                self._pre_roll.append(chunk)
                while sum(c.shape[0] for c in self._pre_roll) / self.rate > self._pre_roll_s:
                    self._pre_roll.popleft()
            return None

        self._chunks.append(chunk)
        self._total_s += duration
        if loud:
            self._speech_s += duration
            self._silence_s = 0.0
        else:
            self._silence_s += duration

        if self._silence_s >= self.end_silence_s or self._total_s >= self.max_utterance_s:
            audio = np.concatenate(self._chunks)
            long_enough = self._speech_s >= self.min_speech_s
            self.reset()
            return audio if long_enough else None
        return None
