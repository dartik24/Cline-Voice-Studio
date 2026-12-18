"""Process boundary and local transcript storage for Voice Studio."""
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import subprocess
import threading
import time
import uuid

from PyQt5.QtCore import QObject, pyqtSignal

APP = Path(__file__).resolve().parent
DATA = Path(os.environ["LOCALAPPDATA"]) / "ClineVoiceStudio"
DEFAULT_MODEL = "gemma4-12b-32k:latest"


class Runtime(QObject):
    event = pyqtSignal(dict)

    def __init__(self, folder, parent):
        super().__init__(parent)
        self.folder = folder
        self.worker = None

    def start(self):
        if self.worker is None or self.worker.poll() is not None:
            env = dict(os.environ, CLINE_DIR=str(self.folder/"sdk"),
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
        with worker.stdout:
            for line in worker.stdout:
                if line.startswith(b"STUDIO ") and self.worker is worker:
                    try:
                        self.event.emit(json.loads(line[7:]))
                    except ValueError:
                        continue
        requests.put(None)
        if self.worker is worker:
            self.event.emit({"type": "offline"})

    def shutdown(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            self.requests.put(None)
            try:
                worker.wait(timeout=3)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait()


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


class Session:
    def __init__(self, folder="", model=DEFAULT_MODEL, agent=1):
        self.agent = agent
        self.legacy = False
        self.auto_approve = {}
        self.id = uuid.uuid4().hex
        self.folder = folder
        self.model = model
        self.mode = "act"
        self.messages = []
        self.draft = ""
        self.ready = False
        self.turn = 0
        self.busy = False
        self.stopping = False
        self.requests = {}
        self.announced = set()
        self.command = None
        self.running_tools = 0
        self.redirect = None
        self.unread = False

    @property
    def name(self):
        return f"Agent {self.agent:02}"

    @property
    def thinking(self):
        return self.busy and not (self.stopping or self.requests or self.command or self.running_tools)

    @property
    def status(self):
        if self.stopping:
            return "Stopping"
        if self.requests:
            return "Needs approval"
        if self.command:
            return "Running command"
        if self.thinking:
            return "Thinking"
        if self.busy:
            return "Using tools"
        return "New reply" if self.unread else "Ready"

    @property
    def title(self):
        return next((" ".join(text.split())[:70] for role, text in self.messages
                     if role == "You"), "New session")

    def save(self, folder):
        data = {key: getattr(self, key) for key in ("id", "agent", "legacy", "folder", "model", "mode",
                                                    "messages", "ready", "turn")}
        data["updated"] = time.time()
        path = folder/(self.id + ".json")
        write_json(path, data)

    @classmethod
    def load(cls, path):
        data = json.loads(path.read_text(encoding="utf-8"))
        if uuid.UUID(data["id"]).hex != path.stem:
            raise ValueError("Invalid session ID")
        session = cls(data["folder"], data["model"])
        session.agent = data.get("agent")
        session.legacy = session.agent is None or data.get("legacy", False)
        if session.agent is not None and (type(session.agent) is not int or session.agent < 1):
            raise ValueError("Invalid agent number")
        session.id = path.stem
        session.messages = data["messages"]
        if not isinstance(session.messages, list) or not all(
                isinstance(row, list) and len(row) == 2 and all(isinstance(v, str) for v in row)
                for row in session.messages):
            raise ValueError("Invalid messages")
        session.mode = data["mode"]
        session.turn = data["turn"]
        session.ready = data["ready"]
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
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            numbers = data["agents"]
            prior = data["legacy"]
            muted = data.get("muted", [])
            if (not isinstance(numbers, list) or not isinstance(prior, dict)
                    or not all(type(n) is int and n > 0 for n in numbers + list(prior.values()))):
                raise ValueError("Invalid agent list")
        except (KeyError, TypeError, ValueError, OSError):
            numbers, prior, muted = [1, 2], {}, []
        self.muted = {n for n in muted if type(n) is int} if isinstance(muted, list) else set()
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

    def save(self):
        write_json(self.path, {"agents": sorted(self.numbers), "legacy": self.legacy,
                               "muted": sorted(self.muted & self.numbers)})
