@echo off
setlocal
cd /d "%~dp0" || exit /b 1
call "%~dp0scripts\environment.cmd" || exit /b 1
cd /d "%~dp0Studio" || exit /b 1
node --test test_security.mjs test_inference.mjs test_toolbox.mjs || exit /b 1
"%WHISPER_PYTHON%" -B -m unittest -v test_startup test_installation test_studio test_sdk test_memory test_toolbox || exit /b 1
cd /d "%~dp0Avatar" || exit /b 1
node --check bridge.js || exit /b 1
node tests\hidden_controls.js || exit /b 1
"%WHISPER_PYTHON%" -B -m unittest discover -s tests -v || exit /b 1
if exist "..\.venv-piper\Scripts\python.exe" set "VOICE_PYTHON=..\.venv-piper\Scripts\python.exe"
"%VOICE_PYTHON%" -B -m unittest discover -s tests -p voice_server_checks.py -v || exit /b 1
exit /b 0
