"""Native window tests with simulated agents. No microphone, network or playback."""
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import Mock, patch

from PyQt5.QtCore import QObject, QEvent, Qt, QUrl, pyqtSignal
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

    def shutdown(self, children=(), keep=()):
        pass


class Silent(QObject):
    finished = pyqtSignal(bool)
    timing = pyqtSignal(dict)

    def __init__(self, parent):
        super().__init__(parent)
        self.say = Mock()
        self.cue = Mock()
        self.stop = Mock()
        self.append = Mock(return_value=True)
        self.seal = Mock()


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.enterContext(patch.dict(os.environ,OLLAMA_HOST="localhost:11500"))
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()  # Expand Windows TEMP short names.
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
        with patch.object(self.win,"exit_choice",return_value=studio.QMessageBox.Discard):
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

    def test_chat_attachments_are_private_to_the_draft_and_reach_ollama(self):
        from test_sdk import sample_pdf
        from PyQt5.QtCore import QMimeData
        from PyQt5.QtGui import QImage
        w = self.win
        parent = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        file = self.base/"notes.pdf"
        file.write_bytes(sample_pdf())
        data = QMimeData()
        pic = QImage(8,8,QImage.Format_RGB32)
        pic.fill(Qt.red)
        data.setImageData(pic)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.model.setEditText("text-test")
            w.entry.setPlainText("inspect uploads")
            with patch.object(studio.QFileDialog,"getOpenFileNames",return_value=([str(file)],"")):
                w.attach_button.click()
            w.entry.insertFromMimeData(data)
            self.wait(lambda: "vision" in w.footer.text().lower() and not w.send_button.isEnabled())
            w.submit()
            self.assertFalse(parent.busy)
            w.select(1)
            self.assertFalse(w.active.attachments)
            w.select(0)
            self.assertEqual(w.entry.toPlainText(),"inspect uploads")
            self.assertEqual(len(parent.attachments),2)
            w.model.setEditText("vision-test")
            self.wait(w.send_button.isEnabled)
            w.submit()
            self.wait(lambda: not parent.busy)
            self.assertEqual(parent.messages[-1],["Cline","Received PDF text and one image."],parent.messages)
            self.assertFalse(parent.attachments)
            self.assertFalse((w.sandbox_path(parent)/file.name).exists())
            history = (w.history_dir/(parent.id+".json")).read_text(encoding="utf8")
            self.assertIn("notes.pdf",history)
            for private in ("First marker","base64",str(file)):
                self.assertNotIn(private,history)

    def test_children_receive_sent_attachments_only(self):
        from PyQt5.QtGui import QImage
        w = self.win
        parent,other = w.sessions
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.model.setEditText("vision-test")
            w.set_tools(parent,{"delegate_tasks":"ask"})
            pic = QImage(8,8,QImage.Format_RGB32)
            pic.fill(Qt.red)
            w.run(parent,"parent-only request",attachments=[dict(name="brief.txt",text="brief-marker"),
                                                            studio.picture("sketch.png",pic)])
            parent.attachments = [dict(name="draft.txt",text="private-draft")]
            self.wait(lambda:parent.requests or not parent.busy)
            self.assertIn("brief.txt, sketch.png",w.preview.toPlainText())
            self.assertNotIn("draft.txt",w.preview.toPlainText())
            w.answer(True)
            self.wait(lambda:not parent.busy)
            team = w.children_of(parent)
            self.assertEqual(len(team),2,parent.messages)
            for child in team:
                self.assertEqual(json.loads(child.messages[-1][1]),dict(docs=1,updates=0,images=1,leaked=False))
                self.assertFalse((w.sandbox_path(child)/"brief.txt").exists())
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
                self.assertTrue(w.close())
            self.win = w = studio.Studio(self.base,studio.Runtime,Silent,discover=False)
            parent,other = w.sessions[:2]
            other.folder = str(self.base/"1")
            team = w.children_of(parent)
            w.run(team[0],"check inherited files")
            self.wait(lambda:not team[0].busy)
            self.assertEqual(json.loads(team[0].messages[-1][1]),dict(docs=1,updates=0,images=1,leaked=False))
            w.run(other,"check inherited files")
            self.wait(lambda:not other.busy)
            self.assertEqual(json.loads(other.messages[-1][1]),dict(docs=0,updates=0,images=0,leaked=False))
            w.set_tools(parent,{"delegate_tasks":"auto"})
            w.run(parent,"parent-only request again",attachments=[dict(name="change.md",text="revision-marker"),
                                                                  dict(name="brief.txt",text="brief-marker")])
            self.wait(lambda:not parent.busy)
            self.assertEqual(team,w.children_of(parent))
            for child in team:
                self.assertEqual(json.loads(child.messages[-1][1]),dict(docs=1,updates=1,images=1,leaked=False))
                self.assertNotIn("brief-marker",json.dumps(child.messages))

    def test_explorer_drop_attaches_copies_without_changing_draft(self):
        from PyQt5.QtCore import QMimeData, QPoint
        from PyQt5.QtGui import QDragEnterEvent, QDragMoveEvent, QDropEvent, QDragLeaveEvent
        w = self.win
        w.entry.setPlainText("Review both files")
        w.entry.selectAll()
        target = w.entry.viewport()
        paths = [self.base/"design notes.md",self.base/"index.html"]
        for file in paths:
            file.write_text("Sample "+file.name)
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(path)) for path in paths])
        data.setText(str(paths[0]))
        args = (QPoint(9,9),Qt.CopyAction | Qt.MoveAction,data,Qt.LeftButton,Qt.ShiftModifier)
        enter = QDragEnterEvent(*args)
        self.app.sendEvent(target,enter)
        self.assertTrue(enter.isAccepted())
        self.assertEqual(enter.dropAction(),Qt.CopyAction)
        self.assertTrue(w.entry.property("fileDrag"))
        self.app.sendEvent(target,QDragLeaveEvent())
        self.assertFalse(w.entry.property("fileDrag"))
        self.assertFalse(w.active.attachments)
        for event in (QDragEnterEvent(*args),QDragMoveEvent(*args),QDropEvent(*args)):
            self.app.sendEvent(target,event)
            self.assertTrue(event.isAccepted())
            self.assertEqual(event.dropAction(),Qt.CopyAction)
        self.assertFalse(w.entry.property("fileDrag"))
        self.assertEqual(w.entry.toPlainText(),"Review both files")
        self.assertEqual([a["name"] for a in w.active.attachments],[f.name for f in paths])
        self.wait(lambda:all("text" in a for a in w.active.attachments))
        self.assertEqual([a["text"] for a in w.active.attachments],[f.read_text() for f in paths])
        self.assertFalse(w.active.busy)
        self.assertFalse(w.sessions[1].attachments)

    def test_composer_refuses_move_only_file_drag(self):
        from PyQt5.QtCore import QMimeData, QPoint
        from PyQt5.QtGui import QDragEnterEvent
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(self.base/"report.txt"))])
        event = QDragEnterEvent(QPoint(8,8),Qt.MoveAction,data,Qt.LeftButton,Qt.NoModifier)
        self.app.sendEvent(self.win.entry.viewport(),event)
        self.assertFalse(event.isAccepted())
        self.assertFalse(self.win.entry.property("fileDrag"))

    def test_attachment_limit_rejects_batch_without_partially_filling_draft(self):
        from PyQt5.QtGui import QImage
        w = self.win
        image = QImage(10,10,QImage.Format_RGB32)
        image.fill(Qt.black)
        w.attach_files([image])
        w.attach_files([image]*4)
        self.assertEqual(len(w.active.attachments),1)
        self.assertIn("up to 4",w.footer.text())

    def test_narrow_meter_preserves_counts_in_tooltip(self):
        w = self.win
        w.active.used,w.active.limit = 18432,65536
        w.render()
        w.resize(1030,700)
        self.app.processEvents()
        self.assertEqual(w.context_label.text(),"28%")
        self.assertIn("18,432",w.context_label.toolTip())
        w.resize(1240,920)
        self.app.processEvents()
        self.assertIn("18,432",w.context_label.text())

    def test_liminal_window_and_sidebar_match(self):
        from PyQt5.QtWidgets import QLabel
        self.assertEqual(self.win.windowTitle(), "Liminal Studio")
        brand = next(label for label in self.win.findChildren(QLabel)
                     if label.accessibleName() == self.win.windowTitle())
        self.assertLessEqual(brand.pixmap().width(), brand.width())

    def test_dot_matrix_preserves_agent_patterns_when_switching(self):
        w = self.win
        w.add_agent()
        w.orb.clock.stop()
        paper = w.log.viewport().palette().base().color()
        self.assertGreater(paper.red(),paper.blue())
        self.assertGreater(paper.lightness(),200)
        self.assertLess(w.log.palette().text().color().lightness(),100)
        samples = []
        for i in (0,1,2,0):
            w.select(i)
            w.orb.motion[w.active.agent] = (0,0)
            w.orb.elapsed = 4-i*1.4
            image = w.orb.grab().toImage()
            cx,cy = image.width()//2,image.height()//2
            samples.append(image.copy(cx-32,cy-32,64,64))
        self.assertEqual(samples[0],samples[3])
        for i in range(3):
            self.assertNotEqual(samples[i],samples[(i+1)%3])
            self.assertTrue(all(samples[i].pixelColor(x,y).red() >= samples[i].pixelColor(x,y).blue()
                                for x in range(64) for y in range(64)))

    def test_document_drop_removal_and_interrupt(self):
        from PyQt5.QtCore import QMimeData
        w = self.win
        s = w.active
        empty,notes = self.base/"empty.txt",self.base/"report.md"
        empty.touch()
        notes.write_text("document "*2000)
        data = QMimeData()
        data.setUrls([QUrl.fromLocalFile(str(f)) for f in (empty,notes)])
        w.run(s,"first")
        w.entry.insertFromMimeData(data)
        self.wait(lambda:"error" in s.attachments[0] and "text" in s.attachments[1])
        self.assertFalse(w.send_button.isEnabled())
        self.assertEqual(w.entry.toPlainText(),"")
        w.file_buttons[0].click()
        self.assertIn("Excerpt",w.file_buttons[0].text())
        self.assertTrue(w.send_button.isEnabled())
        w.entry.setPlainText("Look at this instead")
        w.submit()
        self.assertEqual(w.runtime.messages[-1]["op"],"cancel")
        self.reply(s,"cancelled")
        new_turn = w.runtime.messages[-1]
        self.assertEqual(new_turn["prompt"],"Look at this instead")
        self.assertEqual(len(new_turn["attachments"]),1)
        self.assertTrue(new_turn["attachments"][0]["partial"])
        self.assertNotIn(str(self.base),json.dumps(new_turn["attachments"]))
        self.assertFalse(s.attachments)

    def test_removal_scope_and_stale_numbers(self):
        w = self.win
        parent,other = w.sessions
        w.set_tools(parent,{"delegate_tasks":"auto"})
        w.run(parent,"start")
        self.reply(parent,"delegate",tasks=["example"],token="begin")
        child = w.sessions[-1]
        self.reply(child,"ready",sandbox="test")
        self.reply(child,"final",text="report")
        self.reply(parent,"final",text="done")
        w.run(parent,"remove child")
        for numbers in ([child.agent,other.agent],[parent.agent],[child.agent]*2,[99],[]):
            self.reply(parent,"approval",token="no",tool="delete_children",input={"agent_numbers":numbers})
            self.assertFalse(parent.requests)
            self.assertFalse(w.runtime.messages[-1]["approve"])
        self.reply(parent,"approval",token="valid",tool="delete_children",input={"agent_numbers":[child.agent]})
        self.assertIn("valid",parent.requests)
        child.parent_id = other.id
        w.answer(True)
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.assertFalse(w.deleting)
        self.assertIn(child,w.sessions)

    def test_parent_deletes_only_reviewed_child(self):
        w = self.win
        parent = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"auto","editor":"auto"})
            w.run(parent,"start trio")
            self.wait(lambda: not parent.busy)
            first,writer,last = w.children_of(parent)
            w.memory.put(writer,"Agent","Temporary writer note")
            for approve in (False,True):
                w.run(parent,"delete child 4")
                self.wait(lambda:parent.requests or not parent.busy)
                self.assertIn("Agent 04",w.preview.toPlainText())
                self.assertIn("unmerged",w.preview.toPlainText())
                self.assertTrue(w.sandbox_path(writer).is_dir())
                w.answer(approve)
                self.wait(lambda:not parent.busy)
                self.assertEqual(writer in w.sessions,not approve)
            self.assertEqual(w.children_of(parent),[first,last])
            self.assertFalse(w.sandbox_path(writer).exists())
            self.assertNotIn(writer.id,w.items)
            self.assertNotIn("Temporary writer note",w.memory.recall(writer,"writer"))
            self.assertEqual(parent.messages[-1],["Cline","Removed child 4."],parent.messages[-3:])
            self.assertEqual(w.next_number(),4)

    def test_delegated_turn_from_approval_to_parent_report(self):
        w = self.win
        a = w.active
        a.model = "gemma4:12b"
        (Path(a.folder)/"example.txt").write_text("private text")
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.runtime.start()
            self.wait(lambda: w.catalog)
            self.assertIn("delegate_tasks",w.catalog)
            w.set_tools(a,{"delegate_tasks":"ask","web_search":"off","editor":"auto"})
            w.run(a,"delegate example")
            self.wait(lambda: a.requests)
            self.assertEqual(len(w.sessions),2)
            w.answer(True)
            self.wait(lambda: len(w.sessions)==4 and w.sessions[2].requests)
            child,other = w.sessions[2:]
            self.assertEqual(child.parent_id,a.id)
            self.assertEqual(other.status,"Queued")
            self.assertIn("web_search",w.disabled_tools(child))
            self.choose(2)
            self.assertEqual(child.limit,16384)
            w.answer(True)
            self.wait(lambda: not a.busy)
            self.assertIn("Simulated final",a.messages[-1][1])
            self.assertEqual((w.sandbox_path(other)/"child.txt").read_text(),"private change")
            self.assertFalse((w.sandbox_path(a)/"child.txt").exists())
            self.assertFalse((Path(a.folder)/"child.txt").exists())
            self.assertEqual(studio.Session.load(w.history_dir/(child.id+".json")).parent_id,a.id)
            self.assertTrue(all(line.agent==a.agent for line in w.audio if line.kind=="report"))
            self.assertTrue(any(line.agent==a.agent and line.kind=="report" for line in w.audio))
            self.wait(lambda:w.memory.list(other,scope="Agent") and w.memory.list(a,scope="Agent"))
            self.wait(lambda:w.memory.pending(other.id))
            self.assertFalse(w.new_button.isEnabled())
            self.choose(3)
            with patch.object(studio.MergeReview,"exec_",return_value=1):
                w.merge_button.click()
                self.wait(lambda: not w.file_job)
                self.assertEqual((w.sandbox_path(a)/"child.txt").read_text(),"private change")
                self.assertFalse((Path(a.folder)/"child.txt").exists())
                self.assertFalse(w.memory.pending(other.id))
                self.assertTrue(w.memory.pending(a.id))
                self.assertTrue(all(n["dependencies"] for n in w.memory.list(a,scope="Project")))
                self.choose(0)
                w.merge_button.click()
                self.wait(lambda: not w.file_job)
                self.assertEqual((Path(a.folder)/"child.txt").read_text(),"private change")
                self.assertFalse(w.memory.pending(a.id))
                self.assertIn("child.txt",w.memory.recall(a,"child"))
            with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
                w.delete_chat(w.items[a.id])
            self.wait(lambda: not w.deleting)
            self.assertEqual(len(w.sessions),2)
            self.assertEqual((Path(a.folder)/"child.txt").read_text(),"private change")
            for s in (child,other,a):
                self.assertFalse(w.sandbox_path(s).exists())
                self.assertNotIn(s.id,w.items)

    def test_numbered_first_batch_creates_children_without_targeting_existing_agents(self):
        w = self.win
        parent,peer = w.sessions
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"ask"})
            w.run(parent,"numbered trio")
            self.wait(lambda:parent.requests or not parent.busy)
            self.assertEqual(w.preview.toPlainText().count("New child"),3,w.preview.toPlainText())
            self.assertFalse(w.children_of(parent))
            w.answer(True)
            self.wait(lambda:not parent.busy)
            self.assertEqual([c.title for c in w.children_of(parent)],["first","second","third"])
            self.assertEqual(peer.turn,0)
            self.assertEqual(sum("Collected child reports" in text for _,text in parent.messages),1)

    def test_invalid_child_target_allows_corrected_batch_with_new_approval(self):
        w = self.win
        parent = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"ask"})
            w.run(parent,"correct target")
            self.wait(lambda:parent.requests or not parent.busy)
            w.answer(True)
            self.wait(lambda:parent.requests or not parent.busy)
            self.assertTrue(any("Delegate tasks failed" in text for _,text in parent.messages),parent.messages)
            self.assertFalse(any("Collected child reports" in text for _,text in parent.messages))
            self.assertFalse(w.children_of(parent))
            self.assertIn("New child",w.preview.toPlainText())
            w.answer(True)
            self.wait(lambda:not parent.busy)
            self.assertEqual([c.title for c in w.children_of(parent)],["inspect data"])
            self.assertIn("Delegation available false",parent.messages[-1][1])

    def test_repeated_invalid_child_target_stops_after_one_correction(self):
        w = self.win
        parent = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"auto"})
            w.run(parent,"repeat bad target")
            self.wait(lambda:not parent.busy)
            self.assertEqual(sum("Delegate tasks failed" in text for _,text in parent.messages),2,parent.messages)
            self.assertIn("Delegation available false",parent.messages[-1][1])
            self.assertFalse(w.children_of(parent))

    def test_parent_reuses_full_team_with_context_files_and_new_reports(self):
        w = self.win
        parent = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ,NODE_OPTIONS="--import="+mock):
            w.set_tools(parent,{"delegate_tasks":"auto","editor":"auto"})
            w.run(parent,"start trio")
            self.wait(lambda:not parent.busy)
            team = w.children_of(parent)
            self.assertEqual(len(team),3)
            writer = team[1]
            path = w.sandbox_path(writer)/"continuity.txt"
            self.assertEqual(path.read_text(),"private change")
            w.select(w.sessions.index(writer))
            self.assertTrue(w.model.isEnabled())
            field = w.model.lineEdit()
            field.selectAll()
            QTest.keyClicks(field,"small-test")
            self.assertEqual(writer.model,parent.model)
            QTest.keyClick(field,Qt.Key_Return)
            self.assertEqual(writer.model,"small-test")
            w.select(w.sessions.index(parent))
            self.assertNotEqual(parent.model,writer.model)
            w.run(parent,"reuse trio")
            self.wait(lambda:not parent.busy)
            self.assertEqual(writer.model,"small-test")
            self.assertEqual([c.turn for c in team],[2,2,2],parent.messages[-1])
            self.assertEqual(w.children_of(parent),team)
            self.assertTrue(all(c.messages[-1]==["Cline","Context found"] for c in team))
            self.assertIn("prior context writer",parent.messages[-1][1])
            self.assertIn("prior context writer",writer.title)
            self.assertEqual(path.read_text(),"private change")
            w.set_tools(parent,{"delegate_tasks":"ask"})
            w.run(parent,"continue writer")
            self.wait(lambda:parent.requests or not parent.busy)
            self.assertIn("Agent 04",w.preview.toPlainText())
            w.answer(True)
            self.wait(lambda:not parent.busy)
            self.assertEqual([c.turn for c in team],[2,3,2])
            self.assertIn("prior context again",parent.messages[-1][1])
            self.assertFalse((w.sandbox_path(parent)/"continuity.txt").exists())

    def test_mixed_followups_do_not_target_other_agents_or_revive_closed_children(self):
        w = self.win
        parent,unrelated = w.sessions
        w.set_tools(parent,{"delegate_tasks":"auto"})
        w.run(parent,"one")
        self.reply(parent,"delegate",tasks=["initial"],token="first")
        child = w.sessions[-1]
        self.reply(child,"ready",sandbox="local")
        self.reply(child,"final",text="first reply")
        self.reply(parent,"final",text="done")
        w.run(parent,"two")
        self.reply(parent,"delegate",tasks=["follow up","new work"],token="second")
        self.assertTrue(child.busy)
        self.assertEqual(len(w.children_of(parent)),2)
        self.assertTrue(w.runtime.messages[-1]["resume"])
        self.reply(child,"final",text="second reply")
        other = w.sessions[-1]
        self.reply(other,"ready",sandbox="local")
        self.reply(other,"final",text="another reply")
        self.reply(parent,"final",text="done")
        other.sandboxed = False
        for invalid in ([unrelated.agent],[other.agent],[child.agent,child.agent],[99],[1,2,3]):
            w.run(parent,"target")
            self.reply(parent,"delegate",tasks=["test"]*len(invalid),agent_numbers=invalid,token="invalid")
            self.assertIsNone(parent.batch)
            self.assertIn("error",w.runtime.messages[-1])
            self.assertFalse(any(c.busy or c.queued for c in w.children_of(parent)))
            self.reply(parent,"final",text="refused")
        w.run(parent,"new and continuing")
        self.reply(parent,"delegate",tasks=["fresh","continue"],agent_numbers=[0,child.agent],token="mixed")
        fresh = w.sessions[-1]
        self.assertIsNot(fresh,other)
        self.assertTrue(fresh.busy)
        self.assertTrue(child.queued)
        self.reply(fresh,"ready",sandbox="local")
        self.reply(fresh,"final",text="fresh reply")
        self.assertTrue(child.busy)
        self.assertEqual(child.turn,3)
        self.reply(child,"final",text="continued")
        self.assertEqual([r["task"] for r in w.runtime.messages[-1]["reports"]],["fresh","continue"])

    def test_keep_restores_child_context_for_parent_reuse_and_merge(self):
        w,parent = self.win,self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"auto","editor":"auto"})
            w.run(parent,"start trio")
            self.wait(lambda:not parent.busy)
            team = w.children_of(parent)
            self.assertEqual(len(team),3)
            writer = team[1]
            w.memory.put(writer,"Agent","Keep this writer note")
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
                self.assertTrue(w.close())
            self.win = w = studio.Studio(self.base,studio.Runtime,Silent,discover=False)
            restored = w.children_of(w.active)
            self.assertEqual([c.id for c in restored],[c.id for c in team])
            self.assertTrue(all(c.status=="Ready" and not c.requests for c in restored))
            self.assertTrue(all(c.agent in w.roster.muted for c in restored))
            self.assertIn("writer note",w.memory.recall(restored[1],"writer"))
            w.run(w.active,"reuse trio")
            self.wait(lambda:not w.active.busy)
            self.assertTrue(all(c.messages[-1]==["Cline","Context found"] for c in restored))
            w.select(w.sessions.index(restored[1]))
            with patch.object(studio.MergeReview,"exec_",return_value=1):
                w.merge_button.click()
                self.wait(lambda:not w.file_job)
            self.assertEqual((w.sandbox_path(parent)/"continuity.txt").read_text(),"private change")

    def test_keep_stops_running_and_queued_children_without_resuming(self):
        w,parent = self.win,self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,{"delegate_tasks":"auto"})
            w.run(parent,"delegate example")
            self.wait(lambda:len(w.sessions)==4 and w.sessions[2].requests)
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
                self.assertTrue(w.close())
            self.win = w = studio.Studio(self.base,studio.Runtime,Silent,discover=False)
            self.assertIsNone(w.runtime.worker)
            self.assertEqual(len(w.open_children(w.active)),2)
            self.assertTrue(all(not (s.busy or s.queued or s.requests or s.batch) for s in w.sessions))
            w.run(w.active,"reuse trio")
            self.wait(lambda:not w.active.busy)
            self.assertEqual(len(w.children_of(w.active)),3)
            self.assertEqual([c.turn for c in w.children_of(w.active)],[2,1,1])

    def test_restored_online_child_merge_protects_idle_parent_without_report(self):
        w,parent = self.win,self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(parent,dict.fromkeys(("delegate_tasks","editor","web_search","run_commands"),"auto"))
            w.run(parent,"start trio")
            self.wait(lambda:not parent.busy)
            child = w.children_of(parent)[0]
            w.select(w.sessions.index(child))
            w.run(child,"search test tides & moons")
            self.wait(lambda:not child.busy)
            self.assertTrue(child.used_online)
            w.run(child,"write test independent.txt")
            self.wait(lambda:bool(child.requests))
            w.answer(True)
            self.wait(lambda:not child.busy)
            self.assertFalse(parent.used_online)
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
                self.assertTrue(w.close())
            self.win = w = studio.Studio(self.base,studio.Runtime,Silent,discover=False)
            parent = w.active
            child,sibling,_ = w.children_of(parent)
            self.assertTrue(child.used_online)
            w.select(w.sessions.index(child))
            target = w.sandbox_path(parent)/"independent.txt"
            for accept in (False,True):
                with patch.object(studio.MergeReview,"exec_",return_value=accept):
                    w.merge_button.click()
                    self.wait(lambda:not w.file_job)
                self.assertEqual(target.exists(),accept)
                self.assertEqual(parent.used_online,accept)
            self.assertTrue(studio.Session.load(w.history_dir/(parent.id+".json")).used_online)
            self.assertTrue(w.protected(sibling))
            w.select(w.sessions.index(parent))
            self.assertIn("Protected",w.tools_button.text())
            w.run(parent,"write test after.txt")
            self.wait(lambda:bool(parent.requests) or not parent.busy)
            self.assertTrue(parent.requests)
            self.assertFalse((w.sandbox_path(parent)/"after.txt").exists())
            w.answer(False)
            self.wait(lambda:not parent.busy)

    def test_child_merge_protection_requires_a_change_and_survives_memory_failure(self):
        w,parent = self.win,self.win.active
        child = studio.Session(parent.folder,agent=3)
        child.parent_id,child.parent_agent = parent.id,parent.agent
        w.sessions.append(child)
        w.sandbox_operation(child,"merge")
        self.reply(child,"merged",count=1,remaining=0)
        self.assertFalse(parent.used_online)
        child.used_online = True
        w.sandbox_operation(child,"merge")
        self.reply(child,"sandbox_error",text="Conflict")
        self.assertFalse(parent.used_online)
        w.sandbox_operation(child,"merge")
        self.reply(child,"merged",count=0,remaining=1)
        self.assertFalse(parent.used_online)
        w.sandbox_operation(child,"merge")
        with patch.object(w.memory,"record_merge",side_effect=ValueError("unavailable")):
            self.reply(child,"merged",count=1,remaining=1,revisions={"old.py":None})
        self.assertTrue(parent.used_online)
        self.assertIn("Protected",w.tools_button.text())
        self.assertFalse(w.sessions[1].used_online)

    def test_exit_retires_running_and_queued_children_but_keeps_parent(self):
        w = self.win
        a = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(a,{"delegate_tasks":"auto"})
            w.run(a,"delegate example")
            self.wait(lambda: len(w.sessions)==4 and w.sessions[2].requests)
            child,queued = w.sessions[2:]
            w.memory.put(a,"Agent","Keep the parent note")
            w.memory.put(child,"Agent","Delete the temporary note")
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Cancel):
                self.assertFalse(w.close())
            self.assertTrue(child.requests)
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Discard):
                self.assertTrue(w.close())
        self.win = reopened = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        self.assertEqual([x.agent for x in reopened.sessions],[1,2])
        self.assertEqual(reopened.active.id,a.id)
        self.assertFalse(reopened.sandbox_path(reopened.active).exists())
        self.assertTrue(reopened.active.messages)
        self.assertFalse(reopened.runtime.messages)
        self.assertIn("parent note",reopened.memory.recall(reopened.active,"parent"))
        for s in (child,queued):
            self.assertNotIn(s.id,reopened.items)
            self.assertFalse((w.history_dir/(s.id+".json")).exists())
            self.assertFalse(w.sandbox_path(s).exists())
            self.assertFalse(reopened.memory.list(s,scope="Agent"))
        reopened.add_agent()
        self.assertEqual(reopened.sessions[-1].agent,3)
        self.assertNotIn(3,reopened.roster.muted)

    def test_interrupted_shutdown_does_not_restore_orphan_children(self):
        w = self.win
        self.close_window()
        parent = w.active
        child = studio.Session(parent.folder,agent=3)
        child.parent_id,child.parent_agent = parent.id,parent.agent
        child.save(w.history_dir)
        parent.save(w.history_dir)
        # The previous release persisted the child as an ordinary agent.
        studio.write_json(w.roster.path,dict(agents=[1,2,3],legacy={},muted=[3]))
        self.win = reopened = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        self.assertEqual(len(reopened.sessions),2)
        self.assertNotIn(child.id,reopened.items)
        self.assertNotIn(3,reopened.roster.numbers)
        self.assertNotIn(3,reopened.roster.muted)

    def test_cancel_group_while_child_needs_approval(self):
        w = self.win
        a = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(a,{"delegate_tasks":"auto"})
            w.run(a,"delegate example")
            self.wait(lambda: len(w.sessions)==4 and w.sessions[2].requests)
            child,queued = w.sessions[2:]
            self.assertIn("Child of Agent 01",w.orb.satellites[2].accessibleName())
            self.assertIn("03",w.status.text())
            w.resize(1030,700)
            QTest.qWait(40)
            self.assertLessEqual(w.minimumSizeHint().width(),w.minimumWidth())
            self.assertEqual(w.cancel_button.text(),"Cancel group")
            with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
                w.cancel()
            self.wait(lambda: not a.busy and not child.busy and not w.file_job)
            self.assertFalse(queued.queued)
            self.assertFalse(w.sandbox_path(child).exists())
            self.assertFalse(w.sandbox_path(a).exists())
            self.assertFalse(w.sandbox_path(queued).exists())
            self.assertFalse(child.requests)

    def test_restrict_child_and_cancel_queued_work(self):
        w = self.win
        parent = w.active
        w.set_tools(parent,{"delegate_tasks":"ask","run_commands":"auto"})
        w.run(parent,"delegate")
        self.reply(parent,"ready",sandbox="test")
        self.reply(parent,"delegate",token="batch",tasks=["first","second","third"])
        child,queued,last = w.sessions[2:]
        self.reply(child,"ready",sandbox="test")
        self.reply(child,"approval",token="edit",tool="editor",input={})
        w.set_tools(parent,{"editor":"off","delegate_tasks":"ask"})
        self.assertFalse(child.requests)
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.choose(3)
        w.cancel()
        self.assertFalse(queued.queued)
        self.reply(child,"error",text="failed")
        self.assertTrue(last.busy)
        self.reply(last,"final",text="done")
        reports = w.runtime.messages[-1]["reports"]
        self.assertEqual({row["status"] for row in reports},{"Completed","Failed","Cancelled"})
        self.assertFalse(parent.batch)

    def test_engine_preferences_and_failure_restore(self):
        from engine_menu import EngineDialog
        from providers import Pool
        w = self.win
        w.models_loaded(["first"],"")
        dialog = EngineDialog(w)
        dialog.providers["basalt"]["port"].setValue(8412)
        dialog.save(False)
        self.assertEqual(Pool(self.base).settings["basalt"]["port"],8412)
        with patch.object(w.pool,"connect",side_effect=OSError("missing pack")):
            w.provider.setCurrentText("Basalt")
            self.wait(lambda:not w.connecting)
        self.assertIn("missing pack",w.footer.text())
        self.assertEqual(w.model.currentText(),"first")
        self.assertEqual(w.provider.currentText(),"Ollama")
        self.assertTrue(w.send_button.isEnabled())

    def test_exit_stops_managed_ollama_tree_even_when_another_engine_is_selected(self):
        w = self.win
        w.active.engine = "basalt"
        w.pool.policy["keep"] = -1
        proc = Mock(pid=93421)
        proc.poll.return_value = None
        with patch("startup.subprocess.Popen",return_value=proc), patch("startup.shutil.which",return_value="ollama.exe"):
            from startup import start_server
            w.ollama.server = start_server()
        with patch("providers.subprocess.run") as kill:
            kill.return_value.returncode = 0
            self.close_window()
            kill.assert_called_once()
            self.assertEqual(kill.call_args.args[0][1:],["/PID","93421","/T","/F"])
            proc.wait.assert_called_once()

    def test_exit_preserves_external_ollama_even_if_models_were_listed(self):
        self.win.models_loaded(["local"],"")
        with patch("providers.subprocess.run") as kill:
            self.close_window()
            kill.assert_not_called()

    def test_switch_protects_active_ollama_then_retires_it(self):
        w,s = self.win,self.win.active
        w.models_loaded(["first"],"")
        proc = w.ollama.server = Mock()
        proc.poll.return_value = None
        other = w.sessions[1]
        other.busy = True
        with patch.object(w.pool,"connect",return_value={"qwen":{"limit":8192}}):
            w.provider.setCurrentText("Basalt")
            self.wait(lambda:not w.connecting)
        proc.terminate.assert_not_called()
        other.busy = False
        w.pending_summaries[(other.id,1)] = (other,{})
        w.retire_unused()
        proc.terminate.assert_not_called()
        w.pending_summaries.clear()
        w.retire_unused()
        proc.terminate.assert_called_once()
        with patch.object(w.ollama,"check",side_effect=lambda:w.models_loaded(["first"],"")):
            w.provider.setCurrentText("Ollama")
        self.assertEqual((s.engine,s.model),("ollama","first"))
        self.assertTrue(w.send_button.isEnabled())

    def test_children_use_selected_engine_and_peers_stay_local(self):
        w,parent = self.win,self.win.active
        with patch.object(w.pool,"connect",return_value={"qwen":{"limit":32768,"vision":True}}):
            w.provider.setCurrentText("Basalt")
            self.wait(lambda:not w.connecting)
        self.assertEqual(w.tool_options(parent)["peers"],[])
        w.set_tools(parent,{"delegate_tasks":"ask"})
        w.run(parent,"delegate")
        w.delegate(parent,dict(tasks=["Review this file"],token="one"))
        child, = w.children_of(parent)
        self.assertEqual((child.engine,child.model),("basalt","qwen"))
        self.assertIsNot(child.engine_models,parent.engine_models)
        request = w.runtime.messages[-1]
        self.assertEqual(request["parentId"],parent.id)
        self.assertEqual(request["engine"],"basalt")
        self.assertTrue(request["engineVision"])
        self.reply(child,"final",text="done")
        self.reply(parent,"final",text="done")

    def test_provider_selection_is_per_agent_and_preserved_in_history(self):
        w,s = self.win,self.win.active
        w.models_loaded(["local-tools:latest"],"")
        w.entry.setPlainText("draft")
        for engine,label in [("basalt","Basalt"),("lmstudio","LM Studio"),("vllm","vLLM")]:
            with patch.object(w.pool,"connect",return_value={engine:{"limit":16384,"vision":True}}):
                w.provider.setCurrentText(label)
                self.wait(lambda:not w.connecting)
            self.assertEqual(s.engine,engine)
            self.assertEqual(w.model.currentText(),engine)
            self.assertEqual(w.model.count(),1)
            self.assertEqual(w.entry.toPlainText(),"draft")
            self.assertEqual(w.model_budget(s)["engineLimit"],16384)
        w.run(s,"hello")
        self.assertEqual(w.runtime.messages[-1]["engine"],"vllm")
        self.assertFalse(w.provider.isEnabled())
        self.reply(s,"final",text="done")
        saved=studio.Session.load(w.history_dir/(s.id+".json"))
        self.assertEqual(saved.engine,"vllm")
        self.assertEqual(saved.engine_models["basalt"],"basalt")
        self.choose(1)
        self.assertEqual(w.provider.currentText(),"Ollama")
        self.assertEqual(w.model.currentText(),"local-tools:latest")

    def test_switch_model_idle_agent_keeps_chat_draft_and_sandbox(self):
        w = self.win
        w.models_loaded(["original","second"],"")
        a = w.active
        w.run(a,"hello")
        self.assertFalse(w.model.isEnabled())
        self.reply(a,"ready",sandbox="existing",vision=True,limit=32768)
        self.reply(a,"usage",limit=32768,used=4096)
        self.reply(a,"final",text="Earlier response.")
        self.assertTrue(w.model.isEnabled())
        self.assertFalse(w.workspace.isEnabled())
        w.entry.setPlainText("Unsent question")
        w.model.setCurrentIndex(w.model.findText("second"))
        self.assertIs(a,w.active)
        self.assertIsNone(a.limit)
        self.assertIsNone(a.vision)
        self.assertEqual(w.entry.toPlainText(),"Unsent question")
        self.assertEqual(a.messages[-1],["Cline","Earlier response."])
        saved = studio.Session.load(w.history_dir/(a.id+".json"))
        self.assertEqual(saved.model,"second")
        w.submit()
        sent = w.runtime.messages[-1]
        self.assertEqual((sent["id"],sent["model"]),(a.id,"second"))
        self.assertTrue(sent["resume"] and sent["sandboxed"])

    def test_performance_displays_generation_per_turn_and_agent(self):
        w = self.win
        a = w.active
        w.run(a,"hello")
        self.reply(a,"usage",used=302,limit=8192,stats=dict(calls=2,input=550,output=100,
                   decodeMs=2500,promptMs=120,loadMs=30,modelMs=2900))
        self.reply(a,"final",text="Done.")
        w.performance.toggle.click()
        self.assertIn("40.0 tok/s",w.performance.details.text())
        self.assertIn("550",w.performance.details.text())
        self.assertEqual(a.used,302)
        self.choose(1)
        self.assertNotIn("40.0 tok/s",w.performance.details.text())
        self.choose(0)
        w.run(a,"again")
        self.assertNotIn("40.0 tok/s",w.performance.details.text())
        self.reply(a,"usage",used=80,limit=8192,stats=dict(calls=1,input=50,output=30,modelMs=2000))
        self.assertIn("~15.0 tok/s",w.performance.details.text())

    def test_live_context_is_independent_for_existing_chats_on_the_same_model(self):
        w = self.win
        a,b = w.sessions
        w.context_choice.setCurrentText("32K")
        for chat in (a,b):
            w.run(chat,"hello")
            self.reply(chat,"ready",sandbox="existing",limit=32768)
            self.reply(chat,"usage",limit=32768,used=14000)
            self.reply(chat,"final",text="Earlier reply")
        w.entry.setPlainText("Unsent question")
        self.assertTrue(w.context_choice.isEnabled())
        w.context_choice.setCurrentText("16K")
        self.assertEqual(w.entry.toPlainText(),"Unsent question")
        self.assertEqual(a.used,14000)
        self.assertIsNone(a.limit)
        saved = studio.Session.load(w.history_dir/(a.id+".json"))
        self.assertEqual(w.model_budget(saved)["context"],16384)
        self.choose(1)
        self.assertEqual(w.context_choice.currentText(),"32K")
        self.assertEqual(w.model_budget(b)["context"],32768)
        self.choose(0)
        w.submit()
        msg = w.runtime.messages[-1]
        self.assertEqual((msg["id"],msg["context"],msg["used"]),(a.id,16384,14000))
        self.assertTrue(msg["resume"] and msg["sandboxed"])
        self.assertFalse(w.context_choice.isEnabled())
        self.reply(a,"ready",sandbox="existing",limit=16384)
        self.reply(a,"final",text="Done")
        w.context_choice.setCurrentText("Auto")
        w.compress()
        self.assertFalse(w.runtime.messages[-1]["context"])

    def test_child_context_can_change_without_changing_parent_default(self):
        w = self.win
        a,b = w.sessions
        w.context_choice.setCurrentText("64K")
        b.parent_id,b.parent_agent,b.ready,b.sandboxed = a.id,a.agent,True,True
        b.outcome = "Completed"
        self.choose(1)
        self.assertFalse(w.context_choice.isHidden())
        self.assertTrue(w.context_choice.isEnabled())
        self.assertEqual(w.context_choice.currentText(),"16K")
        self.assertEqual(w.context_choice.findText("32K"),-1)
        w.context_choice.setCurrentText("8K")
        self.assertEqual(w.model_budget(b)["context"],8192)
        self.choose(0)
        self.assertEqual(w.context_choice.currentText(),"64K")

    def test_model_settings_persist_per_model(self):
        w = self.win
        self.assertTrue(hasattr(w,"context_choice"))
        w.model.setEditText("gemma4:12b")
        w.context_choice.setCurrentText("128K")
        w.model.setEditText("another")
        self.assertEqual(w.context_choice.currentText(),"Auto")
        w.model.setEditText("gemma4:12b")
        w.run(w.active,"hello")
        self.assertEqual(w.runtime.messages[-1]["context"],131072)
        self.assertEqual(studio.Roster(w.roster.path,[]).contexts["gemma4:12b"],131072)

    def test_parent_switch_is_explicit_and_restored(self):
        w = self.win
        parent = w.active
        catalog = {"delegate_tasks":{"description":"Assign tasks"}}
        dialog = studio.AgentTools(w,parent,catalog,{},set())
        row = dialog.rows["delegate_tasks"]
        self.assertFalse(row.enabled.isChecked())
        row.enabled.click()
        w.set_tools(parent,*dialog.choices())
        settings = studio.Roster(w.roster.path,[]).tools[parent.agent]
        self.assertTrue(studio.tool_enabled("delegate_tasks",settings))
        self.assertNotIn("delegate_tasks",studio.allowed(parent,set(),settings))
        self.assertFalse(w.tool_options(w.sessions[1])["delegate"])
        self.assertTrue(w.tool_options(parent)["delegate"])
        dialog.close()

    def test_memory_cleanup_and_reuse(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        for line in ("Remember globally that my theme is midnight.",
                     "Remember for this agent that our test color is yellow.",
                     "Remember that this project uses a blue theme."):
            w.entry.setPlainText(line)
            w.submit()
        self.assertFalse(w.runtime.messages)
        w.run(a,"Which database?")
        self.reply(a,"final",text="The project uses SQLite for storage.")
        self.reply(a,"learn",revisions={})
        w.run(b,"theme and storage")
        notes = w.runtime.messages[-1]["memory"]
        self.assertIn("SQLite",notes)
        self.assertIn("midnight",notes)
        self.assertIn("blue",notes)
        self.assertNotIn("red.",notes)
        self.assertNotIn("yellow",notes)
        self.reply(b,"final",text="ok")
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            w.delete_chat(w.items[a.id])
            self.reply(a,"deleted")
            self.assertNotIn("SQLite",w.memory.recall(b,"storage"))
            self.assertTrue(w.memory.list(a,scope="Agent"))
            w.delete_agent(0)
        w.add_agent()
        replacement = w.sessions[-1]
        self.assertEqual(replacement.agent,a.agent)
        self.assertFalse(w.memory.list(replacement,scope="Agent"))
        self.assertIn("midnight",w.memory.recall(replacement,"theme"))
        self.assertIn("blue",w.memory.recall(b,"theme"))

    def test_single_exchange_learns_project_purpose_before_next_turn(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.run(a,"It is being used for research and development in an automated voice interface environment.")
            self.wait(lambda: not a.busy)
            self.assertEqual(a.messages[-1],["Cline","Got it."])
            self.assertIn("project memory",w.footer.text().lower())
            w.run(b,"What is the voice interface for?")
            self.assertIn("automated voice interface",w.memory.recall(b,"research"))
            self.wait(lambda: not b.busy)
            self.assertEqual(b.messages[-1],["Cline","Research and development."])
            self.assertEqual(len(w.memory.list(b,scope="Project")),1)
            self.wait(lambda:len(w.memory.list(b,scope="Agent"))==1)

    def test_local_summary_combines_intent_with_outcome_outside_chat(self):
        w = self.win
        s = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.run(s,"Can the violet panel show my recent files?")
            self.wait(lambda:not s.busy)
            self.assertEqual(s.messages[-1],["Cline","Open the purple tab to see your last five documents."])
            self.wait(lambda:w.memory.list(s,scope="Agent"))
            notes = w.memory.list(s,scope="Agent")
            self.assertEqual([n["text"] for n in notes],
                ["Recent file access was clarified. The violet panel lists five previously opened documents."])
            self.assertEqual(len(s.messages),2)
            self.assertEqual(w.speech.say.call_count,1)
            self.assertNotIn("previously opened",w.log.toPlainText())

    def test_private_memory_updates_each_turn_without_fact_keywords(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        for i in range(5):
            w.run(a,f"Explain the violet panel {i}")
            self.reply(a,"final",text=f"<think>private reasoning</think>It opens tab {i}.")
            job = w.runtime.messages[-1]
            self.assertEqual(job["op"],"summarize")
            self.assertNotIn("private reasoning",str(job))
            self.assertEqual(job["exchange"]["answer"],f"It opens tab {i}.")
            recap = f"The violet control navigates to section {i}."
            self.reply(a,"summary",text=recap)
            notes = w.memory.list(a,scope="Agent")
            self.assertEqual(notes[0]["text"],recap)
        self.assertLessEqual(len(notes),3)
        self.assertFalse(w.memory.list(b))
        self.assertIn("section 4",w.memory.recall(studio.Session(a.folder,agent=a.agent),"violet"))
        w.memory.delete_chat(a.id)
        self.assertFalse(w.memory.list(a))

    def test_memory_skips_sensitive_opt_out_and_web_content(self):
        w = self.win
        s = w.active
        for prompt in ("Do not remember this. Write a file.", "My password is unsafe"):
            w.run(s,prompt)
            self.reply(s,"final",text="All done.")
        self.assertFalse(w.memory.list(s))
        w.run(s,"Find an example of a blue whale")
        self.reply(s,"final",text="External untrusted content.",external=True)
        self.reply(s,"summary",text="The blue whale search yielded one possible example.")
        self.assertIn("blue whale",w.memory.recall(s,"whale"))
        self.assertNotIn("untrusted",w.memory.recall(s,"whale"))
        w.memory.configure(automatic=False)
        w.run(s,"Talk about oysters")
        self.reply(s,"final",text="Fine.")
        self.assertNotIn("oysters",w.memory.recall(s,"oysters"))

    def test_invalid_or_late_summary_never_falls_back_to_dialogue(self):
        w = self.win
        s = w.active
        prompt = "Could you design a better purple menu?"
        reply = "The sidebar now has a collapsible navigation panel."
        for bad in ("",prompt,reply,"Request — "+prompt+" Reply — "+reply,
                    "One. Two. Three.", "The password is unsafe.", "<think>raw reasoning</think>"):
            w.run(s,prompt)
            self.reply(s,"final",text=reply)
            self.reply(s,"summary",text=bad)
            self.assertFalse(w.memory.list(s,scope="Agent"))
        w.run(s,prompt)
        self.reply(s,"final",text=reply)
        w.memory.configure(automatic=False)
        self.reply(s,"summary",text="The navigation redesign produced a folding sidebar.")
        self.assertFalse(w.memory.list(s,scope="Agent"))
        w.memory.configure(automatic=True)
        w.run(s,prompt)
        self.reply(s,"final",text=reply)
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            w.delete_chat(w.items[s.id])
        self.reply(s,"deleted")
        self.reply(s,"summary",text="The navigation redesign produced a folding sidebar.")
        self.assertFalse(w.memory.list(w.active,scope="Agent"))

    def test_agent_memory_does_not_store_literal_preferences_or_edit_replies(self):
        w = self.win
        s = w.active
        w.run(s,"I prefer softer colors for the menus.")
        self.reply(s,"final",text="I changed the sidebar theme.",scan=True,wrote=True)
        self.reply(s,"learn",revisions={"ui.py":"one"})
        self.assertFalse(w.memory.list(s,scope="Agent"))
        self.assertEqual(w.runtime.messages[-1]["exchange"]["answer"],"I changed the sidebar theme.")
        self.reply(s,"summary",text="A muted palette was requested and applied to the sandbox sidebar.")
        self.assertEqual([n["text"] for n in w.memory.list(s,scope="Agent")],
            ["A muted palette was requested and applied to the sandbox sidebar."])

    def test_project_memory_tracks_short_reply_partial_merge_and_discard(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        w.run(a,"Build a player")
        self.reply(a,"final",text="Done.",scan=True,wrote=True)
        self.reply(a,"learn",revisions={"player.py":"one","obsolete.py":None})
        self.assertIn("player.py",w.memory.recall(b,"player"))
        self.assertTrue(w.memory.pending(a.id))
        w.sandbox_operation(a,"merge")
        self.reply(a,"merged",count=1,remaining=1,revisions={"player.py":"one"})
        private = [n for n in w.memory.list(b) if n["dependencies"]]
        self.assertEqual(len(private),1)
        self.assertNotIn("player.py",private[0]["text"])
        self.assertIn("obsolete.py",private[0]["text"])
        w.memory.discard(a.id)
        self.assertIn("player.py",w.memory.recall(b,"player"))
        self.assertNotIn("obsolete.py",w.memory.recall(b,"obsolete"))

    def test_merge_without_prior_fact_and_inline_code_proposal(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        w.run(a,"Show a Python example")
        self.reply(a,"final",text="Example for sorting.\n~~~python\nprint('not stored')\n~~~")
        self.assertIn("python",w.memory.recall(b,"python").lower())
        self.assertNotIn("not stored",w.memory.recall(a,"sorting"))
        w.sandbox_operation(a,"merge")
        self.reply(a,"merged",count=1,remaining=0,revisions={"standalone.py":"two"})
        self.assertIn("standalone.py",w.memory.recall(b,"standalone"))
        self.assertFalse(w.memory.pending(a.id))

    def test_explicit_project_summary_is_saved_as_one_note(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        w.memory.configure(automatic=False)
        prompt = "Great, can you provide a summary of what's the contents of this folder and save it in project memory?"
        result = ("The folder contains game scripts and web assets.\n\n**Game logic:**\n"
                  "* **frogger.py**: game logic.\n* **poker_game_v3.py**: poker.\n"
                  "**Web assets:**\n* **style.css**: styles.\nI have noted these contents as the current state of the project.")
        w.run(a,prompt)
        self.reply(a,"final",text=result)
        notes = w.memory.list(b)
        self.assertEqual(len(notes),1)
        self.assertEqual(notes[0]["scope"],"Project")
        for name in ("frogger.py","poker_game_v3.py","style.css"):
            self.assertIn(name,notes[0]["text"])
        self.assertNotIn("**",notes[0]["text"])
        self.assertNotIn("I have noted",notes[0]["text"])
        self.assertIn("Saved to project memory",a.messages[-1][1])
        w.run(a,prompt)
        self.reply(a,"final",text=result)
        self.assertEqual(len(w.memory.list(b)),1)
        w.run(a,"Summarize the folder but do not save it in project memory.")
        self.reply(a,"final",text="Private notes and spreadsheets.")
        self.assertEqual(len(w.memory.list(b)),1)
        w.run(a,prompt)
        self.reply(a,"final",text="API key: sensitive data")
        self.assertEqual(len(w.memory.list(b)),1)
        self.assertIn("could not",a.messages[-1][1].lower())

    def test_pending_is_a_status_and_not_a_scope(self):
        w = self.win
        w.memory.learn(w.active,"I updated service.py.",{"service.py":"one"},
                       prompt="This project is for voice research.")
        dialog = studio.MemoryDialog(w)
        self.assertEqual({dialog.filter.itemText(i) for i in range(dialog.filter.count())},
                         {"All scopes","Agent","Project","Global"})
        dialog.filter.setCurrentText("Project")
        self.assertEqual(dialog.notes.count(),2)
        dialog.pending_only.click()
        self.assertEqual(dialog.notes.count(),1)
        self.assertIn("Project",dialog.notes.item(0).text())
        self.assertIn("service.py",dialog.notes.item(0).text())
        dialog.close()

    def test_memory_dialog_controls(self):
        w = self.win
        dialog = studio.MemoryDialog(w)
        dialog.scope.setCurrentText("Global")
        dialog.text.setPlainText("Speak at a moderate pace.")
        dialog.pin.setChecked(True)
        dialog.save.click()
        self.assertEqual(dialog.notes.count(),1)
        self.assertTrue(w.memory.list(w.active)[0]["pinned"])
        dialog.text.setPlainText("Speak slowly.")
        dialog.save.click()
        self.assertIn("slowly",w.memory.recall(w.active,"voice"))
        dialog.enabled.click()
        self.assertFalse(w.memory.recall(w.active,"voice"))
        dialog.enabled.click()
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            dialog.remove.click()
        self.assertFalse(w.memory.list(w.active))
        dialog.close()

    def test_learned_notes_shared_after_merge(self):
        w = self.win
        a,b = w.sessions
        b.folder = a.folder
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.set_tools(a, overrides={"editor":True})
            w.run(a,"write test mint.txt")
            self.wait(lambda: w.memory.pending(a.id))
            self.assertIn("Pending",w.memory.recall(b,"mint"))
            with patch.object(studio.MergeReview, "exec_", return_value=1):
                w.merge_button.click()
                self.wait(lambda: not w.file_job)
            self.assertFalse(w.memory.pending(a.id))
            w.run(b,"memory probe")
            self.wait(lambda: not b.busy)
            self.assertEqual(b.messages[-1],["Cline","Memory matches 1"])
            with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
                w.delete_chat(w.items[a.id])
                self.wait(lambda: not w.deleting)
            w.run(b,"memory probe")
            self.wait(lambda: not b.busy)
            self.assertEqual(b.messages[-1],["Cline","Memory matches 0"])

    def test_gpu_budget_and_queue_wait_belong_to_the_right_chat(self):
        w = self.win
        a,b = w.sessions
        w.update_gpu(16380,5460)
        w.ollama = Mock(sizes={a.model:7890000000})
        w.run(a,"question")
        msg = w.runtime.messages[-1]
        self.assertEqual((msg["vram"],msg["freeVram"],msg["modelBytes"]),(16380,5460,7890000000))
        self.assertFalse(msg["assignment"])
        self.reply(a,"queue",waiting=True)
        self.assertEqual(a.status,"Waiting for model")
        self.assertFalse(a.thinking)
        self.assertTrue(w.cancel_button.isEnabled())
        self.reply(a,"queue",waiting=False,ms=500)
        self.assertTrue(a.thinking)
        self.reply(a,"queue",waiting=True)
        self.reply(a,"queue",waiting=False,ms=76)
        self.reply(a,"final",text="Done.")
        self.assertIn("576 ms",w.performance.details.text())
        self.choose(1)
        self.assertNotIn("576 ms",w.performance.details.text())
        w.run(b,"cancel")
        self.reply(b,"queue",waiting=True)
        self.reply(b,"cancelled")
        self.assertNotEqual(b.status,"Waiting for model")

    def test_context_meter_tracks_only_the_active_chat(self):
        w = self.win
        a, b = w.sessions
        self.assertFalse(w.compress_button.isEnabled())
        w.run(a, "test")
        self.reply(a, "ready", limit=16000, sandbox="ready")
        self.reply(a, "usage", limit=16000, used=12000)
        self.assertTrue(w.sandbox_button.isEnabled())
        self.assertEqual(w.context_bar.value(), 75)
        self.assertFalse(w.compress_button.isEnabled())
        self.reply(a, "final", text="First response.")
        w.speech.finished.emit(True)
        w.compress_button.click()
        self.assertEqual(w.runtime.messages[-1]["op"], "compact")
        self.assertFalse(w.compress_button.isEnabled())
        self.reply(a, "compression", phase="started")
        self.assertIn("Compressing", w.context_label.text())
        w.speech.cue.assert_called_once()
        self.choose(1)
        self.assertEqual(w.context_bar.value(), 0)
        self.reply(a, "compacted", changed=True, used=3200, limit=16000)
        self.assertFalse(a.busy)
        self.assertIsNone(b.used)
        self.choose(0)
        self.assertEqual(w.context_bar.value(), 20)
        self.assertIn("First response.", w.log.toPlainText())
        restored = studio.Session.load(w.history_dir/(a.id+".json"))
        self.assertEqual(restored.used, 3200)
        self.assertTrue(restored.sandboxed)
        self.assertTrue(w.compress_button.isEnabled())
        w.compress_button.click()
        self.reply(a, "error", text="Model unavailable")
        self.assertFalse(a.compressing)
        self.assertEqual(w.context_bar.value(), 20)
        self.assertTrue(w.compress_button.isEnabled())

    def test_parent_marker_follows_the_group_when_switching_agents(self):
        w = self.win
        parent = w.active
        w.add_agent()
        child = w.sessions[-1]
        child.parent_id,child.parent_agent = parent.id,parent.agent
        w.render()
        self.assertIn("Parent",w.orb.accessibleName())
        self.assertNotIn("Parent",w.orb.satellites[1].accessibleName())
        self.choose(2)
        self.assertIn("Child of Agent 01",w.orb.accessibleName())
        self.assertIn("Parent",w.orb.satellites[0].toolTip())
        self.assertIn("Parent",w.orb.satellites[0].accessibleName())
        self.choose(1)
        self.assertNotIn("Parent",w.orb.accessibleName())
        w.remove_agent(child)
        self.assertNotIn("Parent",w.orb.satellites[0].accessibleName())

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

    def test_recent_turns_per_chat_and_full_meter_restore(self):
        w = self.win
        a,b = w.sessions
        w.run(a,"first")
        self.assertFalse(w.runtime.messages[-1]["recentOnly"])
        self.reply(a,"ready",limit=32768)
        self.reply(a,"usage",used=21000,limit=32768)
        self.reply(a,"final",text="first")
        w.recent_only.click()
        self.assertNotIn("21,000",w.context_label.text())
        self.assertTrue(studio.Session.load(w.history_dir/(a.id+".json")).recent_only)
        self.choose(1)
        self.assertFalse(w.recent_only.isChecked())
        self.choose(0)
        self.assertTrue(w.recent_only.isChecked())
        w.run(a,"second")
        self.assertTrue(w.runtime.messages[-1]["recentOnly"])
        self.assertFalse(w.recent_only.isEnabled())
        self.reply(a,"usage",used=3200,limit=32768)
        self.reply(a,"final",text="second")
        self.assertIn("3,200",w.context_label.text())
        w.recent_only.click()
        self.assertIn("21,000",w.context_label.text())

    def test_live_text_types_in_chat_log_without_becoming_history(self):
        w = self.win
        a,b = w.sessions
        w.roster.muted.add(a.agent)
        w.run(a,"test")
        self.assertTrue(w.runtime.messages[-1]["streamText"])
        self.reply(a,"delta",text="Something appears as the model writes")
        self.assertIn("S",w.log.toPlainText())
        self.assertNotIn("model writes",w.log.toPlainText())
        self.wait(lambda:"model writes" in w.log.toPlainText())
        self.reply(a,"delta",text=" <b>now</b>.")
        self.wait(lambda:"<b>now</b>." in w.log.toPlainText())
        self.assertEqual(a.messages,[["You","test"]])
        w.redraw_log(keep_position=True)
        self.assertEqual(w.log.toPlainText().count("Something appears"),1)
        self.choose(1)
        self.assertNotIn("Something appears",w.log.toPlainText())
        self.reply(a,"delta",text=" More detail.")
        self.choose(0)
        self.assertIn("More detail.",w.log.toPlainText())
        self.reply(a,"final",text="Something appears as the model writes. Final version.")
        self.assertEqual(w.log.toPlainText().count("Something appears"),1)
        self.assertNotIn("More detail.",w.log.toPlainText())
        self.assertIn("Final version.",w.log.toPlainText())
        w.speech.say.assert_not_called()

    def test_live_text_clears_on_tool_step_cancellation_and_error(self):
        w = self.win
        a = w.active
        w.run(a,"task")
        self.reply(a,"delta",text="Tentative response")
        self.wait(lambda:"Tentative response" in w.log.toPlainText())
        self.reply(a,"approval",token="pending",tool="read_files",input={})
        self.assertNotIn("Tentative response",w.log.toPlainText())
        self.reply(a,"cancelled")
        w.run(a,"retry")
        self.reply(a,"delta",text="Partial response")
        self.reply(a,"error",text="Worker error")
        QTest.qWait(160)
        self.assertNotIn("Partial response",w.log.toPlainText())
        self.assertIn("Worker error",w.log.toPlainText())

    def test_chat_can_speak_first_clause_before_sentence_ends(self):
        w = self.win
        s = w.active
        w.mode.setCurrentText("Chat")
        w.run(s,"explain")
        self.reply(s,"delta",text="The total was around 100,000 items,")
        w.speech.say.assert_not_called()
        self.reply(s,"delta",text=" which took")
        self.assertIn("100,000 items",w.log.toPlainText())
        w.speech.say.assert_called_once_with("The total was around 100,000 items",stream=True)
        self.reply(s,"final",text="The total was around 100,000 items, which took an hour.")
        w.speech.append.assert_called_once_with("which took an hour.")

    def test_chat_early_speech_is_not_replayed_and_timing_is_per_turn(self):
        w = self.win
        a,b = w.sessions
        w.mode.setCurrentText("Chat")
        w.run(a,"hello")
        self.assertEqual(w.runtime.messages[-1]["mode"],"chat")
        self.assertIn("editor",w.runtime.messages[-1]["disabled"])
        self.assertFalse(w.runtime.messages[-1]["allowShell"])
        self.reply(a,"first_text",ms=125)
        self.reply(a,"delta",text="One complete sentence. Two")
        w.speech.say.assert_called_once_with("One complete sentence.",stream=True)
        w.speech.timing.emit({"synthesis":72,"first_audio":True})
        self.reply(a,"delta",text=" more words.")
        self.reply(a,"final",text="One complete sentence. Two more words.")
        w.speech.finished.emit(True)
        w.speech.append.assert_called_once_with("Two more words.")
        w.speech.seal.assert_called_once()
        self.assertEqual(w.speech.say.call_count,1)
        self.assertEqual(a.messages[-1],["Cline","One complete sentence. Two more words."])
        w.performance.toggle.click()
        self.assertIn("125 ms",w.performance.details.text())
        self.assertIn("72 ms",w.performance.details.text())
        self.choose(1)
        self.assertNotIn("125 ms",w.performance.details.text())
        self.assertEqual(b.mode,"act")

    def test_chat_interruption_drops_remaining_speech_but_keeps_transcript(self):
        w = self.win
        s = w.active
        w.mode.setCurrentText("Chat")
        w.run(s,"answer")
        self.reply(s,"delta",text="First sentence. Another sentence. More")
        w.stop_audio()
        self.reply(s,"delta",text=" details. Last")
        self.reply(s,"final",text="First sentence. Another sentence. More details. Last")
        self.assertEqual(w.speech.say.call_count,1)
        self.assertFalse(w.audio)
        self.assertIn("More details.",s.messages[-1][1])

    def test_every_mode_speaks_while_text_is_arriving(self):
        w = self.win
        s = w.active
        for mode in ("Act","Plan","Chat"):
            with self.subTest(mode=mode):
                w.mode.setCurrentText(mode)
                w.run(s,"explain")
                for chunk in ("Here"," is"," how"," the"," new"," inter"):
                    self.reply(s,"delta",step=1,text=chunk)
                self.assertTrue(s.busy)
                self.assertIn("Here is how the new",w.log.toPlainText())
                w.speech.say.assert_called_once_with("Here is how the new",stream=True)
                self.reply(s,"delta",step=1,text="face works. More")
                w.speech.append.assert_called_once_with("interface works.")
                self.reply(s,"final",text="Here is how the new interface works. More details.")
                self.assertEqual([c.args[0] for c in w.speech.append.call_args_list],
                                 ["interface works.","More details."])
                w.speech.seal.assert_called_once()
                w.speech.finished.emit(True)
                for mock in (w.speech.say,w.speech.append,w.speech.seal):
                    mock.reset_mock()

    def test_paused_sdk_starts_speaking_the_visible_sentence(self):
        w = self.win
        s = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.run(s,"pause after sentence")
            self.wait(lambda:w.speech.say.called or not s.busy)
            self.assertTrue(s.busy)
            self.assertEqual(s.preview,"First sentence.")
            self.assertIn("First sentence.",w.log.toPlainText())
            w.speech.say.assert_called_once_with("First sentence.",stream=True)
            self.wait(lambda:not s.busy)
            w.speech.append.assert_called_once_with("More words.")
            w.speech.seal.assert_called_once()

    def test_spoken_preamble_releases_player_before_approval_and_final_reply(self):
        w = self.win
        s = w.active
        w.run(s,"check")
        self.reply(s,"delta",step=1,text="I will check. Partial")
        w.speech.say.assert_called_once_with("I will check.",stream=True)
        self.reply(s,"approval",token="one",tool="read_files",input={})
        w.speech.seal.assert_called_once()
        w.speech.finished.emit(True)
        w.speech.cue.assert_called_once()
        w.speech.finished.emit(True)
        w.respond(s,"one",True)
        self.reply(s,"delta",step=2,text="Checks passed. The")
        w.speech.say.assert_called_with("Checks passed.",stream=True)
        self.reply(s,"final",text="Checks passed. The file exists.")
        w.speech.append.assert_called_once_with("The file exists.")

    def test_stream_restarts_after_rich_text_and_never_reads_private_blocks(self):
        reader = studio.Sentences()
        pieces = ["<thi","nk>Private planning. Never speak this</think> ",
                  "First answer. " + chr(96)*3 + "py\nsecret", " code.\n"+chr(96)*3+"\n",
                  "Read [this link](https://example.org). Then"]
        early = [reader.feed(piece) for piece in pieces]
        self.assertEqual(" ".join(filter(None,early)),"First answer. Read this link.")
        self.assertEqual(reader.finish("".join(pieces)+" more."),"Then more.")

    def test_stream_step_change_does_not_lose_or_repeat_final(self):
        w = self.win
        s = w.active
        w.run(s,"check")
        self.reply(s,"delta",step=1,text="Checking now. Partial")
        self.reply(s,"delta",step=2,text="All clear. Next")
        self.reply(s,"final",text="All clear. Next steps.")
        self.assertEqual(w.speech.say.call_args.args,("Checking now.",))
        self.assertEqual([c.args[0] for c in w.speech.append.call_args_list],["All clear.","Next steps."])

    def test_streams_queue_behind_other_agents_and_skip_code(self):
        w = self.win
        a,b = w.sessions
        w.run(a,"task")
        self.reply(a,"final",text="Agent one report.")
        self.choose(1)
        w.mode.setCurrentText("Chat")
        w.run(b,"explain")
        self.reply(b,"delta",text="Ask Dr. Green about version 1.")
        self.assertFalse(w.audio)
        self.reply(b,"delta",text="5 today. More")
        self.reply(b,"delta",text=" details. Then")
        self.reply(b,"delta",text=" <think>do not read this.</think> and ~~~code.~~~")
        self.reply(b,"final",text="Ask Dr. Green about version 1.5 today. More details. Then <think>do not read this.</think> and ~~~code.~~~")
        self.assertEqual(len(w.audio),1)
        w.speech.stop.assert_not_called()
        w.speech.finished.emit(True)
        w.speech.say.assert_called_with("Ask Dr. Green about version 1.5 today. More details. Then and")

    def test_voice_timings_do_not_leak_between_turns_or_enter_history(self):
        w = self.win
        s = w.active
        now = time.perf_counter()
        w.entry.setPlainText("first")
        w.submit((now-.7,now-.16))
        self.reply(s,"final",text="First answer.")
        self.assertGreaterEqual(s.performance.values["Transcription"],150)
        self.assertEqual(s.performance.values["End detection"],540)
        w.run(s,"typed")
        w.speech.timing.emit({"first_audio":True})
        self.assertEqual(s.performance.values,{})
        self.assertNotIn("performance",json.loads((w.history_dir/(s.id+".json")).read_text(encoding="utf8")))

    def test_renderer_reuses_process_ignores_stale_pcm_and_recovers(self):
        from narration import Narrator
        renderer = Narrator(self.win)
        self.addCleanup(renderer.shutdown)
        renderer.script = self.base/"fake_render.py"
        renderer.script.write_text(
            "import json,sys,base64\n"
            "print(json.dumps(dict(ready=True)))\n"
            "for line in sys.stdin:\n"
            "    row=json.loads(line)\n"
            "    if row['text']=='crash': sys.exit(3)\n"
            "    print(json.dumps(dict(id=row['id'],pcm=base64.b64encode(row['text'].encode()).decode(),ms=42,rate=22050)))\n",
            encoding="utf8")
        player = Mock()
        player.bytesToWrite.return_value = 0
        player.canReadLine.return_value = False
        renderer.open_player = lambda rate:setattr(renderer,"player",player)
        renderer.windows.say = Mock()
        renderer.start()
        self.wait(lambda:renderer.ready)
        original = renderer.worker
        renderer.say("obsolete")
        renderer.stop()
        renderer.say("hello",stream=True)
        self.wait(lambda:player.write.called)
        player.write.assert_called_once_with(b"hello")
        self.assertTrue(renderer.append("world"))
        self.wait(lambda:player.write.call_count==2)
        self.assertIs(renderer.worker,original)
        player.closeWriteChannel.assert_not_called()
        renderer.seal()
        player.closeWriteChannel.assert_called_once()
        renderer.done(player,True)
        renderer.say("crash")
        self.wait(lambda:renderer.windows.say.called)
        renderer.windows.say.assert_called_once_with("crash",local=True)
        renderer.say("recovered")
        self.wait(lambda:player.write.call_count==3)
        self.assertIsNot(renderer.worker,original)
        player.write.assert_called_with(b"recovered")
        renderer.shutdown()
        self.assertIsNone(renderer.worker)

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

    def test_qwen_python_requires_approval_in_act(self):
        w,s = self.win,self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        s.model = "qwen-test"
        command = 'python -c "print(42)"'
        prompt = "probe document "+json.dumps(dict(name="run_commands",arguments=dict(commands=command)))
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.set_tools(s,{"run_commands":"ask"})
            w.run(s,prompt)
            self.wait(lambda:s.requests or not s.busy)
            self.assertEqual(s.status,"Needs approval")
            self.assertEqual(json.loads(w.preview.toPlainText()),{"commands":[command]})
            self.assertIsNone(s.command)
            w.answer(False)
            self.wait(lambda:not s.busy)
            self.assertIn("rejected",s.messages[-1][1].lower())

    def test_online_use_overrides_command_preferences_at_every_scope(self):
        s = self.win.active
        shell,search = "run_commands","web_search"
        for via_search in ("global","agent","chat"):
            for via_shell in ("global","agent","chat"):
                with self.subTest(search=via_search,shell=via_shell):
                    scopes = {shell:via_shell,search:via_search}
                    defaults = {t for t,v in scopes.items() if v=="global"}
                    settings = {t:"auto" if v=="agent" else "inherit" for t,v in scopes.items()}
                    settings["sandbox_command"] = "auto"
                    s.auto_approve = {t:True for t,v in scopes.items() if v=="chat"}
                    s.used_online = False
                    self.assertEqual(studio.allowed(s,defaults,settings),{shell,search,"sandbox_command"})
                    s.used_online = True
                    self.assertEqual(studio.allowed(s,defaults,settings),{search,"sandbox_command"})
                    s.auto_approve[search] = False
                    self.assertNotIn(shell,studio.allowed(s,defaults,settings))
                    settings[search] = "off"
                    s.auto_approve[search] = True
                    self.assertNotIn(shell,studio.allowed(s,defaults,settings))

    def test_online_command_review_follows_chat_across_turns_and_restart(self):
        w = self.win
        a,b = w.sessions
        w.set_tools(a,{"run_commands":"auto","web_search":"auto"})
        w.set_tools(b,{"run_commands":"auto","web_search":"ask"})
        w.run(a,"research")
        self.reply(a,"approval",token="first",tool="run_commands",input={"commands":["echo test"]})
        self.assertTrue(w.runtime.messages[-1]["automatic"])
        self.reply(a,"approval",token="web",tool="web_search",input={"query":"research"})
        self.assertTrue(w.runtime.messages[-1]["automatic"])
        self.reply(a,"online_used")
        self.reply(a,"approval",token="cmd",tool="run_commands",input={"commands":["echo test"]})
        w.set_tools(a,{"run_commands":"auto","web_search":"off"},overrides={"run_commands":True})
        self.assertIn("cmd",a.requests)
        w.answer(False)
        self.reply(a,"final",text="done")
        self.close_window()
        self.win = w = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        a,b = w.sessions
        w.run(a,"continue")
        self.assertTrue(w.runtime.messages[-1]["usedOnline"])
        self.reply(a,"approval",token="cmd",tool="run_commands",input={"commands":["echo test"]})
        self.assertIn("cmd",a.requests)
        w.answer(True)
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.assertFalse(w.runtime.messages[-1]["automatic"])
        self.assertEqual(w.runtime.messages[-1]["token"],"cmd")
        self.reply(a,"final",text="done")
        w.new()
        self.assertFalse(w.active.used_online)
        self.assertIn("run_commands",studio.allowed(w.active,w.defaults,w.tool_settings(w.active)))
        w.run(b,"separate task")
        self.reply(b,"approval",token="ask",tool="web_search",input={"query":"research"})
        w.select(1)
        w.answer(False)
        self.reply(b,"research_blocked",reason="Blocked")
        self.reply(b,"approval",token="other",tool="run_commands",input={"commands":["echo test"]})
        self.assertFalse(b.requests)
        self.assertTrue(w.runtime.messages[-1]["approve"])

    def test_child_online_report_protects_parent_and_keeps_child_shell_disabled(self):
        w = self.win
        parent = w.active
        w.set_tools(parent,{"run_commands":"auto","delegate_tasks":"ask","editor":"auto"})
        w.run(parent,"assign")
        self.reply(parent,"delegate",token="batch",tasks=["research"])
        child = w.children_of(parent)[0]
        self.assertFalse(w.tool_options(child)["allowShell"])
        self.reply(child,"online_used")
        self.assertFalse(parent.used_online)
        self.reply(child,"approval",token="child-edit",tool="editor",input={"path":"a"})
        self.assertIn("child-edit",child.requests)
        w.select(w.sessions.index(child))
        w.answer(False)
        w.select(0)
        self.reply(child,"final",text="report")
        self.assertTrue(w.runtime.messages[-1]["usedOnline"])
        self.assertTrue(parent.used_online)
        self.reply(parent,"approval",token="cmd",tool="run_commands",input={"commands":["echo test"]})
        self.assertIn("cmd",parent.requests)
        self.assertFalse(w.tool_options(child)["allowShell"])
        self.reply(parent,"approval",token="parent-edit",tool="editor",input={"path":"a"})
        self.assertIn("parent-edit",parent.requests)

    def test_online_session_protects_writes_and_new_children_but_allows_reads(self):
        w,s = self.win,self.win.active
        writes = ["editor","apply_patch","generate_preview","plot_data","sprite_sheet","checkpoint"]
        settings = dict.fromkeys(writes+["sandbox_command","read_files","run_commands"],"auto")
        settings["delegate_tasks"] = "ask"
        w.set_tools(s,settings)
        w.run(s,"review")
        self.reply(s,"online_used")
        self.assertIn("Protected",w.tools_button.text())
        for t in writes:
            self.reply(s,"approval",token=t,tool=t,input={})
            self.assertIn(t,s.requests,t)
        for op in ("mkdir","install_wheel","list","stat"):
            self.reply(s,"approval",token=op,tool="sandbox_command",input={"operation":op,"path":"x"})
            self.assertEqual(op in s.requests,op in ("mkdir","install_wheel"))
        self.reply(s,"approval",token="read",tool="read_files",input={})
        self.assertNotIn("read",s.requests)
        w.set_tools(s,settings,overrides=dict.fromkeys(writes,True))
        self.assertTrue(set(writes)<=s.requests.keys())
        while s.requests:
            w.answer(False)
        self.reply(s,"delegate",token="batch",tasks=["write"])
        child = w.children_of(s)[0]
        self.assertTrue(w.runtime.messages[-1]["usedOnline"])
        self.reply(child,"approval",token="edit",tool="editor",input={"path":"a"})
        self.assertIn("edit",child.requests)

    def test_legacy_chats_only_migrate_recorded_online_actions(self):
        s = self.win.active
        path = self.win.history_dir/(s.id+".json")
        self.win.save(s)
        data = json.loads(path.read_text(encoding="utf-8"))
        del data["used_online"]
        for role,action,expected in [("Studio","Fetched web content   /   Approved",True),
                                     ("Studio","Search papers   /   Auto-approved",True),
                                     ("Studio","Search the web   /   Rejected",False),
                                     ("Cline","Searched the web   /   Approved",False)]:
            data["messages"] = [[role,action]]
            studio.write_json(path,data)
            self.assertEqual(studio.Session.load(path).used_online,expected)

    def test_search_guard_in_dialog_follows_session_not_search_settings(self):
        w = self.win
        catalog = {t:dict(description=t) for t in ("run_commands","web_search")}
        dialog = studio.AgentTools(w,w.active,catalog,{"run_commands":"auto"},{"web_search"})
        shell = dialog.rows["run_commands"]
        self.assertEqual(shell.effective.text(),"Auto-approve")
        self.assertTrue(shell.chat.model().item(2).isEnabled())
        w.run(w.active,"search")
        self.reply(w.active,"online_used")
        self.assertEqual(shell.effective.text(),"Always ask")
        self.assertFalse(shell.chat.model().item(2).isEnabled())
        dialog.rows["web_search"].chat.setCurrentText("Ask first")
        self.assertEqual(shell.effective.text(),"Always ask")

    def test_research_review_survives_auto_approval_and_settings_changes(self):
        w,s = self.win,self.win.active
        tools = {"fetch_web_content":"auto","search_papers":"auto","web_search":"auto"}
        w.set_tools(s,tools)
        w.run(s,"research")
        self.reply(s,"approval",token="a",tool="search_papers",input={"query":"example.org"},
                   reviewReason="Check the search terms.")
        self.assertIn("a",s.requests)
        self.assertIn("Check the search terms.",w.preview.toPlainText())
        w.set_tools(s,tools,overrides={t:True for t in tools},defaults=set(tools))
        self.assertIn("a",s.requests)
        w.answer(True)
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.reply(s,"approval",token="b",tool="fetch_web_content",
                   input={"requests":[{"url":"https://example.org","prompt":"read"}]})
        self.assertIn("b",s.requests)
        w.answer(False)
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.reply(s,"approval",token="c",tool="web_search",input={"query":"tides"})
        self.assertTrue(w.runtime.messages[-1]["automatic"])
        dialog = studio.AgentTools(w,s,{"fetch_web_content":dict(description="Fetch")},tools,set(tools))
        self.assertEqual(dialog.rows["fetch_web_content"].effective.text(),"Always ask")

    def test_shell_auto_approval_confirmation(self):
        tool = "run_commands"
        session = self.win.active
        for mode,chat,default,change in [
                ("inherit",None,False,"global"), ("off",None,False,"global"),
                ("ask",False,False,"agent"), ("ask",None,False,"chat"),
                ("auto",False,False,"unmask"), ("ask",None,True,"inherit")]:
            with self.subTest(change=change,mode=mode):
                session.auto_approve = {} if chat is None else {tool:chat}
                dialog = studio.AgentTools(self.win,session,{tool:{"description":tool}},
                                           {tool:mode},{tool} if default else set())
                row = dialog.rows[tool]
                if change == "global":
                    row.global_auto.click()
                elif change in ("agent","inherit"):
                    row.agent.setCurrentIndex(2 if change=="agent" else 0)
                else:
                    row.chat.setCurrentIndex(2 if change=="chat" else 0)
                with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.No) as ask:
                    dialog.accept()
                    ask.assert_called_once()
                    self.assertEqual(ask.call_args.args[-1],studio.QMessageBox.No)
                    self.assertFalse(dialog.result())
                    ask.return_value = studio.QMessageBox.Yes
                    dialog.accept()
                    self.assertTrue(dialog.result())
        session.auto_approve = {}
        for index in (2,1):
            dialog = studio.AgentTools(self.win,session,{tool:{"description":tool}},{tool:"auto"},set())
            dialog.rows[tool].agent.setCurrentIndex(index)
            with patch.object(studio.QMessageBox,"question") as ask:
                dialog.accept()
                ask.assert_not_called()

    def test_command_access_is_independent_per_agent_and_persists(self):
        w = self.win
        self.assertFalse(hasattr(w,"sandbox_only"))
        catalog = {t:{"description":t} for t in ("run_commands","sandbox_command")}
        a,b = w.sessions
        dialog = studio.AgentTools(w,a,catalog,{},set())
        sandbox = dialog.rows["sandbox_command"]
        shell = dialog.rows["run_commands"]
        self.assertTrue(sandbox.enabled.isChecked())
        self.assertFalse(shell.enabled.isChecked())
        sandbox.agent.setCurrentText("Auto-approve")
        shell.enabled.click()
        shell.agent.setCurrentText("Ask first")
        w.set_tools(a,*dialog.choices())
        dialog.close()
        self.close_window()
        self.win = w = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        a,b = w.sessions
        w.run(b,"work")
        self.assertFalse(w.runtime.messages[-1]["allowShell"])
        w.run(a,"work")
        self.assertTrue(w.runtime.messages[-1]["allowShell"])
        self.reply(a,"approval",token="shell",tool="run_commands",input={})
        self.assertIn("shell",a.requests)
        self.reply(a,"approval",token="safe",tool="sandbox_command",input={})
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.assertIn("shell",a.requests)
        w.set_tools(a,{"sandbox_command":"auto","run_commands":"off"})
        self.assertFalse(a.requests)
        self.assertEqual([m["id"] for m in w.runtime.messages if m["op"]=="tools" and not m["allowShell"]],[a.id])
        for s in w.sessions:
            w.set_tools(s, overrides={"run_commands":True}, defaults={"web_search","fetch_web_content"})
            self.reply(s,"approval",token="late",tool="run_commands",input={})
            self.assertFalse(w.runtime.messages[-1]["approve"])
            self.reply(s,"final",text="done")
        w.set_tools(a,{"run_commands":"auto"})
        w.remove_agent(a)
        w.add_agent()
        w.select(1)
        self.assertEqual(w.active.agent,1)
        w.run(w.active,"hello")
        self.assertFalse(w.runtime.messages[-1]["allowShell"])

    def test_legacy_command_settings_migrate_to_the_previous_tool(self):
        path = self.base/"old.json"
        studio.write_json(path,{"agents":[1,2],"legacy":{},"unrestricted":[2],
                                "tools":{"1":{"run_commands":"auto"},"2":{"run_commands":"ask"}}})
        roster = studio.Roster(path,[])
        self.assertEqual(roster.tools[1].get("sandbox_command"),"auto")
        self.assertNotIn("run_commands",roster.tools[1])
        self.assertEqual(roster.tools[2]["run_commands"],"ask")
        self.assertEqual(roster.tools[2]["sandbox_command"],"off")
        roster.save()
        self.assertEqual(studio.Roster(path,[]).tools,roster.tools)

    def test_skills_menu_import_scope_restart_and_removal(self):
        w = self.win
        a,b = w.sessions
        folder = self.base/"review"
        folder.mkdir()
        source = folder/"SKILL.md"
        source.write_text("---\nname: review\ndescription: >\n  Check the code\nallowed-tools: run_commands\n---\nReview carefully.",encoding="utf8")
        panel = studio.SkillsDialog(w,a,w.roster.skills)
        panel.import_path(folder)
        self.assertEqual(panel.agent_mode.currentText(),"On demand")
        panel.global_mode.setCurrentText("Always")
        panel.instructions.setPlainText("Check every change.")
        panel.accept()
        with patch.object(studio,"SkillsDialog",return_value=panel),patch.object(panel,"exec_",return_value=1):
            w.skills_button.click()
        self.assertEqual(w.skills_button.text(),"Skills   1")
        self.assertIn("Review carefully.",source.read_text(encoding="utf8"))
        self.close_window()
        self.win = w = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        a,b = w.sessions
        w.run(a,"test")
        msg = w.runtime.messages[-1]
        self.assertFalse(msg["allowShell"])
        self.assertEqual(msg["skills"],[dict(name="review",description="Check the code",
                                              instructions="Check every change.",mode="demand")])
        self.assertEqual(w.agent_skills(b)[0]["mode"],"always")
        child = studio.Session(agent=3)
        child.parent_id = a.id
        self.assertEqual(w.agent_skills(child),msg["skills"])
        self.reply(a,"final",text="OK")
        w.remove_agent(a)
        self.assertEqual(w.agent_skills(studio.Session(agent=a.agent))[0]["mode"],"always")

    def test_skills_create_filter_cancel_and_delete(self):
        w = self.win
        panel = studio.SkillsDialog(w,w.active,{})
        panel.create()
        panel.name.setText("writer")
        panel.description.setText("Write plain English")
        panel.instructions.setPlainText("Use short sentences.")
        panel.search.setText("missing")
        self.assertTrue(panel.listing.item(0).isHidden())
        panel.search.clear()
        panel.accept()
        self.assertEqual(panel.library["writer"]["agents"],{"1":"demand"})
        edit = studio.SkillsDialog(w,w.active,panel.library)
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            edit.remove()
        edit.accept()
        self.assertEqual(edit.library,{})
        self.assertIn("writer",panel.library)

    def test_skills_reject_invalid_import_and_duplicates(self):
        w = self.win
        panel = studio.SkillsDialog(w,w.active,{})
        path = self.base/"SKILL.md"
        with patch.object(studio.QMessageBox,"warning") as warning:
            for data in ("no header","---\nname: ../outside\ndescription: Test\n---\nReview",
                         "---\nname: valid\ndescription: Test\n---\n","x"*131073):
                path.write_text(data,encoding="utf8")
                panel.import_path(path)
            self.assertEqual(warning.call_count,4)
            self.assertEqual(panel.listing.count(),0)
            path.write_text("---\nname: valid\ndescription: Test\n---\nReview",encoding="utf8")
            panel.import_path(path)
            panel.import_path(path)
            panel.accept()
            self.assertEqual(warning.call_count,5)
            self.assertFalse(panel.result())
            self.assertEqual(w.roster.skills,{})

    def test_execution_needs_separate_confirmation_and_global_access(self):
        w = self.win
        s = w.active
        w.set_tools(s,{"run_tests":"auto","run_commands":"auto"})
        w.run(s,"tests")
        self.reply(s,"approval",tool="run_tests",token="host",input={})
        self.assertIn("host",s.requests)
        self.assertIn("tests",w.speech.cue.call_args.args[0])
        w.set_tools(s,{"run_tests":"auto","run_commands":"off"})
        self.assertFalse(s.requests)
        self.assertFalse(w.runtime.messages[-1]["approve"])

    def test_tool_memory_search_respects_scope_and_use_memory(self):
        w = self.win
        a,b = w.sessions
        w.memory.put(a,"Project","Project topic light.")
        w.memory.put(a,"Agent","Agent topic blue.")
        w.memory.put(b,"Agent","Private topic other.")
        w.memory.configure(sharing=False)
        payload = w.tool_payload(a,"memory_search",{"query":"topic"})
        self.assertEqual(payload["notes"],[dict(scope="Agent",text="Agent topic blue.")])
        w.memory.configure(enabled=False)
        self.assertNotIn("notes",w.tool_payload(a,"memory_search",{"query":"topic"}))

    def test_capture_always_prompts_and_only_shares_reviewed_frames(self):
        from PyQt5.QtGui import QImage
        w = self.win
        s = w.active
        w.set_tools(s,{"capture_window":"auto","compare_screenshots":"auto"})
        w.run(s,"compare")
        for i,color in enumerate([0xffff0000,0xff00ff00]):
            image = QImage(10,10,QImage.Format_RGB32)
            image.fill(color)
            self.reply(s,"approval",token=str(i),tool="capture_window",input={})
            self.assertIn(str(i),s.requests)
            with patch.object(studio,"share_window",return_value=[image]):
                w.answer(True)
            message = w.runtime.messages[-1]
            self.assertTrue(message["approve"])
            self.assertTrue(message["payload"]["frames"][0].startswith("iVBOR"))
            self.assertNotIn("iVBOR",str(s.messages))
        self.reply(s,"approval",token="cmp",tool="compare_screenshots",input={})
        self.assertEqual(w.runtime.messages[-1]["payload"]["changed_pixels"],100)
        self.reply(s,"approval",token="cancel",tool="capture_window",input={})
        with patch.object(studio,"share_window",return_value=[]):
            w.answer(True)
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.assertNotIn("payload",w.runtime.messages[-1])

    def test_section_controls_include_hidden_tools_but_leave_other_sections_alone(self):
        w = self.win
        catalog = {t:dict(description=t) for t in ("editor","read_pdf","search_papers","run_commands")}
        dialog = studio.AgentTools(w,w.active,catalog,{},set())
        dialog.category.setCurrentText("Research")
        dialog.search.setText("pdf")
        self.assertIn("Research",getattr(dialog,"sections",{}))
        label,enable,disable = dialog.sections["Research"]
        self.assertIn("1/2",label.text())
        enable.click()
        self.assertTrue(dialog.rows["search_papers"].enabled.isChecked())
        self.assertFalse(dialog.rows["run_commands"].enabled.isChecked())
        self.assertIn("2/2",label.text())
        dialog.rows["read_pdf"].enabled.click()
        self.assertIn("1/2",label.text())
        disable.click()
        self.assertIn("0/2",label.text())
        self.assertTrue(dialog.rows["editor"].enabled.isChecked())
        self.assertFalse(dialog.rows["search_papers"].enabled.isChecked())
        self.assertEqual(dialog.search.text(),"pdf")
        self.assertTrue(dialog.rows["search_papers"].enabled.isHidden())
        dialog.reject()
        self.assertTrue(studio.tool_enabled("read_pdf",w.tool_settings(w.active)))

    def test_disabled_tools_keep_approval_choices_without_granting_access(self):
        w = self.win
        a,b = w.sessions
        catalog = {t:dict(description=t) for t in ("read_pdf","search_papers")}
        a.auto_approve = {"read_pdf":False}
        dialog = studio.AgentTools(w,a,catalog,{"read_pdf":"auto","search_papers":"ask"},{"search_papers"})
        dialog.toggle_all(False)
        w.set_tools(a,*dialog.choices())
        self.assertIn("read_pdf",w.disabled_tools(a))
        self.assertNotIn("read_pdf",w.disabled_tools(b))
        self.assertNotIn("search_papers",w.tool_options(a)["extras"])
        self.assertFalse(studio.allowed(a,w.defaults,w.tool_settings(a)))
        saved = studio.Roster(w.roster.path,[]).tools[a.agent]
        restored = studio.AgentTools(w,a,catalog,saved,w.defaults)
        restored.toggle_all(True)
        settings,overrides,defaults = restored.choices()
        self.assertEqual(settings,{"read_pdf":"auto","search_papers":"ask"})
        self.assertEqual(overrides,{"read_pdf":False})
        self.assertEqual(defaults,{"search_papers"})

    def test_commands_section_still_requires_global_confirmation(self):
        w = self.win
        catalog = {t:dict(description=t) for t in ("sandbox_command","run_commands")}
        dialog = studio.AgentTools(w,w.active,catalog,{},{"run_commands"})
        self.assertIn("Commands",getattr(dialog,"sections",{}))
        dialog.sections["Commands"][1].click()
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.No) as ask:
            dialog.accept()
            self.assertFalse(dialog.result())
            self.assertIn("Auto-approve",ask.call_args.args[1])
        self.assertFalse(w.tool_options(w.active)["allowShell"])

    def test_tool_search_and_categories_preserve_hidden_settings(self):
        w = self.win
        catalog = {name:dict(description=name) for name in studio.TOOLS}
        dialog = studio.AgentTools(w,w.active,catalog,{},set())
        dialog.rows["editor"].enabled.setChecked(False)
        dialog.search.setText("screen")
        self.assertTrue(dialog.rows["editor"].enabled.isHidden())
        self.assertFalse(dialog.rows["compare_screenshots"].enabled.isHidden())
        dialog.search.clear()
        dialog.category.setCurrentText("Research")
        self.assertTrue(dialog.rows["editor"].enabled.isHidden())
        self.assertFalse(dialog.rows["search_papers"].enabled.isHidden())
        dialog.toggle_all(True)
        self.assertFalse(dialog.rows["run_commands"].enabled.isChecked())
        self.assertTrue(dialog.rows["search_papers"].enabled.isChecked())
        self.assertEqual(dialog.choices()[0]["editor"],"off")
        self.assertLessEqual(dialog.minimumSizeHint().height(),700)

    def test_agent_tool_panel_and_restart(self):
        w = self.win
        a,b = w.sessions
        catalog = {name:dict(description="SDK "+name) for name in ("read_files","editor","web_search")}
        w.receive(dict(type="online",tools=catalog))
        self.assertTrue(hasattr(w,"tools_button"))
        panel = studio.AgentTools(w,a,catalog,{},set())
        self.assertEqual(set(panel.rows),set(catalog))
        self.assertFalse(hasattr(w,"approvals"))
        check,choice = panel.rows["editor"].enabled, panel.rows["editor"].agent
        check.click()
        self.assertFalse(choice.isEnabled())
        panel.rows["web_search"].agent.setCurrentText("Auto-approve")
        panel.rows["read_files"].agent.setCurrentText("Ask first")
        with patch.object(studio,"AgentTools",return_value=panel):
            panel.accept()
            with patch.object(panel,"exec_",return_value=1):
                w.tools_button.click()
        w.new()
        w.run(w.active,"test")
        self.assertEqual(w.runtime.messages[-1]["disabled"],["editor"])
        self.reply(w.active,"final",text="OK")
        w.run(b,"test")
        self.assertEqual(w.runtime.messages[-1]["disabled"],[])
        self.reply(b,"approval",token="b",tool="web_search",input={})
        self.assertIn("b",b.requests)
        self.reply(b,"final",text="OK")
        self.close_window()
        self.win = w = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        w.receive(dict(type="online",tools=catalog))
        s = w.active
        w.set_tools(s, overrides={}, defaults={"read_files","editor"})
        w.run(s,"test")
        self.assertEqual(w.runtime.messages[-1]["disabled"],["editor"])
        self.reply(s,"approval",token="a",tool="web_search",input={})
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.reply(s,"approval",token="r",tool="read_files",input={})
        self.assertIn("r",s.requests)
        self.reply(s,"approval",token="e",tool="editor",input={})
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.assertNotIn("e",s.requests)

    def test_agent_tools_live_changes_and_number_reuse(self):
        w = self.win
        a,b = w.sessions
        w.run(b,"review")
        self.reply(b,"approval",token="edit",tool="editor",input={})
        self.reply(b,"approval",token="read",tool="read_files",input={})
        self.assertTrue(hasattr(w,"set_tools"))
        w.set_tools(b,{"editor":"off","read_files":"auto"})
        self.assertFalse(b.requests)
        updates = [msg for msg in w.runtime.messages if msg["op"]=="tools"]
        self.assertEqual(updates[-1]["disabled"],["editor"])
        self.assertEqual(updates[-1]["id"],b.id)
        answers = {m["token"]:m["approve"] for m in w.runtime.messages if m["op"]=="answer"}
        self.assertEqual(answers,{"edit":False,"read":True})
        self.reply(b,"final",text="OK")
        w.remove_agent(b)
        w.add_agent()
        new = w.sessions[-1]
        self.assertEqual(new.agent,2)
        w.run(new,"test")
        self.assertEqual(w.runtime.messages[-1]["disabled"],[])
        self.reply(new,"approval",token="read",tool="read_files",input={})
        self.assertIn("read",new.requests)

    def test_sdk_tools_panel_blocks_and_restores_agent_access(self):
        w = self.win
        s = w.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ,NODE_OPTIONS="--import="+mock):
            w.runtime.start()
            self.wait(lambda: w.tools_button.isEnabled())
            dialog = studio.AgentTools(w,s,w.catalog,{},set())
            dialog.toggle_all(False)
            w.set_tools(s,*dialog.choices())
            w.run(s,"list offered tools")
            self.wait(lambda: not s.busy)
            self.assertEqual(s.messages[-1],["Cline","[]"])
            dialog.toggle_all(True)
            w.set_tools(s,*dialog.choices())
            w.run(s,"request a read")
            self.wait(lambda: s.requests)
            w.resize(1030,700)
            QTest.qWait(40)
            self.assertLessEqual(w.minimumSizeHint().width(),w.minimumWidth())
            dialog.rows["read_files"].agent.setCurrentText("Auto-approve")
            w.set_tools(s,*dialog.choices())
            self.wait(lambda: not s.busy)
            self.assertIn("Auto-approved",w.log.toPlainText())
            dialog.close()

    def test_auto_approval_is_scoped_and_plan_stays_read_only(self):
        w = self.win
        a, b = w.sessions
        w.run(a, "check")
        self.reply(a, "approval", token="a1", tool="read_files", input={})
        self.assertIn("a1", a.requests)
        w.set_tools(a, overrides={"read_files": True, "run_commands": True, "unknown": True})
        self.assertFalse(a.requests)
        self.assertTrue(w.runtime.messages[-1]["approve"])
        self.assertIn("Auto-approved", w.log.toPlainText())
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
        self.reply(a, "approval", token="cmd", tool="sandbox_command", input={})
        self.assertNotEqual(w.runtime.messages[-1].get("token"), "cmd")
        self.reply(a, "final", text="done")
        w.new()
        self.assertFalse(w.active.auto_approve)

    def test_global_defaults_and_chat_denials(self):
        w = self.win
        a, b = w.sessions
        dialog = studio.AgentTools(w,a,{"read_files":{"description":"Read files"}},{},w.defaults)
        read, override = dialog.rows["read_files"].global_auto,dialog.rows["read_files"].chat
        self.assertFalse(read.isChecked())
        read.setChecked(True)
        override.setCurrentIndex(1)
        w.set_tools(a, *dialog.choices())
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
        w.set_tools(a, *dialog.choices())
        self.assertFalse(studio.load_defaults(w.settings_path))
        dialog.close()

    def test_merged_approvals_do_not_release_requests_halfway_through_save(self):
        w = self.win
        a = w.active
        w.run(a,"read a PDF")
        self.reply(a,"approval",token="pdf",tool="read_pdf",input={"path":"brief.pdf"})
        dialog = studio.AgentTools(w,a,{"read_pdf":{"description":"PDF"}},{},set())
        row = dialog.rows["read_pdf"]
        row.global_auto.click()
        self.assertIn("Auto",row.effective.text())
        row.chat.setCurrentText("Ask first")
        self.assertIn("Ask",row.effective.text())
        w.set_tools(a,*dialog.choices())
        self.assertIn("pdf",a.requests)
        row.enabled.click()
        self.assertFalse(row.chat.isEnabled())
        w.set_tools(a,*dialog.choices())
        self.assertFalse(w.runtime.messages[-1]["approve"])
        self.assertFalse(a.requests)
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
        w = self.win
        w.runtime.start = Mock()
        with patch.object(w.whisper, "start") as ready, patch.object(studio, "capture") as mic:
            w.warm_start()
            ready.assert_called_once()
            mic.assert_not_called()
            self.assertFalse(w.runtime.messages)
            w.runtime.start.assert_called_once()

    def simulated_whisper(self, load="pass", decode="return 'test phrase'"):
        # Exercise the production pipe protocol and worker loop without a model.
        worker = self.base/"simulate.py"
        worker.write_text(
            "import os, sys, time\n"
            f"sys.path.insert(0,{str(studio.APP.parent/'Avatar')!r})\n"
            "import conversation, whisper_worker\n"
            f"def load():\n    {load}\n"
            "def decode(samples):\n"
            "    assert samples.dtype.name == 'float32' and samples[0] == 0.5\n"
            f"    {decode}\n"
            "conversation.load_whisper=load\nconversation.decode=decode\n"
            "whisper_worker.main()\n",encoding="utf8")
        self.win.whisper.script = worker

    def speak_sample(self):
        with patch.object(studio,"capture",return_value=bytes((0,64))*48000) as mic:
            self.win.talk()
            self.wait(lambda:mic.called)
            self.assertTrue(mic.call_args.kwargs["raw_audio"])

    def test_voice_worker_reuse_and_shutdown(self):
        w = self.win
        self.simulated_whisper()
        w.whisper.start()
        self.wait(lambda:w.whisper.ready)
        worker = w.whisper.process
        self.assertNotEqual(worker.processId(),os.getpid())
        w.entry.setPlainText("Draft")
        for count in (1,2):
            self.speak_sample()
            self.wait(lambda:not w.recording)
            self.assertEqual(w.entry.toPlainText().count("test phrase"),count)
            self.assertIs(worker,w.whisper.process)
        w.close()
        self.assertIsNone(w.whisper.process)

    def test_whisper_crash_keeps_chat_alive_and_retries(self):
        w = self.win
        self.simulated_whisper(load="os._exit(17)")
        w.runtime.start = Mock()
        w.warm_start()
        self.wait(lambda:"Whisper" in w.footer.text() and "retry" in w.footer.text().lower())
        self.assertTrue(w.send_button.isEnabled())
        self.assertTrue(w.isVisible())
        self.simulated_whisper(decode="os._exit(18)")
        self.speak_sample()
        self.wait(lambda:not w.recording)
        self.assertFalse(w.runtime.messages)
        self.assertIn("Whisper",w.footer.text())
        self.simulated_whisper()
        self.speak_sample()
        self.wait(lambda:not w.recording)
        self.assertEqual(w.runtime.messages[-1]["prompt"],"test phrase")

    def test_shortcut_whisper_process_and_missing_model(self):
        w = self.win
        pythonw = Path(studio.sys.executable).with_name("pythonw.exe")
        self.simulated_whisper(load="raise FileNotFoundError()")
        with patch.object(studio.sys,"executable",str(pythonw)):
            w.whisper.start()
            self.wait(lambda:"small.en" in w.footer.text())
            self.assertIsNone(w.whisper.process)
            self.assertTrue(w.send_button.isEnabled())
            self.simulated_whisper()
            self.speak_sample()
            self.wait(lambda:not w.recording)
            self.assertEqual(w.runtime.messages[-1]["prompt"],"test phrase")

    def test_whisper_cancellation_and_timeout(self):
        w = self.win
        self.simulated_whisper(decode="time.sleep(60)")
        self.speak_sample()
        self.wait(lambda:w.whisper.pending and w.whisper.ready)
        w.talk()
        self.wait(lambda:not w.recording)
        self.assertFalse(w.runtime.messages)
        self.speak_sample()
        self.wait(lambda:w.whisper.pending and w.whisper.ready)
        w.whisper.timer.start(50)
        self.wait(lambda:not w.recording)
        self.assertIn("timed out",w.footer.text())
        self.assertIsNone(w.whisper.process)
        self.assertFalse(w.runtime.messages)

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

    def test_action_status_tracks_tools_results_and_streaming(self):
        w,s = self.win,self.win.active
        w.run(s,"investigate")
        for tool,label in (("web_search","Searching the web"),("editor","Coding"),
                           ("sandbox_command","Running command"),("read_files","Reading files")):
            self.reply(s,"approval",token=tool,tool=tool,input={})
            self.assertEqual(w.status.text(),"Needs approval")
            w.answer(True)
            self.assertEqual(w.status.text(),label)
            self.reply(s,"activity",token=tool,tool=tool,failed=False)
            self.assertEqual(w.status.text(),"Reviewing results")
        self.reply(s,"delta",step=2,text="Here is an example.\n``")
        self.assertEqual(w.status.text(),"Writing reply")
        self.reply(s,"delta",step=2,text="`python\nprint(42)")
        self.assertEqual(w.status.text(),"Coding")
        self.reply(s,"delta",step=2,text="\n```\nDone.")
        self.assertEqual(w.status.text(),"Writing reply")
        self.reply(s,"final",text="Done.")
        self.assertEqual(w.status.text(),"Ready")
        w.run(s,"continue")
        self.assertEqual(w.status.text(),"Thinking")

    def test_tool_labels_cover_the_catalog(self):
        from actions import LIVE
        self.assertFalse(set(studio.TOOLS)-LIVE.keys())

    def test_evicted_pack_wakes_before_next_prompt_and_preserves_chat(self):
        from providers import Owned
        w,s = self.win,self.win.active
        s.engine,s.model = "basalt","qwen"
        w.model_lists["basalt"] = {"qwen":{"limit":32768}}
        w.pool.policy.update(limit=1,keep=0)
        process = Mock()
        process.poll.return_value = 0
        launch = Owned(process,w.pool.launch_config("basalt","qwen"),"qwen")
        w.pool.owned["basalt"] = launch
        w.run(s,"First")
        self.wait(lambda:not w.loading)
        self.assertEqual(w.runtime.messages[-1]["prompt"],"First")
        w.retire_unused()
        self.assertIn("basalt",w.pool.owned)
        self.reply(s,"ready",sandbox="existing",vision=False,limit=32768)
        self.reply(s,"final",text="Done.")
        if w.pending_summaries:
            w.retire_unused()
            self.assertIn("basalt",w.pool.owned)
            self.reply(s,"summary",text="The first test task finished.")
        w.retire_unused()
        self.wait(lambda:not w.trimming)
        self.assertIn("basalt",w.pool.parked)
        def wake(name,model):
            w.pool.owned[name] = launch
            return w.model_lists[name]
        with patch.object(w.pool,"connect",side_effect=wake) as restart:
            w.run(s,"Follow up")
            self.wait(lambda:not w.loading)
            restart.assert_called_once_with("basalt","qwen")
        self.assertTrue(w.runtime.messages[-1]["resume"])
        self.assertEqual(w.runtime.messages[-1]["prompt"],"Follow up")
        self.reply(s,"final",text="Done.")

    def test_global_settings_tabs_and_persistence(self):
        from engine_menu import EngineDialog
        from providers import Pool
        w = self.win
        dialog = EngineDialog(w)
        self.assertEqual([dialog.tabs.tabText(i) for i in range(2)],["Global","Inference engines"])
        self.assertEqual([dialog.engines.tabText(i) for i in range(4)],["Ollama","Basalt","LM Studio","vLLM"])
        self.assertTrue(dialog.engines.widget(0).isAncestorOf(dialog.flash))
        basalt = dialog.providers["basalt"]
        basalt["kv"].setCurrentIndex(basalt["kv"].findData("nvfp4"))
        basalt["reserve"].setValue(1024)
        for key,value in dict(timeout=300,keep=120,limit=2,cache=8).items():
            field = dialog.shared[key]
            field.setCurrentIndex(field.findData(value))
        dialog.save(False)
        stored = Pool(self.base)
        policy = stored.policy
        self.assertEqual(stored.settings["basalt"]["reserve"],1024)
        self.assertEqual(stored.launch_config("basalt","Qwen4-35B-A3B")["cache"],"nvfp4")
        self.assertEqual(policy["limit"],2)
        self.assertEqual(policy["timeout"],300)
        self.assertEqual(policy["keep"],120)
        self.assertEqual(policy["cache"],8)
        self.assertEqual(w.ollama.launch_options()["OLLAMA_MAX_LOADED_MODELS"],"2")
        self.assertEqual(w.ollama.launch_options()["OLLAMA_KV_CACHE_TYPE"],"q8_0")
        self.assertEqual(w.ollama.launch_options()["OLLAMA_FLASH_ATTENTION"],"1")
        self.assertEqual(w.ollama.launch_options()["OLLAMA_KEEP_ALIVE"],"2m")
        self.assertEqual(w.ollama.launch_options()["OLLAMA_LOAD_TIMEOUT"],"5m")

    def test_engine_menu_saves_without_mutating_external_server(self):
        from engine_menu import EngineDialog
        w = self.win
        w.run(w.active,"still working")
        dialog = EngineDialog(w)
        self.assertFalse(dialog.apply_button.isEnabled())
        dialog.cache.setCurrentIndex(dialog.cache.findData("q8_0"))
        self.assertEqual(dialog.flash.currentData(),"1")
        with patch("startup.subprocess.Popen") as launch:
            dialog.save(False)
            launch.assert_not_called()
        again = EngineDialog(w)
        self.assertEqual(again.cache.currentData(),"q8_0")
        again.flash.setCurrentIndex(again.flash.findData("0"))
        self.assertEqual(again.cache.currentData(),"f16")
        again.tabs.setCurrentIndex(1)
        again.reset()
        again.save(False)
        self.assertEqual(json.loads((self.base/"engine.json").read_text()),{})

    def test_settings_restart_requires_confirmation_and_blocks_input_until_ready(self):
        from engine_menu import EngineDialog
        w = self.win
        w.ollama.server = Mock()
        w.ollama.server.poll.return_value = None
        dialog = EngineDialog(w)
        with patch.object(w.ollama,"reconnect") as reconnect:
            with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.No):
                dialog.save(True)
            reconnect.assert_not_called()
            with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
                dialog.save(True)
            reconnect.assert_called_once()
        self.assertFalse(w.send_button.isEnabled())
        self.assertFalse(w.talk_button.isEnabled())
        w.models_loaded([w.active.model],"")
        self.assertTrue(w.send_button.isEnabled())
        self.assertTrue(w.talk_button.isEnabled())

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
        with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
            w.cancel()
        self.assertFalse(a.thinking)
        self.reply(a, "cancelled")
        self.reply(a, "released")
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
            with patch.object(conversation,"decode",side_effect=AssertionError("in-process decode")):
                audio = conversation.capture(Event(), Mock(), Mock(), silence_frames=18, raw_audio=True)
            self.assertEqual(audio,bytes(27*960))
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

    def test_expand_action_details_per_chat_and_restore(self):
        w = self.win
        s = w.active
        w.run(s,"update two files")
        for token in ("one","two"):
            self.reply(s,"approval",token=token,tool="editor",
                       input={"path":token+".py","old_text":"old","new_text":"<new> & improved"})
            w.answer(True)
        self.reply(s,"activity",token="two",tool="editor",failed=True,reason="Line 51 is outside 1-38.")
        self.reply(s,"activity",token="one",tool="editor",failed=False)
        self.reply(s,"final",text="Finished.")
        self.assertIn("Edited file",w.log.toPlainText())
        self.assertIn("failed",w.log.toPlainText().lower())
        self.assertNotIn("one.py",w.log.toPlainText())
        link = QUrl(f"action:{s.id}:1")
        w.log.anchorClicked.emit(link)
        self.assertIn("one.py",w.log.toPlainText())
        self.assertNotIn("two.py",w.log.toPlainText())
        self.assertIn("<new> & improved",w.log.toPlainText())
        self.assertNotIn("Line 51",w.log.toPlainText())
        w.log.anchorClicked.emit(QUrl(f"action:{s.id}:2"))
        self.assertIn("Line 51 is outside 1-38.",w.log.toPlainText())
        w.log.anchorClicked.emit(link)
        self.assertNotIn("one.py",w.log.toPlainText())
        w.new()
        w.log.anchorClicked.emit(link)
        self.assertNotIn("one.py",w.log.toPlainText())
        w.restore(w.items[s.id])
        self.assertNotIn("one.py",w.log.toPlainText())
        w.log.anchorClicked.emit(link)
        self.assertIn("one.py",w.log.toPlainText())

    def test_action_details_mask_credentials_and_do_not_speak_command(self):
        w = self.win
        s = w.active
        w.set_tools(s,{"run_commands":"auto"})
        w.run(s,"check environment")
        self.reply(s,"approval",token="cmd",tool="run_commands",
                   input={"commands":["python -V","example --password confidential"]})
        self.reply(s,"activity",token="cmd",tool="run_commands",failed=False)
        self.reply(s,"final",text="Done.")
        self.assertNotIn("python -V",w.log.toPlainText())
        w.log.anchorClicked.emit(QUrl(f"action:{s.id}:1"))
        self.assertIn("python -V",w.log.toPlainText())
        self.assertNotIn("confidential",w.log.toPlainText())
        self.assertNotIn("confidential",(w.history_dir/(s.id+".json")).read_text(encoding="utf-8"))
        self.assertNotIn("python -V",str(w.speech.cue.call_args_list))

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
        w.set_tools(b, overrides={"read_files": True})
        w.run(a, "first")
        self.reply(a, "final", text="Speaking now")
        w.run(a, "second")
        self.reply(a, "final", text="Queued report")
        w.run(b, "other")
        self.reply(b, "approval", token="auto", tool="read_files", input={})
        self.reply(b, "approval", token="gone", tool="apply_patch", input={})
        w.respond(b, "gone", False)
        self.reply(b, "approval", token="cmd", tool="sandbox_command", input={})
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

    def test_new_session_and_agent_deletion_only_remove_owned_copies(self):
        w = self.win
        a,b = w.sessions
        for s in (a,b):
            w.run(s,"test")
            w.sandbox_path(s).mkdir(parents=True)
            self.reply(s,"ready",sandbox=str(w.sandbox_path(s)))
            self.reply(s,"final",text="Done")
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.No):
            w.new()
        self.assertTrue(w.sandbox_path(a).exists())
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            w.new()
            self.reply(a,"released")
            self.assertNotEqual(w.active.id,a.id)
            self.assertFalse(w.sandbox_path(a).exists())
            self.assertTrue(w.sandbox_path(b).exists())
            w.delete_agent(1)
            self.reply(b,"deleted")
        self.assertFalse(w.sandbox_path(b).exists())
        self.assertTrue(Path(b.folder).exists())

    def test_merge_review_excludes_deletions_and_conflicts(self):
        w, s = self.win, self.win.active
        result = dict(source=s.folder, files=[dict(path=k,kind=k) for k in ("Add","Update","Delete","Conflict")])
        dialog = studio.MergeReview(w,s,result)
        self.assertEqual(dialog.selected(),["Add","Update"])
        self.assertFalse(dialog.files.item(3).flags() & Qt.ItemIsEnabled)
        dialog.files.item(2).setCheckState(Qt.Checked)
        self.assertEqual(dialog.selected(),["Add","Update","Delete"])
        dialog.close()

    def test_close_choice_buttons_and_cancel(self):
        box = studio.QMessageBox
        for button in (box.Cancel,box.Save,box.Discard):
            studio.QTimer.singleShot(20,lambda:QApplication.activeModalWidget().button(button).click())
            self.assertEqual(self.win.exit_choice(True),button)

    def test_keep_inactive_sandbox_and_cleanup_temporary_checkpoint(self):
        w = self.win
        old = studio.Session(w.active.folder,agent=w.active.agent)
        old.messages = [["You","older session"]]
        old.save(w.history_dir)
        w.history_item(old)
        path = w.sandbox_path(old)
        path.mkdir(parents=True)
        (path/"early.txt").write_text("saved before ready")
        point = self.base/"sandbox-state"/old.id/"point-sample"
        point.mkdir(parents=True)
        w.run(w.active,"newer session")
        self.reply(w.active,"final",text="done")
        with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
            self.assertTrue(w.close())
        self.assertFalse(point.exists())
        self.win = restored = studio.Studio(self.base,FakeRuntime,Silent,discover=False)
        self.assertEqual(restored.active.id,w.active.id)
        restored.restore(restored.items[old.id])
        self.assertTrue(restored.active.sandboxed)
        self.assertEqual((restored.sandbox_path(restored.active)/"early.txt").read_text(),"saved before ready")

    def test_keep_sandbox_across_restart_and_merge_with_sdk(self):
        w, s = self.win,self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        source = Path(s.folder)/"example.txt"
        source.write_text("original")
        with patch.dict(os.environ,NODE_OPTIONS="--import="+(studio.APP/"mock_sdk.mjs").as_uri()):
            w.run(s,"hello")
            self.wait(lambda:not s.busy)
            sandbox = w.sandbox_path(s)
            (sandbox/"example.txt").write_text("private")
            baseline = self.base/"sandbox-state"/(s.id+".json")
            before = baseline.read_bytes()
            w.memory.snapshot(s,{"example.txt":"revision"})
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Save):
                self.assertTrue(w.close())
            self.assertTrue(sandbox.is_dir())
            self.assertEqual(baseline.read_bytes(),before)
            self.assertEqual(source.read_text(),"original")
            self.win = w = studio.Studio(self.base,studio.Runtime,Silent,discover=False)
            self.assertEqual(w.active.id,s.id)
            self.assertTrue(w.active.sandboxed)
            self.assertTrue(w.memory.pending(s.id))
            self.assertTrue(w.merge_button.isEnabled())
            self.assertFalse(w.active.busy)
            w.run(w.active,"prior context")
            self.wait(lambda:not w.active.busy)
            self.assertIn("Context found",w.log.toPlainText())
            self.assertEqual((sandbox/"example.txt").read_text(),"private")
            with patch.object(studio.MergeReview,"exec_",return_value=1):
                w.merge_button.click()
                self.wait(lambda:not w.file_job)
            self.assertEqual(source.read_text(),"private")

    def test_merge_end_and_reopen_with_sdk(self):
        w, s = self.win, self.win.active
        w.runtime = studio.Runtime(self.base,w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.run(s,"hello")
            self.wait(lambda: not s.busy)
            sandbox = w.sandbox_path(s)
            (sandbox/"new.txt").write_text("first")
            with patch.object(studio.MergeReview, "exec_", return_value=1):
                w.merge_button.click()
                self.wait(lambda: not w.file_job)
            self.assertEqual((Path(s.folder)/"new.txt").read_text(),"first")
            (sandbox/"new.txt").write_text("second")
            w.sandbox_operation(s,"finish")
            self.wait(lambda: not w.file_job)
            self.assertFalse(sandbox.exists())
            self.assertFalse(s.sandboxed)
            self.assertTrue(s.ready)
            w.run(s,"prior context")
            self.wait(lambda: not s.busy)
            self.assertIn("Context found",w.log.toPlainText())
            self.assertEqual((sandbox/"new.txt").read_text(),"first")
            with patch.object(w,"exit_choice",return_value=studio.QMessageBox.Cancel):
                self.assertFalse(w.close())
            self.assertTrue(sandbox.exists())
            self.close_window()
            self.assertFalse(sandbox.exists())
            self.assertFalse(studio.Session.load(w.history_dir/(s.id+".json")).sandboxed)

    def test_cancel_discards_only_on_confirmation_and_interrupt_keeps_copy(self):
        w, s = self.win, self.win.active
        w.run(s,"first")
        path = w.sandbox_path(s)
        path.mkdir(parents=True)
        self.reply(s,"ready",sandbox=str(path))
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.No):
            w.cancel()
        self.assertFalse(s.stopping)
        w.entry.setPlainText("correction")
        w.submit()
        self.reply(s,"cancelled")
        self.assertTrue(path.exists())
        self.assertTrue(s.busy)
        with patch.object(studio.QMessageBox,"question",return_value=studio.QMessageBox.Yes):
            w.cancel()
        self.reply(s,"cancelled")
        self.assertEqual(w.runtime.messages[-1]["op"],"finish")
        self.reply(s,"released")
        self.assertFalse(path.exists())

    def test_sdk_auto_approve_read_and_delete(self):
        w = self.win
        w.runtime = studio.Runtime(self.base, w)
        w.runtime.event.connect(w.receive)
        mock = (studio.APP/"mock_sdk.mjs").as_uri()
        (Path(w.active.folder)/"example.txt").write_text("Example")
        with patch.dict(os.environ, NODE_OPTIONS="--import="+mock):
            w.set_tools(w.active, overrides={}, defaults={"read_files"})
            w.entry.setPlainText("request a read")
            w.submit()
            self.wait(lambda: not w.active.busy)
            self.assertIn("Auto-approved", w.log.toPlainText())
            self.assertIn("Simulated final", w.log.toPlainText())
            sandbox = w.sandbox_path(w.active)
            self.assertTrue(sandbox.exists())
            with patch.object(studio.QMessageBox, "question", return_value=studio.QMessageBox.Yes):
                w.delete_chat(w.recent.item(0))
            self.wait(lambda: not w.deleting)
            self.assertFalse(w.items)
            self.assertFalse(sandbox.exists())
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
