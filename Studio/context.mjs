import {createContextCompactionPrepareTurn, createSessionCompactionState,
        projectSessionCompactionState} from "@cline/sdk";

const baseUrl = "http://127.0.0.1:11434";

function automaticWindow(modelId, info, vram) {
  const configured = Number(info.parameters?.match(/^num_ctx\s+(\d+)/m)?.[1]);
  if (Number.isSafeInteger(configured) && configured > 0) return configured;
  // Approximate budgets for local quantized models, not a VRAM fit guarantee.
  const billions = Number(info.model_info?.["general.parameter_count"]) / 1e9;
  const gemma = /^(?:.*\/)?gemma4:12b(?:$|[-_])/i.test(modelId);
  if (vram > 0 && vram < 7500) return 8192;
  if ((vram > 0 && vram < 12000) || billions > (vram ? vram/1024 : 16)) return 16384;
  if (gemma || (vram >= 15000 && billions <= 12)) return 65536;
  return 32768;
}

export async function modelConfig(modelId, {context, vram, parentId}={}) {
  let info = {};
  try {
    const res = await fetch(baseUrl+"/api/show", {method:"POST", signal:AbortSignal.timeout(2000),
      headers:{"Content-Type":"application/json"}, body:JSON.stringify({model:modelId})});
    if (res.ok) info = await res.json() || {};
  } catch { /* Local metadata may be unavailable. */ }
  const max = Number(info.model_info?.[info.model_info?.["general.architecture"]+".context_length"]);
  let contextWindow = [8192,16384,32768,65536,131072].includes(context)
    ? context : automaticWindow(modelId,info,vram);
  if (Number.isSafeInteger(max) && max > 0) contextWindow = Math.min(max,contextWindow);
  if (parentId) contextWindow = Math.min(contextWindow,16384);
  const knownModels = {[modelId]:{contextWindow}};
  const provider = {providerId:"ollama", modelId, baseUrl, knownModels};
  return {...provider, compaction:{enabled:true, strategy:"agentic",
    preserveRecentTokens:Math.floor(contextWindow/5), summarizer:{...provider, maxOutputTokens:2048}}};
}

export async function compact(host, s) {
  const source = await host.readSessionMessages(s.id);
  if (!source?.length) throw Error("There is no saved context to compress.");
  const prior = await host.readSessionCompactionState(s.id);
  const messages = prior ? projectSessionCompactionState(prior, source) : source;
  if (!messages) throw Error("Saved context changed. Reopen this chat before compressing.");
  const {config, controller} = s;
  const prepare = createContextCompactionPrepareTurn(config, {
    mode:"manual", manualTargetRatio:0.5, compaction:{preserveRecentTokens:0}
  });
  let metrics;
  const result = await prepare({
    agentId:s.id, conversationId:s.id, parentAgentId:null, iteration:0,
    messages, apiMessages:messages, systemPrompt:config.systemPrompt, tools:[],
    abortSignal:controller.signal,
    model:{id:config.modelId, provider:"ollama", info:config.knownModels[config.modelId]},
    emitStatusNotice:(_, metadata) => { if (metadata.phase === "completed") metrics = metadata; }
  });
  controller.signal.throwIfAborted();
  if (!result?.messages?.length || !metrics || metrics.tokensAfter >= metrics.tokensBefore)
    return {changed:false};
  const state = createSessionCompactionState({conversationId:s.id, sourceMessages:source,
                                             compactedMessages:result.messages});
  const saved = await host.updateSessionCompactionState(s.id, state);
  if (!saved.updated) throw Error("Cline could not save compressed context.");
  return {changed:true, before:metrics.tokensBefore, used:metrics.tokensAfter, limit:s.limit};
}
