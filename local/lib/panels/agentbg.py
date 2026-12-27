# agentbg.py — what a thread's agent left running in the background (a dev server, a long test run, a watcher, an agent, an
# MCP server's tool that takes long), over the box to write in of the agentmux app (agentsgui.py).
#
#   Strip(...)       a card with a row for each: what it is, the last line it printed, its address once it answers there, how
#                    long it has run, Details and Stop. Details opens what it prints, live (an agent's: its conversation). Over
#                    two they fold under one line
#   paint(items)     the tool calls that still run (agentmuxd's "running"), oldest first; [] hides it
#   printed(path)    the end of a command's output, as text
#   stop(path)       ends a command: the processes that write to its file, and what they started
#   stop_watcher()   ends a watcher (Claude Code's Monitor), whose process writes to Claude Code instead
#
# Claude Code gives each such command a file for its output and a session of its own: the file is read once a second while
# the strip is in view (not at all otherwise), and /proc is looked through only when you press Stop. An agent is stopped
# by agentmuxd through Claude Code's own /tasks, a Codex command through Codex, which also sends what it prints.
import os, re, signal, subprocess, threading, time

from gtkkit import GLib, Gtk, Pango, box, button, icon, label, scrolled
import agentchat, uikit

CODE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "codegui.py")

ROWS = 2            # this many are shown by themselves, more under a line that says how many
END = 32 << 10      # bytes read of an output's end
START = 64 << 10    # and of its start, once: where a server says its address
LINES = 200         # shown when a row is opened
WAIT = 25           # s the agent has to say that what you stopped ended
ESCAPES = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]|\][^\x07\x1b]*(?:\x07|\x1b\\)|[@-Z\\-_])|[\x00-\x08\x0b\x0c\x0e-\x1f]")
ADDRESS = re.compile(r"(https?)://(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1?\]):(\d{2,5})\b")
PREFIX = re.compile(r"^\S+ \S+:$")   # pnpm's "apps/hub dev:" with nothing after it


# ---- a command's output ------------------------------------------------------------------------------------
def plain(data):
    """What a terminal would show of it: no colours, and of a line written over itself only the last."""
    lines = data.decode("utf-8", "replace").replace("\r\n", "\n").split("\n")
    return "\n".join(ESCAPES.sub("", line.rstrip("\r").rpartition("\r")[2]).rstrip() for line in lines)


def printed(path, size=END, start=False):
    try:
        with open(path, "rb") as f:
            whole = os.fstat(f.fileno()).st_size
            if not start and whole > size:
                f.seek(whole - size)
                f.readline()   # (cut in the middle)
            return plain(f.read(size))
    except OSError:
        return ""


def last_line(text):
    for line in reversed(text.split("\n")):
        if line.strip() and not PREFIX.match(line.strip()):
            return " ".join(line.split())[:300]
    return ""


def listening():
    """The ports something on this PC answers on."""
    ports = set()
    for name in ("tcp", "tcp6"):
        try:
            with open(f"/proc/net/{name}") as f:
                ports |= {int(w[1].rpartition(":")[2], 16) for w in map(str.split, list(f)[1:]) if w[3] == "0A"}
        except OSError:
            pass
    return ports


# ---- ending one --------------------------------------------------------------------------------------------
def writers(path):
    """The processes of the command that prints to that file: those that do, and all of a session one of them leads (what a
    server started may print elsewhere)."""
    path, session, mine = os.path.realpath(path), {}, set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                session[int(pid)] = int(f.read().rpartition(")")[2].split()[3])
            if path in (os.readlink(f"/proc/{pid}/fd/1"), os.readlink(f"/proc/{pid}/fd/2")):
                mine.add(int(pid))
        except (OSError, ValueError, IndexError):
            pass
    led = {p for p in mine if session.get(p) == p}
    return mine | {p for p, s in session.items() if s in led}


def ended(find):
    """What find() gives is asked to end, and made to when it's still there 5 s later. False: there was none."""
    found = find()
    for sig, wait in ((signal.SIGTERM, 5), (signal.SIGKILL, 1)):
        for pid in find():
            try:
                os.kill(pid, sig)
            except OSError:
                pass
        till = time.time() + wait
        while time.time() < till and find():
            time.sleep(.25)
    return bool(found)


def stop(path):
    return ended(lambda: writers(path))


