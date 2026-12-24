#!/usr/bin/env python3
# agentsgui.py — the agentmux app (in the making: workspace 1 still opens the tmux agentmux). One window, after
# T3 Code: your projects and their threads at the left, the chosen thread's conversation drawn by us (the
# same for every agent: agentchat.py), a box to write to it at the bottom, and the agents' questions as cards
# to answer. Two looks: the Terminal style (square, 1px lines) and Modern (T3 Code's).
#
# The agents run as they always have (Claude Code interactive in tmux -L agents): agentmuxd (agentmux/
# daemon.py) reads their transcripts and types in what you send, so to their makers it is you using their own
# program (MANUAL "Rules agentmux keeps"). "Show terminal" is the thread's real screen, for what only it has
# (/login, its pickers).
#
#   Ctrl+K / Ctrl+F  search threads     Ctrl+N  new thread     Enter  send (Shift+Enter: a new line)
#   Ctrl+T  the thread's real screen    Esc  stop the agent (in the composer)    Ctrl+I  the thread's details
import os, socket, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
import gi
gi.require_version("Vte", "3.91")
from gi.repository import Vte

from gtkkit import Gdk, GLib, Gtk, Pango, View, box, button, dropdown, label, recolor, run, scrolled, themelib
import agentchat
import client
import lib
import uiframe

MODERN = themelib.style() != themelib.TERMINAL
AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
STATE_GLYPH = {"needs": ("\uf071", "red"), "error": ("\uf00d", "red"), "working": ("\uf110", "green"),
               "done": ("\uf00c", "amber"), "idle": ("\uf111", "dim"), "shell": ("\uf120", "dim")}
STATE_WORD = {"needs": "needs you", "error": "error", "working": "working", "done": "done", "idle": "waiting",
              "shell": "exited"}

CSS = """
.am-side { border-right: 1px solid alpha(#3b4261, .7); padding-right: 10px; }
.am-side-top { padding: 2px 0 2px 6px; }
.am-brand { font-weight: bold; color: #c0caf5; }
.am-project { color: #a9b1d6; font-weight: bold; padding: 8px 10px 2px 10px; }
.am-project-count { color: #565f89; }
.am-thread { padding: 5px 10px 5px 18px; }
.am-thread-title { color: #a9b1d6; }
row:selected .am-thread-title { color: #c0caf5; }
.am-thread-sub { color: #565f89; font-size: 12px; }
.am-head { padding: 10px 18px; border-bottom: 1px solid alpha(#3b4261, .7); }
.am-title { font-weight: bold; color: #c0caf5; }
.am-sub { color: #565f89; }
.chat { padding: 16px 24px; }
.chat-row { margin-bottom: 10px; }
.chat-user { background: #292e42; border-left: 2px solid #6b8fe0; padding: 8px 12px; }
.chat-row-user { margin-left: 60px; }
.chat-answer .md { color: #c0caf5; }
.md-heading { margin-top: 4px; }
.md-code, .md-table { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); padding: 6px 10px; }
.mono { font-family: "JetBrainsMono Nerd Font"; font-size: 12px; color: #a9b1d6; }
.chat-error .mono { color: #f7768e; }
.chat-thought { color: #565f89; font-style: italic; }
.chat-tool { border: 1px solid alpha(#3b4261, .5); padding: 4px 8px; }
.chat-fold-head { min-height: 22px; }
.chat-caret, .chat-tool-icon { color: #565f89; }
.chat-tool-name { color: #a9b1d6; font-weight: bold; }
.chat-tool-what { color: #565f89; font-family: "JetBrainsMono Nerd Font"; font-size: 12px; }
.chat-tool-status.running { color: #e0af68; }
.chat-tool-status.failed { color: #f7768e; }
.chat-fold-body { margin: 6px 0 2px 20px; }
.chat-steps-what { color: #565f89; }
.chat-rule { min-height: 1px; background: alpha(#3b4261, .7); }
.chat-divider { color: #565f89; font-size: 12px; }
.ask-card { background: #1a1b26; border: 1px solid #e0af68; padding: 12px 14px; margin: 0 24px 10px 24px; }
.ask-icon { color: #e0af68; }
.ask-title { font-weight: bold; color: #c0caf5; }
.ask-option { padding: 6px 10px; }
.ask-option-sub { color: #565f89; font-size: 12px; }
.composer { margin: 0 24px 16px 24px; border: 1px solid alpha(#3b4261, .7); background: #1a1b26; padding: 8px 10px; }
.composer.focused { border-color: #6b8fe0; }
.composer textview, .composer textview text { background: transparent; color: #c0caf5; }
.composer-hint { color: #565f89; font-size: 12px; }
.am-home-title { font-size: 20px; font-weight: bold; color: #c0caf5; }
.am-badge { color: #f7768e; font-weight: bold; }
"""


