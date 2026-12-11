import subprocess

import pytest

from jarvis.audit.audit_logger import NullAuditLogger
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.tools.application_launcher import ApplicationLauncher, sanitized_environment
from jarvis.tools.executor import ToolExecutionError

NOTEPAD = r"C:\Windows\System32\notepad.exe"
APPS = {"notepad": {"name": "Notepad", "path": NOTEPAD, "aliases": ["text editor"]}}


class FakeProcess:
    _next_pid = 1000

    def __init__(self, args, **kwargs):
        FakeProcess._next_pid += 1
        self.pid = FakeProcess._next_pid
        self.args, self.kwargs = args, kwargs
        self.running = True

    def poll(self):
        return None if self.running else 0


@pytest.fixture
def setup():
    launched, closed = [], []

    def popen(args, **kwargs):
        launched.append(FakeProcess(args, **kwargs))
        return launched[-1]

    launcher = ApplicationLauncher(
        ApplicationAllowlist(APPS), NullAuditLogger(), popen=popen,
        file_exists=lambda p: True, realpath=lambda p: p,
        close_windows=lambda pid: closed.append(pid) or 1,
    )
    return launcher, launched, closed


def test_launch_uses_configured_path_without_shell_or_args(setup):
    launcher, launched, _ = setup
    assert launcher.launch({"app": "notepad"}) == "Opened Notepad."
    proc = launched[0]
    assert proc.args == [NOTEPAD]
    assert proc.kwargs["shell"] is False
    assert proc.kwargs["stdin"] == subprocess.DEVNULL


def test_child_environment_has_no_secrets(setup, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-secret-value")
    monkeypatch.setenv("DB_PASSWORD", "hunter2")
    launcher, launched, _ = setup
    launcher.launch({"app": "notepad"})
    env = launched[0].kwargs["env"]
    assert "ANTHROPIC_API_KEY" not in env and "DB_PASSWORD" not in env
    assert "PATH" in {k.upper() for k in env}


def test_sanitized_environment():
    env = sanitized_environment({"PATH": "x", "GITHUB_TOKEN": "t", "AWS_SECRET_ACCESS_KEY": "s", "JARVIS_MODEL": "m"})
    assert env == {"PATH": "x"}


@pytest.mark.parametrize("name", ["pgadmin", "MongoDB Compass", "cmd", "chrome", r"C:\Windows\System32\cmd.exe"])
def test_unapproved_apps_not_launched(setup, name):
    launcher, launched, _ = setup
    with pytest.raises(ToolExecutionError):
        launcher.launch({"app": name})
    assert launched == []


def test_symlinked_approved_path_to_forbidden_program_blocked():
    launched = []
    launcher = ApplicationLauncher(
        ApplicationAllowlist(APPS), NullAuditLogger(),
        popen=lambda *a, **k: launched.append(a),
        file_exists=lambda p: True,
        realpath=lambda p: r"C:\Program Files\pgAdmin 4\runtime\pgAdmin4.exe",
    )
    with pytest.raises(ToolExecutionError, match="forbidden"):
        launcher.launch({"app": "notepad"})
    assert launched == []


def test_missing_executable_reported(setup):
    launcher = ApplicationLauncher(ApplicationAllowlist(APPS), NullAuditLogger(),
                                   popen=lambda *a, **k: None, file_exists=lambda p: False,
                                   realpath=lambda p: p)
    with pytest.raises(ToolExecutionError, match="isn't installed"):
        launcher.launch({"app": "notepad"})


def test_close_only_affects_processes_jarvis_started(setup):
    launcher, launched, closed = setup
    assert "don't have a running copy" in launcher.close({"app": "notepad"})
    assert closed == []
    launcher.launch({"app": "notepad"})
    assert "Asked Notepad to close" in launcher.close({"app": "notepad"})
    assert closed == [launched[0].pid]


def test_close_skips_exited_processes(setup):
    launcher, launched, closed = setup
    launcher.launch({"app": "notepad"})
    launched[0].running = False  # e.g. Win11 notepad.exe handed off to the Store app
    assert "don't have a running copy" in launcher.close({"app": "notepad"})
    assert closed == []


def test_close_never_terminates(setup):
    launcher, launched, _ = setup
    launcher.launch({"app": "notepad"})
    launched[0].terminate = launched[0].kill = lambda: pytest.fail("must not force-close")
    launcher.close({"app": "notepad"})
