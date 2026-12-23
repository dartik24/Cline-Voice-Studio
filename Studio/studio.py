"""Windows desktop client for independent local Cline SDK sessions."""
import html
import json
import os
import sqlite3
import shutil
import subprocess
from pathlib import Path
import sys
import threading
from time import perf_counter
from collections import deque
from typing import NamedTuple

from PyQt5.QtCore import Qt, QDir, QEvent, QLockFile, QTimer, pyqtSignal
from PyQt5.QtGui import QIcon, QPalette
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
                             QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                             QVBoxLayout, QWidget)

from engine import APP, DATA, DEFAULT_MODEL, CONTEXT_SIZES, Runtime, Session, Roster, history, write_json
from permissions import AgentTools, TOOLS, READ_ONLY, allowed, load_defaults, tool_enabled
from permissions import EXTRA, HOST, KINDS, MANUAL, ONLINE_NOTICE, ONLINE_REVIEW
from startup import Ollama, can_start, focus_window
from engine_menu import EngineDialog
from inference import Inference
from providers import NAMES
from identity import TITLE, set_taskbar_identity, shell_icon
from workspaces import MergeReview, discard, forget_copy, keep_copy
from memory import Memory, command, project_save_requested, project_summary
from memory_dialog import MemoryDialog
from actions import COMPLETED, describe
from attachments import FILTER, MAX_FILES, picture, prepare_file
from transcription import Whisper
from performance import Performance, Turn
from live_text import LiveLog
from window_capture import share_window
from visual_tools import compare
from skills import SkillsDialog, selected as selected_skills

# Reuse the working audio stack without starting the VS Code client.
sys.path.insert(0, str(APP.parent/"Avatar"))
from spoken import speech_text, Sentences
from conversation import capture
from orbit import Orbit
from dot_matrix import ACCENT, MUTED, PixelListDelegate, agent_icon, elide, pixel_title
from narration import Narrator

VOICE_STATUS = "Local Whisper   /   Piper speech with Windows fallback"


class VoiceLine(NamedTuple):
    agent: int
    sid: str
    text: str
    kind: str = "report"
    key: str = ""
    turn: int = 0


# Short fixed phrases keep private filenames, commands and tool output out of speech.
APPROVALS = {
    "capture_window":"share a window", "capture_region":"share part of a window",
    "capture_sequence":"share three frames", "run_tests":"run tests with Windows permissions",
    "performance_profile":"profile a Python script", "memory_profile":"measure Python memory use",
    "code_coverage":"run tests for coverage", "simulate_game_logic":"run a game simulation",
    "benchmark_compare":"run a benchmark", "git_blame":"read the original Git history",
    "checkpoint":"save a checkpoint", "rollback":"restore the sandbox checkpoint",
    "search_papers":"search academic papers", "memory_search":"search saved notes",
    "agent_consult":"ask another agent", "model_compare":"compare two models",
    "load_skill": "load skill instructions",
    "delete_children": "delete child agents and discard their unmerged work",
    "delegate_tasks": "delegate tasks to child agents",
    "read_pdf": "read a PDF", "read_document": "read a document", "read_spreadsheet": "read a spreadsheet",
    "read_files": "read files", "search_codebase": "search the code",
    "editor": "edit files", "apply_patch": "apply a patch",
    "run_commands": "run a global command", "fetch_web_content": "open a web page",
    "sandbox_command": "run a sandbox command",
    "web_search": "search the web",
}
ACTIVITIES = {
    "read_pdf": "inspection", "read_document": "inspection", "read_spreadsheet": "inspection",
    "read_files": "inspection", "search_codebase": "inspection",
    "editor": "editing", "apply_patch": "editing",
    "run_commands": "command", "sandbox_command": "command", "fetch_web_content": "web", "web_search": "web",
}
UPDATES = {
    "inspection": ("checked the files", "file check failed"),
    "editing": ("updated files", "edit failed"),
    "command": ("ran a command", "command failed"),
    "web": ("checked the web", "web request failed"),
}


class Composer(QPlainTextEdit):
    submit = pyqtSignal()
    attach = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.setAcceptDrops(True)
        self.setProperty("fileDrag",False)

    def highlight_drop(self, active):
        if active != self.property("fileDrag"):
            self.setProperty("fileDrag",active)
            self.style().unpolish(self)
            self.style().polish(self)
            self.viewport().update()

    def file_drag(self, event):
        # Explorer may propose Move. Attaching a file must never transfer ownership.
        if not any(url.isLocalFile() for url in event.mimeData().urls()):
            return False
        if not self.isReadOnly() and event.possibleActions() & Qt.CopyAction:
            event.setDropAction(Qt.CopyAction)
            event.accept()
        else:
            event.ignore()
        return True

    def dragEnterEvent(self,event):
        if self.file_drag(event):
            self.highlight_drop(event.isAccepted())
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self,event):
        if not self.file_drag(event):
            super().dragMoveEvent(event)

    def dragLeaveEvent(self,event):
        self.highlight_drop(False)
        super().dragLeaveEvent(event)

    def dropEvent(self,event):
        self.highlight_drop(False)
        if not self.file_drag(event):
            super().dropEvent(event)
        elif event.isAccepted():
            self.insertFromMimeData(event.mimeData())

    def canInsertFromMimeData(self, data):
        return data.hasImage() or any(url.isLocalFile() for url in data.urls()) or super().canInsertFromMimeData(data)

    def insertFromMimeData(self, data):
        paths = [url.toLocalFile() for url in data.urls() if url.isLocalFile()]
        if paths:
            self.attach.emit(paths)
        elif data.hasImage():
            self.attach.emit([data.imageData()])
        else:
            super().insertFromMimeData(data)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Enter, Qt.Key_Return) and not event.modifiers():
            self.submit.emit()
        else:
            super().keyPressEvent(event)


def button(text, action, name=""):
    b = QPushButton(text, objectName=name)
    b.clicked.connect(lambda checked=False: action())
    b.setCursor(Qt.PointingHandCursor)
    b.setFocusPolicy(Qt.NoFocus)
    return b


def label(text, name=""):
    widget = QLabel(text, objectName=name)
    widget.setTextFormat(Qt.PlainText)
    return widget


