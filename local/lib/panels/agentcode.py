# agentcode.py — the code an agent writes, in the chat (agentsgui.py): under a run of its steps, the files those changed, each
# with its changes. The same for every agent: what was changed is a step's edits (agentmux/edits.py), a file changed by
# several steps of the run is there once.
#
#   Changes()           the files of a run of steps (agentchat.Steps has one); take([edits]) as the steps finish
#   Code(rows, path)    a piece of code: numbers, + and − at the left (drawn, so what you copy is the code alone), a tint
#                       behind what changed and a stronger one behind the words that did, syntax colours
import os, re

from gi.repository import Graphene

import agentchat
import diffview
import edits
import fileicons
from gtkkit import GLib, Gtk, Pango, box, button, icon, label, recolor

FEW, SPARE = 14, 4      # rows of a file shown at first (a few more than that: all of them), then "Show 40 more lines"
MANY = 1200             # and at most
OPEN = 3                # files of a run whose code shows by itself; the others are a line each
FILES = 8               # files listed before "Show 12 more files"
STATE = {"new": "New", "gone": "Deleted", "moved": "Moved"}
# made by a program or not to be read by whoever looks on: there, but shut
DULL = re.compile(r"(^|/)(\.env[^/]*|[^/]*(\.lock|-lock\.(json|yaml)|\.min\.\w+|\.map|\.svg|\.snap|\.pem|\.key)|go\.sum|bun\.lockb)$|/(node_modules|dist|build|\.next|__pycache__)/")


def seen(text):
    """A line as it can be shown: what isn't seen in it as its code (as in a permission's question)."""
    return text if text.isascii() and text.isprintable() else agentchat.reveal(text)


class Code(Gtk.Box):
    __gtype_name__ = "ChatCode"

    def __init__(self, rows, path=""):
        super().__init__(css_classes=["chat-code"])
        self.rows = rows
        said = [seen(t) for _n, _s, t in rows]
        self.label = label("\n".join(said), "mono", wrap=True)
        self.label.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.label.set_natural_wrap_mode(Gtk.NaturalWrapMode.NONE)
        agentchat.selectable(self.label)
        self.label.set_focusable(False)
        self.label.set_hexpand(True)
        self.label.set_margin_end(12)
        self.digits = max((len(str(n)) for n, _s, _t in rows if n), default=0)
        self.signs = any(s in "+-" for _n, s, _t in rows)
        self.label.set_attributes(self.attributes(said, path))
        self.append(self.label)
        self.wide = 0
        self.label.connect("map", lambda *_: self.gutter())
        self.gutter()

    def gutter(self):
        """Room for the numbers, in the font it has."""
        one = self.label.create_pango_layout("0" * 20).get_pixel_size()[0] / 20
        if one != self.wide:
            self.wide = one
            self.label.set_margin_start(round(12 + one * (self.digits + (1 if self.digits else 0) + (2 if self.signs else 0))))
            stops = Pango.TabArray.new(40, True)
            for n in range(40):
                stops.set_tab(n, Pango.TabAlign.LEFT, round((n + 1) * 4 * one))
            self.label.set_tabs(stops)

    def attributes(self, said, path):
        out, starts, at = Pango.AttrList(), [], 0
        self.starts = starts   # the byte each row starts at
        for l in said:
            starts.append(at)
            at += len(l.encode()) + 1

        def put(a, start, end):
            a.start_index, a.end_index = start, end
            out.insert(a)
        put(Pango.attr_insert_hyphens_new(False), 0, at)
        for a, b, colour in diffview.colours("\n".join(said), path):
            r, g, b_ = (int(colour[i:i + 2], 16) * 257 for i in (1, 3, 5))
            put(Pango.attr_foreground_new(r, g, b_), a, b)
        lines = [("@" if s == "@" else s) + t for (_n, s, _t), t in zip(self.rows, said)]
        for n, marks in diffview.changed_words(lines).items():
            colour = recolor(diffview.GREEN if lines[n][0] == "+" else diffview.RED)
            for a, b in marks:
                a, b = (starts[n] + len(said[n][:x].encode()) for x in (a, b))
                put(Pango.attr_background_new(*(int(colour[i:i + 2], 16) * 257 for i in (1, 3, 5))), a, b)
                put(Pango.attr_background_alpha_new(0x4000), a, b)
        return out

    def do_snapshot(self, snap):
        layout = self.label.get_layout()
        ok, at = self.label.compute_point(self, Graphene.Point())
        if ok:
            top, width, it, n = at.y + self.label.get_layout_offsets()[1], self.get_width(), layout.get_iter(), -1
            run, firsts = None, []   # run: [sign, from, to] of the lines that lie together
            def tint(run):
                colour = {"+": (diffview.GREEN, .11), "-": (diffview.RED, .11), "@": ("#292e42", .45)}.get(run and run[0])
                if colour:
                    snap.append_color(diffview.tint(*colour), Graphene.Rect().init(0, run[1], width, run[2] - run[1]))
            while True:
                y0, y1 = (top + y / Pango.SCALE for y in it.get_line_yrange())
                if n + 1 < len(self.starts) and it.get_index() >= self.starts[n + 1]:   # (else a long one goes on; the line's own
                    n += 1                                                              # is_paragraph_start says yes to those too)
                    firsts.append((n, y0, y1))
                sign = self.rows[n][1]
                if run and run[0] == sign:
                    run[2] = y1
                else:
                    tint(run)
                    run = [sign, y0, y1]
                if not it.next_line():
                    break
            tint(run)
            for n, y0, y1 in firsts:
                num, sign, _t = self.rows[n]
                if sign == "@":
                    self.write(snap, "\u22ef", "#737aa2", 12, y0, y1)
                    continue
                shade = {"+": diffview.GREEN, "-": diffview.RED}.get(sign, "#737aa2")
                if num:
                    self.write(snap, f"{num:>{self.digits}}", shade, 12, y0, y1, .75)
                if sign in "+-":
                    self.write(snap, "\u2212" if sign == "-" else "+", shade, 12 + self.wide * (self.digits + (1 if self.digits else 0)), y0, y1)
        Gtk.Box.do_snapshot(self, snap)

    def write(self, snap, text, colour, x, y0, y1, alpha=1):
        layout = self.label.create_pango_layout(text)
        snap.save()
        snap.translate(Graphene.Point().init(x, y0 + (y1 - y0 - layout.get_pixel_size()[1]) / 2))
        snap.append_layout(layout, diffview.tint(colour, alpha))
        snap.restore()


