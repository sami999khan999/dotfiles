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
                                                         "yours": a command of yours (! or /); "web": see browsing.py;
                                                         "edits": the files it changed (edits.py)
  divider   {"text", "error"}                            a turn's length, that you stopped it, a limit; with "compact"
                                                         ("running" | "done" | "failed"; "summary") a compaction
  note      {"what", "text", "from"?, "url"?}            "recap" (where things stand, after a while away), "peer" (another
                                                         session wrote to it), "pr" (its pull request)
Reader.feed(line) returns [(op, item)] with op "add" or "update" (a tool call getting its result).
Reader.context is the context's size after the newest answer (input + cache tokens), "model" its model."""
import glob, html, json, os, re, time
from datetime import datetime

import browsing, edits, lib, plans, prompts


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
MOVED = re.compile(r'MCP tool "[^"]*" is still running after \d+s\. It was moved to the background as task (\w+)')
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

ANSI = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
PEER = re.compile(r'<cross-session-message\b([^>]*)>\n?(.*?)(?:</cross-session-message>|$)', re.S)
YOURS = re.compile(r"\s*<bash-(input|stdout|stderr)>")
SAID = re.compile(r"\s*<local-command-(?:stdout|stderr)>(.*?)(?:</local-command-(?:stdout|stderr)>|$)", re.S)
# Claude Code's notes that say nothing you can use (the compaction has a line of its own)
QUIET = "Compacted while idle", "New session.", "Your organization may apply", "Raised this conversation's", "Claude can't use thinking"

SOURCE = re.compile(r"\[Image: source: ([^\]\n]+)\]")
# what the agent goes on with after a compaction, between what Claude Code tells it about that
SUMMARY = re.compile(r"\nSummary:\n(.*?)(?:\n\s*If you need specific details from before compaction|\n\s*Continue the conversation from where it left off|\Z)", re.S)


def compaction(state, text="", summary=""):
    """The context made smaller: under way, done (summary: what the agent goes on with), or it came to nothing (text: why)."""
    return {"kind": "divider", "compact": state, "text": text or {"running": "Compacting the conversation", "done": "Context compacted",
                                                                  "failed": "Not compacted"}[state], "error": state == "failed",
            **({"summary": summary.strip()} if summary.strip() else {})}


