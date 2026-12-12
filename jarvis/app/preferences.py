"""User preferences chosen in the JARVIS window (not secrets, not policy).

Stored as data/preferences.json (git-ignored). Only known boolean fields are
read. Anything else in the file is ignored, so a damaged or edited file can't
change other settings. The AI has no tool that can write this file.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path

from jarvis.app.config import DATA_DIR

PREFERENCES_FILE = DATA_DIR / "preferences.json"


@dataclass
class Preferences:
    always_listen: bool = False  # keep the mic on for "Hey Jarvis" (indicator always shows)
    follow_up: bool = True  # after a spoken reply, listen briefly without the wake word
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
                if f.name != "path" and isinstance(data.get(f.name), bool):
                    setattr(prefs, f.name, data[f.name])
        return prefs

    def save(self) -> None:
        if self.path is None:
            return
        data = {k: v for k, v in asdict(self).items() if k != "path"}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def update(self, **changes: bool) -> None:
        for name, value in changes.items():
            if name == "path" or not hasattr(self, name) or not isinstance(value, bool):
                raise ValueError(f"unknown preference {name!r}")
            setattr(self, name, value)
        self.save()
