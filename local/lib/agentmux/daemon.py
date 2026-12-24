#!/usr/bin/env python3
"""daemon.py — agentmuxd: what the agentmux app talks to, over $XDG_RUNTIME_DIR/agentmux[-NS]/app.sock.

The agents run as they always do (Claude Code interactive in tmux -L agents); this only reads what they
write and types what you send, so to the agents' makers it is you using their own program:
  - a watched thread's transcript is followed (inotify, no polling) and sent as chat items (chat.py);
  - "send" types your message into the thread (lib.type_message), one message per send, logged;
  - an agent's question (a permission, AskUserQuestion) comes in from its hook (`agentmux ask`) and waits
    for your answer from a window. With no window open the hook is told at once to step aside, so the
    agent shows its own dialog: nothing is ever answered for you.

Protocol: one JSON object per line, both ways.
  window -> {"op": "hello", "role": "app"}     then it is sent "ask" events
            {"op": "watch" | "unwatch", "thread"}
            {"op": "earlier", "thread", "before": id, "count"}   older items, for "Show earlier"
            {"op": "send", "thread", "text"}    {"op": "stop", "thread"}
            {"op": "new", "harness", "project", "text", "account"?}   a thread, its first message yours
            {"op": "close", "thread"}           an app thread (Codex) leaves the list; its conversation stays Codex's
            {"op": "answer", "id", "answer"}    answer: {"allow": bool, "message"?, "answers"?} or null (in the terminal)
  hook   -> {"op": "ask", "thread", "kind": "permission" | "question", "tool", "input", "suggestions"?}
            <- {"answer": ...} once a window answers (null: show the agent's own dialog)
  daemon -> {"ev": "threads", "threads": [{name, project, harness, kind, title, state, account, created, group
             (0 pinned, 1, 2 settled, 3 snoozed, 4 shelved), note, parent, worktree}],
             "projects": [paths]}   on hello and whenever a thread opens, closes, changes state or name
            {"ev": "reset", "thread", "items" (the newest SHOWN), "first" (the first one's id), "context", "model"}
            {"ev": "earlier", "thread", "items", "first"}   {"ev": "items", "thread", "ops"}
            {"ev": "ask", "id", "thread", "kind", "tool", "input"}   {"ev": "asked", "id"} (answered or gone)
            {"ev": "sent", "thread", "ok"}"""
import json, os, signal, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

import chat
import codexapp
import lib

SOCK = f"{lib.RUN}/app.sock"
FS, RS = "\x1f", "\x1e"
# every thread, one subscription: tmux re-checks it once a second and says so only when it changed (as the
# sidebars do; nothing polls). The fields are lib.FIELDS'.
SUB = "#{S:" + FS.join(lib.FORMAT.split("\t")) + RS + "}"
SENDS = f"{lib.CACHE}/sends.log"
SHOWN = 160   # items a window gets on opening a thread (a long thread has thousands); more on "earlier"   # every message sent: when, to which thread, how long (never its text)


class Conn:
    """One client: a window or a hook."""

    def __init__(self, daemon, conn):
        self.d, self.conn, self.role = daemon, conn, ""
        self.out = conn.get_output_stream()
        self.inp = Gio.DataInputStream.new(conn.get_input_stream())
        self.watched, self.closed = set(), False
        self.next_line()

    def next_line(self):
        self.inp.read_line_async(GLib.PRIORITY_DEFAULT, None, self.got)

    def got(self, stream, res):
        try:
            line, _ = stream.read_line_finish_utf8(res)
        except GLib.Error:
            line = None
        if line is None:
            return self.close()
        try:
            msg = json.loads(line)
        except ValueError:
            msg = None
        if isinstance(msg, dict):
            self.d.handle(self, msg)
        if not self.closed:
            self.next_line()

    def send(self, obj):
        if self.closed:
            return
        try:
            self.out.write_all((json.dumps(obj) + "\n").encode(), None)
        except GLib.Error:
            self.close()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            self.conn.close(None)
        except GLib.Error:
            pass
        self.d.gone(self)


