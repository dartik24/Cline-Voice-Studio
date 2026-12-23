# Troubleshooting

[Windows installer](../README.md#windows-installer) · [Source setup](install-from-source.md) · [Studio guide](studio.md) · [Local data folder](studio.md#local-data-folder)

## Installation and startup

| Problem | What to check |
| --- | --- |
| The shortcut closes immediately | For the installed app, try the Start menu entry and rerun the installer if needed. For a source checkout, launch `& ".\Start Studio.cmd"` in PowerShell to see any startup errors. |
| PowerShell cannot find a command | Reopen PowerShell after installation. Use `Get-Command git, py, node, npm.cmd, ollama, ffplay` to check which executables Windows finds. |
| Setup reports an incompatible `.venv` | Verify Python 3.11 x64 and run setup in a fresh clone. Keep existing environments intact. |
| Studio says SDK stopped | In the [local data folder](studio.md#local-data-folder), run `Get-Content .\worker.log -Tail 60` in PowerShell. Review diagnostic text for private information before sharing. |
| An older checkout closes during Whisper startup | Close Studio and run `git pull --ff-only` from the project folder on `main`. Reopen **Start Studio.cmd**. The isolated [speech process](studio.md#voice-input-recovery) uses the existing Python environment and cached model. |

## Models and tools

| Problem | What to check |
| --- | --- |
| Ollama's model list is empty | In the installed app, open **Settings → Downloads and application updates**, select an optional model, click **Continue** and restart Studio. For a source checkout, run `ollama list`. Check the default local server with `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. Refresh the model list after downloading a model. |
| Basalt, LM Studio or vLLM has no models | Check the selected [inference engine](studio.md#inference-engines), its port and its model location. Click refresh beside the model menu. For startup errors, check the message at the bottom of Studio. |
| A server stays running after exit | Studio leaves independently started servers running. To let Studio manage Ollama, quit the Ollama tray app before starting Studio. The LM Studio desktop app can stay open after Studio stops its API server. |
| The agent replies but cannot use tools | Choose a tool-capable model. **Chat** has no tools. **Plan** limits actions to inspection and searches. In **Act**, check the selected agent's enabled tools and send a new request. |
| Qwen says it cannot run Python | Use **Act** on an independent or parent agent. For trusted code, enable **Global commands** and keep **Ask first**. Studio accepts single commands and lists. Review each command before approving. **Sandbox commands** alone cannot execute Python. |
| Ollama settings seem unchanged | **Save** applies when Studio next starts Ollama. A running server keeps its current settings. See [how to restart or reconnect](studio.md#ollama-startup). |
| Responses slow down in long chats | Expand [Performance](studio.md#performance) to compare queue wait, first text and first audio. Try **Recent turns** if older instructions and attachments are unnecessary. |
| Send is disabled after attaching a file | Wait for extraction or the vision check. Read the message below the input. Click the filename to remove an unreadable file or an unsupported image. |
| A child cannot find an attached file by path | Ask about the shared content by filename. To let a child edit a file, put it in the parent's working copy before creating that child. |

## Voice input and playback

| Problem | What to check |
| --- | --- |
| Voice input fails | Check the default recording device and desktop microphone permission. If Whisper stopped, press **Talk** and record again. Typed chat and spoken replies remain available. For `small.en` errors, select **Whisper small.en** under **Settings → Downloads and application updates**, click **Continue** and restart. For a source checkout, rerun `.\Setup.cmd`. |
| There is no spoken output | Enable **Read replies** and check the Windows output device. Retry Piper under **Settings → Downloads and application updates**. For a source checkout, verify `ffplay -version` and run `.\.venv\Scripts\python.exe scripts\install_voice.py`. Short cues and fallback playback use a Windows SAPI voice. |

See [diagnostics and SDK dependencies](studio.md#development-and-troubleshooting) for log locations and dependency recovery.
