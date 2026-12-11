# JARVIS

A personal desktop AI assistant for Windows, built on the idea of **a powerful assistant with limited permissions**.

Status: under development. See the phase plan below.

## Layout

```
main.py              entry point
jarvis/app/          configuration and application wiring
jarvis/ai/           Claude client, conversation, prompts
jarvis/voice/        speech-to-text, text-to-speech, wake word
jarvis/security/     permission manager, allowlists, filesystem policy, validator, confirmations
jarvis/tools/        allowlisted actions (apps, volume, reminders, power, search)
jarvis/ui/           PySide6 desktop interface
jarvis/memory/       approved conversation memory (SQLite)
jarvis/audit/        audit log (named `audit`, not `logging`, so it doesn't shadow the stdlib)
config/              security policy (allowlists, protected paths)
data/                runtime data, git-ignored
tests/               pytest suite
```

## Development setup

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
pytest
```
