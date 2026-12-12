"""Wake-word detection and spoken confirmation phrases.

Both work on Whisper transcripts with plain text matching, so no extra model
or cloud service is needed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

# Common Whisper mis-hearings of "Jarvis".
_JARVIS_VARIANTS = ("jarvis", "jervis", "jarvus", "jarviss", "javis", "jarviz", "jarvas", "jarves", "travis", "charvis", "harvis")

_NEGATIONS = re.compile(r"\b(not|don't|dont|do not|never|no|cancel|stop|abort|wait)\b")
_CANCEL = re.compile(r"^(?:(?:hey |ok |okay )?jarvis )?(cancel|stop|abort|no|never mind|nevermind)( it| that)?( please)?$")

# Exact spoken phrases that confirm each sensitive action.
CONFIRMATION_PHRASES: dict[str, tuple[str, ...]] = {
    "shutdown_computer": ("confirm shutdown", "confirm shut down"),
    "restart_computer": ("confirm restart", "confirm reboot"),
    "sleep_computer": ("confirm sleep",),
    "remember": ("confirm memory", "confirm remember"),
}


def normalize(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"[^a-z0-9' ]+", " ", text)
    return " ".join(text.split())


# Ordinary words that sound a bit like "Jarvis" but must never wake it.
_NOT_JARVIS = {"service", "services", "nervous", "harvest", "travels", "carves", "jars", "chris", "paris", "basis"}


def sounds_like_jarvis(word: str) -> bool:
    """Whisper often mis-spells "Jarvis" (accent, distance). Accept close variants."""
    word = word.replace("'", "")
    if word in _JARVIS_VARIANTS:
        return True
    if word in _NOT_JARVIS or not 4 <= len(word) <= 8 or not word.isalpha():
        return False
    if word[0] not in "jcdgyhtz":  # j-like first sound: Jarvis, Charvis, Davis, Garvis, Yarvis...
        return False
    return SequenceMatcher(None, word, "jarvis").ratio() >= 0.72


def _canonical(text: str) -> str:
    """Normalize and map Whisper's variants of "Jarvis" (incl. possessive, split words) to "jarvis"."""
    words = []
    for word in normalize(text).split():
        # Possessive only for Jarvis ("Jarvis's"); keep "what's", "it's" intact.
        if word.endswith("'s") and sounds_like_jarvis(word[:-2]):
            word = word[:-2]
        words.append(word)
    out: list[str] = []
    i = 0
    while i < len(words):
        if i + 1 < len(words) and words[i] in ("jar", "jaar", "char") and words[i + 1] in ("vis", "bis", "wis", "this"):
            out.append("jarvis")  # "jar vis"
            i += 2
            continue
        out.append("jarvis" if sounds_like_jarvis(words[i]) else words[i])
        i += 1
    return " ".join(out)


@dataclass(frozen=True)
class WakeResult:
    detected: bool
    command: str = ""


def detect_wake_word(transcript: str, phrases: tuple[str, ...]) -> WakeResult:
    """The wake phrase must open the utterance. Returns any command spoken after it."""
    canonical = _canonical(transcript)
    for phrase in sorted((_canonical(p) for p in phrases), key=len, reverse=True):
        if canonical == phrase:
            return WakeResult(True, "")
        if canonical.startswith(phrase + " "):
            return WakeResult(True, canonical[len(phrase) + 1:])
    return WakeResult(False)


def match_confirmation(transcript: str, action: str) -> str | None:
    """Return 'confirm', 'cancel' or None for a spoken reply to a pending action.

    Confirmation requires the exact phrase for *that* action ("confirm shutdown"),
    optionally preceded by "yes" or "jarvis" and followed by "please". Anything
    with a negation is never a confirmation.
    """
    text = _canonical(transcript)
    if _CANCEL.match(text):
        return "cancel"
    if _NEGATIONS.search(text):
        return None
    text = re.sub(r"^(?:(?:hey |ok |okay )?jarvis )?(?:yes )?", "", text)
    text = re.sub(r" please$", "", text)
    if text in CONFIRMATION_PHRASES.get(action, ()):
        return "confirm"
    return None


_POWER_CANCEL = re.compile(
    r"^(?:(?:hey |ok |okay )?jarvis )?(?:please )?(cancel|abort|stop)( it| that)?"
    r"( the)?( shutdown| shut down| restart| reboot)?( please)?$"
)


def is_power_cancel(transcript: str) -> bool:
    """'cancel', 'abort the shutdown', 'Jarvis stop the restart', ..."""
    return bool(_POWER_CANCEL.match(_canonical(transcript)))