def ago(ts):
    s = max(0, time.time() - ts)
    return "now" if s < 60 else f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def harness_name(h):
    return lib.HARNESSES.get(h, (h or "shell",))[0]


class Agents(View):
    title = "agentmux"
    icon = "\U000f06a9"
    header = footer = framed = False
    interval = 0   # everything comes from agentmuxd's events
    css = CSS

    def __init__(self):
        super().__init__()
        self.conn, self.threads, self.projects, self.asks = None, [], [], {}
        self.current, self.items, self.rows, self.query = None, {}, {}, ""
        self.all_items, self.first, self.context, self.model = [], 0, 0, ""   # the items had, from id first on
        self.project = lib.read_state().get("project") or ""
        self.home_agent = "claude"

    # ---- the connection --------------------------------------------------------------------------
    def connect(self):
        try:
            self.conn = client.Conn()
        except OSError:   # not running yet: started, then asked again
            subprocess.Popen([AGENTMUX, "daemon"], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(30):
                time.sleep(0.1)
                try:
                    self.conn = client.Conn()
                    break
                except OSError:
                    continue
        if not self.conn:
            self.say("agentmuxd didn't start", "bad", 8)
            return
        self.conn.send({"op": "hello", "role": "app"})
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, self.conn.sock.fileno(),
                              GLib.IOCondition.IN | GLib.IOCondition.HUP, self.readable)

    def readable(self, _fd, _cond):
        try:
            msgs = self.conn.lines()
        except OSError:
            msgs = None
        if msgs is None:   # agentmuxd went away (a restart): connect again in a moment
            self.conn = None
            GLib.timeout_add(800, lambda: (self.connect(), self.current and self.watch(self.current)) and False)
            return False
        for m in msgs:
            self.event(m)
        return True

    def send(self, obj):
        if self.conn:
            try:
                self.conn.send(obj)
            except OSError:
                pass

    def event(self, m):
        ev = m.get("ev")
        if ev == "threads":
            self.threads, self.projects = m["threads"], m["projects"]
            if not self.project and self.projects:
                self.project = self.projects[0]
            self.paint_side()
            self.paint_head()
        elif ev == "reset" and m.get("thread") == self.current:
            self.all_items, self.first = m["items"], m.get("first", 0)
            self.context, self.model = m.get("context", 0), m.get("model", "")
            self.paint_chat()
        elif ev == "earlier" and m.get("thread") == self.current:
            self.all_items, self.first = m["items"] + self.all_items, m.get("first", 0)
            self.stick = False
            self.paint_chat(keep_place=True)
        elif ev == "items" and m.get("thread") == self.current:
            near_end = self.at_end()
            self.context, self.model = m.get("context", self.context), m.get("model", self.model)
            for op, item in m["ops"]:
                if op == "add":
                    self.all_items.append(item)
                    self.append_item(item)
                elif item["id"] in self.items:
                    if 0 <= item["id"] - self.first < len(self.all_items):
                        self.all_items[item["id"] - self.first] = item
                    agentchat.update_tool(self.items[item["id"]], item)
            self.paint_head()
            if near_end:
                self.stick = True
        elif ev == "ask":
            self.asks[m["id"]] = m
            self.paint_asks()
            self.paint_side()
        elif ev == "asked":
            self.asks.pop(m.get("id"), None)
            self.paint_asks()
            self.paint_side()
        elif ev == "sent" and m.get("thread") == self.current and not m.get("ok"):
            self.say("Not sent: the agent shows a dialog. Answer it (Ctrl+T), then send again", "bad", 6)

    # ---- the window ------------------------------------------------------------------------------
    def build(self):
        # the left: the brand and New thread, the search, the projects with their threads
        self.search = Gtk.SearchEntry(placeholder_text="Search threads")
        self.search.connect("search-changed", lambda e: self.searched(e.get_text()))
        self.side_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["am-list"])
        self.side_list.connect("row-activated", lambda _l, row: self.picked(row))
        top = box(False, 8, label("agentmux", "am-brand"), classes=("am-side-top",))
        top.get_first_child().set_hexpand(True)
        top.append(button("", self.new_thread, "flat", tooltip="New thread (Ctrl+N)", icon="\uf067"))
        side = box(True, 8, top, self.search, scrolled(self.side_list), classes=("am-side",))
        side.set_size_request(290, -1)
        for edge in ("start", "end", "top"):
            getattr(side, f"set_margin_{edge}")(10)

        # the middle: a thread's head, its chat or its real screen, the questions, the composer
        self.head_title = label("", "am-title", ellipsize=True)
        self.head_sub = label("", "am-sub", ellipsize=True)
        self.term_btn = button("Terminal", self.toggle_term, "flat", tooltip="The thread's real screen (Ctrl+T)",
                               icon="\uf120")
        self.stop_btn = button("Stop", self.stop, "flat", "danger", tooltip="Stop the agent (Esc)", icon="\uf04d")
        details = button("", self.details, "flat", tooltip="Details (Ctrl+I)", icon="\uf05a")
        self.head = box(False, 10, box(True, 2, self.head_title, self.head_sub), self.stop_btn, self.term_btn, details,
                        classes=("am-head",))
        self.head.get_first_child().set_hexpand(True)

        self.chat = box(True, 0, classes=("chat",))
        self.chat_scroll = scrolled(self.chat)
        # kept at the newest message while you're there (it grows as the agent works); scrolled up, it stays put
        self.stick = True
        adj = self.chat_scroll.get_vadjustment()
        adj.connect("changed", lambda a: self.stick and a.set_value(a.get_upper() - a.get_page_size()))
        adj.connect("value-changed", lambda a: setattr(self, "stick", a.get_value() + a.get_page_size() >= a.get_upper() - 60))
        self.term = Vte.Terminal(hexpand=True, vexpand=True)
        self.term.set_font(Pango.FontDescription("JetBrainsMono Nerd Font 10"))
        # Tokyo Night's terminal colours, through recolor (the active theme's)
        rgba = lambda c: (lambda r: (r.parse(recolor(c)), r)[1])(Gdk.RGBA())
        palette = ["#32344a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
                   "#444b6a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5"]
        self.term.set_colors(rgba("#c0caf5"), rgba("#16161e"), [rgba(c) for c in palette])
        self.term_child = None
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.stack.add_named(self.chat_scroll, "chat")
        self.stack.add_named(self.term, "term")
        self.stack.add_named(self.build_home(), "home")
        self.ask_box = box(True, 0)
        self.composer = self.build_composer()
        self.main = box(True, 0, self.head, self.stack, self.ask_box, self.composer, classes=("am-main",))
        self.main.set_hexpand(True)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.key_pressed)
        self.main.add_controller(keys)
        self.connect()
        self.show_home()
        return uiframe.split(side, self.main) if MODERN else box(False, 0, side, self.main)

    def build_composer(self):
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, hexpand=True)
        self.text.set_size_request(-1, 44)
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.composer_key)
        self.text.add_controller(keys)
        focus = Gtk.EventControllerFocus()
        wrap = box(True, 6, classes=("composer",))
        focus.connect("enter", lambda *_: wrap.add_css_class("focused"))
        focus.connect("leave", lambda *_: wrap.remove_css_class("focused"))
        self.text.add_controller(focus)
        self.agent_pick = dropdown(lib.installed_harnesses(), self.home_agent,
                                   lambda v: setattr(self, "home_agent", v))
        self.send_btn = button("Send", self.send_text, "primary", icon="\uf1d8")
        self.composer_hint = label("Enter sends · Shift+Enter a new line", "composer-hint")
        self.composer_hint.set_hexpand(True)
        wrap.append(self.text)
        wrap.append(box(False, 8, self.agent_pick, self.composer_hint, self.send_btn))
        return wrap

    def build_home(self):
        self.home_title = label("", "am-home-title")
        self.home_sub = label("Write the first message below; it starts a new thread.", "am-sub")
        page = box(True, 8, self.home_title, self.home_sub)
        page.set_valign(Gtk.Align.CENTER)
        page.set_halign(Gtk.Align.CENTER)
        return page

    # ---- the left: projects and threads ----------------------------------------------------------
    def searched(self, text):
        self.query = text.strip().lower()
        self.paint_side()

    def matches(self, t):
        if not self.query:
            return True
        hay = f"{t['title']} {lib.project_name(t['project'])} {harness_name(t['harness'])} {t['name']}".lower()
        return all(w in hay for w in self.query.split())

    def paint_side(self):
        lst = self.side_list
        while lst.get_first_child():
            lst.remove(lst.get_first_child())
        self.rows = {}
        asked = {a["thread"] for a in self.asks.values()}
        for p in self.projects:
            ts = [t for t in self.threads if t["project"] == p and t["kind"] == "agent" and self.matches(t)]
            if self.query and not ts:
                continue
            head = box(False, 6, label(lib.project_name(p), "am-project", ellipsize=True),
                       label(str(len(ts)) if ts else "", "am-project-count"))
            row = Gtk.ListBoxRow(child=head, css_classes=["am-project-row"])
            row.project, row.thread = p, None
            lst.append(row)
            if p == self.project and not self.current:
                lst.select_row(row)
            for t in ts:
                glyph, colour = STATE_GLYPH.get("needs" if t["name"] in asked else t["state"], STATE_GLYPH["idle"])
                title = t["title"] or f"#{t['name'].rsplit(lib.SEP, 1)[-1]} {harness_name(t['harness'])}"
                line = box(False, 8, label(glyph, colour), label(title, "am-thread-title", ellipsize=True))
                sub = label(f"{harness_name(t['harness'])} · {STATE_WORD.get(t['state'], t['state'])} · {ago(t['created'])}",
                            "am-thread-sub", ellipsize=True)
                r = Gtk.ListBoxRow(child=box(True, 2, line, sub, classes=("am-thread",)))
                r.project, r.thread = p, t["name"]
                lst.append(r)
                self.rows[t["name"]] = r
                if t["name"] == self.current:
                    lst.select_row(r)

    def picked(self, row):
        self.project = row.project
        if row.thread:
            self.open_thread(row.thread)
        else:
            self.show_home()

    def thread(self):
        return next((t for t in self.threads if t["name"] == self.current), None)

    # ---- the middle: a thread ----------------------------------------------------------------------
    def open_thread(self, name):
        if self.current and self.current != name:
            self.send({"op": "unwatch", "thread": self.current})
        self.current = name
        self.all_items, self.items = [], {}
        self.stop_term()
        self.stack.set_visible_child_name("chat")
        self.clear_chat()
        self.watch(name)
        self.paint_head()
        self.paint_asks()
        self.agent_pick.set_visible(False)
        self.composer_hint.set_text("Enter sends · Shift+Enter a new line · Esc stops the agent")
        self.text.grab_focus()

    def watch(self, name):
        self.send({"op": "watch", "thread": name})

    def show_home(self):
        if self.current:
            self.send({"op": "unwatch", "thread": self.current})
        self.current = None
        self.stop_term()
        self.stack.set_visible_child_name("home")
        self.home_title.set_text(f"New thread in {lib.project_name(self.project)}" if self.project else "No project yet")
        self.head.set_visible(False)
        self.agent_pick.set_visible(True)
        self.composer_hint.set_text("Enter starts the thread · Shift+Enter a new line")
        self.paint_asks()

    def new_thread(self):
        self.show_home()
        self.paint_side()
        self.text.grab_focus()

    def paint_head(self):
        t = self.thread()
        self.head.set_visible(bool(t))
        if not t:
            return
        self.head_title.set_text(t["title"] or t["name"])
        bits = [harness_name(t["harness"])]
        if t["harness"] in lib.ACCOUNT_AGENTS:
            bits.append(lib.account_label(t["harness"], t["account"]))
        if self.model:
            bits.append(lib.pretty_model(self.model))
        if self.context and t["harness"] == "claude":
            window = lib.claude_window(self.model)
            bits.append(f"context {round(100 * self.context / window)}%")
        bits.append(STATE_WORD.get(t["state"], t["state"]))
        self.head_sub.set_text(" · ".join(bits))
        self.stop_btn.set_visible(t["state"] == "working")

    def clear_chat(self):
        while self.chat.get_first_child():
            self.chat.remove(self.chat.get_first_child())
        self.items = {}

    def paint_chat(self, keep_place=False):
        adj = self.chat_scroll.get_vadjustment()
        from_end = adj.get_upper() - adj.get_value()   # "Show earlier": the same message stays in view
        self.clear_chat()
        if self.first > 0:
            more = button(f"Show earlier ({self.first} more)", self.earlier, "flat")
            more.set_halign(Gtk.Align.CENTER)
            self.chat.append(more)
        for item in self.all_items:
            self.append_item(item)
        if keep_place:
            GLib.timeout_add(80, lambda: adj.set_value(adj.get_upper() - from_end) or False)
        if not self.all_items:
            self.chat.append(label("Nothing said yet in this thread.", "am-sub"))
        self.paint_head()
        for ms in (0, 80, 300, 800):   # the widgets get their height over the next frames
            GLib.timeout_add(ms, lambda: self.stick and self.scroll_end())

    def earlier(self):
        self.send({"op": "earlier", "thread": self.current, "before": self.first})

    def append_item(self, item):
        """An item at the end of the chat; the agent's steps (tool calls, thoughts) gather in a Steps fold
        until it says something. A thought it kept to itself (no text) isn't shown."""
        if item["kind"] == "thinking" and not item.get("text"):
            return
        w = agentchat.item_widget(item)
        self.items[item["id"]] = w
        if item["kind"] in ("tool", "thinking"):
            last = self.chat.get_last_child()
            if not isinstance(last, agentchat.Steps):
                last = agentchat.Steps()
                self.chat.append(last)
            last.add(item, w)
        else:
            self.chat.append(w)

    def at_end(self):
        adj = self.chat_scroll.get_vadjustment()
        return adj.get_value() + adj.get_page_size() >= adj.get_upper() - 60

    def scroll_end(self):
        self.stick = True
        adj = self.chat_scroll.get_vadjustment()
        adj.set_value(adj.get_upper() - adj.get_page_size())
        return False

    # ---- the agents' questions -------------------------------------------------------------------
    def paint_asks(self):
        while self.ask_box.get_first_child():
            self.ask_box.remove(self.ask_box.get_first_child())
        for aid, a in sorted(self.asks.items()):
            if a["thread"] == self.current:
                self.ask_box.append(agentchat.AskCard(a, lambda ans, aid=aid: self.answer(aid, ans)))

    def answer(self, aid, ans):
        self.send({"op": "answer", "id": aid, "answer": ans})
        self.asks.pop(aid, None)
        self.paint_asks()
        self.paint_side()
        if ans is None:   # answered in the terminal: its real screen
            self.show_term()

    # ---- sending ---------------------------------------------------------------------------------
    def composer_key(self, _c, keyval, _code, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            self.send_text()
            return True
        if keyval == Gdk.KEY_Escape and self.current:
            self.stop()
            return True
        return False

    def send_text(self):
        buf = self.text.get_buffer()
        text = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()
        if not text:
            return
        if self.current:
            self.send({"op": "send", "thread": self.current, "text": text})
        elif self.project:
            self.start_thread(text)
        else:
            self.say("Open a project first", "bad", 4)
            return
        buf.set_text("")

    def start_thread(self, text):
        """A new thread in the project, its first message what you wrote (the agent's own command line)."""
        fd, path = tempfile.mkstemp(prefix="prompt-", suffix=".txt", dir=lib.RUN)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        q = lambda s: "'" + s.replace("'", "'\\''") + "'"
        subprocess.Popen(["sh", "-c", f"{q(AGENTMUX)} project {q(self.project)} && "
                                      f"{q(AGENTMUX)} new-thread {q(self.home_agent)} --prompt-file {q(path)}"],
                         start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        self.say(f"Starting {harness_name(self.home_agent)}…", "ok", 4)

    def stop(self):
        if self.current:
            self.send({"op": "stop", "thread": self.current})

    def details(self):
        if self.current:
            subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "threadgui.py"), self.current],
                             start_new_session=True)

    # ---- the real screen -------------------------------------------------------------------------
    def toggle_term(self):
        if self.stack.get_visible_child_name() == "term":
            self.stop_term()
            self.stack.set_visible_child_name("chat")
        else:
            self.show_term()

    def show_term(self):
        if not self.current:
            return
        self.stop_term()
        env = [f"{k}={v}" for k, v in lib.no_tmux_env().items()] + ["TERM=xterm-256color"]
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, None, lib.AGENTS + ["attach", "-t", f"={self.current}"], env,
                              GLib.SpawnFlags.SEARCH_PATH, None, None, -1, None, self.spawned)
        self.stack.set_visible_child_name("term")
        self.composer.set_visible(False)   # you type into the screen itself
        self.term.grab_focus()

    def spawned(self, _t, pid, _err, *_):
        self.term_child = pid if pid and pid > 0 else None

    def stop_term(self):
        """The screen's client goes (the thread keeps running: it's only a view of it)."""
        self.composer.set_visible(True)
        if self.term_child:
            try:
                os.kill(self.term_child, 15)
            except OSError:
                pass
            self.term_child = None

    # ---- keys ------------------------------------------------------------------------------------
    def key_pressed(self, _c, keyval, _code, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and keyval in (Gdk.KEY_k, Gdk.KEY_f):
            self.search.grab_focus()
        elif ctrl and keyval == Gdk.KEY_n:
            self.new_thread()
        elif ctrl and keyval == Gdk.KEY_t:
            self.toggle_term()
        elif ctrl and keyval == Gdk.KEY_i:
            self.details()
        else:
            return False
        return True


def make():
    return Agents()


def main():
    run(make(), "sami.agentmux-app", (1280, 760), toggle=False)


if __name__ == "__main__":
    main()
