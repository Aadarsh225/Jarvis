# Configuring JARVIS

Configuration lives in three files. None of them should ever hold anything from
your office databases.

| File | Committed? | What it holds |
|---|---|---|
| `.env` | No (git-ignored) | AI choice, API key, model, voice settings |
| `config/security_policy.json` | Yes | Default allowlist (Notepad, Calculator) and the search engine |
| `config/security_policy.local.json` | No (git-ignored) | Your own apps and overrides |

Restart JARVIS after changing any of them.

## `.env` settings

| Setting | Default | Values |
|---|---|---|
| `JARVIS_AI_PROVIDER` | automatic | `gemini` or `claude`. Empty: Gemini if only `GEMINI_API_KEY` is set, otherwise Claude |
| `GEMINI_API_KEY` | (none) | Your key from aistudio.google.com/apikey. `GOOGLE_API_KEY` also works |
| `JARVIS_GEMINI_MODEL` | `gemini-3.5-flash-lite` | Fastest, which suits voice (about 1 s per reply in testing). `gemini-3.6-flash` and `gemini-3.8-flash` are smarter but slower, and were often overloaded (504/503) in testing. Current list: ai.google.dev/gemini-api/docs/models |
| `ANTHROPIC_API_KEY` | (none) | Your key from console.anthropic.com |
| `JARVIS_MODEL` | `claude-opus-5-5` | `claude-opus-5-5` (most capable), `claude-sonnet-5-5` (cheaper), `claude-haiku-5-5` (cheapest, fastest) |
| `JARVIS_EFFORT` | `medium` | Claude only. `low`, `medium`, `high`, `xhigh`, `max`. Higher is more thorough, slower and costs more. `low` suits quick commands |
| `JARVIS_WAKE_WORD` | `hey jarvis` | Any phrase. "jarvis", "hey jarvis", "ok jarvis" always work too |
| `JARVIS_STT_MODEL` | `base.en` | `tiny.en` (fastest), `base.en`, `small.en` (most accurate, slower) |
| `JARVIS_TTS_ENGINE` | `edge` | `edge` (natural voice, needs internet, sends reply text to Microsoft) or `offline` (Windows voices, fully local) |
| `JARVIS_TTS_VOICE` | `en-GB-RyanNeural` | Any Microsoft neural voice name, e.g. `en-US-GuyNeural`, `en-US-JennyNeural`, `en-IN-PrabhatNeural` |

## Allowing more applications

JARVIS only opens apps on the allowlist. To add one:

1. Copy the example file:
   ```powershell
   copy config\security_policy.local.example.json config\security_policy.local.json
   ```
2. Edit it. Each entry needs an **id**, a display **name**, the full **path**
   to the `.exe`, and optional **aliases** (other names you might say):
   ```json
   {
     "applications": {
       "vlc": {
         "name": "VLC",
         "path": "%ProgramFiles%\\VideoLAN\\VLC\\vlc.exe",
         "aliases": ["video player"]
       }
     }
   }
   ```
   - Write backslashes twice (`\\`) because the file is JSON.
   - Environment variables such as `%ProgramFiles%`, `%LOCALAPPDATA%`,
     `%APPDATA%` and `%SystemRoot%` are expanded.
   - To find an app's path, right-click its Start-menu entry and choose
     **Open file location**. If you get a shortcut, right-click it, choose
     **Properties**, and copy the **Target**.
3. Restart JARVIS and open **Settings > Applications** to check it. Any entry
   that was refused is listed there with the reason.

Rules the allowlist enforces. These can't be switched off:

- The path must be an absolute local `.exe`. Network (`\\server\...`) paths, scripts and
  shortcuts are refused.
- Database tools (pgAdmin, MongoDB Compass, psql, mongosh, DBeaver, DataGrip,
  SSMS and others), password managers, shells, terminals, script interpreters
  and admin tools are refused even if you list them.
- Each name or alias can belong to only one app.
- JARVIS can close only apps that it opened itself, and it asks them to close
  normally (never force-kills).
- Microsoft Store apps (the new Paint, Snipping Tool, etc.) usually have no
  normal `.exe` path, so they can't be allowlisted.

Don't allowlist apps that can run commands or browse files freely (terminals,
VS Code, file managers). Once JARVIS opens an app, the app has your full user
rights.

## Search engine

Web searches open in your default browser. To change the engine, add this to
`security_policy.local.json`:

```json
{ "search_url": "https://www.google.com/search?q={query}" }
```

The URL must be `https://`, contain exactly one `{query}`, and point to a
public host name. Local addresses, IP addresses and `.local` names are refused.

## Permissions, memory and privacy (in the app)

Click **⚙ Settings**:

- **Permissions** turns individual abilities on or off for this session, such
  as volume, web search, or power. Forbidden abilities (shell, code execution,
  database access, network scanning, admin, deleting files) are not shown and
  can't be turned on.
- **Memory** shows every fact JARVIS has saved, with buttons to delete one or
  all of them, and a switch to stop memories being sent to Claude.
- **Privacy** summarises what leaves your computer.

Permission switches reset to the defaults when JARVIS restarts.

## Where data is stored

Everything is under `data\` in the JARVIS folder (git-ignored):

| File | Contents |
|---|---|
| `data\jarvis.db` | Reminders and approved memories (SQLite) |
| `data\audit.log` | One JSON line per decision (allowed, denied, confirmed). Keys and passwords are redacted, and memory text is never logged |
| `data\models\` | Offline speech-recognition model |

Conversation history is kept only in memory and is lost when JARVIS closes.
Audio is never saved.
