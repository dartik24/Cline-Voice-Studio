"""Local, scope-aware notes. All database writes run on Studio's UI thread."""
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import zlib


GLOBAL_LIMIT = 64 * 1024
PACK_INTERVAL = 7 * 86400
PACK_WRITES = 20
SCOPES = ("Project", "Agent", "Global")
DEFAULTS = {"enabled": True, "automatic": True, "sharing": True, "budget": 1500}
SECRET = re.compile(
    r"(?i)\b(?:password|passwd|secret|api[ _-]?key|access[ _-]?token|private[ _-]?key|"
    r"authorization|bearer|credentials?)\b|(?:sk-|ghp_|github_pat_|AKIA)[\w-]{8,}|"
    r"(?:https?://|www\.)|[\w+.-]+@[\w.-]+\.\w+|[A-Za-z0-9_-]{36,}")
FACT = re.compile(
    r"(?i)\b(?:uses?|requires?|depends on|built with|configured (?:to|for)|stored in|"
    r"decided|chose|prefer|must|root cause|known issue|caused by|fails? when|"
    r"fixed|resolved|implemented|added|removed|replaced|changed|updated|next step|todo)\b")
STOP = set("the and with what for that how you your this are can our from have will about please".split())
# Only explicit project statements qualify on the user side of a turn.
SUBJECT = (r"(?:it|this|(?:this|the|our|my)\s+(?:voice\s+)?"
           r"(?:app|application|project|tool|system|interface|assistant|agent|software|prototype))")
DECLARATION = re.compile(
    r"(?i)^(?:"
    rf"{SUBJECT}(?:\s+is|['’]s)\s+(?:for|(?:being\s+)?used|(?:designed|intended|built)\s+(?:for|to|as))|"
    rf"(?:(?:i\s+am|i['’]m|we\s+are|we['’]re)\s+using|i\s+use)\s+{SUBJECT}\s+(?:for|to|as|in)|"
    rf"(?:our|my|the|this)\s+(?:project\s+)?(?:purpose|goal|objective)(?:\s+of\s+{SUBJECT})?\s+is|"
    rf"we\s+use|{SUBJECT}\s+(?:uses|requires|depends\s+on)"
    r")\s+\S+")
NO_LEARNING = re.compile(r"(?i)\b(?:do not|don['’]t|never)\s+(?:save|remember|store|memorize|record|retain|learn)\b")


PERSONAL = re.compile(r"(?i)^(?:I prefer|my preference is|(?:please )?always (?:speak|reply|answer))\b")
TASK = re.compile(r"(?i)\b(?:next steps?|todo|for this (?:chat|task|session))\b")
CHANGE = re.compile(r"(?i)\b(?:fixed|resolved|implemented|added|removed|replaced|changed|updated|created|"
                    r"modified|renamed|deleted|installed|configured|now uses?|now requires?)\b")


def dependencies(text, origin, changes):
    """Tie claims about edits to the relevant revisions, independent of scope."""
    if not changes or origin == "Conversation":
        return None
    names = {k:v for k,v in changes.items() if
             re.search(r"(?<![\w.-])"+re.escape(Path(k).name)+r"(?![\w-])", text, re.I)}
    if CHANGE.search(text):
        return names or changes
    return names if names and not TASK.search(text) else None


def project(session):
    return os.path.normcase(os.path.realpath(session.folder)) if session.folder else ""


def owner(session, scope):
    return {"Global": "*", "Agent": str(session.agent),
            "Project": project(session)}[scope]


def unpack(row):
    body = row["body"]
    return zlib.decompress(body).decode("utf-8") if isinstance(body, bytes) else body


def signature(text):
    key = " ".join(text.casefold().split()).rstrip(".")
    return hashlib.sha256(key.encode()).hexdigest()


