# codepane.py — the files column of the agentmux app (agentsgui.py, Ctrl+E): the thread's folder, laid out as VS Code's:
# the open file at the left, the folders at the right. It takes the terminals' place beside the chat (one of the two at a time).
# Writing in a file, and making, naming, moving and deleting them: codeedit.py (Code is made of its two halves). codeopen.py <folder> [file] opens a file here from anywhere (Commit, Changes).
#   the file     its changes (against the last commit, or the one asked for), the whole of it with its changed lines marked
#                (diffview.py), or drawn to be read: PDF, Markdown, pictures, tables… (fileviews.py)
#                tabs over it: a file only looked at (slanted) gives its place to the next, Enter or a double click keeps it
#                the line under it: what it is, its size on screen (Ctrl + / \u2212 / 0)
#   the folders  as git sees them (what .gitignore names stays out): a changed file has its letter and colour, a folder with
#                changes in it a dot. Files finds one by its path, Search looks in all of them for words (git grep)
import json, os, subprocess, threading

import gi
gi.require_version("GtkSource", "5")
from gi.repository import GObject, GtkSource
from gtkkit import (Gdk, Gio, GLib, Gtk, Pango, box, button, clear, icon, label, recolor, scrolled, themelib)
import agentchat
import codeedit
import codefiles
import diffview
import fileicons
import fileviews
import folds
import lib
import prompts
import uikit

LEAST = 300             # px the column needs
ROOM = 400              # and with the folders beside the file: in less they step aside
LINE = 1                # px of the line between the two
SIDE, SIDE_LEAST = 210, 170   # the folders' width, and their narrowest
ALONE = 260             # and with no file beside them
ZOOMS = (.6, .7, .8, .9, 1, 1.1, 1.25, 1.4, 1.6, 1.8, 2, 2.5, 3, 4)
SIZES = ("code", "read", "page", "image")   # what each has a size of its own for
FOUND = 400             # lines found shown at most
MOST = 20000            # files listed at most (a folder that isn't git's)
BIG = 3 << 20           # bytes of a file shown
SKIP = {".git", "node_modules", "__pycache__", ".venv", "target", "dist", ".next", ".cache"}   # where there's no .gitignore
CSS = diffview.CSS + """
.code-tree { background: transparent; }
.code-tree > row { padding: 0 8px 0 4px; min-height: 22px; border: none; }
.code-tree > row:hover { background: alpha(#292e42, .5); }
.code-tree > row:selected { background: #292e42; }
.code-lists { padding: 8px 8px 0 8px; } .code-find { margin-right: -6px; } .code-strip, .code-side-head { border-bottom: 1px solid alpha(#3b4261, .7); }
.code-name { color: #a9b1d6; }
.code-name.st-mod { color: #e0af68; font-weight: normal; } .code-name.st-new { color: #9ece6a; font-weight: normal; }
.code-name.st-del { color: #f7768e; font-weight: normal; text-decoration: line-through; } .code-name.st-ren { color: #7aa2f7; font-weight: normal; }
.code-by { color: #a9b1d6; font-size: 9pt; font-weight: 700; } .code-where { color: #565f89; font-size: 9pt; } .code-caret { color: #a9b1d6; min-width: 16px; margin-right: 2px; transition: none; } .code-caret.turning { transition: transform 200ms ease-out; }
.code-guide { min-width: 7px; margin-left: 8px; border-left: 1px solid alpha(#3b4261, .9); }
.code-dot { color: #e0af68; font-size: 7pt; }
.code-tree > row.aimed { background: #292e42; } .code-tree .cut { opacity: .45; }
.code-namer { background: #16161e; color: #c0caf5; border: 1px solid #6b8fe0; padding: 0 5px; min-height: 18px; margin: 1px 0; caret-color: #c0caf5; } .code-namer.wrong { border-color: #f7768e; }
.code-wrong { background: #1a1b26; color: #f7768e; border: 1px solid #f7768e; padding: 4px 8px; font-size: 9pt; }
.code-clash { background: alpha(#e0af68, .1); padding: 4px 6px 4px 10px; margin: 0 4px 6px 0; } .code-clash-said { color: #c0caf5; font-size: 9pt; }
.code-tab-dot { color: #c0caf5; font-size: 8pt; } .code-tab.unsaved:not(:hover) button.code-tab-shut { opacity: 0; } .code-tab.unsaved:hover .code-tab-dot { opacity: 0; } textview.commit-diff { caret-color: #c0caf5; }
.code-head { min-height: 30px; }
.code-file { color: #c0caf5; font-weight: 700; }
.code-tree .st { min-width: 14px; }
.code-tab { padding: 0 4px 0 10px; min-height: 28px; border-bottom: 2px solid transparent; }
.code-tab:hover { background: alpha(#292e42, .5); } .code-tab.on { background: #292e42; border-bottom-color: #6b8fe0; }
.code-tab-name { color: #a9b1d6; font-weight: normal; } .code-tab.on .code-tab-name { color: #c0caf5; } .code-tab-name.glance { font-style: italic; }
.code-tab-name.st-mod { color: #e0af68; } .code-tab-name.st-new { color: #9ece6a; } .code-tab-name.st-del { color: #f7768e; } .code-tab-name.st-ren { color: #7aa2f7; }
button.code-tab-shut { min-width: 20px; min-height: 20px; padding: 0; opacity: 0; } .code-tab:hover button.code-tab-shut, .code-tab.on button.code-tab-shut { opacity: 1; }
.code-seek { background: #1a1b26; border: 1px solid #3b4261; padding: 4px 6px; margin: 8px 12px 0 8px; } .code-seek entry { min-width: 40px; } .code-seek button { min-width: 24px; padding: 0 2px; }
paned.code-halves > separator { background: alpha(#3b4261, .7); background-image: none; box-shadow: none; min-width: 1px; padding: 0; margin: 0; border: none; }
paned.code-halves > separator:hover { background: #6b8fe0; }
.code-strip, .code-side-head { padding: 0 2px 0 8px; } .code-tools button { min-width: 28px; min-height: 28px; padding: 0; color: #737aa2; } .code-tools button:hover { background: #292e42; color: #c0caf5; }
.code-tools button.on { color: #c0caf5; } .code-head .segments { padding: 1px; } .code-head .segments button { min-height: 22px; padding: 0 10px; font-size: 12.5px; } .code-page { padding: 0 6px 0 10px; } .code-head { padding: 0 6px 0 2px; }
.code-status { min-height: 26px; margin: 0 -6px 0 -10px; padding: 0 10px 0 12px; } .code-said { color: #737aa2; font-size: 12px; }
.code-status button { min-width: 22px; min-height: 22px; padding: 0 4px; } button.code-size { font-size: 12px; font-weight: 400; min-width: 42px; color: #a9b1d6; }
.code-found { background: transparent; } .code-found > row { padding: 1px 8px 1px 6px; min-height: 22px; }
.code-found > row:hover { background: alpha(#292e42, .5); } .code-found > row:selected { background: #292e42; }
.code-hit { color: #a9b1d6; font-size: 12px; } .code-hit-n { color: #565f89; font-size: 11px; min-width: 28px; }
.file-page { padding: 14px 18px 24px 14px; } .file-shot { margin: 4px 0 12px 0; } .file-pdf-page { box-shadow: 0 1px 6px alpha(black, .45); }
.file-table { background: transparent; } .file-table > header > button { background: #1a1b26; color: #c0caf5; padding: 5px 9px; border: none; border-right: 1px solid alpha(#3b4261, .5); font-size: 12.5px; font-weight: 600; }
.file-table > listview { background: transparent; } .file-table > listview > row { background: transparent; } .file-table > listview > row:hover { background: alpha(#292e42, .5); }
.file-table > listview > row > cell { padding: 4px 9px; border-bottom: 1px solid alpha(#3b4261, .4); } .file-cell { color: #a9b1d6; font-size: 12.5px; } .file-nth { color: #565f89; font-size: 11px; }
.file-sheets { padding: 8px; } .file-sound { margin: 0 24px 40px 24px; }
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


def empty_folders(root, files):
    """The folders with no file in them: git knows nothing of them, so a new one wasn't there."""
    full, out = {""}, []
    for f in files:
        while "/" in f:
            f = f.rpartition("/")[0]
            if f in full:
                break
            full.add(f)
    if os.path.exists(os.path.join(root, ".git")):
        some = [d.rstrip("/") for d in (git(root, "ls-files", "-o", "--directory", "--exclude-standard", "-z") or "").split("\0") if d.endswith("/")]
    else:
        some = [""]
    for top in some[:400]:
        for at, dirs, names in os.walk(os.path.join(root, top)):
            rel = os.path.relpath(at, root)
            if rel != "." and os.path.exists(os.path.join(at, ".git")):   # (another repository)
                dirs[:] = []
                continue
            dirs[:] = [d for d in dirs if d not in SKIP]
            if not dirs and not names and rel not in full and rel != ".":
                out.append(rel + "/")
            if len(out) > 1000:
                return out
    return out


