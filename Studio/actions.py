"""Display a bounded description of a tool request without storing tool results."""
import json
import re


COMPLETED = {
    "delete_children":"Deleted child agents",
    "delegate_tasks":"Collected child reports",
    "editor":"Edited file", "apply_patch":"Applied patch", "read_files":"Read files",
    "search_codebase":"Searched code", "run_commands":"Ran global command",
    "sandbox_command":"Ran sandbox command", "web_search":"Searched the web",
    "fetch_web_content":"Fetched web content", "read_pdf":"Read PDF",
    "read_document":"Read document", "read_spreadsheet":"Read spreadsheet",
}
PRIVATE = re.compile(
    r"(?i)password|passwd|secret|api[ _-]?key|token|authorization|bearer|credential|private[ _-]?key|"
    r"(?:sk-|ghp_|github_pat_|AKIA)[\w-]{8,}|https?://[^/\s]+@|-----BEGIN .*KEY")


def describe(tool, data):
    if tool == "editor" and isinstance(data,dict):
        lines = ["File   "+str(data.get("path",""))]
        if data.get("insert_line") is not None:
            lines.append("Insert at line "+str(data["insert_line"]))
        for label,key in (("Before","old_text"),("After","new_text")):
            value = data.get(key)
            if value is not None:
                lines.append(label+"\n"+(str(value)[:3500]+(" …" if len(str(value))>3500 else "") or "(empty)"))
        text = "\n\n".join(lines)
    elif tool == "run_commands":
        commands = data.get("commands",data) if isinstance(data,dict) else data
        if not isinstance(commands,list):
            commands = [commands]
        text = "\n".join(c if isinstance(c,str) else json.dumps(c,ensure_ascii=False) for c in commands)
    elif tool == "sandbox_command" and isinstance(data,dict):
        text = str(data.get("operation",""))+"   "+str(data.get("path",""))
    elif tool == "web_search" and isinstance(data,dict):
        text = "Search   "+str(data.get("query",""))
    else:
        text = json.dumps(data,ensure_ascii=False,indent=2)
    text = "\n".join("[Sensitive line hidden]" if PRIVATE.search(line) else line
                     for line in text.splitlines())
    return text[:8000]+("\n[Preview shortened]" if len(text)>8000 else "")
