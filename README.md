# Liminal Studio

[![Download for Windows x64](docs/download-windows.svg)](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe)

[Windows installer (.exe)](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe) · [Release notes](https://github.com/dartik24/Liminal-Studio/releases/tag/v0.0.1) · [Studio in action](#studio-in-action) · [Install](#install-on-windows) · [First task](#try-a-first-task) · [Guides](#guides)

Liminal Studio is a Windows app for working with Cline agents by voice or keyboard. Ask an agent to review a Python file, compare documents or split a code review between two agents. Each chat works in a private copy of your project, and you choose which changes to merge.

Whisper transcribes your voice and Piper reads replies as they arrive. Studio uses the Cline SDK and runs without a browser or VS Code. Ollama is the default. Source builds also support [Basalt, LM Studio and vLLM](docs/studio.md#inference-engines).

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

## Install on Windows

You'll need **64-bit Windows 11 or Windows 10 22H2** and internet access for the initial downloads. The installer includes Python, Node.js and FFplay. For a Git checkout, follow [Install from source](docs/install-from-source.md).

### Windows installer

1. [Download LiminalStudio-Setup.exe](https://github.com/dartik24/Liminal-Studio/releases/download/v0.0.1/LiminalStudio-Setup.exe). This prerelease is unsigned. If Windows shows an unknown-publisher warning, compare the file's SHA-256 with the [release notes](https://github.com/dartik24/Liminal-Studio/releases/tag/v0.0.1).
2. Close Studio if it's running and choose **Keep sandboxes**. Run the installer for your Windows account. It creates a Start menu entry and offers a desktop shortcut.
3. Open **Liminal Studio**. Select Whisper for voice input and Piper for speech. Setup detects Ollama or offers to install it with WinGet. If needed, [install Ollama manually](https://ollama.com/download/windows).
4. Choose **Use existing models or download later** or select a Qwen 3 model to download, then click **Continue**. If you skip downloads, open **Settings → Downloads and application updates** when you're ready. Chat requires a model.

![First launch options on a computer without Ollama, including local voice models and update checks](docs/installer.png)

### Updating the installed app

Studio checks for stable releases on launch and asks before downloading. Updates preserve your profile, including chats, memory, settings and retained sandboxes. [Update settings](docs/studio.md#application-updates) · [Update a Git checkout](docs/install-from-source.md#updating-an-existing-checkout)

## Safety and privacy

- **Keep your work.** Choose **Keep sandboxes** on exit to reopen pending edits and child chats. **Discard sandboxes** deletes unmerged work and child chats. To apply selected changes, use **To parent...** for child edits, then **Merge...** on the parent. [Sandbox guide](docs/studio.md#private-sandboxes)
- **Review commands.** The sandbox is a working copy. It does not isolate Windows processes. Studio disables [Global commands](docs/studio.md#sandbox-and-global-commands) by default. Approved global commands can access other files and the network with your Windows permissions.
- **For local use**, run a local model on a local Ollama server, disable launch update checks after setup and leave online tools and global commands off. Review queries, URLs and screenshots before sharing. Web searches go to DuckDuckGo, paper and DOI searches to Crossref, and [web requests](docs/studio.md#web-search) to the approved sites.

## Try a first task

1. Select **Agent 01**, choose a model that supports tools and click **Folder**. Pick a small project containing a README or a text file you're comfortable sharing with the model.
2. Choose **Plan** for reads and searches. Type this request and press **Enter**.

   > Find a README or text file in this folder. Tell me its name and summarize it in two sentences. Do not edit files or search the web.

3. Check the requested path and click **Approve once** if it matches. Turn on **Read replies** to hear the answer.
4. With the message box empty, press **Space** and ask a follow-up in English. Pause briefly to finish recording.

Switch to **Act** when you're ready to edit files or run commands. Review [tool approvals](docs/studio.md#tool-approvals) before enabling automatic approval.

## Guides

[Controls](docs/controls.md) · [Studio guide](docs/studio.md) · [Tool library](docs/tool-library.md) · [Troubleshooting](docs/troubleshooting.md) · [Source setup](docs/install-from-source.md) · [Development](docs/install-from-source.md#development) · [Build the installer](installer/README.md)

## License

Liminal Studio is licensed under the [MIT License](LICENSE). Third-party components and models retain their own licenses.
