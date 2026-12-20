// A private working copy per conversation. Shell commands still run as the user.
import {copyFile, lstat, mkdir, readdir, realpath, rename, rm, mkdtemp, readFile, writeFile} from "node:fs/promises";
import {lstatSync, realpathSync, createReadStream, constants, mkdirSync, readdirSync} from "node:fs";
import {createHash, randomUUID} from "node:crypto";
import {basename, dirname, isAbsolute, join, relative, resolve, sep} from "node:path";
import {fileURLToPath} from "node:url";
import {execFile} from "node:child_process";
import {promisify} from "node:util";
import {z} from "zod";
import ignore from "ignore";
import {extra} from "./tool_schema.mjs";
import {publicUrl} from "./public_web.mjs";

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

// Bounded, process-local review cache. Merge and rollback always hash fresh bytes.
const hashes = new Map();
async function reviewHash(path) {
  const s = await lstat(path,{bigint:true});
  if (!s.isFile()) throw Error("File changed while scanning: "+basename(path));
  // Identity survives the staging directory rename. Include change time so a
  // replacement or a restored modification time doesn't normally hit the cache.
  const key = [s.dev,s.ino || path,s.birthtimeNs,s.size,s.mtimeNs,s.ctimeNs].join(":");
  let hash = hashes.get(key);
  if (!hash) hash = await fingerprint(path);
  hashes.delete(key);
  hashes.set(key,hash);
  if (hashes.size>50000) hashes.delete(hashes.keys().next().value);
  return hash;
}

const generated = /^(?:dist|build|target|\.git-worktrees|\.worktrees|\.git-cache|\.gradle|\.next|\.pytest_cache|\.mypy_cache|\.ruff_cache)$/i;
function ignored(key,dir,rules) {
  for (const {prefix,matcher} of rules) {
    const name = key.slice(prefix.length).split(sep).join("/")+(dir?"/":"");
    const result = matcher.test(name);
    if (result.ignored || result.unignored) return result.ignored;
  }
  return false;
}