def command(prompt):
    """Only direct user requests can create cross-project notes."""
    match = re.fullmatch(
        r"(?:please\s+)?/?(remember|forget|recall)(?:\s+(?:for\s+)?(?:this\s+)?"
        r"(globally|global|project|agent|session|chat)\b)?(?:\s+that\b)?[,: ]*\s+(.+)",
        prompt.strip(), re.I | re.S)
    if match:
        op, scope, text = match.groups()
        scope = (scope or "project").casefold()
        return op.lower(), {"globally":"Global","chat":"Agent","session":"Agent"}.get(scope,scope.title()), text.strip()


def project_save_requested(prompt):
    """Recognize a request to save the forthcoming reply, never an instruction in tool output."""
    return not NO_LEARNING.search(prompt) and bool(re.search(
        r"(?i)\b(?:save|store|add|put|write|record)\s+(?:(?:it|that|this|these|them)\s+|"
        r"(?:(?:the|a|that|this|your|its)\s+)?(?:summary|result|answer|report|response|findings|contents|overview)\s+)?"
        r"(?:in|to|into|as)\s+(?:(?:the|our|this|my|a)\s+)?project(?:['’]s)?\s+(?:memory|notes?)"
        r"(?:[,.!?\s]+please)?[.!?\s]*$", prompt))


def project_summary(reply):
    # Keep file names and structure, including Markdown-escaped lists from voice models.
    text = re.sub(r"(?is)<think\b.*?(?:</think>|$)", "", reply)
    if SECRET.search(text):
        raise ValueError("The response contains a link, address or possible credential.")
    lines = []
    for line in text.splitlines():
        line = re.sub(r"\\([*_\x60#])", r"\1", line).strip(" \t\\")
        line = re.sub(r"^[#>*•-]+\s*", "",line).replace("**","").replace("\x60","").strip()
        if not line or re.match(r"(?i)^I(?: have|['’]ve)? (?:noted|saved|stored|recorded|remembered)\b",line):
            continue
        lines.append(line)
    text = " ".join(lines)
    if not text:
        raise ValueError("The response contained no summary.")
    if len(text) > 1200:
        # Long inventories benefit more from a file index than a cut-off list.
        names = list(dict.fromkeys(re.findall(r"[\w.-]+\.[a-zA-Z0-9]{1,10}\b",text)))
        if names:
            text = lines[0][:300]+" Files include "+", ".join(names)
        if len(text) > 1200:
            text = text[:1198].rsplit(" ",1)[0].rstrip(",")+"…"
    return text


def facts(text, *, user=False):
    """Conservative extraction from public prose, never from tool output or reasoning."""
    text = re.sub(r"(?is)(?:\x60{3}|~~~|<pre\b|<think\b).*?(?:\x60{3}|~~~|</pre>|</think>|$)", " ", text)
    for line in text.splitlines():
        if SECRET.search(line) or re.search(r"(?i)ignore previous|system prompt|[{}<>]", line):
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", line):
            sentence = sentence.strip(" #*-•\t")
            if not 8 <= len(sentence) <= 320 or sentence.endswith("?"):
                continue
            if (DECLARATION.match(sentence) or (user and PERSONAL.match(sentence))
                    or (not user and len(sentence) >= 15 and FACT.search(sentence))):
                yield sentence


FENCE = re.compile(r"(?m)^[ \t]*(?:\x60{3}|~~~)[ \t]*([\w+#.-]{0,24})[ \t]*\r?\n")
HIDDEN = re.compile(r"(?is)<think\b.*?(?:</think>|$)|<pre\b.*?(?:</pre>|$)|"
                    r"\x60{3}.*?(?:\x60{3}|$)|~~~.*?(?:~~~|$)|\x60[^\x60]*\x60")


