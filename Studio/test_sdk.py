"""Exercise the actual SDK and native pipes with only simulated model responses."""
import json
import os
from pathlib import Path
import queue
import subprocess
import tempfile
import threading
import unittest
import uuid

ROOT = Path(__file__).resolve().parent


class SDK(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.start()

    def start(self):
        self.inbox = queue.Queue()
        env = dict(os.environ, CLINE_DIR=str(self.base/"sdk"), CLINE_DATA_DIR=str(self.base/"sdk/data"))
        self.proc = subprocess.Popen(["node", "--import", "./mock_sdk.mjs", "worker.mjs"],
                                     cwd=ROOT, env=env, text=True, encoding="utf-8",
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(self.stop, self.proc)

        def read(proc, inbox):
            for line in proc.stdout:
                if line.startswith("STUDIO "):
                    inbox.put(json.loads(line[7:]))
                else:
                    print(line[:240])
            inbox.put({"type":"exited"})
        threading.Thread(target=read,args=(self.proc, self.inbox),daemon=True).start()
        self.take("online")

    @staticmethod
    def stop(proc):
        if not proc.stdin.closed:
            proc.stdin.close()
            try:
                proc.wait(timeout=7)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            proc.stdout.close()

    def take(self, kind, agent=None):
        event = self.inbox.get(timeout=12)
        self.assertEqual(event["type"], kind, event)
        if agent:
            self.assertEqual(event["id"], agent)
        return event

    def send(self, agent, op="run", **other):
        msg = dict(id=agent, op=op, turn=1, prompt="hello", model=agent[:8],
                   folder=str(self.base), mode="act")
        msg.update(other)
        self.proc.stdin.write(json.dumps(msg)+"\n")
        self.proc.stdin.flush()

    def test_parallel_and_resume(self):
        a, b = uuid.uuid4().hex, uuid.uuid4().hex
        self.send(a, prompt="request a read")
        self.take("ready", a)
        event = self.take("approval", a)
        self.assertEqual(event["tool"], "read_files")
        self.send(b)
        self.take("ready", b)
        self.assertIn(b[:8], self.take("final", b)["text"])
        self.send(a, "answer", turn=0, token=event["token"], approve=True)
        self.send(a, "answer", token=event["token"], approve=False)
        self.assertIn(a[:8], self.take("final", a)["text"])
        self.stop(self.proc)
        self.start()
        self.send(b, resume=True, prompt="prior context", mode="plan")
        self.take("ready", b)
        self.assertEqual(self.take("final", b)["text"], "Context found")

    def test_approved_tool_reports_activity_without_content(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="request a read")
        self.take("ready", a)
        approval = self.take("approval", a)
        self.send(a, "answer", token=approval["token"], approve=True)
        event = self.take("activity", a)
        self.assertEqual(event["tool"], "read_files")
        self.assertEqual(set(event), {"type", "turn", "id", "tool", "failed"})
        self.take("final", a)

    def test_web_search_with_local_model(self):
        a = uuid.uuid4().hex
        for turn, mode in enumerate(("act", "plan"), 1):
            self.send(a, prompt="search test tides & moons", turn=turn, mode=mode)
            if turn == 1:
                self.take("ready", a)
            req = self.take("approval", a)
            self.assertEqual(req["tool"], "web_search")
            self.assertEqual(req["input"], {"query": "tides & moons"})
            self.send(a, "answer", turn=turn, token=req["token"], approve=True)
            sources = self.take("sources", a)
            self.assertEqual(sources["links"], [{"title": "Moon & tide", "url": "https://example.org/tides"}])
            self.assertFalse(self.take("activity", a)["failed"])
            self.assertEqual(self.take("final", a)["text"], f"Search calls {turn}. Found results.")

    def test_rejected_search_never_sends_query(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="search test tides & moons", mode="plan")
        self.take("ready", a)
        req = self.take("approval", a)
        self.send(a, "answer", token=req["token"], approve=False)
        self.assertEqual(self.take("final", a)["text"], "Search calls 0. No results.")

    def test_search_failure_is_reported(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="search test offline test")
        self.take("ready", a)
        req = self.take("approval", a)
        self.send(a, "answer", token=req["token"], approve=True)
        self.assertTrue(self.take("activity", a)["failed"])
        self.assertEqual(self.take("final", a)["text"], "Search calls 1. No results.")

    def test_delete_saved_context(self):
        a, b = uuid.uuid4().hex, uuid.uuid4().hex
        self.send(a)
        self.take("ready", a)
        self.take("final", a)
        self.stop(self.proc)
        self.start()
        self.send(a, "delete")
        self.take("deleted", a)
        self.send(b, "delete")
        self.take("deleted", b)
        self.stop(self.proc)
        self.start()
        self.send(a, resume=True, turn=2)
        self.assertIn("missing", self.take("error", a)["text"])

    def test_cancel_approval(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="request a read")
        self.take("ready")
        self.take("approval")
        self.send(a, "cancel")
        self.take("cancelled", a)
        self.send(a, prompt="continue", turn=2)
        self.assertEqual(self.take("final", a)["turn"], 2)


if __name__ == "__main__":
    unittest.main()
