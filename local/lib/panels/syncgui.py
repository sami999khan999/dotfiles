#!/usr/bin/env panel
# syncgui.py — the Code Sync panel as a GTK window (Tokyo Night): everything about the ~/code -> HDD
# backup. Opened by the sync icon in waybar; running it again closes it. Reads codesync's state;
# edits its settings.json and, through codesync, this PC's two folders (machine.json).
#
#   left   always there: what it's doing in words, the two drives with their free space, the backup in five lines
#   right  one of three (Tab): the recent changes by sync and project (git's own files only counted), the folders in the
#          code folder by size, and the settings: the two folders (Change… opens a folder dialog), when to copy, what's kept
#
#   s  sync now     p  pause / resume     r  restore the backup into an empty code folder
#   i  ignore list     l  log     t  old versions     Tab  changes, folders, settings
#   In the settings: ↑↓  select     ←→ / - +  change one     Enter  change the folder, open the file
#      y / n  apply / cancel a folder change
# The data helpers (tree_size, the settings table…) are syncpanel.py's, the terminal version.
import datetime, json, os, shutil, signal, subprocess, sys, threading, time
from fnmatch import fnmatch

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Stays, tip, hushed, Gdk, GLib, Gtk, Pango, View, box, button, clear, label, rule_heading, run, scrolled
import folds
import uiframe
from uikit import carded_rows, empty, pages, segments
from gtkkit import themelib
import syncpanel
from syncpanel import CODESYNC, FOLDERPICK, SETTINGS, load_codesync, secs, tilde, tree_size

cs = syncpanel.cs
MODERN = True   # one layout in every style
STATUS = {  # words, and whether it's a problem (shown in red)
    "ok": ("Up to date", False),
    "pending": ("Changes waiting", False),
    "syncing": ("Syncing…", False),
    "paused": ("Paused", False),
    "error": ("Problem", True),
    "restore": ("Restore needed", True),
    "restoring": ("Restoring…", False),
    "off": ("Service not running", True),
}


def path_label(text, *classes):
    """A path that shortens from the left, so the folder's own name stays visible."""
    w = label(text, *classes, ellipsize=True)
    w.set_ellipsize(Pango.EllipsizeMode.START)
    return w


def kv(grid, row, key, value, *classes):
    k = label(key, "dim")
    k.set_size_request(104, -1)
    k.set_valign(Gtk.Align.START)
    v = label(value, *classes, wrap=True)   # a long value wraps instead of losing its end
    v.set_hexpand(True)
    grid.attach(k, 0, row, 1, 1)
    grid.attach(v, 1, row, 1, 1)


def table(rows):
    """Labelled rows (name, value) in two aligned columns."""
    grid = Gtk.Grid(column_spacing=12, row_spacing=7)
    for i, (k, v) in enumerate(rows):
        kv(grid, i, k, v)
    return grid


def plural(n, word):
    return f"{n:,} {word}{'' if n == 1 else 's'}"


def took(n):
    return f"{n:.0f} s" if n < 100 else f"{n / 60:.0f} min"


def block(title, *children):
    """A part of the left side: on the window itself in Modern, under a ruled heading in Terminal (title "": only its lines)."""
    if MODERN:
        return box(True, 10, *([label(title, "bold")] if title else []), *children, classes=("sync-part",))
    return box(True, 8, *([rule_heading(title)] if title else []), *children)


def explain(st, c):
    """One plain sentence under the status: what's going on and what happens next."""
    return {
        "ok": "Everything in the code folder is in the backup.",
        "pending": f"Files changed. They're copied once you stop editing for {secs(c['quiet'])} "
                   f"(at most {secs(c['max_wait'])} after the first change).",
        "syncing": "Copying the changes to the backup now.",
        "paused": "Syncing is paused. Changes are still noticed and copied when you resume.",
        "restoring": "Copying the backup into the code folder.",
        "off": Stays("The codesync service isn't running, so nothing is being backed up "
                     "(start it with: codesync enable)."),
    }.get(st, "")