class NameFirst(Gtk.LayoutManager):
    """A line's words: the name has the room it needs, then the folder if it fits whole (cut, it was unreadable, and cut the
    name too). One with `cuts` takes what's left."""
    __gtype_name__ = "DotNameFirst"
    GAP = 8

    def do_get_request_mode(self, _w):
        return Gtk.SizeRequestMode.CONSTANT_SIZE

    def do_measure(self, w, way, _for):
        some = [c.measure(way, -1) for c in agentchat.children_of(w) if c.should_layout()]
        if way == Gtk.Orientation.VERTICAL:
            return max((m[0] for m in some), default=0), max((m[1] for m in some), default=0), -1, -1
        return 0, some[0][1] if some else 0, -1, -1

    def do_allocate(self, w, width, height, _base):
        name, *rest = agentchat.children_of(w)
        at = min(width, name.measure(Gtk.Orientation.HORIZONTAL, -1)[1])
        self.put(name, 0, at, height)
        left = width - at - self.GAP
        for c in rest:
            if not c.should_layout():
                continue
            need = c.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            fits = 0 < need and (need <= left or getattr(c, "cuts", False) and left > 24)
            c.set_child_visible(fits)
            if fits:
                self.put(c, at + self.GAP, min(need, left), height)

    @staticmethod
    def put(c, x, width, height):
        r = Gdk.Rectangle()
        r.x, r.y, r.width, r.height = x, 0, width, height
        c.size_allocate(r, -1)


class Node(GObject.Object):
    """A line of the folders: a folder (its path ends in /), a file, or a prompt over the files it changed (head)."""
    __gtype_name__ = "DotCodeNode"

    def __init__(self, path, deep, flat=False, name="", head=False, said="", tip="", under=False):
        super().__init__()
        self.path, self.deep, self.flat, self.head = path, deep, flat, head
        self.said, self.tip, self.under = said, tip, under   # a head's: the prompt's words, its tooltip; under: a file with a head over it
        self.folder = path.endswith("/") and not head
        self.opens = self.folder or head
        self.name = name or path.rstrip("/").rsplit("/", 1)[-1]


