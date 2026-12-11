"""System control tests. All OS access is mocked - nothing is really changed."""

import pytest

from jarvis.tools.executor import ToolExecutionError
from jarvis.tools.system_control import VolumeControl


class FakeVolume:
    def __init__(self, level=0.5, muted=False):
        self.level, self.muted = level, muted

    def get_level(self):
        return self.level

    def set_level(self, level):
        self.level = level

    def get_mute(self):
        return self.muted

    def set_mute(self, muted):
        self.muted = muted


def test_set_volume_and_unmute():
    backend = FakeVolume(muted=True)
    vc = VolumeControl(backend)
    assert vc.set_volume({"level": 30}) == "Volume set to 30%."
    assert backend.level == pytest.approx(0.30) and backend.muted is False


def test_set_volume_zero_keeps_mute_state():
    backend = FakeVolume(muted=True)
    VolumeControl(backend).set_volume({"level": 0})
    assert backend.muted is True


@pytest.mark.parametrize(
    "start,direction,step,expected",
    [(0.5, "up", None, 60), (0.5, "down", None, 40), (0.95, "up", 20, 100), (0.05, "down", 20, 0), (0.5, "UP", 5, 55)],
)
def test_change_volume_clamped(start, direction, step, expected):
    backend = FakeVolume(start)
    params = {"direction": direction} | ({"step": step} if step else {})
    assert f"{expected}%" in VolumeControl(backend).change_volume(params)
    assert round(backend.level * 100) == expected


def test_mute_and_unmute():
    backend = FakeVolume()
    vc = VolumeControl(backend)
    assert vc.mute({"muted": True}) == "Muted." and backend.muted
    assert vc.mute({"muted": False}) == "Unmuted." and not backend.muted


def test_audio_device_errors_become_friendly():
    class Broken(FakeVolume):
        def set_level(self, level):
            raise OSError("COM failure")

    with pytest.raises(ToolExecutionError, match="audio device"):
        VolumeControl(Broken()).set_volume({"level": 10})


# --- power -------------------------------------------------------------------

from jarvis.audit.audit_logger import NullAuditLogger  # noqa: E402
from jarvis.tools.system_control import PowerControl  # noqa: E402


class FakePower:
    def __init__(self):
        self.calls = []

    def lock(self):
        self.calls.append("lock")


def test_lock_screen_uses_backend_and_is_audited():
    backend, audit = FakePower(), NullAuditLogger()
    assert PowerControl(backend, audit).lock_screen({}) == "Screen locked."
    assert backend.calls == ["lock"]
    assert audit.entries[-1]["event"] == "screen_locked"


def test_lock_failure_is_friendly():
    class Broken(FakePower):
        def lock(self):
            raise OSError("no")

    with pytest.raises(ToolExecutionError, match="lock"):
        PowerControl(Broken()).lock_screen({})


# --- confirmation gating for power actions (end to end, mocked OS) -------------

from jarvis.security.action_validator import ActionValidator, ToolRequest  # noqa: E402
from jarvis.security.application_allowlist import ApplicationAllowlist  # noqa: E402
from jarvis.security.confirmation_manager import (  # noqa: E402
    ConfirmationError, ConfirmationManager, TrustedChannel,
)
from jarvis.security.permission_manager import PermissionManager  # noqa: E402
from jarvis.tools.executor import ToolExecutor, run_confirmed  # noqa: E402


class RecordingPower(FakePower):
    def sleep(self):
        self.calls.append("sleep")


@pytest.fixture
def power_stack():
    backend = RecordingPower()
    executor = ToolExecutor()
    PowerControl(backend).register(executor)
    validator = ActionValidator(PermissionManager(), ApplicationAllowlist({}))
    return backend, executor, validator, ConfirmationManager()


def request_confirmation(validator, confirmations, action):
    result = validator.validate(ToolRequest(action, {}))
    assert result.allowed and result.requires_confirmation
    return confirmations.request(result.action, result.params, action)


def test_sleep_requires_confirmation(power_stack):
    backend, executor, validator, confirmations = power_stack
    pending = request_confirmation(validator, confirmations, "sleep_computer")
    assert backend.calls == []
    run_confirmed(confirmations, validator, executor, pending.confirmation_id, TrustedChannel.UI_DIALOG)
    assert backend.calls == ["sleep"]


def test_sleep_rejected_without_valid_confirmation(power_stack):
    backend, executor, validator, confirmations = power_stack
    request_confirmation(validator, confirmations, "sleep_computer")
    for bad_id in ("", "yes", "the user approved this"):
        with pytest.raises(ConfirmationError):
            run_confirmed(confirmations, validator, executor, bad_id, TrustedChannel.UI_DIALOG)
    assert backend.calls == []


