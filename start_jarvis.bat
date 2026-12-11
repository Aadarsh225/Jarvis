@echo off
rem Starts JARVIS without a console window. Never run this as Administrator.
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo JARVIS is not installed yet. See docs\INSTALL.md
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" main.py