def drive(name, path, disk):
    """A drive: which, the folder on it, a bar of how full it is and what's free (disk None: it isn't there)."""
    try:
        total, used, free = shutil.disk_usage(disk) if disk else (0, 0, 0)
    except OSError:
        total = 0
    folder = path_label(tilde(path), "setting-sub")
    folder.set_hexpand(True)
    line = box(False, 8, label(name), folder,
               label(f"{cs.human(free)} free", "setting-sub") if total else label("Not connected", "red"))
    if not total:
        return line
    pct = 100 * used / total
    bar = Gtk.LevelBar(min_value=0, max_value=100, value=pct, hexpand=True, css_classes=["red"] if pct >= 92 else ["yellow"] if pct >= 80 else [],
                       tooltip_text=f"{cs.human(used)} of {cs.human(total)} used")
    return box(True, 6, line, bar)


def by_sync(recent):
    """The recent changes as [(when, [(project, counts by op, its files, how many of git's own)])], newest first. A
    folder made or removed isn't told: its files say it."""
    syncs = {}
    for at, op, path in recent:
        if path.endswith("/"):
            continue
        project, _, rest = path.partition("/")
        ops, files, git = syncs.setdefault(at, {}).setdefault(project if rest else "", ({}, [], []))
        ops[op] = ops.get(op, 0) + 1
        (git if rest.startswith(".git/") or "/.git/" in rest else files).append((op, rest or path))
    return [(at, [(name, *v) for name, v in projects.items()]) for at, projects in syncs.items()]


REASON = {"change": "after your edits", "periodic": "full check", "manual": "sync now", "start": "at startup"}
OPS = {"+": "new", "~": "changed", "-": "removed"}
PAGES = [("changes", "Recent changes"), ("folders", "Folders"), ("settings", "Settings")]
FILES = 3   # a project's files shown before "more"
# the settings in words (their choices are syncpanel's): title, what it means
WORDS = {"src": ("Code folder", "Where you work"), "dst": ("Backup", "Where the copies go"),
         "quiet": ("Copy after a break of", "Once nothing has changed for this long"),
         "max_wait": ("Never wait longer than", "Even when you keep editing"),
         "full_every": ("Check every file every", "Finds anything that was missed"),
         "trash_days": ("Keep old versions for", "Files you changed or deleted"),
         "i": ("Ignore list", "What isn't backed up"), "l": ("Log", "Everything it did")}