def watcher(command, session, began):
    """The process of a watcher: Claude Code's shell for that command, of that conversation, started when it was. None when
    it isn't there, or when two could be it."""
    bare = lambda text: re.sub(r"[\s'\"\\\\]+", "", text)
    with open("/proc/stat") as f:
        boot = next(int(line.split()[1]) for line in f if line.startswith("btime"))
    found = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read().rpartition(")")[2].split()
            if int(stat[3]) != int(pid) or abs(boot + int(stat[19]) / os.sysconf("SC_CLK_TCK") - began) > 5:
                continue
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                said = f.read().decode("utf-8", "replace")
            with open(f"/proc/{pid}/environ", "rb") as f:
                whose = f.read().split(b"\0")
            if bare(command) in bare(said) and f"CLAUDE_CODE_SESSION_ID={session}".encode() in whose:
                found.append(int(pid))
        except (OSError, ValueError, IndexError):
            pass
    return found[0] if len(found) == 1 else None


def of_session(leader):
    out = set()
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                stat = f.read().rpartition(")")[2].split()
            if int(stat[3]) == leader and stat[0] != "Z":
                out.add(int(pid))
        except (OSError, ValueError, IndexError):
            pass
    return out


def stop_watcher(command, session, began):
    pid = watcher(command, session, began) if command and session else None
    return pid is not None and ended(lambda: of_session(pid))


def named(item):
    """What it is, as agentchat.told; an MCP server's tool by its name ("Browser: new page"), not by what it was given."""
    return agentchat.told({"name": item["name"]} if item["name"].startswith("mcp__") else item)


