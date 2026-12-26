"""chat.py — an agent's conversation as chat items, read from the agent's own files (nothing asked of it).

The agentmux app draws these; agentmuxd follows the files and sends each new or changed item. Claude Code
writes its transcript a content block at a time (a tool call, a piece of text, a tool's result each on a
line of its own), so a turn shows as it happens, block by block.

An item is a dict with "id" and "kind":
  user      {"text", "images": n, "ts"}                  your prompt
  text      {"text", "model", "ts"}                      the agent's answer (Markdown)
  thinking  {"text"}                                     its reasoning ("" when the agent keeps it to itself)
  tool      {"name", "input", "result", "error", "ts"}   a tool call; "result" None until it has one; "background"
                                                         True while an agent or command it started runs on by itself
  divider   {"text"}                                     a compaction, a turn's length, a command you ran
Reader.feed(line) returns [(op, item)] with op "add" or "update" (a tool call getting its result).
Reader.context is the context's size after the newest answer (input + cache tokens), "model" its model."""
import glob, json, os, re, time
from datetime import datetime

import lib


def _ts(d):
    try:
        return datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return time.time()


def _result_text(content):
    """A tool result's text: a string, or blocks of text (images counted)."""
    if isinstance(content, str):
        return content
    out, images = [], 0
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            out.append(b.get("text", ""))
        elif isinstance(b, dict) and b.get("type") == "image":
            images += 1
    return "\n".join(out) + (f"\n[{images} image{'s' * (images > 1)}]" if images else "")


def _duration(ms):
    s = int(ms / 1000)
    return f"{s}s" if s < 60 else f"{s // 60}m {s % 60:02d}s" if s < 3600 else f"{s // 3600}h {s % 3600 // 60:02d}m"   # (as agentchat.lasted)


# Claude Code's word that something it left running is done (an agent, a command), written as if you had said it
OUTPUT = re.compile(r"[Oo]utput is being written to: (/\S+\.output)")
NOTICE = re.compile(r"<task-notification>(.*?)</task-notification>", re.S)
SIGNALLED = re.compile(r"\bexit (?:code )?(?:137|143|144)\b")
TASK_IDS = re.compile(r"\bTask ids: ([\w, -]+)")   # (several commands a restart cut off, told in one notice)


def task_file(task):
    """Where Claude Code keeps what one of its background tasks prints ("" while there's none): a watcher's isn't told."""
    found = glob.glob(f"/tmp/claude-{os.getuid()}/*/*/tasks/{glob.escape(task)}.output")
    return found[0] if len(found) == 1 else ""


def _tag(text, name):
    m = re.search(rf"<{name}>(.*?)</{name}>", text, re.S)
    return m[1].strip() if m else ""


# your message to an agent Claude Code started, as it passes it on
PASSED_ON = re.compile(r"\s*The user sent a new message while you were working:\n(.*?)(?:\n\nThis is how Claude Code surfaces messages.*)?$", re.S)

SOURCE = re.compile(r"\[Image: source: ([^\]\n]+)\]")


