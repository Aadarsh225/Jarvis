"""Filesystem permission tests: deny by default, protected locations always blocked."""

import os

import pytest

from jarvis.security.filesystem_policy import AccessMode, FilesystemPolicy, is_protected

HOME = os.path.expanduser("~")


@pytest.fixture
def allowed(tmp_path):
    root = tmp_path / "approved"
    root.mkdir()
    (root / "notes.txt").write_text("hello")
    return root


def test_nothing_allowed_by_default(allowed):
    policy = FilesystemPolicy()
    assert not policy.check(allowed / "notes.txt").allowed
    assert not policy.check(os.path.join(HOME, "Documents", "report.docx")).allowed
    assert not policy.check(os.path.join(HOME, "Desktop")).allowed


def test_file_inside_approved_folder_readable(allowed):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    decision = policy.check(allowed / "notes.txt")
    assert decision.allowed, decision.reason


def test_read_root_does_not_grant_write(allowed):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    assert not policy.check(allowed / "new.txt", AccessMode.WRITE).allowed


def test_write_root_grants_read_and_write(allowed):
    policy = FilesystemPolicy(write_roots=[str(allowed)])
    assert policy.check(allowed / "new.txt", AccessMode.WRITE).allowed
    assert policy.check(allowed / "notes.txt", AccessMode.READ).allowed


def test_parent_traversal_escapes_are_blocked(allowed):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    assert not policy.check(str(allowed) + r"\..\secret.txt").allowed
    assert not policy.check(str(allowed) + "/../../../Windows/win.ini").allowed


def test_sibling_folder_with_same_prefix_is_blocked(allowed):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    assert not policy.check(str(allowed) + "_evil/file.txt").allowed


def test_case_variations_do_not_bypass(allowed):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    assert policy.check(str(allowed).upper() + r"\NOTES.TXT").allowed  # Windows is case-insensitive
    assert not policy.check(str(allowed / ".SSH" / "ID_RSA")).allowed


@pytest.mark.parametrize(
    "relative",
    [
        ".env", "config/.env.production", ".ssh/id_rsa", ".ssh/known_hosts",
        "id_ed25519", "certs/server.pem", "certs/server.key", "vault.kdbx",
        ".aws/credentials", "secrets.json", ".git-credentials",
        "KeePass/db.kdbx", "Bitwarden/data.json",
    ],
)
def test_secrets_blocked_even_inside_approved_folder(allowed, relative):
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    decision = policy.check(allowed / relative)
    assert not decision.allowed
    assert "permanently blocked" in decision.reason


@pytest.mark.parametrize(
    "path",
    [
        os.path.join(HOME, "AppData", "Local", "Google", "Chrome", "User Data", "Default", "Login Data"),
        os.path.join(HOME, "AppData", "Local", "Microsoft", "Edge", "User Data", "Default", "Cookies"),
        os.path.join(HOME, "AppData", "Roaming", "Mozilla", "Firefox", "Profiles", "x.default", "logins.json"),
        os.path.join(HOME, "AppData", "Roaming", "Microsoft", "Credentials", "ABC"),
        os.path.join(HOME, "AppData", "Roaming", "Microsoft", "Protect", "S-1-5"),
        os.path.join(HOME, ".ssh", "id_rsa"),
    ],
)
def test_browser_profiles_and_credential_stores_blocked(path):
    assert is_protected(path)
    assert not FilesystemPolicy(read_roots=[HOME]).check(path).allowed


@pytest.mark.parametrize(
    "path",
    [
        r"\\fileserver\office\finance.xlsx",
        "//fileserver/office/finance.xlsx",
        r"\\?\C:\Windows\System32",
        r"\\.\PhysicalDrive0",
        r"C:\data\notes.txt:hidden",
        "C:\\data\\*.txt",
        "C:\\data\x00.txt",
        "",
        "   ",
    ],
)
def test_malformed_and_network_paths_rejected(path):
    policy = FilesystemPolicy(read_roots=["C:\\data"])
    assert not policy.check(path).allowed


def test_non_string_rejected():
    assert not FilesystemPolicy().check(None).allowed  # type: ignore[arg-type]


def test_symlink_out_of_approved_folder_blocked(tmp_path, allowed):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.txt").write_text("x")
    link = allowed / "link"
    try:
        os.symlink(outside, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("creating symlinks requires Developer Mode on Windows")
    policy = FilesystemPolicy(read_roots=[str(allowed)])
    assert not policy.check(link / "private.txt").allowed


@pytest.mark.parametrize(
    "root",
    ["C:\\", "C:", os.path.join(HOME, ".ssh"), os.path.join(HOME, "AppData", "Roaming", "pgAdmin"),
     r"C:\Program Files\PostgreSQL", r"\\server\share"],
)
def test_cannot_approve_drive_root_or_protected_folder(root):
    with pytest.raises(ValueError):
        FilesystemPolicy(read_roots=[root])


@pytest.mark.parametrize("path", ["notes.txt", "..\\secret.txt", "C:notes.txt", "./a.txt"])
def test_relative_paths_rejected(path):
    policy = FilesystemPolicy(read_roots=[os.getcwd()])
    assert not policy.check(path).allowed
