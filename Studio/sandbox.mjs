// A private working copy per conversation. Shell commands still run as the user.
import {copyFile, lstat, mkdir, readdir, realpath, rename, rm, mkdtemp, readFile, writeFile} from "node:fs/promises";
import {lstatSync, realpathSync, createReadStream, constants, mkdirSync, readdirSync} from "node:fs";
import {createHash, randomUUID} from "node:crypto";
import {basename, dirname, isAbsolute, join, relative, resolve, sep} from "node:path";
import {fileURLToPath} from "node:url";
import {execFile} from "node:child_process";
import {promisify} from "node:util";

const skipped = /^(?:\.git|\.hg|\.svn|\.venv.*|venv|node_modules|__pycache__|\.env(?:\..*)?|\.npmrc|\.pypirc|.*\.(?:pem|key|pfx|p12))$/i;

function inside(root, path) {
  const rel = relative(root, path);
  return rel !== ".." && !rel.startsWith(".." + sep) && !isAbsolute(rel);
}

const data = dirname(resolve(process.env.CLINE_DIR));
const root = join(data, "sandboxes");
const records = join(data, "sandbox-state");
const excluded = [root, records, join(data,"memory"), resolve(process.env.CLINE_DIR),
                  fileURLToPath(new URL("../models/piper",import.meta.url))];

async function ensureDirectory(path) {
  await mkdir(path, {recursive:true});
  if ((await lstat(path)).isSymbolicLink() || relative(path, await realpath(path)))
    throw Error("Studio's sandbox directory cannot be a link.");
}

async function fingerprint(file) {
  const hash = createHash("sha256");
  for await (const chunk of createReadStream(file)) hash.update(chunk);
  return hash.digest("hex");
}

async function saveBase(id, source, files) {
  await ensureDirectory(records);
  const pending = join(records, randomUUID()+".tmp");
  try {
    await writeFile(pending, JSON.stringify({source, files:[...files]}), {flag:"wx"});
    await rename(pending, join(records, id+".json"));
  } finally {
    await rm(pending, {force:true});
  }
}

// Hash the actual copy so edits in the source during copying cannot change the baseline.
async function scan(source, target, files, signal, prefix="", child=false) {
  for (const item of await readdir(source, {withFileTypes:true})) {
    signal?.throwIfAborted();
    const key = join(prefix, item.name);
    const from = join(source, item.name), to = target && join(target, item.name);
    if (skipped.test(item.name) || item.name.startsWith(".studio-merge-") || item.isSymbolicLink()) continue;
    if (target && (!relative(data, from) || excluded.some(dir => !(child && dir === root) && inside(dir, from)))) continue;
    if (item.isDirectory()) {
      if (to) await mkdir(to);
      await scan(from, to, files, signal, key, child);
    } else if (item.isFile()) {
      if (to) await copyFile(from, to);
      files.set(key, await fingerprint(to || from));
    }
  }
}

async function sourceFolder(msg) {
  if (msg.parentId) {
    if (!/^[a-f0-9]{32}$/.test(msg.parentId) || msg.parentId === msg.id)
      throw Error("Invalid parent.");
    const parent = join(root,msg.parentId);
    if (!validPath(root,parent) || !(await lstat(parent)).isDirectory())
      throw Error("The parent sandbox is unavailable.");
    return parent;
  }
  if (!isAbsolute(msg.folder)) throw Error("Choose a folder.");
  const source = await realpath(msg.folder);
  if (!basename(source) || !(await lstat(source)).isDirectory() || inside(root, source))
    throw Error("Choose a project folder outside Studio's sandboxes.");
  return source;
}

export async function workspace(msg, signal) {
  const dest = join(root, msg.id);
  await ensureDirectory(root);
  try {
    const info = await lstat(dest);
    if (!info.isDirectory() || info.isSymbolicLink()) throw Error("Invalid sandbox.");
    return await realpath(dest);
  } catch (err) {
    if (err.code !== "ENOENT") throw err;
  }
  if (msg.sandboxed) throw Error("This chat's sandbox is missing. Restore it or start a new session.");
  const source = await sourceFolder(msg);
  const tmp = await mkdtemp(join(root, ".preparing-"+msg.id+"-"));
  try {
    const files = new Map();
    await scan(source, tmp, files, signal, "", Boolean(msg.parentId));
    signal.throwIfAborted();
    await saveBase(msg.id, source, files);
    await rename(tmp, dest);
  } catch (err) {
    await rm(tmp, {recursive:true, force:true});
    throw err;
  }
  return realpath(dest);
}

