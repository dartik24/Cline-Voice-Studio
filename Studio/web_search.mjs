// A local SDK tool for Ollama. Only the approved query goes to the search provider.
import {beginResearch} from "./research.mjs";
const endpoint = "https://html.duckduckgo.com/html/";
const entities = {amp:"&", lt:"<", gt:">", quot:'"', apos:"'", nbsp:" "};

function decode(text) {
  return text.replace(/&(#[0-9]+|#x[\da-f]+|\w+);/gi, (raw, id) => {
    if (id[0] !== "#") return entities[id] ?? raw;
    const n = id[1].toLowerCase() === "x" ? parseInt(id.slice(2), 16) : Number(id.slice(1));
    return n > 0 && n <= 0x10ffff ? String.fromCodePoint(n) : "";
  });
}

export function plain(text, limit, separator="") {
  return decode(text.replace(/<[^<>]*>/g, separator)).replace(/\s+/g, " ").trim().slice(0, limit);
}

function destination(href) {
  try {
    let url = new URL(decode(href), endpoint);
    if (url.hostname === "duckduckgo.com" || url.hostname.endsWith(".duckduckgo.com")) {
      if (url.pathname !== "/l/" || !url.searchParams.has("uddg")) return;
      url = new URL(url.searchParams.get("uddg"));
    }
    if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password && url.href.length <= 2048)
      return url.href;
  } catch { /* Ignore a malformed result. */ }
}

export function searchResults(html) {
  const results = [];
  const seen = new Set();
  let current;
  for (const [, attrs, body] of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a\s*>/gi)) {
    const classes = attrs.match(/\bclass\s*=\s*["']([^"']*)["']/i)?.[1].split(/\s+/) ?? [];
    if (classes.includes("result__a")) {
      if (results.length === 5) break;
      current = undefined;
      const href = attrs.match(/\bhref\s*=\s*["']([^"']*)["']/i)?.[1];
      const url = href && destination(href);
      const title = plain(body, 160);
      if (!url || !title || seen.has(url)) continue;
      seen.add(url);
      current = {title, url, snippet:""};
      results.push(current);
    } else if (current && classes.includes("result__snippet")) {
      current.snippet = plain(body, 420);
    }
  }
  return results;
}

async function search(query, signal) {
  const url = new URL(endpoint);
  url.searchParams.set("q", query);
  const response = await fetch(url, {
    signal, redirect:"error", headers:{Accept:"text/html", "Accept-Language":"en"}
  });
  if (response.status !== 200 || !response.body) throw Error("Search unavailable");
  const decoder = new TextDecoder();
  let html = "", size = 0;
  for await (const bytes of response.body) {
    size += bytes.length;
    if (size > 1024*1024) throw Error("Search response too large");
    html += decoder.decode(bytes, {stream:true});
  }
  const results = searchResults(html + decoder.decode());
  if (!results.length && !/no results found|no-results__message/i.test(html))
    throw Error("Unrecognized result page");
  return results;
}

export function webSearch(session, send) {
  return {
    name:"web_search",
    description:"Search the public web by keyword. Returns up to five titles, URLs and snippets. Use fetch_web_content for full pages.",
    inputSchema:{type:"object", properties:{query:{type:"string", minLength:1, maxLength:400}},
      required:["query"], additionalProperties:false},
    retryable:false,
    async execute({query}, {signal, toolCallId}) {
      if (!session.running || session.cancel || !session.approved.has(toolCallId))
        throw Error("Web search needs approval.");
      if (typeof query !== "string" || !query.trim() || query.length > 400)
        throw Error("Provide a search query between 1 and 400 characters.");
      signal?.throwIfAborted();
      beginResearch(session,toolCallId,query,send);
      const timeout = AbortSignal.timeout(10000);
      const stop = signal ? AbortSignal.any([signal, timeout]) : timeout;
      const turn = session.turn;
      try {
        const results = await search(query.trim(), stop);
        stop.throwIfAborted();
        if (session.cancel || !session.running || session.turn !== turn) throw Error("Cancelled");
        if (results.length) send(session, "sources", {links:results.map(({title,url})=>({title,url}))});
        return {results};
      } catch {
        if (signal?.aborted) throw signal.reason;
        throw Error("Web search unavailable. Tell the user you could not verify the answer online.");
      }
    }
  };
}
