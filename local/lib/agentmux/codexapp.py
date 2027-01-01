"""codexapp.py — Codex threads in the agentmux app, through Codex's own app-server (`codex app-server`, the
interface OpenAI made for editors and apps; JSON-RPC over its stdin / stdout).

One app-server per Codex account (CODEX_HOME), started by agentmuxd when a thread needs it. It runs on that
account's own login: agentmux never sees a token. It introduces itself honestly (clientInfo "agentmux"),
sends only the messages you write (turn/start), and answers Codex's approval requests with what you choose in
the window. Codex keeps the conversations itself (its own session files), so a thread is resumed by its id.

Server(account, on_event) — the process; Thread — one conversation's chat items (chat.py's kinds), built from
Codex's items (userMessage, agentMessage, reasoning, commandExecution, fileChange, mcpToolCall, webSearch…)."""
import json, os, re, shlex, subprocess, time

from gi.repository import GLib

import browsing
import chat
import lib
import plans
import prompts
from chat import _duration

PRINTED = 32 << 10   # characters kept of what a command in the background printed
CLIENT = {"name": "agentmux", "title": "agentmux", "version": "1"}


class Thread:
    """A Codex conversation as chat items; ops ready for the windows ([["add" | "update", item]])."""

    def __init__(self, tid):
        self.tid, self.items, self.by_codex = tid, [], {}   # Codex item id -> our item
        self.state, self.turn, self.context, self.model = "idle", None, 0, ""
        self.effort, self.next_effort = "", None   # how hard it thinks; the level you chose for the next turn
        self.left, self.began, self.printed = {}, {}, {}   # commands left running: Codex item id -> its process, when
        # it began, the end of what it printed since (what it said in its first second Codex keeps until it ends)
        self.plan = None   # plan mode for the next turns: True, False, None (never touched: Codex's own way)
        self.web = browsing.Pages()
        self.window, self.next_model = 0, None   # its context window (Codex says); a model you chose for the next turn

    def add(self, item):
        item["id"] = len(self.items)
        if item["kind"] == "user":
            item["n"] = prompts.number(self.items)
        self.items.append(item)
        return [["add", item]]

    def item(self, it, done=False):
        """A Codex item started or completed: ours added or brought up to date."""
        kind, cid = it.get("type"), it.get("id")
        mine = self.by_codex.get(cid)
        new = convert(it)
        if kind == "contextCompaction" and not done:
            new = chat.compaction("running")
        if new is None:
            return []
        if mine is None:
            self.by_codex[cid] = new
            return self.web.mark((self.answered(new["text"]) if kind == "userMessage" else []) + self.add(new))
        if new["kind"] == "plan":   # (what became of it is ours to know, not Codex's)
            new["state"] = mine.get("state", new["state"])
        new["id"] = mine["id"]
        if mine.get("text") and not new.get("text") and "text" in new:   # streamed, and not sent again at the end
            new["text"] = mine["text"]
        mine.clear()
        mine.update(new)
        return self.web.mark([["update", mine]])

    def said(self, key, text, error=True):
        """A line of its own in the chat (what stopped a turn, a try that failed), brought up to date under the same key."""
        mine = self.by_codex.get(key)
        if mine is None:
            mine = self.by_codex[key] = {"kind": "divider", "text": text, "error": error}
            return self.add(mine)
        if mine["text"] == text and mine["error"] == error:
            return []
        mine.update(text=text, error=error)
        return [["update", mine]]

    def ended(self, turn):
        """How a turn ended, when that wasn't well."""
        cut = [i for i in self.items[-20:] if i.get("compact") == "running"] if turn.get("error") or turn.get("status") == "interrupted" else []
        for i in cut:   # (it never says that one ended)
            i.update(chat.compaction("failed"))
        if cut:
            return [["update", i] for i in cut] + self.ended(turn)
        if turn.get("error"):
            return self.said(f"end:{turn.get('id')}", why(turn["error"]))
        if turn.get("status") != "interrupted":
            return []
        after = f" after {_duration(turn['durationMs'])}" if turn.get("durationMs") else ""
        return self.said(f"end:{turn.get('id')}", f"Stopped{after}", False)

    def todos(self, turn, plan):
        """Its to-do list, one for each turn (turn/plan/updated)."""
        key, new = f"todos:{turn}", {"kind": "tool", "name": "TodoWrite", "result": "", "error": False, "input": {"todos": [
            {"content": s.get("step", ""), "activeForm": s.get("step", ""),
             "status": {"inProgress": "in_progress"}.get(s.get("status"), s.get("status"))} for s in plan]}}
        if key in self.by_codex:
            self.by_codex[key].update(new)
            return [["update", self.by_codex[key]]]
        self.by_codex[key] = new
        return self.add(new)

    def running(self):
        """What it left running in the background, as items (chat.Reader.left's, "process" instead of a task)."""
        return [{**self.by_codex[cid], "background": True, "process": pid, "ts": self.began.get(cid), "printed": self.printed.get(cid, "")}
                for cid, pid in self.left.items() if cid in self.by_codex]

    def answered(self, text):
        """Your message after a plan is what you say to it: go, or changes."""
        plan = next((i for i in reversed(self.items) if i["kind"] == "plan"), None)
        if not plan or plan.get("state") == "approved" or plan.get("state") == "changes" and not plans.starts(text):
            return []
        plan["state"] = "approved" if plans.starts(text) else "changes"
        return [["update", plan]]

    def waiting_plan(self):
        plan = next((i for i in reversed(self.items) if i["kind"] == "plan"), None)
        return plan if plan and plan.get("state") == "waiting" else None

    def delta(self, cid, text, kind="text"):
        """Streamed words of an answer (item/agentMessage/delta) or of its thinking's summary."""
        mine = self.by_codex.get(cid)
        if mine is None:
            mine = self.by_codex[cid] = {"kind": kind, "text": ""}
            ops = self.add(mine)
        else:
            ops = [["update", mine]]
        mine["text"] = mine.get("text", "") + text
        return ops


