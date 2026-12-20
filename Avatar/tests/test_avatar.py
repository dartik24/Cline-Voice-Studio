"""Run with the desktop Python environment. Uses a temporary pipe and simulated Cline only."""
import json
import os
from contextlib import contextmanager
from PyQt5.QtCore import Qt
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import unittest
from unittest.mock import patch, Mock

import sounddevice
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import avatar
import controls
import conversation
import speech_meter


class TestAvatar(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.object(speech_meter,"_stop",bytearray(16)))

    def test_whisper_sizes_each_window_and_restores_long_dictation(self):
        with patch.object(conversation,"load_whisper") as load:
            decode = load.return_value.transcribe
            decode.return_value = ([Mock(text=" test phrase")],None)
            for frames,window in [(16000,5),(16000*7+1,9),(16000*40,30)]:
                samples = range(frames)
                self.assertEqual(conversation.decode(samples),"test phrase")
                decode.assert_called_with(samples,language="en",vad_filter=True,beam_size=3,
                                          chunk_length=window)

    def test_fixed_window_whisper_retries_even_if_iteration_fails(self):
        def incompatible():
            raise ValueError("Expected 3000 frames")
            yield
        with patch.object(conversation,"load_whisper") as load:
            decode = load.return_value.transcribe
            decode.side_effect = [(incompatible(),None),([Mock(text=" intact")],None)]
            self.assertEqual(conversation.decode(range(16000)),"intact")
            self.assertEqual([c.kwargs["chunk_length"] for c in decode.call_args_list],[5,30])

    def test_whisper_rejects_corrupt_cache_offline(self):
        import whisper_model
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp)/"config.json"
            config.write_bytes(b"corrupt")
            with patch("huggingface_hub.hf_hub_download",return_value=str(config)) as fetch:
                with self.assertRaisesRegex(ValueError,"checksum"):
                    whisper_model.verified_model()
                fetch.assert_called_once_with(whisper_model.REPO,"config.json",
                    revision=whisper_model.REVISION,local_files_only=True,force_download=False)

    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def wait_for(self, predicate):
        until = time.monotonic()+8
        while time.monotonic()<until:
            QTest.qWait(40)
            if predicate():
                return
        self.fail("Timed out waiting for a simulated event")

    @contextmanager
    def simulated(self, seed=''):
        with tempfile.TemporaryDirectory() as temp, \
                patch.object(speech_meter, "READBACK_NAME", f"AvatarTest-{os.getpid()}", create=True), \
                patch("controls.ClineControls.send") as send_control, \
                patch.object(avatar, "BRIDGE", Path(temp)/"ClineAvatar/bridge.json"), \
                patch.object(conversation, "SESSIONS", Path(temp)/"sessions"):
            process = subprocess.Popen(["node", "tests/mock_cline.js"],
                                       env=dict(os.environ, LOCALAPPDATA=temp, AVATAR_TEST_DIR=temp,
                                                AVATAR_SEED=seed))
            win = avatar.Avatar()
            win.voice = Mock()
            win.control_requests = send_control
            try:
                self.wait_for(lambda: win.connected)
                self.assertEqual(win.pid, process.pid)
                yield win
            finally:
                win.close()
                process.terminate()
                process.wait(timeout=4)

    def test_direct_cancel_while_working_or_awaiting_approval(self):
        for seed in ("pending", "streaming"):
            with self.subTest(seed=seed), self.simulated(seed) as win:
                self.wait_for(lambda: bool(win.controls.ticket))
                self.assertTrue(win.session.pending)
                if seed == "pending":
                    self.assertEqual(win.controls.primary.text(), "Run Command")
                    self.assertEqual(win.controls.secondary.text(), "Reject")
                button = win.controls.cancel_task
                self.assertFalse(button.isHidden())
                self.assertEqual(button.text(), "Cancel Task")
                button.click()
                self.wait_for(lambda: win.controls.primary.text() == "Resume Task")
                self.assertFalse(win.session.pending)
                self.assertTrue(button.isHidden())
                win.voice.say.assert_not_called()
                win.control_requests.assert_not_called()

    def test_hidden_panel_controls(self):
        with self.simulated("hidden") as win:
            self.assertEqual(win.badge.text(), "Connected / Direct")
            self.wait_for(lambda: win.controls.primary.text() == "Run Command")
            self.assertIn("python hello_world.py", win.controls.detail.toPlainText())
            win.controls.primary.click()
            self.wait_for(lambda: win.controls.primary.text() == "Proceed While Running")
            self.assertFalse(win.controls.cancel_task.isHidden())
            win.controls.primary.click()
            self.wait_for(lambda: "Continued in the background." in win.log.toPlainText())
            win.voice.say.assert_called_once_with("Continued in the background.")
            win.control_requests.assert_not_called()

    def test_launch_attaches_and_interrupts_live_task(self):
        with self.simulated("running") as win:
            self.assertTrue(win.session.pending)
            self.assertEqual(win.session.path.name, "fake")
            self.assertEqual(win.send.text(), "Interrupt")
            self.assertIn("Start work", win.log.toPlainText())
            self.assertEqual(win.control_requests.call_args.args[0]["prompt"], "Start work")
            win.voice.say.assert_not_called()
            win.submit("Continue here")
            self.wait_for(lambda: "Redirected to Continue here" in win.log.toPlainText())
            win.voice.say.assert_called_once_with("Redirected to Continue here")

    def test_launch_speaks_inflight_completion_once(self):
        with self.simulated("running") as win:
            log = win.session.path / "fake.messages.json"
            data = json.loads(log.read_text())
            data["messages"].append({"role": "assistant", "content": [
                {"type": "text", "text": "Done after launch."}]})
            log.write_text(json.dumps(data))
            self.wait_for(lambda: not win.session.pending)
            win.tick()
            win.voice.say.assert_called_once_with("Done after launch.")
            self.assertEqual(win.log.toPlainText().count("Done after launch."), 1)

    def test_launch_idle_followup_and_explicit_new(self):
        with self.simulated("idle") as win:
            self.assertFalse(win.session.pending)
            self.assertIn("Saved answer.", win.log.toPlainText())
            win.voice.say.assert_not_called()
            win.submit("What did you say?")
            self.wait_for(lambda: "I said hello." in win.log.toPlainText())
            win.voice.say.assert_called_once_with("I said hello.")
            win.reset.click()
            self.assertIsNone(win.session.path)
            self.assertTrue(win.send.isEnabled())

    def test_launch_without_pipe_checks_selected_heading(self):
        with self.simulated("without-plugin") as win:
            request = win.control_requests.call_args.args[0]
            self.assertTrue(request["discover"])
            self.assertFalse(win.send.isEnabled())
            win.controls.receive(dict(request, heading="Queue work"))
            self.assertTrue(win.session.pending)
            win.submit("Queued guidance")
            self.wait_for(lambda: "Received queued guidance." in win.log.toPlainText())

    def test_launch_unverified_running_session_does_not_replace_it(self):
        with self.simulated("without-plugin") as win:
            request = win.control_requests.call_args.args[0]
            win.controls.receive(dict(request, heading=""))
            self.assertFalse(win.talk.isEnabled())
            self.assertFalse(win.send.isEnabled())
            win.retry_task = 0
            win.tick()
            later = win.control_requests.call_args.args[0]
            self.assertNotEqual(request["turn"], later["turn"])
            win.reset.click()
            win.controls.receive(dict(later, heading="Queue work"))
            self.assertTrue(win.send.isEnabled())
            self.assertIsNone(win.session.path)

    def test_cline_accepts_steering_manifest(self):
        # The direct setup call in the simulated host skips Cline's startup checks.
        extensions = Path.home() / ".vscode/extensions"
        runtimes = list(extensions.glob(
            "saoudrizwan.claude-dev-*/dist/plugin-runtime/node_modules/@cline/shared/dist/index.browser.js"))
        if not runtimes:
            self.skipTest("Cline's local plugin runtime is not installed")
        script = """
            import {pathToFileURL} from 'node:url';
            import plugin from '../.cline/plugins/avatar-steering.js';
            const {createContributionRegistry} = await import(pathToFileURL(process.argv[2]));
            const registry = createContributionRegistry({extensions: [plugin]});
            registry.validate();
            await registry.setup();
        """
        runtime = max(runtimes, key=lambda path: path.stat().st_mtime)
        check = subprocess.run(["node", "--input-type=module", "-", str(runtime)],
                               input=script, capture_output=True, text=True)
        self.assertEqual(check.returncode, 0, check.stderr[-1200:])

    def test_two_turns(self):
        with self.simulated() as win:
            with patch.object(avatar, "capture", return_value="Say hello"):
                win.talk.click()
                self.wait_for(lambda: win.session.anchor is not None)
                self.assertNotIn("Hello!", win.log.toPlainText())
                win.voice.say.assert_not_called()
            self.wait_for(lambda: win.session.path and not win.session.pending)
            win.voice.say.assert_called_once_with("Hello!")
            win.voice.say.reset_mock()
            self.assertEqual(win.log.toPlainText().count("Hello!"), 1)
            win.entry.setText("What did you say?")
            win.send.click()
            self.wait_for(lambda: "I said hello." in win.log.toPlainText())
            win.voice.say.assert_called_once_with("I said hello.")
            self.assertNotIn("not public", win.log.toPlainText())
            self.assertNotIn("private log", win.log.toPlainText())
            self.assertTrue(win.talk.isEnabled())
            win.reset.click()
            self.assertIsNone(win.session.path)

    def test_approval_is_explicit_and_scoped_to_turn(self):
        with self.simulated() as win:
            win.submit("Queue work")
            self.wait_for(lambda: win.control_requests.called)
            controls = win.controls
            request = win.control_requests.call_args.args[0]
            self.assertEqual(request["prompt"], "Queue work")
            self.assertNotIn("action", request)
            panel = dict(request, ticket="one", buttons=["Run Command", "Reject"],
                         detail="python hello_world.py")
            controls.receive(panel)
            self.assertFalse(controls.isHidden())
            self.assertIn("python hello_world.py", controls.detail.toPlainText())
            win.control_requests.reset_mock()
            controls.primary.click()
            controls.primary.click()
            win.control_requests.assert_called_once()
            click = win.control_requests.call_args.args[0]
            self.assertEqual((click["action"], click["ticket"]), ("Run Command", "one"))
            controls.receive(dict(request, stale=True))
            self.assertFalse(controls.primary.isEnabled())
            controls.receive(dict(panel, ticket="two", buttons=["Proceed While Running", "Cancel"]))
            self.assertEqual(controls.primary.text(), "Proceed While Running")
            controls.primary.click()
            self.assertEqual(win.control_requests.call_args.args[0]["action"], "Proceed While Running")
            win.new()
            controls.receive(panel)
            self.assertTrue(controls.isHidden())

    def test_windows_control_checks(self):
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-File",
                        str(Path(__file__).with_name("mock_controls.ps1"))], check=True)

    def test_persistent_control_pipe(self):
        script = Path(__file__).with_name("mock_controls.ps1")
        with patch.object(controls, "WORKER_ARGS", [str(script), "-Serve"]):
            panel = controls.ClineControls(None)
            self.addCleanup(panel.shutdown)
            panel.session_key = ("fake", 1)
            panel.prompt = "Demo task"
            for _ in range(3):
                panel.send({"turn": panel.turn, "prompt": panel.prompt})
                self.wait_for(lambda: not panel.deadline)
                self.assertTrue(panel.ticket)
            self.assertEqual(panel.primary.text(), "Proceed While Running")
            panel.primary.click()
            self.wait_for(lambda: not panel.deadline)
            self.assertTrue(panel.isHidden())
            self.assertIsNone(panel.ticket)

    def test_reject_from_app(self):
        with self.simulated() as win:
            win.submit("Queue work")
            self.wait_for(lambda: win.control_requests.called)
            request = win.control_requests.call_args.args[0]
            win.controls.receive(dict(request, ticket="edit", buttons=["Save", "Reject"],
                                      detail="hello_world.py"))
            win.controls.secondary.click()
            self.assertEqual(win.control_requests.call_args.args[0]["action"], "Reject")

    def test_typed_interrupt_during_startup(self):
        with self.simulated() as win:
            win.submit("Start work")
            win.entry.setText("Change direction")
            QTest.keyClick(win.entry, Qt.Key_Return)
            self.wait_for(lambda: "Redirected to Change direction" in win.log.toPlainText())
            self.assertNotIn("Old response", win.log.toPlainText())
            self.assertEqual(win.session.path.name, "fake")
            win.voice.say.assert_called_once_with("Redirected to Change direction")

    def test_space_while_working(self):
        with self.simulated() as win:
            win.submit("Start work")
            self.wait_for(lambda: win.session.anchor is not None)
            self.assertTrue(win.session.pending)
            with patch.object(avatar, "capture", return_value="Use Python") as capture:
                QTest.keyClick(win.talk, Qt.Key_Space)
                self.wait_for(lambda: "Redirected to Use Python" in win.log.toPlainText())
                capture.assert_called_once()
                self.assertFalse(win.session.pending)

    def test_queue_fallback(self):
        with self.simulated() as win:
            win.submit("Queue work")
            self.wait_for(lambda: win.session.anchor is not None)
            win.submit("Queued guidance")
            self.assertEqual(win.state.text(), "Queued in Cline")
            self.wait_for(lambda: "Received queued guidance." in win.log.toPlainText())

    def test_complete_reply_after_summary(self):
        with self.simulated() as win:
            win.submit("Explain the results")
            self.wait_for(lambda: not win.session.pending)
            self.assertNotIn("Short summary.", win.log.toPlainText())
            self.assertNotIn("Intermediate progress.", win.log.toPlainText())
            self.assertIn("print('on screen only')", win.log.toPlainText())
            self.assertIn("Final paragraph.", win.log.toPlainText())
            win.voice.say.assert_called_once()
            spoken = win.voice.say.call_args.args[0]
            self.assertEqual(spoken.count("A detailed sentence."), 80)
            self.assertTrue(spoken.endswith("Final paragraph."))
            self.assertNotIn("on screen only", spoken)
            self.assertNotIn("Short summary.", spoken)
            self.assertNotIn("private log", spoken)
            self.assertNotIn("not public", spoken)

    def test_readback_only_during_avatar_turn(self):
        with self.simulated() as win:
            win.submit("Queue work")
            with speech_meter.readback_flag() as flag:
                self.assertEqual(flag[0], 1)
            self.wait_for(lambda: win.session.anchor is not None)
            win.submit("Queued guidance")
            self.wait_for(lambda: not win.session.pending)
            with speech_meter.readback_flag() as flag:
                self.assertEqual(flag[0], 0)

    def test_long_reply_without_summary(self):
        with self.simulated() as win:
            text = "A complete sentence. " * 70 + "The end."
            win.update_cline({"status": "completed", "text": text, "final": True})
            win.voice.say.assert_called_once_with(text)

    def test_space_while_typing(self):
        with self.simulated() as win, patch.object(avatar, "capture") as capture:
            QTest.keyClicks(win.entry, "two words")
            self.assertEqual(win.entry.text(), "two words")
            capture.assert_not_called()

    def test_cancel_before_guidance_received(self):
        with self.simulated() as win:
            win.submit("Queue work")
            self.wait_for(lambda: win.session.anchor is not None)
            win.session.redirect("New instruction")
            (win.session.path / "fake.json").write_text('{"status":"cancelled"}')
            self.wait_for(lambda: win.state.text() == "Task stopped")
            self.assertFalse(win.session.pending)
            self.assertIsNone(win.session.path)

    def test_shape_corners_react_to_voice(self):
        from orb import outline
        for phase, corners in [(0, 4), (1, 3), (2, 4)]:
            quiet, idle_spots = outline(phase, 0, .25)
            loud, bright_spots = outline(phase, 1, .25)
            self.assertFalse(idle_spots)
            self.assertEqual(len(bright_spots), corners)
            for point, _ in bright_spots:
                # Each light sits on a new tip outside the resting silhouette.
                self.assertFalse(quiet.contains(point * .99))
                self.assertTrue(loud.contains(point * .99))
                self.assertFalse(loud.contains(point * 1.01))

    def test_voice_levels_follow_playback_and_expire(self):
        import io
        data = io.BytesIO(b"frame:0 pts_time:0\nlavfi.astats.Overall.RMS_level=-13\n"
                          b"frame:1 pts_time:0.04\nlavfi.astats.Overall.RMS_level=-inf\n")
        with patch.object(speech_meter, "_levels", bytearray(len(speech_meter._levels))), \
                patch.object(speech_meter.time, "perf_counter", return_value=2) as clock:
            speech_meter.follow(data)
            self.assertIsNone(speech_meter.level())
            clock.return_value = 2.07
            self.assertEqual(speech_meter.level(), 1.)
            clock.return_value = 2.11
            self.assertEqual(speech_meter.level(), 0.)
            clock.return_value = 2.3
            self.assertIsNone(speech_meter.level())

    def test_no_speech(self):
        with patch.object(sounddevice, "RawInputStream") as device, \
                patch.object(conversation, "decode") as decoder:
            device.return_value.__enter__.return_value.read.return_value = (bytes(960),False)
            text = conversation.capture(threading.Event(), lambda _: None, lambda: None)
            self.assertEqual(text, "")
            decoder.assert_not_called()

    def test_ignore_other_sessions(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(conversation, "SESSIONS", Path(temp)):
            session = conversation.Conversation()
            session.begin("Say hello", 123)
            other = Path(temp)/"other"
            other.mkdir()
            (other/"other.json").write_text('{"source":"vscode","pid":999,"prompt":"Say hello"}')
            self.assertIsNone(session.poll())
            self.assertIsNone(session.path)

    def test_pending_approval_is_not_a_reply(self):
        state = conversation.turn_state([{"role":"assistant","content":[
            {"type":"text","text":"I'll check the file."},
            {"type":"tool_use","id":"call","name":"editor"}]}])
        self.assertEqual(state["tool"], "editor")
        self.assertFalse(state["final"])


if __name__ == "__main__":
    unittest.main()
