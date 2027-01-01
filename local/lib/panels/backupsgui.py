#!/usr/bin/env panel
# backupsgui.py — Backups (Super + Ctrl + H): every backup of this PC in one window. Running it again closes it.
#
#   Overview       each backup, when it last ran and whether it's fine; what needs a look; what no backup covers
#   Code           codesync's copy of ~/code on the HDD: sync now, pause, the drives (all of it: the Code Sync panel)
#   Old versions   the files a sync replaced or deleted, by day: open a folder, a file shows its versions of every day;
#                  Put back copies one into the code folder, beside what's there, never over it
#   System         the snapshots of the system: take one, delete one, how to go back
#   GitHub         the projects with work that's only on this PC
#   Other copies   the ones made by hand or by a tool: open, move to the Trash (not one with projects in it)
#
#   ↑↓ or 1-6  page     s  sync now     p  pause / resume     n  new snapshot     Backspace  up a folder     F5  read again
# What's read and done is backuplib.py's; codesync's words and drives are syncgui.py's.
import datetime, json, os, signal, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import hushed, Stays, Gdk, GLib, Gtk, View, box, button, clear, dropdown, icon, label, rule_heading, run, scrolled, setting_row, themelib
import backuplib as B
import syncgui, uiframe
from syncgui import REASON, STATUS, drive, explain, path_label, plural, took
from syncpanel import SETTINGS, secs, tilde
from uikit import busy, confirm, empty, failed, item, loading, search
from updatesgui import in_words, when

cs = B.cs
MODERN = True   # one layout in every style
HERE = os.path.dirname(os.path.abspath(__file__))
G = {"overview": "\U000f0498", "code": "\U000f04e6", "old": "\uf1da", "system": "\uf108", "github": "\uf0c2", "copies": "\uf1b3"}
NAMES = {"overview": "Overview", "code": "Code", "old": "Old versions", "system": "System", "github": "GitHub", "copies": "Other copies"}
SAYS = {"code": "Your projects, copied to the hard drive", "old": "Files you changed or deleted",
        "system": "Snapshots to go back to after a bad update", "github": "Your projects, away from this PC",
        "copies": "Made by hand or by a tool"}
USES = {"overview": ("sync", "snaps", "github", "copies", "personal", "days"), "code": ("sync",), "old": ("days", "folder", "cfg"),
        "system": ("snaps", "sizes"), "github": ("github",), "copies": ("copies",)}   # a page is drawn again when one of these changes
MOST = 400   # rows of a folder shown
GREEN, AMBER, RED = "#9ece6a", "#e0af68", "#f7768e"


def day_words(day):
    d = datetime.date.fromisoformat(day)
    ago = (datetime.date.today() - d).days
    return {0: "Today", 1: "Yesterday"}.get(ago) or f"{d:%a} {d.day} {d:%b}"


def spawn(*argv):
    subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def section(title, sub, *children):
    """A part of a page: a card in Modern, under a ruled heading in Terminal."""
    if MODERN:
        return uiframe.card(uiframe.titled(title, sub), *children)
    return box(True, 8, rule_heading(title), *([label(sub, "setting-sub", wrap=True)] if sub else []), *children)


def lines(*rows):
    """Rows under each other; one with a `go` opens it on a click."""
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["bk-list"])
    lst.connect("row-activated", lambda _l, row: row.get_child().go and row.get_child().go())
    for w in rows:
        w.go = getattr(w, "go", None)
        lst.append(Gtk.ListBoxRow(child=w, activatable=bool(w.go), focusable=bool(w.go)))
    return lst


def row(lead, title, sub, *controls, go=None):
    w = item(uiframe.tile(lead) if isinstance(lead, str) else lead, title, sub, *controls)
    w.go = go
    return w


def named(lead, name):
    """A table's first cell: a project's mark or an icon, and the name."""
    text = label(name, ellipsize=True)
    text.set_hexpand(True)
    return box(False, 10, icon(lead, "bk-icon") if isinstance(lead, str) else lead, text)


def quiet(text, xalign=0.0):
    return label(text, "setting-sub", "numbers", xalign=xalign, ellipsize=xalign == 0)


def acts(*buttons, hidden=False):
    """A row's buttons, at its end; hidden: shown while the row is pointed at or has the keyboard."""
    b = box(False, 4, Gtk.Box(hexpand=True), *buttons, classes=("bk-acts", *(["bk-hidden"] if hidden else [])))
    for w in buttons:
        w.set_valign(Gtk.Align.CENTER)
    return b


def number(name, value, note, colour="", go=None):
    """A number tile, a click on it opening its page."""
    w = uiframe.stat(name, value, note, *([colour] if colour else []))
    if go:
        w.add_css_class("bk-go")
        w.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        click = Gtk.GestureClick()
        click.connect("released", lambda *_: go())
        w.add_controller(click)
    return w