def why(error):
    """Codex's error as one line: some are the server's JSON as it came."""
    text = str((error or {}).get("message") or "Codex stopped with an error").strip()
    try:
        d = json.loads(text)
        d = d.get("error") if isinstance(d.get("error"), dict) else d
        text = str(d.get("message") or d.get("detail") or text)
    except (ValueError, AttributeError):
        pass
    return " ".join(text.split())[:400]


def mcp_said(it):
    """What an MCP server's tool answered: its words, a picture as a word."""
    wrong, got = it.get("error"), it.get("result")
    if wrong:
        return str(wrong.get("message") if isinstance(wrong, dict) else wrong)
    parts = got.get("content") if isinstance(got, dict) else None
    if not isinstance(parts, list):
        return json.dumps(got or "")[:4000]
    return "\n".join(str(p.get("text") or "") if p.get("type") == "text" else f"[{p.get('type', 'data')}]" for p in parts if isinstance(p, dict))


def bare(cmd):
    """The command as you'd type it: Codex runs each in `bash -lc "…"`."""
    m = re.match(r"^\S*/?(?:ba|z)?sh -lc (.+)$", cmd or "", re.S)
    if not m:
        return cmd or ""
    try:
        return shlex.split(m.group(1))[0]
    except (ValueError, IndexError):
        return m.group(1)


