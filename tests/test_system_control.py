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
