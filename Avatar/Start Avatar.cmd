@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call "%~dp0..\scripts\environment.cmd"
if errorlevel 1 (
  pause
  exit /b 1
)
"%WHISPER_PYTHON%" -B avatar.py
if errorlevel 1 pause
