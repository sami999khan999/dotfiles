#!/usr/bin/env panel
# agentpickgui.py — agentmux's popups as GTK windows (Tokyo Night, the blurred backdrop of every
# panel). agentmux runs them (`agentmux open`, Ctrl+Alt+N with more than one agent, Ctrl+Alt+K,
# Ctrl+Alt+Q); running one again closes it. The choice goes back to agentmux: `agentmux project
# <folder>` / `new-thread <agent>` / `account …` / `quit --yes`.
#   agentpickgui.py harness   New thread: which agent (the installed ones; the others shown greyed)
#   agentpickgui.py account [thread]
#                             Accounts: the agents at the left (Claude Code, Codex, Antigravity; Tab
#                             or a click), the picked one's logins at the right (who, plan, each usage
#                             window with its reset); ↵ puts the thread on it (same conversation),
#                             Ctrl+D or Make default: new threads start on it. A new name adds one.
#                             A card is dragged to another place (Shift+↑↓, or its ⋯): their order everywhere.
#   agentpickgui.py project [--app]
#                             Open project: a folder browser. The first time it asks for the projects
#                             folder (the root, remembered in agentmux's state.json); after that it opens there.
#                             --app: the app opened it, and is told which one you picked.
#   agentpickgui.py rename <thread> / note <thread>
#                             Your own name for a thread / a note on it, shown in Threads.
#   agentpickgui.py quit [what's running…]
#                             Quit agentmux? What's still running (one line each), what comes back;
#                             Quit (↵) or Cancel (Esc).
# Type to filter (the shortcut list's fuzzy matching; matched letters in blue), ↑↓ to move, ↵ or a
# click to choose, Esc to clear the search, then close.
# Browser: ↵ or a click opens the folder, whatever it is; → (or its arrow) looks inside, ← / Backspace goes up
# (above the root too, to open a project anywhere), Ctrl+R makes the shown folder the root. The ones worked in
# last come first. A query starting with / or ~ is a path: that folder's matching subfolders, and with a / at its
# end the folder itself first.
import os, shlex, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "agentmux"))
from gtkkit import (Gdk, Gio, GLib, Gtk, Pango, View, box, button, clear, debounced, icon, label, recolor, run,
                    scrolled, setting_row, switch)
try:   # the Accounts panel's Log in page is a terminal (vte4, setup/packages.txt); without it, a kitty
    import gi
    gi.require_version("Vte", "3.91")
    from gi.repository import Vte
except (ImportError, ValueError):
    Vte = None
from keys import fuzzy
import themelib
MODERN = True   # one layout in every style
from keysgui import marked
import agentlogos, lib, uiframe, uikit

AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
HIT = recolor("#7aa2f7")   # matched letters, as in the shortcut list
SKIP = {"node_modules", "dist", "build", ".next", "target", ".venv", "venv", "vendor", "__pycache__"}
SEARCH_DEPTH = 3       # how deep a query searches below the shown folder
SEARCH_LIMIT = 4000    # folders indexed for a query, at most
CSS = """
.pick-list > row { padding: 7px 12px; }
.pick-list > row.off { opacity: .45; }
.pick-glyph { min-width: 18px; }
.pick-find { border: 1px solid #3b4261; padding: 0 10px; } .pick-find:focus-within { border-color: #565f89; }
.pick-find entry, .pick-find entry:focus-within { border: none; background: none; box-shadow: none; outline: none; padding: 0; min-height: 34px; }
.pick-slot { min-width: 24px; } .pick-slot .mark { min-width: 22px; min-height: 22px; font-size: 9px; padding: 0; } .pick-folder { color: #a9b1d6; }
.pick-name { color: #c0caf5; } .pick-end { color: alpha(#a9b1d6, .7); font-size: 12px; } .pick-age { min-width: 34px; } .pick-list button.pick-into { min-height: 22px; min-width: 22px; padding: 0; margin: -3px 0; } .pick-tag { color: #6b8fe0; font-size: 12px; }
.crumbs button { padding: 2px 6px; min-height: 0; }
/* Accounts: a card per account, roomy; the selected one lifted and edged in the accent */
.pick-list.accounts > row { padding: 0; margin-bottom: 10px; }
.pick-list.accounts > row, .pick-list.accounts > row:hover, .pick-list.accounts > row:selected { background: transparent; }
.acct-side { min-width: 230px; margin: 18px 0 18px 18px; background: transparent; }
.acct-side > row { margin-bottom: 4px; padding: 10px 14px; border-left: 2px solid transparent; }
.acct-side > row:selected { background: #292e42; border-left-color: #6b8fe0; }
.acct-card { padding: 12px 14px 14px 16px; border: 1px solid alpha(#3b4261, .7); }
.pick-list.accounts > row:hover .acct-card { background: alpha(#292e42, .45); }
.pick-list.accounts > row:selected .acct-card { background: alpha(#292e42, .35); border-color: #6b8fe0; }
.acct-name { font-size: 11pt; }
.acct-rename { min-height: 0; padding: 1px 6px; font-weight: 700; }
.login-term { border: 1px solid alpha(#3b4261, .7); padding: 8px; background: #1a1b26; }
.acct-card button { padding: 0 8px; min-height: 0; }   /* as tall as the tags beside it */
.acct-add { padding: 6px 18px; }
.acct-tag { font-size: 9pt; color: #a9b1d6; border: 1px solid alpha(#3b4261, .7); padding: 0 6px; }
.acct-tag.accent { color: #7aa2f7; } .acct-tag.green { color: #9ece6a; }
.acct-card button.acct-do { opacity: 0; transition: opacity 120ms; }
.accounts > row:hover .acct-card button.acct-do, .accounts > row:selected .acct-card button.acct-do,
.acct-card button.acct-do:focus-visible { opacity: 1; }
.usage levelbar.green block.filled { background: #6b8fe0; } .usage .acct-pct.green { color: #c0caf5; }
.acct-menu button { font-weight: normal; padding: 5px 10px; }
.usage levelbar trough { background: #292e42; border: none; padding: 0; min-height: 6px; }
.usage levelbar block { min-height: 6px; border: none; }
.usage levelbar block.empty { background: transparent; }
.usage levelbar.yellow block.filled { background: #e0af68; }
.usage levelbar.red block.filled { background: #f7768e; }
"""


# the login terminal's 16 colours, Tokyo Night's (as kitty's), each one of the theme's (recolor)
TERM_FG, TERM_BG = "#c0caf5", "#1a1b26"
TERM_PALETTE = ["#32344a", "#f7768e", "#9ece6a", "#e0af68", "#7aa2f7", "#bb9af7", "#7dcfff", "#a9b1d6",
                "#444b6a", "#ff7a93", "#b9f27c", "#ff9e64", "#7da6ff", "#ad8ee6", "#73daca", "#c0caf5"]


def rgba(colour):
    c = Gdk.RGBA()
    c.parse(recolor(colour))
    return c


def tilde(path):
    return "~" + path[len(lib.HOME):] if path == lib.HOME or path.startswith(lib.HOME + "/") else path


def subdirs(path):
    """The visible subfolders of path, sorted (case-insensitive)."""
    try:
        with os.scandir(path) as it:
            names = [e.name for e in it if not e.name.startswith(".") and e.name not in SKIP
                     and e.is_dir(follow_symlinks=True)]
    except OSError:
        return []
    return [os.path.join(path, n) for n in sorted(names, key=str.lower)]


def is_repo(path):
    return os.path.exists(os.path.join(path, ".git"))


def branch(path):
    """The checked-out branch of a git repo ("" if not one), read from .git/HEAD."""
    try:
        head = open(os.path.join(path, ".git", "HEAD")).read().strip()
    except OSError:   # not a repo, a worktree (.git is a file), or unreadable
        return ""
    return head[16:] if head.startswith("ref: refs/heads/") else head[:7]


def worked(path):
    """When something was last done in a repo (a commit, a switch, a pull), 0 when not known."""
    for f in (".git/logs/HEAD", ".git/HEAD", ".git"):
        try:
            return os.stat(os.path.join(path, f)).st_mtime
        except OSError:
            continue
    return 0


def touched(at):
    """How long ago that was: "3d", "" when not known."""
    s = max(0, time.time() - at)
    return "" if not at else "now" if s < 3600 else f"{int(s // 3600)}h" if s < 86400 else f"{int(s // 86400)}d" if s < 60 * 86400 else f"{int(s // (30.4 * 86400))}mo"


