#!/usr/bin/env python3
# agentsgui.py — the agentmux app (in the making: workspace 1 still opens the tmux agentmux). One window, after
# T3 Code: your projects and their threads at the left, the chosen thread's conversation drawn by us (the
# same for every agent: agentchat.py), a box to write to it at the bottom, and the agents' questions as cards
# to answer. Two looks: the Terminal style (square, 1px lines) and Modern (T3 Code's).
#
# The agents run as they always have (their own interactive programs in tmux -L agents): agentmuxd
# (agentmux/daemon.py) reads what they write (transcripts, opencode's database) and types in what you send,
# so to their makers it is you using their own program (MANUAL "Rules agentmux keeps"). Codex threads started
# here run on Codex's own app-server instead. "Terminal" is the thread's real screen, for what only it has
# (/login, its pickers); the project's terminals are a panel under the chat.
#
#   Ctrl+K / Ctrl+F  search threads     Ctrl+N  new thread     Enter  send (Shift+Enter: a new line)
#   Alt+Up / Down  previous / next thread     Ctrl+T  the thread's real screen     Ctrl+`  the project's terminals
#   Ctrl+G  its changes     Ctrl+I  its details     Esc  stop the agent (in the composer)     Ctrl+V  pastes an image too
#   Ctrl+O  open a project     in the composer: /  the agent's commands     @  the project's files
#   Accounts and Settings (the sidebar's foot) are pages of this window: Back or Esc returns
import os, socket, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
import gi
gi.require_version("Vte", "3.91")
from gi.repository import Vte

from gtkkit import Gdk, Gio, GLib, Gtk, Pango, View, box, button, dropdown, label, recolor, run, scrolled, themelib
import agentchat
import agentcomplete
import gtkkit
import client
import lib
import uiframe

MODERN = themelib.style() != themelib.TERMINAL
AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
STATE_GLYPH = {"needs": ("\uf071", "red"), "error": ("\uf00d", "red"), "working": ("\uf110", "green"),
               "done": ("\uf00c", "amber"), "idle": ("\uf111", "dim"), "shell": ("\uf120", "dim")}
FILTERS = [("all", "All threads"), ("needs", "Needs you"), ("working", "Working"), ("done", "Done"),
           ("idle", "Waiting"), ("pinned", "Pinned"), ("subthreads", "Subthreads"), ("worktree", "In a worktree")]
