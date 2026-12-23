"""Interactive provisioning and release checks for the Windows installer only."""
import ctypes
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import threading
import time
from urllib.parse import urlsplit

from PyQt5.QtCore import QDir, QTimer, Qt, pyqtSignal
from PyQt5.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                             QMessageBox, QProgressBar, QPushButton, QVBoxLayout)

from engine import APP, DATA, write_json
from identity import TITLE
from startup import can_start, ollama_url, start_server
from providers import request
import updates

RELEASE = APP/"release.txt"
PREFERENCES = DATA/"installation.json"
MODELS = ("qwen3:4b","qwen3:8b","qwen3:14b")
HIDDEN = subprocess.CREATE_NO_WINDOW


def options():
    try:
        result = json.loads(PREFERENCES.read_text(encoding="utf-8"))
        return result if isinstance(result,dict) else {}
    except (OSError, ValueError):
        return {}


def ollama_program():
    exe = shutil.which("ollama.exe")
    local = Path(os.environ["LOCALAPPDATA"])/"Programs/Ollama/ollama.exe"
    return exe or (str(local) if local.is_file() else None)


def install_ollama():
    winget = shutil.which("winget.exe")
    if not winget:
        raise OSError("Install Windows App Installer or download Ollama from ollama.com/download/windows, then retry.")
    result = subprocess.run([winget,"install","--id","Ollama.Ollama","--exact","--source","winget",
                             "--silent","--accept-source-agreements","--accept-package-agreements",
                             "--disable-interactivity"], creationflags=HIDDEN,timeout=1800)
    if result.returncode or not ollama_program():
        raise OSError(f"Windows Package Manager returned {result.returncode}. Install Ollama from "
                      "ollama.com/download/windows or retry after updating App Installer.")


def ollama_ready():
    # Probing via the CLI can wake the desktop app outside Studio's control.
    url = urlsplit(ollama_url())
    try:
        result = request(url.port or 80,"/api/tags",host=url.hostname)
        if not isinstance(result,dict) or not isinstance(result.get("models"),list):
            raise ValueError("Unexpected Ollama response. Check the local server address.")
        return True
    except ConnectionRefusedError:
        return False


def pull_model(model, progress):
    if model not in MODELS or not can_start(ollama_url()) or not ollama_program():
        raise ValueError("Choose a local Ollama installation to download models.")
    temporary = None
    try:
        if not ollama_ready():
            from startup import load_engine
            temporary = start_server(load_engine(DATA/"engine.json"))
            for _ in range(30):
                time.sleep(.5)
                if ollama_ready():
                    break
            else:
                raise OSError("Ollama did not start. Open Ollama and try again.")
        download_model(model,progress)
    finally:
        if temporary is not None:
            temporary.terminate()
            temporary.wait(timeout=8)


def download_model(model,progress):
    env = dict(os.environ,OLLAMA_HOST=ollama_url())
    with subprocess.Popen([ollama_program(),"pull",model],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                          text=True,errors="replace",creationflags=HIDDEN,env=env) as proc:
        for line in proc.stdout:
            match = re.search(r"(\d{1,3})%",line)
            if match:
                progress("Downloading "+model,int(match[1]))
    if proc.returncode:
        raise OSError(f"Could not download {model}. Check your connection and available disk space.")


def provision(components, progress):
    if components["ollama"] and not ollama_program():
        progress("Installing Ollama with Windows Package Manager...",-1)
        install_ollama()
    if components["whisper"]:
        from whisper_model import verified_model
        progress("Downloading and verifying Whisper small.en...",-1)
        verified_model(install=True)
    if components["piper"]:
        import install_voice
        progress("Downloading and verifying the Piper voice...",-1)
        install_voice.install(DATA/"models/piper")
    if components["model"]:
        progress("Preparing "+components["model"]+"...",-1)
        pull_model(components["model"],progress)
    return True


class Work(QDialog):
    """Keep the GUI responsive while a worker downloads files or queries GitHub."""
    changed = pyqtSignal(str,int)
    completed = pyqtSignal(object,str)

    def __init__(self,parent,caption,skip=False):
        super().__init__(parent)
        self.setStyleSheet((APP/"studio.qss").read_text(encoding="utf-8"))
        self.setWindowTitle(TITLE)
        self.setFixedWidth(460)
        self.stop = threading.Event()
        self.value = None
        self.error = ""
        self.skip = skip
        layout = QVBoxLayout(self)
        self.label = QLabel()
        self.label.setTextFormat(Qt.PlainText)
        self.label.setWordWrap(True)
        self.bar = QProgressBar()
        layout.addWidget(self.label)
        layout.addWidget(self.bar)
        if skip:
            button = QPushButton("Continue without updating")
            button.clicked.connect(self.reject)
            layout.addWidget(button)
        self.display(caption,-1)
        self.changed.connect(self.display)
        self.completed.connect(self.complete)

    def display(self,text,value):
        self.label.setText(text)
        self.bar.setRange(0,0 if value<0 else 100)
        if value>=0:
            self.bar.setValue(value)

    def reject(self):
        if self.skip:
            self.stop.set()
            super().reject()

    def complete(self,value,error):
        if not self.stop.is_set():
            self.value,self.error = value,error
            self.accept()

    def run(self, job, timeout=0):
        def work():
            try:
                value,error = job(self.changed.emit,self.stop.is_set),""
            except Exception as exc:
                value,error = None,str(exc) or type(exc).__name__
            if not self.stop.is_set():
                self.completed.emit(value,error)
        if timeout:
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.reject)
            timer.start(timeout)
        threading.Thread(target=work,daemon=True).start()
        self.exec_()
        return self.value


