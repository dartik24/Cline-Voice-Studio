// Stand-in for VS Code and Cline. Only write inside the test's temporary folder.
const fs = require("fs");
const path = require("path");
const assert = require("assert/strict");
assert.equal(process.env.AVATAR_TEST_DIR, process.env.LOCALAPPDATA);
process.chdir(path.resolve(__dirname,"../.."));
const folder = path.join(process.env.LOCALAPPDATA, "sessions", "fake");
const prefix = path.join(folder, "fake");
const messages = [];
const user = text => ({role:"user",content:[{type:"text",text:'<user_input mode="act">'+text+'</user_input>'}]});
const assistant = text => ({role:"assistant",content:[{type:"thinking",thinking:"not public"},{type:"text",text}]});
const persist = () => fs.writeFileSync(prefix+".messages.json",JSON.stringify({messages}));
const api = {
  startNewTask(text) {

    fs.mkdirSync(folder,{recursive:true});
    fs.writeFileSync(prefix+".json", JSON.stringify({source:"vscode",pid:process.pid,
      cwd:process.cwd(),prompt:text,status:"running"}));
    if (text === "Start work" || text === "Queue work") {
      messages.push(user(text));
      persist();
      if (text === "Start work") {
        require("../../.cline/plugins/avatar-steering.js").setup({}, {
          cwd:process.cwd(),session:{sessionId:"fake"},onDispose:()=>{},
          emitEvent(name, payload) {
            assert.equal(name,"steer_message");
            assert.equal(payload.sessionId,"fake");
            messages.push(assistant("Old response"), user(payload.prompt),
                          assistant("Redirected to " + payload.prompt));
            persist();
          }
        });
      }
      return;
    }
    if (text === "Explain the results") {
      messages.push(user(text), {role:"assistant",content:[{type:"text",text:"Intermediate progress."},{
        type:"tool_use",id:"summary",name:"voice-assistant__speak",input:{text:"Short summary."}
      }]}, {role:"user",content:[{type:"tool_result",tool_use_id:"summary",content:"private log"}]},
        assistant("A detailed sentence. ".repeat(80) +
                  "\n```python\nprint('on screen only')\n```\nFinal paragraph."));
      persist();
      return;
    }
    assert.equal(text,"Say hello");
    messages.push(user(text),{role:"assistant",content:[{
      type:"tool_use",id:"fake-1",name:"voice-assistant__speak",input:{text:"Hello!"}
    }]});
    persist();
    setTimeout(() => {
      messages.push({role:"user",content:[{type:"tool_result",tool_use_id:"fake-1",content:"private log"}]},
        assistant("Hello!"));
      persist();
    },800);
  },
  sendMessage(text) {
    if (text === "Queued guidance") {
      messages.push(user(text),assistant("Received queued guidance."));
      persist();
      return;
    }
    assert.equal(text,"What did you say?");
    messages.push(user(text),assistant("I said hello."));
    persist();
  }
};
const vscode = {
  workspace:{workspaceFolders:[{uri:{scheme:"file",fsPath:process.cwd()}}],isTrusted:true},
  extensions:{getExtension:id=>({activate:async()=>api})},
  commands:{executeCommand:async id=>assert.equal(id,"claude-dev.SidebarProvider.focus")}
};
if (["hidden","pending","streaming"].includes(process.env.AVATAR_SEED)) {
  let phase = process.env.AVATAR_SEED === "streaming" ? "streaming" : "awaiting_approval";
  const handles = new Set();
  const live = {sessionId:"fake"};
  api.avatarControls = require("../cline_adapter")({
    sessions:{getActiveSession:()=>live},
    turnStateTracker:{get:()=>({phase,seq:1,anchorTs:10})},
    interactions:{pendingToolApprovalMessage:{toolCallId:"approval",messageTs:10},
                  pendingToolApprovalResolve:()=>{}},
    task:{taskId:"fake",messageStateHandler:{getClineMessages:()=>[
      {type:"ask",ts:10,ask:"command",text:"python hello_world.py"}]},
      handleWebviewAskResponse(type) {
        assert.equal(type,"yesButtonClicked");
        phase = "streaming";
        handles.add({});
      }},
    foregroundCommands:{handles,get isRunning(){return handles.size > 0;}},
    cancelTask() {
      assert.notEqual(phase, "resumable");
      phase = "resumable";
    },
    proceedWhileRunningCommand() {
      handles.clear();
      phase = "completed";
      messages.push(assistant("Continued in the background."));
      persist();
    }
  },vscode.workspace,process.cwd());
}
const bridge = {};
// Inject the test API instead of loading a VS Code host.
const src = fs.readFileSync(path.join(__dirname,"../bridge.js"),"utf8");
new Function("require","module",src)(id=>id==="vscode"?vscode:require(id),bridge);
bridge.exports.activate({extension:{packageJSON:{avatarRoot:process.cwd()}},subscriptions:[]});


// Seed a task before the avatar connects. Only the selected task has a live pipe.
if (process.env.AVATAR_SEED) {
  const timer = setInterval(() => {
    if (!fs.existsSync(path.join(process.env.LOCALAPPDATA, "ClineAvatar", "bridge.json"))) return;
    clearInterval(timer);
    const idle = process.env.AVATAR_SEED === "idle";
    api.startNewTask(process.env.AVATAR_SEED === "without-plugin" ? "Queue work" : "Start work");
    if (process.env.AVATAR_SEED === "pending") {
      const meta = JSON.parse(fs.readFileSync(prefix+".json"));
      fs.writeFileSync(prefix+".json",JSON.stringify({...meta,status:"pending"}));
    }
    if (idle) {
      const meta = JSON.parse(fs.readFileSync(prefix+".json"));
      meta.status = "idle";
      fs.writeFileSync(prefix+".json", JSON.stringify(meta));
      messages.push(assistant("Saved answer."));
      persist();
    }
    const stale = path.join(path.dirname(folder),"stale");
    fs.mkdirSync(stale);
    fs.writeFileSync(path.join(stale,"stale.json"), JSON.stringify({source:"vscode",
      pid:process.pid,cwd:process.cwd(),prompt:"Another task",status:"idle"}));
  }, 5);
}
