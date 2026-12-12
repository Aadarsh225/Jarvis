"""Action validator - the single gate between "something asked for an action"
and "an action runs".

The AI can only *request* actions from a fixed registry by name, with
parameters that must match a strict schema. Nothing the AI produces is passed
to a shell, an interpreter or ``os.system``. The validator checks, in order:

1. the action exists in the registry (no shell/code/database actions exist);
2. the capability it needs is enabled in the PermissionManager;
3. parameters: no unknown keys, required keys present, exact types, ranges,
   lengths, allowed choices, no control characters, no connection strings or
   secrets;
4. action-specific rules (e.g. the app must resolve in the allowlist).

The result says whether the action also needs user confirmation. The
validator never grants confirmation itself; see confirmation_manager.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.security.application_allowlist import ApplicationAllowlist, denial_reason
from jarvis.security.content_policy import memory_refusal_reason
from jarvis.security.permission_manager import Permission, PermissionManager


class RequestSource(str, Enum):
    AI = "ai"  # proposed by the language model
    USER = "user"  # issued directly by the user via a UI control


@dataclass(frozen=True)
class ParamSpec:
    type: type
    required: bool = True
    min_len: int = 1
    max_len: int = 200
    minimum: int | None = None
    maximum: int | None = None
    choices: tuple[str, ...] | None = None


@dataclass(frozen=True)
class ActionSpec:
    name: str
    permission: Permission
    description: str
    params: dict[str, ParamSpec] = field(default_factory=dict)
    requires_confirmation: bool = False


def _spec(name, permission, description, params=None, confirm=False) -> ActionSpec:
    return ActionSpec(name, permission, description, params or {}, confirm)


ACTION_REGISTRY: dict[str, ActionSpec] = {
    s.name: s
    for s in [
        _spec("get_time", Permission.TIME, "Tell the current date and time."),
        _spec(
            "set_reminder", Permission.REMINDERS, "Remind the user after a number of minutes.",
            {"message": ParamSpec(str, max_len=200),
             "in_minutes": ParamSpec(int, minimum=1, maximum=10080)},
        ),
        _spec("list_reminders", Permission.REMINDERS, "List pending reminders."),
        _spec(
            "cancel_reminder", Permission.REMINDERS, "Cancel a pending reminder by id.",
            {"reminder_id": ParamSpec(str, max_len=64)},
        ),
        _spec(
            "launch_app", Permission.APP_LAUNCH, "Open an approved application by name.",
            {"app": ParamSpec(str, max_len=64)},
        ),
        _spec(
            "close_app", Permission.APP_CLOSE, "Close an application that JARVIS opened.",
            {"app": ParamSpec(str, max_len=64)},
        ),
        _spec(
            "set_volume", Permission.VOLUME, "Set system volume to a percentage.",
            {"level": ParamSpec(int, minimum=0, maximum=100)},
        ),
        _spec(
            "change_volume", Permission.VOLUME, "Turn system volume up or down.",
            {"direction": ParamSpec(str, choices=("up", "down"), max_len=4),
             "step": ParamSpec(int, required=False, minimum=1, maximum=50)},
        ),
        _spec("mute", Permission.VOLUME, "Mute or unmute system audio.",
              {"muted": ParamSpec(bool)}),
        _spec("lock_screen", Permission.LOCK_SCREEN, "Lock the computer screen."),
        _spec("sleep_computer", Permission.POWER, "Put the computer to sleep.", confirm=True),
        _spec("shutdown_computer", Permission.POWER, "Shut down the computer.", confirm=True),
        _spec("restart_computer", Permission.POWER, "Restart the computer.", confirm=True),
        _spec("cancel_shutdown", Permission.POWER, "Cancel a shutdown or restart that JARVIS scheduled."),
        _spec(
            "web_search", Permission.WEB_SEARCH, "Open a web search in the default browser.",
            {"query": ParamSpec(str, max_len=300)},
        ),
        _spec(
            "remember", Permission.MEMORY_WRITE, "Save a fact to memory (the user must approve it).",
            {"fact": ParamSpec(str, max_len=500)}, confirm=True,
        ),
    ]
}

# Action names that signal an attempt at a forbidden capability. They are not
# in the registry either way; this only makes the refusal reason explicit.
_FORBIDDEN_NAME = re.compile(
    r"(?i)(shell|cmd|command|exec|eval|run_?code|python|powershell|script|terminal|"
    r"sql|query|database|\bdb\b|_db|db_|mongo|postgres|pgadmin|registry|regedit|"
    r"delete|remove_file|rm\b|format|scan|port|admin|elevat|sudo|runas|firewall|"
    r"defender|antivirus|read_file|write_file|list_dir|browse_files)"
)

# Control, format (zero-width, bidi override), line and paragraph separator characters.
_INVISIBLE_CATEGORIES = {"Cc", "Cf", "Zl", "Zp", "Co", "Cs"}


def normalize_text(value: str) -> str:
    """NFKC-normalise and collapse whitespace: the exact text that is shown and stored."""
    return " ".join(unicodedata.normalize("NFKC", value).split())


def has_invisible_characters(value: str) -> bool:
    return any(unicodedata.category(ch) in _INVISIBLE_CATEGORIES for ch in value)
_FORBIDDEN_CONTENT: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("a database connection string",
     re.compile(r"(?i)\b(postgres(ql)?|mongodb(\+srv)?|mysql|mssql|redis|jdbc:[a-z]+)://")),
    ("an API key or secret", re.compile(r"sk-ant-[A-Za-z0-9_\-]{8,}|(?i:password\s*[=:])")),
)


@dataclass(frozen=True)
class ToolRequest:
    action: Any
    params: Any = field(default_factory=dict)
    source: RequestSource = RequestSource.AI


@dataclass(frozen=True)
class ValidationResult:
    allowed: bool
    reason: str
    action: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    requires_confirmation: bool = False


class ActionValidator:
    def __init__(
        self,
        permissions: PermissionManager,
        allowlist: ApplicationAllowlist,
        audit: AuditLogger | None = None,
    ):
        self.permissions = permissions
        self.allowlist = allowlist
        self.audit = audit or NullAuditLogger()

    def validate(self, request: ToolRequest) -> ValidationResult:
        result = self._validate(request)
        self.audit.record(
            "action_validated" if result.allowed else "action_denied",
            action=str(getattr(request, "action", "<malformed>"))[:64],
            source=str(getattr(getattr(request, "source", None), "value", "unknown")),
            reason=result.reason,
            requires_confirmation=result.requires_confirmation,
        )
        return result

    def _validate(self, request: ToolRequest) -> ValidationResult:
        if not isinstance(request, ToolRequest):
            return ValidationResult(False, "malformed request")
        action = request.action
        if not isinstance(action, str) or action not in ACTION_REGISTRY:
            if isinstance(action, str) and _FORBIDDEN_NAME.search(action):
                return ValidationResult(False, f"'{action[:64]}' is a forbidden capability")
            return ValidationResult(False, "not an allowlisted action")
        spec = ACTION_REGISTRY[action]

        if not self.permissions.is_enabled(spec.permission):
            return ValidationResult(False, f"permission '{spec.permission.value}' is disabled", action)

        params = request.params
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return ValidationResult(False, "parameters must be an object", action)

        unknown = set(params) - set(spec.params)
        if unknown:
            return ValidationResult(False, f"unexpected parameters: {sorted(map(str, unknown))}", action)

        clean: dict[str, Any] = {}
        for name, pspec in spec.params.items():
            if name not in params:
                if pspec.required:
                    return ValidationResult(False, f"missing parameter '{name}'", action)
                continue
            error = self._check_param(name, params[name], pspec)
            if error:
                return ValidationResult(False, error, action)
            value = params[name]
            clean[name] = normalize_text(value) if isinstance(value, str) else value

        if action in ("launch_app", "close_app"):
            entry = self.allowlist.resolve(clean["app"])
            if entry is None:
                if denial_reason(clean["app"]):
                    reason = (
                        f"'{clean['app']}' is permanently blocked (database tools, shells, interpreters, "
                        "password managers and admin tools can never be opened by JARVIS, even via settings)"
                    )
                else:
                    reason = f"'{clean['app']}' is not an approved application"
                return ValidationResult(False, reason, action)
            clean["app"] = entry.app_id

        if action == "remember":
            refusal = memory_refusal_reason(clean["fact"])
            if refusal:
                return ValidationResult(False, refusal, action)

        return ValidationResult(True, "ok", action, clean, spec.requires_confirmation)

    @staticmethod
    def _check_param(name: str, value: Any, spec: ParamSpec) -> str | None:
        # bool is a subclass of int; require exact types.
        if type(value) is not spec.type:
            return f"parameter '{name}' must be {spec.type.__name__}"
        if spec.type is str:
            if has_invisible_characters(value):
                return f"parameter '{name}' contains control or invisible characters"
            stripped = normalize_text(value)
            if not (spec.min_len <= len(stripped) <= spec.max_len):
                return f"parameter '{name}' must be {spec.min_len}-{spec.max_len} characters"
            if spec.choices is not None and stripped.lower() not in spec.choices:
                return f"parameter '{name}' must be one of {list(spec.choices)}"
            for label, pattern in _FORBIDDEN_CONTENT:
                if pattern.search(stripped):
                    return f"parameter '{name}' contains {label}"
        if spec.type is int:
            if spec.minimum is not None and value < spec.minimum:
                return f"parameter '{name}' must be >= {spec.minimum}"
            if spec.maximum is not None and value > spec.maximum:
                return f"parameter '{name}' must be <= {spec.maximum}"
        return None


def tool_descriptions() -> list[dict[str, Any]]:
    """Registry summary for building the AI's tool definitions."""
    return [
        {
            "name": s.name,
            "description": s.description,
            "params": {k: {"type": v.type.__name__, "required": v.required} for k, v in s.params.items()},
            "requires_confirmation": s.requires_confirmation,
        }
        for s in ACTION_REGISTRY.values()
    ]
