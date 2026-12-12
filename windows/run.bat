@echo off
rem Starts Hand Control in the background (look for the ring icon in the system tray).
rem Extra options are passed on, e.g.  run.bat --debug
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m handcontrol %*
