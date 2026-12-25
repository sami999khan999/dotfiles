#!/usr/bin/env panel
# codegui.py — Code: a project's files to read, laid out as VS Code's: the open file at the left, the folders at the right.
# Commit and agentmux's diff panel open it (Open in a window, on the file they show); it only reads, VS Code is one key away.
#   codegui.py <folder> [file] [--against <commit>]     run again with another file, the open window goes to it
#   left   the file: its changes (against the last commit, or --against) or the whole of it, its changed lines
#          marked (diffview.py)
#   right  the folders, as git sees them (what .gitignore names stays out): a changed file has its letter and
#          colour, a folder with changes in it a dot; Changed shows those files only, typing finds any by its path
import os, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gi.repository import GObject
from gtkkit import (Gdk, Gio, GLib, Gtk, Pango, PanelApp, View, box, button, clear, label, main_loop_gc, scrolled,
                    themelib)
import diffview
import fileicons
import uikit

MODERN = themelib.style() != themelib.TERMINAL
SIDE = 290              # the folders' width
MOST = 20000            # files listed at most (a folder that isn't git's)
BIG = 3 << 20           # bytes of a file shown
SKIP = {".git", "node_modules", "__pycache__", ".venv", "target", "dist", ".next", ".cache"}   # where there's no .gitignore
CSS = diffview.CSS + """
.code-tree { background: transparent; }
.code-tree > row { padding: 0 8px 0 4px; min-height: 22px; border: none; }
.code-tree > row:hover { background: alpha(#292e42, .5); }
.code-tree > row:selected { background: #292e42; }
.code-side { border-left: 1px solid alpha(#3b4261, .7); padding-left: 12px; }
.code-name { color: #a9b1d6; }
.code-name.st-mod { color: #e0af68; font-weight: normal; } .code-name.st-new { color: #9ece6a; font-weight: normal; }
.code-name.st-del { color: #f7768e; font-weight: normal; text-decoration: line-through; } .code-name.st-ren { color: #7aa2f7; font-weight: normal; }
.code-where { color: #565f89; font-size: 9pt; } .code-caret { color: #a9b1d6; font-size: 12px; min-width: 16px; }
.code-guide { min-width: 7px; margin-left: 8px; border-left: 1px solid alpha(#3b4261, .9); }
textview.commit-diff { font-size: 14px; }
.code-dot { color: #e0af68; font-size: 7pt; }
.code-head { min-height: 30px; }
.code-folder { color: #737aa2; }
.code-file { color: #c0caf5; font-weight: 700; }
.code-tree .st { min-width: 14px; }
"""


def git(folder, *args):
    r = subprocess.run(["git", "-C", folder, *args], capture_output=True)
    return r.stdout.decode(errors="replace") if r.returncode == 0 else None


def read_folder(folder, against):
    """(the root, its files, {file: porcelain XY}, {old name: new}), whatever is changed against that commit."""
    root = (git(folder, "rev-parse", "--show-toplevel") or "").strip()
    if not root:
        files = []
        for at, dirs, names in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            files += [os.path.relpath(os.path.join(at, n), folder) for n in names]
            if len(files) > MOST:
                break
        return folder, files[:MOST], {}, {}
    files = set((git(root, "ls-files", "-co", "--exclude-standard", "-z") or "").split("\0")) - {""}
    state, was = {}, {}
    if against:
        parts = iter((git(root, "diff", "--name-status", "-M", "-z", against) or "").split("\0"))
        for st in parts:
            if st[:1] in ("R", "C"):
                old, new = next(parts, ""), next(parts, "")
                state[new], was[new] = " " + st[0], old
            elif st:
                state[next(parts, "")] = " " + st[0]
    parts = iter((git(root, "status", "--porcelain", "-uall", "-z") or "").split("\0"))
    for p in parts:
        if len(p) > 3:
            old = next(parts, "") if "R" in p[:2] or "C" in p[:2] else ""
            if not against or p[:2] == "??":
                state[p[3:]] = p[:2]
                if old:
                    was[p[3:]] = old
    return root, sorted(files | set(state)), state, was


class Node(GObject.Object):
    """A line of the folders: a folder (its path ends in /) or a file."""
    __gtype_name__ = "DotCodeNode"

    def __init__(self, path, deep, flat=False):
        super().__init__()
        self.path, self.deep, self.flat = path, deep, flat
        self.folder = path.endswith("/")
        self.name = path.rstrip("/").rsplit("/", 1)[-1]


