"""Text-to-speech.

Primary engine: edge-tts neural voices (natural sounding). The reply *text*
is sent to Microsoft's speech service; no audio or files are. If it fails
(offline, timeout), JARVIS falls back to the built-in Windows voices via
pyttsx3, which work fully offline.
"""

from __future__ import annotations

import asyncio
import io
import re
import threading
from typing import Callable

import numpy as np

MAX_SPOKEN_CHARS = 700
EDGE_TIMEOUT_S = 15.0
PLAYBACK_RATE = 24000


def clean_for_speech(text: str) -> str:
    """Turn a chat reply into something sensible to read aloud."""
    text = re.sub(r"```.*?```", " I've put the code on screen. ", text, flags=re.S)
    text = re.sub(r"`([^`]*)`", r"\1", text)
    text = re.sub(r"https?://\S+", "the link on screen", text)
    text = re.sub(r"^\s*#+\s*", "", text, flags=re.M)
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.M)
    text = re.sub(r"[*_~>|]", "", text)
    text = " ".join(text.split())
    if len(text) > MAX_SPOKEN_CHARS:
        cut = text[:MAX_SPOKEN_CHARS]
        end = max(cut.rfind(". "), cut.rfind("? "), cut.rfind("! "))
        text = (cut[: end + 1] if end > 200 else cut) + " The rest is on screen."
    return text


async def _edge_synthesize(text: str, voice: str) -> bytes:
    import edge_tts

    buffer = io.BytesIO()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            buffer.write(chunk["data"])
    return buffer.getvalue()


def edge_synthesize(text: str, voice: str) -> bytes:
    return asyncio.run(asyncio.wait_for(_edge_synthesize(text, voice), EDGE_TIMEOUT_S))


def decode_mp3(data: bytes, rate: int = PLAYBACK_RATE) -> np.ndarray:
    """Decode MP3 bytes to mono float32 samples using PyAV (in memory)."""
    import av

    resampler = av.AudioResampler(format="flt", layout="mono", rate=rate)
    parts: list[np.ndarray] = []
    with av.open(io.BytesIO(data)) as container:
        for frame in container.decode(audio=0):
            for out in resampler.resample(frame):
                parts.append(out.to_ndarray().reshape(-1))
    for out in resampler.resample(None):
        parts.append(out.to_ndarray().reshape(-1))
    return np.concatenate(parts).astype(np.float32) if parts else np.zeros(0, dtype=np.float32)


def _play(samples: np.ndarray, rate: int) -> None:
    import sounddevice as sd

    sd.play(samples, rate)
    sd.wait()


def _stop_playback() -> None:
    import sounddevice as sd

    sd.stop()


def _offline_speak(text: str, stop_event: threading.Event) -> None:
    import pyttsx3

    engine = pyttsx3.init()  # created per call: SAPI engines are thread-bound
    try:
        for voice in engine.getProperty("voices"):
            name = (voice.name or "").lower()
            if "english" in name and ("george" in name or "david" in name or "uk" in name):
                engine.setProperty("voice", voice.id)
                break
        engine.setProperty("rate", 180)
        if not stop_event.is_set():
            engine.say(text)
            engine.runAndWait()
    finally:
        engine.stop()


class TextToSpeech:
    def __init__(
        self,
        voice: str = "en-GB-RyanNeural",
        engine: str = "edge",
        synthesize: Callable[[str, str], bytes] = edge_synthesize,
        decode: Callable[[bytes], np.ndarray] = decode_mp3,
        play: Callable[[np.ndarray, int], None] = _play,
        stop_playback: Callable[[], None] = _stop_playback,
        offline_speak: Callable[[str, threading.Event], None] = _offline_speak,
    ):
        self.voice = voice
        self.engine = engine
        self._synthesize = synthesize
        self._decode = decode
        self._play = play
        self._stop_playback = stop_playback
        self._offline_speak = offline_speak
        self._stop = threading.Event()
        self.last_engine_used: str | None = None

    def speak(self, text: str) -> None:
        """Blocking. Call from a worker thread, never the UI thread."""
        spoken = clean_for_speech(text)
        if not spoken:
            return
        self._stop.clear()
        if self.engine == "edge":
            try:
                samples = self._decode(self._synthesize(spoken, self.voice))
                if self._stop.is_set():
                    return
                self.last_engine_used = "edge"
                self._play(samples, PLAYBACK_RATE)
                return
            except Exception:
                pass  # fall through to the offline voice
        if not self._stop.is_set():
            self.last_engine_used = "offline"
            self._offline_speak(spoken, self._stop)

    def stop(self) -> None:
        self._stop.set()
        try:
            self._stop_playback()
        except Exception:
            pass
