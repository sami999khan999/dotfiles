#!/usr/bin/env panel
# codegui.py — Code: a project's files to read, laid out as VS Code's: the open file at the left, the folders at the right.
# Commit and agentmux's diff panel open it (Open in a window, on the file they show); it only reads, VS Code is one key away.
#   codegui.py <folder> [file] [--against <commit>]     run again with another file, the open window goes to it
#   left   the file: its changes (against the last commit, or --against) or the whole of it, its changed lines
#          marked (diffview.py)
#          tabs over it: a file only looked at (slanted) gives its place to the next, Enter or a double click keeps it
#   right  the folders, as git sees them (what .gitignore names stays out): a changed file has its letter and
#          colour, a folder with changes in it a dot; Changed shows those files only, typing finds any by its path
import os, subprocess, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi
gi.require_version("GtkSource", "5")
from gi.repository import GObject, GtkSource
from gtkkit import (Gdk, Gio, GLib, Gtk, Pango, PanelApp, View, box, button, clear, label, main_loop_gc, scrolled,
                    themelib)
import diffview
import fileicons
import folds
import uikit

MODERN = True   # one layout in every style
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
.code-tab { padding: 0 4px 0 10px; min-height: 28px; border-bottom: 2px solid transparent; }
.code-tab:hover { background: alpha(#292e42, .5); } .code-tab.on { background: #292e42; border-bottom-color: #6b8fe0; }
.code-tab-name { color: #a9b1d6; font-weight: normal; } .code-tab.on .code-tab-name { color: #c0caf5; } .code-tab-name.glance { font-style: italic; }
.code-tab-name.st-mod { color: #e0af68; } .code-tab-name.st-new { color: #9ece6a; } .code-tab-name.st-del { color: #f7768e; } .code-tab-name.st-ren { color: #7aa2f7; }
button.code-tab-shut { min-width: 20px; min-height: 20px; padding: 0; opacity: 0; } .code-tab:hover button.code-tab-shut, .code-tab.on button.code-tab-shut { opacity: 1; }
.code-seek { background: #1a1b26; border: 1px solid #3b4261; padding: 4px 6px; margin: 8px 18px 0 0; }
paned.code-halves > separator { background: transparent; min-width: 6px; border: none; }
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

    def __init__(self, path, deep, flat=False, name=""):
        super().__init__()
        self.path, self.deep, self.flat = path, deep, flat
        self.folder = path.endswith("/")
        self.name = name or path.rstrip("/").rsplit("/", 1)[-1]


class Code(View):
    icon = "\uf121"
    title = "Code"
    interval = 0
    css = CSS
    framed = False
    hints = [("/", "find a file"), ("\u2191\u2193", "files"), ("Ctrl+F", "in the file"), ("n p", "changes"), ("Ctrl+W", "close tab"), ("v", "VS Code"), ("Esc", "close")]

    def __init__(self, folder, file="", against=""):
        super().__init__()
        self.folder, self.against, self.want = os.path.abspath(folder), against, file
        self.subtitle = os.path.basename(self.folder)
        self.root, self.files, self.state, self.was = self.folder, [], {}, {}
        self.tree, self.open_dirs, self.dirty = {}, set(), set()
        self.shown, self.mode, self.only = None, None, "all"   # mode: "diff" / "file", what was picked last
        self.painting = self.started = False
        self.tabs, self.glance = [], None   # the open files; the one only looked at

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
        self.coded = diffview.framed(self.code)
        self.build_seek()
        self.stack = Gtk.Stack(vexpand=True, hexpand=True)
        self.stack.add_named(self.coded, "code")
        self.stack.add_named(self.note, "note")
        self.tab_row = box(False, 2, classes=("code-tabs",))
        tabs = Gtk.ScrolledWindow(child=self.tab_row, vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL, propagate_natural_height=True)
        self.tab_room = tabs
        page = box(True, 8, tabs, head, box(True, 0, self.stack, classes=("diff-box",)))
        page.set_hexpand(True)

        self.store = Gio.ListStore(item_type=Node)
        self.pick = Gtk.SingleSelection(model=self.store, autoselect=False, can_unselect=True)
        make = Gtk.SignalListItemFactory()
        make.connect("setup", self.row_made)
        make.connect("bind", self.row_filled)
        make.connect("unbind", lambda _f, item: self.bound.get(item.get_item().path) is item and self.bound.pop(item.get_item().path))
        self.rest = None   # (where, lines) still to add to a folder that opened
        self.bound = {}   # path → the list's line for it, of those that are made
        self.list = folds.FoldList(model=self.pick, factory=make, single_click_activate=False, css_classes=["code-tree"])
        self.pick.connect("notify::selected", self.selected)
        self.list.connect("activate", lambda _l, i: self.activated(self.store.get_item(i)))   # Enter, a double click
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
        self.shut = button("", self.shut_all, "flat", tooltip="Fold every folder", icon="\ueac5")
        self.shut.set_halign(Gtk.Align.END)
        self.shut.set_hexpand(True)
        self.shut.set_valign(Gtk.Align.CENTER)
        side = box(True, 8, self.find, box(False, 4, self.kinds, self.shut), room, classes=("code-side",))
        side.set_size_request(SIDE, -1)
        side.set_hexpand(False)
        self.load()
        if MODERN:   # as uiframe.split, the other way round: the page on a card, the folders on the frame beside it
            page.add_css_class("win-card")
            page.add_css_class("split-stage")
            side.add_css_class("split-side")
            return self.halves(page, side)
        page.set_margin_end(14)
        whole = box(False, 0, self.halves(page, side))
        for edge in ("start", "end", "top", "bottom"):
            getattr(whole, f"set_margin_{edge}")(16)
        return whole

    @staticmethod
    def halves(page, side):
        """The two beside each other, the line between to drag."""
        def freed(*_):
            side.set_size_request(180, -1)
            return False
        pan = Gtk.Paned(start_child=page, end_child=side, resize_start_child=True, resize_end_child=False, shrink_start_child=False,
                        shrink_end_child=False, hexpand=True, css_classes=["code-halves"])
        pan.connect("map", lambda *_: GLib.timeout_add(300, lambda: (pan.set_position(pan.get_position()), freed()) and False))
        return pan

    def build_seek(self):
        """Ctrl+F: find in the file, at the code's top right; Enter the next, Shift+Enter the one before."""
        buf = self.code.get_buffer()
        self.seeking = GtkSource.SearchSettings(case_sensitive=False, wrap_around=True)
        self.seeker = GtkSource.SearchContext.new(buf, self.seeking)
        self.seek_box = Gtk.SearchEntry(placeholder_text="Find in this file", width_chars=22)
        self.seek_said = label("", "code-where")
        self.seek_said.set_width_chars(8)
        self.seek_bar = box(False, 6, self.seek_box, self.seek_said, button("", lambda: self.seek(-1), "flat", tooltip="The one before (Shift+Enter)", icon="\uf062"),
                            button("", lambda: self.seek(1), "flat", tooltip="The next (Enter)", icon="\uf063"),
                            button("", self.seek_shut, "flat", tooltip="Close (Esc)", icon="\uf00d"), classes=("code-seek",))
        self.seek_bar.set_halign(Gtk.Align.END)
        self.seek_bar.set_valign(Gtk.Align.START)
        self.seek_bar.set_visible(False)
        self.coded.add_overlay(self.seek_bar)
        self.seek_box.connect("search-changed", lambda e: self.seek_bar.get_visible() and (self.seeking.set_search_text(e.get_text() or None), self.seek(0)))
        self.seek_box.connect("activate", lambda *_: self.seek(1))
        self.seek_box.connect("previous-match", lambda *_: self.seek(-1))
        self.seek_box.connect("stop-search", lambda *_: self.seek_shut())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, k, _n, st: k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and bool(st & Gdk.ModifierType.SHIFT_MASK) and (self.seek(-1) or True))
        self.seek_box.add_controller(keys)
        self.seeker.connect("notify::occurrences-count", lambda *_: self.seek_count())

    def seek_open(self):
        self.seek_bar.set_visible(True)
        self.seek_box.grab_focus()
        self.seek_box.select_region(0, -1)
        self.seeking.set_search_text(self.seek_box.get_text() or None)   # what was looked for last time
        self.seek_count()

    def seek_shut(self):
        self.seek_bar.set_visible(False)
        self.seeking.set_search_text(None)
        self.code.grab_focus()

    def seek(self, by):
        buf = self.code.get_buffer()
        ends = buf.get_selection_bounds() or (buf.get_iter_at_mark(buf.get_insert()),) * 2
        found = self.seeker.backward(ends[0]) if by < 0 else self.seeker.forward(ends[1] if by else ends[0])
        if found[0]:
            buf.select_range(found[1], found[2])
            self.code.scroll_to_iter(found[1], 0, True, 0, .3)
        self.seek_count()

    def seek_count(self):
        n, bounds = self.seeker.get_occurrences_count(), self.code.get_buffer().get_selection_bounds()
        at = self.seeker.get_occurrence_position(*bounds) if bounds and n > 0 else 0
        self.seek_said.set_text("" if not self.seeking.get_search_text() else "None" if n == 0 else f"{at} of {n:,}" if at > 0 else f"{n:,}" if n > 0 else "")

    # ---- the tabs: a file looked at takes the last such one's place (slanted), Enter or a double click keeps it ----
    def tab(self, path, keep=False):
        if path not in self.tabs:
            if self.glance in self.tabs:
                self.tabs[self.tabs.index(self.glance)] = path
            else:
                self.tabs.insert(self.tabs.index(self.shown) + 1 if self.shown in self.tabs else len(self.tabs), path)
            self.glance = path
        if keep and self.glance == path:
            self.glance = None

    def paint_tabs(self):
        clear(self.tab_row)
        names = [t.rsplit("/", 1)[-1] for t in self.tabs]
        for path, name in zip(self.tabs, names):
            image, words = Gtk.Image(pixel_size=16), label(name, "code-tab-name", *(["glance"] if path == self.glance else []))
            self.pictured(image, path)
            if path in self.state:
                words.add_css_class(diffview.kind(self.state[path])[1])
            parts = [image, words]
            if names.count(name) > 1:   # which of them
                parts.append(label(os.path.basename(os.path.dirname(path)) or ".", "code-where"))
            shut = button("", lambda p=path: self.shut_tab(p), "flat", "code-tab-shut", tooltip="Close (Ctrl+W)", icon="\uf00d")
            tab = box(False, 6, *parts, shut, classes=("code-tab", *(["on"] if path == self.shown else [])))
            tab.set_tooltip_text(path)
            press = Gtk.GestureClick(button=0)
            press.connect("released", lambda g, n, _x, _y, p=path: self.shut_tab(p) if g.get_current_button() == 2 else self.tab_to(p, n > 1))
            tab.add_controller(press)
            self.tab_row.append(tab)
            if path == self.shown:
                GLib.idle_add(self.tab_seen, tab)

    def tab_to(self, path, keep=False):
        self.show(path, keep=keep)
        self.fill()   # the folders go to it too

    def tab_seen(self, tab):
        ok, r = tab.compute_bounds(self.tab_row)
        if ok:
            self.tab_room.get_hadjustment().clamp_page(r.get_x(), r.get_x() + r.get_width())
        return False

    def shut_tab(self, path):
        if path not in self.tabs or len(self.tabs) == 1:   # (the last one stays: there'd be nothing to look at)
            return
        i = self.tabs.index(path)
        self.tabs.remove(path)
        if path == self.shown:
            self.show(self.tabs[min(i, len(self.tabs) - 1)])
            self.fill()
        else:
            self.paint_tabs()

    def activated(self, node):
        self.fold(node) if node.folder else self.show(node.path, keep=True)

    def shut_all(self):
        self.open_dirs.clear()
        self.fill()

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
        self.bound[node.path] = item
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
        self.tabs = [t for t in self.tabs if t in files]
        if self.shown not in files:
            self.shown = None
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
                self.show(want, keep=True)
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

    def lines(self):
        """The lines to show: the open folders' (or what's typed finds, or the changed files)."""
        words, nodes = self.find.get_text().lower().split(), []
        if words or self.only == "changed":
            some = [f for f in (sorted(self.state) if self.only == "changed" else self.files) if all(w in f.lower() for w in words)]
            some.sort(key=lambda f: words and words[-1] not in f.rsplit("/", 1)[-1].lower())   # in its name before its folder
            nodes = [Node(f, 0, flat=True) for f in some[:500]]
        else:
            def walk(at, path, deep):
                for name in sorted(at, key=lambda n: (at[n] is None, n.lower())):
                    sub = at[name]
                    while sub and len(sub) == 1 and next(iter(sub)).endswith("/"):   # a folder with only a folder in it: one line
                        name += next(iter(sub))
                        sub = next(iter(sub.values()))
                    nodes.append(Node(path + name, deep, name=name.rstrip("/").replace("/", " / ")))
                    if sub is not None and path + name in self.open_dirs:
                        walk(sub, path + name, deep + 1)
            walk(self.tree, "", 0)
        return nodes

    def fill(self):
        """Every line made again, the open file selected."""
        nodes, self.rest = self.lines(), None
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
        self.add_rest(all=True)
        self.open_dirs ^= {node.path}
        i = next((i for i in range(self.store.get_n_items()) if self.store.get_item(i).path == node.path), 0)

        def change():   # only the lines that come or go: with all of them made again the list lost its place, and took 0.1 s
            nodes, had = self.lines(), self.store.get_n_items()
            more = len(nodes) - had
            self.painting = True
            new = nodes[i + 1:i + 1 + max(0, more)]
            fit = self.list.get_height() // 20 + 2   # (a view's worth at most, the rest once it has slid open: a long folder's lines took 0.1 s to make)
            self.store.splice(i + 1, max(0, -more), new[:fit])
            if new[fit:]:
                self.rest = i + 1 + fit, new[fit:]
                GLib.timeout_add(folds.FOLD_MS + 130, self.add_rest)
            self.pick.set_selected(i)
            self.painting = False
            if item := self.bound.get(node.path):   # its arrow, its picture, its dot
                self.row_filled(None, item)
            self.list.scroll_to(i, Gtk.ListScrollFlags.FOCUS, None)
        self.list.fold(i, change, node.path)

    def add_rest(self, all=False):
        """What's below the view of a long folder just opened, a few lines at a time."""
        if self.rest:
            (at, nodes), n = self.rest, len(self.rest[1]) if all else 12
            self.rest = (at + n, nodes[n:]) if nodes[n:] else None
            self.store.splice(at, 0, nodes[:n])
            if self.rest:
                GLib.timeout_add(16, self.add_rest)
        return False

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
            i = next((i for i in range(self.pick.get_selected(), -1, -1) if self.store.get_item(i).deep < node.deep), None)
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
            self.folder, self.against, self.shown, self.open_dirs, self.tabs = os.path.abspath(folder), against, None, set(), []
        self.want = file
        self.load()

    def show(self, path, again=False, keep=False):
        self.tab(path, keep)
        if path == self.shown and not again:
            return keep and self.paint_tabs()
        moved, self.shown = path != self.shown, path
        self.paint_tabs()
        if moved and self.seek_bar.get_visible():
            self.seek_shut()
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
            diff = "" if new or not changed else git(self.root, "diff", "-M", "--no-color", "--no-ext-diff", "-U0" if mode == "file" else diffview.context(os.path.join(self.root, path)), against, "--", *names, path) or ""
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
            GLib.idle_add(self.showed, path, mode, new, diff, text, why, again, priority=GLib.PRIORITY_DEFAULT)   # (before a long file's layout is done)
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
        if state & Gdk.ModifierType.CONTROL_MASK and keyval == Gdk.KEY_p or keyval == Gdk.KEY_slash and not self.typing():
            self.find.grab_focus()
        elif state & Gdk.ModifierType.CONTROL_MASK and keyval == Gdk.KEY_f:
            self.seek_open()
        elif state & Gdk.ModifierType.CONTROL_MASK and keyval == Gdk.KEY_w:
            self.shut_tab(self.shown)
        elif state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and self.shown in self.tabs:
            self.show(self.tabs[(self.tabs.index(self.shown) + (1 if keyval == Gdk.KEY_Tab else -1)) % len(self.tabs)])
            self.fill()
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
    app = PanelApp(view, "panels.code", (0.90, 0.90))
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
