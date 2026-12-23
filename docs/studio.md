# Liminal Studio guide

[Install](../README.md#install-on-windows) | [Update](#application-updates) | [Controls](controls.md) | [Attachments](#chat-attachments) | [Child agents](#delegating-work) | [Sandboxes](#private-sandboxes) | [Context](#context-usage) | [Memory](#persistent-memory) | [Approvals](#tool-approvals) | [Troubleshooting](troubleshooting.md)

## Using Studio

1. Studio starts with Ollama by default. Saved chats retain their [engine](#inference-engines) and model. Set `OLLAMA_HOST` before launch to override `http://127.0.0.1:11434`. Start remote Ollama servers and HTTPS proxies separately. A remote endpoint receives model inputs and disables automatic exchange summaries.
2. On a fresh install, Agent 01 starts in `projects\Starter` under the [local data folder](#local-data-folder). Source checkouts use the repository’s `task` folder. Click **Folder** to change it. Choose a working folder for each additional agent. Use **New session** to change folders. You can [switch models](#switching-models) in the same session.
3. All modes can speak while the model is writing. **Chat** disables all agent tools. **Plan** allows read and search requests. **Act** also supports editing, running commands and fetching web content. Review tool input before approving. Leave **Global commands** disabled to block Windows shell execution.
4. Press **Space** with an empty composer, or click the center shape and pause after speaking. A second press cancels recording. Speech sends automatically when the input is empty. With an existing draft, the transcript is appended for review. **Enter** sends and **Shift+Enter** adds a line.
5. Hover over a small numbered shape to see its agent and status. Click it to bring that agent to the center. All shapes use the same animated 3D geometry. Two trails circle a thinking agent. A single moving dot indicates tool use, and an exclamation mark flags a pending approval. **+ Agent** takes the lowest unused number starting at 01. Reusing a number creates a fresh agent with default audio settings. Agents keep their own drafts, chat and approval requests. Switching is locked during recording and transcription to avoid sending to the wrong agent.
6. **Interrupt** stops the current turn and sends your correction after the turn stops. **Cancel task** stops work without a follow-up. **Proceed while running** asks the SDK to detach a foreground command when supported. Cancellation cannot undo changes already made.
7. **Recent sessions** shows the agent number and shading pattern for each chat. Six patterns repeat by agent number. Click a chat to open it on its own agent. Wait for that agent to finish before opening an older chat on it. Studio restores the most recent conversation per agent at startup without starting a new task. Older records without agent IDs are labeled **Legacy** and each gets a separate shape. Their original identities are unknown. Studio keeps chat and SDK state in its [local data folder](#local-data-folder). History can contain sensitive prompts and tool output. Opening a conversation does not replay old audio.

Independent agents can work concurrently. Studio runs one model request at a time. Waiting for approval, using a tool or waiting for child reports frees the model for other agents. A parent runs its children sequentially. Closing Studio stops active agents.

### Agent activity

The status beside the agent name follows the current action. Hover over a smaller shape to see another agent's status. **Thinking** appears while waiting for the model to produce a reply or request a tool. During a tool call, the label describes the operation, such as **Searching the web**, **Reading files**, **Coding**, **Running command** or **Running tests**. Afterward it shows **Reviewing results** until the next action or reply. Streaming text shows **Writing reply**, with **Coding** inside a fenced code block. These labels use local events and do not request a separate model summary.

### Global model settings

Open **Settings → Global** for preferences shared by all agents. These apply to Studio-managed models. **Engine default** leaves the choice to the engine and any saved engine-specific settings. **Reset tab** resets only the visible tab.

| Setting | Effect |
| --- | --- |
| Model load timeout | Allow 2, 5, 10 or 20 minutes for startup or loading. Studio uses the server readiness deadline for Basalt and vLLM, the model load request timeout for LM Studio and the Ollama load timeout for Ollama. |
| Keep models loaded | Pick immediate release after use, an idle interval or until exit. Engine default keeps the original behavior of stopping unused servers when switching. |
| Maximum loaded models | Set a shared limit of 1 to 4 chat models. Studio releases the least recently used idle model first. When every slot is busy, finish the other task or raise the limit before retrying. |
| KV cache precision | Select the precision of the working cache. Weight precision comes from the selected model file or tag. |

For a single GPU, try **1** model and **5 minutes** of idle time. Active turns and memory summaries protect their models. Basalt and vLLM run a single model per managed server, so releasing one stops that server. The next request restarts it and continues the chat. External servers and models already loaded independently in LM Studio are outside the limit. LM Studio's managed loading requires its [load](https://lmstudio.ai/docs/developer/rest/load) and [unload](https://lmstudio.ai/docs/developer/rest/unload) APIs.

Ollama supports F16, Q8 and Q4. For supported Basalt Qwen packs Studio maps those choices to FP16, INT8 and NVFP4. [vLLM](https://docs.vllm.ai/en/latest/cli/serve/) uses float16 or FP8 on compatible hardware. The 4-bit preference leaves vLLM unchanged. LM Studio retains its own cache configuration.

### Inference engines

Choose an idle agent and use the menu beside the model. Studio checks the selected engine on localhost and starts it if needed. The model list belongs to that engine. Click the refresh icon after downloading a model or restarting a service. New children inherit their parent's engine and model.

Open **Settings → Inference engines** to change the following defaults. Install Basalt, LM Studio or vLLM separately. For those three engines, clear **Start if offline** if you prefer to start the server yourself.

| Engine | Default port | How to get started |
| --- | --- | --- |
| Ollama | 11434 | Setup offers Ollama. Open **Inference engines → Ollama** for [startup options](#ollama-startup). |
| Basalt | 8080 | Studio looks for `basalt-v*-windows-x64` under your Windows home directory. Check the executable and models folder. For [Basalt-Ada](https://github.com/KurrynDev13/Basalt-Ada), finish downloading the Qwen4 pack, then select **Basalt**. Studio starts one completed `.basalt` file at a time using a version 2 configuration. Choosing another pack restarts that server. |
| LM Studio | 1234 | Select [lms.exe](https://lmstudio.ai/docs/cli/serve/server-start). Download a language model in LM Studio and enable just-in-time loading, or load it there yourself. Studio uses the [local model catalogue](https://lmstudio.ai/docs/developer/rest/list) when available. |
| vLLM | 8000 | Start a local server yourself, or install Python 3 and [vLLM](https://docs.vllm.ai/en/latest/cli/serve/) in the default WSL distribution. For automatic startup, enter the Linux executable path and an absolute local model directory. Supply the model's tool parser for automatic tool calls. Enable vision only for a model that supports images. |

For the three additional engines, Studio expects an OpenAI-compatible server on `127.0.0.1` without required API credentials. Use a trusted local service. It receives prompts, conversation context, attachments and tool results. Studio cannot verify where another program forwards them.

On normal exit, Studio stops every server it started, even after an engine switch or when you keep a sandbox. This includes Ollama and Basalt model runners and the vLLM process group in WSL. For LM Studio, it unloads the model instances it tracked, stops its API server and closes a headless daemon only if Studio started it.

Servers already running when Studio connected stay open, as does the LM Studio desktop app. If Ollama already runs in the Windows tray and you want Studio to manage it, quit Ollama before opening Studio.

Under **Inference engines → Basalt**, choose **Use global preference**, **Pack default** or a specific KV format. An explicit format overrides the Global tab. Check support for your pack before switching. **GPU reserve** leaves the selected amount of memory free in MiB. Zero keeps the model default. Basalt-Ada 0.10.0-ada.2 manages attention internally and exposes no Flash Attention switch.

If a switch fails, check the message at the bottom of Studio. For managed launches, check `basalt-startup.log` or `vllm-startup.log` in the [local data folder](#local-data-folder). Settings live there in `providers.json`. Lower **Launch context** if the model runs out of memory. For these servers, **Auto** budgets up to 32K tokens, or 16K for children, subject to the reported server limit. Changing the chat budget does not reconfigure a running server.

### Ollama startup

Open **Settings → Inference engines → Ollama**. The options apply to all agents and other apps using the same Ollama server. Studio stores your choices in `engine.json` in the [local data folder](#local-data-folder). **Inherit** keeps your environment or Ollama defaults. Dimmed rows follow Global. Choose **Engine default** on the Global tab to restore their saved values.

![Example startup settings with Q8 cache precision and Flash Attention enabled](ollama-settings.png)

- **Save** stores choices for the next time Studio starts Ollama. If you start Ollama separately, Studio reuses that server with its existing settings.
- **Save and restart** appears when this instance of Studio launched Ollama. Wait until agents and background summaries finish. Confirming the restart unloads models and can interrupt other applications using that server.
- **Save and connect** checks for a server first. To apply the settings, quit the Ollama tray app or stop your separately launched server before clicking. If a server is still running, Studio reconnects without changing it. Remote servers and HTTPS endpoints are managed separately.

| Setting | How to choose |
| --- | --- |
| KV cache precision | F16 preserves precision. Try Q8_0 to roughly halve cache memory or Q4_0 for about a quarter of the F16 cache size. Lower precision can affect answer quality, especially in long chats. These ratios refer to the cache alone. [Ollama cache guidance](https://docs.ollama.com/faq#how-can-i-set-the-quantization-type-for-the-kv-cache) |
| Flash Attention | Studio switches this on for Q8_0 and Q4_0. Turning it off selects F16. Actual support depends on the model and backend. |
| Keep model loaded | Longer intervals can reduce delays between turns while holding memory. Choose **Unload after use** to free memory sooner. |
| Parallel requests | Controls Ollama's per-model capacity. Studio still schedules one inference at a time. |
| Loaded models per GPU | Limit how many models Ollama can keep loaded together. |
| Reserve per GPU | Ask Ollama to leave room for other GPU workloads. |
| Model load timeout | Increase the allowed stall time for slow model loads. |

The **Weights** line reports the installed model's quantization when available. Choose a different installed tag in the **Ollama** picker to change model weights. The context selector remains per model. Studio does not download or convert models when saving startup settings.

### Model scheduling

**Waiting for model** means another request has the slot. You can cancel a waiting task. Studio gives the next slot to a new user message, then to an agent continuing after a tool, then to delegated work, then to context compression. Requests at the same priority run in arrival order. A response already in progress can finish. An urgent message to a different agent does not interrupt it.

Automatic memory summaries wait for active turns to finish. If a new turn starts while Studio is summarizing, Studio cancels that summary request and retries it when idle. A long task or pending approval can delay memory updates. Closing Studio discards unfinished summaries. The scheduler applies to this Studio instance. Other apps can use Ollama independently.

## Chat attachments

Click **Attach** beside the message box, drag files from Explorer onto the message box until the dashed border appears, or paste a screenshot with **Ctrl+V**. Dropping files leaves the originals in place and keeps your draft unsent. Add a typed or spoken question and send. Sending files alone asks the model to describe them. Each agent keeps its own attachments while you switch between drafts. Click a filename with **×** to remove it before sending.

Attach up to four files per message, each up to 32 MiB.

* **Documents** work with text models. Studio extracts up to 12,000 characters per file locally. It reads embedded text from the first 50 PDF pages, 100 nonempty DOCX paragraphs, 15 PPTX slides or 100 rows and 32 columns of the first XLSX sheet. It also reads UTF-8 TXT, Markdown, CSV, TSV, JSON and LOG files. Studio reads HTML, CSS, JavaScript (`.js`, `.mjs`, `.jsx`), TypeScript (`.ts`, `.tsx`) and Python (`.py`) attachments as UTF-8 text without running them. **Excerpt** warns that part of a document may be omitted. For a scan, attach page images or a searchable PDF.
* **Images** can be PNG, JPEG, WebP or BMP, up to 32 megapixels. Studio scales the longest side to at most 1,600 pixels. Send stays disabled until Ollama reports vision support for the selected model. If the current model only accepts text, switch to a vision model while the image is still in your draft.

Attachments go to the selected model as part of your message. Selecting a file grants access to its contents for this conversation, without adding it to the sandbox or granting access to its folder. Studio displays filenames in the transcript. Cline can retain attachment contents in its session history. Answers and memory summaries may mention what the model learned from a file.

### Sharing files with children

Send attachments to the parent and refer to them by name when delegating. For example, “Have one child review brief.pdf and another compare it with sketch.png.” With **Ask first** enabled, the approval preview lists the shared filenames. Auto-approved delegation shares the same files.

| What you send or change | What a child receives |
| --- | --- |
| A document sent to the parent | The extracted text, including the same excerpt limits the parent sees. |
| A screenshot sent to the parent | The image if the child's model supports vision. A text-only child can still read the documents. |
| A later attachment in the same parent chat | New and returning children see it on their next request. Studio can also recover sent attachments from the saved parent conversation after restart. |
| A draft, a file sent to a sibling or a file sent to an independent agent | These stay separate from the parent's shared attachments. |
| A file in the parent's sandbox | A new child gets a working copy at creation. Existing child copies do not sync automatically. |

Shared attachments use part of each child's context window on every request. **Compress** keeps the shared files available. If large attachments leave too little space for a task, start a new parent chat with only the relevant files. For specific page ranges or an editable file, add the original to the parent's working copy before creating the child and use the [document readers](#reading-documents).

## Delegating work

1. Choose the agent that should coordinate the work. In **Act**, open **Tools and approvals**, enable **Delegate tasks** and save. This is off by default. Leave approval on **Ask first** to review assignments before Studio creates children.
2. Try “Delegate two tasks. Have one child inspect the folder structure and the other review the tests. Summarize their findings.” The model decides whether to call the tool. It can submit one batch per turn, with up to three open children per parent chat. In later prompts, ask it to continue with the same children or name one by number. For example, “Have Agent 04 continue its test review and suggest two more cases.” The approval preview shows which child will handle each assignment.
3. A new child gets the parent's model, its own conversation and a copy of the parent's current sandbox when it starts. A returning child keeps its own model, conversation and working copy, including unmerged edits. Later changes in the parent sandbox do not automatically appear in that copy. Children run one at a time within a group. They receive their assignment, relevant project and global memory, and their own notes. They do not inherit the entire parent transcript or private notes. Children cannot delegate or run global commands. Other tool restrictions and auto-approvals follow the parent. Change these on the parent.
4. Look for the pixel crown to find the parent. When centered, it also carries a **PARENT** label. Lines connect it to its children. Select a numbered shape to inspect its assignment or interrupt running work. An exclamation mark flags a child waiting for approval. Child replies start muted. The parent announces approval requests and receives a report of up to 4,000 characters per child. Expand the status rows in the parent chat or open each child for its full reply.
5. After the group finishes, select a child and click **To parent...** to review its changes. Accepted files go into the parent sandbox. Conflicting files stay blocked. Repeat for the other children. Ask the parent to inspect or test the combined files. Only the parent's **Merge...** applies the changes to your original project.

Studio gives the parent a current list of its open children and their latest assignments. By default, **Delegate tasks** reuses idle children in roster order and creates new ones for any remaining work. The parent can also request a fresh child if there is room. To free a slot, review and merge the child's work first, then end its task.

For automatic assignment the model should send only `tasks`. If a parent has no child chats and the model numbers the tasks consecutively from one, Studio treats those numbers as task positions and creates new children. Once child chats exist, positive numbers in `agent_numbers` must identify distinct idle children of this chat. Zero requests a new child.

If Studio rejects an assignment before any child starts, the model can correct it once in the same turn. **Ask first** shows the corrected plan for a separate approval. Once a batch starts, the parent must wait until the next turn to assign more work.

### Removing child agents

To remove children, select the parent in **Act** with **Delegate tasks** enabled. After the group finishes, say or type “Delete child Agent 04” or “Delete all your child agents.” When the model calls the deletion tool, Studio lists the targeted children and their assignments. Check the numbers before choosing **Delete permanently**. Deletion always requires your approval, including when delegation is auto-approved. **Reject** keeps the children and their work.

The parent can remove only its own idle children. Deletion clears their chats, saved Cline context, private notes and sandbox files. **Merge any work you want to keep first.** Files already merged into the parent and reports in the parent chat remain. Deleted agent numbers become available again.

Use **Cancel task** on a child to stop that assignment or **Cancel group** on the waiting parent to stop the batch. Cancelling or ending the parent task removes its sandbox and all linked child sandboxes after confirmation. Deleting a parent chat removes its children, their chats and their private memory.

**Keeping a team across restarts.** Choose **Keep sandboxes** when closing Studio. Children reopen idle with their agent numbers, parent links, conversations, private notes and working files. A child that was queued before its first turn starts its copy on the next assignment. Ask the parent to continue with a child by number, or select the child directly. Pending approvals and unfinished assignments do not run automatically.

## Private sandboxes

Choose the project folder you want the agent to start from. On the first task, Studio copies files to `sandboxes\<chat ID>` in the [local data folder](#local-data-folder). Two agents can start from the same project without sharing their edits. The copy stays available after a reply, while switching agents or chats, and when interrupting with a correction.

**Open sandbox** opens the working copy in Explorer. When the agent is idle, click **Merge...** to see additions, updates, deletions and conflicts. Check the files to apply, then click **Merge selected**. Deletions require an explicit check. Studio compares file hashes with the initial copy or the last merge, blocks conflicts, and rechecks the list before writing. A merge applies whole files. Compare conflicts manually before discarding the copy. Older copies without a baseline require manual copying. There is no automatic synchronization.

**When closing Studio**, one choice covers every chat, including older chats in **Recent sessions**.

- **Keep sandboxes** is the default. It stops running tasks and keeps each working copy attached to its conversation, including the original file hashes for merge review and notes about pending edits. Reopen the chat to continue or merge. External edits to the original project can cause merge conflicts.
- **Discard sandboxes** stops running tasks and removes all working copies, unmerged changes, pending notes and child agents, including their chats and private notes. Independent and parent chats remain. Their next task starts from a fresh copy.
- **Cancel** leaves Studio open. Use this to finish work or review changes before closing.

Neither close option merges files. Merged files stay in the project. Studio still asks before removing a copy through **Cancel task**, **New session**, **Manage** → **End task and remove sandbox**, or chat or agent deletion. Temporary checkpoints expire when you close Studio, even if you keep the working files.

Pick a project directory with enough disk space for a copy. Studio skips symbolic links, junctions, version control metadata, common virtual environments, `node_modules`, Python bytecode caches and common credential files such as `.env` and private keys. Other sensitive files may still be copied. The file tools check requested paths against the working copy.

New copies also skip generated directories such as `dist`, `build` and `target`. Studio reads root and nested `.gitignore` files even outside Git repositories. The rules apply to files regardless of Git tracking status. Add large datasets to those rules before starting the chat. During review, new ignore rules hide new matching files. Studio continues to review files from the original copy so an ignore rule cannot turn them into deletions.

Each new working copy, including each child's, is limited to 512 MiB and 50,000 files by default. If either limit is exceeded, Studio reports the problem and removes the incomplete copy. Choose a smaller folder, adjust your ignore rules or set `$env:STUDIO_SANDBOX_MAX_MB = "1024"` before launching from PowerShell to allow up to 1 GiB per copy. These limits apply during copying. They do not limit later disk usage by tools.

Repeated reviews reuse file hashes in memory while file identity, size and timestamps match. A merge reads the selected files again before applying changes.

### Sandbox and global commands

Select the agent and open **Tools and approvals**. The two command rows have independent access and approval rules. New agents start with **Sandbox commands** enabled and **Global commands** disabled. You can enable both or neither.

**Sandbox commands** can list directories, inspect paths, create folders and install supported local wheels in the working copy. File creation and editing use **Edit files**. Shells, scripts, builds and system package managers require **Global commands**. Web lookup tools have separate approval settings. Approved web requests can send data online.

**Edit files** accepts up to 6,000 characters each in `old_text` and `new_text` per call. Studio asks the model to split larger changes into sequential edits of about 4,000 characters. Oversized calls are returned to the model before approval. Each valid edit follows your usual approval settings. For files up to 2 MiB, Studio gives the model the next append line after a successful edit. Expand a failed edit to see the valid line range or why the replacement text didn't match. Studio leaves invalid insertions and unmatched replacements unapplied.

For a local Python dependency, place a compatible pure Python wheel in the project before the first turn or in **Open sandbox** afterward. Ask the agent to install that wheel using the sandbox command. Studio copies supported `-none-any.whl` package files into `vendor` in the working copy. It creates no virtual environment, changes no global packages, runs no package code and downloads no dependencies. The project needs to support imports from `vendor`. Native extensions, install scripts and overwriting existing files are unsupported. Review package files before merging or running them.

Studio rejects unrecognized tool arguments and rechecks file targets when each operation starts, including edits queued in a batch. These checks run in the app. The working copy does not provide operating system isolation.

**Global commands** lets the agent start a Windows shell with your account permissions. A command can affect files outside the working copy before you merge. Studio asks for confirmation when you enable the shell or turn on automatic shell approval globally, for one agent or for one chat. Switching back to an inherited setting that allows automatic approval also requires confirmation. Choosing **No** leaves the dialog open without saving. Saving can immediately run pending commands in this chat. Disabling the tool rejects pending shell requests. Already started commands can finish.

## Switching models

Select the agent and wait for its current work to finish. Choose a model beside the engine menu. For Ollama you can also type its full name and press **Enter**. Studio remembers the last model per engine in the chat. The agent keeps its number, transcript, memory, permissions, draft and sandbox, including unmerged work. You can also select an idle child and change its model independently.

Studio checks the new model's context limit and vision support. A smaller window can cause an earlier compression. When switching from vision to text, Studio leaves earlier images out of requests to the text model. Switching back to vision makes those images available again if they are still in the active context.

## Context usage

The bar shows the latest input and output token count for the selected chat and context setting. The count updates after model requests. Amber and red indicate higher usage.

For faster follow-ups in a long chat, check **Recent turns** beside the meter. Studio sends the current request and up to three previous exchanges, including their tool calls and results. It keeps the transcript and working history. Uncheck it before relying on an older instruction, decision or attachment. Memory, files shared with children, tool permissions and the model's configured window are unchanged. This setting starts off and is saved per chat across **Chat**, **Plan** and **Act**.

Choose **Auto** or a fixed size from **8K** to **128K** in **Context** before the first message or between turns. The next message or manual compression uses the new setting. The meter waits for the actual limit. Reducing the window can trigger compression of earlier exchanges. Your full transcript, draft, memory and sandbox stay in place.

For Basalt, the launch context is the server ceiling. Studio checks the prepared request with Basalt's local `/v1/messages/count_tokens` endpoint and limits the reply to the remaining space in the chat window. If compression leaves too much history, Studio omits the oldest whole exchanges, then older tool calls with their results as needed. A notice appears in chat. The saved transcript stays intact. If the current prompt, required tools or newest result alone cannot fit, reduce the input or raise **Context**. A Basalt build without the counting endpoint cannot verify the limit and Studio stops the request.

Studio saves the selection with the conversation and uses it as the default for new chats with that model. Other active conversations keep their own settings. Changing models picks up the selected model's default. You can also adjust an idle child independently using **Auto**, **8K** or **16K**. A child's selection leaves the model default unchanged.

A fixed size takes precedence over the model's own `num_ctx`. Auto respects an explicit `num_ctx`. The reported model maximum and the 16K child limit still apply.

Without a fixed size, **Auto** targets 8K for short Chat requests. Plan and Act start at 16K or 32K to leave space for tool descriptions and results, subject to the model and child limits. Longer prompts, attachments and growing conversations can raise the target up to 64K. Studio estimates capacity when opening the session from available NVIDIA memory, model size and the model's attention dimensions when reported. These estimates cannot guarantee that a model fits.

When GPU memory is tight, Studio can compress older exchanges. Auto reserves space for the current request and its attachments, up to the model and automatic limits. A large upload can therefore cause more CPU use.

Studio can reuse a larger window already loaded entirely on the GPU. **Auto** can grow the window and keeps it for shorter follow-ups to avoid repeated Ollama reloads. You can choose a smaller fixed size at any time between turns. Changing modes preserves the conversation and sandbox.

When `nvidia-smi` is available the sidebar shows free and total memory on the first GPU every 30 seconds. The reading turns reddish brown below 1.5 GiB free. If replies slow down, check `ollama ps` for CPU offloading and try a smaller window in the same chat. Studio leaves global Ollama settings unchanged.

With **Recent turns** off, Studio checks for compression before the next message when the last full request reaches 80% of the window. If compression saves no space, Studio waits through two short follow-ups before trying again. A substantial increase in usage or a window change can trigger an earlier retry.

Cline also checks context during a turn. Studio skips automatic summaries when there is little completed work to summarize. A large file read can still fill the meter while the model uses it. Once that exchange finishes, the file output can be folded into a summary. Overflow recovery stays active.

Click **Compress** while the agent is idle to bypass the retry delay. Manual compression applies to the full working context even with **Recent turns** on. Studio reports progress on screen and gives a short voice cue when **Read replies** is on. The local model summarizes working context and may omit details. The full transcript remains visible. A tilde marks the estimate after compression until the next measured request.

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

Send these commands without attachments. Studio handles them locally and leaves a running task alone. A message with an attachment goes to the model as a normal request.

To save a new answer, ask “Summarize the contents of this folder and save it in project memory.” The agent runs the task, then Studio saves the final answer as one Project note. It removes Markdown formatting and condenses long file lists to fit 1,200 characters. Check the Studio message in the transcript for confirmation or a reason the note could not be saved. Explicit saves work with **Learn from chat** off, require **Use memory**, and remain after deleting the source chat.

### Recall and automatic learning

Studio searches local notes with SQLite full-text search. Pins come first, then keyword relevance and recency. The default recall budget is about 1,500 tokens, adjustable from 256 to 4,096. Studio limits the text further on smaller known context windows. Treat the budget as an estimate. Notes are sent as background information on the current model request. A later deletion stops future retrieval but cannot erase a reference already in a chat, generated reply or running request.

**Use memory** switches recall and learning on or off. **Share project notes** controls whether project notes reach the model. When off, new automatic notes stay with the selected agent.

Studio assigns project facts and goals to **Project**, and personal preferences and next steps to **Agent**. **Global** requires an explicit save. Older Session notes move to their original agent and retain their link to the source chat. The old “for this chat” voice command now saves an Agent note.

**Learn from chat** checks your typed or transcribed message and the agent’s final reply after each successful turn. For example, say “This project is for voice interface research.” Even if the agent just replies “Got it,” Studio can save the project purpose. Look for **Saved to project memory** at the bottom of the window. Open **Memory** to review the note. Deleting the chat removes its automatic notes. To keep a project note independently, say “Remember that this project is for voice interface research.”

**Agent memory** summarizes your goal and the outcome together in one or two sentences. For example, a discussion of recent files might produce “The violet panel was identified as the place to find the five most recently opened documents.” Studio keeps the three most recent distinct recaps per chat. Summaries of preferences and next steps can last longer. Notes you explicitly save keep your wording.

After an eligible reply, Studio asks the selected local model for a private summary in the background. This separate request uses a limited amount of text from both messages. It has no tools or chat history, and the summary is never spoken. It can take a moment to appear in **Memory**. If the engine is unavailable or the summary fails the checks for length, copying or sensitive content, Studio skips that recap. Existing notes are not rewritten.

**Project memory** tracks sandbox changes by file, even when the reply only says “Done.” A child merge updates the parent's pending work. A merge into the original project records the merged paths, including deletions, even without an earlier note. Partial merges leave the other files pending. Fenced code examples in replies are labeled as proposals. Studio skips the code block itself.

Saying “Don’t remember this” skips automatic learning for the turn. A later merge is a separate action. Studio filters common credential patterns, fenced code and hidden reasoning. The summarizer receives the visible answer, including answers about web searches or delegated work, without the underlying tool logs. Review learned notes for errors and avoid storing secrets. The local database at `memory\memory.db` in the [local data folder](#local-data-folder) is not encrypted.

Notes about unmerged edits keep their scope and show **pending merge**. Use **Pending merge only** with any scope to find them. Studio checks file hashes during a merge. Pending notes become ordinary learned notes once all associated revisions have merged. A conflicting revision invalidates the associated note. Removing a sandbox clears its remaining pending notes. Closing the app keeps other notes. Removing an agent deletes its private notes and everything learned from its chats. User-authored global and project notes have independent ownership.

### Global size limit

Studio allows 64 KiB of global note text as stored, excluding SQLite metadata and other scopes. It checks for lossless compression weekly, after 20 global saves and before rejecting a write that would exceed the limit. **Compress now** runs the same operation immediately. Short notes stay uncompressed when that takes less space. If the new note still cannot fit, the save is rejected and existing notes remain intact. No global notes expire automatically.

## Web search

Ask an agent to search the web for a topic. In either Plan or Act mode, the local model can call **Search the web**. Review the query and click **Approve once**, or set automatic approval in **Tools and approvals**. The query goes to DuckDuckGo over HTTPS. No API key or browser is required. Keep private information out of queries.

Studio checks outgoing research requests locally for every agent, including children.

- **Automatic approval** applies only to ordinary web and academic search terms up to 120 characters, and only when enabled. Longer queries within the tool's input limit, code, links and unusual text require review.
- **Approve once** is always required for **Fetch web content**, **Verify citation** and **Citation graph**. Check every URL in a batch or the DOI being sent to Crossref. Saved auto-approval settings cannot skip this step.
- **Blocked requests** include recognized credentials, private keys, common local paths, private IP addresses and likely encoded secrets. Studio checks redirects before connecting and omits the flagged text from the block notice. Try a general search without private details.

These pattern checks can miss confidential names and facts written in ordinary language. Keep searches on **Ask first** when working with private material. Global commands can still send data outside these research tools.

Studio shows up to five result titles and links in the chat and returns the snippets to the model. These links are search results, not a record of pages read. In Act mode the separate **Fetch web content** tool can open a known URL for closer review. If the service is unavailable or blocks the request, Studio reports the failed search to the model.

**Fetch web content** accepts public HTTP and HTTPS destinations only. Studio blocks local and private addresses, including loopback and link-local services. It checks all returned DNS addresses when connecting and repeats the checks on each redirect, up to four redirects. A hostname may pass the approval screen and then fail if it resolves to a private address. These limits apply to the fetch tool. They do not restrict your local Ollama connection or a separately approved Windows shell.

Review the entire URL, including query parameters, before approving. A public site can receive sensitive data in a URL.

## Agent tools

Select an agent's shape and click **Tools** in the top row to open **Tools and approvals**. The count shows enabled tools for this agent. Hover over a tool for its source and description.

Each section shows how many of its tools are enabled. For example, **Research 5/14** means five of fourteen tools are on. Use **All** or **None** beside a section to change every tool in it, including tools hidden by a search or category filter. To change only the visible rows, use **Enable shown** or **Disable shown** at the bottom.

You can still adjust individual tools. Turning a section off preserves each tool's approval settings, so existing auto-approvals can apply again when you turn it on. Chat overrides expire when you replace the chat or close Studio. **All** beside **Commands** includes **Global commands**, which requires confirmation when you enable it.

Check **In effect** and click **Save**. Pending approvals update immediately. Newly enabled tools become available on the next turn. The [optional tool guide](tool-library.md) includes examples, requirements and limits.

![Tools and approvals with nine section controls and the Visual inspection tools shown](tools.png)

New agents start with the optional tools, **Delegate tasks** and **Global commands** disabled. Children inherit tool restrictions from the parent and cannot delegate or run global commands. To change a child's permissions, open the parent's panel.

## Skills

Select an agent and click **Skills** beside **Tools**. Choose **+ Create** to write instructions, or **Import** to select a UTF-8 Markdown file or a folder containing `SKILL.md`. The library starts empty. Try saving this example as `SKILL.md` and importing it.

```markdown
---
name: code-review
description: Review a code change for bugs and missing tests.
---
Start with the most important finding. Explain what could go wrong and
give a short example. Include file names and line numbers when available.
If you find no problems, say what you checked and what remains untested.
```

Review the text and click **Save**. New skills start **On demand** for the selected agent and **Off** for everyone else. **All agents** sets the global default. **This agent** overrides it across chats until you choose **Use global**. Changes apply to future turns. Search by name or description to edit an existing skill. **Delete skill** removes the library copy for everyone after you save.

| Setting | What the model receives |
| --- | --- |
| Off | Studio omits the skill, including when a message mentions its name. |
| On demand | Plan and Act see the name and description when the **Load skill** tool is enabled. The model can request the instructions for the current turn. Set **Ask first** or **Auto-approve** for this tool under **Tools and approvals**. |
| Always | Studio includes the instructions with every request in Chat, Plan and Act. This uses more context for long skills. |

To select an enabled skill yourself, start a message with `/code-review Check the attached changes`. This loads the instructions directly for one turn in any mode. Chat has no tools, so use this shortcut or **Always**. Children inherit their parent's enabled skills. A parent can start an assignment with `/code-review` to ask a child to use the skill. The child still needs the usual tool approval for an on-demand request.

The token counts are rough estimates based on text length. Actual usage varies by model, mode and formatting. Import copies the name, description and instructions into `agents.json` in the [local data folder](#local-data-folder). The original file stays untouched. Studio ignores bundled scripts, supporting files and permission metadata. Skills can influence the model's actions, so review imported instructions before enabling them. Existing tool permissions and sandbox checks still apply.

## Tool approvals

1. Check **Enabled** to make a tool available to the selected agent. A disabled tool cannot be auto-approved.
2. **Global auto** sets the default for all agents using that tool. Unchecked means ask first. **Global commands** is a separate tool that allows Windows shell execution.
3. **This agent** can follow the global default, ask first or auto-approve. Agent settings persist across chats and restarts.
4. **This chat** can override that choice until you replace the chat or close Studio. Check **In effect** to see the result. Plan mode limits the agent to reads and searches.
5. **Save** applies all changes together. It resolves matching pending requests in this chat immediately. Other agents keep their existing review prompts. Running operations can finish. **Reset shown approvals** clears automatic choices and overrides for the filtered tools without changing which tools are enabled.

Window capture, checkpoint restore, agent consultation, model comparison and benchmarking always require your approval. The optional tools that run code or use Git also require **Global commands** and a separate approval each time.

### Protection after online research

You can enable automatic searches, edits and global commands together. **Tools / Protected** appears when a chat starts a web search, a page fetch or a Crossref lookup. This covers paper searches, citation verification, citation graphs, research timelines and literature matrices. An attempted lookup counts even if the service fails. Rejected requests and requests blocked before dispatch do not count.

- **Approve once** is required for each global command request, file edit, patch and other file change, including directory creation, wheel installation, checkpoints and generated files. Check every command in a batch. Read-only operations keep their normal settings. **Auto reads** for sandbox commands covers listing folders and inspecting paths.
- Children inherit protection from their parent and still cannot run global commands. If a child uses an online tool, its own edits need approval immediately. The parent and other children become protected when the parent receives that child's report or you merge any of its changes into the parent's sandbox. Even one merged file counts, including after a restart or when the child worked independently. Cancelled or failed merges do not trigger protection. Independent chats are unaffected.
- Protection stays with the saved chat across restarts, model switches and permission changes. Start a new chat to use your usual approval settings again. Reopening a protected chat restores its restrictions.

Studio can ask in advance when a change is queued behind a lookup or delegation in the same batch. It tracks its own online research tools. It cannot detect arbitrary network traffic inside a shell command or external program. See [Web search](#web-search) for the checks applied to outgoing requests.

## Inspecting actions

Click the triangle beside an action in the chat to expand or collapse it. **Edited file** shows the requested path and before-and-after text. Commands show the command or sandbox operation. Searches show the query, and document reads show the file and requested range. Failed and rejected actions carry a status so you can distinguish an attempted change from a completed one.

![An expanded file edit with the original and replacement lines](actions.png)

Studio saves bounded request previews in local chat history. Tool previews omit tool output and mask common credential patterns. A child's completion row in the parent chat contains a separate excerpt of its report. Keep secrets out of requests and reports. Expanding a preview does not repeat the action or read its contents aloud.

## Reading documents

Place files in the project before starting the task, or use **Open sandbox** and add them to the current copy. The readers run locally in Plan and Act modes. They use the same approval and sandbox path checks as file tools. If readers are missing, rerun the Windows installer or use **Setup.cmd --no-model** from the root of a source checkout.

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

Studio starts the Cline worker and warms up Whisper and Piper in separate local processes. Piper renders a short sample in memory and discards it silently. Studio starts the audio player when a reply is ready to speak. No separate WhisperWriter window, VS Code session or Cline Desktop process is required.

Press **Space** or click **Talk** to open the microphone. Studio waits for about 540 ms of silence before transcribing. Detected speech interrupts the current report and discards its remaining sentences. Other reports stay queued until capture ends. Switching agents or typing to another agent leaves playback alone. **Stop audio** clears playback and the queue. Headphones help keep speaker playback out of the microphone.

**Chat**, **Plan** and **Act** display public text as the model sends it. A pulsing cursor marks the live preview. Switching agents shows that agent's own preview. A tool call can replace a tentative response, and cancelling clears it. Studio saves only the completed reply. A model that returns the whole answer at once may show little animation.

With **Read replies** enabled, Chat, Plan and Act send the first short phrase to Piper while the model keeps writing. Studio usually starts at a natural pause or after five complete words. It displays each phrase before queuing speech and reads the remaining text as it arrives. A model that sends the whole answer at once, long formatted blocks or another agent already speaking can delay playback.

Plan and Act can speak public comments before a tool request. Approval and progress cues still work. You may hear words from a response that later changes, fails or gets cancelled. Only the final answer is saved as the reply.

**Read replies** applies to the selected agent. Independent agents start with speech on and children start muted. Studio remembers the setting for independent agents across sessions and restarts. Turning it off silences that agent's replies and cues, including any still in the queue. **Stop audio** applies to all agents.

- Windows speech announces manual approvals locally, once per tool type per turn. Repeated requests still need a decision on screen. Auto-approved requests skip the approval cue. Pending approval cues take priority after the current speaker finishes.
- Local progress updates group related operations such as file reads and code searches. Studio announces a group at most once per turn and drops outdated updates. Cues omit commands, paths and tool output.
- Studio sends [Piper](https://pypi.org/project/piper-tts/) audio directly to ffplay through a private pipe at 1.2× speed. It prepares the next segment during playback. Windows SAPI handles short cues and takes over when Piper is unavailable. Studio will try to restart a crashed renderer on the next reply. Neither speech engine sends reply text to an online service.

The Studio SDK host uses local mode with no telemetry service configured. Approved tools can still access the network.

### Performance

Expand **Performance** below the avatar to see the selected chat's latest turn. The name beside the speed identifies the model that produced that turn. Measurements reset when you send another message in that chat or close Studio. A dash means the measurement is unavailable.

![Expanded Performance panel with simulated generation and voice timings](performance.png)

Generation statistics update as each model call finishes. A turn that uses tools may send the same history several times. **Input** counts those tokens each time, so it can exceed the [context meter](#context-usage), which shows the latest request.

| Reading | What Studio measures |
| --- | --- |
| tok/s | Output tokens divided by total generation time in seconds, using [Ollama's timing fields](https://docs.ollama.com/api/chat). A leading `~` means Studio used full model request time because generation timing was unavailable. |
| Input / Output | Total input and output tokens reported for the turn. Output can include reasoning and tool calls. |
| Calls / Model time | Number of requests with token counts and their combined elapsed time, including processing and transport. |
| Load / Prompt / Generate | Time Ollama spent loading the model, processing input and generating tokens across those requests. |
| Queue wait | Total time waiting for a model slot. |
| End detect | Last detected voice frame to transcription start. |
| Transcribe | Whisper processing and handoff to Studio for an automatically sent voice message. |
| First text | First model slot acquisition to the first public text fragment. Reasoning and tool data stay out of speech. |
| Synthesis | Time Piper took to render the first segment. |
| First audio | Last detected voice frame or typed submission to the first non-silent reply frame reported by ffplay. This includes waiting behind other speakers. Audio hardware can add delay. |
| Turn total | Dispatch to the final result, including tools and approval waits. Playback can continue afterward. |

Some intervals overlap. Compare similar prompts in the same mode and separate first requests from follow-ups with a warm model.

### Voice input recovery

Studio keeps microphone capture and speech detection in the desktop app. A separate local Python process loads Whisper once and transcribes each recording. Short clips use a smaller processing window to reduce padding. Longer dictation uses the standard 30-second window. Studio sends audio through a private process pipe and keeps the model loaded between turns. It writes no audio files for transcription. The resulting text follows the usual chat history and memory settings.

If Whisper fails to load, exits unexpectedly or times out, Studio shows a message below the chat. You can keep typing and listening to replies. Press **Talk** or **Space** with an empty composer and repeat your request to retry. Studio starts a new speech process when needed. A failed or cancelled recording is discarded and never sent as an agent request.

If the message mentions `small.en`, open **Settings → Downloads and application updates**, select **Whisper small.en** and click **Continue**. Restart Studio and choose **Keep sandboxes** on exit. For a source checkout, close Studio and run `.\Setup.cmd` from the project folder. The `--no-model` option skips the voice model downloads. Existing installations with a `WHISPER_PYTHON` override should also check that the selected interpreter has the Whisper dependencies installed.

## Application updates

By default, the installed app checks GitHub for a newer stable release before opening chats. Choose **Yes** to download it and finish the installer, or **No** to keep working. Studio verifies the file size and SHA-256 digest reported by GitHub before starting the installer. If the check times out or you’re offline, Studio opens the current version.

To stop checks, open **Settings → Downloads and application updates**, clear **Check GitHub for updates on launch**, then choose **Skip downloads** to save without downloading models. For a source checkout, follow [Update with Git](install-from-source.md#updating-an-existing-checkout).

Updates and uninstalls leave the profile intact, including chat history, memory, settings, skills, SDK state and retained sandboxes. On normal exit, choose **Keep sandboxes** to retain pending work. Discarded edits cannot be recovered by updating. Ollama and downloaded models stay installed. See [where Studio keeps your files](#local-data-folder).

## Local data folder

The Windows installer keeps program files under `%LOCALAPPDATA%\Programs\Liminal Studio`. Startup preferences live in `installation.json` inside your profile. The installer and uninstaller manage program files separately. To preserve unmerged edits during a manual update, close the old app and select **Keep sandboxes**.

New installations store chats, memory, settings and sandboxes in `%LOCALAPPDATA%\LiminalStudio`. Upgrades keep using the existing profile in `%LOCALAPPDATA%\ClineVoiceStudio` so saved sandbox paths still work. If both folders exist, Liminal Studio uses `LiminalStudio`. Avoid renaming a profile by hand.

## Development and troubleshooting

Start with the [troubleshooting guide](troubleshooting.md) for common problems. For setup and testing, see [Install from source](install-from-source.md) and [Running tests](install-from-source.md#running-tests).

- **Python environment** - A fresh setup uses a single `.venv` at the repository root. Existing installations with a separate WhisperWriter environment can still set `WHISPER_PYTHON` to its `python.exe` and use the root `.venv` for speech. The launchers also recognize the older adjacent WhisperWriter layout. Use a separate checkout if the existing environment is incompatible.
- **SDK stopped** - Check `worker.log` in the [local data folder](#local-data-folder). Studio keeps the current log and two previous logs of about 1 MiB each. It excludes chat protocol messages. Stack traces and other diagnostic lines may contain filenames or sensitive details, so review them before sharing.
- **No models listed** - Check `ollama list`, then check the local service with `Invoke-RestMethod http://127.0.0.1:11434/api/tags`. If you set `OLLAMA_HOST`, use that address instead. Choose a locally installed model that supports tools. You can [switch models](#switching-models) between turns.
- **Microphone** - Run setup without `--no-model` to cache `small.en` under the Windows account that runs Studio. Check that Windows allows microphone access for desktop apps. English speech uses CPU inference.
- **Playback** - The Windows installer includes FFplay. In a source checkout, check `ffplay -version` from the same terminal you use for Studio. Windows speech fallback needs an installed SAPI voice. If a source checkout’s shortcut fails silently, run `& ".\Start Studio.cmd"` in PowerShell to see console errors.
- **SDK dependencies** - Close Studio before reinstalling. Run `npm.cmd ci --prefix Studio --ignore-scripts` at the repository root to restore dependencies from the lockfile. The SDK is pinned to `0.2.3`.
- **Source shortcut** - The Windows shortcut contains absolute paths and stays outside Git. If you move the project, rename the old shortcut and run the shortcut script again.

### Before submitting changes

Run `.\Test.cmd` in PowerShell at the repository root. The Windows workflow runs the same command. One optional compatibility test skips when the Cline extension is unavailable. Avoid checking in local models, private task files, transcripts, recordings, credentials or generated bridge configuration. Check staged files with `git diff --cached --stat`.
