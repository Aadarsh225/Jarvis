import pytest

from jarvis.tools.executor import ToolExecutionError
from jarvis.tools.reminders import MAX_PENDING, ReminderManager


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def manager(clock, tmp_path):
    return ReminderManager(tmp_path / "jarvis.db", clock=clock)


def test_reminder_fires_when_due(manager, clock):
    out = manager.add({"message": "stretch", "in_minutes": 10})
    assert "stretch" in out and "in 10 minutes" in out
    assert manager.pop_due() == []
    clock.now += 10 * 60
    due = manager.pop_due()
    assert [r.message for r in due] == ["stretch"] and not due[0].missed
    assert manager.pop_due() == []  # fires once


def test_list_and_cancel(manager):
    manager.add({"message": "call mum", "in_minutes": 30})
    rid = manager.pending()[0].reminder_id
    assert "call mum" in manager.list_reminders({})
    assert manager.cancel({"reminder_id": rid.upper()}) == f"Cancelled reminder {rid}."
    assert manager.list_reminders({}) == "You have no pending reminders."
    with pytest.raises(ToolExecutionError):
        manager.cancel({"reminder_id": rid})


def test_cancel_unknown_id(manager):
    with pytest.raises(ToolExecutionError, match="no pending reminder"):
        manager.cancel({"reminder_id": "nope"})


def test_reminders_persist_and_missed_ones_flagged(tmp_path, clock):
    db = tmp_path / "jarvis.db"
    first = ReminderManager(db, clock=clock)
    first.add({"message": "meeting", "in_minutes": 5})
    first.close()
    clock.now += 3600  # JARVIS was closed for an hour
    second = ReminderManager(db, clock=clock)
    due = second.pop_due()
    assert [r.message for r in due] == ["meeting"] and due[0].missed


def test_pending_limit(manager):
    for i in range(MAX_PENDING):
        manager.add({"message": f"r{i}", "in_minutes": 5})
    with pytest.raises(ToolExecutionError, match="already"):
        manager.add({"message": "one more", "in_minutes": 5})


def test_message_stored_as_data_not_sql(manager, clock):
    nasty = "'); DROP TABLE reminders; --"
    manager.add({"message": nasty, "in_minutes": 1})
    clock.now += 60
    assert manager.pop_due()[0].message == nasty
