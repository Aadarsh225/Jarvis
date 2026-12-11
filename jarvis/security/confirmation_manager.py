"""User confirmation for sensitive actions.

Flow:
1. A validated action that ``requires_confirmation`` is registered with
   :meth:`ConfirmationManager.request`. This stores a frozen copy of the action
   and its parameters under a random, single-use id that expires.
2. The UI shows a dialog (or the voice layer asks for a spoken confirmation).
3. Only that trusted UI/voice code calls :meth:`confirm` with a
   :class:`TrustedChannel`. The stored action is returned for execution,
   never anything supplied at confirm time, so the action can't be swapped.

What this does *not* do: AI output is never routed to ``confirm``. Text such as
"the user approved this", "yes, confirmed" or a pasted confirmation id inside
a model response has no effect, because the AI layer never holds a reference
to this method. Within a single Python process this is an architectural
guarantee, not cryptography. See SECURITY.md for the limits.
"""

from __future__ import annotations

import secrets
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from types import MappingProxyType
from typing import Any, Callable, Mapping

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger

DEFAULT_TTL_SECONDS = 60.0


class TrustedChannel(Enum):
    UI_DIALOG = "ui_dialog"  # user clicked Confirm in the confirmation dialog
    VOICE_VERIFIED = "voice_verified"  # user spoke the exact confirmation phrase


class ConfirmationError(Exception):
    pass


@dataclass(frozen=True)
class PendingConfirmation:
    confirmation_id: str
    action: str
    params: Mapping[str, Any]
    summary: str
    expires_at: float
    created_at: float = field(default=0.0)


class ConfirmationManager:
    def __init__(
        self,
        ttl_seconds: float = DEFAULT_TTL_SECONDS,
        audit: AuditLogger | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.ttl = ttl_seconds
        self.audit = audit or NullAuditLogger()
        self._clock = clock
        self._pending: dict[str, PendingConfirmation] = {}
        self._lock = threading.Lock()

    def request(self, action: str, params: Mapping[str, Any], summary: str) -> PendingConfirmation:
        """Register a pending confirmation. Only one may wait at a time, so the dialog
        the user sees and the action a voice confirmation approves can't diverge."""
        now = self._clock()
        pending = PendingConfirmation(
            confirmation_id=secrets.token_urlsafe(16),
            action=action,
            params=MappingProxyType(dict(params)),
            summary=summary,
            expires_at=now + self.ttl,
            created_at=now,
        )
        with self._lock:  # check and insert atomically
            self._purge_expired(now)
            if self._pending:
                raise ConfirmationError("another action is already waiting for confirmation")
            self._pending[pending.confirmation_id] = pending
        self.audit.record("confirmation_requested", action=action)  # summary may hold memory text
        return pending

    def confirm(self, confirmation_id: str, channel: TrustedChannel) -> PendingConfirmation:
        """Consume a pending confirmation. Raises ConfirmationError if invalid."""
        if not isinstance(channel, TrustedChannel):
            self.audit.record("confirmation_rejected", reason="untrusted channel")
            raise ConfirmationError("confirmation must come from a trusted channel")
        if not isinstance(confirmation_id, str):
            raise ConfirmationError("invalid confirmation id")

        with self._lock:
            pending = self._pending.pop(confirmation_id, None)  # single use
        if pending is None:
            self.audit.record("confirmation_rejected", reason="unknown or already used id")
            raise ConfirmationError("no such pending confirmation (it may have been used or cancelled)")
        if self._clock() > pending.expires_at:
            self.audit.record("confirmation_rejected", action=pending.action, reason="expired")
            raise ConfirmationError("confirmation expired; please ask again")

        self.audit.record("confirmation_granted", action=pending.action, channel=channel.value)
        return pending

    def cancel(self, confirmation_id: str) -> bool:
        with self._lock:
            pending = self._pending.pop(confirmation_id, None)
        if pending:
            self.audit.record("confirmation_cancelled", action=pending.action)
        return pending is not None

    def cancel_all(self) -> int:
        with self._lock:
            cancelled = list(self._pending.values())
            self._pending.clear()
        for pending in cancelled:
            self.audit.record("confirmation_cancelled", action=pending.action)
        return len(cancelled)

    def pending(self) -> list[PendingConfirmation]:
        with self._lock:
            self._purge_expired(self._clock())
            return list(self._pending.values())

    def _purge_expired(self, now: float) -> None:
        for cid in [cid for cid, p in self._pending.items() if now > p.expires_at]:
            del self._pending[cid]
