import {execFile} from "node:child_process";
import {isDeepStrictEqual} from "node:util";
import {fileURLToPath} from "node:url";
import {dirname,resolve,join} from "node:path";
import {readFile,lstat} from "node:fs/promises";
import {extra} from "./tool_schema.mjs";
import {restorePoint,withinWorkspace,validPath} from "./sandbox.mjs";
import {project,indexed} from "./project_tools.mjs";
import {onlineTool,embed,networkTools} from "./tool_network.mjs";
import {papers,beginResearch} from "./research.mjs";

const helper=fileURLToPath(new URL("./toolbox.py",import.meta.url));
const budget = value=>Math.ceil(JSON.stringify(value).length/4);

export function contextStats(s,messages,tools) {
  const estimates = {system:budget(s.config.systemPrompt || ""),toolSchemas:budget(tools)};
  let images=0;
  for (const m of messages) for (const part of m.content) {
    if (part.type==="image") {images++;continue;}
    const key=part.type==="tool-result"?"results":m.role;
    estimates[key]=(estimates[key]||0)+budget(part);
  }
  return {window:s.limit,used:s.measured??null,estimatedTokens:estimates,images,recentOnly:s.recentOnly};
}

function python(s,name,args,signal) {
  return new Promise((resolve,reject)=>{
    const child=execFile(process.env.STUDIO_PYTHON,["-I","-B",helper],{
      cwd:dirname(helper),windowsHide:true,signal,timeout:45000,maxBuffer:512*1024
    },(error,stdout)=>{
      if (error) return reject(Error("Tool process stopped or exceeded its time or output budget."));
      try { resolve(JSON.parse(stdout)); }
      catch {reject(Error("Tool returned invalid results."));}
    });
    child.stdin.on("error",()=>{});
    child.stdin.end(JSON.stringify({root:s.config.cwd,name,args}));
  });
}

async function dispatch(s,name,args,payload,signal,send,acquire) {
  const root=s.config.cwd;
  if (name==="checkpoint" || name==="rollback") return restorePoint(s,name==="rollback",signal);
  if (name==="task_planner") {
    if (args.tasks) s.checklist=args.tasks;
    return {tasks:s.checklist || []};
  }
  if (name==="verify_work") {
    const files=[];
    for (const path of args.files) {
      const file=resolve(root,path);
      const info=await lstat(file).catch(()=>null);
      const exists=Boolean(info?.isFile() && validPath(root,path));
      const found=!args.query ? exists : exists && info.size<=1024*1024 ?
        (await readFile(file,{encoding:"utf8",signal})).includes(args.query) : null;
      files.push({path,exists,found});
    }
    return {files,tasks:s.checklist || [],passed:files.every(f=>f.found===true)};
  }
  if (name==="context_estimator" || name==="context_inspector")
    return {...s.stats,used:s.measured??null,sampleTokens:Math.ceil((args.query?.length || 0)/4),
      remaining:s.measured==null?null:Math.max(0,s.limit-s.measured)};
  if (extra.get(name).kind==="capture") {
    if (!payload?.frames?.length) throw Error("No window shared.");
    if (s.vision) s.frames=[...s.frames,...payload.frames].slice(-3);
    return {shared:payload.frames.length,vision:s.vision,dimensions:payload.dimensions,
      note:s.vision?"Images included in this turn.":"Text-only model. Use compare_screenshots for shared frames."};
  }
  if (name==="memory_search" || (name==="compare_screenshots" && !args.path))
    return payload || {error:"No results shared."};
  if (indexed.has(name)) {
    const result=await project(s,name,args,signal,values=>embed(s,values,signal,acquire));
    if (name!=="local_knowledge_search") return result;
    args={...args,files:result};
  }
  if (networkTools.has(name)) return onlineTool(s,name,args,signal,send,acquire);
  if (name==="git_blame") args={...args,source:s.sourceFolder};
  const result=await python(s,name,args,signal);
  if (result.output && args.output && s.vision && validPath(root,args.output)) {
    const path=join(root,args.output);
    if ((await lstat(path)).size<=2*1024*1024)
      s.frames=[...s.frames,await readFile(path,"base64")].slice(-3);
  }
  return result;
}

export function expandedTools(s,available,send,acquire) {
  return [...extra.values()].filter(tool=>s.extras.has(tool.name)).map(({name,description,inputSchema})=>({
    name,description,inputSchema,retryable:false,
    async execute(input,{signal,toolCallId}) {
      const approval=s.extraAnswers.get(toolCallId);
      s.extraAnswers.delete(toolCallId);
      if (!s.running || s.cancel || !s.approved.has(toolCallId) || approval?.name!==name ||
          !isDeepStrictEqual(input,approval.input) || !available(s,name) ||
          !withinWorkspace(s.config.cwd,name,input)) throw Error("Unavailable or changed tool request.");
      const stop=signal?AbortSignal.any([signal,s.controller.signal]):s.controller.signal;
      stop.throwIfAborted();
      if (papers.has(name)) beginResearch(s,toolCallId,input.doi ?? input.query,send);
      const result=await dispatch(s,name,input,approval.payload,stop,send,acquire);
      stop.throwIfAborted();
      if (!available(s,name)) throw Error("Tool disabled during execution.");
      const json=JSON.stringify(result);
      return json.length<=12000 ? result : {truncated:true,excerpt:json.slice(0,11500)};
    }
  }));
}
