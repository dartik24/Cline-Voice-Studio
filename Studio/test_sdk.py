"""Exercise the actual SDK and native pipes with only simulated model responses."""
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
import zipfile
import zlib

ROOT = Path(__file__).resolve().parent


def sample_pdf():
    # Compressed text streams keep a plain file read from accidentally passing.
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               b"<< /Type /Pages /Count 2 /Kids [4 0 R 6 0 R] >>",
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for page,text in enumerate(("First marker","Second marker")):
        stream = zlib.compress(f"BT /F1 12 Tf 25 200 Td ({text}) Tj ET".encode())
        objects.extend([b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
                        b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>" % (5+page*2),
                        b"<< /Filter /FlateDecode /Length %d >>\nstream\n" % len(stream)+stream+b"\nendstream"])
    data = b"%PDF-1.4\n"
    offsets = []
    for i,obj in enumerate(objects,1):
        offsets.append(len(data))
        data += b"%d 0 obj\n" % i+obj+b"\nendobj\n"
    index = len(data)
    data += b"xref\n0 8\n0000000000 65535 f \n"
    data += b"".join(b"%010d 00000 n \n" % n for n in offsets)
    return data+b"trailer\n<< /Size 8 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % index


class SDK(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()  # Expand Windows TEMP short names.
        self.start()

    def start(self):
        self.inbox = queue.Queue()
        env = dict(os.environ, STUDIO_PYTHON=sys.executable, STUDIO_OLLAMA_URL="http://localhost:11500",
                   CLINE_DIR=str(self.base/"sdk"), CLINE_DATA_DIR=str(self.base/"sdk/data"))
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
        self.online = self.take("online")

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
        while event["type"] == "usage" and kind != "usage":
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

    def test_child_uses_resumed_parent_attachments(self):
        parent,child = uuid.uuid4().hex,uuid.uuid4().hex
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        self.send(parent,model="vision-test",prompt="review these privately",attachments=[
            dict(name="notes.pdf",text="brief-marker",partial=True),
            dict(name="diagram.png",image="data:image/png;base64,"+png)])
        self.take("ready",parent)
        self.take("final",parent)
        self.stop(self.proc)
        self.start()
        self.send(parent,model="vision-test",turn=2,resume=True,sandboxed=True,delegate=True)
        self.take("ready",parent)
        self.take("final",parent)
        self.send(child,parentId=parent,model="vision-test",prompt="check inherited files")
        self.take("ready",child)
        self.assertEqual(json.loads(self.take("final",child)["text"]),dict(docs=1,updates=0,images=1,leaked=False))
        text_child = uuid.uuid4().hex
        self.send(text_child,parentId=parent,model="text-test",prompt="check inherited files")
        self.take("ready",text_child)
        self.assertEqual(json.loads(self.take("final",text_child)["text"]),dict(docs=1,updates=0,images=0,leaked=False))

    def test_image_gate_at_worker(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="inspect uploads",attachments=[dict(name="image.png",image="data:image/png;base64,AAAA")])
        self.assertFalse(self.take("ready",a)["vision"])
        self.assertIn("vision",self.take("error",a)["text"])

    def test_chat_streams_only_public_text_and_has_no_tools(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="stream test",mode="chat",profile=True)
        self.take("ready",a)
        self.assertGreaterEqual(self.take("first_text",a)["ms"],0)
        self.assertEqual(self.take("delta",a)["text"],"First sentence. More")
        self.assertEqual(self.take("delta",a)["text"]," words.")
        self.assertEqual(self.take("final",a)["text"],"First sentence. More words.")
        self.send(a,turn=2,prompt="list offered tools",mode="act")
        self.assertIn("editor",json.loads(self.take("final",a)["text"]))

    def test_worker_ignores_malformed_lines(self):
        self.proc.stdin.write('null\n[]\n"hello"\n42\n{\n{}\n')
        a = uuid.uuid4().hex
        self.send(a)
        self.take("ready",a)
        self.take("final",a)

    def test_unrecognized_search_parameters_never_reach_approval(self):
        a = uuid.uuid4().hex
        (self.base/"sample.txt").write_text("needle in this sandbox")
        self.send(a,prompt="probe document "+json.dumps(dict(name="search_codebase",
                  arguments=dict(queries=["needle"],root="elsewhere"))))
        self.take("ready",a)
        self.take("final",a)
        self.send(a,turn=2,prompt="probe document "+json.dumps(dict(name="search_codebase",
                  arguments=dict(queries=["needle"]))))
        req = self.take("approval",a)
        self.send(a,"answer",turn=2,token=req["token"],approve=True)
        self.assertFalse(self.take("activity",a)["failed"])
        self.assertIn("sample.txt",self.take("final",a)["text"])

    def test_public_fetch_executor(self):
        a = uuid.uuid4().hex
        for turn,path in enumerate(("redirect","private","mixed","loopback","loop"),1):
            with self.subTest(path=path):
                args = dict(requests=[dict(url="https://public.test/"+path,prompt="Summarize")])
                self.send(a,turn=turn,prompt="probe document "+json.dumps(
                    dict(name="fetch_web_content",arguments=args)))
                if turn == 1:
                    self.take("ready",a)
                req = self.take("approval",a)
                self.send(a,"answer",turn=turn,token=req["token"],approve=True)
                self.assertEqual(self.take("activity",a)["failed"],path!="redirect")
                reply = self.take("final",a)["text"]
                if path=="redirect":
                    self.assertIn("public page marker",reply)
                    self.assertNotIn("hidden script",reply)
                else:
                    self.assertIn("redirect" if path=="loop" else "public",reply.lower())

    def test_recheck_editor_before_batch_execution(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="paired edits")
        copy = Path(self.take("ready",a)["sandbox"])
        first = self.take("approval",a)
        self.send(a,"answer",token=first["token"],approve=True)
        second = self.take("approval",a)
        original = self.base/"marker.txt"
        original.write_text("before")
        os.link(original,copy/"first.txt")
        self.send(a,"answer",token=second["token"],approve=True)
        results = [self.take("activity",a) for _ in range(2)]
        self.take("final",a)
        self.assertEqual({r["token"]:r["failed"] for r in results},
                         {first["token"]:True,second["token"]:False})
        self.assertEqual(original.read_text(),"before")
        self.assertEqual((copy/"second.txt").read_text(),"after")

    def test_relative_read_files_uses_the_sandbox(self):
        a = uuid.uuid4().hex
        (self.base/"example.txt").write_text("sample document marker")
        prompt = "probe document "+json.dumps({"name":"read_files","arguments":{"files":[{"path":"example.txt"}]}})
        self.send(a,prompt=prompt)
        copy = Path(self.take("ready",a)["sandbox"])
        req = self.take("approval",a)
        (copy/"example.txt").write_text("sandbox document marker")
        self.send(a,"answer",token=req["token"],approve=True)
        self.assertFalse(self.take("activity",a)["failed"])
        self.assertIn("sandbox document marker",self.take("final",a)["text"])

    def test_document_tools_read_selected_content_with_approval(self):
        folder = self.base/"docs"
        folder.mkdir()
        (folder/"two.pdf").write_bytes(sample_pdf())
        (folder/"prices.csv").write_text("name,cost\ncoffee,45\ntea,27\n")
        (folder/"prices.tsv").write_text("code\tprice\nbeans\t39\n")
        subprocess.run([str(ROOT.parent/".venv/Scripts/python.exe"),"-I","-B","-c",
                        "import openpyxl,sys; book=openpyxl.Workbook(); book.active['A1']='hidden'; "
                        "book.create_sheet('Data')['A1']='workbook marker'; book.save(sys.argv[1])",
                        str(folder/"prices.xlsx")],check=True,creationflags=subprocess.CREATE_NO_WINDOW)
        with zipfile.ZipFile(folder/"deck.pptx","w") as z:
            z.writestr("ppt/presentation.xml",'<p:presentation xmlns:p="urn:p" xmlns:r="urn:r">'
                       '<p:sldIdLst><p:sldId r:id="two"/><p:sldId r:id="one"/></p:sldIdLst></p:presentation>')
            z.writestr("ppt/_rels/presentation.xml.rels",'<Relationships>'
                       '<Relationship Id="one" Target="slides/slide1.xml"/>'
                       '<Relationship Id="two" Target="slides/slide2.xml"/></Relationships>')
            for n in (1,2):
                z.writestr(f"ppt/slides/slide{n}.xml",f'<a:p xmlns:a="urn:a"><a:r><a:t>slide text {n}</a:t></a:r></a:p>')
        with zipfile.ZipFile(folder/"brief.docx","w") as z:
            z.writestr("word/document.xml",'<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>voice notes</w:t></w:r></w:p></w:body></w:document>')
        for name,args,want,omit in (
                ("read_pdf",dict(path="two.pdf",start_page=2,end_page=2),"Second marker","First marker"),
                ("read_document",dict(path="brief.docx"),"voice notes","w:document"),
                ("read_document",dict(path="deck.pptx",start=1,end=1),"slide text 2","slide text 1"),
                ("read_spreadsheet",dict(path="prices.xlsx",sheet="Data"),"workbook marker","hidden"),
                ("read_spreadsheet",dict(path="prices.tsv",start_row=2),"beans","code"),
                ("read_spreadsheet",dict(path="prices.csv",start_row=3),"tea","coffee")):
            with self.subTest(tool=name):
                a = uuid.uuid4().hex
                self.send(a,prompt="probe document "+json.dumps(dict(name=name,arguments=args)),
                          mode="plan",folder=str(folder))
                self.take("ready",a)
                req = self.take("approval",a)
                self.assertEqual(req["tool"],name)
                self.send(a,"answer",token=req["token"],approve=True)
                self.assertFalse(self.take("activity",a)["failed"])
                reply = self.take("final",a)["text"]
                self.assertIn(want,reply)
                self.assertNotIn(omit,reply)

    def test_pdf_reader_respects_paths_settings_and_rejection(self):
        a = uuid.uuid4().hex
        (self.base/"two.pdf").write_bytes(sample_pdf())
        for turn,path in enumerate(("../two.pdf","two.pdf","two.pdf"),1):
            self.send(a,turn=turn,prompt="probe document "+json.dumps(dict(name="read_pdf",arguments=dict(path=path))),
                      disabled=["read_pdf"] if turn==2 else [])
            if turn==1:
                self.take("ready",a)
            if turn==3:
                req = self.take("approval",a)
                self.send(a,"answer",turn=turn,token=req["token"],approve=False)
            self.assertNotIn("marker",self.take("final",a)["text"])

    def test_discovered_tools_match_the_model_request(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="list offered tools",allowShell=True,delegate=True)
        self.take("ready", a)
        names = json.loads(self.take("final",a)["text"])
        catalog = self.online.get("tools", {})
        self.assertEqual(sorted(set(catalog)-{"delete_children"}), names)
        self.assertIn("delete_children",catalog)
        self.assertIn("read_files", names)
        self.assertIn("web_search", names)
        self.assertIn("sandbox_command",names)
        self.assertIn("run_commands",names)
        self.assertIn("delegate_tasks",names)
        self.send(a,prompt="list offered tools",turn=2,allowShell=True,delegate=True,disabled=["sandbox_command"])
        self.assertEqual(json.loads(self.take("final",a)["text"]),sorted(set(names)-{"sandbox_command"}))
        self.assertNotIn("spawn_agent", names)
        self.assertTrue(catalog["editor"]["description"])

    def test_sandbox_commands_never_run_a_shell_or_leave_the_copy(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="list offered tools")
        copy = Path(self.take("ready",a)["sandbox"])
        offered = json.loads(self.take("final",a)["text"])
        self.assertNotIn("run_commands",offered)
        self.assertIn("web_search",offered)
        self.assertIn("fetch_web_content",offered)
        self.assertIn("editor",offered)
        self.assertIn("sandbox_command",offered)
        self.send(a,prompt="request shell",turn=2)
        self.take("final",a)
        def operation(path):
            return "sandbox operation "+json.dumps({"operation":"mkdir","path":path})
        for path in ("../escape",str(self.base/"outside"),"C:escape","nul","bad&command"):
            # Keep repeated denials from triggering the SDK's consecutive failure limit.
            other = uuid.uuid4().hex
            self.send(other,prompt=operation(path))
            self.take("ready",other)
            self.take("final",other)
        self.send(a,prompt=operation("inside"),turn=8)
        req = self.take("approval",a)
        self.send(a,"answer",token=req["token"],turn=8,approve=True)
        self.assertFalse(self.take("activity",a)["failed"])
        self.take("final",a)
        self.assertTrue((copy/"inside").is_dir())
        self.assertFalse((self.base/"inside").exists())
        self.assertFalse((copy.parent/"escape").exists())
        self.send(a,prompt=operation("another"),turn=9,disabled=["sandbox_command"])
        self.take("final",a)
        self.assertFalse((copy/"another").exists())

    def test_local_wheel_installs_into_copy_without_running_package_code(self):
        a = uuid.uuid4().hex
        project = self.base/"project"
        project.mkdir()
        wheel = "demo-1-py3-none-any.whl"
        with zipfile.ZipFile(project/wheel,"w") as z:
            z.writestr("demo/__init__.py","raise RuntimeError('must never run')")
            z.writestr("demo-1.dist-info/WHEEL","Wheel-Version: 1.0\nRoot-Is-Purelib: true\n")
        with zipfile.ZipFile(project/"bad-1-py3-none-any.whl","w") as z:
            z.writestr("../outside.py","bad")
            z.writestr("bad-1.dist-info/WHEEL","Wheel-Version: 1.0\nRoot-Is-Purelib: true\n")
        for turn,name in enumerate((wheel,"bad-1-py3-none-any.whl"),1):
            self.send(a,turn=turn,folder=str(project),prompt="sandbox operation "+json.dumps(
                {"operation":"install_wheel","path":name}))
            if turn==1:
                copy = Path(self.take("ready",a)["sandbox"])
            req = self.take("approval",a)
            self.send(a,"answer",token=req["token"],turn=turn,approve=True)
            self.assertEqual(self.take("activity",a)["failed"],turn==2)
            self.take("final",a)
        self.assertTrue((copy/"vendor/demo/__init__.py").is_file())
        self.assertFalse((copy/"outside.py").exists())
        self.assertFalse((project/"vendor").exists())
        self.assertFalse((copy/".venv").exists())

    def test_sandbox_lock_revokes_waiting_shell_even_with_late_approval(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="request shell",allowShell=True)
        self.take("ready",a)
        req = self.take("approval",a)
        self.send(a,"tools",disabled=[],allowShell=False)
        self.send(a,"answer",token=req["token"],approve=True)
        self.take("final",a)

    def test_disabled_tools_are_filtered_per_turn_and_agent(self):
        a,b = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(a,prompt="list offered tools", disabled=["editor","web_search","run_commands"])
        self.take("ready",a)
        names = json.loads(self.take("final",a)["text"])
        self.assertIn("read_files",names)
        self.assertFalse({"editor","web_search","run_commands"}.intersection(names), names)
        self.send(b,prompt="list offered tools")
        self.take("ready",b)
        all_tools = json.loads(self.take("final",b)["text"])
        self.assertIn("editor",all_tools)
        self.send(a,prompt="list offered tools",turn=2,disabled=all_tools)
        self.assertEqual(json.loads(self.take("final",a)["text"]),[])
        self.send(a,prompt="list offered tools",turn=3,disabled=[])
        self.assertEqual(json.loads(self.take("final",a)["text"]),all_tools)
        self.send(a,prompt="list offered tools",turn=4,mode="plan",disabled=["web_search"])
        self.assertEqual(json.loads(self.take("final",a)["text"]),
                         ["read_document","read_files","read_pdf","read_spreadsheet","search_codebase"])

    def test_disabled_tool_call_never_reaches_approval(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="request a read",disabled=["read_files"])
        self.take("ready",a)
        self.take("final",a)

    def test_disabling_pending_tool_blocks_stale_approval(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="request a read")
        self.take("ready",a)
        req = self.take("approval",a)
        self.send(a,"tools",disabled=["read_files"])
        self.send(a,"answer",token=req["token"],approve=True)
        self.take("final",a)

    def test_context_and_manual_compression_survive_restart(self):
        a = uuid.uuid4().hex
        for turn in range(1, 5):
            self.send(a, prompt="Please remember these details. " * 60, turn=turn)
            if turn == 1:
                self.take("ready", a)
            usage = self.take("usage", a)
            self.assertEqual((usage["used"], usage["limit"]), (11, 32768))
            self.take("final", a)
        self.send(a, "compact", turn=5, resume=True)
        self.assertEqual(self.take("compression", a)["phase"], "started")
        self.assertTrue(self.take("compacted", a)["changed"])
        self.stop(self.proc)
        self.start()
        self.send(a, resume=True, turn=6, prompt="check compressed context")
        self.take("ready", a)
        self.assertEqual(self.take("final", a)["text"], "Compressed context found")

    def test_memory_visible_only_on_requested_turns(self):
        a = uuid.uuid4().hex
        for turn in range(1, 5):
            if turn == 4:
                self.stop(self.proc)
                self.start()
            remember = turn in (1, 3)
            self.send(a, turn=turn, resume=turn==4, prompt="memory probe",
                      memory='[{"note":"studio-mint-481"}]' if remember else "")
            if turn in (1, 4):
                self.take("ready", a)
            self.assertEqual(self.take("final", a)["text"], f"Memory matches {int(remember)}")

    def test_context_policy_applies_to_ollama_and_meter(self):
        for model,override,vram,expected in [
                ("gemma4:12b",0,16380,65536), ("gemma4:12b",0,8192,16384),
                ("gemma4:12b",131072,16380,131072), ("large",0,16380,16384),
                ("limited",65536,16380,12288)]:
            a = uuid.uuid4().hex
            self.send(a, model=model, context=override, vram=vram, prompt="window probe")
            self.assertEqual(self.take("ready",a)["limit"],expected)
            self.assertEqual(self.take("final",a)["text"],str(expected))

    def test_early_compression_before_next_turn(self):
        a = uuid.uuid4().hex
        for turn in range(1,5):
            self.send(a,prompt="Details to summarize. "*80,turn=turn)
            if turn==1:
                self.take("ready",a)
            self.take("final",a)
        self.send(a,prompt="check compressed context",turn=5,used=26300,resume=True)
        self.assertEqual(self.take("compression",a)["phase"],"started")
        self.assertEqual(self.take("compression",a)["phase"],"completed")
        self.assertIn("Compressed context found",self.take("final",a)["text"])

    def test_delegation_is_opt_in_and_cancel_releases_the_parent(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="list offered tools",allowShell=True)
        self.take("ready",a)
        self.assertNotIn("delegate_tasks",json.loads(self.take("final",a)["text"]))
        self.send(a,turn=2,prompt="delegate example",delegate=True)
        req = self.take("approval",a)
        self.assertEqual(req["tool"],"delegate_tasks")
        self.send(a,"answer",turn=2,token=req["token"],approve=True)
        self.take("delegate",a)
        self.send(a,"cancel",turn=2)
        self.take("cancelled",a)

    def test_child_copies_parent_and_merges_only_to_parent(self):
        parent,child = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(parent,model="gemma4:12b")
        source = Path(self.take("ready",parent)["sandbox"])
        self.take("final",parent)
        (source/"first.txt").write_text("initial")
        self.send(child,parentId=parent,model="gemma4:12b",prompt="list offered tools",
                  delegate=True,allowShell=True)
        ready = self.take("ready",child)
        self.assertEqual(ready["limit"],16384)
        tools = json.loads(self.take("final",child)["text"])
        self.assertFalse({"delegate_tasks","delete_children","run_commands"} & set(tools))
        copy = Path(ready["sandbox"])
        self.assertEqual((copy/"first.txt").read_text(),"initial")
        (copy/"first.txt").write_text("edit")
        (source/"first.txt").write_text("parent edit")
        (copy/"second.txt").write_text("new")
        self.send(child,"review",parentId=parent)
        result = self.take("reviewed",child)
        self.assertEqual(result["files"][0]["kind"],"Conflict")
        self.send(child,"merge",parentId=parent,paths=["second.txt"],token=result["token"])
        self.take("merged",child)
        self.assertEqual((source/"second.txt").read_text(),"new")
        self.assertFalse((self.base/"second.txt").exists())
        self.send(child,"review")
        self.take("sandbox_error",child)

    def test_model_specific_window(self):
        a = uuid.uuid4().hex
        self.send(a, model="small-test")
        self.assertEqual(self.take("ready", a)["limit"], 8192)
        self.assertEqual(self.take("usage", a)["limit"], 8192)
        self.take("final", a)

    def test_edits_are_confined_to_copy(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="write test local.txt")
        folder = Path(self.take("ready", a)["sandbox"])
        req = self.take("approval", a)
        self.send(a, "answer", token=req["token"], approve=True)
        self.assertFalse(self.take("activity", a)["failed"])
        self.take("final", a)
        self.assertEqual((folder/"local.txt").read_text(), "private change")
        self.assertFalse((self.base/"local.txt").exists())
        self.send(a, prompt="write test ../outside.txt", turn=2)
        self.take("final", a)
        self.assertFalse((folder.parent/"outside.txt").exists())

    def test_merge_selective_files_prevents_stale_writes(self):
        a = uuid.uuid4().hex
        project = self.base/"project"
        project.mkdir()
        for name in ("change", "remove", "external", "both"):
            (project/name).write_text("before")
        self.send(a, folder=str(project))
        copy = Path(self.take("ready", a)["sandbox"])
        self.take("final", a)
        (copy/"change").write_text("agent")
        (copy/"both").write_text("agent")
        (copy/"remove").unlink()
        (project/"external").write_text("newer")
        (project/"both").write_text("newer")
        (copy/"nested").mkdir()
        (copy/"nested/new.bin").write_bytes(bytes(range(256)))
        (copy/".env").write_text("private")
        self.stop(self.proc)
        self.start()
        self.send(a,"review",folder=str(project))
        first = self.take("reviewed",a)
        addition = str(Path("nested")/"new.bin")
        self.assertEqual({x["path"]:x["kind"] for x in first["files"]},
                         {"both":"Conflict", "change":"Update", "remove":"Delete", addition:"Add"})
        self.send(a,"merge",folder=str(project),token=first["token"],paths=["both"])
        self.take("sandbox_error",a)
        (project/"change").write_text("changed after review")
        self.send(a,"merge",folder=str(project),token=first["token"],paths=["change",addition])
        self.take("sandbox_error",a)
        self.assertFalse((project/addition).exists())
        self.assertEqual((project/"change").read_text(), "changed after review")
        (project/"change").write_text("before")
        self.send(a,"merge",folder=str(project),token=first["token"],paths=["change",addition])
        self.assertEqual(self.take("merged",a)["count"], 2)
        self.assertEqual((project/addition).read_bytes(), bytes(range(256)))
        self.assertEqual((project/"change").read_text(), "agent")
        self.assertEqual((project/"external").read_text(), "newer")
        self.assertEqual((project/"both").read_text(), "newer")
        self.assertFalse((project/".env").exists())
        self.assertTrue((project/"remove").exists())
        self.send(a,"review",folder=str(project))
        again = self.take("reviewed",a)
        self.assertEqual(len(again["files"]),2)
        self.send(a,"merge",folder=str(project),token=again["token"],paths=["remove"])
        self.assertEqual(self.take("merged",a)["remaining"],1)
        self.assertFalse((project/"remove").exists())
        self.assertFalse(list(project.rglob(".studio-merge-*")))

    @unittest.skipUnless(os.name == "nt", "Windows file locking")
    def test_merge_rolls_back_when_a_target_is_locked(self):
        a = uuid.uuid4().hex
        project = self.base/"locked"
        project.mkdir()
        for name in ("a.txt","z.txt"):
            (project/name).write_text("original")
        self.send(a, folder=str(project))
        copy = Path(self.take("ready", a)["sandbox"])
        self.take("final", a)
        for name in ("a.txt","z.txt"):
            (copy/name).write_text("edited")
        self.send(a,"review",folder=str(project))
        result = self.take("reviewed", a)
        with (project/"z.txt").open("rb"):
            self.send(a,"merge",folder=str(project),token=result["token"],paths=["a.txt","z.txt"])
            self.take("sandbox_error",a)
        self.assertEqual((project/"a.txt").read_text(), "original")
        self.assertEqual((project/"z.txt").read_text(), "original")
        self.assertFalse(list(project.glob(".studio-merge-*")))

    def test_private_workspaces_survive_resume(self):
        a, b = uuid.uuid4().hex, uuid.uuid4().hex
        original = self.base/"project"
        original.mkdir()
        (original/"example.txt").write_text("original")
        (original/".env").write_text("secret")
        copies = []
        for sid in (a,b):
            self.send(sid, folder=str(original))
            folder = Path(self.take("ready", sid)["sandbox"])
            copies.append(folder)
            self.assertFalse((folder/".env").exists())
            self.assertEqual((folder/"example.txt").read_text(), "original")
            (folder/"example.txt").write_text(sid)
            self.take("final", sid)
        self.assertNotEqual(*copies)
        self.assertEqual((original/"example.txt").read_text(), "original")
        self.stop(self.proc)
        self.start()
        self.send(a, resume=True, sandboxed=True, folder=str(original), turn=2)
        self.assertEqual(Path(self.take("ready", a)["sandbox"]), copies[0])
        self.assertEqual((copies[0]/"example.txt").read_text(), a)
        self.take("final", a)

    def test_auto_compression_reports_progress(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="large test " * 5200)
        self.take("ready", a)
        self.take("final", a)
        self.send(a, prompt="another long test " * 2300, turn=2)
        self.assertEqual(self.take("compression", a)["phase"], "started")
        self.assertEqual(self.take("compression", a)["phase"], "completed")
        self.take("final", a)

    def test_missing_copy_is_not_silently_recreated(self):
        a = uuid.uuid4().hex
        self.send(a)
        folder = Path(self.take("ready", a)["sandbox"])
        self.take("final", a)
        folder.rename(folder.with_name("saved"))
        self.send(a, turn=2, resume=True, sandboxed=True)
        self.assertIn("sandbox is missing", self.take("error", a)["text"])
        self.assertFalse(folder.exists())

    def test_cancelled_snapshot_cleans_up_staging_directory(self):
        a = uuid.uuid4().hex
        self.send(a)
        self.send(a, "cancel")
        self.take("cancelled", a)
        self.assertEqual(list((self.base/"sandboxes").glob(".preparing-*")), [])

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
        self.assertEqual(event["token"],approval["token"])
        self.assertEqual(set(event), {"type", "turn", "id", "tool", "failed", "token"})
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

    def test_shutdown_forgets_child_context_and_preserves_parent(self):
        parent,child = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(parent)
        self.take("ready",parent)
        self.take("final",parent)
        self.send(child,parentId=parent)
        self.take("ready",child)
        self.take("final",child)
        self.stop(self.proc)
        self.start()
        self.send(child,resume=True,turn=2,parentId=parent)
        self.assertIn("missing",self.take("error",child)["text"])
        self.send(parent,resume=True,turn=2,prompt="prior context")
        self.take("ready",parent)
        self.assertEqual(self.take("final",parent)["text"],"Context found")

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
