#!/usr/bin/env panel
# powergui.py — the power menu (Super + Esc, the power key, the bar's power button; scripts/power-menu.sh
# opens it): Lock, Suspend, Log out, Restart, Shutdown as tiles in a popup like every other panel.
# A tile's letter (L S O R P), ←→ and Enter, or a click; Log out, Restart and Shutdown ask once
# (the tile turns red: the same key, Enter or a click again within 3 s does it).
# Before Suspend, Log out, Restart or Shutdown, work only this PC has (uncommitted changes, commits not
# pushed) in a project in ~/code, in a worktree of one, or on a side branch of ~/dotfiles (dotsync pushes only
# the branch it's on) turns the popup into a warning: each project and what it has, Push there and then (Commit…,
# commitgui.py, when files aren't committed), and the same key or "… anyway" to go regardless. What's shared with the other PCs (the
# dotfiles, the project list, token usage: endsync.py) is pushed without asking: Suspend here, the
# others in the session-end panel. If the dotfiles can't be pushed, both ask: Try again, or go anyway.
import importlib.machinery, importlib.util, os, subprocess, sys, threading
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import endsync
from gtkkit import Gdk, GLib, Gtk, View, box, button, icon, label, rule_heading, run, scrolled, themelib
from uiframe import mark
from uikit import busy

MODERN = True   # one layout in every style
_loader = importlib.machinery.SourceFileLoader("projects", os.path.expanduser("~/.local/bin/projects"))
pj = importlib.util.module_from_spec(importlib.util.spec_from_loader("projects", _loader))
_loader.exec_module(pj)

# (key, name, icon, command, asks first); Log out, Restart and Shutdown close every app first, in a panel
# that shows each one closing (sessionendgui.py)
END = os.path.join(HERE, "sessionendgui.py")
ACTIONS = [
    ("l", "Lock", "", ["loginctl", "lock-session"], False),
    ("s", "Suspend", "\U000f0904", ["systemctl", "suspend"], False),
    ("o", "Log out", "\U000f0343", [sys.executable, END, "logout"], True),
    ("r", "Restart", "\U000f0709", [sys.executable, END, "reboot"], True),
    ("p", "Shutdown", "\U000f0425", [sys.executable, END, "poweroff"], True),
]
CSS = """
button.tile { background: alpha(#c0caf5, .04); border: 1px solid alpha(#3b4261, .7); padding: 16px 0 12px 0;
              min-width: 104px; }
button.tile:hover { background: alpha(#c0caf5, .08); }
button.tile:focus-visible, button.tile:focus { background: #292e42; border-color: alpha(#6b8fe0, .55); }
button.tile label.tile-icon { font-size: 22pt; color: #a9b1d6; }
button.tile .tile-key { color: #e0af68; font-size: 9pt; }
button.tile.armed { background: alpha(#f7768e, .16); border-color: #f7768e; }
button.tile.armed .tile-icon, button.tile.armed .tile-name { color: #f7768e; }
.unsaved-row { padding: 4px 0; }
.unsaved-row button.save-act { padding: 0 12px; min-height: 26px; }
"""


def unsaved_in(path):
    """What only this copy of the repo has, as phrases ([] if nothing): uncommitted changes, commits on
    no remote (a repo with no remote at all: only its changes)."""
    out = []
    n = pj.changed_files(path)
    if n:
        out.append(f"{n} uncommitted change{'s' * (n != 1)}")
    ok, names = pj.git(path, "remote", timeout=5)
    if ok and names:
        ok, n = pj.git(path, "rev-list", "--count", "--branches", "--not", "--remotes", timeout=10)
        if ok and n not in ("", "0"):
            out.append(f"{n} commit{'s' * (n != '1')} not pushed")
    return out


DOTFILES = os.path.expanduser("~/dotfiles")


