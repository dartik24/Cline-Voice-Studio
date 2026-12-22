# Liminal Studio

[![Download for Windows x64](docs/download-windows.svg)](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe)

[Windows installer (.exe)](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe) · [v0.0.1 release notes](https://github.com/dartik24/Liminal-Studio/releases/tag/v0.0.1) · Windows 10 22H2 or Windows 11, 64-bit

Liminal Studio is a native Windows app for working with Cline agents by voice or keyboard. Ask a question, share a window for a UI review, or delegate a coding task. Each chat works in a private copy of your folder so you can review changes before merging them.

Whisper transcribes your speech, Ollama runs the selected model, the Cline SDK handles tools, and Piper reads replies aloud. Text and speech can start together as the model responds. You can listen to one agent while typing to another.

[Windows installer](#windows-installer) | [Install from source](#installing-from-source) | [Updates](#updating-the-installed-app) | [First task](#try-a-first-task) | [Tools](#tools-and-skills) | [Ollama settings](docs/studio.md#ollama-startup) | [Controls](#voice-controls) | [Troubleshooting](#troubleshooting)

## Studio in action

These silent GIFs show the desktop app using sample files, simulated model replies and replayed search results.

<details open>
<summary><strong>Review a Python file in the sandbox</strong> · 13 seconds</summary>

![The user approves a read of stats.py in the sandbox. Agent 01 spots a division by zero when the input list is empty and suggests a test.](docs/demo-python-review.gif)

</details>

<details>
<summary><strong>Delegate a code review to two child agents</strong> · 16 seconds</summary>

![After approval, two child agents review the checkout code and tests. The parent reports a coupon bug and suggests a test.](docs/demo-team.gif)

</details>

<details>
<summary><strong>Drop a CSV into chat and ask about sales</strong> · 9 seconds</summary>

![Studio reads sales.csv and reports that coffee led with 58 of the 120 cups sold.](docs/demo-files.gif)

</details>

<details>
<summary><strong>Search the web for NASA research on solar eclipses</strong> · 14 seconds</summary>

![The user approves a web search. Studio displays two NASA sources and the agent explains why researchers study the Sun's corona during a total eclipse.](docs/demo-search.gif)

See [NASA Eclipse Science](https://science.nasa.gov/eclipses/nasa-research/) and [Eclipses Frequently Asked Questions](https://science.nasa.gov/eclipses/faq/).

</details>

> [!IMPORTANT]
> **Choose what happens when you close Studio.** **Keep sandboxes** reopens each chat with its working files and restores child agents idle. **Discard sandboxes** removes unmerged work and child chats. To apply edits to the original project, use **To parent...** for child edits, then **Merge...** on the parent. [See sandbox retention](docs/studio.md#private-sandboxes).

**For local use**, select a locally installed model on a local Ollama server. After downloading the models you need, turn off **Check GitHub for updates on launch** in the installed app. Leave online tools and **Global commands** disabled. Web search sends queries to DuckDuckGo, paper searches and DOI lookups contact Crossref, and [web fetches](docs/studio.md#web-search) contact approved public destinations. Review queries, URLs and screenshot previews for private information before sharing.

**The working copy protects your edits.** It does not isolate processes from Windows. [Global commands](docs/studio.md#sandbox-and-global-commands) starts disabled. If enabled, approved commands can access other files and the network with your Windows permissions.

## Install on Windows

Start with **64-bit Windows 11 or Windows 10 22H2** and an internet connection for the initial downloads. You'll need a microphone for voice input and speakers or headphones for playback. You can also type. Studio runs without a browser, VS Code, Cline Desktop or a paid API key.

| Choose this path | What you need |
| --- | --- |
| [Windows installer](#windows-installer) | [Download LiminalStudio-Setup.exe](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe) or [build it locally](installer/README.md). Python, Node.js and FFplay are included. |
| [Install from source](#installing-from-source) | A source ZIP or Git checkout and the prerequisites below. Use this path if a release has no installer attached. |

### Windows installer

1. Click **Download for Windows** above. Close any running copy of Studio, choose **Keep sandboxes** if prompted, then open **LiminalStudio-Setup.exe**. This prerelease is unsigned, so Windows may show an unknown-publisher warning. You can compare the file's SHA-256 with the [release notes](https://github.com/dartik24/Liminal-Studio/releases/tag/v0.0.1).
2. Install for your Windows account. The wizard creates a Start menu entry and offers a desktop shortcut. If you already have a source shortcut with the same name, rename it first to keep both.
3. Open **Liminal Studio**. Choose Whisper for voice input and Piper for speech. Setup detects local Ollama installations and can install Ollama with Windows Package Manager. If WinGet is unavailable, use [Ollama for Windows](https://ollama.com/download/windows) and retry.
4. Choose **Use existing models or download later**, or select a Qwen 3 model to download. A model is required to start a chat. Click **Continue**. To defer downloads, click **Skip downloads** and return to **Settings → Downloads and application updates** later.

![First launch options on a computer without Ollama, including local voice models and update checks](docs/installer.png)

Once you have a model, [try a first task](#try-a-first-task). You can skip the source setup, including Git, PowerShell and WhisperWriter.

### Updating the installed app

By default, the installed app checks GitHub for a newer stable release before opening chats. Choose **Yes** to download it and finish the installer, or **No** to keep working. Studio verifies the file size and SHA-256 digest reported by GitHub before starting the installer. If the check times out or you’re offline, Studio opens the current version.

To stop checks, open **Settings → Downloads and application updates**, clear **Check GitHub for updates on launch**, then choose **Skip downloads** to save without downloading models. For a source checkout, follow [Update with Git](#updating-an-existing-checkout).

Updates and uninstalls leave the profile intact, including chat history, memory, settings, skills, SDK state and retained sandboxes. On normal exit, choose **Keep sandboxes** to retain pending work. Discarded edits cannot be recovered by updating. Ollama and downloaded models stay installed. See [where Studio keeps your files](docs/studio.md#local-data-folder).

## Installing from source

Follow the remaining installation steps only for a source checkout.

### 1. Install the prerequisites

Open **Start**, search for **PowerShell**, and launch it as your regular Windows user. Run the commands below in PowerShell. If a program is already installed, check its version before reinstalling.

| Component | How to install |
| --- | --- |
| [Git for Windows](https://git-scm.com/install/windows) | Download the x64 installer and keep Git available from the command line. |
| [Python install manager](https://www.python.org/downloads/windows/) | Install the manager. You'll install the required 64-bit Python 3.11 runtime in the next step. |
| [Node.js](https://nodejs.org/en/download) | Select **24.x**, **Windows**, **x64** and **Installer (.msi)**. Keep npm and the PATH option enabled. Setup requires Node 24 or later. |
| [Ollama for Windows](https://ollama.com/download/windows) | Run the installer and open Ollama from Start. It provides the local model service. |
| [FFmpeg for Windows](https://www.gyan.dev/ffmpeg/builds/) | Install a build that includes **ffplay.exe**. Follow the instructions below. |
| [WhisperWriter](#install-whisperwriter-for-a-split-setup) | **Required for the WhisperWriter split setup only.** For a standard installation, `Setup.cmd` installs Faster Whisper and the speech detector directly. |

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

**If you have the source ZIP**, use **Extract All** in File Explorer. Open the extracted folder containing `Setup.cmd` in PowerShell and continue with step 4. Keep the folder in a permanent location if you plan to create a desktop shortcut.

These commands create a folder under your Windows user profile and open it in PowerShell. If you've already cloned this repository, go to that folder instead.

```powershell
Set-Location $HOME
git clone https://github.com/dartik24/Liminal-Studio.git Liminal-Studio
Set-Location .\Liminal-Studio
```

You should see `Setup.cmd`, `Start Studio.cmd`, `Studio` and `Avatar` when you run `Get-ChildItem`. Keep these folders together. Studio uses shared voice components in `Avatar`.

### 4. Install Studio and cache Whisper

From the project folder, run the setup script once.

```powershell
.\Setup.cmd
```

Setup creates a local `.venv`, checks Python wheels against [requirements.lock](requirements.lock) and installs the locked Cline SDK dependencies. It downloads a pinned revision of Whisper's English `small.en` model into your user cache. Setup and the offline transcription process both verify the four model files by SHA-256 before use. Setup also verifies the [Piper US English Lessac voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) (about 63 MB) under `models\piper`. You don't need to activate the virtual environment manually. Windows speech takes over if Piper is unavailable.

Wait for **Dependencies ready. Open Start Studio.cmd.** If setup reports an error, see [Troubleshooting](#troubleshooting). The Ollama model is a separate download.

#### Install WhisperWriter for a split setup

For a standard installation, skip to step 5. If you want Studio to use [WhisperWriter's Python environment](https://github.com/savbell/whisper-writer#installation), complete step 4 first. Studio still uses its own `.venv` for speech output and document tools.

From the Studio project folder, run these PowerShell commands to install WhisperWriter in a separate folder. Skip this block if you already have a working WhisperWriter installation.

```powershell
git clone https://github.com/savbell/whisper-writer.git ..\Whisper\whisper-writer
py -3.11 -m venv ..\Whisper\whisper-writer\venv
..\Whisper\whisper-writer\venv\Scripts\python.exe -m pip install -r ..\Whisper\whisper-writer\requirements.txt
```

Select that interpreter for Studio in the same PowerShell window. Adjust the path if you installed WhisperWriter elsewhere.

```powershell
$env:WHISPER_PYTHON = (Resolve-Path ..\Whisper\whisper-writer\venv\Scripts\python.exe).Path
```

Continue with step 5 and launch Studio from this window. Set the variable again in a new window, or create the desktop shortcut while it is set. Leave WhisperWriter's separate dictation app closed while Studio handles microphone input.

### 5. Choose a local model

Run `ollama list` to see what you already have. Choose a model that supports tool calls so the agent can read files and perform tasks. If you need one, [Qwen 3 8B](https://ollama.com/library/qwen3:8b) is an example with a download of about 5.2 GB. Choose a smaller tool-capable model if you have limited memory.

```powershell
ollama pull qwen3:8b
ollama list
```

Confirm that the model name appears in the list. You only need to download each model once. Document attachments work with text models. For screenshots or photos, choose a model that also supports vision. Studio checks this with Ollama before sending an image.

### 6. Launch Studio

Double-click **Start Studio.cmd** in File Explorer, or run the following command from the project folder.

```powershell
& ".\Start Studio.cmd"
```

Studio starts the Cline worker, loads Whisper in a separate process and checks Ollama at `127.0.0.1:11434` by default. If the local server isn't running, Studio starts it in the background. Wait for **Send** to become available and choose your installed model from the **Ollama** menu. You can type while Whisper is loading.

Studio honors `OLLAMA_HOST` for model discovery and chat. To use another local port, set `$env:OLLAMA_HOST = "127.0.0.1:11500"` in PowerShell before launching Studio from that window. A remote endpoint receives your model requests, including any project content in them. Start remote servers yourself. Automatic memory summaries require a local endpoint.

**Optional desktop shortcut.** From the project folder, run `.\scripts\New-Shortcut.ps1`. The **Liminal Studio** shortcut opens the app without a console. If you already have a shortcut for this checkout, run `.\scripts\New-Shortcut.ps1 -Refresh` to rename it and keep its Python interpreter. If your PowerShell policy blocks the script, you can keep using **Start Studio.cmd**. If you move the project, rename the old shortcut and run the script again.

## Try a first task

1. Select **Agent 01** and choose an installed model that supports tools. Click **Folder** and pick a small project containing a README or a text file you’re comfortable sharing with the model.
2. Choose **Plan** to limit the agent to reads and searches. Type the following request and press **Enter**.

   > Find a README or text file in this folder. Tell me its name and summarize it in two sentences. Do not edit files or search the web.

3. Review the requested file path. Choose **Approve once** if it matches your request. The answer should appear in the chat and play aloud if **Read replies** is enabled.
4. With the message box empty, press **Space** and ask a follow-up question in English. Pause briefly to finish recording. If Windows blocks recording, enable microphone access for desktop apps in Windows Settings.

**Act** can edit files and run commands. The first task copies the selected folder to a [private sandbox](docs/studio.md#private-sandboxes). Use **New session** for a fresh copy. Enabled tools start with manual approval. Review each request before enabling [automatic approvals](docs/studio.md#tool-approvals).

## Tools and skills

Select an agent and click **Tools** to open **Tools and approvals**. The searchable catalog contains 13 core tools and [66 optional tools](docs/tool-library.md). Optional tools start disabled. Enable the ones you need, check **In effect**, click **Save**, then send a new message. Select **All categories** and clear the search box to see the full list.

| Try this | Tools to enable | Example request |
| --- | --- | --- |
| Understand a repository | **Project map**, **Find references** | “Find where the app loads its settings and show me which files use them.” |
| Review a UI | **Capture window**, **Compare screenshots** | “Capture this window. After I change the layout, compare the next capture with the first.” |
| Check a paper | **Search local documents**, **Compare papers** | “Compare the methods in these two PDFs and point out what changed.” |
| Test a trusted Python project | **Global commands**, **Run Python tests** | “Run the unittest suite and summarize the failures.” |

For window captures, choose a window and review each preview before sharing. A vision model can describe the image. A text model can use pixel comparison. Python test and profiling tools require separate approval each time.

Use **Skills** to create reusable instructions or import a local `SKILL.md`. Choose **On demand** to load a skill when needed or **Always** to include it each turn. Skills follow the agent's existing tool permissions. [See a skill example](docs/studio.md#skills).

## Work with child agents

Use **+ Agent** for independent tasks that can run sequentially. Agents share one model generation slot. A new user message goes ahead of queued background work, and tools can run while another agent generates a reply. For one coordinated task, a parent can reuse up to three children. Children work one at a time in their own copies and report back to the parent.

1. Select the parent, choose **Act** and open **Tools and approvals**. Enable **Delegate tasks**, leave it on **Ask first** and click **Save**.
2. Click **Attach** to add a brief, then ask “Have one child compare the code with the attached brief and another check test coverage. Summarize the gaps.”
3. Check the [assignments and shared filenames](docs/studio.png) before clicking **Approve once**. Children receive document text and supported images sent in this parent chat, including earlier messages. [See attachment limits](docs/studio.md#chat-attachments).
4. Select a numbered shape to inspect its work. Ask the parent to continue with a specific child by number. If there are edits, review them with **To parent...**, then **Merge...** on the parent.

To retire a child, ask the parent to delete it by number. **Delete permanently** always requires your confirmation. [See what gets removed](docs/studio.md#removing-child-agents).

## Voice controls

| Action | Control |
| --- | --- |
| Talk or cancel recording | Press **Space** with an empty message box, or click the center shape. |
| Follow a reply live | All three modes show incoming text with a pulsing cursor, even with speech off. The final reply replaces the preview and is saved once. |
| Hear replies while they appear | Enable **Read replies** for the agent. Chat, Plan and Act start speaking short phrases while the model continues writing. A provider that returns a single block can only be read after it arrives. |
| Speed up long chats | Check **Recent turns** beside the context meter in any mode. Studio sends the current request and up to three previous exchanges. Uncheck it when you need older instructions or attachments. |
| Switch models | Choose another [Ollama model](docs/studio.md#switching-models) between turns. The agent keeps its chat, memory and sandbox. |
| Check response time | Expand **Performance** below the avatar for [tokens per second, token counts, model calls and voice timings](docs/studio.md#performance). |
| Send a typed message | **Enter** sends. **Shift+Enter** adds a line. |
| Attach documents, code or images | Click **Attach**, drag files from Explorer onto the message box or paste a screenshot. Documents and code are sent as text. Images require a vision model. [See formats and limits](docs/studio.md#chat-attachments). |
| Switch agents | Click an orbiting shape. Hover to see its status. |
| Create another agent | Click **+ Agent**, select its shape and choose a working folder. |
| Delegate work | In **Act**, enable **Delegate tasks** on the parent. [Assign, reuse or remove children](docs/studio.md#delegating-work). |
| Change the context window | Between turns, use [Context](docs/studio.md#context-usage) to choose **Auto** or **8K** through **128K**. The next request uses the new setting in the same chat. Children are limited to **16K**. |
| Choose tools and approvals | Open **Tools** for an agent. Click **All** or **None** beside a section, adjust individual approvals and click **Save**. [See the panel](docs/studio.md#agent-tools). |
| Tune Ollama startup | Open **Settings** next to **Memory** to choose KV cache precision, Flash Attention, memory and loading options for all agents. [See when settings apply](docs/studio.md#ollama-startup). |
| Inspect a game or application | In **Tools and approvals**, choose **Visual inspection**, enable **Capture window** and **Compare screenshots**, then save. You choose the window and review each capture before sharing. [Browse all 66 optional tools](docs/tool-library.md). |
| Load skills | Click **Skills** next to **Tools**. Create instructions or import a local `SKILL.md`, then choose **On demand** or **Always**. [See an example](docs/studio.md#skills). |
| Inspect an action | Click the triangle beside a command, edit or other tool action in the chat. [See an example](docs/studio.md#inspecting-actions). |
| Limit local commands | Enable **Sandbox commands** and leave **Global commands** disabled. [Web lookups are separate](docs/studio.md#sandbox-and-global-commands). |
| Read documents | Ask about a PDF, DOCX, PPTX, XLSX, CSV or TSV in the working copy. [See examples and limits](docs/studio.md#reading-documents). |
| Review an agent's files | Click **Open sandbox** after starting its first task. |
| Work with large projects | Add datasets and generated files to `.gitignore`. The [sandbox copy limit](docs/studio.md#private-sandboxes) defaults to 512 MiB and 50,000 files per chat. |
| Apply changes | Click **Merge...** while the agent is idle, check the files you want and choose **Merge selected**. |
| Manage persistent memory | Click **Memory** by the Studio logo to search, pin, edit or delete notes and set the recall budget. |
| End a task | Use **Manage** and select **End task and remove sandbox**. The chat stays in history. |
| Reduce context usage | Watch the token meter and click **Compress** while the agent is idle. Your visible chat stays intact. |
| Interrupt a spoken report | Start recording and speak. Typing or switching agents leaves the report playing. |
| Disable speech for one agent | Select it and clear **Read replies**. **Stop audio** clears playback for all agents. |

The [activity label](docs/studio.md#agent-activity) follows each agent through actions such as **Thinking**, **Coding**, **Searching the web**, **Running command** and **Writing reply**. Hover over an orbiting agent to check its progress. An exclamation mark means it needs approval.

## Shared memory

Say or type **Remember globally that I prefer short spoken answers** to save a preference for all agents. **Remember that this project uses Python 3.11** shares a note with agents working from the same original folder. For a private note, say **Remember for this agent that I prefer detailed reviews**. To save a completed report, ask **Summarize this folder and save it in project memory**.

Open **Memory** to manage local notes. With automatic learning enabled, the selected local model summarizes the goal and outcome of each eligible exchange in one or two sentences. Each agent keeps three recent private recaps per chat. Project memory tracks changes in the sandbox and files merged into the original folder. Deleting a chat also deletes its learned notes. Deleting an agent clears its private notes before the number is reused. Global notes have a 64 KiB storage budget and compress automatically. See [memory settings and retention](docs/studio.md#persistent-memory).

## Troubleshooting

| Problem | What to check |
| --- | --- |
| PowerShell cannot find a command | Reopen PowerShell after installation. Use `Get-Command git, py, node, npm.cmd, ollama, ffplay` to check which executables Windows finds. |
| Setup reports an incompatible `.venv` | Verify Python 3.11 x64 and run setup in a fresh clone. Keep existing environments intact. |
| The model list is empty | In the installed app, open **Settings → Downloads and application updates**, select an optional model, click **Continue** and restart Studio. For a source checkout, run `ollama list`. If the service is unavailable, open Ollama and check `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. Reopen Studio after downloading a model. |
| Studio says SDK stopped | In the [local data folder](docs/studio.md#local-data-folder), run `Get-Content .\worker.log -Tail 60` in PowerShell. Review diagnostic text for private information before sharing. |
| The agent replies but cannot use tools | Choose a tool-capable model. **Chat** has no tools. **Plan** limits actions to inspection and searches. In **Act**, check the selected agent's enabled tools and send a new request. |
| Qwen says it cannot run Python | Use **Act** on an independent or parent agent. For trusted code, enable **Global commands** and keep **Ask first**. Studio accepts single commands and lists. Review each command before approving. **Sandbox commands** alone cannot execute Python. |
| Ollama settings seem unchanged | **Save** applies when Studio next starts Ollama. A running server keeps its current settings. See [how to restart or reconnect](docs/studio.md#ollama-startup). |
| Responses slow down in long chats | Expand [Performance](docs/studio.md#performance) to compare queue wait, first text and first audio. Try **Recent turns** if older instructions and attachments are unnecessary. |
| Send is disabled after attaching a file | Wait for extraction or the vision check. Read the message below the input. Click the filename to remove an unreadable file or an unsupported image. |
| A child cannot find an attached file by path | Ask about the shared content by filename. To let a child edit a file, put it in the parent's working copy before creating that child. |
| Voice input fails | Check the default recording device and desktop microphone permission. If Whisper stopped, press **Talk** and record again. Typed chat and spoken replies remain available. For `small.en` errors, select **Whisper small.en** under **Settings → Downloads and application updates**, click **Continue** and restart. For a source checkout, rerun `.\Setup.cmd`. |
| An older checkout closes during Whisper startup | Close Studio and run `git pull --ff-only` from the project folder on `main`. Reopen **Start Studio.cmd**. The isolated [speech process](docs/studio.md#voice-input-recovery) uses the existing Python environment and cached model. |
| There is no spoken output | Enable **Read replies** and check the Windows output device. Retry Piper under **Settings → Downloads and application updates**. For a source checkout, verify `ffplay -version` and run `.\.venv\Scripts\python.exe scripts\install_voice.py`. Short cues and fallback playback use a Windows SAPI voice. |
| The shortcut closes immediately | For the installed app, try the Start menu entry and rerun the installer if needed. For a source checkout, launch `& ".\Start Studio.cmd"` in PowerShell to see any startup errors. |

## Development

### Updating an existing checkout

Close Studio and choose **Keep sandboxes**. If your current version only offers to discard unmerged work, cancel and merge or back up your files before closing. In PowerShell, open the project folder on `main` and run the following commands.

```powershell
git pull --ff-only
.\Setup.cmd --no-model
& ".\Start Studio.cmd"
```

This refreshes the dependencies and reuses your cached voice models. Run `.\Setup.cmd` without the flag if the models are missing.

### Running tests

Use a separate checkout to run the simulated test suite without downloading Whisper or an Ollama model.

```powershell
.\Setup.cmd --no-model
.\Test.cmd
```

Tests simulate model responses, web searches and microphone input. Windows speech tests render temporary files without playing audio. The Windows CI workflow runs the same commands.

To update Python dependencies, edit `requirements.txt` and regenerate the Windows lock with [uv](https://docs.astral.sh/uv/). Review the lockfile diff and run setup and tests in a clean checkout.

```powershell
uv pip compile requirements.txt --python-version 3.11 --python-platform x86_64-pc-windows-msvc --only-binary :all: --generate-hashes --no-emit-index-url --no-header --output-file requirements.lock
```

- [Studio](Studio/) contains the PyQt5 interface, 3D avatars, SDK worker and tests.
- [Avatar](Avatar/README.md) contains the shared audio components and an optional VS Code client. Studio setup does not modify VS Code extensions.
- [Studio guide](docs/studio.md) covers local data storage, removing agents and the older split installation.
- [Windows packaging](installer/README.md) covers the manual GitHub Actions build, local packaging, upgrade tests and publishing a release.
- [Backlog](BACKLOG.md) tracks the Linux port and local image generation.

This independent project uses the Cline SDK. Studio keeps its own sessions and does not attach to existing Cline Desktop or VS Code conversations.

## License

Liminal Studio is licensed under the [MIT License](LICENSE). Third-party components and models retain their own licenses.
