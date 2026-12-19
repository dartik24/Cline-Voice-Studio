# Cline Avatar

This optional client connects to a live Cline task in VS Code. For the standalone app with [chat attachments](../docs/studio.md#chat-attachments), [child agents](../docs/studio.md#delegating-work) and reviewed sandbox merges, follow the [Cline Voice Studio setup](../README.md#install-on-windows) and launch **Start Studio.cmd**. Studio works without the VS Code bridge.

## Install the VS Code bridge

1. Follow the [Windows setup instructions](../README.md#install-on-windows) for Python, Node.js and FFmpeg. Run `.\Setup.cmd` from the repository root. Avatar uses the model configured in the Cline extension.
2. Install Cline in VS Code and make sure `code.cmd` is on PATH.
3. From the repository root, run `.\.venv\Scripts\python.exe -B Avatar\install_bridge.py`. This packages and installs the local bridge for this checkout. It does not install the optional direct controls adapter.
4. Open the repository root as the only folder in a trusted VS Code window. Reload the window if prompted. Use the visible Cline sidebar for panel controls.

## Launch

Double-click **Start Avatar.cmd**. The avatar connects to the live Cline
task in this window and shows the latest exchange without replaying old
audio. If Cline is working, you can interrupt or respond to approvals.
Otherwise your first message continues the conversation.

Keep the same task selected in VS Code. If the live connection is unavailable,
the avatar checks the expanded task heading in the Cline sidebar. If a running
task cannot be identified, show its heading and the avatar will retry. Choose
**+ New task** to start fresh on your next message. This can replace the
selected task in Cline. With no task open, just send your first message.
Closing the avatar does not cancel a task.

## Task controls

**Connected / Direct** means you can close the Cline sidebar. Keep the trusted
VS Code window running with this repository open. After an install, wait for active
work to finish and run **Developer: Reload Window** in VS Code. Restarting
the avatar alone leaves the previous bridge running. Cline supplies the pending request and
the avatar checks the task, request and running command again on each click.
No auto-approval setting is changed.

Click **Approve**, **Run Command**, **Save** or **Reject** to answer a request.
**Proceed While Running** continues work while the command runs. **Cancel Task**
stops the entire task. In Direct mode it remains available while an approval
is pending. **Reject** declines only that request. **Retry**, **Proceed Anyways** and **Resume Task** appear
when available. Review large requests and full diffs in VS Code. Space controls
recording and cannot approve a request.

**Connected / Panel** means the avatar is using Windows UI Automation. Keep
the English Cline sidebar visible with the task heading expanded. This fallback
is used when the direct adapter is unavailable, including after a Cline update.

### Installing or removing direct controls

The local adapter modifies the installed Cline extension's `dist/extension.js`.
It checks the SHA-256 hash of a specific 4.1.30 build and activates only
in this trusted workspace. It embeds a fixed copy of `cline_adapter.js`.
The official extension API does not expose the pending request or the
foreground-command control.

From PowerShell in this folder, run `..\.venv\Scripts\python.exe -B install_controls.py`
to check compatibility without installing. Add `--install` to install the bridge
and adapter, or `--restore` to remove the adapter and verify the original Cline
file against its SHA-256 hash. The bridge still supports the visible panel after
restoring. Wait until the current task finishes, run **Developer: Reload Window**
in VS Code and reopen the avatar after either change. If an update installs a
different build, use the panel fallback.

## Spoken replies

The avatar displays the final Cline message once and reads its full prose
aloud, with no character limit. It skips progress messages, summaries from
the voice tool, internal reasoning and tool logs. Fenced code stays on screen.
During an avatar turn the voice server defers tool requests to avoid duplicate
speech. Standalone voice tool requests still work between turns.

The shared voice server uses the local Piper English voice installed by
`Setup.cmd`. If the model is missing or synthesis fails, the server uses
the default Windows SAPI voice. Speech synthesis works offline.

Both voices play through ffplay at 1.2x and drive the avatar animation.
Press Space to interrupt playback and talk. Fallback speech requires a
Windows desktop voice and pywin32 in the project virtual environment.

## Voice animation

The outline cycles through a circle, triangle and square. While you talk,
the corners react to your microphone. During replies they follow the volume
of ffplay audio. The processes share volume readings and a one-byte flag that
indicates when the avatar is handling speech. Restart the voice-assistant
MCP server in Cline after updating the voice server.

## Talking and interrupting

With the avatar window active, press **Space**, click the shape, or click
the talk button. Speak and pause for about 900 ms to send. Press Space
again or click Cancel before sending to discard the recording. Space types
normally when the message box contains text. Use Enter to send typed messages.

While Cline is working, speak or type a correction the same way. The
workspace plugin in `.cline/plugins/avatar-steering.js` sends it to the active
session for the next model step. An already running command may finish.
If **Queued in Cline** appears, the session doesn't have the plugin available
and Cline will read the message after the current turn. Start a new task to
load the plugin.

The avatar uses the local English `small.en` model and voice
activity detection. The microphone stops after ten seconds without speech
or 90 seconds total. Leave WhisperWriter's separate continuous dictation off.

## Setup and troubleshooting

The installed VS Code extension `local-modelplayground.cline-avatar` uses a
Windows named pipe. It calls Cline's startNewTask and sendMessage. The workspace
plugin uses a separate authenticated pipe per session to deliver steer_message
events. The avatar reads replies from the matching VS Code session under
`~/.cline/data/sessions`. This integration targets Cline 4.1.30.

If the window stays offline, make sure the Cline extension is enabled and
only one avatar is running. Reload the VS Code window. If you move this
project, run `..\.venv\Scripts\python.exe -B install_bridge.py` to rebuild and
reinstall the bridge for its new path. To uninstall the bridge run
`code --uninstall-extension local-modelplayground.cline-avatar`.

Run `.\Test.cmd` from the repository root for the simulated tests.
The optional MCP speech entry point is `voice_server.py` at the root. If configuring
a local MCP server, use the absolute path to `.venv\Scripts\python.exe` as its
command and the absolute path to that script as its argument. The app reads
ordinary replies without requiring an MCP server.
