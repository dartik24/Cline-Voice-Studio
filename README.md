# Cline Voice Studio

Cline Voice Studio is a native Windows app for giving coding tasks to Cline agents by voice or keyboard. Whisper transcribes your speech, Ollama runs the model locally, and the Cline SDK handles tool requests. Each animated shape represents an agent with its own workspace, conversation and approvals. You can listen to one agent while typing to another.

![Studio showing one agent thinking, another speaking and a third waiting for approval](docs/studio.png)

*Sample conversations with simulated agents.*

[Install on Windows](#install-on-windows) | [Try a first task](#try-a-first-task) | [Voice controls](#voice-controls) | [Troubleshooting](#troubleshooting)

> [!IMPORTANT]
> Each chat works in a private copy. Click **Merge...** to review and apply files to the original project. **Closing Studio discards unmerged work after confirmation.** New agents have **Sandbox commands** enabled. Enabling **Global commands** allows approved shell commands to use your Windows permissions. Whisper and Piper run locally. Approved web searches send the query to DuckDuckGo. See the [Studio guide](docs/studio.md).

## Install on Windows

Start with **64-bit Windows 11 or Windows 10 22H2** and an internet connection for the initial downloads. You'll need a microphone for voice input and speakers or headphones for playback. You can also type. Studio runs without a browser, VS Code, Cline Desktop, WhisperWriter or a paid API key.

### 1. Install the prerequisites

Open **Start**, search for **PowerShell**, and launch it as your regular Windows user. Run the commands below in PowerShell. If a program is already installed, check its version before reinstalling.

| Component | How to install |
| --- | --- |
| [Git for Windows](https://git-scm.com/install/windows) | Download the x64 installer and keep Git available from the command line. |
| [Python install manager](https://www.python.org/downloads/windows/) | Install the manager. You'll install the required 64-bit Python 3.11 runtime in the next step. |
| [Node.js](https://nodejs.org/en/download) | Select **24.x**, **Windows**, **x64** and **Installer (.msi)**. Keep npm and the PATH option enabled. Setup requires Node 24 or later. |
| [Ollama for Windows](https://ollama.com/download/windows) | Run the installer and open Ollama from Start. It provides the local model service. |
| [FFmpeg for Windows](https://www.gyan.dev/ffmpeg/builds/) | Install a build that includes **ffplay.exe**. Follow the instructions below. |

For FFmpeg, the easiest option is to use Windows Package Manager in PowerShell.

```powershell
winget install "FFmpeg (Essentials Build)"
```

If you don't have `winget`, download the **release essentials ZIP** from the FFmpeg builds page. Extract it to a permanent folder, then find the `bin` folder that contains `ffplay.exe`. Search Start for **Edit environment variables for your account**. Under **User variables**, select **Path**, then **Edit** and **New**. Paste the full path to that `bin` folder and save.

### 2. Install Python 3.11 and verify your tools

Close and reopen PowerShell so it picks up the new PATH entries. With the [Python install manager](https://docs.python.org/3/using/windows.html#installing-runtimes), run the following command. Skip it if `py -3.11 --version` already reports Python 3.11.

```powershell
py install 3.11
```

Check each prerequisite. If any command fails, fix it before continuing.

```powershell
git --version
py -3.11 -c "import platform; print(platform.python_version(), platform.architecture()[0])"
node --version
npm.cmd --version
ollama --version
ffplay -version
```

Look for **3.11.x 64bit** in the Python output and **v24** or higher for Node. The last command should print an FFplay version and build information.

### 3. Download the project

These commands create a folder under your Windows user profile and open it in PowerShell. If you've already cloned this repository, go to that folder instead.

```powershell
Set-Location $HOME
git clone https://github.com/dartik24/Cline-Desktop-VUI-Wrapper.git
Set-Location .\Cline-Desktop-VUI-Wrapper
```

You should see `Setup.cmd`, `Start Studio.cmd`, `Studio` and `Avatar` when you run `Get-ChildItem`. Keep these folders together. Studio uses shared voice components in `Avatar`.

### 4. Install Studio and cache Whisper

From the project folder, run the setup script once.

```powershell
.\Setup.cmd
```

Setup creates a local `.venv`, checks the Python packages and installs the pinned Cline SDK dependencies. It downloads Whisper's English `small.en` model into your user cache and verifies the [Piper US English Lessac voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) (about 63 MB) under `models\piper`. You don't need to activate the virtual environment manually. Windows speech takes over if Piper is unavailable.

Wait for **Dependencies ready. Open Start Studio.cmd.** If setup reports an error, see [Troubleshooting](#troubleshooting). The Ollama model is a separate download.

### 5. Choose a local model

Run `ollama list` to see what you already have. Choose a model that supports tool calls so the agent can read files and perform tasks. If you need one, [Qwen 3 8B](https://ollama.com/library/qwen3:8b) is an example with a download of about 5.2 GB. Choose a smaller tool-capable model if you have limited memory.

```powershell
ollama pull qwen3:8b
ollama list
```

Confirm that the model name appears in the list. You only need to download each model once.

### 6. Launch Studio

Double-click **Start Studio.cmd** in File Explorer, or run the following command from the project folder.

```powershell
& ".\Start Studio.cmd"
```

Studio starts the Cline worker, loads Whisper and checks Ollama at `127.0.0.1:11434`. If Ollama isn't running, Studio starts it in the background. Wait for **Send** to become available and choose your installed model from the **Ollama** menu.

**Optional desktop shortcut.** From the project folder, run `.\scripts\New-Shortcut.ps1`. The shortcut opens Studio without a console. To refresh an existing shortcut for this checkout after an icon update, run `.\scripts\New-Shortcut.ps1 -Refresh`. If your PowerShell policy blocks the script, you can keep using **Start Studio.cmd**. If you move the project, rename the old shortcut and run the script again.

## Try a first task

1. Select **Agent 01** and choose **Folder**. Pick the cloned project folder so the agent can read this README. The default `task` folder starts empty.
2. Choose **Plan** to limit the agent to reads and searches. Type the following request and press **Enter**.

   > Read README.md and tell me in two sentences what this app does. Do not edit files or search the web.

3. Review the requested file path. Choose **Approve once** if it matches your request. The answer should appear in the chat and play aloud if **Read replies** is enabled.
4. With the message box empty, press **Space** and ask a follow-up question in English. Pause briefly to finish recording. If Windows blocks recording, enable microphone access for desktop apps in Windows Settings.

**Act** can edit files and run commands. The first task copies the selected folder to a [private sandbox](docs/studio.md#private-sandboxes). Use **New session** for a fresh copy. All tools start with manual approval. Review each request before enabling [automatic approvals](docs/studio.md#tool-approvals).

## Voice controls

| Action | Control |
| --- | --- |
| Talk or cancel recording | Press **Space** with an empty message box, or click the center shape. |
| Send a typed message | **Enter** sends. **Shift+Enter** adds a line. |
| Switch agents | Click an orbiting shape. Hover to see its status. |
| Create another agent | Click **+ Agent**, select its shape and choose a working folder. |
| Delegate work | In **Act**, enable **Delegate tasks** in **Tools and approvals**. Ask the parent to give up to three independent tasks to children. [Review the workflow](docs/studio.md#delegating-work). |
| Choose a context window | Before starting a chat, select **Auto** or **8K** through **128K** beside **Context**. Studio remembers your choice for each model. |
| Choose tools and approvals | Select an agent and open **Tools and approvals** to change global, agent and chat settings. [See the panel](docs/studio.md#agent-tools). |
| Inspect an action | Click the triangle beside a command, edit or other tool action in the chat. [See an example](docs/studio.md#inspecting-actions). |
| Limit local commands | Enable **Sandbox commands** and leave **Global commands** disabled. [Web lookups are separate](docs/studio.md#sandbox-and-global-commands). |
| Read documents | Ask about a PDF, DOCX, PPTX, XLSX, CSV or TSV in the working copy. [See examples and limits](docs/studio.md#reading-documents). |
| Review an agent's files | Click **Open sandbox** after starting its first task. |
| Apply changes | Click **Merge...** while the agent is idle, check the files you want and choose **Merge selected**. |
| Manage persistent memory | Click **Memory** by the Studio logo to search, pin, edit or delete notes and set the recall budget. |
| End a task | Use **Manage** and select **End task and remove sandbox**. The chat stays in history. |
| Reduce context usage | Watch the token meter and click **Compress** while the agent is idle. Your visible chat stays intact. |
| Interrupt a spoken report | Start recording and speak. Typing or switching agents leaves the report playing. |
| Disable speech for one agent | Select it and clear **Read replies**. **Stop audio** clears playback for all agents. |

Two light trails indicate thinking. An amber ring means an agent needs approval. See the [Studio guide](docs/studio.md) for parallel tasks, approvals, search and chat history.

## Shared memory

Say or type **Remember globally that I prefer short spoken answers** to save a preference for all agents. **Remember that this project uses Python 3.11** shares a note with agents working from the same original folder. For a private note, say **Remember for this agent that I prefer detailed reviews**. To save a completed report, ask **Summarize this folder and save it in project memory**.

Open **Memory** to manage notes. Studio stores them locally and retrieves relevant notes before each task. Deleting a chat also deletes its learned notes. Deleting an agent clears its private notes before the number is reused. Global notes have a 64 KiB storage budget and compress automatically. See [memory settings and retention](docs/studio.md#persistent-memory).

## Troubleshooting

| Problem | What to check |
| --- | --- |
| PowerShell cannot find a command | Reopen PowerShell after installation. Use `Get-Command git, py, node, npm.cmd, ollama, ffplay` to check which executables Windows finds. |
| Setup reports an incompatible `.venv` | Verify Python 3.11 x64 and run setup in a fresh clone. Keep existing environments intact. |
| The model list is empty | Run `ollama list`. If the service is unavailable, open Ollama and check `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. Reopen Studio after downloading a model. |
| The agent replies but cannot use tools | Choose a tool-capable model. Start a **New session** to change the model or folder for an existing conversation. |
| Voice input fails | Check the default recording device and desktop microphone permission. Run `.\Setup.cmd` as the same Windows user who launches Studio to cache Whisper. |
| There is no spoken output | Enable **Read replies** for the selected agent, verify `ffplay -version` and check the Windows output device. Run `.\.venv\Scripts\python.exe scripts\install_voice.py` to retry the Piper model download. Short cues and fallback playback use a Windows SAPI voice. |
| The shortcut closes immediately | Launch `& ".\Start Studio.cmd"` in PowerShell to see any startup errors. |

## Development

Use a separate checkout to run the simulated test suite without downloading Whisper or an Ollama model.

```powershell
.\Setup.cmd --no-model
.\Test.cmd
```

Tests simulate model responses, web searches and microphone input. Windows speech tests render temporary files without playing audio. The Windows CI workflow runs the same commands.

- [Studio](Studio/) contains the PyQt5 interface, 3D avatars, SDK worker and tests.
- [Avatar](Avatar/README.md) contains the shared audio components and an optional VS Code client. Studio setup does not modify VS Code extensions.
- [Studio guide](docs/studio.md) covers local data storage, removing agents and the older split installation.

This independent project uses the Cline SDK. Studio keeps its own sessions and does not attach to existing Cline Desktop or VS Code conversations.
