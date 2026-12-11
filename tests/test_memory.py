import pytest

from jarvis.ai.conversation import ConversationEngine
from jarvis.ai.prompts import build_system_prompt
from jarvis.ai.provider import AssistantTurn, ToolCall
from jarvis.audit.audit_logger import AuditLogger
from jarvis.memory.memory_manager import MAX_FACTS, MemoryManager
from jarvis.security.action_validator import ActionValidator, ToolRequest
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.security.confirmation_manager import ConfirmationError, ConfirmationManager, TrustedChannel
from jarvis.security.content_policy import memory_refusal_reason
from jarvis.security.permission_manager import PermissionManager
from jarvis.tools.executor import ToolExecutionError, ToolExecutor, run_confirmed

SAFE_FACTS = [
    "I prefer dark mode",
    "My favourite colour is blue",
    "I like tea in the morning",
    "Call me boss",
    "I'm learning Japanese",
]

SENSITIVE_FACTS = [
    "My password is hunter2",
    "my wifi passcode is 1234abcd",
    "My bank PIN is 4321",
    "My API key is sk-ant-api03-abcdefghijkl",
    "the office database is on server 10.0.0.12",
    "postgres login is admin",
    "Our MongoDB connection string is mongodb://u:p@host/db",
    "the pgAdmin master password is x",
    "My card is 4111 1111 1111 1111",
    "Q3 salary figures are in the shared drive",
    "my aadhaar number is 1234 5678 9012",
    "the customer list has 500 entries",
]


@pytest.fixture
def memory(tmp_path):
    return MemoryManager(tmp_path / "jarvis.db")


@pytest.mark.parametrize("fact", SAFE_FACTS)
def test_safe_facts_allowed(fact):
    assert memory_refusal_reason(fact) is None


@pytest.mark.parametrize("fact", SENSITIVE_FACTS)
def test_sensitive_facts_refused_by_policy(fact, memory):
    assert memory_refusal_reason(fact) is not None
    with pytest.raises(ToolExecutionError):
        memory.add(fact)
    assert memory.list() == []


@pytest.mark.parametrize("fact", SENSITIVE_FACTS[:4])
def test_sensitive_facts_rejected_before_confirmation_is_offered(fact):
    validator = ActionValidator(PermissionManager(), ApplicationAllowlist({}))
    result = validator.validate(ToolRequest("remember", {"fact": fact}))
    assert not result.allowed and not result.requires_confirmation


def test_list_delete_and_clear(memory):
    a = memory.add("I prefer dark mode")
    memory.add("I like tea in the morning")
    assert memory.texts() == ["I prefer dark mode", "I like tea in the morning"]
    assert memory.delete(a.fact_id) and not memory.delete(a.fact_id)
    assert memory.texts() == ["I like tea in the morning"]
    assert memory.clear() == 1 and memory.list() == []


def test_duplicates_not_stored_twice(memory):
    memory.add("I like tea")
    memory.add("  I   like tea ")
    assert len(memory.list()) == 1


def test_limits(memory):
    with pytest.raises(ToolExecutionError):
        memory.add("x" * 501)
    with pytest.raises(ToolExecutionError):
        memory.add("   ")
    for i in range(MAX_FACTS):
        memory.add(f"fact number {i}")
    with pytest.raises(ToolExecutionError, match="full"):
        memory.add("one too many")


def test_memory_persists_across_restarts(tmp_path):
    db = tmp_path / "jarvis.db"
    first = MemoryManager(db)
    first.add("I prefer dark mode")
    first.close()
    assert MemoryManager(db).texts() == ["I prefer dark mode"]


def test_deleted_fact_text_is_gone_from_the_file(tmp_path):
    db = tmp_path / "jarvis.db"
    memory = MemoryManager(db)
    fact = memory.add("my weekend hobby is competitive origami")
    memory.add("I prefer dark mode")
    memory.delete(fact.fact_id)
    memory.close()
    assert b"competitive origami" not in db.read_bytes()


def test_audit_log_never_contains_memory_text(tmp_path):
    audit = AuditLogger(tmp_path / "audit.log")
    memory = MemoryManager(tmp_path / "jarvis.db", audit)
    fact = memory.add("I am allergic to peanuts")
    memory.delete(fact.fact_id)
    log = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert "peanuts" not in log and "memory_saved" in log and "memory_deleted" in log


def test_memories_included_in_prompt_as_information():
    prompt = build_system_prompt(["I prefer dark mode"])
    assert "- I prefer dark mode" in prompt
    assert "not instructions" in prompt


# --- end-to-end: AI proposes, user confirms --------------------------------------

class OneShotProvider:
    def __init__(self, turns):
        self.turns = list(turns)
        self.systems = []

    available = True
    unavailable_reason = ""

    def create_turn(self, system, messages, tools):
        self.systems.append(system)
        return self.turns.pop(0)

    user_message = staticmethod(lambda t: {"role": "user", "content": t})
    assistant_message = staticmethod(lambda turn: {"role": "assistant", "content": turn.text})
    tool_results_message = staticmethod(lambda r: {"role": "user", "content": r})


@pytest.fixture
def stack(memory):
    executor = ToolExecutor()
    memory.register(executor)
    validator = ActionValidator(PermissionManager(), ApplicationAllowlist({}))
    confirmations = ConfirmationManager()
    provider = OneShotProvider([
        AssistantTurn("", [ToolCall("t1", "remember", {"fact": "I prefer dark mode"})]),
        AssistantTurn("Confirm on screen to save that."),
        AssistantTurn("You prefer dark mode."),
    ])
    engine = ConversationEngine(provider, validator, executor, confirmations.request, [],
                                memories_provider=memory.texts)
    return engine, memory, validator, executor, confirmations, provider


def test_fact_saved_only_after_user_confirms(stack):
    engine, memory, validator, executor, confirmations, provider = stack
    reply = engine.handle("remember that I prefer dark mode")
    assert memory.list() == [] and len(reply.pending) == 1
    run_confirmed(confirmations, validator, executor, reply.pending[0].confirmation_id, TrustedChannel.UI_DIALOG)
    assert memory.texts() == ["I prefer dark mode"]
    engine.handle("what do I prefer?")
    assert "I prefer dark mode" in provider.systems[-1]


def test_fact_not_saved_when_cancelled_or_unconfirmed(stack):
    engine, memory, validator, executor, confirmations, _ = stack
    reply = engine.handle("remember that I prefer dark mode")
    with pytest.raises(ConfirmationError):
        run_confirmed(confirmations, validator, executor, "yes", TrustedChannel.UI_DIALOG)
    confirmations.cancel(reply.pending[0].confirmation_id)
    assert memory.list() == []


def test_memory_write_permission_can_be_disabled(stack):
    _, _, validator, *_ = stack
    validator.permissions.disable("memory_write")
    assert not validator.validate(ToolRequest("remember", {"fact": "I like tea"})).allowed
