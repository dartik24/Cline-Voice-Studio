"""Native window tests with simulated agents. No microphone, network or playback."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PyQt5.QtCore import QObject, QEvent, Qt, pyqtSignal
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import studio


class FakeRuntime(QObject):
    event = pyqtSignal(dict)

    def __init__(self, data, parent):
        super().__init__(parent)
        self.messages = []

    def send(self, msg):
        self.messages.append(msg)

    def shutdown(self):
        pass


class Silent(QObject):
    finished = pyqtSignal(bool)

    def __init__(self, parent):
        super().__init__(parent)
        self.say = Mock()
        self.cue = Mock()
        self.stop = Mock()


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.win = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.addCleanup(self.close_window)
        self.win.setAttribute(Qt.WA_DontShowOnScreen, True)
        self.win.show()
        QTest.qWait(40)
        for i, session in enumerate(self.win.sessions):
            session.folder = str(self.base/str(i))
            Path(session.folder).mkdir()

    def close_window(self):
        for s in self.win.sessions:
            s.busy = False
        self.win.close()

    def wait(self, condition):
        end = time.monotonic()+12
        while time.monotonic() < end:
            QTest.qWait(25)
            if condition():
                return
        self.fail("Studio timed out. " + self.win.log.toPlainText()[-220:])

    def choose(self, i):
        w = self.win
        satellite = w.orb.satellites[i]
        QTest.mouseClick(satellite, Qt.LeftButton)
        self.assertEqual(w.index, i)
        self.assertNotIn(i,w.orb.satellites)

    def reply(self, s, kind, **data):
        self.win.receive(dict(id=s.id, turn=s.turn, type=kind, **data))

    def test_orbit_add_hover_and_switch(self):
        w = self.win
        for _ in range(3):
            w.add_button.click()
        self.assertEqual(len(w.orb.satellites),4)
        for i, satellite in w.orb.satellites.items():
            self.assertTrue(w.orb.rect().contains(satellite.geometry()))
        target = w.orb.satellites[3]
        self.app.sendEvent(target,QEvent(QEvent.Enter))
        self.assertIn("Agent 04",w.audio_status.text())
        point = target.pos()
        QTest.qWait(130)
        self.assertEqual(point,target.pos())
        self.assertEqual(w.index,0)
        w.entry.setPlainText("Unsent idea")
        self.choose(3)
        self.assertEqual(w.entry.toPlainText(),"")
        self.assertEqual(w.orb.center,3)
        self.choose(0)
        self.assertEqual(w.entry.toPlainText(),"Unsent idea")

    def test_history_rebuilds_orbit_and_restores_the_right_agent(self):
        w = self.win
        w.add_agent()
        self.choose(2)
        a = w.active
        a.folder = str(self.base)
        w.run(a, "check files")
        self.reply(a, "final", text="Checked them.")
        self.assertIn("Agent 03", w.recent.item(0).text())
        self.assertIn("Agent 03", w.log.toPlainText())
        w.new()
        w.run(w.active, "another check")
        self.reply(w.active, "final", text="Finished.")
        latest = w.active.id
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertEqual(len(w.sessions), 3)
        self.assertIn(2, w.orb.satellites)
        self.assertEqual(w.sessions[2].id, latest)
        self.assertFalse(w.runtime.messages)
        w.run(w.active, "independent job")
        w.restore(w.recent.item(2))
        self.assertEqual(w.index, 2)
        self.assertEqual(w.active.id, a.id)
        self.assertTrue(w.sessions[0].busy)
        self.assertIn("Checked them.", w.log.toPlainText())
        w.speech.say.assert_not_called()
        w.run(w.active, "follow-up")
        w.restore(w.recent.item(2))
        self.assertEqual(w.active.id, a.id)

    def test_legacy_history_gets_distinct_stable_shapes(self):
        w = self.win
        for i in range(3):
            s = studio.Session(str(self.base))
            s.messages = [["You", f"old task {i}"]]
            s.save(w.history_dir)
            path = w.history_dir/(s.id+".json")
            record = json.loads(path.read_text())
            record.pop("agent", None)
            path.write_text(json.dumps(record))
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertEqual(len(w.orb.satellites), 2)
        self.assertIn("Legacy", w.recent.item(0).text())
        ids = [s.id for s in w.sessions]
        w.select(1)
        w.new()
        w.run(w.active, "new session")
        self.reply(w.active, "final", text="New answer.")
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertEqual(len(w.sessions), 3)
        w.restore(next(w.recent.item(i) for i in range(4)
                       if w.recent.item(i).data(Qt.UserRole) == ids[1]))
        self.assertEqual(w.index, 1)

    def test_typing_never_cuts_off_the_speaking_shape(self):
        w = self.win
        a, b = w.sessions
        w.run(a, "first")
        self.reply(a, "final", text="Long report.")
        self.choose(1)
        QTest.keyClicks(w.entry, "check this")
        QTest.keyClick(w.entry, Qt.Key_Return)
        self.assertEqual(w.runtime.messages[-1]["id"], b.id)
        self.reply(b, "final", text="Second report.")
        self.assertEqual(w.orb.speaker, 0)
        self.assertIn("Speaking", w.orb.satellites[0].accessibleName())
        self.choose(0)
        w.entry.setPlainText("follow up")
        w.submit()
        w.speech.stop.assert_not_called()
        w.speech.say.assert_called_once_with("Long report.")
        w.speech.finished.emit(True)
        w.speech.say.assert_called_with("Second report.")
        self.assertEqual(w.orb.speaker, 1)

    def test_only_detected_voice_interrupts_and_preserves_the_queue(self):
        w = self.win
        a, b = w.sessions
        w.run(a, "first")
        self.reply(a, "final", text="Long report.")
        w.run(b, "second")
        self.reply(b, "final", text="Next report.")
        with patch.object(studio, "capture", return_value=""):
            w.talk()
            self.wait(lambda: not w.recording)
        w.speech.stop.assert_not_called()
        def voice(cancel, level, decoding, detected, **options):
            detected()
            decoding()
            return "spoken follow-up"
        with patch.object(studio, "capture", voice):
            w.talk()
            self.wait(lambda: not w.recording)
        w.speech.stop.assert_called_once()
        self.assertEqual(w.runtime.messages[-1]["prompt"], "spoken follow-up")
        w.speech.say.assert_called_with("Next report.")

    def test_auto_approval_is_scoped_and_plan_stays_read_only(self):
        w = self.win
        a, b = w.sessions
        w.run(a, "check")
        self.reply(a, "approval", token="a1", tool="read_files", input={})
        self.assertIn("a1", a.requests)
        w.set_approvals(a, {"read_files": True, "run_commands": True, "unknown": True}, set())
        self.assertFalse(a.requests)
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.assertIn("Auto-approved read_files", w.log.toPlainText())
        self.choose(1)
        w.run(b, "second")
        self.reply(b, "approval", token="b1", tool="read_files", input={})
        self.reply(a, "approval", token="a2", tool="read_files", input={})
        self.assertEqual(w.runtime.messages[-1]["token"], "a2")
        self.assertEqual(w.runtime.messages[-1]["id"], a.id)
        self.assertIn("b1", b.requests)
        for tool in ("editor", "unknown"):
            self.reply(a, "approval", token=tool, tool=tool, input={})
            self.assertIn(tool, a.requests)
        self.reply(a, "final", text="done")
        self.choose(0)
        w.mode.setCurrentText("Plan")
        w.run(a, "plan")
        self.reply(a, "approval", token="cmd", tool="run_commands", input={})
        self.assertNotEqual(w.runtime.messages[-1].get("token"), "cmd")
        self.reply(a, "final", text="done")
        w.new()
        self.assertFalse(w.active.auto_approve)

    def test_global_defaults_and_chat_denials(self):
        w = self.win
        a, b = w.sessions
        dialog = studio.Permissions(w, a, w.defaults)
        read, override = dialog.rows["read_files"]
        self.assertFalse(read.isChecked())
        read.setChecked(True)
        override.setCurrentIndex(1)
        w.set_approvals(a, *dialog.choices())
        self.assertEqual(studio.load_defaults(w.settings_path), {"read_files"})
        self.assertEqual(studio.allowed(a, w.defaults), set())
        self.assertEqual(studio.allowed(b, w.defaults), {"read_files"})
        w.run(a, "one")
        w.run(b, "two")
        self.reply(a, "approval", token="hold", tool="read_files", input={})
        self.reply(b, "approval", token="pass", tool="read_files", input={})
        self.assertIn("hold", a.requests)
        self.assertEqual(w.runtime.messages[-1]["token"], "pass")
        self.assertTrue(w.runtime.messages[-1]["approve"])
        dialog.reset()
        w.set_approvals(a, *dialog.choices())
        self.assertFalse(studio.load_defaults(w.settings_path))
        dialog.close()

    def test_approval_routing_and_readback(self):
        w = self.win
        a,b = w.sessions
        w.run(a,"first")
        self.reply(a,"approval",token="test",tool="editor",input={"path":"test.txt"})
        w.speech.cue.assert_called_once()
        w.speech.finished.emit(True)
        self.choose(1)
        self.assertTrue(w.review.isHidden())
        w.run(b,"second")
        self.reply(b,"final",text="Second finished.")
        w.speech.say.assert_called_once_with("Second finished.")
        self.choose(0)
        self.assertFalse(w.review.isHidden())
        w.approve.click()
        self.assertEqual(w.runtime.messages[-1]["id"],a.id)
        self.assertEqual(w.runtime.messages[-1]["token"],"test")
        self.reply(a,"final",text="First finished.\n~~~python\nhidden\n~~~")
        self.reply(a,"final",text="Duplicate")
        w.speech.say.assert_called_once()
        w.speech.finished.emit(True)
        self.assertEqual(w.speech.say.call_args.args,("First finished.",))
        self.assertNotIn("Second finished.",w.log.toPlainText())
        self.assertIn("hidden",w.log.toPlainText())

    def test_model_discovery_uses_installed_model_only_for_new_chats(self):
        w = self.win
        w.sessions[1].messages = [["You", "existing question"]]
        original = w.sessions[1].model
        w.models_loaded(["local-tools:latest", "other-model"], "")
        self.assertEqual(w.active.model, "local-tools:latest")
        self.assertEqual(w.model.currentText(), w.active.model)
        self.assertEqual(w.sessions[1].model, original)
        w.model.setEditText("custom")
        w.models_loaded(["local-tools:latest"], "")
        self.assertEqual(w.active.model, "custom")

    def test_warm_start_does_not_record_or_run_a_task(self):
        from threading import Event
        ready = Event()
        w = self.win
        w.runtime.start = Mock()
        with patch.object(studio, "load_whisper", side_effect=ready.set), patch.object(studio, "capture") as mic:
            w.warm_start()
            self.assertTrue(ready.wait(2))
            mic.assert_not_called()
            self.assertFalse(w.runtime.messages)
            w.runtime.start.assert_called_once()

    def test_spoken_prose_keeps_details_without_markup(self):
        raw = ("## **Update**\n- The odds are 3/4, or 75%.\n"
               "See [the guide](https://example.org/path#section) [1].\n"
               "Saved in " + chr(96) + r"C:\Work\tools\report_v2.txt" + chr(96) + ".\n"
               "~~~python\nprint('private')\n~~~\n"
               "Use C# & C++ for #42, at 25 km/h.\n"
               "https://example.org/a?key=hidden")
        spoken = studio.speech_text(raw)
        self.assertNotRegex(spoken, r"[#*/\\|_\[\]~<>%&+]")
        for value in ("Update", "3 out of 4", "75 percent", "the guide", "report v2",
                      "C sharp", "C plus plus", "number 42", "kilometers per hour"):
            self.assertIn(value, spoken)
        for value in ("example.org", "private", "Work", "hidden"):
            self.assertNotIn(value, spoken)
        self.assertEqual(studio.speech_text("### Hello!\n\nNo changes."), "Hello! No changes.")
        self.assertEqual(studio.speech_text("### *** / \\ ~~~"), "")
        self.assertEqual(studio.speech_text("It is -5.2 degrees."), "It is minus 5.2 degrees.")

    def test_thinking_follows_pending_model_and_tools(self):
        w = self.win
        a = w.active
        w.run(a, "research")
        self.assertTrue(a.thinking)
        self.assertEqual(w.status.text(), "Thinking")
        self.choose(1)
        self.assertIn("Thinking", w.orb.satellites[0].accessibleName())
        self.reply(a, "approval", token="q", tool="web_search", input={"query":"moon"})
        self.assertFalse(a.thinking)
        self.assertIn("Needs approval", w.orb.satellites[0].accessibleName())
        w.respond(a, "q", True)
        self.assertFalse(a.thinking)
        self.reply(a, "activity", tool="web_search", failed=False)
        self.assertTrue(a.thinking)
        self.choose(0)
        w.cancel()
        self.assertFalse(a.thinking)
        self.reply(a, "cancelled")
        self.assertFalse(a.thinking)

    def test_speech_dates_and_units(self):
        self.assertEqual(studio.speech_text("Open 24/7, as of 2026-04-10."), "Open twenty four seven, as of 2026 04 10.")
        self.assertEqual(studio.speech_text("Speed: 3 m/s. Cost: $5, today."),
                         "Speed, 3 meters per second. Cost, 5 dollars, today.")
        self.assertEqual(studio.speech_text("Path: /tmp/hello.py"), "Path, hello dot py")

    def test_web_approval_sources_and_speech(self):
        w = self.win
        a = w.active
        w.run(a, "look this up")
        self.reply(a, "approval", token="web", tool="web_search", input={"query":"moon"})
        self.assertIn("search the web", w.speech.cue.call_args.args[0])
        self.assertIn("moon", w.preview.toPlainText())
        w.answer(True)
        w.speech.finished.emit(True)
        self.reply(a, "sources", links=[dict(title="The Moon", url="https://example.org/moon")])
        self.reply(a, "final", text="## Result\n**The Moon** orbits Earth. [1]")
        self.assertIn("https://example.org/moon", w.log.toPlainText())
        self.assertIn("## Result", w.log.toPlainText())
        w.speech.say.assert_called_once_with("Result. The Moon orbits Earth.")

    def test_voice_gate_waits_for_four_consecutive_frames(self):
        import conversation
        from threading import Event
        detected = Mock()
        with patch("sounddevice.RawInputStream") as device, patch("webrtcvad.Vad") as vad, \
                patch.object(conversation, "decode", return_value="sample"):
            stream = device.return_value.__enter__.return_value
            stream.read.return_value = (bytes(960), False)
            vad.return_value.is_speech.side_effect = [True]*3 + [False] + [True]*6 + [False]*30
            heard = []
            detected.side_effect = lambda: heard.append(stream.read.call_count)
            self.assertEqual(conversation.capture(Event(), Mock(), Mock(), detected), "sample")
            self.assertEqual(heard, [13])
            self.assertEqual(stream.read.call_count, 45)
            stream.read.reset_mock()
            vad.return_value.is_speech.side_effect = [True]*4 + [False]*18
            conversation.capture(Event(), Mock(), Mock(), silence_frames=18)
            self.assertEqual(stream.read.call_count, 27)

    def test_read_replies_per_agent_queue_and_restart(self):
        w = self.win
        a, b = w.sessions
        w.run(a, "first")
        self.reply(a, "final", text="Keep talking")
        self.choose(1)
        w.run(b, "second")
        self.reply(b, "final", text="B queued")
        w.read_aloud.click()
        self.assertFalse(w.audio)
        w.speech.stop.assert_not_called()
        w.new()
        self.assertFalse(w.read_aloud.isChecked())
        self.choose(0)
        self.assertTrue(w.read_aloud.isChecked())
        w.run(w.sessions[1], "muted")
        self.reply(w.sessions[1], "approval", token="mute", tool="editor", input={})
        self.reply(w.sessions[1], "final", text="Silent")
        w.speech.finished.emit(True)
        w.speech.cue.assert_not_called()
        w.speech.say.assert_called_once_with("Keep talking")
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertTrue(w.read_aloud.isChecked())
        w.select(1)
        self.assertFalse(w.read_aloud.isChecked())

    def test_mute_current_advances_to_other_report(self):
        w = self.win
        for s in w.sessions:
            w.run(s, "ask")
            self.reply(s, "final", text=s.name)
        w.read_aloud.click()
        w.speech.stop.assert_called_once()
        w.speech.say.assert_called_with("Agent 02")

    def test_approval_cues_and_activity_groups_once_per_turn(self):
        w = self.win
        s = w.active
        w.run(s, "inspect")
        for token in ("a", "b"):
            self.reply(s, "approval", token=token, tool="read_files", input={"secret":"private"})
            self.assertIn(token, s.requests)
            w.answer(True)
        w.speech.cue.assert_called_once()
        words = w.speech.cue.call_args.args[0]
        self.assertIn("Agent 1", words)
        self.assertIn("approval", words)
        self.assertNotIn("private", words)
        w.speech.finished.emit(True)
        for tool in ("read_files", "search_codebase", "read_files"):
            self.reply(s, "activity", tool=tool, failed=False)
        self.assertEqual(w.speech.cue.call_count, 2)
        w.speech.finished.emit(True)
        self.reply(s, "activity", tool="editor", failed=True)
        self.assertIn("failed", w.speech.cue.call_args.args[0].lower())
        w.speech.finished.emit(True)
        self.reply(s, "final", text="Full answer.")
        w.speech.say.assert_called_once_with("Full answer.")
        w.speech.finished.emit(True)
        w.run(s, "next")
        self.reply(s, "activity", tool="read_files", failed=False)
        self.assertEqual(w.speech.cue.call_count, 4)

    def test_approval_priority_stale_cues_and_automatic_actions(self):
        w = self.win
        a, b = w.sessions
        w.set_approvals(b, {"read_files": True}, set())
        w.run(a, "first")
        self.reply(a, "final", text="Speaking now")
        w.run(a, "second")
        self.reply(a, "final", text="Queued report")
        w.run(b, "other")
        self.reply(b, "approval", token="auto", tool="read_files", input={})
        self.reply(b, "approval", token="gone", tool="apply_patch", input={})
        w.respond(b, "gone", False)
        self.reply(b, "approval", token="cmd", tool="run_commands", input={})
        w.speech.cue.assert_not_called()
        w.speech.stop.assert_not_called()
        w.speech.finished.emit(True)
        w.speech.cue.assert_called_once()
        words = w.speech.cue.call_args.args[0]
        self.assertIn("Agent 2", words)
        self.assertIn("command", words)
        w.speech.finished.emit(True)
        w.speech.say.assert_called_with("Queued report")

    def test_space_targets_selected_agent(self):
        w=self.win
        self.choose(1)
        with patch.object(studio,"capture",return_value="Voice guidance"):
            QTest.keyClick(w.entry, Qt.Key_Space)
            self.wait(lambda: w.active.busy)
        self.assertEqual(w.runtime.messages[-1]["id"],w.sessions[1].id)
        self.assertEqual(w.runtime.messages[-1]["prompt"],"Voice guidance")
        self.assertFalse(w.sessions[0].busy)
        w.entry.setPlainText("a")
        QTest.keyClick(w.entry,Qt.Key_Space)
        self.assertIn(" ",w.entry.toPlainText())

    def test_interrupt_and_stale_completion(self):
        w=self.win
        a=w.active
        w.run(a,"initial")
        w.entry.setPlainText("change the request")
        w.submit()
        self.assertEqual(w.runtime.messages[-1]["op"],"cancel")
        self.reply(a,"cancelled")
        self.assertEqual(w.runtime.messages[-1]["prompt"],"change the request")
        w.receive(dict(type="final",id=a.id,turn=1,text="old"))
        w.speech.say.assert_not_called()
        self.assertTrue(a.busy)
        self.reply(a,"final",text="fresh")
        self.assertFalse(a.busy)

    def test_delete_a_chat_then_agent_keeps_other_voices_and_ids(self):
        w = self.win
        a, b = w.sessions
        w.run(b, "background")
        self.reply(b, "final", text="Keep talking")
        w.run(a, "first")
        self.reply(a, "final", text="Done")
        w.new()
        w.run(w.active, "second")
        self.reply(w.active, "final", text="Done again")
        other = w.active.id
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.No):
            w.delete_chat(w.items[a.id])
        self.assertIn(a.id, w.items)
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.delete_chat(w.items[a.id])
            self.assertEqual(w.runtime.messages[-1]["op"], "delete")
            self.assertEqual(w.runtime.messages[-1]["id"], a.id)
            self.assertIn(a.id, w.items)
            w.receive(dict(type="deleted", id=a.id))
            self.assertNotIn(a.id, w.items)
            self.assertEqual(w.active.id, other)
            w.delete_agent(0)
            w.receive(dict(type="deleted", id=other))
        self.assertEqual(w.sessions, [b])
        self.assertEqual(w.orb.satellites, {})
        self.assertEqual(w.orb.speaker, 0)
        self.assertEqual(w.active.name, "Agent 02")
        w.speech.stop.assert_not_called()
        self.assertFalse(w.audio)
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertEqual([s.agent for s in w.sessions], [2])
        self.assertEqual(list(w.items), [b.id])
        w.add_agent()
        self.assertEqual(w.sessions[1].name, "Agent 01")

    def test_deletion_failure_and_busy_agent(self):
        w = self.win
        s = w.active
        w.run(s, "working")
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.delete_agent(0)
            self.assertEqual(w.runtime.messages[-1]["op"], "run")
            self.reply(s, "final", text="Done")
            w.delete_chat(w.items[s.id])
            w.receive(dict(type="delete_error", id=s.id, text="Unavailable"))
            self.assertTrue(w.isEnabled())
            self.assertIn(s.id, w.items)
            self.assertTrue((w.history_dir/(s.id+".json")).exists())
            w.receive(dict(type="deleted", id=s.id))
            self.assertIn(s.id, w.items)

    def test_delete_legacy_agent_preserves_other_assignments(self):
        w = self.win
        for i in range(3):
            s = studio.Session(str(self.base))
            s.messages = [["You", f"task {i}"]]
            s.save(w.history_dir)
            path = w.history_dir/(s.id+".json")
            data = json.loads(path.read_text())
            del data["agent"]
            path.write_text(json.dumps(data))
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        removed = w.active.id
        survivor = w.sessions[1].id
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.delete_agent(0)
            w.receive(dict(type="deleted", id=removed))
        self.close_window()
        self.win = w = studio.Studio(self.base, FakeRuntime, Silent, discover=False)
        self.assertEqual([s.agent for s in w.sessions], [2, 3])
        self.assertEqual(w.active.id, survivor)
        self.assertEqual(w.recent.count(), 2)

    def test_new_agent_reuses_smallest_gap_without_old_audio_setting(self):
        w = self.win
        w.add_agent()
        w.add_agent()
        self.choose(1)
        w.read_aloud.click()
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.delete_agent(1)
            w.delete_agent(2)
        self.assertEqual([s.agent for s in w.sessions], [1, 3])
        w.add_agent()
        self.choose(2)
        self.assertEqual(w.active.agent, 2)
        self.assertTrue(w.read_aloud.isChecked())
        w.add_agent()
        self.assertEqual(w.sessions[-1].agent, 4)

    def test_remove_all_chats_and_last_agent(self):
        w = self.win
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.delete_agent(1)
            for _ in range(2):
                w.run(w.active, "question")
                self.reply(w.active, "final", text="answer")
                w.new()
            w.delete_agent(0)
            for _ in range(2):
                msg = w.runtime.messages[-1]
                self.assertEqual(msg["op"], "delete")
                w.receive(dict(type="deleted", id=msg["id"]))
        self.assertFalse(w.items)
        self.assertFalse(list(w.history_dir.glob("*.json")))
        self.assertEqual(len(w.sessions), 1)
        self.assertFalse(w.active.messages)
        self.assertEqual(w.active.agent, 1)
        self.assertTrue(w.isEnabled())

    def test_sdk_auto_approve_read_and_delete(self):
        w = self.win
        w.runtime = studio.Runtime(self.base, w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        (Path(w.active.folder)/"example.txt").write_text("Example")
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.set_approvals(w.active, {}, {"read_files"})
            w.entry.setPlainText("request a read")
            w.submit()
            self.wait(lambda: not w.active.busy)
            self.assertIn("Auto-approved read_files", w.log.toPlainText())
            self.assertIn("Simulated final", w.log.toPlainText())
            with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
                w.delete_chat(w.recent.item(0))
            self.wait(lambda: not w.deleting)
            self.assertFalse(w.items)
            self.assertFalse(w.active.messages)
            self.assertEqual(len(w.sessions), 2)

    def test_restore_is_silent(self):
        w=self.win
        s=w.active
        w.run(s,"old question")
        self.reply(s,"ready")
        self.reply(s,"final",text="old answer")
        w.new()
        w.restore(w.recent.item(0))
        self.assertEqual(w.active.id,s.id)
        self.assertIn("old answer",w.log.toPlainText())
        w.speech.say.assert_called_once()
        w.run(w.active,"continue")
        self.assertTrue(w.runtime.messages[-1]["resume"])

    def test_window_through_sdk_with_simulated_ollama(self):
        w = self.win
        w.runtime=studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock=(studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.entry.setPlainText("request a read")
            w.submit()
            self.wait(lambda: bool(w.active.requests))
            w.speech.cue.assert_called_once()
            w.speech.finished.emit(True)
            self.choose(1)
            w.entry.setPlainText("complete another job")
            w.submit()
            self.wait(lambda: not w.active.busy)
            self.assertIn("Simulated final",w.log.toPlainText())
            self.choose(0)
            w.reject.click()
            self.wait(lambda: not w.active.busy)
            self.assertIn("Simulated final",w.log.toPlainText())
            w.speech.finished.emit(True)
            self.assertEqual(w.speech.say.call_count,2)
