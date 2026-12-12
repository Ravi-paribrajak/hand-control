@echo off
rem Builds dist\HandControl\HandControl.exe (and a zip of it) that runs without Python.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Run setup.bat first.
  pause
  exit /b 1
)
set "PYEXE=.venv\Scripts\python.exe"
%PYEXE% -m pip install --disable-pip-version-check -q -r requirements-dev.txt
if errorlevel 1 goto :fail
echo Running the tests ...
%PYEXE% -m pytest tests -q -p no:cacheprovider
if errorlevel 1 goto :fail
echo Building HandControl.exe ...
%PYEXE% -m PyInstaller --noconfirm --clean HandControl.spec
if errorlevel 1 goto :fail
echo Checking the built app starts ...
%PYEXE% -m pytest tests\test_win32_live.py -q -p no:cacheprovider -k built_exe
if errorlevel 1 goto :fail
powershell -NoProfile -Command "Compress-Archive -Path 'dist\HandControl' -DestinationPath 'dist\HandControl-windows.zip' -Force"
if errorlevel 1 goto :fail
echo.
echo Done:
echo   dist\HandControl\HandControl.exe
echo   dist\HandControl-windows.zip   (to copy to another PC)
pause
exit /b 0

:fail
echo.
echo Build failed, see the messages above.
pause
exit /b 1
