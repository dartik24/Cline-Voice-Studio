import {readdir,readFile,lstat} from "node:fs/promises";
import {join,extname} from "node:path";
import {validPath} from "./sandbox.mjs";

const code = /\.(?:[cm]?[jt]sx?|py|java|cs|cpp|cc|[ch]|hpp|rs|go|rb|php|swift|kt|gd|sql|css|html|md|txt|toml|yaml|json)$/i;
const assets = /\.(?:png|webp|bmp|gif|jpe?g|svg|tga|wav|ogg|mp3|flac|fbx|glb|gltf|obj|blend)$/i;
const excluded = /^(?:\.|node_modules$|venv$|__pycache__$|build$|dist$|target$)/i;

// Only cache bounded source text within the current session. Revalidate paths
// and identities before reuse. Sandbox copies already honor .gitignore.
export async function indexFiles(s,signal) {
  const root=s.config.cwd, rows=new Map(), media=[], docs=[];
  let bytes=0,visited=0,skipped=0;
  async function walk(dir) {
    if (!validPath(root,dir || ".")) return;
    for (const file of await readdir(join(root,dir),{withFileTypes:true})) {
      signal.throwIfAborted();
      if (++visited>12000) return;
      const path=join(dir,file.name);
      if (excluded.test(file.name) || file.isSymbolicLink()) continue;
      if (file.isDirectory()) { await walk(path); continue; }
      if (!file.isFile() || !validPath(root,path)) continue;
      const full=join(root,path), st=await lstat(full);
      if (assets.test(path)) media.push({path,bytes:st.size});
      if (/\.(pdf|md|txt)$/i.test(path)) docs.push(path);
      if (!code.test(path)) continue;
      if (st.size>512*1024 || bytes+st.size>8*1024*1024 || rows.size>=2000) {skipped++; continue;}
      bytes+=st.size;
      const key=[st.ino,st.size,st.mtimeMs,st.ctimeMs].join("/");
      let entry=s.index?.get(path);
      if (entry?.key!==key) {
        const text=await readFile(full,{encoding:"utf8",signal});
        if (text.includes("\0")) continue;
        const symbols=[], imports=[];
        for (const [i,line] of text.split(/\r?\n/).entries()) {
          const symbol=line.match(/^\s*(?:(?:export|public|private|async|static|default)\s+)*(?:class|def|function|const|let|type|interface|fn|func|struct|enum)\s+(\w+)/);
          if (symbol) symbols.push({name:symbol[1],line:i+1});
          const dep=line.match(/(?:\bfrom\s+|\bimport\s+|require\(\s*|#include\s*)["'<]?([@.\w/-]+)/);
          if (dep) imports.push(dep[1]);
        }
        entry={key,text,path,symbols,imports};
      }
      rows.set(path,entry);
    }
  }
  await walk("");
  s.index=rows;
  return {rows:[...rows.values()],media,docs,skipped,truncated:visited>12000 || skipped>0};
}

export const indexed = new Set(["project_map","project_index","semantic_search","dependency_graph","find_references",
  "detect_dead_code","detect_duplicates","inspect_assets","local_knowledge_search"]);
export async function project(s,name,input,signal,embed) {
  const {rows,media,docs,skipped,truncated}=await indexFiles(s,signal);
  if (name==="inspect_assets") return {total:media.length,files:media.slice(0,100),truncated:media.length>100 || truncated};
  if (name==="local_knowledge_search") return docs.slice(0,60);
  const files=rows.filter(r=>!input.path || input.path==="." || r.path===join(input.path) || r.path.startsWith(join(input.path)+"/") || r.path.startsWith(join(input.path)+"\\"));
  if (name==="project_index") {
    const extensions={};
    for (const row of files) extensions[extname(row.path)]=(extensions[extname(row.path)]||0)+1;
    return {files:files.length,extensions,symbols:files.reduce((n,f)=>n+f.symbols.length,0),skipped,truncated};
  }
  if (name==="project_map" || name==="dependency_graph")
    return {total:files.length,truncated:truncated || files.length>60,files:files.slice(0,60).map(({path,symbols,imports})=>
      ({path,imports:imports.slice(0,15),symbols:name==="project_map"?symbols.slice(0,16):undefined}))};
  if (name==="semantic_search") return semantic(files,input.query,embed);
  const hits=[],counts=new Map(),blocks=new Map();
  for (const {path,text} of files) {
    const lines=text.split(/\r?\n/);
    for (let i=0;i<lines.length;i++) {
      const words=lines[i].match(/\w+/g) || [];
      if (name==="find_references" && words.includes(input.symbol))
        hits.push({path,line:i+1,text:lines[i].trim().slice(0,200)});
      if (name==="detect_dead_code") for (const word of words) counts.set(word,1+(counts.get(word)||0));
      if (name==="detect_duplicates" && i+6<=lines.length) {
        const block=lines.slice(i,i+6).map(x=>x.trim()).join("\n");
        if (block.length<60) continue;
        if (blocks.has(block)) {
          hits.push({first:blocks.get(block),duplicate:{path,line:i+1}});
          i+=5;
        } else blocks.set(block,{path,line:i+1});
      }
      if (hits.length>=60) return {hits,truncated:true};
    }
  }
  if (name==="detect_dead_code")
    for (const f of files) for (const sym of f.symbols)
      if (counts.get(sym.name)===1 && hits.length<60) hits.push({path:f.path,...sym});
  return {hits,truncated};
}

const terms = text=>text.replace(/([a-z])([A-Z])/g,"$1 $2").toLowerCase().match(/[a-z0-9]{2,}/g)||[];
async function semantic(files,query,embed) {
  const words=new Set(terms(query)), chunks=[];
  for (const f of files) {
    const lines=f.text.split(/\r?\n/);
    for (let i=0;i<lines.length && chunks.length<5000;i+=24) {
      const text=lines.slice(i,i+24).join("\n").slice(0,1400);
      const tokens=new Set(terms(f.path+" "+text));
      const score=[...words].filter(w=>tokens.has(w)).length;
      chunks.push({path:f.path,line:i+1,text,score});
    }
  }
  chunks.sort((a,b)=>b.score-a.score);
  const candidates=chunks.slice(0,48);
  let method="keyword fallback";
  if (candidates.length) {
    const vectors=await embed([query,...candidates.map(c=>c.path+"\n"+c.text)]);
    if (vectors?.length===candidates.length+1) {
      candidates.forEach((c,i)=>c.score=vectors[0].reduce((sum,x,j)=>sum+x*vectors[i+1][j],0));
      method="local embeddings";
    }
  }
  return {method,candidates:candidates.length,hits:candidates.filter(c=>c.score>0).sort((a,b)=>b.score-a.score).slice(0,5)};
}
