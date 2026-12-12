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