# ---- the strip ---------------------------------------------------------------------------------------------
class Row(Gtk.Box):
    """One of them. Details, or a click on it, opens what it prints under it."""

    def __init__(self, item, strip, thread):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.item, self.strip, self.thread, self.path = item, strip, thread, item.get("output") or ""
        self.process, self.halting = item.get("process"), 0   # (a Codex command's number, when Stop was pressed)
        self.size, self.text, self.ports, self.shown = -1, "", {}, None
        words, code = named(item)
        agent, tool = item["name"] in ("Agent", "Task"), item["name"].startswith("mcp__")
        name = label(words, "am-bg-name", *(("code",) if code else ()), ellipsize=True)
        name.set_hexpand(False)
        self.last = label(agentchat.summary(item) if tool else "", "am-bg-last", ellipsize=True)   # (a tool prints nothing: what it's at)
        self.last.set_max_width_chars(1)   # what it is goes before what it says: this gets the room left over
        self.links = box(False, 4)
        self.time = label("", "am-bg-time", xalign=1.0)
        glyph = "\U000f06a9" if agent else "\uf06e" if item["name"] == "Monitor" else "\U000f0570" if tool else "\uf120"
        head = box(False, 10, icon(glyph, "am-bg-icon"), name, self.last, self.links, self.time,
                   classes=("am-bg-head",))
        self.append(head)
        self.body = self.end = None
        command = (item.get("input") or {}).get("command") or ""
        # an agent of an agent has no conversation of its own in the list, nor a way to stop it
        opens = "agent" if agent and "@" not in thread and item.get("task") else "output" if self.path or self.process else ""
        if opens:
            self.caret = icon("\uf054", "chat-caret", size=11)
            more = Gtk.Button(child=box(False, 6, label("Details"), self.caret), css_classes=["flat", "am-bg-stop"], valign=Gtk.Align.CENTER,
                              tooltip_text="Opens its conversation" if opens == "agent" else "What it runs, and what it prints")
            more.connect("clicked", lambda *_: self.details())
            head.append(more)
            click = Gtk.GestureClick()
            click.connect("released", lambda _g, _n, x, y: self.on_button(head, x, y) or self.details())
            head.add_controller(click)
            head.set_cursor_from_name("pointer")
        if opens == "agent" or self.process or self.path and (item["name"] != "Monitor" or command):
            what = "agent" if agent else "watcher" if item["name"] == "Monitor" else "command"
            self.end = uikit.confirm("Stop", "Stop it?", self.stop, "flat", "am-bg-stop")
            self.end.set_tooltip_text(f"Ends this {what}. The agent that started it may be told, and go on from there")
            self.end.set_valign(Gtk.Align.CENTER)
            head.append(self.end)
        if opens == "output":
            self.out = label("", "mono", "am-bg-out", wrap=True)
            self.out.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            agentchat.selectable(self.out)
            self.out.set_valign(Gtk.Align.START)
            self.scroll = scrolled(self.out)
            self.scroll.set_size_request(-1, 180)
            self.scroll.get_child().set_scroll_to_focus(False)
            adj, self.stick = self.scroll.get_vadjustment(), True   # at the newest line, unless you scrolled up
            adj.connect("value-changed", lambda a: setattr(self, "stick", a.get_value() + a.get_page_size() >= a.get_upper() - 30))
            adj.connect("changed", lambda a: self.stick and GLib.idle_add(self.to_end))
            inside = box(True, 6, classes=("am-bg-body",))
            if command:
                said = label("\n".join(command.strip().split("\n")[:4]), "mono", "am-bg-command", wrap=True)
                said.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                said.set_lines(4)   # (of each line, a long one)
                said.set_ellipsize(Pango.EllipsizeMode.END)
                agentchat.selectable(said)
                said.set_tooltip_text(command.strip()[:1000])
                inside.append(said)
            inside.append(self.scroll)
            since = time.strftime("%H:%M" if time.time() - (item.get("ts") or 0) < 43200 else "%a %H:%M", time.localtime(item.get("ts")))
            copy = button("Copy output", lambda: (copy.get_clipboard().set(self.all()), self.strip.say("Copied", "ok", 2)), "flat", "am-bg-stop")
            foot = box(False, 4, label(f"Started at {since}", "am-bg-time", xalign=0, ellipsize=True), copy)
            if self.path:
                foot.append(button("Open it whole", lambda: subprocess.Popen(
                    [CODE, os.path.dirname(self.path), self.path], start_new_session=True, stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL), "flat", "am-bg-stop", tooltip="All it printed, in a window of its own"))
            inside.append(foot)
            self.body = Gtk.Revealer(child=inside, transition_duration=agentchat.FOLD_MS, visible=False)
            self.body.connect("notify::child-revealed", lambda b, _p: b.get_child_revealed() or b.set_visible(b.get_reveal_child()))
            self.append(self.body)
        self.look()

    @staticmethod
    def on_button(head, x, y):
        w = head.pick(x, y, Gtk.PickFlags.DEFAULT)
        return w is not None and (isinstance(w, Gtk.Button) or w.get_ancestor(Gtk.Button) is not None)

    def to_end(self):   # (a value set while it's being sized doesn't move it)
        adj = self.scroll.get_vadjustment()
        adj.set_value(adj.get_upper())
        return False

    def details(self):
        if self.body:
            self.open(not self.body.get_reveal_child())
        else:
            self.strip.go(f"{self.thread}@{self.item['task']}")

    def all(self):
        return printed(self.path, 8 << 20) if self.path else plain((self.item.get("printed") or "").encode())

    def open(self, on):
        if on:
            self.stick = True
            self.body.set_visible(True)
        self.body.set_reveal_child(on)
        agentchat.turn(self.caret, on)
        self.fill()
        self.look()

    def fill(self):
        if self.body and self.body.get_reveal_child():
            text = "\n".join(self.text.strip("\n").split("\n")[-LINES:]) or "Nothing printed yet"
            if text != self.out.get_text():   # (set again, what you had selected in it would go)
                self.out.set_text(text)

    def look(self):
        """Once a second: its time, and what it printed since."""
        if self.item.get("ts"):
            self.time.set_text(agentchat.lasted(max(0, int(time.time() - self.item["ts"]))))
        if self.halting and time.time() - self.halting > WAIT:   # (stopped or not, nobody said: it can be tried again)
            self.calm()
        if not self.body:
            return
        opened = self.body.get_reveal_child()   # (open, it's under it; its room stays, or the rest would move)
        self.last.set_opacity(1 if self.halting else 0 if opened or 0 < self.last.get_width() < 60 else 1)   # (a letter or two say nothing)
        try:
            size = os.stat(self.path).st_size if self.path else self.item.get("printed") or ""
        except OSError:
            return
        if size != self.size:
            first, self.size = self.path and (self.size == -1 or self.size < START), size
            self.text = printed(self.path) if self.path else self.all()
            if not self.halting:
                self.last.set_text(last_line(self.text))
            for how, port in ADDRESS.findall((printed(self.path, START, start=True) if first else "") + "\n" + self.text):
                self.ports.setdefault(int(port), f"{how}://localhost:{port}")
            self.fill()
        if self.ports:   # (what it printed may be another's address: only those that answer, the first two)
            up = listening()
            now = [(p, url) for p, url in self.ports.items() if p in up][:2]
            if now != self.shown:
                self.shown = now
                while self.links.get_first_child():
                    self.links.remove(self.links.get_first_child())
                for _port, url in now:
                    b = button(url.partition("://")[2], lambda u=url: subprocess.Popen(
                        ["xdg-open", u], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL),
                        "flat", "am-bg-link", tooltip="Open it in the browser")
                    b.set_valign(Gtk.Align.CENTER)
                    self.links.append(b)

    def stop(self):
        self.halting = time.time()
        self.end.set_sensitive(False)
        self.last.set_text("Stopping\u2026")
        self.last.set_opacity(1)
        if self.process:
            return self.strip.send({"op": "end", "thread": self.thread, "process": self.process})
        if not self.path:
            return self.strip.send({"op": "stop", "thread": f"{self.thread}@{self.item['task']}"})
        given = (self.item.get("input") or {}).get("command"), self.item.get("session"), self.item.get("ts") or 0
        path, watches = self.path, self.item["name"] == "Monitor"

        def run():
            GLib.idle_add(over, stop_watcher(*given) if watches else stop(path))

        def over(found):   # (gone, the agent's log says so and the row goes)
            if not found:
                self.failed("Its process wasn't found: it may have ended already")
            return False
        threading.Thread(target=run, daemon=True).start()

    def calm(self):
        self.halting = 0
        self.end.set_sensitive(True)
        self.last.set_text(last_line(self.text))

    def failed(self, why):
        """It wasn't stopped: said, and it can be tried again."""
        if self.halting:
            self.calm()
            self.strip.say(why, "bad", 7)


