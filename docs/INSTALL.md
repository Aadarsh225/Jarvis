# Installing JARVIS

JARVIS runs on **Windows 10/11** with **Python 3.12**. It needs no administrator
rights, and you should not give it any: JARVIS refuses to start as Administrator.

## 1. Requirements

| What | Why |
|---|---|
| Windows 10 or 11 | Volume, lock screen and power control use Windows APIs |
| Python 3.12 (python.org installer, "py launcher" ticked) | Runtime |
| Git | To download the code |
| A Gemini **or** Claude API key | JARVIS's "brain". Gemini has a free tier; Claude is paid per use |
| Microphone and speakers (optional) | Voice. Typing works without them |
| About 1.5 GB of disk space | Python packages, plus a 140 MB offline speech model |

## 2. Download and install

Open **PowerShell** as your normal user (not "Run as administrator"):

```powershell
cd $HOME\Desktop
git clone https://github.com/Aadarsh225/Jarvis.git
cd Jarvis
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -r requirements.txt
```

If PowerShell blocks scripts, you don't need to activate the venv. Use the
`.\.venv\Scripts\python` path as shown above.

## 3. Add your API key

JARVIS works with **Gemini** (Google, free tier) or **Claude** (Anthropic,
paid). You need only one.

```powershell
copy .env.example .env
notepad .env
```

**Gemini:** create a key at https://aistudio.google.com/apikey (sign in with
a *personal* Google account). Paste it after `GEMINI_API_KEY=`, with no spaces
or quotes:

```
GEMINI_API_KEY=AIza...your key...
```

**Claude:** create a key at https://console.anthropic.com/ under
**Settings > API keys** and paste it after `ANTHROPIC_API_KEY=`.

If you fill in only one key, JARVIS uses that AI. If you fill in both, it uses
Claude unless you set `JARVIS_AI_PROVIDER=gemini`. Save the file and check it
is named `.env`, not `.env.txt`. **Settings > General** shows which AI is in use.

`.env` is git-ignored, so it never gets committed. JARVIS reads the key once and
removes it from its own environment, so programs it starts can't see it.

## 4. Check the install

```powershell
.\.venv\Scripts\python -m pytest -q
```

Expected result: all tests pass, plus one skipped test (the symlink test needs
Windows Developer Mode).

## 5. Start JARVIS

```powershell
.\.venv\Scripts\python main.py
```

You can also double-click **`start_jarvis.bat`**, which starts JARVIS without
a console window.

The first time you press the mic button, JARVIS downloads the offline speech
model (`base.en`, about 140 MB) into `data\models`. After that, speech
recognition works without internet.

### Start with Windows (optional)

JARVIS never adds itself to startup. To do it yourself, press **Win+R**, type
`shell:startup` and press Enter. Then right-click in that folder,
choose **New > Shortcut**, and point it at `start_jarvis.bat` in your JARVIS
folder.

## Updating

```powershell
cd $HOME\Desktop\Jarvis
git pull
.\.venv\Scripts\python -m pip install -r requirements.txt
```

Your `.env`, `config\security_policy.local.json` and everything in `data\`
(memories, reminders, audit log) are git-ignored and are kept.

## Uninstalling

Close JARVIS and delete the `Jarvis` folder. JARVIS writes nothing outside it:
no registry keys, services or scheduled tasks. Remove the Startup shortcut if
you made one, and revoke the API key in the Anthropic console if you no longer
need it.
