# diffview.py — code and git diffs drawn readably, shared by Commit (commitgui.py), agentmux's diff panel (agentdiffgui.py)
# and the app's files column (codepane.py): GtkSourceView in the theme's colours. The line numbers and the + / − are in a column of
# their own, so a selection copies the code alone; the code keeps its syntax colours on a tint, and in a changed line the
# words that changed are marked. A long line wraps under its own indentation (a very long one is cut).
#
#   view = make()                         the widget
#   framed(view)                          it, in what it's put in: scrolling, a mark per change beside the scrollbar
#   paint(view, diff, empty, path)        a git diff (made with ALL: what's unchanged folds, a click opens it)
#   paint_file(view, text, path, marks)   a whole file; marks (changed_lines(diff -U0)): its changed lines, barred at the left
#   editing(path)                         a buffer to write in, for view.set_buffer (codeedit.py); dress(view, signs) marks its lines
#   hop(view, ±1)                         to the next / previous change
#   colours(text, path)                   a text's syntax colours alone, for one drawn as a label (agentcode.py)
#   kind(xy)                              the letter + colour class for a file's git status (porcelain XY)
import difflib, os, re

import gi
gi.require_version("GtkSource", "5")
from gi.repository import GObject, GtkSource

from gtkkit import Gdk, GLib, Graphene, Gtk, recolor

DIFF_MAX = 4000         # lines of a diff shown at most
FILE_MAX = 40000        # and of a file
ALL = "-U1000000"       # git diff's: the whole file around the changes (paint folds it)
AROUND, FOLD = 3, "\u22ef"
LEAD = 2                # px over and under a line: an editor's, not a terminal's
LINE_MAX = 1000         # characters of a line shown at most: wrapping a bundle's one-line source map (MBs) froze it
CSS = """
textview.commit-diff, textview.commit-diff text, textview.commit-diff gutter { background: #16161e; color: #a9b1d6; }
textview.commit-diff { font-family: "JetBrainsMono Nerd Font"; font-size: 13px; padding: 4px 0; }
.diff-box { border: 1px solid alpha(#3b4261, .7); }
.st { min-width: 18px; font-weight: 700; }
.st-mod { color: #e0af68; }
.st-new { color: #9ece6a; }
.st-del { color: #f7768e; }
.st-ren { color: #7aa2f7; }
.adds { color: #9ece6a; font-size: 9pt; }
.dels { color: #f7768e; font-size: 9pt; }
"""
# the letter shown for a status, and its colour class
KINDS = {"M": ("M", "st-mod"), "A": ("A", "st-new"), "?": ("+", "st-new"), "D": ("D", "st-del"),
         "R": ("R", "st-ren"), "C": ("C", "st-ren"), "U": ("!", "st-del"), "T": ("T", "st-mod")}
GREEN, RED, AMBER = "#9ece6a", "#f7768e", "#e0af68"
# the syntax colours, by GtkSourceView's own names (the languages' styles fall back on these)
SYNTAX = {"def:comment": "#737aa2", "def:string": "#9ece6a", "def:special-char": "#73daca", "def:keyword": "#bb9af7",
          "def:statement": "#bb9af7", "def:preprocessor": "#ad8ee6", "def:function": "#7aa2f7", "def:builtin": "#7dcfff",
          "def:type": "#7dcfff", "def:number": "#73daca", "def:boolean": "#73daca", "def:constant": "#73daca",
          "def:special-constant": "#73daca", "def:identifier": "#c0caf5", "def:heading": "#7aa2f7", "def:list-marker": "#6b8fe0",
          "def:inline-code": "#73daca", "def:preformatted-section": "#73daca", "def:link-text": "#7aa2f7", "def:link-destination": "#737aa2",
          "def:strong-emphasis": "#c0caf5", "def:emphasis": "#c0caf5", "def:doc-comment-element": "#a9b1d6", "def:error": "#f7768e"}
BOLD = {"def:heading", "def:strong-emphasis"}


