"""User preferences chosen in the JARVIS window (not secrets, not policy).

Stored as data/preferences.json (git-ignored). Only known fields with the
right type are read (booleans, plus the microphone name). Anything else in the file is ignored, so a damaged or edited file can't
change other settings. The AI has no tool that can write this file.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from jarvis.app.config import DATA_DIR

PREFERENCES_FILE = DATA_DIR / "preferences.json"


def _valid(name: str, value) -> bool:
    if name in ("microphone", "speaker"):
        return isinstance(value, str) and len(value) <= 200 and value.isprintable()
    return isinstance(value, bool)


@dataclass
class Preferences:
    always_listen: bool = False  # keep the mic on for "Hey Jarvis" (indicator always shows)
    follow_up: bool = True  # after a spoken reply, listen briefly without the wake word
    microphone: str = ""  # input device name; "" = Windows default
    speaker: str = ""  # output device name; "" = Windows default
    path: Path | None = None  # None: in memory only (tests)

    @classmethod
    def load(cls, path: Path = PREFERENCES_FILE) -> "Preferences":
        prefs = cls(path=path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return prefs
        if isinstance(data, dict):
            for f in fields(cls):
                value = data.get(f.name)
                if f.name != "path" and _valid(f.name, value):
                    setattr(prefs, f.name, value)
        return prefs

    def save(self) -> None:
        if self.path is None:
            return
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def update(self, **changes) -> None:
        for name, value in changes.items():
            if name == "path" or not hasattr(self, name) or not _valid(name, value):
                raise ValueError(f"unknown or invalid preference {name!r}")
            setattr(self, name, value)
        self.save()
