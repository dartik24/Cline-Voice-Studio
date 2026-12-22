// Inspect only the text that leaves Studio. Never include it in a block notice.
export const papers = new Set(["search_papers","research_timeline","literature_matrix","citation_graph","verify_citation"]);
export const blockedReason = "Research blocked. The request may contain sensitive data. Use generic public keywords.";

const credentials = [
  /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/i,
  /\b(?:api[-_ ]?key|password|passwd|pwd|(?:access|refresh|auth|id)[-_ ]?token|token|(?:client[-_ ]?)?secret|authorization)["']?\s*[:=]\s*\S/i,
  /\b(?:password|api[-_ ]?key|access[-_ ]?token)\s+is\s+\S/i,
  /\bbearer\s+\S+|:\/\/[^/\s?#]+@/i,
  /\b(?:sk-[\w-]{16,}|gh[pousr]_[\w]{20,}|github_pat_[\w]{20,}|AKIA[A-Z0-9]{16}|AIza[\w-]{30,}|xox[baprs]-[\w-]{10,}|eyJ[\w-]+\.[\w-]+\.[\w-]+)/,
];
const localPath = /\b[a-z]:[\\/]|\\\\[^\\\s]+\\|file:\/\/|(?:^|[\s=:"'?&])(?:~\/|\/(?:home|Users|root|etc|var|tmp|mnt|opt|private|usr)\/)/i;
const privateIP = /\b(?:(?:10|127|0)\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01])|169\.254|100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7]))(?:\.\d{1,3}){2}\b|(?:^|[^\w:])(?:\[?::1\b|(?:f[cd][a-f0-9]{2}|fe[89ab][a-f0-9]):[a-f0-9:]*:)/i;

function sensitive(text) {
  if (credentials.some(pattern=>pattern.test(text)) || localPath.test(text) || privateIP.test(text)) return true;
  if (/[a-f0-9]{32,}/i.test(text) || /(?:%[0-7][a-f0-9]){8,}/i.test(text)) return true;
  // Check likely base64 text as well as long mixed tokens.
  return (text.match(/[A-Za-z0-9+_-]{16,}={0,2}/g) || []).some(word=>{
    if (word.endsWith("=")) return true;
    if (!/[A-Z]/.test(word) || !/[a-z]/.test(word)) return false;
    return (word.length>=24 && /\d/.test(word)) ||
      /^[\x20-\x7e]+$/.test(Buffer.from(word,"base64").toString());
  });
}

export function sensitiveTarget(value) {
  let text = value;
  for (let pass=0; pass<3; pass++) {
    text = text.normalize("NFKC").replace(/\p{Cf}/gu,"");
    if (sensitive(text) || (text.includes("+") && sensitive(text.replaceAll("+"," ")))) return true;
    // Inspect double-escaped parameters too, even next to malformed escapes.
    const decoded = text.replace(/(?:%[a-f0-9]{2})+/gi,part=>Buffer.from(part.replaceAll("%",""),"hex").toString());
    if (decoded===text) break;
    text = decoded;
  }
  return false;
}

function ordinary(query) {
  return [...query].length<=120 && /\p{L}/u.test(query) &&
    /^[\p{L}\p{M}\p{N} '&’-]+$/u.test(query.replace(/(?<=\d)\.(?=\d)/g," ")) &&
    !/\S{32,}|\d{10,}|([^\s])\1{5,}/u.test(query);
}

export function researchPolicy(tool,input) {
  if (tool!=="web_search" && tool!=="fetch_web_content" && !papers.has(tool)) return;
  const pages = tool==="fetch_web_content";
  const targets = pages ? input.requests.map(item=>item.url) : [input.doi ?? input.query];
  if (targets.some(sensitiveTarget)) return {blocked:true};
  let review;
  if (pages) review = "Review each web address before connecting.";
  else if (input.doi) review = "Review the citation identifier before sending it to Crossref.";
  else if (!ordinary(input.query)) review = "Check the search terms before sending. Only ordinary keywords up to 120 characters can be auto-approved.";
  return {targets,review};
}

export function checkResearchTarget(approval,target) {
  if (!approval?.research?.targets.includes(target) || sensitiveTarget(target))
    throw Error(blockedReason);
}

// Record the first dispatch, even if the remote service later fails. Approval
// alone, local inference and reading a document do not count as online use.
export function beginResearch(session,toolCallId,target,send) {
  checkResearchTarget(session.approved.get(toolCallId),target);
  if (!session.usedOnline) {
    session.usedOnline = true;
    send(session,"online_used");
  }
}