def hardware_hint():
    try:
        result = subprocess.check_output(["nvidia-smi","--query-gpu=memory.total",
            "--format=csv,noheader,nounits"],stderr=subprocess.DEVNULL,creationflags=HIDDEN,timeout=2)
        size = int(result.splitlines()[0])
        model = MODELS[2 if size>=16384 else 1 if size>=8192 else 0]
        return f"{size/1024:g} GiB GPU memory detected. Consider {model} for a short chat."
    except (OSError,ValueError,IndexError,subprocess.SubprocessError):
        return "For limited GPU memory, start with the smallest model."


class Setup(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent)
        self.setWindowTitle(TITLE+" setup")
        self.setFixedWidth(530)
        QDir.setSearchPaths("studio",[str(APP)])
        self.setStyleSheet((APP/"studio.qss").read_text(encoding="utf-8"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24,22,24,22)
        layout.setSpacing(12)
        def note(text):
            widget = QLabel(text)
            widget.setWordWrap(True)
            layout.addWidget(widget)
        note("LIMINAL STUDIO    /    "+RELEASE.read_text().strip())
        note("Choose local components. Downloads need internet access. You can return here from Settings.")
        saved = options()
        local = can_start(ollama_url())
        installed = bool(ollama_program())
        self.fields = {}
        for key,title,enabled in [
                ("whisper","Whisper small.en   /   microphone input",True),
                ("piper","Piper Lessac   /   spoken replies",True),
                ("ollama","Install Ollama with WinGet" if not installed else "Ollama already installed",local),
                ("updates","Check GitHub for updates on launch",True)]:
            box = self.fields[key] = QCheckBox(title)
            box.setChecked(enabled and (key=="ollama" or saved.get(key,True)))
            layout.addWidget(box)
        self.fields["ollama"].setEnabled(local and not installed)
        if not local:
            note("Your configured Ollama endpoint is managed separately.")
        elif not installed:
            note("Selecting Ollama accepts the WinGet source and package agreements.")
        note("OPTIONAL MODEL    /    "+hardware_hint())
        self.model = QComboBox()
        self.model.addItem("Use existing models or download later",None)
        for name in MODELS:
            self.model.addItem("Download "+name,name)
        self.model.setEnabled(self.fields["ollama"].isChecked())
        self.fields["ollama"].toggled.connect(self.model.setEnabled)
        layout.addWidget(self.model)
        note("Model downloads can take several GB. Setup keeps existing chats, settings, models and sandboxes.")
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for title,fn in [("Cancel",self.reject),("Skip downloads",lambda:self.finish(False)),
                         ("Continue",lambda:self.finish(True))]:
            btn = QPushButton(title)
            btn.clicked.connect(fn)
            buttons.addWidget(btn)
        btn.setObjectName("accent")

    def finish(self,download):
        values = {k:b.isChecked() for k,b in self.fields.items()}
        if download:
            job = Work(self,"Preparing components...")
            model = self.model.currentData() if self.model.isEnabled() else None
            if not job.run(lambda progress,_:provision(dict(values,model=model),progress)):
                QMessageBox.warning(self,TITLE,job.error[:500]+"\nRetry or choose Skip downloads.")
                return
        try:
            write_json(PREFERENCES,dict(values,configured=True))
        except OSError as exc:
            QMessageBox.warning(self,TITLE,str(exc))
            return
        self.accept()


def update_available(version):
    check = Work(None,"Checking for Liminal Studio updates...",True)
    release = check.run(lambda *_:updates.latest(version),timeout=3500)
    if not release:
        return False
    answer = QMessageBox.question(None,TITLE,
        f"Update {version} to {release.version} ({release.size/1048576:.0f} MiB)?\n"
        "Download and open the installer now? Your profile and sandboxes stay in place.",
        QMessageBox.Yes|QMessageBox.No,QMessageBox.No)
    if answer != QMessageBox.Yes:
        return False
    job = Work(None,"Preparing update...",True)
    path = job.run(lambda progress,cancel:updates.download(release,DATA,progress,cancel))
    try:
        if path:
            subprocess.Popen([str(path),"/UPDATE"],cwd=path.parent)
            return True
        if job.error:
            QMessageBox.warning(None,TITLE,job.error[:500])
    except OSError as exc:
        QMessageBox.warning(None,TITLE,str(exc))
    return False


def prepare(app):
    # Called only by the primary instance, before loading a single chat or agent.
    app.setQuitOnLastWindowClosed(False)
    kernel = ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p,ctypes.c_int,ctypes.c_wchar_p]
    # Keep the handle alive until process exit. Inno checks it before install/uninstall.
    if not kernel.CreateMutexW(None,False,r"Local\LiminalStudio.Desktop.Running"):
        raise ctypes.WinError(ctypes.get_last_error())
    os.environ["PATH"] = str(APP.parent/".venv/Scripts")+os.pathsep+os.environ.get("PATH","")
    os.environ["LIMINAL_PIPER_DIR"] = str(DATA/"models/piper")
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    try:
        if not options().get("configured") and not Setup().exec_():
            return False
        if options().get("updates",True) and update_available(RELEASE.read_text().strip()):
            return False
        return True
    finally:
        app.setQuitOnLastWindowClosed(True)
