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
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, dropdown, icon, label, rule_heading, run, scrolled, setting_row, themelib
import backuplib as B
import syncgui, uiframe
from syncgui import REASON, STATUS, drive, explain, path_label, plural, took
from syncpanel import SETTINGS, secs, tilde
from uikit import busy, confirm, empty, failed, item, loading
from updatesgui import in_words, when

cs = B.cs
MODERN = themelib.style() != themelib.TERMINAL
HERE = os.path.dirname(os.path.abspath(__file__))
G = {"overview": "\U000f0498", "code": "\U000f04e6", "old": "\uf1da", "system": "\uf108", "github": "\uf0c2", "copies": "\uf1b3"}
NAMES = {"overview": "Overview", "code": "Code", "old": "Old versions", "system": "System", "github": "GitHub", "copies": "Other copies"}
SAYS = {"code": "Your projects, copied to the hard drive", "old": "Files you changed or deleted",
        "system": "Snapshots to go back to after a bad update", "github": "Your projects, away from this PC",
        "copies": "Made by hand or by a tool"}
USES = {"overview": ("sync", "snaps", "github", "copies", "personal", "days"), "code": ("sync",), "old": ("days", "folder", "sync"),
        "system": ("snaps",), "github": ("github",), "copies": ("copies",)}   # a page is drawn again when one of these changes
MOST = 400   # rows of a folder shown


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
    """Rows under each other, a hairline between them; one with a `go` opens it on a click."""
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["bk-list"])
    lst.connect("row-activated", lambda _l, row: row.get_child().go and row.get_child().go())
    for w in rows:
        w.go = getattr(w, "go", None)
        lst.append(Gtk.ListBoxRow(child=w, activatable=bool(w.go), focusable=bool(w.go)))
    return lst


def row(glyph, title, sub, *controls, go=None):
    w = item(uiframe.tile(glyph), title, sub, *controls)
    w.go = go
    return w


