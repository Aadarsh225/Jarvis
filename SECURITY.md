# JARVIS security model

JARVIS follows one rule: **a capable assistant with limited permissions.**
This file describes what is enforced, where, and the known limits.

## Layers

| Layer | Module | Enforces |
|---|---|---|
| Action registry and validator | `jarvis/security/action_validator.py` | The AI can only *request* named actions from a fixed list, with strictly typed parameters. No shell, code execution, database, file browsing/deletion, network scanning or admin actions exist. |
| Capability permissions | `jarvis/security/permission_manager.py` | Each action needs a capability that can be switched off. Forbidden capabilities can never be enabled. |
| Application allowlist | `jarvis/security/application_allowlist.py` | Only apps listed in `config/security_policy.json` / `.local.json` can be launched, by id or alias, never by path. Database tools, shells, interpreters and admin tools are refused even if listed. |
| Filesystem policy | `jarvis/security/filesystem_policy.py` | Deny by default. Database, browser-profile, credential-store, password-manager, key and `.env` locations are blocked even inside approved folders. |
| Confirmation | `jarvis/security/confirmation_manager.py` | Shutdown, restart, sleep and memory writes need a single-use, expiring confirmation from a trusted UI/voice channel. |
| Audit log | `jarvis/audit/audit_logger.py` | Every decision is logged to `data/audit.log` after redacting keys, passwords and connection strings. |

## Additional hardening (from the independent security review)

- **One confirmation at a time.** A second sensitive request while a dialog is open is refused, so the dialog you read and the action you approve can't differ.
- **JARVIS can't confirm by hearing itself.** Spoken confirmations are refused while it is talking, for 1.5 s afterwards, and if it said that phrase itself in the last 3 minutes. Overlapping speech keeps the mic suspended until the last utterance ends.
- **What you see is what's stored.** Text parameters are Unicode-normalised (NFKC) and whitespace-collapsed before display and storage. Control, zero-width and bidi-override characters are rejected.
- **The API key isn't in the environment.** It is read once, passed directly to the SDK, and removed from the process environment, so the browser, launched apps and `shutdown.exe` can't inherit it. Launched programs also lose connection-string and token variables (`DATABASE_URL`, `*_URI`, `*_PAT`, `PG*`, ...).
- **Per-request limits:** at most 1 web search, 3 reminders and 3 app launches per message.
- **The audit log never contains memory text.** Confirmation summaries are not logged.
- **Admin check fails closed.** If JARVIS can't tell whether it is elevated, it refuses to start.

## Always listening, tray and start with Windows

- **Always listening** is off until you tick it, and then stays on across restarts
  (`data/preferences.json`). While the mic is open, the red **MIC LIVE** pill
  and a red tray icon are shown, even when the window is hidden. Windows also
  shows its own microphone-in-use icon.
- Speech is transcribed **offline**. Anything that doesn't start with the wake
  phrase is discarded straight away. No audio is saved or uploaded.
- **Conversation follow-up:** for about 8 seconds after JARVIS answers a spoken
  request, the next utterance is accepted without the wake word. Something said
  nearby in that window can be sent to the AI as a request. It still goes
  through every check, and sensitive actions still need confirmation. Turn it off
  in Settings → General ("Conversation mode").
- **Start with Windows** is a normal shortcut in your own Startup folder,
  created only when you tick the box. No admin rights, registry Run keys,
  services or scheduled tasks are used. The AI has no tool to change it.
- **Only one copy runs** (a per-user Windows mutex), so two JARVIS instances
  can never listen at once.
- When JARVIS is hidden in the tray, a confirmation request brings the window
  back to the front, so a dialog is never waiting off-screen.
- Windows sign-out or shutdown stops JARVIS cleanly and is never blocked.
- "Open/close your interface" voice commands are matched on your PC and only
  show or hide JARVIS's own window. They never reach the AI and can't quit JARVIS.
- JARVIS opts out of Windows background power throttling (a per-process
  setting, no admin), so it stays responsive while hidden in the tray.

## Database protection

- The project contains no database drivers. A test fails if `psycopg`, `pymongo`, `sqlalchemy` or similar are ever imported.
- No action can connect to a database, run a query or scan ports.
- Any connection string in an AI-supplied parameter is rejected.
- pgAdmin, MongoDB Compass, psql, mongosh, DBeaver, DataGrip, SSMS and similar tools cannot be allowlisted.
- PostgreSQL/MongoDB install and data directories, `pgpass.conf`, `pg_hba.conf`, `mongod.cfg`, and dump/backup files are blocked.

JARVIS uses SQLite (Python's built-in `sqlite3`) only for its own settings and approved memory under `data/`.

## Known limitations

Passing tests show these checks work for the cases tested. They do **not**
prove that no operating-system bypass exists.

- **Same-process trust.** The security layer runs in the same Python process as
  the rest of JARVIS. It protects against the *AI model* misbehaving, because
  model output is only ever parsed into `ToolRequest` objects. It does not
  protect against malicious code already running as your Windows user. Such
  code could read anything you can, with or without JARVIS.
- **No OS sandbox.** JARVIS runs with your normal user rights (never as
  administrator). Windows itself does not stop it reading your files; the
  policy layer does. A stronger setup would run JARVIS under a separate,
  restricted Windows account.
- **Path matching is name-based.** Protected locations are recognised by path
  patterns. A database stored in a folder with an unremarkable name, such as
  `D:\stuff\x`, is only protected because file access is deny-by-default
  and you would have to approve that folder yourself. Don't approve folders
  that contain office data.
- **Symlink and junction escapes** are handled by resolving paths before
  checking. The automated test for this is skipped unless Windows Developer
  Mode is enabled.
- **Allowlisted apps run with your rights.** Once you approve an app, JARVIS
  can start it, but it cannot control what you then do inside it. Don't
  allowlist general-purpose tools such as terminals or file managers. They are
  refused anyway.
- **Voice confirmation** depends on speech-recognition accuracy. Power
  actions always also show an on-screen dialog with a Cancel button.
- **Web search** sends the query text to the configured search engine (DuckDuckGo by default) without asking first. A misbehaving model could put conversation text into a query. This is limited to one search per message, and the query is visible in the browser and the reply.
- **Reminders** are stored without confirmation (up to 50, 200 characters each). Their text is marked as data when read back to the model. Treat reminder text as untrusted.
- **Natural voice (edge-tts)** sends JARVIS's reply and reminder text, not your audio, to Microsoft's speech service. Set `JARVIS_TTS_ENGINE=offline` to keep speech fully local.
- **No file-reading tool exists yet.** `FilesystemPolicy` is in place for future use. Any future file tool must open the file first and check the final path of the open handle, to avoid time-of-check/time-of-use races.
- **AI provider**: messages you send are processed by Anthropic (Claude) or
  Google (Gemini), whichever is configured. JARVIS never attaches local files,
  but anything you *say or type*, plus approved memories, is sent.
- **Gemini free tier**: Google states it may use free-tier prompts and replies
  to improve its products, and they may be reviewed by people. Don't say
  office, database or personal details to JARVIS while it uses free Gemini.
  Gemini has the same restrictions as Claude: automatic function calling is off,
  no server-side tools (code execution, Google Search) are enabled, and every
  proposed call goes through the same validator and confirmation flow.
