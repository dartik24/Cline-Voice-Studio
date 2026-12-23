// Test-only fetch implementation. Never sends data to Ollama or the internet.
import dns from "node:dns/promises";
import http from "node:http";
import https from "node:https";
import {Readable} from "node:stream";
import {EventEmitter} from "node:events";

dns.lookup = async host => {
  if (host==="private.test") return [{address:"10.0.0.1",family:4}];
  if (host==="mixed.test") return [{address:"8.8.8.8",family:4},{address:"::1",family:6}];
  if (host==="public.test") return [{address:"8.8.8.8",family:4}];
  throw Error("Unexpected DNS lookup in test");
};
http.get = https.get = (url,options,receive) => {
  const request = new EventEmitter();
  options.lookup(url.hostname,{},(err,address,family)=>{
    if (err) return request.emit("error",err);
    if (address!=="8.8.8.8" || family!==4 || options.agent!==false)
      return request.emit("error",Error("Address was not pinned"));
    receive(response);
  });
  const response = Readable.from([Buffer.from("<script>hidden script</script><p>public</p><p>page marker</p>")]);
  response.statusCode = url.pathname==="/" ? 200 : 302;
  response.headers = {"content-type":"text/html",location:{
    "/private":"http://private.test/", "/mixed":"https://mixed.test/",
    "/loopback":"http://127.0.0.1/", "/loop":"/loop", "/redirect":"/",
    "/sensitive":"/?password=private-sample"
  }[url.pathname]};
  return request;
};

