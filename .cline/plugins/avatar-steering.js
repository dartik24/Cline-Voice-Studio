// One endpoint per Cline session. Events enter Cline's own pending-input queue.
const crypto = require("node:crypto");
const fs = require("node:fs");
const net = require("node:net");
const path = require("node:path");

module.exports = {
  name: "avatar-steering",
  manifest: {capabilities: ["hooks"]},
  setup(_api, ctx) {
    const sessionId = ctx.session?.sessionId;
    if (!sessionId || !ctx.emitEvent || !ctx.onDispose || !process.env.LOCALAPPDATA) return;
    let bridge;
    try {
      const file = path.join(process.env.LOCALAPPDATA, "ClineAvatar", "bridge.json");
      bridge = JSON.parse(fs.readFileSync(file, "utf8"));
    } catch { return; }
    if (!ctx.cwd || path.resolve(ctx.cwd).toLowerCase() !== bridge.root.toLowerCase()) return;
    const derive = purpose => crypto.createHmac("sha256", bridge.token)
      .update(purpose + ":" + sessionId).digest("hex");
    const server = net.createServer(socket => {
      socket.setTimeout(2000, () => socket.destroy());
      socket.on("error", () => socket.destroy());
      socket.setEncoding("utf8");
      let buffer = "";
      socket.on("data", chunk => {
        buffer += chunk;
        if (buffer.length > 65536) return socket.destroy();
        if (!buffer.includes("\n")) return;
        socket.pause();
        try {
          const {key, prompt} = JSON.parse(buffer);
          if (key !== derive("auth") || typeof prompt !== "string" ||
              !prompt.trim() || prompt.length > 8000) return socket.destroy();
          ctx.emitEvent("steer_message", {sessionId, prompt});
          socket.end("ok\n");
        } catch { socket.destroy(); }
      });
    });
    server.on("error", () => server.close());
    server.listen("\\\\.\\pipe\\avatar-" + derive("pipe"));
    server.unref();
    ctx.onDispose(() => server.close());
  }
};
