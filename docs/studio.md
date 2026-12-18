# Studio guide

[Installation and first task](../README.md#install-on-windows)

## Using Studio

1. Studio checks `http://127.0.0.1:11434/api/tags`, reuses a running Ollama server, or starts `ollama.exe serve` in the background on the local address. It waits for the model list before enabling Send. Ollama stays available after Studio closes. Choose a model or type its installed name. For new conversations Studio uses the preferred model if installed, otherwise the first available model. Saved chats retain their model.
2. On a fresh setup, Agent 01 starts in the existing `task` folder. Click **Folder** to change it. Choose a working folder for each additional agent. Use **New session** to change the folder or model after a conversation starts.
3. **Plan** allows read and search requests. **Act** also supports editing, running commands and fetching web content. Review tool input before approving. Commands run with your Windows account permissions. Selecting a folder does not restrict access to files outside it.
4. Press **Space** with an empty composer, or click the center shape and pause after speaking. A second press cancels recording. Speech sends automatically when the input is empty. With an existing draft, the transcript is appended for review. **Enter** sends and **Shift+Enter** adds a line.
5. Hover over a small numbered shape to see its agent and status. Click it to bring that agent to the center. All shapes use the same animated 3D geometry. Two glowing trails circle a thinking agent. A single moving dot indicates tool use, and an amber ring indicates an approval request. **+ Agent** takes the lowest unused number starting at 01. Reusing a number creates a fresh agent with default audio settings. Agents keep their own drafts, chat and approval requests. Switching is locked during recording and transcription to avoid sending to the wrong agent.
6. **Interrupt** stops the current turn and sends your correction after the turn stops. **Cancel task** stops work without a follow-up. **Proceed while running** asks the SDK to detach a foreground command when supported. Cancellation cannot undo changes already made.
7. **Recent sessions** shows the agent number and color for each chat. Click a chat to open it on its own agent. Wait for that agent to finish before opening an older chat on it. Studio restores the most recent conversation per agent at startup without starting a new task. Older records without agent IDs are labeled **Legacy** and each gets a separate shape. Their original identities are unknown. Studio stores chat and SDK state locally in `%LOCALAPPDATA%\ClineVoiceStudio`. History can contain sensitive prompts and tool output. Opening a conversation does not replay old audio.

Agents can work concurrently. Ollama may queue generations depending on memory and its parallel request settings. Studio leaves those settings unchanged. Prefer separate folders when both agents can write. The app warns when two Act sessions share or nest folders. Closing Studio stops active agents.

## Web search

Ask an agent to search the web for a topic. In either Plan or Act mode, the local model can call **Search the web**. Review the query and click **Approve once**, or enable this tool in **Auto-approve**. The query goes to DuckDuckGo over HTTPS. No API key or browser is required. Keep private information out of queries.

Studio shows up to five result titles and links in the chat and returns the snippets to the model. These links are search results, not a record of pages read. In Act mode the separate **Fetch web content** tool can open a known URL for closer review. If the service is unavailable or blocks the request, Studio reports the failed search to the model.

## Tool approvals

Open **Auto-approve** beside the mode selector. All tools start with manual review. Choose individually for file reads, code searches, edits, patches, web requests and commands.

- **Global** choices affect all agents and persist when you restart Studio.
- **This chat** can use the global choice, always ask, or auto-approve. Chat overrides survive switching agents and reset when you replace the chat or close Studio.
- **Save** also handles matching requests already waiting in this chat. Other agents keep their pending review prompts. Each automatic approval is marked in the transcript. Plan mode allows file reads, code searches and web searches. Opening a specific web page requires Act mode.

Only enable tools you trust across the relevant folders. Allowing commands gives the model permission to run commands as your Windows user.

## Removing chats and agents

Right-click an entry in **Recent sessions** to delete one conversation. Use **Manage** for the selected agent or right-click a shape to delete its current chat or the entire agent. Deleting an agent also deletes all its saved chats and its draft. Studio starts a fresh empty agent if you delete the last one. Finish or cancel a running task before deleting it.

Confirmed deletions remove the Studio transcripts and saved Cline SDK sessions. They are permanent. Your project files stay in place. If deletion stops partway through an agent's history, earlier successful deletions still apply.

## Audio and privacy

Studio asks for natural, spoken sentences. Voice playback skips Markdown symbols, code blocks, raw URLs and numeric citations. It shortens paths to filenames and reads common symbols as words. The transcript preserves the original text for copying.

Studio starts the Cline worker and loads the cached Whisper model in the background. It starts the voice server and audio player on demand when there is speech to play. No separate WhisperWriter window, VS Code session or Cline Desktop process is required. The microphone only opens when you start recording. Studio waits for about 540 ms of silence after speech before transcribing. Completed replies play one at a time. The speaking shape reacts to the report, even when you switch agents or send a typed message. Press **Space** or click **Talk** to open the microphone. The current report stops when the voice detector hears speech. Silence leaves it playing. Other reports stay queued until capture ends. Headphones help keep speaker playback out of the microphone. **Stop audio** clears playback and the queue. Code fences stay on screen.

**Read replies** applies to the selected agent and defaults to on. Studio remembers it across sessions and restarts. Turning it off silences that agent's replies and cues, including any still in the queue. **Stop audio** applies to all agents.

- Windows speech announces manual approvals locally, once per tool type per turn. Repeated requests still need a decision on screen. Auto-approved requests skip the approval cue. Pending approval cues take priority after the current speaker finishes.
- Local progress updates group related operations such as file reads and code searches. Studio announces a group at most once per turn and drops outdated updates. Cues omit commands, paths and tool output.
- Studio waits for the final Cline message before reading it. Online replies use Google gTTS. For long replies, the first phrase plays while the next part is prepared. Windows SAPI handles offline speech and download failures. Disable **Read replies** for each agent whose replies you want to keep off Google.

The Studio SDK host uses local mode with no telemetry service configured. Approved tools can still access the network.

## Development and troubleshooting

- **Python environment** - A fresh setup uses a single `.venv` at the repository root. Existing installations with a separate WhisperWriter environment can still set `WHISPER_PYTHON` to its `python.exe` and use the root `.venv` for speech. The launchers also recognize the older adjacent WhisperWriter layout. Use a separate checkout if the existing environment is incompatible.
- **No models listed** - Check `ollama list`, then check the local service with `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. Choose a locally installed model that supports tools. Start a new session before changing the model for an existing chat.
- **Microphone** - Run setup without `--no-model` to cache `small.en` under the Windows account that runs Studio. Check that Windows allows microphone access for desktop apps. English speech uses CPU inference.
- **Playback** - Check `ffplay -version` from the same terminal you use for Studio. Windows speech fallback needs an installed SAPI voice. If the shortcut fails silently, run `.\Start Studio.cmd` to see console errors.
- **SDK dependencies** - Close Studio before reinstalling. Run `npm.cmd ci --prefix Studio --ignore-scripts` at the repository root to restore dependencies from the lockfile. The SDK is pinned to `0.2.3`.
- **Shortcut** - The Windows shortcut contains absolute paths and stays outside Git. If you move the project, rename the old shortcut and run the shortcut script again.

### Before submitting changes

Run `.\Test.cmd` in PowerShell at the repository root. The Windows workflow runs the same command. One optional compatibility test skips when the Cline extension is unavailable. Avoid checking in local models, private task files, transcripts, recordings, credentials or generated bridge configuration. Check staged files with `git diff --cached --stat`.
