"""Registers the concrete tool handlers with the executor."""

from __future__ import annotations

from dataclasses import dataclass

from jarvis.app.config import DATA_DIR
from jarvis.audit.audit_logger import AuditLogger
from jarvis.memory.memory_manager import MemoryManager
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.tools.application_launcher import ApplicationLauncher
from jarvis.tools.executor import ToolExecutor
from jarvis.tools.reminders import ReminderManager
from jarvis.tools.system_control import PowerControl, VolumeControl
from jarvis.tools.web_search import DEFAULT_TEMPLATE, WebSearch


@dataclass
class Tools:
    launcher: ApplicationLauncher
    volume: VolumeControl
    reminders: ReminderManager
    power: PowerControl
    web_search: WebSearch
    memory: MemoryManager


JARVIS_DB = DATA_DIR / "jarvis.db"


def register_default_tools(
    executor: ToolExecutor,
    allowlist: ApplicationAllowlist,
    audit: AuditLogger,
    db_path=JARVIS_DB,
    search_url: str = DEFAULT_TEMPLATE,
) -> Tools:
    launcher = ApplicationLauncher(allowlist, audit)
    launcher.register(executor)
    volume = VolumeControl(audit=audit)
    volume.register(executor)
    reminders = ReminderManager(db_path, audit)
    reminders.register(executor)
    power = PowerControl(audit=audit)
    power.register(executor)
    web_search = WebSearch(search_url, audit)
    web_search.register(executor)
    memory = MemoryManager(db_path, audit)
    memory.register(executor)
    return Tools(launcher, volume, reminders, power, web_search, memory)