class Backups(View):
    title = "Backups"
    icon = G["overview"]
    framed = False   # Modern: uiframe.Frame draws the window's inside
    interval = 2.0   # codesync's state only; the rest is read when it opens, after an action and with F5
    css = """
    .bk-nav { margin: 12px 10px; }
    .bk-nav > row { padding: 7px 12px; }
    .bk-page { padding: 18px 20px 20px 20px; }
    .bk-list > row { padding: 8px 2px; margin: 0; border-bottom: 1px solid alpha(#3b4261, .4); }
    .bk-list > row:last-child { border-bottom: none; }
    .bk-list > row:hover:not(.activatable) { background: none; }
    .bk-crumb { padding: 2px 6px; }
    .bk-terminal .fact { min-width: 24px; color: #6b8fe0; }
    .bk-terminal .pill { font-size: 9pt; }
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
        self.wrong = {}            # the ones that couldn't be read: why
        self.day, self.rel = None, ""            # the old versions' place
        self.file = None           # …or one file of it, shown with its versions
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
        self.paint()
        return False

    def go_to(self, day, rel="", file=None):
        """The old versions' page at that day's folder, or at one file's versions."""
        self.day, self.rel, self.file = day, rel, file
        self.asked += 1
        self.data["folder"] = self.wrong["folder"] = None

        def work(asked=self.asked):
            got = wrong = None
            try:
                got = B.versions(file) if file else B.entries(day, rel)
            except (OSError, ValueError) as e:
                wrong = getattr(e, "strerror", None) or str(e)
            GLib.idle_add(lambda: asked == self.asked and self.has("folder", got, wrong) and False)
        threading.Thread(target=work, daemon=True).start()
        self.paint()

    # ---- the window --------------------------------------------------------------------------------
    def build(self):
        self.nav = uiframe.nav_list() if MODERN else Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["bk-nav"])
        for key, name in NAMES.items():
            r = uiframe.nav_row(G[key], name)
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
        return self.page, self.day, self.rel, self.file, [sync if k == "sync" else (k in self.data, repr(self.data.get(k)), self.wrong.get(k))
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

    def states(self):
        """{page: (when it last ran, its pill)} for the Overview."""
        d, out = self.data, {}
        last = self.state.get("last_sync")
        out["code"] = (f"Last copy {cs.ago(last)}" if last else "Never copied", self.code_state())
        wait = lambda name: uiframe.pill("Can't read", "red") if self.wrong.get(name) else uiframe.pill("Checking")
        ds = d.get("days")
        out["old"] = (f"Kept for {self.cfg['trash_days']} days", uiframe.pill(plural(len(ds), "day")) if ds is not None else wait("days"))
        snaps = d.get("snaps")
        out["system"] = (f"Newest: {when(snaps[0]['date'])}" if snaps else SAYS["system"],
                         wait("snaps") if snaps is None or self.wrong.get("snaps") else
                         uiframe.pill(plural(len(snaps), "snapshot"), "" if snaps else "amber"))
        g = d.get("github")
        if g:
            n = len(g["risk"]) + len(g["local"])
            out["github"] = (f"{g['total'] - len(g['risk'])} of {plural(g['total'] + len(g['local']), 'project')} fully there",
                             uiframe.pill(f"{n} to look at", "amber") if n else uiframe.pill("All there", "green"))
        else:
            out["github"] = (SAYS["github"], wait("github"))
        c = d.get("copies")
        out["copies"] = ((f"{cs.human(sum(x['size'] for x in c))} on the SSD" if c else SAYS["copies"]),
                         uiframe.pill(plural(len(c), "copy").replace("copys", "copies")) if c is not None else wait("copies"))
        return out

    def page_overview(self):
        states = self.states()
        every = lines(*(row(G[k], NAMES[k], f"{SAYS[k]} · {states[k][0]}" if states[k][0] != SAYS[k] else SAYS[k], states[k][1],
                            go=lambda k=k: self.open_page(k)) for k in SAYS))
        cards = [section("Your backups", "", every)]
        look = []
        if self.st in ("error", "off", "restore", "paused"):
            look.append(row("\uf071", f"Code backup: {STATUS[self.st][0].lower()}", self.state.get("detail") or explain(self.st, self.cfg),
                            go=lambda: self.open_page("code")))
        g = self.data.get("github")
        if g and (g["risk"] or g["local"]):
            names = [p for p, _why in g["risk"]] + g["local"]
            look.append(row(G["github"], f"{plural(len(names), 'project')} with work that isn't on GitHub", ", ".join(names),
                            go=lambda: self.open_page("github")))
        for c in self.data.get("copies") or []:
            if c["projects"]:
                look.append(row("\uf07b", f"{tilde(c['path'])} is only on the SSD",
                                f"{plural(c['projects'], 'project')} · {cs.human(c['size'])} · outside the code backup",
                                go=lambda: self.open_page("copies")))
        if look:
            cards.append(section("Worth a look", "", lines(*look)))
        own = self.data.get("personal")
        if own:
            cards.append(section("In no backup", "These folders are only on the SSD.",
                                 lines(*(row("\uf07b", name, cs.human(size), button("Open", lambda n=name: self.files(os.path.join(B.HOME, n)), "flat"))
                                         for name, size in own))))
        return [button("Sync now", self.sync_now, "primary", tooltip="s")], cards, None

    def page_code(self):
        s = self.state
        about = [label(explain(self.st, self.cfg), "sub", wrap=True)]
        if self.st in ("error", "restore") and s.get("detail"):
            about.append(label(s["detail"], "red", wrap=True))
        last, tot = s.get("last"), s.get("totals") or {}
        facts = []
        if last:
            done = [f"{last[k]:,} {w}" for k, w in (("added", "new"), ("updated", "changed"), ("deleted", "removed")) if last.get(k)]
            facts += [("Last copy", f"{cs.ago(last['at'])}, {REASON.get(last['reason'], last['reason'])}"),
                      ("Copied", " · ".join([*done, cs.human(last.get("bytes", 0))]) if done else "Nothing had changed"),
                      ("Took", took(last["took"]))]
        facts.append(("In the backup", f"{cs.human(tot.get('size', 0))} · {plural(tot.get('files', 0), 'file')}"))
        if s.get("last_full") and not self.paused:
            left = int(s["last_full"] + self.cfg["full_every"] - time.time())
            facts.append(("Full check", f"in {secs(left)}" if left > 0 else "Now"))
        cards = [section("Now", "", *about, syncgui.table(facts)),
                 section("Drives", "", drive("Code", cs.SRC, cs.SRC),
                         drive("Backup", cs.DST, cs.MOUNT if os.path.ismount(cs.MOUNT) else None))]
        acts = [button("All settings", lambda: spawn(os.path.join(HERE, "syncgui.py")), "flat", tooltip="Folders, timing, ignore list, log"),
                button("Resume" if self.paused else "Pause", self.pause, "flat", tooltip="p"),
                button("Sync now", self.sync_now, "primary", tooltip="s")]
        return acts, cards, self.code_state()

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
        sub = ("Its versions, newest first. Put back never replaces the file you have now." if self.file else
               "What was replaced or deleted that day. Click a file for its other versions.")
        body = self.waiting("folder", "Reading the folder") or (self.versions() if self.file else self.folder())
        acts = [button("Open in Files", lambda: self.files(B.old_path(self.day, self.rel)), "flat")]
        return acts, [section("Files", sub, crumbs, body), kept], uiframe.pill(plural(len(ds), "day"))

    def folder(self):
        rows = []
        for name, is_dir, size, at in self.data["folder"][:MOST]:
            rel = f"{self.rel}/{name}" if self.rel else name
            back = button("Put back", lambda r=rel: self.put_back(self.day, r), "flat", tooltip="Copy it into the code folder")
            rows.append(row("\uf07b" if is_dir else "\uf15b", name, "Folder" if is_dir else f"{cs.human(size)} · changed {clock(at)}",
                            *([back] if self.can_put_back(rel, is_dir) else []),
                            go=(lambda r=rel: self.go_to(self.day, r)) if is_dir else (lambda r=rel: self.go_to(self.day, self.rel, r))))
        if not rows:
            return empty("\uf07b", "Nothing in here")
        more = len(self.data["folder"]) - MOST
        return box(True, 8, lines(*rows), *([label(f"{more:,} more: open the folder in Files", "setting-sub")] if more > 0 else []))

    def can_put_back(self, rel, is_dir):
        """A day's folder holds only what changed: a whole project, or its git history, only if the project is gone."""
        if "/" in rel and ".git" not in rel.split("/"):
            return True
        return not os.path.lexists(os.path.join(cs.SRC, rel.split("/")[0])) if is_dir or "/" in rel else True

    def versions(self):
        found = self.data["folder"]
        if not found:
            return empty(G["old"], "It's gone", "Its old versions were cleaned meanwhile.")
        return lines(*(row(G["old"], "Replaced or deleted " + day_words(day).replace("Today", "today").replace("Yesterday", "yesterday"), f"{cs.human(size)} · written {clock(at)}",
                           button("Open", lambda d=day: spawn("xdg-open", B.old_path(d, self.file)), "flat"),
                           button("Put back", lambda d=day: self.put_back(d, self.file), "flat")) for day, size, at in found))

    def page_system(self):
        take = button("New snapshot", lambda: self.take(take), "primary", tooltip="n")
        self.take_btn = take
        wait = self.waiting("snaps", "Reading the snapshots")
        if wait:
            return [], [wait], None
        snaps, rows = self.data["snaps"], []
        for s in snaps:
            n = s["numbers"]
            nums = f"#{n[0]} before, #{n[1]} after" if len(n) > 1 else f"#{n[0]}"
            last = uiframe.pill("Always kept") if s["keep"] else confirm("Delete", "Delete it?", lambda n=n: self.delete(n), "flat", "danger")
            rows.append(row(G["system"], in_words(s["what"]) or "Snapshot", f"{when(s['date'])} · {nums}", last))
        steps = box(True, 6, *(box(False, 12, label(str(i), "accent", "bold"), label(t, wrap=True)) for i, t in enumerate((
            "Restart, and choose “Arch Linux snapshots” in the boot menu.",
            "Start the one from before the problem, and check that things work.",
            "Open btrfs-assistant → Snapper, restore that snapshot, and restart."), 1)))
        cards = [section("Snapshots", "Taken before and after every install or update. They're on the SSD, so they don't help if it fails.",
                         lines(*rows) if rows else empty(G["system"], "No snapshots yet", "Take one before you change something big.")),
                 section("To go back", "Only the system goes back. Your own files stay as they are.", steps)]
        tool = button("Open btrfs-assistant", lambda: spawn("uwsm", "app", "--", "btrfs-assistant-launcher"), "flat", tooltip="Asks for your password")
        return [tool, take], cards, uiframe.pill(plural(len(snaps), "snapshot"))

    def page_github(self):
        go = button("Open Projects", self.projects, "primary", tooltip="Commit, push or add a remote there")
        wait = self.waiting("github", "Checking your projects")
        if wait:
            return [go], [wait], None
        g = self.data["github"]
        rows = [row("\uf07b", p, " · ".join(why).replace(" on no remote", " not on GitHub")) for p, why in g["risk"]]
        rows += [row("\uf07b", p, "No GitHub repo at all") for p in g["local"]]
        if not rows:
            return [go], [empty(G["github"], "Everything is on GitHub", f"All {g['total']} projects, with every commit.")], None
        cards = [section("Only on this PC", "The code backup has these too, but it's in the same PC.", lines(*rows))]
        return [go], cards, uiframe.pill(f"{len(rows)} of {g['total'] + len(g['local'])} projects", "amber")

    def page_copies(self):
        wait = self.waiting("copies", "Measuring the copies")
        if wait:
            return [], [wait], None
        rows = []
        for c in self.data["copies"]:
            d = datetime.date.fromtimestamp(c["date"])
            inside = f" · {plural(c['projects'], 'project')} inside" if c["projects"] else ""
            last = uiframe.pill("Has projects", "amber") if c["projects"] else \
                confirm("Move to Trash", "Move it?", lambda p=c["path"]: self.trash(p), "flat", "danger")
            if c["projects"]:
                last.set_tooltip_text("Its projects may be nowhere else, so it can't be removed from here")
            rows.append(row("\uf07b" if os.path.isdir(c["path"]) else "\uf15b", tilde(c["path"]), f"{cs.human(c['size'])} · {d.day} {d:%b %Y}{inside}",
                            button("Open", lambda p=c["path"]: self.files(p if os.path.isdir(p) else os.path.dirname(p)), "flat"), last))
        if not rows:
            return [], [empty(G["copies"], "No other copies", "Copies you make by hand show here.")], None
        return [], [section("On the SSD", "Nothing updates these. They stay as they were made.", lines(*rows))], None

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


def clock(at):
    t = datetime.datetime.fromtimestamp(at)
    return f"{t.day} {t:%b}{'' if t.year == datetime.date.today().year else f' {t.year}'}, {t:%H:%M}"


def make():
    return Backups()


def main():
    run(make(), "panels.backups", (1000, 680))


if __name__ == "__main__":
    main()
