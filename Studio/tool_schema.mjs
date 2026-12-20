// One opt-in catalogue drives Qt, approval validation and SDK declarations.
import {readFileSync} from "node:fs";
import {z} from "zod";

const groups = JSON.parse(readFileSync(new URL("./toolbox.json",import.meta.url),"utf8"));
const path = z.string().min(1).max(512);
const numbers = z.array(z.number().finite()).min(1).max(2048);
const rect = z.array(z.number().finite()).length(4);
const fields = {
  path, other:path,output:path,files:z.array(path).min(1).max(32),
  query:z.string().trim().min(1).max(400),question:z.string().min(1).max(3000),
  expression:z.string().min(1).max(400),operation:z.enum(["expand","differentiate","integrate","solve"]),
  doi:z.string().max(200).regex(/^10\.\d{4,9}\/[^\s?#]+$/i),
  symbol:z.string().min(1).max(120),tasks:z.array(z.string().min(1).max(240)).max(30),
  line:z.int().positive(),columns:z.int().min(1).max(32),agent:z.int().positive(),
  x:numbers,values:numbers,value:z.number().finite(),a:rect,b:rect,
  from_unit:z.string().min(1).max(32),to_unit:z.string().min(1).max(32),
  trials:z.int().min(100).max(10000),degree:z.int().min(1).max(5)
};
export const extra = new Map();
for (const [category,rows] of Object.entries(groups)) {
  for (const [name,label,description,args="",kind="read"] of rows) {
    const shape = {};
    for (const token of args.split(" ").filter(Boolean)) {
      const key = token.replace(/\?$/,"");
      shape[key] = key===token ? fields[key] : fields[key].optional();
    }
    const schema = z.strictObject(shape);
    const inputSchema = z.toJSONSchema(schema,{target:"draft-7"});
    delete inputSchema.$schema;
    extra.set(name,{name,label,category,description,inputSchema,schema,kind,
      readOnly:!["run","write","restore"].includes(kind)});
  }
}
