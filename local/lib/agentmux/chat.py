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
