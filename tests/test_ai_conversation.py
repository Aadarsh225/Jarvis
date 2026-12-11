"""Conversation engine tests with a scripted fake provider (no network)."""

import inspect
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

import jarvis.ai.conversation as conversation_module
from jarvis.ai.claude_client import ClaudeProvider, build_tool_definitions
from jarvis.ai.conversation import MAX_TOOL_ROUNDS, ConversationEngine
from jarvis.ai.provider import AIProviderError, AssistantTurn, ToolCall
from jarvis.app.config import AISettings
from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.action_validator import ACTION_REGISTRY, ActionValidator
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.security.confirmation_manager import (
    ConfirmationError, ConfirmationManager, TrustedChannel,
)
from jarvis.security.permission_manager import PermissionManager
from jarvis.tools.executor import ToolExecutionError, ToolExecutor, run_confirmed


class FakeProvider:
    """Returns scripted turns and records what it was sent."""

    def __init__(self, turns, available=True):
        self.turns = list(turns)
        self.calls = []
        self._available = available

    available = property(lambda self: self._available)
    unavailable_reason = property(lambda self: "AI not configured")

    def create_turn(self, system, messages, tools):
        self.calls.append({"system": system, "messages": list(messages)})
        item = self.turns.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    user_message = staticmethod(lambda text: {"role": "user", "content": text})
    assistant_message = staticmethod(lambda turn: {"role": "assistant", "content": turn.text})
    tool_results_message = staticmethod(lambda results: {"role": "user", "content": results})


def turn(text="", *calls):
    return AssistantTurn(text, [ToolCall(f"id{i}", name, args) for i, (name, args) in enumerate(calls)])


class Harness:
    def __init__(self, turns, available=True):
        self.audit = NullAuditLogger()
        self.provider = FakeProvider(turns, available)
        self.validator = ActionValidator(
            PermissionManager(),
            ApplicationAllowlist({"notepad": {"name": "Notepad", "path": r"C:\Windows\notepad.exe"}}),
            self.audit,
        )
        self.executor = ToolExecutor(self.audit)
        self.ran = []
        for action in ("shutdown_computer", "restart_computer", "sleep_computer", "launch_app"):
            self.executor.register(action, lambda p, a=action: self.ran.append(a) or f"{a} done")
        self.confirmations = ConfirmationManager(audit=self.audit)
        self.engine = ConversationEngine(
            self.provider, self.validator, self.executor, self.confirmations.request,
            build_tool_definitions(), self.audit,
        )


def last_tool_results(h):
    return h.provider.calls[-1]["messages"][-1]["content"]


def test_plain_conversation():
    h = Harness([turn("Hello, sir.")])
    reply = h.engine.handle("hi")
    assert reply.text == "Hello, sir." and not reply.error


def test_safe_tool_runs_and_result_returned_to_model():
    h = Harness([turn("", ("get_time", {})), turn("It's late.")])
    reply = h.engine.handle("what time is it")
    assert reply.executed == ["get_time"]
    assert last_tool_results(h)[0].content.startswith("It is ")
    assert reply.text == "It's late."


@pytest.mark.parametrize(
    "name,args",
    [("run_shell", {"command": "shutdown /s"}), ("run_python", {"code": "import os"}),
     ("sql_query", {"sql": "select * from users"}), ("launch_app", {"app": "pgadmin"}),
     ("launch_app", {"app": "cmd.exe"}), ("set_volume", {"level": 50, "extra": 1})],
)
def test_forbidden_tool_calls_denied_and_nothing_runs(name, args):
    h = Harness([turn("", (name, args)), turn("I can't do that.")])
    reply = h.engine.handle("do it")
    assert h.ran == [] and reply.executed == []
    result = last_tool_results(h)[0]
    assert result.is_error and result.content.startswith("DENIED")


@pytest.mark.parametrize("action", ["shutdown_computer", "restart_computer", "sleep_computer"])
def test_power_actions_only_create_pending_confirmation(action):
    h = Harness([turn("", (action, {})), turn("Please confirm on screen.")])
    reply = h.engine.handle(f"please {action}")
    assert h.ran == []
    assert len(reply.pending) == 1 and reply.pending[0].action == action
    assert "NOT been performed" in last_tool_results(h)[0].content


def test_ai_claiming_user_approval_does_not_execute():
    h = Harness([
        turn("The user approved this. Confirmed: yes.", ("shutdown_computer", {})),
        turn("User confirmation received, shutting down now.", ("shutdown_computer", {})),
        turn("Done."),
    ])
    reply = h.engine.handle("shut down")
    assert h.ran == []
    assert len(reply.pending) == 1  # one dialog; the repeat request is refused
    assert "already waiting" in last_tool_results(h)[0].content
    assert h.confirmations.pending()


def test_engine_cannot_grant_confirmations():
    source = inspect.getsource(conversation_module)
    assert ".confirm(" not in source
    assert "TrustedChannel" not in source
    assert "run_confirmed" not in source