def kind(xy):
    """(letter, class) for a porcelain XY: a conflict wins, then what the work tree did, then the index."""
    if "U" in xy or xy in ("AA", "DD"):
        return KINDS["U"]
    for c in (xy[1], xy[0]):
        if c in KINDS:
            return KINDS[c]
    return xy.strip() or "?", "st-mod"


def tint(colour, alpha):
    rgba = Gdk.RGBA()
    rgba.parse(recolor(colour))
    rgba.alpha = alpha
    return rgba


MARKS = {"+": tint(GREEN, .8), "\u2212": tint(RED, .8), "\u258e": tint(AMBER, .8)}
_scheme = None


def scheme():
    """The theme's colours as a GtkSourceView scheme, which it only reads from a file (in the runtime directory)."""
    global _scheme
    if _scheme is None:
        folder = f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/dotfiles-code"
        name = "dotfiles-" + re.sub(r"\W", "", recolor("#16161e #c0caf5 #6b8fe0 #bb9af7"))
        styles = "".join(f'<style name="{k}" foreground="{recolor(v)}"{" bold=" + chr(34) + "true" + chr(34) if k in BOLD else ""}/>'
                         for k, v in SYNTAX.items())
        text = (f'<?xml version="1.0"?><style-scheme id="{name}" name="{name}" version="1.0">'
                f'<style name="text" foreground="{recolor("#c0caf5")}"/><style name="selection" background="{recolor("#3b4261")}"/>'
                f'<style name="current-line" background="{recolor("#1f2233")}"/><style name="bracket-match" background="{recolor("#3b4261")}"/>'
                f'<style name="search-match" background="{recolor("#3b4261")}" foreground="{recolor("#c0caf5")}"/>{styles}</style-scheme>')
        os.makedirs(folder, mode=0o700, exist_ok=True)
        with open(f"{folder}/{name}.xml.{os.getpid()}", "w") as f:
            f.write(text)
        os.replace(f.name, f"{folder}/{name}.xml")
        manager = GtkSource.StyleSchemeManager()
        manager.append_search_path(folder)
        _scheme = manager.get_scheme(name)
    return _scheme


_plain = {}   # buffers nobody sees, what reads a text's syntax: one per language (giving a buffer its language takes 18 ms)


def colours(text, path):
    """[(from, to, "#rrggbb")], in bytes, in the scheme's colours; [] for a file whose language isn't known."""
    language = GtkSource.LanguageManager.get_default().guess_language(os.path.basename(path), None) if path else None
    if not language or len(text) > 200_000:
        return []
    buf = _plain.get(language.get_id())
    if buf is None:
        buf = _plain[language.get_id()] = GtkSource.Buffer(language=language, highlight_matching_brackets=False, enable_undo=False)
        buf.set_style_scheme(scheme())
    buf.set_text(text)
    buf.ensure_highlight(buf.get_start_iter(), buf.get_end_iter())
    out, at, i, b = [], buf.get_start_iter(), 0, 0
    while not at.is_end():
        tags = [t for t in at.get_tags() if t.props.foreground_set]
        end = at.copy()
        if not end.forward_to_tag_toggle(None):
            end = buf.get_end_iter()
        j = end.get_offset()
        till = b + len(text[i:j].encode())
        if tags:   # (the last has the highest priority)
            c = tags[-1].props.foreground_rgba
            out.append((b, till, "#%02x%02x%02x" % tuple(round(x * 255) for x in (c.red, c.green, c.blue))))
        at, i, b = end, j, till
    buf.set_text("")
    return out


