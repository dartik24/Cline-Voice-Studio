// Fixed Crossref endpoints and tool-free requests to local inference servers.
import {papers,blockedReason,sensitiveTarget} from "./research.mjs";
export const networkTools=new Set([...papers,"agent_consult","model_compare","model_benchmark","inference_monitor"]);

async function json(url,signal,body,timeout=15000) {
  const response=await fetch(url,{redirect:"error",signal:AbortSignal.any([signal,AbortSignal.timeout(timeout)]),
    headers:{Accept:"application/json","Content-Type":"application/json","User-Agent":"LiminalStudio/1.0"},
    ...(body?{method:"POST",body:JSON.stringify(body)}:{})});
  if (!response.ok) throw Error("Service returned HTTP "+response.status);
  const chunks=[];
  let size=0;
  for await (const chunk of response.body) {
    if ((size+=chunk.length)>5*1024*1024) throw Error("Service response too large");
    chunks.push(chunk);
  }
  return JSON.parse(Buffer.concat(chunks).toString());
}

async function academic(s,name,{doi,query},signal,send) {
  if (sensitiveTarget(doi ?? query)) throw Error(blockedReason);
  const url=new URL("https://api.crossref.org/works");
  if (doi) url.pathname+="/"+encodeURIComponent(doi);
  else {
    url.searchParams.set("query.bibliographic",query);
    url.searchParams.set("rows","8");
  }
  const {message}=await json(url,signal);
  const works=(doi?[message]:message.items).filter(row=>/^10\.\d+\/\S+$/.test(row.DOI)).map(row=>({
    title:String(row.title?.[0]||row.DOI).slice(0,240),
    authors:(row.author||[]).slice(0,5).map(a=>a.family||a.name).join(", ").slice(0,180),
    year:row.published?.["date-parts"]?.[0]?.[0] || row.issued?.["date-parts"]?.[0]?.[0],
    journal:row["container-title"]?.[0],doi:row.DOI,citations:row["is-referenced-by-count"],
    url:"https://doi.org/"+encodeURI(row.DOI)
  }));
  if (doi && works[0]?.doi.toLowerCase()!==doi.toLowerCase()) throw Error("No matching DOI");
  if (name==="research_timeline") works.sort((a,b)=>(a.year||9999)-(b.year||9999));
  signal.throwIfAborted();
  if (works.length) send(s,"sources",{links:works.map(({title,url})=>({title,url}))});
  if (name==="citation_graph")
    return {work:works[0],references:(message.reference||[]).map(r=>r.DOI).filter(Boolean).slice(0,80)};
  if (name==="literature_matrix") {
    const columns=["year","title","authors","journal","citations","doi"];
    return {columns,rows:works.map(row=>columns.map(k=>row[k]))};
  }
  return {source:"Crossref metadata",works};
}

function localURL(s) {
  const url=new URL(s.config.baseUrl);
  if (!s.local || !["localhost","127.0.0.1","[::1]"].includes(url.hostname))
    throw Error("Requires a local model session.");
  return url.origin;
}

async function checkModel(base,model,signal) {
  if (!model || /[:-]cloud$/i.test(model)) throw Error("Select an installed local model.");
  const info=await json(base+"/api/show",signal,{model});
  if (info.remote_host || info.remote_model || !(info.details?.format || info.model_info?.["general.architecture"]))
    throw Error("Cannot confirm a local model.");
}

export async function embed(s,values,signal,acquire) {
  if (s.config.providerId==="openai-compatible") return null;
  try {
    const base=localURL(s), model=process.env.STUDIO_EMBED_MODEL || "embeddinggemma";
    await checkModel(base,model,signal);
    const release=await acquire();
    try {
      return (await json(base+"/api/embed",signal,{model,input:values},30000)).embeddings;
    } finally {release();}
  } catch {
    signal.throwIfAborted();
    return null;
  }
}

export async function onlineTool(s,name,args,signal,send,acquire) {
  if (papers.has(name)) return academic(s,name,args,signal,send);
  const base=localURL(s);
  const compatible=s.config.providerId==="openai-compatible";
  if (name==="inference_monitor") {
    if (compatible) return (await json(base+"/v1/models",signal)).data.map(({id,context_length,max_model_len})=>
      ({name:id,context_length:context_length || max_model_len}));
    const {models}=await json(base+"/api/ps",signal);
    return models.map(({name,size,size_vram,context_length})=>({name,size,size_vram,context_length}));
  }
  const peer=s.peers.find(p=>p.agent===args.agent);
  if (name!=="model_benchmark" && !peer) throw Error("Select an available peer from this turn.");
  const models=name==="agent_consult"?[peer.model]:name==="model_compare"?[s.config.modelId,peer.model]:[s.config.modelId];
  const results=[];
  for (const model of models) {
    if (!compatible) await checkModel(base,model,signal);
    const release=await acquire();
    try {
      const start=performance.now();
      const count=name==="model_benchmark"?80:512;
      const messages=[{role:"user",content:name==="model_benchmark"?"List the first twenty prime numbers in order.":args.question}];
      const result=compatible ?
        await json(base+"/v1/chat/completions",signal,{model,stream:false,messages,max_tokens:count,temperature:0},90000) :
        await json(base+"/api/chat",signal,{model,stream:false,messages,think:false,
          options:{num_ctx:Math.min(s.limit || 8192,8192),num_predict:count,temperature:0}},90000);
      const answer=compatible?result.choices?.[0]?.message?.content:result.message?.content;
      if (!answer) throw Error("No answer returned.");
      results.push({model,answer,elapsed_ms:Math.round(performance.now()-start),
        tokens_per_second:result.eval_duration>0?result.eval_count*1e9/result.eval_duration:null});
    } finally {release();}
  }
  return {independentResponses:results};
}
