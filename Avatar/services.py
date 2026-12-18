"""Local transports used by the desktop avatar."""
import ctypes
import hmac
import json
from pathlib import Path

from PyQt5.QtCore import QObject, QProcess, pyqtSignal
from PyQt5.QtNetwork import QLocalSocket

ROOT = Path(__file__).resolve().parent
SPEECH_EVENT = r"Local\ModelPlayground-StopSpeech"


def session_key(token, session_id, purpose):
    return hmac.digest(token.encode(), f"{purpose}:{session_id}".encode(), "sha256").hex()


def has_session_pipe(token, session_id):
    """Check the plugin's per-session pipe without connecting or sending any input."""
    name = r"\\.\pipe\avatar-" + session_key(token, session_id, "pipe")
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    # A busy pipe can time out (ERROR_SEM_TIMEOUT) but still exists.
    return bool(kernel.WaitNamedPipeW(name, 1)) or ctypes.get_last_error() == 121


def steer(token, session_id, prompt):
    """Only fall back to sendMessage if no session endpoint was reachable."""
    link = QLocalSocket()
    link.connectToServer("avatar-" + session_key(token, session_id, "pipe"))
    if not link.waitForConnected(100):
        return False
    data = {"key": session_key(token, session_id, "auth"), "prompt": prompt}
    link.write(json.dumps(data, ensure_ascii=False).encode() + b"\n")
    link.flush()
    # A missing acknowledgement is ambiguous. Don't send the same instruction twice.
    if not link.canReadLine():
        link.waitForReadyRead(500)
    if bytes(link.readLine()).strip() != b"ok":
        raise RuntimeError("Delivery unconfirmed. Check the current task in VS Code.")
    return True


class Speech(QObject):
    """Run the MCP tool's speak function in its existing project environment."""
    started = pyqtSignal()
    finished = pyqtSignal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.player = None

    def stop(self):
        player, self.player = self.player, None
        if player:
            player.closeWriteChannel()
        # The MCP server and local speech subprocess both listen for this signal.
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenEventW.restype = ctypes.c_void_p
        handle = kernel.OpenEventW(2, False, SPEECH_EVENT)
        if handle:
            kernel.SetEvent(ctypes.c_void_p(handle))
            kernel.CloseHandle(ctypes.c_void_p(handle))

    def cue(self, text):
        self.say(text, local=True)

    def say(self, text, local=False):
        if self.player:
            self.stop()
        player = QProcess(self)
        self.player = player
        player.finished.connect(lambda code, _: self.done(player, code == 0))
        player.errorOccurred.connect(lambda _: self.done(player, False))
        # Older split installations can use a dedicated Piper environment.
        python = ROOT.parent / ".venv-piper/Scripts/python.exe"
        if not python.is_file() or local:
            python = ROOT.parent / ".venv/Scripts/python.exe"
        player.start(str(python),
                     ["-B", str(ROOT / "voice_server.py"), "--cue" if local else "--speak"])
        player.write(json.dumps(text).encode() + b"\n")
        self.started.emit()

    def done(self, player, success):
        player.deleteLater()
        if player is self.player:
            self.player = None
            self.finished.emit(success)
