"""Process boundary and local transcript storage for Liminal Studio."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import sys
import threading
import time
import uuid

from PyQt5.QtCore import QObject, pyqtSignal
from startup import ollama_url
from identity import data_directory
from skills import read_library
from actions import LIVE

APP = Path(__file__).resolve().parent
DATA = data_directory()
DEFAULT_MODEL = "gemma4:12b"
CONTEXT_SIZES = (8192,16384,32768,65536,131072)


class Runtime(QObject):
    event = pyqtSignal(dict)

    def __init__(self, folder, parent):
        super().__init__(parent)
        self.folder = folder
        self.worker = None

    def start(self):
        if self.worker is None or self.worker.poll() is not None:
            env = dict(os.environ, STUDIO_PYTHON=sys.executable, STUDIO_OLLAMA_URL=ollama_url(),
                       CLINE_DIR=str(self.folder/"sdk"),
                       CLINE_DATA_DIR=str(self.folder/"sdk/data"))
            self.worker = subprocess.Popen(
                [shutil.which("node") or "node", str(APP/"worker.mjs")], cwd=APP, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                creationflags=subprocess.CREATE_NO_WINDOW)
            self.requests = Queue()
            for fn in (self.write_loop, self.read_loop):
                threading.Thread(target=fn, args=(self.worker, self.requests), daemon=True).start()

    def send(self, message):
        self.start()
        self.requests.put(message)

    @staticmethod
    def write_loop(worker, requests):
        try:
            with worker.stdin:
                while (msg := requests.get()) is not None:
                    worker.stdin.write(json.dumps(msg).encode("ascii")+b"\n")
                    worker.stdin.flush()
        except OSError:
            pass

    def read_loop(self, worker, requests):
        # One log per Studio instance. Never copy protocol traffic (chat, prompts,
        # files) into diagnostics. A locked log must not interrupt the reader.
        log = logging.Logger("worker")
        handler = RotatingFileHandler(self.folder/"worker.log",maxBytes=1024*1024,
                                      backupCount=2,encoding="utf-8",delay=True)
        handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
        log.addHandler(handler)
        try:
            with worker.stdout:
                for line in worker.stdout:
                    if not line.startswith(b"STUDIO "):
                        log.warning("%s",line.decode("utf-8","replace").rstrip()[:16384])
                        continue
                    try:
                        event = json.loads(line[7:])
                    except (ValueError,RecursionError):
                        log.warning("Malformed worker event omitted")
                        continue
                    if isinstance(event,dict) and self.worker is worker:
                        self.event.emit(event)
        finally:
            if self.worker is worker:
                log.warning("Worker output closed unexpectedly")
            handler.close()
            requests.put(None)
            if self.worker is worker:
                self.event.emit({"type":"offline","log":str(self.folder/"worker.log")})

    def shutdown(self, children=(), keep=()):
        # Also retire sessions left behind by an earlier interrupted shutdown.
        if children:
            self.start()
        worker, self.worker = self.worker, None
        if worker is not None:
            if children or keep:
                self.requests.put({"op":"retire","ids":list(children),"keep":list(keep)})
            self.requests.put(None)
            try:
                worker.wait(timeout=8 if children or keep else 3)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()
            if children and worker.returncode:
                raise OSError("Cline could not remove all child sessions. Studio will retry on the next exit.")


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class Session:
    def __init__(self, folder="", model=DEFAULT_MODEL, agent=1, *, inherit=None):
        self.agent = agent
        self.parent_id = None
        self.parent_agent = None
        self.batch = None
        self.queued = False
        self.waiting_model = False
        self.outcome = ""
        self.legacy = False
        self.auto_approve = {}
        self.used_online = False
        self.id = uuid.uuid4().hex
        self.folder = folder
        self.model = model
        self.engine = inherit.engine if inherit else "ollama"
        self.engine_models = inherit.engine_models.copy() if inherit else {}
        self.sandboxed = False
        self.used = None
        self.recent_only = False
        self.recent_used = None
        self.context_size = None  # None follows the model default until the first request. Zero means Auto.
        self.limit = None
        self.estimated = False
        self.compressing = False
        self.manual_compression = False
        self.mode = "act"
        self.messages = []
        self.action_details = {}
        self.pending_actions = {}
        self.expanded_actions = set()
        self.draft = ""
        self.attachments = []
        self.shared_frames = []
        self.vision_model = None
        self.vision = None
        self.ready = False
        self.turn = 0
        self.performance = self.sentences = None
        self.preview = ""
        self.preview_step = None
        self.coding = False
        self.reviewing = False
        self.silenced_turn = None
        self.voice_input = None
        self.busy = False
        self.stopping = False
        self.requests = {}
        self.announced = set()
        self.command = None
        self.running_tools = 0
        self.redirect = None
        self.discard_on_stop = False
        self.learn_reply = None
        self.learn_turn = False
        self.unread = False

    @property
    def name(self):
        return f"Agent {self.agent:02}"

    @property
    def reusable_child(self):
        # A queued assignment may have been saved before its first working copy.
        return bool(self.parent_id and (self.sandboxed or (not self.ready and self.outcome=="Ready")))

    @property
    def thinking(self):
        return self.busy and not (self.stopping or self.waiting_model or self.requests or self.command or self.running_tools)

    @property
    def status(self):
        if self.stopping:
            return "Stopping"
        if self.queued:
            return "Queued"
        if self.waiting_model:
            return "Waiting for model"
        if self.batch:
            return "Waiting for children"
        if self.compressing:
            return "Compressing"
        if self.requests:
            return "Needs approval"
        if self.command:
            return "Running command"
        if self.busy and self.running_tools and self.pending_actions:
            _,tool,_ = next(reversed(self.pending_actions.values()))
            return LIVE.get(tool,"Using tools")
        if self.thinking:
            if self.preview:
                return "Coding" if self.coding else "Writing reply"
            if self.reviewing:
                return "Reviewing results"
            return "Thinking"
        if self.busy:
            return "Using tools"
        if self.parent_id:
            return self.outcome or ("Ready" if self.sandboxed else "Archived")
        return "New reply" if self.unread else "Ready"

    @property
    def title(self):
        if self.parent_id:
            return next((" ".join(text.split())[:140] for role,text in reversed(self.messages)
                         if role=="Assignment"),"Child agent")
        return next((" ".join(text.split())[:70] for role, text in self.messages
                     if role=="You"), "New session")

    @property
    def model_key(self):
        return self.model if self.engine=="ollama" else self.engine+":"+self.model

    def save(self, folder):
        data = {key: getattr(self, key) for key in ("id", "agent", "legacy", "folder", "model", "mode",
                                                    "engine", "engine_models",
                                                    "messages", "action_details", "ready", "turn", "sandboxed",
                                                    "recent_only", "recent_used", "context_size", "used_online",
                                                    "used", "limit", "estimated", "parent_id", "parent_agent", "outcome")}
        data["updated"] = time.time()
        path = folder/(self.id + ".json")
        write_json(path, data)

    @classmethod
    def load(cls, path):
        data = json.loads(path.read_text(encoding="utf-8"))
        if uuid.UUID(data["id"]).hex != path.stem:
            raise ValueError("Invalid session ID")
        session = cls(data["folder"], data["model"])
        from providers import NAMES
        session.engine = data.get("engine","ollama")
        if session.engine not in NAMES:
            raise ValueError("Unknown inference engine")
        choices = data.get("engine_models",{})
        if isinstance(choices,dict):
            session.engine_models = {k:v for k,v in choices.items() if k in NAMES and isinstance(v,str)}
        session.agent = data.get("agent")
        session.legacy = session.agent is None or data.get("legacy", False)
        if session.agent is not None and (type(session.agent) is not int or session.agent < 1):
            raise ValueError("Invalid agent number")
        session.id = path.stem
        if data.get("parent_id") is not None:
            parent = data["parent_id"]
            if not isinstance(parent,str) or uuid.UUID(parent).hex != parent or parent == session.id:
                raise ValueError("Invalid parent session.")
            session.parent_id = parent
            session.parent_agent = int(data["parent_agent"])
            session.outcome = data.get("outcome","")
        session.messages = data["messages"]
        if not isinstance(session.messages, list) or not all(
                isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)
                for row in session.messages):
            raise ValueError("Invalid messages")
        details = data.get("action_details",{})
        if isinstance(details,dict):
            session.action_details = {i:details[str(i)] for i,(role,_) in enumerate(session.messages)
                                      if role=="Studio" and isinstance(details.get(str(i)),str)}
        if "used_online" in data:
            session.used_online = data["used_online"] is True
        else:
            # Pre-flag histories only record tool use through Studio's action rows.
            labels = {"Searched the web","Fetched web content","Search the web","Fetch web content",
                      "Search papers","Verify citation","Citation graph","Research timeline","Literature matrix"}
            for role,text in session.messages:
                if role not in ("Studio","Web results"):
                    continue
                title,_,status = text.partition("   /   ")
                if role=="Web results" or (status in ("Approved","Auto-approved")
                                          and title.removesuffix(" failed") in labels):
                    session.used_online = True
                    break
        session.mode = data["mode"]
        session.turn = data["turn"]
        session.ready = data["ready"]
        session.sandboxed = data.get("sandboxed") is True
        session.estimated = data.get("estimated") is True
        session.recent_only = data.get("recent_only") is True
        size = data.get("context_size")
        if type(size) is int and size in (0,*CONTEXT_SIZES):
            session.context_size = size
        for key in ("used", "limit", "recent_used"):
            value = data.get(key)
            if type(value) is int and value > 0:
                setattr(session, key, value)
        return session


def history(folder):
    records = []
    for path in sorted(folder.glob("*.json")):
        try:
            records.append((path.stat().st_mtime_ns, Session.load(path)))
        except (ValueError, OSError, TypeError, KeyError, AttributeError):
            continue
    return [s for _, s in sorted(records, key=lambda row: row[0], reverse=True)]


class Roster:
    """Remember empty agents and legacy assignments without modifying old transcripts."""
    def __init__(self, path, records):
        self.path = path
        self.contexts = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            numbers = data["agents"]
            prior = data["legacy"]
            muted = data.get("muted", [])
            kept = data.get("keptChildren",{})
            tools = data.get("tools", {})
            disabled_approvals = data.get("disabledApprovals", {})
            skills = data.get("skills", {})
            contexts = data.get("contexts")
            if isinstance(contexts,dict):
                self.contexts = {k:v for k,v in contexts.items() if type(v) is int and v in CONTEXT_SIZES}
            split = data.get("splitCommands") is True
            unrestricted = data.get("unrestricted", [])
            if (not isinstance(numbers, list) or not isinstance(prior, dict)
                    or not all(type(n) is int and n > 0 for n in numbers + list(prior.values()))):
                raise ValueError("Invalid agent list")
            # Older rosters included children as permanent agents.
            if not data.get("temporaryChildren"):
                children = {s.agent for s in records if s.parent_id}
                numbers = [n for n in numbers if n not in children]
        except (KeyError, TypeError, ValueError, OSError):
            numbers, prior, muted, tools, unrestricted = [1, 2], {}, [], {}, []
            disabled_approvals = {}
            skills = {}
            kept = {}
            split = True
        self.kept_children = kept if isinstance(kept,dict) else {}
        records = [s for s in records if not s.parent_id]
        self.muted = {n for n in muted if type(n) is int and n in numbers} if isinstance(muted, list) else set()
        self.numbers = set(numbers)
        self.legacy = {}
        taken = {s.agent for s in records if s.agent is not None}
        for s in records:
            if s.agent is None and s.id in prior:
                s.agent = prior[s.id]
                taken.add(s.agent)
        # Keep the first upgrade deterministic even if settings cannot be written.
        candidate = 1
        for s in sorted(records, key=lambda rec: rec.id):
            if s.agent is None:
                while candidate in taken:
                    candidate += 1
                s.agent = candidate
                taken.add(candidate)
            if s.legacy:
                self.legacy[s.id] = s.agent
        self.numbers.update(taken)
        if not self.numbers:
            self.numbers.add(1)
        self.tools = {}
        self.skills = read_library(skills,self.numbers)
        if isinstance(tools, dict):
            for number in self.numbers:
                choices = tools.get(str(number))
                if isinstance(choices, dict):
                    self.tools[number] = {name:mode for name,mode in choices.items()
                                          if mode in ("off","ask","auto","inherit")}
                    saved = disabled_approvals.get(str(number)) if isinstance(disabled_approvals,dict) else None
                    if isinstance(saved,dict):
                        for name,mode in saved.items():
                            if choices.get(name)=="off" and mode in ("ask","auto"):
                                self.tools[number][name] = "off:"+mode
        if not split:
            # The old command rule applied only to the command tool that was selected.
            shell_agents = {n for n in unrestricted if type(n) is int} if isinstance(unrestricted,list) else set()
            for number in self.numbers:
                rules = self.tools.setdefault(number,{})
                if number in shell_agents:
                    rules.setdefault("run_commands","inherit")
                    rules["sandbox_command"] = "off"
                elif "run_commands" in rules:
                    rules["sandbox_command"] = rules.pop("run_commands")

    def save(self):
        # Older versions must still see disabled tools as "off".
        tools,disabled_approvals = {},{}
        for number,rules in self.tools.items():
            if number not in self.numbers or not rules:
                continue
            key = str(number)
            tools[key] = {}
            for name,mode in rules.items():
                state,_,approval = mode.partition(":")
                tools[key][name] = state
                if state=="off" and approval:
                    disabled_approvals.setdefault(key,{})[name] = approval
        write_json(self.path, {"agents": sorted(self.numbers), "legacy": self.legacy,
                               "splitCommands": True, "temporaryChildren": True,
                               "keptChildren": self.kept_children,
                               "contexts":self.contexts,
                               "skills":self.skills,
                               "muted": sorted(self.muted & self.numbers),
                               "tools":tools,"disabledApprovals":disabled_approvals})