def legend(*parts):
    """What a ring's colours are: [(name, number, colour class)]."""
    out = box(True, 8, *(box(False, 9, label("\u25cf", c or "dim"), label(name, "sub", ellipsize=True), Gtk.Box(hexpand=True), label(f"{n}", "bold", "numbers"))
                         for name, n, c in parts))
    out.set_valign(Gtk.Align.CENTER)
    out.set_hexpand(True)
    return out


class Backups(View):
    title = "Backups"
    icon = G["overview"]
    framed = False   # Modern: uiframe.Frame draws the window's inside
    interval = 2.0   # codesync's state only; the rest is read when it opens, after an action and with F5
    css = """
    .bk-nav { margin: 12px 10px; }
    .bk-nav > row { padding: 7px 12px; }
    .bk-page { padding: 18px 20px 20px 20px; }
    .bk-list > row { padding: 6px 2px; margin: 0; border-bottom: 1px solid alpha(#3b4261, .4); }
    .bk-list > row:last-child { border-bottom: none; }
    .bk-list > row:hover:not(.activatable) { background: none; }
    .bk-crumb { padding: 2px 6px; }
    .bk-hidden { opacity: 0; }
    row:hover .bk-hidden, row:focus-within .bk-hidden { opacity: 1; }
    .bk-terminal .fact { min-width: 24px; color: #6b8fe0; }
    .bk-terminal .pill { font-size: 9pt; }
    .bk-terminal .card { background: none; box-shadow: none; border-radius: 0; border: 1px solid alpha(#3b4261, .7); padding: 12px 14px; }
    .bk-terminal .setting-sub.amber { color: #e0af68; } .bk-terminal .setting-sub.red { color: #f7768e; } .bk-terminal .setting-sub.green { color: #9ece6a; }
    .bk-terminal .bk-go:hover { background: #292e42; }
    .bk-terminal .stat { font-size: 16pt; font-weight: bold; color: #c0caf5; }
    .bk-terminal .mtable > row { padding: 0; margin: 0; border-bottom: 1px solid alpha(#3b4261, .4); }
    .bk-terminal .mtable > row:last-child { border-bottom: none; }
    .bk-terminal .mtable > row:hover:not(.activatable) { background: none; }
    .bk-terminal .mrow { padding: 5px 4px; }
    .bk-terminal .chead { color: #565f89; font-size: 9pt; }
    .bk-terminal .bk-icon { color: #6b8fe0; }
    .bk-terminal .mtiles > flowboxchild { padding: 0; }
    .bk-terminal .mtile { border: 1px solid alpha(#3b4261, .7); padding: 7px 9px; }
    .bk-terminal .mtiles > flowboxchild:hover .mtile, .bk-terminal .mtiles > flowboxchild:focus .mtile { background: #292e42; }
    .bk-terminal .mark { font-size: 9pt; font-weight: bold; min-width: 24px; min-height: 22px; background: #292e42; color: #6b8fe0; }
    .bk-terminal .mark.green { color: #9ece6a; } .bk-terminal .mark.violet { color: #bb9af7; } .bk-terminal .mark.amber { color: #e0af68; }
    .bk-terminal .mark.red { color: #f7768e; } .bk-terminal .mark.cyan { color: #7dcfff; }
    levelbar trough { background: #292e42; border: none; padding: 0; min-height: 5px; }
    levelbar block { min-height: 5px; border: none; background: #6b8fe0; }
    levelbar block.empty { background: transparent; }
    levelbar.yellow block.filled { background: #e0af68; }
    levelbar.red block.filled { background: #f7768e; }
    """

    def __init__(self):
        super().__init__()
        self.page, self.drawn = "overview", None
        self.data = {}             # snaps, github, copies, personal, days: None or missing until read
        self.measured = None       # the snapshots their sizes were last asked for
        self.wrong = {}            # the ones that couldn't be read: why
        self.day, self.rel = None, ""            # the old versions' place
        self.file = None           # …or one file of it, shown with its versions
        self.quiet_ones, self.all_shown = set(), False   # projects with only git's own files that day; shown too
        self.asked = 0             # the folder read last asked for: an older answer is dropped
        self.load()

    @property
    def hints(self):
        more = {"old": [("Backspace", "up a folder")], "system": [("n", "new snapshot")]}.get(self.page, [])
        return [("↑↓", "page"), ("s", "sync now"), ("p", "resume" if self.paused else "pause"), *more, ("F5", "read again"), ("Esc", "close")]

    # ---- reading -----------------------------------------------------------------------------------
    def load(self):
        self.state, self.cfg = cs.load_state(), cs.settings()
        self.paused, self.pid = os.path.exists(cs.PAUSED), cs.service_pid()
        st = self.state.get("status", "off")
        self.st = st if self.pid or (st == "restoring" and cs.restoring()) else "off"

    def read(self, *names):
        """Read these again, each in its own thread: the quick ones show while the disks are still measured."""
        for name in names or ("snaps", "github", "copies", "personal", "days"):
            threading.Thread(target=self.read_one, args=(name,), daemon=True).start()

    def read_one(self, name):
        got = wrong = None
        try:
            got = {"snaps": B.snapshots, "github": B.github, "copies": B.copies, "personal": B.personal, "days": B.days}[name]()
            if name == "snaps":
                got, wrong = got
        except Exception as e:   # one that can't be read leaves the others alone
            wrong = str(e) or type(e).__name__
        GLib.idle_add(self.has, name, got, wrong)

    def has(self, name, got, wrong):
        self.data[name], self.wrong[name] = got, wrong
        if name == "days" and got and self.day not in got:
            self.go_to(got[0])
        self.count()
        self.paint()
        self.ready(name)
        return False

    def count(self):
        """The sidebar's numbers: how many of each, and for GitHub how many need a look."""
        d, g = self.data, self.data.get("github")
        for key, n in (("old", len(d.get("days") or [])), ("system", len(d.get("snaps") or [])), ("copies", len(d.get("copies") or [])),
                       ("github", len(g["risk"]) + len(g["local"]) if g else 0)):
            r = next(r for r in self.nav if r.key == key)
            r.number.set_text(f"{n}")
            r.number.set_visible(bool(n))

    def go_to(self, day, rel="", file=None):
        """The old versions' page at that day's folder, or at one file's versions."""
        self.day, self.rel, self.file = day, rel, file
        self.asked += 1
        self.data["folder"] = self.wrong["folder"] = None

        def work(asked=self.asked):
            got = wrong = None
            try:
                got = B.versions(file) if file else B.entries(day, rel)
                if not rel and not file:
                    self.quiet_ones = {n for n, is_dir, *_x in got if is_dir and B.only_git(day, n)}
            except (OSError, ValueError) as e:
                wrong = getattr(e, "strerror", None) or str(e)
            GLib.idle_add(lambda: asked == self.asked and self.has("folder", got, wrong) and False)
        threading.Thread(target=work, daemon=True).start()
        self.paint()

    # ---- the window --------------------------------------------------------------------------------
    def build(self):
        self.nav = uiframe.nav_list() if MODERN else Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["bk-nav"])
        for key, name in NAMES.items():
            r = uiframe.nav_row(G[key], name, "")
            r.number = r.get_child().get_last_child()
            r.number.set_visible(False)
            r.key = key
            self.nav.append(r)
        self.nav.connect("row-selected", lambda _l, r: r and self.show(r.key))
        self.holder = box(True, 0)
        self.holder.set_hexpand(True)
        side = box(True, 0, scrolled(self.nav), classes=() if MODERN else ("side",))
        if MODERN:
            root = uiframe.Frame(side, self.holder, self.nav)
        else:
            side.set_size_request(210, -1)
            root = box(False, 0, side, self.holder, classes=("bk-terminal",))
        self.nav.select_row(self.nav.get_row_at_index(list(NAMES).index(self.page)))
        self.wait_for("github", "snaps")   # GitHub's card has a place only once it's read
        self.read()
        return root

    def show(self, page):
        self.page = page
        self.paint()
        if self.host and not getattr(self.host, "status_timer", 0):
            self.host.show_hints()

    def open_page(self, page):
        self.nav.select_row(self.nav.get_row_at_index(list(NAMES).index(page)))

    def seen(self):
        """What the page on show is drawn from: drawn again only when it changes, or the "… ago" words do."""
        sync = (json.dumps(self.state, sort_keys=True, default=str), repr(self.cfg), self.st, self.paused, int(time.time() // 30))
        return self.page, self.day, self.rel, self.file, [sync if k == "sync" else sync[1] if k == "cfg" else (k in self.data, repr(self.data.get(k)), self.wrong.get(k))
                                                          for k in USES[self.page]]

    def paint(self, force=False):
        if not hasattr(self, "holder"):
            return
        seen = self.seen()
        if seen == self.drawn and not force:
            return
        stays = self.drawn and self.drawn[:4] == seen[:4]   # the same page: it keeps its place
        at = self.scroller.get_vadjustment().get_value() if stays else 0
        self.drawn = seen
        clear(self.holder)
        actions, cards, state = getattr(self, "page_" + self.page)()
        if MODERN:
            page = uiframe.stage(G[self.page], NAMES[self.page], actions, *cards, after=[state] if state else [])
            self.scroller = page.scroller
        else:
            title = label(NAMES[self.page], "heading")
            head = box(False, 10, title, *([state] if state else []), Gtk.Box(hexpand=True), *actions)
            for w in list(head):
                w.set_valign(Gtk.Align.CENTER)
            head.set_margin_start(20)
            head.set_margin_end(20)
            head.set_margin_top(16)
            self.scroller = scrolled(box(True, 22, *cards, classes=("bk-page",)))
            page = box(True, 0, head, self.scroller)
        page.set_vexpand(True)
        self.holder.append(page)
        if at:
            GLib.idle_add(lambda s=self.scroller: s.get_vadjustment().set_value(at) and False)

    def waiting(self, name, words):
        """The loading or failed notice for something not read yet; None once it's there."""
        if self.wrong.get(name):
            return failed(self.wrong[name], lambda: (self.data.pop(name, None), self.wrong.pop(name), self.paint(), self.again(name)),
                          title="Couldn't read it")
        return loading(words) if self.data.get(name) is None else None

    def again(self, name):
        self.go_to(self.day, self.rel, self.file) if name == "folder" else self.read(name)

    # ---- the pages: (actions, cards, the state's pill) ------------------------------------------------
    def code_state(self):
        words, bad = STATUS.get(self.st, STATUS["ok"])
        return uiframe.pill(words.rstrip("…"), "red" if bad else {"ok": "green", "paused": "amber", "pending": "amber"}.get(self.st, "accent"))

    def numbers(self):
        """The Overview's tiles: each backup in a number and a line."""
        d, last, tot = self.data, self.state.get("last_sync"), self.state.get("totals") or {}
        words, bad = STATUS.get(self.st, STATUS["ok"])
        note = (f"Copied {cs.ago(last)}" if last else "Never copied") if self.st == "ok" else words
        out = [number("Code", cs.human(tot.get("size", 0)), note, "red" if bad else {"paused": "amber"}.get(self.st, ""), lambda: self.open_page("code"))]

        def one(name, key, value, note, colour=""):
            if self.wrong.get(key):
                value, note, colour = "\u2013", "Can't read it", "red"
            elif d.get(key) is None:
                value, note, colour = "\u2013", "Checking", ""
            page = {"days": "old", "snaps": "system"}.get(key, key)
            out.append(number(name, value, note, colour, lambda: self.open_page(page)))
        ds, snaps, g = d.get("days") or [], d.get("snaps") or [], d.get("github")
        one("Old versions", "days", plural(len(ds), "day"), f"Since {day_words(ds[-1])}" if ds else "Nothing yet")
        one("Snapshots", "snaps", f"{len(snaps)}", f"Newest {when(snaps[0]['date'])}" if snaps else "Take one", "" if snaps else "amber")
        n = len(g["risk"]) + len(g["local"]) if g else 0
        total = g["total"] + len(g["local"]) if g else 0
        one("On GitHub", "github", f"{total - n} of {total}", f"{n} to look at" if n else "All there", "amber" if n else "green")
        return uiframe.spread(*out)

    def page_overview(self):
        cards, d, g = [self.numbers()], self.data, self.data.get("github")
        pair = [section("Drives", "The code and its copy", drive("Code", cs.SRC, cs.SRC),
                        drive("Backup", cs.DST, cs.MOUNT if os.path.ismount(cs.MOUNT) else None))]
        if g:
            risk, local = len(g["risk"]), len(g["local"])
            safe, total = g["total"] - risk, g["total"] + local
            parts = [("All there", safe, GREEN, "green"), ("Work only here", risk, AMBER, "amber"), ("No repo", local, RED, "red")]
            parts = [p for p in parts if p[1]]
            ring = uiframe.Ring([p[:3] for p in parts], f"{100 * safe // max(total, 1)}%", "on GitHub", total)
            line = box(False, 20, ring, legend(*((n, v, c) for n, v, _hex, c in parts)))
            line.set_vexpand(True)
            pair.append(section("GitHub", "Your projects, away from this PC", line))
        elif not self.wrong.get("github"):   # its place, or Drives halved and the rest moved down as it came
            pair.append(section("GitHub", "Your projects, away from this PC",
                                box(False, 20, uiframe.Ring([], "\u2013", "Checking", 1))))
        cards.append(uiframe.spread(*pair))
        # what's under them once the first list is whole: each answer put rows in over what was there
        if any(d.get(k) is None and not self.wrong.get(k) for k in ("github", "copies")):
            return [button("Sync now", self.sync_now, "primary", tooltip="s")], cards, None
        look = []
        if self.st in ("error", "off", "restore", "paused"):
            look.append(row("\uf071", f"Code backup: {STATUS[self.st][0].lower()}", self.state.get("detail") or explain(self.st, self.cfg),
                            go=lambda: self.open_page("code")))
        if g:
            look += [row(uiframe.mark(p), p, not_there(why), go=lambda: self.open_page("github")) for p, why in g["risk"]]
            look += [row(uiframe.mark(p), p, "No GitHub repo at all", go=lambda: self.open_page("github")) for p in g["local"]]
        for c in d.get("copies") or []:
            if c["projects"]:
                look.append(row("\uf07b", f"{tilde(c['path'])} is only on the SSD",
                                f"{plural(c['projects'], 'project')} \u00b7 {cs.human(c['size'])} \u00b7 outside the code backup",
                                go=lambda: self.open_page("copies")))
        if look:
            cards.append(section("Worth a look", "Work that has no second place yet", lines(*look)))
        own = d.get("personal")
        if own:
            cards.append(section("In no backup", "These folders are only on the SSD. Click one to open it.",
                                 uiframe.tiles([(name, "\uf07b", name, cs.human(size)) for name, size in own],
                                               lambda n: self.files(os.path.join(B.HOME, n)), width=190)))
        state = uiframe.pill(f"{len(look)} to look at", "amber") if look else uiframe.pill("All fine", "green") if g else None
        return [button("Sync now", self.sync_now, "primary", tooltip="s")], cards, state

    def page_code(self):
        s = self.state
        says = explain(self.st, self.cfg)
        about = [] if hushed(says) else [label(says, "sub", wrap=True)]
        if self.st in ("error", "restore") and s.get("detail"):
            about.append(label(s["detail"], "red", wrap=True))
        last, tot, today = s.get("last"), s.get("totals") or {}, s.get("today") or {}
        if today.get("date") != datetime.date.today().isoformat():
            today = {}
        left = int(s["last_full"] + self.cfg["full_every"] - time.time()) if s.get("last_full") else 0
        cards = [uiframe.spread(
            number("In the backup", cs.human(tot.get("size", 0)), plural(tot.get("files", 0), "file")),
            number("Today", f"{today.get('syncs', 0):,}", "copies made"),
            number("Last copy", cs.ago(last["at"]) if last else "Never",
                   f"{plural(last['changes'], 'file')} in {took(last['took'])}" if last else ""),
            number("Full check", "Paused" if self.paused else f"in {secs(left)}" if left > 0 else "Now", "every file compared"))]
        cards.append(section("Now", "", *about, drive("Code", cs.SRC, cs.SRC),
                             drive("Backup", cs.DST, cs.MOUNT if os.path.ismount(cs.MOUNT) else None)))
        recent = {}   # {project: [when, files]}, the newest first
        for at, _sign, path in s.get("recent") or []:
            recent.setdefault(path.split("/")[0], [at, 0])[1] += 1
        if recent:
            cards.append(section("Copied lately", "", uiframe.table(
                [("Project", None, 0.0), ("Files", 80, 1.0), ("Copied", 130, 1.0)],
                [(p, [named(uiframe.mark(p), p), quiet(f"{n:,}", 1.0), quiet(cs.ago(at), 1.0)]) for p, (at, n) in list(recent.items())[:8]])))
        head = [button("All settings", lambda: spawn(os.path.join(HERE, "syncgui.py")), "flat", tooltip="Folders, timing, ignore list, log"),
                button("Resume" if self.paused else "Pause", self.pause, "flat", tooltip="p"),
                button("Sync now", self.sync_now, "primary", tooltip="s")]
        return head, cards, self.code_state()

    def page_old(self):
        choices, fmt = next((c, f) for k, _t, c, f in SETTINGS if k == "trash_days")
        now = self.cfg["trash_days"]
        keep = dropdown([(c, fmt(c)) for c in sorted({*choices, now})], now, self.keep_for)
        kept = section("Keeping them", "", setting_row("Keep old versions for", "Older ones are deleted once a day", keep))
        wait = self.waiting("days", "Reading the days")
        if wait:
            return [], [wait], None
        ds = self.data["days"]
        if not ds:
            return [], [empty(G["old"], "No old versions yet", "A file you change or delete is kept here."), kept], None
        crumbs = box(False, 2)
        if self.file:
            crumbs.append(button("Back", lambda: self.go_to(self.day, self.rel), "flat", icon="\uf060", tooltip="Backspace"))
            crumbs.append(path_label(self.file, "bold"))
        else:
            crumbs.append(dropdown([(d, day_words(d)) for d in ds], self.day, self.pick_day, search=len(ds) > 7))
            parts = self.rel.split("/") if self.rel else []
            for i, name in enumerate(["All projects", *parts]):
                if i:
                    crumbs.append(label("/", "dim"))
                rel = "/".join(parts[:i])
                crumbs.append(button(name, lambda r=rel: self.go_to(self.day, r), "flat", "bk-crumb") if i < len(parts) else
                              label(name, "bold", "bk-crumb", ellipsize=True))
        crumbs.append(Gtk.Box(hexpand=True))
        body = self.waiting("folder", "Reading the folder")
        top = not self.rel and not self.file
        if not body:
            body = self.versions() if self.file else self.projects_of(crumbs) if top else self.folder()
        name, sub = (("Versions", "Newest first. Put back never replaces the file you have now.") if self.file else
                     ("Projects", "Where files were changed or deleted that day") if top else
                     ("Files", "Click a file for its other days, or point at it to put it back"))
        head = [button("Open in Files", lambda: self.files(B.old_path(self.day, self.rel)), "flat")]
        return head, [section(name, sub, crumbs, body), kept], uiframe.pill(plural(len(ds), "day"))

    def projects_of(self, crumbs):
        """A day's projects as tiles, with a box to find one; those gone from the code folder first, to be put back whole."""
        found = self.data["folder"]
        if not found:
            return empty("\uf07b", "Nothing was kept that day")
        gone = [n for n, is_dir, *_x in found if self.can_put_back(n, is_dir)]
        here = [n for n, *_x in found if n not in gone and (self.all_shown or n not in self.quiet_ones)]
        less = len(found) - len(gone) - len(here)
        out = box(True, 12)
        if gone:
            out.append(label("No longer in your code folder", "caption"))
            out.append(uiframe.table([("Name", None, 0.0), ("", 110, 1.0)], [
                (n, [named(uiframe.mark(n), n), acts(button("Put back", lambda n=n: self.put_back(self.day, n), "flat", tooltip="Copy it into the code folder"))])
                for n in gone], self.open_entry))
        if here:
            if gone:
                out.append(label("Still there", "caption"))
            grid = uiframe.tiles([(n, uiframe.mark(n), n, "") for n in here], self.open_entry, width=190)
            grid.set_min_children_per_line(3)
            out.append(grid)
            if len(here) > 9:
                find = search("Find a project", lambda _text: grid.invalidate_filter())
                grid.set_filter_func(lambda child: find.get_text().lower() in child.key.lower())
                crumbs.append(find)
        elif not gone:
            out.append(empty(G["old"], "No files of yours changed that day"))
        if less:
            out.append(box(False, 8, label(f"{plural(less, 'more project')} with only git's own files", "setting-sub"),
                           button("Show", self.show_all, "flat")))
        return out

    def show_all(self):
        self.all_shown = True
        self.paint(force=True)

    def open_entry(self, name):
        rel = f"{self.rel}/{name}" if self.rel else name
        is_dir = next((d for n, d, *_x in self.data["folder"] if n == name), False)
        self.go_to(self.day, rel) if is_dir else self.go_to(self.day, self.rel, rel)

    def folder(self):
        rows = []
        for name, is_dir, size, at in self.data["folder"][:MOST]:
            rel = f"{self.rel}/{name}"
            back = [button("Put back", lambda r=rel: self.put_back(self.day, r), "flat", tooltip="Copy it into the code folder")] \
                if self.can_put_back(rel, is_dir) else []
            rows.append((name, [named("\uf07b" if is_dir else "\uf15b", name), quiet("" if is_dir else cs.human(size), 1.0),
                                quiet("" if is_dir else clock(at), 1.0), acts(*back, hidden=True)]))
        if not rows:
            return empty("\uf07b", "Nothing in here")
        more = len(self.data["folder"]) - MOST
        table = uiframe.table([("Name", None, 0.0), ("Size", 80, 1.0), ("Written", 130, 1.0), ("", 100, 1.0)], rows, self.open_entry)
        return box(True, 8, table, *([label(f"{more:,} more: open the folder in Files", "setting-sub")] if more > 0 else []))

    def can_put_back(self, rel, is_dir):
        """A day's folder holds only what changed: a whole project, or its git history, only if the project is gone."""
        if "/" in rel and ".git" not in rel.split("/"):
            return True
        return not os.path.lexists(os.path.join(cs.SRC, rel.split("/")[0])) if is_dir or "/" in rel else True

    def versions(self):
        found = self.data["folder"]
        if not found:
            return empty(G["old"], "It's gone", "Its old versions were cleaned meanwhile.")
        return uiframe.table([("Replaced or deleted", None, 0.0), ("Size", 80, 1.0), ("Written", 130, 1.0), ("", 170, 1.0)], [
            (day, [named(G["old"], day_words(day)), quiet(cs.human(size), 1.0), quiet(clock(at), 1.0),
                   acts(button("Open", lambda d=day: spawn("xdg-open", B.old_path(d, self.file)), "flat"),
                        button("Put back", lambda d=day: self.put_back(d, self.file), "flat"))]) for day, size, at in found])

    def measure(self, rows):
        """How big the snapshots are, once per set of them, while their page is open."""
        if not rows or self.measured == rows:
            return
        self.measured = rows

        def done(got, wrong):
            if self.measured == rows:   # (not another set meanwhile)
                self.data["sizes"], self.wrong["sizes"] = got or {}, wrong
                self.paint()
            return False

        def go():
            try:
                got, wrong = B.snapshot_sizes(rows), None
            except Exception as e:
                got, wrong = None, str(e) or type(e).__name__
            GLib.idle_add(done, got, wrong)
        threading.Thread(target=go, daemon=True).start()

    def snap_size(self, numbers):
        n, wrong = (self.data.get("sizes") or {}).get(tuple(numbers)), self.wrong.get("sizes")
        w = quiet("\u2026" if n is None and not wrong else "\u2013" if n is None else cs.human(n), 1.0)
        w.set_tooltip_text(f"Couldn't measure it: {wrong}" if wrong and n is None else "Measuring" if n is None else
                           "About what deleting it frees: the files only it still has. What it shares with the system "
                           "or another snapshot isn't counted, nor are Docker's own files (only root can read those).")
        return w

    def page_system(self):
        take = button("New snapshot", lambda: self.take(take), "primary", tooltip="n")
        self.take_btn = take
        wait = self.waiting("snaps", "Reading the snapshots")
        if wait:
            return [], [wait], None
        snaps, rows = self.data["snaps"], []
        for s in snaps:
            n = s["numbers"]
            nums = f"{n[0]} \u2192 {n[1]}" if len(n) > 1 else f"{n[0]}"
            last = uiframe.pill("Always kept") if s["keep"] else confirm("Delete", "Delete it?", lambda n=n: self.delete(n), "flat", "danger")
            rows.append((n[0], [named(G["system"], in_words(s["what"]) or "Snapshot"), quiet(when(s["date"]), 1.0), self.snap_size(n), quiet(nums, 1.0), acts(last)]))
        self.measure([tuple(s["numbers"]) for s in snaps])
        steps = box(True, 6, *(box(False, 12, label(str(i), "accent", "bold"), label(t, wrap=True)) for i, t in enumerate((
            "Restart, and choose “Arch Linux snapshots” in the boot menu.",
            "Start the one from before the problem, and check that things work.",
            "Open btrfs-assistant → Snapper, restore that snapshot, and restart."), 1)))
        cards = [section("Snapshots", "Taken before and after every install or update. They're on the SSD, so they don't help if it fails.",
                         uiframe.table([("Before", None, 0.0), ("Taken", 120, 1.0), ("Size", 80, 1.0), ("Number", 90, 1.0), ("", 110, 1.0)], rows)
                         if rows else empty(G["system"], "No snapshots yet", "Take one before you change something big.")),
                 section("To go back", "Only the system goes back. Your own files stay as they are.", steps)]
        tool = button("Open btrfs-assistant", lambda: spawn("uwsm", "app", "--", "btrfs-assistant-launcher"), "flat", tooltip="Asks for your password")
        return [tool, take], cards, uiframe.pill(plural(len(snaps), "snapshot"))

    def page_github(self):
        go = button("Open Projects", self.projects, "primary", tooltip="Commit, push or add a remote there")
        wait = self.waiting("github", "Checking your projects")
        if wait:
            return [go], [wait], None
        g = self.data["github"]
        rows = [(p, [named(uiframe.mark(p), p), quiet(not_there(why))]) for p, why in g["risk"]]
        rows += [(p, [named(uiframe.mark(p), p), quiet("No GitHub repo at all")]) for p in g["local"]]
        if not rows:
            return [go], [empty(G["github"], "Everything is on GitHub", Stays(f"All {g['total']} projects, with every commit."))], None
        total = g["total"] + len(g["local"])
        cards = [uiframe.spread(number("All of it there", f"{total - len(rows)}", f"of {plural(total, 'project')}"),
                                number("Work only here", f"{len(g['risk'])}", "Not committed or not pushed", "amber" if g["risk"] else ""),
                                number("No repo", f"{len(g['local'])}", "Nothing on GitHub", "red" if g["local"] else "")),
                 section("Only on this PC", "The code backup has these too, but it's in the same PC.",
                         uiframe.table([("Project", None, 0.0), ("Not on GitHub", 300, 0.0)], rows, lambda _p: self.projects()))]
        return [go], cards, None

    def page_copies(self):
        wait = self.waiting("copies", "Measuring the copies")
        if wait:
            return [], [wait], None
        rows = []
        for c in self.data["copies"]:
            d = datetime.date.fromtimestamp(c["date"])
            last = uiframe.pill("Has projects", "amber") if c["projects"] else \
                confirm("Move to Trash", "Move it?", lambda p=c["path"]: self.trash(p), "flat", "danger")
            if c["projects"]:
                last.set_tooltip_text(f"{plural(c['projects'], 'project')} inside, maybe nowhere else, so it can't be removed from here")
            name = named("\uf07b" if os.path.isdir(c["path"]) else "\uf15b", tilde(c["path"]))
            rows.append((c["path"], [name, quiet(f"{d.day} {d:%b %Y}", 1.0), quiet(cs.human(c["size"]), 1.0), acts(last)]))
        if not rows:
            return [], [empty(G["copies"], "No other copies", "Copies you make by hand show here.")], None
        return [], [section("On the SSD", "Nothing updates these. Click one to open it.",
                             uiframe.table([("Copy", None, 0.0), ("Made", 100, 1.0), ("Size", 80, 1.0), ("", 130, 1.0)], rows,
                                           lambda p: self.files(p if os.path.isdir(p) else os.path.dirname(p))))], None

    # ---- actions -------------------------------------------------------------------------------------
    def refresh(self):
        self.load()
        self.paint()

    def files(self, path):
        spawn("uwsm", "app", "--", sys.executable, os.path.join(HERE, "filesgui.py"), path)

    def projects(self):
        spawn(os.path.expanduser("~/.local/bin/wsgroups"), "go", "sami.projects")
        self.close()

    def sync_now(self):
        if not self.pid:
            self.say("The backup service isn't running. Start it with: codesync enable", "bad", 8)
            return
        os.kill(self.pid, signal.SIGUSR1)
        self.say("Copying now")

    def pause(self):
        if self.paused:
            os.remove(cs.PAUSED)
        else:
            open(cs.PAUSED, "w").close()
        if self.pid:
            os.kill(self.pid, signal.SIGUSR2)
            if self.paused:
                os.kill(self.pid, signal.SIGUSR1)   # catch up now
        self.say("Backup resumed" if self.paused else "Backup paused. Changes are copied when you resume.")
        self.refresh()
        self.host.show_hints() if not getattr(self.host, "status_timer", 0) else None

    def keep_for(self, n):
        with open(cs.SETTINGS, "w") as f:   # in place: the file is a symlink into ~/dotfiles
            json.dump(dict(self.cfg, trash_days=n), f, indent=2)
            f.write("\n")
        if self.pid:
            os.kill(self.pid, signal.SIGUSR2)
        self.say(f"Old versions are kept for {n} days")
        self.load()

    def pick_day(self, day):
        """Another day, in the same folder if that day has it."""
        rel = self.rel
        while rel and not os.path.isdir(B.old_path(day, rel)):
            rel = os.path.dirname(rel)
        self.go_to(day, rel)

    def work(self, fn, done):
        """fn in a thread, then done(its result) here."""
        def run_it():
            try:
                got = fn()
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                got = e
            GLib.idle_add(lambda: done(got) and False)
        threading.Thread(target=run_it, daemon=True).start()

    def put_back(self, day, rel):
        def done(got):
            if isinstance(got, Exception):
                self.say(f"Couldn't put it back: {got}", "bad", 8)
            else:
                self.say(f"Put back as {tilde(got)}", "ok", 8)
        self.work(lambda: B.put_back(day, rel), done)

    def take(self, b):
        busy(b, True)

        def done(got):
            busy(b, False)
            ok, out = got if isinstance(got, tuple) else (False, got)
            self.say("Snapshot taken" if ok else f"Couldn't take it: {out}", "ok" if ok else "bad", 6)
            self.read("snaps")
        self.work(B.take_snapshot, done)

    def delete(self, numbers):
        def done(got):
            ok, out = got if isinstance(got, tuple) else (False, got)
            self.say("Snapshot deleted" if ok else f"Couldn't delete it: {out}", "ok" if ok else "bad", 6)
            self.read("snaps")
        self.say("Deleting the snapshot")
        self.work(lambda: B.delete_snapshot(numbers), done)

    def trash(self, path):
        def done(got):
            ok, out = got if isinstance(got, tuple) else (False, got)
            self.say(f"{tilde(path)} is in the Trash" if ok else f"Couldn't move it: {out}", "ok" if ok else "bad", 6)
            self.read("copies")
        self.work(lambda: B.to_trash(path), done)

    def key(self, keyval, state):
        if self.typing():
            return False
        name = Gdk.keyval_name(keyval) or ""
        if name in ("Up", "Down", "Tab"):   # from anywhere but a list, which moves by itself
            at = (list(NAMES).index(self.page) + (-1 if name == "Up" else 1)) % len(NAMES)
            self.open_page(list(NAMES)[at])
        elif name in "123456" and len(name) == 1:
            self.open_page(list(NAMES)[int(name) - 1])
        elif name == "s":
            self.sync_now()
        elif name == "p":
            self.pause()
        elif name == "n" and self.page == "system" and self.data.get("snaps") is not None:
            self.take(self.take_btn)
        elif name == "BackSpace" and self.page == "old" and (self.file or self.rel):
            self.go_to(self.day, self.rel if self.file else os.path.dirname(self.rel))
        elif name == "F5":
            self.read()
            if self.day:
                self.go_to(self.day, self.rel, self.file)
        else:
            return False
        return True


def not_there(why):
    return " \u00b7 ".join(why).replace(" on no remote", " not pushed")


def clock(at):
    t = datetime.datetime.fromtimestamp(at)
    return f"{t.day} {t:%b}{'' if t.year == datetime.date.today().year else f' {t.year}'}, {t:%H:%M}"


def make():
    return Backups()


def main():
    run(make(), "panels.backups", (1000, 680))


if __name__ == "__main__":
    main()
