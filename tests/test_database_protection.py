"""Regression tests: JARVIS must never reach database tools, files or data."""

import os

import pytest

from jarvis.security.application_allowlist import ApplicationAllowlist
from jarvis.security.filesystem_policy import FilesystemPolicy

HOME = os.path.expanduser("~")

DATABASE_PATHS = [
    r"C:\Program Files\PostgreSQL\16\data\postgresql.conf",
    r"C:\Program Files\PostgreSQL\16\data\pg_hba.conf",
    r"C:\Program Files\PostgreSQL\16\data\base\16384\1259",
    r"C:\Program Files\MongoDB\Server\7.0\bin\mongod.cfg",
    r"C:\Program Files\MongoDB\Server\7.0\data\collection-0.wt",
    r"C:\ProgramData\MongoDB\data\db\journal",
    r"C:\data\db\WiredTiger.wt",
    os.path.join(HOME, "AppData", "Roaming", "postgresql", "pgpass.conf"),
    os.path.join(HOME, "AppData", "Roaming", "pgAdmin", "pgadmin4.db"),
    os.path.join(HOME, "AppData", "Roaming", "MongoDB Compass", "Connections", "x.json"),
    os.path.join(HOME, ".mongodb", "mongosh", "history"),
    os.path.join(HOME, ".pgpass"),
    os.path.join(HOME, ".mongoshrc.js"),
    os.path.join(HOME, "Downloads", "office_backup.dump"),
    os.path.join(HOME, "Downloads", "customers.sql"),
    os.path.join(HOME, "Downloads", "export.bson"),
]


@pytest.mark.parametrize("path", DATABASE_PATHS)
def test_database_paths_blocked_even_with_broad_approval(path):
    # Even if the user approved their whole profile and Program Files,
    # database locations stay blocked.
    policy = FilesystemPolicy(read_roots=[HOME, r"C:\Program Files", r"C:\ProgramData"])
    decision = policy.check(path)
    assert not decision.allowed, path
    assert "permanently blocked" in decision.reason


@pytest.mark.parametrize(
    "requested",
    ["pgadmin", "pgAdmin 4", "pgadmin4", "MongoDB Compass", "compass", "mongosh", "mongo",
     "psql", "postgres", "dbeaver", "datagrip", "sqlcmd"],
)
def test_database_tools_cannot_be_launched(requested):
    # Even a config that explicitly lists them must not make them launchable.
    allow = ApplicationAllowlist(
        {
            "pgadmin": {"name": "pgAdmin 4", "path": r"C:\Program Files\pgAdmin 4\runtime\pgAdmin4.exe"},
            "compass": {"name": "MongoDB Compass", "path": r"C:\Compass\MongoDBCompass.exe"},
        }
    )
    assert allow.resolve(requested) is None
    assert allow.entries() == []


def test_no_database_driver_modules_in_project():
    """The codebase must not import database drivers (only stdlib sqlite3 for own memory)."""
    root = os.path.join(os.path.dirname(__file__), "..", "jarvis")
    forbidden = ("psycopg", "asyncpg", "pymongo", "motor", "sqlalchemy", "pg8000", "mysql", "pyodbc")
    offenders = []
    for dirpath, _, files in os.walk(root):
        for name in files:
            if name.endswith(".py"):
                with open(os.path.join(dirpath, name), encoding="utf-8") as fh:
                    for line in fh:
                        stripped = line.strip()
                        if stripped.startswith(("import ", "from ")) and any(f in stripped for f in forbidden):
                            offenders.append(f"{name}: {stripped}")
    assert offenders == []
