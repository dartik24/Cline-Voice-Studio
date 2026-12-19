"""Start the local model service and restore a running Voice Studio window."""
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlsplit

from PyQt5.QtCore import QObject, QTimer, QUrl, pyqtSignal
from PyQt5.QtNetwork import QNetworkAccessManager, QNetworkProxy, QNetworkReply, QNetworkRequest

TITLE = "Cline Voice Studio"


def ollama_url():
    """Normalize the client endpoint once for both Qt and the SDK worker."""
    value = os.environ.get("OLLAMA_HOST","").strip() or "127.0.0.1:11434"
    explicit = "://" in value
    try:
        url = urlsplit(value if explicit else "http://"+value)
        host = url.hostname
        port = url.port
    except ValueError:
        return ""
    if (url.scheme not in ("http","https") or not host or url.username is not None
            or url.query or url.fragment or port == 0 or "\\" in value or any(c.isspace() for c in value)):
        return ""
    # Wildcard bind addresses should never be used as client destinations.
    host = {"0.0.0.0":"127.0.0.1","::":"::1"}.get(host,host)
    if ":" in host:
        host = f"[{host}]"
    if port or not explicit:
        host += f":{port or 11434}"
    return f"{url.scheme}://{host}{url.path.rstrip('/')}"


def can_start(url):
    parts = urlsplit(url)
    return parts.scheme=="http" and parts.hostname in ("127.0.0.1","localhost","::1") and not parts.path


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
    url = ollama_url()
    if not can_start(url):
        raise OSError("Start the configured Ollama server separately.")
    parts = urlsplit(url)
    host = parts.netloc if parts.port else parts.netloc+":80"
    exe = shutil.which("ollama.exe")
    if not exe:
        installed = Path(os.environ["LOCALAPPDATA"])/"Programs/Ollama/ollama.exe"
        if not installed.is_file():
            raise FileNotFoundError("Install Ollama or add ollama.exe to PATH.")
        exe = str(installed)
    # The model service is shared and may outlive this window. Never close a user's server.
    return subprocess.Popen(
        [exe, "serve"], cwd=Path(exe).parent, env=dict(os.environ, OLLAMA_HOST=host),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)


class Ollama(QObject):
    """Probe the local API without blocking the window or running an inference."""
    finished = pyqtSignal(list, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = None
        self.url = ollama_url()
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.network.finished.connect(self.received)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.check)
        self.deadline = time.monotonic() + 25

    def check(self):
        if not self.url:
            self.finished.emit([], "Invalid OLLAMA_HOST. Use an HTTP or HTTPS address without credentials.")
            return
        request = QNetworkRequest(QUrl(self.url+"/api/tags"))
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
                self.finished.emit([], f"Unexpected response from {self.url}. Check the Ollama service.")
                return
            self.finished.emit(names, "" if names else "Ollama has no installed models. Install a model to start.")
            return
        if time.monotonic() >= self.deadline:
            self.finished.emit([], f"Ollama did not become ready at {self.url}. Check Ollama and reopen Studio.")
            return
        if error == QNetworkReply.ConnectionRefusedError and self.server is None and can_start(self.url):
            try:
                self.server = start_server()
            except OSError as exc:
                self.finished.emit([], f"Could not start Ollama. {exc}")
                return
        self.retry.start(400)