const sleep = ms => new Promise(resolve => setTimeout(resolve,ms));
let searches = 0;
globalThis.fetch = async (url, options) => {
  const target = new URL(url);
  if (target.pathname==="/v1/messages/count_tokens" && target.hostname==="127.0.0.1") {
    const {messages}=JSON.parse(options.body);
    const text=JSON.stringify(messages);
    const input_tokens=text.includes("oversized attachment") ? 107636 :
      text.includes("window probe") ? (text.includes("older turn")?107636:60000) : 63;
    return Response.json({input_tokens});
  }
  if (target.pathname==="/v1/chat/completions" && target.hostname==="127.0.0.1") {
    const body=JSON.parse(options.body);
    const {model,messages}=body;
    const text=JSON.stringify(messages.at(-1).content);
    if (!body.stream) return Response.json({choices:[{message:{role:"assistant",content:'{"summary":"Local summary."}'}}]});
    const edit=text.includes("compatible edit") && messages.at(-1).role==="user";
    const probe=text.includes("window probe") || text.includes("oversized attachment");
    const cap=body.max_completion_tokens ?? body.max_tokens;
    const label=probe ? JSON.stringify({older:JSON.stringify(messages).includes("older turn"),cap}) : null;
    const prior=messages.some(m=>m.role==="assistant" && JSON.stringify(m.content).includes("Simulated final"));
    const delta=edit ? {tool_calls:[{index:0,type:"function",id:"tool-1",function:{name:"editor",
      arguments:JSON.stringify({path:"probe.txt",old_text:"",new_text:"private"})}}]} :
      {content:label || target.port+" "+(prior?"history":"fresh")};
    const chunks=[{delta:{role:"assistant",...delta},finish_reason:null},
      {delta:{},finish_reason:edit?"tool_calls":"stop"}].map(choice=>({id:"r",object:"chat.completion.chunk",
        created:1,model,choices:[{index:0,...choice}]}));
    chunks.push({choices:[],usage:{prompt_tokens:63,completion_tokens:8,total_tokens:71}});
    return new Response(chunks.map(row=>"data: "+JSON.stringify(row)+"\n\n").join("")+"data: [DONE]\n\n",
      {headers:{"Content-Type":"text/event-stream"}});
  }
  if (target.href === "http://localhost:11500/api/ps") {
    return Response.json({models:[{name:"resident",context_length:32768,size:9*2**30,size_vram:9*2**30}]});
  }
  if (target.href === "http://localhost:11500/api/show") {
    const {model} = JSON.parse(options.body);
    if (model==="vision-test") return Response.json({capabilities:["completion","vision","tools"]});
    if (["gemma4:12b","limited","large","resident"].includes(model))
      return Response.json({model_info:{"general.architecture":"mock",
        "mock.context_length":model === "limited" ? 12288 : 262144,
        "general.parameter_count":model === "large" ? 35e9 : 12e9}});
    return Response.json({details:{format:"gguf"},parameters:model==="small-test" ? "num_ctx 8192" : "num_ctx 32768"});
  }
  if (target.origin === "https://api.crossref.org" && target.pathname.startsWith("/works")) {
    const paper = {title:["Example study"],DOI:"10.1234/example"};
    return Response.json({message:target.search?{items:[paper]}:paper});
  }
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
  if (String(url) !== "http://localhost:11500/api/chat") throw Error("Unexpected request "+url);
  const body=JSON.parse(options.body);
  if (body.stream===false && body.model==="small-test" && !body.format) {
    if (body.tools || body.messages.length!==1 || body.messages[0].content!=="review idea")
      throw Error("Unexpected context in consultation");
    return Response.json({message:{content:"independent recommendation"}});
  }
  if (body.stream===false && body.format) {
    const exchange = JSON.parse(body.messages.at(-1).content);
    if (exchange.request==="measure memory") {
      console.log('STUDIO {"type":"memory_started"}');
      await sleep(350);
    }
    if (body.tools || body.messages.length!==2 || !exchange.request || !exchange.answer)
      throw Error("Summary requires only the cleaned exchange and no tools");
    const summary = exchange.request.includes("violet panel") && exchange.answer.includes("five documents")
      ? "Recent file access was clarified. The violet panel lists five previously opened documents."
      : "The agent addressed the assigned task and reported the outcome.";
    return Response.json({message:{role:"assistant",content:JSON.stringify({summary})},done:true});
  }
  const history=body.messages;
  const last=history.at(-1);
  // Simulated commands match only the current instruction, never recalled examples.
  const content=typeof last.content==="string" ? last.content : JSON.stringify(last.content);
  const prompt=last.role==="user" ? content.split("Current user request:").at(-1).trim() : content;
  const model=body.model;
  if (model==="text-test" && history.some(m=>m.images?.length))
    throw Error("Image passed to a text-only model");
  if (model==="small-test" && body.options?.num_ctx !== 8192)
    throw Error("Unexpected context size "+body.options?.num_ctx);
  const message={role:"assistant",content:"Simulated final for "+model};
  if (prompt==="consult agent" && last.role==="user" && content.includes("Agent 02")) {
    message.content="";
    message.tool_calls=[{function:{name:"agent_consult",arguments:{agent:2,question:"review idea"}}}];
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && m.content.endsWith("consult agent"))) {
    message.content=prompt.slice(0,650);
  }
  if (prompt==="inspect shared frame" && last.role==="user") {
    message.content="";
    message.tool_calls=[{function:{name:"capture_window",arguments:{}}}];
  } else if (prompt==="count shared frames" || (last.role==="tool" &&
      history.some(m=>m.role==="user" && m.content.endsWith("inspect shared frame")))) {
    message.content=String(history.flatMap(m=>m.images||[]).filter(data=>data.startsWith("iVBOR")).length);
  }
  if (prompt==="skill probe load" && last.role==="user" && content.includes("Review-marker")
      && !content.includes("Detailed-marker") && body.tools?.some(t=>t.function.name==="load_skill")) {
    message.content="";
    message.tool_calls=[{function:{name:"load_skill",arguments:{name:"review"}}}];
  } else if (prompt.endsWith("skill probe") || (last.role==="tool" &&
      history.some(m=>m.role==="user" && m.content.endsWith("skill probe load")))) {
    const visible = JSON.stringify(history);
    message.content=JSON.stringify({listed:visible.includes("Review-marker"),
      instructions:visible.includes("Detailed-marker"),loader:!!body.tools?.some(t=>t.function.name==="load_skill")});
  }
  if (prompt==="hold inference") {
    console.log('STUDIO {"type":"generating"}');
    await sleep(850);
  }
  if (prompt==="prompt probe") {
    const system = history.filter(m=>m.role==="system").map(m=>m.content).join("");
    message.content = JSON.stringify({size:system.length,tools:body.tools?.length || 0,
      prior:JSON.stringify(history).includes("retained marker"),window:body.options.num_ctx});
  }
  if (prompt==="pause after sentence") {
    const encode=(content,done=false)=>Buffer.from(JSON.stringify({model,created_at:new Date().toISOString(),
      message:{role:"assistant",content},done,...(done?{done_reason:"stop",eval_count:6,prompt_eval_count:5}:{})})+"\n");
    return new Response(new ReadableStream({async start(controller) {
      controller.enqueue(encode("First sentence."));
      await sleep(1100);
      controller.enqueue(encode(" More words."));
      controller.enqueue(encode("",true));
      controller.close();
    }}),{headers:{"Content-Type":"application/x-ndjson"}});
  }
  if (prompt==="stream test" || prompt==="visual stream test") {
    if (prompt==="stream test" && body.tools?.length) throw Error("Chat must not expose tools");
    const chunks = [{thinking:"private reasoning",content:""},{content:"First sentence. More"},{content:" words."},{content:""}];
    return new Response(chunks.map((part,i)=>JSON.stringify({model,created_at:new Date().toISOString(),
      message:{role:"assistant",...part},done:i===3,...(i===3?{done_reason:"stop",eval_count:6,prompt_eval_count:5}:{})}))
      .join("\n")+"\n",{headers:{"Content-Type":"application/x-ndjson"}});
  }
  const teamTasks = {
    "numbered trio":{tasks:["first","second","third"],agent_numbers:[1,2,3]},
    "correct target":{tasks:["inspect data"],agent_numbers:[99]},
    "repeat bad target":{tasks:["inspect data"],agent_numbers:[99]},
    "start trio":{tasks:["inspect data","write test continuity.txt","check logic"]},
    "reuse trio":{tasks:["prior context data","prior context writer","prior context logic"]},
  };
  if (prompt==="continue writer") {
    // Resolve the target from the live roster, even if the earlier tool results
    // were compacted or a different agent has taken that number.
    const roster = content.split("\n").filter(line=>line.startsWith("[{")).map(line=>JSON.parse(line))
      .find(rows=>rows.some(row=>row.task==="prior context writer"));
    const writer = roster?.find(row=>row.task==="prior context writer");
    if (!writer) throw Error("Missing current writer assignment");
    teamTasks[prompt]={tasks:["prior context again"],agent_numbers:[writer.agent]};
  }
  if (last.role==="user" && prompt.startsWith("parent-only request")) {
    message.content="";
    message.tool_calls=[{function:{name:"delegate_tasks",arguments:{tasks:["check inherited files","check inherited files"]}}}];
  } else if (last.role==="user" && prompt.includes("check inherited files")) {
    const visible = JSON.stringify(history.filter(m=>m.role==="user"));
    message.content=JSON.stringify({
      docs:visible.split("brief-marker").length-1,
      updates:visible.split("revision-marker").length-1,
      images:history.flatMap(m=>m.images||[]).filter(image=>image.startsWith("iVBOR")).length,
      leaked:/parent-only request|private-draft/.test(visible)
    });
  } else if (last.role==="user" && prompt.includes("inspect uploads")) {
    message.content=content.includes("First marker") && content.includes("Second marker") &&
      content.includes("notes.pdf") && last.images?.length===1 && last.images[0].startsWith("iVBOR") &&
      !content.includes("base64") ? "Received PDF text and one image." : "Missing attachment.";
  } else if (prompt==="delete child 4") {
    message.content="";
    message.tool_calls=[{function:{name:"delete_children",arguments:{agent_numbers:[4]}}}];
  } else if (last.role==="tool" && history.filter(m=>m.role==="user").at(-1)?.content.endsWith("delete child 4")) {
    message.content=prompt.includes('"deleted":[4]') ? "Removed child 4." : "No child removed.";
  } else if (prompt==="Can the violet panel show my recent files?") {
    message.content="Open the purple tab to see your last five documents.";
  } else if (last.role==="user" && Object.hasOwn(teamTasks,prompt)) {
    message.content="";
    message.tool_calls=[{function:{name:"delegate_tasks",arguments:teamTasks[prompt]}}];
  } else if (last.role==="tool" && /(?:correct target|repeat bad target)$/.test(history.findLast(m=>m.role==="user")?.content)) {
    const correct = history.findLast(m=>m.role==="user").content.endsWith("correct target");
    const offered = body.tools?.some(t=>t.function.name==="delegate_tasks");
    if (offered && JSON.parse(prompt).error && history.filter(m=>m.role==="tool").length<3) {
      message.content="";
      const args = correct ? {tasks:["inspect data"]} : teamTasks["repeat bad target"];
      message.tool_calls=[{function:{name:"delegate_tasks",arguments:args}}];
    } else message.content="Delegation available "+Boolean(offered)+". "+prompt.slice(0,400);
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).endsWith("start trio"))) {
    message.content="Team reports "+prompt.slice(0,1200);
  } else if (prompt==="window probe") {
    message.content=String(body.options?.num_ctx);
  } else if (prompt.startsWith("recent probe")) {
    const users = history.filter(m=>m.role==="user");
    message.content=JSON.stringify({
      tags:users.map(m=>String(m.content).match(/recent (?:probe|marker) (\d+)/)?.[1]).filter(Boolean),
      calls:history.filter(m=>m.tool_calls?.length).length,
      results:history.filter(m=>m.role==="tool").length,
      memory:content.includes("recall-marker"),
      tools:Boolean(body.tools?.length)
    });
  } else if (last.role==="user" && prompt==="delegate example") {
    message.content="";
    message.tool_calls=[{function:{name:"delegate_tasks",arguments:{tasks:["request a read","write test child.txt"]}}}];
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).endsWith("delegate example"))) {
    const reports = JSON.parse(prompt).reports || [];
    message.content="Reports received. "+reports.map(r=>r.report).join(" ");
  } else if (last.role==="user" && prompt==="paired research and edit") {
    message.content="";
    message.tool_calls=[
      {function:{name:"web_search",arguments:{query:"tides & moons"}}},
      {function:{name:"editor",arguments:{path:"queued.txt",old_text:"",new_text:"changed"}}}
    ];
  } else if (last.role==="user" && prompt==="paired edits") {
    message.content="";
    message.tool_calls=["first.txt","second.txt"].map(path=>({
      function:{name:"editor",arguments:{path,old_text:"before",new_text:"after"}}
    }));
  } else if (last.role==="user" && prompt.startsWith("probe document ")) {
    message.content="";
    message.tool_calls=[{function:JSON.parse(prompt.slice(15))}];
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).startsWith("probe document "))) {
    message.content=prompt.slice(0,650);
  } else if (last.role==="user" && prompt.startsWith("sandbox operation ")) {
    message.content="";
    message.tool_calls=[{function:{name:"sandbox_command",arguments:JSON.parse(prompt.slice(18))}}];
  } else if (last.role==="user" && prompt==="request shell") {
    message.content="";
    message.tool_calls=[{function:{name:"run_commands",arguments:{commands:["echo hello"]}}}];
  } else if (prompt.includes("list offered tools")) {
    message.content=JSON.stringify((body.tools || []).map(t=>t.function.name).sort());
  } else if (prompt.includes("What is the voice interface for?")) {
    message.content=JSON.stringify(history).includes("automated voice interface environment") ? "Research and development." : "Unknown.";
  } else if (prompt.includes("automated voice interface environment")) {
    message.content="Got it.";
  } else if (prompt.includes("memory probe")) {
    const count = JSON.stringify(history).split("studio-mint-481").length - 1;
    message.content="Memory matches "+count;
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).includes("write test mint.txt"))) {
    message.content="I added mint.txt for studio-mint-481.";
  } else if (last.role==="user" && prompt.includes("search test ")) {
    const tool = body.tools?.find(t=>t.function.name==="web_search");
    if (!tool) throw Error("Missing web_search tool: "+body.tools?.map(t=>t.function.name));
    if (!history[0].content.includes("spoken") || !history[0].content.includes("web_search"))
      throw Error("Missing voice and search instructions");
    message.content="";
    message.tool_calls=[{function:{name:"web_search", arguments:{query:prompt.split("search test ").at(-1)}}}];
  } else if (last.role==="tool" && history.some(m=>m.role==="user" && String(m.content).includes("search test "))) {
    const found = prompt.includes("lunar example") && prompt.includes("https://example.org/tides");
    message.content="Search calls "+searches+". "+(found ? "Found results." : "No results.");
  } else if (last.role==="user" && prompt.startsWith("write test ")) {
    message.content="";
    message.tool_calls=[{function:{name:"editor",arguments:{path:prompt.slice(11),old_text:"",new_text:"private change"}}}];
  } else if (last.role==="user" && prompt==="request a read") {
    message.content="";
    message.tool_calls=[{function:{name:"read_files",arguments:{files:[{path:"example.txt"}]}}}];
  } else if (prompt.includes("check compressed context")) {
    message.content=history.length < 9 && history.some(m=>String(m.content).includes("Simulated final"))
      ? "Compressed context found" : "Missing summary";
  } else if (prompt.includes("prior context")) {
    message.content=history.some(m=>m.role==="assistant" && m.content?.includes("Simulated final"))?"Context found":"Context missing";
  } else if (prompt.includes("slow reply")) {
    await sleep(1200);
  }
  const chunk={model,created_at:new Date().toISOString(),message,done:true,done_reason:"stop",eval_count:6,prompt_eval_count:5,
    load_duration:50e6,prompt_eval_duration:100e6,eval_duration:250e6};
  return new Response(JSON.stringify(chunk)+"\n",{headers:{"Content-Type":"application/x-ndjson"}});
};
