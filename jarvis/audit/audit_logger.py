"""Append-only JSON-lines audit log with secret redaction.

The audit log records *security decisions* (allowed/denied actions,
confirmations, launches). It is deliberately separate from conversation
memory, and every value passes through :func:`redact` before it is written so
API keys, passwords and database connection strings never reach disk.
"""

from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REDACTED = "[REDACTED]"
MAX_STRING_LENGTH = 500

# Keys whose values are always redacted, whatever they contain.
SENSITIVE_KEYS = frozenset(
    {
        "password", "passwd", "pwd", "secret", "token", "api_key", "apikey",
        "authorization", "anthropic_api_key", "access_token", "refresh_token",
        "connection_string", "credentials",
    }
)

_SECRET_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # Anthropic / generic "sk-" style API keys
    (re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}"), REDACTED),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),
    # Google / Gemini API keys
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}"), REDACTED),
    # Bearer tokens
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._\-~+/]{8,}=*"), "Bearer " + REDACTED),
    # key=value / key: value secrets
    (
        re.compile(
            r"(?i)\b(password|passwd|pwd|secret|token|api[_-]?key)(\s*[=:]\s*)[^\s,;\"']+"
        ),
        r"\1\2" + REDACTED,
    ),
    # Database connection URIs (may embed credentials)
    (re.compile(r"(?i)\b(postgres(?:ql)?|mongodb(?:\+srv)?|mysql|redis)://\S+"), REDACTED),
]

_SENSITIVE_ENV_NAME = re.compile(
    r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|URI|CONN|DSN|AUTH|(^|_)PAT(_|$)|DATABASE_URL)"
)


def _secrets_from_environment() -> set[str]:
    """Exact values of sensitive-looking environment variables and loaded API keys.

    Keys read from .env are kept out of os.environ (see config._secrets), so they
    are added here too. Matching by exact value works whatever the key format.
    """
    from jarvis.app.config import loaded_secret_values

    values = {
        value
        for name, value in os.environ.items()
        if _SENSITIVE_ENV_NAME.search(name) and len(value) >= 8
    }
    return values | {v for v in loaded_secret_values() if len(v) >= 8}


def redact(value: Any, extra_secrets: set[str] | None = None) -> Any:
    """Return a copy of ``value`` with secrets removed. Handles nested dicts/lists."""
    secrets = extra_secrets if extra_secrets is not None else _secrets_from_environment()

    if isinstance(value, dict):
        return {
            str(k): (REDACTED if str(k).lower() in SENSITIVE_KEYS else redact(v, secrets))
            for k, v in value.items()
        }
    if isinstance(value, (list, tuple, set)):
        return [redact(v, secrets) for v in value]
    if isinstance(value, (int, float, bool)) or value is None:
        return value

    text = str(value)
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    for pattern, replacement in _SECRET_PATTERNS:
        text = pattern.sub(replacement, text)
    if len(text) > MAX_STRING_LENGTH:
        text = text[:MAX_STRING_LENGTH] + "...[truncated]"
    return text


class AuditLogger:
    """Thread-safe append-only audit log written as JSON lines."""

    def __init__(self, path: str | os.PathLike[str]):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record(self, event: str, **fields: Any) -> dict[str, Any]:
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "event": redact(event),
            **redact(fields),
        }
        line = json.dumps(entry, ensure_ascii=False)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        return entry

    def read_entries(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        with self.path.open("r", encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


class NullAuditLogger(AuditLogger):
    """Audit logger that keeps entries in memory only (for tests and previews)."""

    def __init__(self) -> None:  # noqa: D401 - no file
        self.entries: list[dict[str, Any]] = []
        self._lock = threading.Lock()

    def record(self, event: str, **fields: Any) -> dict[str, Any]:
        entry = {"event": redact(event), **redact(fields)}
        with self._lock:
            self.entries.append(entry)
        return entry

    def read_entries(self) -> list[dict[str, Any]]:
        return list(self.entries)
