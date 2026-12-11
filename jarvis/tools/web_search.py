"""Open a web search in the user's default browser.

The URL always comes from the configured template (``search_url`` in the
security policy). The AI only supplies the query text, which is URL-encoded,
so it can't choose a different site, scheme or local address.
"""

from __future__ import annotations

import webbrowser
from typing import Any, Callable
from urllib.parse import quote_plus, urlsplit

from jarvis.audit.audit_logger import AuditLogger, NullAuditLogger
from jarvis.tools.executor import ToolExecutionError, ToolExecutor

DEFAULT_TEMPLATE = "https://duckduckgo.com/?q={query}"


def validate_template(template: str) -> str:
    """Accept only https URLs with a real public-looking hostname and one {query} slot."""
    if not isinstance(template, str) or template.count("{query}") != 1:
        raise ValueError("search_url must contain exactly one {query} placeholder")
    parts = urlsplit(template.replace("{query}", "x"))
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host or "." not in host:
        raise ValueError("search_url must be an https URL with a hostname")
    if host == "localhost" or host.endswith(".local") or host.replace(".", "").isdigit():
        raise ValueError("search_url must not point at a local or IP address")
    return template


class WebSearch:
    def __init__(
        self,
        template: str = DEFAULT_TEMPLATE,
        audit: AuditLogger | None = None,
        open_url: Callable[[str], bool] = webbrowser.open,
    ):
        self.template = validate_template(template)
        self.audit = audit or NullAuditLogger()
        self._open = open_url

    def build_url(self, query: str) -> str:
        return self.template.replace("{query}", quote_plus(query.strip()))

    def search(self, params: dict[str, Any]) -> str:
        url = self.build_url(params["query"])
        try:
            opened = self._open(url)
        except Exception as exc:
            raise ToolExecutionError("I couldn't open your browser") from exc
        if opened is False:
            raise ToolExecutionError("I couldn't open your browser")
        self.audit.record("web_search_opened", host=urlsplit(url).hostname)
        return f"I've opened a search for \"{params['query'].strip()}\" in your browser."

    def register(self, executor: ToolExecutor) -> None:
        executor.register("web_search", self.search)
