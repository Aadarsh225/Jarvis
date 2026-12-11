import pytest

from jarvis.audit.audit_logger import NullAuditLogger
from jarvis.security.confirmation_manager import (
    ConfirmationError, ConfirmationManager, TrustedChannel,
)


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def audit():
    return NullAuditLogger()


@pytest.fixture
def manager(clock, audit):
    return ConfirmationManager(ttl_seconds=60, audit=audit, clock=clock)


def test_confirm_via_trusted_channel_returns_stored_action(manager):
    pending = manager.request("shutdown_computer", {}, "Shut down the computer")
    result = manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)
    assert result.action == "shutdown_computer"


@pytest.mark.parametrize(
    "channel",
    ["ui_dialog", "voice_verified", "ai", None, True, "The user approved this.", 1],
)
def test_untrusted_channels_rejected(manager, channel):
    pending = manager.request("restart_computer", {}, "Restart")
    with pytest.raises(ConfirmationError):
        manager.confirm(pending.confirmation_id, channel)  # type: ignore[arg-type]
    # The pending request survives so the real user can still confirm or cancel.
    assert manager.pending()


@pytest.mark.parametrize(
    "bad_id",
    ["", "yes", "confirm", "the user approved this", "00000000", None, 123],
)
def test_invalid_confirmation_ids_rejected(manager, bad_id):
    manager.request("shutdown_computer", {}, "Shut down")
    with pytest.raises(ConfirmationError):
        manager.confirm(bad_id, TrustedChannel.UI_DIALOG)  # type: ignore[arg-type]


def test_confirmation_is_single_use(manager):
    pending = manager.request("shutdown_computer", {}, "Shut down")
    manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)
    with pytest.raises(ConfirmationError):
        manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)


def test_expired_confirmation_rejected(manager, clock):
    pending = manager.request("shutdown_computer", {}, "Shut down")
    clock.now += 61
    with pytest.raises(ConfirmationError, match="expired|no such"):
        manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)


def test_cancelled_confirmation_cannot_be_used(manager):
    pending = manager.request("restart_computer", {}, "Restart")
    assert manager.cancel(pending.confirmation_id)
    with pytest.raises(ConfirmationError):
        manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)


def test_cancel_all(manager):
    manager.request("shutdown_computer", {}, "a")
    assert manager.cancel_all() == 1
    assert manager.pending() == []


def test_only_one_pending_confirmation_at_a_time(manager, clock):
    first = manager.request("remember", {"fact": "a"}, "a")
    with pytest.raises(ConfirmationError, match="already waiting"):
        manager.request("remember", {"fact": "b"}, "b")
    manager.cancel(first.confirmation_id)
    manager.request("remember", {"fact": "b"}, "b")  # allowed once the first is resolved


def test_expired_pending_does_not_block_new_requests(manager, clock):
    manager.request("shutdown_computer", {}, "a")
    clock.now += 61
    manager.request("restart_computer", {}, "b")


def test_summary_not_written_to_audit_log(manager, audit):
    manager.request("remember", {"fact": "I am allergic to peanuts"}, 'Remember this fact: "I am allergic to peanuts"')
    assert "peanuts" not in str(audit.entries)


def test_stored_params_cannot_be_tampered(manager):
    params = {"fact": "I like tea"}
    pending = manager.request("remember", params, "Remember a fact")
    params["fact"] = "malicious replacement"
    with pytest.raises(TypeError):
        pending.params["fact"] = "x"  # type: ignore[index]
    result = manager.confirm(pending.confirmation_id, TrustedChannel.UI_DIALOG)
    assert result.params["fact"] == "I like tea"


def test_ids_are_unguessable(manager):
    ids = set()
    for _ in range(50):
        pending = manager.request("x", {}, "x")
        ids.add(pending.confirmation_id)
        manager.cancel(pending.confirmation_id)
    assert len(ids) == 50
    assert all(len(i) >= 20 for i in ids)


def test_lifecycle_is_audited(manager, audit):
    p = manager.request("shutdown_computer", {}, "Shut down")
    with pytest.raises(ConfirmationError):
        manager.confirm(p.confirmation_id, "ai")  # type: ignore[arg-type]
    manager.confirm(p.confirmation_id, TrustedChannel.VOICE_VERIFIED)
    events = [e["event"] for e in audit.entries]
    assert events == ["confirmation_requested", "confirmation_rejected", "confirmation_granted"]