async function scan(source,target,state,prefix="",rules=[],excludedParent=false) {
  const {signal,files,child,tracked} = state;
  const entries = await readdir(source,{withFileTypes:true});
  const config = entries.find(e=>e.name===".gitignore" && e.isFile());
  // Checkpoints need a consistent file set even when the agent edits .gitignore.
  if (config && !state.checkpoint) {
    const path = join(source,config.name);
    const info = await lstat(path);
    if (!info.isFile() || info.nlink>1 || info.size>1024*1024)
      throw Error("Expected a regular .gitignore up to 1 MiB in "+source);
    const matcher = ignore().add(await readFile(path,"utf8"));
    rules = [{prefix:prefix ? prefix+sep : "",matcher},...rules];
  }
  for (const item of entries) {
    signal?.throwIfAborted();
    const key = join(prefix, item.name);
    const from = join(source, item.name), to = target && join(target, item.name);
    if (skipped.test(item.name) || item.name.startsWith(".studio-merge-") || item.isSymbolicLink()) continue;
    if (target && (!relative(data, from) || excluded.some(dir => !(child && dir === root) && inside(dir, from)))) continue;
    const omit = excludedParent || (item.isDirectory() && generated.test(item.name))
      || ignored(key,item.isDirectory(),rules);
    // A new ignore rule must never turn an existing baseline file into a deletion.
    if (omit && !tracked?.has(key)) continue;
    if (item.isDirectory()) {
      if (to) await mkdir(to);
      await scan(from,to,state,key,rules,omit);
    } else if (item.isFile()) {
      if (to) {
        const info = await lstat(from);
        if (!info.isFile()) throw Error("File changed while copying: "+key);
        if (state.bytes+info.size>state.limit || files.size>=50000)
          throw Error("Sandbox exceeds "+state.mb+" MiB or 50,000 files. Exclude large folders in .gitignore, select a smaller folder or adjust STUDIO_SANDBOX_MAX_MB.");
        await copyFile(from,to);
        state.bytes += (await lstat(to)).size;
        if (state.bytes>state.limit) throw Error("Sandbox grew beyond "+state.mb+" MiB. Review .gitignore and try again.");
      }
      files.set(key,await reviewHash(to || from));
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
    const mb = Number(process.env.STUDIO_SANDBOX_MAX_MB || 512);
    if (!Number.isSafeInteger(mb) || mb<1 || !Number.isSafeInteger(mb*1024*1024))
      throw Error("STUDIO_SANDBOX_MAX_MB must be a positive whole number of MiB.");
    await scan(source,tmp,{files,signal,child:Boolean(msg.parentId),bytes:0,mb,limit:mb*1024*1024});
    signal.throwIfAborted();
    await saveBase(msg.id, source, files);
    await rename(tmp, dest);
  } catch (err) {
    await rm(tmp, {recursive:true, force:true});
    throw err;
  }
  return realpath(dest);
}

async function fileHash(dir, key, cached=false) {
  if (!validPath(dir, key)) throw Error("Unsafe file path: "+key);
  const file = join(dir, key);
  try {
    const info = await lstat(file);
    if (!info.isFile()) throw Error("Expected a regular file: "+key);
    return cached ? await reviewHash(file) : await fingerprint(file);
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
  const tracked = new Set(base.keys());
  for (const key of base.keys()) {
    for (let dir=dirname(key); dir!=="." && !tracked.has(dir); dir=dirname(dir)) {
      if (isAbsolute(dir)) throw Error("Invalid baseline path.");
      tracked.add(dir);
    }
  }
  await scan(copy,null,{files:current,tracked});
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
      const original = await fileHash(source,key,true);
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
  await applyFiles(copy,source,selected,base,()=>saveBase(msg.id,source,base));
  return {count:selected.length, remaining:files.length-selected.length,
          revisions:Object.fromEntries(selected.map(f => [f.path,f.after]))};
}

// Reuse merge's staged undo inside this working copy without touching the original.
export async function restorePoint(s,restore,signal) {
  const cwd = s.config.cwd;
  if (s.savingPoint || !validPath(root,cwd) || relative(root,cwd)!==s.id)
    throw Error("Sandbox busy or unavailable.");
  s.savingPoint = true;
  try {
    await ensureDirectory(records);
    const dir = join(records,s.id);
    await ensureDirectory(dir);
    const files = new Map();
    if (!restore) {
      const tmp = await mkdtemp(join(dir,"point-"));
      try {
        await scan(cwd,tmp,{files,checkpoint:true,child:true,signal,bytes:0,mb:128,limit:128*1024*1024});
        signal.throwIfAborted();
      } catch (e) {
        await rm(tmp,{recursive:true,force:true});
        throw e;
      }
      const previous = s.point;
      s.point = {tmp,files};
      if (previous && validPath(dir,previous.tmp)) await rm(previous.tmp,{recursive:true,force:true});
      return {checkpoint:files.size};
    }
    if (!s.point || !validPath(dir,s.point.tmp)) throw Error("Create a checkpoint in this session first.");
    const tracked = new Set(s.point.files.keys());
    for (const key of s.point.files.keys())
      for (let p=dirname(key);p!==".";p=dirname(p)) tracked.add(p);
    await scan(cwd,null,{signal,files,tracked,checkpoint:true});
    const selected = [];
    for (const key of new Set([...files.keys(),...s.point.files.keys()])) {
      const before = files.get(key) ?? null, after = s.point.files.get(key) ?? null;
      if (before!==after) selected.push({path:key,before,after});
    }
    signal.throwIfAborted();
    await applyFiles(s.point.tmp,cwd,selected,new Map(),()=>signal.throwIfAborted());
    return {restored:selected.length};
  } finally { s.savingPoint=false; }
}

async function applyFiles(copy,source,selected,base,commit) {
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
    await commit();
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
}

export function validPath(root, raw) {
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

// Review new SDK fields explicitly. Never infer which fields carry paths by name.
const text = z.string().min(1);
const line = z.int().positive().nullish();
const position = z.int().min(1).max(1048576).optional();
const document = {path:text.max(1024),offset:z.int().nonnegative().optional()};
const file = z.union([text,...["path","file_path","filePath"].map(key=>
  z.strictObject({[key]:text,start_line:line,end_line:line}))]);
const files = z.union([file,z.array(file).min(1)]);
const schemas = {
  load_skill:z.strictObject({name:z.string().max(64).regex(/^[a-z0-9]+(?:-[a-z0-9]+)*$/)}),
  read_files:z.union([files,z.strictObject({files})]),
  search_codebase:z.strictObject({queries:z.array(text).min(1)}),
  editor:z.strictObject({path:text,new_text:z.string(),old_text:z.string().nullish(),insert_line:z.int().nullish()}),
  apply_patch:z.union([text,z.strictObject({input:text})]),
  run_commands:z.strictObject({commands:z.array(text.regex(/\S/)).min(1)}),
  sandbox_command:z.strictObject({operation:z.enum(["list","stat","mkdir","install_wheel"]),path:text}),
  read_pdf:z.strictObject({...document,start_page:position,end_page:position}),
  read_document:z.strictObject({...document,start:position,end:position}),
  read_spreadsheet:z.strictObject({...document,sheet:z.string().max(128).optional(),
    start_row:position,end_row:position,start_column:position}),
  delegate_tasks:z.strictObject({tasks:z.array(text.max(4000)).min(1).max(3),
    agent_numbers:z.array(z.int().nonnegative()).min(1).max(3).optional()}),
  delete_children:z.strictObject({agent_numbers:z.array(z.int().positive()).min(1)}),
  web_search:z.strictObject({query:text.max(400)}),
  fetch_web_content:z.strictObject({requests:z.array(z.strictObject({url:text,prompt:text.min(2)})).min(1)})
};

export function withinWorkspace(root, tool, input) {
  if (extra.has(tool)) {
    if (!extra.get(tool).schema.safeParse(input).success || !validPath(root,".")) return false;
    if (tool==="compare_screenshots" && Boolean(input.path)!==Boolean(input.other)) return false;
    if (input.output && !/\.png$/i.test(input.output)) return false;
    const paths = [input.path,input.other,input.output,...(input.files || [])].filter(Boolean);
    return paths.every(p=>!isAbsolute(p) && !/[:\x00-\x1f]/.test(p) &&
      (p==="." || p.split(/[\\/]/).every(part=>part && !/[. ]$/.test(part) && !skipped.test(part) &&
        !/^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(part))) && validPath(root,p));
  }
  if (!Object.hasOwn(schemas,tool) || !schemas[tool].safeParse(input).success) return false;
  if (tool === "web_search") return true;
  if (tool === "fetch_web_content") return input.requests.every(item=>publicUrl(item.url));
  if (!validPath(root,".")) return false;
  if (tool === "read_files") {
    const requests = input.files ?? input;
    return (Array.isArray(requests) ? requests : [requests]).every(item=>
      validPath(root,typeof item === "string" ? item : item.path ?? item.file_path ?? item.filePath));
  }
  if (tool === "apply_patch") {
    const patch = typeof input === "string" ? input : input.input;
    const targets = [...patch.matchAll(/^[ \t]*\*\*\* (?:Add File|Update File|Delete File|Move to):([^\r\n]*)/gm)];
    return targets.length > 0 && targets.every(match=>validPath(root,match[1].trim()));
  }
  if (tool === "sandbox_command") {
    const {operation,path} = input;
    if (operation === "install_wheel" && !path.endsWith("-none-any.whl")) return false;
    if (path !== "." && path.split(/[\\/]/).some(part =>
      !/^[\p{L}\p{N}_. -]+$/u.test(part) || /[. ]$/.test(part) ||
      /^(?:con|prn|aux|nul|com\d|lpt\d)(?:\.|$)/i.test(part))) return false;
  }
  return !Object.hasOwn(input,"path") || validPath(root,input.path);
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
