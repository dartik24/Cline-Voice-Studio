"""Startup checks for the native desktop launcher, without starting any services."""
import io
import os
from pathlib import Path
from queue import Queue
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from PyQt5.QtCore import QByteArray
from PyQt5.QtNetwork import QNetworkReply
from PyQt5.QtWidgets import QApplication

import startup
from engine import Runtime
from startup import start_server


class Startup(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.dict(os.environ, OLLAMA_HOST=""))
        self.service = startup.Ollama()
        self.done = Mock()
        self.service.finished.connect(self.done)
        self.spawn = self.enterContext(patch.object(startup, "start_server"))
        self.service.retry.start = Mock()

    def reply(self, error=QNetworkReply.NoError, data=b'{"models":[{"name":"local"}]}'):
        reply = Mock()
        reply.error.return_value = error
        reply.readAll.return_value = QByteArray(data)
        self.service.received(reply)
        reply.deleteLater.assert_called_once()

    def test_liminal_profile_preserves_existing_sessions(self):
        import identity

        with TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp):
            current = Path(tmp)/"LiminalStudio"
            previous = Path(tmp)/"ClineVoiceStudio"
            self.assertEqual(identity.data_directory(), current)
            previous.mkdir()
            self.assertEqual(identity.data_directory(), previous)
            current.mkdir()
            self.assertEqual(identity.data_directory(), current)

    def test_windows_identity_and_icon_sizes(self):
        import ctypes
        from PyQt5.QtGui import QIcon
        from identity import APP_ID, ICON, set_taskbar_identity

        self.assertEqual(APP_ID, "LiminalStudio.Desktop")
        set_taskbar_identity()
        value = ctypes.c_wchar_p()
        ctypes.OleDLL("shell32").GetCurrentProcessExplicitAppUserModelID(ctypes.byref(value))
        try:
            self.assertEqual(value.value, APP_ID)
        finally:
            ctypes.windll.ole32.CoTaskMemFree(value)
        sizes = {size.width() for size in QIcon(str(ICON)).availableSizes()}
        self.assertTrue({16, 24, 32, 48, 256}.issubset(sizes))

    def test_shell_icon_cache_tracks_the_artwork(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        import identity

        with TemporaryDirectory() as tmp:
            data = Path(tmp)
            icon = identity.shell_icon(data)
            self.assertEqual(icon.read_bytes(), identity.ICON.read_bytes())
            self.assertEqual(identity.shell_icon(data), icon)
            replacement = data/"replacement.ico"
            replacement.write_bytes(b"new icon bytes")
            with patch.object(identity, "ICON", replacement):
                updated = identity.shell_icon(data)
                self.assertNotEqual(updated, icon)
                self.assertEqual(updated.read_bytes(), replacement.read_bytes())

    def test_worker_diagnostics_keep_traces_out_of_chat(self):
        with TemporaryDirectory() as tmp:
            runtime = Runtime(Path(tmp), None)
            events = []
            runtime.event.connect(events.append)
            worker = runtime.worker = Mock(stdout=io.BytesIO(
                b'STUDIO {"type":"final","text":"private chat"}\nTypeError: failure\n    at worker.mjs:42\n'
                b'STUDIO malformed\nSTUDIO null\n'))
            runtime.read_loop(worker,Queue())
            log = (Path(tmp)/"worker.log").read_text(encoding="utf-8")
            self.assertIn("TypeError: failure",log)
            self.assertIn("worker.mjs:42",log)
            self.assertNotIn("private chat",log)
            self.assertEqual([event["type"] for event in events],["final","offline"])

    def test_host_override(self):
        for raw,url,local in [("localhost:12000","http://localhost:12000",True),
                              ("0.0.0.0:1234","http://127.0.0.1:1234",True),
                              ("[::1]:12001","http://[::1]:12001",True),
                              ("https://example.test/proxy/","https://example.test/proxy",False)]:
            with self.subTest(host=raw),patch.dict(os.environ,OLLAMA_HOST=raw):
                service = startup.Ollama()
                with patch.object(service.network,"get") as get:
                    service.check()
                    self.assertEqual(get.call_args.args[0].url().toString(),url+"/api/tags")
                self.spawn.reset_mock()
                reply = Mock()
                reply.error.return_value = QNetworkReply.ConnectionRefusedError
                service.received(reply)
                self.assertEqual(self.spawn.called,local)

    def test_reuse(self):
        self.reply()
        self.spawn.assert_not_called()
        self.done.assert_called_once_with(["local"], "")

    def test_model_download_sizes_are_retained_for_auto_context(self):
        self.reply(data=b'{"models":[{"name":"quantized","size":7291000000},{"name":"unknown"}]}')
        self.assertEqual(self.service.sizes,{"quantized":7291000000})

    def test_cold_start_only_once(self):
        self.reply(QNetworkReply.ConnectionRefusedError)
        self.reply(QNetworkReply.ConnectionRefusedError)
        self.spawn.assert_called_once()
        self.done.assert_not_called()
        self.reply()
        self.done.assert_called_once_with(["local"], "")

    def test_unexpected_service_never_spawns_over_it(self):
        self.reply(data=b"<html></html>")
        self.spawn.assert_not_called()
        self.assertIn("11434", self.done.call_args.args[1])

    def test_server_missing(self):
        self.spawn.side_effect = FileNotFoundError("Missing Ollama")
        self.reply(QNetworkReply.ConnectionRefusedError)
        self.assertIn("Ollama", self.done.call_args.args[1])

    def test_timeout_is_bounded(self):
        self.service.deadline = 0
        self.reply(QNetworkReply.TimeoutError)
        self.done.assert_called_once()
        self.service.retry.start.assert_not_called()
        self.spawn.assert_not_called()

    def test_server_runs_hidden_and_local(self):
        with patch.object(startup.shutil, "which", return_value=r"C:\Tools\ollama.exe"), \
                patch.object(startup.subprocess, "Popen") as popen:
            start_server()
            args, options = popen.call_args
            self.assertEqual(args[0], [r"C:\Tools\ollama.exe", "serve"])
            self.assertTrue(options["creationflags"] & subprocess.CREATE_NO_WINDOW)
            self.assertEqual(options["env"]["OLLAMA_HOST"], "127.0.0.1:11434")

    def test_engine_uses_only_valid_local_launch_options(self):
        with TemporaryDirectory() as tmp, patch.object(startup.shutil,"which",return_value=r"C:\Tools\ollama.exe"), \
                patch.object(startup.subprocess,"Popen") as popen:
            path = Path(tmp)/"engine.json"
            path.write_text('{"OLLAMA_KV_CACHE_TYPE":"q8_0","OLLAMA_NUM_PARALLEL":"2",'
                            '"OLLAMA_HOST":"0.0.0.0","PATH":"bad","OLLAMA_KEEP_ALIVE":"invalid"}')
            start_server(startup.load_engine(path))
            env = popen.call_args.kwargs["env"]
            self.assertEqual(env["OLLAMA_FLASH_ATTENTION"],"1")
            self.assertEqual(env["OLLAMA_KV_CACHE_TYPE"],"q8_0")
            self.assertEqual(env["OLLAMA_NUM_PARALLEL"],"2")
            self.assertEqual(env["OLLAMA_HOST"],"127.0.0.1:11434")
            self.assertEqual(env["PATH"],os.environ["PATH"])
            self.assertEqual(env.get("OLLAMA_KEEP_ALIVE"),os.environ.get("OLLAMA_KEEP_ALIVE"))
            path.write_text("[]")
            self.assertEqual(startup.load_engine(path),{})

    def test_restart_only_terminates_our_own_live_process(self):
        with patch.object(self.service,"check") as check:
            self.service.reconnect()
            check.assert_called_once()
            self.spawn.assert_not_called()
            old = self.service.server = Mock()
            old.poll.side_effect = [None,0]
            self.service.reconnect()
            old.terminate.assert_called_once()
            self.assertIsNone(self.service.server)
            self.assertEqual(check.call_count,2)

    def test_reconnect_uses_saved_settings_only_on_connection_refusal(self):
        with TemporaryDirectory() as tmp:
            path = self.service.settings_path = Path(tmp)/"engine.json"
            path.write_text('{"OLLAMA_KV_CACHE_TYPE":"q4_0"}')
            self.reply(data=b'{"models":[{"name":"a","details":{"quantization_level":"Q5_K_M"}}]}')
            self.assertEqual(self.service.quantizations,{"a":"Q5_K_M"})
            self.spawn.assert_not_called()
            self.reply(QNetworkReply.ConnectionRefusedError)
            self.spawn.assert_called_once_with({"OLLAMA_KV_CACHE_TYPE":"q4_0","OLLAMA_FLASH_ATTENTION":"1"})
            self.assertEqual(self.service.launched_with,self.spawn.call_args.args[0])

    def test_restore_only_the_lock_owner(self):
        with patch.object(startup, "user32") as windows:
            windows.FindWindowW.return_value = 123
            def lookup(hwnd, pointer):
                pointer._obj.value = 55
            windows.GetWindowThreadProcessId.side_effect = lookup
            windows.IsIconic.return_value = True
            self.assertFalse(startup.focus_window(54))
            windows.SetForegroundWindow.assert_not_called()
            self.assertTrue(startup.focus_window(55))
            windows.ShowWindow.assert_called_once_with(123, 9)
            windows.SetForegroundWindow.assert_called_once_with(123)
