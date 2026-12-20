import test from "node:test";
import assert from "node:assert/strict";
import {join} from "node:path";
import {mkdtemp,mkdir,writeFile,readdir,realpath,rm,truncate} from "node:fs/promises";
import {tmpdir} from "node:os";
import fs from "node:fs";
import {syncBuiltinESMExports} from "node:module";

const root = process.cwd();
// Windows runners can supply TEMP as an 8.3 alias. Expand only the test
// parent so the sandbox's own link checks still see the original paths.
const data = await mkdtemp(join(await realpath(tmpdir()),"studio-scan-"));
test.after(()=>rm(data,{recursive:true,force:true}));
process.env.CLINE_DIR = join(data,"state","sdk");
const {withinWorkspace,workspace,review,restorePoint} = await import("./sandbox.mjs");

test("checkpoint restores sandbox files across ignore changes without touching the source",async()=>{
  const id="d".repeat(32),folder=join(data,"snapshot-project");
  await mkdir(folder);
  await writeFile(join(folder,"file.txt"),"original");
  const signal=new AbortController().signal;
  const cwd=await workspace({id,folder},signal);
  const s={id,config:{cwd}};
  await writeFile(join(cwd,"file.txt"),"sandbox");
  await writeFile(join(cwd,".gitignore"),"notes.tmp\n");
  await writeFile(join(cwd,"notes.tmp"),"keep");
  await restorePoint(s,false,signal);
  await writeFile(join(cwd,".gitignore"),"");
  await writeFile(join(cwd,"file.txt"),"changed");
  await writeFile(join(cwd,"new.txt"),"extra");
  await restorePoint(s,true,signal);
  assert.equal(fs.readFileSync(join(cwd,"file.txt"),"utf8"),"sandbox");
  assert.equal(fs.readFileSync(join(cwd,"notes.tmp"),"utf8"),"keep");
  assert.equal(fs.existsSync(join(cwd,"new.txt")),false);
  assert.equal(fs.readFileSync(join(folder,"file.txt"),"utf8"),"original");
  await assert.rejects(restorePoint({...s,config:{cwd:folder}},true,signal));
});

test("copy and review honor nested ignore rules without inventing deletes",async()=>{
  const folder = join(data,"project");
  await mkdir(join(folder,"docs"),{recursive:true});
  await writeFile(join(folder,".gitignore"),"*.tmp\ncache/\n");
  await writeFile(join(folder,"docs",".gitignore"),"!keep.tmp\n/local.txt\n");
  for (const dir of ["dist","target","build","cache"]) await mkdir(join(folder,dir));
  for (const file of ["keep.tmp","skip.tmp","local.txt","normal.txt"])
    await writeFile(join(folder,"docs",file),file);
  const msg = {id:"1".repeat(32),folder};
  const copy = await workspace(msg,new AbortController().signal);
  assert.deepEqual((await readdir(copy)).sort(),[".gitignore","docs"]);
  assert.deepEqual((await readdir(join(copy,"docs"))).sort(),[".gitignore","keep.tmp","normal.txt"]);
  assert.equal((await review(msg)).files.length,0);
  await writeFile(join(copy,".gitignore"),"docs/\n");
  await writeFile(join(copy,"docs","new.txt"),"ignored");
  await writeFile(join(copy,"docs","normal.txt"),"same size!");
  const files = (await review(msg)).files;
  assert.deepEqual(files,[{path:".gitignore",kind:"Update"},{path:join("docs","normal.txt"),kind:"Update"}]);
  assert.deepEqual((await review(msg)).files,files);
  const child = await workspace({id:"2".repeat(32),parentId:msg.id},new AbortController().signal);
  assert.deepEqual(await readdir(child),[".gitignore"]);
});

test("a repeated review reuses unchanged hashes and detects a same-size edit",async t=>{
  const folder = join(data,"cache-test");
  await mkdir(folder);
  await writeFile(join(folder,"note"),"original");
  const msg = {id:"4".repeat(32),folder};
  const copy = await workspace(msg,new AbortController().signal);
  await review(msg);
  const stream = t.mock.method(fs,"createReadStream");
  syncBuiltinESMExports();
  try {
    assert.deepEqual((await review(msg)).files,[]);
    assert.equal(stream.mock.callCount(),0);
    await writeFile(join(copy,"note"),"modified");
    assert.deepEqual((await review(msg)).files,[{path:"note",kind:"Update"}]);
    assert.ok(stream.mock.callCount()>0);
  } finally {
    stream.mock.restore();
    syncBuiltinESMExports();
  }
});

