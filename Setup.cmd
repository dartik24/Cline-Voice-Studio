@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=.venv\Scripts\python.exe"
where node.exe >nul 2>&1 || goto :node
where npm.cmd >nul 2>&1 || goto :node
node -e "process.exit(Number(process.versions.node.split('.')[0]) >= 24 ? 0 : 1)" || goto :node

if not exist "%PY%" (
    if exist .venv goto :incompatible
    py -3.11 -m venv .venv || python -m venv .venv || goto :python
)
"%PY%" -c "import sys; sys.exit(sys.version_info[:2] != (3, 11) or sys.maxsize <= 2**32)" || goto :incompatible
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt || exit /b 1
"%PY%" -m pip check || exit /b 1
call npm.cmd ci --prefix Studio --ignore-scripts --no-audit --no-fund || exit /b 1
if /i "%~1"=="--no-model" goto :done
echo Preparing local Piper speech...
"%PY%" -B scripts\install_voice.py || echo Piper download failed. Windows speech will be used. Rerun setup to retry.
echo Preparing the English Whisper model for offline use...
"%PY%" -c "from faster_whisper import WhisperModel; WhisperModel('small.en', device='cpu', compute_type='int8')" || exit /b 1
:done
where ollama.exe >nul 2>&1 || echo Check that Ollama is installed with a tool-capable model.
where ffplay.exe >nul 2>&1 || echo Add ffplay to PATH to hear spoken replies.
echo Dependencies ready. Open Start Studio.cmd.
exit /b 0

:node
echo Install Node.js 24 or later with npm and reopen your terminal.
exit /b 1
:python
echo Install 64-bit CPython 3.11 and reopen your terminal.
exit /b 1
:incompatible
echo The existing .venv is not a 64-bit Python 3.11 environment. It was left in place.
echo Use a fresh checkout for setup. Existing split installations can still run the launchers.
exit /b 1
