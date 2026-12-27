# agenttable.py — a plan's tables stay tables while you write in it (agentplan.py's PlanPane): each one lies in the text as a
# table of its own, its cells written in where they are, so writing in a plan looks as reading it does.
#
#   TableWriting   the plan's text box (agentchat.Writing): load(text, at) puts the tables in, source() is the Markdown again
#   EditTable      one table, drawn as agentchat.Table; a cell is a small Writing (its **marks** seen only where the caret is)
#
# The buffer holds each table as one object character; source() writes it back as it was, row for row, and makes again only
# the rows whose cells you changed, so a table left alone is the agent's to the letter (plans.gather counts what changed).
# Keys in a cell: Tab / Shift+Tab the next / last cell, Enter the cell under it, Up / Down at its first / last line the row
# over / under; past the table's edge the text around it. In the text, Backspace after a table or Delete before it goes into
# it, never takes it away whole.
import re

from gtkkit import Gdk, GLib, Gtk
import agentchat
from agentchat import FENCE, UNDER

OBJ = "\ufffc"   # what GTK's buffer has in a child's place
SPLIT = re.compile(r"(?<!\\)\|")


def spans(text):
    """[(start, end)] of each table in the text: its | rows | with a |---| line second, outside a block of code."""
    out, run, fenced, at = [], [], False, 0
    def close():
        if len(run) > 1 and UNDER.match(run[1][1]):
            out.append((run[0][0], run[-1][0] + len(run[-1][1])))
        run.clear()
    for line in text.split("\n"):
        if not fenced and line.lstrip().startswith("|"):
            run.append((at, line))
        else:
            close()
            fenced = fenced != bool(FENCE.match(line))
        at += len(line) + 1
    close()
    return out


def cells_of(row):
    """A row's cells, as agentchat.table reads them."""
    return [c.strip().replace("\\|", "|") for c in SPLIT.split(re.sub(r"^\||(?<!\\)\|$", "", row.strip()))]


class Cell(agentchat.Writing):
    """One cell to write in: as the reading view's cell looks, its marks unseen but where the caret is while it has it."""
    __gtype_name__ = "PlanCell"

    def __init__(self, table, text, head, xalign):
        super().__init__(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                         css_classes=["md", "md-cell", "plan-cell", *(["md-th"] if head else [])])
        for side in ("left", "right", "top", "bottom"):
            getattr(self, f"set_{side}_margin")(0)
        self.set_pixels_above_lines(0)
        self.set_pixels_below_lines(0)
        self.set_pixels_inside_wrap(0)
        self.set_justification(Gtk.Justification.CENTER if xalign == .5 else Gtk.Justification.RIGHT if xalign == 1 else Gtk.Justification.LEFT)
        self.table, self.was = table, text
        self.set_cursor_visible(False)   # (only the one with the keys shows its caret: TableWriting.focus_moved)
        self.get_buffer().set_text(text)
        self.get_buffer().connect("changed", lambda *_: table.changed())
        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", lambda _c, k, _code, state: table.key(self, k, state))
        self.add_controller(keys)

    def caret(self):
        return focused_caret(self)

    def text(self):
        buf = self.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), True)


def focused_caret(w):
    """(line, place) of the caret, or nowhere while the box hasn't the keys: its marks then all unseen."""
    return agentchat.Writing.caret(w) if w.has_focus() else (-1, -1)


