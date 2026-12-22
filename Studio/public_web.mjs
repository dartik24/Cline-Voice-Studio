import dns from "node:dns/promises";
import http from "node:http";
import https from "node:https";
import {BlockList,isIP} from "node:net";
import {plain} from "./web_search.mjs";
import {sensitiveTarget,blockedReason} from "./research.mjs";

const excluded = new BlockList();
for (const cidr of ["0.0.0.0/8","10.0.0.0/8","100.64.0.0/10","127.0.0.0/8","169.254.0.0/16",
  "172.16.0.0/12","192.0.0.0/24","192.0.2.0/24","192.88.99.0/24","192.168.0.0/16",
  "198.18.0.0/15","198.51.100.0/24","203.0.113.0/24","224.0.0.0/4","240.0.0.0/4",
  "2001::/23","2001:db8::/32","2002::/16","3fff::/20"]) {
  const [address,bits] = cidr.split("/");
  excluded.addSubnet(address,Number(bits),isIP(address)===4 ? "ipv4" : "ipv6");
}
const globalV6 = new BlockList();
globalV6.addSubnet("2000::",3,"ipv6");

function publicAddress(address) {
  if (isIP(address)===4) return !excluded.check(address,"ipv4");
  return isIP(address)===6 && globalV6.check(address,"ipv6") && !excluded.check(address,"ipv6");
}

export function publicUrl(value) {
  let url;
  try { url = new URL(value); } catch { return false; }
  if (!["https:","http:"].includes(url.protocol) || url.username || url.password) return false;
  const host = url.hostname.replace(/^\[|\]$/g,"").replace(/\.$/,"");
  if (isIP(host)) return publicAddress(host);
  return host.includes(".") && !/(?:^|\.)(?:localhost|local|internal|home\.arpa)$/i.test(host);
}

// Resolve once at connection time. The socket gets one checked IP while Host
// and TLS certificate verification continue to use the original hostname.
function lookup(host,_options,callback) {
  dns.lookup(host,{all:true,verbatim:true}).then(records=>{
    if (!records.length || records.some(r=>!publicAddress(r.address)))
      throw Error("Only public web addresses are allowed.");
    return records[0];
  }).then(({address,family})=>callback(null,address,family),callback);
}

function get(url,signal) {
  return new Promise((resolve,reject)=>{
    const client = url.protocol==="https:" ? https : http;
    client.get(url,{agent:false,autoSelectFamily:false,lookup,signal,
      headers:{"User-Agent":"Liminal-Studio","Accept-Encoding":"identity"}
    },resolve).once("error",reject);
  });
}

export async function fetchPublicPage(value,prompt,signal) {
  const timeout = AbortSignal.timeout(20000);
  const stop = signal ? AbortSignal.any([signal,timeout]) : timeout;
  let url = new URL(value);
  for (let redirects=0; ; redirects++) {
    stop.throwIfAborted();
    if (!publicUrl(url)) throw Error("Only public HTTP and HTTPS URLs are allowed.");
    if (sensitiveTarget(url.href)) throw Error(blockedReason);
    const response = await get(url,stop);
    const {statusCode,headers} = response;
    if ([301,302,303,307,308].includes(statusCode) && headers.location) {
      response.destroy();
      if (redirects>=4) throw Error("Too many redirects.");
      url = new URL(headers.location,url);
      continue;
    }
    if (statusCode<200 || statusCode>=300) {
      response.destroy();
      throw Error("HTTP "+statusCode);
    }
    let size = 0;
    const chunks = [];
    for await (const chunk of response) {
      size += chunk.length;
      if (size>5*1024*1024) throw Error("Web response exceeds 5 MiB.");
      chunks.push(chunk);
    }
    stop.throwIfAborted();
    const type = headers["content-type"] || "";
    const body = Buffer.concat(chunks).toString("utf8");
    const content = /html/i.test(type)
      ? plain(body.replace(/<(script|style)\b[^<>]*>[\s\S]*?(?:<\/\1\s*>|$)/gi," "),50000," ")
      : body.slice(0,50000);
    return ["URL: "+url.href,"Content-Type: "+type,"Size: "+size+" bytes","",
      "--- Content ---",content,"","--- Analysis Request ---","Prompt: "+prompt].join("\n");
  }
}