class Follow:
    """A thread's transcript, read as it grows."""

    def __init__(self, d, thread):
        self.d, self.thread, self.path, self.pos, self.reader, self.mon = d, thread, None, 0, None, None
        self.watchers, self.due = set(), 0
        self.open()

    def open(self):
        """(Re)start on the file its session record names now (a /clear starts a new one)."""
        rec = lib.load_state().get("sessions", {}).get(self.thread) or {}
        harness = rec.get("harness") or "claude"
        if harness == "opencode":   # one database for every session: its rows, read again as it changes
            if rec.get("id") and isinstance(self.reader, chat.OpencodeReader) and self.reader.sid == rec["id"]:
                return False
            path, reader = chat.OPENCODE_DB + "-wal", chat.OpencodeReader(rec["id"]) if rec.get("id") else None
        else:
            path = None if not rec.get("id") else lib.agy_transcript(rec["id"]) if harness == "agy" \
                else lib.conversation_file(harness, rec.get("project", ""), rec["id"])
            if path == self.path and self.reader:
                return False
            reader = chat.AgyReader() if harness == "agy" else chat.Reader()
        if self.mon:
            self.mon.cancel()
        self.path, self.pos, self.reader, self.mon = path, 0, reader, None
        if path:
            self.read()
            folder = Gio.File.new_for_path(os.path.dirname(path))   # the folder: the file may not be there yet
            self.mon = folder.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", self.changed)
        return True

    def changed(self, _m, f, _o, event):
        if f.get_path() == self.path and event in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.CREATED):
            if isinstance(self.reader, chat.OpencodeReader):   # written many times a second: read once it settles
                if not self.due:
                    self.due = GLib.timeout_add(200, self.settled)
                return
            ops = self.read()
            if ops:
                self.d.tell(self.watchers, {"ev": "items", "thread": self.thread, "ops": ops,
                                            "context": self.reader.context, "model": self.reader.model})

    def settled(self):
        self.due = 0
        ops = self.read()
        if ops:
            self.d.tell(self.watchers, {"ev": "items", "thread": self.thread, "ops": ops,
                                        "context": self.reader.context, "model": self.reader.model})
        return False

    def read(self):
        """The lines written since the last read (a line still being written waits for its end)."""
        if isinstance(self.reader, chat.OpencodeReader):
            return [[op, chat.slim(item)] for op, item in self.reader.poll()]
        ops = []
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return ops
        end = data.rfind(b"\n") + 1
        self.pos += end
        for raw in data[:end].splitlines():
            ops += [[op, chat.slim(item)] for op, item in self.reader.feed(raw)]
        return ops

    def snapshot(self):
        items = self.reader.items if self.reader else []
        first = max(0, len(items) - SHOWN)
        return {"ev": "reset", "thread": self.thread, "items": [chat.slim(i) for i in items[first:]], "first": first,
                "context": self.reader.context if self.reader else 0, "model": self.reader.model if self.reader else ""}

    def stop(self):
        if self.mon:
            self.mon.cancel()
        if self.due:
            GLib.source_remove(self.due)
            self.due = 0