class Picker(View):
    """A search line over a list; subclasses fill rows() and say what a choice does."""
    floats = True   # Modern: a floating window as the other panels (a backdrop behind these alone looked out of place)
    css = CSS
    interval = 0
    placeholder = "type to filter"
    find_box = False    # the search line in a box of its own look, with its icon
    framed = False      # Modern: the search on the window, the list on its page (uiframe.stacked)

    def __init__(self):
        super().__init__()
        self.items = []   # what each list row stands for (None: not choosable)

    def build(self):
        self.search = Gtk.Entry(placeholder_text=self.placeholder, hexpand=True)
        self.search.connect("changed", lambda *_: self.paint())
        self.search.connect("activate", lambda *_: self.choose_selected())
        early = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        early.connect("key-pressed", lambda _c, keyval, _code, state: self.key_early(keyval, state))
        self.search.add_controller(early)   # before the text field turns ← → Backspace into editing
        self.list = self.make_list()
        self.list.add_css_class("pick-list")
        self.list.connect("row-activated", lambda _l, row: self.clicked(row.get_index()))
        self.scroll = scrolled(self.list)
        self.scroll.set_margin_top(10)
        find = self.search
        if self.find_box:
            find = box(False, 8, icon("\uf002", "dim", size=15), self.search, classes=("pick-find",))
        page = self.laid_out(find)
        self.paint()
        GLib.idle_add(lambda: self.focus_list() and False)   # once the window is up
        return page

    def make_list(self):
        return Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)

    def laid_out(self, find):
        if MODERN:
            top = box(True, 0, *self.above(), find)
            for edge, px in (("start", 16), ("end", 16), ("top", 2), ("bottom", 10)):
                getattr(top, f"set_margin_{edge}")(px)
            for edge, px in (("start", 8), ("end", 0), ("top", 0), ("bottom", 8)):   # (the page has 8 on top, the scrollbar's room is at the right)
                getattr(self.scroll, f"set_margin_{edge}")(px)
            return uiframe.stacked(top, box(True, 0, self.scroll))
        return self.one_page(find)

    def one_page(self, find):   # the search and the list together
        page = box(True, 0, *self.above(), find, self.scroll)
        page.set_hexpand(True)   # also with the search hidden
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(18)
        return page

    def focus_list(self):
        self.search.grab_focus()

    def above(self):
        """Widgets over the search line."""
        return []

    def key_early(self, keyval, state):
        """A key in the search line, before it edits with it. True: used here."""
        return False

    def paint(self, select=0):
        self.painted = time.time()
        clear(self.list)
        self.items = []
        for item, child, on in self.rows(self.search.get_text().strip()):
            row = Gtk.ListBoxRow(child=child, activatable=on, selectable=on)
            if not on:
                row.add_css_class("off")
            self.list.append(row)
            self.items.append(item if on else None)
        self.select(select)

    def select(self, i):
        on = [n for n, it in enumerate(self.items) if it is not None]
        if not on:
            return
        n = min(on, key=lambda n: abs(n - i))
        row = self.list.get_row_at_index(n)
        self.list.select_row(row)
        GLib.idle_add(lambda: self.reveal(row) and False)

    def reveal(self, row):
        """Scroll the list so the selected row is in view."""
        ok, rect = row.compute_bounds(self.list)
        if not ok:
            return
        adj = self.scroll.get_vadjustment()
        top, bottom = rect.get_y(), rect.get_y() + rect.get_height()
        if top < adj.get_value():
            adj.set_value(top)
        elif bottom > adj.get_value() + adj.get_page_size():
            adj.set_value(bottom - adj.get_page_size())

    def selected(self):
        row = self.list.get_selected_row()
        return row.get_index() if row else -1

    def move(self, d):
        """d rows that way (PgUp / PgDn: 10), to a choosable one; it stops at the ends."""
        here = self.selected()
        if here < 0 or not self.items:
            return
        i = max(0, min(here + d, len(self.items) - 1))
        while self.items[i] is None and i != here:   # back towards where it was
            i += -1 if d > 0 else 1
        self.select(i)

    def choose_selected(self):
        i = self.selected()
        if 0 <= i < len(self.items) and self.items[i] is not None:
            self.choose(self.items[i])

    def clicked(self, i):
        self.choose(self.items[i])

    def key(self, keyval, state):
        if keyval == Gdk.KEY_Down:
            self.move(1)
        elif keyval == Gdk.KEY_Up:
            self.move(-1)
        elif keyval == Gdk.KEY_Page_Down:
            self.move(10)
        elif keyval == Gdk.KEY_Page_Up:
            self.move(-10)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):   # the search line isn't focused (a click beside it)
            self.choose_selected()
        elif keyval == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
            else:
                self.close()
        else:
            return False
        return True

    def done(self, *args):
        """Hand the choice to agentmux and close."""
        if args[0] == "project" and (lib.read_state().get("project_marks") or {}).get(args[1]) == "archive":
            lib.mark_project(args[1], "")   # opened again: back in the app's list
        subprocess.Popen([AGENTMUX, *args], start_new_session=True)
        self.close()


# ---- New thread: which agent --------------------------------------------------------------------
class Harness(Picker):
    title, subtitle = "New thread", "which agent?"
    icon = "\U000f06a9"
    hints = [("Enter", "start"), ("↑↓", "move"), ("Esc", "cancel")]
    # Modern: each agent its letters on a square of its colour (the same ✳ on every row told them apart by name only)
    MARKS = {"claude": ("CC", "amber"), "codex": ("CX", "green"), "opencode": ("OC", "blue"), "agy": ("AG", "violet")}

    def __init__(self):
        super().__init__()
        if MODERN:
            self.subtitle = ""   # the title says it; the words floated by the Close button

    def above(self):
        """In a git project: the switch for a worktree thread (its own folder and branch; Tab flips it)."""
        self.worktree = None
        project = lib.load_state().get("project")
        repos = lib.checkouts(project) if project else []
        if not repos:
            return []
        self.worktree = switch(False, lambda _on: None)
        self.hints = [("Enter", "start"), ("↑↓", "move"), ("Tab", "worktree"), ("Esc", "cancel")]
        row = setting_row("In a worktree", ("its own folder and branch (am/…)" if len(repos) == 1 else
                                            f"its own folder, with a branch (am/…) of each of the {len(repos)} repos") +
                          ", beside the project's: merge it from Changes (Ctrl+Alt+G)", self.worktree)
        row.set_margin_bottom(10)
        return [row]

    def key_early(self, keyval, state):
        if keyval == Gdk.KEY_Tab and self.worktree is not None:
            self.worktree.set_active(not self.worktree.get_active())
            return True
        return False

    def rows(self, q):
        installed = {k for k, _ in lib.installed_harnesses()}
        last = lib.load_state().get("harness")
        found = []
        for k, (name, cmd) in lib.HARNESSES.items():
            m = fuzzy(q, name, cmd) if q else (0, set(), set())
            if m:
                found.append((-m[0], k, name, cmd, m[1], m[2]))
        found.sort(key=lambda f: (f[0], f[1] not in installed))
        for _, k, name, cmd, nh, ch in found:
            on = k in installed
            if MODERN:   # the command is the name again (claude under Claude Code): only "not installed" is news
                text = box(True, 2, label(marked(name, nh, HIT), "bold", markup=True),
                           *(() if on else (label("not installed", "setting-sub"),)))
                text.set_valign(Gtk.Align.CENTER)
                letters, colour = self.MARKS.get(k, (name[:2].upper(), "blue"))
                lead = label(letters, "mark", colour, "pick-mark", *(() if on else ("faded",)), xalign=0.5)
                lead.set_valign(Gtk.Align.CENTER)
            else:
                text = box(True, 2, label(marked(name, nh, HIT), "bold", markup=True),
                           label(marked(cmd, ch, HIT) if on else "not installed", "setting-sub", markup=on))
                lead = label("✳", "accent" if on else "dim", "pick-glyph")
            text.set_hexpand(True)
            line = box(False, 12, lead, text)
            if on and k == last:
                line.append(label("last used", "green"))
            yield k, line, on

    def choose(self, harness):
        self.done("new-thread", harness, *(["--worktree"] if self.worktree and self.worktree.get_active() else []))


# ---- Go to a thread: any project's, by typing part of its name ----------------------------------
SWITCH_WORD = {"needs": ("!", "red", "needs you"), "error": ("\u2717", "red", "failed"), "done": ("\u2713", "amber", "finished"),
               "working": ("\u25d0", "green", "working"), "idle": ("\u2733", "accent", "waiting"), "limit": ("\uf017", "amber", "usage limit"),
               "asleep": ("\uf186", "dim", "asleep"), "shell": ("$", "dim", "agent exited")}


