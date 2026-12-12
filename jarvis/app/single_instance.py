"""Allow only one JARVIS at a time, so two copies never listen at once.

Uses a named Windows mutex in the user's own session ("Local\\"). It is
released automatically when JARVIS exits or Windows shuts down.
"""

from __future__ import annotations

import ctypes
import sys

ERROR_ALREADY_EXISTS = 183
MUTEX_NAME = "Local\\JARVIS-Desktop-Assistant"


class SingleInstance:
    def __init__(self, name: str = MUTEX_NAME):
        self._handle = None
        self.already_running = False
        if sys.platform != "win32":
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.restype = ctypes.c_void_p
        self._kernel32 = kernel32
        self._handle = kernel32.CreateMutexW(None, False, name)
        self.already_running = ctypes.get_last_error() == ERROR_ALREADY_EXISTS

    def release(self) -> None:
        if self._handle:
            self._kernel32.CloseHandle(ctypes.c_void_p(self._handle))
            self._handle = None


class _PowerThrottlingState(ctypes.Structure):
    _fields_ = [("Version", ctypes.c_ulong), ("ControlMask", ctypes.c_ulong), ("StateMask", ctypes.c_ulong)]


def keep_responsive_in_background() -> bool:
    """Ask Windows not to throttle JARVIS (EcoQoS) while its window is hidden.

    Without this, Windows 11 may slow a background app, so speech recognition
    and replies lag after the window is closed to the tray. Needs no admin rights.
    """
    if sys.platform != "win32":
        return False
    try:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        state = _PowerThrottlingState(1, 0x1, 0)  # EXECUTION_SPEED: managed by us, throttling off
        process_power_throttling = 4  # PROCESS_INFORMATION_CLASS.ProcessPowerThrottling
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        ok = kernel32.SetProcessInformation(
            ctypes.c_void_p(kernel32.GetCurrentProcess()), process_power_throttling,
            ctypes.byref(state), ctypes.sizeof(state),
        )
        return bool(ok)
    except Exception:
        return False
