@echo off
rem Shared by the launchers and Test.cmd. The caller supplies SETLOCAL.
set "VOICE_PYTHON=%~dp0..\.venv\Scripts\python.exe"
if not defined WHISPER_PYTHON (
    set "WHISPER_PYTHON=%VOICE_PYTHON%"
    rem Preserve existing split installations that use the adjacent WhisperWriter environment.
    if not exist "%~dp0..\.venv\Lib\site-packages\PyQt5\__init__.py" if exist "%~dp0..\..\Whisper\whisper-writer\venv\Scripts\python.exe" set "WHISPER_PYTHON=%~dp0..\..\Whisper\whisper-writer\venv\Scripts\python.exe"
)
if not exist "%VOICE_PYTHON%" goto :missing
if not exist "%WHISPER_PYTHON%" goto :missing
exit /b 0

:missing
echo Python environment missing. Run Setup.cmd in the project root.
exit /b 1