class Strip(Gtk.Box):
    """say(text, "ok" | "bad", seconds); send(op) to agentmuxd; go(thread) opens a conversation."""

    def __init__(self, say, send, go):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["am-bg"], visible=False)
        self.say, self.send, self.go, self.rows, self.tick, self.top = say, send, go, {}, 0, None
        self.count = label("", "am-bg-name", ellipsize=True)
        self.count.set_hexpand(False)
        self.names = label("", "am-bg-last", ellipsize=True)
        self.names.set_max_width_chars(1)
        self.caret = icon("\uf054", "chat-caret", size=11)
        self.head = box(False, 10, icon("\uf120", "am-bg-icon"), self.count, self.names, self.caret, classes=("am-bg-head",))
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: self.open(not self.list.get_reveal_child()))
        self.head.add_controller(click)
        self.head.set_cursor_from_name("pointer")
        self.inside = box(True, 0)
        room = scrolled(self.inside)
        room.set_propagate_natural_height(True)
        room.set_max_content_height(340)
        self.list = Gtk.Revealer(child=room, transition_duration=agentchat.FOLD_MS)
        self.append(self.head)
        self.append(self.list)
        self.connect("map", self.mapped)
        self.connect("unmap", lambda *_: self.run())

    def paint(self, items, thread=""):
        # one by its number and its file: numbers begin again after /clear, and a row that stayed for another command would
        # stop the wrong one. (Its file gone: the PC was started again since, and it ended with that)
        now = {(i["id"], i.get("output") or i.get("task") or i.get("process")): i for i in items}
        now = {k: i for k, i in now.items() if not i.get("output") or k in self.rows or os.path.exists(k[1])}
        many, had = len(now) > ROWS, len(self.rows) > ROWS
        if list(now) != list(self.rows):
            for k in [k for k in self.rows if k not in now]:
                self.inside.remove(self.rows.pop(k))
            for k, i in now.items():
                if k not in self.rows:
                    self.rows[k] = Row(i, self, thread)
                    self.inside.append(self.rows[k])
            self.count.set_text(f"{len(now)} running in the background")
            self.names.set_text(", ".join(named(i)[0] for i in now.values()))
            self.head.set_visible(many)
            if many != had or not many:
                self.open(not many)
        for k, i in now.items():
            self.rows[k].item = i   # (a Codex command's has what it printed since)
        self.set_visible(bool(now))
        self.run()

    def told(self, why, task=None, process=None):
        """agentmuxd's answer to a Stop: why it couldn't."""
        for row in self.rows.values():
            if why and (task and row.item.get("task") == task or process and row.process == process):
                row.failed(why)
                return True
        return False

    def forget(self):
        """Another thread's: none of these rows is its."""
        for row in self.rows.values():
            self.inside.remove(row)
        self.rows = {}
        self.set_visible(False)

    def open(self, on):
        self.list.set_reveal_child(on)
        self.names.set_opacity(0 if on else 1)
        agentchat.turn(self.caret, on)

    def mapped(self, *_):
        if self.top is None:   # (another workspace shown: the window is suspended)
            self.top = self.get_root()
            self.top.connect("notify::suspended", lambda *_: self.run())
        self.run()

    def run(self):
        go = bool(self.rows) and self.get_mapped() and not (self.top and self.top.is_suspended())
        if go and not self.tick:
            self.look()
            self.tick = GLib.timeout_add_seconds(1, self.look)
        elif not go and self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0

    def look(self):
        for row in self.rows.values():
            row.look()
        return True
