"""Local inference catalogues and servers started by this Studio process."""
from http.client import HTTPConnection, HTTPException
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import NamedTuple
from urllib.parse import urlsplit

NAMES = {"ollama":"Ollama","basalt":"Basalt","lmstudio":"LM Studio","vllm":"vLLM"}
BASALT_KV = {"global":"Use global preference","default":"Pack default","fp16":"FP16","int8":"INT8",
             "nvfp4":"NVFP4","fp8":"FP8","k8v4":"K8V4   /   Hybrid","k8v5":"K8V5   /   Experimental"}
POLICY = {
    "timeout": (0,120,300,600,1200),
    "keep": (None,0,120,300,900,1800,3600,-1),
    "limit": (0,1,2,3,4),
    "cache": (0,16,8,4),
}


def policy_values(raw):
    return {key:raw[key] if isinstance(raw,dict) and key in raw and
            (type(raw[key]) is int or raw[key] is None) and raw[key] in choices else choices[0]
            for key,choices in POLICY.items()}


def cache_format(engine,bits,model=""):
    if engine=="ollama":
        return {16:"f16",8:"q8_0",4:"q4_0"}.get(bits)
    if engine=="vllm":
        return {16:"float16",8:"fp8"}.get(bits)
    if engine=="basalt":
        # Basalt rejects unsupported formats. Other architectures can have
        # entirely different KV layouts, even for packs with the same bit depth.
        qwen = model.lower().startswith(("qwen4-35b","qwen3.8-","qwen3.6-35b"))
        if qwen:
            return {16:"fp16",8:"int8",4:"nvfp4"}.get(bits,"int8")
        return "fp16" if bits==16 and model.lower().startswith(("gemma4","deepseek")) else None

HIDDEN = subprocess.CREATE_NO_WINDOW
SYSTEM = Path(os.environ["SystemRoot"])/"System32"


def defaults():
    installations = sorted(Path.home().glob("basalt-v*-windows-x64/bin/basalt.exe"),reverse=True)
    exe = installations[0] if installations else None
    return {
        "basalt":dict(port=8080,auto=True,exe=str(exe or ""),
                      folder=str(exe.parent.parent/"models") if exe else "",context=32768,kv="global",reserve=0),
        "lmstudio":dict(port=1234,auto=True,exe=shutil.which("lms.exe") or
                        str(Path.home()/".lmstudio/bin/lms.exe")),
        "vllm":dict(port=8000,auto=True,exe="vllm",model="",parser="",context=32768,vision=False)
    }


def request(port,path,body=None,*,timeout=3,host="127.0.0.1"):
    # No proxies or redirects. Never let a model listing select another host.
    conn = HTTPConnection(host,port,timeout=timeout)
    try:
        conn.request("GET" if body is None else "POST",path,
                     None if body is None else json.dumps(body),{"Content-Type":"application/json"})
        response = conn.getresponse()
        if response.status==503:
            raise ConnectionError("Server is still loading. Refresh in a moment.")
        if response.status!=200:
            raise OSError(f"HTTP {response.status} at 127.0.0.1:{port}{path}")
        raw = response.read(4*1024*1024+1)
        if len(raw)>4*1024*1024:
            raise ValueError("Model list too large.")
        return json.loads(raw)
    finally:
        conn.close()


def models(engine,payload):
    lm = engine=="lmstudio" and isinstance(payload,dict) and "models" in payload
    rows = payload.get("models" if lm else "data") if isinstance(payload,dict) else None
    if not isinstance(rows,list):
        raise ValueError("Unexpected model catalogue. Check the server port.")
    result = {}
    for row in rows:
        if not isinstance(row,dict) or (lm and row.get("type")!="llm"):
            continue
        name = row.get("key" if lm else "id")
        if not isinstance(name,str) or not name.strip() or "://" in name or len(name)>512:
            continue
        instances = row.get("loaded_instances") or []
        config = instances[0].get("config",{}) if instances else {}
        limit = (config.get("context_length") or row.get("context_length") or row.get("max_model_len")
                 or row.get("max_context_length") or (row.get("meta") or {}).get("n_ctx"))
        vision = ((row.get("capabilities") or {}).get("vision") is True or
                  "image" in ((row.get("architecture") or {}).get("input_modalities") or []))
        status = (row.get("status") or {}).get("value") if isinstance(row.get("status"),dict) else None
        result[name] = dict(limit=limit if type(limit) is int and limit>0 else None,vision=vision,
                            status=status or ("installed" if lm and not instances else "available"))
    return result


