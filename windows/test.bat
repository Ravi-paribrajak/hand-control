@echo off
rem Runs every test, including the ones that need real Windows (tests\test_win32_live.py).
rem Safe: your mouse goes back where it was and nothing on your PC is closed or changed.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements-dev.txt
".venv\Scripts\python.exe" -m pytest tests -v -p no:cacheprovider %*
set RESULT=%ERRORLEVEL%
echo.
if %RESULT%==0 (echo All tests passed.) else (echo Some tests failed - scroll up for details.)
pause
exit /b %RESULT%