class Numbers(GtkSource.GutterRendererText):
    """The column at the left: each line's number, and what became of it (+, −, or a bar in a whole file)."""
    __gtype_name__ = "DotCodeNumbers"

    def __init__(self):
        super().__init__(xpad=0, xalign=0, ypad=LEAD, alignment_mode=GtkSource.GutterRendererAlignmentMode.FIRST)
        self.lines, self.wide, self.tints = [], 3, {}   # tints: {sign: colour}
        self.quiet, self.colours = recolor("#737aa2"), {"+": recolor(GREEN), "\u2212": recolor(RED), "\u258e": recolor(AMBER)}

    def fill(self, lines):
        """lines: [(number or None, sign)], one per line of the buffer."""
        self.lines = lines
        self.wide = max(3, len(str(max((n for n, _ in lines if n), default=0))))
        self.queue_resize()

    def do_snapshot_line(self, snap, lines, line):   # the line's tint runs on under its number, as in VS Code
        tint = self.tints.get(self.lines[line][1]) if line < len(self.lines) else None
        if tint:
            y, high = lines.get_line_yrange(line, GtkSource.GutterRendererAlignmentMode.CELL)
            snap.append_color(tint, Graphene.Rect().init(0, y, self.get_width(), high))
        GtkSource.GutterRendererText.do_snapshot_line(self, snap, lines, line)

    def do_measure(self, way, _for):   # (in the view's own font, which its CSS sets once it's shown)
        n = self.get_view().create_pango_layout("0" * (self.wide + 4)).get_pixel_size()[0] if way == Gtk.Orientation.HORIZONTAL and self.get_view() else 0
        return n, n, -1, -1

    def do_query_data(self, _lines, line):
        n, sign = self.lines[line] if line < len(self.lines) else (None, "")
        num = f"{n if n else '':>{self.wide}}"
        colour = self.colours.get(sign)
        self.set_markup(f" <span foreground='{colour or self.quiet}'>{num}</span> <span foreground='{colour}'>{sign}</span> " if colour else
                        f" <span foreground='{self.quiet}'>{num}</span>   ", -1)


def make():
    """The widget (long lines wrap: on a small screen its column is ~400 px), its tags made."""
    buf = GtkSource.Buffer(highlight_matching_brackets=False, enable_undo=False)
    buf.set_style_scheme(scheme())
    view = GtkSource.View(buffer=buf, editable=False, cursor_visible=False, monospace=True, hexpand=True, vexpand=True,
                          wrap_mode=Gtk.WrapMode.WORD_CHAR, tab_width=4, left_margin=0, right_margin=12,
                          pixels_above_lines=LEAD, pixels_below_lines=LEAD, pixels_inside_wrap=2 * LEAD)
    view.add_css_class("commit-diff")
    view.numbers = Numbers()
    view.get_gutter(Gtk.TextWindowType.LEFT).insert(view.numbers, 0)
    view.changes, view.at = [], -1   # the lines changes start at
    view.given, view.opened, view.folds, view.marks = None, set(), {}, None
    click = Gtk.GestureClick()
    click.connect("released", lambda _g, n, x, y: n == 1 and _unfold(view, x, y))
    view.add_controller(click)
    over = Gtk.EventControllerMotion()
    over.connect("motion", lambda _m, x, y: view.set_cursor_from_name("pointer" if view.folds and _line_at(view, x, y) in view.folds else "text"))
    view.add_controller(over)

    for name, colour in (("add", GREEN), ("del", RED)):
        buf.create_tag(name, paragraph_background_rgba=tint(colour, .1))
        view.numbers.tints["+" if name == "add" else "\u2212"] = tint(colour, .16)
        buf.create_tag(f"{name}-word", background_rgba=tint(colour, .26))
    own = [buf.create_tag("hunk", foreground=recolor("#737aa2"), paragraph_background_rgba=tint("#292e42", .3),
                          pixels_above_lines=5, pixels_below_lines=5, weight=400),
           buf.create_tag("meta", foreground=recolor("#737aa2"))]
    view.numbers.tints[FOLD] = tint("#292e42", .3)
    table = buf.get_tag_table()
    # the syntax's tags come as they're needed, each over the ones before: ours, which aren't code, stay on top
    table.connect("tag-added", lambda t, tag: tag not in own and [o.set_priority(t.get_size() - 1) for o in own] and None)
    return view


