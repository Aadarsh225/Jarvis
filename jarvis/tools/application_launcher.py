"""Launch approved applications and close the ones JARVIS opened.

- Only allowlisted entries are launched, by their configured absolute path,
  with no arguments and without a shell.
- The resolved executable is checked against the denylist again, so a
  symlink can't point an approved name at a forbidden program.
- Launched programs get a copy of the environment with secrets removed
  (e.g. ANTHROPIC_API_KEY).
- Closing is graceful: JARVIS posts WM_CLOSE to the app's windows, the same
  as clicking X, so the app can ask to save. It never kills processes, and
  only touches processes it started itself.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from typing import Any, Callable

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.application_allowlist import ApplicationAllowlist, denial_reason
from jarvis.tools.executor import ToolExecutionError, ToolExecutor

_SECRET_ENV = re.compile(
    r"(?i)(KEY|TOKEN|SECRET|PASSWORD|PASSWD|PWD|CREDENTIAL|ANTHROPIC|^JARVIS_|URI|URL|CONN|AUTH|DSN"
    r"|(^|_)PAT(_|$)|DATABASE|MONGO|POSTGRES|PG(HOST|USER|PASSWORD|DATABASE|PASSFILE|SERVICE))"
)


def sanitized_environment(env: dict[str, str] | None = None) -> dict[str, str]:
    source = dict(os.environ if env is None else env)
    return {k: v for k, v in source.items() if not _SECRET_ENV.search(k)}


def post_close_to_windows(pid: int) -> int:
    """Post WM_CLOSE to every visible top-level window owned by ``pid``. Returns the count."""
    if sys.platform != "win32":
        return 0
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    WM_CLOSE = 0x0010
    count = 0

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def callback(hwnd, _):
        nonlocal count
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(hwnd):
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
            count += 1
        return True

    user32.EnumWindows(callback, 0)
    return count


class ApplicationLauncher:
    def __init__(
        self,
        allowlist: ApplicationAllowlist,
        audit: AuditLogger | None = None,
        popen: Callable[..., Any] = subprocess.Popen,
        file_exists: Callable[[str], bool] = os.path.isfile,
        realpath: Callable[[str], str] = os.path.realpath,
        close_windows: Callable[[int], int] = post_close_to_windows,
    ):
        self.allowlist = allowlist
        self.audit = audit or NullAuditLogger()
        self._popen = popen
        self._exists = file_exists
        self._realpath = realpath
        self._close_windows = close_windows
        self._launched: dict[str, list[Any]] = {}

    def launch(self, params: dict[str, Any]) -> str:
        entry = self.allowlist.get(params["app"])  # validated id, not a name
        if entry is None:
            raise ToolExecutionError("that application is not approved")
        resolved = self._realpath(entry.path)
        reason = denial_reason(resolved)
        if reason:
            self.audit.record("launch_blocked", app=entry.app_id, reason=reason)
            raise ToolExecutionError("the approved path points at a forbidden program")
        if not self._exists(resolved):
            raise ToolExecutionError(f"{entry.name} isn't installed at the configured location")
        try:
            process = self._popen(
                [resolved],
                shell=False,
                cwd=os.path.dirname(resolved),
                env=sanitized_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
        except OSError as exc:
            raise ToolExecutionError(f"Windows couldn't start {entry.name}") from exc
        self._launched.setdefault(entry.app_id, []).append(process)
        self.audit.record("app_launched", app=entry.app_id, pid=getattr(process, "pid", None))
        return f"Opened {entry.name}."

    def close(self, params: dict[str, Any]) -> str:
        entry = self.allowlist.get(params["app"])
        if entry is None:
            raise ToolExecutionError("that application is not approved")
        processes = [p for p in self._launched.get(entry.app_id, []) if p.poll() is None]
        self._launched[entry.app_id] = processes
        if not processes:
            return (
                f"I don't have a running copy of {entry.name} that I opened myself, so I'll leave it alone."
                " Some Windows apps hand off to another process when they start; please close it yourself."
            )
        windows = sum(self._close_windows(p.pid) for p in processes)
        self.audit.record("app_close_requested", app=entry.app_id, windows=windows)
        if windows == 0:
            return f"{entry.name} has no open windows I can close. Please close it yourself."
        return f"Asked {entry.name} to close. It may ask you to save first."

    def launched_apps(self) -> list[str]:
        return [app for app, procs in self._launched.items() if any(p.poll() is None for p in procs)]

    def register(self, executor: ToolExecutor) -> None:
        executor.register("launch_app", self.launch)
        executor.register("close_app", self.close)
