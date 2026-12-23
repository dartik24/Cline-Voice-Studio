// Cline's contextWindow drives compaction. Basalt's server enforces its own
// launch limit, so also budget the final serialized request for each agent.
import {AsyncLocalStorage} from "node:async_hooks";

const windows = new AsyncLocalStorage();

export function withBasaltWindow(session,fn,onTrim) {
  if (session.engine!=="basalt") return fn();
  const {config,limit} = session;
  return windows.run({base:config.baseUrl,limit,onTrim},fn);
}

// Basalt exposes its own tokenizer (including vision) on the Messages API.
// Translate the OpenAI tool blocks for counting only. Never change the stored
// transcript or the format of the actual generation request.
function countMessage(message) {
  const {role,content,tool_calls,reasoning_content} = message;
  if (role==="tool") return {role:"user",content:[{type:"tool_result",
    tool_use_id:message.tool_call_id,content}]};
  const parts = [];
  if (reasoning_content) parts.push({type:"thinking",thinking:reasoning_content});
  if (Array.isArray(content)) parts.push(...content);
  else if (content) parts.push({type:"text",text:content});
  for (const call of tool_calls || []) {
    let input = call.function.arguments;
    if (typeof input==="string") {
      try { input = JSON.parse(input || "{}"); } catch { /* Basalt retains malformed calls as text. */ }
    }
    parts.push({type:"tool_use",id:call.id,name:call.function.name,input});
  }
  return {role:role==="developer"?"system":role,content:parts.length ? parts : ""};
}

async function count(fetch,base,body,signal) {
  const tools = body.tools?.map(({function:fn})=>({
    name:fn.name,description:fn.description,input_schema:fn.parameters
  }));
  const request = {model:body.model,messages:body.messages.map(countMessage),tools};
  const effort = body.reasoning_effort || body.reasoning?.effort;
  if (body.enable_thinking===false || body.reasoning?.enabled===false || effort==="none")
    request.thinking = {type:"disabled"};
  else if (effort) request.output_config = {effort};
  if (body.tool_choice==="none") delete request.tools;
  const timeout = AbortSignal.timeout(30000);
  const response = await fetch(base+"/messages/count_tokens",{
    method:"POST",headers:{"Content-Type":"application/json"},redirect:"error",
    body:JSON.stringify(request),signal:signal ? AbortSignal.any([signal,timeout]) : timeout
  });
  if (!response.ok) throw Error("Basalt token count failed (HTTP "+response.status+").");
  const {input_tokens} = await response.json();
  if (!Number.isSafeInteger(input_tokens) || input_tokens<1) throw Error("Invalid Basalt token count.");
  return input_tokens;
}

export async function budgetBasalt(fetch,url,options) {
  const scope = windows.getStore();
  if (!scope || String(url)!==scope.base+"/chat/completions") return options;
  const {limit,base} = scope;
  const body = JSON.parse(options.body);
  const {messages} = body;
  const caps = [body.max_tokens,body.max_completion_tokens].filter(n=>Number.isSafeInteger(n) && n>0);
  // Leave space for Basalt's end markers and differences in template framing.
  const usable = limit-128;
  const reserve = Math.min(1024,...caps);
  let used = await count(fetch,base,body,options.signal);
  if (used+reserve>usable && scope.onTrim) {
    // Drop whole older exchanges first. A single long Act turn may itself
    // exceed the window. Only cut between complete tool rounds in that case.
    const turns = messages.flatMap((m,i)=>m.role==="user"?[i]:[]);
    const latest = turns.at(-1);
    const rounds = messages.flatMap((m,i)=>i>latest && m.role==="assistant" &&
      m.tool_calls?.length && messages[i+1]?.role==="tool" ? [i] : []);
    const cuts = [...turns.slice(1),...rounds.slice(1)];
    let lo=0, hi=cuts.length-1;
    while (lo<=hi) {
      const mid = Math.floor((lo+hi)/2);
      const candidate = messages.filter((m,i)=>i>=cuts[mid] || i===latest ||
        m.role==="system" || m.role==="developer");
      if (candidate[0].role==="system" && typeof candidate[0].content==="string")
        candidate[0] = {...candidate[0],content:candidate[0].content+
          "\nEarlier history is omitted to fit the window. Verify current state before repeating actions."};
      const size = await count(fetch,base,{...body,messages:candidate},options.signal);
      if (size+reserve<=usable || size<used) {
        body.messages = candidate;
        used = size;
      }
      if (size+reserve<=usable) hi=mid-1;
      else lo=mid+1;
    }
  }
  const remaining = usable-used;
  if (remaining<1) throw Error("The current request exceeds Studio's "+limit.toLocaleString("en-US")+
    "-token context. Reduce attachments or tool output, compress the chat, or increase Context.");
  if (body.messages!==messages && !scope.notified) {
    scope.notified = true;
    scope.onTrim();
  }
  const cap = Math.min(remaining,...caps);
  if ("max_completion_tokens" in body) body.max_completion_tokens = cap;
  if ("max_tokens" in body || !("max_completion_tokens" in body)) body.max_tokens = cap;
  return {...options,body:JSON.stringify(body)};
}
