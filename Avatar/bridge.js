// One authenticated local avatar. No webview or HTTP listener.
const vscode = require("vscode");
const net = require("node:net");
const fs = require("node:fs");
const path = require("node:path");
const crypto = require("node:crypto");

async function activate(context) {
  const root = context.extension.packageJSON.avatarRoot;
  function inProject() {
    const folders = vscode.workspace.workspaceFolders || [];
    return vscode.workspace.isTrusted && folders.length === 1 &&
      folders[0].uri.scheme === "file" &&
      path.resolve(folders[0].uri.fsPath).toLowerCase() === root.toLowerCase();
  }
  if (!inProject()) return;
  const cline = vscode.extensions.getExtension("saoudrizwan.claude-dev");
  if (!cline) return;
  const api = await cline.activate();
  if (!api || !api.startNewTask || !api.sendMessage) return;

  const name = "cline-avatar-" + crypto.randomUUID();
  const token = crypto.randomBytes(32).toString("hex");
  const directory = path.join(process.env.LOCALAPPDATA, "ClineAvatar");
  const target = path.join(directory, "bridge.json");
  fs.mkdirSync(directory, {recursive:true});
  let owner;
  const server = net.createServer(socket => {
    let buffer = "";
    let busy = false;
    const reply = data => socket.write(JSON.stringify(data) + "\n");
    socket.setEncoding("utf8");
    socket.on("error", () => socket.destroy());
    socket.on("close", () => { if (owner === socket) owner = undefined; });
    socket.on("data", chunk => {
      buffer += chunk;
      if (buffer.length > 65536) return socket.destroy();
      while (buffer.includes("\n")) {
        const end = buffer.indexOf("\n");
        let msg;
        try { msg = JSON.parse(buffer.slice(0,end)); }
        catch { return socket.destroy(); }
        buffer = buffer.slice(end+1);
        if (!msg || !inProject()) return socket.destroy();
        if (owner !== socket) {
          if (msg.token !== token || msg.action !== "hello") return socket.destroy();
          if (owner && !owner.destroyed) {
            reply({error:"Another avatar window is already connected."});
            return socket.end();
          }
          owner = socket;
          reply({ready:true, pid:process.pid, direct:!!api.avatarControls,
                 currentTask:api.avatarControls?.current()});
          continue;
        }
        if (msg.action === "controls") {
          const request = msg.request;
          if (!api.avatarControls || !request || !Number.isSafeInteger(request.turn))
            return socket.destroy();
          const respond = result => reply({controls:{...result, turn:request.turn}});
          if (busy && request.action) {
            respond({stale:true});
            continue;
          }
          api.avatarControls.request(request).then(respond, () => respond({unavailable:true}));
          continue;
        }
        if (busy || !["start","follow"].includes(msg.action) ||
            typeof msg.text !== "string" || !msg.text.trim() || msg.text.length > 8000) {
          reply({error:"Invalid or overlapping Cline request."});
          continue;
        }
        busy = true;
        (async () => {
          if (msg.action === "start") {
            if (!api.avatarControls) await vscode.commands.executeCommand("claude-dev.SidebarProvider.focus");
            await api.startNewTask(msg.text);
          } else {
            if (api.avatarControls && api.avatarControls.current() !== msg.session)
              throw Error("Cline switched tasks. Reopen the avatar to reconnect.");
            await api.sendMessage(msg.text);
          }
          reply({sent:true});
        })().catch(e => reply({error:e.message || "Cline request failed."}))
            .finally(() => {busy = false;});
      }
    });
  });
  server.on("error", e => console.error("Cline Avatar",e));
  server.listen("\\\\.\\pipe\\" + name, () => {
    const tmp = target + "." + process.pid;
    fs.writeFileSync(tmp, JSON.stringify({name,token,root,pid:process.pid}));
    fs.renameSync(tmp,target);
  });
  context.subscriptions.push({dispose() {
    owner?.destroy();
    server.close();
    try {
      if (JSON.parse(fs.readFileSync(target,"utf8")).name === name) fs.unlinkSync(target);
    } catch {}
  }});
}
module.exports = {activate};
