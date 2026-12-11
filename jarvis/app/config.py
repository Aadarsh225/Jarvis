"""Configuration loading.

The security policy lives in ``config/security_policy.json`` (committed
defaults). Personal additions, such as extra approved apps or folders, go in
``config/security_policy.local.json``, which is git-ignored and merged on top.
The AI has no tool that can write either file.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"
DATA_DIR = PROJECT_ROOT / "data"
DEFAULT_POLICY = CONFIG_DIR / "security_policy.json"
LOCAL_POLICY = CONFIG_DIR / "security_policy.local.json"


@dataclass
class SecurityPolicyConfig:
    applications: dict[str, dict] = field(default_factory=dict)
    allowed_read_folders: list[str] = field(default_factory=list)
    allowed_write_folders: list[str] = field(default_factory=list)
    search_url: str = "https://duckduckgo.com/?q={query}"


def _read_json(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name} must contain a JSON object")
    return data


def load_security_policy(
    default_path: Path = DEFAULT_POLICY, local_path: Path = LOCAL_POLICY
) -> SecurityPolicyConfig:
    base = _read_json(default_path)
    local = _read_json(local_path)

    applications = dict(base.get("applications", {}))
    applications.update(local.get("applications", {}))

    def folders(key: str) -> list[str]:
        values = list(base.get(key, [])) + list(local.get(key, []))
        return [os.path.expandvars(v) for v in values if isinstance(v, str)]

    return SecurityPolicyConfig(
        applications=applications,
        allowed_read_folders=folders("allowed_read_folders"),
        allowed_write_folders=folders("allowed_write_folders"),
        search_url=local.get("search_url", base.get("search_url", SecurityPolicyConfig.search_url)),
    )
