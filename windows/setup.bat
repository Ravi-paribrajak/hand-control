@echo off
rem Hand Control setup: finds Python 3.12-3.14, makes a private .venv folder, installs what the
rem app needs and checks this PC. Run it again any time; it only adds what is missing.
setlocal EnableExtensions
cd /d "%~dp0"
title Hand Control setup
echo Hand Control setup
echo.

rem HANDCONTROL_PYTHON picks a specific Python, e.g.  set HANDCONTROL_PYTHON=C:\Python313\python.exe
set "PY=%HANDCONTROL_PYTHON%"
for %%V in (3.13 3.12 3.14) do (
  if not defined PY (
    py -%%V -c "import sys; sys.exit(sys.maxsize < 2**32)" >nul 2>&1 && set "PY=py -%%V"
  )
)
if not defined PY (
  python -c "import sys; sys.exit(not ((3, 12) <= sys.version_info[:2] <= (3, 14) and sys.maxsize > 2**32))" >nul 2>&1 && set "PY=python"
)
if not defined PY goto :nopython

echo Using Python:
%PY% -c "import sys, platform; print(' ', platform.python_version(), platform.machine())"
if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)
echo Installing packages, the first time takes a few minutes ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto :fail

echo.
echo Checking this PC ...
".venv\Scripts\python.exe" tools\selftest.py
echo.
echo Setup finished. Start Hand Control with run.bat
pause
exit /b 0

:nopython
echo Python 3.12, 3.13 or 3.14 - 64-bit - is needed and was not found.
echo.
echo Install it with this command, then run setup.bat again:
echo     winget install Python.Python.3.13
echo or download it from https://www.python.org/downloads/
pause
exit /b 1

:fail
echo.
echo Setup failed, see the messages above.
pause
exit /b 1
