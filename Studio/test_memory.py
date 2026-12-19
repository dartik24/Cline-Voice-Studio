"""Scope, retention and storage tests with no model or microphone."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from engine import Session
from memory import Memory, PACK_INTERVAL, PACK_WRITES, SCOPES


class Notes(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.a = Session(str(self.root/"project"),agent=1)
        self.b = Session(self.a.folder,agent=2)
        self.other = Session(str(self.root/"other"),agent=3)
        self.store = Memory(self.root)
        self.addCleanup(self.store.close)

    def test_scopes_survive_restart_and_clean_up(self):
        db = self.store
        self.assertEqual(set(SCOPES),{"Global","Project","Agent"})
        for scope in SCOPES:
            db.put(self.a, scope, "Test "+scope)
        db.learn(self.a, "The project uses SQLite for storage.", {})
        db.close()
        db = Memory(self.root)
        self.addCleanup(db.close)
        self.assertEqual(len(db.list(self.a)),4)
        self.assertEqual(len(db.list(self.b)),3)
        self.assertEqual(len(db.list(self.other)),1)
        self.assertIn("SQLite",db.recall(self.b,"what storage"))
        self.assertNotIn("SQLite",db.recall(self.other,"what storage"))
        db.delete_chat(self.a.id)
        self.assertEqual(len(db.list(self.a)),3)
        db.delete_agent(1)
        self.assertEqual(len(db.list(Session(self.a.folder,agent=1))),2)

    def test_periodic_and_pressure_compression_are_lossless(self):
        db = self.store
        db.put(self.a,"Global","Pinned "+"blue "*90,pinned=True)
        before = db.usage()
        with patch("memory.time.time",return_value=db.setting("last_pack")+PACK_INTERVAL+1):
            db.maintain()
        self.assertLess(db.usage(),before)
        self.assertIn("blue",db.recall(self.b,"blue"))
        for i in range(PACK_WRITES):
            db.put(self.a,"Global",f"Note {i} "+("orange "*30))
        self.assertEqual(db.setting("writes"),0)
        used = db.usage()
        with patch("memory.GLOBAL_LIMIT",used):
            with self.assertRaises(ValueError):
                db.put(self.a,"Global","Additional information")
        self.assertEqual(db.usage(),used)
        self.assertTrue(db.list(self.a)[0]["pinned"])

    def test_pending_changes_must_match_merged_revisions(self):
        db = self.store
        db.learn(self.a,"Updated green.py in the project. Fixed blue.py in the project.",
                 {"green.py":"one","blue.py":"two"})
        self.assertEqual(db.recall(self.b,"project").count("Pending"),2)
        db.merged(self.a.id,{"green.py":"one"})
        self.assertEqual(db.recall(self.b,"project").count("Pending"),1)
        db.discard(self.a.id)
        self.assertIn("green.py",db.recall(self.b,"project"))
        self.assertNotIn("blue.py",db.recall(self.b,"project"))
        db.learn(self.a,"Removed red.py from the project.",{"red.py":None})
        db.merged(self.a.id,{"red.py":"replaced"})
        self.assertNotIn("red.py",db.recall(self.b,"project"))

    def test_new_generation_replaces_old_sandbox_state(self):
        db = self.store
        db.snapshot(self.a,{"red.py":"first"})
        db.learn(self.a,"Updated red.py to use timeouts.",{"red.py":"first"})
        db.snapshot(self.a,{"red.py":"second","green.py":"new"})
        rows = db.list(self.b)
        self.assertEqual(len(rows),1)
        self.assertIn("green.py",rows[0]["text"])
        self.assertNotIn("timeouts",rows[0]["text"])
        db.snapshot(self.a,{})
        self.assertFalse(db.list(self.b))

    def test_private_changes_and_merged_paths_remain_private(self):
        db = self.store
        db.configure(sharing=False)
        db.snapshot(self.a,{"green.py":"one"})
        self.assertTrue(db.pending(self.a.id))
        self.assertFalse(db.list(self.b))
        db.record_merge(self.a,{"green.py":"one"})
        self.assertFalse(db.pending(self.a.id))
        self.assertIn("green.py",db.recall(self.a,"green"))
        db.configure(sharing=True,automatic=False)
        db.record_merge(self.a,{"another.py":"two"})
        self.assertNotIn("another.py",db.recall(self.a,"another"))
        self.assertFalse(db.list(self.b))

    def test_automatic_classes_separate_plans_and_facts_from_pending_edits(self):
        db = self.store
        prompt = "Our goal is to study voice interfaces."
        reply = "Next step is to test the microphone. I updated voice.py."
        db.learn(self.a,reply,{"voice.py":"one","other.py":"two"},prompt=prompt)
        db.save_summary(self.a,db.exchange(self.a,prompt,reply,edited=True),
                        "The voice research sandbox was revised and microphone testing remains open.")
        notes = {n["text"]:(n["scope"],bool(n["dependencies"])) for n in db.list(self.a)}
        self.assertEqual(notes,{
            "Our goal is to study voice interfaces.":("Project",False),
            "The voice research sandbox was revised and microphone testing remains open.":("Agent",False),
            "I updated voice.py.":("Project",True)})
        self.assertNotIn("microphone",db.recall(self.b,"test"))
        db.merged(self.a.id,{"voice.py":"one"})
        self.assertFalse(db.pending(self.a.id))
        prompt = "I prefer concise spoken replies."
        reply = "I fixed the audio buffer. The project uses Python."
        db.learn(self.a,reply,{"other.py":"two"},prompt=prompt)
        db.save_summary(self.a,db.exchange(self.a,prompt,reply,edited=True),
                        "The user values brief narration and received an update on sandbox audio repairs.")
        self.assertEqual(len(db.list(self.a,scope="Agent")),2)
        self.assertFalse(db.list(self.b,scope="Agent"))
        db.discard(self.a.id)
        self.assertNotIn("audio buffer",db.recall(self.a,"buffer"))
        self.assertIn("Python",db.recall(self.b,"Python"))
        self.assertFalse(db.list(self.a,scope="Global"))
        db.delete_chat(self.a.id)
        self.assertFalse(db.list(self.a))

    def test_old_session_migrates_to_agent_keeping_source_chat(self):
        db = self.store
        key = db.put(self.a,"Agent","Legacy private note")
        with db.db:
            db.db.execute("UPDATE notes SET scope='Session',owner=?,sid=? WHERE id=?",
                          (self.a.id,self.a.id,key))
        db.close()
        db = Memory(self.root)
        self.addCleanup(db.close)
        self.assertEqual(db.list(Session(self.a.folder,agent=1))[0]["scope"],"Agent")
        self.assertFalse(db.list(self.b))
        db.delete_chat(self.a.id)
        self.assertFalse(db.list(self.a))

    def test_existing_pending_purpose_survives_restart_and_discard(self):
        db = self.store
        db.put(self.a,"Project","This project is for voice research.",origin="Conversation",dependencies={"a.py":"1"})
        db.put(self.a,"Project","I updated the code.",origin="Agent",dependencies={"a.py":"1"})
        db.close()
        db = Memory(self.root)
        self.addCleanup(db.close)
        db.discard(self.a.id)
        self.assertEqual([n["text"] for n in db.list(self.b)],["This project is for voice research."])

    def test_bounded_recall_edit_and_disable(self):
        db = self.store
        db.configure(budget=256)
        key = db.put(self.a,"Project","First note")
        with self.assertRaises(ValueError):
            db.put(self.a,"Project"," FIRST  note.")
        db.put(self.a,"Project","Important microphone latency decision",key=key)
        for i in range(20):
            db.put(self.a,"Project",f"Other detail number {i} "+"a word "*25)
        notes = db.recall(self.b,"microphone")
        self.assertLessEqual(len(notes.encode()),256*3)
        self.assertIn("latency",notes)
        self.assertNotIn("First note",notes)
        db.configure(enabled=False)
        self.assertFalse(db.recall(self.b,"microphone"))

    def test_automatic_filter_and_duplicate_prevention(self):
        db=self.store
        for _ in range(2):
            db.learn(self.a,"The project uses PyQt.\nThe API key requires updating.\n"
                     "~~~\nThis uses private code.\n~~~",{})
        self.assertEqual(len(db.list(self.b)),1)
        db.configure(automatic=False)
        db.learn(self.a,"The project requires python.",{})
        self.assertEqual(len(db.list(self.b)),1)

    def test_project_purpose_from_user_survives_short_acknowledgement(self):
        purpose = "It is being used for research and development in an automated voice interface environment."
        db = self.store
        db.learn(self.a,"Got it.",{},prompt=purpose)
        db.learn(self.a,purpose,{},prompt=purpose)
        notes = db.list(self.b)
        self.assertEqual(len(notes),1)
        self.assertEqual(notes[0]["text"],purpose)
        self.assertEqual(notes[0]["scope"],"Project")
        self.assertIn("research and development",db.recall(self.b,"voice interface"))
        self.assertFalse(db.list(self.other))
        db.delete_chat(self.a.id)
        self.assertFalse(db.list(self.b))

    def test_spoken_purpose_variations_and_exclusions(self):
        db = self.store
        for prompt in ("I'm using this tool for voice research", "Our goal is to build a local voice UI.",
                       "It's being used for R&D.", "We use Rust."):
            db.learn(self.a,"Understood.",{},prompt=prompt)
        self.assertEqual(len(db.list(self.a)),4)
        for prompt in ("What is it being used for?", "Is this for research", "Okay thanks.",
                       "This project is for testing my password.", "Do not remember this. It is used for testing.",
                       "~~~\nIt is being used for debugging.\n~~~"):
            db.learn(self.a,"OK.",{},prompt=prompt)
        self.assertEqual(len(db.list(self.a)),4)
        db.configure(automatic=False)
        db.learn(self.a,"OK.",{},prompt="It is used for making recordings.")
        self.assertEqual(len(db.list(self.a)),4)
        db.configure(automatic=True,sharing=False)
        db.learn(self.a,"OK.",{},prompt="It is used for making recordings.")
        db.save_summary(self.a,db.exchange(self.a,"It is used for making recordings.","OK."),
                        "The recording purpose was acknowledged.")
        self.assertEqual(len(db.list(self.a,scope="Agent")),1)
        self.assertEqual(len(db.list(self.b)),4)

    def test_learning_prioritizes_user_facts_and_honors_opt_out(self):
        db = self.store
        reply = "This project uses PyQt. I updated the tests. I fixed the menus."
        db.learn(self.a,reply,{},prompt="Don't save this conversation.")
        self.assertFalse(db.list(self.a))
        prompt = "The purpose of this project is voice research. I use this app for testing."
        self.assertEqual(len(db.learn(self.a,reply,{},prompt=prompt)),3)
        notes = db.list(self.a)
        self.assertEqual(len(notes),3)
        self.assertEqual(sum(n["origin"] == "Conversation" for n in notes),2)
        db.delete_agent(self.a.agent)
        self.assertFalse(db.list(self.b))

    def test_private_learning_and_orphan_cleanup(self):
        db = self.store
        db.put(self.a,"Project","Original project note")
        db.configure(sharing=False)
        prompt = "Where are the prototype files?"
        reply = "This prototype uses a custom directory."
        db.learn(self.a,reply,{},prompt=prompt)
        db.save_summary(self.a,db.exchange(self.a,prompt,reply),
                        "The prototype files were located in a nonstandard folder.")
        self.assertNotIn("project note",db.recall(self.a,"project"))
        self.assertIn("prototype",db.recall(self.a,"prototype"))
        db.configure(sharing=True)
        self.assertNotIn("prototype",db.recall(self.b,"prototype"))
        db.put(self.a,"Agent","Private note")
        db.reconcile(self.root,{2})
        self.assertEqual([n["text"] for n in db.list(self.a)],["Original project note"])
