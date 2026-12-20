import test from "node:test";
import assert from "node:assert/strict";
import {join} from "node:path";
import {tmpdir} from "node:os";
import {mkdtemp,writeFile,realpath,rm} from "node:fs/promises";
import {extra} from "./tool_schema.mjs";
import {onlineTool,embed} from "./tool_network.mjs";

process.env.CLINE_DIR=join(tmpdir(),"studio-index-tests","sdk");
const {project}=await import("./project_tools.mjs");

test("catalogue contracts reject unknown arguments",()=>{
  assert.ok(extra.size>=60);
  for (const [name,{schema,inputSchema}] of extra) {
    assert.equal(inputSchema.additionalProperties,false,name);
    assert.equal(schema.safeParse({outside:true}).success,false,name);
  }
});

test("project tools refresh the same session after edits",async t=>{
  const cwd=await mkdtemp(join(await realpath(tmpdir()),"studio-index-"));
  t.after(()=>rm(cwd,{recursive:true,force:true}));
  await writeFile(join(cwd,"sample.py"),"import time\ndef score():\n    return 3");
  const state={config:{cwd}};
  const run=(name,args={})=>project(state,name,args,new AbortController().signal,async()=>null);
  assert.equal((await run("project_index")).symbols,1);
  assert.equal((await run("dependency_graph")).files[0].imports[0],"time");
  assert.equal((await run("detect_dead_code")).hits[0].name,"score");
  assert.equal((await run("find_references",{symbol:"score"})).hits[0].line,2);
  assert.equal((await run("semantic_search",{query:"score"})).hits[0].path,"sample.py");
  await writeFile(join(cwd,"sample.py"),"def edited(): pass");
  assert.equal((await run("project_map")).files[0].symbols[0].name,"edited");
});

test("academic search and local inference consume bounded simulated data",async t=>{
  const state={local:true,config:{modelId:"a",baseUrl:"http://127.0.0.1:11434"},peers:[{agent:2,model:"b"}]};
  const signal=new AbortController().signal;
  const works=[{title:["Study"],DOI:"10.1234/example",reference:[{DOI:"10.1234/older"}]}];
  t.mock.method(globalThis,"fetch",async (url,options)=>{
    const u = new URL(url);
    if (u.hostname==="api.crossref.org")
      return Response.json({message:u.search?{items:works}:works[0]});
    assert.equal(u.hostname,"127.0.0.1");
    if (u.pathname==="/api/show") return Response.json({details:{format:"gguf"}});
    if (u.pathname==="/api/embed") return Response.json({embeddings:[[1,0],[0,1]]});
    if (u.pathname==="/api/ps") return Response.json({models:[{name:"a"}]});
    assert.equal(u.pathname,"/api/chat");
    assert.equal(JSON.parse(options.body).tools,undefined);
    return Response.json({message:{content:"Second opinion"},eval_count:10,eval_duration:1e9});
  });
  const acquire=async()=>()=>{};
  const run=(name,args)=>onlineTool(state,name,args,signal,()=>{},acquire);
  for (const tool of ["search_papers","research_timeline","literature_matrix"])
    assert.match(JSON.stringify(await run(tool,{query:"example"})),/Study/);
  assert.match(JSON.stringify(await run("citation_graph",{doi:"10.1234/example"})),/older/);
  assert.match(JSON.stringify(await run("verify_citation",{doi:"10.1234/example"})),/Study/);
  for (const tool of ["model_compare","agent_consult","model_benchmark"])
    assert.match(JSON.stringify(await run(tool,{agent:2,question:"evaluate"})),/Second opinion/);
  assert.equal((await embed(state,["q","text"],signal,acquire)).length,2);
  await assert.rejects(run("agent_consult",{agent:42,question:"unknown"}));
});
