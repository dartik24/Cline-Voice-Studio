"""Local inference settings for the native Studio client."""
import os

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (QComboBox, QDialog, QGridLayout, QHBoxLayout, QLabel,
                             QMessageBox, QPushButton, QVBoxLayout, QCheckBox, QLineEdit,
                             QFileDialog, QFormLayout, QSpinBox, QTabWidget, QWidget)

from engine import APP, write_json
from startup import ENGINE_OPTIONS, can_start, load_engine
from providers import BASALT_KV, NAMES, POLICY, defaults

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


SHARED = {
    "timeout":("Model load timeout",("Engine default","2 minutes","5 minutes","10 minutes","20 minutes")),
    "keep":("Keep models loaded",("Engine default","Unload after use","2 minutes","5 minutes",
                                  "15 minutes","30 minutes","1 hour","Until Studio closes")),
    "limit":("Maximum loaded models",("Engine default","1","2","3","4")),
    "cache":("KV cache precision",("Engine default","16 bit","8 bit","4 bit")),
}


class EngineDialog(QDialog):
    def __init__(self,studio):
        super().__init__(studio)
        self.studio = studio
        self.service = studio.ollama
        self.setWindowTitle("Settings")
        self.setFixedWidth(656)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18,16,18,16)
        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)
        base = QWidget()
        self.tabs.addTab(base,"Global")
        self.engines = QTabWidget()
        self.tabs.addTab(self.engines,"Inference engines")
        self.build_global(base)
        ollama = QWidget()
        self.engines.addTab(ollama,"Ollama")
        self.build_ollama(ollama)
        self.build_providers()
        managed = self.service.owns_server() if studio.active.engine=="ollama" else studio.active.engine in studio.pool.owned
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        for text,fn in (("Reset tab",self.reset),("Cancel",self.reject),("Save",lambda:self.save(False)),
                        ("Save and restart" if managed else "Save and connect",lambda:self.save(True))):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(fn)
            buttons.addWidget(b)
            if text=="Reset tab":
                buttons.addStretch()
        self.apply_button = b
        b.setObjectName("accent")
        for field in (*self.fields.values(),*self.shared.values()):
            field.currentIndexChanged.connect(self.refresh)
        self.refresh()


    def build_global(self,base):
        layout = QVBoxLayout(base)
        layout.setContentsMargins(18,16,18,16)
        layout.addWidget(label("MODEL LOADING   /   ALL AGENTS","eyebrow"))
        layout.addWidget(label("These preferences apply to servers Studio starts. Engine default keeps each engine's "
                               "own settings. Active tasks and pending memory summaries take priority."))
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        self.shared = {}
        for key,(title,choices) in SHARED.items():
            field = self.shared[key] = QComboBox()
            field.setAccessibleName(title)
            for caption,value in zip(choices,POLICY[key]):
                field.addItem(caption,value)
            field.setCurrentIndex(POLICY[key].index(self.studio.pool.policy[key]))
            form.addRow(title,field)
        layout.addLayout(form)
        layout.addWidget(label("Studio releases the least recently used idle model first when it needs space. "
                               "Keeping several large models loaded can exhaust GPU memory."))
        layout.addSpacing(10)
        layout.addWidget(label("CACHE AND WEIGHTS","eyebrow"))
        self.cache_note = label("")
        layout.addWidget(self.cache_note)
        layout.addWidget(label("Cache precision changes working memory. To change weight quantization, "
                               "choose a different model file in the chat."))
        layout.addStretch()
        if (APP/"release.txt").is_file():
            components = QPushButton("Downloads and application updates")
            components.clicked.connect(self.configure_downloads)
            layout.addWidget(components)

    def build_providers(self):
        studio = self.studio
        tabs = self.engines
        self.providers = {}
        for name,cfg in studio.pool.settings.items():
            tab = QWidget()
            tabs.addTab(tab,NAMES[name])
            if name==studio.active.engine:
                tabs.setCurrentWidget(tab)
            form = QFormLayout(tab)
            fields = self.providers[name] = {}
            hints = {
                "basalt":"Use a Basalt or Basalt-Ada installation with version 2 server configs. "
                         "One .basalt file runs at a time. Refresh after downloading.",
                "lmstudio":"Install LM Studio and choose its lms.exe. Enable just-in-time loading "
                           "in LM Studio to use downloaded models on demand.",
                "vllm":"Automatic startup uses the default WSL distribution. Enter a Linux executable "
                       "and local model directory. Set the tool parser required by your model for Act mode."
            }
            form.addRow(label(hints[name]))
            titles = dict(port="Local port",auto="Start if offline",exe="WSL command" if name=="vllm" else "Executable",
                          folder="Models folder",context="Launch context",model="WSL model path",
                          kv="KV cache format",reserve="GPU reserve",parser="Tool call parser",vision="Enable vision")
            for key,value in cfg.items():
                if key=="kv":
                    field = QComboBox()
                    for code,title in BASALT_KV.items():
                        field.addItem(title,code)
                    field.setCurrentIndex(field.findData(value))
                elif type(value) is bool:
                    field = QCheckBox()
                    field.setChecked(value)
                elif type(value) is int:
                    field = QSpinBox()
                    if key=="reserve":
                        field.setRange(0,65536)
                        field.setSingleStep(256)
                        field.setSpecialValueText("Model default")
                        field.setSuffix(" MiB")
                    else:
                        field.setRange(*((1,65535) if key=="port" else (2048,1048576)))
                    field.setValue(value)
                else:
                    field = QLineEdit(value)
                    field.setCursorPosition(0)
                fields[key] = field
                field.setAccessibleName(titles[key])
                if name!="vllm" and key in ("exe","folder"):
                    row = QHBoxLayout()
                    row.addWidget(field)
                    browse = QPushButton("Browse")
                    browse.clicked.connect(lambda _,f=field,k=key:self.browse(f,k))
                    row.addWidget(browse)
                    form.addRow(titles[key],row)
                else:
                    form.addRow(titles[key],field)
            if name=="basalt":
                form.addRow("Flash Attention",label("Managed by Basalt. No startup switch in this build."))
                form.addRow(label("A specific format overrides Global. Check pack support before choosing a format. "
                                  "Qwen4 supports INT8, FP16, NVFP4 and hybrid caches."))

    def browse(self,field,key):
        path = (QFileDialog.getExistingDirectory(self,"Models folder",field.text()) if key=="folder"
                else QFileDialog.getOpenFileName(self,"Server program",field.text(),"Programs (*.exe)")[0])
        if path:
            field.setText(path)


    def build_ollama(self,tab):
        studio = self.studio
        layout = QVBoxLayout(tab)
        model = studio.active.model if studio.active.engine=="ollama" else studio.active.engine_models.get("ollama","")
        weights = self.service.quantizations.get(model)
        layout.addWidget(label(f"{model or 'Ollama'}   /   Weights {weights or 'unknown'}   /   {self.service.url}"))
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
        self.state = label("","warning")
        layout.addWidget(self.state)
        layout.addStretch()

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
        if self.tabs.currentIndex()==0:
            for box in self.shared.values():
                box.setCurrentIndex(0)
        elif self.engines.currentIndex()==0:
            for box in self.fields.values():
                box.setCurrentIndex(0)
        else:
            name = list(NAMES)[self.engines.currentIndex()]
            for key,value in defaults()[name].items():
                field = self.providers[name][key]
                if isinstance(field,QCheckBox):
                    field.setChecked(value)
                elif isinstance(field,QSpinBox):
                    field.setValue(value)
                elif isinstance(field,QComboBox):
                    field.setCurrentIndex(field.findData(value))
                else:
                    field.setText(value)

    def values(self):
        return {key:box.currentData() for key,box in self.fields.items() if box.currentIndex()>0}

    def policy(self):
        return {key:field.currentData() for key,field in self.shared.items()}

    def refresh(self):
        p = self.policy()
        for key,override in ((CACHE,p["cache"]),(FLASH,p["cache"] in (4,8)),
                              ("OLLAMA_LOAD_TIMEOUT",p["timeout"]),("OLLAMA_KEEP_ALIVE",p["keep"] is not None),
                              ("OLLAMA_MAX_LOADED_MODELS",p["limit"])):
            box = self.fields[key]
            box.setEnabled(not override)
            box.setToolTip("Controlled on the Global tab." if override else ROWS[key][2])
        self.cache_note.setText({
            0:"Uses each engine's configured precision. Studio uses INT8 for supported Basalt Qwen packs.",
            16:"Ollama F16, supported Basalt packs FP16 and vLLM float16. LM Studio uses its own settings.",
            8:"Ollama Q8 with Flash Attention, supported Basalt Qwen packs INT8 and vLLM FP8. LM Studio keeps its own settings.",
            4:"Ollama Q4 with Flash Attention and supported Basalt Qwen packs NVFP4. LM Studio and vLLM keep their defaults."
        }[p["cache"]])
        self.hint.setText("Dimmed options follow Global. Their local values return when you choose Engine default."
                          if any(not box.isEnabled() for box in self.fields.values()) else
                          "Inherit uses the environment or Ollama defaults. Quantized caches require Flash Attention.")
        active = self.studio.active.engine
        self.apply_button.setEnabled(self.studio.can_apply_engine() if active=="ollama" else
                                     not self.studio.in_use(active) and not self.studio.connecting)
        if not can_start(self.service.url):
            message = "This endpoint is managed separately. Saved settings apply to local servers Studio starts."
        elif self.service.owns_server():
            message = "Studio started this server. Restart Ollama to apply startup changes."
        else:
            message = "Studio reuses running servers unchanged. Quit Ollama in the tray before connecting to apply settings."
        self.state.setText(message)

    def save(self,apply):
        studio = self.studio
        active = studio.active.engine
        self.refresh()
        if apply and not self.apply_button.isEnabled():
            return
        settings = {name:{key:(f.isChecked() if isinstance(f,QCheckBox) else f.value()
                          if isinstance(f,QSpinBox) else f.currentData() if isinstance(f,QComboBox) else f.text().strip()) for key,f in fields.items()}
                    for name,fields in self.providers.items()}
        changed = [k for k in settings if settings[k]!=studio.pool.settings[k]]
        if len({cfg["port"] for cfg in settings.values()})!=len(settings):
            QMessageBox.warning(self,self.windowTitle(),"Choose a different port for each engine.")
            return
        if studio.connecting or any(studio.in_use(k) for k in changed):
            QMessageBox.warning(self,self.windowTitle(),"Wait for tasks and memory summaries to finish.")
            return
        managed = self.service.owns_server() if active=="ollama" else active in studio.pool.owned
        if apply and managed:
            if QMessageBox.question(self,f"Restart {NAMES[active]}?",
                    "Restarting this server can interrupt other apps using it. Continue?",
                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return
        policy = self.policy()
        try:
            write_json(self.service.settings_path,self.values())
            write_json(studio.pool.path,{**settings,"global":policy})
        except OSError as exc:
            QMessageBox.warning(self,"Settings",f"Could not save settings. {exc}")
            return
        studio.pool.settings = settings
        studio.pool.policy = studio.ollama.policy = policy
        for name in changed:
            studio.model_lists.pop(name,None)
        self.accept()
        if apply and active=="ollama":
            studio.reconnect_engine()
        elif apply or active in changed:
            studio.sync_provider()
            studio.refresh_provider()
        else:
            studio.footer.setText("Preferences saved. Startup options apply when Studio next starts the engine.")
