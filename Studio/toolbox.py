"""Bounded Studio helper. Launched with -I from the application, never from agent code."""
import ast
from collections import Counter
import csv
import ctypes
import difflib
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

APP = Path(__file__).resolve().parent
if __name__=="__main__":
    sys.path.insert(0,str(APP))


def checked(root,value):
    path = Path(value)
    if path.anchor or ".." in path.parts or ":" in value or root.resolve()!=root:
        raise ValueError("Use a relative sandbox path.")
    current = root
    for part in path.parts:
        if part.endswith((" ",".")) or current.is_reserved() or part.lower() in (".git",".venv",".env"):
            raise ValueError("Protected path.")
        current = current/part
        if os.path.lexists(current):
            info = current.lstat()
            if info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT or (current.is_file() and info.st_nlink>1):
                raise ValueError("Linked files are not supported.")
    if current.is_reserved() or not current.resolve().is_relative_to(root):
        raise ValueError("Invalid file path.")
    return current


def text(path):
    if path.stat().st_size>4*1024*1024:
        raise ValueError("Choose text or code under 4 MiB.")
    return path.read_text(encoding="utf8",errors="replace")


def source(name,path):
    tree = ast.parse(text(path))
    rows = []
    for item in ast.walk(tree):
        if not isinstance(item,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)):
            continue
        row = dict(name=item.name,line=item.lineno,doc=(ast.get_docstring(item) or "")[:350])
        if hasattr(item,"args"):
            row["signature"] = item.name+"("+ast.unparse(item.args)[:400]+")"
        if name=="analyze_complexity":
            row["decisions"] = 1+sum(isinstance(n,(ast.If,ast.While,ast.For,ast.ExceptHandler,ast.IfExp,ast.BoolOp,ast.comprehension))
                                      for n in ast.walk(item))
        if name=="generate_test_cases" and hasattr(item,"args"):
            cases = {}
            for arg in item.args.args:
                cases[arg.arg] = ["empty","typical","unexpected type"]
            for comp in ast.walk(item):
                if isinstance(comp,ast.Compare) and isinstance(comp.left,ast.Name) and comp.left.id in cases:
                    for right in comp.comparators:
                        if isinstance(right,ast.Constant) and type(right.value) is int:
                            cases[comp.left.id] = [right.value+i for i in (-1,0,1)]
            row["suggested_inputs"] = cases
        rows.append(row)
        if len(rows)>=150:
            break
    if name=="analyze_complexity":
        rows.sort(key=lambda r:-r["decisions"])
    if name=="generate_documentation":
        return {"markdown":"\n\n".join("### "+r.get("signature",r["name"])+"\n"+r["doc"] for r in rows)}
    return {"definitions":rows}


