import assert from "node:assert/strict";
import test from "node:test";
import {InferenceQueue,priority} from "./inference.mjs";
import {endpoint,modelConfig,windowFor} from "./context.mjs";
import {Generation,measureOllama} from "./generation.mjs";
import {budgetBasalt,withBasaltWindow} from "./basalt.mjs";

test("Basalt keeps the most recent complete tool rounds and counts vision, tools and reasoning",async ()=>{
  const baseUrl="http://127.0.0.1:8080/v1";
  const session={engine:"basalt",limit:8192,config:{baseUrl}};
  const messages=[{role:"system",content:"rules"},{role:"user",content:[
    {type:"text",text:"inspect"},{type:"image_url",image_url:{url:"data:image/png;base64,AA=="}}]}];
  for (const id of ["a","b","c","d"]) {
    messages.push({role:"assistant",reasoning_content:"test",tool_calls:[
      {id,type:"function",function:{name:"read",arguments:JSON.stringify({id})}}]},
      {role:"tool",tool_call_id:id,content:"result "+id});
  }
  const tools=[{type:"function",function:{name:"read",parameters:{type:"object"}}}];
  let notices=0;
  const counter=async(url,options)=>{
    assert.equal(url,baseUrl+"/messages/count_tokens");
    assert.equal(options.redirect,"error");
    const request=JSON.parse(options.body);
    assert.deepEqual(request.tools[0].input_schema,{type:"object"});
    assert.equal(request.messages[1].content.at(-1).type,"image_url");
    const steps=request.messages.slice(2);
    for (let i=0;i<steps.length;i+=2) {
      const [thought,call]=steps[i].content;
      assert.equal(thought.type,"thinking");
      assert.equal(call.input.id,steps[i+1].content[0].tool_use_id);
    }
    return Response.json({input_tokens:1000+steps.length*1100});
  };
  const options={body:JSON.stringify({messages,tools,max_completion_tokens:4096})};
  await withBasaltWindow(session,async()=>{
    for (let i=0;i<2;i++) {
      const result=await budgetBasalt(counter,baseUrl+"/chat/completions",options);
      const body=JSON.parse(result.body);
      assert.equal(body.messages[0].role,"system");
      assert.match(body.messages[0].content,/^rules\nEarlier history is omitted/);
      assert.deepEqual(body.messages.slice(1),[messages[1],...messages.slice(-4)]);
      assert.ok(body.max_completion_tokens>0 && body.max_completion_tokens<=8192-5400);
    }
  },()=>notices++);
  assert.equal(notices,1);
  assert.deepEqual(JSON.parse(options.body).messages,messages);
});

test("Basalt preserves a smaller requested reply and refuses unverified token counts",async ()=>{
  const baseUrl="http://127.0.0.1:8080/v1";
  const opts={body:JSON.stringify({messages:[{role:"user",content:"hi"}],max_tokens:128})};
  const guarded=counter=>budgetBasalt(counter,baseUrl+"/chat/completions",opts);
  const session={engine:"basalt",limit:8192,config:{baseUrl}};
  await withBasaltWindow(session,async()=>{
    await assert.rejects(guarded(()=>Response.json({input_tokens:null})),/token count/);
    await assert.rejects(guarded(()=>new Response(null,{status:404})),/404/);
    const result=await guarded(()=>Response.json({input_tokens:20}));
    assert.equal(JSON.parse(result.body).max_tokens,128);
  });
  assert.equal(await guarded(()=>assert.fail("wrong agent")),opts);
});

test("compatible providers stay on loopback and respect the child context ceiling",async ()=>{
  for (const port of [0,65536,8080.5,"8080","8080/other"])
    assert.throws(()=>endpoint({engine:"basalt",port}));
  assert.throws(()=>endpoint({engine:"unknown",port:8080}));
  const options={engine:"vllm",port:8000,engineLimit:65536,engineVision:true,parentId:"parent"};
  assert.equal(endpoint(options),"http://127.0.0.1:8000/v1");
  const {policy,vision}=await modelConfig("local",options);
  assert.equal(windowFor(policy,{}),16384);
  assert.equal(vision,true);
});