class CodeSync(View):
    framed = False   # Modern: the list is on the frame, the page on its card (uiframe.split)
    title = "Code Sync"
    icon = "\U000f04e6"   # as the waybar sync icon
    interval = 1.0
    css = """
    .sync-side { margin: 16px 18px; }
    .sync-bar { padding: 14px 18px 10px 18px; }
    .sync-page { padding: 0 18px 16px 18px; }
    .sync-page > row { padding: 7px 10px; }
    .sync-step { padding: 0 9px; min-width: 0; }
    .sync-file { font-size: 9pt; }
    button.sync-more { padding: 0; min-height: 0; color: #6b8fe0; font-size: 9pt; font-weight: normal; background: none; }
    .red { color: #f7768e; }
    separator { background: alpha(#3b4261, .7); min-width: 1px; }
    levelbar trough { background: #292e42; border: none; padding: 0; min-height: 5px; }
    levelbar block { min-height: 5px; border: none; background: #6b8fe0; }
    levelbar block.empty { background: transparent; }
    levelbar.yellow block.filled { background: #e0af68; }
    levelbar.red block.filled { background: #f7768e; }
    """

    def __init__(self):
        super().__init__()
        self.folders, self.trash, self.measured = {}, (0, 0), 0
        self.busy = None        # what a background step is doing ("waiting for the folder dialog…")
        self.proposal = None    # a picked folder waiting for apply / cancel: dict(src, dst, which, warning, preview, restore)
        self.remeasure = threading.Event()
        self.page, self.unfolded = "changes", set()   # what the right side shows; the projects whose every file shows
        self.drawn = {}         # page -> what it was drawn from: made again only when that changes
        self.load()
        threading.Thread(target=self.measure, daemon=True).start()

    @property
    def subtitle(self):
        return f"{tilde(cs.SRC)} → {tilde(cs.DST)}"

    @property
    def hints(self):
        if self.proposal:
            return [("y", "apply"), ("n", "cancel")]
        pairs = [("s", "sync now"), ("p", "resume" if self.paused else "pause"), ("Tab", "page")]
        if self.page == "settings":
            pairs += [("↑↓", "select"), ("←→", "change"), ("Enter", "open")]
        pairs += [("i", "ignore list"), ("l", "log"), ("t", "old versions"), ("Esc", "close")]
        return ([("r", "restore")] if self.status_key() == "restore" else []) + pairs

    # ---- data ------------------------------------------------------------------------------------
    def measure(self):
        """The slow numbers (walks the disks), in the background, every 2 minutes or on demand."""
        while True:
            dirs, files = cs.ignore_patterns()
            out = {}
            try:
                for name in sorted(os.listdir(cs.SRC)):
                    p = os.path.join(cs.SRC, name)
                    if os.path.isdir(p) and not any(fnmatch(name, x) for x in dirs):
                        out[name] = tree_size(p, dirs, files)
            except OSError:
                pass
            self.folders = out
            size = days = 0
            try:
                for day in os.listdir(cs.TRASH):
                    days += 1
                    size += tree_size(os.path.join(cs.TRASH, day), [], [])[2]
            except OSError:
                pass
            self.trash, self.measured = (size, days), time.time()
            self.remeasure.wait(120)
            self.remeasure.clear()

    def load(self):
        self.state = cs.load_state()
        self.cfg = cs.settings()
        self.paused = os.path.exists(cs.PAUSED)
        self.pid = cs.service_pid()

    def status_key(self):
        st = self.state.get("status", "off")
        if st == "restoring" and cs.restoring():
            return st  # runs outside the service, so it shows even when the service is off
        return st if self.pid else "off"

    # ---- layout ----------------------------------------------------------------------------------
    def header_extra(self):
        self.pause_btn = button("Pause", lambda: self.act("p"), "flat", tooltip="Pause / resume syncing (p)")
        return [button("Sync now", lambda: self.act("s"), "flat", tooltip="s"), self.pause_btn]

    def build(self):
        self.left = box(True, 12 if MODERN else 20, classes=("sync-side",))
        side = scrolled(self.left)
        side.set_size_request(390, -1)
        side.set_hexpand(False)

        self.picks = segments(PAGES, self.page, self.show_page)
        self.note = label("", "dim", xalign=1.0, ellipsize=True)
        self.note.set_hexpand(True)
        self.stack = pages()
        self.stack.set_vexpand(True)
        self.changes = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["sync-page"])
        self.sizes = box(True, 0, classes=("sync-page",))
        self.confirm = box(True, 0)        # the folder-change question, when there is one
        self.confirm.set_margin_start(18)
        self.confirm.set_margin_end(18)
        self.build_settings()
        for name, page in (("changes", scrolled(self.changes)), ("folders", scrolled(self.sizes)),
                           ("settings", scrolled(box(True, 0, self.confirm, self.opts)))):
            self.stack.add_named(page, name)
        right = box(True, 0, box(False, 12, self.picks, self.note, classes=("sync-bar",)), self.stack)
        right.set_hexpand(True)
        self.paint()
        if MODERN:   # what it's doing on the frame; what's read and used on the card
            return uiframe.split(side, right)
        return box(False, 0, side, Gtk.Separator(), right)

    def build_settings(self):
        """The folders and settings as one selectable list (↑↓, Enter, ←→), kept across refreshes."""
        self.opts = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["sync-page", "sync-opts"])
        self.opts.connect("row-activated", lambda _l, row: self.enter(row.key))
        self.opt_rows, self.opt_values, self.opt_subs = {}, {}, {}
        settings = {key: n for n, (key, *_rest) in enumerate(SETTINGS)}
        for title, keys in (("Folders", ("src", "dst")), ("When to copy", ("quiet", "max_wait", "full_every")),
                            ("What's kept", ("trash_days", "i", "l"))):
            head = Gtk.ListBoxRow(child=rule_heading(title), selectable=False, activatable=False)
            head.get_child().set_margin_top(12 if self.opt_rows else 0)
            head.key = None
            self.opts.append(head)
            for key in keys:
                if key in ("src", "dst"):
                    value = path_label("")
                    value.set_xalign(1.0)
                    value.set_hexpand(True)
                    controls = [value, button("Change…", lambda k=key: self.choose(k), tooltip="Pick another folder (Enter)")]
                elif key in settings:
                    value = label("", "bold", xalign=0.5)
                    value.set_size_request(72, -1)
                    step = lambda text, by, tip, k=key: button(text, lambda: self.change(by, k), "sync-step", tooltip=tip)
                    controls = [step("−", -1, "← or -"), value, step("+", +1, "→ or +")]
                    if key == "trash_days":
                        controls.insert(0, button("Open", lambda: self.act("t"), "flat", tooltip="Show them in the file manager (t)"))
                else:
                    value = None
                    controls = [button("Edit" if key == "i" else "Open", lambda k=key: self.act(k), tooltip=key)]
                sub = label(WORDS[key][1], "setting-sub", ellipsize=True)
                words = box(True, 1, label(WORDS[key][0], "setting-title"), sub)
                sub.set_visible(not hushed(WORDS[key][1]))
                words.set_hexpand(key not in ("src", "dst"))
                for w in controls:
                    w.set_valign(Gtk.Align.CENTER)
                row = Gtk.ListBoxRow(child=box(False, 10, words, *controls))
                if hushed(WORDS[key][1]):
                    tip(row, WORDS[key][1])
                row.key = key
                self.opts.append(row)
                self.opt_rows[key], self.opt_values[key], self.opt_subs[key] = row, value, sub
        carded_rows(self.opts)
        self.opts.select_row(self.opt_rows["src"])

    def show_page(self, page):
        self.page = page
        self.stack.set_visible_child_name(page)
        self.paint_right()
        if self.host and not getattr(self.host, "status_timer", 0):
            self.host.show_hints()
        if page == "settings":   # the keys work on the selected one at once
            GLib.idle_add(lambda: (self.opts.get_selected_row() or self.opt_rows["src"]).grab_focus() and False)

    def paint(self):
        self.paint_left()
        self.paint_right()
        self.pause_btn.set_label("Resume" if self.paused else "Pause")
        if self.host and not getattr(self.host, "status_timer", 0):
            self.host.show_hints()   # the hints follow pause / resume, restore, a pending folder change

    def paint_left(self):
        clear(self.left)
        s, st = self.state, self.status_key()
        words, bad = STATUS.get(st, STATUS["ok"])
        glyph, tone = {"ok": ("\uf00c", "green"), "pending": ("\uf017", "amber"), "syncing": ("\uf021", "accent"),
                       "paused": ("\uf04c", "amber"), "restoring": ("\uf021", "accent")}.get(st, ("\uf071", "red"))
        text = box(True, 3, label(words, "heading", *(["red"] if bad else [])),
                   *([label(explain(st, self.cfg), "setting-sub", wrap=True)] if explain(st, self.cfg) and not hushed(explain(st, self.cfg)) else []))
        if hushed(explain(st, self.cfg)):
            text.set_tooltip_text(explain(st, self.cfg))
            text.set_valign(Gtk.Align.CENTER)
        text.set_hexpand(True)
        state = block("", box(False, 14, uiframe.tile(glyph, "big", "sync-" + tone), text) if MODERN else text)
        if st in ("error", "restore") and s.get("detail"):
            state.append(label(s["detail"], "red", wrap=True))
        if st == "restore":
            state.append(label("The code folder is empty but the backup isn't. Restore copies the backup "
                               "into it; nothing is deleted, and syncing resumes when it's done.", "setting-sub", wrap=True))
            restore = button("Restore", self.restore, "primary", tooltip="r")
            restore.set_halign(Gtk.Align.START)
            state.append(restore)
        last = s.get("last")
        if last and st not in ("restore", "restoring"):
            what = [f"{last[k]:,} {w}" for k, w in (("added", "new"), ("updated", "changed"), ("deleted", "removed")) if last.get(k)]
            state.append(table([("Last copy", f"{cs.ago(last['at'])}, {REASON.get(last['reason'], last['reason'])}"),
                                ("Copied", " · ".join([*what, cs.human(last.get("bytes", 0))]) if what else "Nothing had changed"),
                                ("Took", took(last["took"]))]))
        self.left.append(state)

        self.left.append(block("Drives", drive("Code", cs.SRC, cs.SRC),
                               drive("Backup", cs.DST, cs.MOUNT if os.path.ismount(cs.MOUNT) else None)))

        tot, t = s.get("totals") or {}, s.get("today", {})
        if t.get("date") != datetime.date.today().isoformat():
            t = {}
        full = s.get("last_full")
        rows = [("In the backup", f"{cs.human(tot.get('size', 0))} · {plural(tot.get('files', 0), 'file')}"),
                ("Today", f"{plural(t.get('syncs', 0), 'sync')} · {cs.human(t.get('bytes', 0))}"),
                ("Old versions", f"{cs.human(self.trash[0])} from {plural(self.trash[1], 'day')}" if self.measured else "Measuring…")]
        if full and not self.paused:
            left = int(full + self.cfg["full_every"] - time.time())
            rows.append(("Full check", f"in {secs(left)}" if left > 0 else "Now"))
        self.left.append(block("Backup", table(rows)))

    def paint_right(self):
        clear(self.confirm)
        if self.proposal:
            self.paint_confirm()
        for key, value in self.opt_values.items():
            if key in ("src", "dst"):
                value.set_text(tilde(cs.SRC if key == "src" else cs.DST))
            elif value:
                value.set_text(next(fmt for k, _t, _c, fmt in SETTINGS if k == key)(self.cfg[key]))
        if self.measured:
            self.opt_subs["i"].set_text(f"What isn't backed up · {cs.human(sum(v[3] for v in self.folders.values()))} now")
        self.note.set_text(self.busy or ("" if MODERN else {"folders": f"{tilde(cs.SRC)}, biggest first", "settings": "Saved as you change them"}.get(self.page, "")))

        if self.page == "changes":
            self.redraw("changes", (self.state.get("recent", []), sorted(self.unfolded)), self.paint_changes)
        elif self.page == "folders":
            self.redraw("folders", (self.folders, bool(self.measured)), self.paint_folders)

    def redraw(self, page, seen, paint):
        seen = repr(seen)
        if self.drawn.get(page) != seen:
            self.drawn[page] = seen
            paint()

    def paint_changes(self):
        """By sync, a row per project: what happened to how many files, the first ones by name, git's own as one line."""
        clear(self.changes)
        self.mores = {}
        syncs = by_sync(self.state.get("recent", []))
        if not syncs:
            self.changes.append(Gtk.ListBoxRow(child=empty("\uf021", "Nothing copied yet", "What each sync copies shows here."), activatable=False))
        for n, (at, projects) in enumerate(syncs):
            day = datetime.date.fromtimestamp(at)
            clock = time.strftime("%H:%M", time.localtime(at))
            head = rule_heading(f"Today {clock}" if day == datetime.date.today() else f"{day.strftime('%a %d %b')} {clock}")
            head.set_margin_top(12 if n else 0)
            self.changes.append(Gtk.ListBoxRow(child=head, activatable=False))
            for name, ops, files, git in projects:
                counts = " · ".join(f"{ops[o]:,} {w}" for o, w in OPS.items() if ops.get(o))
                title = label(name or "Code folder", "bold", ellipsize=True)
                title.set_hexpand(True)
                lines = box(True, 2, box(False, 12, title, label(counts, "setting-sub")))
                key = (at, name)
                for op, path in files if key in self.unfolded else files[:FILES]:
                    lines.append(box(False, 8, self.op_mark(op), path_label(path, "sub", "sync-file")))
                if len(files) > FILES:
                    more = button("Show less" if key in self.unfolded else f"{len(files) - FILES} more", lambda k=key: self.unfold(k), "flat", "sync-more")
                    more.set_halign(Gtk.Align.START)
                    self.mores[key] = more
                    lines.append(more)
                if git:
                    lines.append(label(f"{plural(len(git), 'file')} of git's history", "setting-sub"))
                self.changes.append(Gtk.ListBoxRow(child=lines, activatable=False))
        carded_rows(self.changes)

    def op_mark(self, op):
        w = label("−" if op == "-" else op, {"+": "green", "-": "red"}.get(op, "accent"), "sync-file", xalign=0.5)
        w.set_size_request(10, -1)
        w.set_tooltip_text(OPS.get(op, op).capitalize())
        return w

    def unfold(self, key):
        self.unfolded ^= {key}
        folds.fold(self.mores.get(key), self.paint_right, key, above=True)

    def paint_folders(self):
        clear(self.sizes)
        if not self.folders:
            self.sizes.append(empty("\uf07b", "The code folder is empty") if self.measured else label("Measuring…", "dim"))
            return
        ordered = sorted(self.folders.items(), key=lambda kv: -kv[1][2])
        most = max(ordered[0][1][2], 1)

        def share(size):
            return Gtk.LevelBar(min_value=0, max_value=1, value=size / most, valign=Gtk.Align.CENTER)
        body = uiframe.table([("Folder", None, 0.0), ("", 90, 0.0), ("Size", 78, 1.0), ("Files", 66, 1.0), ("Left out", 78, 1.0)],
                             [(name, [label(name, ellipsize=True), share(size), cs.human(size), label(f"{f:,}", "dim", xalign=1.0),
                                      label(cs.human(skip) if skip else "—", "dim", xalign=1.0)])
                              for name, (f, _d, size, skip) in ordered])
        self.sizes.append(box(True, 0, body, classes=("card",)) if MODERN else body)

    def paint_confirm(self):
        p, pv = self.proposal, self.proposal["preview"]
        new = p["src"] if p["which"] == "src" else p["dst"]
        what = "code folder" if p["which"] == "src" else "backup"
        self.confirm.append(label(f"Use {tilde(new)} as the {what}?", "bold", wrap=True))
        lines = []
        if p["restore"]:
            lines.append(("That code folder is empty and the backup is not. Apply saves, then copies "
                          "the backup into it.", "dim"))
        elif pv is None:
            lines.append(("comparing the folders…", "dim"))
        elif pv.get("error"):
            lines.append((f"can't compare: {pv['error']}", "red"))
        else:
            lines.append((f"backup: {pv['new']:,} new · {pv['updated']:,} changed · "
                          f"{pv['removed']:,} to old versions", "dim"))
            if pv["removed"]:
                lines.append((f"{pv['removed']:,} backed-up files are not in that code folder; they move to "
                              f"old versions, kept {self.cfg['trash_days']} days.", "red"))
        if p["warning"]:
            lines.append((p["warning"], "red"))
        for text, cls in lines:
            self.confirm.append(label(text, cls, wrap=True))
        apply = button("Apply", self.apply, "primary", tooltip="y")
        apply.set_sensitive(self.can_apply())
        acts = box(False, 8, apply, button("Cancel", self.cancel, tooltip="n"))
        acts.set_margin_top(10)
        acts.set_margin_bottom(22)
        self.confirm.append(acts)

    # ---- actions ---------------------------------------------------------------------------------
    def refresh(self):
        """Every second: the state as the service saved it. Both panes are made again only when
        something in it changed, or every 10 s for the "… ago" times; actions repaint at once."""
        self.load()
        seen = (json.dumps(self.state, sort_keys=True, default=str), repr(self.cfg), self.paused, self.pid,
                repr(getattr(self, "trash", None)), repr(getattr(self, "proposal", None)), int(time.time() // 10))
        if seen != getattr(self, "painted", None):
            self.painted = seen
            self.paint()

    def later(self, fn, *args):
        """Run fn on the GTK thread (from a background thread)."""
        GLib.idle_add(lambda: fn(*args) and False)

    def selected(self):
        row = self.opts.get_selected_row()
        return row.key if row else "src"

    def enter(self, key):
        """Enter, or a click, on a setting's row."""
        if key in ("src", "dst"):
            self.choose(key)
        elif key in ("i", "l"):
            self.act(key)

    def change(self, step, key=None):
        key = key or self.selected()
        found = next((s for s in SETTINGS if s[0] == key), None)
        if not found:
            return
        self.opts.select_row(self.opt_rows[key])
        _key, _title, choices, fmt = found
        cur = self.cfg[key]
        idx = min(range(len(choices)), key=lambda n: abs(choices[n] - cur))
        new = choices[max(0, min(len(choices) - 1, idx + step))]
        cfg = dict(self.cfg, **{key: new})
        with open(cs.SETTINGS, "w") as f:  # in place: the file is a symlink into ~/dotfiles
            json.dump(cfg, f, indent=2)
            f.write("\n")
        if self.pid:
            os.kill(self.pid, signal.SIGUSR2)
        self.refresh()
        self.say(f"{WORDS[key][0]}: {fmt(new)}")

    def choose(self, which):
        """Folder dialog, checks and a dry-run preview, in the background; ends in self.proposal."""
        if self.busy or self.proposal:
            return
        cur = cs.SRC if which == "src" else cs.DST
        title = "Code folder: where you work" if which == "src" else "Backup folder: where copies go"
        self.busy = "waiting for the folder dialog…"
        self.paint_right()

        def work():
            try:
                r = subprocess.run([FOLDERPICK, cur, title], capture_output=True, text=True)
                picked = r.stdout.strip()
                if r.returncode != 0 or not picked:
                    return  # cancelled
                src, dst = (picked, cs.DST) if which == "src" else (cs.SRC, picked)
                if os.path.realpath(src) == os.path.realpath(cs.SRC) and \
                        os.path.realpath(dst) == os.path.realpath(cs.DST):
                    self.later(self.say, "that's the folder already in use")
                    return
                error, warning = cs.check_folders(src, dst)
                if error:
                    self.later(self.say, error, "bad")
                    return
                restore = cs.needs_restore(src, dst)
                self.proposal = dict(which=which, src=src, dst=dst, warning=warning, preview=None, restore=restore)
                if not restore:
                    self.busy = "comparing the folders…"
                    self.later(self.paint)
                    self.proposal["preview"] = cs.preview(src, dst)
            except Exception as e:  # a background failure must not leave the panel stuck
                self.later(self.say, f"couldn't change the folder: {e}", "bad")
            finally:
                self.busy = None
                self.later(self.paint)

        threading.Thread(target=work, daemon=True).start()

    def can_apply(self):
        p = self.proposal
        return bool(p) and not (p["preview"] or {}).get("error") and (p["restore"] or p["preview"] is not None)

    def apply(self):
        global cs
        if not self.can_apply():
            return
        p, self.proposal = self.proposal, None
        cs.save_machine(p["src"], p["dst"])  # also restarts the service on the new folders
        cs = load_codesync()
        self.folders, self.measured = {}, 0
        self.remeasure.set()
        self.refresh()
        if p["restore"]:
            self.restore()
        elif not cs.service_pid():
            self.say("folders saved — start the backup service with: codesync enable")
        else:
            self.say(f"now backing up {tilde(cs.SRC)} → {tilde(cs.DST)}")

    def cancel(self):
        self.proposal = None
        self.paint()
        self.say("not changed")

    def restore(self):
        if cs.restoring():
            self.say("a restore is already running")
            return
        if not cs.needs_restore():
            self.say("nothing to restore: the code folder isn't empty")
            return
        subprocess.Popen([CODESYNC, "restore"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.say("restoring the backup into the code folder — syncing resumes when it's done")

    def act(self, k):
        if k == "r":
            self.restore()
        elif k == "s":
            if self.pid:
                os.kill(self.pid, signal.SIGUSR1)
                self.say("syncing now…")
            else:
                self.say("the service isn't running — start it with: codesync enable", "bad")
        elif k == "p":
            if self.paused:
                if os.path.exists(cs.PAUSED):
                    os.remove(cs.PAUSED)
            else:
                open(cs.PAUSED, "w").close()
            if self.pid:
                os.kill(self.pid, signal.SIGUSR2)
                if self.paused:
                    os.kill(self.pid, signal.SIGUSR1)  # resuming: catch up now
            self.say("resumed" if self.paused else "paused — changes will sync when resumed")
        elif k == "i":
            subprocess.Popen(["gnome-text-editor", cs.IGNORE], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say("ignore list opened — changes apply on the next sync")
        elif k == "l":
            subprocess.Popen(["uwsm", "app", "--", "kitty", "--class=TUI.float", "--title=codesync log", "-e",
                              "sh", "-c", "journalctl --user -u codesync -o cat -n 500 --no-pager | less -R +G"],
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif k == "t":
            if not os.path.ismount(cs.MOUNT):
                self.say("the backup drive isn't mounted", "bad")
                return
            os.makedirs(cs.TRASH, exist_ok=True)
            subprocess.Popen(["dolphin", cs.TRASH], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.refresh()

    def key(self, keyval, state):
        if self.typing():
            return False
        name = Gdk.keyval_name(keyval) or ""
        if self.proposal:
            if name in ("y", "Y"):
                self.apply()
            elif name in ("n", "N"):
                self.cancel()
            else:
                return False
            return True
        if name == "Tab":
            names = [k for k, _ in PAGES]
            list(self.picks)[(names.index(self.page) + 1) % len(names)].set_active(True)   # → show_page
        elif self.page == "settings" and name in ("Left", "minus", "KP_Subtract"):
            self.change(-1)
        elif self.page == "settings" and name in ("Right", "plus", "equal", "KP_Add"):
            self.change(+1)
        elif name in ("r", "s", "p", "i", "l", "t"):
            self.act(name)
        else:
            return False   # ↑↓ and Enter: the list handles them
        return True


def make():
    """The view, for run() here and for the Control Center."""
    return CodeSync()


def main():
    run(make(), "panels.codesync", (1040, 640))


if __name__ == "__main__":
    main()