def paper(path):
    if path.suffix.lower()!=".pdf":
        return text(path)[:120000]
    reader = APP.parent/".venv/Scripts/python.exe"
    result = subprocess.run([str(reader),"-I","-B",str(APP/"documents.py"),"attachment",str(path),"{}"],
                            capture_output=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
    doc = json.loads(result.stdout)
    if not doc.get("text"):
        raise ValueError(doc.get("error","No text in PDF."))
    return doc["text"]


def documents(name,args,path,other,files):
    if name=="local_knowledge_search":
        matches,skipped = [],0
        for file in files:
            try:
                content = paper(file)
            except (ValueError,OSError,subprocess.TimeoutExpired):
                skipped+=1
                continue
            index = content.lower().find(args["query"].lower())
            if index>=0:
                matches.append(dict(file=file.name,excerpt=content[max(0,index-100):index+300]))
            if len(matches)>=12:
                break
        return dict(matches=matches,skipped=skipped)
    first = paper(path)
    if name=="extract_equations":
        return {"candidates":[line[:300] for line in first.splitlines()
                              if re.search(r"[=≈∑∫≤≥]|\$.*\$|\\(?:frac|begin|sqrt)",line)][:50]}
    second = paper(other)
    if name=="compare_papers":
        def summary(content):
            words = Counter(re.findall(r"\b[a-z]{5,}\b",content.lower()))
            return {"terms":words.most_common(12),"excerpts":re.findall(
                r"(?i)\b(?:methods?|results?|findings?|conclusions?)\b[^\n]{0,350}",content)[:6]}
        return {"first":summary(first),"second":summary(second),"scope":"Extracted excerpts only"}
    return {"differences":list(difflib.unified_diff(first.splitlines()[:1200],second.splitlines()[:1200],n=1))[:70],
            "scope":"First 1200 lines of each excerpt"}


def dataset(path):
    rows = csv.reader(io.StringIO(text(path)),delimiter="\t" if path.suffix.lower()==".tsv" else ",")
    names = next(rows,[])[:100]
    fields = [dict(name=n,missing=0,numeric=0) for n in names]
    count = 0
    for row in rows:
        count+=1
        for i,field in enumerate(fields):
            if len(row)<=i or not row[i].strip():
                field["missing"]+=1
                continue
            try:
                v = float(row[i])
            except ValueError:
                continue
            field.update(numeric=field["numeric"]+1,min=min(field.get("min",v),v),max=max(field.get("max",v),v))
    return dict(rows=count,fields=fields)


def system_resources():
    class Memory(ctypes.Structure):
        _fields_ = [("length",ctypes.c_ulong),("load",ctypes.c_ulong),("total",ctypes.c_ulonglong),
                    ("free",ctypes.c_ulonglong),("unused",ctypes.c_ulonglong*5)]
    mem = Memory()
    mem.length = ctypes.sizeof(mem)
    api = ctypes.windll.kernel32
    if not api.GlobalMemoryStatusEx(ctypes.byref(mem)):
        raise OSError("Memory counters unavailable.")
    def sample():
        idle,kernel,user = [ctypes.c_ulonglong() for _ in range(3)]
        if not api.GetSystemTimes(ctypes.byref(idle),ctypes.byref(kernel),ctypes.byref(user)):
            raise OSError("CPU counters unavailable.")
        return idle.value,kernel.value+user.value
    i,t = sample()
    time.sleep(.25)
    idle,total = sample()
    return {"cpu_percent":round(100*(1-(idle-i)/max(total-t,1)),1),"ram_bytes":mem.total,"available_bytes":mem.free}


def execute(root,name,args):
    path = checked(root,args.get("path","."))
    other = checked(root,args.get("other","."))
    files = [checked(root,p) for p in args.get("files",[])]
    if name in ("run_tests","performance_profile","memory_profile","code_coverage","benchmark_compare",
                "simulate_game_logic","git_blame"):
        from host_tools import execute_host
        return execute_host(root,name,args,path,other)
    if name in ("generate_documentation","inspect_api","analyze_complexity","generate_test_cases"):
        return source(name,path)
    if name in ("compare_documents","extract_equations","compare_papers","local_knowledge_search"):
        return documents(name,args,path,other,files)
    if name=="dataset_profile":
        return dataset(path)
    if name=="parse_traceback":
        trace = text(path)[-64000:]
        return {"frames":re.findall(r'File "([^"]+)", line (\d+)([^\n]*)',trace)[-20:],
                "exceptions":re.findall(r"(?m)^[\w.]+(?:Error|Exception|Warning):.*$",trace)[-10:]}
    if name=="validate_output":
        left,right = text(path),text(other)
        return {"equal":left==right,"diff":list(difflib.unified_diff(left.splitlines(),right.splitlines(),n=1))[:40]}
    if name=="monitor_logs":
        with path.open("rb") as log:
            log.seek(max(0,path.stat().st_size-2500))
            tail = log.read(2500)
            time.sleep(2)
            return {"tail":tail.decode(errors="replace"),"new":log.read(4000).decode(errors="replace")}
    if name=="system_resources":
        return system_resources()
    if name=="gpu_monitor":
        app = Path(os.environ["SystemRoot"])/"System32/nvidia-smi.exe"
        report = subprocess.check_output([str(app),"--query-gpu=name,utilization.gpu,memory.total,memory.free","--format=csv"],
                                          timeout=5,creationflags=subprocess.CREATE_NO_WINDOW)
        return {"gpu":report.decode(errors="replace")}
    if name in ("generate_preview","inspect_image","sprite_sheet","compare_screenshots","ocr_image","analyze_layout",
                "collision_test","inspect_3d_model","plot_data"):
        from visual_tools import visual
        target = checked(root,args["output"]) if args.get("output") else None
        return visual(name,args,path,other,files,target)
    from tool_math import compute
    return compute(name,args)


if __name__=="__main__":
    try:
        msg = json.load(sys.stdin.buffer)
        result = execute(Path(msg["root"]),msg["name"],msg["args"])
        output = json.dumps(result,allow_nan=False)
        if len(output)>80000:
            output = json.dumps({"truncated":True,"excerpt":output[:10000]})
        print(output)
    except Exception as exc:
        print(json.dumps({"error":str(exc)[:600] or type(exc).__name__}))