async function fileHash(dir, key) {
  if (!validPath(dir, key)) throw Error("Unsafe file path: "+key);
  const file = join(dir, key);
  try {
    const info = await lstat(file);
    if (!info.isFile()) throw Error("Expected a regular file: "+key);
    return await fingerprint(file);
  } catch (err) {
    if (err.code === "ENOENT") return null;
    throw err;
  }
}

async function changes(msg) {
  const copy = await workspace({...msg, sandboxed:true});
  const source = await sourceFolder(msg);
  await ensureDirectory(records);
  const record = join(records, msg.id+".json");
  let base;
  try {
    if (!validPath(records, record)) throw Error("Unsafe sandbox record.");
    const saved = JSON.parse(await readFile(record, "utf8"));
    if (relative(source, saved.source)) throw Error("The original project folder has changed.");
    base = new Map(saved.files);
  } catch (err) {
    if (err.code !== "ENOENT") throw err;
    throw Error("This older sandbox has no original file hashes. Use Open sandbox to copy files manually before closing.");
  }
  const current = new Map(), files = [];
  await scan(copy, null, current);
  for (const key of [...new Set([...base.keys(), ...current.keys()])].sort()) {
    const before = base.get(key) ?? null, after = current.get(key) ?? null;
    if (before === after) continue;
    const parts = key.split(/[\\/]/);
    const target = join(source,key);
    if (isAbsolute(key) || parts.some(p => !p || p === ".." || p === "." || skipped.test(p) || /[. ]$|:/.test(p))
        || !inside(source,target) || excluded.some(dir => !(msg.parentId && dir === root) && inside(dir,target))
        || (inside(data,target) && !inside(data,source)))
      throw Error("Cannot merge protected path: "+key);
    let kind = after === null ? "Delete" : before === null ? "Add" : "Update";
    try {
      const original = await fileHash(source,key);
      if (original === after) continue;
      if (original !== before || !validPath(copy,key)) kind = "Conflict";
    } catch { kind = "Conflict"; }
    files.push({path:key, kind, before, after});
  }
  const token = createHash("sha256").update(JSON.stringify([source,files])).digest("hex");
  return {copy,source,files,token,base};
}

export async function review(msg) {
  const {source,files,token} = await changes(msg);
  return {source,token,files:files.map(({path,kind}) => ({path,kind}))};
}

export async function pendingRevisions(msg) {
  const {files} = await changes(msg);
  return Object.fromEntries(files.map(f => [f.path, f.after]));
}

export async function merge(msg) {
  // Recompute the review instead of trusting paths or hashes supplied by the UI.
  const {copy,source,files,token,base} = await changes(msg);
  const wanted = new Set(msg.paths);
  const selected = files.filter(f => f.kind !== "Conflict" && wanted.has(f.path));
  if (token !== msg.token || !selected.length || selected.length !== wanted.size)
    throw Error("Files changed or conflicted. Review the sandbox again.");
  const undo = [];
  try {
    for (const {path:key,before,after} of selected) {
      if (await fileHash(source,key) !== before || await fileHash(copy,key) !== after)
        throw Error("File changed during merge: "+key);
      const target = join(source,key);
      await mkdir(dirname(target), {recursive:true});
      const stage = await mkdtemp(join(dirname(target), ".studio-merge-"));
      const row = {stage,target,after};
      undo.push(row);
      if (after !== null) {
        await copyFile(join(copy,key),join(stage,"new"));
        if (await fingerprint(join(stage,"new")) !== after) throw Error("Sandbox changed: "+key);
      }
      if (before !== null) {
        await rename(target,join(stage,"old"));
        row.saved = true;
        if (await fingerprint(join(stage,"old")) !== before) throw Error("Source changed: "+key);
      }
      if (after !== null) {
        await copyFile(join(stage,"new"),target,constants.COPYFILE_EXCL);
        row.written = true;
        base.set(key,after);
      } else base.delete(key);
    }
    await saveBase(msg.id,source,base);
  } catch (err) {
    const recovery = [];
    for (const row of undo.reverse()) {
      try {
        if (row.written) {
          if (await fingerprint(row.target) !== row.after) throw Error("Concurrent edit");
          await rm(row.target);
        }
        if (row.saved) await copyFile(join(row.stage,"old"),row.target,constants.COPYFILE_EXCL);
        await rm(row.stage,{recursive:true,force:true});
      } catch { recovery.push(row.stage); }
    }
    if (recovery.length) throw Error("Merge stopped. Check recovery files in "+recovery.join(", "));
    throw err;
  }
  for (const {stage} of undo) await rm(stage,{recursive:true,force:true});
  return {count:selected.length, remaining:files.length-selected.length,
          revisions:Object.fromEntries(selected.map(f => [f.path,f.after]))};
}

