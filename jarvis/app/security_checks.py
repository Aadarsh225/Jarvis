"""Start-up safety checks."""

from __future__ import annotations

import os
import sys


def running_as_admin() -> bool:
    """True if this process has administrator (Windows) or root (POSIX) rights."""
    if sys.platform == "win32":
        try:
            import ctypes

            return bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            return False  # cannot determine; elevated APIs are never used anyway
    return hasattr(os, "geteuid") and os.geteuid() == 0


ADMIN_REFUSAL = (
    "JARVIS will not run with administrator rights.\n\n"
    "Please close this window and start JARVIS normally (not 'Run as administrator')."
)