class Reader:
    """Claude Code's transcript (.jsonl), one line at a time. side: one of the agents it started, whose lines (all
    marked as aside) are the conversation, its prompt the first message, the report it hands back its last."""

    def __init__(self, side=False):
        self.side = side
        self.items, self.tools = [], {}   # every item; tool_use id -> its item
        self.web = browsing.Pages()
        self.command, self.mine, self.prs = "", None, set()   # your last /command; your ! command still without its output; pull requests told
        self.behind = {}                  # the id of an agent or command left running -> the item that started it
        self.context, self.model, self.effort = 0, "", ""   # effort: the level it last thought at, or was set to
        self.base = 0   # its context at its first answer: about what its own instructions and tools take
        self.offered = set()   # the MCP tools the thread has now, as Claude Code notes them for its agent
        self.waits = []   # your messages it hasn't read yet: sent while it worked, they're in its own queue
        self.queue = []   # that queue, with its own notes in it too
        self.plan_file = ""   # what the file of its plan holds: some versions hand the plan in without its text
        self.plan_olds = set()   # what it held before
        self.plan_saves = {}     # a save of it not known to have worked yet: its tool_use id -> what the file held before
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
                self.web.told = {k: v for k, v in self.web.told.items() if k < n}
                self.branched = True
        self.typed.append((line, len(self.items)))

    def add(self, item):
        item["id"] = len(self.items)
        if item["kind"] == "user" and not self.side:   # (a subagent's are not prompts of yours)
            item["n"] = prompts.number(self.items)
        self.items.append(item)
        plan = next((i for i in reversed(self.items) if i["kind"] == "plan"), None) if item["kind"] == "user" and plans.starts(item["text"]) else None
        if plan and plan["state"] == "changes":   # (started after you had asked about it: its own answer was "not yet")
            plan["state"] = "approved"
            return [("add", item), ("update", plan)]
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
        item["error"], item["until"] = bool(b.get("is_error")), _ts(d)   # (until: when its result came, or it moved to the background)
        if not item["error"] and (noted := edits.noted(edits.from_claude(item, how))):
            item["edits"] = noted
        agent = item["name"] in ("Agent", "Task")
        moved = item["name"].startswith("mcp__") and MOVED.match(_result_text(b.get("content")))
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
        elif not item["error"] and moved:   # an MCP server's tool that took too long: it goes on, until its notice
            item["result"], item["background"] = "", True
            self.behind[moved[1]] = item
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
        self.plan_saves[b.get("id")] = self.plan_file
        if b.get("name") == "Write":
            self.plan_file = str(given.get("content") or "")
        elif b.get("name") == "Edit" and given.get("old_string"):
            self.plan_file = self.plan_file.replace(str(given["old_string"]), str(given.get("new_string") or ""),
                                                    -1 if given.get("replace_all") else 1)

    def not_saved(self, use):
        """That save failed: the file is as it was, and a plan handed in with it is the one that was handed in."""
        if use not in self.plan_saves:
            return []
        wrong, self.plan_file = self.plan_file, self.plan_saves.pop(use)
        self.plan_olds.discard(self.plan_file.strip())
        out = []
        for item in self.items:
            if item["kind"] == "plan" and item["state"] == "waiting" and item["text"] == wrong:
                item["text"] = item.get("given") or self.plan_file
                out.append(("update", item))
        return out

    def handback(self, origin, line=True):
        """A background agent's answer: its step gets it, and a line says so where the conversation is now."""
        item = self.behind.get(origin.get("senderTaskId") or origin.get("from"))
        if not origin.get("handbackReportText"):
            return []
        if item is None:   # (started by something without a step here)
            return self.add({"kind": "note", "what": "peer", "from": str(origin.get("name") or ""), "text": origin["handbackReportText"]}) if line else []
        item["result"] = origin["handbackReportText"]
        item.pop("background", None)
        return [("update", item)] + (self.add({"kind": "divider", "text": f"Finished: {self.called(item)}"}) if line else [])

    @staticmethod
    def called(item):
        given = item.get("input") or {}
        if item["name"].startswith("mcp__"):
            return " ".join(item["name"][5:].replace("__", ": ").replace("_", " ").split())[:80]
        words = given.get("description") or ("Agent" if item["name"] in ("Agent", "Task") else given.get("command") or "Command")
        return str(words).strip().split("\n")[0][:80]

    def notices(self, text, line=True):
        """What Claude Code says of things left running: the step that started each gets how it went."""
        ops = []
        for note in NOTICE.findall(text):
            item, status = self.tools.get(_tag(note, "tool-use-id")), _tag(note, "status")
            event = _tag(note, "event")
            if item is None:   # (an MCP tool's names the task only)
                item = self.behind.get(_tag(note, "task-id"))
                item = item if item and item["name"].startswith("mcp__") else None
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

    def peer(self, text):
        """What another Claude session wrote to this one."""
        m = PEER.search(text or "")
        name = re.search(r'from-name="([^"]*)"', m[1]) if m else None
        return self.add({"kind": "note", "what": "peer", "from": html.unescape(name[1]) if name else "", "text": html.unescape(m[2]).strip()}) if m and m[2].strip() else []

    def noted(self, text, ts):
        """What Claude Code notes as a message of yours and isn't one: that you stopped it, a /command and what it said, a
        ! command and what it printed. None for anything else."""
        if text.lstrip().startswith("[Request interrupted by user"):
            ops = []
            for i in reversed(self.items):   # what it was at got no answer
                if i["kind"] in ("user", "divider"):
                    break
                if i["kind"] == "tool" and i.get("result") is None and not i.get("background"):
                    i["result"] = "Stopped"
                    ops.append(("update", i))
            return ops + self.add({"kind": "divider", "text": "You stopped it"})
        if YOURS.match(text):
            ops, cmd = [], _tag(text, "bash-input")
            if cmd:
                self.mine = {"kind": "tool", "name": "Bash", "yours": True, "input": {"command": html.unescape(cmd)}, "result": None, "error": False, "ts": ts}
                ops = self.add(self.mine)
            if self.mine and re.search(r"<bash-std(?:out|err)>", text):
                out = [html.unescape(_tag(text, k)) for k in ("bash-stdout", "bash-stderr")]
                self.mine["result"] = ANSI.sub("", "\n".join(filter(None, out)))
                ops, self.mine = ops or [("update", self.mine)], None
            return ops
        if text.lstrip().startswith("<command-name>"):
            self.command = " ".join(filter(None, (_tag(text, "command-name"), _tag(text, "command-args"))))
            return []
        said = SAID.match(text)
        if not said:
            return None
        words = html.unescape(ANSI.sub("", said[1])).strip()
        if not words or words.startswith("Compacted"):
            return []
        if re.match(r"Compaction |Not enough messages to compact|Not compacted", words):   # (stopped by you: no error)
            return self.add({**compaction("failed", words.split("\n")[0][:300].rstrip(".")), "error": not words.startswith("Compaction cancel")})
        if "\n" in words or len(words) > 220:
            return self.add({"kind": "tool", "name": "Bash", "yours": True, "input": {"command": self.command or "a command"}, "result": words,
                             "error": False, "ts": ts})
        return self.add({"kind": "divider", "text": re.sub(r"^(Set effort level to \w+).*", r"\1", words).replace("`", ""),
                         "error": "<local-command-stderr>" in text[:40]})

    def queued(self, a, ts):
        """What reached the agent in the middle of a turn: your message sent while it worked, or word of something it
        left running (its step gets that; no line of its own between the turn's steps)."""
        origin = a.get("origin") if isinstance(a.get("origin"), dict) else {}
        said = a.get("prompt")
        text = said if isinstance(said, str) else _result_text([b for b in said or [] if b.get("type") == "text"])
        if origin.get("handback") or a.get("commandMode") == "task-notification":
            return self.handback(origin, line=False) if origin.get("handback") else self.notices(text, line=False)
        if origin.get("kind") == "peer" or "<cross-session-message" in text[:80]:
            return self.peer(text)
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
        return self.web.mark(ops)

    def line(self, d):
        if d.get("isMeta") and not d.get("isSidechain") and d.get("type") != "attachment":
            origin = d.get("origin") if isinstance(d.get("origin"), dict) else {}
            if origin.get("kind") == "peer" and not origin.get("handback"):
                said = (d.get("message") or {}).get("content")
                return self.peer(said if isinstance(said, str) else _result_text(said))
            return self.handback(origin) if origin.get("handback") else self.sources(d)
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
            if a.get("type") == "deferred_tools_delta":
                self.offered.difference_update(a.get("removedNames") or [])
                self.offered.update(n for n in a.get("addedNames") or [] if isinstance(n, str) and n.startswith("mcp__"))
            return self.queued(a, _ts(d)) if a.get("type") == "queued_command" else []
        if kind == "pr-link":
            url = str(d.get("prUrl") or "")
            if self.side or not url.startswith("https://") or url in self.prs:   # (noted again each time it comes up)
                return []
            self.prs.add(url)
            return self.add({"kind": "note", "what": "pr", "text": f"Pull request #{d.get('prNumber')}", "from": str(d.get("prRepository") or ""), "url": url})
        if kind == "system":
            sub, said = d.get("subtype"), str(d.get("content") or "")
            if sub == "local_command":
                return self.noted(said, _ts(d)) or []
            if sub == "informational" and said.strip() and not said.startswith(QUIET):
                return self.add({"kind": "divider", "text": said.strip().split("\n")[0][:300], "error": d.get("level") in ("warning", "error")})
            if sub == "away_summary" and said.strip():
                return self.add({"kind": "note", "what": "recap", "text": re.sub(r"\s*\([^()]*/config\)\s*$", "", said)})
            if sub == "compact_boundary":
                self.compacted = True
                how = d.get("compactMetadata") or {}
                was, now = how.get("preTokens"), how.get("postTokens")
                if now:   # (until its next answer says, hours later for one that waits for you; the base isn't in that number)
                    self.context = min(now + self.base, self.context or now + self.base)
                return self.add(compaction("done", "Context compacted" + (
                    f", {round(was / 1000)}K to {round(self.context / 1000)}K tokens" if was and now and self.base else "")))   # (was has the base in it)
            if sub == "turn_duration" and d.get("durationMs"):
                return self.add({"kind": "divider", "text": f"Worked for {_duration(d['durationMs'])}", "turn": True})
            return []
        if kind == "assistant" and d.get("isApiErrorMessage"):   # (a limit, a server's error: said as an answer)
            said = " ".join(_result_text(msg.get("content")).split())
            return self.add({"kind": "divider", "text": said[:400], "error": True}) if said else []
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
                    item = {"kind": "plan", "name": "ExitPlanMode", "state": "waiting", "ts": _ts(d), "text": text or self.plan_file,
                            "given": str((b.get("input") or {}).get("plan") or "")}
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
            content = msg.get("content")
            if d.get("isCompactSummary"):   # what it went on with after compacting, told to it as a message: not yours
                last = next((i for i in reversed(self.items[-5:]) if i.get("compact")), None)
                said = SUMMARY.search(content if isinstance(content, str) else _result_text(content))
                if not last or not said or last.get("summary"):
                    return []
                last["summary"] = said[1].strip()
                return [("update", last)]
            if isinstance(content, str):
                if content.lstrip().startswith("<task-notification>"):
                    return self.notices(content)
                told = re.match(r"<local-command-stdout>Set effort level to (\w+)", content)
                if told:
                    self.effort = told[1]
                noted = self.noted(content, _ts(d))
                if noted is not None:
                    return noted
                if "<cross-session-message" in content[:120]:
                    return self.peer(content)
                text = lib._prompt(content)
                if text:
                    self.branch(d)
                return self.add({"kind": "user", "text": text, "images": 0, "ts": _ts(d)}) if text else []
            out, words, images = [], [], 0
            for b in content or []:
                t = b.get("type")
                if t == "tool_result":
                    item = self.tools.get(b.get("tool_use_id"))
                    if b.get("is_error"):
                        out += self.not_saved(b.get("tool_use_id"))
                    else:
                        self.plan_saves.pop(b.get("tool_use_id"), None)
                    if item is not None:
                        out += self.returned(item, b, d.get("toolUseResult"), d)
                elif t == "text":
                    words.append(b.get("text", ""))
                elif t == "image":
                    images += 1
            if words and words[0].lstrip().startswith("<task-notification>"):
                return out + self.notices("\n".join(words))
            noted = self.noted(words[0], _ts(d)) if len(words) == 1 and not images else None
            if noted is not None:
                return out + noted
            text = lib._prompt("\n".join(words))
            if text or images and words:
                self.branch(d)
                out += self.add({"kind": "user", "text": text, "images": images, "ts": _ts(d)})
            return out
        return []


