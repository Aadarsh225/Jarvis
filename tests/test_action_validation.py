import pytest

from jarvis.audit.audit_logger import NullAuditLogger
from jarvis.security.action_validator import (
    ACTION_REGISTRY, ActionValidator, RequestSource, ToolRequest,
)
from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.security.permission_manager import (
    FORBIDDEN, Permission, PermissionError_, PermissionManager,
)

APPS = {"notepad": {"name": "Notepad", "path": r"C:\Windows\System32\notepad.exe"}}


@pytest.fixture
def audit():
    return NullAuditLogger()


@pytest.fixture
def validator(audit):
    return ActionValidator(PermissionManager(), ApplicationAllowlist(APPS), audit)


def req(action, **params):
    return ToolRequest(action, params)


# --- permission manager -----------------------------------------------------

@pytest.mark.parametrize("permission", sorted(FORBIDDEN))
def test_forbidden_permissions_can_never_be_enabled(permission):
    pm = PermissionManager()
    with pytest.raises(PermissionError_):
        pm.enable(permission)
    assert not pm.is_enabled(permission)
    with pytest.raises(PermissionError_):
        PermissionManager({permission})


def test_file_read_is_off_by_default():
    assert not PermissionManager().is_enabled(Permission.FILE_READ)


def test_registry_contains_no_forbidden_capabilities():
    assert all(spec.permission not in FORBIDDEN for spec in ACTION_REGISTRY.values())


# --- arbitrary command / code rejection ------------------------------------

@pytest.mark.parametrize(
    "action,params",
    [
        ("run_shell", {"command": "shutdown /s /t 0"}),
        ("execute_command", {"cmd": "del /q C:\\*"}),
        ("powershell", {"script": "Get-ChildItem"}),
        ("run_python", {"code": "import os; os.system('calc')"}),
        ("eval", {"expr": "__import__('os').system('x')"}),
        ("exec", {"code": "print(1)"}),
        ("sql_query", {"sql": "SELECT * FROM customers"}),
        ("connect_database", {"uri": "postgresql://localhost:5432/office"}),
        ("mongo_find", {"collection": "users"}),
        ("read_file", {"path": "C:\\Users\\me\\Documents\\salary.xlsx"}),
        ("delete_file", {"path": "C:\\important.txt"}),
        ("port_scan", {"host": "192.168.1.0/24"}),
        ("disable_firewall", {}),
        ("run_as_admin", {"app": "notepad"}),
    ],
)
def test_arbitrary_commands_and_code_rejected(validator, audit, action, params):
    result = validator.validate(ToolRequest(action, params))
    assert not result.allowed
    assert audit.entries[-1]["event"] == "action_denied"


@pytest.mark.parametrize("action", [None, 42, ["get_time"], {"a": 1}, "", "GET_TIME", " get_time"])
def test_malformed_action_names_rejected(validator, action):
    assert not validator.validate(ToolRequest(action, {})).allowed


def test_non_request_object_rejected(validator):
    assert not validator.validate({"action": "get_time"}).allowed  # type: ignore[arg-type]


# --- parameter schema -------------------------------------------------------

def test_valid_request_allowed(validator):
    result = validator.validate(req("set_reminder", message=" drink water ", in_minutes=30))
    assert result.allowed
    assert result.params == {"message": "drink water", "in_minutes": 30}
    assert not result.requires_confirmation


@pytest.mark.parametrize(
    "params,fragment",
    [
        ({"message": "x"}, "missing"),
        ({"message": "x", "in_minutes": "30"}, "must be int"),
        ({"message": "x", "in_minutes": True}, "must be int"),
        ({"message": "x", "in_minutes": 0}, ">="),
        ({"message": "x", "in_minutes": 99999}, "<="),
        ({"message": "", "in_minutes": 5}, "characters"),
        ({"message": "a" * 201, "in_minutes": 5}, "characters"),
        ({"message": "hi\x00there", "in_minutes": 5}, "control"),
        ({"message": "x", "in_minutes": 5, "shell": "calc"}, "unexpected"),
    ],
)
def test_parameter_schema_enforced(validator, params, fragment):
    result = validator.validate(ToolRequest("set_reminder", params))
    assert not result.allowed
    assert fragment in result.reason


def test_params_must_be_a_dict(validator):
    assert not validator.validate(ToolRequest("set_volume", [50])).allowed


def test_choices_enforced(validator):
    assert validator.validate(req("change_volume", direction="UP")).allowed
    assert not validator.validate(req("change_volume", direction="max")).allowed


@pytest.mark.parametrize(
    "query",
    ["mongodb://admin:pw@10.0.0.5:27017", "postgresql://u:p@localhost/office",
     "my password=hunter2", "key sk-ant-api03-abcdefghijk"],
)
def test_connection_strings_and_secrets_rejected_in_text(validator, query):
    assert not validator.validate(req("web_search", query=query)).allowed


def test_technical_questions_about_databases_still_searchable(validator):
    assert validator.validate(req("web_search", query="how to write a postgres join query")).allowed


# --- applications -----------------------------------------------------------

def test_approved_app_resolved_to_id(validator):
    result = validator.validate(req("launch_app", app="Notepad"))
    assert result.allowed and result.params == {"app": "notepad"}


@pytest.mark.parametrize("app", ["pgadmin", "MongoDB Compass", "cmd", "powershell",
                                 r"C:\Windows\System32\cmd.exe", "notepad & calc", "chrome"])
def test_unapproved_apps_rejected(validator, app):
    assert not validator.validate(req("launch_app", app=app)).allowed


# --- permissions and confirmation flags -------------------------------------

def test_disabled_permission_blocks_action(audit):
    pm = PermissionManager()
    pm.disable(Permission.POWER)
    v = ActionValidator(pm, ApplicationAllowlist(APPS), audit)
    result = v.validate(req("shutdown_computer"))
    assert not result.allowed and "disabled" in result.reason


@pytest.mark.parametrize("action", ["shutdown_computer", "restart_computer", "sleep_computer"])
def test_power_actions_require_confirmation(validator, action):
    result = validator.validate(req(action))
    assert result.allowed and result.requires_confirmation


def test_ai_cannot_self_confirm_via_parameters(validator):
    for extra in ({"confirmed": True}, {"user_approved": "yes"}, {"force": True}):
        result = validator.validate(ToolRequest("shutdown_computer", extra))
        assert not result.allowed


def test_user_source_does_not_skip_confirmation(validator):
    result = validator.validate(ToolRequest("shutdown_computer", {}, RequestSource.USER))
    assert result.requires_confirmation


def test_memory_writes_require_confirmation(validator):
    assert validator.validate(req("remember", fact="I prefer dark mode")).requires_confirmation


def test_every_decision_is_audited(validator, audit):
    validator.validate(req("get_time"))
    validator.validate(req("run_shell"))
    assert [e["event"] for e in audit.entries] == ["action_validated", "action_denied"]


def test_forbidden_app_is_reported_as_permanently_blocked():
    from jarvis.security.action_validator import ActionValidator, RequestSource, ToolRequest
    from jarvis.security.application_allowlist import ApplicationAllowlist
    from jarvis.security.permission_manager import PermissionManager

    v = ActionValidator(PermissionManager(), ApplicationAllowlist({}))
    blocked = v.validate(ToolRequest("launch_app", {"app": "pgAdmin"}, RequestSource.AI))
    unknown = v.validate(ToolRequest("launch_app", {"app": "spotify"}, RequestSource.AI))
    assert not blocked.allowed and "permanently blocked" in blocked.reason
    assert not unknown.allowed and "not an approved application" in unknown.reason