test("oversize copies stop and remove staging directories",async()=>{
  const folder = join(data,"large");
  await mkdir(folder);
  await writeFile(join(folder,"sample.bin"),"");
  await truncate(join(folder,"sample.bin"),1024*1024+1);
  process.env.STUDIO_SANDBOX_MAX_MB = "1";
  try {
    await assert.rejects(workspace({id:"3".repeat(32),folder},new AbortController().signal),/1 MiB.*gitignore/);
    assert.ok((await readdir(join(data,"state","sandboxes"))).every(name=>!name.includes("3333")));
  } finally { delete process.env.STUDIO_SANDBOX_MAX_MB; }
});
const allowed = (name,input)=>withinWorkspace(root,name,input);

test("only reviewed tool arguments are accepted",()=>{
  const samples = {
    search_codebase:{queries:["sample"]}, editor:{path:"sample",new_text:""},load_skill:{name:"review"},
    read_files:{files:[{path:"sample",start_line:1,end_line:null}]},
    apply_patch:{input:"*** Begin Patch\n*** Add File: sample\n+text\n*** End Patch"},
    web_search:{query:"sample"},fetch_web_content:{requests:[{url:"https://example.org",prompt:"read"}]},
    sandbox_command:{operation:"list",path:"."},run_commands:{commands:["sample"]},
    read_document:{path:"file.docx"},read_spreadsheet:{path:"data.xlsx",start_row:1},
    read_pdf:{path:"file.pdf",offset:0},delegate_tasks:{tasks:["sample"]},delete_children:{agent_numbers:[1]}
  };
  for (const [name,input] of Object.entries(samples)) {
    assert.equal(allowed(name,input),true,name);
    assert.equal(allowed(name,{...input,root:"elsewhere"}),false,name);
    assert.equal(allowed(name,{}),false,name);
  }
  assert.equal(allowed("future_tool",{}),false);
  assert.equal(allowed("project_map",{}),true);
  assert.equal(allowed("run_tests",{path:"../outside"}),false);
  assert.equal(allowed("performance_profile",{path:"sample.py",command:"echo"}),false);
  assert.equal(allowed("capture_window",{handle:1}),false);
  assert.equal(allowed("calculator",{expression:"2+3"}),true);
  assert.equal(allowed("compare_documents",{path:"inside",other:"../outside"}),false);
  assert.equal(allowed("load_skill",{name:"../other"}),false);
  assert.equal(allowed("read_files",{files:[{path:"file",root:"elsewhere"}]}),false);
  assert.equal(allowed("read_files",{files:[{path:"file",file_path:"other"}]}),false);
  assert.equal(allowed("search_codebase",{queries:[{root:"elsewhere"}]}),false);
  assert.equal(allowed("fetch_web_content",{requests:[{...samples.fetch_web_content.requests[0],proxy:"x"}]}),false);
  assert.equal(allowed("apply_patch",{input:"*** Update File: sample\n*** Move to: ../other"}),false);
});

test("URL checks reject non-public literals and credentials before approval",()=>{
  const allowedUrl = url=>allowed("fetch_web_content",{requests:[{url,prompt:"read"}]});
  for (const host of ["localhost.","app.localhost","127.1","0x7f000001","0.0.0.0","169.254.169.254",
    "10.1.1.1","172.31.1.1","192.168.0.1","100.64.1.1","[::1]","[::ffff:127.0.0.1]",
    "[fc00::1]","[fe80::1]","[2001:db8::1]","[2002:7f00:1::]","user@example.org"])
    assert.equal(allowedUrl("http://"+host+"/"),false,host);
  assert.equal(allowedUrl("file:///sample"),false);
  assert.equal(allowedUrl("https://[2606:4700:4700::1111]/"),true);
});
