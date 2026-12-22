"""Global Ollama startup settings for the native Studio client."""
import os

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QVBoxLayout)

from engine import APP, write_json
from startup import ENGINE_OPTIONS, can_start, load_engine

CACHE = "OLLAMA_KV_CACHE_TYPE"
FLASH = "OLLAMA_FLASH_ATTENTION"
ROWS = {
    CACHE: ("KV cache precision", ("F16   /   Full precision","Q8_0   /   8 bit","Q4_0   /   4 bit"),
            "Lower precision saves cache memory and can reduce answer quality."),
    FLASH: ("Flash Attention", ("On","Off"),"Quantized caches require Flash Attention."),
    "OLLAMA_KEEP_ALIVE": ("Keep model loaded", ("Unload after use","2 minutes","5 minutes","15 minutes",
                         "30 minutes","1 hour","Indefinitely"),"Keep a model in memory for faster follow-ups."),
    "OLLAMA_NUM_PARALLEL": ("Parallel requests", (), "Per model. Higher values can increase context memory use."),
    "OLLAMA_MAX_LOADED_MODELS": ("Loaded models per GPU", (), "Limits how many models can stay resident."),
    "OLLAMA_GPU_OVERHEAD": ("Reserve per GPU", ("0 MiB","512 MiB","1 GiB","2 GiB","4 GiB"),
                            "Leave memory available for the display or other GPU applications."),
    "OLLAMA_LOAD_TIMEOUT": ("Model load timeout", ("2 minutes","5 minutes","10 minutes","20 minutes"),
                            "Time allowed for a stalled model load.")
}


def label(text,name="soft"):
    result = QLabel(text,objectName=name)
    result.setTextFormat(Qt.PlainText)
    result.setWordWrap(True)
    return result


class EngineDialog(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.studio = studio
        self.service = studio.ollama
        self.setWindowTitle("Settings")
        self.setFixedWidth(610)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24,20,24,20)
        layout.setSpacing(10)
        layout.addWidget(label("SETTINGS   /   ALL AGENTS","eyebrow"))
        if (APP/"release.txt").is_file():
            components = QPushButton("Downloads and application updates")
            components.clicked.connect(self.configure_downloads)
            layout.addWidget(components)
        layout.addWidget(label("Ollama startup","heading"))
        model = studio.active.model
        weights = self.service.quantizations.get(model)
        layout.addWidget(label(f"{model}   ·   Weights {weights or 'unknown'}   ·   {self.service.url}"))
        layout.addWidget(label("Cache precision affects working memory. Select another installed model tag in Studio to change weight precision."))
        self.fields = {}
        grid = QGridLayout()
        grid.setColumnMinimumWidth(0,176)
        grid.setColumnStretch(1,1)
        grid.setHorizontalSpacing(16)
        grid.setVerticalSpacing(7)
        layout.addLayout(grid)
        saved = load_engine(self.service.settings_path)
        for i,(key,(title,labels,hint)) in enumerate(ROWS.items()):
            box = self.fields[key] = QComboBox()
            box.setAccessibleName(title)
            box.setToolTip(hint+"\n"+key)
            inherited = os.environ.get(key,"")
            if labels and inherited in ENGINE_OPTIONS[key]:
                inherited = labels[ENGINE_OPTIONS[key].index(inherited)]
            box.addItem("Inherit   /   "+(inherited or "Ollama default"),None)
            for value,caption in zip(ENGINE_OPTIONS[key], labels or ENGINE_OPTIONS[key]):
                box.addItem(caption,value)
            if key in saved:
                box.setCurrentIndex(box.findData(saved[key]))
            caption = label(title,"")
            caption.setToolTip(box.toolTip())
            grid.addWidget(caption,i,0)
            grid.addWidget(box,i,1)
        self.cache,self.flash = self.fields[CACHE],self.fields[FLASH]
        self.cache.currentIndexChanged.connect(self.cache_changed)
        self.flash.currentIndexChanged.connect(self.flash_changed)
        self.hint = label("")
        layout.addWidget(self.hint)
        layout.addWidget(label("SERVICE","eyebrow"))
        self.state = label("","warning")
        layout.addWidget(self.state)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for text,fn in (("Reset",self.reset),("Cancel",self.reject),("Save",lambda:self.save(False)),
                        ("Save and restart" if self.service.owns_server() else "Save and connect",lambda:self.save(True))):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            buttons.addWidget(b)
            if text=="Reset":
                buttons.addStretch()
        self.apply_button = b
        b.setObjectName("accent")
        for field in self.fields.values():
            field.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def configure_downloads(self):
        from installation import Setup
        if Setup(self).exec_():
            QMessageBox.information(self,"Settings","Restart Liminal Studio to use the updated components.")

    def cache_changed(self):
        if self.cache.currentData() in ("q8_0","q4_0"):
            self.flash.setCurrentIndex(self.flash.findData("1"))
        elif self.cache.currentIndex()==0 and self.flash.currentData()=="0":
            self.flash.setCurrentIndex(0)

    def flash_changed(self):
        if self.flash.currentData()=="0":
            self.cache.setCurrentIndex(self.cache.findData("f16"))
        elif self.flash.currentIndex()==0 and self.cache.currentData() in ("q8_0","q4_0"):
            self.cache.setCurrentIndex(0)

    def reset(self):
        for box in self.fields.values():
            box.setCurrentIndex(0)

    def values(self):
        return {key:box.currentData() for key,box in self.fields.items() if box.currentIndex()>0}

    def refresh(self):
        self.hint.setText({
            "q8_0":"Q8 uses roughly half the F16 cache memory. Flash Attention is enabled.",
            "q4_0":"Q4 uses roughly a quarter of F16 cache memory. Quality may drop on long chats.",
            "f16":"F16 uses the most cache memory and preserves cache precision.",
        }.get(self.cache.currentData(),"Inherit uses the Windows environment or Ollama defaults. Hover over a setting for details."))
        self.apply_button.setEnabled(self.studio.can_apply_engine())
        if not can_start(self.service.url):
            message = "This endpoint is managed separately. Saved preferences apply only to local servers Studio starts."
        elif self.service.owns_server():
            message = ("Studio started this server with these settings." if self.values()==self.service.launched_with
                       else "The current server was started with different settings. Restart to apply edits.")
        else:
            message = ("Studio will reuse any running server unchanged. To apply these settings, quit Ollama in "
                       "the Windows tray first, then choose Save and connect.")
        if not self.apply_button.isEnabled() and can_start(self.service.url):
            message += " Wait until Studio is idle to reconnect."
        self.state.setText(message)

    def save(self,apply):
        if apply and not self.studio.can_apply_engine():
            self.refresh()
            return
        if apply and self.service.owns_server():
            if QMessageBox.question(self,"Restart Ollama?",
                    "This stops the Ollama server started by Studio and unloads its models. Other apps using it "
                    "may be interrupted. Restart now?",QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return
        try:
            write_json(self.service.settings_path,self.values())
        except OSError as exc:
            QMessageBox.warning(self,"Settings",f"Could not save settings. {exc}")
            return
        self.accept()
        if apply:
            self.studio.reconnect_engine()
        else:
            self.studio.footer.setText("Saved for the next Ollama server started by Studio.")
