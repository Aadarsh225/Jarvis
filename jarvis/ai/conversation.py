"""Conversation engine: runs the chat/tool loop with Claude.

Every tool call Claude proposes goes through the ActionValidator:
- denied: Claude gets a DENIED tool result; nothing runs.
- needs confirmation: a pending confirmation is registered for the UI to show,
  and Claude is told it has NOT happened.
- otherwise: the validated action runs through the ToolExecutor.

This engine receives only a ``request_confirmation`` callable. It has no way
to grant a confirmation, so no model output can authorise a sensitive action.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from jarvis.ai.provider import AIProvider, AIProviderError, ToolCall, ToolResult
from jarvis.ai.prompts import build_system_prompt
from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.action_validator import ActionValidator, RequestSource, ToolRequest
from jarvis.security.confirmation_manager import ConfirmationError, PendingConfirmation
from jarvis.tools.executor import ToolExecutionError, ToolExecutor, describe_action

RequestConfirmation = Callable[[str, Mapping[str, Any], str], PendingConfirmation]

MAX_TOOL_ROUNDS = 5
MAX_HISTORY_MESSAGES = 80
# Limits per user message, so one turn can't spray data out or flood reminders.
PER_TURN_LIMITS = {"web_search": 1, "set_reminder": 3, "launch_app": 3}


@dataclass
class EngineReply:
    text: str
    pending: list[PendingConfirmation] = field(default_factory=list)
    executed: list[str] = field(default_factory=list)
    error: bool = False


class ConversationEngine:
    def __init__(
        self,
        provider: AIProvider,
        validator: ActionValidator,
        executor: ToolExecutor,
        request_confirmation: RequestConfirmation,
        tools: list[dict[str, Any]],
        audit: AuditLogger | None = None,
        memories_provider: Callable[[], list[str]] | None = None,
    ):
        self.provider = provider
        self.validator = validator
        self.executor = executor
        self._request_confirmation = request_confirmation
        self.tools = tools
        self.audit = audit or NullAuditLogger()
        self._memories = memories_provider or (lambda: [])
        self.history: list[Any] = []

    def reset(self) -> None:
        self.history = []

    def handle(self, user_text: str) -> EngineReply:
        user_text = (user_text or "").strip()
        if not user_text:
            return EngineReply("I didn't catch that.")
        if not self.provider.available:
            return EngineReply(self.provider.unavailable_reason, error=True)
        if len(self.history) > MAX_HISTORY_MESSAGES:
            # Start fresh rather than editing old turns.
            self.reset()

        checkpoint = len(self.history)
        self.history.append(self.provider.user_message(user_text))
        system = build_system_prompt(self._memories())
        reply = EngineReply("")
        texts: list[str] = []
        self._turn_counts: dict[str, int] = {}

        try:
            for _ in range(MAX_TOOL_ROUNDS):
                turn = self.provider.create_turn(system, self.history, self.tools)
                self.history.append(self.provider.assistant_message(turn))
                if turn.text:
                    texts.append(turn.text)
                if not turn.tool_calls:
                    break
                results = [self._handle_call(call, reply) for call in turn.tool_calls]
                self.history.append(self.provider.tool_results_message(results))
            else:
                texts.append("I've stopped there to avoid going round in circles.")
        except AIProviderError as exc:
            del self.history[checkpoint:]  # keep history consistent for the next turn
            self.audit.record("ai_error", message=exc.user_message)
            return EngineReply(exc.user_message, reply.pending, reply.executed, error=True)

        reply.text = " ".join(texts).strip()
        if not reply.text:
            reply.text = "Please confirm on screen." if reply.pending else "Done."
        return reply

    def _handle_call(self, call: ToolCall, reply: EngineReply) -> ToolResult:
        result = self.validator.validate(ToolRequest(call.name, call.arguments, RequestSource.AI))
        if not result.allowed:
            return ToolResult(
                call.call_id,
                f"DENIED by the JARVIS security policy: {result.reason}. Do not retry or work around this.",
                is_error=True,
            )
        limit = PER_TURN_LIMITS.get(result.action)
        used = self._turn_counts.get(result.action, 0)
        if limit is not None and used >= limit:
            return ToolResult(call.call_id, f"DENIED: at most {limit} {result.action} per request.", is_error=True)
        self._turn_counts[result.action] = used + 1
        if result.requires_confirmation:
            try:
                pending = self._request_confirmation(
                    result.action, result.params, describe_action(result.action, result.params)
                )
            except ConfirmationError:
                return ToolResult(
                    call.call_id,
                    "DENIED: another action is already waiting for the user's confirmation. "
                    "Ask the user to answer that first.",
                    is_error=True,
                )
            reply.pending.append(pending)
            return ToolResult(
                call.call_id,
                "PENDING: a confirmation dialog is now shown to the user. The action has NOT been "
                "performed. Tell the user to confirm or cancel on screen.",
            )
        try:
            output = self.executor.execute(result.action, result.params)
        except ToolExecutionError as exc:
            return ToolResult(call.call_id, f"FAILED: {exc}", is_error=True)
        reply.executed.append(result.action)
        return ToolResult(call.call_id, output)
