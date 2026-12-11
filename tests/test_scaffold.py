import importlib

import pytest

PACKAGES = [
    "jarvis", "jarvis.app", "jarvis.ai", "jarvis.voice", "jarvis.security",
    "jarvis.tools", "jarvis.ui", "jarvis.memory", "jarvis.audit",
]


@pytest.mark.parametrize("name", PACKAGES)
def test_package_imports(name):
    importlib.import_module(name)


def test_stdlib_logging_not_shadowed():
    import logging
    assert hasattr(logging, "getLogger")