class Owned(NamedTuple):
    process: object
    config: dict
    model: str
    lm_pid: int | None = None
    started_daemon: bool = False


def terminate_tree(process):
    """The retained Popen handle identifies the server Studio started."""
    if process.poll() is not None:
        return
    result = subprocess.run([str(SYSTEM/"taskkill.exe"),"/PID",str(process.pid),"/T","/F"],
                            creationflags=HIDDEN,capture_output=True,timeout=10)
    if result.returncode and process.poll() is None:
        raise OSError(f"Could not stop server process {process.pid} and its children.")


# Run in the default WSL distribution. Holding stdin lets the launcher signal
# only the process group it created, even if the Windows client closes.
WSL_SERVER = """
import os, select, signal, subprocess, sys, time
os.environ["HF_HUB_OFFLINE"]="1"
proc = subprocess.Popen(sys.argv[1:],stdin=subprocess.DEVNULL,start_new_session=True)
while proc.poll() is None:
    if not select.select([0],[],[],0.25)[0]:
        continue
    try:
        os.killpg(proc.pid,signal.SIGTERM)
        deadline=time.monotonic()+8
        while time.monotonic()<deadline:
            proc.poll()
            os.killpg(proc.pid,0)
            time.sleep(0.1)
        # A model worker may outlive the group leader.
        os.killpg(proc.pid,signal.SIGKILL)
    except ProcessLookupError:
        pass
    break
sys.exit(proc.wait())
"""


def lms(config,*args):
    output = subprocess.run([config["exe"],*args],timeout=35,check=True,capture_output=True,
                            creationflags=HIDDEN,stdin=subprocess.DEVNULL)
    return output.stdout


def _lms_status(config,component,*options):
    status = json.loads(lms(config,component,"status","--json",*options))
    if not isinstance(status,dict):
        raise ValueError(f"Unexpected LM Studio {component} status.")
    return status


def lm_status(config):
    return _lms_status(config,"server","--quiet")


def daemon_status(config):
    return _lms_status(config,"daemon")