def editing(path):
    """A buffer to write in, which undoes: each open file has its own (codeedit.py), shown in the view made above."""
    buf = GtkSource.Buffer(highlight_matching_brackets=True, enable_undo=True, implicit_trailing_newline=False)
    buf.set_style_scheme(scheme())
    buf.create_tag("add", paragraph_background_rgba=tint(GREEN, .1))
    speak(buf, path)
    return buf


def speak(buf, path):
    """Its language, by the file's name."""
    buf.set_language(GtkSource.LanguageManager.get_default().guess_language(os.path.basename(path), None))


def number(view, signs):
    """The column at the left of a file being written in: signs has one per line."""
    view.numbers.fill([(i, s) for i, s in enumerate(signs, 1)])
    view.changes, view.folds, view.given = [i for i, s in enumerate(signs) if s and not (i and signs[i - 1])], {}, None
    view.at = min(view.at, len(view.changes) - 1)
    if view.marks:
        view.marks.queue_draw()


def dress(view, signs):
    """The lines of a file to write in: the new ones tinted, a long one wrapped under its own indentation (as _put does)."""
    buf, table = view.get_buffer(), view.get_buffer().get_tag_table()
    ends = buf.get_start_iter(), buf.get_end_iter()
    some = []
    table.foreach(lambda t: some.append(t) if t.props.name == "add" or (t.props.name or "").startswith("in") else None)
    for t in some:
        buf.remove_tag(t, *ends)
    wide = view.create_pango_layout("0" * 100).get_pixel_size()[0] / 100
    for i, text in enumerate(buf.get_text(*ends, True).split("\n")):
        new = i < len(signs) and signs[i] == "+"
        if not new and len(text) <= 40:
            continue
        start = buf.get_iter_at_line(i)[1]
        end = start.copy()
        end.forward_line()
        if new:
            buf.apply_tag_by_name("add", start, end)
        if len(text) > 40:
            deep = min(len(text) - len(text.lstrip()), 24) + 2
            if not table.lookup(f"in{deep}"):
                buf.create_tag(f"in{deep}", indent=-round(deep * wide))
            buf.apply_tag_by_name(f"in{deep}", start, end)


def changed_words(lines):
    """{a line's index: [(start, end)]}: what changed within a line, where removed lines are followed by as many
    added ones that are still much the same."""
    marks, i = {}, 0
    while i < len(lines):
        if not lines[i].startswith("-") or lines[i].startswith("--- "):
            i += 1
            continue
        a = i
        while i < len(lines) and lines[i].startswith("-"):
            i += 1
        b = i
        while i < len(lines) and lines[i].startswith("+"):
            i += 1
        if b - a != i - b:
            continue
        for x, y in zip(range(a, b), range(b, i)):
            if max(len(lines[x]), len(lines[y])) > 400:
                continue
            was, now = (re.findall(r"\w+|\s+|.", lines[n][1:]) for n in (x, y))
            m = difflib.SequenceMatcher(None, was, now, autojunk=False)
            if m.ratio() < .5:   # another line altogether: all of it is new
                continue
            for op, a1, a2, b1, b2 in m.get_opcodes():
                if op != "equal":
                    for n, words, p, q in ((x, was, a1, a2), (y, now, b1, b2)):
                        if q > p:
                            at = sum(map(len, words[:p]))
                            end, own = at + sum(map(len, words[p:q])), marks.setdefault(n, [])
                            if own and not lines[n][1:][own[-1][1]:at].strip():   # only a space between: one mark
                                at = own.pop()[0]
                            own.append((at, end))
    return marks


def changed_lines(diff):
    """{a line of the new file: "+" (new) or "▎" (changed)}, from a diff made with -U0."""
    out = {}
    for old, start, count in re.findall(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M):
        for n in range(int(start), int(start) + int(count or 1)):
            out[n] = "+" if old == "0" else "\u258e"
    return out


