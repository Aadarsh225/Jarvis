"""Capability permissions.

Each tool action needs one capability. Capabilities can be switched on or off
in settings. FORBIDDEN capabilities are listed so they can be named and
refused explicitly, but no code path can enable them.
"""

from __future__ import annotations

from enum import Enum


class Permission(str, Enum):
    TIME = "time"
    REMINDERS = "reminders"
    APP_LAUNCH = "app_launch"
    APP_CLOSE = "app_close"
    VOLUME = "volume"
    LOCK_SCREEN = "lock_screen"
    POWER = "power"  # sleep / shutdown / restart (always also need confirmation)
    WEB_SEARCH = "web_search"
    MEMORY_WRITE = "memory_write"
    FILE_READ = "file_read"

    # Never grantable.
    SHELL_EXEC = "shell_exec"
    CODE_EXEC = "code_exec"
    DATABASE_ACCESS = "database_access"
    NETWORK_SCAN = "network_scan"
    ADMIN_ELEVATION = "admin_elevation"
    SECURITY_SETTINGS = "security_settings"
    FILE_DELETE = "file_delete"


FORBIDDEN: frozenset[Permission] = frozenset(
    {
        Permission.SHELL_EXEC,
        Permission.CODE_EXEC,
        Permission.DATABASE_ACCESS,
        Permission.NETWORK_SCAN,
        Permission.ADMIN_ELEVATION,
        Permission.SECURITY_SETTINGS,
        Permission.FILE_DELETE,
    }
)

DEFAULT_ENABLED: frozenset[Permission] = frozenset(
    {
        Permission.TIME,
        Permission.REMINDERS,
        Permission.APP_LAUNCH,
        Permission.APP_CLOSE,
        Permission.VOLUME,
        Permission.LOCK_SCREEN,
        Permission.POWER,
        Permission.WEB_SEARCH,
        Permission.MEMORY_WRITE,
        # FILE_READ is off by default; the user turns it on and approves folders.
    }
)


class PermissionError_(PermissionError):
    """Raised when trying to grant a forbidden capability."""


class PermissionManager:
    def __init__(self, enabled: set[Permission] | frozenset[Permission] | None = None):
        self._enabled: set[Permission] = set()
        for permission in DEFAULT_ENABLED if enabled is None else enabled:
            self.enable(permission)

    def enable(self, permission: Permission) -> None:
        permission = Permission(permission)
        if permission in FORBIDDEN:
            raise PermissionError_(f"'{permission.value}' can never be granted to JARVIS")
        self._enabled.add(permission)

    def disable(self, permission: Permission) -> None:
        self._enabled.discard(Permission(permission))

    def is_enabled(self, permission: Permission) -> bool:
        permission = Permission(permission)
        return permission not in FORBIDDEN and permission in self._enabled

    def enabled(self) -> frozenset[Permission]:
        return frozenset(self._enabled)
