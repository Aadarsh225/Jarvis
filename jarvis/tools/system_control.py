"""System controls: volume, lock screen, sleep, shutdown/restart.

Every function here is reached only through the ActionValidator, and the
power actions only after a trusted confirmation. No admin rights are used.
OS access sits behind small backend objects so tests can mock it; nothing
here builds a command line from user or AI text.
"""

from __future__ import annotations

import subprocess
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.tools.executor import ToolExecutionError, ToolExecutor

# ----------------------------------------------------------------------------
# Volume
# ----------------------------------------------------------------------------


class VolumeBackend(Protocol):
    def get_level(self) -> float: ...  # 0.0 - 1.0

    def set_level(self, level: float) -> None: ...

    def get_mute(self) -> bool: ...

    def set_mute(self, muted: bool) -> None: ...


class WindowsVolumeBackend:
    """Default playback device volume via the Windows Core Audio API (comtypes)."""

    def _endpoint(self):
        import comtypes
        from ctypes import POINTER, c_float, c_void_p
        from ctypes.wintypes import BOOL, DWORD, UINT

        from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

        if not hasattr(WindowsVolumeBackend, "_types"):

            class IAudioEndpointVolume(IUnknown):
                _iid_ = GUID("{5CDF2C82-841E-4546-9722-0CF74078229A}")
                _methods_ = (
                    COMMETHOD([], HRESULT, "RegisterControlChangeNotify", (["in"], c_void_p, "pNotify")),
                    COMMETHOD([], HRESULT, "UnregisterControlChangeNotify", (["in"], c_void_p, "pNotify")),
                    COMMETHOD([], HRESULT, "GetChannelCount", (["out", "retval"], POINTER(UINT), "pnChannelCount")),
                    COMMETHOD([], HRESULT, "SetMasterVolumeLevel",
                              (["in"], c_float, "fLevelDB"), (["in"], POINTER(GUID), "pguidEventContext")),
                    COMMETHOD([], HRESULT, "SetMasterVolumeLevelScalar",
                              (["in"], c_float, "fLevel"), (["in"], POINTER(GUID), "pguidEventContext")),
                    COMMETHOD([], HRESULT, "GetMasterVolumeLevel", (["out", "retval"], POINTER(c_float), "pfLevelDB")),
                    COMMETHOD([], HRESULT, "GetMasterVolumeLevelScalar", (["out", "retval"], POINTER(c_float), "pfLevel")),
                    COMMETHOD([], HRESULT, "SetChannelVolumeLevel",
                              (["in"], UINT, "nChannel"), (["in"], c_float, "fLevelDB"),
                              (["in"], POINTER(GUID), "pguidEventContext")),
                    COMMETHOD([], HRESULT, "SetChannelVolumeLevelScalar",
                              (["in"], UINT, "nChannel"), (["in"], c_float, "fLevel"),
                              (["in"], POINTER(GUID), "pguidEventContext")),
                    COMMETHOD([], HRESULT, "GetChannelVolumeLevel",
                              (["in"], UINT, "nChannel"), (["out", "retval"], POINTER(c_float), "pfLevelDB")),
                    COMMETHOD([], HRESULT, "GetChannelVolumeLevelScalar",
                              (["in"], UINT, "nChannel"), (["out", "retval"], POINTER(c_float), "pfLevel")),
                    COMMETHOD([], HRESULT, "SetMute", (["in"], BOOL, "bMute"), (["in"], POINTER(GUID), "pguidEventContext")),
                    COMMETHOD([], HRESULT, "GetMute", (["out", "retval"], POINTER(BOOL), "pbMute")),
                )

            class IMMDevice(IUnknown):
                _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
                _methods_ = (
                    COMMETHOD([], HRESULT, "Activate",
                              (["in"], POINTER(GUID), "iid"), (["in"], DWORD, "dwClsCtx"),
                              (["in"], POINTER(DWORD), "pActivationParams"),
                              (["out", "retval"], POINTER(POINTER(IUnknown)), "ppInterface")),
                )

            class IMMDeviceEnumerator(IUnknown):
                _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
                _methods_ = (
                    COMMETHOD([], HRESULT, "EnumAudioEndpoints",
                              (["in"], DWORD, "dataFlow"), (["in"], DWORD, "dwStateMask"),
                              (["out", "retval"], POINTER(c_void_p), "ppDevices")),
                    COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint",
                              (["in"], DWORD, "dataFlow"), (["in"], DWORD, "role"),
                              (["out", "retval"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
                )

            WindowsVolumeBackend._types = (IAudioEndpointVolume, IMMDeviceEnumerator)

        endpoint_volume, enumerator_type = WindowsVolumeBackend._types
        comtypes.CoInitialize()  # per thread; safe to repeat
        enumerator = comtypes.CoCreateInstance(
            GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), enumerator_type, comtypes.CLSCTX_INPROC_SERVER
        )
        device = enumerator.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia
        interface = device.Activate(endpoint_volume._iid_, comtypes.CLSCTX_INPROC_SERVER, None)
        return interface.QueryInterface(endpoint_volume)

    def get_level(self) -> float:
        return float(self._endpoint().GetMasterVolumeLevelScalar())

    def set_level(self, level: float) -> None:
        self._endpoint().SetMasterVolumeLevelScalar(max(0.0, min(1.0, level)), None)

    def get_mute(self) -> bool:
        return bool(self._endpoint().GetMute())

    def set_mute(self, muted: bool) -> None:
        self._endpoint().SetMute(1 if muted else 0, None)


class VolumeControl:
    def __init__(self, backend: VolumeBackend | None = None, audit: AuditLogger | None = None):
        self.backend = backend or WindowsVolumeBackend()
        self.audit = audit or NullAuditLogger()

    def _guard(self, fn):
        try:
            return fn()
        except ToolExecutionError:
            raise
        except Exception as exc:
            raise ToolExecutionError("I couldn't reach the Windows audio device") from exc

    def set_volume(self, params: dict[str, Any]) -> str:
        level = params["level"]

        def run():
            self.backend.set_level(level / 100)
            if level > 0 and self.backend.get_mute():
                self.backend.set_mute(False)
            return f"Volume set to {level}%."

        return self._guard(run)

    def change_volume(self, params: dict[str, Any]) -> str:
        step = params.get("step", 10)
        sign = 1 if params["direction"].lower() == "up" else -1

        def run():
            current = round(self.backend.get_level() * 100)
            new = max(0, min(100, current + sign * step))
            self.backend.set_level(new / 100)
            if sign > 0 and self.backend.get_mute():
                self.backend.set_mute(False)
            return f"Volume {'up' if sign > 0 else 'down'} to {new}%."

        return self._guard(run)

    def mute(self, params: dict[str, Any]) -> str:
        muted = params["muted"]

        def run():
            self.backend.set_mute(muted)
            return "Muted." if muted else "Unmuted."

        return self._guard(run)

    def register(self, executor: ToolExecutor) -> None:
        executor.register("set_volume", self.set_volume)
        executor.register("change_volume", self.change_volume)
        executor.register("mute", self.mute)


def is_windows() -> bool:
    return sys.platform == "win32"


# ----------------------------------------------------------------------------
# Power: lock screen, sleep, shutdown/restart
# ----------------------------------------------------------------------------


class PowerBackend(Protocol):
    def lock(self) -> None: ...

    def sleep(self) -> None: ...

    def schedule_shutdown(self, restart: bool, delay_s: int, message: str) -> None: ...

    def abort_shutdown(self) -> bool: ...


class WindowsPowerBackend:
    def lock(self) -> None:
        import ctypes

        if not ctypes.windll.user32.LockWorkStation():
            raise OSError("LockWorkStation failed")

    def sleep(self) -> None:
        import ctypes

        # SetSuspendState(hibernate=False, force=False, wakeup_events_disabled=False):
        # a normal sleep that apps can veto; no admin rights needed.
        if not ctypes.windll.powrprof.SetSuspendState(False, False, False):
            raise OSError("SetSuspendState failed")

    def schedule_shutdown(self, restart: bool, delay_s: int, message: str) -> None:
        # No /f: applications close normally and can ask to save.
        code = _run_shutdown_exe(["/r" if restart else "/s", "/t", str(int(delay_s)), "/c", message])
        if code != 0:
            raise OSError(f"shutdown.exe returned {code}")

    def abort_shutdown(self) -> bool:
        return _run_shutdown_exe(["/a"]) == 0


def _shutdown_exe() -> str:
    import ctypes

    buffer = ctypes.create_unicode_buffer(260)
    if not ctypes.windll.kernel32.GetSystemDirectoryW(buffer, 260):
        raise OSError("could not locate the Windows system directory")
    return buffer.value + "\\shutdown.exe"


def _run_shutdown_exe(args: list[str]) -> int:
    from jarvis.tools.application_launcher import sanitized_environment

    completed = subprocess.run(
        [_shutdown_exe(), *args], shell=False, env=sanitized_environment(),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10,
    )
    return completed.returncode


SHUTDOWN_DELAY_S = 30


@dataclass(frozen=True)
class ScheduledPower:
    restart: bool
    deadline: float

    @property
    def kind(self) -> str:
        return "restart" if self.restart else "shutdown"


class PowerControl:
    def __init__(
        self,
        backend: PowerBackend | None = None,
        audit: AuditLogger | None = None,
        clock: Callable[[], float] = time.monotonic,
        delay_s: int = SHUTDOWN_DELAY_S,
    ):
        self.backend = backend or WindowsPowerBackend()
        self.audit = audit or NullAuditLogger()
        self._clock = clock
        self.delay_s = delay_s
        self._scheduled: ScheduledPower | None = None

    @property
    def scheduled(self) -> ScheduledPower | None:
        if self._scheduled and self._clock() > self._scheduled.deadline + 5:
            self._scheduled = None
        return self._scheduled

    def _schedule(self, restart: bool) -> str:
        # Reached only via run_confirmed() after the user confirmed.
        kind = "restart" if restart else "shut down"
        if self.scheduled is not None:
            raise ToolExecutionError(f"a {self.scheduled.kind} is already scheduled")
        message = (
            f"JARVIS will {kind} this PC in {self.delay_s} seconds as you confirmed. "
            "Cancel it in JARVIS or say 'cancel'."
        )
        try:
            self.backend.schedule_shutdown(restart, self.delay_s, message)
        except Exception as exc:
            raise ToolExecutionError(f"Windows refused to {kind}") from exc
        self._scheduled = ScheduledPower(restart, self._clock() + self.delay_s)
        self.audit.record("power_scheduled", kind=self._scheduled.kind, delay_s=self.delay_s)
        return f"{'Restarting' if restart else 'Shutting down'} in {self.delay_s} seconds. Save your work, or say cancel."

    def shutdown_computer(self, params: dict[str, Any]) -> str:
        return self._schedule(restart=False)

    def restart_computer(self, params: dict[str, Any]) -> str:
        return self._schedule(restart=True)

    def cancel_shutdown(self, params: dict[str, Any] | None = None) -> str:
        scheduled = self.scheduled
        if scheduled is None:
            return "There's no shutdown or restart scheduled by me."
        try:
            aborted = self.backend.abort_shutdown()
        except Exception as exc:
            raise ToolExecutionError("I couldn't cancel it. Run 'shutdown /a' quickly!") from exc
        if not aborted:
            raise ToolExecutionError("Windows didn't accept the cancellation. Run 'shutdown /a' quickly!")
        self._scheduled = None
        self.audit.record("power_cancelled", kind=scheduled.kind)
        return f"The {scheduled.kind} is cancelled."

    def lock_screen(self, params: dict[str, Any]) -> str:
        try:
            self.backend.lock()
        except Exception as exc:
            raise ToolExecutionError("Windows wouldn't lock the screen") from exc
        self.audit.record("screen_locked")
        return "Screen locked."

    def sleep_computer(self, params: dict[str, Any]) -> str:
        # Reached only via run_confirmed() after the user confirmed.
        self.audit.record("sleep_requested")
        try:
            self.backend.sleep()
        except Exception as exc:
            raise ToolExecutionError("Windows declined to sleep") from exc
        return "Welcome back."

    def register(self, executor: ToolExecutor) -> None:
        executor.register("lock_screen", self.lock_screen)
        executor.register("sleep_computer", self.sleep_computer)
        executor.register("shutdown_computer", self.shutdown_computer)
        executor.register("restart_computer", self.restart_computer)
        executor.register("cancel_shutdown", self.cancel_shutdown)
