"""Google Gemini implementation of the AI provider.

Same rules as the Claude provider:
- The key comes from GEMINI_API_KEY (or GOOGLE_API_KEY) in .env. It is passed
  straight to the SDK and removed from the process environment, never logged.
- Only conversation text is sent. No local files are ever attached.
- Gemini only *proposes* function calls. Automatic function calling is
  switched off and no server-side tools (code execution, search) are enabled.
  Every proposal goes through the ActionValidator like any other.
- Failures become an AIProviderError with a friendly message.
"""

from __future__ import annotations

import uuid
from typing import Any

from google import genai
from google.genai import errors, types

from jarvis.ai.provider import AIProviderError, AssistantTurn, ToolCall, ToolResult
from jarvis.app.config import AISettings, take_api_key

MAX_TOKENS = 8192
KEY_NAMES = ("GEMINI_API_KEY", "GOOGLE_API_KEY")

_REFUSAL_REASONS = {"SAFETY", "PROHIBITED_CONTENT", "BLOCKLIST", "SPII", "RECITATION"}
_MALFORMED_REASONS = {"MALFORMED_FUNCTION_CALL", "UNEXPECTED_TOOL_CALL", "TOO_MANY_TOOL_CALLS"}
REFUSAL_TEXT = "I'm not able to help with that request."


def _schema_for_gemini(schema: dict[str, Any]) -> dict[str, Any] | None:
    """Gemini takes standard JSON Schema; drop fields it may not accept."""
    properties = schema.get("properties") or {}
    if not properties:
        return None  # no-argument function
    return {
        "type": "object",
        "properties": properties,
        "required": list(schema.get("required", [])),
    }


def to_function_declarations(tools: list[dict[str, Any]]) -> list[types.FunctionDeclaration]:
    declarations = []
    for tool in tools:
        params = _schema_for_gemini(tool.get("input_schema", {}))
        declarations.append(
            types.FunctionDeclaration(
                name=tool["name"],
                description=tool.get("description", ""),
                **({"parameters_json_schema": params} if params else {}),
            )
        )
    return declarations


def _normalize_args(args: Any) -> Any:
    """Gemini can send whole numbers as floats (30.0). Turn those into ints.

    Lossless only: 30.5 stays a float and the validator rejects it.
    """
    if not isinstance(args, dict):
        return args
    return {
        k: int(v) if isinstance(v, float) and v.is_integer() else v
        for k, v in args.items()
    }


def _reason_name(reason: Any) -> str:
    return getattr(reason, "name", None) or str(reason or "")


