import {createContextCompactionPrepareTurn, createSessionCompactionState,
        projectSessionCompactionState} from "@cline/sdk";

const baseUrl = "http://127.0.0.1:11434";

export async function modelConfig(modelId) {
  // Match the pinned SDK's Ollama default unless the model has a smaller limit
  // or explicitly sets num_ctx in its Modelfile.
  let contextWindow = 32768;
  try {
    const res = await fetch(baseUrl+"/api/show", {method:"POST", signal:AbortSignal.timeout(2000),
      headers:{"Content-Type":"application/json"}, body:JSON.stringify({model:modelId})});
    const info = await res.json();
    const configured = Number(info.parameters?.match(/^num_ctx\s+(\d+)/m)?.[1]);
    const max = Number(info.model_info?.[info.model_info?.["general.architecture"]+".context_length"]);
    if (Number.isSafeInteger(configured) && configured > 0) contextWindow = configured;
    if (Number.isSafeInteger(max) && max > 0) contextWindow = Math.min(max,contextWindow);
  } catch { /* Local metadata may be unavailable. */ }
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