class Switch(Picker):
    """Ctrl+Alt+Space: every project's threads, the shown project's first; typing matches a thread's name
    (yours, else its agent's title) and its project. Enter shows it, switching project if need be."""
    title, subtitle = "Go to thread", "every project"
    icon = "\U000f06a9"
    placeholder = "a thread's name or its project"
    hints = [("Enter", "go"), ("\u2191\u2193", "move"), ("Esc", "cancel")]

    def __init__(self):
        super().__init__()
        s = lib.read_state()
        here, shown = s.get("project", ""), s.get("threads", {}).get(s.get("project", ""))
        finished, names = set(s.get("finished", [])), s.get("names", {})
        self.threads = []
        for t in lib.threads():
            if not lib.runs_agent(t) or t["name"] == shown:
                continue
            st = lib.state_of(t)
            st = "done" if st in lib.RESTS and t["name"] in finished else st
            title = names.get(t["name"]) or lib.clean_title(t["title"]) or \
                lib.HARNESSES.get(t["harness"], (t["harness"] or "shell",))[0]
            where = f"{lib.project_name(t['project'])} #{t['name'].rsplit(lib.SEP, 1)[-1]}"
            self.threads.append((t["project"] != here, t["name"], st, title, where))
        self.threads.sort(key=lambda x: x[0])   # stable: each project's own order kept

    def rows(self, q):
        found = []
        for i, (_, name, st, title, where) in enumerate(self.threads):
            m = fuzzy(q, title, where) if q else (0, set(), set())
            if m:
                found.append((-m[0], i, name, st, title, where, m[1], m[2]))
        found.sort(key=lambda f: f[:2])
        if not found:
            yield None, label("No thread matches." if self.threads else "No other threads open.", "dim"), False
        for _, _, name, st, title, where, th, wh in found:
            glyph, fg, word = SWITCH_WORD.get(st, SWITCH_WORD["idle"])
            text = box(True, 2, label(marked(title, th, HIT), "bold", ellipsize=True, markup=True),
                       label(marked(where, wh, HIT) + f" · {word}", "setting-sub", ellipsize=True, markup=True))
            text.set_hexpand(True)
            yield name, box(False, 12, label(glyph, fg, "pick-glyph"), text), True

    def choose(self, name):
        self.done("show", name)