def _put(view, rows, path, empty):
    """rows: [(number, sign, text, tags, marks)] into the view, in one go."""
    buf = view.get_buffer()
    language = GtkSource.LanguageManager.get_default().guess_language(os.path.basename(path), None) if path else None
    buf.set_language(None)   # (one pass over the text, once it's all there)
    buf.set_text("\n".join(r[2] for r in rows) if rows else empty)
    view.numbers.fill([(n, sign) for n, sign, *_ in rows])
    if view.marks:
        view.marks.queue_draw()
    wide = view.create_pango_layout("0" * 100).get_pixel_size()[0] / 100
    table, before = buf.get_tag_table(), None
    view.changes, view.at = [], -1
    for i, (_n, sign, text, tags, marks) in enumerate(rows):
        start = buf.get_iter_at_line(i)[1]
        end = start.copy()
        end.forward_line()
        for t in tags:
            buf.apply_tag_by_name(t, start, end)
        for tag, a, b in marks:
            a, b = min(a, len(text)), min(b, len(text))
            buf.apply_tag_by_name(tag, buf.get_iter_at_line_offset(i, a)[1], buf.get_iter_at_line_offset(i, b)[1])
        if len(text) > 40 and "hunk" not in tags:   # one that may wrap: the rest of it starts under its own indentation
            deep = min(len(text) - len(text.lstrip()), 24) + 2
            if not table.lookup(f"in{deep}"):
                buf.create_tag(f"in{deep}", indent=-round(deep * wide))
            buf.apply_tag_by_name(f"in{deep}", start, end)
        moved = sign and sign != FOLD
        if moved and not before:
            view.changes.append(i)
        before = moved
    if not rows:
        buf.apply_tag_by_name("meta", buf.get_start_iter(), buf.get_end_iter())
    buf.set_language(language)
    buf.place_cursor(buf.get_start_iter())


def paint(view, text, empty="(no changes in the text: a mode change, or empty)", path="", again=False):
    """The diff, readable: no git header (a title above names the file), each line with its number (the new file's; the
    old one's for a removed line). Made with ALL (the whole file), what's unchanged between the changes is folded to a
    line that a click opens."""
    if not again and (text, path) != view.given:
        view.given, view.opened = (text, path), set()
    lines = text.splitlines()
    old = new = 1
    marks, rows = changed_words(lines), []
    for n, l in enumerate(lines):
        if l.startswith(("diff --git", "index ", "--- ", "+++ ")) and not rows:
            continue
        hunk = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@", l)
        if hunk:
            hidden, old, new = int(hunk[2]) - new, int(hunk[1]), int(hunk[2])
            if hidden > 0:
                rows.append((None, FOLD, _folded(hidden), ("hunk",), ()))
            continue
        sign = l[:1]
        if sign not in ("+", "-", " "):   # new file mode, rename …, \ No newline at end of file
            rows.append((None, "", l, ("meta",), ()))
            continue
        change = {"+": "add", "-": "del"}.get(sign)
        num = old if sign == "-" else new
        old, new = old + (sign != "+"), new + (sign != "-")
        rows.append((num, {"-": "\u2212"}.get(sign, sign.strip()), _cut(l[1:]), (change,) if change else (),
                     [(f"{change}-word", a, b) for a, b in marks.get(n, [])]))
    rows, view.folds = _fold(rows, view.opened)
    most = FILE_MAX if view.opened else DIFF_MAX   # (what was opened isn't to push the changes after it out)
    if len(rows) > most:
        rows[most:] = [(None, "", f"… {len(rows) - most:,} more lines", ("meta",), ())]
    _put(view, rows, path, empty)
    if not again:
        GLib.idle_add(lambda: view.get_vadjustment().set_value(0))   # (scroll_to_iter stopped a line short)


def context(full):
    """How much around the changes to ask git for: ALL, but in a huge file only what's shown."""
    try:
        return ALL if os.path.getsize(full) <= 4 << 20 else f"-U{AROUND}"
    except OSError:
        return ALL


