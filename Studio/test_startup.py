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

    def test_windows_identity_and_icon_sizes(self):
        import ctypes
        from PyQt5.QtGui import QIcon
        from identity import APP_ID, ICON, set_taskbar_identity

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