class Studio(QWidget,Inference):
    connection_result = pyqtSignal(object)
    model_result = pyqtSignal(object)
    gpu_reading = pyqtSignal(int,int)
    recorded = pyqtSignal(object, str)
    volume = pyqtSignal(float)
    decoding = pyqtSignal()
    detected = pyqtSignal(object)

    def __init__(self, data=DATA, runtime=Runtime, speaker=Narrator, discover=True):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(shell_icon(data))))
        self.starting = discover
        self.resize(1190, 830)
        self.setMinimumSize(1030, 700)
        QDir.setSearchPaths("studio",[str(APP)])
        self.setStyleSheet((APP/"studio.qss").read_text(encoding="utf-8"))
        self.default_workspace = APP.parent/"task"
        if (APP/"release.txt").is_file():
            self.default_workspace = data/"projects"/"Starter"
            self.default_workspace.mkdir(parents=True,exist_ok=True)
        self.history_dir = data/"history"
        self.history_dir.mkdir(parents=True, exist_ok=True)
        self.memory = Memory(data)
        self.pending_summaries = {}
        self.memory_timer = QTimer(self)
        self.memory_timer.setInterval(60*60*1000)
        self.memory_timer.timeout.connect(self.maintain_memory)
        self.memory_timer.start()
        self.runtime = runtime(data, self)
        self.runtime.event.connect(self.receive)
        self.speech = speaker(self)
        self.speech.finished.connect(self.spoken)
        self.speech.timing.connect(self.playback_timing)
        self.current_line = None
        self.endpoint = self.decode_start = None
        self.audio = deque()
        self.speaking = self.playing_id = None
        self.recording = None
        self.cancel_recording = None
        self.transcribing = False
        self.settings_path = data/"auto-approve.json"
        self.defaults = load_defaults(self.settings_path)
        self.catalog = None
        self.sessions = []
        self.deleting = None
        self.child_deletion = None
        self.file_job = None
        self.delete_timer = QTimer(self)
        self.delete_timer.setSingleShot(True)
        self.delete_timer.timeout.connect(lambda: self.delete_failed("Cline did not respond in time."))
        self.index = 0
        self.hover_index = -1
        self.vram = 0
        self.free_vram = None
        self.ollama = Ollama(self,data/"engine.json")
        self.ollama.finished.connect(self.models_loaded)
        self.init_inference(data)
        self.applying_engine = False
        self.build()
        self.whisper = Whisper(self)
        self.whisper.completed.connect(self.finish_recording)
        self.whisper.unavailable.connect(self.footer.setText)
        self.recorded.connect(self.finish_recording)
        self.volume.connect(lambda n: setattr(self.orb, "level", n))
        self.decoding.connect(self.begin_decode)
        self.detected.connect(self.interrupt_speech)
        self.load_history()
        self.memory.reconcile(data, {s.agent for s in self.sessions})
        self.select(0)
        if self.roster.legacy:
            self.save_roster()
        QApplication.instance().installEventFilter(self)
        if discover:
            self.gpu_reading.connect(self.update_gpu)
            self.gpu_timer = QTimer(self)
            self.gpu_timer.setInterval(30000)
            self.gpu_timer.timeout.connect(self.check_gpu)
            if shutil.which("nvidia-smi"):
                self.gpu_timer.start()
                self.check_gpu()
            self.discover_engines = True
            self.starting = False
            self.refresh_provider()
            QTimer.singleShot(0, self.warm_start)

    def check_gpu(self):
        def probe():
            try:
                raw = subprocess.check_output(["nvidia-smi","--query-gpu=memory.total,memory.free",
                    "--format=csv,noheader,nounits"], timeout=4, text=True,
                    stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
                total,free = map(int,raw.splitlines()[0].split(","))
                self.gpu_reading.emit(total,free)
            except (OSError,ValueError,IndexError,RuntimeError,subprocess.SubprocessError):
                pass
        threading.Thread(target=probe,daemon=True).start()

    def update_gpu(self,total,free):
        self.vram = total
        self.free_vram = free
        self.gpu.setText(f"GPU {free/1024:.1f}/{total/1024:.0f} GiB free")
        self.gpu.setStyleSheet("color:#843821" if free<1536 else "")
        self.gpu.setToolTip("Low GPU memory. Additional models may run partly on CPU." if free<1536
                            else "Free and total memory on the first NVIDIA GPU. Refreshed every 30 seconds.")

    def warm_start(self):
        if not self.isVisible():
            return
        try:
            self.runtime.start()
        except OSError:
            pass  # The normal send path retries and reports the error.
        self.whisper.start()
        if isinstance(self.speech,Narrator):
            self.speech.start()

    @property
    def active(self):
        return self.sessions[self.index]

    def build(self):
        page = QHBoxLayout(self)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        rail = QFrame(objectName="rail")
        rail.setFixedWidth(386)
        page.addWidget(rail)
        side = QVBoxLayout(rail)
        side.setContentsMargins(18, 22, 18, 20)
        side.setSpacing(9)
        brand = QHBoxLayout()
        brand.setSpacing(6)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(32, 32))
        brand.addWidget(logo)
        title = label("", "brand")
        pixel_title(title,TITLE,brand=True)
        brand.addWidget(title,1)
        self.memory_button = button("Memory", self.show_memory,"compact")
        brand.addWidget(self.memory_button)
        self.settings_button = button("Settings",self.show_settings,"compact")
        self.settings_button.setToolTip("Inference engines and startup settings for all agents")
        brand.addWidget(self.settings_button)
        side.addLayout(brand)
        stats = QHBoxLayout()
        stats.addWidget(label("CLINE / LOCAL SDK", "eyebrow"))
        stats.addStretch()
        self.gpu = label("", "soft")
        stats.addWidget(self.gpu)
        side.addLayout(stats)
        self.orb = Orbit()
        self.orb.selected.connect(self.select)
        self.orb.hovered.connect(self.hover)
        self.orb.clicked.connect(self.talk)
        self.orb.menu_requested.connect(self.agent_menu)
        side.addWidget(self.orb, 5)
        self.audio_status = label("Voice ready", "soft")
        self.audio_status.setAlignment(Qt.AlignCenter)
        side.addWidget(self.audio_status)
        self.performance = Performance()
        self.performance.toggle.toggled.connect(lambda opened:self.orb.setMinimumHeight(190 if opened else 300))
        side.addWidget(self.performance)
        side.addSpacing(8)
        buttons = QHBoxLayout()
        self.add_button = button("+ Agent", self.add_agent)
        self.new_button = button("New session", self.new)
        buttons.addWidget(self.add_button)
        buttons.addWidget(self.new_button)
        self.manage = button("Manage", self.manage_active)
        self.manage.setToolTip("Delete the current chat or this agent and its chats")
        buttons.addWidget(self.manage)
        side.addLayout(buttons)
        side.addSpacing(9)
        side.addWidget(label("RECENT SESSIONS", "eyebrow"))
        self.recent = QListWidget()
        self.recent.setItemDelegate(PixelListDelegate(self.recent))
        self.recent.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.recent.itemClicked.connect(self.restore)
        self.recent.setContextMenuPolicy(Qt.CustomContextMenu)
        self.recent.customContextMenuRequested.connect(self.history_menu)
        self.recent.setMinimumHeight(72)
        self.recent.setTextElideMode(Qt.ElideRight)
        side.addWidget(self.recent, 2)

        main = QVBoxLayout()
        main.setContentsMargins(26, 22, 26, 20)
        main.setSpacing(12)
        page.addLayout(main, 1)
        top = QHBoxLayout()
        self.heading = label("", "heading")
        top.addWidget(self.heading)
        self.status = label("", "status")
        self.status.setWordWrap(True)
        top.addWidget(self.status)
        top.addStretch()
        self.mode = QComboBox()
        self.mode.addItems(["Act", "Plan", "Chat"])
        self.mode.currentTextChanged.connect(self.change_mode)
        self.mode.setToolTip("All modes can speak while typing. Chat disables tools. Plan allows reads and searches. Act enables approved actions.")
        self.tools_button = button("Tools", self.configure_tools)
        top.addWidget(self.tools_button)
        self.skills_button = button("Skills",self.configure_skills)
        top.addWidget(self.skills_button)
        top.addWidget(self.mode)
        self.cancel_button = button("Cancel task", self.cancel, "danger")
        main.addLayout(top)
        row = QHBoxLayout()
        self.workspace = button("", self.choose_folder, "folder")
        row.addWidget(self.workspace, 1)
        self.sandbox_button = button("Open sandbox", self.open_sandbox)
        row.addWidget(self.sandbox_button)
        self.provider = QComboBox()
        self.provider.setAccessibleName("Inference engine")
        self.provider.setToolTip("Switch this agent's local engine between turns")
        for name,title in NAMES.items():
            self.provider.addItem(title,name)
        self.provider.currentIndexChanged.connect(self.switch_provider)
        row.addWidget(self.provider)
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setMinimumWidth(164)
        self.model.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.editTextChanged.connect(self.change_model)
        self.model.lineEdit().editingFinished.connect(lambda:self.change_model(self.model.currentText(),True))
        self.model.setToolTip("Switch models between turns. The next request keeps this chat and sandbox.")
        row.addWidget(self.model)
        self.refresh_models = button("",self.refresh_provider,"compact")
        self.refresh_models.setIcon(QIcon(str(APP/"refresh.svg")))
        self.refresh_models.setAccessibleName("Refresh models")
        self.refresh_models.setFixedWidth(30)
        self.refresh_models.setStyleSheet("padding:3px;")
        self.refresh_models.setToolTip("Reconnect and list local models for this engine")
        row.addWidget(self.refresh_models)
        main.addLayout(row)
        meter = QHBoxLayout()
        meter.setSpacing(5)
        meter.addWidget(label("CONTEXT", "eyebrow"))
        self.context_choice = QComboBox()
        self.context_choice.setAccessibleName("Context window for this model")
        self.context_choice.setStyleSheet("QComboBox {padding:3px 8px;}")
        self.context_choice.currentIndexChanged.connect(self.set_window)
        meter.addWidget(self.context_choice)
        self.recent_only = QCheckBox("Recent turns")
        self.recent_only.setToolTip("Send this request and up to three previous exchanges in any mode. "
            "Older instructions and files may be omitted. Saved history and memory are kept.")
        self.recent_only.clicked.connect(self.change_recent)
        meter.addWidget(self.recent_only)
        self.context_bar = QProgressBar()
        self.context_bar.setAccessibleName("Context window used")
        self.context_bar.setMinimumWidth(32)
        self.context_bar.setFixedHeight(8)
        self.context_bar.setTextVisible(False)
        meter.addWidget(self.context_bar, 1)
        self.context_label = label("", "soft")
        meter.addWidget(self.context_label)
        self.compress_button = button("Compress", self.compress, "compact")
        self.compress_button.setToolTip("Summarize the model's working context while keeping the full chat")
        meter.addWidget(self.compress_button)
        self.merge_button = button("Merge...", self.review_changes, "compact")
        self.merge_button.setToolTip("Review sandbox changes and merge selected files into the original folder")
        meter.addWidget(self.merge_button)
        main.addLayout(meter)
        self.welcome = QFrame(objectName="welcome")
        intro = QVBoxLayout(self.welcome)
        intro.setContentsMargins(22, 16, 22, 16)
        intro.addStretch()
        for text, name in (("What should we work on?", "welcomeTitle"),
                           ("Press Space to talk, or type a task below.", "subtitle")):
            caption = label(text, name)
            caption.setAlignment(Qt.AlignCenter)
            intro.addWidget(caption)
        intro.addSpacing(14)
        starters = QHBoxLayout()
        starters.addStretch()
        for title, prompt in (
            ("Explore folder", "Explain how this folder is organized and where to start. Do not edit files."),
            ("Review code", "Review this project for bugs and suggest fixes. Do not edit files."),
            ("Plan a change", "Help me plan the following change before editing any files. ")):
            starters.addWidget(button(title, lambda p=prompt: self.suggest(p)))
        starters.addStretch()
        intro.addLayout(starters)
        intro.addStretch()
        main.addWidget(self.welcome, 1)
        self.log = LiveLog()
        self.log.setOpenLinks(False)
        self.log.anchorClicked.connect(self.toggle_action)
        self.log.setPlaceholderText("Type a task or press Space to talk to this agent.")
        self.log.setFrameShape(QFrame.NoFrame)
        main.addWidget(self.log, 1)
        self.review = QFrame(objectName="review")
        box = QVBoxLayout(self.review)
        self.review_title = label("", "reviewTitle")
        box.addWidget(self.review_title)
        self.preview = QPlainTextEdit()
        self.preview.setReadOnly(True)
        self.preview.setMinimumHeight(56)
        self.preview.setMaximumHeight(110)
        box.addWidget(self.preview)
        choices = QHBoxLayout()
        self.approve = button("Approve once", lambda: self.answer(True), "accent")
        self.reject = button("Reject", lambda: self.answer(False))
        choices.addWidget(self.approve)
        choices.addWidget(self.reject)
        choices.addStretch()
        box.addLayout(choices)
        main.addWidget(self.review)
        self.proceed = button("Proceed while running", self.detach)
        main.addWidget(self.proceed)
        files = QHBoxLayout()
        self.file_buttons = []
        for i in range(MAX_FILES):
            chip = button("",lambda index=i:self.remove_attachment(index),"compact")
            self.file_buttons.append(chip)
            files.addWidget(chip)
        files.addStretch()
        main.addLayout(files)
        self.entry = Composer()
        self.entry.setPlaceholderText("Message or drop files here   /   Shift+Enter for a new line")
        palette = self.entry.palette()
        palette.setColor(QPalette.PlaceholderText,MUTED)
        self.entry.setPalette(palette)
        self.entry.setFixedHeight(80)
        self.entry.submit.connect(self.submit)
        self.entry.attach.connect(self.attach_files)
        composer = QHBoxLayout()
        composer.addWidget(self.entry,1)
        self.attach_button = button("Attach",self.choose_attachments)
        self.attach_button.setToolTip("Drop documents, source files or images into the message box, or paste a screenshot.")
        composer.addWidget(self.attach_button)
        main.addLayout(composer)
        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        self.talk_button = button("Talk [Space]", self.talk)
        toolbar.addWidget(self.talk_button)
        self.read_aloud = QCheckBox("Read replies")
        self.read_aloud.setChecked(True)
        self.read_aloud.toggled.connect(self.set_read_aloud)
        toolbar.addWidget(self.read_aloud)
        self.mute = button("Stop audio", self.stop_audio)
        self.mute.setToolTip("Stop playback and clear the queue for all agents")
        toolbar.addWidget(self.mute)
        toolbar.addStretch()
        toolbar.addWidget(self.cancel_button)
        self.send_button = button("Send", self.submit, "accent")
        toolbar.addWidget(self.send_button)
        main.addLayout(toolbar)
        self.footer = label(VOICE_STATUS, "soft")
        self.footer.setWordWrap(True)
        main.addWidget(self.footer)

    def suggest(self, prompt):
        if not self.entry.toPlainText().strip():
            self.entry.setPlainText(prompt)
            self.entry.moveCursor(self.entry.textCursor().End)
        self.entry.setFocus()

    def change_model(self, value, commit=False):
        s = self.active
        value = value.strip()
        if value==s.model:
            return
        if s.ready and not commit and self.model.lineEdit().isModified():
            return  # Don't persist a partially typed model tag.
        if not self.model.isEnabled() or (s.ready and not value):
            self.model.setEditText(s.model)
            return
        if s.engine!="ollama" and value not in self.model_lists.get(s.engine,{}):
            self.sync_provider()
            return
        if s.engine=="basalt" and ("basalt" in self.pool.owned or "basalt" in self.pool.parked):
            self.connect_provider(s,"basalt",value)
            return
        s.model = value
        s.engine_models[s.engine] = value
        s.context_size = None
        if s.ready:
            s.context_size = self.selected_window(s)
        s.vision_model = s.vision = None
        # Retain past token counts for automatic sizing, but not the old ceiling.
        s.limit = None
        if s.ready or s.messages:
            self.save(s)
            self.show_context(s,bool(self.recording))
            self.footer.setText(f"{s.name} will use {value} on the next request. Chat and sandbox retained.")
        self.sync_window()
        if s.attachments or s.engine!="ollama":
            self.render()

    def choose_attachments(self):
        names,_ = QFileDialog.getOpenFileNames(self,"Attach to "+self.active.name,"",FILTER)
        self.attach_files(names)

    def attach_files(self, files):
        s = self.active
        if self.recording:
            self.footer.setText("Finish recording before attaching files.")
            return
        if len(s.attachments)+len(files)>MAX_FILES:
            self.footer.setText(f"Attach up to {MAX_FILES} files per message.")
            return
        if not any("image" in a for a in s.attachments) and not s.vision:
            s.vision_model = None
        errors = []
        for source in files:
            try:
                item = (prepare_file(self,source,self.render) if isinstance(source,str) else
                        picture(f"Pasted {len(s.attachments)+1}.png",source))
                s.attachments.append(item)
            except (OSError,ValueError) as exc:
                errors.append(str(exc))
        self.render()
        if errors:
            self.footer.setText(errors[0])
        self.entry.setFocus()

    def remove_attachment(self,index):
        self.active.attachments.pop(index)
        self.render()
        self.entry.setFocus()

    def show_attachments(self,s):
        self.attach_button.setEnabled(not self.recording and len(s.attachments)<MAX_FILES)
        status = ""
        for i,chip in enumerate(self.file_buttons):
            chip.setVisible(i<len(s.attachments))
            if i>=len(s.attachments):
                continue
            item = s.attachments[i]
            prefix = ""
            if "error" in item:
                status = item["error"]+" Remove the file to continue."
                prefix = "! "
            elif "image" in item:
                if s.model and s.vision_model!=s.model and not self.starting:
                    s.vision_model,s.vision = s.model,None
                    try:
                        self.runtime.send(dict(op="vision",id=s.id,model=s.model,**self.engine_args(s)))
                    except OSError:
                        s.vision = False
                if not s.model or s.vision is False:
                    status = "Vision unavailable. Choose a vision model or remove the image."
                elif s.vision is None:
                    status = "Checking image support…"
            elif "text" not in item:
                status = status or "Reading document…"
                prefix = "... "
            elif item.get("partial"):
                prefix = "Excerpt · "
            width = min(390,570//len(s.attachments)-44)
            name = elide(chip.fontMetrics(),prefix+item["name"],width,Qt.ElideMiddle)
            chip.setText(name.replace("&","&&")+"  ×")
            chip.setToolTip("Remove "+item["name"]+(" (excerpt only)" if item.get("partial") else ""))
        note = status or ("Files marked Excerpt will send only the first part." if
                         any(f.get("partial") for f in s.attachments) else "")
        if note:
            self.footer.setText(note)
        elif self.footer.text()==getattr(self,"attachment_note",None):
            self.footer.setText(VOICE_STATUS)
        self.attachment_note = note
        return not status

    def selected_window(self,s):
        size = s.context_size if s.context_size is not None else self.roster.contexts.get(s.model_key,0)
        return min(size,16384) if s.parent_id else size

    def sync_window(self):
        s = self.active
        self.context_choice.blockSignals(True)
        self.context_choice.clear()
        self.context_choice.addItem("Auto",0)
        for size in CONTEXT_SIZES:
            if not s.parent_id or size<=16384:
                self.context_choice.addItem(f"{size//1024}K",size)
        self.context_choice.setCurrentIndex(self.context_choice.findData(self.selected_window(s)))
        self.context_choice.blockSignals(False)
        self.context_choice.setToolTip("Change this child's window between turns, up to 16K." if s.parent_id else
            "Change between turns. Applies to this chat and new chats using this model. "
            "Auto considers mode, prompt size, GPU memory and loaded models.")

    def model_budget(self,s):
        service = getattr(self,"ollama",None)
        return dict(context=self.selected_window(s),vram=self.vram,freeVram=self.free_vram,
                    modelBytes=service.sizes.get(s.model) if service and s.engine=="ollama" else None,
                    used=s.used,recentUsed=s.recent_used,**self.engine_args(s))

    def set_window(self):
        s = self.active
        if not s.model or not self.context_choice.isEnabled():
            self.sync_window()
            return
        size = self.context_choice.currentData()
        if not s.parent_id:
            previous = self.roster.contexts.copy()
            if size:
                self.roster.contexts[s.model_key] = size
            else:
                self.roster.contexts.pop(s.model_key,None)
            if not self.save_roster():
                self.roster.contexts = previous
                self.sync_window()
                return
        s.context_size = size
        if s.ready or s.messages:
            s.limit = None
            self.show_context(s,False)
            self.footer.setText(f"{s.name} will use {self.context_choice.currentText()} on the next request. "
                                "A smaller window may trigger compression.")
            self.save(s)

    def show_settings(self):
        dialog = EngineDialog(self)
        dialog.exec_()
        dialog.deleteLater()

    def can_apply_engine(self):
        return (self.active.engine=="ollama" and not self.connecting and can_start(self.ollama.url) and not self.starting and not self.pending_summaries
                and not self.recording and not self.transcribing and
                not any(s.busy or s.queued or s.batch for s in self.sessions))

    def reconnect_engine(self):
        if not self.can_apply_engine():
            self.footer.setText("Saved for the next Ollama start. Reconnect when Studio is idle.")
            return
        self.starting = self.applying_engine = True
        self.footer.setText("Connecting to local Ollama...")
        self.render()
        self.ollama.reconnect()

    def models_loaded(self, names, message):
        self.starting = False
        if self.applying_engine and not message:
            message = ("Studio launched Ollama with the saved settings." if self.ollama.owns_server()
                       else "Connected to an existing server. Saved settings apply when Studio starts Ollama.")
        self.applying_engine = False
        if names and DEFAULT_MODEL not in names:
            for session in self.sessions:
                if session.engine=="ollama" and not session.ready and not session.messages and session.model == DEFAULT_MODEL:
                    session.model = names[0]
        self.model_lists["ollama"] = dict.fromkeys(names,{})
        self.finish_ollama(names)
        self.sync_provider()
        self.sync_window()
        if message or self.footer.text() == "Connecting to local Ollama...":
            self.footer.setText(message or VOICE_STATUS)
        self.render()

    def hover(self, index):
        self.hover_index = index
        self.audio_label()

    def audio_label(self):
        if 0 <= self.hover_index < len(self.sessions):
            i = self.hover_index
            s = self.sessions[i]
            text = f"{s.name}   /   {s.status}"
            if s.agent == self.speaking:
                text += "   /   Speaking"
        elif self.transcribing:
            text = "Transcribing..."
        elif self.recording:
            text = "Listening..."
        elif self.speaking is not None:
            text = f"Speaking   /   Agent {self.speaking:02}"
        else:
            text = f"{self.active.name}   /   Click center to talk"
        self.audio_status.setText(text)

    def next_number(self):
        used = {s.agent for s in self.sessions}
        return next(n for n in range(1, len(used)+2) if n not in used)

    def add_agent(self):
        s = Session(model=self.active.model, agent=self.next_number(),inherit=self.active)
        self.sessions.append(s)
        self.render()
        self.footer.setText(f"{s.name} added. Click its floating shape to select it.")
        self.save_roster()

    def change_mode(self, mode):
        self.active.mode = mode.lower()
        for child in self.children_of(self.active):
            self.update_running_tools(child)
        self.show_permissions()

    def show_permissions(self):
        skills = self.agent_skills(self.active)
        self.skills_button.setText(f"Skills   {len(skills)}" if skills else "Skills")
        self.skills_button.setEnabled(not self.deleting and not self.active.parent_id)
        hint = "Children inherit their parent's skills." if self.active.parent_id else "Manage skills for this agent"
        self.skills_button.setToolTip("\n".join([hint]+["/"+row["name"] for row in skills]))
        if self.active.mode=="chat":
            self.tools_button.setText("Chat / Tools off")
            self.tools_button.setToolTip("Switch to Act or Plan to use tools.")
            self.tools_button.setEnabled(False)
            return
        owner = self.parent_session(self.active) or self.active
        settings = self.tool_settings(self.active)
        protected = self.protected(self.active)
        tools = allowed(owner, self.defaults, settings,protected=protected)
        self.tools_button.setEnabled(bool(self.catalog) and not self.deleting and not self.active.parent_id)
        if self.catalog:
            tools.intersection_update(self.catalog)
            enabled = sum(tool_enabled(name,settings) for name in self.catalog)
            self.tools_button.setText(f"Tools  {enabled}/{len(self.catalog)}")
            automatic = ", ".join(TOOLS[t]+(" (reads only)" if protected and t=="sandbox_command" else "")
                                  for t in TOOLS if t in tools) or "None"
            self.tools_button.setToolTip(f"Tools and approvals / {self.active.name}\nAuto-approved tools: {automatic}")
            if self.active.parent_id:
                self.tools_button.setText(f"Tools from Agent {self.active.parent_agent:02}")
                self.tools_button.setToolTip("Edit permissions on the parent. Children cannot delegate or run global commands.")
        else:
            self.tools_button.setText("Tools")
            self.tools_button.setToolTip("Waiting for the local Cline SDK tool list")
        if protected:
            self.tools_button.setText("Tools / Protected")
            self.tools_button.setToolTip(ONLINE_NOTICE+"\n"+self.tools_button.toolTip())

    def agent_skills(self,s):
        owner = self.parent_session(s) if s.parent_id else s
        return selected_skills(self.roster.skills,owner.agent) if owner else []

    def configure_skills(self):
        s = self.active
        dialog = SkillsDialog(self,s,self.roster.skills)
        if dialog.exec_() and s in self.sessions:
            previous = self.roster.skills
            self.roster.skills = dialog.library
            if not self.save_roster():
                self.roster.skills = previous
            self.show_permissions()
        dialog.deleteLater()

    def configure_tools(self):
        s = self.active
        dialog = AgentTools(self,s,self.catalog,self.roster.tools.get(s.agent,{}),self.defaults)
        if dialog.exec_() and s in self.sessions:
            self.set_tools(s,*dialog.choices())
        dialog.deleteLater()

    def parent_session(self,s):
        return next((p for p in self.sessions if p.id == s.parent_id),None) if s.parent_id else None

    def children_of(self,s):
        return [c for c in self.sessions if c.parent_id==s.id]

    def protected(self,s):
        return s.used_online or (self.parent_session(s) or s).used_online

    def record_online_use(self,s):
        if s.used_online:
            return
        s.used_online = True
        self.save(s)
        for dialog in self.findChildren(AgentTools):
            if dialog.session is s:
                dialog.refresh()

    def open_children(self,parent):
        return [c for c in self.children_of(parent) if c.reusable_child]

    def deletion_targets(self,parent,req):
        if (parent.parent_id or parent.mode!="act" or parent.batch or parent.stopping or
                not tool_enabled("delegate_tasks",self.tool_settings(parent))):
            return []
        idle = {c.agent:c for c in self.children_of(parent) if not (c.busy or c.queued or c.stopping)}
        numbers = req.get("input",{}).get("agent_numbers")
        if (not isinstance(numbers,list) or not numbers or
                any(type(n) is not int or n not in idle for n in numbers) or len(set(numbers))!=len(numbers)):
            return []
        return [idle[n] for n in numbers]

    def delegation_plan(self,parent,request):
        """Resolve the whole batch before changing any child. None means a new session."""
        tasks = request.get("tasks")
        if not isinstance(tasks,list) or not 1<=len(tasks)<=3 or any(
                not isinstance(task,str) or not task.strip() or len(task)>4000 for task in tasks):
            raise ValueError("Provide one to three task descriptions.")
        children = self.open_children(parent)
        idle = {c.agent:c for c in children if not (c.busy or c.queued or c.stopping)}
        numbers = request.get("agent_numbers")
        # Some models number the first batch's tasks 1..N. Only interpret
        # these as positions when there is no child history to redirect.
        if (numbers == list(range(1,len(tasks)+1)) and all(type(n) is int for n in numbers)
                and not self.children_of(parent)):
            numbers = None
        if numbers is None:
            available = iter(idle.values())
            targets = [next(available,None) for _ in tasks]
        else:
            if not isinstance(numbers,list) or len(numbers)!=len(tasks):
                raise ValueError("Provide one agent number per task or omit agent_numbers.")
            targets = []
            for n in numbers:
                if type(n) is not int or (n!=0 and n not in idle):
                    raise ValueError(f"Agent {n} is not an available child for this assignment. "
                                     "Omit agent_numbers for automatic assignment or use distinct idle children of this chat. "
                                     "Use zero for a new child.")
                targets.append(idle.pop(n) if n else None)
        if len(children)+targets.count(None)>3:
            raise ValueError("Three children can be open at once. Reuse an existing child or end its task first.")
        return list(zip(targets,tasks))

    def tool_settings(self,s):
        if s.mode=="chat":
            return dict.fromkeys(TOOLS,"off")
        if not s.parent_id:
            return self.roster.tools.get(s.agent,{})
        parent = self.parent_session(s)
        if not parent:
            return dict.fromkeys(TOOLS,"off")
        settings = dict(self.roster.tools.get(parent.agent,{}),delegate_tasks="off",run_commands="off")
        settings.update(dict.fromkeys(HOST,"off"))
        if parent.mode=="plan":
            settings.update(dict.fromkeys(TOOLS.keys()-READ_ONLY,"off"))
        return settings

    def disabled_tools(self,s):
        settings = self.tool_settings(s)
        return sorted(k for k in settings if not tool_enabled(k,settings))

    def tool_options(self,s):
        settings = self.tool_settings(s)
        return dict(disabled=self.disabled_tools(s),allowShell=tool_enabled("run_commands",settings),
                    extras=[name for name in EXTRA if tool_enabled(name,settings)],
                    peers=[dict(agent=p.agent,model=p.model) for p in self.sessions
                           if p is not s and not p.parent_id and p.engine==s.engine and self.available(p)],
                    delegate=tool_enabled("delegate_tasks",settings),
                    childAgents=[dict(agent=c.agent,task=c.title,status=c.status)
                                 for c in self.children_of(s)])

    def update_running_tools(self,s):
        if s.busy and not s.stopping:
            self.dispatch(s,"tools",**self.tool_options(s))
            for token in list(s.requests):
                self.maybe_approve(s,token)

    def set_tools(self, s, settings=None, overrides=None, defaults=None):
        previous = self.roster.tools.get(s.agent,{})
        if settings is None:
            settings = previous
        self.roster.tools[s.agent] = settings
        if settings != previous and not self.save_roster():
            self.roster.tools[s.agent] = previous
            return
        if defaults is not None and defaults != self.defaults:
            try:
                write_json(self.settings_path, sorted(defaults))
            except OSError as exc:
                self.roster.tools[s.agent] = previous
                if settings == previous or self.save_roster():
                    self.footer.setText(f"Could not save global approvals. {exc}")
                return
            self.defaults = defaults
        if overrides is None:
            overrides = {k:v for k,v in s.auto_approve.items() if previous.get(k)==settings.get(k)}
        s.auto_approve = overrides
        # Resolve pending requests only after all three layers have been applied.
        self.update_running_tools(s)
        for child in self.children_of(s):
            self.update_running_tools(child)
        self.render()

    def maintain_memory(self):
        try:
            self.memory.maintain()
        except sqlite3.Error as exc:
            self.footer.setText(f"Could not compress memory. {exc}")

    def show_memory(self, query=""):
        dialog = MemoryDialog(self, query)
        dialog.exec_()
        dialog.deleteLater()

    def memory_command(self, s, action):
        op, scope, text = action
        if op != "remember":
            # A forget request must be confirmed on the matching note.
            self.entry.clear()
            self.show_memory(text.rstrip(".?!"))
            return
        if not self.memory.setting("enabled"):
            self.footer.setText("Memory is disabled. Enable it in Memory to save notes.")
            return
        if scope == "Project" and not s.folder and not self.choose_folder():
            return
        try:
            self.memory.put(s, scope, text)
        except (ValueError, sqlite3.Error) as exc:
            self.footer.setText(str(exc))
            return
        self.entry.clear()
        feedback = f"Saved to {scope.lower()} memory."
        self.footer.setText(feedback)
        if s.agent not in self.roster.muted:
            self.audio.append(VoiceLine(s.agent,s.id,feedback))
            self.play_next()
        self.render()

    def maybe_approve(self, s, token):
        req = s.requests.get(token)
        if not s.busy or s.stopping or not req:
            return
        settings = self.tool_settings(s)
        tool = req["tool"]
        if tool=="delete_children":
            targets = self.deletion_targets(s,req)
            ids = [c.id for c in targets]
            if not ids or req.setdefault("child_ids",ids)!=ids:
                self.respond(s,token,False)
            return
        if not tool_enabled(tool,settings) or (tool in HOST and not tool_enabled("run_commands",settings)):
            self.respond(s,token,False)
        elif self.protected(s) and (tool in ONLINE_REVIEW or
                (tool=="sandbox_command" and req["input"].get("operation") not in ("list","stat"))):
            req["reviewReason"] = ONLINE_NOTICE
        elif not req.get("reviewReason") and tool in allowed(self.parent_session(s) or s, self.defaults, settings):
            self.respond(s, token, True, automatic=True)

    def select(self, index):
        if self.recording:
            return
        self.footer.setText(VOICE_STATUS)
        self.active.draft = self.entry.toPlainText()
        self.index = index
        self.hover_index = -1
        s = self.active
        s.unread = False
        self.recent.setCurrentItem(self.items.get(s.id))
        self.read_aloud.setToolTip(f"{s.name} only. Local Piper replies and Windows voice cues.")
        self.read_aloud.setAccessibleName(f"Read replies for {s.name}")
        self.read_aloud.blockSignals(True)
        self.read_aloud.setChecked(s.agent not in self.roster.muted)
        self.read_aloud.blockSignals(False)
        pixel_title(self.heading,s.name)
        self.entry.setPlainText(s.draft)
        self.entry.moveCursor(self.entry.textCursor().End)
        self.sync_provider()
        self.sync_window()
        self.mode.setCurrentText(s.mode.title())
        self.redraw_log()
        self.render()
        self.entry.setFocus()
        self.ensure_active()

    def render(self):
        s = self.active
        self.performance.show_turn(s.performance)
        parent = self.parent_session(s)
        child_busy = any(c.busy or c.queued for c in self.children_of(s))
        locked = s.queued or bool(s.parent_id and (not parent or not s.reusable_child or
                      (parent.busy and not s.busy)))
        listening = bool(self.recording)
        speaker = next((i for i, agent in enumerate(self.sessions) if agent.agent == self.speaking), None)
        self.orb.sync(self.sessions, self.index, speaker, listening)
        self.add_button.setEnabled(not listening)
        self.recent.setEnabled(not listening)
        self.manage.setEnabled(not listening)
        self.settings_button.setEnabled(not (self.starting or self.connecting or self.loading))
        self.show_permissions()
        self.audio_label()
        pending = next((c for c in self.children_of(s) if c.requests),None)
        self.status.setText(f"{pending.name} needs approval" if pending else
                            "Loading model" if s.id in self.loading else s.status)
        self.status.setToolTip(f"Select {pending.name} to review its request." if pending else "")
        self.welcome.setVisible(not s.messages)
        self.log.setVisible(bool(s.messages))
        self.new_button.setEnabled(not (s.busy or listening or s.parent_id or child_busy))
        folder_name = (Path(s.folder).name or s.folder) if s.folder else "Choose workspace"
        self.workspace.setText("Folder / " + elide(self.workspace.fontMetrics(),folder_name,114,Qt.ElideMiddle))
        self.workspace.setToolTip(f"Source folder for this chat's private copy\n{s.folder}" if s.folder
                                  else "Choose a folder to copy for this chat")
        self.sandbox_button.setEnabled(s.sandboxed)
        self.merge_button.setEnabled(s.sandboxed and not (s.busy or listening or self.file_job or locked or child_busy))
        self.merge_button.setText("To parent..." if s.parent_id else "Merge...")
        self.merge_button.setToolTip("Review changes for the parent sandbox" if s.parent_id else
                                     "Review changes for the original folder")
        self.sandbox_button.setToolTip(str(self.sandbox_path(s)) if s.sandboxed
                                       else "Studio creates a private copy when you send the first task.")
        self.show_context(s, listening)
        self.model.setEnabled(not (self.starting or self.connecting or s.busy or listening or self.transcribing or locked
                                   or child_busy or self.file_job or self.deleting))
        self.provider.setEnabled(self.model.isEnabled())
        self.refresh_models.setEnabled(self.model.isEnabled())
        self.context_choice.setEnabled(self.model.isEnabled())
        self.workspace.setEnabled(not (s.parent_id or s.busy or listening or s.ready or s.sandboxed))
        self.mode.setEnabled(not (s.busy or listening or s.parent_id or child_busy))
        self.cancel_button.setVisible(s.busy or s.queued)
        self.cancel_button.setText("Cancel group" if s.batch else "Cancel" if s.manual_compression else "Cancel task")
        self.cancel_button.setEnabled(not s.stopping)
        self.talk_button.setText("Cancel recording" if listening else "Talk [Space]")
        self.talk_button.setEnabled(not (s.stopping or locked or self.applying_engine or self.connecting))
        self.send_button.setText("Interrupt" if s.busy else "Send")
        self.send_button.setToolTip("Stop this turn and send a correction" if s.busy else "Send this task")
        self.send_button.setEnabled(self.show_attachments(s) and self.available(s) and not (self.starting or self.connecting or listening or s.stopping or locked or
                                         (child_busy and not s.busy)))
        self.mute.setVisible(self.speaking is not None or bool(self.audio))
        self.proceed.setVisible(bool(s.command) and not s.stopping)
        self.review.setVisible(bool(s.requests) and not s.stopping)
        key = next(iter(s.requests), None)
        if getattr(self, "shown", None) != (s.id, key):
            self.shown = (s.id, key)
            for button_obj in (self.approve, self.reject):
                button_obj.setDown(False)
            if key:
                req = s.requests[key]
                self.approve.setText("Delete permanently" if req["tool"]=="delete_children" else "Approve once")
                if KINDS.get(req["tool"])=="capture":
                    self.approve.setText("Choose window…")
                elif req["tool"]=="rollback":
                    self.approve.setText("Restore files")
                title = {"web_search":"Search the web using DuckDuckGo",
                         "fetch_web_content":"web addresses",
                         "delete_children":"child deletion",
                         "delegate_tasks":"Assign child tasks"}.get(req["tool"],EXTRA.get(req["tool"],req["tool"]))
                self.review_title.setText(f"{s.name}   /   "+(title if req["tool"]=="delegate_tasks" else "Review "+title))
                if req["tool"]=="delete_children":
                    children = self.deletion_targets(s,req)
                    preview = ("Delete chats, private memory and all unmerged work for "
                               +", ".join(c.name for c in children)+"? This cannot be undone.\n\n"
                               +"\n".join(f"{c.name}   /   {c.title}" for c in children))
                elif req["tool"]=="delegate_tasks":
                    try:
                        plan = self.delegation_plan(s,req["input"])
                        preview = "\n\n".join(f"{c.name if c else 'New child'}   /   {task}" for c,task in plan)
                        if req.get("sharedFiles"):
                            preview = "Shared attachments   /   "+", ".join(req["sharedFiles"])+"\n\n"+preview
                    except ValueError as exc:
                        preview = str(exc)
                else:
                    preview = json.dumps(req["input"], ensure_ascii=False, indent=2)
                    if req["tool"] in HOST:
                        preview = ("Runs with your Windows permissions outside filesystem isolation. "
                                   "Only approve trusted projects.\n"+req.get("description","")+"\n"+preview)
                    elif req["tool"]=="rollback":
                        preview = "Replace sandbox files and remove new working files since the checkpoint. This cannot be undone."
                    elif KINDS.get(req["tool"])=="capture":
                        preview = "Choose a window and review the image before sharing. Cancel to decline."
                    elif req["tool"] in EXTRA:
                        preview = req.get("description","")+"\n"+preview
                    if req.get("reviewReason"):
                        preview = req["reviewReason"]+"\n\n"+preview
                self.preview.setPlainText(preview)

    def toggle_action(self, url):
        tag,sid,index = (url.toString().split(":")+["",""])[:3]
        s = self.active
        if tag!="action" or sid!=s.id or not index.isdecimal() or int(index) not in s.action_details:
            return
        s.expanded_actions.symmetric_difference_update({int(index)})
        self.redraw_log(keep_position=True)

    def redraw_log(self,keep_position=False):
        bar = self.log.verticalScrollBar()
        position = bar.value()
        self.log.setUpdatesEnabled(False)
        try:
            self.log.discard()
            self.log.clear()
            for index,(role,text) in enumerate(self.active.messages):
                self.draw(role,text,index)
            self.show_preview(self.active,self.active.preview,immediate=True)
            bar.setValue(position if keep_position else bar.maximum())
        finally:
            self.log.setUpdatesEnabled(True)

    def draw(self, role, text, index):
        s = self.active
        if index in s.action_details:
            expanded = index in s.expanded_actions
            arrow = "[-]" if expanded else "[+]"
            tint = "#843821" if "failed" in text.lower() or "Rejected" in text else "#473827"
            body = (f'<a href="action:{s.id}:{index}" style="color:{tint};text-decoration:none">'
                    f'{arrow} &nbsp;{html.escape(text)}</a> &nbsp; <span style="color:#735334">{s.name}</span>')
            if expanded:
                detail = html.escape(s.action_details[index]).replace("\n","<br>")
                body += (f'<p style="margin-left:18px;white-space:pre-wrap;font-family:Consolas;'
                         f'color:#473827">{detail}</p>')
            self.log.append(body)
            return
        color = {"You":"#735334", "Cline":ACCENT.name()}.get(role, "#473827")
        owner = self.active.name + (" (Legacy)" if self.active.legacy else "")
        author = owner if role == "Cline" else f"{role}   /   {owner}"
        body = html.escape(text).replace("\n", "<br>")
        self.log.append(f'<p style="margin-top:12px;color:{color}"><b>{html.escape(author)}</b></p>'
                        f'<p style="margin-bottom:10px;white-space:pre-wrap">{body}</p>')

    def show_preview(self,s,text,immediate=False):
        if s is self.active and text:
            self.log.stream(s.name,ACCENT,text,immediate=immediate)

    def clear_preview(self,s):
        s.preview = ""
        s.coding = False
        s.preview_step = None
        if s is self.active:
            self.log.discard()

    def speak_delta(self,s,text):
        reader = s.sentences
        if not reader or s.silenced_turn==s.turn or s.agent in self.roster.muted:
            return
        phrase = reader.feed(text,paused=not text)
        if phrase:
            if s is self.active:
                self.log.flush()
            self.queue_report(s,phrase)
        if text and text[-1] in ".!?\u3002\uff01\uff1f":
            # A provider may pause after punctuation before sending a space.
            # Let the next token disambiguate filenames and abbreviations.
            length = len(s.preview)
            def pause():
                if s.sentences is reader and len(s.preview)==length and s.busy and not s.stopping:
                    self.speak_delta(s,"")
            QTimer.singleShot(120,pause)

    def add(self, s, role, text):
        s.messages.append([role, text])
        if s is self.active:
            bar = self.log.verticalScrollBar()
            follow = bar.value() >= bar.maximum()-4 or role=="You"
            self.log.discard()
            self.draw(role, text,len(s.messages)-1)
            self.show_preview(s,s.preview,immediate=True)
            if follow:
                bar.setValue(bar.maximum())
        else:
            s.unread = True

    def save(self, s):
        try:
            s.save(self.history_dir)
            self.history_item(s)
        except OSError as exc:
            self.footer.setText(f"Could not save history. {exc}")

    def load_history(self):
        records = history(self.history_dir)
        self.roster = Roster(self.history_dir.parent/"agents.json", records)
        self.retired_children = {s.id for s in records if s.parent_id}
        by_id = {s.id:s for s in records}
        children = []
        numbers = set(self.roster.numbers)
        for sid,muted in self.roster.kept_children.items():
            child = by_id.get(sid)
            if not child or not child.parent_id or not child.agent or child.agent in numbers:
                continue
            parent = by_id.get(child.parent_id)
            if not parent or parent.parent_id or parent.agent!=child.parent_agent:
                continue
            if child.outcome!="Archived":
                child.outcome = "Ready"
            children.append(child)
            numbers.add(child.agent)
            if muted:
                self.roster.muted.add(child.agent)
            self.retired_children.discard(sid)
        latest = {}
        self.items = {}
        for s in reversed(records):
            if s.id in self.retired_children:
                continue
            if not s.parent_id:
                latest[s.agent] = s
            self.history_item(s)
        # The last active parent can be an older conversation reopened from history.
        for child in children:
            if child.reusable_child:
                latest[child.parent_agent] = by_id[child.parent_id]
        for number in sorted(self.roster.numbers):
            folder = str(self.default_workspace) if number == 1 else ""
            self.sessions.append(latest.get(number) or Session(folder, agent=number))
        self.sessions.extend(children)
        for s in self.sessions:
            if s.ready and s.context_size is None:
                s.context_size = self.selected_window(s)


    def save_roster(self):
        self.roster.numbers = {s.agent for s in self.sessions if not s.parent_id}
        try:
            self.roster.save()
            return True
        except OSError as exc:
            self.footer.setText(f"Could not save the agent list. {exc}")
            return False

    def history_item(self, s):
        item = self.items.get(s.id)
        if item is not None:
            self.recent.takeItem(self.recent.row(item))
        else:
            item = self.items[s.id] = QListWidgetItem()
            item.setData(Qt.UserRole, s.id)
            item.setData(Qt.UserRole + 1, s.agent)
            item.setIcon(agent_icon(s.agent))
        owner = s.name + (" (Legacy)" if s.legacy else "")
        if s.parent_id:
            owner += f" / Child of {s.parent_agent:02}"
        item.setText(f"{owner} / {s.title}")
        info = "\nOriginal agent unknown. Assigned a shape for this chat." if s.legacy else ""
        copy = f"\n{self.sandbox_path(s)}" if s.sandboxed else ""
        item.setToolTip(f"{owner}\n{s.title}\n{s.folder}{copy}{info}")
        self.recent.insertItem(0, item)
        if self.sessions and s is self.active:
            self.recent.setCurrentItem(item)

    def replace(self, s):
        old = self.active
        if old.busy or self.recording:
            return
        if old.ready:
            self.dispatch(old, "release")
        self.entry.clear()
        self.sessions[self.index] = s
        self.select(self.index)

    def new(self):
        s = self.active
        if s.busy or self.file_job or self.recording or s.parent_id:
            return
        if self.sandbox_path(s).is_dir():
            if self.confirm_discard("Start a new session and end this task?"):
                self.sandbox_operation(s, "finish", start_new=True)
        else:
            self.replace(Session(s.folder, s.model, s.agent,inherit=s))

    def restore(self, item):
        if self.recording:
            return
        sid = item.data(Qt.UserRole)
        number = item.data(Qt.UserRole + 1)
        index = next(i for i, s in enumerate(self.sessions) if s.agent == number)
        owner = self.sessions[index]
        if owner.id == sid:
            self.select(index)
            return
        if owner.busy or any(c.reusable_child or c.queued or c.busy for c in self.children_of(owner)):
            self.recent.setCurrentItem(self.items.get(self.active.id))
            self.footer.setText(f"{owner.name} is working. Wait for it to finish before reopening this chat.")
            return
        try:
            saved = Session.load(self.history_dir/(sid+".json"))
            saved.context_size = self.selected_window(saved)
            saved.agent = number
            self.select(index)
            self.replace(saved)
        except (OSError, ValueError, KeyError, TypeError):
            self.footer.setText("This saved session could not be opened.")

    def manage_active(self):
        self.agent_menu(self.index, self.manage.mapToGlobal(self.manage.rect().bottomLeft()))

    def agent_menu(self, index, pos):
        if self.recording or self.deleting:
            return
        s = self.sessions[index]
        menu = QMenu(self)
        finish = menu.addAction("End task and remove sandbox...")
        finish.setEnabled(s.sandboxed and not self.team_working(s))
        menu.addSeparator()
        chat = menu.addAction("Delete current chat...")
        chat.setEnabled(s.id in self.items and not self.team_working(s))
        agent = menu.addAction(f"Delete {s.name}...")
        agent.setEnabled(not self.team_working(s))
        choice = menu.exec_(pos)
        if choice is agent:
            self.delete_agent(index)
        elif choice is finish and self.confirm_discard(f"End the current task for {s.name}?"):
            self.sandbox_operation(s, "finish")
        elif choice is chat and s.id in self.items:
            self.delete_chat(self.items[s.id])
        menu.deleteLater()

    def history_menu(self, pos):
        item = self.recent.itemAt(pos)
        if item is None:
            return
        menu = QMenu(self)
        remove = menu.addAction("Delete conversation...")
        if menu.exec_(self.recent.viewport().mapToGlobal(pos)) is remove:
            self.delete_chat(item)
        menu.deleteLater()

    def team_working(self,s):
        parent = self.parent_session(s)
        return bool(s.busy or s.queued or (parent and parent.busy) or
                    any(c.busy or c.queued for c in self.children_of(s)))

    def delete_chat(self, item):
        sid = item.data(Qt.UserRole)
        if self.recording or self.deleting:
            return
        if any(s.id == sid and self.team_working(s) for s in self.sessions):
            self.footer.setText("Finish or cancel the running task before deleting its chat.")
            return
        question = (f"Delete this conversation and its saved Cline context?\n\n{item.text()}\n\n"
                    "This deletes the sandbox, unmerged work and anything learned from this chat. "
                    "Linked children, their chats and unmerged changes will also be deleted. "
                    "Merged files stay in the original folder.")
        if QMessageBox.question(self, "Delete conversation?", question,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.begin_delete([sid])

    def delete_agent(self, index):
        s = self.sessions[index]
        if self.recording or self.deleting:
            return
        if self.team_working(s):
            self.footer.setText(f"Finish or cancel {s.name}'s task before deleting it.")
            return
        ids = [sid for sid, item in self.items.items() if item.data(Qt.UserRole+1) == s.agent]
        question = (f"Delete {s.name}, its draft and all {len(ids)} saved conversations, "
                    "including their Cline context?\n\nAll of this agent's private and learned notes, sandboxes and unmerged work "
                    "will be deleted, including linked children and their chats. Merged files stay in the original folders.")
        if len(self.sessions) == 1:
            question += "\nA new empty agent will take its place."
        if QMessageBox.question(self, f"Delete {s.name}?", question,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.begin_delete(ids, s)

    def begin_delete(self, ids, agent=None):
        ids = [c.id for c in self.sessions if c.parent_id in ids] + ids
        if any(s.id in ids and self.team_working(s) for s in self.sessions):
            self.footer.setText("Finish the group before deleting it.")
            return
        self.start_deletion(ids,agent)

    def start_deletion(self,ids,agent=None):
        self.deleting = (deque(ids), agent)
        self.setEnabled(False)
        self.footer.setText("Deleting saved conversations...")
        self.delete_next()

    def finish_child_deletion(self,success):
        if self.child_deletion:
            parent,token,targets = self.child_deletion
            self.child_deletion = None
            removed = [child.agent for child in targets if child not in self.sessions]
            self.dispatch(parent,"answer",token=token,approve=success,deleted=removed)

    def delete_next(self):
        ids, agent = self.deleting
        if ids:
            self.delete_timer.start(20000)
            try:
                self.runtime.send(dict(op="delete", id=ids[0]))
            except OSError as exc:
                self.delete_failed(str(exc))
            return
        if agent is not None:
            try:
                self.memory.delete_agent(agent.agent)
            except sqlite3.Error as exc:
                self.delete_failed(f"Could not clear agent memory. {exc}")
                return
            self.remove_agent(agent)
        self.deleting = None
        self.setEnabled(True)
        self.play_next()
        self.render()
        self.footer.setText("Agent deleted." if agent else "Conversation deleted.")
        self.save_roster()
        self.finish_child_deletion(True)

    def delete_failed(self, reason):
        self.delete_timer.stop()
        self.deleting = None
        self.setEnabled(True)
        self.play_next()
        self.render()
        self.footer.setText(f"Deletion stopped. {reason}")
        self.save_roster()
        self.finish_child_deletion(False)

    def deleted(self, msg):
        sid = msg.get("id")
        if not self.deleting or not self.deleting[0] or sid != self.deleting[0][0]:
            return
        self.delete_timer.stop()
        if msg["type"] == "delete_error":
            self.delete_failed(msg["text"])
            return
        try:
            discard(self.history_dir.parent, sid)
            self.memory.delete_chat(sid)
            for child in self.sessions:
                if child.id==sid and child.parent_id:
                    self.memory.delete_agent(child.agent)
            (self.history_dir/(sid+".json")).unlink(missing_ok=True)
        except (OSError, sqlite3.Error) as exc:
            self.delete_failed(f"Cline context removed but the transcript remains. {exc}")
            return
        ids, agent = self.deleting
        ids.popleft()
        for key in list(self.pending_summaries):
            if key[0]==sid:
                self.pending_summaries.pop(key)
        self.roster.legacy.pop(sid, None)
        self.roster.kept_children.pop(sid,None)
        item = self.items.pop(sid)
        self.recent.takeItem(self.recent.row(item))
        self.audio = deque(row for row in self.audio if row.sid != sid)
        if self.playing_id == sid:
            self.stop_current()
        for index, s in enumerate(self.sessions):
            if s.id == sid:
                if s.parent_id and s is not agent:
                    self.remove_agent(s)
                    break
                blank = Session(s.folder, s.model, s.agent,inherit=s)
                self.sessions[index] = blank
                if s is agent:
                    self.deleting = (ids, blank)
                if index == self.index:
                    self.entry.clear()
                    self.select(index)
                break
        self.delete_next()

    def remove_agent(self, agent):
        selected = self.active
        self.sessions.remove(agent)
        self.roster.muted.discard(agent.agent)
        self.roster.tools.pop(agent.agent,None)
        for row in self.roster.skills.values():
            row["agents"].pop(str(agent.agent),None)
        if not self.sessions:
            self.sessions.append(Session(str(self.default_workspace), agent=self.next_number()))
        self.orb.reset_satellites()
        if selected is agent:
            self.entry.clear()
            self.index = min(self.index, len(self.sessions)-1)
            self.entry.setPlainText(self.active.draft)
        else:
            self.index = self.sessions.index(selected)
        self.select(self.index)

    def change_recent(self, checked):
        s = self.active
        s.recent_only = checked
        if s.messages:
            self.save(s)
        self.show_context(s, bool(self.recording))

    def resizeEvent(self,event):
        super().resizeEvent(event)
        if self.sessions and (event.oldSize().width()<1150)!=(event.size().width()<1150):
            self.show_context(self.active,bool(self.recording))

    def show_context(self, s, listening):
        self.recent_only.setChecked(s.recent_only)
        self.recent_only.setEnabled(not (s.busy or s.queued or listening or self.deleting))
        self.compress_button.setEnabled(s.ready and self.available(s) and not (self.starting or self.connecting or s.busy or listening or self.deleting or
            (s.parent_id and (not s.sandboxed or getattr(self.parent_session(s),"busy",True)))))
        used = s.recent_used if s.recent_only else s.used
        estimated = s.estimated and not s.recent_only
        percent = min(100, round(100*used/s.limit)) if used and s.limit else 0
        self.context_bar.setValue(percent)
        level = "high" if percent >= 85 else "medium" if percent >= 65 else "low"
        if self.context_bar.property("level") != level:
            self.context_bar.setProperty("level", level)
            self.context_bar.style().polish(self.context_bar)
        reading = "Waiting for usage" if s.ready else "New session"
        if s.limit:
            reading = f"{s.limit:,} tokens"
        if used and s.limit:
            reading = f"{'~' if estimated else ''}{used:,} / {s.limit:,}   {percent}%"
        shown = reading
        if self.width()<1150:
            shown = f"{percent}%" if used and s.limit else "Waiting" if s.ready else "New"
        self.context_label.setText("Compressing" if s.compressing else shown)
        tip = ("Estimated after compression" if estimated else "Last request with this setting plus generated tokens")
        for widget in (self.context_bar, self.context_label):
            widget.setToolTip(f"{s.name}   /   {reading}\n{tip}. Full chat history is retained.")

    def compress(self):
        s = self.active
        if not self.compress_button.isEnabled():
            return
        s.turn += 1
        s.busy = s.compressing = True
        s.manual_compression = True
        s.announced.clear()
        self.render()
        self.dispatch(s, "compact", resume=True, folder=s.folder, sandboxed=s.sandboxed,
                      parentId=s.parent_id,**self.model_budget(s),profile=True,
                      mode=s.mode, model=s.model)

    def sandbox_path(self, s):
        return self.history_dir.parent/"sandboxes"/s.id

    def confirm_discard(self, action):
        question = (action + "\n\nThis removes the sandbox, linked child sandboxes and all unmerged changes. "
                    "Chat history and files already merged into the original folder are kept. "
                    "Choose No to go back and review changes.")
        return QMessageBox.question(self, "Discard unmerged work?", question, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def review_changes(self):
        if self.merge_button.isEnabled():
            self.sandbox_operation(self.active, "review")

    def sandbox_operation(self, s, op, start_new=False, **fields):
        if self.file_job or self.deleting or s.busy:
            return
        self.file_job = (s, start_new)
        self.setEnabled(False)
        self.footer.setText({"review":"Checking the sandbox against the original folder...",
                             "merge":"Merging selected files...", "finish":"Ending task..."}[op])
        try:
            self.runtime.send(dict(op=op, id=s.id, folder=s.folder, parentId=s.parent_id, **fields))
        except OSError as exc:
            self.sandbox_result(dict(id=s.id, type="sandbox_error", text=str(exc)))

    def sandbox_result(self, msg):
        if not self.file_job or self.file_job[0].id != msg["id"]:
            return
        s, start_new = self.file_job
        parent = self.parent_session(s)
        # Independent child turns can change files without sending a report.
        # Persist protection before re-enabling controls or updating memory.
        protect_parent = (msg["type"]=="merged" and msg["count"]>0 and s.used_online
                          and parent is not None and not parent.used_online)
        if protect_parent:
            self.record_online_use(parent)
        self.file_job = None
        self.setEnabled(True)
        self.render()
        if msg["type"] == "reviewed":
            if not msg["files"]:
                self.footer.setText("No sandbox changes to merge.")
                return
            dialog = MergeReview(self, s, msg)
            if dialog.exec_():
                self.sandbox_operation(s, "merge", paths=dialog.selected(), token=msg["token"])
            else:
                self.footer.setText("Merge cancelled. The original folder is unchanged.")
            dialog.deleteLater()
        elif msg["type"] == "merged":
            s.learn_reply = None
            try:
                self.memory.record_merge(s, msg.get("revisions", {}),parent)
            except (sqlite3.Error,ValueError) as exc:
                self.footer.setText(f"Files merged but memory could not be updated. {exc}")
                return
            destination = f"Agent {s.parent_agent:02}'s sandbox" if s.parent_id else s.folder
            text = f"Merged {msg['count']} file(s) into {destination}. {msg['remaining']} remaining."
            if protect_parent:
                text += f" {parent.name} now requires approval for global commands and file changes."
            if parent:
                self.add(parent,"Studio",s.name+"   /   "+text)
                self.save(parent)
            self.add(s, "Studio", text)
            self.save(s)
            self.footer.setText(text)
        elif msg["type"] == "released":
            s.learn_reply = None
            try:
                for child in self.children_of(s):
                    if child.sandboxed and not child.busy:
                        self.dispatch(child,"release")
                        self.memory.discard(child.id)
                        discard(self.history_dir.parent,child.id)
                        child.sandboxed = False
                        child.shared_frames.clear()
                        child.outcome = "Archived"
                        self.save(child)
                self.memory.discard(s.id)
                discard(self.history_dir.parent, s.id)
            except (OSError, sqlite3.Error) as exc:
                self.footer.setText(f"Could not remove sandbox. {exc}")
                return
            s.sandboxed = False
            s.shared_frames.clear()
            if s.parent_id:
                s.outcome = "Archived"
            self.add(s, "Studio", "Child task ended. Sandbox removed." if s.parent_id else
                     "Task ended. The next message starts from a fresh copy of the original folder.")
            self.save(s)
            if start_new:
                self.replace(Session(s.folder, s.model, s.agent,inherit=s))
            self.render()
            self.footer.setText("Task ended. Sandbox removed.")
        else:
            self.footer.setText(msg["text"])

    def open_sandbox(self):
        path = self.sandbox_path(self.active)
        try:
            if not path.is_dir() or path.resolve() != path.absolute():
                raise OSError
            os.startfile(str(path), "explore")
        except OSError:
            self.footer.setText("Could not open this sandbox. Check the folder in Studio's data directory.")

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose workspace", self.active.folder or str(APP.parent))
        if folder:
            self.active.folder = folder
            self.render()
        return folder

    def dispatch(self, s, op, **fields):
        try:
            message = dict(id=s.id, op=op, turn=s.turn, **fields)
            if op in ("run","compact") and self.prepare_model(s,message):
                return
            if op=="cancel" and s.id in self.loading:
                return
            self.runtime.send(message)
        except OSError as exc:
            self.receive(dict(id=s.id, type="error", turn=s.turn, text=f"Cannot start Node.js. {exc}"))

    def submit(self, recording=None):
        if not self.send_button.isEnabled():
            return
        prompt = self.entry.toPlainText().strip()
        s = self.active
        if not prompt:
            if not s.attachments:
                return
            prompt = "Describe the attached content."
        action = command(prompt) if not s.attachments else None
        if action:
            self.memory_command(s, action)
            return
        if not s.folder and not self.choose_folder():
            return
        if (not s.sandboxed and not Path(s.folder).is_dir()) or not s.model:
            self.footer.setText("Select an existing folder and a local model.")
            return
        self.entry.clear()
        s.voice_input = recording
        attachments,s.attachments = s.attachments,[]
        if s.busy:
            s.redirect = (prompt,attachments)
            self.cancel()
        else:
            self.run(s, prompt, attachments=attachments)

    def run(self, s, prompt, assignment=False, attachments=()):
        s.context_size = self.selected_window(s)
        s.reviewing = False
        s.busy = True
        s.turn += 1
        s.performance = Turn(s.turn,s.mode,s.voice_input,model=s.model)
        s.voice_input = None
        s.sentences = Sentences() if s.agent not in self.roster.muted else None
        s.announced.clear()
        if not assignment:
            self.add(s, "You", prompt)
        if attachments:
            self.add(s,"Attachments","\n".join(f["name"]+(" (excerpt)" if f.get("partial") else "")
                                                for f in attachments))
        self.save(s)
        self.render()
        try:
            notes = self.memory.recall(s, prompt)
            learn = self.memory.can_learn(prompt)
            if assignment:
                learn = learn and self.parent_session(s).learn_turn
            pending = self.memory.pending(s.id)
        except (sqlite3.Error, OSError, ValueError) as exc:
            notes, learn, pending = "", False, False
            self.footer.setText(f"Continuing without memory. {exc}")
        s.learn_turn = learn
        self.dispatch(s, "run", resume=s.ready, folder=s.folder, prompt=prompt, sandboxed=s.sandboxed,
                      memory=notes, skills=self.agent_skills(s), learn=learn, pending=pending, **self.tool_options(s),
                      parentId=s.parent_id, usedOnline=self.protected(s), **self.model_budget(s), assignment=assignment,
                      mode=s.mode, model=s.model, attachments=attachments, profile=True,
                      streamText=True, recentOnly=s.recent_only)

    def delegate(self,parent,msg):
        if parent.stopping:
            return
        allowed = (not parent.parent_id and parent.mode=="act" and not parent.batch
                   and tool_enabled("delegate_tasks",self.tool_settings(parent)))
        try:
            if not allowed:
                raise ValueError("Delegation unavailable. Continue independently.")
            plan = self.delegation_plan(parent,msg)
            for child,_ in plan:
                if child and not self.available(child):
                    raise ValueError(f"Reconnect {child.name} to its model first or use a new child.")
        except ValueError as exc:
            reason = str(exc)
            self.add(parent,"Studio",reason)
            self.dispatch(parent,"reports",token=msg["token"],error=reason,retryable=allowed)
            return
        queue = deque()
        parent.batch = dict(token=msg["token"],queue=queue,reports=[],current=None)
        for child,task in plan:
            if child is None:
                child = Session(parent.folder,parent.model,self.next_number(),inherit=parent)
                child.parent_id,child.parent_agent = parent.id,parent.agent
                self.sessions.append(child)
                self.roster.muted.add(child.agent)
            child.outcome = ""
            child.queued = True
            self.add(child,"Assignment",task)
            self.save(child)
            self.add(parent,"Studio",f"{child.name}   /   {task}")
            queue.append((child,task))
        self.save_roster()
        self.save(parent)
        self.queue_cue(parent,"progress","delegate_tasks",f"Agent {parent.agent} assigned {len(plan)} child tasks.")
        self.next_child(parent)

    def next_child(self,parent):
        batch = parent.batch
        if not batch or parent.stopping or batch["current"]:
            return
        if batch["queue"]:
            child,task = batch["queue"].popleft()
            batch["current"] = child
            child.queued = False
            self.run(child,task,assignment=True)
        else:
            parent.batch = None
            self.dispatch(parent,"reports",token=batch["token"],reports=batch["reports"],usedOnline=parent.used_online)

    def child_result(self,child,kind,text):
        parent = self.parent_session(child)
        child.outcome = {"final":"Completed","error":"Failed","cancelled":"Cancelled"}[kind]
        self.save(child)
        if not parent:
            return
        if parent.discard_on_stop and not parent.busy:
            self.finish_cancel(parent)
            return
        batch = parent.batch
        if not batch or parent.stopping:
            return
        if batch["current"] is child:
            batch["current"] = None
        elif any(c is child for c,_ in batch["queue"]):
            batch["queue"] = deque(row for row in batch["queue"] if row[0] is not child)
        else:
            return
        batch["reports"].append(dict(agent=child.name,task=child.title,status=child.outcome,report=text[:4000]))
        if child.used_online:
            self.record_online_use(parent)
        index = len(parent.messages)
        parent.action_details[index] = text[:8000] or child.outcome
        self.add(parent,"Studio",f"{child.name}   /   {child.outcome}")
        self.save(parent)
        self.next_child(parent)

    def stop_batch(self,parent):
        batch,parent.batch = parent.batch,None
        if not batch:
            return
        for child,_ in batch["queue"]:
            child.queued = False
            self.add(child,"Studio","Parent stopped.")
            self.child_result(child,"cancelled","Parent stopped.")
        child = batch["current"]
        if child and child.busy:
            child.redirect = None
            child.stopping = True
            self.clear_cues(child)
            self.dispatch(child,"cancel")

    def finish_cancel(self,s):
        if any(c.busy for c in self.children_of(s)):
            return
        s.discard_on_stop = False
        self.sandbox_operation(s, "finish")

    def cancel(self):
        s = self.active
        if s.queued:
            s.queued = False
            self.add(s,"Studio","Cancelled before starting.")
            self.child_result(s,"cancelled","Cancelled before starting.")
            self.render()
            return
        if s.busy and not s.stopping:
            if not s.redirect and not s.manual_compression:
                if not self.confirm_discard(f"Cancel {s.name}'s task?"):
                    return
                if not s.busy:
                    self.sandbox_operation(s, "finish")
                    return
                s.discard_on_stop = True
            s.stopping = True
            self.clear_preview(s)
            self.discard_stream(s)
            self.stop_batch(s)
            self.clear_cues(s)
            self.render()
            self.dispatch(s, "cancel")

    def answer(self, approve):
        s = self.active
        sid, token = self.shown
        if sid != s.id or token not in s.requests or s.stopping:
            return
        self.respond(s, token, approve)
        self.render()

    def tool_payload(self,s,tool,args):
        if KINDS.get(tool)=="capture":
            frames = share_window(self,s,tool)
            if not frames:
                return None
            stored = [image.scaled(1600,1600,Qt.KeepAspectRatio,Qt.SmoothTransformation)
                      if max(image.width(),image.height())>1600 else image for image in frames]
            payload = dict(frames=[picture("capture.png",image)["image"].split(",",1)[1] for image in stored],
                           dimensions=[[im.width(),im.height()] for im in stored])
            s.shared_frames = (s.shared_frames+stored)[-2:]
            return payload
        if tool=="compare_screenshots" and not args.get("path"):
            return compare(*s.shared_frames) if len(s.shared_frames)==2 else {"error":"Share two captures first."}
        if tool=="memory_search":
            if not self.memory.setting("enabled"):
                return {"error":"Memory is disabled."}
            sharing = self.memory.setting("sharing")
            return {"notes":[dict(scope=n["scope"],text=n["text"][:600])
                             for n in self.memory.list(s,args["query"])
                             if n["scope"]!="Project" or sharing][:6]}
        return {}

    def respond(self, s, token, approve, automatic=False):
        req = s.requests[token]
        tool = req["tool"]
        payload = {}
        if approve and tool in EXTRA:
            settings = self.tool_settings(s)
            approve = (tool_enabled(tool,settings) and not (automatic and tool in MANUAL)
                       and (tool not in HOST or tool_enabled("run_commands",settings)))
            if approve:
                try:
                    payload = self.tool_payload(s,tool,req["input"])
                    approve = payload is not None
                except (OSError,ValueError,sqlite3.Error,RuntimeError) as exc:
                    approve = False
                    self.footer.setText(str(exc))
            if s.requests.get(token) is not req or not s.busy or s.stopping:
                return
        s.requests.pop(token)
        if approve and tool=="delete_children":
            targets = self.deletion_targets(s,req)
            approve = bool(not automatic and not self.deleting and not self.file_job and targets and
                           req.get("child_ids")==[c.id for c in targets])
        if approve:
            s.running_tools += 1
        self.clear_cues(s, approvals_only=True)
        action = "Auto-approved" if automatic else ("Approved" if approve else "Rejected")
        index = len(s.messages)
        s.action_details[index] = describe(tool,req.get("input",{}))
        if approve:
            s.pending_actions[token] = (index,tool,action)
        title = "Delete child agents" if tool=="delete_children" else TOOLS.get(tool,tool)
        self.add(s,"Studio",f"{title}   /   {action}")
        if approve and tool=="delete_children":
            self.child_deletion = (s,token,targets)
            self.start_deletion([c.id for c in targets])
            return
        self.dispatch(s, "answer", token=token, approve=approve,automatic=automatic,
                      **({"payload":payload} if approve and payload else {}))

    def detach(self):
        s = self.active
        if s.busy and s.command and not s.stopping:
            self.dispatch(s, "proceed", token=s.command)

    def save_requested_summary(self, s, reply):
        try:
            if not self.memory.setting("enabled"):
                raise ValueError("Memory is disabled.")
            self.memory.put(s,"Project",project_summary(reply))
            message = "Saved to project memory."
        except (sqlite3.Error,ValueError,OSError) as exc:
            message = f"Could not save to project memory. {exc}"
        self.add(s,"Studio",message)
        if s is self.active:
            self.footer.setText(message)

    def remember_exchange(self,s,prompt,msg):
        if not s.learn_turn:
            return
        reply = msg["text"]
        external = msg.get("external",False)
        wrote = msg.get("wrote",False)
        try:
            exchange = self.memory.exchange(s,prompt,reply,external=external,edited=wrote)
            if exchange:
                self.runtime.send(dict(op="summarize",id=s.id,turn=s.turn,exchange=exchange))
                self.pending_summaries[s.id,s.turn] = (s,exchange,(s.engine,s.model))
        except (sqlite3.Error,ValueError,OSError) as exc:
            self.footer.setText(f"Could not update agent memory. {exc}")
        learn_facts = not (external or s.parent_id or project_save_requested(prompt))
        if msg.get("scan"):
            s.learn_reply = (s.turn,prompt,reply if learn_facts else "",wrote)
        elif learn_facts:
            self.learn_from_turn(s,prompt,reply,{},False)

    def learn_from_turn(self, s, prompt, reply, revisions, wrote):
        try:
            if not self.memory.can_learn(prompt):
                return
            if revisions is None:
                self.footer.setText(f"{s.name} could not check sandbox revisions for memory.")
                return
            saved = []
            if wrote:
                self.memory.snapshot(s,revisions)
                if revisions:
                    saved.append((self.memory.activity_scope(),True))
            if reply:
                saved.extend(self.memory.learn(s,reply,revisions,prompt=prompt))
            if saved and s is self.active:
                scope = " and ".join(sorted({name.lower() for name,_ in saved}))
                count = sum(pending for _,pending in saved)
                status = f" ({count} pending merge)" if count else ""
                self.footer.setText(f"Saved to {scope} memory{status}.")
        except (sqlite3.Error,ValueError) as exc:
            self.footer.setText(f"Could not save a memory. {exc}")

    def receive(self, msg):
        kind = msg["type"]
        if kind == "summary":
            pending = self.pending_summaries.pop((msg["id"],msg["turn"]),None)
            if not pending or not self.memory or (self.deleting and msg["id"] in self.deleting[0]):
                return
            session,exchange = pending[:2]
            try:
                if msg.get("error"):
                    raise ValueError(msg["error"])
                self.memory.save_summary(session,exchange,msg.get("text"))
            except (sqlite3.Error,ValueError) as exc:
                if session is self.active and session.turn==msg["turn"]:
                    self.footer.setText(f"Agent memory skipped. {exc}")
            return
        if kind == "online":
            self.catalog = {name:info for name,info in msg["tools"].items() if name in TOOLS}
            self.show_permissions()
            return
        if kind in ("reviewed", "merged", "released", "sandbox_error"):
            self.sandbox_result(msg)
            return
        if kind in ("deleted", "delete_error"):
            self.deleted(msg)
            return
        if kind == "offline":
            hint = " Check "+msg["log"]+" for diagnostics." if msg.get("log") else ""
            self.pending_summaries.clear()
            self.child_deletion = None
            for session in self.sessions:
                if session.vision is None:
                    session.vision = False
            if self.file_job:
                self.sandbox_result(dict(id=self.file_job[0].id, type="sandbox_error", text="SDK disconnected."))
            if self.deleting:
                self.delete_failed("SDK disconnected.")
            for s in self.sessions:
                s.batch = None
                if s.queued:
                    s.queued = False
                    self.child_result(s,"error","SDK disconnected.")
            for s in self.sessions:
                if s.busy:
                    s.redirect = None
                    self.receive(dict(id=s.id, turn=s.turn, type="error",
                                      text="SDK stopped. Check Node.js and the Studio dependencies."+hint))
            self.footer.setText("SDK disconnected. Your next message will restart it."+hint)
            self.render()
            return
        s = next((s for s in self.sessions if s.id == msg.get("id")), None)
        if kind=="vision":
            if s and s.engine==msg.get("engine","ollama") and s.vision_model==msg.get("model"):
                s.vision = msg.get("vision") is True
                self.render()
            return
        if kind == "learn":
            if s and s.learn_reply and s.learn_reply[0]==msg.get("turn"):
                _,prompt,reply,wrote = s.learn_reply
                s.learn_reply = None
                if not self.deleting or s.id not in self.deleting[0]:
                    self.learn_from_turn(s,prompt,reply,msg["revisions"],wrote)
            return
        if not s or msg.get("turn") != s.turn or not s.busy:
            return
        if kind=="queue":
            s.waiting_model = msg["waiting"]
            if not s.waiting_model and s.performance and s.performance.number==s.turn:
                values = s.performance.values
                values["Queue wait"] = values.get("Queue wait",0)+msg["ms"]
            self.render()
            return
        if kind=="first_text":
            if s.performance and s.performance.number==s.turn:
                s.performance.values["First text"] = msg["ms"]
                self.performance.show_turn(self.active.performance)
            return
        if kind=="delta":
            if s.stopping:
                return
            old_status = s.status
            if s.preview_step!=msg.get("step"):
                if s.preview and s.sentences:
                    # Each model call has its own prefix, even on a retry without tools.
                    s.sentences = Sentences()
                self.clear_preview(s)
                s.preview_step = msg.get("step")
            s.preview += msg["text"]
            # A Markdown fence can straddle streamed chunks.
            if "`" in msg["text"]:
                s.coding = bool(s.preview.count("```") % 2)
            if s.status != old_status:
                self.render()
            self.show_preview(s,msg["text"])
            self.speak_delta(s,msg["text"])
            return
        if kind in ("approval","activity","delegate") and s.preview and s.sentences:
            # A preamble must not keep the player open during approval, or
            # consume the beginning of the next model response.
            s.sentences = Sentences()
            self.audio = deque(line for line in self.audio if (line.sid,line.turn)!=(s.id,s.turn))
            line = self.current_line
            if line and (line.sid,line.turn)==(s.id,s.turn):
                self.speech.seal()
        if kind in ("approval","activity","delegate","final","error","cancelled","compacted"):
            self.clear_preview(s)
        if kind == "delegate":
            self.delegate(s,msg)
        elif kind == "ready":
            s.ready = True
            if "vision" in msg:
                s.vision_model,s.vision = s.model,msg["vision"]
            s.sandboxed = bool(msg.get("sandbox"))
            s.limit = msg.get("limit")
            self.save(s)
        elif kind == "usage":
            s.limit = msg["limit"]
            if s.performance and s.performance.number==s.turn and msg.get("stats"):
                s.performance.stats = msg["stats"]
            if msg.get("used") is not None:
                if s.recent_only:
                    s.recent_used = msg["used"]
                else:
                    s.used, s.estimated = msg["used"], False
        elif kind == "compression":
            s.compressing = msg["phase"] == "started"
            if s.compressing:
                self.footer.setText(f"{s.name} is compressing context. Your full chat stays here.")
                self.queue_cue(s, "progress", "compression", f"Agent {s.agent} is compressing context.")
            else:
                self.compression_result(s, msg, msg["phase"] == "completed")
        elif kind == "online_used":
            self.record_online_use(s)
        elif kind == "research_blocked":
            self.add(s,"Studio",msg["reason"])
        elif kind == "approval":
            s.requests[msg["token"]] = msg
            self.maybe_approve(s, msg["token"])
            if msg["token"] in s.requests:
                tool = msg["tool"]
                action = APPROVALS.get(tool, "use "+EXTRA.get(tool,"a tool"))
                self.queue_cue(s, "approval", tool, f"Agent {s.agent} needs approval to {action}.")
        elif kind == "sources":
            if not s.stopping:
                links = "\n".join(f"{row['title']}  {row['url']}" for row in msg["links"])
                self.add(s, "Web results", links)
        elif kind == "activity":
            s.reviewing = True
            s.running_tools = max(0, s.running_tools-1)
            pending = s.pending_actions.pop(msg.get("token"),None)
            if pending:
                index,tool,approval = pending
                if tool=="editor" and msg.get("failed") and msg.get("reason"):
                    s.action_details[index] = (str(msg["reason"])[:500]+"\n\n"+s.action_details.get(index,""))[:8000]
                title = (TOOLS.get(tool,tool)+" failed" if msg.get("failed")
                         else COMPLETED.get(tool,EXTRA.get(tool,tool)))
                s.messages[index][1] = f"{title}   /   {approval}"
                if s is self.active:
                    bar = self.log.verticalScrollBar()
                    self.redraw_log(keep_position=bar.value()<bar.maximum()-4)
            group = ACTIVITIES.get(msg.get("tool"))
            if group:
                done, failed = UPDATES[group]
                phrase = f"Agent {s.agent}, {failed}." if msg.get("failed") else f"Agent {s.agent} {done}."
                self.queue_cue(s, "progress", group, phrase)
        elif kind == "command":
            s.command = msg["token"]
        elif kind == "proceeded":
            if msg["count"]:
                s.command = None
                self.add(s, "Studio", "Continuing while the command runs.")
            else:
                self.add(s, "Studio", "No foreground command could be detached.")
        elif kind == "notice":
            self.add(s, "Studio", msg["text"])
        elif kind in ("final", "error", "cancelled", "compacted"):
            s.waiting_model = False
            if s.performance and s.performance.number==s.turn:
                s.performance.mark("Turn complete")
            if kind!="final":
                self.discard_stream(s)
            # A cancellation can arrive after copying and before the SDK is ready.
            if not s.sandboxed and self.sandbox_path(s).is_dir():
                s.sandboxed = True
            self.stop_batch(s)
            redirect, s.redirect = s.redirect, None
            if s.compressing and kind != "compacted":
                self.footer.setText(f"{s.name} stopped compressing context.")
            s.manual_compression = s.compressing = False
            s.busy = s.stopping = False
            s.command = None
            s.running_tools = 0
            s.requests.clear()
            s.pending_actions.clear()
            self.clear_cues(s)
            if kind == "compacted":
                self.compression_result(s, msg, msg["changed"])
            elif kind == "final":
                self.add(s, "Cline", msg["text"])
                prompt = next((value for role,value in reversed(s.messages) if role in ("You","Assignment")),"")
                if not redirect:
                    self.remember_exchange(s,prompt,msg)
                if not redirect and not s.parent_id and project_save_requested(prompt):
                    self.save_requested_summary(s,msg["text"])
                if not redirect and s.agent not in self.roster.muted and s.silenced_turn!=s.turn:
                    text = s.sentences.finish(msg["text"]) if s.sentences else speech_text(msg["text"])
                    self.queue_report(s,text)
                if self.current_line and self.current_line.sid==s.id and self.current_line.turn==s.turn:
                    self.speech.seal()
                s.sentences = None
            else:
                self.add(s, "Studio", msg.get("text") or ("Interrupted." if redirect else "Task cancelled."))
            self.save(s)
            if s.parent_id and not redirect and kind!="compacted":
                self.child_result(s,kind,msg.get("text",""))
            if redirect:
                self.run(s,redirect[0],attachments=redirect[1])
            elif s.discard_on_stop:
                self.finish_cancel(s)
        self.render()

    def compression_result(self, s, msg, changed):
        if changed and msg.get("used"):
            s.used, s.limit, s.estimated = msg["used"], msg["limit"], True
        text = ("Context compressed. Full chat retained." if changed
                else "Context unchanged. No smaller summary was saved.")
        self.add(s, "Studio", text)
        self.footer.setText(f"{s.name}   /   {text}")

    def set_read_aloud(self, enabled):
        number = self.active.agent
        if enabled:
            self.roster.muted.discard(number)
        else:
            self.roster.muted.add(number)
            if self.active.sentences:
                self.active.silenced_turn = self.active.turn
            self.audio = deque(line for line in self.audio if line.agent != number)
            if self.speaking == number:
                self.stop_current()
                self.play_next()
        self.save_roster()
        self.render()

    def clear_cues(self, s, approvals_only=False):
        pending = {req["tool"] for req in s.requests.values()}
        self.audio = deque(line for line in self.audio if
                           line.sid != s.id or line.kind == "report" or
                           (approvals_only and (line.kind != "approval" or line.key in pending)))

    def queue_cue(self, s, kind, key, text):
        parent = self.parent_session(s)
        voice = parent if parent and kind=="approval" else s
        if s.stopping or voice.agent in self.roster.muted or (kind, key) in s.announced:
            return
        if any(line.sid == s.id and line.kind == kind and line.key == key for line in self.audio):
            return
        cue = VoiceLine(voice.agent, s.id, text, kind, key)
        if kind == "approval":
            # Jump ahead of pending reports, never interrupt the current speaker.
            index = next((i for i, line in enumerate(self.audio) if line.kind != "approval"), len(self.audio))
            self.audio.insert(index, cue)
        else:
            self.audio.append(cue)
        self.play_next()

    def queue_report(self,s,text):
        if not text:
            return
        current = self.current_line
        if current and (current.sid,current.turn)==(s.id,s.turn) and self.speech.append(text):
            return
        # An agent waiting behind another speaker keeps a single queue position.
        for i,line in enumerate(self.audio):
            if (line.sid,line.turn)==(s.id,s.turn):
                self.audio[i] = line._replace(text=line.text+" "+text)
                return
        self.audio.append(VoiceLine(s.agent,s.id,text,turn=s.turn))
        self.play_next()
        self.render()

    def discard_stream(self,s):
        if not s.sentences:
            return
        s.silenced_turn = s.turn
        s.sentences = None
        def belongs(line):
            return line.sid==s.id and line.turn==s.turn
        self.audio = deque(line for line in self.audio if not belongs(line))
        if self.current_line and belongs(self.current_line):
            self.stop_current()
            self.play_next()

    def playback_timing(self,sample):
        line = self.current_line
        if not line or not line.turn:
            return
        s = next((s for s in self.sessions if s.id==line.sid),None)
        if s and s.performance and s.performance.number==line.turn:
            s.performance.playback(sample)
            if s is self.active:
                self.performance.show_turn(s.performance)

    def play_next(self):
        if self.speaking is not None or self.recording or self.deleting or not self.audio:
            return
        line = self.current_line = self.audio.popleft()
        self.speaking, self.playing_id = line.agent, line.sid
        if line.kind == "report":
            source = next((s for s in self.sessions if s.id==line.sid and s.turn==line.turn),None)
            if source and source.busy and source.sentences:
                self.speech.say(line.text,stream=True)
            else:
                self.speech.say(line.text)
        else:
            s = next(s for s in self.sessions if s.id == line.sid)
            s.announced.add((line.kind, line.key))
            self.speech.cue(line.text)

    def stop_current(self):
        if self.speaking is not None:
            line,self.current_line = self.current_line,None
            if line and line.turn:
                self.audio = deque(row for row in self.audio if (row.sid,row.turn)!=(line.sid,line.turn))
                for s in self.sessions:
                    if s.id==line.sid and s.turn==line.turn:
                        s.silenced_turn = s.turn
            self.speaking = self.playing_id = None
            self.speech.stop()

    def stop_audio(self):
        for s in self.sessions:
            if s.sentences:
                s.silenced_turn = s.turn
        self.audio.clear()
        self.stop_current()
        self.render()

    def spoken(self, ok):
        self.current_line = None
        self.speaking = self.playing_id = None
        if not ok:
            self.footer.setText("Could not play speech. Check Windows speech and ffplay.")
        self.play_next()
        self.render()

    def eventFilter(self, target, event):
        if (event.type() in (QEvent.KeyPress, QEvent.KeyRelease) and event.key() == Qt.Key_Space
                and not event.modifiers() and isinstance(target, QWidget) and target.window() is self):
            if target is self.model or self.model.isAncestorOf(target):
                return False
            if target is self.entry and self.entry.toPlainText():
                return False
            if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
                self.talk()
            return True
        return super().eventFilter(target, event)

    def talk(self):
        if self.deleting or self.file_job or not self.talk_button.isEnabled():
            return
        if self.cancel_recording:
            self.cancel_recording.set()
            if self.whisper.pending:
                self.whisper.stop()
                self.finish_recording("","")
            return
        if self.active.stopping:
            return
        self.recording = self.active
        self.endpoint = self.decode_start = None
        self.cancel_recording = threading.Event()
        self.render()
        threading.Thread(target=self.record, args=(self.cancel_recording,), daemon=True).start()

    def record(self, cancel):
        try:
            audio = capture(cancel, self.volume.emit, self.decoding.emit,
                            lambda: self.detected.emit(cancel), silence_frames=18, raw_audio=True,
                            endpoint=lambda t:setattr(self,"endpoint",t))
            self.recorded.emit(audio, "")
        except Exception as exc:
            self.recorded.emit("", str(exc))

    def interrupt_speech(self, cancel):
        if cancel is self.cancel_recording and not cancel.is_set():
            self.stop_current()
            self.render()

    def begin_decode(self):
        if self.recording:
            self.transcribing = True
            self.render()

    def finish_recording(self, text, error):
        send = (self.recording is self.active and not self.cancel_recording.is_set())
        if send and isinstance(text,bytes):
            self.decode_start = perf_counter()
            self.whisper.transcribe(text)
            return
        self.recording = self.cancel_recording = None
        self.transcribing = False
        self.render()
        if send and text:
            if self.entry.toPlainText().strip():
                self.entry.appendPlainText(text)
            else:
                self.entry.setPlainText(text)
                self.submit((self.endpoint,self.decode_start) if self.endpoint and self.decode_start else None)
        elif send:
            self.footer.setText(error or "No speech detected. Press Space to try again.")
        self.play_next()
        self.render()

    def exit_choice(self, children):
        box = QMessageBox(QMessageBox.Question,f"Close {TITLE}?",
                          "Keep working copies for your saved chats?",
                          QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,self)
        box.button(QMessageBox.Save).setText("Keep sandboxes")
        box.button(QMessageBox.Discard).setText("Discard sandboxes")
        detail = ("Closing stops all agents. Keep reopens each chat with its working files. "
                  "Discard deletes unmerged changes from all chats. Neither option changes your project.")
        if children:
            detail += ("\n\nKeep also restores child agents idle with their parent links and private notes. "
                       "Discard removes child chats, files and private notes.")
        box.setInformativeText(detail)
        box.setDefaultButton(QMessageBox.Save)
        box.setEscapeButton(QMessageBox.Cancel)
        choice = box.exec_()
        box.deleteLater()
        return choice

    def closeEvent(self, event):
        if self.memory is None:
            super().closeEvent(event)
            return
        if self.deleting or self.file_job:
            event.ignore()
            return
        data = self.history_dir.parent
        children = self.retired_children | {s.id for s in self.sessions if s.parent_id}
        ids = set(self.items) | {s.id for s in self.sessions} | children
        keep = True
        if children or any(s.busy for s in self.sessions) or any((data/"sandboxes"/sid).exists() for sid in ids):
            choice = self.exit_choice(children)
            if (choice not in (QMessageBox.Save,QMessageBox.Discard) or self.deleting or self.file_job
                    or any(s.parent_id and s.id not in children for s in self.sessions)):
                event.ignore()
                return
            keep = choice == QMessageBox.Save
        retained = {s.id:s.agent in self.roster.muted for s in self.sessions if keep and s.parent_id}
        if children:
            self.roster.kept_children = retained
            if not self.save_roster():
                event.ignore()
                return
        children.difference_update(retained)
        if self.cancel_recording:
            self.cancel_recording.set()
        self.whisper.stop()
        self.stop_audio()
        if isinstance(self.speech,Narrator):
            self.speech.shutdown()
        self.memory_timer.stop()
        self.pool.cancel.set()
        self.ollama.cancel_startup()
        failures = []
        # Ignore late worker events after the close decision.
        self.runtime.event.disconnect(self.receive)
        self.pending_summaries.clear()
        for s in self.sessions:
            if s.batch:
                self.add(s,"Studio","Delegation stopped when Studio closed. Start a new assignment to continue.")
                self.save(s)
        try:
            self.runtime.shutdown(children,retained)
        except OSError as exc:
            failures.append(str(exc))
        self.shutdown_engines(failures)
        retired = not failures
        for sid in ids:
            try:
                if sid in children:
                    self.memory.delete_chat(sid)
                    discard(data,sid)
                    if retired:
                        (self.history_dir/(sid+".json")).unlink(missing_ok=True)
                    continue
                if not ((data/"sandboxes"/sid).exists() or (data/"sandbox-state"/(sid+".json")).exists()
                        or any(s.id == sid for s in self.sessions)):
                    continue
                if keep:
                    keep_copy(data,sid)
                    continue
                if self.memory:
                    self.memory.discard(sid)
                discard(data, sid)
                forget_copy(data, sid)
            except (OSError, ValueError, sqlite3.Error) as exc:
                failures.append(str(exc))
        for child in self.sessions:
            if child.id in children:
                try:
                    self.memory.delete_agent(child.agent)
                except sqlite3.Error as exc:
                    failures.append(str(exc))
        if self.memory:
            self.memory.close()
            self.memory = None
        if failures:
            QMessageBox.warning(self, "Cleanup incomplete", f"Studio could not finish cleanup. {failures[0]}")
        QApplication.instance().removeEventFilter(self)
        super().closeEvent(event)


if __name__ == "__main__":
    set_taskbar_identity()
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setApplicationName(TITLE)
    app.setWindowIcon(QIcon(str(shell_icon(DATA))))
    DATA.mkdir(parents=True, exist_ok=True)
    lock = QLockFile(str(DATA/"studio.lock"))
    if not lock.tryLock(100):
        valid, pid, _, _ = lock.getLockInfo()
        if not valid or not focus_window(pid):
            QMessageBox.information(None, TITLE, f"{TITLE} is already starting or open.")
            sys.exit(0)
        sys.exit(0)
    if (APP/"release.txt").is_file():
        from installation import prepare
        if not prepare(app):
            sys.exit(0)
    window = Studio()
    window.show()
    sys.exit(app.exec_())