HEAD = 512 << 10   # bytes of a transcript looked through for your first message
_first = {}   # (harness, session) -> it: it never changes
SENT_LINES, SENT_CHARS = 120, 12_000   # what a window gets of a long tool output or file (it shows 40 lines at most)


TOLD = ("content", "old_string", "new_string", "edits", "changes", "patch", "new_source")   # what edits.py makes its rows of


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
    """An item as sent to a window: long outputs and files cut (the transcript has them whole). What it changed in files
    goes as its edits, which say how much was cut, not a second time as what it was given."""
    if item.get("kind") != "tool":
        return item
    changed = edits.of(item)
    if not changed:
        return _cut(item)
    if item.get("result") is not None:
        item["edits"] = changed   # (worked out once: it's sent again with every window that opens the thread)
    given = item.get("input") or {}
    if item["name"] != "Bash":
        given = {k: v for k, v in given.items() if k not in TOLD}
        if item["name"] == "Patch":
            given["changes"] = [{"path": f["path"]} for f in changed["files"]]
    return {**_cut({k: v for k, v in item.items() if k not in ("edits", "input")}), "input": _cut(given), "edits": changed}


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
    "apply_patch": ("Patch", {"patchText": "patch"}),
    "patch": ("Patch", {"patchText": "patch"}),
    "webfetch": ("WebFetch", {"url": "url"}),
    "todowrite": ("TodoWrite", {"todos": "todos"}),
    "question": ("AskUserQuestion", {"questions": "questions"}),
    "task": ("Agent", {"description": "description", "prompt": "prompt"}),
}


