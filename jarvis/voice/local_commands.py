"""Commands JARVIS handles itself, without the AI: showing or hiding its window.

"Jarvis, open your interface" shows the window and "Jarvis, close your interface"
hides it to the tray. JARVIS keeps listening either way. Nothing here can quit
JARVIS or touch anything outside its own window.
"""

from __future__ import annotations

import re

from jarvis.voice.wake_word import _canonical

_TARGET = r"(?:(?:your|the|my|jarvis|jarvis's) )?(?:interface|window|screen|dashboard|ui|display|panel|app)"
_LEAD = r"^(?:(?:hey|ok|okay) )?(?:jarvis )?(?:please )?(?:can you |could you )?"
_TAIL = r"(?: please)?(?: jarvis)?$"

_SHOW = re.compile(
    _LEAD + r"(?:(?:open|show|bring up|bring back|display|pop up|restore|maximi[sz]e)(?: up)? " + _TARGET
    + r"|(?:open|show) (?:yourself|jarvis)|come back|show up)" + _TAIL
)
_HIDE = re.compile(
    _LEAD + r"(?:(?:close|hide|minimi[sz]e|dismiss|put away)(?: down)? " + _TARGET
    + r"|(?:close|hide) (?:yourself|jarvis)|go to (?:the )?(?:background|tray)|go away)" + _TAIL
)


def match_window_command(text: str) -> str | None:
    """'show', 'hide' or None."""
    canonical = _canonical(text)
    if _SHOW.match(canonical):
        return "show"
    if _HIDE.match(canonical):
        return "hide"
    return None


def mentions_jarvis(text: str) -> bool:
    return "jarvis" in _canonical(text).split()