def convert(it):
    """A Codex item as one of ours, or None for one not shown."""
    t = it.get("type")
    if t == "userMessage":
        text = "\n".join(c.get("text", "") for c in it.get("content") or [] if c.get("type") == "text")
        images = sum(1 for c in it.get("content") or [] if c.get("type") in ("image", "localImage"))
        return {"kind": "user", "text": text, "images": images}
    if t == "agentMessage":
        return {"kind": "text", "text": it.get("text", "")}
    if t == "plan":
        return {"kind": "plan", "name": "ExitPlanMode", "state": "waiting", "text": it.get("text", "")}
    if t == "reasoning":
        parts = it.get("summary") or []
        text = "\n\n".join(p if isinstance(p, str) else p.get("text", "") for p in parts)
        return {"kind": "thinking", "text": text}
    if t == "commandExecution":
        done = it.get("status") not in ("inProgress", None)
        return {"kind": "tool", "name": "Bash", "input": {"command": bare(it.get("command"))},
                "result": (it.get("aggregatedOutput") or "") if done else None,
                "error": done and (it.get("exitCode") or 0) != 0}
    if t == "fileChange":
        done = it.get("status") not in ("inProgress", None)
        return {"kind": "tool", "name": "Patch", "input": {"changes": it.get("changes") or []},
                "result": "" if done else None, "error": it.get("status") in ("failed", "declined")}   # (declined: by you)
    if t == "mcpToolCall":
        done = it.get("status") not in ("inProgress", None)
        return {"kind": "tool", "name": ".".join((it.get("tool") or "").partition("__")[::2]) if it.get("server") == "hub"   # (whose it is behind the hub)
                else f"{it.get('server', '')}.{it.get('tool', '')}", "input": it.get("arguments") or {},
                "result": mcp_said(it) if done else None,
                "error": bool(it.get("error"))}
    if t == "webSearch":
        return {"kind": "tool", "name": "WebSearch", "input": {"query": it.get("query", "")}, "result": "", "error": False}
    if t == "imageView":
        return {"kind": "tool", "name": "Read", "input": {"file_path": it.get("path", "")}, "result": "", "error": False}
    if t in ("dynamicToolCall", "imageGeneration"):
        done, failed = it.get("status") not in ("inProgress", "in_progress", None), it.get("success") is False or it.get("failure")
        said = "\n".join(c.get("text", "") for c in it.get("contentItems") or [] if isinstance(c, dict)) or it.get("savedPath") or ""
        return {"kind": "tool", "name": it.get("tool") or "Image", "input": it.get("arguments") or {"prompt": it.get("revisedPrompt") or ""},
                "result": said if done else None, "error": bool(failed)}
    if t == "collabAgentToolCall" and it.get("prompt"):
        done = it.get("status") not in ("inProgress", None)
        return {"kind": "tool", "name": "Agent", "input": {"description": it["prompt"].split("\n")[0][:80], "prompt": it["prompt"]},
                "result": "" if done else None, "error": it.get("status") == "failed"}
    if t == "contextCompaction":
        return chat.compaction("done")
    return None


