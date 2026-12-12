"""Tool definitions shared by every AI provider.

Generated from the ActionValidator registry, so the AI can only *propose*
allowlisted actions. Proposals are still validated separately; these schemas
are guidance for the model, not the security boundary.

Format: ``{"name", "description", "input_schema", "strict"}`` (JSON Schema).
Each provider converts this to its own API format.
"""

from __future__ import annotations

from typing import Any

from jarvis.security.action_validator import ACTION_REGISTRY

_JSON_TYPES = {str: "string", int: "integer", bool: "boolean"}


def build_tool_definitions() -> list[dict[str, Any]]:
    """Claude tool definitions derived from the action registry (strict schemas)."""
    tools = []
    for spec in ACTION_REGISTRY.values():
        properties: dict[str, Any] = {}
        for name, p in spec.params.items():
            prop: dict[str, Any] = {"type": _JSON_TYPES[p.type]}
            notes = []
            if p.choices:
                prop["enum"] = list(p.choices)
            if p.type is str:
                notes.append(f"max {p.max_len} characters")
            if p.minimum is not None or p.maximum is not None:
                notes.append(f"range {p.minimum}..{p.maximum}")
            if notes:
                prop["description"] = "; ".join(notes)
            properties[name] = prop
        description = spec.description
        if spec.requires_confirmation:
            description += (
                " Requires the user to confirm in an on-screen dialog; calling this only"
                " asks for confirmation and does not perform the action."
            )
        tools.append(
            {
                "name": spec.name,
                "description": description,
                "input_schema": {
                    "type": "object",
                    "properties": properties,
                    "required": [n for n, p in spec.params.items() if p.required],
                    "additionalProperties": False,
                },
                "strict": True,
            }
        )
    return tools
