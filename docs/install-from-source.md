# Install Liminal Studio from source

For the packaged app, use the [Windows installer](../README.md#windows-installer). For an existing checkout, [update with Git](#updating-an-existing-checkout). For a new checkout, start with 64-bit Windows 11 or Windows 10 22H2 and an internet connection for the downloads.

## 1. Install the prerequisites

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

## 2. Install Python 3.11 and verify your tools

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

## 3. Download the project

**If you have the source ZIP**, use **Extract All** in File Explorer. Open the extracted folder containing `Setup.cmd` in PowerShell and continue with step 4. Keep the folder in a permanent location if you plan to create a desktop shortcut.

These commands create a folder under your Windows user profile and open it in PowerShell. If you've already cloned this repository, go to that folder instead.

```powershell
Set-Location $HOME
git clone https://github.com/dartik24/Liminal-Studio.git
Set-Location .\Liminal-Studio
```

You should see `Setup.cmd`, `Start Studio.cmd`, `Studio` and `Avatar` when you run `Get-ChildItem`. Keep these folders together. Studio uses shared voice components in `Avatar`.

## 4. Install Studio and cache Whisper

From the project folder, run the setup script once.

```powershell
.\Setup.cmd
```

Setup creates a local `.venv`, checks Python wheels against [requirements.lock](../requirements.lock) and installs the locked Cline SDK dependencies. It downloads a pinned revision of Whisper's English `small.en` model into your user cache. Setup and the offline transcription process both verify the four model files by SHA-256 before use. Setup also verifies the [Piper US English Lessac voice](https://huggingface.co/rhasspy/piper-voices/tree/main/en/en_US/lessac/medium) (about 63 MB) under `models\piper`. You don't need to activate the virtual environment manually. Windows speech takes over if Piper is unavailable.

Wait for **Dependencies ready. Open Start Studio.cmd.** If setup reports an error, see [Troubleshooting](troubleshooting.md). The Ollama model is a separate download.

### Install WhisperWriter for a split setup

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

## 5. Choose a local model

Run `ollama list` to see what you already have. Choose a model that supports tool calls so the agent can read files and perform tasks. If you need one, [Qwen 3 8B](https://ollama.com/library/qwen3:8b) is an example with a download of about 5.2 GB. Choose a smaller tool-capable model if you have limited memory.

```powershell
ollama pull qwen3:8b
ollama list
```

Confirm that the model name appears in the list. You only need to download each model once. Document attachments work with text models. For screenshots or photos, choose a model that also supports vision. Studio checks this with Ollama before sending an image.

## 6. Launch Studio

Double-click **Start Studio.cmd** in File Explorer, or run the following command from the project folder.

```powershell
& ".\Start Studio.cmd"
```

Studio starts the Cline worker, loads Whisper in a separate process and checks Ollama at `127.0.0.1:11434` by default. If the local server isn't running, Studio starts it in the background. Wait for **Send** to become available and choose your installed model from the **Ollama** menu. You can type while Whisper is loading.

Studio honors `OLLAMA_HOST` for model discovery and chat. To use another local port, set `$env:OLLAMA_HOST = "127.0.0.1:11500"` in PowerShell before launching Studio from that window. A remote endpoint receives your model requests, including any project content in them. Start remote servers yourself. Automatic memory summaries require a local endpoint.

**Optional desktop shortcut.** From the project folder, run `.\scripts\New-Shortcut.ps1`. The **Liminal Studio** shortcut opens the app without a console. If you also use the Windows installer, rename its desktop shortcut first to keep both. If you already have a shortcut for this checkout, run `.\scripts\New-Shortcut.ps1 -Refresh` to rename it and keep its Python interpreter. If your PowerShell policy blocks the script, you can keep using **Start Studio.cmd**. If you move the project, rename the old shortcut and run the script again.

Once Studio opens, [try a first task](../README.md#try-a-first-task) or browse the [controls](controls.md).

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

- [Studio](../Studio/) contains the PyQt5 interface, 3D avatars, SDK worker and tests.
- [Avatar](../Avatar/README.md) contains the shared audio components and an optional VS Code client. Studio setup does not modify VS Code extensions.
- [Studio guide](studio.md) covers local data storage, removing agents and the older split installation.
- [Windows packaging](../installer/README.md) covers the manual GitHub Actions build, local packaging, upgrade tests and publishing a release.
- [Backlog](../BACKLOG.md) tracks the Linux port and local image generation.

This independent project uses the Cline SDK. Studio keeps its own sessions and does not attach to existing Cline Desktop or VS Code conversations.