test("stream timing handles split records and stays isolated across agents",async t=>{
  const base = "http://localhost:11434";
  const original = globalThis.fetch;
  t.after(()=>{ globalThis.fetch = original; });
  globalThis.fetch = async (_,options)=>new Response(new ReadableStream({
    start(controller) {
      for (const chunk of options.body) controller.enqueue(new TextEncoder().encode(chunk));
      controller.close();
    }
  }));
  measureOllama(base);
  async function turn(ns) {
    const agent = new Generation();
    return agent.run(async()=>{
      agent.begin();
      const body = ['{"done":false}\n{"done":true,"eval_', 'duration":'+ns+'}', '\n'];
      const result = await fetch(base+"/api/chat",{body});
      assert.equal(await result.text(),body.join(""));
      return agent.usage({inputTokens:10,outputTokens:2});
    });
  }
  const results = await Promise.all([turn(250000000),turn(500000000),turn(null)]);
  assert.deepEqual(results.map(r=>r.decodeMs),[250,500,undefined]);
});

test("a large attachment can outgrow a small GPU target without overriding hard limits",()=>{
  const pressure = {capacity:8192,warm:0,ceiling:65536};
  const request = {mode:"chat",attachments:[{text:"a".repeat(12000)},{text:"b".repeat(12000)}]};
  assert.equal(windowFor(pressure,request),16384);
  assert.equal(windowFor(pressure,{mode:"chat"},16384),16384);
  assert.equal(windowFor({...pressure,ceiling:12288},request),12288);
  assert.equal(windowFor({fixed:8192},request),8192);
  assert.equal(windowFor(pressure,{mode:"chat",used:21000,recentOnly:true}),8192);
});

test("inference priorities are stable and a cancelled waiter never gets a slot",async()=>{
  const queue = new InferenceQueue();
  const signal = new AbortController().signal;
  const finish = await queue.acquire(priority.user,signal);
  const jobs = ["compression","child","user","continuation","user"];
  const order = [];
  const pending = jobs.map(async (kind,i)=>{
    const release = await queue.acquire(priority[kind],signal);
    order.push(i);
    release();
    release();
  });
  const cancel = new AbortController();
  const removed = queue.acquire(priority.user,cancel.signal);
  cancel.abort();
  await assert.rejects(removed,{name:"AbortError"});
  assert.deepEqual(order,[]);
  finish();
  await Promise.all(pending);
  assert.deepEqual(order,[2,4,3,1,0]);
});

test("an interrupted background summary retries only after foreground work ends",async()=>{
  const queue = new InferenceQueue();
  const signal = new AbortController().signal;
  const events = [];
  const memory = queue.summarize(signal,async attempt=>{
    events.push("summary");
    if (events.length===1) {
      await new Promise(resolve=>attempt.addEventListener("abort",resolve,{once:true}));
      attempt.throwIfAborted();
    }
    return "saved";
  });
  await Promise.resolve();
  queue.beginTurn();
  const release = await queue.acquire(priority.user,signal);
  events.push("reply");
  release();
  await Promise.resolve();
  assert.deepEqual(events,["summary","reply"]);
  queue.endTurn();
  assert.equal(await memory,"saved");
  assert.deepEqual(events,["summary","reply","summary"]);
});

test("background failure does not block later work or retry on its own",async()=>{
  const queue = new InferenceQueue();
  const signal = new AbortController().signal;
  await assert.rejects(queue.summarize(signal,async()=>{throw Error("offline");}),/offline/);
  const release = await queue.acquire(priority.child,signal);
  release();
  assert.equal(await queue.summarize(signal,async()=>"ok"),"ok");
});