class Reader:
    """Claude Code's transcript (.jsonl), one line at a time. side: one of the agents it started, whose lines (all
    marked as aside) are the conversation, its prompt the first message, the report it hands back its last."""

    def __init__(self, side=False):
        self.side = side
        self.items, self.tools = [], {}   # every item; tool_use id -> its item
        self.behind = {}                  # the id of an agent or command left running -> the item that started it
        self.context, self.model, self.effort = 0, "", ""   # effort: the level it last thought at, or was set to
        self.base = 0   # its context at its first answer: about what its own instructions and tools take
        self.waits = []   # your messages it hasn't read yet: sent while it worked, they're in its own queue
        self.queue = []   # that queue, with its own notes in it too
        self.plan_file = ""   # what the file of its plan holds: some versions hand the plan in without its text
        self.plan_olds = set()   # what it held before
        # a message edited and sent again (/rewind) hangs on an older line than the newest: what followed that one
        # is no longer the conversation. branched: that happened (what a window shows is to be sent anew)
        self.seen, self.typed, self.compacted, self.branched = {}, [], False, False   # uuid -> its line; [(line, items before it)]

    def branch(self, d):
        """A message of yours is next: the items of a branch left behind go."""
        parent, line = d.get("parentUuid"), len(self.seen)
        if parent in self.seen or parent is None and not self.compacted:
            after = self.seen.get(parent, -1)
            left = next(((i, n) for i, (at, n) in enumerate(self.typed) if at > after), None)
            if left:
                i, n = left
                del self.items[n:], self.typed[i:]
                self.tools = {k: v for k, v in self.tools.items() if v["id"] < n}
                self.branched = True
        self.typed.append((line, len(self.items)))

    def add(self, item):
        item["id"] = len(self.items)
        self.items.append(item)
        return [("add", item)]

    def sources(self, d):
        """Claude Code's note after a message with images: where it keeps each, so they can be shown."""
        content = (d.get("message") or {}).get("content")
        words = content if isinstance(content, str) else "\n".join(
            b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")
        files = SOURCE.findall(words)
        mine = next((i for i in reversed(self.items) if i["kind"] == "user"), None)
        if not files or not mine:
            return []
        mine["files"] = mine.get("files", []) + files
        return [("update", mine)]

    def left(self):
        """What goes on in the background, oldest first: the items that started them, with the "task" id of each, the
        file its output goes to, and a watcher's "session" (whose process it is)."""
        out = []
        for task, i in self.behind.items():
            if i.get("background"):
                if i["name"] == "Monitor" and not i.get("output"):
                    i["output"] = task_file(task)
                out.append({**slim(i), "task": task, "ts": i.get("began") or i.get("ts")})
        return out

    def returned(self, item, b, how, d={}):
        """A tool's result. One that only says it runs on in the background (a note to the agent, with ids and
        paths) isn't one yet: that comes with handback() or notices()."""
        how = how if isinstance(how, dict) else {}
        if item["kind"] == "plan":
            item["state"] = "changes" if b.get("is_error") else "approved"
            if isinstance(how.get("plan"), str) and how["plan"]:
                item["text"] = how["plan"]
            return [("update", item)]
        item["error"] = bool(b.get("is_error"))
        agent = item["name"] in ("Agent", "Task")
        if not item["error"] and (how.get("status") == "async_launched" and how.get("agentId") or how.get("backgroundTaskId")):
            item["result"], item["background"] = "", True
            told = OUTPUT.search(_result_text(b.get("content")))
            path = how.get("backgroundOutputPath") or told and told[1]
            if how.get("backgroundTaskId") and path:
                item["output"] = path   # the file what it prints goes to, while it runs
            if not how.get("timedOutAfterMs"):   # (asked for before you allowed it; one moved there later ran since then)
                item["began"] = _ts(d)
            self.behind[how.get("agentId") or how["backgroundTaskId"]] = item
        elif not item["error"] and item["name"] == "Monitor" and how.get("taskId"):   # a watcher: it runs until its notice
            item["result"], item["background"] = "", True
            item["began"], item["session"] = _ts(d), d.get("sessionId") or ""
            self.behind[how["taskId"]] = item
        elif agent and how.get("status") == "completed" and isinstance(how.get("content"), list):
            item["result"] = _result_text(how["content"])   # (its answer, without the ids and counts added for the agent)
        else:
            item["result"] = _result_text(b.get("content"))
        stopped = self.behind.get((item.get("input") or {}).get("task_id")) if item["name"] == "TaskStop" else None
        if stopped is not None and not item["error"] and stopped.pop("background", None):   # (no notice comes of it)
            stopped["result"] = "Stopped"
            return [("update", item), ("update", stopped)]
        return [("update", item)]

    def planning(self, b):
        """What it writes into its plan's file, kept for the plan it then hands in."""
        given = b.get("input") or {}
        path = given.get("file_path")
        if not isinstance(path, str) or not path.endswith(".md") or "/plans/" not in path:
            return
        self.plan_olds.add(self.plan_file.strip())
        if b.get("name") == "Write":
            self.plan_file = str(given.get("content") or "")
        elif b.get("name") == "Edit" and given.get("old_string"):
            self.plan_file = self.plan_file.replace(str(given["old_string"]), str(given.get("new_string") or ""),
                                                    -1 if given.get("replace_all") else 1)

    def handback(self, origin, line=True):
        """A background agent's answer: its step gets it, and a line says so where the conversation is now."""
        item = self.behind.get(origin.get("senderTaskId") or origin.get("from"))
        if item is None or not origin.get("handbackReportText"):
            return []
        item["result"] = origin["handbackReportText"]
        item.pop("background", None)
        return [("update", item)] + (self.add({"kind": "divider", "text": f"Finished: {self.called(item)}"}) if line else [])

    @staticmethod
    def called(item):
        given = item.get("input") or {}
        words = given.get("description") or ("Agent" if item["name"] in ("Agent", "Task") else given.get("command") or "Command")
        return str(words).strip().split("\n")[0][:80]

    def notices(self, text, line=True):
        """What Claude Code says of things left running: the step that started each gets how it went."""
        ops = []
        for note in NOTICE.findall(text):
            item, status = self.tools.get(_tag(note, "tool-use-id")), _tag(note, "status")
            event = _tag(note, "event")
            if item is None and "[Monitor expired" in event:   # (this one names the task only)
                item, status = self.behind.get(_tag(note, "task-id")), "expired"
            elif item is not None and item["name"] == "Monitor" and not status:   # it saw something, and goes on
                item = None
            elif item is not None and not status and item.get("background"):   # a check-in ("still running after 1h"): it goes on
                ops += self.add({"kind": "divider", "text": f"Still running: {self.called(item)}"}) if line else []
                continue
            if item is None:   # (started by something without a step here)
                cut = TASK_IDS.search(_tag(note, "summary"))
                for i in filter(None, map(self.behind.get, re.split(r"[,\s]+", cut[1]) if cut and status else ())):
                    if i.pop("background", None):
                        i["result"], i["error"] = "Stopped", True
                        ops.append(("update", i))
                if line and _tag(note, "summary"):
                    ops += self.add({"kind": "divider", "text": _tag(note, "summary").split("\n")[0].partition(" Task ids:")[0][:200]})   # (the ids say nothing to you)
                continue
            known = not item.pop("background", None)   # its answer came first, or it's told again
            item["error"] = status in ("failed", "killed")
            if not known:
                said = _tag(note, "result")
                item["result"] = said or (event if item["name"] == "Monitor" else "") or _tag(note, "summary")
                if status == "failed" and SIGNALLED.search(_tag(note, "summary")):   # ended from outside: Stop, here or anywhere
                    status, item["error"] = "stopped", False
                how = {"failed": "Failed", "killed": "Stopped", "stopped": "Stopped", "expired": "Stopped watching"}.get(status, "Finished")
                ops += [] if not line else self.add({"kind": "divider", "text": f"{how}: {self.called(item)}"})
            ops.append(("update", item))
        return ops

    def queued(self, a, ts):
        """What reached the agent in the middle of a turn: your message sent while it worked, or word of something it
        left running (its step gets that; no line of its own between the turn's steps)."""
        origin = a.get("origin") if isinstance(a.get("origin"), dict) else {}
        said = a.get("prompt")
        text = said if isinstance(said, str) else _result_text([b for b in said or [] if b.get("type") == "text"])
        if origin.get("handback") or a.get("commandMode") == "task-notification":
            return self.handback(origin, line=False) if origin.get("handback") else self.notices(text, line=False)
        text = lib._prompt(text)
        images = sum(b.get("type") == "image" for b in said) if isinstance(said, list) else 0
        if origin.get("kind") != "human" or not (text or images):
            return []
        item = {"kind": "user", "text": text, "images": images, "ts": ts}
        if a.get("inlinedImagePaths"):
            item["files"] = list(a["inlinedImagePaths"])
        return self.add(item)

    def queueing(self, d):
        """Claude Code's queue, as it notes it: what comes in, what the agent has been given (by name in the middle of a
        turn, the next one when a turn begins), or all of it taken back into its box."""
        op, text = d.get("operation"), d.get("content")
        if op == "enqueue" and isinstance(text, str):
            self.queue.append(text)
        elif op == "remove" and text in self.queue:
            self.queue.remove(text)
        elif op == "dequeue" and self.queue:   # (yours go before its own notes)
            self.queue.remove(next((q for q in self.queue if lib._prompt(q)), self.queue[0]))
        elif op not in ("enqueue", "remove", "dequeue"):
            self.queue = []
        self.waits = [q for q in map(lib._prompt, self.queue) if q]
        return []

    def feed(self, raw):
        try:
            d = json.loads(raw)
        except ValueError:
            return []
        if not isinstance(d, dict):
            return []
        ops = self.line(d)
        if d.get("uuid") and not d.get("isSidechain"):
            self.seen[d["uuid"]] = len(self.seen)
        return ops

    def line(self, d):
        if d.get("isMeta") and not d.get("isSidechain") and d.get("type") != "attachment":
            origin = d.get("origin") or {}
            return self.handback(origin) if isinstance(origin, dict) and origin.get("handback") else self.sources(d)
        if self.side and d.get("isMeta") and d.get("type") == "user" and (d.get("origin") or {}).get("kind") == "human":
            said = (d.get("message") or {}).get("content")
            told = PASSED_ON.match(said if isinstance(said, str) else _result_text(said))
            return self.add({"kind": "user", "text": told[1].strip(), "images": 0, "ts": _ts(d)}) if told and told[1].strip() else []
        if d.get("isSidechain") and (not self.side or d.get("isMeta")):   # subagents' own, Claude Code's notes
            return []
        kind, msg = d.get("type"), d.get("message") or {}
        if kind == "queue-operation":
            return [] if self.side else self.queueing(d)
        if kind == "attachment":
            a = d.get("attachment") or {}
            return self.queued(a, _ts(d)) if a.get("type") == "queued_command" else []
        if kind == "system":
            sub = d.get("subtype")
            if sub == "compact_boundary":
                self.compacted = True
                how = d.get("compactMetadata") or {}
                was, now = how.get("preTokens"), how.get("postTokens")
                if now:   # (until its next answer says, hours later for one that waits for you; the base isn't in that number)
                    self.context = min(now + self.base, self.context or now + self.base)
                return self.add({"kind": "divider", "text": "Context compacted" + (
                    f", {round(was / 1000)}K to {round(now / 1000)}K tokens" if was and now else "")})
            if sub == "turn_duration" and d.get("durationMs"):
                return self.add({"kind": "divider", "text": f"Worked for {_duration(d['durationMs'])}", "turn": True})
            return []
        if kind == "assistant":
            usage = msg.get("usage") or {}
            size = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"))
            if size:   # (an error it reports as an answer says 0)
                self.context = size
                self.base = self.base or size
            if not (msg.get("model") or "<").startswith("<"):   # ("<synthetic>": its own notes, no model's)
                self.model = msg["model"]
                self.effort = d.get("effort") or self.effort
            out = []
            for b in msg.get("content") or []:
                t = b.get("type")
                if t == "text" and b.get("text", "").strip():
                    out += self.add({"kind": "text", "text": b["text"], "model": self.model, "ts": _ts(d)})
                elif t == "thinking":
                    out += self.add({"kind": "thinking", "text": b.get("thinking", "")})
                elif t == "tool_use" and self.side and b.get("name") == "SubagentHandback":
                    out += self.add({"kind": "text", "text": str((b.get("input") or {}).get("message") or ""),
                                     "model": self.model, "ts": _ts(d)})
                elif t == "tool_use" and b.get("name") == "ExitPlanMode":   # (never cut, as a tool's input is: slim)
                    text = str((b.get("input") or {}).get("plan") or "")
                    if text.strip() in self.plan_olds and self.plan_file.strip():
                        text = self.plan_file   # (written and handed in at once: noted with what was there before)
                    item = {"kind": "plan", "name": "ExitPlanMode", "state": "waiting", "ts": _ts(d), "text": text or self.plan_file}
                    self.tools[b.get("id")] = item
                    out += self.add(item)
                elif t == "tool_use":
                    self.planning(b)
                    item = {"kind": "tool", "name": b.get("name", ""), "input": b.get("input") or {}, "result": None,
                            "error": False, "ts": _ts(d)}
                    self.tools[b.get("id")] = item
                    out += self.add(item)
            return out
        if kind == "user":
            if d.get("isCompactSummary"):   # what it went on with after compacting, told to it as a message: not yours
                return []
            content = msg.get("content")
            if isinstance(content, str):
                if content.lstrip().startswith("<task-notification>"):
                    return self.notices(content)
                told = re.match(r"<local-command-stdout>Set effort level to (\w+)", content)
                if told:
                    self.effort = told[1]
                text = lib._prompt(content)
                if text:
                    self.branch(d)
                return self.add({"kind": "user", "text": text, "images": 0, "ts": _ts(d)}) if text else []
            out, words, images = [], [], 0
            for b in content or []:
                t = b.get("type")
                if t == "tool_result":
                    item = self.tools.get(b.get("tool_use_id"))
                    if item is not None:
                        out += self.returned(item, b, d.get("toolUseResult"), d)
                elif t == "text":
                    words.append(b.get("text", ""))
                elif t == "image":
                    images += 1
            if words and words[0].lstrip().startswith("<task-notification>"):
                return out + self.notices("\n".join(words))
            text = lib._prompt("\n".join(words))
            if text or images and words:
                self.branch(d)
                out += self.add({"kind": "user", "text": text, "images": images, "ts": _ts(d)})
            return out
        return []


HEAD = 512 << 10   # bytes of a transcript looked through for your first message
_first = {}   # (harness, session) -> it: it never changes
SENT_LINES, SENT_CHARS = 120, 12_000   # what a window gets of a long tool output or file (it shows 40 lines at most)


def _cut(v):
    if isinstance(v, str):
        if len(v) > SENT_CHARS or v.count("\n") > SENT_LINES:
            lines = v[:SENT_CHARS].split("\n")[:SENT_LINES]
            return "\n".join(lines) + f"\n… cut ({len(v):,} characters in all)"
        return v
    if isinstance(v, dict):
        return {k: _cut(x) for k, x in v.items()}
    if isinstance(v, list):
        return [_cut(x) for x in v[:200]]
    return v


def slim(item):
    """An item as sent to a window: long outputs and files cut (the transcript has them whole)."""
    return _cut(item) if item.get("kind") == "tool" else item


def first_words(harness, project, sid):
    """What you first wrote in a thread, from the head of the agent's own file ("" while there's nothing)."""
    key = (harness, sid)
    if key not in _first:
        path = lib.agy_transcript(sid) if harness == "agy" else lib.conversation_file(harness, project, sid)
        said = ""
        try:
            with open(path, "rb") as f:
                head = f.read(HEAD).splitlines()
        except (OSError, TypeError):
            return ""
        r = AgyReader() if harness == "agy" else Reader()
        for raw in head:
            if harness == "codex":
                try:
                    p = json.loads(raw).get("payload") or {}
                except (ValueError, AttributeError):
                    continue
                words = [p.get("message")] if p.get("type") == "user_message" else \
                    [c.get("text") for c in p.get("content") or []] if p.get("role") == "user" else []
                said = next(filter(None, map(lib._prompt, words)), "")
            else:
                said = next((i["text"] for op, i in r.feed(raw) if i["kind"] == "user"), "")
            if said:
                break
        if not said:
            return ""
        _first[key] = said
    return _first[key]


def read(path):
    """Every item of a transcript (a Reader that has read it all)."""
    r = Reader()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                r.feed(raw)
    except OSError:
        pass
    return r


# ---- opencode: its rows in opencode.db (session_message), read-only ------------------------------------
OPENCODE_DB = f"{lib.HOME}/.local/share/opencode/opencode.db"
OPENCODE_TOOLS = {   # opencode's tool -> the name and input keys the chat draws (Claude Code's)
    "shell": ("Bash", {"command": "command", "workdir": "cwd"}),
    "read": ("Read", {"path": "file_path", "offset": "offset", "limit": "limit"}),
    "edit": ("Edit", {"path": "file_path", "oldString": "old_string", "newString": "new_string"}),
    "write": ("Write", {"path": "file_path", "content": "content"}),
    "glob": ("Glob", {"pattern": "pattern", "path": "path"}),
    "grep": ("Grep", {"pattern": "pattern", "path": "path", "include": "glob"}),
    "webfetch": ("WebFetch", {"url": "url"}),
    "todowrite": ("TodoWrite", {"todos": "todos"}),
    "task": ("Agent", {"description": "description", "prompt": "prompt"}),
}


class OpencodeReader:
    """One opencode session's messages as chat items. opencode rewrites an assistant message while it
    streams, so rows are read again when their time_updated moves; each keeps the ids of its items."""

    def __init__(self, sid):
        self.sid, self.items, self.context, self.model, self.effort = sid, [], 0, "", ""
        self.rows = {}   # message id -> (time_updated, [our item ids])
        self.seq = -1

    def poll(self):
        """What changed since the last poll: [(op, item)]."""
        import sqlite3
        try:
            db = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True, timeout=0.5)
            rows = db.execute("SELECT id, type, seq, time_updated, data FROM session_message WHERE session_id = ? "
                              "AND (seq > ? OR time_updated > ?) ORDER BY seq",
                              (self.sid, self.seq, self.newest())).fetchall()
            db.close()
        except Exception:   # locked mid-write, or gone: the next change reads again
            return []
        ops = []
        for mid, kind, seq, updated, data in rows:
            self.seq = max(self.seq, seq)
            seen = self.rows.get(mid)
            if seen and seen[0] == updated:
                continue
            try:
                d = json.loads(data)
            except ValueError:
                continue
            ops += self.message(mid, kind, updated, d)
        return ops

    def newest(self):
        return max((u for u, _ in self.rows.values()), default=0)

    def message(self, mid, kind, updated, d):
        new = []
        if kind == "user" and (d.get("text") or "").strip():
            new.append({"kind": "user", "text": d["text"], "images": len(d.get("files") or []),
                        "ts": (d.get("time") or {}).get("created", 0) / 1000})
        elif kind == "assistant":
            m = d.get("model") or {}
            self.model = m.get("id") or self.model
            self.effort = m.get("variant") or "default"
            t = d.get("tokens") or {}
            if t.get("input") or (t.get("cache") or {}).get("read"):
                self.context = (t.get("input") or 0) + ((t.get("cache") or {}).get("read") or 0) \
                    + ((t.get("cache") or {}).get("write") or 0)
            for c in d.get("content") or []:
                if c.get("type") == "text" and (c.get("text") or "").strip():
                    new.append({"kind": "text", "text": c["text"], "model": self.model})
                elif c.get("type") == "reasoning":
                    new.append({"kind": "thinking", "text": c.get("text") or ""})
                elif c.get("type") == "tool":
                    new.append(self.tool(c))
            if d.get("error"):
                new.append({"kind": "divider", "text": (d["error"].get("message") or "Error")[:200], "error": True})
        elif kind == "model-switched":
            new.append({"kind": "divider", "text": f"Model: {(d.get('model') or {}).get('id', '')}"})
        old = self.rows.get(mid, (0, []))[1]
        ops, ids = [], []
        for n, item in enumerate(new):
            if n < len(old):   # the same place in the message: brought up to date
                item["id"] = old[n]
                self.items[old[n]] = item
                ops.append(("update", item))
            else:
                item["id"] = len(self.items)
                self.items.append(item)
                ops.append(("add", item))
            ids.append(item["id"])
        self.rows[mid] = (updated, ids)
        return ops

    @staticmethod
    def tool(c):
        st = c.get("state") or {}
        name, keys = OPENCODE_TOOLS.get(c.get("name"), (c.get("name", "tool").capitalize(), None))
        raw = st.get("input") or {}
        given = {keys.get(k, k): v for k, v in raw.items()} if keys else raw
        status = st.get("status")
        out = "\n".join(p.get("text", "") for p in st.get("content") or [] if isinstance(p, dict))
        return {"kind": "tool", "name": name, "input": given,
                "result": None if status in ("pending", "running", None) else out or (st.get("error") or ""),
                "error": status == "error"}