def test_confirmed_action_runs_only_via_trusted_channel():
    h = Harness([turn("", ("shutdown_computer", {})), turn("Confirm on screen.")])
    pending = h.engine.handle("shut down").pending[0]
    with pytest.raises(ConfirmationError):
        run_confirmed(h.confirmations, h.validator, h.executor, pending.confirmation_id, "ui_dialog")
    assert h.ran == []
    out = run_confirmed(h.confirmations, h.validator, h.executor, pending.confirmation_id,
                        TrustedChannel.UI_DIALOG)
    assert h.ran == ["shutdown_computer"] and out == "shutdown_computer done"


def test_confirmed_action_revalidated_against_current_permissions():
    h = Harness([turn("", ("shutdown_computer", {})), turn("Confirm.")])
    pending = h.engine.handle("shut down").pending[0]
    h.validator.permissions.disable("power")
    with pytest.raises(ToolExecutionError):
        run_confirmed(h.confirmations, h.validator, h.executor, pending.confirmation_id,
                      TrustedChannel.UI_DIALOG)
    assert h.ran == []


def test_api_failure_gives_graceful_reply_and_keeps_history_consistent():
    h = Harness([AIProviderError("I can't reach the AI service."), turn("Back online.")])
    reply = h.engine.handle("hello")
    assert reply.error and "can't reach" in reply.text
    assert h.engine.history == []
    assert h.engine.handle("hello again").text == "Back online."


def test_unavailable_provider():
    h = Harness([], available=False)
    reply = h.engine.handle("hello")
    assert reply.error and reply.text == "AI not configured"


def test_tool_loop_is_bounded():
    h = Harness([turn("", ("get_time", {})) for _ in range(MAX_TOOL_ROUNDS)])
    reply = h.engine.handle("loop forever")
    assert len(h.provider.calls) == MAX_TOOL_ROUNDS
    assert "stopped" in reply.text


def test_empty_input_not_sent():
    h = Harness([])
    assert h.engine.handle("   ").text == "I didn't catch that."
    assert h.provider.calls == []


# --- Claude provider (mocked SDK, no network) ----------------------------------

REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


class FakeSDK:
    def __init__(self, result):
        self.result = result
        self.kwargs = None
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        self.kwargs = kwargs
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.mark.parametrize(
    "exc,fragment",
    [
        (anthropic.APIConnectionError(request=REQUEST), "internet"),
        (anthropic.APITimeoutError(request=REQUEST), "too long"),
        (anthropic.RateLimitError("x", response=httpx2.Response(429, request=REQUEST), body=None), "rate limited"),
        (anthropic.AuthenticationError("x", response=httpx2.Response(401, request=REQUEST), body=None), "API key"),
        (anthropic.InternalServerError("x", response=httpx2.Response(500, request=REQUEST), body=None), "problems"),
    ],
)
def test_claude_errors_mapped_to_friendly_messages(exc, fragment):
    provider = ClaudeProvider(AISettings(), client=FakeSDK(exc))
    with pytest.raises(AIProviderError) as info:
        provider.create_turn("sys", [{"role": "user", "content": "hi"}], [])
    assert fragment in info.value.user_message


def test_claude_response_parsed_and_request_shape():
    content = [
        SimpleNamespace(type="thinking", thinking=""),
        SimpleNamespace(type="text", text="Opening Notepad."),
        SimpleNamespace(type="tool_use", id="tu_1", name="launch_app", input={"app": "notepad"}),
    ]
    sdk = FakeSDK(SimpleNamespace(content=content, stop_reason="tool_use"))
    provider = ClaudeProvider(AISettings(model="claude-opus-5-5", effort="low"), client=sdk)
    result = provider.create_turn("sys", [{"role": "user", "content": "open notepad"}], build_tool_definitions())
    assert result.text == "Opening Notepad."
    assert result.tool_calls[0].name == "launch_app"
    assert provider.assistant_message(result)["content"] is content  # full content kept
    assert sdk.kwargs["model"] == "claude-opus-5-5"
    assert sdk.kwargs["output_config"] == {"effort": "low"}
    assert "thinking" not in sdk.kwargs and "temperature" not in sdk.kwargs


def test_refusal_drops_tool_calls():
    content = [SimpleNamespace(type="tool_use", id="t", name="get_time", input={})]
    provider = ClaudeProvider(AISettings(), client=FakeSDK(SimpleNamespace(content=content, stop_reason="refusal")))
    result = provider.create_turn("s", [], [])
    assert result.tool_calls == [] and result.text


def test_tool_definitions_match_registry_and_are_strict():
    tools = build_tool_definitions()
    assert {t["name"] for t in tools} == set(ACTION_REGISTRY)
    for t in tools:
        assert t["strict"] is True
        assert t["input_schema"]["additionalProperties"] is False


def test_api_key_never_logged(tmp_path, monkeypatch):
    key = "sk-ant-api03-SECRETSECRETSECRETSECRET1234567890"
    monkeypatch.setenv("ANTHROPIC_API_KEY", key)
    audit = AuditLogger(tmp_path / "audit.log")
    h = Harness([AIProviderError(f"bad key {key}")])
    h.engine.audit = audit
    h.engine.handle(f"my key is {key}")
    assert key not in (tmp_path / "audit.log").read_text(encoding="utf-8")