class Threads:
    """The agents server's threads, from a control-mode client's subscription; on_change(list) on a change."""

    def __init__(self, on_change):
        self.on_change, self.ctl, self.buf, self.value, self.rows = on_change, None, "", None, []
        self.connect()

    def connect(self):
        lib.agents("new-session", "-d", "-s", lib.WATCH)   # an invisible session to sit on
        self.ctl = subprocess.Popen(lib.AGENTS + ["-C", "attach", "-t", f"={lib.WATCH}"], stdin=subprocess.PIPE,
                                    stdout=subprocess.PIPE, env=lib.no_tmux_env())
        self.ctl.stdin.write(f"refresh-client -B 'threads::{SUB}'\n".encode())
        self.ctl.stdin.flush()
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.ctl.stdout.fileno(), GLib.IOCondition.IN | GLib.IOCondition.HUP,
                              self.readable)

    def readable(self, fd, cond):
        chunk = os.read(fd, 1 << 16) if cond & GLib.IOCondition.IN else b""
        if not chunk:   # the server went away: try again in a while (it comes back with the next thread)
            self.ctl.wait()
            GLib.timeout_add_seconds(5, lambda: self.connect() and False)
            if self.rows:
                self.rows = []
                self.on_change(self.rows)
            return False
        self.buf += chunk.decode(errors="replace")
        *lines, self.buf = self.buf.split("\n")
        for line in lines:
            if line.startswith("%subscription-changed threads ") and " : " in line:
                value = line.split(" : ", 1)[1]
                if value != self.value:
                    self.value = value
                    self.parse(value.replace("\\037", FS).replace("\\036", RS))
        return True

    def parse(self, value):
        rows = []
        for rec in value.split(RS):
            parts = rec.split(FS)
            if len(parts) != len(lib.FIELDS) or parts[0].startswith("_"):
                continue
            t = dict(zip(lib.FIELDS, parts))
            for k in ("attached", "created", "activity"):
                t[k] = int(t[k] or 0)
            rows.append(t)
        self.rows = rows
        self.on_change(rows)


class AppFollow:
    """A thread the app runs itself (Codex, through its app-server): its items come from the server."""

    def __init__(self, d, thread, rec):
        self.d, self.thread, self.rec, self.watchers = d, thread, rec, set()
        self.server = d.codex_server(rec.get("account") or "main")
        th = self.server.threads.get(rec["sid"])
        if th is None or not th.items:
            self.server.read(rec["sid"])

    def items(self):
        th = self.server.threads.get(self.rec["sid"])
        return th.items if th else []

    def snapshot(self):
        items = self.items()
        first = max(0, len(items) - SHOWN)
        th = self.server.threads.get(self.rec["sid"])
        return {"ev": "reset", "thread": self.thread, "items": [chat.slim(i) for i in items[first:]], "first": first,
                "context": th.context if th else 0, "model": th.model if th else "", "window": th.window if th else 0}

    def open(self):
        return False

    def stop(self):
        pass