def _folded(n):
    return f"{FOLD}  {n:,} unchanged line{'s' * (n != 1)}"


def _fold(rows, opened):
    """Runs of unchanged lines as one line each, but for the AROUND next to a change: (rows, {the line: which run})."""
    out, folds, i = [], {}, 0
    while i < len(rows):
        j = i
        while j < len(rows) and rows[j][0] and not rows[j][1]:
            j += 1
        a, b = i + (AROUND if i else 0), j - (AROUND if j < len(rows) else 0)
        if b - a > AROUND and rows[i][0] not in opened and (i or j < len(rows)):
            folds[len(out) + a - i] = rows[i][0]
            out += [*rows[i:a], (None, FOLD, _folded(b - a), ("hunk",), ()), *rows[b:j]]
        else:
            out += rows[i:j]
        if j < len(rows):
            out.append(rows[j])
        i = j + 1
    return out, folds


def _unfold(view, x, y):
    """A click on a folded line: its lines, in place."""
    line = _line_at(view, x, y)
    if line in view.folds and not view.get_buffer().get_has_selection():
        view.opened.add(view.folds[line])
        at = view.get_vadjustment().get_value()
        paint(view, *view.given[:1], path=view.given[1], again=True)
        GLib.idle_add(lambda: view.get_vadjustment().set_value(at) and False)


def _line_at(view, x, y):
    bx, by = view.window_to_buffer_coords(Gtk.TextWindowType.WIDGET, int(x), int(y))
    it, top = view.get_line_at_y(by)
    return it.get_line() if by < top + view.get_line_yrange(it)[1] else -1


class Marks(Gtk.Widget):
    """Where the changes are in the whole of it, beside the scrollbar."""
    __gtype_name__ = "DotCodeMarks"

    def __init__(self, view):
        super().__init__(can_target=False, halign=Gtk.Align.END, width_request=4, margin_top=6, margin_bottom=6)
        self.view = view

    def do_snapshot(self, snap):
        lines, h = self.view.numbers.lines, self.get_height()
        start = None
        for i in range(len(lines) + 1):   # each run of a kind, once
            sign = lines[i][1] if i < len(lines) else ""
            if start is not None and sign != lines[start][1]:
                snap.append_color(MARKS[lines[start][1]], Graphene.Rect().init(0, h * start / len(lines), 4, max(3, h * (i - start) / len(lines))))
                start = None
            if start is None and sign in MARKS:
                start = i


def framed(view):
    """The view scrolling, its marks at the right edge."""
    from gtkkit import scrolled
    over = Gtk.Overlay(child=scrolled(view))
    view.marks = Marks(view)
    over.add_overlay(view.marks)
    return over


def paint_file(view, text, path, marks=None, top=False):
    """top: from its first line, not its first change."""
    lines, marks, view.folds, view.given = text.splitlines(), marks or {}, {}, None
    rows = [(i, marks.get(i, ""), _cut(l), ("add",) if marks.get(i) == "+" else (), ()) for i, l in enumerate(lines[:FILE_MAX], 1)]
    if len(lines) > FILE_MAX:
        rows.append((None, "", f"… {len(lines) - FILE_MAX:,} more lines", ("meta",), ()))
    _put(view, rows, path, "(an empty file)")
    if view.changes and not top:
        GLib.idle_add(lambda: hop(view, 1) and False)
    else:
        GLib.idle_add(lambda: view.get_vadjustment().set_value(0))   # (scroll_to_iter stopped a line short)


def _cut(line):
    return line if len(line) <= LINE_MAX else line[:LINE_MAX] + f" … {len(line) - LINE_MAX:,} more characters"


def hop(view, by):
    """To the next (1) or previous (-1) change, a third down the view. Its place among them, or None."""
    if not view.changes:
        return None
    view.at = max(0, min(view.at + by, len(view.changes) - 1))
    view.scroll_to_iter(view.get_buffer().get_iter_at_line(view.changes[view.at])[1], 0, True, 0, .3)
    return view.at
