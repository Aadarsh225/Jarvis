"""Configuration loading.

The security policy lives in ``config/security_policy.json`` (committed
defaults). Personal additions, such as extra approved apps or folders, go in
``config/security_policy.local.json``, which is git-ignored and merged on top.
The AI has no tool that can write either file.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_POLICY = CONFIG_DIR / "security_policy.json"
LOCAL_POLICY = CONFIG_DIR / "security_policy.local.json"


@dataclass
class SecurityPolicyConfig:
    applications: dict[str, dict] = field(default_factory=dict)
    allowed_read_folders: list[str] = field(default_factory=list)
    allowed_write_folders: list[str] = field(default_factory=list)
    search_url: str = "https://duckduckgo.com/?q={query}"


ENV_FILE = PROJECT_ROOT / ".env"
DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"  # fast; switch to a larger flash model for harder questions
PROVIDERS = ("claude", "gemini")
VALID_EFFORTS = ("low", "medium", "high", "xhigh", "max")


# Secrets read from .env are kept here, never in os.environ, so child processes
# (browser, launched apps, shutdown.exe) can't inherit them.
_SECRET_NAMES = ("ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
_secrets: dict[str, str] = {}


def take_api_key(*names: str) -> str | None:
    """Return the first key found under ``names`` and remove them all from os.environ.

    Defaults to ANTHROPIC_API_KEY. For Gemini pass ("GEMINI_API_KEY", "GOOGLE_API_KEY").
    """
    names = names or ("ANTHROPIC_API_KEY",)
    key = None
    for name in names:
        value = _secrets.get(name) or os.environ.get(name) or None
        os.environ.pop(name, None)
        if value:
            _secrets[name] = value
            key = key or value
    return key


def loaded_secret_values() -> set[str]:
    """Loaded API key values, only so the audit log can redact them."""
    return set(_secrets.values())


def has_api_key(*names: str) -> bool:
    """True if any of ``names`` is set, without exposing the value."""
    return any(_secrets.get(n) or os.environ.get(n) for n in names)


def load_dotenv(path: Path = ENV_FILE) -> None:
    """Minimal .env loader: KEY=VALUE lines. Never overrides existing variables."""
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key in _SECRET_NAMES:
            _secrets.setdefault(key, value)
        elif key and value and key not in os.environ:
            os.environ[key] = value


@dataclass(frozen=True)
class AISettings:
    model: str = DEFAULT_MODEL
    effort: str = "medium"
    timeout_seconds: float = 30.0
    provider: str = "claude"  # "claude" or "gemini"

    @property
    def provider_label(self) -> str:
        return "Gemini (Google)" if self.provider == "gemini" else "Claude (Anthropic)"

    @classmethod
    def from_env(cls) -> "AISettings":
        provider = os.environ.get("JARVIS_AI_PROVIDER", "").strip().lower()
        if provider not in PROVIDERS:
            # Not chosen: use Gemini only when it is the one key present.
            gemini_only = has_api_key("GEMINI_API_KEY", "GOOGLE_API_KEY") and not has_api_key("ANTHROPIC_API_KEY")
            provider = "gemini" if gemini_only else "claude"
        if provider == "gemini":
            model = os.environ.get("JARVIS_GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL
        else:
            model = os.environ.get("JARVIS_MODEL", "").strip() or DEFAULT_MODEL
        effort = os.environ.get("JARVIS_EFFORT", "").strip().lower() or "medium"
        if effort not in VALID_EFFORTS:
            effort = "medium"
        return cls(model=model, effort=effort, provider=provider)


MODELS_DIR = DATA_DIR / "models"


@dataclass(frozen=True)
class VoiceSettings:
    wake_phrases: tuple[str, ...] = ("hey jarvis", "hi jarvis", "ok jarvis", "okay jarvis", "jarvis")
    stt_model: str = "base.en"  # faster-whisper model, runs offline
    tts_voice: str = "en-GB-RyanNeural"  # edge-tts neural voice
    tts_engine: str = "edge"  # "edge" (natural, online) or "offline" (Windows voices)

    @classmethod
    def from_env(cls) -> "VoiceSettings":
        defaults = cls()
        wake = os.environ.get("JARVIS_WAKE_WORD", "").strip().lower()
        phrases = defaults.wake_phrases
        if wake:
            phrases = (wake,) + tuple(p for p in phrases if p != wake)
        engine = os.environ.get("JARVIS_TTS_ENGINE", "").strip().lower()
        return cls(
            wake_phrases=phrases,
            stt_model=os.environ.get("JARVIS_STT_MODEL", "").strip() or defaults.stt_model,
            tts_voice=os.environ.get("JARVIS_TTS_VOICE", "").strip() or defaults.tts_voice,
            tts_engine=engine if engine in ("edge", "offline") else defaults.tts_engine,
        )


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def load_security_policy(
    default_path: Path = DEFAULT_POLICY, local_path: Path = LOCAL_POLICY
) -> SecurityPolicyConfig:
    base = _read_json(default_path)
    local = _read_json(local_path)

    applications = dict(base.get("applications", {}))
    applications.update(local.get("applications", {}))

    def folders(key: str) -> list[str]:
        values = list(base.get(key, [])) + list(local.get(key, []))
        return [os.path.expandvars(v) for v in values if isinstance(v, str)]

    return SecurityPolicyConfig(
        applications=applications,
        allowed_read_folders=folders("allowed_read_folders"),
        allowed_write_folders=folders("allowed_write_folders"),
        search_url=local.get("search_url", base.get("search_url", SecurityPolicyConfig.search_url)),
    )
