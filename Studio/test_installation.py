"""Offline tests of the installed app. Never call a network service or installer."""
import hashlib
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

import updates
import installation


class Updates(unittest.TestCase):
    def setUp(self):
        self.data = b"simulated installer"
        self.asset = dict(name=updates.NAME, size=len(self.data),
                          digest="sha256:"+hashlib.sha256(self.data).hexdigest())
        self.payload = dict(tag_name="v1.10.0",draft=False,prerelease=False,assets=[self.asset])
        self.profile = Path(self.enterContext(TemporaryDirectory()))
        self.files = ["history/chat.json","agents.json","memory/memory.db","engine.json",
                      "sandboxes/abc/index.html","sandbox-state/abc.json","sdk/state","models/piper/test"]
        for item in self.files:
            path = self.profile/item
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(item.encode())

    def test_only_new_stable_release_with_verified_asset(self):
        for key,value in (("draft",True),("prerelease",True),("tag_name","../setup"),
                          ("tag_name","v1.9.0"),("tag_name","v1.8.9"),("assets",[])):
            self.assertIsNone(updates.select(dict(self.payload,**{key:value}),"1.9.0"))
        self.asset["digest"] = "bad"
        self.assertIsNone(updates.select(self.payload,"1.9.0"))

    def test_download_is_pinned_and_preserves_profile(self):
        self.asset["browser_download_url"] = "https://example.invalid/other.exe"
        item = updates.select(self.payload,"1.9.0")
        self.assertEqual(item.version,"1.10.0")
        with patch.object(updates,"request",return_value=io.BytesIO(self.data)) as request:
            path = updates.download(item,self.profile,lambda *_:None)
        self.assertEqual(path.read_bytes(),self.data)
        self.assertEqual(request.call_args.args[0],
            "https://github.com/dartik24/Liminal-Studio/releases/download/v1.10.0/"+updates.NAME)
        for name in self.files:
            self.assertEqual((self.profile/name).read_bytes(),name.encode())

    def test_damaged_or_cancelled_download_is_never_promoted(self):
        item = updates.select(self.payload,"1.9.0")
        for raw in (self.data[:-1],b"X"+self.data[1:],self.data+b"X"):
            with patch.object(updates,"request",return_value=io.BytesIO(raw)), self.assertRaises(ValueError):
                updates.download(item,self.profile,lambda *_:None)
        with patch.object(updates,"request",return_value=io.BytesIO(self.data)), self.assertRaises(InterruptedError):
            updates.download(item,self.profile,lambda *_:None,lambda:True)
        self.assertFalse(list(self.profile.rglob("*.exe")))
        self.assertFalse(list(self.profile.rglob("*.part")))

    def test_no_update_when_offline_or_no_published_release(self):
        with patch.object(updates,"request",side_effect=OSError("offline")):
            self.assertIsNone(updates.latest("1.0.0"))
        with patch.object(updates,"request",return_value=io.BytesIO(json.dumps({}).encode())):
            self.assertIsNone(updates.latest("1.0.0"))

    def test_existing_ollama_and_skipped_downloads(self):
        with patch.object(installation,"ollama_program",return_value="ollama.exe"), \
             patch.object(installation,"install_ollama") as install, \
             patch.object(installation,"pull_model") as pull:
            installation.provision(dict(ollama=True,whisper=False,piper=False,model=None),None)
            install.assert_not_called()
            pull.assert_not_called()

    def test_model_download_always_releases_only_its_temporary_server(self):
        for existing,code in [(False,0),(False,1),(True,0)]:
            with patch.dict(os.environ,OLLAMA_HOST="127.0.0.1:11434"), \
                    patch.object(installation,"ollama_program",return_value="ollama.exe"), \
                    patch.object(installation,"ollama_ready",side_effect=[existing,True]), \
                    patch.object(installation,"start_server") as start, \
                    patch.object(installation.subprocess,"Popen") as pull, \
                    patch.object(installation.time,"sleep"):
                pull.return_value.__enter__.return_value=Mock(stdout=[],returncode=code)
                if code:
                    with self.assertRaises(OSError):
                        installation.pull_model(installation.MODELS[0],None)
                else:
                    installation.pull_model(installation.MODELS[0],None)
                if existing:
                    start.assert_not_called()
                else:
                    start.return_value.terminate.assert_called_once()
                    start.return_value.wait.assert_called_once()

    def test_detect_ollama_outside_path(self):
        with patch.dict(os.environ,LOCALAPPDATA=str(self.profile)), patch.object(installation.shutil,"which",return_value=None):
            self.assertIsNone(installation.ollama_program())
            exe = self.profile/"Programs/Ollama/ollama.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            self.assertEqual(installation.ollama_program(),str(exe))

    def test_model_pull_refuses_remote_endpoint_and_custom_command(self):
        with patch.object(installation,"ollama_url",return_value="https://example.invalid"):
            with self.assertRaises(ValueError):
                installation.pull_model(installation.MODELS[0],None)
        with self.assertRaises(ValueError):
            installation.pull_model("--help",None)

    def test_update_requires_consent_and_successful_download(self):
        from PyQt5.QtWidgets import QMessageBox
        item = updates.select(self.payload,"1.9.0")
        with patch.object(installation,"Work") as job, \
             patch.object(installation.subprocess,"Popen") as launch, \
             patch.object(QMessageBox,"question",side_effect=[QMessageBox.No,QMessageBox.Yes,QMessageBox.Yes]):
            setup = self.profile/updates.NAME
            job.return_value.error = ""
            job.return_value.run.side_effect = [item,item,None,item,setup]
            self.assertFalse(installation.update_available("1.9.0"))
            self.assertFalse(installation.update_available("1.9.0"))
            launch.assert_not_called()
            self.assertTrue(installation.update_available("1.9.0"))
            launch.assert_called_once_with([str(setup),"/UPDATE"],cwd=self.profile)
