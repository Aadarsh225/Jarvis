"""Offline speech-to-text with faster-whisper.

Runs entirely on this PC, so audio is never sent anywhere. The model is
downloaded once (about 150 MB for base.en) into data/models, which is
git-ignored.
"""

from __future__ import annotations

import os
import threading

import numpy as np

from jarvis.app.config import MODELS_DIR


class SpeechToTextError(Exception):
    pass


class SpeechToText:
    def __init__(self, model_size: str = "base.en", device: str = "cpu", compute_type: str = "int8"):
        self.model_size = model_size
        self.device = device
        self.compute_type = compute_type
        self._model = None
        self._lock = threading.Lock()

    @property
    def loaded(self) -> bool:
        return self._model is not None

    def load(self) -> None:
        with self._lock:
            if self._model is not None:
                return
            # The HF cache copies files instead of symlinking on Windows; the warning is noise.
            os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
            try:
                from faster_whisper import WhisperModel

                MODELS_DIR.mkdir(parents=True, exist_ok=True)
                self._model = WhisperModel(
                    self.model_size,
                    device=self.device,
                    compute_type=self.compute_type,
                    download_root=str(MODELS_DIR),
                )
            except Exception as exc:
                raise SpeechToTextError(f"could not load the speech model: {exc}") from exc

    def transcribe(self, audio: np.ndarray) -> str:
        """Transcribe 16 kHz mono float32 audio to text."""
        if audio.size == 0:
            return ""
        self.load()
        try:
            segments, _ = self._model.transcribe(
                audio.astype(np.float32, copy=False),
                language="en",
                beam_size=1,
                vad_filter=True,
                condition_on_previous_text=False,
            )
            return " ".join(s.text.strip() for s in segments).strip()
        except Exception as exc:
            raise SpeechToTextError(f"transcription failed: {exc}") from exc
