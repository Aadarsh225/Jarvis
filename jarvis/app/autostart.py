"""Start JARVIS when the user signs in to Windows (optional, off by default).

This puts a normal shortcut (JARVIS.lnk) in the user's own Startup folder,
%APPDATA%\\Microsoft\\Windows\\Start Menu\\Programs\\Startup. That needs no
administrator rights, registry keys, services or scheduled tasks. It can be
switched off in Settings, or by deleting the shortcut. The shortcut starts
JARVIS's own pythonw.exe with main.py and --startup (start quietly in the tray).

Only the user can turn this on, from the Settings window. The AI has no tool for it.
"""

from __future__ import annotations

import os
from pathlib import Path

from jarvis.app.config import PROJECT_ROOT

SHORTCUT_NAME = "JARVIS.lnk"
STARTUP_ARG = "--startup"


class AutostartError(Exception):
    pass


def startup_folder() -> Path:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        raise AutostartError("Can't find your Windows Startup folder (APPDATA is not set).")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def launcher_paths(root: Path = PROJECT_ROOT) -> tuple[Path, Path]:
    """(pythonw.exe, main.py) of this JARVIS install."""
    return root / ".venv" / "Scripts" / "pythonw.exe", root / "main.py"


class Autostart:
    def __init__(self, folder: Path | None = None, root: Path = PROJECT_ROOT):
        self._folder = folder
        self.root = root

    @property
    def shortcut(self) -> Path:
        return (self._folder or startup_folder()) / SHORTCUT_NAME

    def is_enabled(self) -> bool:
        try:
            return self.shortcut.exists()
        except AutostartError:
            return False

    def enable(self) -> Path:
        pythonw, main = launcher_paths(self.root)
        if not pythonw.exists() or not main.exists():
            raise AutostartError("JARVIS isn't fully installed (.venv or main.py missing).")
        shortcut = self.shortcut
        shortcut.parent.mkdir(parents=True, exist_ok=True)
        _write_shortcut(shortcut, pythonw, f'"{main}" {STARTUP_ARG}', self.root)
        return shortcut

    def disable(self) -> None:
        try:
            self.shortcut.unlink(missing_ok=True)
        except AutostartError:
            pass

    def set_enabled(self, enabled: bool) -> None:
        self.enable() if enabled else self.disable()


def _write_shortcut(path: Path, target: Path, arguments: str, workdir: Path) -> None:
    """Create a .lnk file through the Windows ShellLink COM object."""
    try:
        import comtypes
        from comtypes.client import CreateObject
        from comtypes.persist import IPersistFile
        from comtypes.shelllink import IShellLinkW, ShellLink

        comtypes.CoInitialize()
        link = CreateObject(ShellLink, interface=IShellLinkW)
        link.SetPath(str(target))
        link.SetArguments(arguments)
        link.SetWorkingDirectory(str(workdir))
        link.SetDescription("JARVIS desktop assistant")
        link.QueryInterface(IPersistFile).Save(str(path), True)
    except Exception as exc:
        raise AutostartError(f"Couldn't create the startup shortcut: {exc}") from exc