class CodexFollow(AppFollow):
    """A Codex thread in a terminal (tmux): read through the app-server (thread/read only: the terminal
    runs it), again each time its session file changes."""

    def __init__(self, d, thread, rec):
        self.path, self.mon, self.due = lib.conversation_file("codex", rec.get("project", ""), rec["sid"]), None, 0
        super().__init__(d, thread, rec)
        if self.path:
            self.mon = Gio.File.new_for_path(self.path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", self.changed)

    def changed(self, *_):
        if not self.due:   # written in bursts: read once it settles
            self.due = GLib.timeout_add(400, self.settled)

    def settled(self):
        self.due = 0
        self.server.read(self.rec["sid"], again=True)
        return False

    def stop(self):
        if self.mon:
            self.mon.cancel()
        if self.due:
            GLib.source_remove(self.due)
            self.due = 0


class Daemon:
    def __init__(self):
        self.conns, self.follows, self.asks, self.next_id = set(), {}, {}, 1
        self.codex = {}   # account -> codexapp.Server, started when a thread needs it
        self.listed = {"ev": "threads", "threads": [], "projects": []}
        os.makedirs(lib.RUN, exist_ok=True)
        try:
            os.unlink(SOCK)
        except FileNotFoundError:
            pass
        self.service = Gio.SocketService()
        self.service.add_address(Gio.UnixSocketAddress.new(SOCK), Gio.SocketType.STREAM, Gio.SocketProtocol.DEFAULT,
                                 None)
        os.chmod(SOCK, 0o600)   # yours only: a Unix socket, never a port
        self.service.connect("incoming", lambda _s, conn, _src: self.conns.add(Conn(self, conn)) or False)
        self.service.start()
        # sessions change (a thread resumed on a new id, a /clear): the followed files are looked up again
        self.state_mon = Gio.File.new_for_path(os.path.dirname(lib.STATE)).monitor_directory(
            Gio.FileMonitorFlags.NONE, None)
        self.state_mon.connect("changed", self.state_changed)
        self.threads = Threads(lambda rows: self.list_threads())

    # ---- the app's own threads (Codex) ---------------------------------------------------------------
    def app_threads(self, st=None):
        return (st or lib.read_state()).get("app_threads", {})

    def by_sid(self, sid):
        """The thread showing Codex's conversation sid: the app's own, or one in a terminal being shown."""
        return next((n for n, r in self.app_threads().items() if r.get("sid") == sid), None) \
            or next((n for n, fl in self.follows.items() if isinstance(fl, AppFollow) and fl.rec.get("sid") == sid), None)

    def codex_server(self, account):
        if account not in self.codex or self.codex[account].proc.poll() is not None:
            self.codex[account] = codexapp.Server(account, lambda kind, data, a=account: self.codex_event(a, kind, data))
        return self.codex[account]

    def codex_event(self, account, kind, data):
        if kind == "gone":
            self.codex.pop(account, None)
        elif kind == "ops":
            tid, ops = data
            name = self.by_sid(tid)
            fl = self.follows.get(name)
            if fl and ops:
                th = fl.server.threads.get(tid)
                self.tell(fl.watchers, {"ev": "items", "thread": name, "ops": [[o, chat.slim(i)] for o, i in ops],
                                        "context": th.context if th else 0, "model": th.model if th else "",
                                        "window": th.window if th else 0})
        elif kind == "reset":
            name = self.by_sid(data)
            if name in self.follows:
                self.tell(self.follows[name].watchers, self.follows[name].snapshot())
        elif kind == "state":
            tid, state = data
            name = self.by_sid(tid)
            if name and state == "working" and name in self.app_threads() and lib.wants_checkpoints(name):
                # a turn starts: its folder as it is now (agentmux's checkpoints, as its hooks make for the
                # others), so Changes can show what this turn did; detached, git can take a moment
                subprocess.Popen([lib.BIN, "checkpoint", name], start_new_session=True, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if name and state == "done" and lib.queued(name):   # your next queued message, now it's free
                text = lib.queue_pop(name)
                rec = self.app_threads().get(name)
                if text and rec:
                    self.codex.get(account).send(tid, text)
                    self.log_send(f"{name} (queued)", text)
                    self.list_threads()
                    return
            if name and state in ("done", "error"):
                if not self.shown(name):
                    lib.mark_finished([name], True)   # "done" in the list until you look at it
                self.tell_user(name, state)
            self.list_threads()
        elif kind == "ask":
            tid, rid, method, ask = data
            aid = self.next_id
            self.next_id += 1
            ev = {"ev": "ask", "id": aid, "thread": self.by_sid(tid) or "", "terminal": False, **ask}
            self.asks[aid] = {"codex": (self.codex.get(account), rid, method, ask), "ev": ev}
            self.tell(self.apps(), ev)   # no window open: it waits (Codex waits for its answer too)
            self.tell_user(ev["thread"], "needs", "Asks to run a command" if ask.get("tool") == "Bash"
                           else "Has a question" if ask.get("kind") == "question" else "Needs your input")
            self.list_threads()

    def new_thread(self, c, m):
        """A thread whose first message is what you wrote: Codex through its app-server, the others as
        agentmux has always started them (their own interactive program in tmux)."""
        harness, project, text = m.get("harness"), m.get("project"), (m.get("text") or "").strip()
        if not (harness and project and text and os.path.isdir(project)):
            return c.send({"ev": "created", "error": "nothing to start"})
        account = m.get("account") or lib.default_account(harness) or "main"
        self.log_send(f"new {harness} thread in {lib.project_name(project)}", text)
        if harness == "codex":
            cwd, branch = project, ""
            if m.get("worktree"):   # a worktree of its own (agentmux's, as for its other threads)
                cwd, branch, err = lib.new_worktree(project)
                if err:
                    return c.send({"ev": "created", "error": f"No worktree: {err}"})
            server = self.codex_server(account or "main")
            def started(tid, err):
                if not tid:
                    return c.send({"ev": "created", "error": str(err or "Codex didn't start the thread")})
                name = self.free_name(project)
                title = " ".join(text.split())[:60]
                lib.edit_state(lambda s: s.setdefault("app_threads", {}).__setitem__(
                    name, {"harness": "codex", "project": project, "account": account or "main", "sid": tid,
                           "created": int(time.time()), "title": title,
                           **({"worktree": cwd, "branch": branch} if branch else {})}))
                self.list_threads()
                c.send({"ev": "created", "thread": name})
            server.start(cwd, text, started)
            return
        import tempfile
        fd, path = tempfile.mkstemp(prefix="prompt-", suffix=".txt", dir=lib.RUN)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        opts = (["--account", account] if account and account != "main" else []) + (["--worktree"] if m.get("worktree") else [])
        subprocess.Popen(["sh", "-c", '"$0" project "$1" && shift && exec "$0" new-thread "$@"',
                          lib.BIN, project, harness, "--prompt-file", path, *opts], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        c.send({"ev": "created", "thread": None})

    def free_name(self, project):
        """<project>·<n>, not used by a tmux thread or another app thread."""
        base = lib.project_name(project)
        used = {t["name"] for t in self.threads.rows} | set(self.app_threads())
        n = 1
        while f"{base}{lib.SEP}{n}" in used:
            n += 1
        return f"{base}{lib.SEP}{n}"

    def log_send(self, what, text):
        try:
            os.makedirs(os.path.dirname(SENDS), exist_ok=True)
            with open(SENDS, "a") as f:
                f.write(f"{time.strftime('%F %T')} {what} {len(text)} chars\n")
        except OSError:
            pass

    def shown(self, name):
        """Some window has this thread open (it gets its items)."""
        fl = self.follows.get(name)
        return bool(fl and any(c.role == "app" for c in fl.watchers))

    def tell_user(self, name, kind, note=""):
        """A desktop notification for an app thread (Codex's: no hook of its own to send one), as agentmux's
        hooks send for the others — not while a window shows it, and as the notification options say."""
        rec = self.app_threads().get(name)
        if not name or not rec or self.shown(name) or not lib.option(f"notify-{kind}"):
            return
        try:
            import cli
        except Exception:
            return
        title = lib.read_state().get("names", {}).get(name) or rec.get("title", "")
        summary = f"{lib.HARNESSES.get(rec['harness'], (rec['harness'],))[0]} · {name}"
        body = {"needs": note or "Needs your input", "done": "Finished", "error": "Stopped with an error"}[kind]
        cli.send_notification(name, summary, body + (f" · {title}" if title else ""), urgent=kind != "done")

    def seen(self, name):
        """Its "finished" mark and its notifications go: you're looking at it."""
        if name in lib.load_state().get("finished", []):
            lib.mark_finished([name], False)
            GLib.idle_add(self.list_threads)
        try:
            import cli
            cli.clear_notices(name)
        except Exception:   # no notification daemon: nothing to close
            pass

    def list_threads(self):
        """What the windows list: each thread with its state and name (yours, else its agent's title)."""
        st = lib.read_state()
        finished = set(st.get("finished", []))
        out = []
        for t in lib.ordered(self.threads.rows, st):
            state = lib.state_of(t)
            if state == "idle" and t["name"] in finished:
                state = "done"
            rec = st.get("sessions", {}).get(t["name"]) or {}
            grp = lib.group(t, st)   # 0 pinned, 1 the rest, 2 settled, 3 snoozed, 4 shelved
            out.append({"name": t["name"], "project": t["project"], "harness": t["harness"], "kind": t["kind"],
                        "title": lib.thread_title(t, st), "state": state, "account": t["account"] or "main",
                        "created": t["created"], "sid": rec.get("id", ""), "group": grp,
                        "note": st.get("notes", {}).get(t["name"], ""), "parent": lib.parent_of(t["name"], st),
                        "worktree": bool(rec.get("worktree")), "queue": lib.queued(t["name"], st)})
        asked = {a["ev"]["thread"] for a in self.asks.values() if "codex" in a}
        for name, rec in self.app_threads(st).items():   # the app's own (Codex): their state from the server
            server = self.codex.get(rec.get("account") or "main")
            th = server.threads.get(rec.get("sid")) if server else None
            state = "needs" if name in asked else th.state if th else "idle"
            out.append({"name": name, "project": rec["project"], "harness": rec["harness"], "kind": "agent",
                        "title": st.get("names", {}).get(name) or rec.get("title", ""), "state": state,
                        "account": rec.get("account") or "main", "created": rec.get("created", 0), "sid": rec.get("sid", ""),
                        "group": lib.group({"name": name}, st), "note": st.get("notes", {}).get(name, ""), "parent": "",
                        "worktree": bool(rec.get("worktree")), "app": True, "queue": lib.queued(name, st)})
        projects = lib.projects(self.threads.rows)
        projects += [r["project"] for r in self.app_threads(st).values() if r["project"] not in projects]
        listed = {"ev": "threads", "threads": out, "projects": projects}
        if listed != self.listed:
            self.listed = listed
            self.tell(self.apps(), listed)

    def apps(self):
        return [c for c in self.conns if c.role == "app" and not c.closed]

    def tell(self, conns, obj):
        for c in list(conns):
            c.send(obj)

    def state_changed(self, _m, f, _o, event):
        # written by os.replace (lib._write_state): seen as the file created
        if f.get_path() == lib.STATE and event in (Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.CHANGES_DONE_HINT):
            for fl in self.follows.values():
                if fl.open():
                    self.tell(fl.watchers, fl.snapshot())
            self.list_threads()   # a name, a finish mark

    def handle(self, c, m):
        op = m.get("op")
        if op == "hello":
            c.role = m.get("role", "")
            if c.role == "app":   # the threads, and questions already waiting
                c.send(self.listed)
                for a in self.asks.values():
                    c.send(a["ev"])
        elif op == "watch" and m.get("thread"):
            t = m["thread"]
            rec = self.app_threads().get(t)
            ses = lib.load_state().get("sessions", {}).get(t) or {}
            if t not in self.follows:
                if rec:
                    self.follows[t] = AppFollow(self, t, rec)
                elif ses.get("harness") == "codex" and ses.get("id"):
                    self.follows[t] = CodexFollow(self, t, {"sid": ses["id"], "account": ses.get("account") or "main",
                                                            "project": ses.get("project", "")})
                else:
                    self.follows[t] = Follow(self, t)
            fl = self.follows[t]
            if c.role == "app":   # shown in a window: looked at (as when a sidebar shows it)
                self.seen(t)
            fl.watchers.add(c)
            c.watched.add(t)
            c.send(fl.snapshot())
        elif op == "earlier" and m.get("thread") in self.follows:
            fl = self.follows[m["thread"]]
            items = fl.items() if isinstance(fl, AppFollow) else fl.reader.items
            before = max(0, min(int(m.get("before") or 0), len(items)))
            first = max(0, before - int(m.get("count") or SHOWN))
            c.send({"ev": "earlier", "thread": m["thread"], "items": [chat.slim(i) for i in items[first:before]],
                    "first": first})
        elif op == "unwatch":
            self.unwatch(c, m.get("thread"))
        elif op == "send" and m.get("thread") and (m.get("text") or "").strip():
            rec = self.app_threads().get(m["thread"])
            if rec:
                server = self.codex_server(rec.get("account") or "main")
                th = server.threads.get(rec["sid"])
                if th and th.state == "working":   # one turn at a time: it goes when this one ends
                    lib.set_queue(m["thread"], lib.queued(m["thread"]) + [m["text"]])
                    c.send({"ev": "sent", "thread": m["thread"], "ok": True, "queued": True})
                    self.list_threads()
                else:
                    server.send(rec["sid"], m["text"])
                    self.log_send(f"{m['thread']}", m["text"])
                    c.send({"ev": "sent", "thread": m["thread"], "ok": True})
            else:
                self.send_text(c, m["thread"], m["text"])
        elif op == "stop" and m.get("thread"):
            rec = self.app_threads().get(m["thread"])
            if rec:
                self.codex_server(rec.get("account") or "main").interrupt(rec["sid"])
            else:
                lib.agents("send-keys", "-t", f"={m['thread']}:", "Escape")
        elif op == "new":
            self.new_thread(c, m)
        elif op == "models" and m.get("thread") in self.app_threads():   # a Codex app thread's choices
            rec = self.app_threads()[m["thread"]]
            server = self.codex_server(rec.get("account") or "main")
            server.models(lambda ms, t=m["thread"]: c.send({"ev": "models", "thread": t, "models": ms}))
        elif op == "model" and m.get("thread") in self.app_threads() and m.get("model"):
            rec = self.app_threads()[m["thread"]]
            self.codex_server(rec.get("account") or "main").thread(rec["sid"]).next_model = m["model"]
        elif op == "close" and m.get("thread") in self.app_threads():
            name = m["thread"]
            lib.edit_state(lambda s: s.get("app_threads", {}).pop(name, None))
            fl = self.follows.pop(name, None)
            if fl:
                fl.stop()
            self.list_threads()
        elif op == "ask":
            self.ask(c, m)
        elif op == "answer":
            a = self.asks.pop(m.get("id"), None)
            if a and "codex" in a:
                server, rid, method, ask = a["codex"]
                if server:
                    server.answer(rid, method, ask, m.get("answer"))
                self.tell(self.apps(), {"ev": "asked", "id": m.get("id")})
                self.list_threads()
            elif a:
                a["hook"].send({"answer": m.get("answer")})
                self.tell(self.apps(), {"ev": "asked", "id": m.get("id")})

    def send_text(self, c, thread, text):
        """Typed in off the main loop (type_message waits for the paste); one message, logged."""
        def run():
            ok = lib.type_message(thread, text)
            try:
                os.makedirs(os.path.dirname(SENDS), exist_ok=True)
                with open(SENDS, "a") as f:
                    f.write(f"{time.strftime('%F %T')} {thread} {len(text)} chars {'sent' if ok else 'not sent (a dialog is open)'}\n")
            except OSError:
                pass
            GLib.idle_add(lambda: c.send({"ev": "sent", "thread": thread, "ok": ok}) and False)
        threading.Thread(target=run, daemon=True).start()

    def ask(self, hook, m):
        apps = self.apps()
        if not apps:   # nobody to ask: the agent's own dialog
            hook.send({"answer": None})
            return
        aid = self.next_id
        self.next_id += 1
        ev = {"ev": "ask", "id": aid, "thread": m.get("thread", ""), "kind": m.get("kind", "permission"),
              "tool": m.get("tool", ""), "input": m.get("input") or {}}
        self.asks[aid] = {"hook": hook, "ev": ev}
        hook.role = "hook"
        self.tell(apps, ev)

    def unwatch(self, c, thread):
        c.watched.discard(thread)
        fl = self.follows.get(thread)
        if fl:
            fl.watchers.discard(c)
            if not fl.watchers:
                fl.stop()
                del self.follows[thread]

    def gone(self, c):
        self.conns.discard(c)
        for t in list(c.watched):
            self.unwatch(c, t)
        for aid, a in list(self.asks.items()):   # a hook that gave up (its agent answered, it timed out)
            if a.get("hook") is c:
                del self.asks[aid]
                self.tell(self.apps(), {"ev": "asked", "id": aid})
        if c.role == "app" and not self.apps():   # the last window closed: the agents' own dialogs again
            for aid, a in list(self.asks.items()):
                if "hook" in a:   # (Codex's wait for a window: it has no dialog of its own here)
                    a["hook"].send({"answer": None})
                    del self.asks[aid]


def main():
    d, loop = Daemon(), GLib.MainLoop()
    def end():   # stopped (systemd, Ctrl+C): Codex's servers go with it, mid-turn work is in their own files
        for server in d.codex.values():
            server.stop()
        loop.quit()
        return False
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, end)
    loop.run()


if __name__ == "__main__":
    main()
