// Test-only fetch implementation. Never sends data to Ollama or the internet.
const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
let searches = 0;
globalThis.fetch = async (url, options) => {
  const target = new URL(url);
  if (target.origin === "https://html.duckduckgo.com" && target.pathname === "/html/") {
    searches++;
    const q = target.searchParams.get("q");
    if (q === "offline test") throw new Error("simulated offline");
    if (q !== "tides & moons") throw new Error("Incorrect search query");
    return new Response('<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2Ftides">Moon &amp; tide</a>' +
      '<a class="result__snippet">A <b>lunar</b> example.</a>' +
      '<a class="result__a" href="https://example.org/tides">Duplicate</a>' +
      '<a class="result__a" href="javascript:alert(1)">Invalid</a>');
  }
  if (String(url) !== "http://127.0.0.1:11434/api/chat") throw Error("Unexpected request "+url);
  const body=JSON.parse(options.body);
  const history=body.messages;
  const last=history.at(-1);
  const prompt=typeof last.content==="string" ? last.content : JSON.stringify(last.content);
  const model=body.model;
  const message={role:"assistant",content:"Simulated final for "+model};
  if (last.role==="user" && prompt.startsWith("search test ")) {
    const tool = body.tools?.find(t=>t.function.name==="web_search");
    if (!tool) throw Error("Missing web_search tool: "+body.tools?.map(t=>t.function.name));
    if (!history[0].content.includes("spoken") || !history[0].content.includes("web_search"))
      throw Error("Missing voice and search instructions");
    message.content="";
    message.tool_calls=[{function:{name:"web_search", arguments:{query:prompt.slice(12)}}}];
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).startsWith("search test "))) {
    const found = prompt.includes("lunar example") && prompt.includes("https://example.org/tides");
    message.content="Search calls "+searches+". "+(found ? "Found results." : "No results.");
  } else if (last.role==="user" && prompt.includes("request a read")) {
    message.content="";
    message.tool_calls=[{function:{name:"read_files",arguments:{files:[{path:"example.txt"}]}}}];
  } else if (prompt.includes("prior context")) {
    message.content=history.some(m=>m.role==="assistant" && m.content?.includes("Simulated final"))?"Context found":"Context missing";
  } else if (prompt.includes("slow reply")) {
    await sleep(1200);
  }
  const chunk={model,created_at:new Date().toISOString(),message,done:true,done_reason:"stop",eval_count:6,prompt_eval_count:5};
  return new Response(JSON.stringify(chunk)+"\n",{headers:{"Content-Type":"application/x-ndjson"}});
};
