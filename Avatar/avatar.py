"""Native Windows desktop avatar for the Cline extension."""
import html
import json
import os
from pathlib import Path
import sys
import threading
import time
from collections import deque

from PyQt5.QtCore import Qt, QTimer, pyqtSignal, QEvent
from PyQt5.QtNetwork import QLocalSocket
from services import Speech, has_session_pipe, steer
from controls import ClineControls
from PyQt5.QtWidgets import (QApplication, QHBoxLayout, QLabel, QLineEdit,
                             QPushButton, QTextBrowser, QVBoxLayout, QWidget)

from conversation import (ACTIVE_STATUSES, Conversation, ROOT, capture, read_json,
                          selected_task, workspace_tasks)
from orb import Orb
from spoken import speech_text
import speech_meter

BRIDGE = Path(os.environ["LOCALAPPDATA"]) / "ClineAvatar/bridge.json"
STYLE = """
QWidget { background:#090f1d; color:#eef6ff; font: 10pt 'Segoe UI'; }
QLabel#title {font: 600 15pt 'Segoe UI';}
QLabel#state {font: 600 16pt 'Segoe UI';}
QLabel#detail {color:#9baec9;}
QLabel#online {color:#65e6c5; font:600 9pt 'Segoe UI';}
QTextBrowser {border:none; background:#101b2d; padding:10px; border-radius:14px; font-size:11pt;}
QPushButton {color:#cfdef4; background:#152339; border:1px solid #253653;
  padding:7px 14px; border-radius:14px; font-weight:600;}
QPushButton:hover {background:#1b314d;}
QPushButton:disabled {color:#728098;}
QLineEdit {background:#111e32; padding:10px 14px; border:1px solid #263952;
  border-radius:17px; font-size:11pt; selection-background-color:#176386;}
QLineEdit:focus {border-color:#4291b3;}
QPushButton#decision:enabled {border:1px solid #75e3fc; color:#9ceaff; font-weight:600;}
QPushButton#talk {background:#75e3fc; color:#071726; padding:12px; border:none;
  border-radius:21px; font-size:11pt;}
QPushButton#talk:hover {background:#a1edff;}
QPushButton#talk:disabled {background:#21344b; color:#829ab4;}
QScrollBar:vertical {width:6px; background:transparent;}
QScrollBar::handle:vertical {background:#324a66; border-radius:3px;}
"""


