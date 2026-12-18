"""Display task controls from Cline directly or from the visible Windows panel."""
import json
import os
from pathlib import Path
from queue import Queue
import subprocess
import threading
import time

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QPushButton, QTextBrowser, QVBoxLayout, QWidget


WORKER_ARGS = [str(Path(__file__).with_name("cline_controls.ps1"))]


class ClineControls(QWidget):
    response = pyqtSignal(object, object)
    heading = pyqtSignal(str)

    def __init__(self, parent):
        super().__init__(parent)
        self.worker = None
        self.direct = None
        self.response.connect(self.handle_response)
        self.turn = 0
        self.discovering = False
        self.session_key = None
        self.ticket = None
        self.waiting = False
        self.next_poll = 0
        self.deadline = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.title = QLabel()
        self.title.setStyleSheet("color:#75e3fc; font-weight:600")
        layout.addWidget(self.title)
        self.detail = QTextBrowser()
        self.detail.setMaximumHeight(104)
        self.detail.setMinimumHeight(48)
        layout.addWidget(self.detail)
        row = QHBoxLayout()
        self.primary = QPushButton()
        self.secondary = QPushButton()
        self.cancel_task = QPushButton("Cancel Task")
        self.buttons = (self.primary, self.secondary, self.cancel_task)
        self.primary.setObjectName("decision")
        for button in self.buttons:
            button.setFocusPolicy(Qt.NoFocus)
            button.clicked.connect(lambda checked, b=button: self.choose(b.property("action")))
            row.addWidget(button)
        layout.addLayout(row)
        self.hide()

    def discover(self):
        self.turn += 1
        self.discovering = True
        self.send({"turn": self.turn, "discover": True})

    def cancel_discovery(self):
        if self.discovering:
            self.turn += 1
            self.discovering = False
            self.deadline = 0

    def watch(self, session):
        if self.discovering:
            if self.deadline and time.monotonic() > self.deadline:
                self.stop_worker()
                self.failed()
            return
        key = (session.path, session.started) if session and session.path and (session.pending or self.direct) else None
        if key != self.session_key:
            self.turn += 1
            self.session_key = key
            self.ticket = None
            self.waiting = False
            self.deadline = self.next_poll = 0
            self.hide()
        if not key:
            return
        now = time.monotonic()
        if self.deadline and now > self.deadline:
            self.stop_worker()
            self.failed()
        if self.deadline or now < self.next_poll:
            return
        self.prompt = session.task_prompt
        self.next_poll = now + .85
        self.request()

    def request(self, **fields):
        if self.direct:
            self.deadline = time.monotonic() + 6
            self.direct(action="controls", request={"turn": self.turn,
                        "session": self.session_key[0].name, **fields})
        else:
            self.send({"turn": self.turn, "prompt": self.prompt, **fields})

    def send(self, request):
        if self.worker is None:
            powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
            try:
                self.worker = subprocess.Popen(
                    [str(powershell), "-NoProfile", "-NonInteractive", "-File", *WORKER_ARGS],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
            except OSError:
                self.failed()
                return
            self.requests = Queue()
            threading.Thread(target=self.exchange, args=(self.worker, self.requests), daemon=True).start()
        self.deadline = time.monotonic() + 6
        self.requests.put(request)

    def exchange(self, worker, requests):
        # Keep both blocking pipe operations off the GUI thread.
        with worker:
            try:
                while (request := requests.get()) is not None:
                    worker.stdin.write(json.dumps(request).encode("ascii") + b"\n")
                    worker.stdin.flush()
                    reply = json.loads(worker.stdout.readline())
                    self.response.emit(worker, reply)
            except (OSError, ValueError):
                self.response.emit(worker, None)

    def handle_response(self, worker, reply):
        if worker is not self.worker:
            return
        if reply is None:
            self.stop_worker()
            self.failed()
        else:
            self.receive(reply)

    def choose(self, action):
        if self.waiting or not self.ticket or not self.session_key:
            return
        self.waiting = True
        for button in self.buttons:
            button.setEnabled(False)
        self.request(ticket=self.ticket, action=action)

    def receive(self, reply):
        if reply.get("turn") != self.turn:
            return
        if self.discovering:
            self.cancel_discovery()
            self.heading.emit(reply.get("heading") or "")
            return
        if not self.session_key:
            return
        if self.waiting and not any(reply.get(k) for k in ("sent", "stale", "unavailable")):
            return  # An earlier poll was in flight when the user clicked.
        self.waiting = False
        self.deadline = 0
        if reply.get("stale") or reply.get("unavailable"):
            self.failed()
            return
        if reply.get("sent"):
            self.next_poll = 0
        labels = reply.get("buttons")
        if not labels or not reply.get("ticket"):
            self.ticket = None
            self.hide()
            return
        if reply["ticket"] == self.ticket:
            return
        self.ticket = reply["ticket"]
        # A press that started on an older request must not activate this one.
        choices = iter(label for label in labels if label != "Cancel")
        for button in self.buttons:
            button.setDown(False)
            if button is self.cancel_task:
                label = "Cancel" if "Cancel" in labels else None
            else:
                label = next(choices, None)
            button.setProperty("action", label)
            button.setEnabled(bool(label))
            button.setVisible(bool(label))
            if button is not self.cancel_task:
                button.setText(label or "")
        self.title.setText("Review Cline request")
        self.title.setVisible(labels != ["Cancel"])
        self.detail.setPlainText(reply["detail"])
        self.detail.setVisible(bool(reply["detail"]))
        self.show()

    def failed(self, *_):
        if self.discovering:
            self.cancel_discovery()
            self.heading.emit("")
            return
        self.waiting = False
        self.deadline = 0
        self.next_poll = time.monotonic() + 2
        self.ticket = None
        for button in self.buttons:
            button.setEnabled(False)
            button.hide()
        self.detail.hide()
        self.title.setText("Request unavailable or changed. Check Cline in VS Code.")
        self.title.setWordWrap(True)
        self.title.show()
        self.setVisible(bool(self.session_key))

    def stop_worker(self):
        worker, self.worker = self.worker, None
        if worker is not None:
            self.requests.put(None)
            worker.kill()
            worker.wait()

    def shutdown(self):
        self.cancel_discovery()
        self.watch(None)
        self.stop_worker()
