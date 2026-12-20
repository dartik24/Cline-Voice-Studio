"""Track the current Cline session and its public replies."""
import json
import os
from pathlib import Path
import re
import time
import threading

ROOT = Path(__file__).resolve().parent.parent
SESSIONS = Path.home() / ".cline/data/sessions"
ACTIVE_STATUSES = ("running", "pending")


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def user_text(msg):
    if msg.get("role") != "user":
        return ""
    for block in msg.get("content", []):
        if block.get("type") == "text":
            value = block.get("text", "")
            match = re.search(r"<user_input\b[^>]*>(.*?)</user_input>", value, re.S)
            return (match.group(1) if match else value).strip()
    return ""


def turn_state(messages):
    """Only the final assistant message is a reply. Earlier text can describe tool calls."""
    pending = {}
    for message in messages:
        for block in message.get("content", []):
            if message.get("role") == "assistant" and block.get("type") == "tool_use":
                pending[block["id"]] = block["name"]
            elif message.get("role") == "user" and block.get("type") == "tool_result":
                pending.pop(block["tool_use_id"], None)
    tool = next(reversed(pending.values()), "")
    text = ""
    if not tool and messages and messages[-1]["role"] == "assistant":
        text = "\n\n".join(block["text"].strip() for block in messages[-1].get("content", [])
                           if block.get("type") == "text" and block["text"].strip())
    return {"text": text, "tool": tool, "final": bool(text)}


def workspace_tasks(pid):
    """Limit startup discovery to this VS Code extension host and workspace."""
    tasks = {}
    for folder in SESSIONS.glob("*"):
        meta = read_json(folder / (folder.name + ".json"))
        if (meta.get("source") == "vscode" and meta.get("pid") == pid
                and meta.get("cwd") and Path(meta["cwd"]) == ROOT
                and meta.get("session_id", folder.name) == folder.name
                and (meta.get("prompt") or "").strip()):
            tasks[folder] = meta
    return tasks


def selected_task(tasks, heading):
    """Cline can append follow-ups to its heading. Never guess between matches."""
    heading = " ".join(heading.split())
    matches = []
    for folder, meta in tasks.items():
        prompt = " ".join(meta["prompt"].split())
        if heading == prompt or heading.startswith(prompt + " "):
            matches.append(folder)
    return matches[0] if len(matches) == 1 else None


class Conversation:
    def __init__(self):
        self.path = None
        self.offset = 0
        self.pending = False
        self.anchor = None

    def attach(self, folder, meta):
        """Restore the last exchange silently, then watch only unfinished work."""
        data = read_json(folder / (folder.name + ".messages.json"))
        if not isinstance(data.get("messages"), list):
            return None
        messages = data["messages"]
        self.path = folder
        self.task_prompt = meta["prompt"].strip()
        anchor = next((i for i in reversed(range(len(messages))) if user_text(messages[i])), -1)
        prompt = user_text(messages[anchor]) if anchor >= 0 else self.task_prompt
        state = turn_state(messages[anchor + 1:])
        self.begin(prompt, meta["pid"])
        self.anchor = anchor
        self.offset = len(messages)
        self.pending = meta.get("status") in ACTIVE_STATUSES and not state["final"]
        return prompt, state["text"] if state["final"] else ""

    def begin(self, prompt, pid):
        self.started = time.time()
        self.prompt = prompt
        self.pid = pid
        self.pending = True
        if self.path is None:
            self.previous = set(SESSIONS.glob("*"))
        self.anchor = None
        self.stamp = None

    def redirect(self, prompt):
        # Ignore replies to the interrupted instruction, even if both prompts match.
        self.offset = self.anchor + 1
        self.begin(prompt, self.pid)

    def find_session(self):
        for folder in SESSIONS.glob("*"):
            if folder in self.previous or not folder.is_dir():
                continue
            meta = read_json(folder / (folder.name + ".json"))
            if (meta.get("pid") == self.pid and meta.get("source") == "vscode"
                    and Path(meta.get("cwd", "")) == ROOT and meta.get("cwd")
                    and meta.get("prompt", "").strip() == self.prompt):
                self.task_prompt = self.prompt
                self.path = folder
                return

    def poll(self):
        if not self.pending:
            return
        if self.path is None:
            self.find_session()
            if self.path is None:
                return
        prefix = self.path / self.path.name
        meta_path = Path(str(prefix) + ".json")
        log_path = Path(str(prefix) + ".messages.json")
        try:
            stamp = (meta_path.stat().st_mtime_ns, log_path.stat().st_mtime_ns)
        except OSError:
            return
        if stamp == self.stamp:
            return
        meta = read_json(meta_path)
        data = read_json(log_path)
        if not meta or not data:
            return
        messages = data.get("messages", [])
        if self.anchor is None:
            for i in range(self.offset, len(messages)):
                if user_text(messages[i]) == self.prompt:
                    self.anchor = i
                    break
        self.stamp = stamp
        stopped = meta.get("status") in ("cancelled", "failed", "error")
        if self.anchor is None and not stopped:
            return
        state = turn_state([] if self.anchor is None else messages[self.anchor + 1:])
        state["status"] = meta.get("status")
        if state["final"] or stopped:
            self.offset = len(messages)
            self.pending = False
        return state


