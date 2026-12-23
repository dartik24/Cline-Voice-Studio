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

    def test_basalt_shrinks_live_window_without_changing_server_or_history(self):
        a=uuid.uuid4().hex
        settings=dict(engine="basalt",port=8080,engineLimit=131072,mode="chat",streamText=False)
        self.send(a,prompt="older turn",context=131072,**settings)
        self.assertEqual(self.take("ready",a)["limit"],131072)
        self.take("final",a)
        self.send(a,prompt="window probe",turn=2,context=65536,resume=True,**settings)
        events=[]
        while True:
            item=self.inbox.get(timeout=12)
            events.append(item)
            if item["type"] in ("error","final","exited"):
                break
        self.assertEqual(item["type"],"final",events)
        result=json.loads(item["text"])
        self.assertFalse(result["older"],events)
        self.assertTrue(0<result["cap"]<=65536-60000)
        self.assertTrue(any(e["type"]=="notice" for e in events))
        self.send(a,prompt="window probe",turn=3,context=131072,resume=True,**settings)
        full=json.loads(self.take("final",a)["text"])
        self.assertTrue(full["older"])
        self.assertTrue(0<full["cap"]<=131072-107636)

    def test_basalt_blocks_oversized_current_request(self):
        a=uuid.uuid4().hex
        self.send(a,prompt="oversized attachment",engine="basalt",port=8080,
                  engineLimit=131072,context=65536,mode="chat",streamText=False)
        self.take("ready",a)
        self.assertIn("65,536",self.take("error",a)["text"])

    def test_compatible_engines_share_context_and_keep_approval(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="hello")
        folder = Path(self.take("ready",a)["sandbox"])
        self.take("final",a)
        for turn,(engine,port) in enumerate([("basalt",8080),("lmstudio",1234),("vllm",8000)],2):
            self.send(a,turn=turn,model="same-alias",engine=engine,port=port,profile=True,
                      engineLimit=16384,context=32768,streamText=True,prompt="continue")
            self.assertEqual(self.take("ready",a)["limit"],16384)
            self.take("first_text",a)
            self.assertEqual(self.take("delta",a)["text"],f"{port} history")
            self.assertEqual(self.take("usage",a)["stats"]["output"],8)
            self.assertEqual(self.take("final",a)["text"],f"{port} history")
        self.send(a,turn=5,model="same-alias",engine="vllm",port=8000,engineLimit=16384,context=32768,
                  prompt="compatible edit")
        req=self.take("approval",a)
        self.assertEqual(req["tool"],"editor")
        self.send(a,"answer",turn=5,token=req["token"],approve=False)
        self.take("final",a)
        self.assertFalse((folder/"probe.txt").exists())
        self.send(a,"summarize",turn=5,exchange={"request":"hello","response":"hi"})
        self.assertEqual(self.take("summary",a)["text"],"Local summary.")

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

    def test_recent_turns_filter_only_the_outgoing_request_in_all_modes(self):
        a = uuid.uuid4().hex
        for turn in range(1,5):
            self.send(a,turn=turn,prompt=f"recent marker {turn}")
            if turn==1:
                self.take("ready",a)
            self.take("final",a)
        for turn,mode in enumerate(("chat","plan","act"),5):
            self.send(a,turn=turn,prompt=f"recent probe {turn}",mode=mode,recentOnly=True,
                      resume=True,used=27000,memory="recall-marker",streamText=False)
            result = json.loads(self.take("final",a)["text"])
            self.assertEqual(result["tags"],[str(i) for i in range(turn-3,turn+1)])
            self.assertTrue(result["memory"])
            self.assertEqual(result["tools"],mode!="chat")
        self.stop(self.proc)
        self.start()
        self.send(a,turn=8,prompt="recent probe 8",resume=True,sandboxed=True)
        self.take("ready",a)
        self.assertEqual(json.loads(self.take("final",a)["text"])["tags"],list("12345678"))

    def test_recent_turns_keep_complete_tool_exchanges(self):
        a = uuid.uuid4().hex
        for turn in range(1,5):
            self.send(a,turn=turn,prompt="request a read" if turn==2 else f"recent marker {turn}",
                      recentOnly=True)
            if turn==1:
                self.take("ready",a)
            if turn==2:
                req = self.take("approval",a)
                self.send(a,"answer",turn=turn,token=req["token"],approve=False)
            self.take("final",a)
        for turn,count in ((5,1),(6,0)):
            self.send(a,turn=turn,prompt=f"recent probe {turn}",recentOnly=True)
            result = json.loads(self.take("final",a)["text"])
            self.assertEqual((result["calls"],result["results"]),(count,count))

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

    def test_research_privacy_before_approval(self):
        a = uuid.uuid4().hex
        examples = [("web_search",dict(query="password=private-sample")),
                    ("search_papers",dict(query="api_key=private-sample")),
                    ("fetch_web_content",dict(requests=[dict(url="https://public.test/?token=private-sample",
                                                           prompt="read")]))]
        for turn,(name,args) in enumerate(examples,1):
            self.send(a,turn=turn,extras=["search_papers"],prompt="probe document "+json.dumps(
                dict(name=name,arguments=args)))
            if turn==1:
                self.take("ready",a)
            notice = self.take("research_blocked",a)
            self.assertNotIn("private-sample",json.dumps(notice))
            self.take("final",a)
        self.send(a,turn=4,prompt="probe document "+json.dumps(
            dict(name="web_search",arguments={"query":"example.org"})))
        req = self.take("approval",a)
        self.assertTrue(req["reviewReason"])
        self.send(a,"answer",turn=4,token=req["token"],approve=True,automatic=True)
        self.take("research_blocked",a)
        self.take("final",a)

    def test_public_fetch_executor(self):
        a = uuid.uuid4().hex
        for turn,path in enumerate(("redirect","private","mixed","loopback","loop","sensitive"),1):
            with self.subTest(path=path):
                args = dict(requests=[dict(url="https://public.test/"+path,prompt="Summarize")])
                self.send(a,turn=turn,prompt="probe document "+json.dumps(
                    dict(name="fetch_web_content",arguments=args)))
                if turn == 1:
                    self.take("ready",a)
                req = self.take("approval",a)
                self.assertTrue(req["reviewReason"])
                self.send(a,"answer",turn=turn,token=req["token"],approve=True)
                if turn==1:
                    self.take("online_used",a)
                self.assertEqual(self.take("activity",a)["failed"],path!="redirect")
                reply = self.take("final",a)["text"]
                if path=="redirect":
                    self.assertIn("public page marker",reply)
                    self.assertNotIn("hidden script",reply)
                elif path=="sensitive":
                    self.assertIn("sensitive",reply.lower())
                else:
                    self.assertIn("redirect" if path=="loop" else "public",reply.lower())

    def test_large_edit_requests_smaller_calls_before_approval(self):
        a = uuid.uuid4().hex
        for turn,key in enumerate(("new_text","old_text"),1):
            args = dict(path="index.html",new_text="small")
            args[key] = "a"*6001
            self.send(a,turn=turn,prompt="probe document "+json.dumps(dict(name="editor",arguments=args)))
            if turn==1:
                copy = Path(self.take("ready",a)["sandbox"])
            feedback = self.take("final",a)["text"]
            self.assertIn(key,feedback)
            self.assertIn("6000",feedback)
            self.assertIn("split",feedback.lower())
            self.assertFalse((copy/"index.html").exists())

    def test_editor_reports_exact_append_line_and_rejects_guessed_lines(self):
        a = uuid.uuid4().hex
        initial = "x"*5928+"\r\n"*36
        for turn,(args,failed) in enumerate([
                (dict(new_text=initial),False),
                (dict(insert_line=51,new_text="wrong"),True),
                (dict(old_text="stale",new_text="wrong"),True),
                (dict(insert_line=38,new_text="next part"),False)],1):
            args["path"] = "index.html"
            self.send(a,turn=turn,prompt="probe document "+json.dumps(dict(name="editor",arguments=args)))
            if turn==1:
                copy = Path(self.take("ready",a)["sandbox"])
            req = self.take("approval",a)
            self.send(a,"answer",turn=turn,token=req["token"],approve=True)
            activity = self.take("activity",a)
            self.assertEqual(activity["failed"],failed,activity)
            feedback = self.take("final",a)["text"]
            if turn==2:
                self.assertIn("51",activity["reason"])
                self.assertIn("38",activity["reason"])
            elif turn==3:
                self.assertIn("old_text",activity["reason"])
                self.assertNotIn(str(copy),activity["reason"])
                self.assertIn("read_files",feedback)
                self.assertIn("insert_line=38",feedback)
            else:
                self.assertIn("insert_line="+("38" if turn==1 else "39"),feedback)
            expected = initial+("\r\nnext part" if turn==4 else "")
            self.assertEqual((copy/"index.html").read_bytes(),expected.encode())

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

    def test_skill_loading_is_per_turn_approved_and_tool_free_in_chat(self):
        a = uuid.uuid4().hex
        skill = dict(name="review",description="Review-marker",instructions="Detailed-marker",mode="demand")
        self.send(a,mode="plan",skills=[skill],prompt="skill probe load")
        self.take("ready",a)
        req = self.take("approval",a)
        self.assertEqual((req["tool"],req["input"]),("load_skill",{"name":"review"}))
        self.send(a,"answer",token=req["token"],approve=True)
        self.assertFalse(self.take("activity",a)["failed"])
        self.assertTrue(json.loads(self.take("final",a)["text"])["instructions"])
        for turn,(skills,disabled,expected) in enumerate([
                ([skill],[],(True,False,True)),([],[],(False,False,False)),
                ([skill],["load_skill"],(False,False,False)),
                ([dict(skill,mode="always")],[],(False,True,False))],2):
            self.send(a,mode="plan",turn=turn,skills=skills,prompt="skill probe",disabled=disabled)
            data = json.loads(self.take("final",a)["text"])
            self.assertEqual((data["listed"],data["instructions"],data["loader"]),expected)
        for prefix,expected in [("",False),("/review ",True)]:
            b = uuid.uuid4().hex
            self.send(b,mode="chat",skills=[skill],prompt=prefix+"skill probe",streamText=False)
            self.take("ready",b)
            data = json.loads(self.take("final",b)["text"])
            self.assertEqual(data["instructions"],expected)
            self.assertFalse(data["loader"])

    def test_parent_cannot_bypass_load_skill_approval_in_assignment(self):
        a,parent = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(parent,delegate=True)
        self.take("ready",parent)
        self.take("final",parent)
        skill = dict(name="review",description="Review-marker",instructions="Detailed-marker",mode="demand")
        self.send(a,skills=[skill],parentId=parent,assignment=True,prompt="/review skill probe")
        self.take("ready",a)
        data = json.loads(self.take("final",a)["text"])
        self.assertFalse(data["instructions"])
        self.assertTrue(data["loader"])

    def test_expanded_tools_are_opt_in_and_follow_mode_and_shell_permissions(self):
        extras = ["project_map","run_tests","calculator","capture_window","rollback","search_papers"]
        a = uuid.uuid4().hex
        self.send(a,prompt="list offered tools",extras=extras)
        self.take("ready",a)
        offered = set(json.loads(self.take("final",a)["text"]))
        self.assertEqual(offered.intersection(extras),set(extras)-{"run_tests"})
        self.send(a,turn=2,prompt="list offered tools",mode="plan",extras=extras,allowShell=True,disabled=["calculator"])
        offered = set(json.loads(self.take("final",a)["text"]))
        self.assertEqual(offered.intersection(extras),{"project_map","capture_window","search_papers"})
        self.send(a,turn=3,prompt="list offered tools",extras=extras,allowShell=True)
        self.assertIn("run_tests",json.loads(self.take("final",a)["text"]))

    def test_new_tools_execute_only_after_approval(self):
        a = uuid.uuid4().hex
        (self.base/"example.py").write_text("def research_probe(): pass")
        for turn,(name,args,marker) in enumerate([
                ("project_map",{},"research_probe"),("calculator",{"expression":"7*8"},"56"),
                ("checkpoint",{},"checkpoint"),("rollback",{},"restored"),
                ("context_inspector",{},"window")],1):
            self.send(a,turn=turn,extras=[name],prompt="probe document "+json.dumps(dict(name=name,arguments=args)))
            if turn==1:
                copy = Path(self.take("ready",a)["sandbox"])
            req = self.take("approval",a)
            self.assertEqual(req["tool"],name)
            if name=="rollback":
                (copy/"example.py").write_text("changed")
            self.send(a,"answer",turn=turn,token=req["token"],approve=True)
            event = self.take("activity",a)
            reply = self.take("final",a)["text"]
            self.assertFalse(event["failed"],reply)
            self.assertIn(marker,reply)
        self.assertIn("research_probe",(copy/"example.py").read_text())

    def test_tool_consultation_uses_only_the_approved_question(self):
        a = uuid.uuid4().hex
        self.send(a,model="gemma4:12b",prompt="consult agent",extras=["agent_consult"],
                  peers=[{"agent":2,"model":"small-test"}],memory="private-marker")
        self.take("ready",a)
        req = self.take("approval",a)
        self.send(a,"answer",token=req["token"],approve=True)
        event = self.take("activity",a)
        reply = self.take("final",a)["text"]
        self.assertFalse(event["failed"],reply)
        self.assertIn("independent recommendation",reply)

    def test_capture_reaches_only_the_approved_vision_turn(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        for model,count in [("vision-test","1"),("text-test","0")]:
            a = uuid.uuid4().hex
            self.send(a,model=model,extras=["capture_window"],prompt="inspect shared frame")
            self.take("ready",a)
            req = self.take("approval",a)
            self.send(a,"answer",token=req["token"],approve=True,payload=dict(frames=[png],dimensions=[[1,1]]))
            self.assertFalse(self.take("activity",a)["failed"])
            self.assertEqual(self.take("final",a)["text"],count)
            self.send(a,model=model,extras=["capture_window"],turn=2,prompt="count shared frames")
            self.assertEqual(self.take("final",a)["text"],"0")

    def test_discovered_tools_match_the_model_request(self):
        a = uuid.uuid4().hex
        self.send(a, prompt="list offered tools",allowShell=True,delegate=True)
        self.take("ready", a)
        names = json.loads(self.take("final",a)["text"])
        catalog = self.online.get("tools", {})
        optional = {key for key,value in catalog.items() if value.get("optional")}
        self.assertIn("project_map",optional)
        self.assertEqual(sorted(set(catalog)-optional-{"delete_children","load_skill"}), names)
        self.assertIn("load_skill",catalog)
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

    def test_single_python_command_waits_for_approval_then_runs_once(self):
        a = uuid.uuid4().hex
        command = 'python -c "print(681 * 79)"'
        prompt = "probe document "+json.dumps(dict(name="run_commands",arguments=dict(commands=command)))
        self.send(a,prompt=prompt,model="qwen-test",allowShell=True)
        self.take("ready",a)
        req = self.take("approval",a)
        self.assertEqual(req["tool"],"run_commands")
        self.assertEqual(req["input"],{"commands":[command]})
        self.send(a,"answer",token=req["token"],approve=True)
        self.take("command",a)
        events = [self.inbox.get(timeout=12) for _ in range(2)]
        self.assertEqual({e["type"] for e in events},{"activity","command"},events)
        self.assertFalse(next(e for e in events if e["type"]=="activity")["failed"],events)
        self.assertEqual(self.take("final",a)["text"].count(str(681*79)),1)

    def test_invalid_single_commands_still_fail_closed(self):
        a = uuid.uuid4().hex
        for turn,args in enumerate([{"commands":"dir","cwd":"elsewhere"},{"commands":"  "},
                                    {"commands":["dir",42]}],1):
            prompt = "probe document "+json.dumps(dict(name="run_commands",arguments=args))
            self.send(a,prompt=prompt,turn=turn,allowShell=True)
            if turn==1:
                self.take("ready",a)
            self.assertIn("commands field",self.take("final",a)["text"])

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
                ("gemma4:12b",0,16380,32768), ("gemma4:12b",0,8192,16384),
                ("gemma4:12b",131072,16380,131072), ("large",0,16380,16384),
                ("limited",65536,16380,12288)]:
            a = uuid.uuid4().hex
            self.send(a, model=model, context=override, vram=vram, prompt="window probe")
            self.assertEqual(self.take("ready",a)["limit"],expected)
            self.assertEqual(self.take("final",a)["text"],str(expected))

    def test_adaptive_windows_consider_input_pressure_and_residency(self):
        for model,mode,free,chars,expected in [
                ("gemma4:12b","chat",14000,0,8192),
                ("gemma4:12b","act",14000,0,32768),
                ("gemma4:12b","plan",14000,83000,65536),
                ("gemma4:12b","act",1500,0,16384),
                ("gemma4:12b","plan",1500,0,16384),
                ("resident","chat",1500,0,32768)]:
            with self.subTest(model=model,mode=mode,free=free,chars=chars):
                a = uuid.uuid4().hex
                self.send(a,model=model,mode=mode,vram=16380,freeVram=free,modelBytes=7*2**30,
                          prompt="window probe",memory="x"*chars,streamText=False)
                self.assertEqual(self.take("ready",a)["limit"],expected)
                self.assertEqual(self.take("final",a)["text"],str(expected))

    def test_live_context_grows_shrinks_and_returns_to_auto(self):
        a = uuid.uuid4().hex
        self.send(a,model="gemma4:12b",prompt="retained marker",context=32768)
        first = self.take("ready",a)
        self.take("final",a)
        marker = Path(first["sandbox"])/"pending.txt"
        marker.write_text("pending edit")
        for turn,(choice,limit) in enumerate([(65536,65536),(8192,8192),(0,32768)],2):
            self.send(a,model="gemma4:12b",turn=turn,resume=True,sandboxed=True,
                      prompt="prompt probe",context=choice,profile=True)
            ready = self.take("ready",a)
            self.assertEqual(ready["limit"],limit)
            self.assertEqual(ready["sandbox"],first["sandbox"])
            self.take("first_text",a)
            reply = json.loads(self.take("final",a)["text"])
            self.assertEqual(reply["window"],limit)
            self.assertTrue(reply["prior"])
            self.assertEqual(marker.read_text(),"pending edit")

    def test_context_change_applies_before_manual_compression(self):
        a = uuid.uuid4().hex
        self.send(a,context=32768)
        self.take("ready",a)
        self.take("final",a)
        self.send(a,"compact",turn=2,resume=True,sandboxed=True,context=16384,profile=True)
        self.assertEqual(self.take("ready",a)["limit"],16384)
        self.assertEqual(self.take("compression",a)["phase"],"started")
        self.take("compacted",a)

    def test_switch_model_in_place_recomputes_limits_and_keeps_context(self):
        a = uuid.uuid4().hex
        self.send(a,model="vision-test",prompt="retained marker",profile=True)
        ready = self.take("ready",a)
        self.assertTrue(ready["vision"])
        self.take("first_text",a)
        self.take("final",a)
        marker = Path(ready["sandbox"])/"still-here.txt"
        marker.write_text("unmerged")
        for turn,model,limit in [(2,"small-test",8192),(3,"vision-test",32768)]:
            self.send(a,turn=turn,resume=True,sandboxed=True,model=model,prompt="prompt probe",profile=True)
            changed = self.take("ready",a)
            self.assertEqual(changed["sandbox"],ready["sandbox"])
            self.assertEqual(changed["limit"],limit)
            self.assertEqual(changed["vision"],model=="vision-test")
            self.take("first_text",a)
            reply = json.loads(self.take("final",a)["text"])
            self.assertTrue(reply["prior"])
            self.assertEqual(reply["window"],limit)
            self.assertEqual(marker.read_text(),"unmerged")

    def test_text_only_switch_omits_historical_images_without_losing_them(self):
        a = uuid.uuid4().hex
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        self.send(a,model="vision-test",attachments=[dict(name="a.png",image="data:image/png;base64,"+png)])
        self.take("ready",a)
        self.take("final",a)
        for turn,model,count in ((2,"text-test","0"),(3,"vision-test","1")):
            self.send(a,turn=turn,model=model,resume=True,sandboxed=True,prompt="count shared frames")
            self.assertEqual(self.take("final",a)["text"],count)

    def test_turn_generation_metrics_cover_multiple_model_calls(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="request a read",profile=True)
        self.take("ready",a)
        usage = self.take("usage",a)
        self.assertEqual(usage["stats"]["output"],6)
        req = self.take("approval",a)
        self.send(a,"answer",token=req["token"],approve=False)
        self.take("first_text",a)
        usage = self.take("usage",a)
        self.assertEqual(usage["used"],11)
        stats = usage["stats"]
        self.assertEqual((stats["calls"],stats["input"],stats["output"]),(2,10,12))
        self.assertEqual((stats["decodeMs"],stats["promptMs"],stats["loadMs"]),(500,200,100))
        self.take("final",a)

    def test_chat_lightens_prompt_and_switches_back_without_losing_history(self):
        a = uuid.uuid4().hex
        def probe(turn,mode,prompt="prompt probe"):
            self.send(a,model="gemma4:12b",mode=mode,turn=turn,prompt=prompt,vram=16380,
                      streamText=False,resume=turn>1)
            if turn==1:
                self.take("ready",a)
            return self.take("final",a)["text"]
        probe(1,"chat","retained marker")
        chat = json.loads(probe(2,"chat"))
        act = json.loads(probe(3,"act"))
        back = json.loads(probe(4,"chat"))
        self.assertTrue(chat["prior"] and act["prior"] and back["prior"])
        self.assertEqual((chat["tools"],back["tools"]),(0,0))
        self.assertGreater(act["tools"],0)
        self.assertGreater(chat["size"],0)
        self.assertLess(max(chat["size"],back["size"]),act["size"]//2)
        self.assertEqual([x["window"] for x in (chat,act,back)],[8192,32768,32768])

    def test_foreground_gets_slot_before_background_memory(self):
        a,b = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(a,prompt="hold inference")
        self.take("ready",a)
        self.take("generating")
        self.send(a,"summarize",exchange={"request":"measure memory","answer":"done"})
        self.send(b)
        self.take("ready",b)
        self.take("final",a)
        self.take("final",b)
        self.take("memory_started")
        self.assertIn("text",self.take("summary",a))

    def test_deleted_chat_drops_queued_memory_before_inference(self):
        a,b = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(a)
        self.take("ready",a)
        self.take("final",a)
        self.send(b,prompt="hold inference")
        self.take("ready",b)
        self.take("generating")
        self.send(a,"summarize",exchange={"request":"measure memory","answer":"done"})
        self.send(a,"delete")
        self.take("deleted",a)
        self.take("final",b)
        self.send(b,turn=2)
        self.take("final",b)

    def test_cancel_queued_inference_releases_next_turn(self):
        a,b = uuid.uuid4().hex,uuid.uuid4().hex
        self.send(a,prompt="hold inference")
        self.take("ready",a)
        self.take("generating")
        self.send(b,profile=True,prompt="hold inference")
        self.take("ready",b)
        self.assertTrue(self.take("queue",b)["waiting"])
        self.send(b,"cancel")
        self.take("cancelled",b)
        self.take("final",a)
        self.send(b,turn=2)
        self.take("final",b)

    def test_sdk_automatic_compaction_waits_for_foreground_inference(self):
        a,b = uuid.uuid4().hex,uuid.uuid4().hex
        for turn in range(1,4):
            self.send(b,turn=turn,model="small-test",mode="chat",streamText=False,
                      prompt="Study the sample carefully. "*150)
            if turn==1:
                self.take("ready",b)
            self.take("final",b)
        self.send(a,prompt="hold inference")
        self.take("ready",a)
        self.take("generating")
        self.send(b,turn=4,model="small-test",mode="chat",streamText=False,profile=True,
                  prompt="Study the sample carefully. "*150)
        self.assertEqual(self.take("compression",b)["phase"],"started")
        self.assertTrue(self.take("queue",b)["waiting"])
        # The SDK can finish flushing A's transcript after B gets its slot.
        events = []
        while len(events)<5:
            event = self.inbox.get(timeout=12)
            if event["type"]!="usage":
                events.append((event["id"],event["type"],event.get("phase")))
        self.assertCountEqual(events,[(a,"final",None),(b,"queue",None),(b,"compression","completed"),
                                      (b,"first_text",None),(b,"final",None)])

    def test_auto_does_not_recompress_the_same_file_on_short_followups(self):
        a = uuid.uuid4().hex
        (self.base/"example.txt").write_text("some code sample here.\n"*980)
        phases = []
        for turn in range(1,9):
            self.send(a,turn=turn,model="gemma4:12b",mode="act",resume=turn>1,
                      vram=16380,freeVram=775,modelBytes=8021618941,used=4500 if turn>1 else 0,
                      prompt="request a read" if turn==2 else "What is the current status?")
            while True:
                event = self.inbox.get(timeout=12)
                if event["type"]=="approval":
                    self.send(a,"answer",turn=turn,token=event["token"],approve=True)
                elif event["type"]=="activity":
                    self.assertFalse(event["failed"])
                elif event["type"]=="compression":
                    phases.append(event["phase"])
                elif event["type"]=="final":
                    break
                else:
                    self.assertIn(event["type"],["ready","usage"],event)
        self.assertEqual(phases,["started","completed"])

    def test_public_text_can_stream_in_every_mode(self):
        for mode in ["act","plan","chat"]:
            a = uuid.uuid4().hex
            self.send(a,prompt="visual stream test",mode=mode,streamText=True)
            self.take("ready",a)
            self.assertEqual(self.take("delta",a)["text"],"First sentence. More")
            self.assertEqual(self.take("delta",a)["text"]," words.")
            self.assertEqual(self.take("final",a)["text"],"First sentence. More words.")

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

    def test_unchanged_early_compression_does_not_retry_on_each_short_turn(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="hi")
        self.take("ready",a)
        self.take("final",a)
        self.send(a,turn=2,resume=True,used=26300,prompt="ok")
        self.assertEqual(self.take("compression",a)["phase"],"started")
        self.assertEqual(self.take("compression",a)["phase"],"unchanged")
        self.take("final",a)
        for turn in (3,4):
            self.send(a,turn=turn,resume=True,used=26300+turn*20,prompt="ok")
            self.take("final",a)
        self.send(a,"compact",turn=5,resume=True)
        self.assertEqual(self.take("compression",a)["phase"],"started")
        self.take("compacted",a)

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
            if turn==1:
                self.take("online_used",a)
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
        self.take("online_used",a)
        self.assertTrue(self.take("activity", a)["failed"])
        self.assertEqual(self.take("final", a)["text"], "Search calls 1. No results.")

    def test_batch_lookup_before_edit_already_needs_review(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="paired research and edit")
        folder = Path(self.take("ready",a)["sandbox"])
        lookup = self.take("approval",a)
        self.assertEqual(lookup["tool"],"web_search")
        self.send(a,"answer",token=lookup["token"],approve=True,automatic=True)
        edit = self.take("approval",a)
        self.assertIn("queued",edit["reviewReason"])
        self.send(a,"answer",token=edit["token"],approve=False)
        self.take("online_used",a)
        self.take("sources",a)
        self.take("activity",a)
        self.take("final",a)
        self.assertFalse((folder/"queued.txt").exists())

    def test_online_research_forces_shell_review_across_turns(self):
        a = uuid.uuid4().hex
        self.send(a,prompt="probe document "+json.dumps(dict(name="search_papers",
                  arguments={"query":"weather"})),extras=["search_papers"],allowShell=True)
        self.take("ready",a)
        req = self.take("approval",a)
        self.send(a,"answer",token=req["token"],approve=True,automatic=True)
        self.take("online_used",a)
        self.take("sources",a)
        self.assertFalse(self.take("activity",a)["failed"])
        self.take("final",a)
        self.send(a,turn=2,prompt="request shell",allowShell=True)
        req = self.take("approval",a)
        self.assertIn("online",req["reviewReason"])
        self.send(a,"answer",turn=2,token=req["token"],approve=False)
        self.take("final",a)

    def test_fetch_protects_edits_and_stale_auto_approval_cannot_write(self):
        a = uuid.uuid4().hex
        args = dict(requests=[dict(url="https://public.test/",prompt="read")])
        self.send(a,prompt="probe document "+json.dumps(dict(name="fetch_web_content",arguments=args)))
        folder = Path(self.take("ready",a)["sandbox"])
        self.send(a,"answer",token=self.take("approval",a)["token"],approve=True)
        self.take("online_used",a)
        self.take("activity",a)
        self.take("final",a)
        self.send(a,turn=2,prompt="write test protected.txt")
        req = self.take("approval",a)
        self.assertIn("online",req["reviewReason"])
        self.send(a,"answer",turn=2,token=req["token"],approve=True,automatic=True)
        self.assertTrue(self.take("activity",a)["failed"])
        retry = self.take("approval",a)
        self.assertNotEqual(req["token"],retry["token"])
        self.send(a,"answer",turn=2,token=retry["token"],approve=False)
        self.take("final",a)
        self.assertFalse((folder/"protected.txt").exists())
        self.send(a,turn=3,prompt="write test protected.txt")
        manual = self.take("approval",a)
        self.send(a,"answer",turn=3,token=manual["token"],approve=True,automatic=False)
        self.assertFalse(self.take("activity",a)["failed"])
        self.take("final",a)
        self.assertEqual((folder/"protected.txt").read_text(),"private change")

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
