# Troubleshooting

Before anything else, check `data\audit.log`. The last lines show what JARVIS
decided and why, e.g. `"event": "action_denied", "reason": ...`.

## Starting up

**"JARVIS will not run as Administrator."**
You started it from an elevated terminal or with "Run as administrator".
Start it from a normal PowerShell window or with `start_jarvis.bat`.

**Double-clicking `start_jarvis.bat` does nothing.**
Run `.\.venv\Scripts\python main.py` in PowerShell instead to see the error.
If the message is "JARVIS is not installed yet", follow
[INSTALL.md](INSTALL.md) step 2.

**`ModuleNotFoundError` (e.g. `PySide6`, `anthropic`).**
The packages aren't installed in the venv. Run
`.\.venv\Scripts\python -m pip install -r requirements.txt`.

**`py -3.12` not found.**
Install Python 3.12 from python.org, with "py launcher" ticked.

## Chat / AI

| JARVIS says | Fix |
|---|---|
| "My AI connection isn't configured..." | `.env` is missing, or the key for the chosen AI is empty. See INSTALL step 3. Make sure the file is named `.env`, not `.env.txt`, and that `JARVIS_AI_PROVIDER` matches the key you filled in |
| "My API key was rejected..." / "My Gemini API key was rejected..." | The key is wrong, has a space in it, or was revoked. Create a new one (Anthropic console or aistudio.google.com/apikey) |
| "The configured Gemini model '...' wasn't found." | Google retired or renamed the model. Set `JARVIS_GEMINI_MODEL` to a current one from ai.google.dev/gemini-api/docs/models |
| "The AI service is having problems..." or "took too long" on Gemini | Google's servers are overloaded for that model (errors 503/504). Wait a few minutes, or set `JARVIS_GEMINI_MODEL=gemini-3.5-flash-lite` |
| "...rate limited (the Gemini free tier has daily limits)" | You used up the free requests for now. Wait (limits reset daily), switch to a `-lite` model, or enable billing in Google AI Studio |
| "...doesn't have permission to use this model." | Set `JARVIS_MODEL` to a model your account can use, e.g. `claude-sonnet-5-5` |
| "I'm being rate limited right now." | Wait a minute. Check your usage limits and credit balance in the console |
| "I can't reach the AI service..." / "took too long" | Check your internet connection, VPN or proxy. Office networks may block `api.anthropic.com` |
| "Another action is already waiting for your confirmation" | Answer or cancel the open confirmation dialog first |

Replies are slow: on Claude set `JARVIS_EFFORT=low` or use `claude-sonnet-5-5`/`claude-haiku-5-5`. On Gemini try a `-lite` model.

JARVIS picks the wrong action or none: smaller models are less reliable at choosing tools. Try a larger model. Safety isn't affected: every action is still checked and sensitive ones still need your confirmation.

## Voice

**MIC LIVE is on but JARVIS never reacts, or it says "I can't hear anything from ...".**
JARVIS is listening to a silent microphone: a muted headset, or one that isn't
plugged in or worn. Open **⚙ Settings → General → Microphone** and pick the one you
use (e.g. "Microphone (Realtek(R) Audio)" is the laptop's built-in mic). JARVIS
remembers the choice. The warning appears after about 5 seconds of total
silence.

**The mic button does nothing, or the mic indicator never lights.**
- Open Windows **Settings > Privacy & security > Microphone** and allow
  desktop apps to use the microphone.
- Check that the correct default input device is selected in
  **Settings > System > Sound**.
- If another app holds the mic exclusively (some call apps), close it.

**"Speech model failed to load."**
The first use downloads about 140 MB. Check your internet connection, then press
the mic button again. If it keeps failing, delete `data\models` and retry.

**It mishears me.**
Speak after the mic lights, then pause briefly at the end. Try
`JARVIS_STT_MODEL=small.en` for better accuracy, at some cost in speed. A quieter
room helps, and so does a headset.

**The wake word isn't detected.**
The phrase must *start* what you say: "Hey Jarvis, what time is it?". Untick
and re-tick **Wake word** after changing `JARVIS_WAKE_WORD`.

**Saying "confirm" doesn't work.**
On purpose, spoken confirmations are ignored while JARVIS is speaking and for a
moment afterwards, so it can't confirm by hearing itself. Wait until it stops,
then say the phrase shown in the dialog (e.g. "confirm shutdown"), or click
the button.

**JARVIS answers on screen but I don't hear it.**
It is speaking through another output, e.g. a headset you aren't wearing.
Choose your speaker in **⚙ Settings → General → Speaker** and press **Test**.

**No sound, or a robotic voice.**
JARVIS fell back to the offline Windows voice because the natural voice needs
internet. Check your connection, or set `JARVIS_TTS_ENGINE=offline` to always
use the local voice. Make sure the output device isn't muted.

**JARVIS keeps talking.** Click the reactor or press **Esc**.

**It answers things I didn't mean for it.** That's conversation mode picking up
speech in the 8 seconds after a reply. Turn it off in **Settings → General**.

## Tray and start-up

**I closed the window but JARVIS still answers.** That's by design: closing
hides it to the tray. Right-click the round tray icon (near the clock, maybe
under the **^** arrow) and choose **Quit JARVIS**.

**"JARVIS is already running".** Another copy is in the tray. Click its icon
to open it.

**It didn't start when I signed in.** Check that **Settings → General → Start
JARVIS automatically** is ticked and that `JARVIS.lnk` exists in `shell:startup`
(Win+R). If you moved the JARVIS folder, untick and re-tick the box to
recreate the shortcut. Windows **Settings → Apps → Startup** must also allow it.

## Actions

**JARVIS refuses or fails to open an app.**
It isn't on the allowlist, the name doesn't match, or the `.exe` path doesn't
exist. Open **Settings > Applications** to see allowed apps and refused entries.
See [CONFIGURATION.md](CONFIGURATION.md#allowing-more-applications).

**It won't close an app.**
JARVIS only closes apps it opened in the current session, and it asks
them to close politely. Apps with unsaved work may show their own "Save?"
prompt.

**Volume control fails.**
Volume control needs a working default playback device. Plug in or select one,
then try again.

**A shutdown or restart is counting down and I want to stop it.**
Click **Cancel** on the red banner, or say "cancel shutdown". From any
terminal, `shutdown /a` also aborts it.

**Reminders didn't pop up.**
JARVIS must be running. Reminders that came due while it was closed are shown
as "missed" the next time it starts.

## Tests

`pytest` shows 1 skipped test. This is expected: the symlink test needs Windows
Developer Mode. Any failure is a real problem. Please report it with the
output.
