"""Registers the concrete tool handlers with the executor."""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.app.config import DATA_DIR
from jarvis.audit.audit_logger import AuditLogger
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.tools.application_launcher import ApplicationLauncher
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.reminders import ReminderManager
from jarvis.tools.system_control import PowerControl, VolumeControl


@dataclass
class Tools:
    launcher: ApplicationLauncher
    volume: VolumeControl
    reminders: ReminderManager
    power: PowerControl


JARVIS_DB = DATA_DIR / "jarvis.db"


def register_default_tools(
    executor: ToolExecutor, allowlist: ApplicationAllowlist, audit: AuditLogger, db_path=JARVIS_DB
) -> Tools:
    launcher = ApplicationLauncher(allowlist, audit)
    launcher.register(executor)
    volume = VolumeControl(audit=audit)
    volume.register(executor)
    reminders = ReminderManager(db_path, audit)
    reminders.register(executor)
    power = PowerControl(audit=audit)
    power.register(executor)
    return Tools(launcher=launcher, volume=volume, reminders=reminders, power=power)