function validPath(root, raw) {
  if (typeof raw !== "string" || !raw.trim()) return false;
  const path = resolve(root, raw);
  if (!inside(root, path) || relative(root, path).includes(":")) return false;
  // Reject junctions and symlinks, including those created by earlier commands.
  for (let p = path; ; p = dirname(p)) {
    try {
      const info = lstatSync(p);
      if (info.isSymbolicLink() || (info.isFile() && info.nlink > 1) || !inside(root, realpathSync(p))) return false;
    } catch (e) {
      if (e.code !== "ENOENT" || !relative(root, p)) return false;
    }
    if (!relative(root, p)) return true;
  }
}

export function withinWorkspace(root, tool, input) {
  if (tool === "web_search") return true;
  if (tool === "fetch_web_content") {
    try {
      return Array.isArray(input?.requests) && input.requests.length > 0 && input.requests.every(item => {
        const url = new URL(item.url);
        return ["https:", "http:"].includes(url.protocol) && !url.username && !url.password;
      });
    } catch { return false; }
  }
  if (tool === "sandbox_command") {
    const {operation,path} = input || {};
    if (!["list","stat","mkdir","install_wheel"].includes(operation) || typeof path !== "string") return false;
    if (operation === "install_wheel" && !path.endsWith("-none-any.whl")) return false;
    if (path !== "." && path.split(/[\\/]/).some(part =>
      !/^[\p{L}\p{N}_. -]+$/u.test(part) || /[. ]$/.test(part) ||
      /^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(part))) return false;
    return validPath(root,path);
  }
  if (!validPath(root, ".")) return false;
  const paths = [];
  function collect(value) {
    if (!value || typeof value !== "object") return;
    for (const [key, child] of Object.entries(value)) {
      if (/^(?:.*path|cwd|directory|file|folder|working_directory)$/i.test(key)) paths.push(child);
      else if (["paths","files"].includes(key)) {
        for (const part of Array.isArray(child) ? child : [child]) {
          if (typeof part === "string") paths.push(part);
          else collect(part);
        }
      }
      else collect(child);
    }
  }
  if (tool === "read_files" && Array.isArray(input)) collect({files:input});
  else if (tool === "read_files" && typeof input === "string") paths.push(input);
  else collect(input);
  if (tool === "apply_patch") {
    const patch = typeof input === "string" ? input : input?.input;
    if (typeof patch !== "string") return false;
    for (const match of patch.matchAll(/^\s*\*\*\* (?:Add File|Update File|Delete File|Move to):\s*(.+)$/gm))
      paths.push(match[1].trim());
  }
  if (["editor","read_files","apply_patch"].includes(tool) && !paths.length) return false;
  return paths.every(path => validPath(root, path));
}

// No shell or agent-supplied code. Only Studio's fixed wheel reader may start.
export function sandboxCommand(session) {
  return {
    name:"sandbox_command",
    description:"List a directory, inspect a path, create one directory, or install a local pure Python -none-any.whl in vendor without running code or resolving dependencies. Use a relative path or . for the root.",
    inputSchema:{type:"object",properties:{operation:{type:"string",enum:["list","stat","mkdir","install_wheel"]},
      path:{type:"string",minLength:1}},required:["operation","path"],additionalProperties:false},
    retryable:false,
    async execute(input,{toolCallId,signal}) {
      signal?.throwIfAborted();
      const root = session.config.cwd;
      if (!session.running || session.cancel || !session.approved.has(toolCallId)
          || session.disabled.has("sandbox_command") || !withinWorkspace(root,"sandbox_command",input))
        throw Error("Sandbox operation unavailable.");
      const target = resolve(root,input.path);
      switch (input.operation) {
        case "install_wheel": {
          const helper = fileURLToPath(new URL("./local_wheel.py",import.meta.url));
          if (!isAbsolute(process.env.STUDIO_PYTHON || "")) throw Error("Missing Studio interpreter.");
          try {
            await promisify(execFile)(process.env.STUDIO_PYTHON,["-I","-S","-B",helper,root,input.path],
              {cwd:dirname(helper),windowsHide:true,timeout:30000,signal});
          } catch {
            throw Error("Cannot install wheel. Use a local pure Python wheel without native code, links or existing package files.");
          }
          return {installed:input.path,folder:"vendor"};
        }
        case "mkdir":
          mkdirSync(target);
          return {created:input.path};
        case "list":
          return {entries:readdirSync(target).slice(0,500)};
        case "stat": {
          const info = lstatSync(target);
          return {directory:info.isDirectory(),size:info.size};
        }
      }
    }
  };
}
