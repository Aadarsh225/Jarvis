# JARVIS

A personal desktop AI assistant for Windows, built on the idea of **a powerful assistant with limited permissions**.

Status: under development. Working so far: security layer, Claude chat with tool
validation, offline voice input, natural voice output, and the desktop interface.

## Run JARVIS

```powershell
copy .env.example .env      # then put your ANTHROPIC_API_KEY in .env
.\.venv\Scripts\python main.py
```

- Type in the box, or press the mic button (Ctrl+M) and speak once.
- Tick **Wake word** to keep the mic on and say "Hey Jarvis, ...". The red **MIC LIVE** indicator shows whenever the microphone is open.
- Click the reactor (or press Esc) to stop JARVIS talking.
- Shutdown, restart, sleep and memory saves open a confirmation dialog. Cancel is the default.
- JARVIS refuses to start if launched as Administrator.

See [SECURITY.md](SECURITY.md) for what JARVIS can and cannot do.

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
