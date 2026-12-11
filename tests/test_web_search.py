import pytest

from jarvis.tools.executor import ToolExecutionError
from jarvis.tools.web_search import WebSearch, validate_template


def test_query_is_url_encoded_into_fixed_site():
    opened = []
    ws = WebSearch(open_url=lambda u: opened.append(u) or True)
    ws.search({"query": "python & pyside6 tutorial"})
    assert opened == ["https://duckduckgo.com/?q=python+%26+pyside6+tutorial"]


@pytest.mark.parametrize(
    "query",
    ["http://192.168.1.10/admin", "file:///C:/Users/me/secret.txt", "javascript:alert(1)", "localhost:5432"],
)
def test_query_cannot_change_destination(query):
    opened = []
    WebSearch(open_url=lambda u: opened.append(u) or True).search({"query": query})
    assert opened[0].startswith("https://duckduckgo.com/?q=")
    assert "://" not in opened[0][len("https://"):]


@pytest.mark.parametrize(
    "template",
    ["http://example.com/?q={query}", "https://localhost/?q={query}", "https://10.0.0.5/?q={query}",
     "https://intranet.local/?q={query}", "https://example.com/", "https://e.com/{query}/{query}",
     "file:///{query}"],
)
def test_unsafe_templates_rejected(template):
    with pytest.raises(ValueError):
        validate_template(template)


def test_browser_failure_is_friendly():
    with pytest.raises(ToolExecutionError):
        WebSearch(open_url=lambda u: False).search({"query": "x"})