class Avatar(QWidget):
    recorded = pyqtSignal(str, str)
    level = pyqtSignal(float)
    decoding = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Cline Avatar")
        self.resize(490, 755)
        self.setMinimumSize(400, 585)
        self.setStyleSheet(STYLE)
        self.session = Conversation()
        self.cancel = None
        self.connected = False
        self.pid = None
        self.start_blocked = False
        self.retry_task = 0
        self.voice = Speech(self)
        self.voice.started.connect(self.speaking)
        self.voice.finished.connect(self.spoken)
        self.readback = None
        self.guidance = deque()
        self.sending = False
        self.cline_state = None
        self.speaking_now = False
        self.listening = None
        self.link = QLocalSocket(self)
        self.link.readyRead.connect(self.receive)
        self.link.disconnected.connect(self.lost)
        self.link.errorOccurred.connect(self.lost)
        self.next_connect = 0
        self.buffer = b""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22,19,22,20)
        layout.setSpacing(10)
        header = QHBoxLayout()
        header.addWidget(QLabel("Cline", objectName="title"))
        self.badge = QLabel("Connecting", objectName="online")
        header.addWidget(self.badge)
        header.addStretch()
        self.reset = QPushButton("+  New task")
        self.reset.clicked.connect(self.new)
        header.addWidget(self.reset)
        layout.addLayout(header)
        self.bridge_notice = QLabel("Panel controls only. After this task, run Developer: Reload Window in VS Code to load the updated bridge.", wordWrap=True)
        self.bridge_notice.setStyleSheet("color:#f2cf8a; font-size:9pt;")
        self.bridge_notice.hide()
        layout.addWidget(self.bridge_notice)
        self.orb = Orb()
        self.orb.clicked.connect(self.toggle)
        layout.addWidget(self.orb, 3)
        self.state = QLabel(objectName="state", alignment=Qt.AlignCenter)
        self.detail = QLabel(objectName="detail", alignment=Qt.AlignCenter, wordWrap=True)
        for widget in (self.state, self.detail):
            widget.setTextFormat(Qt.PlainText)
            layout.addWidget(widget)
        self.log = QTextBrowser()
        self.log.setOpenLinks(False)
        self.log.setMinimumHeight(84)
        self.log.setPlaceholderText("Your conversation with Cline will appear here.")
        layout.addWidget(self.log, 2)
        self.controls = ClineControls(self)
        self.controls.heading.connect(self.match_heading)
        layout.addWidget(self.controls)
        self.talk = QPushButton("Talk to Cline", objectName="talk")
        self.talk.clicked.connect(self.toggle)
        layout.addWidget(self.talk)
        row = QHBoxLayout()
        self.entry = QLineEdit(placeholderText="Or type a message...")
        self.entry.setMaxLength(8000)
        self.entry.returnPressed.connect(self.send_entry)
        self.send = QPushButton("Send")
        self.send.clicked.connect(self.send_entry)
        row.addWidget(self.entry,1)
        row.addWidget(self.send)
        layout.addLayout(row)
        self.recorded.connect(self.finish_recording)
        self.decoding.connect(self.transcribing)
        QApplication.instance().installEventFilter(self)
        self.level.connect(lambda value: setattr(self.orb, "level", value))
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(350)
        self.lost()

    def eventFilter(self, target, event):
        if (event.type() in (QEvent.KeyPress, QEvent.KeyRelease)
                and event.key() == Qt.Key_Space and event.modifiers() == Qt.NoModifier
                and isinstance(target, QWidget) and target.window() is self):
            # An empty input after pressing Enter should still allow a voice turn.
            if target is self.entry and self.entry.text():
                return False
            if event.type() == QEvent.KeyPress and not event.isAutoRepeat():
                self.toggle()
            return True
        return super().eventFilter(target, event)

    def claim_readback(self):
        if self.readback is None:
            self.readback = speech_meter.readback_flag()
            self.readback[0] = 1

    def release_readback(self):
        if self.readback is not None:
            self.readback.close()
            self.readback = None

    def render(self):
        busy = self.session.pending
        self.controls.watch(self.session if self.connected else None)
        if not busy:
            self.release_readback()
        connection = "Connected / Direct" if self.controls.direct else "Connected / Panel"
        self.badge.setText(connection if self.connected else "Offline")
        ready = self.connected and not self.start_blocked
        self.talk.setEnabled(ready)
        self.talk.setText("Cancel" if self.cancel else
                          f"{'Interrupt' if busy else 'Talk to'} Cline    [Space]")
        self.send.setText("Interrupt" if busy else "Send")
        self.send.setEnabled(ready and not self.cancel)
        self.reset.setEnabled(not self.cancel and (not busy or time.time() - self.session.started > 15))
        status = self.cline_state
        if self.listening:
            status = self.listening
        elif self.speaking_now:
            status = ("Speaking", "Press Space to interrupt", "speak")
        elif not self.connected:
            status = ("Waiting for Cline", f"Open {ROOT.name} in VS Code with the avatar bridge installed.", "idle")
        elif self.controls.ticket:
            status = (("Waiting for you", "Review the request below", "work")
                      if not self.controls.primary.isHidden() else
                      ("Cline is working", "Speak or type to interrupt", "work"))
        elif not status:
            hint = ("Pause to send a follow-up" if self.session.path else
                    "Your first message starts a new Cline task")
            status = ("Ready to talk", hint, "idle")
        title, detail, self.orb.state = status
        self.state.setText(title)
        self.detail.setText(detail)

    def log_line(self, name, text):
        color = "#79e2fa" if name != "You" else "#a9afd4"
        safe = html.escape(text).replace("\n","<br>")
        self.log.append(f'<p><b style="color:{color}">{name}</b> &nbsp; {safe}</p>')
        bar = self.log.verticalScrollBar()
        bar.setValue(bar.maximum())

    def lost(self, *_):
        self.connected = False
        self.controls.cancel_discovery()
        self.bridge_notice.hide()
        self.sending = False
        if self.cancel:
            self.cancel.set()
        self.render()

    def connect_bridge(self):
        self.next_connect = time.monotonic() + 2
        config = read_json(BRIDGE)
        if not config.get("root") or Path(config["root"]) != ROOT:
            return
        self.buffer = b""
        self.link.connectToServer(config["name"])
        if self.link.waitForConnected(200):
            self.token = config["token"]
            self.write(action="hello", token=self.token)

    def write(self, **msg):
        self.link.write(json.dumps(msg, ensure_ascii=False).encode() + b"\n")
        self.link.flush()

    def receive(self):
        self.buffer += bytes(self.link.readAll())
        while b"\n" in self.buffer:
            raw, self.buffer = self.buffer.split(b"\n",1)
            msg = json.loads(raw)
            if msg.get("ready"):
                self.connected = True
                self.controls.direct = self.write if msg.get("direct") else None
                self.bridge_notice.setVisible("direct" not in msg)
                if self.pid != msg["pid"] or self.start_blocked:
                    self.pid = msg["pid"]
                    self.session = Conversation()
                    self.guidance.clear()
                    self.find_current_task(msg.get("currentTask"))
            elif "controls" in msg:
                reply = msg["controls"]
                if reply.get("turn") != self.controls.turn:
                    continue
                self.controls.receive(reply)
                if reply.get("performed") == "Cancel":
                    self.session.pending = False
                    self.guidance.clear()
                    self.cline_state = ("Task stopped", "Waiting for Cline to offer the next action.", "idle")
                elif reply.get("performed") in ("Retry", "Proceed Anyways", "Resume Task"):
                    self.session.pending = True
                    self.session.started = time.time()
                    self.claim_readback()
                    self.cline_state = ("Thinking", "Cline is continuing the task.", "work")
            elif msg.get("sent"):
                self.sending = False
            elif "error" in msg:
                self.sending = False
                self.session.pending = False
                self.guidance.clear()
                self.cline_state = ("Check VS Code", msg["error"], "idle")
            self.render()

    def find_current_task(self, selected=None):
        self.start_blocked = False
        self.cline_state = None
        tasks = workspace_tasks(self.pid)
        if selected:
            folder = next((path for path in tasks if path.name == selected), None)
            if folder:
                self.attach_task(folder, tasks[folder])
                return
        if not tasks:
            return
        live = [folder for folder in tasks if has_session_pipe(self.token, folder.name)]
        if len(live) == 1:
            self.attach_task(live[0], tasks[live[0]])
        else:
            self.start_blocked = True
            self.cline_state = ("Checking Cline", "Looking for the selected task", "work")
            self.controls.discover()

    def match_heading(self, heading):
        tasks = workspace_tasks(self.pid)
        folder = selected_task(tasks, heading)
        if folder:
            self.attach_task(folder, tasks[folder])
        elif heading or any(meta.get("status") in ACTIVE_STATUSES for meta in tasks.values()):
            self.cline_state = ("Task unclear", "Show the task heading in Cline, or choose + New task.", "idle")
            self.retry_task = time.monotonic() + 2
        else:
            self.start_blocked = False
            self.cline_state = None
        self.render()

    def attach_task(self, folder, meta):
        exchange = self.session.attach(folder, meta)
        self.start_blocked = exchange is None
        if not exchange:
            self.cline_state = ("Loading task", "Waiting for the current conversation.", "work")
            self.retry_task = time.monotonic() + 2
            return
        prompt, reply = exchange
        self.log.clear()
        self.log_line("Avatar", "Connected to the current Cline task.")
        self.log_line("You", prompt)
        if reply:
            self.log_line("Cline", reply)
        if self.session.pending:
            self.claim_readback()
            self.cline_state = ("Cline is working", "Speak or type to interrupt", "work")
        else:
            self.cline_state = ("Ready to talk", "Your next message continues this task.", "idle")

    def new(self):
        self.controls.cancel_discovery()
        self.start_blocked = False
        self.stop_voice()
        self.session = Conversation()
        self.guidance.clear()
        self.cline_state = None
        self.log.clear()
        self.entry.clear()
        self.render()

    def toggle(self):
        if self.cancel:
            self.cancel.set()
            self.listening = ("Cancelling", "Discarding this recording", "idle")
            self.render()
            return
        if not self.talk.isEnabled():
            return
        self.stop_voice()
        self.cancel = threading.Event()
        self.listening = ("Listening", "Pause to send  /  Press Space again to cancel", "listen")
        self.render()
        threading.Thread(target=self.record, args=(self.cancel,), daemon=True).start()

    def transcribing(self):
        if self.cancel and not self.cancel.is_set():
            self.listening = ("Transcribing", "Press Space to cancel", "work")
            self.render()

    def record(self, cancel):
        try:
            text = capture(cancel, self.level.emit, self.decoding.emit)
            self.recorded.emit(text, "")
        except Exception as exc:
            self.recorded.emit("", str(exc))

    def finish_recording(self, text, error):
        cancelled = self.cancel.is_set()
        self.cancel = None
        self.listening = None
        if not cancelled and text and self.connected:
            self.submit(text)
            return
        if not cancelled and not text and not self.session.pending:
            self.cline_state = ("Try again", error or "No speech detected.", "idle")
        self.render()

    def send_entry(self):
        if self.send.isEnabled() and self.entry.text().strip():
            self.submit(self.entry.text().strip())
            self.entry.clear()

    def submit(self, text):
        self.stop_voice()
        self.log_line("You", text)
        self.guidance.append(text)
        self.deliver()
        self.render()

    def deliver(self):
        if not self.guidance or not self.connected or self.start_blocked:
            return
        session = self.session
        if self.sending or (session.pending and session.anchor is None):
            self.cline_state = ("Message waiting", "Waiting for Cline to register the previous message.", "work")
            return
        text = self.guidance.popleft()
        if session.pending:
            try:
                sent = steer(self.token, session.path.name, text)
            except RuntimeError as error:
                self.log_line("Avatar", str(error))
                return
            if not sent:
                self.sending = True
                self.write(action="follow", text=text, session=session.path.name)
            session.redirect(text)
            self.cline_state = (("Guidance sent", "Waiting for Cline to pick up your message.", "work")
                                if sent else ("Queued in Cline", "Cline will read this after the current turn.", "work"))
        else:
            self.sending = True
            session.begin(text, self.pid)
            self.claim_readback()
            self.write(action="follow" if session.path else "start", text=text,
                       session=session.path.name if session.path else None)
            self.cline_state = ("Thinking", f"Cline is working in {ROOT.name}", "work")

    def stop_voice(self):
        self.speaking_now = False
        self.voice.stop()
        speech_meter.stop_standalone()

    def speaking(self):
        self.speaking_now = True
        self.render()

    def spoken(self, ok):
        self.speaking_now = False
        if not ok:
            self.log_line("Avatar", "Speech failed. Check the Windows voice and ffplay.")
        self.render()

    def tick(self):
        if not self.connected:
            if self.link.state() == QLocalSocket.UnconnectedState and time.monotonic() > self.next_connect:
                self.connect_bridge()
            return
        if self.start_blocked and not self.controls.discovering and time.monotonic() >= self.retry_task:
            self.find_current_task()
        state = self.session.poll()
        if state:
            self.update_cline(state)
        if self.guidance:
            self.deliver()
        if self.session.pending and time.time() - self.session.started > 15:
            hint = ("Task controls appear below when available." if self.controls.direct else
                    "Keep the Cline panel visible for task controls.")
            self.cline_state = ("Waiting for Cline", hint, "work")
        self.render()

    def update_cline(self, state):
        if state["status"] in ("cancelled", "failed", "error"):
            if not self.controls.direct:
                self.session = Conversation()
            self.guidance.clear()
            self.cline_state = ("Task stopped", "Check Cline in VS Code for details.", "idle")
        elif state["final"]:
            text = state["text"]
            self.log_line("Cline", text)
            self.cline_state = None
            if not (self.cancel or self.guidance):
                reply = speech_text(text)
                if reply:
                    self.voice.say(reply)
        elif state["tool"].endswith("__speak"):
            self.cline_state = ("Thinking", "Waiting for the completed reply", "work")
        elif state["tool"]:
            self.cline_state = ("Using " + state["tool"][:24], "Waiting for Cline", "work")
        else:
            self.cline_state = ("Thinking", f"Cline is working in {ROOT.name}", "work")

    def closeEvent(self, event):
        QApplication.instance().removeEventFilter(self)
        if self.cancel:
            self.cancel.set()
        self.stop_voice()
        self.release_readback()
        self.timer.stop()
        self.controls.shutdown()
        self.link.abort()
        super().closeEvent(event)


if __name__ == "__main__":
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    app = QApplication(sys.argv)
    window = Avatar()
    window.show()
    sys.exit(app.exec_())
