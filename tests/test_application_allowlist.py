import json

import pytest

from jarvis.app.config import DEFAULT_POLICY, load_security_policy
from jarvis.security.application_allowlist import ApplicationAllowlist

SAFE = {
    "notepad": {"name": "Notepad", "path": r"C:\Windows\System32\notepad.exe", "aliases": ["text editor"]},
}


def test_resolves_by_id_name_and_alias():
    allow = ApplicationAllowlist(SAFE)
    assert allow.resolve("notepad").app_id == "notepad"
    assert allow.resolve("  NOTEPAD ").app_id == "notepad"
    assert allow.resolve("Text   Editor").app_id == "notepad"


def test_unknown_application_not_resolved():
    assert ApplicationAllowlist(SAFE).resolve("chrome") is None


def test_paths_are_never_interpreted():
    allow = ApplicationAllowlist(SAFE)
    assert allow.resolve(r"C:\Windows\System32\notepad.exe") is None
    assert allow.resolve(r"C:\Windows\System32\cmd.exe") is None
    assert allow.resolve("notepad.exe & calc") is None


@pytest.mark.parametrize(
    "app_id,path",
    [
        ("pgadmin", r"C:\Program Files\pgAdmin 4\runtime\pgAdmin4.exe"),
        ("compass", r"C:\Users\me\AppData\Local\MongoDBCompass\MongoDBCompass.exe"),
        ("dbtool", r"C:\Program Files\PostgreSQL\16\bin\psql.exe"),
        ("shell", r"C:\Windows\System32\cmd.exe"),
        ("ps", r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"),
        ("py", r"C:\Python312\python.exe"),
        ("reg", r"C:\Windows\regedit.exe"),
    ],
)
def test_forbidden_apps_rejected_even_if_configured(app_id, path):
    allow = ApplicationAllowlist({app_id: {"name": app_id, "path": path}})
    assert allow.resolve(app_id) is None
    assert app_id in allow.rejected


def test_disguised_database_tool_rejected():
    allow = ApplicationAllowlist(
        {"editor": {"name": "Editor", "path": r"C:\Tools\mongodb-compass.exe", "aliases": []}}
    )
    assert allow.resolve("editor") is None


def test_alias_cannot_smuggle_forbidden_name():
    allow = ApplicationAllowlist(
        {"notes": {"name": "Notes", "path": r"C:\Tools\notes.exe", "aliases": ["pgadmin"]}}
    )
    assert allow.resolve("notes") is None
    assert allow.resolve("pgadmin") is None


@pytest.mark.parametrize(
    "spec",
    [
        {"name": "x", "path": "notepad.exe"},  # relative
        {"name": "x", "path": r"\\server\share\app.exe"},  # network share
        {"name": "x", "path": r"C:\Tools\script.bat"},  # not an exe
        {"name": "x", "path": r"C:\Tools\script.ps1"},
        {"name": "x"},  # no path
    ],
)
def test_invalid_entries_rejected(spec):
    allow = ApplicationAllowlist({"tool": spec})
    assert allow.resolve("tool") is None
    assert "tool" in allow.rejected


def test_committed_default_policy_is_safe():
    config = load_security_policy(DEFAULT_POLICY, DEFAULT_POLICY.with_name("does-not-exist.json"))
    allow = ApplicationAllowlist(config.applications)
    assert allow.rejected == {}
    assert {e.app_id for e in allow.entries()} == {"notepad", "calculator"}
    assert config.allowed_read_folders == []
    assert config.allowed_write_folders == []


def test_local_policy_merges_over_defaults(tmp_path):
    default = tmp_path / "default.json"
    local = tmp_path / "local.json"
    default.write_text(json.dumps({"applications": SAFE, "allowed_read_folders": ["C:/a"]}))
    local.write_text(json.dumps({"applications": {"pgadmin": {"name": "pg", "path": r"C:\pgAdmin4.exe"}},
                                 "allowed_read_folders": ["C:/b"]}))
    config = load_security_policy(default, local)
    allow = ApplicationAllowlist(config.applications)
    assert allow.resolve("notepad") is not None
    assert allow.resolve("pgadmin") is None
    assert config.allowed_read_folders == ["C:/a", "C:/b"]


def test_example_local_policy_is_valid():
    """The documented example must load cleanly, with no entry rejected."""
    from jarvis.app.config import CONFIG_DIR, load_security_policy

    policy = load_security_policy(local_path=CONFIG_DIR / "security_policy.local.example.json")
    allowlist = ApplicationAllowlist(policy.applications)
    assert allowlist.rejected == {}
    assert allowlist.resolve("browser").app_id == "chrome"
    assert allowlist.resolve("music").app_id == "spotify"
