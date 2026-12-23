// Ollama's final streaming record includes timings that the SDK drops. Observe
// only the active agent's chat response and pass every byte through immediately.
import {AsyncLocalStorage} from "node:async_hooks";
import {budgetBasalt} from "./basalt.mjs";

const current = new AsyncLocalStorage();

export function measureOllama(base) {
  const original = globalThis.fetch;
  globalThis.fetch = async (url, options) => {
    const call = current.getStore()?.call;
    if (/^http:\/\/127\.0\.0\.1:\d+\/v1\/chat\/completions$/.test(String(url))) {
      try {
        options = await budgetBasalt(original,url,{...options,redirect:"error"});
      } catch (error) {
        options?.signal?.throwIfAborted();
        // Report a non-retryable request error. Never retry without the cap.
        return Response.json({error:{message:error.message,type:"invalid_request_error"}},{status:400});
      }
    }
    const response = await original(url,options);
    if (!call || String(url)!==base+"/api/chat" || !response.ok || !response.body) return response;
    const decoder = new TextDecoder();
    let tail = "";
    const stream = response.body.pipeThrough(new TransformStream({
      transform(bytes,controller) {
        controller.enqueue(bytes);
        // Only retain the last NDJSON record, including split network chunks.
        const text = tail + decoder.decode(bytes,{stream:true});
        const last = text.lastIndexOf("\n",text.trimEnd().length-1);
        tail = text.slice(Math.max(last+1,text.length-65536));
      },
      flush() {
        try {
          const record = JSON.parse(tail + decoder.decode());
          if (record.done===true) {
            call.decodeMs = record.eval_duration;
            call.promptMs = record.prompt_eval_duration;
            call.loadMs = record.load_duration;
          }
        } catch { /* Still report SDK counts when the server omits timing. */ }
      }
    }));
    return new Response(stream,{status:response.status,statusText:response.statusText,headers:response.headers});
  };
}

export class Generation {
  totals = {input:0,output:0,calls:0,modelMs:0,decodeMs:0,promptMs:0,loadMs:0};

  run(fn) {
    return current.run(this,fn);
  }

  begin() {
    this.call = {start:performance.now()};
  }

  usage(event) {
    const call = this.call;
    if (!call) return;
    this.call = null;
    const total = this.totals;
    total.calls++;
    total.input += event.inputTokens || 0;
    total.output += event.outputTokens || 0;
    total.modelMs += performance.now()-call.start;
    for (const key of ["decodeMs","promptMs","loadMs"]) {
      const ns = call[key];
      if (!Number.isFinite(ns) || ns<0 || (key==="decodeMs" && ns===0)) delete total[key];
      else if (key in total) total[key] += ns/1e6;
    }
    return {...total};
  }
}
