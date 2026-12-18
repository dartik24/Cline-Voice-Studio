// Embedded by install_controls.py in the pinned 4.1.30 API factory.
// Export only the actions the desktop client can display, never the controller.
module.exports = function createAvatarControls(controller, workspace, root) {
  const crypto = require("node:crypto");
  let previous;
  function inProject() {
    const folders = workspace.workspaceFolders;
    return workspace.isTrusted && folders?.length === 1 && folders[0].uri.scheme === "file" &&
      folders[0].uri.fsPath.toLowerCase() === root.toLowerCase();
  }
  if (!inProject()) return;
  function current() {
    return inProject() ? controller.task?.taskId : undefined;
  }

  function snapshot(id) {
    const task = controller.task;
    const session = controller.sessions.getActiveSession();
    if (session && session.sessionId !== id) return;
    const {phase, seq, anchorTs} = controller.turnStateTracker.get();
    const {pendingToolApprovalMessage: pending, pendingToolApprovalResolve: resolve} = controller.interactions;
    const handles = [...controller.foregroundCommands.handles];
    let buttons, detail = "", command = false, approval;
    const at = ts => task.messageStateHandler.getClineMessages().find(m => m.ts === ts);
    if (phase === "awaiting_approval") {
      if (!session || !pending || !resolve || pending.messageTs !== anchorTs) return;
      const ask = at(anchorTs);
      if (ask?.type !== "ask" || ask.partial || !ask.text) return;
      approval = resolve;
      let label = "Approve";
      detail = ask.text;
      if (ask.ask === "command") label = "Run Command";
      else if (["tool","use_mcp_server","use_subagents"].includes(ask.ask)) {
        const data = JSON.parse(detail);
        if (ask.ask === "tool" && ["editedExistingFile","newFileCreated","fileDeleted"].includes(data.tool))
          label = "Save";
        detail = JSON.stringify(data, null, 2);
      } else return;
      buttons = [label, "Reject", "Cancel"];
    } else if (phase === "streaming" && session) {
      command = controller.foregroundCommands.isRunning;
      if (command !== (handles.length > 0)) return;
      buttons = command ? ["Proceed While Running", "Cancel"] : ["Cancel"];
      if (command) detail = "Continue this task while the current command keeps running.";
    } else if (phase === "resumable") {
      buttons = ["Resume Task"];
    } else if (phase === "error") {
      buttons = [at(anchorTs)?.ask === "mistake_limit_reached" ? "Proceed Anyways" : "Retry"];
    } else return;

    const key = JSON.stringify([id, seq, phase, anchorTs, pending?.toolCallId, buttons, detail]);
    const refs = [task, session, approval, ...handles];
    if (previous?.key !== key || refs.length !== previous.refs.length ||
        refs.some((value, index) => previous.refs[index] !== value)) {
      previous = {key, refs, ticket:crypto.randomUUID(), used:false};
    }
    if (detail.length > 16000) detail = "Large request. Review the full details in Cline before choosing.";
    return {buttons, detail, ticket:previous.ticket};
  }

  async function request({session, action, ticket}) {
    if (!session || current() !== session) return {stale:true};
    const panel = snapshot(session);
    if (!panel) previous = undefined;
    if (!action) return panel && !previous.used ? panel : {};
    // Re-read the exact task, approval and foreground command objects on every click.
    if (!panel || previous.used || ticket !== panel.ticket || !panel.buttons.includes(action))
      return {stale:true};
    previous.used = true;
    if (action === "Proceed While Running") await controller.proceedWhileRunningCommand();
    else if (action === "Cancel") await controller.cancelTask();
    else await controller.task.handleWebviewAskResponse(
      action === "Reject" ? "noButtonClicked" : "yesButtonClicked", "", [], []);
    return {sent:true, performed:action};
  }
  return {current, request};
};
