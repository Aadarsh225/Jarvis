"""Registers the concrete tool handlers with the executor."""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.audit.audit_logger import AuditLogger
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.tools.application_launcher import ApplicationLauncher
from jarvis.tools.executor import ToolExecutor


@dataclass
class Tools:
    launcher: ApplicationLauncher


def register_default_tools(executor: ToolExecutor, allowlist: ApplicationAllowlist, audit: AuditLogger) -> Tools:
    launcher = ApplicationLauncher(allowlist, audit)
    launcher.register(executor)
    return Tools(launcher=launcher)
