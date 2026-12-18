@echo off
setlocal
cd /d "%~dp0Studio" || exit /b 1
call "%~dp0scripts\environment.cmd"
if errorlevel 1 (
  pause
  exit /b 1
)
if not exist node_modules\@cline\sdk\package.json (
  echo Run Setup.cmd in the project root to install the Cline SDK.
  pause
  exit /b 1
)
"%WHISPER_PYTHON%" -B studio.py
if errorlevel 1 pause