class OpencodeReader:
    """One opencode session's messages as chat items. opencode rewrites an assistant message while it
    streams, so rows are read again when their time_updated moves; each keeps the ids of its items."""

    def __init__(self, sid):
        self.sid, self.items, self.context, self.model, self.effort = sid, [], 0, "", ""
        self.rows = {}   # message id -> (time_updated, [our item ids])
        self.seq, self.folder, self.web = -1, None, browsing.Pages()

    def poll(self):
        """What changed since the last poll: [(op, item)]."""
        import sqlite3
        try:
            db = sqlite3.connect(f"file:{OPENCODE_DB}?mode=ro", uri=True, timeout=0.5)
            parts = db.execute("SELECT 1 FROM sqlite_master WHERE name = 'session_part'").fetchone()
            # (since 2.6 what it says is in rows of its own, which change without the message's own row changing)
            changed = "max(m.time_updated, ifnull((SELECT max(p.time_updated) FROM session_part p WHERE " \
                "p.session_id = m.session_id AND p.message_id = m.id), 0))" if parts else "m.time_updated"
            rows = db.execute(f"SELECT * FROM (SELECT m.id, m.type, m.seq AS seq, {changed} AS updated, m.data FROM session_message m "
                              "WHERE m.session_id = ?) WHERE seq > ? OR updated > ? ORDER BY seq",
                              (self.sid, self.seq, self.newest())).fetchall()
            rows = [(*r[:4], json.loads(r[4])) for r in rows]
            if self.folder is None:
                self.folder = (db.execute("SELECT directory FROM session_v2 WHERE id = ?", (self.sid,)).fetchone() or ("",))[0] or ""
            for mid, kind, _s, _u, d in rows:
                if kind == "assistant":
                    d["content"] = lib.opencode_parts(db, mid, d)
            db.close()
        except Exception:   # locked mid-write, or gone: the next change reads again
            return []
        ops = []
        for mid, kind, seq, updated, d in rows:
            self.seq = max(self.seq, seq)
            seen = self.rows.get(mid)
            if seen and seen[0] == updated:
                continue
            ops += self.message(mid, kind, updated, d)
        return self.web.mark(ops)

    def newest(self):
        return max((u for u, _ in self.rows.values()), default=0)

    def message(self, mid, kind, updated, d):
        new = []
        if kind == "user" and (d.get("text") or "").strip():
            new.append({"kind": "user", "text": lib.NOTED.sub("", d["text"]), "images": len(d.get("files") or []),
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
                said = d["error"].get("message") or "Error"
                stopped = said == "Step interrupted"   # (by you)
                new.append({"kind": "divider", "text": "Stopped" if stopped else said[:200], "error": not stopped})
        elif kind == "compaction":
            state = {"completed": "done", "failed": "failed"}.get(d.get("status"), "running")
            wrong = d.get("error") if isinstance(d.get("error"), dict) else {}
            new.append(compaction(state, f"Not compacted: {wrong['message'][:200]}" if state == "failed" and wrong.get("message") else "",
                                  str(d.get("summary") or "") if state == "done" else ""))
        elif kind == "model-switched":
            new.append({"kind": "divider", "text": f"Model: {(d.get('model') or {}).get('id', '')}"})
        old = self.rows.get(mid, (0, []))[1]
        ops, ids = [], []
        for n, item in enumerate(new):
            if n < len(old):   # the same place in the message: brought up to date
                item["id"] = old[n]
                if "n" in self.items[old[n]]:
                    item["n"] = self.items[old[n]]["n"]
                self.items[old[n]] = item
                ops.append(("update", item))
            else:
                item["id"] = len(self.items)
                if item["kind"] == "user":
                    item["n"] = prompts.number(self.items)
                self.items.append(item)
                ops.append(("add", item))
            ids.append(item["id"])
        self.rows[mid] = (updated, ids)
        return ops

    def tool(self, c):
        st = c.get("state") or {}
        name, keys = OPENCODE_TOOLS.get(c.get("name"), (c.get("name", "tool").capitalize(), None))
        raw = st.get("input") or {}
        given = {keys.get(k, k): v for k, v in raw.items()} if keys else raw
        for k in ("file_path", "path"):   # (as it gave it: from the session's folder)
            if isinstance(given.get(k), str) and self.folder and given[k] and not given[k].startswith(("/", "~")):
                given[k] = os.path.normpath(os.path.join(self.folder, given[k]))
        status, wrong = st.get("status"), st.get("error")
        wrong = str(wrong.get("message") or wrong.get("type") or "Failed") if isinstance(wrong, dict) else wrong
        out = "\n".join(p.get("text", "") for p in st.get("content") or [] if isinstance(p, dict))
        item = {"kind": "tool", "name": name, "input": given,
                "result": None if status in ("pending", "running", None) else out or wrong or "",
                "error": status == "error"}
        if status == "completed":
            noted = edits.noted(edits.from_opencode((st.get("metadata") or {}).get("files"), self.folder))
            if noted:
                item["edits"] = noted
        return item


# ---- agy (Antigravity): its transcript.jsonl, one step a line --------------------------------------------
AGY_TOOLS = {   # agy's tool -> the name and input keys the chat draws (Claude Code's)
    "run_command": ("Bash", {"CommandLine": "command", "Cwd": "cwd", "toolSummary": "description"}),
    "view_file": ("Read", {"AbsolutePath": "file_path"}),
    "read_file": ("Read", {"Path": "file_path"}),
    "write_file": ("Write", {"Path": "file_path", "Content": "content"}),
    "edit_file": ("Edit", {"Path": "file_path", "Target": "old_string", "Replacement": "new_string"}),
    "replace_file_content": ("Edit", {"TargetFile": "file_path", "TargetContent": "old_string",
                                      "ReplacementContent": "new_string", "StartLine": "start"}),
    "write_to_file": ("Write", {"TargetFile": "file_path", "CodeContent": "content"}),
    "multi_replace_file_content": ("MultiEdit", {"TargetFile": "file_path"}),
    "search_web": ("WebSearch", {"query": "query"}),
}


class AgyReader:
    """agy's steps as chat items: PLANNER_RESPONSE (its thinking, words and tool calls), GENERIC (a tool's
    result, in the order they were called), USER_INPUT (yours), ERROR_MESSAGE."""

    def __init__(self):
        self.items, self.context, self.model, self.effort, self.waiting = [], 0, "", "", []
        self.web = browsing.Pages()

    def add(self, item):
        item["id"] = len(self.items)
        if item["kind"] == "user":
            item["n"] = prompts.number(self.items)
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
            text = text.strip().removeprefix("/plan ")   # (agy puts that before what you write in its plan mode)
            if text.strip():
                ops.append(self.add({"kind": "user", "text": text.strip(), "images": 0, "ts": lib._iso(d.get("created_at")) or 0}))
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
            item["result"] = self.said(d.get("content") or "")
            item["error"] = (d.get("exit_code") or 0) != 0
            ops.append(("update", item))
        elif kind == "CHECKPOINT":
            ops.append(self.add(compaction("done", summary=(d.get("content") or "").partition("progress summary below:")[2])))
        elif kind == "ERROR_MESSAGE":
            again = re.match(r"API error \(attempt (\d+)\): (?:transport error \([^)]*\): )?(.*)", d.get("error") or "", re.S)
            if again:   # it tries again by itself: one line, brought up to date, not an error of yours to solve
                text = f"Attempt {again[1]} failed: {again[2].split(': UNAVAILABLE')[0]}"[:200]
                last = self.items[-1] if self.items else {}
                if last.get("attempt"):
                    last["text"] = text
                    ops.append(("update", last))
                else:
                    ops.append(self.add({"kind": "divider", "text": text, "attempt": True}))
            else:
                ops.append(self.add({"kind": "divider", "text": (d.get("error") or "Error")[:200], "error": True}))
        return self.web.mark(ops)

    @staticmethod
    def said(text):
        """A tool's result without what agy writes round it (when it ran, how it ended when that was well)."""
        text = re.sub(r"\ACreated At: .*\n(?:Completed At: .*\n)?", "", text.replace("\r\n", "\n"))
        text = re.sub(r"\A\s*Command exited with code 0\.\s*(?:Command output:\n)?", "", text)
        return re.sub(r"\A(\s*Command exited with code \d+\.)\s*Command output:\n", r"\1\n", text)

    @staticmethod
    def tool(call):
        args = {}
        for k, v in (call.get("args") or {}).items():   # each value is itself JSON
            try:
                args[k] = json.loads(v, strict=False) if isinstance(v, str) else v
            except ValueError:
                args[k] = v
        if call.get("name") == "ask_question":
            qs = args.get("questions")
            try:
                qs = json.loads(qs, strict=False) if isinstance(qs, str) else qs
            except ValueError:
                qs = None
            return {"kind": "tool", "name": "AskUserQuestion", "result": None, "error": False, "input": {"questions": [
                {"question": q.get("question", ""), "header": "", "multiSelect": bool(q.get("is_multi_select")),
                 "options": [{"label": str(o), "description": ""} for o in q.get("options") or []]} for q in qs or [] if isinstance(q, dict)]}}
        if call.get("name") == "call_mcp_tool" and args.get("ToolName"):
            return {"kind": "tool", "name": f"mcp__{args.get('ServerName', '')}__{args['ToolName']}", "result": None, "error": False,
                    "input": args["Arguments"] if isinstance(args.get("Arguments"), dict) else {}}
        name, keys = AGY_TOOLS.get(call.get("name"), (call.get("name", "tool"), None))
        given = {keys[k]: v for k, v in args.items() if k in keys} if keys else \
            {k: v for k, v in args.items() if k not in ("toolAction", "toolSummary")}
        several = args.get("Edits")
        if call.get("name") == "edit_file" and isinstance(several, str):   # several edits at once (JSON again)
            try:
                several = json.loads(several, strict=False)
            except ValueError:   # cut short in the transcript (its truncated_fields): shown as it is
                several = None
        if call.get("name") == "edit_file" and isinstance(several, list):
            name, given = "MultiEdit", {"file_path": args.get("Path", ""),
                                        "edits": [{"old_string": e.get("Target", ""), "new_string": e.get("Replacement", "")}
                                                  for e in several if isinstance(e, dict)]}
        chunks = args.get("ReplacementChunks")
        if call.get("name") == "multi_replace_file_content":
            given["edits"] = [{"old_string": c.get("TargetContent", ""), "new_string": c.get("ReplacementContent", ""), "start": c.get("StartLine")}
                              for c in (chunks if isinstance(chunks, list) else []) if isinstance(c, dict)]
        return {"kind": "tool", "name": name, "input": given, "result": None, "error": False}
