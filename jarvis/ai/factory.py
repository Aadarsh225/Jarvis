"""Pick the AI provider named in the settings (JARVIS_AI_PROVIDER)."""

from __future__ import annotations

from jarvis.ai.provider import AIProvider
from jarvis.app.config import AISettings


def create_provider(settings: AISettings) -> AIProvider:
    if settings.provider == "gemini":
        from jarvis.ai.gemini_client import GeminiProvider

        return GeminiProvider(settings)
    from jarvis.ai.claude_client import ClaudeProvider

    return ClaudeProvider(settings)
