"""Filesystem permission policy - deny by default.

JARVIS has no general file-browsing capability. Any feature that touches a
file on the user's behalf must first call :meth:`FilesystemPolicy.check`.

Rules, in order:
1. Malformed or unusual paths are rejected: empty, null bytes, wildcards, UNC
   network shares, device paths, NTFS alternate data streams.
2. The path is fully resolved (``..``, symlinks, junctions) before checking.
3. Protected locations are always denied, even inside an allowed folder:
   database installs and data directories, database configs and credentials,
   browser profiles, Windows credential stores, password managers, SSH/GPG/
   cloud keys, ``.env`` and key/certificate files.
4. Otherwise the path must be inside an explicitly allowed folder for the
   requested mode (read or write). The default allows nothing.

JARVIS's own data files (memory DB, reminders, audit log) are opened directly
by those components using fixed paths. They do not go through this policy.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from enum import Enum


class AccessMode(str, Enum):
    READ = "read"
    WRITE = "write"


@dataclass(frozen=True)
class FsDecision:
    allowed: bool
    reason: str
    resolved: str | None = None


# Patterns are matched against the resolved path, lower-cased, with forward
# slashes, e.g. "c:/users/me/appdata/roaming/pgadmin/pgadmin4.db".
PROTECTED_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (label, re.compile(pattern))
    for label, pattern in [
        # Databases: installs, data dirs, tools' own storage
        ("database directory", r"/(postgresql|postgres|pgsql|pgdata|pgadmin[^/]*|mongodb[^/]*|mongo[^/]*|\.mongodb|mongosh|mysql|mariadb|redis|dbeaver[^/]*|datagrip[^/]*)(/|$)"),
        ("database directory", r"/(data/db|var/lib/postgresql|var/lib/mongodb)(/|$)"),
        ("database config or credentials", r"/(pgpass\.conf|\.pgpass|pg_hba\.conf|pg_ident\.conf|postgresql(\.auto)?\.conf|mongod\.(cfg|conf)|\.mongorc\.js|\.mongoshrc\.js|\.psqlrc|\.my\.cnf|my\.ini)$"),
        ("database file", r"\.(mdf|ldf|ndf|bson|wt|dump|bak|sql|sqlite3?|db)$"),
        # Browser profiles
        ("browser profile", r"/appdata/(local|roaming)/(google/chrome|microsoft/edge|bravesoftware|mozilla|opera software|vivaldi|chromium)(/|$)"),
        # Windows credential stores
        ("credential store", r"/appdata/(roaming|local)/microsoft/(credentials|protect|crypto|vault|systemcertificates)(/|$)"),
        ("credential store", r"^[a-z]:/windows/system32/config(/|$)"),
        # Password managers
        ("password manager", r"/(keepass[^/]*|keepassxc|1password|bitwarden|lastpass|dashlane|enpass)(/|$)"),
        # Keys and secrets
        ("SSH/GPG/cloud keys", r"/(\.ssh|\.gnupg|\.aws|\.azure|\.kube|\.docker|\.gcloud|\.config/gcloud)(/|$)"),
        ("secret file", r"/\.env(\.[^/]*)?$"),
        ("secret file", r"\.(pem|key|pfx|p12|ppk|kdbx?|keychain|jks|keystore|asc|gpg)$"),
        ("secret file", r"/(id_rsa|id_dsa|id_ecdsa|id_ed25519)[^/]*$"),
        ("secret file", r"/(credentials|secrets?)(\.[a-z]+)?$"),
        ("secret file", r"/(\.netrc|_netrc|\.git-credentials|\.npmrc|\.pypirc)$"),
    ]
)

_DRIVE = re.compile(r"^[a-zA-Z]:")


def _normalize(path: str) -> str:
    return os.path.normcase(path).replace("\\", "/")


def _is_within(child: str, root: str) -> bool:
    root = root.rstrip("/")
    return child == root or child.startswith(root + "/")


class FilesystemPolicy:
    def __init__(
        self,
        read_roots: list[str] | None = None,
        write_roots: list[str] | None = None,
    ):
        self._roots: dict[AccessMode, list[str]] = {AccessMode.READ: [], AccessMode.WRITE: []}
        for root in read_roots or []:
            self._add_root(root, AccessMode.READ)
        for root in write_roots or []:
            self._add_root(root, AccessMode.WRITE)
            self._add_root(root, AccessMode.READ)  # write implies read

    def _add_root(self, root: str, mode: AccessMode) -> None:
        decision = self._precheck(root)
        if decision is not None:
            raise ValueError(f"cannot allow folder {root!r}: {decision.reason}")
        resolved = _normalize(os.path.realpath(root))
        if re.fullmatch(r"[a-z]:/?", resolved) or resolved in ("/", ""):
            raise ValueError("cannot allow an entire drive")
        label = self._protected_label(resolved)
        if label:
            raise ValueError(f"cannot allow folder {root!r}: it is a protected {label}")
        self._roots[mode].append(resolved)

    @staticmethod
    def _precheck(path: object) -> FsDecision | None:
        if not isinstance(path, (str, os.PathLike)):
            return FsDecision(False, "path must be a string")
        text = os.fspath(path)
        if not isinstance(text, str) or not text.strip():
            return FsDecision(False, "empty path")
        if "\x00" in text:
            return FsDecision(False, "path contains a null byte")
        if any(ch in text for ch in "*?<>|\""):
            return FsDecision(False, "wildcards and special characters are not allowed")
        if text.startswith(("\\\\", "//")):
            return FsDecision(False, "network and device paths are not allowed")
        if ":" in _DRIVE.sub("", text, count=1):
            return FsDecision(False, "alternate data streams are not allowed")
        for part in re.split(r"[\\/]", text)[1:]:
            if part and (part != part.rstrip(" .") and part not in (".", "..")):
                return FsDecision(False, "path components ending in dots or spaces are not allowed")
            if re.search(r"~\d", part):
                return FsDecision(False, "8.3 short names are not allowed; use the full path")
        if not re.match(r"^[a-zA-Z]:[\\/]", text):
            # Rejects relative and drive-relative ("C:foo") paths, whose meaning
            # depends on the current directory.
            return FsDecision(False, "only absolute local paths are allowed")
        return None

    @staticmethod
    def _protected_label(normalized: str) -> str | None:
        for label, pattern in PROTECTED_PATTERNS:
            if pattern.search(normalized):
                return label
        return None

    def check(self, path: str | os.PathLike[str], mode: AccessMode = AccessMode.READ) -> FsDecision:
        pre = self._precheck(path)
        if pre is not None:
            return pre
        try:
            resolved = os.path.realpath(os.fspath(path))
        except (OSError, ValueError) as exc:
            return FsDecision(False, f"path could not be resolved: {exc}")
        normalized = _normalize(resolved)

        label = self._protected_label(normalized)
        if label:
            return FsDecision(False, f"access to {label} is permanently blocked", resolved)

        for root in self._roots[AccessMode(mode)]:
            if _is_within(normalized, root):
                return FsDecision(True, "inside an approved folder", resolved)
        return FsDecision(False, f"{AccessMode(mode).value} access not approved for this location", resolved)

    def allowed_roots(self, mode: AccessMode = AccessMode.READ) -> list[str]:
        return list(self._roots[mode])

    @classmethod
    def from_config(cls, config) -> "FilesystemPolicy":
        return cls(config.allowed_read_folders, config.allowed_write_folders)


def is_protected(path: str | os.PathLike[str]) -> bool:
    """True if the path points at a permanently protected location."""
    return FilesystemPolicy._protected_label(_normalize(os.path.realpath(path))) is not None
