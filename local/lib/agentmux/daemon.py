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
            {"op": "aside_close", "thread"}      its side questions forgotten ("send" with "/btw …" asks one: aside.py)
            {"op": "end", "thread", "process"}   one command an app thread (Codex) left running
            {"op": "edit", "thread", "id", "text"}   Claude Code goes back to before that message of yours and gets this
            {"op": "new", "harness", "project", "text", "account"?, "plan"?, "mode"?, "model"?}   a thread, its first message yours (plan: Codex plans first; mode: Claude Code's, agy's)
            {"op": "saying", "thread"}   -> {"ev": "saying", "thread", "text", "step", "status"} when it changed: what Claude Code says and is at that its log hasn't yet (saying.py)
            {"op": "start_models", "harness", "account", "project"?, "ask"?}   what a new thread can start on -> {"ev": "start_models", "harness", "account", "models": [[id, name, [levels], its usual level]], "usual": id, "unread"?} (starts.py; ask: opencode's server is started for it)
            {"op": "plans", "thread"}           every plan of that conversation
            {"op": "plan_answer", "thread", "id"?, "allow", "mode"?, "text"?, "plan"?}   a plan's review: go (plan: as you changed it), or what to change
            {"op": "plan_mode", "thread", "on"?}   a Codex thread's plan mode on or off (without "on": which it is; the others' modes: effort.set_mode, called by the window)
            {"op": "close", "thread"}           an app thread (Codex) leaves the list; its conversation stays Codex's
            {"op": "answer", "id", "answer"}    answer: {"allow": bool, "message"?, "answers"?} or null (in the terminal)
            {"op": "back_soon"}                the window starts again in a moment: what's asked waits for it
  hook   -> {"op": "ask", "thread", "kind": "permission" | "question" | "plan", "tool", "input", "suggestions"?}
            <- {"answer": ...} once a window answers (null: show the agent's own dialog)
  daemon -> {"ev": "threads", "threads": [{name, project, harness, kind, title, state, account, created, group
             (0 pinned, 1, 2 settled, 3 snoozed, 4 shelved), note, parent, worktree,
             began (when the turn it's in started, 0: in none), took (seconds its last one took, 0: not known),
             pid (its pane's: its cgroup says what it uses), shares: [[another thread's number, [files both changed within the hour]]] (across.py)}],
             "projects": [paths]}   on hello and whenever a thread opens, closes, changes state or name
            {"ev": "reset", "thread", "items" (the newest SHOWN), "first" (the first one's id), "context", "model",
             "waits" (what you sent that Claude Code hasn't read yet; also in "items"),
             "running" (the commands and agents left running in the background; also in "items")}
            {"ev": "running", "thread", "running"}   {"ev": "ended", "thread", "process", "why"} (why: null, or what stopped it)
            {"ev": "earlier", "thread", "items", "first"}   {"ev": "items", "thread", "ops"}   (it and "reset" with "tally": tally.py)
            {"ev": "asides", "thread", "asides": [{"id", "q", "a", "state": "asking" | "done" | "error", "why"}]}   after "reset" if there are any
            {"ev": "ask", "id", "thread", "kind", "tool", "input"}   {"ev": "asked", "id"} (answered or gone)
            {"ev": "plans", "thread", "plans": [{"id", "text", "state": "waiting" | "approved" | "changes", "ts"}]}
            {"ev": "plan_mode", "thread", "on", "why"}   {"ev": "sent", "thread", "ok"}   {"ev": "edited", "thread", "id", "why"} (why: null, or what stopped it)"""
import json, os, re, signal, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

import across
import aside
import chat
import codexapp
import effort
import starts
import hint
import lib
import plans
import saying
import tally

SOCK = f"{lib.RUN}/app.sock"
# every thread, one subscription: tmux re-checks it once a second and says so only when it changed (as the
# sidebars do; nothing polls). The fields are lib.FIELDS', but for the activity ("0"): it changed every second an agent wrote.
ASKED = [lib.FORMAT.replace("#{session_activity}", "0"), "#{pane_pid}"]   # (and the pid, which never changes)
SUB = lib.each_session(ASKED)
SENDS = f"{lib.CACHE}/sends.log"   # every message sent: when, to which thread, how long (never its text)
SHOWN = 100   # items a window gets on opening a thread (a long thread has thousands); more on "earlier"
BEHIND = 64 << 20   # bytes waiting for a window that doesn't read
HELD = 8   # s a plan's question outlives the last window: one that starts again (a new look, new code) is back by then
LONG = 4 << 20   # a transcript this long (bytes) is read beside the main loop: 200 MB take a second


class Conn:
    """One client: a window or a hook."""

    def __init__(self, daemon, conn):
        self.d, self.conn, self.role = daemon, conn, ""
        self.out = conn.get_output_stream()
        self.inp = Gio.DataInputStream.new(conn.get_input_stream())
        self.watched, self.closed = set(), False
        self.waiting, self.writing, self.sending = [], False, None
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
            try:
                self.d.handle(self, msg)
            except Exception:   # let through, the next line was never asked for: all this window sent after it was lost, until it froze
                lib.log_error("agentmuxd", msg.get("op"))
                if msg.get("op") == "new":   # (your words are given back: the window waited for a thread that never came)
                    self.send({"ev": "created", "error": "agentmux had an error (errors.log says which)"})
        if not self.closed:
            self.next_line()

    def send(self, obj):
        if self.closed:
            return
        self.waiting.append((json.dumps(obj) + "\n").encode())
        if sum(map(len, self.waiting)) > BEHIND:   # it stopped reading long ago (hung): let go of
            return self.close()
        self.write()

    def write(self):
        """What waits for it, a piece at a time as it reads: a window that's busy or stuck never holds up the others."""
        if self.writing or self.closed or not self.waiting:
            return
        # kept until it's all written: GLib sends from this very memory, and Python would give it to something else meanwhile
        # (a busy window got pieces of other things, and stopped listening at the first it couldn't take)
        self.writing, self.sending = True, b"".join(self.waiting)
        self.waiting = []
        def wrote(out, res):
            self.writing, self.sending = False, None
            try:
                out.write_all_finish(res)
            except GLib.Error:
                return self.close()
            self.write()
        self.out.write_all_async(self.sending, GLib.PRIORITY_DEFAULT, None, wrote)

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
        self.watchers, self.due, self.loading, self.counts = set(), 0, False, tally.Tally()
        self.says, self.step, self.status, self.screen = "", "", {}, saying.Screen()   # what Claude Code says and does that its log hasn't yet (saying.py)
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
                else lib.conversation_file(harness, lib.rec_dir(rec), rec["id"])
            if path == self.path and self.reader:
                return False
            reader = chat.AgyReader() if harness == "agy" else chat.Reader()
        if self.mon:
            self.mon.cancel()
        self.path, self.pos, self.reader, self.mon = path, 0, reader, None
        self.loading = False
        if path:
            if reader and not isinstance(reader, chat.OpencodeReader) and os.path.exists(path) \
                    and os.path.getsize(path) > LONG:
                self.loading = True
                threading.Thread(target=self.read_long, args=(path, reader), daemon=True).start()
                return True
            self.read()
            if reader:
                reader.branched = False   # (a window gets it whole)
            self.follow(path)
        return True

    def read_long(self, path, reader):
        """A long transcript's lines so far, in a thread of its own: questions and the other threads don't wait for it."""
        pos = 0
        try:
            with open(path, "rb") as f:
                for raw in f:
                    if not raw.endswith(b"\n"):   # still being written
                        break
                    reader.feed(raw)
                    pos += len(raw)
        except OSError:
            pass
        GLib.idle_add(self.loaded, reader, pos)

    def loaded(self, reader, pos):
        if reader is not self.reader or not self.loading:   # another file since, or nobody watches any more
            return False
        self.pos, self.loading = pos, False
        if not self.watchers:   # (left meanwhile, or read ahead: Daemon.kept)
            return False
        self.follow(self.path)
        self.read()   # what was written meanwhile
        reader.branched = False
        self.d.tell(self.watchers, self.snapshot())
        return False

    def follow(self, path):
        if path:
            folder = Gio.File.new_for_path(os.path.dirname(path))   # the folder: the file may not be there yet
            self.mon = folder.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", self.changed)

    def changed(self, _m, f, _o, event):
        if f.get_path() == self.path and event in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.CREATED):
            if isinstance(self.reader, chat.OpencodeReader):   # written many times a second: read once it settles
                if not self.due:
                    self.due = GLib.timeout_add(200, self.settled)
                return
            waited = list(self.waits())
            ops = self.read()
            self.logged(ops)
            self.tell_side(ops)
            if getattr(self.reader, "branched", False):   # gone back to an earlier message: the chat anew
                self.reader.branched = False
                self.d.tell(self.watchers, self.snapshot())
            elif ops or self.waits() != waited:
                self.d.tell(self.watchers, {"ev": "items", "thread": self.thread, "ops": ops, "waits": self.waits(),
                                            "running": self.running(), "context": self.reader.context, "model": self.reader.model, "effort": self.reader.effort,
                                            "tally": self.tally(), "saying": self.says})

    def look(self):
        """Its screen read for that, as the window asks: told when it changed."""
        if not isinstance(self.reader, chat.Reader) or self.loading:
            return
        seen = saying.screen(self.thread)
        self.screen.feed(seen, sum(i["kind"] == "user" for i in self.reader.items))
        now = self.screen.said(self.texts()), self.screen.step(), saying.status(seen)
        if now != (self.says, self.step, self.status):
            self.says, self.step, self.status = now
            self.d.tell(self.watchers, {"ev": "saying", "thread": self.thread, "text": self.says, "step": self.step, "status": self.status})

    def texts(self):
        """What the log has it saying since your last message."""
        out = []
        for i in reversed(self.reader.items):
            if i["kind"] == "user":
                break
            if i["kind"] == "text":
                out.append(i["text"])
        return out[::-1]

    def logged(self, ops):
        """The log goes on: it has the words now, or they were cut short."""
        if any(op == "add" and i["kind"] == "divider" for op, i in ops):   # (compacted, or it gave up: over before its screen is read again)
            self.status = {}
        if self.says and any(op == "add" and i["kind"] in ("user", "divider") for op, i in ops):
            self.says = ""
        elif self.says and any(i["kind"] == "text" for _op, i in ops):
            self.says = self.screen.said(self.texts())

    def waits(self):
        return getattr(self.reader, "waits", [])

    def tally(self):
        return self.counts.of(self.reader.items, self.reader.web, getattr(self.reader, "offered", None)) if self.reader else {}

    def running(self):
        """What goes on in the background, however long ago it was started (a window has only the newest items)."""
        return self.reader.left() if isinstance(self.reader, chat.Reader) else []

    def settled(self):
        self.due = 0
        ops = self.read()
        if ops:
            self.d.tell(self.watchers, {"ev": "items", "thread": self.thread, "ops": ops, "tally": self.tally(),
                                        "context": self.reader.context, "model": self.reader.model, "effort": self.reader.effort})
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

    def tell_side(self, ops):
        """An agent of its own started, or came back: the list under it shows that."""
        if any(i.get("name") in ("Agent", "Task") for _o, i in ops):
            self.d.list_soon()

    def snapshot(self):
        items = self.reader.items if self.reader else []
        first = max(0, len(items) - SHOWN)
        return {"ev": "reset", "thread": self.thread, "items": [chat.slim(i) for i in items[first:]], "first": first, "waits": self.waits(),
                "running": self.running(), "context": self.reader.context if self.reader else 0, "model": self.reader.model if self.reader else "",
                "effort": self.reader.effort if self.reader else "", "tally": self.tally(), "saying": self.says, "step": self.step, "status": self.status}

    def stop(self):
        self.loading = False
        self.rest()

    def rest(self):
        """Nobody watches: what was read is kept (Daemon.kept), and nothing is read till someone does."""
        self.says, self.step = "", ""   # (its screen's lines stay: you may be back before that answer ends)
        if self.mon:
            self.mon.cancel()
            self.mon = None
        if self.due:
            GLib.source_remove(self.due)
            self.due = 0

    def resume(self):
        """Watched again: only what was written meanwhile is read."""
        if self.loading or self.open() or not self.path:   # (open: its session is another one since)
            return
        try:
            more = os.path.getsize(self.path) - self.pos
        except OSError:
            more = 0
        if not 0 <= more <= LONG and not isinstance(self.reader, chat.OpencodeReader):   # (written anew, or a lot)
            self.path = None
            self.open()
            return
        self.follow(self.path)
        self.read()
        self.reader.branched = False


class SideFollow(Follow):
    """An agent that Claude Code started by itself in a thread ("thread@agent id"): its own conversation."""

    def open(self):
        name, _, aid = self.thread.partition("@")
        path = lib.side_agent_file(lib.load_state().get("sessions", {}).get(name) or {}, aid)
        if path == self.path and self.reader:
            return False
        if self.mon:
            self.mon.cancel()
        self.path, self.pos, self.reader, self.mon = path, 0, chat.Reader(side=True), None
        if path:
            self.read()
            self.follow(path)
        return True

    def tell_side(self, ops):
        self.d.list_soon()


class Threads:
    """The agents server's threads, from a control-mode client's subscription; on_change(list) on a change."""

    def __init__(self, on_change):
        self.on_change, self.ctl, self.buf, self.value, self.rows = on_change, None, "", None, []
        self.connect()

    def connect(self):
        lib.agents("new-session", "-d", "-s", lib.WATCH)   # an invisible session to sit on
        lib.share_server()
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
                    try:
                        self.parse(lib.whole_list(value, ASKED))
                    except Exception:   # (let through, it would end this watch: the list stood still from then on)
                        lib.log_error("agentmuxd", "the list")
        return True

    def parse(self, recs):
        rows = []
        for rec in recs:
            parts = rec.split(lib.FS)
            if len(parts) != len(lib.FIELDS) + 1 or parts[0].startswith("_"):
                continue
            t = dict(zip([*lib.FIELDS, "pid"], parts))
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
        self.due_left, self.counts = 0, tally.Tally()
        if th is None or not th.items:
            self.server.read(rec["sid"])

    def items(self):
        th = self.server.threads.get(self.rec["sid"])
        return th.items if th else []

    def tally(self):
        th = self.server.threads.get(self.rec["sid"])
        return self.counts.of(th.items, th.web) if th else {}

    def snapshot(self):
        items = self.items()
        first = max(0, len(items) - SHOWN)
        th = self.server.threads.get(self.rec["sid"])
        return {"ev": "reset", "thread": self.thread, "items": [chat.slim(i) for i in items[first:]], "first": first,
                "running": self.running(), "context": th.context if th else 0, "model": th.model if th else "",
                "window": th.window if th else 0, "effort": th.effort if th else "", "tally": self.tally()}

    def running(self):
        th = self.server.threads.get(self.rec["sid"])
        return [{**chat.slim(i), "printed": i["printed"]} for i in th.running()] if th else []

    def tell_left(self):
        """What runs in the background, or what it printed, is another: told once a second at most."""
        def now():
            self.due_left = 0
            self.d.tell(self.watchers, {"ev": "running", "thread": self.thread, "running": self.running()})
            return False
        self.due_left = self.due_left or GLib.timeout_add(1000, now)

    def open(self):
        return False

    def stop(self):
        if self.due_left:
            GLib.source_remove(self.due_left)
            self.due_left = 0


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
            took = getattr(self.server.threads.get(self.rec["sid"]), "took", 0)   # s: a long one is read less often
            self.due = GLib.timeout_add(int(min(10, max(.4, 8 * took)) * 1000), self.settled)

    def settled(self):
        self.due = 0
        self.server.read(self.rec["sid"], again=True)
        return False

    def stop(self):
        super().stop()
        if self.mon:
            self.mon.cancel()
        if self.due:
            GLib.source_remove(self.due)
            self.due = 0


class Daemon:
    def __init__(self):
        self.conns, self.follows, self.asks, self.next_id = set(), {}, {}, 1
        # threads no window shows, as far as they were read (0.5 MB each): opened again, a long one took 0.3 to 0.6 s to read
        self.kept, self.ahead = {}, 0
        self.codex = {}   # account -> codexapp.Server, started when a thread needs it
        self.asides = {}   # thread -> its side questions: {"list": [...], "side": Codex's fork, "run": opencode's process}
        self.menus = {}   # (agy or opencode, account) -> its models, once known
        self.model_names = {}   # Codex: a model's id -> the name its /model lists
        self.turns = {}   # thread -> {"began", "took", "ended"} (timed)
        self.began_at = {}   # a thread started from here -> (the level you chose for it, when): said until its log names one
        self.variants = {}   # opencode: model -> its effort levels, once read from its list
        self.listing = 0      # list_soon's timer
        self.listed = None   # not known until tmux has answered: an empty list would close the thread a window shows
        os.makedirs(lib.RUN, mode=0o700, exist_ok=True)
        lib.tidy()
        GLib.timeout_add_seconds(6 * 3600, lambda: lib.tidy() or True)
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
        self.waking = set()   # asleep threads being started
        try:
            with open(lib.TITLES) as f:
                self.titles = json.load(f)
        except (OSError, ValueError):
            self.titles = {}
        self.edited = {}   # thread -> {"sid", "pos", "files": {path: when}}: what it changed lately (across.py)
        self.at_work, self.reading = set(), set()   # threads working when the list last came; those whose files are being read
        self.seen_states = {}   # thread -> its state when the list last came (screens)
        self.threads = Threads(lambda rows: (self.screens(rows), self.list_threads()))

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
            self.codex[account].note = self.note
        return self.codex[account]

    def note(self, sid, text):
        """Beside a message of yours to a Codex thread of the app's that names another thread: how to read that one (hint.py, which
        does it for the threads in a terminal)."""
        name = next((n for n, r in self.app_threads().items() if r.get("sid") == sid), None)
        numbers = hint.named(text) if name else []
        return hint.may_read(lib.BIN if lib.NS else "agentmux", name, numbers, "codex") if numbers else ""

    def codex_event(self, account, kind, data):
        if kind == "gone":
            self.codex.pop(account, None)
            for t, a in self.asides.items():   # (its side chats with it)
                if a.get("account") == account:
                    a["side"] = None
                    self.aside_told(t, a, a["list"][-1], state="error", why="Codex stopped before it answered")
        elif kind == "ops":
            tid, ops = data
            name = self.by_sid(tid)
            fl = self.follows.get(name)
            if fl and ops:
                th = fl.server.threads.get(tid)
                self.tell(fl.watchers, {"ev": "items", "thread": name, "ops": [[o, chat.slim(i)] for o, i in ops],
                                        "running": fl.running(), "context": th.context if th else 0, "model": th.model if th else "",
                                        "window": th.window if th else 0, "effort": th.effort if th else "", "tally": fl.tally()})
        elif kind == "left":
            fl = self.follows.get(self.by_sid(data))
            if fl:
                fl.tell_left()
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
            th = self.codex[account].threads.get(tid) if account in self.codex else None
            plan = th.waiting_plan() if th and state == "done" else None
            if name and state in ("done", "error"):
                if not self.shown(name):
                    lib.mark_finished([name], True)   # "done" in the list until you look at it
                if plan:
                    self.tell_user(name, "needs", f"Its plan is ready to review: {plans.title(plan['text'])}")
                else:
                    self.tell_user(name, state)
            self.list_threads()
        elif kind == "asked":
            for aid in [i for i, a in self.asks.items() if "codex" in a and a["codex"][0] is self.codex.get(account) and a["codex"][1] == data]:
                del self.asks[aid]
                self.tell(self.apps(), {"ev": "asked", "id": aid})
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
        model = m.get("model") if re.fullmatch(r"\w[\w.:/\[\]-]*", str(m.get("model") or "")) else ""
        level = m.get("level") if re.fullmatch(r"\w[\w-]*", str(m.get("level") or "")) else ""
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
            server.start(cwd, text, started, bool(m.get("plan")), lambda tid: self.ask_trust(server, tid, cwd, text, bool(m.get("plan")), model, level), model, level)
            return
        on, at = starts.chosen(harness, model, level)
        import tempfile
        fd, path = tempfile.mkstemp(prefix="prompt-", suffix=".txt", dir=lib.RUN)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        opts = (["--account", account] if account and account != "main" else []) + (["--worktree"] if m.get("worktree") else []) + \
            (["--mode", m["mode"]] if m.get("mode") in effort.STARTS.get(harness, ("", []))[1] else []) + (["--model", on] if on else []) + (["--effort", at] if at else [])
        run = subprocess.Popen(["sh", "-c", '"$0" project "$1" && shift && exec "$0" new-thread "$@"',
                                lib.BIN, project, harness, "--prompt-file", path, *opts], start_new_session=True, stdin=subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, errors="replace")
        def watch():   # it didn't start: the window says why and gives your words back, instead of an empty page
            name = run.stdout.readline().strip()
            if name:
                GLib.idle_add(lambda: (self.began_at.update({name: (level, time.time())}), c.send({"ev": "created", "thread": name})) and False)
            said = run.communicate()[1].strip().splitlines()
            if run.returncode and os.path.exists(path):   # (the agent takes the file as it starts)
                self.log_send(f"new {harness} thread in {lib.project_name(project)} FAILED: {(said or ['?'])[-1]}", text)
                GLib.idle_add(lambda: c.send({"ev": "created", "error": (said or ["agentmux couldn't start it"])[-1]}) and False)
        threading.Thread(target=watch, daemon=True).start()

    def ask_trust(self, server, tid, cwd, text, plan, model="", level=""):
        """Codex only reads in a folder you haven't told it to trust, and in the app nothing said so: its terminal's question, here."""
        name, aid = self.by_sid(tid), self.next_id
        self.next_id += 1
        root = lib.run(["git", "-C", cwd, "rev-parse", "--path-format=absolute", "--git-common-dir"])
        root = os.path.dirname(root[1].strip()) if root[0] == 0 and root[1].strip().endswith("/.git") else cwd
        yes, q = "Trust it", "Trust this folder?"
        ev = {"ev": "ask", "id": aid, "thread": name or "", "terminal": False, "must": True, "kind": "question", "tool": "AskUserQuestion", "input": {"questions": [
            {"question": q, "header": "Folder access", "options": [
                {"label": yes, "description": f"Codex can edit files and run commands in {root.replace(lib.HOME, '~', 1)}. It remembers this"},
                {"label": "Only read", "description": "Your message is sent, and it changes nothing"}]}]}}
        def go(answer):
            if ((answer or {}).get("answers") or {}).get(q) != yes:
                return server.send(tid, text)
            server.trust(root, lambda no: again(no))
        def again(no):
            if no:
                self.codex_event(server.account, "ops", (tid, server.thread(tid).add({"kind": "divider", "text": f"Not trusted: {no}", "error": True})))
                return server.send(tid, text)
            server.start(cwd, text, begun, plan, None, model, level)   # (what it may do is settled as a conversation starts: a new one takes its place)
        def begun(new, err):
            if not new:
                return server.send(tid, text)
            lib.edit_state(lambda s: name in s.get("app_threads", {}) and s["app_threads"][name].update(sid=new))
            fl = self.follows.get(name)
            if isinstance(fl, AppFollow):
                fl.rec = {**fl.rec, "sid": new}
                self.tell(fl.watchers, fl.snapshot())
            self.list_threads()
        self.codex_event(server.account, "ops", (tid, server.thread(tid).add({"kind": "user", "text": text, "images": 0})))
        self.asks[aid] = {"do": go, "ev": ev}
        self.tell(self.apps(), ev)
        self.tell_user(ev["thread"], "needs", "Asks whether to trust the folder")
        self.list_threads()

    def free_name(self, project):
        """<project>·<n>, not used by a tmux thread or another app thread."""
        base = lib.project_name(project)
        used = {t["name"] for t in self.threads.rows} | set(self.app_threads())
        n = 1
        while f"{base}{lib.SEP}{n}" in used:
            n += 1
        return f"{base}{lib.SEP}{n}"

    def to_agent(self, c, name, text):
        """Your words to an agent Claude Code started by itself, or (None) a stop, through its own /tasks."""
        of, _, aid = name.partition("@")
        t = next((t for t in (self.listed or {}).get("threads", []) if t["name"] == of), {})
        a = next((a for a in t.get("agents", []) if a["id"] == aid), None)
        if not a or text == "":
            return
        def run():
            try:
                why = lib.message_agent(of, a["title"], text)
            except Exception as e:   # (whatever it is, the window is told: your words are given back)
                why = f"It didn't reach the agent ({e})"
            if text:
                self.log_send(name, text)
            def done():
                c.send({"ev": "sent", "thread": name, "ok": not why, "why": why, "text": text})
                self.list_soon()
                return False
            GLib.idle_add(done)
        threading.Thread(target=run, daemon=True).start()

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
        cli.send_notification(name, kind, rec["project"], rec["harness"], title, note)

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

    def wake(self, name):
        """Its agent started, once (the list comes again before it says so)."""
        if name not in self.waking:
            self.waking.add(name)
            def run():
                try:
                    lib.wake(name)
                finally:
                    GLib.idle_add(lambda: self.waking.discard(name))
            threading.Thread(target=run, daemon=True).start()

    def restore(self):
        """A window opened after a restart: every open project's threads back, asleep (the tmux agentmux does it as
        it opens, but with only the app nobody did, and a project stayed empty until you wrote in it)."""
        if lib.option("resume-on-open") and not lib.restored():
            subprocess.Popen([lib.BIN, "restore", "--threads"], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def screens(self, rows):
        """What only an agent's screen says, no hook: opencode's turns (it has none), a dialog as an agent starts, one
        that quit. The tmux agentmux's sidebar does this while it runs (sidebar.py); with only the app open, this does."""
        now = {t["name"]: lib.state_of(t) for t in rows if lib.runs_agent(t)}
        was, self.seen_states = self.seen_states, now
        moved = [(t, was[t["name"]], now[t["name"]]) for t in rows if t["name"] in now and was.get(t["name"], now[t["name"]]) != now[t["name"]]]
        if not moved or "sidebar.py agents" in lib.app("list-panes", "-a", "-F", "#{pane_start_command}")[1]:
            return
        run = lambda *a: subprocess.Popen([lib.BIN, *a], start_new_session=True, stdin=subprocess.DEVNULL,
                                          stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for t, before, st in moved:
            n = t["name"]
            for state, key in (("needs", "asked"), ("shell", "exited")):
                if st == state:
                    run("notify-screen", n, "needs" if state == "needs" else "exited")
                elif before == state:
                    lib.mark_finished([n], False, key=key)
            if before in ("needs", "error") and st not in ("needs", "error"):
                run("clear-notices", n)
            if t["harness"] in lib.HOOK_DONE:
                continue
            if st == "working" and before != "needs":   # a turn starts
                for key in ("finished", "told_done", "errored"):
                    lib.mark_finished([n], False, key=key)
                run("checkpoint", n)
            elif st == "idle" and before == "working":   # and ends
                if not self.shown(n):
                    lib.mark_finished([n], True)
                run("notify-screen", n, "done")
                state = lib.read_state()
                if lib.queued(n, state):
                    run("queue", "send", n)
                if (state.get("subthreads", {}).get(n) or {}).get("report"):
                    run("report", n)

    def list_soon(self):
        """The list again in a second: Claude Code's own files on its agents are written a little later."""
        if not self.listing:
            def now():
                self.listing = 0
                self.list_threads()
                return False
            self.listing = GLib.timeout_add(1000, now)

    def files_of(self, out):
        """A turn ended: which files it changed, read by a process of its own (then the list says which threads are on the same
        file). The project's others too, the first time; nothing for a project with one thread awake."""
        work = {t["name"] for t in out if t["state"] == "working"}
        ended, self.at_work = self.at_work - work, work
        awake = {t["name"]: t for t in out if t["kind"] == "agent" and t["sid"] and t["state"] != "asleep"}
        for gone in self.edited.keys() - {t["name"] for t in out}:
            del self.edited[gone]
        for project in {awake[n]["project"] for n in ended if n in awake}:
            here = [n for n, t in awake.items() if t["project"] == project]
            for n in here if len(here) > 1 else ():
                if n not in self.reading and (n in ended or n not in self.edited):
                    self.read_files(n)

    def read_files(self, name):
        had = self.edited.get(name) or {}
        try:
            p = Gio.Subprocess.new(["nice", lib.BIN, "edited", name, *([had["sid"], str(had["pos"])] if had else [])],
                                   Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE)
        except GLib.Error:
            return
        self.reading.add(name)

        def done(p, res):
            self.reading.discard(name)
            try:
                new = json.loads(p.communicate_utf8_finish(res)[1] or "")
            except (GLib.Error, ValueError):
                return
            old = time.time() - across.LATELY
            new["files"] = {**{f: at for f, at in had.get("files", {}).items() if at > old}, **new["files"]}
            self.edited[name] = new
            self.list_soon()
        p.communicate_utf8_async(None, None, done)

    def timed(self, name, state, said=0):
        """{"began", "took"} of a thread's turn. said: when its hooks say that it started (they know it from before this ran)."""
        now = time.time()
        t = self.turns.setdefault(name, {"began": 0, "took": 0, "ended": 0 if state == "working" else now})
        if state == "working" or state == "needs" and t["began"]:   # (asking you something is a part of it)
            t["began"] = t["began"] or (said if said > t["ended"] else int(now))   # (an older one: its last turn's, the new one isn't said yet)
        elif t["began"]:
            t.update(took=max(1, int(now - t["began"])), began=0, ended=now)
        return {"began": t["began"], "took": t["took"]}

    def list_threads(self):
        """What the windows list: each thread with its state and name (yours, else its agent's title)."""
        if self.threads.value is None:
            return
        st = lib.read_state()
        self.titles = lib.keep_titles(self.threads.rows, st.get("sessions", {}), self.titles)
        finished = set(st.get("finished", []))
        out = []
        for t in lib.ordered(self.threads.rows, st):
            if t["kind"] == "agent" and not lib.runs_agent(t):   # only the shell of a kitty beside VS Code: no thread until an agent runs in it
                continue
            state = lib.state_of(t)
            if state == "asleep" and self.shown(t["name"]):   # a window has it open
                self.wake(t["name"])
            if state in lib.RESTS and t["name"] in finished:
                state = "done"
            rec = st.get("sessions", {}).get(t["name"]) or {}
            grp = lib.group(t, st)   # 0 pinned, 1 the rest, 2 settled, 3 snoozed, 4 shelved
            out.append({"name": t["name"], "project": t["project"], "harness": t["harness"], "kind": t["kind"],
                        "title": lib.thread_title(t, st), "state": state, "account": t["account"] or "main",
                        "created": t["created"], "sid": rec.get("id", ""), "group": grp,
                        "note": st.get("notes", {}).get(t["name"], ""), "parent": lib.parent_of(t["name"], st),
                        "worktree": bool(rec.get("worktree")), "queue": lib.queued(t["name"], st), "pid": t["pid"]})
            if t["harness"] == "claude" and not out[-1]["parent"]:   # (one level: not those of a subthread)
                hidden = st.get("hidden_agents", {}).get(t["name"], ())
                out[-1]["agents"] = [{**a, "said": st.get("names", {}).get(f"{t['name']}@{a['id']}") or a["title"]}
                                     for a in lib.side_agents({"project": t["project"], **rec}, t["created"], hidden)]
                out[-1]["hidden"] = len(hidden)
        asked = {a["ev"]["thread"] for a in self.asks.values() if "codex" in a or "do" in a}
        for name, rec in self.app_threads(st).items():   # the app's own (Codex): their state from the server
            server = self.codex.get(rec.get("account") or "main")
            th = server.threads.get(rec.get("sid")) if server else None
            state = "needs" if name in asked else th.state if th else "idle"
            out.append({"name": name, "project": rec["project"], "harness": rec["harness"], "kind": "agent",
                        "title": st.get("names", {}).get(name) or rec.get("title", ""), "state": state,
                        "account": rec.get("account") or "main", "created": rec.get("created", 0), "sid": rec.get("sid", ""),
                        "group": lib.group({"name": name}, st), "note": st.get("notes", {}).get(name, ""), "parent": "",
                        "worktree": bool(rec.get("worktree")), "app": True, "queue": lib.queued(name, st),
                        "plan": bool(th and th.state != "working" and th.waiting_plan())})
        said = {t["name"]: int(t["turn_at"]) for t in self.threads.rows if t.get("turn_at", "").isdigit()}
        for t in out:
            t.update(self.timed(t["name"], t["state"], said.get(t["name"], 0)))
        for gone in self.turns.keys() - {t["name"] for t in out}:
            del self.turns[gone]
        self.files_of(out)
        same = across.shares({n: e["files"] for n, e in self.edited.items()}, {t["name"]: t["project"] for t in out})
        for t in out:
            t["shares"] = same.get(t["name"], [])
        projects = lib.projects(self.threads.rows)
        projects += [r["project"] for r in self.app_threads(st).values() if r["project"] not in projects]
        listed = {"ev": "threads", "holds": True, "threads": out, "projects": projects, "marks": st.get("project_marks") or {}}
        if listed != self.listed:
            self.listed = listed
            for name in self.kept.keys() - {t["name"] for t in out}:
                self.kept.pop(name).stop()
            self.start_ahead()
            self.tell(self.apps(), listed)

    def apps(self):
        return [c for c in self.conns if c.role == "app" and not c.closed]

    def tell(self, conns, obj):
        for c in list(conns):
            c.send(obj)

    def state_changed(self, _m, f, _o, event):
        # written by os.replace (lib._write_state): seen as the file created
        if f.get_path() == lib.STATE and event in (Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.CHANGES_DONE_HINT):
            for t, fl in list(self.follows.items()):
                ses = lib.load_state().get("sessions", {}).get(t) or {}
                if type(fl) is Follow and ses.get("harness") == "codex" and ses.get("id"):
                    fl.stop()   # Codex in a terminal has its conversation now: read through the app-server
                    new = self.follows[t] = CodexFollow(self, t, {"sid": ses["id"], "account": ses.get("account") or "main",
                                                                  "project": ses.get("project", "")})
                    new.watchers = fl.watchers
                    continue
                if fl.open() and not getattr(fl, "loading", False):
                    self.tell(fl.watchers, fl.snapshot())
            self.list_threads()   # a name, a finish mark

    def handle(self, c, m):
        op = m.get("op")
        if op == "back_soon":   # it starts again: what's asked waits for it (HELD)
            c.back = True
        elif op == "hello":
            c.role = m.get("role", "")
            if c.role == "app":   # the threads, and questions already waiting
                self.restore()
                if self.listed:
                    c.send(self.listed)
                self.start_ahead()
                for a in self.asks.values():
                    c.send(a["ev"])
        elif op == "watch" and m.get("thread"):
            t = m["thread"]
            rec = self.app_threads().get(t)
            ses = lib.load_state().get("sessions", {}).get(t) or {}
            if t not in self.follows:
                if "@" in t:
                    self.follows[t] = SideFollow(self, t)
                elif rec:
                    self.follows[t] = AppFollow(self, t, rec)
                elif ses.get("harness") == "codex" and ses.get("id"):
                    self.follows[t] = CodexFollow(self, t, {"sid": ses["id"], "account": ses.get("account") or "main",
                                                            "project": ses.get("project", "")})
                elif t in self.kept:
                    fl = self.follows[t] = self.kept.pop(t)
                    fl.resume()
                else:
                    self.follows[t] = Follow(self, t)
            fl = self.follows[t]
            if c.role == "app" and "@" not in t:   # shown in a window: looked at (as when a sidebar shows it)
                self.seen(t)
            fl.watchers.add(c)
            c.watched.add(t)
            if c.role == "app" and any(r["name"] == t and lib.state_of(r) == "asleep" for r in self.threads.rows):
                self.wake(t)
            if not getattr(fl, "loading", False):   # (it's sent once it has been read)
                c.send(fl.snapshot())
            if t in self.asides:
                c.send({"ev": "asides", "thread": t, "asides": self.asides[t]["list"]})
        elif op == "earlier" and m.get("thread") in self.follows:
            fl = self.follows[m["thread"]]
            items = fl.items() if isinstance(fl, AppFollow) else fl.reader.items if fl.reader and not fl.loading else []
            before = max(0, min(int(m.get("before") or 0), len(items)))
            first = max(0, before - int(m.get("count") or SHOWN))
            c.send({"ev": "earlier", "thread": m["thread"], "items": [chat.slim(i) for i in items[first:before]],
                    "first": first})
        elif op == "unwatch":
            self.unwatch(c, m.get("thread"))
        elif op in ("send", "stop") and "@" in (m.get("thread") or ""):
            self.to_agent(c, m["thread"], (m.get("text") or "").strip() if op == "send" else None)
        elif op == "send" and m.get("thread") and aside.question(m.get("text")) is not None:
            self.ask_aside(c, m["thread"], aside.question(m["text"]))
        elif op == "aside_close" and m.get("thread"):
            self.close_asides(m["thread"])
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
        elif op == "edit" and m.get("thread") and (m.get("text") or "").strip():
            self.edit(c, m)
        elif op == "stop" and m.get("thread"):
            rec = self.app_threads().get(m["thread"])
            if rec:
                self.codex_server(rec.get("account") or "main").interrupt(rec["sid"])
            else:
                threading.Thread(target=lib.stop_agent, args=(m["thread"],), daemon=True).start()
        elif op == "end" and m.get("thread") in self.app_threads() and m.get("process"):
            rec, process = self.app_threads()[m["thread"]], str(m["process"])
            self.codex_server(rec.get("account") or "main").end(rec["sid"], process, lambda why, t=m["thread"]: c.send(
                {"ev": "ended", "thread": t, "process": process, "why": why}))
        elif op == "new":
            self.new_thread(c, m)
        elif op == "start_models":
            self.start_models(c, m.get("harness"), m.get("account") or "main", m.get("project") or "", bool(m.get("ask")))
        elif op == "models" and m.get("thread") in self.app_threads():   # a Codex app thread's choices
            rec = self.app_threads()[m["thread"]]
            server = self.codex_server(rec.get("account") or "main")
            server.models(lambda ms, t=m["thread"]: c.send({"ev": "models", "thread": t, "models": ms}))
        elif op == "model" and m.get("thread") in self.app_threads() and m.get("model"):
            rec = self.app_threads()[m["thread"]]
            self.codex_server(rec.get("account") or "main").thread(rec["sid"]).next_model = m["model"]
        elif op == "models" and m.get("thread"):
            self.models(c, m["thread"], bool(m.get("ask")))
        elif op == "model" and m.get("thread") and m.get("model"):
            self.set_model(c, m["thread"], m["model"])
        elif op == "efforts" and m.get("thread"):
            self.efforts(c, m["thread"], bool(m.get("ask")))
        elif op == "effort" and m.get("thread") and m.get("level"):
            self.set_effort(c, m["thread"], m["level"])
        elif op == "close" and m.get("thread") in self.app_threads():
            name = m["thread"]
            lib.edit_state(lambda s: s.get("app_threads", {}).pop(name, None))
            across.forget(name)
            fl = self.follows.pop(name, None)
            if fl:
                fl.stop()
            self.list_threads()
        elif op == "plans" and m.get("thread") in self.follows:
            fl = self.follows[m["thread"]]
            items = fl.items() if isinstance(fl, AppFollow) else fl.reader.items if fl.reader and not fl.loading else []
            c.send({"ev": "plans", "thread": m["thread"], "plans": [
                {"id": i["id"], "text": i["text"], "state": i.get("state", "waiting"), "ts": i.get("ts")} for i in items if i["kind"] == "plan"]})
        elif op == "plan_answer" and m.get("thread"):
            self.answer_plan(c, m)
        elif op == "plan_mode" and m.get("thread"):
            self.plan_mode(c, m["thread"], m.get("on"))
        elif op == "saying" and type(self.follows.get(m.get("thread"))) is Follow:
            self.follows[m["thread"]].look()
        elif op == "ask":
            self.ask(c, m)
        elif op == "answer":
            a = self.asks.pop(m.get("id"), None)
            if a and "do" in a:
                a["do"](m.get("answer"))
                self.tell(self.apps(), {"ev": "asked", "id": m.get("id")})
                self.list_threads()
            elif a and "codex" in a:
                server, rid, method, ask = a["codex"]
                if server:
                    server.answer(rid, method, ask, m.get("answer"))
                self.tell(self.apps(), {"ev": "asked", "id": m.get("id")})
                self.list_threads()
            elif a:
                a["hook"].send({"answer": m.get("answer")})
                self.tell(self.apps(), {"ev": "asked", "id": m.get("id")})

    # ---- a plan's review --------------------------------------------------------------------------
    def answer_plan(self, c, m):
        """Go, or what to change. Claude Code waits in its hook: told to go on, or to stop and then given your words as
        your message. A Codex app thread's turn is over: either is its next one, in the mode for it."""
        name, text, rec = m["thread"], (m.get("text") or "").strip(), self.app_threads().get(m["thread"])
        def said(why=""):
            c.send({"ev": "sent", "thread": name, "ok": not why, "why": why, "text": text, "plan": True})
        if rec:
            server = self.codex_server(rec.get("account") or "main")
            th = server.thread(rec["sid"])
            if th.state == "working" or not th.waiting_plan():
                return said("That plan isn't waiting any more")
            th.plan = not m.get("allow")
            server.send(rec["sid"], plans.START if m.get("allow") else text)
            self.log_send(name, text or plans.START)
            return said()
        a = self.asks.get(m.get("id"))
        if not a or a["ev"].get("kind") != "plan" or a["ev"].get("thread") != name or not (m.get("allow") or text):
            return said("That plan isn't waiting any more")
        del self.asks[m["id"]]
        a["hook"].send({"answer": {"allow": True, "mode": m.get("mode"), "plan": m.get("plan")} if m.get("allow") else {"allow": False}})
        self.tell(self.apps(), {"ev": "asked", "id": m["id"]})
        if m.get("allow"):
            return said()
        def run():
            why = self.change_plan(name, text)
            GLib.idle_add(lambda: said(why) and False)
        threading.Thread(target=run, daemon=True).start()

    def change_plan(self, name, text):
        """Your comments typed in as your message, once it has stopped and its box is free. "", or why not."""
        scr = effort.Screen(name)
        if not scr.until(lambda: not lib.shows_dialog(name) and scr.box_empty(), 15):
            return "Its own screen isn't ready for a message (Ctrl+T shows it)"
        if not lib.type_message(name, text):
            return "A dialog is open in it: answer that first (Ctrl+T)"
        self.log_send(name, text)
        return ""

    def plan_mode(self, c, name, on):
        rec = self.app_threads().get(name)
        if rec:
            th = self.codex_server(rec.get("account") or "main").thread(rec["sid"])
            if on is not None:
                th.plan = bool(on)
            return c.send({"ev": "plan_mode", "thread": name, "on": bool(th.plan), "why": ""})

    # ---- side questions ---------------------------------------------------------------------------
    def ask_aside(self, c, name, q):
        """"/btw …": asked beside the conversation, each agent's own way (aside.py). Kept here until you close them."""
        st = lib.read_state()
        rec = self.app_threads(st).get(name)
        ses = st.get("sessions", {}).get(name) or {}
        harness, sid = "codex" if rec else ses.get("harness"), rec["sid"] if rec else ses.get("id")
        a = self.asides.get(name) or {"list": [], "side": None, "run": None}
        def no(why):
            c.send({"ev": "sent", "thread": name, "ok": False, "aside": True, "why": why})
        if not q:
            return no("Write your question after /btw")
        if harness not in ("claude", "codex", "opencode", "agy"):
            return no("This agent has no side questions")
        if a["list"] and a["list"][-1]["state"] == "asking":
            return no("It's still answering your last side question")
        if not sid:
            return no("Nothing has been said in it yet: a side question is about its conversation")
        self.asides[name] = a
        one = {"id": (a["list"][-1]["id"] + 1 if a["list"] else 1), "q": q, "a": "", "state": "asking", "why": ""}
        a["list"].append(one)
        self.log_send(f"{name} (side question)", q)
        c.send({"ev": "sent", "thread": name, "ok": True, "aside": True})
        self.aside_told(name, a, one)
        gone = lambda: self.asides.get(name) is not a
        if harness == "codex":
            a["account"] = (rec or ses).get("account") or "main"
            server = self.codex_server(a["account"])
            def told(side, text, state, why=""):
                if gone():
                    return server.aside_over(side)
                a["side"] = side
                self.aside_told(name, a, one, a=text, state=state, why=why)
            return server.aside(sid, a["side"], q, told)
        def run():
            soon = lambda **now: GLib.idle_add(lambda: self.aside_told(name, a, one, **now) and False)
            try:
                text, why = aside.opencode(sid, q, lambda p: a.update(run=p)) if harness == "opencode" else \
                    aside.on_screen(name, harness, q, lambda text: soon(a=text), gone)
            except Exception as e:
                text, why = "", f"Its answer couldn't be read ({type(e).__name__})"
                import traceback
                traceback.print_exc()
            soon(a=text, state="error" if why else "done", why=why)
        threading.Thread(target=run, daemon=True).start()

    def aside_told(self, name, mine, one, **now):
        """What's new about a side question, to the windows that show its thread (a growing answer: ten times a second at most)."""
        if self.asides.get(name) is not mine or one["state"] != "asking":   # closed, or over
            return
        one.update(now)
        def tell():
            mine["due"] = 0
            if self.asides.get(name) is mine and name in self.follows:
                self.tell(self.follows[name].watchers, {"ev": "asides", "thread": name, "asides": mine["list"]})
            return False
        if one["state"] == "asking" and one["a"]:
            mine["due"] = mine.get("due") or GLib.timeout_add(100, tell)
        else:
            tell()

    def close_asides(self, name):
        a = self.asides.pop(name, None)
        if a and a["side"] and a.get("account") in self.codex:
            self.codex[a["account"]].aside_over(a["side"])
        if a and a["run"] and a["run"].poll() is None:
            a["run"].terminate()

    def aside_waits(self, name):
        """Claude Code answers one on its screen: a message typed now would close its card, and the answer with it."""
        a = self.asides.get(name)
        return bool(a and a["list"][-1]["state"] == "asking" and a.get("account") is None and not a["run"])

    def send_text(self, c, thread, text):
        """Typed in off the main loop (type_message waits for the paste); one message, logged."""
        def run():
            end = time.time() + 30
            while self.aside_waits(thread) and time.time() < end:
                time.sleep(0.1)
            harness = (lib.read_state().get("sessions", {}).get(thread) or {}).get("harness", "")
            ok = lib.type_message(thread, text if lib.parent_of(thread) else hint.with_note(thread, harness, text, lib.BIN if lib.NS else "agentmux"))
            try:
                os.makedirs(os.path.dirname(SENDS), exist_ok=True)
                with open(SENDS, "a") as f:
                    f.write(f"{time.strftime('%F %T')} {thread} {len(text)} chars {'sent' if ok else 'not sent (a dialog is open)'}\n")
            except OSError:
                pass
            GLib.idle_add(lambda: c.send({"ev": "sent", "thread": thread, "ok": ok}) and False)
        threading.Thread(target=run, daemon=True).start()

    def edit(self, c, m):
        """A message of yours changed and sent again: Claude Code's own /rewind to before it, then the new words."""
        name, mid = m["thread"], m.get("id")
        fl = self.follows.get(name)
        items = fl.reader.items if isinstance(fl, Follow) and type(fl.reader) is chat.Reader and not fl.loading else []
        item = items[mid] if isinstance(mid, int) and 0 <= mid < len(items) else {}
        done = lambda why: GLib.idle_add(lambda: c.send({"ev": "edited", "thread": name, "id": mid, "why": why}) and False)
        t = next((t for t in lib.threads() if t["name"] == name), {})
        if item.get("kind") != "user" or t.get("harness") != "claude":
            return done("Only a message to Claude Code can be edited")
        if t.get("state") in ("working", "busy", "needs"):
            return done("It's still working: stop it first")
        later = [i["text"] for i in items[mid + 1:] if i["kind"] == "user"]
        def run():
            why = lib.rewind_chat(name, item["text"], later)
            if not why:
                why = None if lib.type_message(name, m["text"]) else "It went back, but a dialog is open: send it from the box"
                self.log_send(name, m["text"])
            done(why)
        threading.Thread(target=run, daemon=True).start()

    def efforts(self, c, name, ask):
        """The levels the thread's model has, and the one it's at. ask: opencode only has them in a list of its own,
        opened for a moment when you ask for it (once per model)."""
        fl = self.follows.get(name)
        said = lambda levels, now="", **more: GLib.idle_add(lambda: c.send(
            {"ev": "efforts", "thread": name, "levels": effort.ordered(levels), "now": now, **more}) and False)
        if type(fl) is AppFollow:
            th = fl.server.thread(fl.rec["sid"])
            return fl.server.efforts(th.model, lambda levels, default: said(levels, th.effort or default))
        t = next((t for t in lib.threads() if t["name"] == name), None)
        if t and t["harness"] == "codex":   # in a terminal: what its own line says it's on
            def asked(on, now):
                self.codex_server(t["account"] or "main").efforts(
                    on, lambda levels, default: said(levels, default if now in ("", "default") else now))
            return threading.Thread(target=lambda: GLib.idle_add(lambda got=effort.codex_now(name): asked(*got) and False),
                                    daemon=True).start()
        if not t or not isinstance(fl, Follow):
            return
        reader, account = fl.reader, t["account"] or "main"
        model = reader.model if reader else ""
        def run():
            began, at = self.began_at.get(name) or ("", 0)
            now = reader and reader.effort or (began if abs(t["created"] - at) < 60 else "")   # (not an earlier thread's of that name)
            if t["harness"] == "claude":
                said(effort.CLAUDE, now or effort.claude_default(account, model))
            elif t["harness"] == "agy":
                effort.agy_drawn(t)
                on, now = effort.agy_now(name)
                said(effort.agy_levels(on, account) if on else [], now)
            elif t["harness"] == "opencode":
                on = effort.model_now(name, "opencode") or model   # (its own words: before it has answered, too)
                if on in self.variants or not ask:
                    return said(self.variants.get(on, []), now, unread=on not in self.variants)
                if t.get("state") in ("working", "busy", "needs"):
                    return said([], now, unread=True, why="It's still working: change it when it has finished")
                levels, at, why = effort.opencode_levels(name)
                if not why and on:
                    self.variants[on] = levels
                said(levels, at or now, unread=bool(why), why=why or ("" if levels else "This model has no effort levels"))
            else:
                said([])
        threading.Thread(target=run, daemon=True).start()

    def start_models(self, c, harness, account, project, ask):
        """What a new thread of that agent can start on (Claude Code's the window knows)."""
        said = lambda got: c.send({"ev": "start_models", "harness": harness, "account": account, "ask": ask, **got}) and False
        if harness == "codex":
            return self.codex_server(account).starts(said)
        threading.Thread(target=lambda: GLib.idle_add(said, starts.offer(harness, account, project, ask)), daemon=True).start()

    def models(self, c, name, ask, why=None, changed=False):
        """The models the thread's agent can use, and the one it's on. opencode: only its own list has them, opened
        for a moment when you ask for it (once)."""
        t = next((t for t in lib.threads() if t["name"] == name), {})
        harness, account = t.get("harness"), t.get("account") or "main"
        if harness == "codex":
            return self.codex_models(name)
        if harness not in effort.MODEL_MENU:
            return
        def run():
            known, no = self.menus.get((harness, account), []), why
            if harness == "agy":
                known = self.menus[(harness, account)] = effort.agy_models(account)
                effort.agy_drawn(t)
                if not known and ask:
                    no = "agy didn't say which models your plan has: try again in a moment"
            elif not known and ask:
                if t.get("state") in ("working", "busy", "needs"):
                    no = "It's still working: change it when it has finished"
                else:
                    known, no = effort.models(name, harness)
                    if known:
                        self.menus[(harness, account)] = known
            on = effort.model_now(name, harness)
            now = max((m for m in known if on.startswith(m)), key=len, default=on)
            GLib.idle_add(lambda: c.send({"ev": "models", "thread": name, "models": [[m, m] for m in known], "now": now,
                                          "unread": not known, "why": no, "named": True, "changed": changed}) and False)
        threading.Thread(target=run, daemon=True).start()

    def set_model(self, c, name, model):
        t = next((t for t in lib.threads() if t["name"] == name), {})
        harness = t.get("harness")
        if harness == "codex":
            return self.codex_model(name, model)
        if model not in self.menus.get((harness, t.get("account") or "main"), []):   # only what its list had
            return
        if t.get("state") in ("working", "busy", "needs"):
            return self.models(c, name, False, "It's still working: change it when it has finished")
        def run():
            why = effort.set_model(name, harness, model)
            GLib.idle_add(lambda: self.models(c, name, False, why, True) and False)
        threading.Thread(target=run, daemon=True).start()

    def codex_models(self, name, why=None):
        """A terminal Codex's models (its app-server's list) and the one it's on, for the windows showing it."""
        t = next((t for t in lib.threads() if t["name"] == name and t["harness"] == "codex"), None)
        if not t:
            return
        def told(on):
            def got(models):
                now = next((i for i, n in models if on and on.lower() in (n.lower(), i.lower())), "")
                self.model_names.update(models)
                fl = self.follows.get(name)
                if now and isinstance(fl, AppFollow):
                    fl.server.thread(fl.rec["sid"]).model = now
                if fl:
                    self.tell(fl.watchers, {"ev": "models", "thread": name, "models": models, "now": now, "why": why})
            self.codex_server(t["account"] or "main").models(got)
        threading.Thread(target=lambda: GLib.idle_add(lambda on=effort.codex_now(name)[0]: told(on) and False),
                         daemon=True).start()

    def codex_model(self, name, model):
        """Another model for a terminal Codex, through its /model, at the level it's on if that model has it."""
        t = next((t for t in lib.threads() if t["name"] == name and t["harness"] == "codex"), None)
        if not t:
            return
        if t.get("state") in ("working", "busy", "needs"):
            return self.codex_models(name, "It's still working: change it when it has finished")
        def run():
            now = effort.codex_now(name)[1]
            why = effort.set_codex(name, now if now in effort.CODEX_ROWS else "", self.model_names.get(model, model))
            time.sleep(0.3)   # (its line under the box is drawn anew)
            GLib.idle_add(lambda: self.codex_models(name, why) and False)
        threading.Thread(target=run, daemon=True).start()

    def set_effort(self, c, name, level):
        fl = self.follows.get(name)
        def done(why):
            if not why:   # what its next answer says takes its place
                if isinstance(fl, AppFollow):
                    fl.server.thread(fl.rec["sid"]).effort = level
                elif fl and fl.reader:
                    fl.reader.effort = level
            c.send({"ev": "effort", "thread": name, "level": level, "why": why})
            return False
        if name in self.app_threads():
            rec = self.app_threads()[name]
            self.codex_server(rec.get("account") or "main").thread(rec["sid"]).next_effort = level
            return done(None)
        t = next((t for t in lib.threads() if t["name"] == name), {})
        # (Claude Code takes the command while it works, too: the others only have it in a list)
        if t.get("state") == "needs" or t.get("state") in ("working", "busy") and t.get("harness") != "claude":
            return done("It's still working: change it when it has finished")
        def run():
            why = effort.change(name, t.get("harness"), level)
            GLib.idle_add(done, why)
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
                del self.follows[thread]
                if type(fl) is Follow and fl.reader:
                    fl.rest()
                    self.kept[thread] = fl
                else:
                    fl.stop()

    def start_ahead(self):
        """As a window comes, and with each new list: the first one may come after the window."""
        if not self.ahead and self.listed and self.apps():
            self.ahead = GLib.timeout_add(400, self.read_ahead, priority=GLib.PRIORITY_LOW)

    def read_ahead(self):
        """The threads listed that were never opened, one after the other: the first time you open one it's there too."""
        t = next((t["name"] for t in (self.listed or {}).get("threads", ()) if t["harness"] == "claude" and t["sid"]
                  and t["name"] not in self.follows and t["name"] not in self.kept), None)
        if not t or not self.apps():
            self.ahead = 0
            try:   # (reading hundreds of MB left 20 to 100 MB behind that nothing uses)
                import ctypes
                ctypes.CDLL("libc.so.6").malloc_trim(0)
            except (OSError, AttributeError):
                pass
            return False
        if not any(fl.loading for fl in self.kept.values()):
            self.kept[t] = Follow(self, t)
            self.kept[t].rest()
        return True

    def gone(self, c):
        self.conns.discard(c)
        for t in list(c.watched):
            self.unwatch(c, t)
        for aid, a in list(self.asks.items()):   # a hook that gave up (its agent answered, it timed out)
            if a.get("hook") is c:
                del self.asks[aid]
                self.tell(self.apps(), {"ev": "asked", "id": aid})
        if c.role == "app" and not self.apps():   # the last window closed: the agents' own dialogs again
            if not getattr(c, "back", False):
                self.step_aside(lambda a: a["ev"]["kind"] != "plan")
            GLib.timeout_add_seconds(HELD, lambda: (self.apps() or self.step_aside(lambda a: True)) and False)

    def step_aside(self, which):
        for aid, a in list(self.asks.items()):
            if "hook" in a and which(a):   # (Codex's wait for a window: it has no dialog of its own here)
                a["hook"].send({"answer": None})
                del self.asks[aid]


def main():
    lib.log_uncaught("agentmuxd")
    lib.own_share("service", 100)   # (Codex's servers are its children: no more than a window's)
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
