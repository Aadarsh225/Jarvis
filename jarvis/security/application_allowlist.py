"""Application allowlist.

JARVIS can only launch applications that are explicitly listed in the
security policy. The AI refers to an application by its *id* or an alias. It
never supplies a path or command-line arguments.

A hard-coded denylist sits on top of the allowlist. Database tools, shells,
script interpreters and system-administration tools are rejected even if
someone adds them to the configuration by mistake.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import PureWindowsPath

# Substrings that mark an application as forbidden wherever they appear in
# its id, name, aliases or path (case-insensitive).
DENIED_KEYWORDS: tuple[str, ...] = (
    # Databases and database tools - JARVIS must never touch them.
    "pgadmin", "postgres", "psql", "pg_ctl", "pg_dump", "pg_restore",
    "mongo", "compass", "studio3t", "robo3t", "nosqlbooster",
    "dbeaver", "datagrip", "heidisql", "navicat", "tableplus", "beekeeper",
    "sqlcmd", "ssms", "sqlserver", "mysql", "mariadb", "sqlite", "redis",
    "azuredatastudio", "database", "oracle", "toad",
    # Credential / password managers
    "keepass", "1password", "bitwarden", "lastpass", "dashlane", "credential",
)

# Executable basenames that are always forbidden: shells, interpreters,
# script hosts and system administration tools.
DENIED_EXECUTABLES: frozenset[str] = frozenset(
    {
        "cmd.exe", "powershell.exe", "pwsh.exe", "powershell_ise.exe", "wt.exe",
        "bash.exe", "sh.exe", "wsl.exe", "wslhost.exe", "conhost.exe",
        "python.exe", "pythonw.exe", "py.exe", "pyw.exe", "node.exe", "ruby.exe",
        "perl.exe", "java.exe", "javaw.exe",
        "wscript.exe", "cscript.exe", "mshta.exe", "rundll32.exe", "regsvr32.exe",
        "regedit.exe", "reg.exe", "mmc.exe", "taskmgr.exe", "control.exe",
        "certutil.exe", "bitsadmin.exe", "msiexec.exe", "schtasks.exe", "at.exe",
        "net.exe", "net1.exe", "sc.exe", "netsh.exe", "wmic.exe", "gpedit.msc",
        "secpol.msc", "services.msc", "compmgmt.msc", "diskpart.exe", "format.com",
        "bcdedit.exe", "vssadmin.exe", "takeown.exe", "icacls.exe", "runas.exe",
        "curl.exe", "ftp.exe", "tftp.exe", "ssh.exe", "scp.exe", "telnet.exe",
        "nmap.exe", "explorer.exe", "windowsterminal.exe", "mstsc.exe", "msbuild.exe",
        "forfiles.exe", "hh.exe", "cmstp.exe", "installutil.exe", "regasm.exe", "regsvcs.exe",
        "odbcconf.exe", "pcalua.exe", "scriptrunner.exe", "msdt.exe", "bash", "wscript", "cscript",
    }
)

_VALID_ID = re.compile(r"^[a-z0-9][a-z0-9_\-]{0,63}$")


class AllowlistError(ValueError):
    """Raised for an invalid application entry."""


@dataclass(frozen=True)
class AppEntry:
    app_id: str
    name: str
    path: str
    aliases: tuple[str, ...] = field(default_factory=tuple)

    @property
    def executable(self) -> str:
        return PureWindowsPath(self.path).name.lower()


def denial_reason(*texts: str) -> str | None:
    """Return why the given identifiers are forbidden, or None if they look fine."""
    for text in texts:
        lowered = text.lower()
        for keyword in DENIED_KEYWORDS:
            if keyword in lowered:
                return f"'{text}' matches forbidden keyword '{keyword}'"
        base = PureWindowsPath(lowered).name
        if base in DENIED_EXECUTABLES or f"{base}.exe" in DENIED_EXECUTABLES:
            return f"'{text}' is a forbidden executable"
    return None


def _normalize(name: str) -> str:
    return " ".join(name.lower().strip().split())


class ApplicationAllowlist:
    """Resolve application names to approved, non-forbidden entries."""

    def __init__(self, entries: dict[str, dict] | None = None):
        self._entries: dict[str, AppEntry] = {}
        self._lookup: dict[str, str] = {}
        self.rejected: dict[str, str] = {}
        for app_id, spec in (entries or {}).items():
            try:
                self._add(app_id, spec)
            except AllowlistError as exc:
                self.rejected[str(app_id)] = str(exc)

    def _add(self, app_id: str, spec: dict) -> None:
        if not isinstance(app_id, str) or not _VALID_ID.match(app_id):
            raise AllowlistError(f"invalid application id {app_id!r}")
        if not isinstance(spec, dict):
            raise AllowlistError("entry must be an object")
        name = spec.get("name", app_id)
        raw_path = spec.get("path")
        aliases = spec.get("aliases", [])
        if not isinstance(name, str) or not isinstance(raw_path, str):
            raise AllowlistError("name and path must be strings")
        if not isinstance(aliases, list) or not all(isinstance(a, str) for a in aliases):
            raise AllowlistError("aliases must be a list of strings")

        path = os.path.expandvars(raw_path)
        win_path = PureWindowsPath(path)
        if not win_path.is_absolute() or path.startswith(("\\\\", "//")):
            raise AllowlistError("path must be an absolute local path")
        if win_path.suffix.lower() != ".exe":
            raise AllowlistError("only .exe files can be allowlisted")

        reason = denial_reason(app_id, name, path, *aliases)
        if reason:
            raise AllowlistError(f"forbidden application: {reason}")

        entry = AppEntry(app_id, name, path, tuple(_normalize(a) for a in aliases))
        keys = {_normalize(k) for k in (app_id, name, *entry.aliases)}
        clashes = sorted(k for k in keys if k in self._lookup)
        if clashes:
            raise AllowlistError(f"name or alias already used by another app: {', '.join(clashes)}")
        self._entries[app_id] = entry
        for key in keys:
            self._lookup[key] = app_id

    def resolve(self, requested: str) -> AppEntry | None:
        """Exact id/name/alias match only. Never interprets input as a path."""
        if not isinstance(requested, str):
            return None
        if denial_reason(requested):
            return None
        app_id = self._lookup.get(_normalize(requested))
        return self._entries.get(app_id) if app_id else None

    def get(self, app_id: str) -> AppEntry | None:
        """Exact lookup by id (used after validation has resolved the name)."""
        return self._entries.get(app_id) if isinstance(app_id, str) else None

    def entries(self) -> list[AppEntry]:
        return list(self._entries.values())