class Pool:
    def __init__(self,folder):
        self.folder = folder
        self.path = folder/"providers.json"
        self.settings = defaults()
        self.policy = policy_values({})
        self.owned = {}
        self.resident = {}
        self.fresh = set()
        self.parked = set()
        self.instances = {}
        self.ollama_url = None
        self.lock = threading.RLock()
        self.cancel = threading.Event()
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.policy = policy_values(saved.get("global"))
            for name,settings in self.settings.items():
                for key,default in settings.items():
                    value = saved.get(name,{}).get(key)
                    if (type(value) is type(default) and (key!="port" or 0<value<=65535)
                            and (key!="kv" or value in BASALT_KV)
                            and (key!="reserve" or 0<=value<=65536)
                            and (key!="context" or 2048<=value<=1048576)):
                        settings[key] = value
        except (OSError,ValueError,AttributeError):
            pass

    def forget(self,name):
        for key in list(self.resident):
            if key[0]==name:
                self.resident.pop(key,None)
                self.fresh.discard(key)
        self.parked.discard(name)

    def expired(self,now,protected):
        keep = self.policy["keep"]
        if keep is None or keep<0:
            return []
        # "After use" starts with the first request, not the catalogue probe.
        return [key for key,last in self.resident.items() if key not in protected
                and now-last>=keep and (keep or key not in self.fresh)]

    def release(self,key):
        name,model = key
        if name=="ollama" and self.ollama_url:
            url = urlsplit(self.ollama_url)
            request(url.port or 80,"/api/generate",{"model":model,"keep_alive":0},
                    host=url.hostname,timeout=15)
        elif name=="lmstudio" and key in self.instances:
            cfg = self.owned[name].config
            request(cfg["port"],"/api/v1/models/unload",{"instance_id":self.instances[key]},timeout=15)
            self.instances.pop(key)
        elif name in ("basalt","vllm") and name in self.owned:
            # These services have one model per process. Retain the catalogue
            # and bring that process back before the next request.
            self.stop(name)
            self.parked.add(name)
        self.resident.pop(key,None)

    def make_room(self,protected,additional=1):
        limit = self.policy["limit"]
        if not limit:
            return
        need = len(self.resident)+additional-limit
        if need<=0:
            return
        idle = sorted((key for key in self.resident if key not in protected),key=self.resident.get)
        if len(idle)<need:
            raise OSError("Model limit reached. Other models are busy. Wait or raise the limit in Global settings.")
        for victim in idle[:need]:
            self.release(victim)

    def prepare(self,key,protected):
        name,model = key
        if key not in self.resident:
            if name=="lmstudio":
                if name not in self.owned:
                    return
                cfg = self.owned[name].config
                try:
                    rows = request(cfg["port"],"/api/v1/models")["models"]
                except OSError as exc:
                    if "HTTP 404" in str(exc):
                        return  # Older servers only support just-in-time loading.
                    raise
                if any(r.get("key")==model and r.get("loaded_instances") for r in rows):
                    return  # A model loaded in the desktop app belongs to the user.
            self.make_room(protected)
            if name=="lmstudio":
                data = request(cfg["port"],"/api/v1/models/load",{"model":model},
                               timeout=self.policy["timeout"] or 180)
                self.instances[key] = data["instance_id"]
            elif name in self.parked:
                rows = self.connect(name,model)
                if model not in rows:
                    raise OSError(f"{model} is no longer available. Refresh the model list.")
                self.parked.discard(name)
                if name not in self.owned:
                    return
        self.touch(key)

    def touch(self,key):
        self.fresh.discard(key)
        self.resident[key] = time.monotonic()

    def packs(self):
        directory = self.settings["basalt"]["folder"]
        if not directory:
            return {}
        return {p.stem:p for p in sorted(Path(directory).glob("*.basalt"))
                if p.is_file() and p.stat().st_size and not p.is_symlink()}

    def discover(self,name):
        cfg = self.settings[name]
        if name=="lmstudio":
            try:
                return models(name,request(cfg["port"],"/api/v1/models"))
            except OSError as exc:
                if "HTTP 404" not in str(exc):
                    raise
        rows = models(name,request(cfg["port"],"/v1/models"))
        if name=="vllm" and cfg["vision"]:
            for row in rows.values():
                row["vision"] = True
        return rows

    def launch_config(self,name,model):
        cfg = self.settings[name].copy()
        cfg["cache"] = cache_format(name,self.policy["cache"],model)
        if name=="basalt" and cfg["kv"]!="global":
            cfg["cache"] = None if cfg["kv"]=="default" else cfg["kv"]
        return cfg

    def launch(self,name,model,before_launch=None):
        cfg = self.launch_config(name,model)
        port = str(cfg["port"])
        if name=="lmstudio":
            exe = Path(cfg["exe"])
            if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower()!=".exe":
                raise OSError("Choose lms.exe in Settings or start LM Studio's local server.")
            status = daemon_status(cfg)
            started = status.get("status")=="not-running"
            if started:
                lms(cfg,"daemon","up")
                status = daemon_status(cfg)
            pid = status.get("pid")
            if status.get("status")!="running" or type(pid) is not int or pid<=0:
                raise OSError("Could not identify LM Studio. Start its API server manually.")
            started = started and status.get("isDaemon") is True
            try:
                if lm_status(cfg).get("running") is not False:
                    raise OSError("LM Studio is already serving. Check its port in Settings.")
                lms(cfg,"server","start","--bind","127.0.0.1","--port",port)
            except Exception:
                if started and daemon_status(cfg).get("pid")==pid:
                    lms(cfg,"daemon","down")
                raise
            self.owned[name] = Owned(None,cfg,"",pid,started)
            return
        if name=="basalt":
            packs = self.packs()
            if not packs:
                raise OSError("No completed .basalt files. Check the models folder in Settings or refresh after download.")
            if not model:
                model = next(iter(packs))
            if model not in packs:
                raise OSError("The selected Basalt pack is missing. Check Settings.")
            cfg = self.launch_config(name,model)
            exe = Path(cfg["exe"])
            if not exe.is_absolute() or not exe.is_file() or exe.suffix.lower()!=".exe":
                raise OSError("Choose the Basalt server executable in Settings.")
            cwd = exe.parent.parent if exe.parent.name.lower()=="bin" else exe.parent
            launch = self.folder/"basalt-server.json"
            entry = {"model":str(packs[model].resolve()),"alias":model,"gpu":0,"max-context":cfg["context"]}
            if cfg["cache"]:
                entry["kv"] = cfg["cache"]
            if cfg["reserve"]:
                entry["vram-reserve-mib"] = cfg["reserve"]
            launch.write_text(json.dumps({"version":2,"models":[entry],
                "server":{"host":"127.0.0.1","port":cfg["port"]}}),encoding="utf-8")
            args = [str(exe),"serve","--config",str(launch)]
        else:
            if not cfg["model"].startswith("/") or not cfg["exe"]:
                raise OSError("Choose an installed vLLM model path in Settings or start a local vLLM server.")
            cwd = self.folder
            args = [str(SYSTEM/"wsl.exe"),"--exec","python3","-c",WSL_SERVER,cfg["exe"],"serve",cfg["model"],
                    "--host","127.0.0.1","--port",port,"--max-model-len",str(cfg["context"])]
            if cfg["parser"]:
                args.extend(["--enable-auto-tool-choice","--tool-call-parser",cfg["parser"]])
            if cfg["cache"]:
                args.extend(["--kv-cache-dtype",cfg["cache"]])
        if before_launch:
            before_launch()
        with (self.folder/(name+"-startup.log")).open("wb") as log:
            process = subprocess.Popen(args,cwd=cwd,stdin=subprocess.PIPE,stdout=log,stderr=subprocess.STDOUT,
                                       creationflags=HIDDEN,env=dict(os.environ,HF_HUB_OFFLINE="1"))
        self.owned[name] = Owned(process,cfg,model)

    def connect(self,name,model,before_launch=None):
        cfg = self.settings[name]
        owned = self.owned.get(name)
        if owned and owned.process and owned.process.poll() is not None:
            self.owned.pop(name)
            self.forget(name)
            owned = None
        if owned and (owned.config!=self.launch_config(name,model or owned.model) or
                      (name=="basalt" and model and owned.model!=model)):
            self.stop(name)
        try:
            return self.discover(name)
        except ConnectionRefusedError:
            if not cfg["auto"]:
                raise OSError(f"Start {NAMES[name]} on port {cfg['port']} or enable automatic startup in Settings.")
        self.stop(name)
        if self.cancel.is_set():
            raise OSError("Engine startup cancelled.")
        self.launch(name,model,before_launch)
        try:
            timeout = self.policy["timeout"] or 180
            deadline = time.monotonic()+timeout
            while not self.cancel.wait(.45):
                process = self.owned[name].process
                if process and process.poll() is not None:
                    raise OSError(f"{NAMES[name]} exited. Check {self.folder/(name+'-startup.log')}")
                try:
                    rows = self.discover(name)
                    if name=="lmstudio" or any(row["status"]!="loading" for row in rows.values()):
                        if name!="lmstudio":
                            current = self.owned[name].model if name=="basalt" else next(iter(rows))
                            self.resident[name,current] = time.monotonic()
                            self.fresh.add((name,current))
                        return rows
                except (ConnectionError,HTTPException,TimeoutError):
                    pass
                if time.monotonic()>deadline:
                    raise OSError(f"{NAMES[name]} did not become ready within {timeout//60} minutes.")
            raise OSError("Engine startup cancelled.")
        except Exception:
            self.stop(name)
            raise

    def stop(self,name):
        owned = self.owned.get(name)
        if not owned:
            return
        proc,cfg = owned.process,owned.config
        unload_error = None
        if name=="lmstudio":
            current = daemon_status(cfg)
            # A later desktop or daemon process may have reused the same port.
            if owned.lm_pid and current.get("pid")==owned.lm_pid:
                status = lm_status(cfg)
                running = status.get("running")
                same_server = running and status.get("port")==cfg["port"]
                try:
                    if same_server:
                        try:
                            for key in list(self.instances):
                                try:
                                    self.release(key)
                                except (OSError,ValueError,HTTPException) as exc:
                                    # Still release other models before closing the API.
                                    unload_error = exc
                        finally:
                            lms(cfg,"server","stop")
                finally:
                    if (owned.started_daemon and current.get("isDaemon") is True
                            and (same_server or running is False)):
                        lms(cfg,"daemon","down")
            self.instances.clear()
        elif proc.poll() is None:
            if name=="vllm":
                proc.stdin.close()
            else:
                terminate_tree(proc)
            proc.wait(timeout=12)
        self.owned.pop(name,None)
        self.forget(name)
        if unload_error:
            raise OSError(f"Model unload failed. {unload_error}") from unload_error