class EditTable(agentchat.Table):
    """A table of Cells, laid out as the reading view's. rows: its Markdown lines (the second is its |---| line)."""
    __gtype_name__ = "PlanEditTable"

    def __init__(self, owner, rows):
        self.owner, self.rows = owner, rows
        sides = cells_of(rows[1])
        body = [cells_of(r) for r in [rows[0], *rows[2:]]]
        across = range(max(map(len, body)))
        long = max(across, key=lambda x: max(len(r[x]) for r in body if x < len(r)))
        made = []
        for y, row in enumerate(body):
            made.append([])
            for x in across:
                side = sides[x] if x < len(sides) else ""
                xalign = (.5 if side.startswith(":") else 1.0) if side.endswith(":") else 0.0
                made[-1].append(Cell(self, row[x] if x < len(row) else "", not y, xalign))
        self.widths = {}
        super().__init__(made, long)

    def needs(self, w):
        """As the reading view's cell needs: (its longest word's width, all of it on one line) in px with its padding, in the
        cell's own font (a text box asks for no width by itself)."""
        text = re.sub(r"\*\*|`", "", w.text())   # (its marks aren't seen)
        key = (text, w.get_pango_context().get_font_description().to_string())
        if key not in self.widths:
            ctx = w.get_style_context()
            pad = sum(getattr(ctx.get_padding(), side) + getattr(ctx.get_border(), side) for side in ("left", "right"))
            whole = w.create_pango_layout(text).get_pixel_size()[0]
            word = w.create_pango_layout(text.replace(" ", "\n")).get_pixel_size()[0]
            room = pad + 3   # (a text box keeps a little room for its caret: a label's width wrapped its last word)
            self.widths[key] = min(whole, self.WORD, word) + room, whole + room
        return self.widths[key]

    def changed(self):
        self.queue_resize()
        self.owner.edited()

    def source(self):
        """Its Markdown: each row as it was, unless a cell of it changed."""
        out = []
        for y, row in enumerate(self.cells):
            line = self.rows[0 if not y else y + 1]
            if any(c.text() != c.was for c in row):
                line = "| " + " | ".join(c.text().replace("\n", " ").replace("|", "\\|") for c in row) + " |"
            out.append(line)
            if not y:
                out.append(self.rows[1])
        return "\n".join(out)

    def at(self, letters):
        """The cell where so many letters of its Markdown come (as a click on the reading view counts them), and that place
        in it: (cell, letters in it)."""
        seen = 0
        for row in self.cells:
            for c in row:
                n = sum(ch.isalnum() for ch in c.text())
                if letters <= seen + n:
                    return c, letters - seen
                seen += n
        last = self.cells[-1][-1]
        return last, sum(ch.isalnum() for ch in last.text())

    def place(self, c, letters):
        """The caret in that cell, after so many letters of it."""
        buf, text = c.get_buffer(), c.text()
        seen = [j for j, ch in enumerate(text) if ch.isalnum()]
        at = seen[letters - 1] + 1 if 0 < letters <= len(seen) else len(text) if letters else 0
        buf.place_cursor(buf.get_iter_at_offset(at))
        c.grab_focus()

    def go(self, c, step):
        """The cell so many after this one (across, then down); past either end the text around the table."""
        flat = [x for row in self.cells for x in row]
        i = flat.index(c) + step
        if 0 <= i < len(flat):
            to = flat[i]
            buf = to.get_buffer()
            buf.place_cursor(buf.get_start_iter() if step > 0 else buf.get_end_iter())
            to.grab_focus()
        else:
            self.owner.beside(self, step > 0)

    def key(self, c, keyval, state):
        buf = c.get_buffer()
        at = buf.get_iter_at_mark(buf.get_insert())
        across = len(self.cells[0])
        if keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            self.go(c, -1 if keyval == Gdk.KEY_ISO_Left_Tab or state & Gdk.ModifierType.SHIFT_MASK else 1)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):   # (a cell is one line of Markdown)
            self.go(c, across)
            return True
        if keyval == Gdk.KEY_Up and not c.backward_display_line(at.copy()):
            self.go(c, -across)
            return True
        if keyval == Gdk.KEY_Down and not c.forward_display_line(at.copy()):
            self.go(c, across)
            return True
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_b, Gdk.KEY_i):
            c.style("**" if keyval == Gdk.KEY_b else "*")
            return True
        return False