def worktrees(path):
    """{folder: branch ("" if detached)} of the repo's other worktrees (git worktree add), not its own
    folder, nor one whose folder is gone."""
    ok, out = pj.git(path, "worktree", "list", "--porcelain", timeout=5)
    found = {}
    for block in out.split("\n\n") if ok else []:
        fields = dict(line.partition(" ")[::2] for line in block.splitlines())
        folder = fields.get("worktree", "")
        if folder and os.path.isdir(folder) and os.path.realpath(folder) != os.path.realpath(path):
            found[folder] = fields.get("branch", "").removeprefix("refs/heads/")
    return found


def only_there(folder):
    """How many changed files of a worktree hold something no branch, remote or tag has. An agent's old
    worktree can differ from its HEAD in every file with all of it committed since (its branch moved on in
    another folder): nothing to lose. When it can't be told, every change counts."""
    ok, st = pj.git(folder, "status", "--porcelain", "-uall", timeout=10)
    if not ok or not st:
        return 0
    every = len(st.splitlines())
    ok, changed = pj.git(folder, "diff", "HEAD", "--name-only", "--no-renames", "--no-relative", "-z", timeout=10)
    ok2, new = pj.git(folder, "ls-files", "--others", "--exclude-standard", "-z", timeout=10)
    if not ok or not ok2:
        return every
    here = [f for f in {*changed.split("\0"), *new.split("\0")} if f and os.path.lexists(os.path.join(folder, f))]
    if not here:
        return every   # only deletions
    # a link, a repo inside, a name git can't be given by line: not compared, so it counts
    files = [f for f in here if "\n" not in f and os.path.isfile(os.path.join(folder, f))
             and not os.path.islink(os.path.join(folder, f))]
    try:
        hashed = subprocess.run(["git", "-C", folder, "hash-object", "--stdin-paths"], input="\n".join(files) + "\n",
                                capture_output=True, text=True, timeout=10) if files else None
    except subprocess.TimeoutExpired:
        return every
    ok, objects = pj.git(folder, "rev-list", "--objects", "--branches", "--remotes", "--tags", timeout=10)
    if not ok or hashed and hashed.returncode:
        return every
    known = {line[:line.find(" ")] if " " in line else line for line in objects.splitlines()}
    return len(here) - sum(h in known for h in (hashed.stdout.split() if hashed else []))


def in_worktrees(path):
    """[(folder, phrases)] of the repo's other worktrees with uncommitted changes that are nowhere else
    (their commits are the repo's own: unsaved_in counts those)."""
    out = []
    for folder in worktrees(path):
        n = only_there(folder)
        if n:
            out.append((folder, [f"{n} uncommitted change{'s' * (n != 1)}"]))
    return out


