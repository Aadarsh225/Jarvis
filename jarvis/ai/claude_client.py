"""Claude implementation of the AI provider.

- The API key comes from the environment (ANTHROPIC_API_KEY, loaded from
  .env) or an `ant auth login` profile. It is never hard-coded or logged.
- Only conversation text is sent. No local files are ever attached.
- Tools are generated from the ActionValidator registry, so Claude can only
  *propose* allowlisted actions. Proposals are validated separately.
- Network failures, timeouts, auth and rate-limit errors become an
  AIProviderError with a friendly message.
"""

from __future__ import annotations

from typing import Any

import anthropic

from jarvis.ai.provider import AIProviderError, AssistantTurn, ToolCall, ToolResult
from jarvis.app.config import AISettings, take_api_key
from jarvis.security.action_validator import ACTION_REGISTRY

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000

_JSON_TYPES = {str: "string", int: "integer", bool: "boolean"}


def build_tool_definitions() -> list[dict[str, Any]]:
    """Claude tool definitions derived from the action registry (strict schemas)."""
    tools = []
    for spec in ACTION_REGISTRY.values():
        properties: dict[str, Any] = {}
        for name, p in spec.params.items():
            prop: dict[str, Any] = {"type": _JSON_TYPES[p.type]}
            notes = []
            if p.choices:
                prop["enum"] = list(p.choices)
            if p.type is str:
                notes.append(f"max {p.max_len} characters")
            if p.minimum is not None or p.maximum is not None:
                notes.append(f"range {p.minimum}..{p.maximum}")
            if notes:
                prop["description"] = "; ".join(notes)
            properties[name] = prop
        description = spec.description
        if spec.requires_confirmation:
            description += (
                " Requires the user to confirm in an on-screen dialog; calling this only"
                " asks for confirmation and does not perform the action."
            )
        tools.append(
            {
                "name": spec.name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": properties,
                    "required": [n for n, p in spec.params.items() if p.required],
                    "additionalProperties": False,
                },
                "strict": True,
            }
        )
    return tools


class ClaudeProvider:
    def __init__(self, settings: AISettings | None = None, client: Any = None):
        self.settings = settings or AISettings.from_env()
        self._unavailable = ""
        if client is not None:
            self._client = client
        else:
            try:
                key = take_api_key()  # also removes it from os.environ
                kwargs = {"api_key": key} if key else {}
                self._client = anthropic.Anthropic(
                    timeout=self.settings.timeout_seconds, max_retries=2, **kwargs
                )
            except Exception:  # missing credentials etc.
                self._client = None
                self._unavailable = (
                    "My AI connection isn't configured. Add your ANTHROPIC_API_KEY to the"
                    " .env file and restart me."
                )

    @property
    def available(self) -> bool:
        return self._client is not None

    @property
    def unavailable_reason(self) -> str:
        return self._unavailable

    def create_turn(self, system: str, messages: list[Any], tools: list[dict[str, Any]]) -> AssistantTurn:
        if self._client is None:
            raise AIProviderError(self._unavailable)
        try:
            response = self._client.beta.messages.create(
                model=self.settings.model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=messages,
                tools=tools,
                tool_choice={"type": "auto"},
                output_config={"effort": self.settings.effort},
                betas=[FALLBACK_BETA],
                fallbacks="default",
            )
        except anthropic.AuthenticationError:
            raise AIProviderError("My API key was rejected. Please check ANTHROPIC_API_KEY in .env.")
        except anthropic.PermissionDeniedError:
            raise AIProviderError("My API key doesn't have permission to use this model.")
        except anthropic.NotFoundError:
            raise AIProviderError(f"The configured model '{self.settings.model}' wasn't found.")
        except anthropic.RateLimitError:
            raise AIProviderError("I'm being rate limited right now. Please try again in a moment.")
        except anthropic.APITimeoutError:
            raise AIProviderError("The AI service took too long to respond. Please try again.")
        except anthropic.APIConnectionError:
            raise AIProviderError("I can't reach the AI service. Please check your internet connection.")
        except anthropic.APIStatusError as exc:
            if exc.status_code >= 500:
                raise AIProviderError("The AI service is having problems. Please try again shortly.")
            raise AIProviderError("The AI service rejected that request.")
        except anthropic.AnthropicError:
            raise AIProviderError("Something went wrong talking to the AI service.")

        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for block in response.content:
            if block.type == "text":
                text_parts.append(block.text)
            elif block.type == "tool_use":
                calls.append(ToolCall(block.id, block.name, block.input))

        text = "".join(text_parts).strip()
        if response.stop_reason == "refusal":
            text = text or "I'm not able to help with that request."
            calls = []
        elif response.stop_reason == "max_tokens" and not calls:
            text = (text + " ...").strip() if text else "My answer was too long. Could you narrow the question?"
        return AssistantTurn(text, calls, response.content, response.stop_reason)

    @staticmethod
    def user_message(text: str) -> dict[str, Any]:
        return {"role": "user", "content": text}

    @staticmethod
    def assistant_message(turn: AssistantTurn) -> dict[str, Any]:
        # Append the full content (thinking/tool_use/fallback blocks) unchanged.
        return {"role": "assistant", "content": turn.raw_content}

    @staticmethod
    def tool_results_message(results: list[ToolResult]) -> dict[str, Any]:
        return {
            "role": "user",
            "content": [
                {"type": "tool_result", "tool_use_id": r.call_id, "content": r.content, "is_error": r.is_error}
                for r in results
            ],
        }
