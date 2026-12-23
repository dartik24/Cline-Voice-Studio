# Studio controls

[First task](../README.md#try-a-first-task) · [Studio guide](studio.md) · [Troubleshooting](troubleshooting.md)

## Voice controls and chat

| Action | Control |
| --- | --- |
| Talk or cancel recording | Press **Space** with an empty message box, or click the center shape. |
| Send a typed message | **Enter** sends. **Shift+Enter** adds a line. |
| Attach documents, code or images | Click **Attach**, drag files from Explorer onto the message box or paste a screenshot. Documents and code are sent as text. Images require a vision model. [See formats and limits](studio.md#chat-attachments). |
| Follow a reply live | All three modes show incoming text with a pulsing cursor, even with speech off. The final reply replaces the preview and is saved once. |
| Hear replies while they appear | Enable **Read replies** for the agent. Chat, Plan and Act start speaking short phrases while the model continues writing. A provider that returns a single block can only be read after it arrives. |
| Interrupt a spoken report | Start recording and speak. Typing or switching agents leaves the report playing. |
| Disable speech for one agent | Select it and clear **Read replies**. **Stop audio** clears playback for all agents. |

## Agents and workspaces

| Action | Control |
| --- | --- |
| Switch agents | Click an orbiting shape. Hover to see its status. |
| Create another agent | Click **+ Agent**, select its shape and choose a working folder. |
| Delegate work | In **Act**, enable **Delegate tasks** on the parent. [Assign, reuse or remove children](studio.md#delegating-work). |
| Review an agent's files | Click **Open sandbox** after starting its first task. |
| Work with large projects | Add datasets and generated files to `.gitignore`. The [sandbox copy limit](studio.md#private-sandboxes) defaults to 512 MiB and 50,000 files per chat. |
| Apply changes | Click **Merge...** while the agent is idle, check the files you want and choose **Merge selected**. |
| Manage persistent memory | Click **Memory** by the Studio logo to search, pin, edit or delete notes and set the recall budget. |
| End a task | Use **Manage** and select **End task and remove sandbox**. The chat stays in history. |

The [activity label](studio.md#agent-activity) follows each agent through actions such as **Thinking**, **Coding**, **Searching the web**, **Running command** and **Writing reply**. Hover over an orbiting agent to check its progress. An exclamation mark means it needs approval.

## Models and context

| Action | Control |
| --- | --- |
| Switch engines | Use the [engine menu](studio.md#inference-engines) beside the model. The refresh icon checks the server and reloads its model list. |
| Switch models | Choose another [model](studio.md#switching-models) between turns. The agent keeps its chat, memory and sandbox. |
| Change the context window | Between turns, use [Context](studio.md#context-usage) to choose **Auto** or **8K** through **128K**. The next request uses the new setting in the same chat. Children are limited to **16K**. |
| Speed up long chats | Check **Recent turns** beside the context meter in any mode. Studio sends the current request and up to three previous exchanges. Uncheck it when you need older instructions or attachments. |
| Reduce context usage | Watch the token meter and click **Compress** while the agent is idle. Your visible chat stays intact. |
| Check response time | Expand **Performance** below the avatar for [tokens per second, token counts, model calls and voice timings](studio.md#performance). |
| Manage model loading | Open [Settings → Global](studio.md#global-model-settings) for load timeout, idle release, model count and KV cache precision. |
| Tune an engine | Open **Settings → Inference engines** and choose a server. Basalt has cache and GPU reserve controls. [Ollama settings](studio.md#ollama-startup) include Flash Attention. |

## Tools and permissions

| Action | Control |
| --- | --- |
| Choose tools and approvals | Open **Tools** for an agent. Click **All** or **None** beside a section, adjust individual approvals and click **Save**. [See the panel](studio.md#agent-tools). |
| Inspect a game or application | In **Tools and approvals**, choose **Visual inspection**, enable **Capture window** and **Compare screenshots**, then save. You choose the window and review each capture before sharing. [Browse all 66 optional tools](tool-library.md). |
| Load skills | Click **Skills** next to **Tools**. Create instructions or import a local `SKILL.md`, then choose **On demand** or **Always**. [See an example](studio.md#skills). |
| Inspect an action | Click the triangle beside a command, edit or other tool action in the chat. [See an example](studio.md#inspecting-actions). |
| Limit local commands | Enable **Sandbox commands** and leave **Global commands** disabled. [Web lookups are separate](studio.md#sandbox-and-global-commands). |
| Read documents | Ask about a PDF, DOCX, PPTX, XLSX, CSV or TSV in the working copy. [See examples and limits](studio.md#reading-documents). |

## Tools and skills

Select an agent and click **Tools** to open **Tools and approvals**. The searchable catalog contains 13 core tools and [66 optional tools](tool-library.md). Optional tools start disabled. Enable the ones you need, check **In effect**, click **Save**, then send a new message. Select **All categories** and clear the search box to see the full list.

| Try this | Tools to enable | Example request |
| --- | --- | --- |
| Understand a repository | **Project map**, **Find references** | “Find where the app loads its settings and show me which files use them.” |
| Review a UI | **Capture window**, **Compare screenshots** | “Capture this window. After I change the layout, compare the next capture with the first.” |
| Check a paper | **Search local documents**, **Compare papers** | “Compare the methods in these two PDFs and point out what changed.” |
| Test a trusted Python project | **Global commands**, **Run Python tests** | “Run the unittest suite and summarize the failures.” |

For window captures, choose a window and review each preview before sharing. A vision model can describe the image. A text model can use pixel comparison. Python test and profiling tools require separate approval each time.

Use **Skills** to create reusable instructions or import a local `SKILL.md`. Choose **On demand** to load a skill when needed or **Always** to include it each turn. Skills follow the agent's existing tool permissions. [See a skill example](studio.md#skills).

## Work with child agents

Use **+ Agent** for independent tasks that can run sequentially. Agents share one model generation slot. A new user message goes ahead of queued background work, and tools can run while another agent generates a reply. For one coordinated task, a parent can reuse up to three children. Children work one at a time in their own copies and report back to the parent.

1. Select the parent, choose **Act** and open **Tools and approvals**. Enable **Delegate tasks**, leave it on **Ask first** and click **Save**.
2. Click **Attach** to add a brief, then ask “Have one child compare the code with the attached brief and another check test coverage. Summarize the gaps.”
3. Check the [assignments and shared filenames](studio.png) before clicking **Approve once**. Children receive document text and supported images sent in this parent chat, including earlier messages. [See attachment limits](studio.md#chat-attachments).
4. Select a numbered shape to inspect its work. Ask the parent to continue with a specific child by number. If there are edits, review them with **To parent...**, then **Merge...** on the parent.

To retire a child, ask the parent to delete it by number. **Delete permanently** always requires your confirmation. [See what gets removed](studio.md#removing-child-agents).

## Shared memory

Say or type **Remember globally that I prefer short spoken answers** to save a preference for all agents. **Remember that this project uses Python 3.11** shares a note with agents working from the same original folder. For a private note, say **Remember for this agent that I prefer detailed reviews**. To save a completed report, ask **Summarize this folder and save it in project memory**.

Open **Memory** to manage local notes. With automatic learning enabled, the selected local model summarizes the goal and outcome of each eligible exchange in one or two sentences. Each agent keeps three recent private recaps per chat. Project memory tracks changes in the sandbox and files merged into the original folder. Deleting a chat also deletes its learned notes. Deleting an agent clears its private notes before the number is reused. Global notes have a 64 KiB storage budget and compress automatically. See [memory settings and retention](studio.md#persistent-memory).
