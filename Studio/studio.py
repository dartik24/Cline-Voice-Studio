"""Windows desktop client for independent local Cline SDK sessions."""
import html
import json
from pathlib import Path
import sys
import threading
from collections import deque
from typing import NamedTuple

from PyQt5.QtCore import Qt, QEvent, QLockFile, QTimer, pyqtSignal
from PyQt5.QtGui import QIcon, QPixmap
from PyQt5.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog,
                             QFrame, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
                             QMenu, QMessageBox, QPlainTextEdit, QPushButton, QTextBrowser,
                             QVBoxLayout, QWidget)

from engine import APP, DATA, DEFAULT_MODEL, Runtime, Session, Roster, history, write_json
from permissions import Permissions, TOOLS, allowed, load_defaults
from startup import TITLE, Ollama, focus_window
from identity import set_taskbar_identity, shell_icon

# Reuse the working audio stack without starting the VS Code client.
sys.path.insert(0, str(APP.parent/"Avatar"))
from spoken import speech_text
from conversation import capture, load_whisper
from orbit import Orbit, accent
from services import Speech


class VoiceLine(NamedTuple):
    agent: int
    sid: str
    text: str
    kind: str = "report"
    key: str = ""


# Short fixed phrases keep private filenames, commands and tool output out of speech.
APPROVALS = {
    "read_files": "read files", "search_codebase": "search the code",
    "editor": "edit files", "apply_patch": "apply a patch",
    "run_commands": "run a command", "fetch_web_content": "open a web page",
    "web_search": "search the web",
}
ACTIVITIES = {
    "read_files": "inspection", "search_codebase": "inspection",
    "editor": "editing", "apply_patch": "editing",
    "run_commands": "command", "fetch_web_content": "web", "web_search": "web",
}
UPDATES = {
    "inspection": ("checked the files", "file check failed"),
    "editing": ("updated files", "edit failed"),
    "command": ("ran a command", "command failed"),
    "web": ("checked the web", "web request failed"),
}


def warm_whisper():
    try:
        load_whisper()
    except Exception:
        # First capture retries the load and reports any error in the window.
        pass


class Composer(QPlainTextEdit):
    submit = pyqtSignal()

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


