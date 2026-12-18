# Studio guide

[Installation and first task](../README.md#install-on-windows)

## Using Studio

1. Studio checks `http://127.0.0.1:11434/api/tags`, reuses a running Ollama server, or starts `ollama.exe serve` in the background on the local address. It waits for the model list before enabling Send. Ollama stays available after Studio closes. Choose a model or type its installed name. For new conversations Studio uses the preferred model if installed, otherwise the first available model. Saved chats retain their model.
2. On a fresh setup, Agent 01 starts in the existing `task` folder. Click **Folder** to change it. Choose a working folder for each additional agent. Use **New session** to change the folder or model after a conversation starts.
3. **Plan** allows read and search requests. **Act** also supports editing, running commands and fetching web content. Review tool input before approving. Leave **Global commands** disabled to block Windows shell execution.
4. Press **Space** with an empty composer, or click the center shape and pause after speaking. A second press cancels recording. Speech sends automatically when the input is empty. With an existing draft, the transcript is appended for review. **Enter** sends and **Shift+Enter** adds a line.
5. Hover over a small numbered shape to see its agent and status. Click it to bring that agent to the center. All shapes use the same animated 3D geometry. Two glowing trails circle a thinking agent. A single moving dot indicates tool use, and an amber ring indicates an approval request. **+ Agent** takes the lowest unused number starting at 01. Reusing a number creates a fresh agent with default audio settings. Agents keep their own drafts, chat and approval requests. Switching is locked during recording and transcription to avoid sending to the wrong agent.
6. **Interrupt** stops the current turn and sends your correction after the turn stops. **Cancel task** stops work without a follow-up. **Proceed while running** asks the SDK to detach a foreground command when supported. Cancellation cannot undo changes already made.
7. **Recent sessions** shows the agent number and color for each chat. Click a chat to open it on its own agent. Wait for that agent to finish before opening an older chat on it. Studio restores the most recent conversation per agent at startup without starting a new task. Older records without agent IDs are labeled **Legacy** and each gets a separate shape. Their original identities are unknown. Studio stores chat and SDK state locally in `%LOCALAPPDATA%\ClineVoiceStudio`. History can contain sensitive prompts and tool output. Opening a conversation does not replay old audio.

Agents can work concurrently. Ollama may queue generations depending on memory and its parallel request settings. Studio leaves those settings unchanged. Closing Studio stops active agents.

## Delegating work

1. Choose the agent that should coordinate the work. In **Act**, open **Tools and approvals**, enable **Delegate tasks** and save. This is off by default. Leave approval on **Ask first** to review assignments before Studio creates children.
2. Try “Delegate two tasks. Have one child inspect the folder structure and the other review the tests. Summarize their findings.” The model decides whether to call the tool. It can submit one batch per turn, with up to three open children per parent chat. End old child tasks to free space.
3. Each child gets the parent's model, its own conversation and a copy of the parent's current sandbox when its turn starts. Children run one at a time within a group. They receive their assignment, relevant project and global memory, and their own notes. They do not inherit the entire parent transcript or private notes. Children cannot delegate or run global commands. Other tool restrictions and auto-approvals follow the parent. Change these on the parent.
4. Animated lines connect children to the parent. Select a numbered shape to inspect its assignment or interrupt running work. An amber ring indicates a request for approval. Child replies start muted. The parent announces approval requests and receives a report of up to 4,000 characters per child. Expand the status rows in the parent chat or open each child for its full reply. Automatic memory learning skips delegated turns and child replies.
5. After the group finishes, select a child and click **To parent...** to review its changes. Accepted files go into the parent sandbox. Conflicting files stay blocked. Repeat for the other children. Ask the parent to inspect or test the combined files. Only the parent's **Merge...** applies the changes to your original project.

Use **Cancel task** on a child to stop that assignment or **Cancel group** on the waiting parent to stop the batch. Cancelling or ending the parent task removes its sandbox and all linked child sandboxes after confirmation. Closing Studio also discards unmerged files. Child chats remain available for review. Deleting a parent chat removes its children, their chats and their private memory.

## Private sandboxes

Choose the project folder you want the agent to start from. On the first task, Studio copies files to `%LOCALAPPDATA%\ClineVoiceStudio\sandboxes\<chat ID>`. Two agents can start from the same project without sharing their edits. The copy stays available after a reply, while switching agents or chats, and when interrupting with a correction.

**Open sandbox** opens the working copy in Explorer. When the agent is idle, click **Merge...** to see additions, updates, deletions and conflicts. Check the files to apply, then click **Merge selected**. Deletions require an explicit check. Studio compares file hashes with the initial copy or the last merge, blocks conflicts, and rechecks the list before writing. A merge applies whole files. Compare conflicts manually before discarding the copy. Older copies without a baseline require manual copying. There is no automatic synchronization.

**Merge before ending a task.** Studio asks for confirmation before removing the copy on **Cancel task**, **New session**, **Manage** → **End task and remove sandbox**, or chat or agent deletion. Closing the app removes all chat sandboxes after confirmation. Unmerged files are lost. Merged files stay in the project. Ending a task or closing Studio preserves chat history. The next task in a retained chat starts from a new copy of the project.

Pick a project directory with enough disk space for a copy. Studio skips symbolic links, junctions, version control metadata, common virtual environments, `node_modules`, Python bytecode caches and common credential files such as `.env` and private keys. Other sensitive files may still be copied. The file tools check requested paths against the working copy.

### Sandbox and global commands

Select the agent and open **Tools and approvals**. The two command rows have independent access and approval rules. New agents start with **Sandbox commands** enabled and **Global commands** disabled. You can enable both or neither.

**Sandbox commands** can list directories, inspect paths, create folders and install supported local wheels in the working copy. File creation and editing use **Edit files**. Shells, scripts, builds and system package managers require **Global commands**. Web lookup tools have separate approval settings. Approved web requests can send data online.

For a local Python dependency, place a compatible pure Python wheel in the project before the first turn or in **Open sandbox** afterward. Ask the agent to install that wheel using the sandbox command. Studio copies supported `-none-any.whl` package files into `vendor` in the working copy. It creates no virtual environment, changes no global packages, runs no package code and downloads no dependencies. The project needs to support imports from `vendor`. Native extensions, install scripts and overwriting existing files are unsupported. Review package files before merging or running them.

**Global commands** lets the agent start a Windows shell with your account permissions. A command can affect files outside the working copy before you merge. Enabling this tool requires confirmation. Disabling it rejects pending shell requests. Already started commands can finish. On upgrade, the previous command setting follows the command type each agent previously used.

## Context usage

The bar shows the selected chat's latest input and output token count against the window Studio requests from Ollama. The count updates after model requests. Amber and red indicate higher usage.

Before the first message, choose **Auto** or a limit from **8K** to **128K**. Studio saves the choice for that model. Auto respects an explicit Ollama model context setting. Otherwise it estimates a window using model size and NVIDIA GPU capacity. On a 16 GiB GPU, the standard `gemma4:12b` defaults to 64K, while models above 16 billion parameters generally start at 16K. Studio caps requests at the model's reported maximum. Children use at most 16K. Missing hardware or model details can make the estimate less accurate. These are starting points, not measured performance limits.

When `nvidia-smi` is available the sidebar shows free and total memory on the first GPU every 30 seconds. The reading turns amber below 1.5 GiB free. If replies slow down, check `ollama ps` for CPU offloading and try a smaller window in a new chat. Studio leaves global Ollama settings unchanged.

When the last token count reaches 80% of the window, Studio attempts compression before the next message. Cline also manages compression during a turn. You can click **Compress** while that agent is idle. Studio reports progress on screen and gives a short voice cue when **Read replies** is on. The local model summarizes working context and may omit details. The full transcript remains visible. A tilde marks the estimate after compression until the next measured request. If compression cannot reduce the context, Studio keeps the existing context.

## Persistent memory

Click **Memory** by the logo to see notes available for the selected agent, chat and original project folder. Use **+ New note**, choose a scope, enter the note and click **Save note**. Pin important notes to give them priority during recall. Select a note to view its text or delete it. User notes are editable. Automatic notes identify the source agent and date.

![Memory panel with simulated personal, project and pending notes](memory.png)

| Scope | Who can recall it | How long it stays |
| --- | --- | --- |
| Global | Every agent in every project | Until you edit or delete it |
| Project | Agents using the same original folder | User notes remain until removed. Learned notes follow the source chat. |
| Agent | The selected agent across its chats and folders | Until you delete the note or remove the agent. Learned notes also follow the source chat. |

### Voice and keyboard

- **Remember globally that I prefer concise answers** saves a user note across projects.
- **Remember that this project uses SQLite** saves a project note. You can also specify **for this agent**.
- **Recall SQLite** opens matching notes. **Forget SQLite** also opens the matches. Select a note and confirm **Delete** so a transcription error cannot erase several notes.

These commands stay in Studio. They work with typed or transcribed text. They do not start a model task or interrupt one in progress.

To save a new answer, ask “Summarize the contents of this folder and save it in project memory.” The agent runs the task, then Studio saves the final answer as one Project note. It removes Markdown formatting and condenses long file lists to fit 1,200 characters. Check the Studio message in the transcript for confirmation or a reason the note could not be saved. Explicit saves work with **Learn from chat** off, require **Use memory**, and remain after deleting the source chat.

### Recall and automatic learning

Studio searches local notes with SQLite full-text search. Pins come first, then keyword relevance and recency. The default recall budget is about 1,500 tokens, adjustable from 256 to 4,096. Studio limits the text further on smaller known context windows. Treat the budget as an estimate. Notes are sent as background information on the current model request. A later deletion stops future retrieval but cannot erase a reference already in a chat, generated reply or running request.

**Use memory** switches recall and learning on or off. **Share project notes** controls whether project notes reach the model. When off, new automatic notes stay with the selected agent.

Studio assigns project facts and goals to **Project**, and personal preferences and next steps to **Agent**. **Global** requires an explicit save. Older Session notes move to their original agent and retain their link to the source chat. The old “for this chat” voice command now saves an Agent note.

**Learn from chat** checks your typed or transcribed message and the agent’s final reply after each successful turn. For example, say “This project is for voice interface research.” Even if the agent just replies “Got it,” Studio can save the project purpose. Look for **Saved to project memory** at the bottom of the window. Open **Memory** to review the note. Deleting the chat removes its automatic notes. To keep a project note independently, say “Remember that this project is for voice interface research.”

Studio uses local sentence patterns to save up to three short notes per turn, starting with your project statements. It skips web tool turns, fenced code and common credential patterns. Saying “Don’t remember this” in the same message skips automatic learning for that turn. No additional model calls are needed. Review learned notes for errors and avoid storing secrets. The local database at `%LOCALAPPDATA%\ClineVoiceStudio\memory\memory.db` is not encrypted.

Notes about unmerged edits keep their scope and show **pending merge**. Use **Pending merge only** with any scope to find them. Studio checks file hashes during a merge. Pending notes become ordinary learned notes once all associated revisions have merged. A conflicting revision invalidates the associated note. Removing a sandbox clears its remaining pending notes. Closing the app keeps other notes. Removing an agent deletes its private notes and everything learned from its chats. User-authored global and project notes have independent ownership.

### Global size limit

Studio allows 64 KiB of global note text as stored, excluding SQLite metadata and other scopes. It checks for lossless compression weekly, after 20 global saves and before rejecting a write that would exceed the limit. **Compress now** runs the same operation immediately. Short notes stay uncompressed when that takes less space. If the new note still cannot fit, the save is rejected and existing notes remain intact. No global notes expire automatically.

## Web search

Ask an agent to search the web for a topic. In either Plan or Act mode, the local model can call **Search the web**. Review the query and click **Approve once**, or set automatic approval in **Tools and approvals**. The query goes to DuckDuckGo over HTTPS. No API key or browser is required. Keep private information out of queries.

Studio shows up to five result titles and links in the chat and returns the snippets to the model. These links are search results, not a record of pages read. In Act mode the separate **Fetch web content** tool can open a known URL for closer review. If the service is unavailable or blocks the request, Studio reports the failed search to the model.

## Agent tools

Select an agent's shape and open **Tools and approvals** in the top row. The count shows enabled tools for this agent. Hover over a tool for its source and description.

![Combined panel with separate sandbox and global commands](tools.png)

## Tool approvals

1. Check **Enabled** to make a tool available to the selected agent. A disabled tool cannot be auto-approved.
2. **Global auto** sets the default for all agents using that tool. Unchecked means ask first. **Global commands** is a separate tool that allows Windows shell execution.
3. **This agent** can follow the global default, ask first or auto-approve. Agent settings persist across chats and restarts.
4. **This chat** can override that choice until you replace the chat or close Studio. Check **In effect** to see the result. Plan mode limits the agent to reads and searches.
5. **Save** applies all changes together. It resolves matching pending requests in this chat immediately. Other agents keep their existing review prompts. Running operations can finish. **Reset approvals** clears automatic choices and overrides for the listed tools without changing which tools are enabled.

## Inspecting actions

Click the triangle beside an action in the chat to expand or collapse it. **Edited file** shows the requested path and before-and-after text. Commands show the command or sandbox operation. Searches show the query, and document reads show the file and requested range. Failed and rejected actions carry a status so you can distinguish an attempted change from a completed one.

![An expanded file edit with the original and replacement lines](actions.png)

Studio saves bounded request previews in local chat history. They are available for new actions after this update. The previews omit tool output and mask common credential patterns. Masking can miss sensitive content, so keep secrets out of commands. Expanding a preview does not repeat the action or read its contents aloud.

## Reading documents

Place files in the project before starting the task, or use **Open sandbox** and add them to the current copy. The readers run locally in Plan and Act modes. They use the same approval and sandbox path checks as file tools. For an existing installation missing these dependencies, run **Setup.cmd --no-model** from the project root.

| Tool | Example request |
| --- | --- |
| Read PDF | Summarize pages 2 through 4 of report.pdf and identify the page for each finding. |
| Read Word and slides | Read the first ten paragraphs of brief.docx or summarize slides 2 and 3 of deck.pptx. |
| Read spreadsheets | Compare rows 3 through 15 on the Data sheet in budget.xlsx. CSV and TSV also work. |

Readers return text in bounded sections. Ask for another range to continue. Files must be at most 32 MiB. PDFs need embedded text and must be decrypted. Image-only scans require separate OCR. Spreadsheets return cached values without evaluating formulas or running macros.

## Removing chats and agents

Right-click an entry in **Recent sessions** to delete one conversation. Use **Manage** for the selected agent or right-click a shape to delete its current chat or the entire agent. Deleting an agent also deletes all its saved chats and its draft. Studio starts a fresh empty agent if you delete the last one. Finish or cancel a running task before deleting it.

Confirmed deletions permanently remove the corresponding Studio transcripts, saved Cline SDK sessions and sandboxes. Your original project files stay in place. If deletion stops partway through an agent's history, earlier successful deletions still apply.

## Audio and privacy

Studio asks for natural, spoken sentences. Voice playback skips Markdown symbols, code blocks, raw URLs and numeric citations. It shortens paths to filenames and reads common symbols as words. The transcript preserves the original text for copying.

Studio starts the Cline worker and loads the cached Whisper model in the background. It starts the voice server and audio player on demand when there is speech to play. No separate WhisperWriter window, VS Code session or Cline Desktop process is required. The microphone only opens when you start recording. Studio waits for about 540 ms of silence after speech before transcribing. Completed replies play one at a time. The speaking shape reacts to the report, even when you switch agents or send a typed message. Press **Space** or click **Talk** to open the microphone. The current report stops when the voice detector hears speech. Silence leaves it playing. Other reports stay queued until capture ends. Headphones help keep speaker playback out of the microphone. **Stop audio** clears playback and the queue. Code fences stay on screen.

**Read replies** applies to the selected agent and defaults to on. Studio remembers it across sessions and restarts. Turning it off silences that agent's replies and cues, including any still in the queue. **Stop audio** applies to all agents.

- Windows speech announces manual approvals locally, once per tool type per turn. Repeated requests still need a decision on screen. Auto-approved requests skip the approval cue. Pending approval cues take priority after the current speaker finishes.
- Local progress updates group related operations such as file reads and code searches. Studio announces a group at most once per turn and drops outdated updates. Cues omit commands, paths and tool output.
- Studio reads the final Cline reply with [Piper](https://pypi.org/project/piper-tts/), using a local English voice. For long replies, the first phrase plays while the next part is prepared. Windows SAPI handles short cues and takes over if Piper is missing or fails. Playback runs at 1.2× speed. Neither speech engine sends reply text to an online service.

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
