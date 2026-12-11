"""Provider-neutral types for the AI layer.

The conversation engine talks to an :class:`AIProvider`. Claude is the
primary implementation; another provider can be added by implementing the
same small interface. Providers only produce text and *proposed* tool calls.
They never execute anything.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class AIProviderError(Exception):
    """A provider failure, carrying a message that is safe to show the user."""

    def __init__(self, user_message: str):
        super().__init__(user_message)
        self.user_message = user_message


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: Any  # untrusted - validated by ActionValidator


@dataclass
class AssistantTurn:
    text: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    raw_content: Any = None  # provider-native content, appended to history unchanged
    stop_reason: str | None = None


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    is_error: bool = False


class AIProvider(Protocol):
    @property
    def available(self) -> bool: ...

    @property
    def unavailable_reason(self) -> str: ...

    def create_turn(self, system: str, messages: list[Any], tools: list[dict[str, Any]]) -> AssistantTurn: ...

    def user_message(self, text: str) -> Any: ...

    def assistant_message(self, turn: AssistantTurn) -> Any: ...

    def tool_results_message(self, results: list[ToolResult]) -> Any: ...