SORTS = [("manual", "Your order"), ("recent", "Newest first"), ("state", "By state"), ("name", "By name")]
STATE_RANK = {"needs": 0, "error": 1, "working": 2, "done": 3, "idle": 4, "shell": 5}
COLUMN = 860   # the chat's widest (T3 Code's reading column): long lines stay readable on a wide screen
SHORT = {"claude": "Claude", "codex": "Codex", "opencode": "opencode", "agy": "agy"}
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
.chat-divider-error { color: #f7768e; }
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
.am-terms { border-top: 1px solid alpha(#3b4261, 0.7); background: #16161e; }
vte-terminal { padding: 4px 10px; }
.am-terms-strip { padding: 2px 8px; border-bottom: 1px solid alpha(#3b4261, 0.7); }
button.am-terms-tab { padding: 2px 10px; color: #565f89; border-bottom: 1px solid transparent; }
button.am-terms-tab.active { color: #c0caf5; border-bottom-color: #6b8fe0; }
.am-queue { margin: 0 24px 6px; }
.am-queue-row { padding: 3px 8px; border-left: 2px solid #565f89; }
.am-queue-glyph { color: #565f89; }
.am-queue-text { color: #a9b1d6; }
.am-closed { margin-top: 28px; min-width: 460px; }
.am-closed-head { color: #565f89; font-size: 12px; margin-bottom: 4px; }
.am-closed-row { padding: 6px 10px; border-top: 1px solid alpha(#3b4261, 0.7); }
.am-pin { color: #565f89; }
row.am-drop { box-shadow: inset 0 2px #6b8fe0; }
.am-working { padding: 4px 24px 8px; }
.am-working-text { color: #565f89; }
.am-thread-age { color: #565f89; font-size: 12px; }
.am-said-needs { color: #f7768e; } .am-said-error { color: #f7768e; }
.am-said-working { color: #9ece6a; } .am-said-done { color: #6b8fe0; }
.am-side-foot { border-top: 1px solid alpha(#3b4261, 0.7); padding: 6px 0 8px; }
button.am-foot { color: #a9b1d6; padding: 3px 8px; }
dropdown.am-model > button { min-width: 0; min-height: 0; padding: 0 4px; background: none; border: none; box-shadow: none;
    color: #a9b1d6; font-size: 12px; }
dropdown.am-model > button:hover { background: #292e42; }
levelbar.am-ctx block.filled { background: #6b8fe0; }
levelbar.am-ctx block.empty { background: #292e42; }
levelbar.am-ctx trough { min-height: 4px; padding: 0; border: none; }
popover.am-complete > contents { padding: 2px; background: #1a1b26; border: 1px solid alpha(#3b4261, 0.7); border-radius: 0; }
.am-complete row { padding: 3px 8px; }
.am-complete-name { color: #c0caf5; font-family: "JetBrainsMono Nerd Font"; }
.am-complete-what { color: #565f89; font-size: 12px; }
togglebutton.am-tree { color: #565f89; padding: 2px 8px; }
togglebutton.am-tree:checked { color: #6b8fe0; }
.am-sub-mark { color: #565f89; }
.am-note { color: #e0af68; font-size: 12px; }
.am-fold { color: #565f89; padding: 4px 18px; font-size: 12px; }
button.am-more { min-height: 18px; min-width: 18px; padding: 0 4px; }
.am-list button.am-more { opacity: 0; }   /* a thread's ⋯: shown on the row you point at or chose */
.am-list row:hover button.am-more, .am-list row:selected button.am-more { opacity: 1; }
button.am-menu-item { padding: 4px 10px; }
"""


def ago(ts):
    s = max(0, time.time() - ts)
    return "now" if s < 60 else f"{int(s // 60)}m" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d"


def harness_name(h):
    return lib.HARNESSES.get(h, (h or "shell",))[0]


def terminal():
    """A terminal view in the panels' font and Tokyo Night's terminal colours (through recolor: the active
    theme's)."""
    t = Vte.Terminal(hexpand=True, vexpand=True)
    t.set_font(Pango.FontDescription("JetBrainsMono Nerd Font 10"))
    rgba = lambda c: (lambda r: (r.parse(recolor(c)), r)[1])(Gdk.RGBA())
    palette = ["#32344a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
               "#444b6a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#c0caf5"]
    t.set_colors(rgba("#c0caf5"), rgba("#16161e"), [rgba(c) for c in palette])
    return t


SHELLS = {"fish", "zsh", "bash", "sh", "tmux"}   # (tmux: a window just made, its shell not started yet)


class Guest:
    """The host an embedded panel (Accounts, Settings) is given: this window's, except that being done with
    it (close()) goes back to the threads instead of closing anything."""

    def __init__(self, host, back):
        self._host, self._back = host, back
        self.view = None   # (not the window's own view: it sets no subtitle)

    def close_view(self):
        self._back()

    def __getattr__(self, name):
        return getattr(self._host, name)


class Terms(Gtk.Box):
    """The project's terminals: its terminals session on the agents server (lib.terms_session, the same
    shells agentmux's terminal list shows), a tab per window and one view attached to it. The shells keep
    running when the panel or the window closes."""

    def __init__(self, project):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["am-terms"])
        self.project, self.session, self.child = project, None, None
        self.tabs = box(False, 2, classes=("am-terms-tabs",))
        self.tabs.set_hexpand(True)
        strip = box(False, 4, self.tabs, button("", self.add, "flat", "am-more", tooltip="A new terminal", icon="\uf067"),
                    classes=("am-terms-strip",))
        self.view = terminal()
        self.view.connect("child-exited", lambda *_: GLib.timeout_add(300, lambda: self.reattach() and False))
        self.append(strip)
        self.append(self.view)

    def open(self):
        path = self.project()
        if not path:
            return
        self.close()
        self.session = lib.terms_session(path)   # made with its first shell if it isn't there
        self.attach()
        self.paint_tabs()

    def attach(self):
        env = [f"{k}={v}" for k, v in lib.no_tmux_env().items()] + ["TERM=xterm-256color"]
        self.view.spawn_async(Vte.PtyFlags.DEFAULT, lib.HOME, lib.AGENTS + ["attach", "-t", f"={self.session}"], env,
                              GLib.SpawnFlags.SEARCH_PATH, None, None, -1, None,
                              lambda _t, pid, *_: setattr(self, "child", pid if pid and pid > 0 else None))
        self.view.grab_focus()

    def reattach(self):
        """Its last shell ended (the session went), or the client was detached: shown again if any remain."""
        self.child = None
        if self.session and self.get_visible() and lib.agents("has-session", "-t", f"={self.session}")[0] == 0:
            self.attach()
        self.paint_tabs()

    def windows(self):
        if not self.session:
            return []
        out = lib.agents("list-windows", "-t", f"={self.session}", "-F",
                         "#{window_index}\t#{window_active}\t#{pane_current_command}\t#{b:pane_current_path}")[1]
        return [line.split("\t") for line in out.splitlines() if line.count("\t") == 3]

    def paint_tabs(self):
        while self.tabs.get_first_child():
            self.tabs.remove(self.tabs.get_first_child())
        for index, active, cmd, folder in self.windows():
            # its folder, or what runs in it when that isn't the shell (a server, a test run)
            what = folder if cmd in SHELLS else f"{cmd} · {folder}"
            tab = button(what, lambda i=index: self.select(i), "flat", "am-terms-tab")
            if active == "1":
                tab.add_css_class("active")
            self.tabs.append(tab)

    def select(self, index):
        lib.agents("select-window", "-t", f"={self.session}:{index}")
        self.paint_tabs()
        self.view.grab_focus()

    def add(self):
        if not self.session:
            return self.open()
        lib.agents("new-window", "-t", f"={self.session}:", "-c", self.project())
        self.paint_tabs()
        self.view.grab_focus()

    def close(self):
        """Only the view goes: the shells keep running."""
        if self.child:
            try:
                os.kill(self.child, 15)
            except OSError:
                pass
            self.child = None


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
        self.all_items, self.first, self.context, self.model, self.ctx_window = [], 0, 0, "", 0   # the items had, from id first on
        self.project = lib.read_state().get("project") or ""
        self.home_agent = "claude"
        view = lib.read_state().get("app_view") or {}
        self.filter, self.sort = view.get("filter", "all"), view.get("sort", "manual")
        self.unfolded = set()   # projects whose snoozed / shelved threads are shown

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
            self.context, self.model, self.ctx_window = m.get("context", 0), m.get("model", ""), m.get("window", 0)
            self.paint_chat()
        elif ev == "earlier" and m.get("thread") == self.current:
            self.all_items, self.first = m["items"] + self.all_items, m.get("first", 0)
            self.stick = False
            self.paint_chat(keep_place=True)
        elif ev == "items" and m.get("thread") == self.current:
            near_end = self.at_end()
            self.context, self.model = m.get("context", self.context), m.get("model", self.model)
            self.ctx_window = m.get("window", self.ctx_window)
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
            self.paint_head()
        elif ev == "asked":
            self.asks.pop(m.get("id"), None)
            self.paint_asks()
            self.paint_side()
            self.paint_head()
        elif ev == "models":
            self.got_models(m)
        elif ev == "created":
            if m.get("error"):
                self.say(f"Not started: {m['error']}", "bad", 8)
            elif m.get("thread"):
                self.open_thread(m["thread"])
        elif ev == "sent" and m.get("queued"):
            self.say("Queued: it's sent when this turn ends", "ok", 4)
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
        top.append(button("", self.toggle_terms, "flat", tooltip="The project's terminals (Ctrl+`)", icon="\uf489"))
        top.append(button("", self.new_thread, "flat", tooltip="New thread (Ctrl+N)", icon="\uf067"))
        picks = box(False, 6, dropdown(FILTERS, self.filter, lambda v: self.set_view(filter=v)),
                    dropdown(SORTS, self.sort, lambda v: self.set_view(sort=v)), classes=("am-picks",))
        picks.set_homogeneous(True)
        foot = box(False, 2, button("Open project", self.open_project, "flat", "am-foot", icon="\uf07c",
                                    tooltip="Open a folder as a project (Ctrl+O)"),
                   classes=("am-side-foot",))
        foot.get_first_child().set_hexpand(True)
        foot.get_first_child().set_halign(Gtk.Align.START)
        foot.append(button("", self.accounts, "flat", "am-foot", tooltip="Accounts and their limits", icon="\uf2bd"))
        foot.append(button("", self.settings, "flat", "am-foot", tooltip="agentmux's settings", icon="\uf013"))
        side = box(True, 8, top, self.search, picks, scrolled(self.side_list), foot, classes=("am-side",))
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
        self.diff_btn = button("Changes", self.changes, "flat", tooltip="What it changed, per turn (Ctrl+G)", icon="\uf440")
        # the model (a picker where the agent takes one from here), how full its context is, the account's limits
        self.model_slot = box(False, 0)
        self.ctx_bar = Gtk.LevelBar(min_value=0, max_value=1, css_classes=["am-ctx"], valign=Gtk.Align.CENTER)
        self.ctx_bar.set_size_request(54, -1)
        self.ctx_label = label("", "am-sub")
        self.ctx = box(False, 6, self.ctx_bar, self.ctx_label)
        self.usage_label = label("", "am-sub")
        self.usage_seen = {}
        self.head_sub.set_hexpand(False)
        meta = box(False, 10, self.head_sub, self.model_slot, self.ctx, self.usage_label)
        meta.set_halign(Gtk.Align.START)
        self.head = box(False, 10, box(True, 2, self.head_title, meta), self.stop_btn, self.diff_btn,
                        self.term_btn, details,
                        classes=("am-head",))
        self.head.get_first_child().set_hexpand(True)

        self.chat = box(True, 0, classes=("chat",))
        self.chat_scroll = scrolled(agentchat.Clamp(self.chat, COLUMN))
        # kept at the newest message while you're there (it grows as the agent works); scrolled up, it stays put
        self.stick = True
        adj = self.chat_scroll.get_vadjustment()
        # grown while you're at the end: follow it — once the layout is done, a value set while the chat is
        # being sized doesn't move it (the chat opened at its top)
        self.end_tick = 0
        adj.connect("changed", self.grew)
        self.keep_from_end = None   # "Show earlier": the place to keep, as distance from the end
        adj.connect("value-changed", lambda a: setattr(self, "stick", a.get_value() + a.get_page_size() >= a.get_upper() - 60))
        self.term = terminal()
        self.term.add_css_class("am-term")
        self.term_child = None
        self.stack = Gtk.Stack(hexpand=True, vexpand=True)
        self.stack.add_named(self.chat_scroll, "chat")
        self.stack.add_named(self.term, "term")
        self.stack.add_named(self.build_home(), "home")
        self.ask_box = box(True, 0)
        # while the agent works: a line saying so, with how long (since this window saw it start)
        self.spin = Gtk.Spinner()
        self.working_label = label("Working…", "am-working-text")
        self.working = box(False, 8, self.spin, self.working_label, classes=("am-working",))
        self.working.set_visible(False)
        self.work_since, self.work_tick = {}, 0
        self.queue_box = box(True, 2, classes=("am-queue",))   # your messages waiting for the turn to end
        self.composer = self.build_composer()
        # the project's terminals, under the chat (Ctrl+`): its height dragged on the line between
        self.terms = Terms(lambda: self.project)
        self.pages, self.page, self.page_tick, self.page_from = {}, None, 0, None   # Accounts, Settings
        self.page_css = set()
        self.body = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, start_child=self.stack, end_child=self.terms,
                              resize_start_child=True, shrink_end_child=False, vexpand=True)
        self.terms.set_visible(False)
        # the questions, the queue and the box to write in share the chat's column
        self.main = box(True, 0, self.head, self.body, agentchat.Clamp(self.working, COLUMN),
                        agentchat.Clamp(self.ask_box, COLUMN),
                        agentchat.Clamp(self.queue_box, COLUMN), agentchat.Clamp(self.composer, COLUMN),
                        classes=("am-main",))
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
        drop = Gtk.DropTarget.new(Gdk.FileList, Gdk.DragAction.COPY)   # files dropped in: their paths
        drop.connect("drop", lambda _d, files, *_: self.attach([f.get_path() for f in files.get_files()]) or True)
        self.text.add_controller(drop)
        # a new thread's agent, its account (for the agents that have several) and whether it gets a worktree
        self.agent_pick = dropdown(lib.installed_harnesses(), self.home_agent, self.agent_picked)
        self.account_slot = box(False, 0)
        self.home_account = None
        self.tree_pick = Gtk.ToggleButton(label="Worktree", css_classes=["flat", "am-tree"],
                                          tooltip_text="In a git worktree of its own (its own branch)")
        self.tree_pick.connect("toggled", lambda b: b.set_label("\u2713 Worktree" if b.get_active() else "Worktree"))
        self.home_opts = box(False, 6, self.agent_pick, self.account_slot, self.tree_pick)
        self.send_btn = button("Send", self.send_text, "primary", icon="\uf1d8")
        self.composer_hint = label("Enter sends · Shift+Enter a new line", "composer-hint")
        self.composer_hint.set_hexpand(True)
        wrap.append(self.text)
        clip = button("", self.pick_files, "flat", "am-more", tooltip="Attach files or images (or paste one: Ctrl+V)",
                      icon="\uf0c6")
        wrap.append(box(False, 8, clip, self.home_opts, self.composer_hint, self.send_btn))
        self.agent_picked(self.home_agent)
        self.complete = agentcomplete.Completer(self.text, wrap, self.complete_context)
        return wrap

    def hint(self, text):
        """The composer's keys: written under it in the Terminal look; Modern keeps the box bare (as T3
        Code's) and says them in its tooltip."""
        self.composer_hint.set_text("" if MODERN else text)
        self.text.set_tooltip_text(text if MODERN else None)

    def complete_context(self):
        """(agent, project, its account's folder) for the composer's / and @ suggestions."""
        t = self.thread()
        harness = t["harness"] if t else self.home_agent
        account = (t or {}).get("account") or self.home_account or "main"
        folder = lib.account_dir(harness, account) if harness == "claude" and account != "main" else None
        return harness, (t or {}).get("project") or self.project, folder

    def agent_picked(self, harness):
        self.home_agent = harness
        while self.account_slot.get_first_child():
            self.account_slot.remove(self.account_slot.get_first_child())
        names = lib.accounts(harness)
        self.home_account = lib.default_account(harness)
        if len(names) > 1:
            self.account_slot.append(dropdown([(a, lib.account_label(harness, a)) for a in names], self.home_account,
                                              lambda v: setattr(self, "home_account", v)))

    def build_home(self):
        self.home_title = label("", "am-home-title")
        self.home_sub = label("Write the first message below; it starts a new thread.", "am-sub")
        self.closed = box(True, 2, classes=("am-closed",))   # the project's closed threads, to reopen
        page = box(True, 8, self.home_title, self.home_sub, self.closed)
        page.set_valign(Gtk.Align.CENTER)
        page.set_halign(Gtk.Align.CENTER)
        return page

    def paint_closed(self):
        """The project's closed threads (agentmux's archive, newest first): each reopens its conversation."""
        while self.closed.get_first_child():
            self.closed.remove(self.closed.get_first_child())
        items = lib.archived(self.project)[:6] if self.project else []
        self.closed.set_visible(bool(items))
        if not items:
            return
        self.closed.append(label("Closed threads", "am-closed-head"))
        for a in items:
            what = f"{harness_name(a['harness'])} · closed {ago(a.get('closed', 0))}"
            row = box(False, 10, box(True, 1, label(a.get("title") or "Untitled thread", "am-thread-title", ellipsize=True),
                                     label(what, "am-thread-sub")),
                      classes=("am-closed-row",))
            row.get_first_child().set_hexpand(True)
            row.append(button("Reopen", lambda sid=a["id"]: self.reopen(sid), "flat"))
            self.closed.append(row)

    def reopen(self, sid):
        """Back as a thread, by agentmux itself (in its project, on its account and worktree)."""
        subprocess.Popen([AGENTMUX, "reopen", sid], start_new_session=True, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
        self.say("Reopening…", "ok", 4)
        GLib.timeout_add(600, lambda: self.paint_closed() and False)

    # ---- the left: projects and threads ----------------------------------------------------------
    def searched(self, text):
        self.query = text.strip().lower()
        self.paint_side()

    def set_view(self, **kw):
        """The filter or the sort, kept for next time (state "app_view")."""
        for k, v in kw.items():
            setattr(self, k, v)
        lib.update_state(app_view={"filter": self.filter, "sort": self.sort})
        self.paint_side()

    def matches(self, t):
        f = self.filter
        if f in STATE_RANK and t["state"] != f or f == "pinned" and t.get("group") != 0 \
                or f == "subthreads" and not t.get("parent") or f == "worktree" and not t.get("worktree"):
            return False
        if not self.query:
            return True
        hay = f"{t['title']} {t.get('note', '')} {lib.project_name(t['project'])} {harness_name(t['harness'])} {t['name']}".lower()
        return all(w in hay for w in self.query.split())

    def sorted_threads(self, ts):
        if self.sort == "recent":
            ts = sorted(ts, key=lambda t: -t["created"])
        elif self.sort == "state":
            ts = sorted(ts, key=lambda t: STATE_RANK.get(t["state"], 9))
        if self.sort == "name":
            ts = sorted(ts, key=lambda t: (t["title"] or t["name"]).lower())
        return self.nested(ts)   # else agentmuxd's order: pinned first, then as you placed them (lib.ordered)

    @staticmethod
    def nested(ts):
        """Each subthread right under the thread that handed it its task (in the same order otherwise)."""
        names = {t["name"] for t in ts}
        kids = {}
        for t in ts:
            if t.get("parent") in names:
                kids.setdefault(t["parent"], []).append(t)
        out = []
        def put(t, depth):
            t["depth"] = depth
            out.append(t)
            for k in kids.get(t["name"], []):
                put(k, depth + 1)
        for t in ts:
            if t.get("parent") not in names:
                put(t, 0)
        return out

    def paint_side(self):
        lst = self.side_list
        while lst.get_first_child():
            lst.remove(lst.get_first_child())
        self.rows = {}
        asked = {a["thread"] for a in self.asks.values()}
        narrowed = bool(self.query) or self.filter != "all"
        for p in self.projects:
            ts = self.sorted_threads([t for t in self.threads if t["project"] == p and t["kind"] == "agent"
                                      and self.matches(t)])
            if narrowed and not ts:
                continue
            # snoozed and shelved ones fold away (the shown one never), unless you're looking for them
            folded = [] if narrowed or p in self.unfolded else \
                [t for t in ts if t.get("group", 1) >= 3 and t["name"] != self.current]
            head = box(False, 6, label(lib.project_name(p), "am-project", ellipsize=True),
                       label(str(len(ts)) if ts else "", "am-project-count"))
            head.get_first_child().set_hexpand(True)
            held = []   # (the menu opens under the button itself)
            more = button("", lambda p=p, h=held: self.project_menu(p, h[0]), "flat", "am-more", tooltip="More",
                          icon="\uf141")
            held.append(more)
            head.append(more)
            row = Gtk.ListBoxRow(child=head, css_classes=["am-project-row"])
            click = Gtk.GestureClick(button=3)
            click.connect("pressed", lambda *_, p=p, b=more: self.project_menu(p, b))
            row.add_controller(click)
            self.draggable(row, f"project\t{p}")
            row.project, row.thread, row.fold = p, None, None
            lst.append(row)
            if p == self.project and not self.current:
                lst.select_row(row)
            for t in ts:
                if t in folded:
                    continue
                r = self.thread_row(t, t["name"] in asked)
                r.project, r.thread, r.fold = p, t["name"], None
                lst.append(r)
                self.rows[t["name"]] = r
                if t["name"] == self.current:
                    lst.select_row(r)
            if folded or p in self.unfolded and any(t.get("group", 1) >= 3 for t in ts) and not narrowed:
                n = sum(1 for t in ts if t.get("group", 1) >= 3)
                word = "Hide snoozed and shelved" if p in self.unfolded else f"{n} snoozed or shelved"
                r = Gtk.ListBoxRow(child=label(word, "am-fold"), css_classes=["am-fold-row"])
                r.project, r.thread, r.fold = p, None, True
                lst.append(r)

    def thread_row(self, t, asked):
        """One line, as T3 Code's: its state, title, agent and age. A second only when there's something to
        see: it's working, needs you, failed or finished; your note; what's queued for it."""
        state = "needs" if asked else t["state"]
        glyph, colour = STATE_GLYPH.get(state, STATE_GLYPH["idle"])
        title = t["title"] or f"#{t['name'].rsplit(lib.SEP, 1)[-1]} {harness_name(t['harness'])}"
        line = box(False, 8, label(glyph, colour, "am-state"), label(title, "am-thread-title", ellipsize=True))
        line.get_last_child().set_hexpand(True)
        if t.get("group") == 0:
            line.append(label("\uf08d", "am-pin"))
        line.append(label(f"{SHORT.get(t['harness'], t['harness'])} · {ago(t['created'])}", "am-thread-age"))
        more = button("", lambda: self.thread_menu(t, more), "flat", "am-more", tooltip="More", icon="\uf141")
        line.append(more)
        lines = [line]
        said = [STATE_WORD[state]] if state in ("working", "needs", "error", "done") else []
        if t.get("parent") and not t.get("depth"):
            said.append("subthread")
        if t.get("queue"):
            said.append(f"{len(t['queue'])} queued")
        if said:
            lines.append(label(" · ".join(said), "am-thread-sub", f"am-said-{state}", ellipsize=True))
        if t.get("note"):
            lines.append(label("\u270e " + t["note"], "am-note", ellipsize=True))
        for extra in lines[1:]:   # under the title, not the state glyph
            extra.set_margin_start(20)
        inner = box(True, 1, *lines, classes=("am-thread",))
        if t.get("depth"):   # a subthread: under its thread, indented
            inner.set_margin_start(16 * min(t["depth"], 3))
            lines[0].prepend(label("\u21b3", "am-sub-mark"))
        r = Gtk.ListBoxRow(child=inner, tooltip_text=f"{harness_name(t['harness'])} · {STATE_WORD.get(state, state)}")
        self.draggable(r, f"thread\t{t['name']}")
        click = Gtk.GestureClick(button=3)   # right-click: the same menu
        click.connect("pressed", lambda *_: self.thread_menu(t, more))
        r.add_controller(click)
        return r

    def draggable(self, row, what):
        """Dragged onto another row of its kind (a project onto a project, a thread onto a thread of the same
        project), it takes that one's place: agentmux's own order, as Move up / down."""
        src = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        src.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(what))
        src.connect("drag-begin", lambda s, d: s.set_icon(Gtk.WidgetPaintable.new(row), 20, 12))
        row.add_controller(src)
        drop = Gtk.DropTarget.new(str, Gdk.DragAction.MOVE)
        drop.connect("enter", lambda *_: (row.add_css_class("am-drop"), Gdk.DragAction.MOVE)[1])
        drop.connect("leave", lambda *_: row.remove_css_class("am-drop"))
        drop.connect("drop", lambda _d, value, *_: (row.remove_css_class("am-drop"), self.dropped(value, what))[1])
        row.add_controller(drop)

    def dropped(self, moved, onto):
        kind, name = moved.split("\t", 1)
        kind_to, target = onto.split("\t", 1)
        if kind != kind_to or name == target:
            return False
        if kind == "project":
            projects = list(self.projects)
            lib.move_item("order", projects, name, projects.index(target))
            return True
        by = {t["name"]: t for t in self.threads}
        if name not in by or target not in by or by[name]["project"] != by[target]["project"]:
            return False   # a thread stays in its project
        among = [t["name"] for t in self.threads if t["project"] == by[name]["project"] and t["kind"] == "agent"]
        lib.move_item("thread_order", among, name, among.index(target), keep=set(by))
        return True

    def menu(self, anchor, items):
        """A small menu under anchor: [(glyph, text, fn)]."""
        pop = Gtk.Popover(css_classes=["am-menu"])
        def act(fn):
            def run_():
                pop.popdown()
                fn()
            return run_
        pop.set_child(box(True, 0, *[button(text, act(fn), "flat", "am-menu-item", icon=g) for g, text, fn in items]))
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def project_menu(self, path, anchor):
        projects = list(self.projects)
        i = projects.index(path) if path in projects else 0
        def new_here():
            self.project = path
            self.new_thread()
        def terms_here():
            self.project = path
            if not self.terms.get_visible():
                self.toggle_terms()
            else:
                self.terms.open()
        items = [("\uf067", "New thread here", new_here), ("\uf489", "Its terminals", terms_here)]
        if i > 0:
            items.append(("\uf062", "Move up", lambda: self.move_project(path, i - 1)))
        if i < len(projects) - 1:
            items.append(("\uf063", "Move down", lambda: self.move_project(path, i + 1)))
        items.append(("\uf00d", "Close project…", lambda: self.close_project(path)))
        self.menu(anchor, items)

    def move_project(self, path, to):
        lib.move_item("order", list(self.projects), path, to)

    def move_thread(self, name, by):
        """Up or down among its project's threads (agentmux's own order: state "thread_order")."""
        t = next((t for t in self.threads if t["name"] == name), None)
        if not t:
            return
        among = [x["name"] for x in self.threads if x["project"] == t["project"] and x["kind"] == "agent"]
        lib.move_item("thread_order", among, name, among.index(name) + by, keep={x["name"] for x in self.threads})

    def close_project(self, path):
        """Its threads and terminals end (agentmux close-project; a VS Code kitty's thread stays), the
        app's own (Codex) ones leave the list; asked first."""
        n = sum(1 for t in self.threads if t["project"] == path and t["kind"] == "agent")
        d = Gtk.AlertDialog(message=f"Close {lib.project_name(path)}?",
                            detail=f"Its {n} thread{'s' if n != 1 else ''} and its terminals stop. Their conversations "
                                   "are kept." if n else "It leaves the list.",
                            buttons=["Cancel", "Close project"], cancel_button=0, default_button=0)
        def done(dlg, res):
            try:
                if dlg.choose_finish(res) != 1:
                    return
            except GLib.Error:
                return
            for t in self.threads:
                if t["project"] == path and t.get("app"):
                    self.send({"op": "close", "thread": t["name"]})
            subprocess.Popen([AGENTMUX, "close-project", path], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if self.project == path:
                self.project = next((p for p in self.projects if p != path), None)
                self.show_home()
        d.choose(self.main.get_root(), None, done)

    def thread_menu(self, t, anchor):
        """What you can do with a thread: name it, note, pin, snooze, shelve, details, its screen, close it."""
        pop = Gtk.Popover(css_classes=["am-menu"])
        name = t["name"]
        def act(fn):
            def run_():
                pop.popdown()
                fn()
            return run_
        agentmux = lambda *a: subprocess.Popen([AGENTMUX, *a], start_new_session=True, stdout=subprocess.DEVNULL,
                                               stderr=subprocess.DEVNULL)
        picker = lambda kind: subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentpickgui.py"),
                                                kind, name], start_new_session=True)
        items = [("\uf044", "Rename", lambda: picker("rename")),
                 ("\U000f082e", "Note", lambda: picker("note")),
                 ("\uf08d", "Unpin" if t.get("group") == 0 else "Pin", lambda: agentmux("mark", "pin", name)),
                 ("\uf186", "Snooze (30 min, 2 h, tomorrow)", lambda: agentmux("mark", "snooze", name)),
                 ("\uf187", "Back in the list" if t.get("group") == 4 else "Shelve", lambda: agentmux("mark", "shelve", name)),
                 ("\uf05a", "Details", lambda: self.details_of(name)),
                 ("\uf062", "Move up", lambda: self.move_thread(name, -1)),
                 ("\uf063", "Move down", lambda: self.move_thread(name, 1)),
                 *([] if t.get("app") else [("\uf120", "Show its screen", lambda: (self.open_thread(name), self.show_term())),
                                            ("\uf2d0", "Open in kitty", lambda: self.in_kitty(name))]),
                 ("\uf00d", "Close thread…", lambda: self.close_thread(t))]
        pop.set_child(box(True, 0, *[button(text, act(fn), "flat", "am-menu-item", icon=g) for g, text, fn in items]))
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def close_thread(self, t):
        """Its agent ends (asked first); the conversation stays in Archived to reopen."""
        title = t["title"] or t["name"]
        d = Gtk.AlertDialog(message=f"Close {title}?", detail="Its agent stops. The conversation is kept: "
                                                              "reopen it from the project's closed threads.",
                            buttons=["Cancel", "Close thread"], cancel_button=0, default_button=0)
        def done(dlg, res):
            try:
                if dlg.choose_finish(res) == 1 and t.get("app"):
                    self.send({"op": "close", "thread": t["name"]})
                    if self.current == t["name"]:
                        self.show_home()
                elif dlg.choose_finish(res) == 1:
                    lib.forget_thread(t["name"])
                    lib.agents("kill-session", "-t", f"={t['name']}")
                    if self.current == t["name"]:
                        self.show_home()
            except GLib.Error:
                pass
        d.choose(self.main.get_root(), None, done)

    def picked(self, row):
        if row.project != self.project and self.terms.get_visible():
            GLib.idle_add(lambda: self.terms.open() and False)
        self.project = row.project
        if row.fold:
            self.unfolded ^= {row.project}
            self.paint_side()
        elif row.thread:
            self.open_thread(row.thread)
        else:
            self.show_home()

    def thread(self):
        return next((t for t in self.threads if t["name"] == self.current), None)

    # ---- the middle: a thread ----------------------------------------------------------------------
    def open_thread(self, name):
        self.page_done()
        if self.current and self.current != name:
            self.send({"op": "unwatch", "thread": self.current})
        self.current = name
        t = next((t for t in self.threads if t["name"] == name), None)
        if t and t["project"] != self.project:   # its project is the window's (the terminals, New thread)
            self.project = t["project"]
            if self.terms.get_visible():
                self.terms.open()
        if name in self.rows and self.side_list.get_selected_row() is not self.rows[name]:
            self.side_list.select_row(self.rows[name])
        self.all_items, self.items = [], {}
        self.stop_term()
        self.stack.set_visible_child_name("chat")
        self.clear_chat()
        self.watch(name)
        self.paint_head()
        self.paint_asks()
        self.home_opts.set_visible(False)
        self.hint("Enter sends · Shift+Enter a new line · Esc stops the agent")
        self.text.grab_focus()

    def watch(self, name):
        self.send({"op": "watch", "thread": name})

    def show_home(self):
        self.page_done()
        if self.current:
            self.send({"op": "unwatch", "thread": self.current})
        self.current = None
        self.stop_term()
        self.stack.set_visible_child_name("home")
        self.home_title.set_text(f"New thread in {lib.project_name(self.project)}" if self.project else "No project yet")
        self.paint_closed()
        self.head.set_visible(False)
        self.home_opts.set_visible(True)
        self.hint("Enter starts it · Shift+Enter a new line")
        self.paint_asks()

    def new_thread(self):
        self.show_home()
        self.paint_side()
        self.text.grab_focus()

    def paint_queue(self):
        while self.queue_box.get_first_child():
            self.queue_box.remove(self.queue_box.get_first_child())
        t = self.thread()
        items = (t or {}).get("queue") or []
        self.queue_box.set_visible(bool(items))
        for n, text in enumerate(items):
            row = box(False, 8, label("\uf017", "am-queue-glyph"), label(" ".join(text.split()), "am-queue-text", ellipsize=True),
                      classes=("am-queue-row",))
            row.get_last_child().set_hexpand(True)
            row.append(button("", lambda n=n: self.unqueue(n), "flat", "am-more", tooltip="Don't send it", icon="\uf00d"))
            self.queue_box.append(row)

    def unqueue(self, n):
        """A queued message taken back (agentmux's queue: sent when the thread's turn ends)."""
        name = self.current
        items = lib.queued(name)
        if 0 <= n < len(items):
            del items[n]
            lib.set_queue(name, items)
            t = self.thread()
            if t:
                t["queue"] = items
            self.paint_queue()

    def paint_head(self):
        t = self.thread()
        self.paint_queue()
        self.head.set_visible(bool(t))
        if not t:
            self.working.set_visible(False)
            return
        self.head_title.set_text(t["title"] or t["name"])
        self.term_btn.set_visible(not t.get("app"))   # an app thread (Codex) has no screen of its own here
        self.diff_btn.set_visible(True)   # (an app thread's checkpoints: agentmuxd makes them as its turns start)
        bits = [harness_name(t["harness"])]
        if t["harness"] in lib.ACCOUNT_AGENTS:
            bits.append(lib.account_label(t["harness"], t["account"]))
        state = "needs" if any(a["thread"] == t["name"] for a in self.asks.values()) else t["state"]
        bits.append(STATE_WORD.get(state, state))
        self.head_sub.set_text(" · ".join(bits))
        self.paint_model(t)
        window = self.ctx_window or (lib.claude_window(self.model) if t["harness"] == "claude" else 0)
        self.ctx.set_visible(bool(self.context and window))
        if self.context and window:
            used = min(1.0, self.context / window)
            self.ctx_bar.set_value(used)
            self.ctx_label.set_text(f"{round(100 * used)}% context")
            self.ctx.set_tooltip_text(f"Context: {self.context:,} of {window:,} tokens")
        self.paint_usage(t)
        self.paint_working(t)
        self.stop_btn.set_visible(t["state"] == "working")

    CLAUDE_MODELS = [("opus", "Opus"), ("sonnet", "Sonnet"), ("haiku", "Haiku")]

    def paint_model(self, t):
        """Claude: a picker that types /model <name> into it (as you would); a Codex app thread: its
        app-server's models, used from your next message; the others: the model's name."""
        key = (t["name"], self.model, t["harness"])
        if getattr(self, "model_key", None) == key:
            return
        self.model_key = key
        while self.model_slot.get_first_child():
            self.model_slot.remove(self.model_slot.get_first_child())
        shown = lib.pretty_model(self.model) if self.model else ""
        if t["harness"] == "claude" and not t.get("app"):
            now = next((a for a, _ in self.CLAUDE_MODELS if a in (self.model or "")), "")
            opts = ([] if now else [("", shown or "Model")]) + self.CLAUDE_MODELS
            pick = dropdown(opts, now, lambda v: v and self.send(
                {"op": "send", "thread": self.current, "text": f"/model {v}"}))
            pick.add_css_class("am-model")
            pick.set_hexpand(False)   # (its list would stretch it)
            self.model_slot.append(pick)
        elif t.get("app") and t["harness"] == "codex":
            self.send({"op": "models", "thread": t["name"]})
            self.model_slot.append(label(shown, "am-sub"))
        elif shown:
            self.model_slot.append(label(shown, "am-sub"))

    def got_models(self, m):
        if m.get("thread") != self.current or not m.get("models"):
            return
        while self.model_slot.get_first_child():
            self.model_slot.remove(self.model_slot.get_first_child())
        opts = [(i, n) for i, n in m["models"]]
        if self.model and self.model not in dict(opts):
            opts.insert(0, (self.model, self.model))
        pick = dropdown(opts, self.model or opts[0][0], lambda v: self.send(
            {"op": "model", "thread": self.current, "model": v}))
        pick.add_css_class("am-model")
        pick.set_hexpand(False)   # (its list would stretch it)
        self.model_slot.append(pick)

    def paint_working(self, t):
        on = t["state"] == "working" and self.stack.get_visible_child_name() == "chat"
        if t["state"] == "working":
            self.work_since.setdefault(t["name"], time.time())
        else:
            self.work_since.pop(t["name"], None)
        self.working.set_visible(on)
        self.spin.set_spinning(on)
        if on and not self.work_tick:
            self.work_tick = GLib.timeout_add_seconds(1, self.tick_working)
        self.tick_working(again=False)

    def tick_working(self, again=True):
        t = self.thread()
        if not t or not self.working.get_visible():
            self.work_tick = 0
            return False
        secs = int(time.time() - self.work_since.get(t["name"], time.time()))
        self.working_label.set_text(f"Working… {secs // 60}m {secs % 60:02d}s" if secs >= 60 else
                                    f"Working… {secs}s" if secs else "Working…")
        return again

    def paint_usage(self, t):
        """The account's fullest limit window (what the agents wrote last: no asking their servers),
        read again at most once a minute."""
        if t["harness"] not in lib.ACCOUNT_AGENTS:
            return self.usage_label.set_visible(False)
        key = (t["harness"], t["account"] or "main")
        at, text, tip = self.usage_seen.get(key, (0, "", ""))
        if time.time() - at > 60:
            try:
                wins = lib.account_usage(*key).get("windows") or []
            except Exception:
                wins = []
            top = max(wins, key=lambda w: w[1] or 0, default=None)
            text = f"{top[0]} {round(top[1])}% used" if top and top[1] is not None else ""
            tip = "\n".join(f"{w[0]}: {round(w[1] or 0)}%" for w in wins)
            self.usage_seen[key] = (time.time(), text, tip)
        self.usage_label.set_visible(bool(text))
        self.usage_label.set_text(text)
        self.usage_label.set_tooltip_text(tip or None)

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
        if keep_place:   # once the earlier messages have their height (they take a few frames)
            self.keep_from_end = from_end
        if not self.all_items:
            self.chat.append(label("Nothing said yet in this thread.", "am-sub"))
        self.paint_head()
        if self.stick:
            self.end_soon()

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

    def grew(self, adj):
        if self.keep_from_end is not None and adj.get_upper() > self.keep_from_end + 1:
            keep = self.keep_from_end
            # after this layout pass (a value set inside it doesn't move the view)
            GLib.idle_add(lambda: adj.set_value(adj.get_upper() - keep) and False, priority=GLib.PRIORITY_LOW)
            if adj.get_upper() - keep > adj.get_page_size():   # all of them in: done
                GLib.timeout_add(1500, lambda: setattr(self, "keep_from_end", None) or False)
        elif self.stick:
            self.end_soon()

    def end_soon(self):
        if not self.end_tick:
            def later():
                self.end_tick = 0
                if self.stick:
                    self.scroll_end()
                return False
            self.end_tick = GLib.idle_add(later, priority=GLib.PRIORITY_LOW)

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
    def attach(self, paths):
        """Files go in as their paths (each agent reads an image or a file it's given by path)."""
        paths = [p for p in paths if p]
        if not paths:
            return
        buf = self.text.get_buffer()
        at = buf.get_iter_at_mark(buf.get_insert())
        before = buf.get_text(buf.get_start_iter(), at, False)
        quoted = [f"'{p}'" if " " in p else p for p in paths]
        buf.insert(at, ("" if not before or before[-1].isspace() else " ") + " ".join(quoted) + " ")
        self.text.grab_focus()

    def pick_files(self):
        d = Gtk.FileDialog(title="Attach", initial_folder=Gio.File.new_for_path(self.project or lib.HOME))
        def done(dlg, res):
            try:
                files = dlg.open_multiple_finish(res)
            except GLib.Error:
                return
            self.attach([files.get_item(i).get_path() for i in range(files.get_n_items())])
        d.open_multiple(self.main.get_root(), None, done)

    def paste_image(self):
        """An image on the clipboard (a screenshot): saved where only you can read it, for the session,
        and attached by its path. False when the clipboard holds no image (Ctrl+V pastes text as usual)."""
        clip = self.main.get_clipboard()
        formats = clip.get_formats()
        if not formats.contain_gtype(Gdk.Texture) or formats.contain_mime_type("text/plain"):
            return False
        def got(cb, res):
            try:
                texture = cb.read_texture_finish(res)
            except GLib.Error:
                return
            folder = os.path.join(lib.RUN, "pasted")
            os.makedirs(folder, mode=0o700, exist_ok=True)
            path = os.path.join(folder, time.strftime("paste-%Y%m%d-%H%M%S.png"))
            texture.save_to_png(path)
            self.attach([path])
        clip.read_texture_async(None, got)
        return True

    def composer_key(self, _c, keyval, _code, state):
        if self.complete.key(keyval):
            return True
        if keyval == Gdk.KEY_v and state & Gdk.ModifierType.CONTROL_MASK and self.paste_image():
            return True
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
        """A new thread in the project, its first message what you wrote (agentmuxd starts it: Codex through
        its app-server, the others as their own program in tmux)."""
        self.send({"op": "new", "harness": self.home_agent, "project": self.project, "text": text,
                   "account": self.home_account, "worktree": self.tree_pick.get_active()})
        self.tree_pick.set_active(False)
        self.say(f"Starting {harness_name(self.home_agent)}…", "ok", 4)

    def stop(self):
        if self.current:
            self.send({"op": "stop", "thread": self.current})

    def details(self):
        if self.current:
            self.details_of(self.current)

    def open_project(self):
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "agentpickgui.py"), "project"],
                         start_new_session=True)

    def accounts(self):
        """The Accounts panel as a page of this window (the same view agentmux's popup shows)."""
        import agentpickgui
        # made again each time: it's about the thread shown ("this thread", Enter moves it to an account)
        self.show_page("accounts", lambda: agentpickgui.Account(self.page_from or self.current or ""), "Accounts",
                       fresh=True)

    def settings(self):
        import agentmuxgui
        self.show_page("settings", agentmuxgui.make, "Settings")

    def show_page(self, name, make_view, title, fresh=False):
        """Another panel's view as a page here, with a way back: built once, its CSS added (its own and the
        style's panels/<its module>.css, scoped to its classes), refreshed on its timer only while shown."""
        if not self.page:   # where Back goes
            self.page_from = self.current
        if fresh and name in self.pages and self.page != name:
            self.stack.remove(self.stack.get_child_by_name(name))
            del self.pages[name]
        if name not in self.pages:
            view = make_view()
            view.host = Guest(self.host, self.leave_page)
            module = gtkkit.panel_module(view)
            if module not in self.page_css:   # once per panel, also when its page is made again
                css = Gtk.CssProvider()
                css.load_from_string(recolor(view.css + (themelib.style_text(f"panels/{module}.css") or "")))
                Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), css,
                                                          Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1)
                self.page_css.add(module)
            extra = view.header_extra()   # (asked before build(), as its own window does: build may use them)
            content = view.build()
            content.set_vexpand(True)
            back = button("Back", self.leave_page, "flat", tooltip="Back to the threads (Esc)", icon="\uf060")
            name_lbl = label(title, "am-title")
            name_lbl.set_hexpand(True)
            head = box(False, 10, back, name_lbl, *extra, classes=("am-head", "am-page-head"))
            self.stack.add_named(box(True, 0, head, content, classes=("am-page",)), name)
            self.pages[name] = view
        view = self.pages[name]
        if not self.page:   # the thread unwatched meanwhile (its events would paint over this)
            if self.current:
                self.send({"op": "unwatch", "thread": self.current})
            self.current = None
        self.page = name
        self.stop_term()
        self.stack.set_visible_child_name(name)
        for w in (self.head, self.composer, self.working, self.queue_box, self.ask_box):
            w.set_visible(False)
        view.refresh()
        if self.page_tick:
            GLib.source_remove(self.page_tick)
            self.page_tick = 0
        if view.interval:
            self.page_tick = GLib.timeout_add(int(view.interval * 1000), self.tick_page)

    def tick_page(self):
        view = self.pages.get(self.page)
        if not view:
            self.page_tick = 0
            return False
        view.refresh()
        return True

    def leave_page(self):
        """Back where you were: the thread, or the project's home."""
        name = self.page_from
        if name and any(t["name"] == name for t in self.threads):
            self.open_thread(name)
        else:
            self.show_home()

    def page_done(self):
        """Something else takes the middle (a thread, home): the page stops, the chat's parts come back."""
        if not self.page:
            return
        if self.page_tick:
            GLib.source_remove(self.page_tick)
            self.page_tick = 0
        self.page = self.page_from = None
        self.ask_box.set_visible(True)
        self.composer.set_visible(True)

    def changes(self):
        """agentmux's diff panel on the thread: its changes per turn, from its checkpoints."""
        if self.current:
            subprocess.Popen([AGENTMUX, "diff", self.current], start_new_session=True, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)

    def in_kitty(self, name):
        """The thread's own screen in a kitty window of its own (the thread keeps running when it closes)."""
        subprocess.Popen(["uwsm", "app", "--", "kitty", "--config", os.path.expanduser("~/.config/kitty/agentmux.conf"),
                          "--title", name, *lib.AGENTS, "attach", "-t", f"={name}"], env=lib.no_tmux_env(),
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def details_of(self, name):
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "threadgui.py"), name],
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
        self.working.set_visible(False)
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

    def toggle_terms(self):
        if self.terms.get_visible():
            self.terms.close()
            self.terms.set_visible(False)
            return
        if not self.project:
            return self.say("Open a project first", "bad", 3)
        self.terms.set_visible(True)
        if self.body.get_position() <= 0 or self.body.get_position() > self.body.get_height() - 120:
            self.body.set_position(max(200, int(self.body.get_height() * 0.55)))
        self.terms.open()

    # ---- keys ------------------------------------------------------------------------------------
    def step(self, by):
        """The next (by 1) or previous (-1) thread as the list shows them."""
        order = [n for n in self.rows]   # paint_side filled it top to bottom
        if not order:
            return
        at = order.index(self.current) if self.current in order else (-1 if by > 0 else len(order))
        self.open_thread(order[max(0, min(len(order) - 1, at + by))])

    def key_pressed(self, _c, keyval, _code, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if state & Gdk.ModifierType.ALT_MASK and keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            self.step(1 if keyval == Gdk.KEY_Down else -1)
            return True
        if keyval == Gdk.KEY_Escape and self.page and not self.typing():
            self.leave_page()
            return True
        if ctrl and keyval in (Gdk.KEY_k, Gdk.KEY_f):
            self.search.grab_focus()
        elif ctrl and keyval == Gdk.KEY_n:
            self.new_thread()
        elif ctrl and keyval == Gdk.KEY_t:
            self.toggle_term()
        elif ctrl and keyval == Gdk.KEY_i:
            self.details()
        elif ctrl and keyval == Gdk.KEY_o:
            self.open_project()
        elif ctrl and keyval == Gdk.KEY_g:
            self.changes()
        elif ctrl and keyval == Gdk.KEY_grave:
            self.toggle_terms()
        else:
            return False
        return True


def make():
    return Agents()


def main():
    run(make(), "sami.agentmux-app", (1280, 760), toggle=False)


if __name__ == "__main__":
    main()