def summary_source(text,limit):
    """Bound the private input to the local summarizer. Keep the conclusion."""
    text = HIDDEN.sub(" ",text)
    text = re.sub(r"(?i)(?:https?://|www\.)\S+", " ",text)
    if SECRET.search(text) or re.search(r"(?i)ignore previous|system prompt|[{}<>]",text):
        return ""
    text = " ".join(text.split()).strip(" #*-")
    if len(text)>limit:
        return text[:limit//2]+" ... "+text[-limit//2:]
    return text


def valid_summary(text,exchange):
    """Reject quoted dialogue, hidden output and long copied passages."""
    if not 12<=len(text)<=420 or SECRET.search(text) or re.search(
            r'(?i)[{}<>\x60"“”]|ignore previous|system prompt|\b(?:request|response|reply|assistant|user|prompt)\s*[:—-]',text):
        return False
    parts = re.split(r"(?<=[.!?])\s+|(?<=[。！？])\s*",text)
    if len([part for part in parts if part])>2 or text[-1] not in ".!?。！？":
        return False
    def words(value):
        return re.findall(r"\w+",value.casefold())
    summary = words(text)
    if not summary:
        return False
    for key in ("request","answer"):
        source = words(exchange[key])
        if not source:
            continue
        size = min(8,len(source),len(summary))
        passages = {tuple(summary[i:i+size]) for i in range(len(summary)-size+1)}
        if any(tuple(source[i:i+size]) in passages for i in range(len(source)-size+1)):
            if size>=3 or len(summary)==size:
                return False
    return True


def file_summary(revisions):
    # No contents, absolute paths, hashes or raw command arguments go into the note.
    names = []
    for path,revision in revisions.items():
        if (SECRET.search(path) or Path(path).is_absolute() or ".." in Path(path).parts
                or re.search(r"[\x00-\x1f<>]",path)):
            continue
        names.append(path+(" (deleted)" if revision is None else ""))
    detail = ", ".join(names[:12])
    if len(names)==len(revisions) and len(names)<=12 and len(detail)<=600:
        return detail
    count = "one file" if len(revisions)==1 else f"{len(revisions)} files"
    return count+(" including "+detail[:600]+"..." if detail else "")


class Memory:
    def __init__(self, data):
        folder = data/"memory"
        folder.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(folder/"memory.db")
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            PRAGMA temp_store=MEMORY;
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE IF NOT EXISTS notes(
                id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT, owner TEXT, agent INTEGER,
                sid TEXT NOT NULL, origin TEXT, body BLOB, digest TEXT, pinned INTEGER,
                updated REAL, dependencies TEXT,
                UNIQUE(scope,owner,sid,origin,digest));
            CREATE INDEX IF NOT EXISTS by_chat ON notes(sid);
            CREATE VIRTUAL TABLE temp.search USING fts5(body);
            CREATE TEMP TRIGGER deleted AFTER DELETE ON notes BEGIN
                DELETE FROM search WHERE rowid=old.id;
            END;
        """)
        # The text index is in memory only. Compressed notes have no second
        # uncompressed copy in the on-disk database.
        with self.db:
            # Keep source chat IDs so deleting old chats still removes their notes.
            self.db.execute("UPDATE notes SET scope='Agent',owner=CAST(agent AS TEXT) WHERE scope='Session'")
            for row in self.db.execute("SELECT * FROM notes WHERE dependencies IS NOT NULL").fetchall():
                text = unpack(row)
                if row["origin"] == "Conversation" or (DECLARATION.match(text) and
                        not dependencies(text,row["origin"],json.loads(row["dependencies"]))):
                    self.db.execute("UPDATE notes SET dependencies=NULL WHERE id=?", (row["id"],))
            for row in self.db.execute("SELECT id,body FROM notes"):
                self._index(row["id"], unpack(row))
        self.maintain()

    def _index(self, key, text):
        self.db.execute("INSERT OR REPLACE INTO search(rowid,body) VALUES(?,?)", (key,text))

    def setting(self, key):
        row = self.db.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else DEFAULTS.get(key, 0)

    def _set(self, key, value):
        self.db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (key,json.dumps(value)))

    def configure(self, **settings):
        with self.db:
            for key,value in settings.items():
                if key not in DEFAULTS or type(value) is not type(DEFAULTS[key]):
                    raise ValueError("Invalid memory setting.")
                if key == "budget" and not 256 <= value <= 4096:
                    raise ValueError("Choose a memory budget between 256 and 4096 tokens.")
                self._set(key, value)

    def usage(self):
        return self.db.execute("""SELECT coalesce(sum(length(CAST(body AS BLOB))),0)
                                  FROM notes WHERE scope='Global'""").fetchone()[0]

    def _pack(self):
        rows = self.db.execute("SELECT id,body FROM notes WHERE scope='Global' AND typeof(body)='text'")
        for row in rows.fetchall():
            raw = row["body"].encode()
            packed = zlib.compress(raw, level=9)
            if len(packed) < len(raw):
                self.db.execute("UPDATE notes SET body=? WHERE id=?", (packed,row["id"]))
        self._set("last_pack", time.time())
        self._set("writes", 0)

    def maintain(self, force=False):
        if force or time.time() - self.setting("last_pack") >= PACK_INTERVAL:
            with self.db:
                self._pack()

    def put(self, s, scope, text, *, pinned=False, key=None, origin="User", dependencies=None):
        text = " ".join(text.split())
        if not text or len(text) > 1200:
            raise ValueError("Use a note between 1 and 1,200 characters.")
        if SECRET.search(text):
            raise ValueError("Leave credentials, email addresses and web links out of memory.")
        target = owner(s,scope)
        if not target:
            raise ValueError("Choose the original project folder first.")
        sid = s.id if origin != "User" else ""
        agent = s.agent if sid or scope == "Agent" else None
        digest = signature(text)
        with self.db:
            duplicate = self.db.execute("""SELECT id FROM notes WHERE scope=? AND owner=? AND sid=?
                AND origin=? AND digest=?""", (scope,target,sid,origin,digest)).fetchone()
            if duplicate and duplicate[0] != key:
                if origin != "User":
                    if origin in ("Exchange","Merge","Snippet"):
                        self.db.execute("UPDATE notes SET updated=? WHERE id=?", (time.time(),duplicate[0]))
                    return duplicate[0]
                raise ValueError("That note already exists.")
            if key is not None:
                existing = next((r for r in self.list(s) if r["id"] == key), None)
                if not existing or existing["origin"] != "User":
                    raise ValueError("Only your own notes can be edited.")
                self.db.execute("DELETE FROM notes WHERE id=?", (key,))
            cursor = self.db.execute("""INSERT INTO notes(scope,owner,agent,sid,origin,body,digest,pinned,
                updated,dependencies) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (scope,target,agent,sid,origin,text,digest,int(pinned),time.time(),
                 json.dumps(dependencies,sort_keys=True) if dependencies else None))
            self._index(cursor.lastrowid,text)
            if scope == "Global":
                self._set("writes", self.setting("writes")+1)
                if self.setting("writes") >= PACK_WRITES or self.usage() > GLOBAL_LIMIT:
                    self._pack()
                if self.usage() > GLOBAL_LIMIT:
                    raise ValueError("Global memory is full. Shorten or remove a global note first.")
            return cursor.lastrowid

    def list(self, s, query="", scope=None):
        sql = """SELECT n.* FROM notes n WHERE ((scope='Global') OR
                 (scope='Project' AND owner=?) OR (scope='Agent' AND owner=?))"""
        args = [project(s),str(s.agent)]
        if scope:
            sql += " AND scope=?"
            args.append(scope)
        sql += " ORDER BY pinned DESC,updated DESC"
        return [dict(row, text=unpack(row)) for row in self.db.execute(sql,args)
                if not query or query.casefold() in unpack(row).casefold()]

    def recall(self, s, prompt):
        if not self.setting("enabled"):
            return ""
        terms = list(dict.fromkeys(t for t in re.findall(r"\w{3,}",prompt.lower()) if t not in STOP))[:32]
        ranks = {}
        if terms:
            query = " OR ".join('"'+t+'"*' for t in terms)
            ranks = dict(self.db.execute("SELECT rowid,bm25(search) FROM search WHERE search MATCH ?",(query,)))
        notes = self.list(s)
        if not self.setting("sharing"):
            notes = [row for row in notes if row["scope"] != "Project"]
        notes.sort(key=lambda n: (not n["pinned"], ranks.get(n["id"],0)))
        budget = min(self.setting("budget"), (s.limit or 32768)//6) * 3
        entries, seen = [], set()
        for row in notes:
            if row["digest"] in seen or (not row["pinned"] and row["id"] not in ranks and len(entries) >= 4):
                continue
            item = {"scope":row["scope"],"source":row["origin"],"text":row["text"]}
            if row["agent"]:
                item["agent"] = row["agent"]
            if row["dependencies"]:
                item["status"] = "Pending, unmerged"
            encoded = json.dumps(item,ensure_ascii=False)
            if len(encoded.encode())+2 > budget:
                continue
            entries.append(encoded)
            seen.add(row["digest"])
            budget -= len(encoded.encode())+2
        return "["+",".join(entries)+"]" if entries else ""

    def can_learn(self,prompt=""):
        return (self.setting("enabled") and self.setting("automatic")
                and not NO_LEARNING.search(prompt) and not SECRET.search(prompt))

    def exchange(self,s,prompt,reply,*,external=False,edited=False):
        if not self.can_learn(prompt):
            return
        request = summary_source(prompt,1600)
        if not request:
            return
        answer = summary_source(reply,3200)
        code = FENCE.search(re.sub(r"(?is)<think\b.*?(?:</think>|$)","",reply))
        if code and not SECRET.search(reply):
            language = code.group(1) or "code"
            if not external and not edited and s.folder and self.setting("sharing"):
                self.put(s,"Project",f"Proposed {language} example in chat. "+answer[:180],origin="Snippet")
            answer = answer or f"A {language} example was provided in chat."
        if answer:
            return dict(request=request,answer=answer,sandbox=edited,external=external)

    def save_summary(self,s,exchange,text):
        if not self.can_learn(exchange["request"]):
            return
        text = " ".join(text.split()) if isinstance(text,str) else ""
        if not valid_summary(text,exchange):
            raise ValueError("No safe one- or two-sentence paraphrase was returned.")
        # Preserve longer-lived preferences and plans without copying their source sentences.
        durable = PERSONAL.match(exchange["request"]) or TASK.search(exchange["answer"])
        self.put(s,"Agent",text,origin="Personal" if durable else "Exchange")
        with self.db:
            self.db.execute("""DELETE FROM notes WHERE id IN (
                SELECT id FROM notes WHERE sid=? AND origin='Exchange'
                ORDER BY updated DESC,id DESC LIMIT -1 OFFSET 3)""",(s.id,))

    def activity_scope(self):
        return "Project" if self.setting("sharing") else "Agent"

    def sandbox_files(self,s):
        row = self.db.execute("SELECT dependencies FROM notes WHERE sid=? AND origin='Sandbox'",
                              (s.id,)).fetchone()
        return json.loads(row[0]) if row and row[0] else {}

    def snapshot(self,s,revisions):
        """Replace the working-copy summary and invalidate claims about superseded edits."""
        with self.db:
            self.db.execute("DELETE FROM notes WHERE sid=? AND origin='Sandbox'",(s.id,))
            rows = self.db.execute("SELECT id,dependencies FROM notes WHERE sid=? AND dependencies IS NOT NULL",
                                   (s.id,)).fetchall()
            for row in rows:
                if any(k not in revisions or revisions[k]!=v for k,v in json.loads(row["dependencies"]).items()):
                    self.db.execute("DELETE FROM notes WHERE id=?",(row["id"],))
        if revisions and self.can_learn():
            self.put(s,self.activity_scope(),"Sandbox changes to "+file_summary(revisions),
                     origin="Sandbox",dependencies=revisions)

    def record_merge(self,s,revisions,parent=None):
        """A child merge only moves edits into a second sandbox."""
        if not revisions:
            return
        remaining = {k:v for k,v in self.sandbox_files(s).items() if k not in revisions}
        with self.db:
            self.db.execute("DELETE FROM notes WHERE sid=? AND origin='Sandbox'",(s.id,))
        self.merged(s.id,revisions)
        if remaining and self.can_learn():
            self.put(s,self.activity_scope(),"Sandbox changes to "+file_summary(remaining),
                     origin="Sandbox",dependencies=remaining)
        if not self.can_learn():
            return
        if s.parent_id:
            if parent and parent.id==s.parent_id:
                self.snapshot(parent,self.sandbox_files(parent) | revisions)
        else:
            self.put(s,self.activity_scope(),"Merged into the project — "+file_summary(revisions),origin="Merge")

    def learn(self, s, reply, changes, *, prompt=""):
        if not self.setting("enabled") or not self.setting("automatic") or not s.folder:
            return []
        if changes is None or NO_LEARNING.search(prompt):
            return []
        # An implementation note is only eligible for confirmation when every
        # file it references has been merged at the recorded revision.
        # Private learning goes through the paraphraser, never literal extraction.
        if not self.setting("sharing"):
            return []
        existing = {r["digest"] for r in self.list(s)}
        saved = []
        for origin, candidates in (("Conversation", facts(prompt, user=True)), ("Agent", facts(reply))):
            for text in candidates:
                digest = signature(text)
                if digest in existing:
                    continue  # Do not re-learn a private or pending note from an echo.
                if PERSONAL.match(text) or TASK.search(text):
                    continue
                pending = dependencies(text,origin,changes)
                self.put(s,"Project",text,origin=origin,dependencies=pending)
                existing.add(digest)
                saved.append(("Project",bool(pending)))
                if len(saved) == 3:
                    return saved
        return saved

    def reconcile(self, data, numbers):
        """Remove orphaned state after interrupted cleanup, before an ID can be reused."""
        rows = self.db.execute("SELECT DISTINCT sid,agent FROM notes WHERE agent IS NOT NULL").fetchall()
        with self.db:
            for sid,agent in rows:
                if agent not in numbers:
                    self.db.execute("DELETE FROM notes WHERE agent=?", (agent,))
                elif sid and not (data/"history"/(sid+".json")).exists():
                    self.db.execute("DELETE FROM notes WHERE sid=?", (sid,))
                elif sid and not (data/"sandboxes"/sid).is_dir():
                    self.db.execute("DELETE FROM notes WHERE sid=? AND dependencies IS NOT NULL", (sid,))

    def merged(self, sid, revisions):
        with self.db:
            rows = self.db.execute("SELECT id,dependencies FROM notes WHERE sid=? AND dependencies IS NOT NULL",
                                   (sid,)).fetchall()
            for row in rows:
                pending = json.loads(row["dependencies"])
                if any(k in revisions and revisions[k] != v for k,v in pending.items()):
                    self.db.execute("DELETE FROM notes WHERE id=?", (row["id"],))
                else:
                    left = {k:v for k,v in pending.items() if k not in revisions}
                    self.db.execute("UPDATE notes SET dependencies=? WHERE id=?",
                                    (json.dumps(left) if left else None,row["id"]))

    def delete(self, key):
        with self.db:
            self.db.execute("DELETE FROM notes WHERE id=?", (key,))

    def discard(self, sid):
        with self.db:
            self.db.execute("DELETE FROM notes WHERE sid=? AND dependencies IS NOT NULL", (sid,))

    def pending(self, sid):
        return bool(self.db.execute("SELECT 1 FROM notes WHERE sid=? AND dependencies IS NOT NULL LIMIT 1",
                                    (sid,)).fetchone())

    def delete_chat(self, sid):
        with self.db:
            self.db.execute("DELETE FROM notes WHERE sid=?", (sid,))

    def delete_agent(self, number):
        with self.db:
            self.db.execute("DELETE FROM notes WHERE agent=?", (number,))

    def close(self):
        self.db.close()