class Code(View):
    icon = "\uf121"
    title = "Code"
    interval = 0
    css = CSS
    framed = False
    hints = [("/", "find a file"), ("\u2191\u2193", "files"), ("n p", "changes"), ("w", "wrap"), ("v", "VS Code"), ("Esc", "close")]

    def __init__(self, folder, file="", against=""):
        super().__init__()
        self.folder, self.against, self.want = os.path.abspath(folder), against, file
        self.subtitle = os.path.basename(self.folder)
        self.root, self.files, self.state, self.was = self.folder, [], {}, {}
        self.tree, self.open_dirs, self.dirty = {}, set(), set()
        self.shown, self.mode, self.only = None, None, "all"   # mode: "diff" / "file", what was picked last
        self.painting = self.started = False

    # ---- layout ---------------------------------------------------------------------------------------
    def build(self):
        self.code = diffview.make()
        self.where, self.name = label("", "code-folder", ellipsize=True), label("", "code-file", ellipsize=True)
        self.where.set_ellipsize(Pango.EllipsizeMode.START)
        self.name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        for w in (self.where, self.name):   # side by side, no wider than their words
            w.set_hexpand(False)
        self.counts = box(False, 6)
        gap = box(False, 0)
        gap.set_hexpand(True)
        self.modes = box(False, 0)
        self.up = button("", lambda: self.hop(-1), "flat", tooltip="Previous change (p)", icon="\uf062")
        self.down = button("", lambda: self.hop(1), "flat", tooltip="Next change (n)", icon="\uf063")
        self.picture = Gtk.Image(pixel_size=16, visible=False)
        head = box(False, 8, self.picture, box(False, 0, self.where, self.name), self.counts, gap, self.modes, box(False, 0, self.up, self.down),
                   button("", self.copy_path, "flat", tooltip="Copy its path", icon="\uf0c5"),
                   button("VS Code", self.vscode, "flat", tooltip="Open this file there (v)"), classes=("code-head",))
        for w in (self.modes, self.up.get_parent()):
            w.set_valign(Gtk.Align.CENTER)
        self.note = box(True, 0)
        self.note.set_vexpand(True)
        self.stack = Gtk.Stack(vexpand=True, hexpand=True)
        self.stack.add_named(scrolled(self.code), "code")
        self.stack.add_named(self.note, "note")
        page = box(True, 10, head, box(True, 0, self.stack, classes=("diff-box",)))
        page.set_hexpand(True)

        self.store = Gio.ListStore(item_type=Node)
        self.pick = Gtk.SingleSelection(model=self.store, autoselect=False, can_unselect=True)
        make = Gtk.SignalListItemFactory()
        make.connect("setup", self.row_made)
        make.connect("bind", self.row_filled)
        self.list = Gtk.ListView(model=self.pick, factory=make, single_click_activate=False, css_classes=["code-tree"])
        self.pick.connect("notify::selected", self.selected)
        self.list.connect("activate", lambda _l, i: self.fold(self.store.get_item(i)))
        click = Gtk.GestureClick()   # a folder opens and folds on one click, too
        click.connect("released", lambda g, n, x, y: n == 1 and self.clicked(x, y))
        self.list.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.tree_key)
        self.list.add_controller(keys)
        self.find = uikit.search("Find a file", lambda _t: self.fill(), lambda: self.list.grab_focus())
        self.find.connect("activate", lambda *_: self.store.get_n_items() and (self.pick.set_selected(0), self.list.grab_focus()))
        self.kinds = box(False, 0)
        room = scrolled(self.list)
        side = box(True, 8, self.find, self.kinds, room, classes=("code-side",))
        side.set_size_request(SIDE, -1)
        side.set_hexpand(False)
        self.load()
        if MODERN:   # as uiframe.split, the other way round: the page on a card, the folders on the frame beside it
            page.add_css_class("win-card")
            page.add_css_class("split-stage")
            side.add_css_class("split-side")
            return box(False, 0, page, side)
        whole = box(False, 14, page, side)
        for edge in ("start", "end", "top", "bottom"):
            getattr(whole, f"set_margin_{edge}")(16)
        return whole

    def row_made(self, _f, item):
        caret, name, where, dot, st = label("", "code-caret"), label("", "code-name", ellipsize=True), label("", "code-where", ellipsize=True), \
            label("\u25cf", "code-dot"), label("", "st", xalign=.5)
        where.set_ellipsize(Pango.EllipsizeMode.START)
        where.set_hexpand(True)
        guides, picture = box(False, 0), Gtk.Image(pixel_size=16, margin_end=6)
        name.set_hexpand(False)
        row = box(False, 0, guides, caret, picture, name, where, dot, st)
        where.set_margin_start(8)
        row.parts = guides, caret, picture, name, where, dot, st
        item.set_child(row)

    def row_filled(self, _f, item):
        node, row = item.get_item(), item.get_child()
        guides, caret, picture, name, where, dot, st = row.parts
        clear(guides)
        for _ in range(node.deep):   # a line down from each folder it's in
            guides.append(Gtk.Box(css_classes=["code-guide"]))
        self.pictured(picture, node.path)
        caret.set_text(("\ueab4" if node.path in self.open_dirs else "\ueab6") if node.folder else " ")
        caret.set_visible(not node.flat)
        letter, cls = diffview.kind(self.state[node.path]) if node.path in self.state else ("", "")
        name.set_css_classes(["code-name", *([cls] if cls else [])])
        name.set_text(node.name)
        where.set_text(os.path.dirname(node.path) if node.flat else "")
        dot.set_visible(node.folder and node.path in self.dirty and node.path not in self.open_dirs)
        st.set_text(letter)
        st.set_css_classes(["st", *([cls] if cls else [])])
        st.set_visible(bool(letter))
        row.set_tooltip_text(f"{self.was[node.path]} \u2192 {node.path}" if node.path in self.was else node.path if node.flat else None)

    def pictured(self, image, path):
        """VS Code's icon of a file or folder, or a plain glyph's place."""
        drawn = fileicons.gicon(path, path in self.open_dirs)
        image.set_visible(drawn is not None)
        if drawn:
            image.set_from_gicon(drawn)

    # ---- the folders ----------------------------------------------------------------------------------
    def load(self):
        """The files and what's changed, asked anew (at the start, when the window comes back, on F5)."""
        def go():
            GLib.idle_add(self.loaded, *read_folder(self.folder, self.against))
        threading.Thread(target=go, daemon=True).start()

    def loaded(self, root, files, state, was):
        same = (files, state) == (self.files, self.state)
        self.root, self.files, self.state, self.was = root, files, state, was
        self.set_subtitle(os.path.basename(root))
        if not same:
            self.tree, self.dirty = {}, set()
            for f in files:
                at = self.tree
                for part in f.split("/")[:-1]:
                    at = at.setdefault(part + "/", {})
                at[f.rsplit("/", 1)[-1]] = None
            for f in state:
                while "/" in f:
                    f = f.rsplit("/", 1)[0]
                    self.dirty.add(f + "/")
            clear(self.kinds)
            if state:
                self.kinds.append(uikit.segments([("all", "All files"), ("changed", f"Changed {len(state)}")], self.only, self.show_only))
            elif self.only == "changed":
                self.only = "all"
        want, self.want = self.want, ""
        if want or not self.shown:
            want = os.path.relpath(os.path.join(root, want), root) if want else next(iter(sorted(state)), next((f for f in files if f.lower() == "readme.md"), ""))
            if want in files:
                self.show(want)
            elif want:
                self.say(f"{want} isn't there any more", "bad", 6)
        elif self.shown:
            self.show(self.shown, again=True)
        self.fill()
        if not self.started:   # the keys are the files' and the changes', not the search's
            self.started = True
            self.list.grab_focus()
        return False

    def show_only(self, which):
        self.only = which
        self.fill()

    def fill(self):
        """The lines shown: the open folders' (or what's typed finds, or the changed files), the open file selected."""
        words, nodes = self.find.get_text().lower().split(), []
        if words or self.only == "changed":
            some = [f for f in (sorted(self.state) if self.only == "changed" else self.files) if all(w in f.lower() for w in words)]
            some.sort(key=lambda f: words and words[-1] not in f.rsplit("/", 1)[-1].lower())   # in its name before its folder
            nodes = [Node(f, 0, flat=True) for f in some[:500]]
        else:
            def walk(at, path, deep):
                for name in sorted(at, key=lambda n: (at[n] is None, n.lower())):
                    nodes.append(Node(path + name, deep))
                    if at[name] is not None and path + name in self.open_dirs:
                        walk(at[name], path + name, deep + 1)
            walk(self.tree, "", 0)
        self.painting = True
        self.store.splice(0, self.store.get_n_items(), nodes)
        at = next((i for i, n in enumerate(nodes) if n.path == self.shown), None)
        self.pick.set_selected(Gtk.INVALID_LIST_POSITION if at is None else at)
        self.painting = False
        if at is not None:
            def there():   # with some of what's around it
                for i in (max(0, at - 5), min(self.store.get_n_items() - 1, at + 5), at):
                    if 0 <= i < self.store.get_n_items():
                        self.list.scroll_to(i, Gtk.ListScrollFlags.NONE, None)
                return False
            GLib.idle_add(there)

    def fold(self, node, to=None):
        """A folder opened or folded (to: only that way)."""
        if not node or not node.folder or to is not None and to == (node.path in self.open_dirs):
            return
        self.open_dirs ^= {node.path}
        i = next((i for i in range(self.store.get_n_items()) if self.store.get_item(i).path == node.path), 0)
        self.fill()
        self.painting = True
        self.pick.set_selected(i)
        self.painting = False
        self.list.scroll_to(i, Gtk.ListScrollFlags.FOCUS, None)

    def clicked(self, x, y):
        w = self.list.pick(x, y, Gtk.PickFlags.DEFAULT)
        node = self.pick.get_selected_item()
        if w is not None and w is not self.list and node:
            self.fold(node)

    def tree_key(self, _c, key, *_):
        node = self.pick.get_selected_item()
        if key == Gdk.KEY_Right and node and node.folder:
            self.fold(node, True)
        elif key == Gdk.KEY_Left and node and node.folder and node.path in self.open_dirs:
            self.fold(node, False)
        elif key == Gdk.KEY_Left and node and node.deep:   # to its folder
            up = node.path.rstrip("/").rsplit("/", 1)[0] + "/"
            i = next((i for i in range(self.store.get_n_items()) if self.store.get_item(i).path == up), None)
            if i is not None:
                self.pick.set_selected(i)
                self.list.scroll_to(i, Gtk.ListScrollFlags.FOCUS, None)
        else:
            return False
        return True

    def selected(self, *_):
        node = self.pick.get_selected_item()
        if node and not node.folder and not self.painting:
            self.show(node.path)

    # ---- the file -------------------------------------------------------------------------------------
    def go(self, folder, file, against):
        """Asked for another file while it's open (main)."""
        if os.path.abspath(folder) != self.folder or against != self.against:
            self.folder, self.against, self.shown, self.open_dirs = os.path.abspath(folder), against, None, set()
        self.want = file
        self.load()

    def show(self, path, again=False):
        if path == self.shown and not again:
            return
        self.shown = path
        up = path
        while "/" in up:   # its folders open, to see where it is
            up = up.rsplit("/", 1)[0]
            self.open_dirs.add(up + "/")
        changed = path in self.state
        gone = changed and diffview.kind(self.state[path])[0] == "D"
        mode = "diff" if gone else (self.mode or "diff") if changed else "file"
        folder, name = os.path.split(path)
        self.where.set_text(folder.replace("/", " / ") + " / " if folder else "")
        self.name.set_text(name)
        self.pictured(self.picture, path)
        clear(self.modes)
        if changed and not gone:
            self.modes.append(uikit.segments([("diff", "Changes"), ("file", "Whole file")], mode, self.pick_mode))
        for b in (self.up, self.down):
            b.set_visible(changed)

        def read():
            full, against = os.path.join(self.root, path), self.against or "HEAD"
            new = self.state.get(path) == "??" or changed and git(self.root, "cat-file", "-e", f"{against}:{self.was.get(path, path)}") is None
            names = [self.was[path]] if path in self.was else []
            diff = "" if new or not changed else git(self.root, "diff", "-M", "--no-color", "--no-ext-diff", *(["-U0"] if mode == "file" else []), against, "--", *names, path) or ""
            text, why = "", ""
            if not gone:
                try:
                    if os.path.isdir(full) or not os.path.isfile(full):
                        why = "Another repository" if os.path.isdir(full) else "Not a file"   # (a submodule; a dangling link)
                    elif os.path.getsize(full) > BIG:
                        why = f"Too big to show ({os.path.getsize(full) >> 20} MB)"
                    else:
                        with open(full, "rb") as f:
                            data = f.read()
                        why, text = ("Not a text file", "") if b"\0" in data[:8000] else ("", data.decode(errors="replace"))
                except OSError as e:
                    why = f"Can't read it: {e.strerror}"
            GLib.idle_add(self.showed, path, mode, new, diff, text, why, again)
        threading.Thread(target=read, daemon=True).start()

    def showed(self, path, mode, new, diff, text, why, again):
        if path != self.shown:
            return False
        what = path, mode, diff, text, why
        if again and what == getattr(self, "last", None):   # the window came back and nothing moved: the place in it stays
            return False
        self.last = what
        clear(self.counts)
        lines = [l[:1] for l in diff.splitlines() if not l.startswith(("+++ ", "--- "))]
        adds, dels = (len(text.splitlines()), 0) if new else (lines.count("+"), lines.count("-"))
        for sign, n, cls in (("+", adds, "adds"), ("\u2212", dels, "dels")):
            if n:
                self.counts.append(label(f"{sign}{n:,}", cls))
        if why:
            clear(self.note)
            self.note.append(uikit.empty("\uf15b", why, "", button("Open it", lambda: self.run("xdg-open", os.path.join(self.root, path)))))
            self.stack.set_visible_child_name("note")
            return False
        self.stack.set_visible_child_name("code")
        if mode == "diff" and not new:
            diffview.paint(self.code, diff, path=path)
        else:   # (a new file: all of it is, so it's shown as it is)
            diffview.paint_file(self.code, text, path, {} if new else diffview.changed_lines(diff))
        for b in (self.up, self.down):
            b.set_sensitive(bool(self.code.changes))
        return False

    def pick_mode(self, mode):
        self.mode = mode
        self.show(self.shown, again=True)

    def hop(self, by):
        diffview.hop(self.code, by)

    # ---- keys, buttons --------------------------------------------------------------------------------
    def key(self, keyval, state):
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_p, Gdk.KEY_f) or keyval == Gdk.KEY_slash and not self.typing():
            self.find.grab_focus()
        elif keyval == Gdk.KEY_F5:
            self.load()
        elif self.typing() or state & Gdk.ModifierType.CONTROL_MASK:
            return False
        elif keyval in (Gdk.KEY_n, Gdk.KEY_p):
            self.hop(1 if keyval == Gdk.KEY_n else -1)
        elif keyval == Gdk.KEY_w:
            wrap = self.code.get_wrap_mode() == Gtk.WrapMode.NONE
            self.code.set_wrap_mode(Gtk.WrapMode.WORD_CHAR if wrap else Gtk.WrapMode.NONE)
            self.code.get_ancestor(Gtk.ScrolledWindow).set_policy(Gtk.PolicyType.NEVER if wrap else Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
            self.say("Long lines wrap" if wrap else "Long lines run on")
        elif keyval == Gdk.KEY_v:
            self.vscode()
        else:
            return False
        return True

    def shown_changed(self, shown):
        if shown and self.files:
            self.load()

    def copy_path(self):
        if self.shown:
            Gdk.Display.get_default().get_clipboard().set(self.shown)
            self.say("Path copied")

    @staticmethod
    def run(*argv):
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def vscode(self):
        self.run("uwsm", "app", "--", "code", self.root, *([os.path.join(self.root, self.shown)] if self.shown else []))


def make(folder, file="", against=""):
    return Code(folder, file, against)


def main():
    args = sys.argv[1:]
    against = args.pop(args.index("--against") + 1) if "--against" in args[:-1] else ""
    args = [a for a in args if a != "--against"]
    if not args:
        sys.exit("codegui.py <folder> [file] [--against <commit>]")
    asked = [os.path.abspath(args[0]), args[1] if len(args) > 1 else "", against]
    main_loop_gc()
    view = make(*asked)
    app = PanelApp(view, "panels.code", (1230, 690))
    act = Gio.SimpleAction.new("open", GLib.VariantType.new("as"))

    def opened(_a, given):
        view.go(*given.unpack())
        app.bring_back() if app.windowed and not app.win.is_active() else app.win.present()
    act.connect("activate", opened)
    app.add_action(act)
    app.register(None)
    if app.get_is_remote():   # open already: it goes to this file
        app.activate_action("open", GLib.Variant("as", asked))
        Gio.bus_get_sync(Gio.BusType.SESSION, None).flush_sync(None)
        return
    app.run([])


if __name__ == "__main__":
    main()