# ---- Accounts: usage, the default, which login a thread runs on ----------------------------------
DAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")   # not strftime's: it follows the locale (সোম)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def until(ts):
    """When a usage window resets: "22:50 · in 12m" today, "Mon 09:00 · in 2d 3h" later."""
    left, at = ts - time.time(), time.localtime(ts)
    when = f"{at.tm_hour:02}:{at.tm_min:02}"
    if not (left < 86400 and at.tm_mday == time.localtime().tm_mday):
        when = f"{DAYS[at.tm_wday]} {when}" if left < 6 * 86400 else f"{MONTHS[at.tm_mon - 1]} {at.tm_mday:02}"
    d, h, m = int(left // 86400), int(left % 86400 // 3600), int(left % 3600 // 60)
    return f"{when} · in " + (f"{d}d {h}h" if d else f"{h}h {m}m" if h else f"{max(m, 1)}m")


def budget(pct, reset, start):
    """A long window's (weekly, monthly) even share, to make it last: what was left as the day began
    (at the reset's time of day, lib.day_begin) over the whole days from then to its reset (all of it on
    the last), so using today doesn't shrink today's share. start: [percent, reset, read at, day began]
    then (lib.day_start), {} / None before the day's first reading. Returns (a day's share, used since
    then, since: when the day began, or when that reading was taken if it's far from that)."""
    began = lib.day_begin(reset)
    # the same window (its reset time wobbles by moments between answers), else it reset today
    same = start and abs(start[1] - reset) < 3600
    begun = (start[0] if same else 0.0) if start else pct
    if lib.given_back(begun, pct):   # the limit was reset early, and nothing read since
        begun = 0.0
    share = (100 - begun) / max(round((reset - began) / 86400), 1)
    at = start[2] if same else began
    return share, max(pct - begun, 0.0), at if abs(at - began) > 3600 else began


def points(n):
    """Percent of a limit, short: "33%", "8.7%", "0%"."""
    return f"{n:.0f}%" if n >= 9.95 or n < 0.05 else f"{n:.1f}".removesuffix(".0") + "%"


def since(ts):
    """When the budget's day began, for "used since …": "08:10" today, "Tue 18:40" before."""
    at = time.localtime(ts)
    when = f"{at.tm_hour:02}:{at.tm_min:02}"
    return when if time.strftime("%Y-%m-%d", at) == time.strftime("%Y-%m-%d") else f"{DAYS[at.tm_wday]} {when}"


def ago(ts):
    s = time.time() - ts
    return "just now" if s < 120 else f"{int(s // 60)}m ago" if s < 3600 else f"{int(s // 3600)}h ago" \
        if s < 86400 else f"{int(s // 86400)}d ago"


class Account(Picker):
    """The agents down the left (Claude Code, Codex, Antigravity: each with its default account); the
    picked one's accounts at the right, a card each: who's logged in, the plan, each usage window (bar,
    percent, when it resets). The default (●) is what new threads of that agent start on; Enter puts
    the shown thread on the selected account."""
    title = "Accounts"
    icon = "\U000f0004"
    placeholder = "filter, or a new account's name"
    embedded = False   # a page of the agentmux app: its frame, its menu (menu), fewer things on a card
    interval = 60   # usage, asked again while it's open (an account asked in the last minute isn't)

    def __init__(self, thread=""):
        super().__init__()
        t = next((t for t in lib.threads() if t["name"] == thread and t["harness"] in lib.ACCOUNT_AGENTS), None)
        self.thread = t["name"] if t else ""
        self.current = (t["harness"], t["account"] or "main") if t else None
        installed = {k for k, _ in lib.installed_harnesses()}
        self.harnesses = [h for h in lib.ACCOUNT_AGENTS if h in installed]
        self.h = t["harness"] if t else (self.harnesses or ["claude"])[0]   # the agent shown
        self.subtitle = f"thread #{self.thread.rsplit(lib.SEP, 1)[-1]}" if t else "no thread shown"
        # what was read last (instant), then asked live in the background (refresh)
        self.usage = {(h, a): lib.account_usage(h, a) for h in self.harnesses for a in lib.accounts(h)}
        self.renaming = None   # (harness, account) whose name is being typed
        self.removing = None   # (harness, account) whose Remove was clicked once
        self.fresh = None      # (harness, account) just added: kept only if its login works
        self.tried = {}        # (harness, account) -> when it was last asked
        self.asking = False    # a round of live asks is running (refresh)
        self.late = False      # something to draw came while a card was being dragged
        self.painted = 0       # when the cards were last drawn: their "in 2h 38m" moves on
        self.set_hints()

    def header_extra(self):
        self.update_btn = button("\uf021  Update", lambda: self.refresh(force=True), "flat",
                                 tooltip="F5: ask every account's usage now")
        return [self.update_btn]

    def set_hints(self):
        here = self.current and self.current[0] == self.h
        self.hints = [("Enter", "switch the thread" if here else "make default"),
                      *([("Ctrl+D", "make default")] if here else []), ("F2", "rename"), ("Del", "remove"),
                      *([("Shift+↑↓", "reorder")] if len(lib.accounts(self.h)) > 1 else []), ("Tab", "agent"),
                      ("F5", "update"), ("↑↓", "move"), ("Esc", "close")]
        if self.host:
            self.host.show_hints()

    laid_out = Picker.one_page   # the search with the cards it filters; the agents are the list on the window

    def build(self):
        page = super().build()
        self.list.add_css_class("accounts")
        if self.embedded:   # level with the agents at the left
            self.list.add_css_class("app")
            self.scroll.set_margin_top(0)
        self.side = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["acct-side"])
        self.side.connect("row-activated", lambda _l, row: self.show_agent(self.harnesses[row.get_index()]))
        self.paint_side()
        self.select_next()
        self.refresh()
        self.watch()
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.SLIDE_LEFT_RIGHT)
        self.own = MODERN and not self.embedded   # Modern: a page of its own (in the app it's on the app's)
        if self.own:   # level with the agents, and as far from the page's right edge (the scrollbar has room of its own)
            page.set_margin_top(6)
            page.set_margin_end(10)
        cards = uiframe.split(self.side, box(True, 0, page)) if self.own else box(False, 0, self.side, page)
        self.stack.add_named(cards, "cards")
        return self.stack

    # ---- their order ----
    def make_list(self):
        cards = uikit.Reorder(self.dragged, units=self.dragged_among, done=self.drag_over,
                              selection_mode=Gtk.SelectionMode.SINGLE)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # before the list selects with them
        keys.connect("key-pressed", lambda _c, keyval, _code, state: self.reorder_key(keyval, state))
        cards.add_controller(keys)
        return cards

    def paint(self, select=0):
        if self.list.held:   # not under a card in your hand
            self.late = True
            return
        self.late = False
        self.list.rest()
        super().paint(select)
        for n, item in enumerate(self.items):
            self.list.get_row_at_index(n).item = item

    def dragged_among(self, row):
        """The cards (not + Add account). None while searching (some are left out) or typing a name."""
        if self.renaming or self.search.get_text().strip() or not row.item or row.item[0] != "use":
            return None
        return [[r] for r in self.list.all if r.item and r.item[0] == "use"]

    def dragged(self, row, to):
        order = [u[0].item[2] for u in self.list.list]
        order.insert(to, order.pop(self.list.at))
        self.put_in_order(row.item[1], order, row.item[2])

    def drag_over(self):
        if self.late:
            self.paint(self.selected())

    def shift(self, h, a, step):
        """An account one place up (-1) or down (1)."""
        order = lib.accounts(h)
        at = order.index(a)
        if 0 <= at + step < len(order):
            order.insert(at + step, order.pop(at))
            self.put_in_order(h, order, a)

    def put_in_order(self, h, order, a):
        """Kept, and drawn with a's card selected."""
        lib.order_accounts(h, order)
        self.paint()
        self.select(next((n for n, it in enumerate(self.items) if it == ("use", h, a)), 0))
        if not self.search.get_visible():
            self.focus_list()

    def paint_side(self):
        """An entry per agent: its name, how many accounts, the default one."""
        self.search.set_visible(len(lib.accounts(self.h)) > 6)   # a filter over three cards is only in the way
        clear(self.side)
        for h in self.harnesses:
            names = lib.accounts(h)
            n = f"{len(names)} account{'s' * (len(names) > 1)}"
            first = lib.account_label(h, lib.default_account(h))
            sub = label(f"{first} · {n}", "setting-sub", ellipsize=True)
            sub.set_max_width_chars(28)   # a long account name doesn't widen the column
            words = box(True, 3, label(lib.HARNESSES[h][0], "bold"), sub)
            import agentlogos
            words = box(False, 12, agentlogos.agent(h, 22) or label(""), words)
            row = Gtk.ListBoxRow(child=words)
            self.side.append(row)
            if h == self.h:
                self.side.select_row(row)

    def show_agent(self, h):
        self.h = h
        self.paint_side()
        self.set_hints()
        self.search.set_text("") if self.search.get_text() else self.paint()
        self.select_next()
        self.focus_list()

    def focus_list(self):
        """The keyboard to the search, or (no search: few accounts) to the cards."""
        if self.search.get_visible():
            self.search.grab_focus()
        elif self.list.get_selected_row():
            self.list.get_selected_row().grab_focus()

    def select_next(self):
        """The thread's next account selected (what you open it for), else the one after the default."""
        names = lib.accounts(self.h)
        here = self.current[1] if self.current and self.current[0] == self.h else lib.default_account(self.h)
        # the app's page is for looking, first: the one in use
        want = ("use", self.h, here if self.embedded else names[(names.index(here) + 1) % len(names)])
        self.select(next((n for n, it in enumerate(self.items) if it == want), 0))

    def refresh(self, force=False):
        """Every account's usage asked live, all at once (one slow answer doesn't hold up the others); on
        the timer, not those read in the last minute (a thread's turn just did). force: the Update button."""
        if self.asking:
            return
        self.asking = True
        self.update_btn.set_label("Updating\u2026")
        self.update_btn.set_sensitive(False)
        keys = [(h, a) for h in self.harnesses for a in lib.accounts(h)]

        def ask(k):
            every = lib.CLAUDE_USAGE_EVERY if k[0] == "claude" else 60   # (tried: one that doesn't answer isn't asked each minute)
            fresh = not force and time.time() - max((self.usage.get(k) or {}).get("at", 0), self.tried.get(k, 0) if k[0] == "claude" else 0) < every
            if not fresh:
                self.tried[k] = time.time()
            return lib.account_usage(*k, live=not fresh)

        def fetch():
            with ThreadPoolExecutor(max(len(keys), 1)) as pool:
                got = dict(zip(keys, pool.map(ask, keys)))
            GLib.idle_add(lambda: self.got(got, force) and False)
        threading.Thread(target=fetch, daemon=True).start()

    def got(self, usage, force=False):
        if force is not None:   # a round of asks (not the file watch) is over
            self.asking = False
            self.update_btn.set_label("\uf021  Update")
            self.update_btn.set_sensitive(True)
        # drawn again only when something changed, a round is over ("Asking again…" goes) or a minute on (the reset
        # countdowns), never under a rename
        if (usage != self.usage or force is not None or time.time() - self.painted >= 59) and not self.renaming:
            self.usage = usage
            self.paint(self.selected())
        if force:
            self.say("Updated", "ok", seconds=3)

    def watch(self):
        """The cards follow the usage files: agentmux's cache (written after a thread's turn) and Claude
        Code's own (.claude.json): a turn shows at once, not on the next minute's ask."""
        paths = [lib.USAGE_CACHE, lib.limits.FILE] + [lib.account_config(h, a) for h in self.harnesses if h == "claude"
                                     for a in lib.accounts(h)]
        reread = debounced(lambda _: threading.Thread(target=self.reread, daemon=True).start(), 500)
        self.monitors = []   # kept: a monitor nobody holds stops
        for p in paths:
            m = Gio.File.new_for_path(p).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
            m.connect("changed", lambda *_: reread(None))
            self.monitors.append(m)

    def reread(self):
        got = {(h, a): lib.account_usage(h, a) for h in self.harnesses for a in lib.accounts(h)}
        GLib.idle_add(lambda: self.got(got, None) and False)

    @staticmethod
    def bar(value, top, colour):
        bar = Gtk.LevelBar(min_value=0, max_value=max(top, 0.01), hexpand=True)
        for offset in (Gtk.LEVEL_BAR_OFFSET_LOW, Gtk.LEVEL_BAR_OFFSET_HIGH, Gtk.LEVEL_BAR_OFFSET_FULL):
            bar.remove_offset_value(offset)   # one colour, from level()
        bar.set_value(min(value, top))
        bar.add_css_class(colour)
        return bar

    def more(self, head, h, a, email):
        """What's done to an account once in a while, behind a ⋯; Remove asked again on the card itself."""
        if self.removing == (h, a):
            head.append(button("Click again to remove", lambda: self.remove(h, a), "danger"))
        order = lib.accounts(h)
        at = order.index(a) if a in order and not self.search.get_text().strip() else None   # (searching: some are left out)
        moves = [] if at is None else [*([("\uf062", "Move up", lambda: self.shift(h, a, -1))] if at else []),
                                       *([("\uf063", "Move down", lambda: self.shift(h, a, 1))] if at < len(order) - 1 else [])]
        items = [*([("\uf090", "Log in again", lambda: self.login(h, a))] if email else []),
                 ("\uf044", "Rename", lambda: self.start_rename(h, a)), *moves,
                 *([("", None, None), ("\uf00d", "Remove\u2026", lambda: self.remove(h, a))] if a != "main" else [])]
        dots = button("", lambda: self.menu(dots, items), "flat", tooltip="Log in again, rename, move, remove", icon="\uf141")
        head.append(dots)

    def menu(self, anchor, items):
        """A small menu under anchor, as the app's own (which gives its page that one)."""
        pop = Gtk.Popover(has_arrow=False, css_classes=["acct-menu"])
        rows = box(True, 2)
        for glyph, text, fn in items:
            if fn is None:
                rows.append(Gtk.Separator())
                continue
            line = Gtk.Button(child=box(False, 10, icon(glyph), label(text)), css_classes=["flat"])
            if text.startswith("Remove"):
                line.add_css_class("danger")
            line.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            rows.append(line)
        pop.set_child(rows)
        pop.set_parent(anchor)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def card(self, h, a, default, q):
        """An account's card, or None if the search leaves it out: a line on who, then a meter per limit and one for
        today's budget."""
        me, use = lib.account_login(h, a), self.usage.get((h, a), {})
        email, org, shown = me.get("email"), me.get("org", ""), lib.account_label(h, a)
        m = fuzzy(q, shown, email or "") if q else (0, set(), set())
        if not m:
            return None
        if self.renaming == (h, a):   # its name, being typed: Enter keeps it, Esc doesn't
            name = Gtk.Entry(text=shown, placeholder_text=a, width_chars=18, max_length=lib.NAME_MAX, css_classes=["acct-rename"])
            name.connect("activate", lambda e: self.rename(h, a, e.get_text()))
            GLib.idle_add(lambda e=name: e.grab_focus() and False)
        else:
            name = label(marked(shown, m[1], HIT), "bold", "acct-name", markup=True)
        head = box(False, 10, name)
        free = bool(email) and lib.free_plan(h, me.get("plan"), use.get("windows") or [])
        if free or me.get("plan"):
            head.append(label("Free" if free else me["plan"].capitalize(), "acct-tag"))
        who = (marked(email, m[2], HIT) + (f" · {GLib.markup_escape_text(org)}" if org and org != f"{email}'s Organization" else "")
               if email else "Not logged in: new threads open at its login" if a == default else "Not logged in")
        who = label(who, "setting-sub", markup=True, ellipsize=True)
        who.set_hexpand(False)   # (the numbers' age right after it)
        head.append(who)
        age = self.age(h, use) if email and use.get("windows") else label("")
        age.set_hexpand(True)
        head.append(age)
        here = self.current == (h, a)
        if email and self.removing != (h, a):   # shown on the card pointed at, or the selected one
            if self.current and self.current[0] == h and not here:
                head.append(button("Use for this thread", lambda: self.choose(("use", h, a)), "flat", "acct-do"))
            if a != default:
                head.append(button("Make default", lambda: self.make_default(h, a), "flat", "acct-do",
                                   tooltip=f"New {lib.HARNESSES[h][0]} threads start on it"))
        if here:
            head.append(label("this thread", "acct-tag", "accent"))
        if a == default:
            head.append(label("default", "acct-tag", "green" if email else "amber"))
        if not email:
            head.append(button("Log in", lambda: self.login(h, a), "accent", tooltip="Opens a terminal for the agent's own login"))
        self.more(head, h, a, email)
        for w in list(head):
            w.set_valign(Gtk.Align.CENTER)
        card = box(True, 12, head, classes=("acct-card",))
        if not email:
            return card
        if not use.get("windows"):
            card.append(label("Its limits show once a thread has run on it.", "setting-sub"))
            return card
        if free:
            card.append(self.free_limits(h, use["windows"]))
            return card
        groups = {}
        for w in use["windows"]:   # agy: a block per group of models; the others: one
            groups.setdefault(w[0].partition(" · ")[0] if h == "agy" else "", []).append(w)
        for group, ws in groups.items():
            if group:
                card.append(box(False, 8, label(group, "bold"), label(ws[0][3], "setting-sub", ellipsize=True)))
            cells = []
            for name, pct, reset, _ in ws:
                span = lib.window_span(name) if h == "agy" else name
                cells.append(self.meter(span, pct, reset))
                if span in ("weekly", "monthly") and reset and pct < 99.95:
                    cells.append(self.today(pct, reset, use.get("today", {}).get(name)))
            row = box(False, 28, *cells, *(Gtk.Box() for _ in range(3 - len(cells))), classes=("usage",))
            row.set_homogeneous(True)   # (lined up from card to card)
            card.append(row)
        return card

    def age(self, h, use):
        """How old the numbers are, beside who it is; nothing while they're fresh. (Codex writes them only after a turn; the
        others are asked as this opens.)"""
        if time.time() - use["at"] <= 600:
            return label("")
        asks = h != "codex" and self.asking
        w = label("\u00b7  updating\u2026" if asks else f"\u00b7  read {ago(use['at'])}", "acct-age", xalign=0)
        w.set_tooltip_text(f"Its limits as read {ago(use['at'])}. " + ("They update after a thread's next turn on it." if h == "codex" else
                           "Asking again\u2026" if asks else "It didn't answer just now: Update asks again."))
        return w

    def free_limits(self, h, windows):
        """A free plan's: one small allowance (agy: one per group of models), so a line each, and no daily budget: a few
        percent a day of it is less than a turn."""
        grid = Gtk.Grid(column_spacing=14, row_spacing=10, css_classes=["usage"])
        for n, (name, pct, reset, covers) in enumerate(windows):
            group, _, span = name.rpartition(" \u00b7 ")
            colour = "red" if pct >= 90 else "yellow" if pct >= 75 else "green"
            bar = self.bar(pct, 100, colour)
            bar.set_valign(Gtk.Align.CENTER)
            left = until(reset).rpartition(" \u00b7 in ")[2] if reset else ""
            back = label((f"back in {left}" if pct >= 99.95 else f"resets in {left}") if reset else f"{span} limit, unused", "setting-sub", xalign=1)
            cells = (label(group or span.capitalize(), "sub"), bar, label(f"{pct:.0f}% used", "acct-pct", colour, xalign=1), back)
            tip = (f"{covers}\n" if covers else "") + (f"{span.capitalize()} limit, resets {until(reset)}" if reset else
                                                     f"Its {span} limit starts to count with the next use")
            for at, (w, least) in enumerate(zip(cells, (96, -1, 76, 124))):   # (the bars line up from card to card)
                w.set_size_request(least, -1)
                w.set_tooltip_text(tip)
                grid.attach(w, at, n, 1, 1)
        return grid

    def meter(self, name, pct, reset):
        """A limit: how much of it is used, a bar, when it's back."""
        left = until(reset).rpartition(" · ")[2] if reset else ""
        col = self.gauge(name[:1].upper() + name[1:], f"{pct:.0f}%", pct, 100,
                         "red" if pct >= 90 else "yellow" if pct >= 75 else "green",   # as under the app's message box
                         ("Back " if pct >= 99.95 else "Resets ") + left if reset else "Starts with the next use")
        if reset:
            col.set_tooltip_text(f"{pct:.0f}% used, resets {until(reset)}")
        return col

    def today(self, pct, reset, start):
        """Today's budget: the day's part of a long limit, to make it last to its reset, and how much of it is used."""
        share, used, then = budget(pct, reset, start)
        rest = share - used
        words = f"{points(rest)} left today" if rest >= 0.05 else f"{points(-rest)} over for today" if rest < -0.05 else "Used up for today"
        col = self.gauge("Daily budget", f"{points(used)} of {points(share)}", used, share,
                         "red" if rest < -0.05 else "yellow" if used >= .75 * share else "green", words)
        col.set_tooltip_text(f"{points(share)} of the limit a day makes it last to its reset; {points(used)} used since {since(then)}")
        return col

    def gauge(self, name, value, at, top, colour, foot):
        head = box(False, 8, label(name, "sub", ellipsize=True), label(value, "bold", "acct-pct", colour))
        head.get_first_child().set_hexpand(True)
        return box(True, 6, head, self.bar(at, top, colour), label(foot, "setting-sub", ellipsize=True))

    def rows(self, q):
        h = self.h
        default, names = lib.default_account(h), lib.accounts(h)
        note = {"agy": "one account at a time"}.get(h, "")
        if note:   # (its name is on the left already)
            yield None, label(note.capitalize(), "setting-sub"), False
        for a in names:
            c = self.card(h, a, default, q)
            if c:
                yield ("use", h, a), c, True
        if q and all(lib.account_label(h, a).lower() != q.lower() for a in names):   # a new one by that name
            ok = len(q) <= lib.NAME_MAX
            line = box(False, 12, label("+", "accent" if ok else "dim", "pick-glyph"),
                       label(f"Add {lib.HARNESSES[h][0]} account “{q}”" if ok else f"A name is at most {lib.NAME_MAX} characters",
                             "accent" if ok else "dim"), classes=("acct-add",))
            yield ("add", h, q), line, ok
        elif not q:   # straight to its login: named after its email once logged in
            yield ("new", h, None), box(False, 12, label("+", "accent", "pick-glyph"),
                                        label(f"Add {lib.HARNESSES[h][0]} account", "accent"), classes=("acct-add",)), True

    def make_default(self, h, a):
        lib.set_default_account(h, a)
        subprocess.Popen([AGENTMUX, "account", "default", a, h], start_new_session=True,
                         stdout=subprocess.DEVNULL)   # agentmux's home screen shows it
        self.paint_side()
        self.paint(self.selected())
        self.say(f"{lib.account_label(h, a)} is the default: new {lib.HARNESSES[h][0]} threads start on it")

    def login(self, h, a):
        """The agent's own login for the account (agentmux account login: no thread, the running ones,
        agy's too, left alone), on a page of the panel that's a terminal: Back, or the login ending,
        returns to the cards. Without vte4, in a kitty, and the panel comes back after it."""
        argv = [AGENTMUX, "account", "login", a, h]
        if Vte is None:
            again = ["python3", os.path.abspath(__file__), "account", self.thread]
            script = f"{shlex.join(argv)}; exec {shlex.join(again)}"   # the login, then this panel again
            subprocess.Popen(["uwsm", "app", "--", "kitty", "--class=TUI.float", f"--title=Log in · {lib.account_label(h, a)}",
                              "-e", "sh", "-c", script], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return self.close()
        term = Vte.Terminal(hexpand=True, vexpand=True, css_classes=["login-term"])
        term.set_font(Pango.FontDescription("JetBrainsMono Nerd Font 10"))
        term.set_colors(rgba(TERM_FG), rgba(TERM_BG), [rgba(c) for c in TERM_PALETTE])
        term.connect("child-exited", lambda _t, _status: self.login_done(h, a))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # before the terminal
        keys.connect("key-pressed", lambda _c, keyval, _code, state: self.login_key(term, keyval, state))
        term.add_controller(keys)
        # the sign-in link opens on a click: agy's own "Click here" (an OSC 8 link) or any URL it prints
        term.set_allow_hyperlink(True)
        tag = term.match_add_regex(Vte.Regex.new_for_match(r"https?://[^\s\"'<>]+", -1, 0x00000400), 0)   # PCRE2_MULTILINE
        term.match_set_cursor_name(tag, "pointer")
        click = Gtk.GestureClick(button=1)
        click.connect("released", lambda _g, _n, x, y: self.open_link(term, x, y))
        term.add_controller(click)
        middle = Gtk.GestureClick(button=2, propagation_phase=Gtk.PropagationPhase.CAPTURE)   # the selection, typed in
        middle.connect("pressed", lambda g, *_: (g.set_state(Gtk.EventSequenceState.CLAIMED), self.paste(term, True)))
        term.add_controller(middle)
        title = label(f"Log in \u00b7 {lib.HARNESSES[h][0]} \u00b7 {lib.account_label(h, a)}", "bold")
        title.set_hexpand(True)
        head = box(False, 10, button("\u2039 Back", self.back, "flat"), title,
                   button("Paste", lambda: self.paste(term), "flat"))
        page = box(True, 10, head, term)
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(18)
        old = self.stack.get_child_by_name("login")
        if old:
            self.stack.remove(old)
        self.stack.add_named(box(True, 0, page, classes=("win-card",)) if self.own else page, "login")
        self.stack.set_visible_child_name("login")
        self.login_pid = None
        term.spawn_async(Vte.PtyFlags.DEFAULT, lib.HOME, argv + ["--no-wait"], None, GLib.SpawnFlags.DEFAULT,
                         None, None, -1, None, lambda _t, pid, _err, _data: setattr(self, "login_pid", pid), None)
        term.grab_focus()
        self.hints = [("click", "a link opens it"), ("Ctrl+C", "copy"), ("Ctrl+V / middle-click", "paste"),
                      ("Ctrl+W", "back")]
        self.host.show_hints()

    def login_key(self, term, keyval, state):
        """Ctrl+W (or Alt+←) leaves the login page; Ctrl+C copies the selection (with none it's Ctrl+C),
        Ctrl+V pastes (a sign-in code); every other key is the terminal's."""
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if (ctrl and keyval in (Gdk.KEY_w, Gdk.KEY_W)) or (state & Gdk.ModifierType.ALT_MASK and keyval == Gdk.KEY_Left):
            self.back()
            return True
        if ctrl and keyval in (Gdk.KEY_c, Gdk.KEY_C) and term.get_has_selection():
            term.copy_clipboard_format(Vte.Format.TEXT)
            term.unselect_all()
            self.say("Copied")
            return True
        if ctrl and keyval in (Gdk.KEY_v, Gdk.KEY_V):
            self.paste(term)
            return True
        return False

    def paste(self, term, primary=False):
        """The clipboard's text typed into the login, as keys (a terminal's own paste comes in paste
        brackets, which agy's code field ignored): a sign-in code, one line."""
        display = term.get_display()
        board = display.get_primary_clipboard() if primary else display.get_clipboard()

        def got(_board, result):
            try:
                text = board.read_text_finish(result) or ""
            except GLib.Error:
                text = ""
            text = text.strip()
            if not text:
                return self.say("Nothing to paste: copy the code first", "bad")
            term.feed_child(text.encode())
            term.grab_focus()
            self.say(f"Pasted {len(text)} characters: Enter sends it")
        board.read_text_async(None, got)

    def open_link(self, term, x, y):
        """A click on a link (not the end of a drag that selected text) opens it in the browser."""
        if term.get_has_selection():
            return
        url = term.check_hyperlink_at(x, y) or (term.check_match_at(x, y) or (None,))[0]
        if url and url.startswith(("https://", "http://")):   # (a program can put any address behind its text)
            subprocess.Popen(["xdg-open", url], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say("Opened the sign-in page in the browser")

    def back(self):
        """To the cards, ending a login still running."""
        if self.login_pid:
            try:
                os.kill(self.login_pid, 15)
            except OSError:
                pass
        self.stack.set_visible_child_name("cards")
        self.set_hints()
        self.focus_list()

    def login_done(self, h, a):
        """The login ended: a new account is named after its email, or goes again if it isn't logged in
        (or is one already there, the same email)."""
        self.login_pid = None
        fresh, self.fresh = self.fresh == (h, a), None
        who = lib.account_login(h, a).get("email")
        same = lib.name_from_email(h, a) if who else None
        if fresh and (not who or same):
            lib.remove_account(h, a)
            msg = (f"That's {lib.account_label(h, same)} already: not added again" if same
                   else "Not logged in: the account wasn't added")
        else:
            msg = f"{lib.account_label(h, a)}: logged in as {who}" if who else f"{lib.account_label(h, a)}: not logged in"
        self.usage[(h, a)] = lib.account_usage(h, a)
        self.back()
        self.paint_side()
        self.paint(self.selected())
        self.refresh()   # its usage, now that it can be asked
        self.say(msg, "ok" if who and not same else "bad")

    def remove(self, h, a):
        if self.removing != (h, a):   # first: ask
            self.removing = (h, a)
            self.say(f"Removing {lib.account_label(h, a)} logs it out here and drops it on every PC: again to confirm")
            return self.paint(self.selected())
        self.removing = None
        shown = lib.account_label(h, a)
        err = lib.remove_account(h, a)
        if err:
            self.paint(self.selected())
            return self.say(err, "bad")
        self.paint_side()
        self.paint(max(self.selected() - 1, 0))
        self.say(f"{shown} removed")

    def start_rename(self, h, a):
        self.renaming = (h, a)
        self.paint(next((n for n, it in enumerate(self.items) if it == ("use", h, a)), self.selected()))

    def rename(self, h, a, name):
        """The name the account is shown by, everywhere ("": its own again)."""
        self.renaming = None
        lib.set_account_label(h, a, name)
        subprocess.Popen([AGENTMUX, "account", "name", a, name, h], start_new_session=True,
                         stdout=subprocess.DEVNULL)   # agentmux's status bar and sidebars show it
        self.paint_side()
        self.paint(self.selected())
        self.focus_list()
        self.say(f"Shown as {lib.account_label(h, a)}")

    def clicked(self, i):
        """A click on an account's card puts the shown thread on it, as Enter does; it never makes it the
        default (Make default, Ctrl+D do): with no thread of that agent shown, the click only selects it."""
        item = self.items[i]
        if item and (item[0] != "use" or (self.current and self.current[0] == item[1])):
            self.choose(item)

    def choose(self, item):
        kind, h, a = item
        if kind in ("new", "add"):   # + Add account (or a name typed in the search): made, and its login runs
            a, err = lib.new_account(h, a or "")
            if err:
                return self.say(err, "bad")
            self.fresh = (h, a)   # not logged in when the login ends: it goes again
            self.usage[(h, a)] = {}
            self.search.set_text("") if self.search.get_text() else self.paint()   # with it listed
            self.paint_side()
            return self.login(h, a)
        if self.current and self.current[0] == h:
            if a != self.current[1]:
                err = lib.switch_refusal(self.thread)   # said here, the panel left open: not after it's gone
                if err:
                    return self.say(err, "bad", 8)
                self.done("account", "switch", self.thread, a)
        else:
            self.make_default(h, a)

    def key_early(self, keyval, state):
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and len(self.harnesses) > 1:   # the next agent
            step = -1 if keyval == Gdk.KEY_ISO_Left_Tab or state & Gdk.ModifierType.SHIFT_MASK else 1
            self.show_agent(self.harnesses[(self.harnesses.index(self.h) + step) % len(self.harnesses)])
            return True
        return self.reorder_key(keyval, state)

    def reorder_key(self, keyval, state):
        """Shift+↑ / Shift+↓: the selected account a place up / down (Alt+↑↓ is the app's: the next thread)."""
        if not state & Gdk.ModifierType.SHIFT_MASK or keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        i = self.selected()
        if not self.renaming and not self.search.get_text().strip() and 0 <= i < len(self.items) \
                and self.items[i] and self.items[i][0] == "use":
            self.shift(*self.items[i][1:], -1 if keyval == Gdk.KEY_Up else 1)
        return True

    def key(self, keyval, state):
        if (self.renaming or self.removing) and keyval == Gdk.KEY_Escape:   # not after all
            self.renaming = self.removing = None
            self.paint(self.selected())
            self.focus_list()
            return True
        if self.reorder_key(keyval, state):
            return True
        if keyval == Gdk.KEY_Delete and not self.search.get_text():
            i = self.selected()
            if 0 <= i < len(self.items) and self.items[i] and self.items[i][0] == "use" and self.items[i][2] != "main":
                self.remove(*self.items[i][1:])
            return True
        if keyval == Gdk.KEY_F2:
            i = self.selected()
            if 0 <= i < len(self.items) and self.items[i] and self.items[i][0] == "use":
                self.start_rename(*self.items[i][1:])
            return True
        if keyval == Gdk.KEY_F5:
            self.refresh(force=True)
            return True
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_d, Gdk.KEY_D):
            i = self.selected()
            if 0 <= i < len(self.items) and self.items[i] and self.items[i][0] == "use":
                self.make_default(*self.items[i][1:])
            return True
        return super().key(keyval, state)


# ---- Open project: a folder browser -------------------------------------------------------------
class Project(Picker):
    title = "Open project"
    icon = ""
    placeholder = "Search, or type a path"
    find_box = True

    def __init__(self, app=False):
        super().__init__()
        self.app = app                            # the agentmux app opened it: it goes to the project picked
        self.root = lib.projects_root()
        self.setup = self.root is None            # first run: choosing the projects folder
        self.cwd = self.root or lib.HOME
        self.children, self.inside = [], {}       # the shown folder's; a folder that's no repo -> the repos in it
        self.opened = set(lib.projects())
        self.index = {}                           # folder -> every folder below it (for search), built lazily
        if self.setup:
            self.title = "Choose your projects folder"
        self.marks, self.marking = [], 0          # rows still to get their project's own picture
        self.set_hints()

    def set_hints(self):
        if self.setup:
            self.hints = [("Enter / →", "look inside"), ("←", "back"), ("Ctrl+Enter", "use this folder"), ("Esc", "close")]
        else:
            self.hints = [("Enter", "open"), ("→", "look inside"), ("←", "back"),
                          *([] if self.cwd == self.root else [("Ctrl+Enter", "open this folder"), ("Ctrl+R", "start here")]), ("Esc", "close")]

    def above(self):
        self.crumbs = box(False, 2, classes=("crumbs",))
        self.crumbs.set_hexpand(True)
        self.here = button("Use this folder" if self.setup else "Open this folder", lambda: self.use(self.cwd),
                           *(["primary"] if self.setup else ["pick-here"]), tooltip="Ctrl+Enter")
        line = box(False, 8, self.crumbs, self.here)
        line.set_margin_bottom(12)
        return [line]

    def build(self):
        self.children = self.sorted(subdirs(self.cwd))
        page = super().build()
        self.arrived()
        return page

    # ---- moving around ----
    def go(self, path, select=None):
        self.cwd = os.path.abspath(os.path.expanduser(path))
        self.children = self.sorted(subdirs(self.cwd))
        self.arrived()
        self.host.show_hints()
        if self.search.get_text():
            self.search.set_text("")   # repaints
        else:
            self.paint()
        i = next((n for n, it in enumerate(self.items) if it and it[1] == select), None)
        self.select(i or 0)

    def arrived(self):
        """What's over and under the list, for the folder shown."""
        self.draw_crumbs()
        self.here.set_visible(self.setup or self.cwd != self.root)   # (the folder they're all in is no project itself)
        self.set_hints()
        repos = sum(is_repo(p) for p in self.children)
        self.set_subtitle(f"{repos} project{'s' * (repos != 1)}" if repos else "")

    def sorted(self, paths):
        """The one worked in last first (a folder of projects: any of them), then those with no project in them."""
        self.inside = {p: [r for r in subdirs(p) if is_repo(r)] for p in paths if not is_repo(p)}
        return sorted(paths, key=lambda p: -max(map(worked, self.inside.get(p, [p])), default=0))   # (else by name, as they were)

    def up(self):
        parent = os.path.dirname(self.cwd)
        if parent != self.cwd:
            self.go(parent, select=self.cwd)

    def draw_crumbs(self):
        """~ › code › starter-kits, each part a button that goes there."""
        clear(self.crumbs)
        parts, path = [], self.cwd
        while True:
            parts.append(path)
            parent = os.path.dirname(path)
            if path == lib.HOME or parent == path:
                break
            path = parent
        for k, p in enumerate(reversed(parts)):
            if k:
                self.crumbs.append(label("›", "dim"))
            name = tilde(p) if p == lib.HOME or os.path.dirname(p) == p else os.path.basename(p)
            b = button(name, lambda p=p: self.go(p), "flat")
            if p == self.cwd:
                b.add_css_class("bold")
            self.crumbs.append(b)

    # ---- the list ----
    def rows(self, q):
        if not q:
            for p in self.children:
                yield ("dir", p), self.folder(p, os.path.basename(p), ""), True
            if not self.children:
                yield None, uikit.empty("\uf07b", "No folders in here", "Open this folder itself, or go back."), False
            return
        if q[0] in "/~":   # a path: the typed folder's subfolders that start with what follows the last /
            base, _, prefix = os.path.expanduser(q).rpartition("/")
            base = os.path.normpath(base or "/")
            if not prefix and not self.setup and os.path.isdir(base) and base not in ("/", lib.HOME, self.root):   # typed whole: that one
                yield ("dir", base), self.folder(base, os.path.basename(base), tilde(os.path.dirname(base))), True
            for p in subdirs(base):
                name = os.path.basename(p)
                if name.lower().startswith(prefix.lower()):
                    yield ("dir", p), self.folder(p, name, tilde(base), set(range(len(prefix)))), True
            return
        found = []
        for p in self.search_index():
            rel = os.path.relpath(p, self.cwd)
            m = fuzzy(q, os.path.basename(p), rel)
            if m:
                found.append((m[0] - rel.count("/") * 5, p, m[1], m[2], rel))
        found.sort(key=lambda f: -f[0])
        for _, p, nh, dh, rel in found[:300]:
            yield ("dir", p), self.folder(p, os.path.basename(p), rel if "/" in rel else "", nh, dh), True
        if not found:
            yield None, uikit.empty("\uf002", f"Nothing named \u201c{q}\u201d in here", "A path starting with / or ~ works too."), False

    def folder(self, path, name, where, nh=(), dh=()):
        """A folder's row. A project (a git repo): its picture, its branch unless that's the usual one, and how long ago
        something was last done in it. Another folder: how many projects are in it, and an arrow that looks inside."""
        repo = is_repo(path)
        slot = Gtk.CenterBox(center_widget=uiframe.mark(os.path.relpath(path, lib.HOME + "/code"), "pick-proj") if repo else icon("\uf07b", "pick-folder", size=18),
                             css_classes=["pick-slot"], valign=Gtk.Align.CENTER)
        if repo:
            self.marks.append((slot, path))
            self.marking = self.marking or GLib.idle_add(self.mark_next, priority=GLib.PRIORITY_LOW)
        text = box(True, 1, label(marked(name, nh, HIT), "pick-name", markup=True, ellipsize=True))
        if where:
            text.append(label(marked(where, dh, HIT), "setting-sub", markup=True, ellipsize=True))
        text.set_hexpand(True)
        text.set_valign(Gtk.Align.CENTER)
        end = []
        if repo:
            b = branch(path)
            if b not in ("", "main", "master"):
                end.append(box(False, 5, icon("\ue725", "dim", size=12), label(b if len(b) < 28 else b[:27] + "\u2026", "pick-end")))
        elif n := len(self.inside.get(path, ())):
            end.append(label(f"{n} project{'s' * (n != 1)}", "pick-end"))
        if path in self.opened:
            end.append(label("Already open", "pick-tag"))
        if repo:
            end.append(label(touched(worked(path)), "pick-end", "pick-age", xalign=1.0))
        elif self.setup:   # (the row itself goes in)
            end.append(icon("\uf054", "dim", size=11))
        else:
            into = button("", lambda: self.go(path), "flat", "pick-into", icon="\uf054", tooltip="Look inside (\u2192)")
            into.set_focusable(False)   # (the search keeps the keyboard)
            into.set_valign(Gtk.Align.CENTER)
            end.append(into)
        return box(False, 12, slot, text, *end)

    def paint(self, select=0):
        self.marks = []
        super().paint(select)

    def mark_next(self):
        """The projects' own pictures, one between two frames (finding one takes a moment, and there are dozens)."""
        if not self.marks:
            self.marking = 0
            return False
        slot, path = self.marks.pop(0)
        try:
            logo = agentlogos.project(path, 22)
        except Exception:
            logo = None
        if logo:
            slot.set_center_widget(logo)
        return True

    def search_index(self):
        """Every folder up to SEARCH_DEPTH below the shown one (cached per folder)."""
        if self.cwd not in self.index:
            out, todo = [], [(self.cwd, 0)]
            while todo and len(out) < SEARCH_LIMIT:
                path, depth = todo.pop(0)
                for p in subdirs(path):
                    out.append(p)
                    if depth + 1 < SEARCH_DEPTH and not is_repo(p):   # a repo's insides aren't projects
                        todo.append((p, depth + 1))
            self.index[self.cwd] = out
        return self.index[self.cwd]

    # ---- choosing ----
    def choose(self, item, into=False):
        if into or self.setup:   # (choosing where the projects are is done with the button over the list)
            return self.go(item[1])
        self.open(item[1])

    def open(self, path):
        if self.app:   # its new thread's page is there for the project at once; what follows is agentmux's part
            try:
                Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
                    "agentmux.app", "/agentmux/app", "org.gtk.Actions", "Activate",
                    GLib.Variant("(sava{sv})", ("project", [GLib.Variant("s", path)], {})), None, Gio.DBusCallFlags.NO_AUTO_START, 2000)
            except GLib.Error:   # closed since: the project opens all the same
                pass
        self.done("project", path)

    def use(self, path):
        """The folder that's shown, whatever it is."""
        if self.setup:   # the root is set; now browse it and pick a project
            lib.set_projects_root(path)
            self.root, self.setup = path, False
            self.window.set_title(Project.title)
            self.here.set_label("Open this folder")
            self.here.remove_css_class("primary")
            self.here.add_css_class("pick-here")
            self.set_hints()
            self.host.show_hints()
            self.say(f"Projects folder: {tilde(path)}")
            return self.go(path)
        if path == self.root:
            return self.say("All your projects are in here: pick one", "bad", 4)
        self.open(path)

    def key_early(self, keyval, state):
        text = self.search.get_text()
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and state & Gdk.ModifierType.CONTROL_MASK:
            self.use(self.cwd)
            return True
        if keyval == Gdk.KEY_Right and self.search.get_position() == len(text):   # the caret at the end
            i = self.selected()
            if i >= 0 and self.items[i]:
                self.choose(self.items[i], into=True)
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_BackSpace) and not text:
            self.up()
            return True
        return False

    def key(self, keyval, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        if ctrl and keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.use(self.cwd)
            return True
        if ctrl and keyval in (Gdk.KEY_r, Gdk.KEY_R) and not self.setup:
            lib.set_projects_root(self.cwd)
            self.root = self.cwd
            self.arrived()
            self.host.show_hints()
            self.say(f"It starts at {tilde(self.cwd)} from now on")
            return True
        return super().key(keyval, state)


# ---- Quit agentmux: are you sure? ---------------------------------------------------------------
class Quit(View):
    """Ctrl+Alt+Q: what quitting cuts short (agentmux passes it, a line each), what survives it, and
    the two buttons. Enter quits, Esc cancels."""
    floats = True   # Modern: a floating window as the other panels (a backdrop behind these alone looked out of place)
    title, subtitle = "Quit agentmux", ""
    icon = "\U000f06a9"
    interval = 0
    hints = [("Enter", "quit"), ("Esc", "cancel")]

    def __init__(self, running):
        super().__init__()
        self.running = running

    def build(self):
        rows = [label("Still running: it stops." if self.running else "Nothing is running.",
                      "bold" if self.running else "dim")]
        for line in self.running:
            rows.append(box(False, 10, label("\u25cf", "amber", "pick-glyph"), label(line, ellipsize=True)))
        notes = box(True, 4,
                    label("Threads come back the next time it opens.", "dim"),
                    label("Threads open in VS Code keep running. Terminals don't come back.", "dim"))
        notes.set_margin_top(14)
        quit_btn = button("Quit agentmux", self.confirm, "danger")
        buttons = box(False, 8, label(""), button("Cancel", self.close, "flat"), quit_btn)
        buttons.get_first_child().set_hexpand(True)
        buttons.set_margin_top(18)
        page = box(True, 6, *rows, notes, buttons)
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(18)
        GLib.idle_add(lambda: quit_btn.grab_focus() and False)
        return page

    def confirm(self):
        subprocess.Popen([AGENTMUX, "quit", "--yes"], start_new_session=True)
        self.close()

    def key(self, keyval, state):
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.confirm()
        elif keyval == Gdk.KEY_Escape:
            self.close()
        else:
            return False
        return True


# ---- Queue: messages for a thread, typed in one at a time as it finishes a turn --------------------
class Queue(View):
    """Ctrl+Alt+J: a line to write the thread's next message in (Enter queues it: typed in when its turn
    ends, at once if it's idle), over what's queued already, oldest first: a click on one takes it back
    into the line to edit, its × drops it. Only your text goes in, nothing added."""
    floats = True   # Modern: a floating window as the other panels (a backdrop behind these alone looked out of place)
    title = "Queue"
    icon = "\U000f0c05"   # tray-full
    interval = 0
    hints = [("Enter", "queue"), ("Esc", "close")]
    css = CSS

    def __init__(self, name):
        super().__init__()
        self.name = name
        t = next((t for t in lib.threads() if t["name"] == name), None)
        self.subtitle = (lib.clean_title(t["title"]) if t else "") or f"thread #{name.rsplit(lib.SEP, 1)[-1]}"
        self.items = lib.queued(name)

    def build(self):
        self.entry = Gtk.Entry(placeholder_text="the next message, sent when its turn ends", hexpand=True)
        self.entry.connect("activate", lambda *_: self.add())
        self.list = box(True, 4)
        self.note = label("", "dim")
        page = box(True, 10, self.entry, self.note, scrolled(self.list))
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(18)
        self.paint()
        GLib.idle_add(lambda: self.entry.grab_focus() and False)
        return page

    def paint(self):
        clear(self.list)
        self.note.set_text(f"{len(self.items)} queued" + ("" if MODERN else ", oldest first: a click edits one") if self.items else
                           "Nothing queued.")
        for i, text in enumerate(self.items):
            edit = button(text.replace("\n", " ⏎ "), lambda i=i: self.edit(i), "flat")
            edit.get_child().set_xalign(0.0)
            edit.get_child().set_ellipsize(Pango.EllipsizeMode.END)
            edit.set_hexpand(True)
            self.list.append(box(False, 6, label(f"{i + 1}", "dim", "pick-glyph"), edit,
                                 button("\u00d7", lambda i=i: self.drop(i), "flat", tooltip="drop it")))

    def save(self):
        lib.set_queue(self.name, self.items)

    def add(self):
        text = self.entry.get_text().strip()
        if not text:
            return
        self.items = lib.queued(self.name) + [text]   # a turn may have taken one meanwhile
        self.save()
        subprocess.Popen([AGENTMUX, "queue", "send", self.name], start_new_session=True)   # idle: now
        self.close()

    def edit(self, i):
        self.entry.set_text(self.items.pop(i))
        self.save()
        self.paint()
        self.entry.grab_focus()
        self.entry.set_position(-1)

    def drop(self, i):
        self.items.pop(i)
        self.save()
        self.paint()


class Rename(View):
    """e on a thread's row (agentmux rename): your own name for the thread, shown in Threads, the home screen
    and its notifications instead of the agent's title, kept across restarts. Empty: the agent's title again."""
    floats = True   # Modern: a floating window as the other panels (a backdrop behind these alone looked out of place)
    title = "Name the thread"
    icon = "\U000f03eb"   # pencil
    interval = 0
    hints = [("Enter", "save"), ("Esc", "close")]
    css = CSS

    def __init__(self, name):
        super().__init__()
        self.name = name
        of, _, aid = name.partition("@")   # "thread@id": an agent Claude Code started in it
        t = next((t for t in lib.threads() if t["name"] == of), None)
        rec = lib.read_state().get("sessions", {}).get(of)
        a = next((a for a in lib.side_agents(rec, 0) if a["id"] == aid), None) if aid and rec else None
        self.agent_title = a["title"] if a else (lib.clean_title(t["title"]) if t else "") or f"thread #{name.rsplit(lib.SEP, 1)[-1]}"
        self.subtitle = f"{lib.project_name(t['project'])} #{name.rsplit(lib.SEP, 1)[-1]}" if t else name
        self.current = lib.read_state().get("names", {}).get(name, "")

    def explain(self, page):
        if MODERN:
            page.get_last_child().set_visible(False)
            self.entry.set_tooltip_text(page.get_last_child().get_text())

    def build(self):
        self.entry = Gtk.Entry(text=self.current, placeholder_text=self.agent_title, hexpand=True)
        self.entry.connect("activate", lambda *_: self.save())
        note = label("Empty: back to the agent's own title.", "dim")   # the field's tooltip in Modern (explain)
        page = box(True, 10, self.entry, note)
        self.explain(page)
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(18)
        GLib.idle_add(lambda: self.entry.grab_focus() and False)
        return page

    def save(self):
        lib.set_thread_name(self.name, self.entry.get_text())
        subprocess.Popen([AGENTMUX, "redraw"], start_new_session=True)   # the sidebars and home show it now
        self.close()


class Note(Rename):
    """N on a thread's row (agentmux note): a line of your own about the thread ("waiting on the client",
    "phase 2 next"), shown under its name in Threads and in its details, and found by the sidebar's search.
    Empty: no note."""
    title = "Note on the thread"
    icon = "\U000f082e"   # notebook

    def __init__(self, name):
        super().__init__(name)
        self.current = lib.read_state().get("notes", {}).get(name, "")

    def build(self):
        page = super().build()
        self.entry.set_placeholder_text(f"About {self.agent_title}")
        self.entry.set_max_length(120)
        page.get_last_child().set_text("Shown under its name in Threads. Empty: no note.")
        self.explain(page)
        return page

    def save(self):
        lib.set_note(self.name, self.entry.get_text())
        subprocess.Popen([AGENTMUX, "redraw"], start_new_session=True)
        self.close()


def main():
    kind = sys.argv[1] if len(sys.argv) > 1 else "project"
    if kind == "harness":
        run(Harness(), "panels.newthread", (620, 440))
    elif kind == "account":
        run(Account(sys.argv[2] if len(sys.argv) > 2 else ""), "panels.agentaccounts", (1040, 700))
    elif kind == "quit":
        run(Quit(sys.argv[2:]), "panels.quitagentmux", (560, 300))
    elif kind == "queue":
        run(Queue(sys.argv[2]), "panels.agentqueue", (620, 380))
    elif kind == "switch":
        run(Switch(), "panels.agentswitch", (620, 520))
    elif kind == "rename":
        run(Rename(sys.argv[2]), "panels.agentrename", (560, 200))
    elif kind == "note":
        run(Note(sys.argv[2]), "panels.agentnote", (560, 200))
    else:
        run(Project("--app" in sys.argv), "panels.openproject", (820, 600))


if __name__ == "__main__":
    main()