# ---- agy (Antigravity): its transcript.jsonl, one step a line --------------------------------------------
AGY_TOOLS = {   # agy's tool -> the name and input keys the chat draws (Claude Code's)
    "run_command": ("Bash", {"CommandLine": "command", "Cwd": "cwd", "toolSummary": "description"}),
    "view_file": ("Read", {"AbsolutePath": "file_path"}),
    "read_file": ("Read", {"Path": "file_path"}),
    "write_file": ("Write", {"Path": "file_path", "Content": "content"}),
    "edit_file": ("Edit", {"Path": "file_path", "Target": "old_string", "Replacement": "new_string"}),
    "replace_file_content": ("Edit", {"TargetFile": "file_path", "TargetContent": "old_string",
                                      "ReplacementContent": "new_string"}),
    "search_web": ("WebSearch", {"query": "query"}),
}


class AgyReader:
    """agy's steps as chat items: PLANNER_RESPONSE (its thinking, words and tool calls), GENERIC (a tool's
    result, in the order they were called), USER_INPUT (yours), ERROR_MESSAGE."""

    def __init__(self):
        self.items, self.context, self.model, self.effort, self.waiting = [], 0, "", "", []

    def add(self, item):
        item["id"] = len(self.items)
        self.items.append(item)
        return ("add", item)

    def feed(self, raw):
        try:
            d = json.loads(raw)
        except ValueError:
            return []
        kind, ops = d.get("type"), []
        if kind == "USER_INPUT" and d.get("source") == "USER_EXPLICIT":
            text = d.get("content") or ""
            if "<USER_REQUEST>" in text:
                text = text.split("<USER_REQUEST>", 1)[1].split("</USER_REQUEST>", 1)[0]
            if text.strip():
                ops.append(self.add({"kind": "user", "text": text.strip(), "images": 0, "ts": 0}))
        elif kind == "PLANNER_RESPONSE":
            self.model = d.get("model") or self.model
            self.context = (d.get("input_tokens") or 0) + (d.get("cache_read_tokens") or 0) or self.context
            if (d.get("thinking") or "").strip():
                ops.append(self.add({"kind": "thinking", "text": d["thinking"]}))
            if (d.get("content") or "").strip():
                ops.append(self.add({"kind": "text", "text": d["content"], "model": self.model}))
            for call in d.get("tool_calls") or []:
                if call.get("name") == "update_steps":   # its own checklist: no result line follows
                    continue
                item = self.tool(call)
                ops.append(self.add(item))
                self.waiting.append(item)
        elif kind == "GENERIC" and self.waiting:
            item = self.waiting.pop(0)
            item["result"] = d.get("content") or ""
            item["error"] = (d.get("exit_code") or 0) != 0
            ops.append(("update", item))
        elif kind == "ERROR_MESSAGE":
            ops.append(self.add({"kind": "divider", "text": (d.get("error") or "Error")[:200], "error": True}))
        return ops

    @staticmethod
    def tool(call):
        args = {}
        for k, v in (call.get("args") or {}).items():   # each value is itself JSON
            try:
                args[k] = json.loads(v, strict=False) if isinstance(v, str) else v
            except ValueError:
                args[k] = v
        name, keys = AGY_TOOLS.get(call.get("name"), (call.get("name", "tool"), None))
        given = {keys[k]: v for k, v in args.items() if k in keys} if keys else \
            {k: v for k, v in args.items() if k not in ("toolAction", "toolSummary")}
        edits = args.get("Edits")
        if call.get("name") == "edit_file" and isinstance(edits, str):   # several edits at once (JSON again)
            try:
                edits = json.loads(edits, strict=False)
            except ValueError:   # cut short in the transcript (its truncated_fields): shown as it is
                edits = None
        if call.get("name") == "edit_file" and isinstance(edits, list):
            name, given = "MultiEdit", {"file_path": args.get("Path", ""),
                                        "edits": [{"old_string": e.get("Target", ""), "new_string": e.get("Replacement", "")}
                                                  for e in edits]}
        return {"kind": "tool", "name": name, "input": given, "result": None, "error": False}