def head_words(f):
    """(its name, the folder it's in as it's read, all of it)"""
    path = agentchat.reveal(f["path"])
    home = GLib.get_home_dir()
    short = "~" + path[len(home):] if path.startswith(home + "/") else path
    folder, name = os.path.split(short)
    return name or short or "A file", folder, short


def numbers(f):
    return [label(f"{sign}{n:,}".replace(",", "\u2009"), f"am-{key}") for sign, key, n in
            (("+", "adds", f["adds"]), ("\u2212", "dels", f["dels"])) if n]


class File(Gtk.Box):
    """One file: its name (a click folds it), how much changed, and the code."""
    def __init__(self, f, shown):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-file"])
        self.f, self.all = None, False   # all: every row it has, asked for
        self.shown = shown
        self.mark, self.name = box(False, 0, classes=("chat-file-icon",)), label("", "chat-file-name", ellipsize=True)
        self.where, self.state = label("", "chat-file-where", ellipsize=True), label("", "chat-file-state")
        self.where.set_ellipsize(Pango.EllipsizeMode.START)
        self.name.set_hexpand(False)
        self.where.set_hexpand(True)
        self.count = box(False, 7, classes=("chat-file-count",))
        self.copy = button("", self.copied, "flat", "chat-file-do", tooltip="Copy the new code", icon="\uf0c5")
        self.go = button("", lambda: agentchat.open_file(self.f["path"]), "flat", "chat-file-do", tooltip="Open the file", icon="\uf08e")
        self.caret = icon("\uf054", "chat-caret", size=11)
        words = box(False, 8, self.mark, self.name, self.where, self.state)
        words.set_hexpand(True)
        self.head = box(False, 8, words, self.copy, self.go, self.count, self.caret, classes=("chat-file-head",))
        self.inside = box(True, 0, classes=("chat-file-body",))
        self.slide = agentchat.Slide(self.inside)
        self.append(self.head)
        self.append(self.slide)
        click = Gtk.GestureClick()
        toggle = lambda *_: self.fold()
        click.connect("released", toggle)
        words.add_controller(click)
        again = Gtk.GestureClick()
        again.connect("released", toggle)
        self.caret.add_controller(again)
        for w in (self.name, self.where):
            agentchat.readable(w, toggle)
        self.put(f)

    def put(self, f):
        if f == self.f:
            return
        new, self.f = self.f is None or os.path.basename(self.f["path"]) != os.path.basename(f["path"]), f
        name, folder, _short = head_words(f)
        self.name.set_text(name)
        self.where.set_text(folder)
        said = STATE.get(f["state"], "")
        was = f.get("was")
        if was:   # in the same folder it has another name, else another place
            old = agentchat.reveal(was)
            said = f"was {os.path.basename(old)}" if os.path.basename(old) != name else "Moved"
            self.state.set_tooltip_text(f"Was {old}")
        self.state.set_text(said)
        self.state.set_visible(bool(said))
        for s in STATE:
            (self.state.add_css_class if s == f["state"] else self.state.remove_css_class)(s)
        if new:
            agentchat.clear(self.mark)
            g = fileicons.gicon(f["path"])
            self.mark.append(Gtk.Image(gicon=g, pixel_size=16) if g else icon("\uf15c", size=14))
        agentchat.clear(self.count)
        for w in numbers(f):
            self.count.append(w)
        self.go.set_visible(f["state"] != "gone" and bool(f["path"]))
        self.copy.set_visible(any(s == "+" for _n, s, _t in f["rows"]))
        self.caret.set_visible(bool(f["rows"]))
        if not f["rows"]:
            self.shown = False
        if self.shown or self.inside.get_first_child():
            self.paint()
        self.slide.open(self.shown)
        self.look()

    def look(self):
        agentchat.turn(self.caret, self.shown)
        (self.add_css_class if self.shown else self.remove_css_class)("open")
        self.head.set_cursor_from_name("pointer" if self.f["rows"] else None)

    def fold(self, on=None):
        if not self.f["rows"]:
            return
        self.shown = not self.shown if on is None else on
        if self.shown and not self.inside.get_first_child():
            self.paint()
        self.slide.open(self.shown)
        self.look()

    def paint(self):
        """The first rows, or all."""
        agentchat.clear(self.inside)
        rows = self.f["rows"]
        most = MANY if self.all or len(rows) <= FEW + SPARE else FEW
        while most < len(rows) and rows[most - 1][1] == "@":
            most -= 1
        self.inside.append(Code(rows[:most], self.f["path"]))
        left, never = len(rows) - most, self.f.get("cut", 0)
        if left > 0 and not self.all:
            self.inside.append(button(f"Show {left:,} more line{'s' * (left != 1)}", self.more, "flat", "chat-file-more"))
        elif left > 0 or never:
            n = max(0, left) + never
            self.inside.append(label(f"{n:,} more line{'s' * (n != 1)}, not shown here", "chat-file-rest"))
        elif len(rows) > FEW + SPARE:
            self.inside.append(button("Show less", self.less, "flat", "chat-file-more"))

    def more(self):
        self.all = True
        self.paint()

    def less(self):
        self.all = False
        self.paint()

    def copied(self):
        """The new code: what was taken out isn't in it, a gap between two places is an empty line."""
        text = "\n".join(t for _n, s, t in self.f["rows"] if s != "-")
        self.copy.get_clipboard().set(text + "\n")
        self.copy.set_tooltip_text("Copied")


