from jarvis.audit.audit_logger import REDACTED, AuditLogger, redact

FAKE_KEY = "sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def test_api_key_never_written_to_log(tmp_path):
    log = AuditLogger(tmp_path / "audit.log")
    log.record("ai_request", detail=f"using key {FAKE_KEY}", api_key=FAKE_KEY)
    raw = (tmp_path / "audit.log").read_text(encoding="utf-8")
    assert FAKE_KEY not in raw
    assert "sk-ant-" not in raw
    assert REDACTED in raw


def test_api_key_from_environment_is_redacted(tmp_path, monkeypatch):
    secret = "plain-looking-value-12345"
    monkeypatch.setenv("ANTHROPIC_API_KEY", secret)
    log = AuditLogger(tmp_path / "audit.log")
    log.record("debug", message=f"value is {secret}")
    assert secret not in (tmp_path / "audit.log").read_text(encoding="utf-8")


def test_password_and_connection_strings_redacted():
    text = "password=hunter2 then mongodb://admin:pw@10.0.0.5:27017/office and postgresql://u:p@db/x"
    out = redact(text, extra_secrets=set())
    assert "hunter2" not in out
    assert "admin:pw" not in out
    assert "u:p@db" not in out


def test_sensitive_keys_redacted_in_nested_structures():
    out = redact({"outer": {"Password": "abc", "token": "xyz", "ok": "fine"}}, extra_secrets=set())
    assert out == {"outer": {"Password": REDACTED, "token": REDACTED, "ok": "fine"}}


def test_bearer_token_redacted():
    out = redact("Authorization: Bearer abcdefghijklmnop", extra_secrets=set())
    assert "abcdefghijklmnop" not in out


def test_long_values_truncated():
    out = redact("x" * 5000, extra_secrets=set())
    assert len(out) < 600


def test_entries_are_appended_and_readable(tmp_path):
    log = AuditLogger(tmp_path / "sub" / "audit.log")
    log.record("one", ok=True)
    log.record("two", count=3)
    entries = log.read_entries()
    assert [e["event"] for e in entries] == ["one", "two"]
    assert entries[1]["count"] == 3
