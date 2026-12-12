"""Claude implementation of the AI provider.

- The API key comes from ANTHROPIC_API_KEY in .env. It is never hard-coded
  or logged, and is removed from the process environment once read.
- Only conversation text is sent. No local files are ever attached.
- Tools come from jarvis.ai.tool_schema, so Claude can only *propose*
  allowlisted actions. Proposals are validated separately.
- Network failures, timeouts, auth and rate-limit errors become an
  AIProviderError with a friendly message.
"""

from __future__ import annotations

from typing import Any

import anthropic

from jarvis.ai.provider import AIProviderError, AssistantTurn, ToolCall, ToolResult
from jarvis.ai.tool_schema import build_tool_definitions  # noqa: F401  (re-exported)
from jarvis.app.config import AISettings, take_api_key

FALLBACK_BETA = "server-side-fallback-2026-07-01"
MAX_TOKENS = 16000

class ClaudeProvider:
    def __init__(self, settings: AISettings | None = None, client: Any = None):
        self.settings = settings or AISettings.from_env()
        self._unavailable = ""
        if client is not None:
            self._client = client
        else:
            try:
                key = take_api_key("ANTHROPIC_API_KEY")  # also removes it from os.environ
                kwargs = {"api_key": key} if key else {}
                self._client = anthropic.Anthropic(
                    timeout=self.settings.timeout_seconds, max_retries=2, **kwargs
                )
            except Exception:  # missing credentials etc.
                self._client = None
                self._unavailable = (
                    "My AI connection isn't configured. Add a GEMINI_API_KEY or ANTHROPIC_API_KEY to the"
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
