// No VS Code window or real Cline task. Model the controller in Cline 4.1.30.
const assert = require("node:assert/strict");
const create = require("../cline_adapter");
const workspace = {isTrusted:true, workspaceFolders:[{uri:{scheme:"file",fsPath:process.cwd()}}]};
const calls = [];
let message = {type:"ask",ts:123,ask:"command",text:"python hello_world.py"};
const state = {phase:"awaiting_approval",seq:3,anchorTs:123};
const interactive = {sessionId:"one"};
const controller = {
  sessions:{getActiveSession:()=>interactive},
  task:{taskId:"one",messageStateHandler:{getClineMessages:()=>[message]},
        handleWebviewAskResponse:type=>calls.push(type)},
  turnStateTracker:{get:()=>state},
  interactions:{pendingToolApprovalMessage:{toolCallId:"call-1",messageTs:123},
                pendingToolApprovalResolve:()=>{}},
  foregroundCommands:{handles:new Set(),get isRunning(){return this.handles.size > 0;}},
  proceedWhileRunningCommand:()=>calls.push("detach"),
  cancelTask:()=>calls.push("cancel")
};
function simulatedAPI() {
  if (!process.argv[2]) return create(controller, workspace, process.cwd());
  const mod = {};
  const source = require("node:fs").readFileSync(process.argv[2],"utf8");
  new Function("require","module",source)(id=>id==="vscode"?{workspace}:require(id),mod);
  const api = mod.exports(controller);
  assert.equal(typeof api.startNewTask,"function");
  assert.equal(typeof api.sendMessage,"function");
  assert.equal(typeof api.pressPrimaryButton,"function");
  assert.equal(typeof api.pressSecondaryButton,"function");
  return api.avatarControls;
}
const direct = simulatedAPI();
const poll = () => direct.request({session:"one"});
const click = (panel, action) => direct.request({session:"one", ticket:panel.ticket, action});
async function test() {
  const first = await poll();
  assert.deepEqual(first.buttons,["Run Command","Reject","Cancel"]);
  assert.equal(first.detail,message.text);
  assert.equal((await poll()).ticket,first.ticket);
  assert.ok((await direct.request({session:"another"})).stale);
  message.text = "changed command";
  assert.ok((await click(first,"Run Command")).stale);
  assert.ok((await click(first,"Cancel")).stale);
  const next = await poll();
  assert.ok((await click(next,"Approve")).stale);
  workspace.isTrusted = false;
  assert.ok((await click(next,"Run Command")).stale);
  workspace.isTrusted = true;
  assert.deepEqual(calls,[]);
  assert.ok((await click(await poll(),"Reject")).sent);
  assert.ok((await click(next,"Reject")).stale);
  assert.deepEqual(calls,["noButtonClicked"]);
  state.seq++;
  message = {...message,ask:"tool",text:JSON.stringify({tool:"editedExistingFile",path:"hello_world.py"})};
  assert.ok((await click(await poll(),"Save")).sent);
  state.seq++;
  message = {...message,ask:"use_mcp_server",text:'{"toolName":"speak"}'};
  assert.ok((await click(await poll(),"Approve")).sent);
  controller.interactions.pendingToolApprovalResolve = null;
  assert.equal((await poll()).ticket,undefined);
  state.phase = "streaming";
  const cancel = await poll();
  assert.deepEqual(cancel.buttons,["Cancel"]);
  controller.foregroundCommands.handles.add({});
  const run = await poll();
  assert.deepEqual(run.buttons,["Proceed While Running","Cancel"]);
  assert.ok((await click(cancel,"Cancel")).stale);
  controller.foregroundCommands.handles.clear();
  controller.foregroundCommands.handles.add({});
  assert.ok((await click(run,"Proceed While Running")).stale);
  const live = await poll();
  assert.ok((await click(live,"Proceed While Running")).sent);
  assert.ok((await click(live,"Proceed While Running")).stale);
  controller.foregroundCommands.handles.clear();
  assert.ok((await click(await poll(),"Cancel")).sent);
  state.phase = "error";
  assert.deepEqual((await poll()).buttons,["Retry"]);
  state.phase = "resumable";
  assert.deepEqual((await poll()).buttons,["Resume Task"]);
  state.phase = "completed";
  assert.equal((await poll()).ticket,undefined);
  assert.deepEqual(calls,["noButtonClicked","yesButtonClicked","yesButtonClicked","detach","cancel"]);
  console.log("Simulated hidden-panel controls passed.");
}
test().catch(error=>{console.error(error);process.exitCode=1;});
