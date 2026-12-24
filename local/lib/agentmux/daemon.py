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
            {"op": "send", "thread", "text"}    {"op": "stop", "thread"}
            {"op": "answer", "id", "answer"}    answer: {"allow": bool, "message"?, "answers"?} or null (in the terminal)
  hook   -> {"op": "ask", "thread", "kind": "permission" | "question", "tool", "input", "suggestions"?}
            <- {"answer": ...} once a window answers (null: show the agent's own dialog)
  daemon -> {"ev": "reset", "thread", "items", "context", "model"}   {"ev": "items", "thread", "ops"}
            {"ev": "ask", "id", "thread", "kind", "tool", "input"}   {"ev": "asked", "id"} (answered or gone)
            {"ev": "sent", "thread", "ok"}"""
import json, os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi
gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib

import chat
import lib

SOCK = f"{lib.RUN}/app.sock"
SENDS = f"{lib.CACHE}/sends.log"   # every message sent: when, to which thread, how long (never its text)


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
        self.watchers = set()
        self.open()

    def open(self):
        """(Re)start on the file its session record names now (a /clear starts a new one)."""
        rec = lib.load_state().get("sessions", {}).get(self.thread) or {}
        path = lib.conversation_file(rec.get("harness") or "claude", rec.get("project", ""), rec.get("id", "")) \
            if rec.get("id") else None
        if path == self.path and self.reader:
            return False
        if self.mon:
            self.mon.cancel()
        self.path, self.pos, self.reader, self.mon = path, 0, chat.Reader(), None
        if path:
            self.read()
            folder = Gio.File.new_for_path(os.path.dirname(path))   # the folder: the file may not be there yet
            self.mon = folder.monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", self.changed)
        return True

    def changed(self, _m, f, _o, event):
        if f.get_path() == self.path and event in (Gio.FileMonitorEvent.CHANGED, Gio.FileMonitorEvent.CREATED):
            ops = self.read()
            if ops:
                self.d.tell(self.watchers, {"ev": "items", "thread": self.thread, "ops": ops,
                                            "context": self.reader.context, "model": self.reader.model})

    def read(self):
        """The lines written since the last read (a line still being written waits for its end)."""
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
            ops += [[op, item] for op, item in self.reader.feed(raw)]
        return ops

    def snapshot(self):
        return {"ev": "reset", "thread": self.thread, "items": self.reader.items if self.reader else [],
                "context": self.reader.context if self.reader else 0, "model": self.reader.model if self.reader else ""}

    def stop(self):
        if self.mon:
            self.mon.cancel()


class Daemon:
    def __init__(self):
        self.conns, self.follows, self.asks, self.next_id = set(), {}, {}, 1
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

    def handle(self, c, m):
        op = m.get("op")
        if op == "hello":
            c.role = m.get("role", "")
            if c.role == "app":   # questions already waiting
                for a in self.asks.values():
                    c.send(a["ev"])
        elif op == "watch" and m.get("thread"):
            t = m["thread"]
            fl = self.follows.get(t) or self.follows.setdefault(t, Follow(self, t))
            fl.watchers.add(c)
            c.watched.add(t)
            c.send(fl.snapshot())
        elif op == "unwatch":
            self.unwatch(c, m.get("thread"))
        elif op == "send" and m.get("thread") and (m.get("text") or "").strip():
            self.send_text(c, m["thread"], m["text"])
        elif op == "stop" and m.get("thread"):
            lib.agents("send-keys", "-t", f"={m['thread']}:", "Escape")
        elif op == "ask":
            self.ask(c, m)
        elif op == "answer":
            a = self.asks.pop(m.get("id"), None)
            if a:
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
            if a["hook"] is c:
                del self.asks[aid]
                self.tell(self.apps(), {"ev": "asked", "id": aid})
        if c.role == "app" and not self.apps():   # the last window closed: the agents' own dialogs again
            for aid, a in list(self.asks.items()):
                a["hook"].send({"answer": None})
                del self.asks[aid]


def main():
    Daemon()
    GLib.MainLoop().run()


if __name__ == "__main__":
    main()
