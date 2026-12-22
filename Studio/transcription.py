"""One reusable Whisper subprocess. All process callbacks run on the Qt thread."""
import json
from pathlib import Path
import sys

from PyQt5.QtCore import QObject, QProcess, QTimer, pyqtSignal


class Whisper(QObject):
    completed = pyqtSignal(str,str)
    unavailable = pyqtSignal(str)
    script = Path(__file__).resolve().parent.parent/"Avatar"/"whisper_worker.py"

    def __init__(self,parent):
        super().__init__(parent)
        self.process = None
        self.ready = self.pending = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda:self.fail("Whisper timed out."))

    def start(self):
        if self.process is not None:
            return
        proc = self.process = QProcess(self)
        proc.readyReadStandardOutput.connect(lambda:self.read(proc))
        proc.finished.connect(lambda *_:self.exited(proc))
        proc.errorOccurred.connect(lambda error:self.process_error(proc,error))
        self.timer.start(90000)
        proc.start(sys.executable,["-B",str(self.script)])

    def transcribe(self,pcm):
        # Studio allows a single recording. QProcess buffers its input even
        # while the model is loading, without blocking the UI on a pipe write.
        self.pending = True
        self.start()
        proc = self.process
        if proc is None:
            return
        self.timer.start(180000)
        if proc.write(len(pcm).to_bytes(4,"little")+pcm)<0:
            self.fail("Whisper could not receive the recording.")

    def read(self,proc):
        while proc is self.process and proc.canReadLine():
            line = bytes(proc.readLine())
            if not line.startswith(b"WHISPER "):
                continue
            try:
                message = json.loads(line[8:])
            except ValueError:
                self.fail("Whisper returned an unreadable response.")
                return
            if message.get("ready"):
                self.ready = True
                if not self.pending:
                    self.timer.stop()
            elif "error" in message:
                self.fail(message["error"])
            elif self.pending and isinstance(message.get("text"),str):
                self.timer.stop()
                self.pending = False
                self.completed.emit(message["text"],"")

    def process_error(self,proc,error):
        if proc is not self.process:
            return
        if error==QProcess.FailedToStart:
            self.fail("Whisper could not start. Check Setup.cmd.")
        elif error!=QProcess.Crashed:
            self.fail("Whisper communication failed.")

    def exited(self,proc):
        if proc is self.process:
            self.read(proc)
        if proc is self.process:
            self.fail("Whisper stopped unexpectedly.")

    def fail(self,message):
        if Path(__file__).with_name("release.txt").exists() and "Setup.cmd" in message:
            message = "Whisper is unavailable. Open Settings and choose Downloads and application updates."
        pending = self.pending
        self.stop()
        message += " You can type or press Talk to retry."
        if pending:
            self.completed.emit("",message)
        else:
            self.unavailable.emit(message)

    def stop(self):
        self.timer.stop()
        proc,self.process = self.process,None
        self.pending = self.ready = False
        if proc is not None:
            if proc.state()!=QProcess.NotRunning:
                proc.kill()
                proc.waitForFinished(1000)
            proc.deleteLater()
