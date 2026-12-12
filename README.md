# JARVIS

A personal desktop AI assistant for Windows, built on the idea of **a powerful assistant with limited permissions**.

JARVIS answers questions, tells the time, sets reminders, opens and closes approved
apps, controls volume, locks the screen, runs web searches, and remembers facts you
approve. Sleep, shutdown and restart need your explicit confirmation. You can talk
to it (offline speech recognition, natural voice replies) or type. Its brain is
either Google **Gemini** (free tier) or Anthropic **Claude**: you choose in `.env`.

It runs with your normal user rights and nothing more. It has no shell, no code
execution, no file browsing and no database access, and the AI cannot approve its own
actions. See [SECURITY.md](SECURITY.md).

## Documentation

- [Installation](docs/INSTALL.md): requirements, setup, API key, starting with Windows
- [Configuration](docs/CONFIGURATION.md): `.env` settings, adding apps, search engine, where data lives
- [Troubleshooting](docs/TROUBLESHOOTING.md)
- [Security model and known limitations](SECURITY.md)

## Quick start

```powershell
git clone https://github.com/Aadarsh225/Jarvis.git
cd Jarvis
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env      # then add GEMINI_API_KEY (free tier) or ANTHROPIC_API_KEY
.\.venv\Scripts\python main.py   # or double-click start_jarvis.bat
```

## Using it

- Type in the box, or press the mic button (Ctrl+M) and speak once.
- Tick **Always listening** and just say "Hey Jarvis, ..." at any time. The setting is remembered.
  After JARVIS answers, it listens about 8 seconds for a follow-up, so you can carry on without saying "Jarvis" again.
- The red **MIC LIVE** indicator and the red tray icon show whenever the microphone is open.
- Closing the window keeps JARVIS running in the tray. Right-click the tray icon → **Quit JARVIS** to exit.
- Say **"Jarvis, close your interface"** to hide the window, and **"Jarvis, open your interface"** to bring it back.
  JARVIS keeps listening while hidden. These are handled on your PC and never sent to the AI.
- Choose the microphone and speaker in **Settings → General**. **Test** plays a sample.
- **Settings → General → Start JARVIS automatically when I sign in** starts it with Windows.
- Click the reactor (or press Esc) to stop JARVIS talking.
- Shutdown, restart, sleep and memory saves open a confirmation dialog. Cancel is the default.
- Say "cancel shutdown" or click **Cancel** on the red banner to stop a scheduled shutdown or restart.
- JARVIS refuses to start if launched as Administrator.

Things to try: "what time is it", "remind me in 10 minutes to stretch", "open notepad",
"volume to 30", "search the web for weather in London", "remember that I prefer
short answers", "lock the screen".

## Layout

```
main.py              entry point
jarvis/app/          configuration and application wiring
jarvis/ai/           AI providers (Claude, Gemini), shared tool schema, conversation, prompts
jarvis/voice/        speech-to-text, text-to-speech, wake word
jarvis/security/     permission manager, allowlists, filesystem policy, validator, confirmations
jarvis/tools/        allowlisted actions (apps, volume, reminders, power, search)
jarvis/ui/           PySide6 desktop interface
jarvis/memory/       approved conversation memory (SQLite)
jarvis/audit/        audit log (named `audit`, not `logging`, so it doesn't shadow the stdlib)
config/              security policy (allowlists, protected paths) + local example
docs/                install, configuration, troubleshooting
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

Check dependencies for known vulnerabilities (optional dev tool):

```powershell
.\.venv\Scripts\python -m pip install pip-audit
.\.venv\Scripts\python -m pip_audit -l
```
