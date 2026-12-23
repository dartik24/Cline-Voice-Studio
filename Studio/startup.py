"""Start the local model service and restore a running Liminal Studio window."""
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

from identity import TITLE
from providers import cache_format, policy_values, terminate_tree

# Only these values may cross the settings file / process boundary.
ENGINE_OPTIONS = {
    "OLLAMA_KV_CACHE_TYPE": ("f16","q8_0","q4_0"),
    "OLLAMA_FLASH_ATTENTION": ("1","0"),
    "OLLAMA_KEEP_ALIVE": ("0","2m","5m","15m","30m","1h","-1"),
    "OLLAMA_NUM_PARALLEL": ("1","2","3","4","8"),
    "OLLAMA_MAX_LOADED_MODELS": ("1","2","3","4"),
    "OLLAMA_GPU_OVERHEAD": tuple(str(mib*1024**2) for mib in (0,512,1024,2048,4096)),
    "OLLAMA_LOAD_TIMEOUT": ("2m","5m","10m","20m"),
}


def load_engine(path):
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError,ValueError):
        return {}
    if not isinstance(raw,dict):
        return {}
    settings = {k:raw[k] for k,values in ENGINE_OPTIONS.items() if raw.get(k) in values}
    if settings.get("OLLAMA_FLASH_ATTENTION")=="0":
        settings["OLLAMA_KV_CACHE_TYPE"] = "f16"
    elif settings.get("OLLAMA_KV_CACHE_TYPE") in ("q8_0","q4_0"):
        settings["OLLAMA_FLASH_ATTENTION"] = "1"
    return settings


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


class OllamaServer:
    """Keep the original process handle for the server and its model runners."""
    def __init__(self,process):
        self.process = process

    def poll(self):
        return self.process.poll()

    def terminate(self):
        terminate_tree(self.process)

    def wait(self,timeout):
        return self.process.wait(timeout=timeout)


def start_server(settings=None):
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
    # Keep this handle so Studio can retire its own server without touching other instances.
    return OllamaServer(subprocess.Popen(
        [exe, "serve"], cwd=Path(exe).parent, env=dict(os.environ, **(settings or {}), OLLAMA_HOST=host),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP))


class Ollama(QObject):
    """Probe the local API without blocking the window or running an inference."""
    finished = pyqtSignal(list, str)

    def __init__(self, parent=None, settings_path=None):
        super().__init__(parent)
        self.server = None
        self.closing = False
        self.settings_path = settings_path
        self.launched_with = None
        self.policy = policy_values({})
        self.quantizations = {}
        self.sizes = {}
        self.url = ollama_url()
        self.network = QNetworkAccessManager(self)
        self.network.setProxy(QNetworkProxy(QNetworkProxy.NoProxy))
        self.network.finished.connect(self.received)
        self.retry = QTimer(self)
        self.retry.setSingleShot(True)
        self.retry.timeout.connect(self.check)
        self.deadline = time.monotonic() + 25

    def owns_server(self):
        return self.server is not None and self.server.poll() is None

    def cancel_startup(self):
        # A pending Qt reply or delayed restart can otherwise launch a new
        # process after the window has already closed its original server.
        self.closing = True
        self.retry.stop()

    def launch_options(self,options=None):
        if options is None:
            options = load_engine(self.settings_path) if self.settings_path else {}
        options = options.copy()
        p = self.policy
        if p["timeout"]:
            options["OLLAMA_LOAD_TIMEOUT"] = f'{p["timeout"]//60}m'
        if p["keep"] is not None:
            seconds = p["keep"]
            options["OLLAMA_KEEP_ALIVE"] = str(seconds) if seconds<=0 else f"{seconds//60}m"
        if p["limit"]:
            options["OLLAMA_MAX_LOADED_MODELS"] = str(p["limit"])
        if p["cache"]:
            options["OLLAMA_KV_CACHE_TYPE"] = cache_format("ollama",p["cache"])
            if p["cache"] in (4,8):
                options["OLLAMA_FLASH_ATTENTION"] = "1"
        return options

    def reconnect(self):
        """Called only after confirmation. Never target an external process."""
        if self.closing:
            return
        self.deadline = time.monotonic() + (self.policy["timeout"] or 25)
        self.retry.stop()
        if self.owns_server():
            try:
                self.server.terminate()
            except (OSError,subprocess.SubprocessError) as exc:
                self.finished.emit([],f"Could not stop Ollama. {exc}")
                return
        self.wait_for_exit()

    def wait_for_exit(self):
        if self.closing:
            return
        if self.owns_server():
            if time.monotonic() >= self.deadline:
                self.finished.emit([],"Ollama is still stopping. Retry in Settings.")
            else:
                QTimer.singleShot(150,self.wait_for_exit)
            return
        self.server = self.launched_with = None
        self.check()

    def check(self):
        if self.closing:
            return
        if not self.url:
            self.finished.emit([], "Invalid OLLAMA_HOST. Use an HTTP or HTTPS address without credentials.")
            return
        request = QNetworkRequest(QUrl(self.url+"/api/tags"))
        request.setTransferTimeout(2500)
        self.network.get(request)

    def received(self, reply):
        reply.deleteLater()
        if self.closing:
            return
        error = reply.error()
        if error == QNetworkReply.NoError:
            try:
                models = json.loads(bytes(reply.readAll()))["models"]
                if not isinstance(models, list):
                    raise ValueError
                names = [model["name"] for model in models]
                if not all(isinstance(name, str) for name in names):
                    raise ValueError
                self.sizes = {m["name"]:m["size"] for m in models
                              if type(m.get("size")) is int and m["size"]>0}
                self.quantizations = {m["name"]:m["details"]["quantization_level"] for m in models
                                      if isinstance(m.get("details"),dict) and
                                      isinstance(m["details"].get("quantization_level"),str)}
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
                settings = self.launch_options()
                self.server = start_server(settings)
                self.launched_with = settings
            except OSError as exc:
                self.finished.emit([], f"Could not start Ollama. {exc}")
                return
        self.retry.start(400)
