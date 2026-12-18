// Run local extraction out of process, with a fixed interpreter and no shell.
import {execFile} from "node:child_process";
import {fileURLToPath} from "node:url";
import {dirname, isAbsolute, resolve} from "node:path";
import {promisify} from "node:util";
import {withinWorkspace} from "./sandbox.mjs";

const helper = fileURLToPath(new URL("./documents.py",import.meta.url));
const python = fileURLToPath(new URL("../.venv/Scripts/python.exe",import.meta.url));
const index = {type:"integer",minimum:1,maximum:1048576};
const definitions = {
  read_pdf:{
    description:"Extract local PDF text by page (one-based, up to 5 pages, default 3). Scanned images require OCR. Use offset for truncated text.",
    ext:/\.pdf$/i, fields:{start_page:index,end_page:index}
  },
  read_document:{
    description:"Read local Word DOCX paragraphs or PowerPoint PPTX slides. Use one-based start and end for paragraphs or slides.",
    ext:/\.(docx|pptx)$/i, fields:{start:index,end:index}
  },
  read_spreadsheet:{
    description:"Read XLSX, CSV or TSV rows. Optional sheet name, one-based start_row and end_row (up to 100 rows), start_column. Returns cached values only.",
    ext:/\.(xlsx|csv|tsv)$/i, fields:{sheet:{type:"string",maxLength:128},start_row:index,end_row:index,start_column:index}
  }
};

export const documentNames = Object.keys(definitions);

export function documentTools(s) {
  return Object.entries(definitions).map(([name,{description,ext,fields}])=>({
    name,description,retryable:false,
    inputSchema:{type:"object",properties:{path:{type:"string",minLength:1,maxLength:1024},
      ...fields,offset:{type:"integer",minimum:0}},required:["path"],additionalProperties:false},
    async execute(input,{signal,toolCallId}) {
      const root = s.config.cwd;
      if (!s.running || s.cancel || !s.approved.has(toolCallId) || s.disabled.has(name)
          || typeof input.path !== "string" || !ext.test(input.path) || isAbsolute(input.path)
          || !withinWorkspace(root,name,input)) throw Error("Choose a supported file relative to this sandbox.");
      try {
        const {stdout} = await promisify(execFile)(python,
          ["-I","-B",helper,name,resolve(root,input.path),JSON.stringify(input)],
          {cwd:dirname(helper),windowsHide:true,signal,timeout:20000,maxBuffer:256*1024});
        const result = JSON.parse(stdout);
        if (result.error) return {success:false,error:result.error};
        return result;
      } catch {
        signal?.throwIfAborted();
        throw Error("Document reader unavailable or timed out. Check Setup.cmd and the selected file.");
      }
    }
  }));
}