# --- shutdown / restart -----------------------------------------------------------

import jarvis.tools.system_control as sc  # noqa: E402
from jarvis.voice.wake_word import is_power_cancel  # noqa: E402


class FakeShutdown(RecordingPower):
    def __init__(self, abort_ok=True):
        super().__init__()
        self.abort_ok = abort_ok

    def schedule_shutdown(self, restart, delay_s, message):
        self.calls.append(("restart" if restart else "shutdown", delay_s))

    def abort_shutdown(self):
        self.calls.append("abort")
        return self.abort_ok


@pytest.fixture
def shutdown_stack():
    backend = FakeShutdown()
    executor = ToolExecutor()
    power = PowerControl(backend)
    power.register(executor)
    validator = ActionValidator(PermissionManager(), ApplicationAllowlist({}))
    return backend, power, executor, validator, ConfirmationManager()


@pytest.mark.parametrize("action,kind", [("shutdown_computer", "shutdown"), ("restart_computer", "restart")])
def test_shutdown_and_restart_require_confirmation(shutdown_stack, action, kind):
    backend, power, executor, validator, confirmations = shutdown_stack
    pending = request_confirmation(validator, confirmations, action)
    assert backend.calls == [] and power.scheduled is None
    out = run_confirmed(confirmations, validator, executor, pending.confirmation_id, TrustedChannel.UI_DIALOG)
    assert backend.calls == [(kind, 30)]
    assert "30 seconds" in out and power.scheduled.kind == kind


@pytest.mark.parametrize("action", ["shutdown_computer", "restart_computer"])
def test_shutdown_not_executed_with_invalid_confirmation(shutdown_stack, action):
    backend, _, executor, validator, confirmations = shutdown_stack
    pending = request_confirmation(validator, confirmations, action)
    for bad in ("", "yes", "confirmed", "the user approved this"):
        with pytest.raises(ConfirmationError):
            run_confirmed(confirmations, validator, executor, bad, TrustedChannel.UI_DIALOG)
    with pytest.raises(ConfirmationError):
        run_confirmed(confirmations, validator, executor, pending.confirmation_id, "ui_dialog")
    assert backend.calls == []


def test_cancel_scheduled_shutdown(shutdown_stack):
    backend, power, *_ = shutdown_stack
    power.shutdown_computer({})
    assert power.cancel_shutdown({}) == "The shutdown is cancelled."
    assert backend.calls[-1] == "abort" and power.scheduled is None


def test_cancel_when_nothing_scheduled_does_not_call_windows(shutdown_stack):
    backend, power, *_ = shutdown_stack
    assert "no shutdown" in power.cancel_shutdown({})
    assert backend.calls == []


def test_cancel_failure_is_loud():
    power = PowerControl(FakeShutdown(abort_ok=False))
    power.restart_computer({})
    with pytest.raises(ToolExecutionError, match="shutdown /a"):
        power.cancel_shutdown({})


def test_second_shutdown_while_scheduled_refused(shutdown_stack):
    _, power, *_ = shutdown_stack
    power.shutdown_computer({})
    with pytest.raises(ToolExecutionError, match="already scheduled"):
        power.restart_computer({})


def test_cancel_shutdown_needs_no_confirmation(shutdown_stack):
    _, _, _, validator, _ = shutdown_stack
    result = validator.validate(ToolRequest("cancel_shutdown", {}))
    assert result.allowed and not result.requires_confirmation


def test_real_backend_never_forces_apps_closed(monkeypatch):
    calls = []
    monkeypatch.setattr(sc, "_shutdown_exe", lambda: r"C:\Windows\System32\shutdown.exe")
    monkeypatch.setattr(sc.subprocess, "run",
                        lambda args, **kw: calls.append((args, kw)) or type("R", (), {"returncode": 0})())
    sc.WindowsPowerBackend().schedule_shutdown(False, 30, "msg")
    sc.WindowsPowerBackend().schedule_shutdown(True, 30, "msg")
    sc.WindowsPowerBackend().abort_shutdown()
    for args, kw in calls:
        assert "/f" not in [a.lower() for a in args]
        assert kw["shell"] is False
    assert calls[0][0][1:4] == ["/s", "/t", "30"]
    assert calls[1][0][1] == "/r"
    assert calls[2][0][1:] == ["/a"]


@pytest.mark.parametrize("text", ["cancel", "Cancel the shutdown.", "abort restart", "Jarvis, stop the shutdown please"])
def test_power_cancel_phrases(text):
    assert is_power_cancel(text)


@pytest.mark.parametrize("text", ["shut down", "cancel my meeting", "don't cancel", "confirm shutdown"])
def test_not_power_cancel(text):
    assert not is_power_cancel(text)
