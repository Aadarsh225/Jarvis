"""Content rules for what JARVIS may store in long-term memory.

Checked twice: before the user is asked to confirm (so JARVIS never offers to
save a password) and again when saving.
"""

from __future__ import annotations

import re

_RULES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("passwords or PINs", re.compile(r"(?i)\b(password|passcode|passwd|pass phrase|passphrase|pin( code| number)?|otp|one[- ]time code|2fa|mfa)\b")),
    ("keys, tokens or secrets", re.compile(r"(?i)(\bapi[ _-]?key\b|\btoken\b|\bsecret\b|private key|ssh key|sk-ant-|\bbearer\b|credentials?)")),
    ("database or office data", re.compile(r"(?i)\b(database|postgres(ql)?|mongo(db)?|pgadmin|compass|sql|db (host|server|user|name)|connection string|schema|table name|customer (data|record|list)s?|salary|payroll|invoice|client list)\b")),
    ("connection strings or network addresses", re.compile(r"(?i)(\b[a-z][a-z0-9+.-]*://|\b\d{1,3}(\.\d{1,3}){3}\b|\blocalhost\b|:\d{4,5}\b)")),
    ("card or account numbers", re.compile(r"\b(?:\d[ -]?){12,19}\b")),
    ("identity numbers", re.compile(r"(?i)\b(ssn|social security|aadhaar|aadhar|pan (card|number)|passport (no|number)|iban|account number|routing number|cvv)\b")),
)


def memory_refusal_reason(fact: str) -> str | None:
    """Why a fact may not be stored, or None if it looks fine."""
    for label, pattern in _RULES:
        if pattern.search(fact):
            return f"I don't store {label} in memory"
    return None
