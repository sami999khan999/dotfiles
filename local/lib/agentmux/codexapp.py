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

import lib
import plans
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
        self.window, self.next_model = 0, None   # its context window (Codex says); a model you chose for the next turn

    def add(self, item):
        item["id"] = len(self.items)
        self.items.append(item)
        return [["add", item]]

    def item(self, it, done=False):
        """A Codex item started or completed: ours added or brought up to date."""
        kind, cid = it.get("type"), it.get("id")
        mine = self.by_codex.get(cid)
        new = convert(it)
        if new is None:
            return []
        if mine is None:
            self.by_codex[cid] = new
            return (self.answered(new["text"]) if kind == "userMessage" else []) + self.add(new)
        if new["kind"] == "plan":   # (what became of it is ours to know, not Codex's)
            new["state"] = mine.get("state", new["state"])
        new["id"] = mine["id"]
        if mine.get("text") and not new.get("text") and "text" in new:   # streamed, and not sent again at the end
            new["text"] = mine["text"]
        mine.clear()
        mine.update(new)
        return [["update", mine]]

    def running(self):
        """What it left running in the background, as items (chat.Reader.left's, "process" instead of a task)."""
        return [{**self.by_codex[cid], "background": True, "process": pid, "ts": self.began.get(cid), "printed": self.printed.get(cid, "")}
                for cid, pid in self.left.items() if cid in self.by_codex]

    def answered(self, text):
        """Your message after a plan is what you say to it: go, or changes."""
        plan = self.waiting_plan()
        if not plan:
            return []
        plan["state"] = "approved" if text.strip() == plans.START else "changes"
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
                "result": "" if done else None, "error": it.get("status") == "failed"}
    if t == "mcpToolCall":
        done = it.get("status") not in ("inProgress", None)
        return {"kind": "tool", "name": f"{it.get('server', '')}.{it.get('tool', '')}", "input": it.get("arguments") or {},
                "result": json.dumps(it.get("result") or it.get("error") or "")[:4000] if done else None,
                "error": bool(it.get("error"))}
    if t == "webSearch":
        return {"kind": "tool", "name": "WebSearch", "input": {"query": it.get("query", "")}, "result": "", "error": False}
    if t == "contextCompaction":
        return {"kind": "divider", "text": "Context compacted"}
    return None


class Server:
    """`codex app-server` for one account. on_event(kind, data) tells agentmuxd what happened:
    ("ops", (tid, ops)), ("state", (tid, state)), ("ask", (tid, request id, ask)), ("asked", request id),
    ("limits", rate limits)."""

    def __init__(self, account, on_event):
        self.account, self.on_event = account, on_event
        self.next_id, self.waiting, self.threads, self.buf = 1, {}, {}, b""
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
            if "method" in msg and "id" in msg:
                self.server_request(msg)
            elif "method" in msg:
                self.notification(msg["method"], msg.get("params") or {})
            elif msg.get("id") in self.waiting:
                cb = self.waiting.pop(msg["id"])
                if cb:
                    cb(msg.get("result") if "result" in msg else {"error": msg.get("error")})
        return True

    # ---- threads ---------------------------------------------------------------------------------
    def thread(self, tid):
        return self.threads.setdefault(tid, Thread(tid))

    def start(self, cwd, text, on_started, plan=False):
        """A new conversation in cwd, its first message what you wrote (plan: it plans first)."""
        def started(r):
            tid = ((r or {}).get("thread") or {}).get("id")
            if tid:
                self.thread(tid).model = (r or {}).get("model") or ((r or {}).get("thread") or {}).get("model") or ""
                self.thread(tid).effort = (r or {}).get("reasoningEffort") or ""
            if not tid:
                return on_started(None, (r or {}).get("error"))
            self.thread(tid).joined = True
            self.thread(tid).plan = True if plan else None
            on_started(tid, None)
            self.send(tid, text)
        self.request("thread/start", {"cwd": cwd}, started)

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
            if again:
                self.on_event("ops", (tid, ops))
            else:
                self.on_event("reset", tid)
            th.took = time.monotonic() - asked   # (the whole conversation, every time: CodexFollow asks less often for a long one)
        self.request("thread/read", {"threadId": tid, "includeTurns": True}, got)

    def send(self, tid, text):
        """Your message as a turn. A conversation this server hasn't run yet is resumed first (thread/resume:
        loaded from Codex's own files; no turn of its own)."""
        th = self.thread(tid)
        params = {"threadId": tid, "input": [{"type": "text", "text": text}]}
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
            self.request("turn/start", params)
        if getattr(th, "joined", False):
            return turn()
        th.joined = True
        self.request("thread/resume", {"threadId": tid}, turn)

    def models(self, done):
        """[(id, name)] of the models this account can use (Codex's model/list)."""
        def got(r):
            data = (r or {}).get("data") or (r or {}).get("models") or []
            done([(m.get("id") or m.get("model"), m.get("displayName") or m.get("id") or m.get("model")) for m in data
                  if isinstance(m, dict) and (m.get("id") or m.get("model"))])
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
                          "turn": True}) if turn.get("durationMs") else []
            if ops:
                self.on_event("ops", (tid, ops))
            self.on_event("state", (tid, th.state))
            if th.began:
                self.ask_left(tid)
        elif method == "thread/tokenUsage/updated" and th:
            usage = (p.get("tokenUsage") or {}).get("last") or (p.get("tokenUsage") or {}).get("total") or {}
            th.context = usage.get("inputTokens") or usage.get("totalTokens") or th.context
            th.window = (p.get("tokenUsage") or {}).get("modelContextWindow") or th.window
        elif method == "account/rateLimits/updated":
            self.on_event("limits", p.get("rateLimits") or p)

    def server_request(self, msg):
        """Codex asks: run a command, change files, answer a question. Shown in the windows; answered
        with your choice (reply_to)."""
        p, method = msg.get("params") or {}, msg["method"]
        tid = p.get("threadId", "")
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
        else:   # anything else (an MCP sign-in, a login refresh): declined, the agent's own way to ask stays
            self.write({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32601, "message": "not handled by agentmux"}})
            return
        self.on_event("ask", (tid, msg["id"], method, ask))

    def answer(self, rid, method, ask, answer):
        """Your answer to a request (None: declined; there is no other screen to answer it on)."""
        if method == "item/tool/requestUserInput":
            picked = (answer or {}).get("answers") or {}
            out = {}
            for q in ask["input"]["questions"]:
                chosen = picked.get(q["question"], "")
                parts, known = [c for c in chosen.split(", ") if c], {o["label"] for o in q["options"]}
                # (your own words, or a choice with a comma in it, are one answer)
                out[q["id"]] = {"answers": parts if len(parts) > 1 and set(parts) <= known else [chosen] if chosen else []}
            self.reply(rid, {"answers": out})
            return
        ok = isinstance(answer, dict) and answer.get("allow")
        if method in ("execCommandApproval", "applyPatchApproval"):   # the older requests' own words
            self.reply(rid, {"decision": "approved" if ok else "denied"})
        else:
            self.reply(rid, {"decision": "accept" if ok else "decline"})

    def stop(self):
        if self.proc.poll() is None:
            self.proc.terminate()
