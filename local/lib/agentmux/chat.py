"""chat.py — an agent's conversation as chat items, read from the agent's own files (nothing asked of it).

The agentmux app draws these; agentmuxd follows the files and sends each new or changed item. Claude Code
writes its transcript a content block at a time (a tool call, a piece of text, a tool's result each on a
line of its own), so a turn shows as it happens, block by block.

An item is a dict with "id" and "kind":
  user      {"text", "images": n, "ts"}                  your prompt
  text      {"text", "model", "ts"}                      the agent's answer (Markdown)
  thinking  {"text"}                                     its reasoning ("" when the agent keeps it to itself)
  tool      {"name", "input", "result", "error", "ts"}   a tool call; "result" None until it has one
  divider   {"text"}                                     a compaction, a turn's length, a command you ran
Reader.feed(line) returns [(op, item)] with op "add" or "update" (a tool call getting its result).
Reader.context is the context's size after the newest answer (input + cache tokens), "model" its model."""
import json, time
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
    return f"{s // 60}m {s % 60}s" if s >= 60 else f"{s}s"


class Reader:
    """Claude Code's transcript (.jsonl), one line at a time."""

    def __init__(self):
        self.items, self.tools = [], {}   # every item; tool_use id -> its item
        self.context, self.model = 0, ""

    def add(self, item):
        item["id"] = len(self.items)
        self.items.append(item)
        return [("add", item)]

    def feed(self, raw):
        try:
            d = json.loads(raw)
        except ValueError:
            return []
        if not isinstance(d, dict) or d.get("isSidechain") or d.get("isMeta"):   # subagents' own, Claude Code's notes
            return []
        kind, msg = d.get("type"), d.get("message") or {}
        if kind == "system":
            sub = d.get("subtype")
            if sub == "compact_boundary":
                return self.add({"kind": "divider", "text": "Context compacted"})
            if sub == "turn_duration" and d.get("durationMs"):
                return self.add({"kind": "divider", "text": f"Worked for {_duration(d['durationMs'])}", "turn": True})
            return []
        if kind == "assistant":
            usage = msg.get("usage") or {}
            if usage:
                self.context = sum(usage.get(k) or 0 for k in ("input_tokens", "cache_creation_input_tokens",
                                                               "cache_read_input_tokens"))
            self.model = msg.get("model") or self.model
            out = []
            for b in msg.get("content") or []:
                t = b.get("type")
                if t == "text" and b.get("text", "").strip():
                    out += self.add({"kind": "text", "text": b["text"], "model": self.model, "ts": _ts(d)})
                elif t == "thinking":
                    out += self.add({"kind": "thinking", "text": b.get("thinking", "")})
                elif t == "tool_use":
                    item = {"kind": "tool", "name": b.get("name", ""), "input": b.get("input") or {}, "result": None,
                            "error": False, "ts": _ts(d)}
                    self.tools[b.get("id")] = item
                    out += self.add(item)
            return out
        if kind == "user":
            content = msg.get("content")
            if isinstance(content, str):
                text = lib._prompt(content)
                return self.add({"kind": "user", "text": text, "images": 0, "ts": _ts(d)}) if text else []
            out, words, images = [], [], 0
            for b in content or []:
                t = b.get("type")
                if t == "tool_result":
                    item = self.tools.get(b.get("tool_use_id"))
                    if item is not None:
                        item["result"], item["error"] = _result_text(b.get("content")), bool(b.get("is_error"))
                        out.append(("update", item))
                elif t == "text":
                    words.append(b.get("text", ""))
                elif t == "image":
                    images += 1
            text = lib._prompt("\n".join(words))
            if text or images and words:
                out += self.add({"kind": "user", "text": text, "images": images, "ts": _ts(d)})
            return out
        return []


SENT_LINES, SENT_CHARS = 400, 40_000   # what a window gets of a long tool output or file (it shows less)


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
        self.sid, self.items, self.context, self.model = sid, [], 0, ""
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
        self.items, self.context, self.model, self.waiting = [], 0, "", []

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
