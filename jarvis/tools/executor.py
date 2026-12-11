"""Tool executor: maps validated action names to handler functions.

Handlers receive parameters that the ActionValidator already checked. The
executor never sees raw AI output, and nothing here builds shell commands
from text.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Callable

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.action_validator import (
    ACTION_REGISTRY, ActionValidator, RequestSource, ToolRequest,
)
from jarvis.security.confirmation_manager import ConfirmationManager, TrustedChannel

Handler = Callable[[dict[str, Any]], str]


class ToolExecutionError(Exception):
    pass


def get_time(_: dict[str, Any]) -> str:
    now = datetime.now()
    return now.strftime("It is %I:%M %p on %A, %d %B %Y.").replace(" 0", " ")


_DESCRIPTIONS: dict[str, str] = {
    "sleep_computer": "Put the computer to sleep.",
    "shutdown_computer": "Shut down the computer. Save your work first; open apps will be asked to close normally.",
    "restart_computer": "Restart the computer. Save your work first; open apps will be asked to close normally.",
}


def describe_action(action: str, params: dict[str, Any]) -> str:
    """Human-readable summary shown in the confirmation dialog."""
    if action == "remember":
        return f'Remember this fact: "{params.get("fact", "")}"'
    return _DESCRIPTIONS.get(action, ACTION_REGISTRY[action].description if action in ACTION_REGISTRY else action)


class ToolExecutor:
    def __init__(self, audit: AuditLogger | None = None):
        self.audit = audit or NullAuditLogger()
        self._handlers: dict[str, Handler] = {}
        self.register("get_time", get_time)

    def register(self, action: str, handler: Handler) -> None:
        if action not in ACTION_REGISTRY:
            raise ValueError(f"'{action}' is not in the action registry")
        self._handlers[action] = handler

    def execute(self, action: str, params: dict[str, Any]) -> str:
        handler = self._handlers.get(action)
        if handler is None:
            raise ToolExecutionError(f"'{action}' is not available yet")
        try:
            result = handler(dict(params))
        except ToolExecutionError:
            self.audit.record("action_failed", action=action)
            raise
        except Exception as exc:  # never let a handler crash the app
            self.audit.record("action_failed", action=action, error=type(exc).__name__)
            raise ToolExecutionError("the action failed unexpectedly") from exc
        self.audit.record("action_executed", action=action)
        return result


def run_confirmed(
    confirmations: ConfirmationManager,
    validator: ActionValidator,
    executor: ToolExecutor,
    confirmation_id: str,
    channel: TrustedChannel,
) -> str:
    """Called only by trusted UI/voice code after the user confirms.

    Consumes the confirmation (raises ConfirmationError if invalid), re-validates
    the stored action against the current policy, then executes it.
    """
    pending = confirmations.confirm(confirmation_id, channel)
    result = validator.validate(ToolRequest(pending.action, dict(pending.params), RequestSource.USER))
    if not result.allowed:
        raise ToolExecutionError(f"no longer permitted: {result.reason}")
    return executor.execute(result.action, result.params)