class Server:
    """`codex app-server` for one account. on_event(kind, data) tells agentmuxd what happened:
    ("ops", (tid, ops)), ("state", (tid, state)), ("ask", (tid, request id, ask)), ("asked", request id),
    ("limits", rate limits)."""

    def __init__(self, account, on_event):
        self.account, self.on_event = account, on_event
        self.note = lambda tid, text: ""   # what the agent is to know beside a message (daemon.note)
        self.next_id, self.waiting, self.threads, self.buf = 1, {}, {}, b""
        self.sides = {}   # side chats (aside): their id -> {"told", "text", "turn"}
        env = dict(lib.no_tmux_env())
        if account != "main":
            env["CODEX_HOME"] = lib.account_dir("codex", account)
        os.makedirs(lib.CACHE, exist_ok=True)
        log = os.path.join(lib.CACHE, "codex-app-server.log")
        big = os.path.exists(log) and os.path.getsize(log) > 1_000_000   # started over once it's big
        self.proc = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=open(log, "wb" if big else "ab"), env=env,
                                     cwd=lib.HOME, start_new_session=True)
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.proc.stdout.fileno(), GLib.IOCondition.IN | GLib.IOCondition.HUP,
                              self.readable)
        # (experimentalApi: a turn in plan mode is still one of its experiments)
        self.request("initialize", {"clientInfo": CLIENT, "capabilities": {"experimentalApi": True}}, lambda _r: self.notify("initialized"))

    # ---- JSON-RPC --------------------------------------------------------------------------------
    def write(self, msg):
        try:
            self.proc.stdin.write((json.dumps(msg) + "\n").encode())
            self.proc.stdin.flush()
        except (OSError, ValueError):
            pass

    def request(self, method, params, on_reply=None):
        rid = self.next_id
        self.next_id += 1
        self.waiting[rid] = on_reply
        self.write({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})

    def notify(self, method, params=None):
        self.write({"jsonrpc": "2.0", "method": method, **({"params": params} if params is not None else {})})

    def reply(self, rid, result):
        self.write({"jsonrpc": "2.0", "id": rid, "result": result})

    def readable(self, fd, cond):
        chunk = os.read(fd, 1 << 20) if cond & GLib.IOCondition.IN else b""
        if not chunk:
            self.proc.wait()
            for tid in self.threads:
                self.on_event("state", (tid, "shell"))   # gone: shown as exited until it's needed again
            self.on_event("gone", self.account)
            return False
        self.buf += chunk
        *lines, self.buf = self.buf.split(b"\n")
        for raw in lines:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            try:
                self.told(msg)
            except Exception:   # let through, it would end this watch: nothing more heard from any of Codex's threads
                lib.log_error("agentmuxd", f"codex {msg.get('method') or 'reply'}" if isinstance(msg, dict) else "codex")
        return True

    def told(self, msg):
        if "method" in msg and "id" in msg:
            self.server_request(msg)
        elif "method" in msg:
            self.notification(msg["method"], msg.get("params") or {})
        elif msg.get("id") in self.waiting:
            cb = self.waiting.pop(msg["id"])
            if cb:
                cb(msg.get("result") if "result" in msg else {"error": msg.get("error")})

    # ---- threads ---------------------------------------------------------------------------------
    def thread(self, tid):
        return self.threads.setdefault(tid, Thread(tid))

    def start(self, cwd, text, on_started, plan=False, on_untrusted=None, model="", level=""):
        """A new conversation in cwd, its first message what you wrote (plan: it plans first; model, level: on that one, thinking that hard, not its usual). on_untrusted(tid): Codex may only
        read there, as you never said it can trust that folder (its terminal asks as it starts): the message isn't sent yet."""
        def started(r):
            tid = ((r or {}).get("thread") or {}).get("id")
            if tid:
                self.thread(tid).model = (r or {}).get("model") or ((r or {}).get("thread") or {}).get("model") or ""
                self.thread(tid).effort = level or (r or {}).get("reasoningEffort") or ""
            if not tid:
                return on_started(None, (r or {}).get("error"))
            self.thread(tid).joined = True
            self.thread(tid).plan = True if plan else None
            self.thread(tid).next_model, self.thread(tid).next_effort = model or None, level or None
            on_started(tid, None)
            if on_untrusted and (r.get("sandbox") or {}).get("type") == "readOnly":
                self.request("config/read", {"cwd": cwd}, lambda c: self.send(tid, text) if ((c or {}).get("config") or {}).get("sandbox_mode")
                             else on_untrusted(tid))   # (set so in your config: that's how you want it)
                return
            self.send(tid, text)
        self.request("thread/start", {"cwd": cwd}, started)

    def trust(self, folder, done):
        """That folder trusted, kept in Codex's own config as its terminal's question does. done(None, or why not)."""
        self.request("config/value/write", {"keyPath": f"projects.{json.dumps(folder)}", "mergeStrategy": "upsert",
                                            "value": {"trust_level": "trusted"}},
                     lambda r: done(why(r["error"]) if (r or {}).get("error") else None))

    def read(self, tid, again=False):
        """An existing conversation, only read (thread/read): shown without joining it. Read again (its
        file changed: the Codex in a terminal wrote to it), what changed goes out as ops."""
        asked = time.monotonic()

        def got(r):
            th = self.thread(tid)
            th.model = ((r or {}).get("thread") or {}).get("model") or th.model
            if not th.next_effort:
                th.effort = ((r or {}).get("thread") or {}).get("reasoningEffort") or th.effort
            ops = []
            for turn in ((r or {}).get("thread") or {}).get("turns") or []:
                for it in turn.get("items") or []:
                    before = th.by_codex.get(it.get("id"))
                    old = dict(before) if before else None
                    for op in th.item(it, True):
                        if op[0] == "add" or op[1] != old:
                            ops.append(op)
                ops += th.ended(turn)
            if again:
                self.on_event("ops", (tid, ops))
            else:
                self.on_event("reset", tid)
            th.took = time.monotonic() - asked   # (the whole conversation, every time: CodexFollow asks less often for a long one)
        self.request("thread/read", {"threadId": tid, "includeTurns": True}, got)

    def send(self, tid, text):
        """Your message as a turn. A conversation this server hasn't run yet is resumed first (thread/resume:
        loaded from Codex's own files; no turn of its own)."""
        if text.strip() == "/compact":
            return self.compact(tid)
        th = self.thread(tid)
        params = {"threadId": tid, "input": [{"type": "text", "text": text}]}
        note = self.note(tid, text)
        if note or getattr(th, "noted", False):   # beside your words, not in them; it would stay for every turn: cleared with the next
            params["additionalContext"], th.noted = {"agentmux": {"kind": "application", "value": note}} if note else {}, bool(note)
        th.next_model, th.next_effort, chosen, level = None, None, th.next_model, th.next_effort
        if chosen:   # the model you chose: from this turn on (Codex keeps it for the next ones)
            params["model"] = th.model = chosen
        if level:
            params["effort"] = level

        def turn(resumed=None):
            th.model = th.model or (resumed or {}).get("model") or ""
            if th.plan is not None and th.model:   # (Codex stays in the mode of the last turn: said each time)
                params["collaborationMode"] = {"mode": "plan" if th.plan else "default", "settings": {
                    "model": th.model, "reasoning_effort": level or th.effort or None, "developer_instructions": None}}
            if (resumed or {}).get("error"):
                return begun(resumed)
            self.request("turn/start", params, begun)

        def begun(r):
            if not (r or {}).get("error"):
                return
            th.joined, th.state = False, "error"   # it never began: your words stay in the chat, and why
            self.on_event("ops", (tid, th.add({"kind": "user", "text": text, "images": 0})
                                  + th.add({"kind": "divider", "text": "Not sent: " + (
                                      "Codex doesn't have this conversation any more" if "no rollout" in str(r["error"]) else why(r["error"])), "error": True})))
            self.on_event("state", (tid, "error"))
        if getattr(th, "joined", False):
            return turn()
        th.joined = True
        self.request("thread/resume", {"threadId": tid}, turn)

    def compact(self, tid):
        """Its context made smaller, as /compact on Codex's own screen: a turn of its own, told like any other."""
        th = self.thread(tid)

        def begun(r):
            if (r or {}).get("error"):
                th.joined = False
                self.on_event("ops", (tid, th.add(chat.compaction("failed", f"Not compacted: {why(r['error'])}"))))
                self.on_event("state", (tid, th.state))
        start = lambda r=None: begun(r) if (r or {}).get("error") else self.request("thread/compact/start", {"threadId": tid}, begun)
        if getattr(th, "joined", False):
            return start()
        th.joined = True
        self.request("thread/resume", {"threadId": tid}, start)

    def aside(self, tid, side, text, told):
        """A question beside conversation tid, as Codex's /side: a fork of it that's never saved and may only read, so
        nothing it does reaches the thread, which goes on. side: the fork the last one was asked in (None: a new one). told(side, answer so
        far, "asking" | "done" | "error", why)."""
        def ask(side):
            s = self.sides[side] = {"told": lambda *a: told(side, *a), "text": "", "turn": None}

            def begun(r):
                if (r or {}).get("error"):
                    return s["told"]("", "error", why(r["error"]))
                s["turn"] = ((r or {}).get("turn") or {}).get("id")
            self.request("turn/start", {"threadId": side, "input": [{"type": "text", "text": text}]}, begun)

        def forked(r):
            new = ((r or {}).get("thread") or {}).get("id")
            if not new:
                err = (r or {}).get("error")
                return told(None, "", "error", "Nothing has been said in it yet" if "no rollout" in str(err) else why(err) if err else "Codex didn't answer")
            ask(new)
        if side in self.sides:
            return ask(side)

        def fork(r):   # (without your MCP servers: each fork starts them anew, and waited for them up to half a minute)
            off = {name: {"enabled": False} for name in ((r or {}).get("config") or {}).get("mcp_servers") or {}}
            self.request("thread/fork", {"threadId": tid, "ephemeral": True, "excludeTurns": True, "sandbox": "read-only",
                                         "approvalPolicy": "never", **({"config": {"mcp_servers": off}} if off else {})}, forked)
        self.request("config/read", {}, fork)

    def aside_over(self, side):
        s = self.sides.pop(side, None)
        if s:
            if s["turn"]:
                self.request("turn/interrupt", {"threadId": side, "turnId": s["turn"]})
            self.request("thread/unsubscribe", {"threadId": side})

    def aside_said(self, side, method, p):
        s, it = self.sides[side], p.get("item") or {}
        if method == "item/agentMessage/delta":
            if p.get("itemId") != s.get("item"):   # (what it said before it looked something up isn't the answer)
                s["item"], s["text"] = p.get("itemId"), ""
            s["text"] += p.get("delta", "")
            s["told"](s["text"], "asking", "")
        elif method == "item/completed" and it.get("type") == "agentMessage":
            s["item"], s["text"] = it.get("id"), it.get("text") or s["text"]
        elif method == "turn/started":
            s["turn"] = (p.get("turn") or {}).get("id")
        elif method == "turn/completed":
            s["turn"], err = None, (p.get("turn") or {}).get("error")
            s["told"](s["text"], "error" if err or not s["text"] else "done", why(err) if err else "" if s["text"] else "It gave no answer")

    def models(self, done):
        """[(id, name)] of the models this account can use (Codex's model/list)."""
        def got(r):
            data = (r or {}).get("data") or (r or {}).get("models") or []
            done([(m.get("id") or m.get("model"), m.get("displayName") or m.get("id") or m.get("model")) for m in data
                  if isinstance(m, dict) and (m.get("id") or m.get("model"))])
        self.request("model/list", {}, got)

    def starts(self, done):
        """done({"models": [[id, name, levels, its usual level]], "usual": id}): what a new thread can start on (starts.py), from
        its model/list and your config."""
        def got(r):
            data = [m for m in (r or {}).get("data") or [] if isinstance(m, dict) and (m.get("id") or m.get("model"))]
            def set_to(c):
                c = (c or {}).get("config") or {}
                level, models, usual = c.get("model_reasoning_effort"), [], ""
                for m in data:
                    levels = [o.get("reasoningEffort") for o in m.get("supportedReasoningEfforts") or [] if o.get("reasoningEffort")]
                    mid = m.get("id") or m["model"]
                    models.append([mid, m.get("displayName") or mid, levels, level if level in levels else m.get("defaultReasoningEffort") or ""])
                    if c.get("model") in (mid, m.get("model")) if c.get("model") else m.get("isDefault"):
                        usual = mid
                done({"models": models, "usual": usual})
            self.request("config/read", {}, set_to)
        self.request("model/list", {}, got)

    def efforts(self, model, done):
        """done(levels, the model's own default) of that model (Codex's model/list)."""
        def got(r):
            data = [m for m in (r or {}).get("data") or [] if isinstance(m, dict)]
            m = next((m for m in data if model and model.lower() in [str(m.get(k)).lower() for k in ("model", "id", "displayName")]),
                     None) \
                or next((m for m in data if not model and m.get("isDefault")), {})
            done([o.get("reasoningEffort") for o in m.get("supportedReasoningEfforts") or [] if o.get("reasoningEffort")],
                 m.get("defaultReasoningEffort") or "")
        self.request("model/list", {}, got)

    def ask_left(self, tid):
        """Which of its commands run in the background now (Codex's own list; no model is asked)."""
        def got(r):
            th = self.thread(tid)
            if "data" not in (r or {}):   # (an older Codex: none known)
                return
            now = {t["itemId"]: t["processId"] for t in r["data"]}
            if now != th.left:
                th.left = now
                self.on_event("left", tid)
        self.request("thread/backgroundTerminals/list", {"threadId": tid}, got)

    def end(self, tid, process, done):
        """One of those ended: done(None, or why not)."""
        def got(r):
            done(None if (r or {}).get("terminated") else "Codex didn't find it: it may have ended already")
            self.ask_left(tid)
        self.request("thread/backgroundTerminals/terminate", {"threadId": tid, "processId": process}, got)

    def interrupt(self, tid):
        th = self.threads.get(tid)
        if th and th.turn:
            self.request("turn/interrupt", {"threadId": tid, "turnId": th.turn})

    def notification(self, method, p):
        tid = p.get("threadId")
        if tid in self.sides:
            return self.aside_said(tid, method, p)
        th = self.thread(tid) if tid else None
        if method in ("item/started", "item/completed") and th:
            it = p.get("item") or {}
            if it.get("type") == "commandExecution":
                if method == "item/started":
                    th.began[it.get("id")] = (it.get("startedAtMs") or 0) / 1000 or time.time()
                else:
                    th.left.pop(it.get("id"), None)
                    th.began.pop(it.get("id"), None)
                    th.printed.pop(it.get("id"), None)
            self.on_event("ops", (tid, th.item(it, method == "item/completed")))
            if th.began and it.get("id") not in th.began:   # it goes on to something else while a command runs
                self.ask_left(tid)
        elif method == "item/commandExecution/outputDelta" and th:
            cid = p.get("itemId")
            if cid in th.began:
                th.printed[cid] = (th.printed.get(cid, "") + p.get("delta", ""))[-PRINTED:]
                if cid in th.left:
                    self.on_event("left", tid)
        elif method == "item/agentMessage/delta" and th:
            self.on_event("ops", (tid, th.delta(p.get("itemId"), p.get("delta", ""))))
        elif method == "item/plan/delta" and th:
            self.on_event("ops", (tid, th.delta(p.get("itemId"), p.get("delta", ""), "plan")))
        elif method == "item/reasoning/summaryTextDelta" and th:
            self.on_event("ops", (tid, th.delta(p.get("itemId"), p.get("delta", ""), "thinking")))
        elif method == "turn/started" and th:
            th.turn, th.state = (p.get("turn") or {}).get("id"), "working"
            self.on_event("state", (tid, "working"))
        elif method == "turn/completed" and th:
            turn = p.get("turn") or {}
            th.turn, th.state = None, "error" if turn.get("error") else "done"
            ops = th.add({"kind": "divider", "text": f"Worked for {_duration(turn.get('durationMs') or 0)}",
                          "turn": True}) if turn.get("durationMs") and turn.get("status") != "interrupted" else []
            ops = th.ended(turn) + ops
            if ops:
                self.on_event("ops", (tid, ops))
            self.on_event("state", (tid, th.state))
            if th.began:
                self.ask_left(tid)
        elif method == "thread/tokenUsage/updated" and th:
            usage = (p.get("tokenUsage") or {}).get("last") or (p.get("tokenUsage") or {}).get("total") or {}
            th.context = usage.get("inputTokens") or usage.get("totalTokens") or th.context
            th.window = (p.get("tokenUsage") or {}).get("modelContextWindow") or th.window
        elif method == "error" and th and p.get("willRetry"):   # (one that ends the turn comes with it)
            self.on_event("ops", (tid, th.said(f"try:{p.get('turnId')}", f"Trying again: {why(p.get('error'))}", False)))
        elif method == "turn/plan/updated" and th and p.get("plan"):
            self.on_event("ops", (tid, th.todos(p.get("turnId"), p["plan"])))
        elif method == "serverRequest/resolved":   # answered elsewhere, or its turn was stopped: nothing waits any more
            self.on_event("asked", p.get("requestId"))
        elif method == "account/rateLimits/updated":
            self.on_event("limits", p.get("rateLimits") or p)

    def server_request(self, msg):
        """Codex asks: run a command, change files, answer a question. Shown in the windows; answered
        with your choice (reply_to)."""
        p, method = msg.get("params") or {}, msg["method"]
        tid = p.get("threadId", "")
        if tid in self.sides:   # (it may only read and say)
            return self.write({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "not in a side question"}})
        if method in ("item/commandExecution/requestApproval", "execCommandApproval"):
            cmd = bare(p.get("command") or " ".join(p.get("command_argv") or []))
            ask = {"kind": "permission", "tool": "Bash", "input": {"command": cmd, "description": p.get("reason") or ""}}
        elif method in ("item/fileChange/requestApproval", "applyPatchApproval"):
            th = self.threads.get(tid)
            item = th.by_codex.get(p.get("itemId")) if th else None
            ask = {"kind": "permission", "tool": "Patch", "input": (item or {}).get("input") or {"changes": []}}
        elif method == "item/tool/requestUserInput":
            qs = [{"question": q.get("question", ""), "header": q.get("header", ""), "id": q.get("id"),
                   "options": [{"label": o.get("label", ""), "description": o.get("description", "")}
                               for o in q.get("options") or []]} for q in p.get("questions") or []]
            ask = {"kind": "question", "tool": "AskUserQuestion", "input": {"questions": qs}}
        elif method == "item/permissions/requestApproval":
            wants = p.get("permissions") or {}
            files = wants.get("fileSystem") or {}
            said = {"read": ", ".join(files.get("read") or []), "write": ", ".join(files.get("write") or []) or (
                    json.dumps(files["entries"]) if files.get("entries") else ""), "network": "yes" if (wants.get("network") or {}).get("enabled") else ""}
            ask = {"kind": "permission", "tool": "More access", "input": {k: v for k, v in {"reason": p.get("reason") or "", **said}.items() if v},
                   "wants": wants}
        elif method == "mcpServer/elicitation/request" and p.get("mode") != "url" and not ((p.get("requestedSchema") or {}).get("properties")):
            # a yes or no of an MCP server (or of Codex, before one of its tools runs); one that wants fields filled in isn't
            ask = {"kind": "permission", "tool": p.get("serverName") or "A tool", "input": {"asks": p.get("message") or ""}}
        else:   # anything else (an MCP sign-in, a login refresh): declined, the agent's own way to ask stays
            self.write({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "not handled by agentmux"}})
            return
        self.on_event("ask", (tid, msg["id"], method, ask))

    def answer(self, rid, method, ask, answer):
        """Your answer to a request (None: declined; there is no other screen to answer it on)."""
        if method == "item/tool/requestUserInput":
            picked = (answer or {}).get("answers") or {}
            out = {}
            each = (answer or {}).get("each") or [{"picked": [], "own": picked.get(q["question"], "")} for q in ask["input"]["questions"]]
            for q, e in zip(ask["input"]["questions"], each):
                out[q["id"]] = {"answers": [*e["picked"], *([e["own"]] if e["own"] else [])]}
            self.reply(rid, {"answers": out})
            return
        ok = isinstance(answer, dict) and answer.get("allow")
        if method == "item/permissions/requestApproval":
            return self.reply(rid, {"permissions": ask.get("wants") or {} if ok else {}, "scope": "turn"})
        if method == "mcpServer/elicitation/request":
            return self.reply(rid, {"action": "accept", "content": {}} if ok else {"action": "decline"})
        if method in ("execCommandApproval", "applyPatchApproval"):   # the older requests' own words
            self.reply(rid, {"decision": "approved" if ok else "denied"})
        else:
            self.reply(rid, {"decision": "accept" if ok else "decline"})

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
