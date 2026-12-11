"""Microphone access with an always-visible state.

The microphone is closed unless the user explicitly turns listening on. Every
open/close is reported through ``on_state_change`` (the UI shows it as an
indicator) and recorded in the audit log. Audio is held in memory only. It is
never written to disk.
"""

from __future__ import annotations

import queue
import threading
from enum import Enum
from typing import Any, Callable

import numpy as np

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger

TARGET_RATE = 16000  # what Whisper expects
CHUNK_SECONDS = 0.1


class MicState(str, Enum):
    OFF = "off"
    ON = "on"


def resample(audio: np.ndarray, src_rate: int, dst_rate: int = TARGET_RATE) -> np.ndarray:
    """Linear-interpolation resampling. Adequate for speech recognition."""
    if src_rate == dst_rate or audio.size == 0:
        return audio.astype(np.float32, copy=False)
    duration = audio.shape[0] / src_rate
    n_out = max(1, int(round(duration * dst_rate)))
    x_old = np.linspace(0.0, duration, num=audio.shape[0], endpoint=False)
    x_new = np.linspace(0.0, duration, num=n_out, endpoint=False)
    return np.interp(x_new, x_old, audio).astype(np.float32)


def _default_stream_factory(samplerate: int, blocksize: int, callback: Callable) -> Any:
    import sounddevice as sd

    return sd.InputStream(
        samplerate=samplerate, channels=1, dtype="float32", blocksize=blocksize, callback=callback
    )


def default_input_rate() -> int:
    import sounddevice as sd

    return int(sd.query_devices(kind="input")["default_samplerate"])


class Microphone:
    def __init__(
        self,
        on_state_change: Callable[[MicState], None] | None = None,
        audit: AuditLogger | None = None,
        samplerate: int | None = None,
        stream_factory: Callable[..., Any] = _default_stream_factory,
    ):
        self.on_state_change = on_state_change or (lambda state: None)
        self.level = 0.0  # latest input loudness (RMS), for the UI waveform
        self.audit = audit or NullAuditLogger()
        self._samplerate = samplerate
        self._stream_factory = stream_factory
        self._stream: Any = None
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=600)  # ~60 s cap
        self._lock = threading.Lock()

    @property
    def state(self) -> MicState:
        return MicState.ON if self._stream is not None else MicState.OFF

    @property
    def is_active(self) -> bool:
        return self._stream is not None

    def start(self) -> None:
        with self._lock:
            if self._stream is not None:
                return
            rate = self._samplerate or default_input_rate()
            self._samplerate = rate
            stream = self._stream_factory(rate, int(rate * CHUNK_SECONDS), self._callback)
            stream.start()
            self._stream = stream
        self.audit.record("microphone_on")
        self.on_state_change(MicState.ON)

    def stop(self) -> None:
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is None:
            return
        try:
            stream.stop()
            stream.close()
        finally:
            self.clear()
            self.level = 0.0
            self.audit.record("microphone_off")
            self.on_state_change(MicState.OFF)

    def clear(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def _callback(self, indata, frames, time_info, status) -> None:  # audio thread
        chunk = resample(np.asarray(indata, dtype=np.float32).reshape(-1), self._samplerate or TARGET_RATE)
        self.level = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
        try:
            self._queue.put_nowait(chunk)
        except queue.Full:
            pass  # drop audio rather than grow without bound

    def read(self, timeout: float = 0.5) -> np.ndarray | None:
        """Next 16 kHz mono chunk, or None if nothing arrived in time."""
        try:
            return self._queue.get(timeout=timeout)
        except queue.Empty:
            return None
