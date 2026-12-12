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


SILENT_RMS = 0.0005  # quieter than any real room: the mic is muted, unplugged or the wrong one
SILENT_AFTER_S = 5.0


def _default_stream_factory(samplerate: int, blocksize: int, callback: Callable, device: int | None = None) -> Any:
    import sounddevice as sd

    return sd.InputStream(
        samplerate=samplerate, channels=1, dtype="float32", blocksize=blocksize, callback=callback, device=device
    )


def _mme_index() -> int | None:
    import sounddevice as sd

    for i, api in enumerate(sd.query_hostapis()):
        if api["name"] == "MME":
            return i
    return None


def list_input_devices() -> list[str]:
    """Names of the microphones Windows offers (one entry per device)."""
    import sounddevice as sd

    mme = _mme_index()
    names = []
    for d in sd.query_devices():
        if d["max_input_channels"] > 0 and (mme is None or d["hostapi"] == mme):
            name = d["name"]
            if "sound mapper" not in name.lower() and name not in names:
                names.append(name)
    return names


def default_input_name() -> str:
    import sounddevice as sd

    try:
        return str(sd.query_devices(kind="input")["name"])
    except Exception:
        return "unknown"


def find_input_device(name: str) -> int | None:
    """Index of the input device called ``name`` (exact, else prefix match), or None."""
    import sounddevice as sd

    mme = _mme_index()
    candidates = [
        (i, d) for i, d in enumerate(sd.query_devices())
        if d["max_input_channels"] > 0 and (mme is None or d["hostapi"] == mme)
    ]
    for i, d in candidates:
        if d["name"] == name:
            return i
    for i, d in candidates:  # MME truncates long names to 31 characters
        if name.startswith(d["name"]) or d["name"].startswith(name):
            return i
    return None


def default_input_rate(device: int | None = None) -> int:
    import sounddevice as sd

    info = sd.query_devices(device) if device is not None else sd.query_devices(kind="input")
    return int(info["default_samplerate"])


class Microphone:
    def __init__(
        self,
        on_state_change: Callable[[MicState], None] | None = None,
        audit: AuditLogger | None = None,
        samplerate: int | None = None,
        stream_factory: Callable[..., Any] = _default_stream_factory,
        device: str | None = None,
    ):
        self.on_state_change = on_state_change or (lambda state: None)
        self.level = 0.0  # latest input loudness (RMS), for the UI waveform
        self.audit = audit or NullAuditLogger()
        self._samplerate = samplerate
        self._stream_factory = stream_factory
        self._stream: Any = None
        self._queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=600)  # ~60 s cap
        self._lock = threading.Lock()
        self.device = device  # microphone name; None = Windows default
        self.silent_seconds = 0.0  # how long the input has been (near) silent

    @property
    def seems_silent(self) -> bool:
        """True when the open mic has delivered almost nothing for a while (muted / wrong mic)."""
        return self.is_active and self.silent_seconds >= SILENT_AFTER_S

    @property
    def device_name(self) -> str:
        return self.device or default_input_name()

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
            index = find_input_device(self.device) if self.device else None
            rate = self._samplerate or default_input_rate(index)
            self._samplerate = rate
            self.silent_seconds = 0.0
            if index is None:
                stream = self._stream_factory(rate, int(rate * CHUNK_SECONDS), self._callback)
            else:
                stream = self._stream_factory(rate, int(rate * CHUNK_SECONDS), self._callback, device=index)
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

    def reopen(self) -> None:
        """Close and reopen the stream with a fresh device list (after a device change)."""
        with self._lock:
            stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        try:
            from jarvis.voice.text_to_speech import refresh_audio_devices

            refresh_audio_devices()
        except Exception:
            pass
        self._samplerate = None
        with self._lock:
            index = find_input_device(self.device) if self.device else None
            rate = default_input_rate(index)
            self._samplerate = rate
            self.silent_seconds = 0.0
            if index is None:
                stream = self._stream_factory(rate, int(rate * CHUNK_SECONDS), self._callback)
            else:
                stream = self._stream_factory(rate, int(rate * CHUNK_SECONDS), self._callback, device=index)
            stream.start()
            self._stream = stream
        self.audit.record("microphone_reopened")

    def set_device(self, name: str | None) -> None:
        """Use another microphone (None = Windows default). Takes effect on the next start()."""
        self.device = name or None
        self._samplerate = None  # each device has its own native rate

    def clear(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
            except queue.Empty:
                return

    def _callback(self, indata, frames, time_info, status) -> None:  # audio thread
        chunk = resample(np.asarray(indata, dtype=np.float32).reshape(-1), self._samplerate or TARGET_RATE)
        self.level = float(np.sqrt(np.mean(np.square(chunk)))) if chunk.size else 0.0
        if self.level < SILENT_RMS:
            self.silent_seconds += chunk.shape[0] / TARGET_RATE
        else:
            self.silent_seconds = 0.0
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