class Studio(QWidget):
    recorded = pyqtSignal(str, str)
    volume = pyqtSignal(float)
    decoding = pyqtSignal()
    detected = pyqtSignal(object)

    def __init__(self, data=DATA, runtime=Runtime, speaker=Speech, discover=True):
        super().__init__()
        self.setWindowTitle(TITLE)
        self.setWindowIcon(QIcon(str(shell_icon(data))))
        self.starting = discover
        self.resize(1190, 830)
        self.setMinimumSize(1030, 700)
        self.setStyleSheet((APP/"studio.qss").read_text(encoding="utf-8"))
        self.history_dir = data/"history"
        self.history_dir.mkdir(parents=True, exist_ok=True)
        self.runtime = runtime(data, self)
        self.runtime.event.connect(self.receive)
        self.speech = speaker(self)
        self.speech.finished.connect(self.spoken)
        self.audio = deque()
        self.speaking = self.playing_id = None
        self.recording = None
        self.cancel_recording = None
        self.transcribing = False
        self.settings_path = data/"auto-approve.json"
        self.defaults = load_defaults(self.settings_path)
        self.sessions = []
        self.deleting = None
        self.delete_timer = QTimer(self)
        self.delete_timer.setSingleShot(True)
        self.delete_timer.timeout.connect(lambda: self.delete_failed("Cline did not respond in time."))
        self.index = 0
        self.hover_index = -1
        self.build()
        self.recorded.connect(self.finish_recording)
        self.volume.connect(lambda n: setattr(self.orb, "level", n))
        self.decoding.connect(self.begin_decode)
        self.detected.connect(self.interrupt_speech)
        self.load_history()
        self.select(0)
        if self.roster.legacy:
            self.save_roster()
        QApplication.instance().installEventFilter(self)
        if discover:
            self.footer.setText("Connecting to local Ollama...")
            self.ollama = Ollama(self)
            self.ollama.finished.connect(self.models_loaded)
            self.ollama.check()
            QTimer.singleShot(0, self.warm_start)

    def warm_start(self):
        if not self.isVisible():
            return
        try:
            self.runtime.start()
        except OSError:
            pass  # The normal send path retries and reports the error.
        threading.Thread(target=warm_whisper, daemon=True).start()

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
        brand.setSpacing(9)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(32, 32))
        brand.addWidget(logo)
        brand.addWidget(label("Voice Studio", "brand"), 1)
        side.addLayout(brand)
        side.addWidget(label("CLINE   /   LOCAL SDK", "eyebrow"))
        self.orb = Orbit()
        self.orb.selected.connect(self.select)
        self.orb.hovered.connect(self.hover)
        self.orb.clicked.connect(self.talk)
        self.orb.menu_requested.connect(self.agent_menu)
        side.addWidget(self.orb, 5)
        self.audio_status = label("Voice ready", "soft")
        self.audio_status.setAlignment(Qt.AlignCenter)
        side.addWidget(self.audio_status)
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
        top.addWidget(self.status)
        top.addStretch()
        self.mode = QComboBox()
        self.mode.addItems(["Act", "Plan"])
        self.mode.currentTextChanged.connect(self.change_mode)
        self.mode.setToolTip("Plan limits this agent to read and search tools.")
        self.approvals = button("Auto-approve", self.configure_approvals)
        top.addWidget(self.approvals)
        top.addWidget(self.mode)
        self.cancel_button = button("Cancel task", self.cancel, "danger")
        top.addWidget(self.cancel_button)
        main.addLayout(top)
        row = QHBoxLayout()
        self.workspace = button("", self.choose_folder, "folder")
        row.addWidget(self.workspace, 1)
        row.addWidget(label("Ollama", "soft"))
        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.setMinimumWidth(210)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.model.editTextChanged.connect(lambda v: setattr(self.active, "model", v.strip()))
        row.addWidget(self.model)
        main.addLayout(row)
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
        self.log = QTextBrowser()
        self.log.setOpenLinks(False)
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
        self.entry = Composer()
        self.entry.setPlaceholderText("Send a message   /   Shift+Enter for a new line")
        self.entry.setFixedHeight(80)
        self.entry.submit.connect(self.submit)
        main.addWidget(self.entry)
        toolbar = QHBoxLayout()
        self.talk_button = button("Talk   [Space]", self.talk)
        toolbar.addWidget(self.talk_button)
        self.read_aloud = QCheckBox("Read replies")
        self.read_aloud.setChecked(True)
        self.read_aloud.toggled.connect(self.set_read_aloud)
        toolbar.addWidget(self.read_aloud)
        self.mute = button("Stop audio", self.stop_audio)
        self.mute.setToolTip("Stop playback and clear the queue for all agents")
        toolbar.addWidget(self.mute)
        toolbar.addStretch()
        self.send_button = button("Send", self.submit, "accent")
        toolbar.addWidget(self.send_button)
        main.addLayout(toolbar)
        self.footer = label("Local Whisper   /   Google speech with Windows fallback", "soft")
        self.footer.setWordWrap(True)
        main.addWidget(self.footer)

    def suggest(self, prompt):
        if not self.entry.toPlainText().strip():
            self.entry.setPlainText(prompt)
            self.entry.moveCursor(self.entry.textCursor().End)
        self.entry.setFocus()

    def models_loaded(self, names, message):
        self.starting = False
        if names and DEFAULT_MODEL not in names:
            for session in self.sessions:
                if not session.ready and not session.messages and session.model == DEFAULT_MODEL:
                    session.model = names[0]
        self.model.blockSignals(True)
        self.model.clear()
        self.model.addItems(names)
        self.model.setEditText(self.active.model)
        self.model.blockSignals(False)
        if message or self.footer.text() == "Connecting to local Ollama...":
            self.footer.setText(message or "Local Whisper   /   Google speech with Windows fallback")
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
        s = Session(model=self.active.model, agent=self.next_number())
        self.sessions.append(s)
        self.render()
        self.footer.setText(f"{s.name} added. Click its floating shape to select it.")
        self.save_roster()

    def change_mode(self, mode):
        self.active.mode = mode.lower()
        self.show_permissions()

    def show_permissions(self):
        tools = allowed(self.active, self.defaults)
        count = len(tools)
        self.approvals.setText(f"Auto-approve ({count})" if count else "Auto-approve")
        self.approvals.setToolTip(", ".join(TOOLS[t] for t in TOOLS if t in tools)
                                  or "Review every tool request")

    def configure_approvals(self):
        s = self.active
        dialog = Permissions(self, s, self.defaults)
        if dialog.exec_():
            self.set_approvals(s, *dialog.choices())
        dialog.deleteLater()

    def set_approvals(self, s, overrides, defaults):
        if defaults != self.defaults:
            try:
                write_json(self.settings_path, sorted(defaults))
            except OSError as exc:
                self.footer.setText(f"Could not save auto-approval settings. {exc}")
                return
            self.defaults = defaults
        s.auto_approve = overrides
        for token in list(s.requests):
            self.maybe_approve(s, token)
        self.render()

    def maybe_approve(self, s, token):
        req = s.requests.get(token)
        if s.busy and not s.stopping and req and req["tool"] in allowed(s, self.defaults):
            self.respond(s, token, True, automatic=True)

    def select(self, index):
        if self.recording:
            return
        self.footer.setText("Local Whisper   /   Google speech with Windows fallback")
        self.active.draft = self.entry.toPlainText()
        self.index = index
        self.hover_index = -1
        s = self.active
        s.unread = False
        self.recent.setCurrentItem(self.items.get(s.id))
        self.read_aloud.setToolTip(f"{s.name} only. Local Windows cues. Google replies with Windows fallback.")
        self.read_aloud.setAccessibleName(f"Read replies for {s.name}")
        self.read_aloud.blockSignals(True)
        self.read_aloud.setChecked(s.agent not in self.roster.muted)
        self.read_aloud.blockSignals(False)
        self.heading.setText(s.name)
        self.heading.setStyleSheet(f"color:{accent(s.agent-1).name()}")
        self.entry.setPlainText(s.draft)
        self.entry.moveCursor(self.entry.textCursor().End)
        self.model.setEditText(s.model)
        self.mode.setCurrentText(s.mode.title())
        self.log.clear()
        for role, text in s.messages:
            self.draw(role, text)
        self.render()
        self.entry.setFocus()

    def render(self):
        s = self.active
        listening = bool(self.recording)
        speaker = next((i for i, agent in enumerate(self.sessions) if agent.agent == self.speaking), None)
        self.orb.sync(self.sessions, self.index, speaker, listening)
        self.add_button.setEnabled(not listening)
        self.recent.setEnabled(not listening)
        self.manage.setEnabled(not listening)
        self.show_permissions()
        self.audio_label()
        self.status.setText(s.status)
        self.welcome.setVisible(not s.messages)
        self.log.setVisible(bool(s.messages))
        self.new_button.setEnabled(not s.busy and not listening)
        self.workspace.setText("Folder   /   " + (Path(s.folder).name or s.folder if s.folder else "Choose workspace"))
        self.workspace.setToolTip(s.folder or "Select a working directory")
        for w in (self.model, self.workspace):
            w.setEnabled(not s.busy and not listening and not s.ready)
        self.mode.setEnabled(not s.busy and not listening)
        self.cancel_button.setVisible(s.busy)
        self.cancel_button.setEnabled(not s.stopping)
        self.talk_button.setText("Cancel recording" if listening else "Talk   [Space]")
        self.talk_button.setEnabled(not s.stopping)
        self.send_button.setText("Interrupt" if s.busy else "Send")
        self.send_button.setToolTip("Stop this turn and send a correction" if s.busy else "Send this task")
        self.send_button.setEnabled(not self.starting and not listening and not s.stopping)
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
                title = "Search the web using DuckDuckGo" if req["tool"] == "web_search" else req["tool"]
                self.review_title.setText(f"{s.name}   /   Review {title}")
                self.preview.setPlainText(json.dumps(req["input"], ensure_ascii=False, indent=2))

    def draw(self, role, text):
        color = {"You":"#aabedb", "Cline":accent(self.active.agent-1).name()}.get(role, "#ffcb88")
        owner = self.active.name + (" (Legacy)" if self.active.legacy else "")
        author = owner if role == "Cline" else f"{role}   /   {owner}"
        body = html.escape(text).replace("\n", "<br>")
        self.log.append(f'<p style="margin-top:12px;color:{color}"><b>{html.escape(author)}</b></p>'
                        f'<p style="margin-bottom:10px;white-space:pre-wrap">{body}</p>')
        self.log.verticalScrollBar().setValue(self.log.verticalScrollBar().maximum())

    def add(self, s, role, text):
        s.messages.append([role, text])
        if s is self.active:
            self.draw(role, text)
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
        latest = {}
        self.items = {}
        for s in reversed(records):
            latest[s.agent] = s
            self.history_item(s)
        for number in sorted(self.roster.numbers):
            folder = str(APP.parent/"task") if number == 1 else ""
            self.sessions.append(latest.get(number) or Session(folder, agent=number))


    def save_roster(self):
        self.roster.numbers = {s.agent for s in self.sessions}
        try:
            self.roster.save()
        except OSError as exc:
            self.footer.setText(f"Could not save the agent list. {exc}")

    def history_item(self, s):
        item = self.items.get(s.id)
        if item is not None:
            self.recent.takeItem(self.recent.row(item))
        else:
            item = self.items[s.id] = QListWidgetItem()
            item.setData(Qt.UserRole, s.id)
            item.setData(Qt.UserRole + 1, s.agent)
            dot = QPixmap(9, 9)
            dot.fill(accent(s.agent-1))
            item.setIcon(QIcon(dot))
        owner = s.name + (" (Legacy)" if s.legacy else "")
        item.setText(f"{owner}   /   {s.title}")
        info = "\nOriginal agent unknown. Assigned a shape for this chat." if s.legacy else ""
        item.setToolTip(f"{owner}\n{s.title}\n{s.folder}{info}")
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
        self.replace(Session(self.active.folder, self.active.model, self.active.agent))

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
        if owner.busy:
            self.recent.setCurrentItem(self.items.get(self.active.id))
            self.footer.setText(f"{owner.name} is working. Wait for it to finish before reopening this chat.")
            return
        try:
            saved = Session.load(self.history_dir/(sid+".json"))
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
        chat = menu.addAction("Delete current chat...")
        chat.setEnabled(s.id in self.items and not s.busy)
        agent = menu.addAction(f"Delete {s.name}...")
        agent.setEnabled(not s.busy)
        choice = menu.exec_(pos)
        if choice is agent:
            self.delete_agent(index)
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

    def delete_chat(self, item):
        sid = item.data(Qt.UserRole)
        if self.recording or self.deleting:
            return
        if any(s.id == sid and s.busy for s in self.sessions):
            self.footer.setText("Finish or cancel the running task before deleting its chat.")
            return
        question = f"Delete this conversation and its saved Cline context?\n\n{item.text()}\n\nThis cannot be undone."
        if QMessageBox.question(self, "Delete conversation?", question,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.begin_delete([sid])

    def delete_agent(self, index):
        s = self.sessions[index]
        if self.recording or self.deleting:
            return
        if s.busy:
            self.footer.setText(f"Finish or cancel {s.name}'s task before deleting it.")
            return
        ids = [sid for sid, item in self.items.items() if item.data(Qt.UserRole+1) == s.agent]
        question = (f"Delete {s.name}, its draft and all {len(ids)} saved conversations, "
                    "including their Cline context?\n\nThis cannot be undone. Workspace files are kept.")
        if len(self.sessions) == 1:
            question += "\nA new empty agent will take its place."
        if QMessageBox.question(self, f"Delete {s.name}?", question,
                                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
            self.begin_delete(ids, s)

    def begin_delete(self, ids, agent=None):
        self.deleting = (deque(ids), agent)
        self.setEnabled(False)
        self.footer.setText("Deleting saved conversations...")
        self.delete_next()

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
            self.remove_agent(agent)
        self.deleting = None
        self.setEnabled(True)
        self.play_next()
        self.render()
        self.footer.setText("Agent deleted." if agent else "Conversation deleted.")
        self.save_roster()

    def delete_failed(self, reason):
        self.delete_timer.stop()
        self.deleting = None
        self.setEnabled(True)
        self.play_next()
        self.render()
        self.footer.setText(f"Deletion stopped. {reason}")
        self.save_roster()

    def deleted(self, msg):
        sid = msg.get("id")
        if not self.deleting or not self.deleting[0] or sid != self.deleting[0][0]:
            return
        self.delete_timer.stop()
        if msg["type"] == "delete_error":
            self.delete_failed(msg["text"])
            return
        try:
            (self.history_dir/(sid+".json")).unlink(missing_ok=True)
        except OSError as exc:
            self.delete_failed(f"Cline context removed but the transcript remains. {exc}")
            return
        ids, agent = self.deleting
        ids.popleft()
        self.roster.legacy.pop(sid, None)
        item = self.items.pop(sid)
        self.recent.takeItem(self.recent.row(item))
        self.audio = deque(row for row in self.audio if row.sid != sid)
        if self.playing_id == sid:
            self.stop_current()
        for index, s in enumerate(self.sessions):
            if s.id == sid:
                blank = Session(s.folder, s.model, s.agent)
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
        if not self.sessions:
            self.sessions.append(Session(str(APP.parent/"task"), agent=self.next_number()))
        self.orb.reset_satellites()
        if selected is agent:
            self.entry.clear()
            self.index = min(self.index, len(self.sessions)-1)
            self.entry.setPlainText(self.active.draft)
        else:
            self.index = self.sessions.index(selected)
        self.select(self.index)

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "Choose workspace", self.active.folder or str(APP.parent))
        if folder:
            self.active.folder = folder
            self.render()
        return folder

    def dispatch(self, s, op, **fields):
        try:
            self.runtime.send(dict(id=s.id, op=op, turn=s.turn, **fields))
        except OSError as exc:
            self.receive(dict(id=s.id, type="error", turn=s.turn, text=f"Cannot start Node.js. {exc}"))

    def submit(self):
        if not self.send_button.isEnabled():
            return
        prompt = self.entry.toPlainText().strip()
        if not prompt:
            return
        s = self.active
        if not s.folder and not self.choose_folder():
            return
        if not Path(s.folder).is_dir() or not s.model:
            self.footer.setText("Select an existing folder and enter a local Ollama model name.")
            return
        for other in self.sessions:
            if s.busy or not other.busy or other.mode != "act" or s.mode != "act":
                continue
            a, b = Path(s.folder).resolve(), Path(other.folder).resolve()
            if a == b or a in b.parents or b in a.parents:
                if QMessageBox.question(self, "Shared files",
                        "Both agents could edit the same files. Continue in this folder?",
                        QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                    return
                break
        self.entry.clear()
        if s.busy:
            s.redirect = prompt
            self.cancel()
        else:
            self.run(s, prompt)

    def run(self, s, prompt):
        s.busy = True
        s.turn += 1
        s.announced.clear()
        self.add(s, "You", prompt)
        self.save(s)
        self.render()
        self.dispatch(s, "run", resume=s.ready, folder=s.folder, prompt=prompt,
                      mode=s.mode, model=s.model)

    def cancel(self):
        s = self.active
        if s.busy and not s.stopping:
            s.stopping = True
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

    def respond(self, s, token, approve, automatic=False):
        req = s.requests.pop(token)
        if approve:
            s.running_tools += 1
        self.clear_cues(s, approvals_only=True)
        action = "Auto-approved" if automatic else ("Approved" if approve else "Rejected")
        self.add(s, "Studio", f"{action} {req['tool']}")
        self.dispatch(s, "answer", token=token, approve=approve)

    def detach(self):
        s = self.active
        if s.busy and s.command and not s.stopping:
            self.dispatch(s, "proceed", token=s.command)

    def receive(self, msg):
        kind = msg["type"]
        if kind in ("deleted", "delete_error"):
            self.deleted(msg)
            return
        if kind == "offline":
            if self.deleting:
                self.delete_failed("SDK disconnected.")
            for s in self.sessions:
                if s.busy:
                    s.redirect = None
                    self.receive(dict(id=s.id, turn=s.turn, type="error",
                                      text="SDK stopped. Check Node.js and the Studio dependencies."))
            self.footer.setText("SDK disconnected. Your next message will restart it.")
            return
        s = next((s for s in self.sessions if s.id == msg.get("id")), None)
        if not s or msg.get("turn") != s.turn or not s.busy:
            return
        if kind == "ready":
            s.ready = True
            self.save(s)
        elif kind == "approval":
            s.requests[msg["token"]] = msg
            self.maybe_approve(s, msg["token"])
            if msg["token"] in s.requests:
                tool = msg["tool"]
                action = APPROVALS.get(tool, "use a tool")
                self.queue_cue(s, "approval", tool, f"Agent {s.agent} needs approval to {action}.")
        elif kind == "sources":
            if not s.stopping:
                links = "\n".join(f"{row['title']}  {row['url']}" for row in msg["links"])
                self.add(s, "Web results", links)
        elif kind == "activity":
            s.running_tools = max(0, s.running_tools-1)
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
        elif kind in ("final", "error", "cancelled"):
            redirect, s.redirect = s.redirect, None
            s.busy = s.stopping = False
            s.command = None
            s.running_tools = 0
            s.requests.clear()
            self.clear_cues(s)
            if kind == "final":
                self.add(s, "Cline", msg["text"])
                text = speech_text(msg["text"])
                if text and not redirect and s.agent not in self.roster.muted:
                    self.audio.append(VoiceLine(s.agent, s.id, text))
                    self.play_next()
            else:
                self.add(s, "Studio", msg.get("text") or ("Interrupted." if redirect else "Task cancelled."))
            self.save(s)
            if redirect:
                self.run(s, redirect)
        self.render()

    def set_read_aloud(self, enabled):
        number = self.active.agent
        if enabled:
            self.roster.muted.discard(number)
        else:
            self.roster.muted.add(number)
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
        if s.stopping or s.agent in self.roster.muted or (kind, key) in s.announced:
            return
        if any(line.sid == s.id and line.kind == kind and line.key == key for line in self.audio):
            return
        cue = VoiceLine(s.agent, s.id, text, kind, key)
        if kind == "approval":
            # Jump ahead of pending reports, never interrupt the current speaker.
            index = next((i for i, line in enumerate(self.audio) if line.kind != "approval"), len(self.audio))
            self.audio.insert(index, cue)
        else:
            self.audio.append(cue)
        self.play_next()

    def play_next(self):
        if self.speaking is not None or self.recording or self.deleting or not self.audio:
            return
        line = self.audio.popleft()
        self.speaking, self.playing_id = line.agent, line.sid
        if line.kind == "report":
            self.speech.say(line.text)
        else:
            s = next(s for s in self.sessions if s.id == line.sid)
            s.announced.add((line.kind, line.key))
            self.speech.cue(line.text)

    def stop_current(self):
        if self.speaking is not None:
            self.speaking = self.playing_id = None
            self.speech.stop()

    def stop_audio(self):
        self.audio.clear()
        self.stop_current()
        self.render()

    def spoken(self, ok):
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
        if self.deleting:
            return
        if self.cancel_recording:
            self.cancel_recording.set()
            return
        if self.active.stopping:
            return
        self.recording = self.active
        self.cancel_recording = threading.Event()
        self.render()
        threading.Thread(target=self.record, args=(self.cancel_recording,), daemon=True).start()

    def record(self, cancel):
        try:
            text = capture(cancel, self.volume.emit, self.decoding.emit,
                           lambda: self.detected.emit(cancel), silence_frames=18)
            self.recorded.emit(text, "")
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
        self.recording = self.cancel_recording = None
        self.transcribing = False
        self.render()
        if send and text:
            if self.entry.toPlainText().strip():
                self.entry.appendPlainText(text)
            else:
                self.entry.setPlainText(text)
                self.submit()
        elif send:
            self.footer.setText(error or "No speech detected. Press Space to try again.")
        self.play_next()
        self.render()

    def closeEvent(self, event):
        if self.deleting:
            event.ignore()
            return
        if any(s.busy for s in self.sessions):
            if QMessageBox.question(self, "Stop running tasks?",
                    "Closing Studio stops all agents. Close anyway?",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                event.ignore()
                return
        QApplication.instance().removeEventFilter(self)
        if self.cancel_recording:
            self.cancel_recording.set()
        self.stop_audio()
        self.runtime.shutdown()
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
            QMessageBox.information(None, TITLE, "Voice Studio is already starting or open.")
            sys.exit(0)
        # Relaunching the shortcut can also recover a stopped local service.
        service = Ollama()
        service.finished.connect(lambda *_: app.quit())
        service.check()
        sys.exit(app.exec_())
    window = Studio()
    window.show()
    sys.exit(app.exec_())