class TableWriting(agentchat.Writing):
    """The plan's text box, its tables in it as EditTables. edited(): a cell changed (the buffer's own "changed" is the rest)."""
    __gtype_name__ = "PlanWriting"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.tables = []   # [(anchor, its EditTable)], in order
        self.edited = lambda: None
        for name, size in (("h1", 20), ("h2", 18), ("h3", 16)):   # headings as the reading view has them (.md-h1…): not bold
            self.looks[name].set_property("weight", 400)
            self.looks[name].set_property("scale", size / 14)
        self.watched = None
        self.connect("realize", lambda *_: self.watch())

    def watch(self):
        """Follow the window's focus: which box has the keys decides whose caret and marks show."""
        root = self.get_root()
        if root is not self.watched:
            self.watched = root
            root.connect("notify::focus-widget", lambda *_: self.focus_moved())

    def focus_moved(self):
        """Only the box with the keys shows its caret."""
        now = self.watched.get_focus() if self.watched else None
        self.set_cursor_visible(now is self)
        self.follow()
        for _a, t in self.tables:
            for row in t.cells:
                for c in row:
                    if c.get_cursor_visible() != (c is now):
                        c.set_cursor_visible(c is now)
                        c.follow()

    def caret(self):
        return focused_caret(self)

    def load(self, text, at):
        """The text to write in, the caret where `at` is in it (in a table: in its cell, which gets the keys)."""
        buf = self.get_buffer()
        for _a, t in self.tables:
            self.remove(t.get_parent())
        self.tables = []
        buf.begin_irreversible_action()   # (Ctrl+Z goes back to here, not to an empty page)
        buf.set_text("")
        done, into = 0, None
        for a, b in spans(text):
            buf.insert(buf.get_end_iter(), text[done:a])
            anchor = buf.create_child_anchor(buf.get_end_iter())
            t = EditTable(self, text[a:b].split("\n"))
            frame = agentchat.box(True, 0, t, classes=("chat-answer", "plan-text", "plan-table"))
            self.add_child_at_anchor(frame, anchor)
            self.tables.append((anchor, t))
            if a <= at < b:
                into = anchor, t, sum(ch.isalnum() for ch in text[a:at])
            done = b
        buf.insert(buf.get_end_iter(), text[done:])
        buf.end_irreversible_action()
        self.set_cursor_visible(not into)   # (before it's drawn: a cell has the keys)
        if into:
            anchor, t, letters = into
            buf.place_cursor(self.off_line(anchor, False))
            GLib.idle_add(lambda: t.place(*t.at(letters)) and False)   # (once it's laid out)
        else:
            buf.place_cursor(buf.get_iter_at_offset(self.to_buffer(at)))
        self.queue_allocate()
        return into is None

    def source(self):
        """The text as Markdown, each table written back in its place."""
        buf, out, i = self.get_buffer(), [], 0
        words = buf.get_slice(buf.get_start_iter(), buf.get_end_iter(), True)
        for ch in words:
            if ch == OBJ and i < len(self.tables):
                out.append(self.tables[i][1].source())
                i += 1
            else:
                out.append(ch)
        return "".join(out)

    def to_buffer(self, at):
        """A place in the Markdown as a place in the buffer (each table there is one character)."""
        out = at
        for a, b in spans(self.source()):
            if b <= at:
                out -= b - a - 1
        return out

    def to_source(self, at):
        """A place in the buffer as one in the Markdown."""
        buf, out = self.get_buffer(), at
        for anchor, t in self.tables:
            if buf.get_iter_at_child_anchor(anchor).get_offset() < at:
                out += len(t.source()) - 1
        return out

    def caret_source(self):
        """Where the caret is, in the Markdown: in a cell, that table's place."""
        buf = self.get_buffer()
        root = self.get_root()
        now = root.get_focus() if root else None
        for anchor, t in self.tables:
            if now is not None and now.is_ancestor(t):
                return self.to_source(buf.get_iter_at_child_anchor(anchor).get_offset())
        return self.to_source(buf.get_iter_at_mark(buf.get_insert()).get_offset())

    def in_cell(self):
        root = self.get_root()
        now = root.get_focus() if root else None
        return isinstance(now, Cell)

    def off_line(self, anchor, after):
        """The line after that table's (its start), or the one before (its end): a caret on the table's own line is as
        tall as the table, and GTK keeps it drawn there even once hidden."""
        it = self.get_buffer().get_iter_at_child_anchor(anchor)
        if after:
            if not it.forward_line():
                it.forward_to_end()
        elif it.starts_line() and it.get_offset():
            it.backward_char()
        return it

    def beside(self, table, after):
        """The caret in the text on the line after (or before) that table."""
        anchor = next(a for a, t in self.tables if t is table)
        self.get_buffer().place_cursor(self.off_line(anchor, after))
        self.grab_focus()

    def into(self, forward):
        """Backspace right after a table (or at the start of the line after it) / Delete right before one (or at the end of
        the line before): into its last / first cell, so the line between can't be joined onto it. False: no table there."""
        buf = self.get_buffer()
        if buf.get_has_selection():
            return False
        it = buf.get_iter_at_mark(buf.get_insert())
        def table_at(near):
            return next((t for a, t in self.tables if a == near.get_child_anchor()), None)
        near = it.copy()
        if forward:
            t = table_at(near)
            if not t and near.get_char() == "\n" and near.forward_char():
                t = table_at(near)
        else:
            t = near.backward_char() and table_at(near)
            if not t and near.get_char() == "\n" and near.backward_char():
                t = table_at(near)
        if not t:
            return False
        c = t.cells[0][0] if forward else t.cells[-1][-1]
        b = c.get_buffer()
        b.place_cursor(b.get_start_iter() if forward else b.get_end_iter())
        c.grab_focus()
        return True

    def do_size_allocate(self, width, height, baseline):
        """Each table as wide as the text's lines."""
        room = max(1, width - self.get_left_margin() - self.get_right_margin())
        for _a, t in self.tables:
            frame = t.get_parent()
            if frame.get_size_request()[0] != room:
                frame.set_size_request(room, -1)
        agentchat.Writing.do_size_allocate(self, width, height, baseline)
