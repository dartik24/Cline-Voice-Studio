"""Engine controls shared by the agent picker and chat history."""
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPException

from PyQt5.QtCore import Qt, QTimer

from engine import DEFAULT_MODEL
from providers import Pool, NAMES


class Inference:
    def init_inference(self,data):
        self.pool = Pool(data)
        self.ollama.policy = self.pool.policy
        self.model_lists = {}
        self.connecting = self.discover_engines = False
        self.connection_thread = None
        self.model_worker = ThreadPoolExecutor(1,thread_name_prefix="model-loading")
        self.loading = {}
        self.trimming = False
        self.model_result.connect(self.model_prepared)
        self.ollama_target = None
        self.restore_notice = ""
        self.connection_result.connect(self.connected_provider)
        self.retire_timer = QTimer(self)
        self.retire_timer.timeout.connect(self.retire_unused)
        self.retire_timer.start(2000)

    def engine_args(self,s):
        if s.engine=="ollama":
            return {}
        info = self.model_lists.get(s.engine,{}).get(s.model,{})
        return dict(engine=s.engine,port=self.pool.settings[s.engine]["port"],
                    engineLimit=info.get("limit"),engineVision=info.get("vision",False))

    def available(self,s):
        if s.engine=="ollama":
            return not self.discover_engines or "ollama" in self.model_lists
        info = self.model_lists.get(s.engine,{}).get(s.model)
        return info is not None and info.get("status")!="on disk"

    def sync_provider(self):
        s = self.active
        self.provider.blockSignals(True)
        self.provider.setCurrentIndex(self.provider.findData(s.engine))
        self.provider.blockSignals(False)
        self.model.blockSignals(True)
        self.model.clear()
        self.model.lineEdit().setReadOnly(s.engine!="ollama")
        for name,info in self.model_lists.get(s.engine,{}).items():
            self.model.addItem(name)
            quant = self.ollama.quantizations.get(name) if s.engine=="ollama" else None
            hint = "Weights "+quant if quant else info.get("status","")
            self.model.setItemData(self.model.count()-1,f"{name}   /   {hint}",Qt.ToolTipRole)
        self.model.setCurrentIndex(self.model.findText(s.model))
        self.model.setEditText(s.model)
        self.model.blockSignals(False)

    def ensure_active(self):
        if (self.discover_engines and not self.connecting and not self.starting
                and not self.active.busy and not self.available(self.active)):
            self.refresh_provider()

    def refresh_provider(self):
        self.connect_provider(self.active,self.active.engine,self.active.model)

    def switch_provider(self):
        s = self.active
        name = self.provider.currentData()
        if name!=s.engine and self.provider.isEnabled():
            self.connect_provider(s,name,s.engine_models.get(name,""))
        else:
            self.sync_provider()

    def in_use(self,name):
        # Summaries can still refer to a previous engine after an agent switches.
        return bool(self.pending_summaries) or any(s.engine==name and (s.busy or s.queued or s.batch)
                                                   for s in self.sessions)

    def stop_ollama(self):
        if self.ollama.owns_server():
            self.ollama.server.terminate()
            self.ollama.server.wait(timeout=8)
            self.ollama.server = self.ollama.launched_with = None
            self.pool.forget("ollama")
            self.pool.ollama_url = None
            self.model_lists.pop("ollama",None)

    def protected_models(self):
        keys = {(s.engine,s.model) for s in self.sessions if s.busy or s.queued or s.batch}
        keys.update(item[2] for item in self.pending_summaries.values() if len(item)>2)
        return keys

    def prepare_model(self,s,message):
        name = s.engine
        if name=="ollama":
            if not self.ollama.owns_server():
                return False
            self.pool.ollama_url = self.ollama.url
        elif name not in self.pool.owned and name not in self.pool.parked:
            return False
        key = (name,s.model)
        p = self.pool.policy
        if not (self.trimming or self.loading or name in self.pool.parked or p["limit"] or
                p["keep"] is not None or name=="lmstudio"):
            self.pool.touch(key)
            return False
        self.loading[s.id] = message
        protected = self.protected_models()
        def work():
            error = None
            try:
                with self.pool.lock:
                    if not self.pool.cancel.is_set():
                        self.pool.prepare(key,protected)
            except Exception as exc:
                error = str(exc)
            self.model_result.emit((s,error))
        self.model_worker.submit(work)
        self.render()
        return True

    def model_prepared(self,result):
        if self.pool.cancel.is_set():
            return
        s,error = result
        if s is None:
            self.trimming = False
            if error:
                self.footer.setText(f"Could not release an idle model. {error}")
            return
        message = self.loading.pop(s.id)
        if s.stopping:
            self.receive(dict(id=s.id,turn=s.turn,type="cancelled"))
        elif error:
            self.receive(dict(id=s.id,turn=s.turn,type="error",text=error))
        else:
            try:
                self.runtime.send(message)
            except OSError as exc:
                self.receive(dict(id=s.id,turn=s.turn,type="error",text=str(exc)))
        self.render()

    def unused(self,target):
        if self.pool.policy["keep"] not in (None,0):
            return []
        return [name for name in self.pool.owned if name!=target and not self.in_use(name)]

    def retire_unused(self):
        if self.connecting or self.starting or self.loading or self.trimming or self.pool.cancel.is_set():
            return
        now = time.monotonic()
        protected = self.protected_models()
        for key in protected:
            if key in self.pool.resident:
                self.pool.touch(key)
        if not self.ollama.owns_server():
            self.pool.forget("ollama")
            self.pool.ollama_url = None
        expired = self.pool.expired(now,protected)
        limit = self.pool.policy["limit"]
        if expired or (limit and len(self.pool.resident)>limit and set(self.pool.resident)-protected):
            self.trimming = True
            def trim():
                error = None
                try:
                    with self.pool.lock:
                        for key in expired:
                            self.pool.release(key)
                        self.pool.make_room(protected,additional=0)
                except Exception as exc:
                    error = str(exc)
                self.model_result.emit((None,error))
            self.model_worker.submit(trim)
            return
        if self.pool.policy["keep"] not in (None,0):
            return
        target = self.active.engine
        if target!="ollama" and not self.in_use("ollama"):
            try:
                self.stop_ollama()
            except (OSError,subprocess.SubprocessError) as exc:
                self.footer.setText(f"Could not stop Ollama. {exc}")
        unused = self.unused(target)
        if unused:
            self.connection_job(None,None,"",unused)

    def connect_provider(self,s,name,model):
        if self.connecting or self.starting or self.pool.cancel.is_set():
            return
        owned = self.pool.owned.get(name)
        if owned and self.in_use(name) and (owned.config!=self.pool.launch_config(name,model or owned.model) or
                (name=="basalt" and model and owned.model!=model)):
            self.sync_provider()
            self.footer.setText("Wait for the active task or memory summary before restarting this engine.")
            return
        self.footer.setText(f"Connecting to local {NAMES[name]}...")
        if name=="ollama":
            self.ollama_target = s
            self.starting = True
            self.render()
            self.ollama.deadline = time.monotonic()+(self.pool.policy["timeout"] or 25)
            if not self.ollama.owns_server():
                self.ollama.server = None
            self.ollama.check()
            return
        self.connection_job(s,name,model,self.unused(name))

    def connection_job(self,s,name,model,unused):
        self.connecting = True
        ollama = self.ollama.server if (self.ollama.owns_server() and not self.in_use("ollama")
                    and self.pool.policy["keep"] in (None,0)) else None
        protected = self.protected_models()
        probe_only = name in self.pool.owned and self.in_use(name)
        if not name:
            for old in unused:
                self.model_lists.pop(old,None)
        self.render()

        def release_gpu():
            for old in unused:
                self.pool.stop(old)
            if ollama and ollama.poll() is None:
                ollama.terminate()
                ollama.wait(timeout=8)
                self.pool.forget("ollama")
            self.pool.make_room(protected)

        def work():
            with self.pool.lock:
                connect()

        def connect():
            rows,error = {},None
            try:
                if not name:
                    for old in unused:
                        self.pool.stop(old)
                if name and not self.pool.cancel.is_set():
                    rows = (self.pool.discover(name) if probe_only else
                            self.pool.connect(name,model,before_launch=release_gpu))
                    if not rows:
                        raise ValueError(f"{NAMES[name]} returned no language models. Install one and refresh.")
                    self.pool.parked.discard(name)
                    if name=="basalt" and name in self.pool.owned:
                        for pack in self.pool.packs():
                            rows.setdefault(pack,dict(status="on disk"))
            except Exception as exc:
                error = str(exc)
            stopped = [old for old in unused if old not in self.pool.owned]
            self.connection_result.emit((s,name,model,rows,error,stopped))

        self.connection_thread = threading.Thread(target=work,daemon=True)
        self.connection_thread.start()

    def connected_provider(self,result):
        self.connecting = False
        if self.pool.cancel.is_set():
            return
        s,name,model,rows,error,stopped = result
        for old in stopped:
            self.model_lists.pop(old,None)
        if self.ollama.server and not self.ollama.owns_server():
            self.ollama.server = self.ollama.launched_with = None
            self.model_lists.pop("ollama",None)
        if error:
            self.footer.setText(f"{error}   Check Settings / Inference engines.")
            if name and name==self.active.engine and not self.in_use(name):
                self.model_lists.pop(name,None)
        elif name:
            self.model_lists[name] = rows
            if s in self.sessions:
                if model and model not in rows and s.engine==name:
                    self.footer.setText(f"{model} is unavailable. Select another {NAMES[name]} model.")
                else:
                    self.use_provider(s,name,model if model in rows else next(iter(rows)))
        self.sync_provider()
        self.sync_window()
        self.render()
        if not error and name and self.restore_notice:
            self.footer.setText(self.restore_notice)
            self.restore_notice = ""
        if self.active is not s or (error and self.active.engine!=name):
            if error and self.active is s and not self.available(s):
                self.restore_notice = self.footer.text()
            self.ensure_active()
        if not error and name:
            self.retire_unused()

    def use_provider(self,s,name,model):
        if (s.engine,s.model)!=(name,model):
            s.engine_models[s.engine] = s.model
            s.engine,s.model = name,model
            s.engine_models[name] = model
            s.context_size = s.limit = None
            if s.ready or s.messages:
                self.save(s)
        s.vision_model = s.vision = None
        self.footer.setText(f"{s.name}   /   {NAMES[name]}   /   {model}")

    def finish_ollama(self,names):
        s,self.ollama_target = self.ollama_target,None
        if names and s in self.sessions and s.engine!="ollama":
            preferred = s.engine_models.get("ollama",DEFAULT_MODEL)
            self.use_provider(s,"ollama",preferred if preferred in names else names[0])
        if self.restore_notice:
            self.footer.setText(self.restore_notice)
            self.restore_notice = ""
        if self.active is not s and self.active.engine!="ollama":
            QTimer.singleShot(0,self.ensure_active)

    def shutdown_engines(self,failures):
        self.retire_timer.stop()
        self.model_worker.shutdown(wait=True,cancel_futures=True)
        if self.connection_thread:
            self.connection_thread.join()
        for name in ["ollama",*self.pool.owned]:
            try:
                if name=="ollama":
                    self.stop_ollama()
                else:
                    self.pool.stop(name)
            except (OSError,subprocess.SubprocessError,ValueError,HTTPException) as exc:
                failures.append(f"Could not stop {NAMES[name]}. {exc}")
