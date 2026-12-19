"""Keep Piper warm and feed its PCM directly to one ffplay pipe per report."""
import base64
from collections import deque
import json

from PyQt5.QtCore import QObject, QProcess, QTimer, pyqtSignal

from services import ROOT, Speech
from segments import SPEECH_SPEED, speech_parts
import speech_meter


class Narrator(QObject):
    script = ROOT / "piper_worker.py"
    finished = pyqtSignal(bool)
    timing = pyqtSignal(dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.windows = Speech(self)
        self.windows.finished.connect(self.finished)
        self.worker = self.player = None
        self.ready = self.missing = False
        self.streaming = False
        self.pending = deque()
        self.request = 0
        self.inflight = None
        self.timeout = QTimer(self)
        self.timeout.setSingleShot(True)
        self.timeout.timeout.connect(self.failed)

    def start(self):
        if self.worker or self.missing:
            return
        python = ROOT.parent / ".venv-piper/Scripts/python.exe"
        if not python.is_file():
            python = ROOT.parent / ".venv/Scripts/python.exe"
        proc = self.worker = QProcess(self)
        proc.readyReadStandardOutput.connect(lambda:self.receive(proc))
        proc.finished.connect(lambda *_:self.failed(proc))
        proc.errorOccurred.connect(lambda *_:self.failed(proc))
        self.timeout.start(30000)
        proc.start(str(python),["-B","-u",str(self.script)])

    def cue(self,text):
        self.windows.cue(text)

    def say(self,text,stream=False):
        self.stop()
        self.streaming = stream
        self.pending.extend(speech_parts(text))
        self.start()
        self.pump()

    def append(self,text):
        if not self.streaming:
            return False
        self.pending.extend(speech_parts(text))
        self.pump()
        return True

    def seal(self):
        if self.streaming:
            self.streaming = False
            if self.player and not self.pending:
                self.player.closeWriteChannel()

    def pump(self):
        # One outstanding segment. Limit queued bytes when the player falls behind.
        if not self.pending or self.inflight is not None:
            return
        if self.missing:
            self.fallback()
            return
        if not self.ready or (self.player and self.player.bytesToWrite()>65536):
            return
        self.request += 1
        self.inflight = self.request
        self.timeout.start(30000)
        self.worker.write(json.dumps(dict(id=self.request,text=self.pending[0])).encode("ascii")+b"\n")

    def receive(self,proc):
        while proc is self.worker and proc.canReadLine():
            try:
                row = json.loads(bytes(proc.readLine()))
                if not isinstance(row,dict):
                    raise ValueError("Invalid renderer response")
                if "ready" in row:
                    if not row["ready"]:
                        self.missing = True
                        self.failed(proc)
                        return
                    self.timeout.stop()
                    self.ready = True
                    self.pump()
                elif self.inflight is not None and row.get("id")==self.inflight:
                    if row.get("error"):
                        self.failed(proc)
                        return
                    pcm = base64.b64decode(row["pcm"],validate=True)
                    if not pcm or not 8000 <= row["rate"] <= 96000:
                        raise ValueError("Invalid speech frame")
                    self.timeout.stop()
                    self.inflight = None
                    if not self.player:
                        self.timing.emit({"synthesis":row["ms"]})
                        self.open_player(row["rate"])
                    self.pending.popleft()
                    self.player.write(pcm)
                    if self.pending:
                        self.pump()
                    elif not self.streaming:
                        self.player.closeWriteChannel()
            except (ValueError,KeyError,TypeError):
                self.failed(proc)
                return

    def open_player(self,rate):
        player = self.player = QProcess(self)
        self.meter = speech_meter.Meter()
        self.heard = False
        player.readyReadStandardOutput.connect(lambda:self.levels(player))
        player.bytesWritten.connect(lambda _:self.pump() if player is self.player else None)
        player.finished.connect(lambda code,status:self.done(player,code==0 and status==QProcess.NormalExit))
        player.errorOccurred.connect(lambda _:self.done(player,False))
        player.start("ffplay",["-nodisp","-autoexit","-loglevel","error","-probesize","32",
                     "-analyzeduration","1","-f","s16le","-ar",str(rate),"-ch_layout","mono",
                     "-af",f"atempo={SPEECH_SPEED},{speech_meter.FILTER}","-i","pipe:0"])

    def levels(self,player):
        while player is self.player and player.canReadLine():
            if self.meter.feed(bytes(player.readLine())) and not self.heard:
                self.heard = True
                self.timing.emit({"first_audio":True})

    def done(self,player,success):
        if player is not self.player:
            return
        self.levels(player)
        self.streaming = False
        self.player = None
        player.deleteLater()
        speech_meter.clear()
        if self.pending and not self.ready and success:
            self.fallback()
        else:
            self.pending.clear()
            self.inflight = None
            self.finished.emit(success)

    def fallback(self):
        self.streaming = False
        if self.pending:
            text = " ".join(self.pending)
            self.pending.clear()
            self.windows.say(text,local=True)

    def failed(self,proc=None):
        if proc is not None and proc is not self.worker:
            return
        self.timeout.stop()
        self.streaming = False
        self.ready = False
        self.inflight = None
        worker,self.worker = self.worker,None
        if worker:
            worker.kill()
            worker.deleteLater()
        if self.player:
            self.player.closeWriteChannel()
        else:
            self.fallback()

    def stop(self):
        self.streaming = False
        self.windows.stop()
        self.pending.clear()
        self.inflight = None
        if self.ready:
            self.timeout.stop()
        player,self.player = self.player,None
        if player:
            player.kill()
            player.deleteLater()
            speech_meter.clear()

    def shutdown(self):
        self.stop()
        self.ready = False
        self.timeout.stop()
        proc,self.worker = self.worker,None
        if proc:
            proc.closeWriteChannel()
            if not proc.waitForFinished(750):
                proc.kill()
                proc.waitForFinished(500)
            proc.deleteLater()