def in_dotfiles():
    """[(folder, phrases)] for ~/dotfiles. Its own branch is dotsync's (it commits and pushes it as the session
    ends), not the others: commits on another branch no remote has (shown on its worktree if it has one), and
    uncommitted changes in its other worktrees."""
    if not pj.is_repo(DOTFILES):
        return []
    found = dict(in_worktrees(DOTFILES))
    _, current = pj.git(DOTFILES, "branch", "--show-current", timeout=5)
    ok, refs = pj.git(DOTFILES, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads", timeout=5)
    where = {b: f for f, b in worktrees(DOTFILES).items() if b}
    for b in refs.splitlines() if ok else []:
        if b == current:
            continue
        ok, n = pj.git(DOTFILES, "rev-list", "--count", f"refs/heads/{b}", "--not", "--remotes", current or "HEAD", timeout=10)
        if ok and n not in ("", "0"):
            folder = where.get(b, DOTFILES)
            phrase = f"{n} commit{'s' * (n != '1')} not pushed" + ("" if folder in where.values() else f" ({b})")
            found[folder] = found.get(folder, []) + [phrase]
    return list(found.items())


def unsaved():
    """[(path relative to ~/code, phrases)] of every project in the list that's here with work only
    this PC has, their worktrees, and ~/dotfiles' side branches (relative: Commit… takes it so)."""
    data = pj.load()
    paths = sorted(f"{pj.ROOT}/{e['path']}" for e in data["projects"] + data["local_only"]
                   if pj.is_repo(f"{pj.ROOT}/{e['path']}"))
    with ThreadPoolExecutor(8) as pool:
        found = [(p, what) for p, what in zip(paths, pool.map(unsaved_in, paths)) if what]
        for more in pool.map(in_worktrees, paths):
            found += more
    found += in_dotfiles()
    return [(os.path.relpath(p, pj.ROOT), what) for p, what in found]


def uptime():
    try:
        secs = int(float(open("/proc/uptime").read().split()[0]))
    except (OSError, ValueError):
        return ""
    d, h, m = secs // 86400, secs // 3600 % 24, secs // 60 % 60
    return "up " + (f"{d} d {h} h" if d else f"{h} h {m} min" if h else f"{m} min")


class Power(View):
    floats = False   # picked from and gone: over its backdrop in every style
    edge = True      # its own margins are enough round the tiles
    icon = "\U000f0425"   # nf-md-power
    title = "System"
    interval = 0
    css = CSS
    hints = [("L S O R P", "do it"), ("←→", "pick"), ("Enter", "do it"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.subtitle = uptime()
        self.armed, self.armed_timer = None, 0
        self.unsaved = None       # [(rel, phrases)] once checked
        self.syncing = False      # Suspend: endsync first
        self.unpushed = False     # it couldn't push the dotfiles, and the warning says so
        self.waiting = None       # the action pressed before the check was done
        self.pushing, self.failed = set(), {}   # projects pushed from the warning now; why one couldn't be
        self.warned = None        # the action the warning is up for (its key again goes anyway)
        threading.Thread(target=self.check, daemon=True).start()

    def build(self):
        self.tiles = {}
        row = box(False, 10)
        row.set_halign(Gtk.Align.CENTER)
        for key, name, glyph, _cmd, _ask in ACTIONS:
            tile = Gtk.Button(css_classes=["tile"])
            tile.name_label = label(name, "tile-name", xalign=0.5)
            tile.set_child(box(True, 6, icon(glyph, "tile-icon", size=26), tile.name_label,
                                    label(key.upper(), "tile-key", xalign=0.5)))
            tile.connect("clicked", lambda _b, k=key: self.press(k))
            self.tiles[key] = tile
            row.append(tile)
        self.note = label("", "dim", xalign=0.5)
        page = box(True, 14, row, self.note)
        page.set_valign(Gtk.Align.CENTER)
        if MODERN:   # the tiles in the middle, the note under them without moving them
            page.remove(row)
            page.remove(self.note)
            page = Gtk.Overlay(child=row)
            row.set_valign(Gtk.Align.CENTER)
            self.note.set_valign(Gtk.Align.END)
            self.note.set_halign(Gtk.Align.CENTER)
            page.add_overlay(self.note)
        page.set_vexpand(True)
        self.warning = box(True, 0)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(page, "tiles")
        self.stack.add_named(self.warning, "warning")
        for w in (page, self.warning):
            for edge in ("start", "end", "top", "bottom"):
                getattr(w, f"set_margin_{edge}")(12 if MODERN and edge in ("top", "bottom") else 18)   # the page's border takes some
        GLib.idle_add(lambda: self.tiles["l"].grab_focus() and False)
        return self.stack

    # -- work not committed --
    def check(self):
        try:
            found = unsaved()
        except Exception:   # a broken list mustn't stop the power menu
            found = []
        GLib.idle_add(lambda: self.checked(found) and False)

    def checked(self, found):
        self.unsaved = found
        if self.waiting:
            key, self.waiting = self.waiting, None
            self.note.set_text("")
            self.press(key)
        elif self.warned and self.unpushed:
            pass                     # (the dotfiles' own warning is up)
        elif self.warned and found:
            self.warn(self.warned)   # after a Sync: what's left
        elif self.warned:            # nothing left: the tiles again, the one pressed focused
            key = self.warned
            self.back()
            self.tiles[key].grab_focus()
            self.note.set_text("Everything is committed and pushed")
        return False

    def warn(self, key):
        """The popup becomes the warning: each repo, what it has, a way to save it; Back, or go anyway."""
        rows = box(True, 0)
        for rel, what in self.unsaved:
            files = any("uncommitted" in w for w in what)
            going = rel in self.pushing
            act = button("Commit\u2026", lambda r=rel: self.commit(r), "save-act") if files else \
                button("Push", lambda r=rel: self.push(r), "save-act", tooltip="Push its branches to GitHub")
            busy(act, going)
            if rel in self.failed:   # why it's still here
                said = label(self.failed[rel], "red", ellipsize=True)
            else:
                said = label("Pushing\u2026" if going else " \u00b7 ".join(what), "amber", ellipsize=True)
            said.set_hexpand(True)
            rows.append(box(False, 10, mark(rel, "pj-mark"), label(rel.removeprefix("../"), "bold"), said, act, classes=("unsaved-row",)))
        n = len(self.unsaved)
        kinds = {("uncommitted" in w) for _rel, what in self.unsaved for w in what}
        title = "Not committed" if kinds == {True} else "Not pushed" if kinds == {False} else "Not committed or pushed"
        self.ask(key, title, f"{n} project{'s' * (n != 1)}", rows, "Only this PC has this work")

    def push(self, rel):
        """Its branches with commits on no remote, pushed from here; the card follows. ~/dotfiles: only its side branches (dotsync has the other)."""
        if rel in self.pushing:
            return
        self.pushing.add(rel)
        self.failed.pop(rel, None)
        self.warn(self.warned)
        path = os.path.normpath(os.path.join(pj.ROOT, rel))

        def go():
            try:
                skip = pj.current_branch(path) if os.path.realpath(path) == os.path.realpath(DOTFILES) else ""
                for b in pj.unpushed(path, 1):
                    if b["branch"] != skip:
                        ok, msg = pj.push(path, b["branch"])
                        if not ok:
                            self.failed[rel] = msg
                            break
            except Exception as e:   # (the card must come back whatever happened)
                self.failed[rel] = str(e)
            GLib.idle_add(done)

        def done():
            self.pushing.discard(rel)
            if self.warned:
                self.warn(self.warned)
            threading.Thread(target=self.check, daemon=True).start()   # what's left; nothing: the tiles again
            return False
        threading.Thread(target=go, daemon=True).start()

    def warn_unpushed(self, key, problem):
        """Suspend's sync couldn't push the dotfiles: the warning, with why."""
        why = label(problem, "amber", ellipsize=True)
        why.set_hexpand(True)
        row = box(False, 10, label("dotfiles", "sub"), why,
                  button("Try again", lambda: self.sync_then(key), "flat"), classes=("unsaved-row",))
        self.ask(key, "Not pushed", "", box(True, 0, row), "The other PCs won't have today's changes.")
        self.unpushed = True

    def ask(self, key, heading, right, rows, question):
        name = next(a[1] for a in ACTIONS if a[0] == key)
        self.disarm()
        self.warned = key
        child = self.warning.get_first_child()
        while child:
            self.warning.remove(child)
            child = self.warning.get_first_child()
        self.warning.append(rule_heading(heading, right))
        self.warning.append(scrolled(rows))
        words = "Shut down" if name == "Shutdown" else name
        anyway = button(f"{words} anyway", lambda: self.go(key), "danger")
        back = button("Back", self.back, "flat")
        said = label(question, "dim", ellipsize=True)
        said.set_hexpand(True)
        bottom = box(False, 8, said, back, anyway)
        bottom.set_margin_top(12)
        self.warning.append(bottom)
        self.stack.set_visible_child_name("warning")
        self.hints = [(key.upper(), f"{words.lower()} anyway"), ("Esc", "close")]
        self.host.show_hints()
        if not self.pushing:   # (a push redraws it: the keyboard stays where it was)
            GLib.idle_add(lambda: back.grab_focus() and False)

    def back(self):
        self.warned, self.unpushed = None, False
        self.stack.set_visible_child_name("tiles")
        self.hints = type(self).hints
        self.host.show_hints()
        self.tiles["l"].grab_focus()

    def commit(self, rel):
        """The project's Commit popup, in place of this one (the power menu again when it's done)."""
        self.close()
        subprocess.Popen([os.path.join(HERE, "commitgui.py"), rel], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def press(self, key):
        _key, name, _icon, cmd, ask = next(a for a in ACTIONS if a[0] == key)
        if key != "l" and self.warned != key:   # the system goes down or to sleep: anything not committed?
            if self.unsaved is None:
                self.waiting = key
                self.note.set_text("looking for work not committed…")
                return
            if self.unsaved:
                return self.warn(key)
        if ask and self.armed != key and self.warned != key:   # the first press arms it: the tile turns red
            self.disarm()
            self.armed = key
            self.tiles[key].add_css_class("armed")
            self.tiles[key].name_label.set_text(f"{name}?")
            self.tiles[key].grab_focus()
            self.note.set_text(f"{name}: press {key.upper()}, Enter or click again")
            self.armed_timer = GLib.timeout_add(3000, self.disarm)
            return
        self.go(key)

    def go(self, key):
        cmd = next(a[3] for a in ACTIONS if a[0] == key)
        if key == "s" and not self.syncing and not self.unpushed:   # the PC may sleep for days: the other PC gets today's work first
            return self.sync_then(key)
        self.close()
        # after the popup is gone (the lock screen mustn't show it, a restart needn't wait for it)
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def sync_then(self, key):
        """endsync, the popup saying so (Esc cancels), then the action. Only the dotfiles failing stops it, to ask."""
        self.back()
        self.syncing, left, failed = True, {p for p, *_ in endsync.PARTS}, {}
        self.note.set_text("syncing with the other PCs: dotfiles, project list, token usage…")
        self.hints = [("Esc", "cancel")]
        self.host.show_hints()

        def synced(part, problem):
            left.discard(part)
            if problem:
                failed[part] = problem
            if not left and self.syncing:
                if "dotfiles" in failed:
                    self.syncing = False
                    self.note.set_text("")
                    self.warn_unpushed(key, failed["dotfiles"])
                else:
                    self.go(key)
            return False
        endsync.sync(lambda part, problem: GLib.idle_add(synced, part, problem))

    def disarm(self):
        if self.armed_timer:
            GLib.source_remove(self.armed_timer)
            self.armed_timer = 0
        if self.armed:
            tile = self.tiles[self.armed]
            tile.remove_css_class("armed")
            tile.name_label.set_text(next(a[1] for a in ACTIONS if a[0] == self.armed))
            self.armed = None
            self.note.set_text("")
        return False

    def key(self, keyval, state):
        name = Gdk.keyval_name(Gdk.keyval_to_lower(keyval)) or ""
        if self.syncing:   # before Suspend: only Esc, which cancels it
            if keyval == Gdk.KEY_Escape:
                self.syncing = False
                self.close()
            return True
        if self.warned:   # the warning: only its own key (go anyway); the buttons have the rest
            if name == self.warned and not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
                self.go(name)
                return True
            return False
        if name in self.tiles and not state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK):
            self.press(name)
        elif keyval == Gdk.KEY_Escape:
            if self.armed:
                self.disarm()
            else:
                self.close()
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.armed:
            self.disarm()   # moving away cancels the question
            return False    # and the focus still moves
        else:
            return False
        return True


def make():
    return Power()


def main():
    run(make(), "panels.power", (640, 290))


if __name__ == "__main__":
    main()