class Changes(Gtk.Box):
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-changes"], visible=False)
        self.files, self.every, self.given = {}, False, None   # path -> its File; every: all the files, asked for
        self.rest = box(True, 0)
        self.append(self.rest)

    def take(self, many):
        files, more, lost = edits.merged(many)
        self.given = files, more, lost
        paths = {f["path"] for f in files}
        for path in [p for p in self.files if p not in paths]:   # (renamed since)
            self.remove(self.files.pop(path))
        listed = files if self.every or len(files) <= FILES + 1 else files[:FILES]
        for f in listed:
            if f["path"] in self.files:
                self.files[f["path"]].put(f)
                continue
            code = f["rows"] and f["state"] != "gone" and not f["bulk"] and not DULL.search(f["path"])
            w = self.files[f["path"]] = File(f, bool(code) and sum(w.shown for w in self.files.values()) < OPEN)
            self.insert_child_after(w, self.rest.get_prev_sibling())
        agentchat.clear(self.rest)
        left, n = len(files) - len(listed), len(more) + lost
        if left:
            self.rest.append(button(f"Show {left:,} more file{'s' * (left != 1)}", self.all_files, "flat", "chat-file-more"))
        if n:
            w = label(f"{n:,} {'more' if files else 'changed'} file{'s' * (n != 1)}, without the changes", "chat-file-rest")
            names = [head_words({"path": p})[2] for p in more[:20]]
            w.set_tooltip_text("\n".join(names) + (f"\nand {n - 20:,} more" if n > 20 else ""))
            self.rest.append(w)
        self.rest.set_visible(bool(left or n))
        self.set_visible(bool(files or n))

    def all_files(self):
        self.every = True
        self.show_again()

    def show_again(self):
        """The rest of the list, from what it was last given."""
        files, more, lost = self.given
        self.take([{"files": files, "more": more, "lost": lost}])


def changes(done):
    """The files of one step, open: what the step itself shows."""
    w = Changes()
    w.take([done])
    return w