class Code(codeedit.Editor, codeedit.Files, Gtk.Box):
    """The column. say(words, …) and menu(anchor, items) are the window's; closed() puts it away, on_fill(on) gives it the
    whole width (the chat hidden) or gives that back; sizes: {what: its zoom}, keep_sizes(them) when one changed; kept: the
    folder list, {"open": it stays open, "dirs": {a folder: those open in it}, "page": the file is shown beside it, "alone": its width
    without}, keep(it) when that changed."""

    def __init__(self, say, menu, closed, on_fill, sizes, keep_sizes, kept, keep):
        super().__init__(orientation=Gtk.Orientation.HORIZONTAL, css_classes=["code-pane"])
        self.say, self.menu, self.closed, self.on_fill, self.keep_sizes = say, menu, closed, on_fill, keep_sizes
        self.sizes = {k: sizes.get(k) if sizes.get(k) in ZOOMS else 1 for k in SIZES}
        self.kept = {"open": kept.get("open", True), "dirs": kept.get("dirs") or {}, "page": kept.get("page", True), "alone": kept.get("alone") or ALONE}
        self.keep = keep
        self.folder, self.against, self.want, self.want_mode = "", "", "", None
        self.left = {}      # folder -> what was open there: (tabs, the glanced at, the shown, the open folders)
        self.root, self.files, self.state, self.was = "", [], {}, {}
        self.who = {}   # {file: [thread, prompt, when, its words]}: whose lines in it aren't committed (agentmux/prompts.py)
        self.shut = set()   # the prompts folded in that list
        self.tree, self.open_dirs, self.dirty = {}, set(), set()
        self.shown, self.modes_picked, self.only = None, {}, "all"   # modes_picked: {a kind of file: "view" / "file" / "diff"}
        self.mode = "file"
        self.painting = self.filled = self.fresh = False
        self.tabs, self.glance = [], None   # the open files; the one only looked at
        self.at_line, self.viewer, self.last, self.watch, self.late, self.asked = None, None, None, None, 0, 0
        self.pointed = 0   # when the mouse was last pressed on the folders
        self.other_words = ""   # what's typed in the other of the two searches
        self.searching, self.looked = None, 0   # git grep, running; which search
        css = Gtk.CssProvider()
        css.load_from_string(recolor(CSS + themelib.panel_css("panels/codepane.css")))
        self.sized = Gtk.CssProvider()
        for i, c in enumerate((css, self.sized)):
            Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), c, Gtk.STYLE_PROVIDER_PRIORITY_USER + 2 + i)
        self.size_css()
        self.locked, self.to_write = "", ""   # why the file shown can't be written in; the one to write in once it's shown
        self.build()
        self.connect("map", lambda *_: self.follow_window(True))
        self.connect("unmap", lambda *_: self.follow_window(False))

    def follow_window(self, on):
        """Read again as the window comes back to the front: something else may have changed the files."""
        root = self.get_root()
        if not on:
            self.keep_all()
        if on and root and not self.asked:
            self.asked = root.connect("notify::is-active", lambda w, _p: w.is_active() and self.get_mapped() and self.folder and self.load())
        elif not on and self.asked and root:
            root.disconnect(self.asked)
            self.asked = 0

    def typing(self):
        at = self.get_root().get_focus() if self.get_root() else None
        if at is self.code and self.doc:
            return True
        while at is not None and at is not self:
            if isinstance(at, Gtk.Editable):
                return True
            at = at.get_parent()
        return False

    def holds_keys(self):
        at = self.get_root().get_focus() if self.get_mapped() and self.get_root() else None
        return at is not None and (at is self or at.is_ancestor(self))

    def take_keys(self):
        self.list.grab_focus()

    # ---- layout ---------------------------------------------------------------------------------------
    def build(self):
        self.code = diffview.make()
        self.name = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.START, single_line_mode=True, css_classes=["code-file"])   # (cut at its start: the file's own name is its end)
        self.counts = box(False, 6)
        self.gap = gap = box(False, 0)
        gap.set_hexpand(True)
        self.modes = box(False, 0)
        self.modes.set_valign(Gtk.Align.CENTER)
        self.picture = Gtk.Image(pixel_size=16, visible=False)
        self.head = box(False, 8, self.picture, self.name, self.counts, gap, self.modes, classes=("code-head",))
        self.head.set_size_request(-1, 50)   # (as high as the search beside it, with its room)
        self.note = box(True, 0)
        self.note.set_vexpand(True)
        self.coded = diffview.framed(self.code)
        self.stack = Gtk.Stack(vexpand=True, hexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.stack.add_named(self.coded, "code")
        self.stack.add_named(self.note, "note")
        over = Gtk.Overlay(child=self.stack)
        self.build_seek(over)
        self.start_editor()
        # the line under it: what it is, to the changes, its size
        self.said = label("", "code-said", ellipsize=True)
        self.said.set_hexpand(True)
        self.place = label("", "code-said", xalign=0)   # the caret's line and column
        self.up = button("", lambda: self.hop(-1), "flat", tooltip="Previous change (p)", icon="\uf062")
        self.down = button("", lambda: self.hop(1), "flat", tooltip="Next change (n)", icon="\uf063")
        self.size_btn = button("100%", lambda: self.zoom(0), "flat", "code-size", tooltip="Its usual size (Ctrl+0)")
        self.sizing = box(False, 0, button("", lambda: self.zoom(-1), "flat", tooltip="Smaller (Ctrl+\u2212)", icon="\uf068"), self.size_btn,
                          button("", lambda: self.zoom(1), "flat", tooltip="Larger (Ctrl++)", icon="\uf067"))
        self.status = box(False, 4, self.said, self.place, self.up, self.down, self.sizing, classes=("code-status",))
        # the tabs, level with the chat's head
        self.tab_row = box(False, 2, classes=("code-tabs",))
        self.tab_row.set_valign(Gtk.Align.CENTER)
        self.tab_room = Gtk.ScrolledWindow(child=self.tab_row, vscrollbar_policy=Gtk.PolicyType.NEVER, hscrollbar_policy=Gtk.PolicyType.EXTERNAL,
                                           propagate_natural_width=False, hexpand=True)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect("scroll", lambda _c, dx, dy: self.tab_room.get_hadjustment().set_value(self.tab_room.get_hadjustment().get_value() + (dx or dy) * 60) or True)
        self.tab_room.add_controller(wheel)
        self.on_tab = None   # the open file's: kept in sight as the row is laid out, too (new, or as wide as its name became)
        self.tab_room.get_hadjustment().connect("changed", lambda *_: self.on_tab and GLib.idle_add(self.tab_seen, self.on_tab))
        self.more = button("", self.show_menu, "flat", "am-more", tooltip="More", icon="\uf141")
        self.page_btn = button("", self.toggle_page, "flat", "am-more", tooltip="The open file, shown or away", icon="\uebf3")
        self.tree_btn = button("", self.toggle_tree, "flat", "am-more", tooltip="The folders, shown or away", icon="\uebf4")
        self.fill_btn = button("", lambda: self.fill_width(not self.filled), "flat", "am-more", tooltip="The whole width", icon="\U000f0293")
        shut = button("", self.closed, "flat", "am-more", tooltip="Close the files (Ctrl+E)", icon="\uf00d")
        self.tools = tools = box(False, 2, self.more, self.page_btn, self.tree_btn, self.fill_btn, shut, classes=("code-tools",))
        for b in agentchat.children_of(tools):
            b.set_valign(Gtk.Align.CENTER)
            b.remove_css_class("am-more")
            if isinstance(b.get_child(), Gtk.Image):
                b.get_child().set_pixel_size(16)
        self.strip = box(False, 8, self.tab_room, classes=("code-strip",))   # the buttons at its end, or over the folders: place_tools
        self.side_head = box(False, 0, classes=("code-side-head",))
        self.makers = box(False, 2, button("", self.new, "flat", tooltip="New file", icon="\uea7f"),
                          button("", lambda: self.new(folder=True), "flat", tooltip="New folder", icon="\U000f0257"), classes=("code-tools", "code-makers"))
        for b in agentchat.children_of(self.makers):
            b.set_valign(Gtk.Align.CENTER)
            if isinstance(b.get_child(), Gtk.Image):
                b.get_child().set_pixel_size(16)
        self.side_head.append(self.makers)
        self.page = page = box(True, 0, self.strip, box(True, 0, self.head, self.clash, over, self.status, classes=("code-page",)))
        page.set_hexpand(True)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL, propagation_phase=Gtk.PropagationPhase.CAPTURE)

        def turned(c, _dx, dy):   # Ctrl + the wheel, as everywhere
            if not c.get_current_event_state() & Gdk.ModifierType.CONTROL_MASK:
                return False
            if dy:
                self.zoom(-1 if dy > 0 else 1)
            return True
        wheel.connect("scroll", turned)
        over.add_controller(wheel)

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
        click.connect("pressed", lambda *_: setattr(self, "pointed", GLib.get_monotonic_time()))
        click.connect("released", lambda g, n, x, y: self.clicked(x, y))   # (each click of several quick ones, too)
        self.list.add_controller(click)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.tree_key)
        self.list.add_controller(keys)
        self.find = uikit.search("Find a file", lambda _t: self.sought(), self.take_keys)
        self.find.connect("activate", lambda *_: self.first())
        self.back = button("", lambda: self.look_in("all"), "flat", "am-more", tooltip="Back to the folders (Ctrl+P)", icon="\uf00d")
        self.back.set_visible(False)
        self.back.set_valign(Gtk.Align.CENTER)
        self.find.set_hexpand(True)
        self.find_row = box(False, 2, self.find, self.back, classes=("code-tools", "code-find"))   # (a button has 6 px round its icon: with them 8 on every side)
        self.found = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["code-found"])
        self.found.connect("row-activated", lambda _l, r: r.go and (self.open_page(), self.show(r.go[0], mode="file", line=r.go[1])))
        self.found_said = label("", "code-said", wrap=True)
        self.lists = Gtk.Stack(vexpand=True, hhomogeneous=False)
        self.lists.add_named(scrolled(self.list), "files")
        self.lists.add_named(box(True, 6, self.found_said, scrolled(self.found)), "found")
        self.start_files()
        under = Gtk.Overlay(child=self.lists)
        under.add_overlay(self.wrong)
        under.connect("get-child-position", self.wrong_at)
        self.list.get_vadjustment().connect("value-changed", lambda *_: self.wrong.get_visible() and under.queue_allocate())
        self.side = box(True, 0, self.side_head, box(True, 8, self.find_row, under, classes=("code-lists",)))
        self.place_tools()
        self.side.set_size_request(SIDE_LEAST, -1)
        self.side.set_hexpand(False)
        self.halves = Gtk.Paned(start_child=page, end_child=self.side, resize_start_child=True, resize_end_child=False, shrink_start_child=False,
                                shrink_end_child=False, hexpand=True, vexpand=True, css_classes=["code-halves"])
        self.side_wide, self.held, self.with_tree = SIDE, False, True   # held: a mouse button is down in it; with_tree: you want the folders shown
        mouse = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        mouse.connect("event", self.moused)
        self.halves.add_controller(mouse)
        self.halves.connect("notify::max-position", lambda *_: GLib.idle_add(self.place_side, priority=GLib.PRIORITY_HIGH))
        # (the tabs' room: with the folders away the paned says nothing of a new width)
        self.tab_room.get_hadjustment().connect("notify::page-size", lambda *_: GLib.idle_add(self.place_side, priority=GLib.PRIORITY_HIGH))
        self.halves.connect("notify::position", self.side_moved)
        self.halves.connect("notify::position", lambda *_: self.fit())
        self.append(box(False, 0, classes=("am-terms-line",)))
        self.append(self.halves)
        self.empty("Pick a file")

    def place_tools(self):
        """The column's buttons are at its right end: over the folders, or after the tabs while those are away; the menu beside the search."""
        row = self.find_row if self.side.get_visible() else self.tools
        if self.more.get_parent() is not row:
            self.more.get_parent().remove(self.more)
            row.append(self.more) if row is self.find_row else row.prepend(self.more)
        to = self.side_head if self.side.get_visible() else self.strip
        if self.tools.get_parent() is not to:
            if self.tools.get_parent():
                self.tools.get_parent().remove(self.tools)
            to.append(self.tools)
            self.tools.set_hexpand(to is self.side_head)
            self.tools.set_halign(Gtk.Align.END)

    def least(self):
        """px the column needs: with the folders kept open, room for them too."""
        return SIDE_LEAST + 20 if self.alone() else ROOM if self.kept["open"] and self.with_tree else LEAST

    def alone(self):
        """Only the folders: the file is put away."""
        return not self.kept["page"]

    def toggle_page(self):
        self.open_page() if self.alone() else self.put_page_away()

    def put_page_away(self):
        if self.filled:
            self.fill_width(False)
        self.kept["page"], self.with_tree = False, True
        self.keep(self.kept)
        self.place_side()
        self.refit()
        self.take_keys()

    def open_page(self):
        if not self.alone():
            return
        self.kept["page"] = True
        self.keep(self.kept)
        self.refit()
        self.place_side()
        if not self.shown and self.folder:   # (what a folder just opened shows)
            self.fresh = True
            self.load()

    refit = staticmethod(lambda: None)   # the window's: the column's width again, narrow with only the folders

    def keep_open(self):
        """The folders stay open however narrow the column is made, and are as you left them the next time; or not."""
        self.kept["open"] = on = not self.kept["open"]
        if not on:
            self.kept["dirs"] = {}
        elif not self.side.get_visible():
            self.toggle_tree()
        self.keep_dirs()
        self.keep(self.kept)

    def keep_dirs(self):
        """Which folders are open here, for the next time (of the 40 projects used last)."""
        dirs, now = self.kept["dirs"], sorted(self.open_dirs)
        if self.kept["open"] and self.folder and dirs.get(self.folder, []) != now:
            dirs.pop(self.folder, None)
            if now:
                dirs[self.folder] = now
            self.kept["dirs"] = dict(list(dirs.items())[-40:])
            self.keep(self.kept)

    def place_side(self):
        wide = self.halves.get_width()
        if wide <= 0:
            return False
        self.side.set_visible(self.alone() or self.with_tree and (wide >= ROOM or self.kept["open"]))
        self.page.set_visible(not self.alone())
        self.fill_btn.set_visible(not self.alone())
        self.place_tools()
        (self.page_btn.remove_css_class if self.alone() else self.page_btn.add_css_class)("on")
        (self.tree_btn.add_css_class if self.side.get_visible() else self.tree_btn.remove_css_class)("on")
        if self.side.get_visible() and not self.alone():
            self.halves.set_position(wide - min(self.side_wide, wide // 2) - LINE)
        self.fit()
        return False

    def fit(self):
        """In a narrow column the file's name and the search's words come before the rest."""
        room = (self.halves.get_position() if self.side.get_visible() else self.halves.get_width()) > 330
        for w in (self.counts, self.seek_steps, self.name, self.gap):   # (the tab has the name; then what's left starts at the left)
            w.set_visible(room)
        self.said.set_visible(room or not self.doc)   # (written in, the caret's place is what's left)
        self.place.set_hexpand(not room)
        self.picture.set_visible(room and self.picture.get_gicon() is not None)

    def side_moved(self, *_):
        if self.held and self.side.get_visible() and not self.alone():   # (dragged, not the column's own width changing)
            self.side_wide = max(SIDE_LEAST, self.halves.get_width() - self.halves.get_position() - LINE)

    def moused(self, c, _event):
        event = c.get_current_event()   # (PyGObject hands the signal's own over as None)
        kind = event and event.get_event_type()
        if kind in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):
            self.held = kind == Gdk.EventType.BUTTON_PRESS
        return False

    def toggle_tree(self):
        self.with_tree = not self.side.get_visible()
        if not self.with_tree:   # (one of the two stays)
            self.open_page()
        if self.with_tree and self.halves.get_width() < ROOM:   # (no room for both: the column gets it)
            self.widen(ROOM + 40)
        self.place_side()

    widen = staticmethod(lambda px: None)   # the window's: at least so wide

    def fill_width(self, on):
        self.filled = on
        (self.fill_btn.add_css_class if on else self.fill_btn.remove_css_class)("on")
        self.fill_btn.set_tooltip_text("Beside the chat again" if on else "The whole width")
        self.on_fill(on)

    def show_menu(self):
        items = [("\uf07c", "Open with its own app", self.open_out), ("\uf121", "Open in VS Code\tv", self.vscode), ("\uf0c5", "Copy its path", self.copy_path)] if self.shown else []
        if self.is_dirty(self.shown):
            some = len(self.unsaved())
            items = [("\uf0c7", ("Save", None, "Ctrl+S"), self.save), *([("\uf0c7", f"Save all {some}", self.save_all)] if some > 1 else []),
                     *([("\uf0e2", "Back to what's saved", self.revert)] if self.doc is self.doc_of(self.shown) else []), ("", None, None), *items]
        items = [("\uea7f", "New file\u2026", self.new), ("\U000f0257", "New folder\u2026", lambda: self.new(folder=True)), ("", None, None), *items]
        items += [("\uf002", "Search in all files", lambda: self.look_in("found")),
                  *([("\uf126", f"Not committed yet ({len(self.state)})", lambda: self.look_in("changed"))] if self.state else []), ("\uf021", "Read it all again", self.load)]
        if self.only == "all" and self.open_dirs:
            items.append(("\ueac5", "Fold every folder", self.shut_all))
        items.append(("\uf08d", "Keep the folders open", self.keep_open, self.kept["open"]))
        if self.stack.get_visible_child_name() == "code" and not self.alone():
            items.append(("\uf036", "Wrap long lines", self.wrap, self.code.get_wrap_mode() != Gtk.WrapMode.NONE))
        self.menu(self.more, [(g, x.partition("\t")[0] if isinstance(x, str) else x, *rest) for g, x, *rest in items])

    def empty(self, words, under="", *buttons):
        clear(self.note)
        self.note.append(uikit.empty("\uf15b", words, under, *buttons))
        self.stack.set_visible_child_name("note")

    # ---- the sizes ------------------------------------------------------------------------------------
    def sort(self):
        """What the file shown is, for its size: one of SIZES, or None."""
        if self.stack.get_visible_child_name() == "code":
            return "code"
        return {"md": "read", "doc": "read", "book": "read", "pdf": "page", "image": "image"}.get(fileviews.kind(self.shown or "")) \
            if self.stack.get_visible_child_name() == "view" else None

    def size_css(self):
        code, read = 13 * self.sizes["code"], self.sizes["read"]
        px = lambda n: f"{n * read:.1f}px"
        self.sized.load_from_string(
            f".code-pane textview.commit-diff, window.panel .code-pane textview.commit-diff {{ font-size: {code:.1f}px; }}"
            f".file-page .md, .file-page .md.md-cell {{ font-size: {px(14)}; }} .file-page .md.md-h1 {{ font-size: {px(23)}; }} .file-page .md.md-h2 {{ font-size: {px(19)}; }}"
            f".file-page .md.md-h3 {{ font-size: {px(16)}; }} .file-page .md-code .mono {{ font-size: {px(12.5)}; }}")

    def zoom(self, by):
        """The next size (1), the one before (-1), its usual (0)."""
        what = self.sort()
        if not what:
            return
        at = max(0, min(len(ZOOMS) - 1, ZOOMS.index(self.sizes[what]) + by)) if by else ZOOMS.index(1)
        if ZOOMS[at] == self.sizes[what]:
            return
        self.sizes[what] = ZOOMS[at]
        self.keep_sizes(self.sizes)
        self.paint_size()
        if what in ("code", "read"):
            self.size_css()
        if what == "code":   # (what a wrapped line hangs by is in px of the letters)
            GLib.timeout_add(60, self.resized)
        elif self.viewer:
            self.viewer.zoomed(self.sizes[what])

    def resized(self):
        buf = self.code.get_buffer()
        table, tags = buf.get_tag_table(), []
        wide = self.code.create_pango_layout("0" * 100).get_pixel_size()[0] / 100
        table.foreach(tags.append)
        for t in tags:
            if t.props.name and t.props.name.startswith("in") and t.props.name[2:].isdigit():
                t.props.indent = -round(int(t.props.name[2:]) * wide)
        self.code.numbers.queue_resize()
        return False

    def paint_size(self):
        what = self.sort()
        self.sizing.set_visible(bool(what))
        if what:
            self.size_btn.set_label(f"{self.sizes[what] * 100:.0f}%")

    def build_seek(self, over):
        """Ctrl+F: find in the file, at the code's top right; Enter the next, Shift+Enter the one before."""
        self.seeking = GtkSource.SearchSettings(case_sensitive=False, wrap_around=True)
        self.seek_box = Gtk.SearchEntry(placeholder_text="Find in this file", width_chars=5, max_width_chars=20)
        self.seek_said = label("", "code-where")
        self.seek_said.set_width_chars(6)
        self.seek_steps = box(False, 0, button("", lambda: self.seek(-1), "flat", tooltip="The one before (Shift+Enter)", icon="\uf062"),
                              button("", lambda: self.seek(1), "flat", tooltip="The next (Enter)", icon="\uf063"))
        self.seek_bar = box(False, 6, self.seek_box, self.seek_said, self.seek_steps,
                            button("", self.seek_shut, "flat", tooltip="Close (Esc)", icon="\uf00d"), classes=("code-seek",))
        self.seek_bar.set_halign(Gtk.Align.END)
        self.seek_bar.set_valign(Gtk.Align.START)
        self.seek_bar.set_visible(False)
        over.add_overlay(self.seek_bar)
        self.seek_box.connect("search-changed", lambda e: self.seek_bar.get_visible() and self.seek_new(e.get_text()))
        self.seek_box.connect("activate", lambda *_: self.seek(1))
        self.seek_box.connect("previous-match", lambda *_: self.seek(-1))
        self.seek_box.connect("stop-search", lambda *_: self.seek_shut())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, k, _n, st: k in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and bool(st & Gdk.ModifierType.SHIFT_MASK) and (self.seek(-1) or True))
        self.seek_box.add_controller(keys)
        self.seek_in(self.code.get_buffer())

    def seek_in(self, buf):
        """The text looked in: each file being written in has its own."""
        self.seeker = seeker = GtkSource.SearchContext.new(buf, self.seeking)
        seeker.connect("notify::occurrences-count", lambda *_: seeker is self.seeker and self.seek_count())
        if not getattr(buf, "told", False):
            buf.told = True
            buf.connect("notify::cursor-position", lambda b, _p: b is self.code.get_buffer() and self.tell_place())

    def tell_place(self):
        """Ln 12, Col 5, as VS Code says it; with a selection, how much."""
        if not self.doc:
            return self.place.set_text("")
        buf = self.doc.buf
        at, some = buf.get_iter_at_mark(buf.get_insert()), buf.get_selection_bounds()
        self.place.set_text(f"Ln {at.get_line() + 1}, Col {at.get_line_offset() + 1}" + (f" ({some[1].get_offset() - some[0].get_offset():,} selected)" if some else ""))

    def in_pdf(self):
        return self.viewer if isinstance(self.viewer, fileviews.Pdf) and self.stack.get_visible_child_name() == "view" else None

    def seek_new(self, text):
        if self.in_pdf():
            return self.in_pdf().find(text.strip(), self.seek_count)
        self.seeking.set_search_text(text or None)
        self.seek(0)

    def seek_open(self):
        if not self.in_pdf() and self.stack.get_visible_child_name() != "code":
            if not self.shown or not fileviews.is_text(self.shown):
                return
            self.pick_mode("file")   # (words are looked for in its text)
        self.seek_bar.set_visible(True)
        self.seek_box.grab_focus()
        self.seek_box.select_region(0, -1)
        if self.in_pdf():
            return self.seek_new(self.seek_box.get_text())
        self.seeking.set_search_text(self.seek_box.get_text() or None)   # what was looked for last time
        self.seek_count()

    def seek_shut(self):
        self.seek_bar.set_visible(False)
        self.seeking.set_search_text(None)
        if self.in_pdf():
            self.in_pdf().find("", lambda: None)
        self.code.grab_focus() if self.doc else self.stack.get_visible_child().child_focus(Gtk.DirectionType.TAB_FORWARD)

    def seek(self, by):
        if self.in_pdf():
            self.in_pdf().step(by)
            return self.seek_count()
        buf = self.code.get_buffer()
        ends = buf.get_selection_bounds() or (buf.get_iter_at_mark(buf.get_insert()),) * 2
        found = self.seeker.backward(ends[0]) if by < 0 else self.seeker.forward(ends[1] if by else ends[0])
        if found[0]:
            buf.select_range(found[1], found[2])
            self.code.scroll_to_iter(found[1], 0, True, 0, .3)
        self.seek_count()

    def seek_count(self):
        if self.in_pdf():
            n, at, words = len(self.in_pdf().hits), self.in_pdf().nth + 1, self.seek_box.get_text().strip()
        else:
            n, bounds, words = self.seeker.get_occurrences_count(), self.code.get_buffer().get_selection_bounds(), self.seeking.get_search_text()
            at = self.seeker.get_occurrence_position(*bounds) if bounds and n > 0 else 0
        self.seek_said.set_text("" if not words else "None" if n == 0 else f"{at} of {n:,}" if at > 0 else f"{n:,}" if n > 0 else "")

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
            end, unsaved = Gtk.Overlay(child=shut), self.is_dirty(path)
            if unsaved:   # (a dot in the cross's place until it's pointed at, as VS Code's: the tab stays as wide)
                end.add_overlay(Gtk.Label(label="\u25cf", css_classes=["code-tab-dot"], can_target=False))
            tab = box(False, 6, *parts, end, classes=("code-tab", *(["on"] if path == self.shown else []), *(["unsaved"] if unsaved else [])))
            tab.set_tooltip_text(path + "\nNot saved yet (Ctrl+S)" * self.is_dirty(path))
            press = Gtk.GestureClick(button=0)
            press.connect("released", lambda g, n, x, y, p=path: self.shut_tab(p) if g.get_current_button() == 2 else
                          self.tab_menu(p, g.get_widget(), (x, y)) if g.get_current_button() == 3 else self.tab_to(p, n > 1))
            tab.add_controller(press)
            self.tab_row.append(tab)
            if path == self.shown:
                self.on_tab = tab
                GLib.idle_add(self.tab_seen, tab)

    def tab_to(self, path, keep=False):
        self.show(path, keep=keep)
        self.fill()   # the folders go to it too

    def tab_menu(self, path, tab, at):
        full, i = os.path.join(self.root, path), self.tabs.index(path)
        items = [("\uf0c7", ("Save", None, "Ctrl+S"), lambda: self.save(path)), ("", None, None)] if self.is_dirty(path) else []
        items += [("\uf00d", ("Close", None, "Ctrl+W"), lambda: self.shut_tab(path))]
        if len(self.tabs) > 1:
            items += [("\uf00d", "Close the others", lambda: self.shut_tabs([t for t in self.tabs if t != path])),
                      *([("\uf00d", "Close those to the right", lambda: self.shut_tabs(self.tabs[i + 1:]))] if self.tabs[i + 1:] else []),
                      ("\uf00d", "Close all", lambda: self.shut_tabs(list(self.tabs)))]
        items += [("", None, None), ("\uf0c5", "Copy its path", lambda: self.copy_words(full)), ("\uf0c5", "Copy its relative path", lambda: self.copy_words(path))]
        if os.path.lexists(full):
            items += [("", None, None), ("\uf044", "Rename\u2026", lambda: (self.tab_to(path, True), self.rename(path))),
                      ("\uf1f8", ("Delete", "To the Trash"), lambda: self.delete(path))]
        self.menu_at(tab, items, at)

    def shut_tabs(self, paths):
        """One after the other: each that isn't saved asks."""
        if paths:
            self.shut_tab(paths[0], lambda: self.shut_tabs(paths[1:]))

    def tab_seen(self, tab):
        ok, r = tab.compute_bounds(self.tab_row) if tab.get_parent() is self.tab_row else (False, None)
        if ok:
            self.tab_room.get_hadjustment().clamp_page(r.get_x(), r.get_x() + r.get_width())
        return False

    def shut_tab(self, path, then=None):
        if path in self.tabs:
            self.may_shut(path, lambda: (self.shut_now(path), then and then()))

    def shut_now(self, path):
        if path not in self.tabs:
            return
        i = self.tabs.index(path)
        self.tabs.remove(path)
        if path == self.shown and self.tabs:
            self.show(self.tabs[min(i, len(self.tabs) - 1)])
            self.fill()
        elif path == self.shown:
            self.none_open()
            self.put_page_away()   # (nothing left to show there)
        else:
            self.paint_tabs()

    def none_open(self):
        self.shown = self.last = None
        self.use(None)
        self.clash.set_visible(False)
        self.end_view()
        self.paint_tabs()
        self.head.set_visible(False)
        self.status.set_visible(False)
        self.empty("Pick a file", "The folders are at the right")
        self.fill()

    def activated(self, node):
        if not node.opens:
            self.open_page()
            self.show(node.path, keep=True)
        elif GLib.get_monotonic_time() - self.pointed > 300_000:   # (Enter; a double click's are clicks: clicked)
            self.fold(node)

    def is_open(self, node):
        return node.path not in self.shut if node.head else node.path in self.open_dirs

    def shut_all(self):
        self.open_dirs.clear()
        self.keep_dirs()
        self.fill()

    def row_made(self, _f, item):
        caret, name, dot, st = icon("\uf054", "fold-caret", "code-caret", size=11), label("", "code-name", ellipsize=True), \
            label("\u25cf", "code-dot"), label("", "st", xalign=.5)
        where, said = label("", "code-where"), label("", "code-by", ellipsize=True)
        said.cuts = True
        words = Gtk.Box(layout_manager=NameFirst(), hexpand=True)
        for w in (name, where, said):
            words.append(w)
        guides, picture = box(False, 0), Gtk.Image(pixel_size=16, margin_end=6)
        row = box(False, 0, guides, caret, picture, words, dot, st)
        row.parts = guides, caret, picture, name, where, said, dot, st
        row.words = words
        item.set_child(row)

    def row_filled(self, _f, item):
        node, row = item.get_item(), item.get_child()
        row.node = node
        naming = bool(self.naming and self.naming["row"] == node.path)
        if naming and self.namer.get_parent() is not row:
            if old := self.namer.get_parent():
                old.remove(self.namer)
            row.insert_child_after(self.namer, row.parts[2])
        elif not naming and self.namer.get_parent() is row:
            row.remove(self.namer)
        row.words.set_visible(not naming)
        (row.add_css_class if self.is_cut(node.path) else row.remove_css_class)("cut")
        self.bound[node.path] = item
        guides, caret, picture, name, where, said, dot, st = row.parts
        clear(guides)
        for _ in range(node.deep):   # a line down from each folder it's in
            guides.append(Gtk.Box(css_classes=["code-guide"]))
        self.pictured(picture, node.path if not node.path.endswith(codeedit.NEW) else "new" + "/" * self.naming["folder"] if self.naming else "new")
        if node.head:
            picture.set_visible(False)
        caret.set_opacity(1 if node.opens else 0)
        (caret.add_css_class if node.opens and self.is_open(node) else caret.remove_css_class)("open")
        caret.set_visible(not node.flat or node.under)   # (under a prompt: its place, so the files stand in from it)
        letter, cls = diffview.kind(self.state[node.path]) if node.path in self.state else ("", "")
        name.set_css_classes(["code-where" if node.said else "code-by"] if node.head else ["code-name", *([cls] if cls else [])])
        name.set_text(node.name)
        folder = os.path.basename(os.path.dirname(node.path)) if node.flat else ""   # (its last part: the whole path is in the tooltip)
        for w, text in ((where, folder), (said, node.said)):
            w.set_text(text)
            w.set_visible(bool(text))
        dot.set_visible(node.folder and node.path in self.dirty and node.path not in self.open_dirs)
        st.set_text(letter)
        st.set_css_classes(["st", *([cls] if cls else [])])
        st.set_visible(bool(letter))
        row.set_tooltip_text(f"{self.was[node.path]} \u2192 {node.path}" if node.path in self.was else node.tip or (node.path if node.flat else None))

    def pictured(self, image, path):
        """VS Code's icon of a file or folder, or a plain glyph's place."""
        drawn = fileicons.gicon(path, path in self.open_dirs)
        image.set_visible(drawn is not None)
        if drawn:
            image.set_from_gicon(drawn)

    # ---- the folders ----------------------------------------------------------------------------------
    def load(self):
        """The files and what's changed, asked anew (at the start, when the window comes back, when the agent changed some, on F5)."""
        folder, against = self.folder, self.against
        def go():
            got = read_folder(folder, against)
            GLib.idle_add(self.loaded, folder, *got, empty_folders(got[0], got[1]))
            if got[2]:   # (in a process of its own: threads' logs are long)
                try:
                    said = subprocess.run(["nice", lib.BIN, "prompts", got[0], "--said"], capture_output=True, text=True, timeout=30).stdout
                    who = json.loads(said)
                except (OSError, ValueError, subprocess.TimeoutExpired):
                    who = {}
                GLib.idle_add(self.told_who, folder, who)
        threading.Thread(target=go, daemon=True).start()

    def told_who(self, folder, who):
        if folder == self.folder and who != self.who:
            self.who = who
            if self.only == "changed":
                self.fill()
        return False

    def grow(self):
        """The folders, made of the files' paths. What's gone from the disk isn't there, as in VS Code: Not committed yet has it."""
        self.tree, self.dirty = {}, set()
        for f in (*self.files, *self.folders):
            if f in self.state and diffview.kind(self.state[f])[0] == "D":
                continue
            at = self.tree
            for part in f.split("/")[:-1]:
                at = at.setdefault(part + "/", {})
            if not f.endswith("/"):
                at[f.rsplit("/", 1)[-1]] = None
        for f in self.state:
            while "/" in f:
                f = f.rsplit("/", 1)[0]
                self.dirty.add(f + "/")

    def loaded(self, folder, root, files, state, was, folders):
        if folder != self.folder:   # (another one since)
            return False
        same = (root, files, state, folders) == (self.root, self.files, self.state, self.folders)
        self.root, self.files, self.state, self.was, self.folders = root, files, state, was, folders
        self.revive()
        there = lambda f: f in state or os.path.isfile(os.path.join(root, f)) or self.is_dirty(f)
        self.tabs = [t for t in self.tabs if there(t)]
        if not same:
            self.grow()
            if not state and self.only == "changed":
                self.only = "all"
                self.told_kind()
        want, self.want = self.want, ""
        mode, self.want_mode = self.want_mode, None
        if self.shown and self.shown not in self.tabs:
            self.shown = None
            want = want or next(iter(self.tabs), "")
        fresh, self.fresh = self.fresh, False
        if want or fresh and not self.shown and not self.alone():
            want = os.path.relpath(os.path.join(root, want), root) if want else next(iter(self.tabs), "") or \
                next((f for f in files if f.lower() == "readme.md"), "") or next(iter(sorted(state)), "")
            if want and there(want):
                self.show(want, again=True, keep=True, mode=mode if want in state or mode == "file" else None)
            else:
                if want:
                    self.say(f"{want} isn't there any more", "bad", 6)
                self.none_open()
        elif self.shown:
            self.show(self.shown, again=True)
        else:   # (every tab closed, or its file went)
            self.none_open()
        if not same or want or not self.store.get_n_items():
            self.fill()
        return False

    def look_in(self, which):
        """The list: every file, what's changed, or what the words are found in."""
        if not self.side.get_visible():
            self.toggle_tree()
        if (which == "found") != (self.only == "found"):   # (words to look for in the files are no file's name)
            self.other_words, words = self.find.get_text(), self.other_words
            self.find.set_text(words)
        self.only = which
        self.told_kind()
        self.lists.set_visible_child_name("found" if which == "found" else "files")
        self.sought()
        if which == "found":
            self.find.grab_focus()

    def told_kind(self):
        """What the list has, said by the search box and the button beside it."""
        self.back.set_visible(self.only != "all")
        self.find.set_placeholder_text({"found": "Search in all files", "changed": "Find a file"}.get(self.only, "Find a file"))

    def sought(self):
        self.search_all() if self.only == "found" else self.fill()

    def first(self):
        """Enter in the search: the first there is."""
        if self.only == "found":
            row = next((r for r in agentchat.children_of(self.found) if r.go), None)
            return row and (self.found.select_row(row), row.emit("activate"))
        at = next((i for i in range(self.store.get_n_items()) if not self.store.get_item(i).head), None)
        if at is not None:
            self.open_page()
            self.pick.set_selected(at)
            self.list.grab_focus()

    # ---- words, in all the files -----------------------------------------------------------------------
    def search_all(self):
        """git grep, as it's typed (capitals count once there is one); a folder that isn't git's: grep."""
        words, self.looked = self.find.get_text().strip(), self.looked + 1
        nth, root = self.looked, self.root
        if self.searching:
            self.searching.kill()
            self.searching = None
        if len(words) < 2:
            clear(self.found)
            return self.found_said.set_text("Type what to look for" if not words else "One more letter")
        self.found_said.set_text("Searching\u2026")
        case = [] if words != words.lower() else ["-i"]
        argv = ["git", "-C", root, "grep", "-n", "-I", "-F", "-z", "--untracked", "--no-color", *case, "-e", words] \
            if os.path.exists(os.path.join(root, ".git")) else \
            ["grep", "-rnIFZ", *case, *(f"--exclude-dir={d}" for d in sorted(SKIP)), "-e", words, "."]

        def go():
            hits, more = [], False
            p = subprocess.Popen(argv, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            if nth == self.looked:
                self.searching = p
            for raw in p.stdout:
                bits = raw.decode(errors="replace").rstrip("\n").split("\0")
                path, n, text = (bits[0], *bits[1:3]) if len(bits) >= 3 else (bits[0], *bits[1].partition(":")[::2]) if len(bits) == 2 else ("", "", "")
                if n.isdigit():
                    hits.append((os.path.normpath(path), int(n), text[:2000]))
                if len(hits) >= FOUND or nth != self.looked:
                    more = True
                    p.kill()
                    break
            p.stdout.close()
            p.wait()
            GLib.idle_add(self.searched, nth, words, hits, more)
        threading.Thread(target=go, daemon=True).start()

    def searched(self, nth, words, hits, more):
        if nth != self.looked:
            return False
        clear(self.found)
        files = list(dict.fromkeys(h[0] for h in hits))
        self.found_said.set_text(f"{len(hits):,}{'+' * more} in {len(files):,} file{'s' * (len(files) != 1)}" if hits else "Nothing found")
        before, low = None, words.lower()
        for path, n, text in hits:
            if path != before:
                before, image = path, Gtk.Image(pixel_size=16)
                self.pictured(image, path)
                name = label(os.path.basename(path), "code-name")
                name.set_hexpand(False)
                where = label(os.path.dirname(path), "code-where", ellipsize=True)
                where.set_ellipsize(Pango.EllipsizeMode.START)
                self.found_row(box(False, 6, image, name, where), (path, n), path)
            line = " ".join(text.split())
            at = line.lower().find(low)
            line = "\u2026" + line[at - 12:] if at > 18 else line
            at = line.lower().find(low)
            esc = GLib.markup_escape_text
            said = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END, hexpand=True, single_line_mode=True, css_classes=["code-hit"])
            line = line[:200]
            said.set_markup(f"{esc(line[:at])}<span foreground='{recolor('#c0caf5')}' background='{recolor('#3b4261')}'>{esc(line[at:at + len(words)])}</span>"
                            f"{esc(line[at + len(words):])}" if at >= 0 else esc(line))
            self.found_row(box(False, 8, label(str(n), "code-hit-n", xalign=1), said), (path, n), f"{path}:{n}")
        return False

    def found_row(self, child, go, tip):
        row = Gtk.ListBoxRow(child=child, tooltip_text=tip)
        row.go = go
        self.found.append(row)

    def lines(self):
        """The lines to show: the open folders' (or what's typed finds, or the changed files)."""
        words, nodes = self.find.get_text().lower().split(), []
        if words or self.only == "changed":
            some = [f for f in (sorted(self.state) if self.only == "changed" else self.files) if all(w in f.lower() for w in words)]
            some.sort(key=lambda f: words and words[-1] not in f.rsplit("/", 1)[-1].lower())   # in its name before its folder
            if self.only == "changed" and self.who:   # under the prompt that changed each, the newest first
                by = {}
                for f in some[:500]:
                    by.setdefault(tuple(self.who.get(f, ())), []).append(f)
                one = len({k[0] for k in by if k}) < 2   # (all of one thread: its number says nothing)
                for who, its in sorted(by.items(), key=lambda x: -x[0][2] if x[0] else 0):
                    no, n, at, said = who or ("", 0, 0, "")
                    whole = prompts.of_file(who)
                    name = whole if not who else f"Prompt {n}" if one and no else f"{f'#{no}' if no else 'Closed'} \u00b7 {n}"
                    head = Node(f"\0{no} {n} {at}", 0, name=name, head=True, said=said,
                                tip="\n".join(filter(None, (f"{whole} \u00b7 {len(its)} file{'s' * (len(its) != 1)}", said))))
                    nodes.append(head)
                    if words or self.is_open(head):
                        nodes += [Node(f, 0, flat=True, under=True) for f in its]
            else:
                nodes = [Node(f, 0, flat=True) for f in some[:500]]
        else:
            def walk(at, path, deep):
                for name in sorted(at, key=lambda n: (at[n] is None, n.lower())):
                    sub = at[name]
                    nodes.append(Node(path + name, deep))
                    if sub is not None and path + name in self.open_dirs:
                        walk(sub, path + name, deep + 1)
            naming = self.naming and not self.naming["was"] and self.naming
            walk(self.tree, "", 0)
            if naming:   # the line the new one's name is typed in, first in its folder
                i, deep = next(((i + 1, n.deep + 1) for i, n in enumerate(nodes) if n.path == naming["base"]), (0, 0))
                nodes.insert(i, Node(naming["row"], deep, name=" "))
        return nodes

    def fill(self, to=""):
        """Every line made again, the open file selected, or the line picked since (to: that one)."""
        if self.naming and not to:   # (not under a name being typed: once it's done)
            return
        nodes, self.rest = self.lines(), None
        self.painting = True
        self.store.splice(0, self.store.get_n_items(), nodes)
        at = next((i for some in (to, self.marked, self.shown) if some for i, n in enumerate(nodes) if n.path == some), None)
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
        """A folder, or a prompt's files, opened or folded (to: only that way)."""
        if not node or not node.opens or to is not None and to == self.is_open(node) or node.head and self.find.get_text().strip():
            return   # (what a search finds is always shown)
        self.add_rest(all=True)
        if node.head:
            self.shut ^= {node.path}
        else:
            self.open_dirs ^= {node.path}
            self.keep_dirs()
        i = next((i for i in range(self.store.get_n_items()) if self.store.get_item(i).path == node.path), 0)

        def change():   # only the lines that come or go: with all of them made again the list lost its place, and took 0.1 s
            nodes, had = self.lines(), self.store.get_n_items()
            more = len(nodes) - had
            self.painting = True
            self.hold(i)
            new = nodes[i + 1:i + 1 + max(0, more)]
            fit = (self.list.get_height() or 1200) // 20 + 2   # (a view's worth at most, the rest once it has slid open: a long folder's lines took 0.1 s to make)
            self.store.splice(i + 1, max(0, -more), new[:fit])
            if new[fit:]:
                self.rest = i + 1 + fit, new[fit:]
                GLib.timeout_add(folds.FOLD_MS + 130, self.add_rest)
            self.pick.set_selected(i)
            self.painting = False
            if item := self.bound.get(node.path):   # its arrow, its picture, its dot
                caret = item.get_child().parts[1]
                caret.add_css_class("turning")   # (it turns only now: a line made again while scrolling has its arrow as it is)
                GLib.timeout_add(folds.FOLD_MS + 30, lambda: caret.remove_css_class("turning"))
                self.row_filled(None, item)
            self.list.scroll_to(i, Gtk.ListScrollFlags.FOCUS, None)
        self.list.fold(i, change, node.path)

    def hold(self, most):
        """What's at the top of the view stays there through the next change (most: the last line that itself stays). GTK keeps the
        line in the middle where it is, so a long folder's lines, as they came, pushed the folder you opened out of sight."""
        tall = next((r.get_height() for r in self.list if r.get_mapped() and r.get_height()), 0)
        if tall and self.store.get_n_items():
            top = -int(-self.list.get_vadjustment().get_value() // tall)   # (the first one whole in view)
            self.list.scroll_to(max(0, min(top, most, self.store.get_n_items() - 1)), Gtk.ListScrollFlags.NONE, None)

    def add_rest(self, all=False):
        """What's below the view of a long folder just opened, a few lines at a time."""
        if self.rest:
            (at, nodes), n = self.rest, len(self.rest[1]) if all else 12
            self.rest = (at + n, nodes[n:]) if nodes[n:] else None
            self.hold(at - 1)
            self.store.splice(at, 0, nodes[:n])
            if self.rest:
                GLib.timeout_add(16, self.add_rest)
        return False

    def clicked(self, x, y):
        w = self.list.pick(x, y, Gtk.PickFlags.DEFAULT)
        while w is not None and w is not self.list:   # (the line under the mouse, whatever is selected)
            row = w if hasattr(w, "parts") else w.get_first_child()
            if hasattr(row, "parts"):
                return row.node.opens and self.fold_soon(row.node)
            w = w.get_parent()

    def fold_soon(self, node):
        """Once the highlight is drawn on the folder: what slides is the picture from before, and the line highlighted until
        now slid down with its highlight on, which then went out."""
        frames = []
        def tick(*_):
            frames.append(1)
            if len(frames) < 2:
                return True
            self.fold(node)
            return False
        self.list.add_tick_callback(tick)

    def tree_key(self, _c, key, *_state):
        node = self.pick.get_selected_item()
        if self.naming:
            return False
        if self.file_key(key, _state[1] if len(_state) > 1 else 0):
            return True
        if key == Gdk.KEY_Right and node and node.opens:
            self.fold(node, True)
        elif key == Gdk.KEY_Left and node and node.opens and self.is_open(node):
            self.fold(node, False)
        elif key == Gdk.KEY_Left and node and (node.deep or node.under):   # to its folder, or its prompt
            i = next((i for i in range(self.pick.get_selected(), -1, -1) if (n := self.store.get_item(i)).deep < node.deep or node.under and n.head), None)
            if i is not None:
                self.pick.set_selected(i)
                self.list.scroll_to(i, Gtk.ListScrollFlags.FOCUS, None)
        else:
            return False
        return True

    def selected(self, *_):
        node = self.pick.get_selected_item()
        if node and not self.painting:
            self.marked = node.path if node.folder else ""
        if node and not node.folder and not node.head and not self.painting and not self.naming:
            if self.alone():   # (a click opens it; the arrows only go by)
                if GLib.get_monotonic_time() - self.pointed > 1_000_000:
                    return
                self.open_page()
            self.show(node.path)

    # ---- the file -------------------------------------------------------------------------------------
    def go(self, folder, file="", against="", mode=None):
        """That folder's files, as they were left; file: that one opened (mode: how it's shown)."""
        folder = os.path.abspath(folder)
        if file:
            self.open_page()
        if folder != self.folder or against != self.against:
            if self.folder:
                self.left[self.folder] = self.tabs, self.glance, self.shown, self.open_dirs
            if self.seek_bar.get_visible():
                self.seek_shut()
            self.folder, self.against = folder, against
            self.tabs, self.glance, shown, self.open_dirs = self.left.pop(folder, ([], None, None, set(self.kept["dirs"].get(folder, []))))
            self.shown, self.last, self.only = None, None, "all" if self.only == "changed" else self.only
            self.told_kind()
            self.root, self.files, self.state = folder, [], {}
            self.want, self.fresh = shown or "", True   # (fresh: its README opens when nothing was)
            self.find.set_text("")
        elif not file and self.files:
            return self.load()
        if file:
            self.want, self.want_mode = file, mode
        self.load()

    def open_near(self, path):
        """A file a page names (a link in a README)."""
        if os.path.isfile(path):
            self.show(os.path.relpath(path, self.root))
            self.fill()
        elif os.path.isdir(path):
            up = os.path.relpath(path, self.root)
            while up and up != ".":   # (and each folder it's in, or its line isn't there)
                self.open_dirs.add(up + "/")
                up = os.path.dirname(up)
            self.fill()
        else:
            self.say("It isn't there", "bad", 4)

    def end_view(self):
        if self.viewer:
            self.viewer.close()
            self.stack.remove(self.viewer)
            self.viewer = None

    def watched(self, full):
        """The file shown is followed: what the agent writes in it is seen as it's saved."""
        if self.watch:
            self.watch.cancel()
        self.watch = Gio.File.new_for_path(full).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)

        def changed(*_):
            if self.late:
                GLib.source_remove(self.late)
            self.late = GLib.timeout_add(250, again)

        def again():
            self.late = 0
            if self.get_mapped():
                self.load()
            return False
        self.watch.connect("changed", changed)

    def show(self, path, again=False, keep=False, mode=None, line=None):
        """mode: how it's shown, this time; line: the one to go to."""
        self.tab(path, keep)
        if path == self.shown and not again and not mode:
            return keep and self.paint_tabs()
        moved, self.shown = path != self.shown, path
        if moved and not again:
            self.marked = ""
        self.paint_tabs()
        if moved and self.seek_bar.get_visible():
            self.seek_shut()
        up = path
        while "/" in up:   # its folders open, to see where it is
            up = up.rsplit("/", 1)[0]
            self.open_dirs.add(up + "/")
        self.keep_dirs()
        full = os.path.join(self.root, path)
        if moved or not self.watch:
            self.watched(full)
        kind, changed = fileviews.kind(path), path in self.state
        gone = changed and diffview.kind(self.state[path])[0] == "D"
        doc = self.doc_of(path)
        mine = bool(doc and doc.dirty)
        lost = mine and not os.path.exists(full)   # what you wrote is all there is of it
        gone = gone and not mine
        ways = [("file", "Code")] if lost else [("view", "Preview")] * bool(kind and not gone) + [("file", "Code")] * bool(fileviews.is_text(path) and not gone) \
            + [("diff", "Changes")] * bool(changed and (fileviews.is_text(path) or gone))
        if mode and moved or mode and not again:
            self.mode = mode
        elif moved:
            self.mode = self.modes_picked.get(kind)
        if self.mode not in dict(ways):
            self.mode = ways[0][0]
        mode, self.at_line = self.mode, line
        folder, name = os.path.split(path)
        esc = GLib.markup_escape_text
        self.name.set_markup((f"<span foreground='{recolor('#737aa2')}' weight='normal'>{esc(folder.replace('/', ' / '))} / </span>" if folder else "") + esc(name))
        self.name.set_tooltip_text(path)
        self.pictured(self.picture, path)
        self.fit()
        self.head.set_visible(True)
        self.status.set_visible(True)
        if (key := (ways, mode)) != getattr(self, "ways", None) or not self.modes.get_first_child():
            self.ways = key
            clear(self.modes)
            if len(ways) > 1:
                self.modes.append(uikit.segments(ways, mode, self.pick_mode))
        for b in (self.up, self.down):
            b.set_visible(changed and mode != "view")
        root, state, was, against = self.root, self.state.get(path), self.was.get(path), self.against or "HEAD"
        live = doc.text() if mine and mode == "view" and kind == "md" else None   # the preview is of what you've written
        base = doc and doc.raw

        def read():
            text, why, diff, new, data, stamp, raw = "", "", "", False, None, None, None
            try:
                if not gone and not lost:
                    st = os.stat(full)
                    stamp = st.st_mtime_ns, st.st_size
                    if not os.path.isfile(full):
                        why = "Another repository" if os.path.isdir(full) else "Not a file"   # (a submodule; a dangling link)
                if live is not None:
                    data, stamp = fileviews.tidy(live), (stamp, hash(live))
                elif lost:
                    pass
                elif mode == "view" and not why:
                    if not (again and self.last and self.last[:3] == (path, mode, stamp)):   # (the same as it's drawn: not read again)
                        data = fileviews.read(kind, full)
                elif not why:
                    new = state == "??" or changed and git(root, "cat-file", "-e", f"{against}:{was or path}") is None
                    diff = "" if new or not changed else git(root, "diff", "-M", "--no-color", "--no-ext-diff", "-U0" if mode == "file" else diffview.context(full),
                                                             against, "--", *([was] if was else []), path) or ""
                    if not gone and os.path.getsize(full) > BIG:
                        why = f"Too big to show ({fileviews.human(os.path.getsize(full))})"
                    elif not gone:
                        with open(full, "rb") as f:
                            raw = f.read()
                        why, text = ("It can't be shown here", "") if b"\0" in raw[:8000] else ("", raw.decode(errors="replace"))
            except OSError as e:
                why = f"Can't read it: {e.strerror}"
            except ValueError as e:
                why = str(e)
            GLib.idle_add(self.showed, (root, path, mode), stamp, new, diff, text, why, data, again, raw, base, priority=GLib.PRIORITY_DEFAULT)   # (before a long file's layout is done)
        threading.Thread(target=read, daemon=True).start()

    def showed(self, asked, stamp, new, diff, text, why, data, again, raw, base):
        root, path, mode = asked
        if asked != (self.root, self.shown, self.mode):
            return False
        doc = self.doc_of(path)
        if doc and doc.raw != base:   # (saved since it was read: what was read is the text from before)
            return self.show(path, again=True, line=self.at_line) and False
        what = path, mode, stamp, diff, text, why
        if again and what == self.last and self.at_line is None:   # nothing moved in it: the place in it stays
            return False
        old = self.viewer.scroller.get_vadjustment().get_value() if self.viewer and self.viewer.scroller and self.last and self.last[:2] == (path, mode) else 0
        was_code = self.code.get_vadjustment().get_value() if self.last and self.last[:2] == (path, mode) and self.stack.get_visible_child_name() == "code" else None
        self.last = what
        self.end_view()
        self.clash.set_visible(False)
        self.place.set_text("")
        clear(self.counts)
        full = os.path.join(root, path)
        if why:
            self.use(None)
            self.said.set_text("")
            self.empty(why, "", button("Open with its own app", self.open_out))
        elif mode == "view":
            self.use(None)
            kind = fileviews.kind(path)
            self.viewer = fileviews.make(kind, data, full, self.sizes[{"pdf": "page", "image": "image"}.get(kind, "read")], self.said.set_text, self.open_near)
            self.stack.add_named(self.viewer, "view")
            self.stack.set_visible_child_name("view")
            if old:   # (written to while you read it)
                GLib.timeout_add(80, lambda: self.viewer and self.viewer.scroller and self.viewer.scroller.get_vadjustment().set_value(old) and False)
        else:
            marks = [l[:1] for l in diff.splitlines() if not l.startswith(("+++ ", "--- "))]
            adds, dels = (len(text.splitlines()), 0) if new else (marks.count("+"), marks.count("-"))
            for sign, n, cls in (("+", adds, "adds"), ("\u2212", dels, "dels")):
                if n:
                    self.counts.append(label(f"{sign}{n:,}", cls))
            self.stack.set_visible_child_name("code")
            marks, self.locked = {} if new else diffview.changed_lines(diff), ""
            if mode == "diff" and not new:
                self.use(None)
                diffview.paint(self.code, diff, path=path)
            elif self.edit(path, raw, None if new or not os.path.exists(os.path.join(root, ".git")) else marks):
                was_code = None   # (its place in it is its own)
            else:   # (a new file: all of it is, so it's shown as it is)
                self.use(None)
                diffview.paint_file(self.code, text, path, marks, top=True)
            buf = self.code.get_buffer()
            language, n = buf.get_language(), len(text.splitlines()) if not self.doc else buf.get_line_count() - buf.get_end_iter().starts_line()
            self.said.set_text(" \u00b7 ".join([language.get_name() if language else "Text", *([f"{n:,} line{'s' * (n != 1)}"] if n else []),
                                                *(["CRLF"] if self.doc and self.doc.kind.crlf else []), *([f"Only to read: {self.locked}"] if self.locked else [])]))
            self.said.set_tooltip_text(self.said.get_text())
            self.tell_place()
            self.fit()
            if self.to_write == path and self.doc:
                self.code.grab_focus()
            self.to_write = ""
            if self.at_line and mode == "file":
                GLib.idle_add(self.to_line, self.at_line)
            elif was_code is not None:
                GLib.idle_add(lambda: self.code.get_vadjustment().set_value(was_code) and False)
        self.at_line = None
        self.paint_size()
        for b in (self.up, self.down):
            b.set_sensitive(bool(self.code.changes))
        return False

    def to_line(self, n):
        """The line found, a third down, the words in it marked."""
        buf = self.code.get_buffer()
        at = buf.get_iter_at_line(n - 1)[1]
        if self.only == "found":
            self.seeking.set_search_text(self.find.get_text().strip() or None)
        buf.place_cursor(at)
        self.code.scroll_to_iter(at, 0, True, 0, .3)
        return False

    def pick_mode(self, mode):
        if mode != self.mode:
            self.modes_picked[fileviews.kind(self.shown)] = mode
            GLib.idle_add(lambda: self.show(self.shown, mode=mode) and False)   # (not while the switch pressed is still in its click)

    def hop(self, by):
        diffview.hop(self.code, by)

    # ---- keys, buttons --------------------------------------------------------------------------------
    def key(self, keyval, state):
        """The keys while the column has the keyboard; False for the window's own."""
        ctrl, shift, alt = (bool(state & m) for m in (Gdk.ModifierType.CONTROL_MASK, Gdk.ModifierType.SHIFT_MASK, Gdk.ModifierType.ALT_MASK))
        if self.writing() and self.edit_key(keyval, state):
            return True
        if alt:
            return False
        low = Gdk.keyval_to_lower(keyval)
        if ctrl and low == Gdk.KEY_f and shift:
            self.look_in("found")
        elif ctrl and low == Gdk.KEY_p or keyval == Gdk.KEY_slash and not self.typing():
            self.look_in("all") if self.only != "all" or not self.side.get_visible() else None
            self.find.grab_focus()
        elif ctrl and low == Gdk.KEY_f:
            self.seek_open()
        elif ctrl and low == Gdk.KEY_s:
            self.save_all() if shift else self.save()
        elif keyval == Gdk.KEY_Escape and self.writing() and self.seek_bar.get_visible():
            self.seek_shut()
        elif ctrl and low == Gdk.KEY_w:
            self.shut_tab(self.shown)
        elif ctrl and keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
            self.zoom(1)
        elif ctrl and keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
            self.zoom(-1)
        elif ctrl and keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
            self.zoom(0)
        elif ctrl and keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab) and self.shown in self.tabs:
            self.show(self.tabs[(self.tabs.index(self.shown) + (1 if keyval == Gdk.KEY_Tab else -1)) % len(self.tabs)])
            self.fill()
        elif keyval == Gdk.KEY_F5:
            self.load()
        elif self.typing() or ctrl:
            return False
        elif keyval in (Gdk.KEY_n, Gdk.KEY_p):
            self.hop(1 if keyval == Gdk.KEY_n else -1)
        elif keyval == Gdk.KEY_w:
            self.wrap()
        elif keyval == Gdk.KEY_v:
            self.vscode()
        else:
            return False
        return True

    def wrap(self):
        on = self.code.get_wrap_mode() == Gtk.WrapMode.NONE
        self.code.set_wrap_mode(Gtk.WrapMode.WORD_CHAR if on else Gtk.WrapMode.NONE)
        self.code.get_ancestor(Gtk.ScrolledWindow).set_policy(Gtk.PolicyType.NEVER if on else Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

    def open_out(self):
        self.run("xdg-open", os.path.join(self.root, self.shown))

    def copy_path(self):
        if self.shown:
            Gdk.Display.get_default().get_clipboard().set(self.shown)
            self.say("Path copied")

    @staticmethod
    def run(*argv):
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def vscode(self):
        self.run("uwsm", "app", "--", "code", self.root, *([os.path.join(self.root, self.shown)] if self.shown else []))
