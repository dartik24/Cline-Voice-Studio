"""Start the local model service and restore a running Voice Studio window."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

from PyQt5.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

TITLE = "Cline Voice Studio"
HOST = "127.0.0.1:11434"
user32 = ctypes.WinDLL("user32")
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]


def focus_window(pid):
    """Only activate a window belonging to the owner of Studio's existing lock."""
    window = user32.FindWindowW(None, TITLE)
    owner = wintypes.DWORD()
    if not window:
        return False
    user32.GetWindowThreadProcessId(window, ctypes.byref(owner))
    if not pid or owner.value != pid:
        return False
    if user32.IsIconic(window):
        user32.ShowWindow(window, 9)  # SW_RESTORE
    user32.SetForegroundWindow(window)
    return True


def start_server():
    exe = shutil.which("ollama.exe")
    if not exe:
        installed = Path(os.environ["LOCALAPPDATA"])/"Programs/Ollama/ollama.exe"
        if not installed.is_file():
            raise FileNotFoundError("Install Ollama or add ollama.exe to PATH.")
        exe = str(installed)
    # The model service is shared and may outlive this window. Never close a user's server.
    return subprocess.Popen(
        [exe, "serve"], cwd=Path(exe).parent, env=dict(os.environ, OLLAMA_HOST=HOST),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)


class Ollama(QObject):
    """Probe the local API without blocking the window or running an inference."""
    finished = pyqtSignal(list, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = None
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.network.finished.connect(self.received)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.check)
        self.deadline = time.monotonic() + 25

    def check(self):
        request = QNetworkRequest(QUrl(f"http://{HOST}/api/tags"))
        request.setTransferTimeout(2500)
        self.network.get(request)

    def received(self, reply):
        reply.deleteLater()
        error = reply.error()
        if error == QNetworkReply.NoError:
            try:
                models = json.loads(bytes(reply.readAll()))["models"]
                if not isinstance(models, list):
                    raise ValueError
                names = [model["name"] for model in models]
                if not all(isinstance(name, str) for name in names):
                    raise ValueError
            except (ValueError, TypeError, KeyError):
                self.finished.emit([], f"Unexpected response from {HOST}. Check the Ollama service.")
                return
            self.finished.emit(names, "" if names else "Ollama has no installed models. Install a model to start.")
            return
        if time.monotonic() >= self.deadline:
            self.finished.emit([], f"Ollama did not become ready at {HOST}. Check Ollama and reopen Studio.")
            return
        if error == QNetworkReply.ConnectionRefusedError and self.server is None:
            try:
                self.server = start_server()
            except OSError as exc:
                self.finished.emit([], f"Could not start Ollama. {exc}")
                return
        self.retry.start(400)