def capture(stop, level, transcribing, on_speech=None, *, silence_frames=30, raw_audio=False, endpoint=None):
    """Use the same frame duration, speech detector and silence interval as WhisperWriter."""
    import numpy as np
    import sounddevice as sd
    import webrtcvad
    from collections import deque

    vad = webrtcvad.Vad(2)
    lead = deque(maxlen=12)
    audio = []
    silent = voiced = 0
    with sd.RawInputStream(samplerate=16000, channels=1, dtype="int16", blocksize=480) as mic:
        for n in range(3000):
            if stop.is_set():
                return ""
            frame = bytes(mic.read(480)[0])
            level(min(1, float(np.abs(np.frombuffer(frame, np.int16)).mean()) / 1700))
            speech = n > 4 and vad.is_speech(frame, 16000)
            if speech and endpoint is not None:
                endpoint(time.perf_counter())
            if not audio:
                lead.append(frame)
                voiced = voiced + 1 if speech else 0
                if voiced >= 4:
                    audio.extend(lead)
                    if on_speech is not None:
                        on_speech()
                elif n >= 330:
                    return ""
            else:
                audio.append(frame)
                silent = 0 if speech else silent + 1
                if silent >= silence_frames:
                    break
    if stop.is_set() or not audio:
        return ""
    transcribing()
    pcm = b"".join(audio)
    return pcm if raw_audio else decode_pcm(pcm)


def decode_pcm(pcm):
    import numpy as np
    return decode(np.frombuffer(pcm, dtype=np.int16).astype("float32") / 32768)


_model = None
_model_lock = threading.Lock()


def load_whisper():
    global _model
    with _model_lock:
        if _model is None:
            os.environ["HF_HUB_OFFLINE"] = "1"
            from whisper_model import verified_model
            path = verified_model()
            from faster_whisper import WhisperModel
            _model = WhisperModel(path, device="cpu", compute_type="int8",
                                  local_files_only=True)
        return _model


def decode(samples):
    model = load_whisper()
    # Leave at least a second of padding. Set this on every call because some
    # faster-whisper versions keep the last window on the feature extractor.
    window = min(30, max(5, (len(samples)+15999)//16000 + 1))

    def transcribe(seconds):
        segments, _ = model.transcribe(samples, language="en", vad_filter=True,
                                       beam_size=3, chunk_length=seconds)
        return "".join(s.text for s in segments).strip()

    try:
        return transcribe(window)
    except (ValueError, RuntimeError):
        if window == 30:
            raise
        # Older encoders may require the full input shape.
        return transcribe(30)
