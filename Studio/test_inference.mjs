import assert from "node:assert/strict";
import test from "node:test";
import {InferenceQueue,priority} from "./inference.mjs";
import {windowFor} from "./context.mjs";
import {Generation,measureOllama} from "./generation.mjs";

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
