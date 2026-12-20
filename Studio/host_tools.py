"""Host execution, only after explicit approval and the Global commands gate."""
import contextlib
import cProfile
import dis
import io
import os
from pathlib import Path
import pstats
import runpy
from statistics import median
import subprocess
import sys
import time
import traceback
import tracemalloc
import types
import unittest


class Tail(io.StringIO):
    def write(self,value):
        if self.tell()+len(value)>10000:
            keep = self.getvalue()[-4000:]
            self.seek(0)
            self.truncate()
            super().write(keep)
        return super().write(value[-6000:])


def statements(code):
    result = {n for _,n in dis.findlinestarts(code) if n}
    for child in code.co_consts:
        if isinstance(child,types.CodeType):
            result.update(statements(child))
    return result


def tests(root,path,coverage):
    if not path.is_dir():
        raise ValueError("Choose a directory containing test*.py files.")
    executed,possible = {},{}
    def trace(frame,event,arg):
        code = frame.f_code
        if event=="call":
            file = Path(code.co_filename)
            if not file.is_relative_to(root) or file.suffix!=".py":
                return None
            if file not in possible:
                possible[file] = statements(code)
                executed[file] = set()
        if event=="line":
            file = Path(code.co_filename)
            if file in executed:
                executed[file].add(frame.f_lineno)
        return trace
    try:
        if coverage:
            sys.settrace(trace)
        suite = unittest.defaultTestLoader.discover(str(path))
        runner = unittest.TextTestRunner(stream=sys.stderr,verbosity=2)
        result = runner.run(suite)
    finally:
        sys.settrace(None)
    report = dict(success=result.wasSuccessful() and result.testsRun>0,tests=result.testsRun,
                  failures=len(result.failures),errors=len(result.errors),skipped=len(result.skipped))
    if coverage:
        report["coverage"] = {str(f.relative_to(root)):dict(lines=len(lines),hit=len(lines & executed[f]),
                             missed=sorted(lines-executed[f])[:40]) for f,lines in possible.items()}
    return report


def execute_host(root,name,args,path,other):
    if name=="git_blame":
        source = Path(args["source"]).resolve(strict=True)
        relative = path.relative_to(root)
        if not (source/".git").is_dir() or not (source/relative).resolve().is_relative_to(source):
            raise ValueError("Select a committed file in a Git project.")
        line = args.get("line",1)
        result = subprocess.run(["git","--no-pager","-C",str(source),"blame","--no-textconv",
                                 "-L",f"{line},+40","HEAD","--",relative.as_posix()],
                                capture_output=True,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
        return {"success":result.returncode==0,"output":(result.stdout or result.stderr)[:6000].decode(errors="replace")}
    os.chdir(root)
    sys.path.insert(0,str(root))
    stream = Tail()
    result = {"success":True}
    with contextlib.redirect_stderr(stream),contextlib.redirect_stdout(stream):
        try:
            if name in ("run_tests","code_coverage"):
                result = tests(root,path,name=="code_coverage")
            else:
                targets = [path,other] if name=="benchmark_compare" else [path]
                if any(p.suffix.lower()!=".py" or not p.is_file() for p in targets):
                    raise ValueError("Select Python scripts in the sandbox.")
                def run(file):
                    sys.argv = [str(file)]
                    start = time.perf_counter()
                    try:
                        runpy.run_path(str(file),run_name="__main__")
                    except SystemExit as exc:
                        if exc.code not in (0,None):
                            raise
                    return round((time.perf_counter()-start)*1000,3)
                if name=="benchmark_compare":
                    result["median_ms"] = [median(run(p) for _ in range(3)) for p in targets]
                elif name=="performance_profile":
                    profile = cProfile.Profile()
                    result["elapsed_ms"] = profile.runcall(run,path)
                    out = io.StringIO()
                    pstats.Stats(profile,stream=out).strip_dirs().sort_stats("cumulative").print_stats(20)
                    result["profile"] = out.getvalue()
                elif name=="memory_profile":
                    tracemalloc.start()
                    result["elapsed_ms"] = run(path)
                    result["peak_bytes"] = tracemalloc.get_traced_memory()[1]
                    tracemalloc.stop()
                else:
                    result["elapsed_ms"] = run(path)
        except (Exception,SystemExit):
            result = {"success":False,"error":traceback.format_exc()[-2500:]}
    return {**result,"output":stream.getvalue()[-6000:]}