class GeminiProvider:
    def __init__(self, settings: AISettings | None = None, client: Any = None):
        self.settings = settings or AISettings.from_env()
        self._unavailable = ""
        # call_id -> (function name, Gemini's own call id or None)
        self._calls: dict[str, tuple[str, str | None]] = {}
        if client is not None:
            self._client = client
            return
        key = take_api_key(*KEY_NAMES)  # also removes them from os.environ
        if not key:
            self._client = None
            self._unavailable = (
                "My AI connection isn't configured. Add your GEMINI_API_KEY to the"
                " .env file and restart me."
            )
            return
        try:
            self._client = genai.Client(
                api_key=key,
                http_options=types.HttpOptions(timeout=int(self.settings.timeout_seconds * 1000)),
            )
        except Exception:
            self._client = None
            self._unavailable = "I couldn't set up the Gemini connection. Please check GEMINI_API_KEY in .env."

    @property
    def available(self) -> bool:
        return self._client is not None

    @property
    def unavailable_reason(self) -> str:
        return self._unavailable

    def _config(self, system: str, tools: list[dict[str, Any]]) -> types.GenerateContentConfig:
        kwargs: dict[str, Any] = {
            "system_instruction": system,
            "max_output_tokens": MAX_TOKENS,
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        if tools:
            kwargs["tools"] = [types.Tool(function_declarations=to_function_declarations(tools))]
            kwargs["tool_config"] = types.ToolConfig(
                function_calling_config=types.FunctionCallingConfig(mode="AUTO")
            )
        return types.GenerateContentConfig(**kwargs)

    def create_turn(self, system: str, messages: list[Any], tools: list[dict[str, Any]]) -> AssistantTurn:
        if self._client is None:
            raise AIProviderError(self._unavailable)
        try:
            response = self._client.models.generate_content(
                model=self.settings.model, contents=messages, config=self._config(system, tools)
            )
        except errors.ClientError as exc:
            raise AIProviderError(self._client_error_message(exc))
        except errors.ServerError:
            raise AIProviderError("The AI service is having problems. Please try again shortly.")
        except errors.APIError:
            raise AIProviderError("Something went wrong talking to the AI service.")
        except Exception as exc:  # network errors come from the SDK's HTTP library
            name = type(exc).__name__
            if isinstance(exc, TimeoutError) or "Timeout" in name:
                raise AIProviderError("The AI service took too long to respond. Please try again.")
            if isinstance(exc, ConnectionError) or any(w in name for w in ("Connect", "Network", "Transport")):
                raise AIProviderError("I can't reach the AI service. Please check your internet connection.")
            raise AIProviderError("Something went wrong talking to the AI service.")
        return self._parse(response)

    def _client_error_message(self, exc: errors.ClientError) -> str:
        code = getattr(exc, "code", None)
        text = str(exc).lower()
        if code in (401, 403) or "api key" in text or "api_key" in text:
            return "My Gemini API key was rejected. Please check GEMINI_API_KEY in .env."
        if code == 404:
            return (
                f"The configured Gemini model '{self.settings.model}' wasn't found."
                " Set JARVIS_GEMINI_MODEL in .env to a current model."
            )
        if code == 429:
            return (
                "I'm being rate limited right now (the Gemini free tier has daily limits)."
                " Please try again later."
            )
        return "The AI service rejected that request."

    def _parse(self, response: Any) -> AssistantTurn:
        candidates = getattr(response, "candidates", None) or []
        if not candidates:  # the prompt itself was blocked
            return AssistantTurn(REFUSAL_TEXT, [], self._model_text(REFUSAL_TEXT), "refusal")

        candidate = candidates[0]
        content = candidate.content
        parts = (getattr(content, "parts", None) or []) if content is not None else []
        reason = _reason_name(candidate.finish_reason)

        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for part in parts:
            if getattr(part, "thought", False):
                continue  # internal reasoning is never shown or spoken
            if getattr(part, "text", None):
                text_parts.append(part.text)
            call = getattr(part, "function_call", None)
            if call is not None and call.name:
                call_id = call.id or f"gemini_{uuid.uuid4().hex[:12]}"
                self._calls[call_id] = (call.name, call.id)
                calls.append(ToolCall(call_id, call.name, _normalize_args(dict(call.args or {}))))
            # Any other part type (code execution, server tools) is ignored: never run.

        text = "".join(text_parts).strip()
        if reason in _REFUSAL_REASONS:
            text = text or REFUSAL_TEXT
            return AssistantTurn(text, [], self._model_text(text), "refusal")
        if reason in _MALFORMED_REASONS:
            text = text or "I couldn't work out how to do that. Could you rephrase it?"
            return AssistantTurn(text, [], self._model_text(text), reason.lower())
        if reason == "MAX_TOKENS" and not calls:
            text = (text + " ...").strip() if text else "My answer was too long. Could you narrow the question?"

        if parts:
            raw = content  # kept unchanged, so Gemini's thought signatures survive
        else:
            raw = self._model_text(text or "...")
        stop = "tool_use" if calls else reason.lower() or "stop"
        return AssistantTurn(text, calls, raw, stop)

    @staticmethod
    def _model_text(text: str) -> types.Content:
        return types.Content(role="model", parts=[types.Part(text=text)])

    @staticmethod
    def user_message(text: str) -> types.Content:
        return types.Content(role="user", parts=[types.Part(text=text)])

    @staticmethod
    def assistant_message(turn: AssistantTurn) -> Any:
        return turn.raw_content

    def tool_results_message(self, results: list[ToolResult]) -> types.Content:
        parts = []
        for r in results:
            name, gemini_id = self._calls.pop(r.call_id, ("unknown", None))
            payload = {"error": r.content} if r.is_error else {"output": r.content}
            parts.append(
                types.Part(function_response=types.FunctionResponse(id=gemini_id, name=name, response=payload))
            )
        return types.Content(role="user", parts=parts)
