# agentchat.py — the agentmux app's conversation widgets (agentsgui.py): an agent's chat items (chat.py)
# drawn as GTK widgets, the same for every agent, in both styles (their looks are agentsgui's css: Terminal
# in the view's css, Modern in styles/modern/panels/agentsgui.css).
#
#   item_widget(item)   your prompt, an answer (Markdown), a folded thought, a tool call (folded), a divider.
#                       What the agent's steps changed in files stands under them (Steps.changes: agentcode.py). update_tool(widget, item) when a call gets its result.
#   AskCard(ask, on_answer)   an agent's question: a permission (Allow / Deny / In the terminal) or its own
#                       multiple-choice question (a button per option)
#   markdown(text)      Markdown as widgets: paragraphs, headings, lists, tables, quotes, code
import bisect, collections, json, math, os, queue, re, struct, textwrap, threading, unicodedata
from urllib.parse import unquote

import gi
gi.require_version("Graphene", "1.0")
gi.require_version("Gsk", "4.0")
from gi.repository import GdkPixbuf, Gio, Graphene, Gsk

from gtkkit import CutLines, Gdk, GLib, Gtk, Pango, animations_on, box, button, clear, gliding, icon, label, recolor, show_icon, themelib
import agentdraw
import edits
import plans
import effort
import uikit

TOOL_LINES = 40     # a tool's input / result shown at most this many lines (the rest: "… n more lines")
GLYPH = {"Patch": "\uf044", "Bash": "\uf120", "Read": "\uf15c", "Edit": "\uf044", "MultiEdit": "\uf044", "Write": "\uf044", "NotebookEdit": "\uf044",
         "Grep": "\uf002", "Glob": "\uf07c", "WebFetch": "\U000f02af", "WebSearch": "\U000f02af", "Task": "\U000f06a9",
         "Agent": "\U000f06a9", "TodoWrite": "\uf03a", "AskUserQuestion": "\U000f0369"}
EDITS = edits.TOOLS
# a run of steps in words: tools -> what was done, how many of what (None: said without a number)
DID = [(("Bash",), "ran", "command"), (EDITS, "edited", "file"), (("Read",), "read", "file"), (("Grep", "Glob"), "searched the files", None),
       (("WebSearch", "WebFetch"), "looked on the web", None), (("Task", "Agent"), "ran", "subagent"), (("Skill",), "used", "skill"),
       (("AskUserQuestion",), "asked you", None), (("TodoWrite",), "updated its to-dos", None)]


# ---- Markdown ---------------------------------------------------------------------------------------
MONO = "JetBrainsMono Nerd Font"


def plate(snap, x, y, w, h, image=False):
    """The tint behind `code`, or (in the accent) behind an image's mark."""
    tint = Gdk.RGBA()
    tint.parse(recolor("#6b8fe0" if image else "#c0caf5"))
    tint.alpha = .16 if image else .10
    r = Gsk.RoundedRect()
    r.init_from_rect(Graphene.Rect().init(x, y, w, h), 0 if themelib.style() == themelib.TERMINAL else 5)
    snap.push_rounded_clip(r)
    snap.append_color(tint, r.bounds)
    snap.pop()


class Words(Gtk.Label):
    """A label whose `code`, and a picture's [Image 1], lies on a small tinted plate. Pango's own background is as tall as
    the line, spacing and all."""
    __gtype_name__ = "ChatWords"

    def do_snapshot(self, snap):
        layout = self.get_layout()
        spans = [(a.start_index, a.end_index, a.klass.type != Pango.AttrType.FAMILY) for a in (layout.get_attributes().get_attributes() if layout.get_attributes() else ())
                 if a.klass.type in (Pango.AttrType.FAMILY, Pango.AttrType.FALLBACK)]   # (the second: image_words' sign)
        if spans:
            left, top = self.get_layout_offsets()
            font = self.get_pango_context().get_font_description()
            size = font.get_size() / Pango.SCALE * (1 if font.get_size_is_absolute() else 96 / 72)
            at = layout.get_iter()
            while True:
                line, base = at.get_line_readonly(), at.get_baseline() / Pango.SCALE
                for a, b, image in spans:
                    a, b = max(a, line.start_index), min(b, line.start_index + line.length)
                    if a < b:
                        x0, x1 = sorted(line.index_to_x(i, False) / Pango.SCALE for i in (a, b))
                        out = 5 if image else 3
                        plate(snap, left + x0 - out, round(top + base - size * 1.02), x1 - x0 + 2 * out, round(size * 1.4), image)
                if not at.next_line():
                    break
        Gtk.Label.do_snapshot(self, snap)


def image_words(m):
    """An image's mark as markup, for Words to draw its plate behind; the brackets are for where it's typed."""
    return f'<span fallback="true" font_features="tnum" foreground="{recolor("#7aa2f7")}">Image\u00a0{m[1]}</span>'


def marked_lines(text, lines, *classes):
    """Plain text of at most so many lines, the images' marks in it on their plates."""
    w = Words(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=list(classes))
    # (room beside a plate: spacing, as inline() has it)
    w.set_markup(re.sub(r"( ?)" + MARK.pattern + r"( ?)", lambda m: f'<span letter_spacing="4096">{m[1]}</span>' * bool(m[1])
                        + image_words([m[0], m[2]]) + f'<span letter_spacing="4096">{m[3]}</span>' * bool(m[3]), GLib.markup_escape_text(text)))
    return CutLines(w, lines)


def inline(text):
    """Markdown within a paragraph as Pango markup: `code`, **bold**, *italic*, [links](url). Code spans are put
    aside first (nothing inside them is Markdown), so bold or a link can hold one; their place is kept by
    U+E000 marks (GLib's escaping stops at a NUL)."""
    codes = []
    # (its line height: the text's own over its smaller size, so a line of only code is as tall)
    def aside(m):   # not a colour of its own: a page of answers is full of them (Words draws the tint behind)
        codes.append(f'<span font_family="{MONO}" size="90%" line_height="1.43" foreground="{recolor("#c0caf5")}">'
                     f'{GLib.markup_escape_text(m.group(1))}</span>')
        return f"\ue000{len(codes) - 1}\ue000"
    def image(m):
        codes.append(image_words(m))
        return f"\ue000{len(codes) - 1}\ue000"
    def local(m):   # a file of this PC, as Codex ([a.py](/home/…/a.py:12)) and agy (file://…) write them: its name; no link
        words, path = m[1], unquote(m[2].removeprefix("file://"))
        if words.startswith("\ue000") or words in path or os.path.basename(re.split(r"[#:]", path)[0]) in words:
            return words if words.startswith("\ue000") else aside(re.match(r"(?s)(.*)", words))
        return f"{words} ({path.replace(GLib.get_home_dir(), '~', 1)})"
    t = MARK.sub(image, re.sub(r"`([^`\n]+)`", aside, text.replace("\ue000", "")))
    t = re.sub(r"\[([^\]\n]+)\]\((file:///[^)\s]+|(?![a-zA-Z][\w+.-]*:(?!\d))(?=[^)\s]*[/.])[^)\s]+)\)", local, t)
    t = GLib.markup_escape_text(t)
    # only web and mail links open, their address in the tooltip: an agent repeats what it read on some page, and another
    # scheme starts whatever app has claimed it. Those stay text, with their address.
    t = re.sub(r"\[([^\]]+)\]\(([a-zA-Z][\w+.-]*:[^)\s]+)\)", lambda m: f'<a href="{m.group(2)}" title="{m.group(2)}">{m.group(1)}</a>'
               if re.match(r"(?:https?://|mailto:)", m.group(2), re.I) else f"{m.group(1)} ({m.group(2)})", t)
    t = BARE.sub(bare_link, t)
    t = re.sub(r"\*\*(.+?)\*\*", rf'<span weight="600" foreground="{recolor("#c0caf5")}">\1</span>', t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    # what stands beside a code's plate gives it room (spacing, not characters: they'd be copied with it)
    roomy = lambda c: f'<span letter_spacing="4096">{c}</span>' if c else ""
    return re.sub("([ (]?)\ue000(\\d+)\ue000([ .,:;)?!]?)", lambda m: roomy(m[1]) + codes[int(m[2])] + roomy(m[3]), t)


BARE = re.compile(r"<a .*?</a>|\bhttps?://(?:&amp;|[^\s<>&\ue000])+")   # an address by itself, in escaped text (or a link that is one already)


def bare_link(m):
    """An address written as it is opens too; what ends the sentence after it isn't its."""
    at = m[0]
    if at.startswith("<"):
        return at
    while at[-1] in ".,;:!?*'\u2019\u201d" or at[-1] in ")]" and at.count(at[-1]) > at.count("(["[")]".index(at[-1])]):
        at = at[:-1]
    return f'<a href="{at}">{at}</a>{m[0][len(at):]}'


ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)")
LISTED = re.compile(r"^(\s*)([-*+]|\d{1,3}[.)]) ")   # an item being written: its mark and a space, no word yet
FENCE = re.compile(r"^\s*(```|~~~)")
RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*$")
UNDER = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")   # a table's |---|--:| line


def markdown(text, draws=False):
    """Blocks of Markdown, each a widget with a class that gives it its room (.md-p, .md-list, .md-heading…). draws: a diagram
    or a page in it shows as a picture (agentdraw.py)."""
    blocks, para, lines, i = [], [], text.split("\n"), 0

    def flush():
        if para:
            blocks.append(md_label("\n".join(para), "md-p"))
            para.clear()

    def run(more):
        """The lines from here on for which more(line) holds."""
        nonlocal i
        start = i
        while i < len(lines) and more(lines[i]):
            i += 1
        return lines[start:i]

    while i < len(lines):
        line = lines[i]
        fence = FENCE.match(line)
        if fence:
            flush()
            i += 1
            code = textwrap.dedent("\n".join(run(lambda x: not x.strip().startswith(fence[1]))))
            lang = line.strip()[len(fence[1]):].strip().split(" ")[0]
            if draws and i < len(lines):   # (one still being written isn't closed yet)
                blocks.append(agentdraw.block(lang, code, lambda: code_block(code)))
            else:
                blocks.append(code_block(code))
            i += 1
        elif line.lstrip().startswith("|"):
            flush()
            rows = run(lambda x: x.lstrip().startswith("|"))
            blocks.append(table(rows) if len(rows) > 1 and UNDER.match(rows[1]) else code_block("\n".join(x.strip() for x in rows)))
        elif line.startswith(">"):
            flush()
            said = "\n".join(re.sub(r"^> ?", "", x) for x in run(lambda x: x.startswith(">")))
            blocks.append(box(True, 0, *markdown(said), classes=("md-quote",)))
        elif RULE.match(line):
            flush()
            blocks.append(box(False, 0, classes=("md-rule",)))
            i += 1
        elif h := HEADING.match(line):
            flush()
            blocks.append(md_label(h[2], "md-heading", f"md-h{min(3, len(h[1]))}"))
            i += 1
        elif ITEM.match(line):
            lead = bool(para)   # said right above it: the list is that sentence's
            flush()
            items, i = list_items(lines, i)
            if lead:
                blocks[-1].add_css_class("md-lead")
            blocks.append(md_list(items))
        else:
            if line.strip():
                para.append(line.strip())
            else:
                flush()
            i += 1
    flush()
    if blocks:   # the space around the whole is its holder's
        blocks[0].add_css_class("md-first")
        blocks[-1].add_css_class("md-last")
    return blocks


def list_items(lines, i):
    """([[depth, mark, text]], the line after the list). An item goes on in the indented lines under it; empty lines
    between items don't end it."""
    items, indents = [], []
    while i < len(lines):
        line, m = lines[i], ITEM.match(lines[i])
        if not line.strip():
            after = next((x for x in lines[i:] if x.strip()), "")
            if not (ITEM.match(after) or after.startswith("  ")) or FENCE.match(after):
                break
        elif m and not RULE.match(line):
            at = len(m[1].expandtabs(4))
            while indents and indents[-1] > at:
                indents.pop()
            if not indents or indents[-1] < at:
                indents.append(at)
            items.append([len(indents) - 1, m[2], m[3]])
        elif line.startswith("  ") and not FENCE.match(line) and not line.lstrip().startswith("|"):
            items[-1][2] += "\n" + line.strip()
        else:
            break
        i += 1
    return items, i


def md_list(items):
    """Its marks in a column of their own, so an item's second line starts under its first; numbers line up at their dots."""
    rows, room = box(True, 0, classes=("md-list",)), {}   # room: how wide the marks are, per depth
    for depth, mark, _ in items:
        room[depth] = max(room.get(depth, 0), 10 if mark in "-*+" else 8 * len(mark) + 2)
    for depth, mark, text in items:
        dot = mark in "-*+"
        sign = label(("\u2022", "\u25e6")[min(depth, 1)] if dot else mark, "md", "md-mark", xalign=0.0 if dot else 1.0)
        sign.set_valign(Gtk.Align.START)
        sign.set_size_request(room[depth], -1)
        done = re.match(r"\[([ xX])\]\s+(.*)", text, re.S)   # a to-do
        if done:
            sign.set_text("\u2610" if done[1] == " " else "\u2611")
            text = done[2]
        words = md_label(text)
        words.set_hexpand(True)
        row = box(False, 8, sign, words, classes=("md-item",))
        row.set_margin_start(sum(room.get(d, 10) + 8 for d in range(depth)))   # under its parent's words
        rows.append(row)
    return rows


class Table(Gtk.Widget):
    """A table's cells (rows of labels). Each column gets what its words need, and the room left goes to the ones
    that need little of it first; no word is broken before it's WORD wide. Too wide even so, it scrolls sideways in its own place: a grid of
    GTK's asked for all of it, and made the whole window wider than the screen. long: the column that takes what's left over."""
    __gtype_name__ = "ChatTable"
    WORD, LEAST, MOST = 150, 120, 420   # px: a word at most, the table at least, a column's wish at most

    def __init__(self, cells, long):
        super().__init__(css_classes=["md-table"], overflow=Gtk.Overflow.HIDDEN, hexpand=True)
        self.cells, self.long, self.known = cells, long, {}
        self.adj = Gtk.Adjustment(step_increment=40)
        self.adj.connect("value-changed", lambda *_: self.queue_allocate())
        self.bar = Gtk.Scrollbar(orientation=Gtk.Orientation.HORIZONTAL, adjustment=self.adj)
        for w in (*(c for row in cells for c in row), self.bar):
            w.set_parent(self)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
        wheel.connect("scroll", self.scrolled)
        self.add_controller(wheel)

    def query_child(self, w):   # (as Gtk.Grid's: column, row, and how many of each)
        return next(((x, y, 1, 1) for y, row in enumerate(self.cells) for x, c in enumerate(row) if c is w), (0, 0, 1, 1))

    def scrolled(self, c, dx, dy):
        dx = dx or (dy if c.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK else 0)
        if not dx or self.adj.get_upper() <= self.adj.get_page_size():
            return False
        self.adj.set_value(self.adj.get_value() + 40 * dx)
        return True

    def needs(self, w):
        """(its longest word's width, all of it on one line) in px, its padding with it."""
        nat = w.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        if self.known.get(w, (0, 0))[1] != nat:   # (its font changed)
            words = w.get_layout().copy()
            words.set_width(-1)
            pad = nat - words.get_pixel_size()[0]
            words.set_text(words.get_text().replace(" ", "\n"), -1)   # (as long as it was: its bold stays where it is)
            self.known[w] = min(nat, min(self.WORD, words.get_pixel_size()[0]) + pad + 1), nat
        return self.known[w]

    def columns(self, room):
        """Each column's width in so much room (-1: as much as it wants)."""
        both = [[self.needs(c) for c in column] for column in zip(*self.cells)]
        low = [max(a for a, _ in c) for c in both]
        want = [max(l, min(self.MOST, max(b for _, b in c))) for l, c in zip(low, both)]
        if room < 0:
            return want
        if sum(want) <= room:
            want[self.long] += room - sum(want)
            return want
        if sum(low) >= room:
            return low
        spare, out = room - sum(low), list(low)
        for n, x in enumerate(sorted(range(len(low)), key=lambda x: want[x] - low[x])):   # (the short ones whole: "1.0 GB")
            more = min(want[x] - low[x], spare // (len(low) - n))
            out[x], spare = low[x] + more, spare - more
        out[self.long] += room - sum(out)
        return out

    def heights(self, widths):
        return [max(c.measure(Gtk.Orientation.VERTICAL, w)[1] for c, w in zip(row, widths)) for row in self.cells]

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            want = sum(self.columns(-1))
            return min(self.LEAST, want), want, -1, -1
        widths = self.columns(for_size)
        high = sum(self.heights(widths)) + (self.bar.measure(Gtk.Orientation.VERTICAL, -1)[1] if 0 <= for_size < sum(widths) else 0)
        return high, high, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        widths = self.columns(width)
        all_, y = sum(widths), 0
        self.adj.configure(min(self.adj.get_value(), max(0, all_ - width)), 0, all_, 40, width, width)
        x0 = -round(self.adj.get_value())
        def put(w, x, y, wide, high):
            at = Graphene.Point()
            at.x, at.y = x, y
            w.allocate(wide, high, -1, Gsk.Transform.new().translate(at))
        for row, high in zip(self.cells, self.heights(widths)):
            x = x0
            for c, wide in zip(row, widths):
                put(c, x, y, wide, high)
                x += wide
            y += high
        self.bar.set_child_visible(all_ > width)
        if all_ > width:
            high = self.bar.measure(Gtk.Orientation.VERTICAL, -1)[1]
            put(self.bar, 0, height - high, max(width, self.bar.measure(Gtk.Orientation.HORIZONTAL, -1)[0]), high)

    def do_dispose(self):
        while w := self.get_first_child():
            w.unparent()


def table(rows):
    """A table's rows as cells that wrap; a line under each row; each column to the side its |--:| says."""
    cells = lambda row: [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", re.sub(r"^\||(?<!\\)\|$", "", row.strip()))]
    head, sides = cells(rows[0]), cells(rows[1])
    body, made = [head] + [cells(r) for r in rows[2:]], []
    across = range(max(map(len, body)))
    long = max(across, key=lambda x: max(len(r[x]) for r in body if x < len(r)))
    for y, row in enumerate(body):
        made.append([])
        for x in across:
            said = row[x] if x < len(row) else ""
            side = sides[x] if x < len(sides) else ""
            xalign = (0.5 if side.startswith(":") else 1.0) if side.endswith(":") else 0.0
            w = md_label(said, "md-cell", *(("md-th",) if not y else ()), *(("md-end",) if y == len(body) - 1 else ()), xalign=xalign)
            w.set_valign(Gtk.Align.FILL)
            w.set_yalign(0)
            if said.startswith("`"):
                w.add_css_class("md-coded")   # its plate, not its first letter, in line with the cells above
            made[-1].append(w)
    return copied(box(True, 0, Table(made, long), classes=("md-frame",)), "\n".join(rows))


def md_label(text, *classes, xalign=0.0):
    w = Words(xalign=xalign, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, css_classes=["md", *classes])
    w.set_attributes(Pango.AttrList.from_string("0 -1 insert-hyphens false"))   # a broken path has none of its own
    selectable(w)
    try:
        marked = inline(text)
        # (set_markup only warns, and shows nothing: **a *b** c*. A link is the label's own tag, unknown to Pango)
        Pango.parse_markup(re.sub(r"<(/?)a\b[^>]*>", r"<\1span>", marked), -1, "\0")
        w.set_markup(marked)
    except GLib.Error:
        w.set_text(text)
    return w


def plain_cursor(words, _p):
    """Nothing you only read is a text field: without the I-beam GTK gives what can be selected (again at each change of its
    state) it has the cursor of what it lies on, a hand where a click does something. A link's hand stays."""
    if words.get_cursor() and words.get_cursor().get_name() == "text":
        words.set_cursor(None)


def selectable(words):
    """A label whose text can be selected, under the usual arrow. (Every one in the app is made so: not set_selectable alone.)"""
    words.connect("notify::cursor", plain_cursor)
    words.set_selectable(True)


def readable(w, click=None):
    """A label whose text can be selected with the mouse and copied (Ctrl+C). click: what a click on it does, for one that
    lies on something to click: the label keeps the press for itself, so what's under it never hears of it. A drag or a
    double click selects and does nothing else, and a click that only takes a selection away isn't one either. (GTK selects
    nothing in a label that ellipsizes by itself: label(ellipsize=True) is a CutLabel, which can.)"""
    words = getattr(w, "text", w)   # (a CutLabel's own label)
    selectable(words)
    words.set_focusable(False)   # Tab goes past it; it takes the keyboard (for Ctrl+C) from the pointer only
    over = Gtk.EventControllerMotion()
    over.connect("enter", lambda *_: words.set_focusable(True))
    over.connect("leave", lambda *_: words.has_focus() or words.set_focusable(False))
    words.add_controller(over)
    held = Gtk.EventControllerFocus()
    held.connect("leave", lambda *_: words.set_focusable(False))
    words.add_controller(held)
    if click:
        raw, at = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE), [None, 0]   # (a gesture would be denied)
        def event(c, _e):
            e = c.get_current_event()   # (PyGObject hands the signal's own over as None)
            if e is None:
                return False
            kind = e.get_event_type()
            if kind not in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE) or e.get_button() != 1:
                return False
            _ok, x, y = e.get_position()
            if kind == Gdk.EventType.BUTTON_PRESS:
                at[0] = None if words.get_selection_bounds()[0] else (x, y)
                if at[1]:   # the second of a double click: it selects the word
                    GLib.source_remove(at[1])
                    at[0], at[1] = None, 0
            elif at[0] and not getattr(words, "swept", False) and abs(x - at[0][0]) + abs(y - at[0][1]) < 6:
                def go():
                    at[1] = 0
                    if not words.get_selection_bounds()[0]:
                        click()
                    return False
                at[1] = GLib.timeout_add(Gtk.Settings.get_default().props.gtk_double_click_time // 2, go)
            return False
        raw.connect("event", event)
        words.add_controller(raw)
        words.connect("unrealize", lambda *_: at[1] and (GLib.source_remove(at[1]), at.__setitem__(1, 0)))
    return w


def readable_all(w, click=None):
    """Every text in w, but its icons and what's on a button."""
    if isinstance(w, Gtk.Label) or hasattr(w, "text") and isinstance(w.text, Gtk.Label):
        return w if w.has_css_class("icon") else readable(w, click)
    if not isinstance(w, Gtk.Button):
        for c in children_of(w):
            readable_all(c, click)
    return w


def code_block(text, cls="md-code", whole=None):
    # drawn with characters: its lines meet (no room between the rows), and it isn't wrapped, which would tear it apart
    drawn = len(agentdraw.LINES.findall(text)) > 3
    w = label(text, "mono", *(["mono-drawn"] if drawn else []), wrap=not drawn)
    w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
    w.set_attributes(Pango.AttrList.from_string("0 -1 insert-hyphens false"))
    selectable(w)
    if drawn:
        w = Gtk.ScrolledWindow(child=w, vscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, propagate_natural_width=True)
    return copied(box(True, 0, w, classes=cls.split()), whole or text)


def copied(child, text):
    """child with its Copy at the corner while you point at it."""
    copy = button("", lambda: (copy.get_clipboard().set(text), copy.set_tooltip_text("Copied")), "flat", "am-copy",
                  tooltip="Copy", icon="\uf0c5")
    copy.set_halign(Gtk.Align.END)
    copy.set_valign(Gtk.Align.START)
    over = Gtk.Overlay(child=child, css_classes=["md-block"])
    over.add_overlay(copy)
    return over


# ---- images -----------------------------------------------------------------------------------------
# an image's path in a message, as attaching writes it ('…' around one with spaces)
IMAGE = re.compile(r"(?<!\S)(?:'((?:~|/)[^'\n]*\.(?:png|jpe?g|gif|webp|bmp))'|((?:~|/)\S*\.(?:png|jpe?g|gif|webp|bmp)))(?!\S)", re.I)
NUMBERED = re.compile(r"\[Image #\d+\]\s*")   # Claude Code's own mark for one


def image_spans(text):
    """[(start, end, path)] of the images named in text that are there."""
    found = [(m.start(), m.end(), os.path.expanduser(m[1] or m[2])) for m in IMAGE.finditer(text)]
    return [f for f in found if os.path.isfile(f[2])]


def split_images(text):
    """(paths, the words without them)"""
    spans, words = image_spans(text), text
    for a, b, _ in reversed(spans):
        words = words[:a].rstrip(" ") + (" " if words[:a].strip() and words[b:].strip() else "") + words[b:].lstrip(" ")
    return [p for _, _, p in spans], words


MARK = re.compile(r"\[Image[ \u00a0](\d+)\](?!\()")   # where one is among the words, as the box and the chat show it


def mark(n):
    return f"[Image\u00a0{n}]"   # (never cut at a line's end)


class Writing(Gtk.TextView):
    """A box to write in. An image's mark lies on a plate, its brackets unseen: they're the plate's room. Markdown turns
    into what it means as it's typed ("- " a bullet, "> " a quote's line, **bold** bold), its marks unseen but where the caret
    is; a /command and @files are in the accent. The text stays what's typed: marks are only drawn as nothing."""
    __gtype_name__ = "ChatWriting"

    def __init__(self, **kw):
        super().__init__(**kw)
        self.set_right_margin(12)   # (the scrollbar's place: it lay over the ends of the lines)
        self.set_left_margin(3)   # (a plate at a line's start isn't cut; the placeholder's margin too)
        self.set_pixels_above_lines(2)   # plates on lines under each other stay apart, the first one whole
        self.set_pixels_below_lines(2)
        self.set_pixels_inside_wrap(4)
        make = self.get_buffer().create_tag
        self.image = make("image", foreground=recolor("#7aa2f7"), font_features="tnum")   # (every digit as wide: under each other they line up)
        self.ends = make("image-ends", scale=.01, letter_spacing=7 * Pango.SCALE)   # (GTK draws a see-through colour black)
        code = {"family": MONO, "scale": .92}
        self.looks = {"bold": make("bold", weight=700), "italic": make("italic", style=Pango.Style.ITALIC),
                      "cells": make("cells", family=MONO, scale=.86),
                      "code": make("code", **code, background=recolor("#292e42")), "block": make("block", **code, paragraph_background=recolor("#292e42")),
                      "quote": make("quote", foreground=recolor("#a9b1d6")), "link": make("link", foreground=recolor("#6b8fe0")),
                      "faint": make("faint", foreground=recolor("#565f89")), "number": make("number", foreground=recolor("#a9b1d6")),
                      "h1": make("h1", weight=700, scale=1.3), "h2": make("h2", weight=700, scale=1.15), "h3": make("h3", weight=700),
                      # not `invisible`: the caret and the layout trip over it
                      "rule": make("rule", pixels_above_lines=9, pixels_below_lines=9), "gone": make("gone", scale=.01), "dot": make("dot", scale=.01, letter_spacing=10 * Pango.SCALE),
                      "todo": make("todo", scale=.01, letter_spacing=int(3.4 * Pango.SCALE)),
                      "quoted": make("quoted", foreground=recolor("#a9b1d6"), left_margin=14)}
        for t in (self.image, self.ends):
            t.set_priority(self.get_buffer().get_tag_table().get_size() - 1)
        self.lines, self.shown, self.open = [], [], set()   # [(text, in a block of code)]; what each shows; those with marks seen
        self.get_buffer().connect("changed", self.paint)
        self.get_buffer().connect("notify::cursor-position", lambda *_: self.follow())

    def hang(self, left, width):
        """The look of a list's item: so far from the left, its next lines under its words."""
        name = f"item {left} {width}"
        if name not in self.looks:
            self.looks[name] = self.get_buffer().create_tag(name, left_margin=left, indent=-width)
        return name

    def wide(self, text):
        return self.create_pango_layout(text).get_pixel_size()[0]

    def spans(self, line, fenced, at=None, inside=False):
        """What's to see in a line: [(look, from, to)]. at: the caret's place in it, whose marks are seen; inside: the
        caret is in the block of code this line begins or ends."""
        end = len(line)
        if not fenced and line.startswith("|"):   # a table's row: its lines under each other
            return [("cells", 0, end)]
        if fenced or FENCE.match(line):
            return [("block", 0, end)] + [("faint" if inside else "gone", 0, end)] * bool(FENCE.match(line))
        out = []
        seen = lambda a, b: "faint" if at is not None and a <= at <= b else "gone"
        head, item, quote = re.match(r"(#{1,6}) +(?=\S)", line), LISTED.match(line), re.match(r"> ?", line)
        if at is None and RULE.match(line):
            return [("gone", 0, end), ("rule", 0, end)]
        if head:
            out += [(seen(0, end), 0, head.end()), (f"h{min(3, len(head[1]))}", 0, end)]
        elif quote:
            out += [("quoted", 0, end), ("gone", 0, 1)]
        elif item:
            a, b = len(item[1].expandtabs(2)), item.end(2)
            depth, dot = a // 2, item[2] in "-*+"
            todo = dot and re.match(r"\[[ xX]\](?= )", line[item.end():])
            out.append(("gone", 0, item.end(1)))
            if todo and not (at is not None and item.start(2) <= at < item.end() + 3):
                b = item.end() + 3
                out.append(("todo", item.start(2), b))
            else:
                out.append(("dot" if dot else "number", item.start(2), b))
            out.append((self.hang(9 + 16 * depth, (15 if todo else 5 if dot else self.wide(item[2])) + self.wide(" ")), 0, end))
            line = " " * b + line[b:]   # (a * at its start is no italic's)
        def marked(pattern, look, n):
            """n: how long its mark is at each side. Blanked once found: nothing else is looked for in code."""
            nonlocal line
            for m in re.finditer(pattern, line):
                mark = seen(m.start(), m.end())
                out.extend([(look, m.start() + n, m.end() - n), (mark, m.start(), m.start() + n), (mark, m.end() - n, m.end())])
                line = line[:m.start()] + ("\0" * len(m[0]) if look == "code" else "\0" * n + line[m.start() + n:m.end() - n] + "\0" * n) + line[m.end():]
        marked(r"`[^`\n]+`", "code", 1)
        for m in re.finditer(r"\[([^\]\0]+)\]\((?:https?://|mailto:)[^)\s\0]+\)", line):   # [words](address)
            mark = seen(m.start(), m.end())
            out += [("link", m.start(1), m.end(1)), (mark, m.start(), m.start(1)), (mark, m.end(1), m.end())]
            line = line[:m.end(1)] + "\0" * (m.end() - m.end(1)) + line[m.end():]
        out += [("link", m.start(), m.end()) for m in re.finditer(r"https?://[^\s)\0]+|(?<![^\s(])@[\w./~-]*\w/?", line)]
        marked(r"\*\*(?![\s*]).+?(?<!\s)\*\*", "bold", 2)
        marked(r"(?<![\w*])\*(?![\s*]).+?(?<!\s)\*(?![\w*])", "italic", 1)
        return out

    def caret(self):
        """(its line, its place in it)"""
        at = self.get_buffer().get_iter_at_mark(self.get_buffer().get_insert())
        return at.get_line(), at.get_line_offset()

    def block(self, n):
        """The first and last line of the block of code line n is in, or None."""
        if n >= len(self.lines) or not (self.lines[n][1] or FENCE.match(self.lines[n][0])):
            return None
        a = b = n
        while a and self.lines[a][1]:
            a -= 1
        b = a + 1
        while b < len(self.lines) and not FENCE.match(self.lines[b][0]):
            b += 1
        return a, min(b, len(self.lines) - 1)

    def draw_line(self, n, caret, anew=False):
        """Line n's looks, if they aren't these already."""
        line, fenced = self.lines[n]
        spans = self.spans(line, fenced, caret[1] if caret[0] == n else None, caret[0] == n or n in self.open)
        if n == 0 and (m := re.match(r"/[\w:-]+(?=\s|$)", line)):
            spans.append(("link", 0, m.end()))
        if spans == self.shown[n] and not anew:
            return
        self.shown[n] = spans
        buf = self.get_buffer()
        at = buf.get_iter_at_line(n)[1].get_offset()
        put = lambda i: buf.get_iter_at_offset(at + i)
        for t in self.looks.values():   # (the line's end too: a block's plate is as wide as the box)
            buf.remove_tag(t, put(0), put(len(line) + 1))
        for look, i, j in spans:
            if look in self.looks:
                buf.apply_tag(self.looks[look], put(i), put(j + (look == "block")))

    def follow(self):
        """The caret moved: the marks it left go, those where it is are seen."""
        if len(self.lines) != self.get_buffer().get_line_count():   # (in the middle of a change: paint is next)
            return
        caret = self.caret()
        was, block = self.open, self.block(caret[0])
        self.open = {caret[0], *(block or ())}
        for n in was | self.open:
            if n < len(self.lines):
                self.draw_line(n, caret)
        self.queue_draw()

    def paint(self, buf):
        """Only the lines that changed are looked at again: a long prompt is typed in as fast as a short one."""
        now, fenced = [], False
        for line in buf.get_slice(buf.get_start_iter(), buf.get_end_iter(), True).split("\n"):
            fence = FENCE.match(line)
            now.append((line, fenced))
            fenced = fenced != bool(fence)
        was, a, b = self.lines, 0, 0
        while a < min(len(was), len(now)) and was[a] == now[a]:
            a += 1
        while b < min(len(was), len(now)) - a and was[-1 - b] == now[-1 - b]:
            b += 1
        a = max(0, a - 1)   # (from the line before: a break put after a line of code is new, the line isn't)
        more, end = len(now) - len(was), len(now) - b
        self.open = {n if n < a else n + more for n in self.open if n < a or n + more >= end}
        self.shown = self.shown[:a] + [None] * (end - a) + (self.shown[-b:] if b else [])
        self.lines = now
        caret = self.caret()
        for n in range(a, end):
            self.draw_line(n, caret, anew=True)
        self.follow()

    def here(self):
        """(the buffer, the caret's place, its line's start, that line)"""
        buf = self.get_buffer()
        at = buf.get_iter_at_mark(buf.get_insert())
        ok, start = buf.get_iter_at_line(at.get_line())
        end = start.copy()
        if not end.ends_line():
            end.forward_to_line_end()
        return buf, at, start, buf.get_slice(start, end, True)

    def new_line(self):
        """A new line within a list or a quote goes on with it, from an empty item it leaves it. False: a plain one."""
        buf, at, start, line = self.here()
        m = re.match(r"(\s*)([-*+]|\d+[.)]|>)( +)(\[[ xX]\] )?", line)
        if not m or buf.get_has_selection() or at.get_line_offset() < m.end() or self.lines[at.get_line()][1]:
            return False
        buf.begin_user_action()
        if not line[m.end():].strip():
            end = start.copy()
            end.forward_chars(len(line))
            buf.delete(start, end)
        else:
            n = re.match(r"\d+", m[2])
            buf.insert_at_cursor("\n" + m[1] + (f"{int(n[0]) + 1}{m[2][-1]}" if n else m[2]) + m[3] + "[ ] " * bool(m[4]))
        buf.end_user_action()
        self.scroll_mark_onscreen(buf.get_insert())
        return True

    def shift(self, back):
        """Tab in a list: its item a level in, Shift+Tab out again. False: not in one."""
        buf, _, start, line = self.here()
        if not LISTED.match(line) or self.lines[start.get_line()][1]:
            return False
        if back:
            end = start.copy()
            end.forward_chars(min(2, len(line) - len(line.lstrip())))
            buf.delete(start, end)
        else:
            buf.insert(start, "  ")
        return True

    def back(self):
        """Backspace at an item's or a quote's first letter: out a level, then no item. False: a plain one."""
        buf, at, start, line = self.here()
        m = re.match(r"(\s*)(?:(?:[-*+]|\d+[.)]) (\[[ xX]\] )?|> ?)", line)
        if not m or buf.get_has_selection() or at.get_line_offset() != m.end() or self.lines[at.get_line()][1]:
            return False
        if m[1]:
            return self.shift(True)
        buf.delete(start, at)
        return True

    def style(self, mark, lead=""):
        """mark round what's selected (or where you write), off again if it's there; lead: before each of its lines."""
        buf = self.get_buffer()
        a, b = (buf.get_selection_bounds() or [buf.get_iter_at_mark(buf.get_insert())] * 2)
        a, b = a.get_offset(), b.get_offset()
        words = buf.get_slice(buf.get_start_iter(), buf.get_end_iter(), True)
        if lead or mark == "`" and "\n" in words[a:b]:   # whole lines
            a, b = words.rfind("\n", 0, a) + 1, (words.find("\n", b) if "\n" in words[b:] else len(words))
        said = words[a:b]
        buf.begin_user_action()
        def put(at, text, cut=0):
            """Only the marks change: the words between keep what's on them (an image's plate)."""
            if cut:
                buf.delete(buf.get_iter_at_offset(at), buf.get_iter_at_offset(at + cut))
            if text:
                buf.insert(buf.get_iter_at_offset(at), text)
        if lead:
            lines, on = said.split("\n"), all(x.startswith(lead) for x in said.split("\n"))
            for i in reversed(range(len(lines))):
                put(a + sum(len(x) + 1 for x in lines[:i]), "" if on else lead, len(lead) * on)
            b += (-1 if on else 1) * len(lead) * len(lines)
            a = b if len(lines) == 1 else a
        elif mark == "`" and "\n" in said:
            put(b, "\n```")
            put(a, "```\n")
            a, b = a, b + 8
        else:
            n = len(mark)
            on = words[max(0, a - n):a] == mark == words[b:b + n] and not (n == 1 and words[max(0, a - 2):a] == mark * 2)
            put(b, "" if on else mark, n * on)
            put(a - n * on, "" if on else mark, n * on)
            a, b = (a - n, b - n) if on else (a + n, b + n)
        buf.end_user_action()
        buf.select_range(buf.get_iter_at_offset(b), buf.get_iter_at_offset(a))

    def put_mark(self, it, n):
        buf, a = self.get_buffer(), it.get_offset()
        buf.insert_with_tags(it, mark(n), self.image)
        b = a + len(mark(n))
        for i in (a, b - 1):
            buf.apply_tag(self.ends, buf.get_iter_at_offset(i), buf.get_iter_at_offset(i + 1))

    def do_snapshot_layer(self, layer, snap):
        if layer != Gtk.TextViewLayer.BELOW_TEXT:
            return
        buf = self.get_buffer()
        words = buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False)
        for m in MARK.finditer(words):
            first = buf.get_iter_at_offset(m.start())
            if first.has_tag(self.image):
                # from the word, not its brackets: Pango halves their room where a line starts or ends
                a, b = (self.get_iter_location(buf.get_iter_at_offset(i)) for i in (m.start() + 1, m.end() - 2))
                plate(snap, a.x - 6, a.y, b.x + b.width - a.x + 12, a.height, True)
        self.draw_marks(snap)

    def draw_marks(self, snap):
        """What stands in a mark's place: a list's dots and boxes, a quote's line, a rule."""
        def color(name, alpha=1):
            c = Gdk.RGBA()
            c.parse(recolor(name))
            c.alpha = alpha
            return c
        def shape(x, y, w, h, r, c, line=0):
            rr = Gsk.RoundedRect()
            rr.init_from_rect(Graphene.Rect().init(x, y, w, h), r)
            if line:
                return snap.append_border(rr, [line] * 4, [c] * 4)
            snap.push_rounded_clip(rr)
            snap.append_color(c, Graphene.Rect().init(x, y, w, h))
            snap.pop()
        buf, view, square = self.get_buffer(), self.get_visible_rect(), themelib.style() == themelib.TERMINAL
        first, last = (self.get_line_at_y(y)[0].get_line() for y in (view.y, view.y + view.height))
        for n in range(first, min(last + 1, len(self.shown))):
            start = buf.get_iter_at_line(n)[1]
            for look, i, j in self.shown[n] or ():
                if look in ("dot", "todo"):
                    at = self.get_iter_location(buf.get_iter_at_offset(start.get_offset() + j))   # (the space after it)
                    x, mid = at.x, at.y + at.height / 2
                    if look == "dot":
                        deep = self.shown[n][0][2] >= 2
                        shape(x - 7, mid - 2, 5, 5, 0 if square else 2.5, color("#a9b1d6"), 1 if deep else 0)
                    else:
                        done = self.lines[n][0][j - 2] in "xX"
                        shape(x - 14, mid - 6, 12, 12, 0 if square else 3, color("#6b8fe0" if done else "#a9b1d6", 1 if done else .7), 0 if done else 1)
                        if done:
                            tick = Gsk.PathBuilder()
                            tick.move_to(x - 11, mid)
                            tick.line_to(x - 8.8, mid + 2.4)
                            tick.line_to(x - 5, mid - 2.4)
                            snap.append_stroke(tick.to_path(), Gsk.Stroke.new(1.6), color("#16161e"))
                elif look in ("quoted", "rule"):
                    y, high = self.get_line_yrange(start)
                    if look == "quoted":
                        shape(4, y, 3, high, 0, color("#565f89"))
                    else:
                        shape(3, y + high // 2, view.width - 15, 1, 0, color("#3b4261"))


def quoted(path):
    return f"'{path}'" if " " in path else path


def place_images(text, always=False):
    """(paths, the words with [Image 1] where each is, whether they have any). Images that all come before the words
    aren't marked, unless always: there's nothing to tell apart."""
    spans = image_spans(text)
    paths = list(dict.fromkeys(p for _, _, p in spans))
    if not spans or not always and not split_images(text[:spans[-1][1]])[1].strip():
        return paths, split_images(text)[1], False
    for a, b, p in reversed(spans):
        text = f"{text[:a]}{mark(paths.index(p) + 1)}{text[b:]}"
    return paths, text, True


def put_images(text, spots):
    """The words with the image's path at each spot [(start, end, path or None)], apart from what's around it: an agent
    finds it where you put it."""
    for a, b, p in reversed(spots):
        before, after = text[:a], text[b:]
        if p:
            text = before + " " * bool(before and not before[-1].isspace()) + quoted(p) + " " * bool(after and not after[0].isspace()) + after
        else:
            text = before + (after.lstrip(" ") if not before or before[-1].isspace() else after)
    return text


def numbered(shot, n):
    """A picture with its number, the one its [Image n] has among the words."""
    no = label(str(n), "am-shot-no", xalign=0.5)
    no.set_halign(Gtk.Align.START)
    no.set_valign(Gtk.Align.END)
    no.set_can_target(False)
    over = Gtk.Overlay(child=shot, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)
    over.add_overlay(no)
    return over


FILE = re.compile(r"\s*(?:'(/[^'\n]+)'|(/[^\s/']+/\S+))(?:\s|$)")


def split_files(text):
    """(paths, the words without them) of the files a message starts with, as attaching writes them."""
    paths = []
    while (m := FILE.match(text)) and os.path.exists(m[1] or m[2]):
        paths.append(m[1] or m[2])
        text = text[m.end():]
    return paths, text


def picture_size(path):
    """(width, height) of an image file. A PNG's from its first bytes: GdkPixbuf starts a sandboxed helper for each file it's
    asked about (0.1 s and more, on the main loop: a thread with screenshots in it opened slowly)."""
    with open(path, "rb") as f:
        head = f.read(24)
    if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
        return struct.unpack(">II", head[16:24])
    return GdkPixbuf.Pixbuf.get_file_info(path)[1:]


class Loader:
    """Pictures read and made small off the main loop, one after the other; the last ones are kept."""
    KEPT = 80   # (small ones: 0.2 MB each at most)

    def __init__(self):
        self.jobs, self.kept, self.thread = queue.SimpleQueue(), collections.OrderedDict(), None

    def get(self, key, done):
        """done(texture), now if it's there; not at all if the file can't be read. key: (path, its time, size, the part)."""
        if key in self.kept:
            self.kept.move_to_end(key)
            return done(self.kept[key])
        self.jobs.put((key, done))
        if not self.thread:
            self.thread = threading.Thread(target=self.work, daemon=True)
            self.thread.start()

    def work(self):
        while True:
            key, done = self.jobs.get()
            made = self.kept.get(key) or self.make(*key)
            if made:
                GLib.idle_add(self.ready, key, made, done)

    def ready(self, key, made, done):
        self.kept[key] = made
        while len(self.kept) > self.KEPT:
            self.kept.popitem(last=False)
        done(made)
        return False

    @staticmethod
    def make(path, _changed, size, part):
        try:
            try:   # GTK's own reader (PNG, JPEG), in this process
                pix = Gdk.pixbuf_get_from_texture(Gdk.Texture.new_from_filename(path)).scale_simple(*size, GdkPixbuf.InterpType.BILINEAR)
            except (GLib.Error, AttributeError):
                pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, *size, False)
            return Gdk.Texture.new_for_pixbuf(pix.new_subpixbuf(*part).copy() if part[2:] != size else pix)
        except (GLib.Error, TypeError, AttributeError):
            return None


loader = Loader()


def picture(path, width, height, least=48, top=False):
    """The image at most width x height (a long thin one: its middle, or top, `least` across); a click opens it. None if
    it can't be read. It has its size at once, and shows a moment later."""
    try:
        w, h = picture_size(path)
        k = min(1, width / w, height / h)
        k = max(k, min(1, least / w), min(1, least / h))
        w, h = max(1, round(w * k)), max(1, round(h * k))
        cw, ch = min(w, width), min(h, height)
        key = path, os.stat(path).st_mtime_ns, (w, h), ((w - cw) // 2, 0 if top else (h - ch) // 2, cw, ch)
    except (OSError, GLib.Error, TypeError, ZeroDivisionError):
        return None
    shot = Gtk.Picture()
    loader.get(key, shot.set_paintable)
    room = Gtk.Box()   # (a picture beside a taller one asks for the width it'd have at that height)
    room.set_size_request(cw, ch)
    held = Gtk.Overlay(child=room)
    held.add_overlay(shot)
    b = Gtk.Button(child=held, css_classes=["flat", "am-shot"], tooltip_text=os.path.basename(path), halign=Gtk.Align.START,
                   valign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)
    def show(*_):
        try:
            Gio.AppInfo.launch_default_for_uri(Gio.File.new_for_path(path).get_uri(), None)
        except GLib.Error:
            pass   # nothing here opens images
    b.connect("clicked", show)
    return b


LIMIT = re.compile(r"You.ve hit your ([^\u00b7]+?) limit\b|Usage limit (?:reached|reset)|Automatic continue cancelled")


def limit_words(said):
    """What Claude Code says of a usage limit, in lines of its own as things go on (reached and when it resets, that it's
    set to continue, that it does), as one: (the words, whether it waits for you)."""
    first = next((m[1] for m in map(LIMIT.match, said) if m and m[1]), "")
    # out of the plan's usage and of the org's paid extra: "your org's monthly spend limit · run /usage-credits … · your 5-hour limit resets …"
    plan = next((m[1] for m in (re.search(r"\u00b7 your ([^\u00b7]+?) limit resets ", t) for t in said) if m), "")
    first = f"{plan} limit and {first}" if plan and first else first
    name = f"{first[:1].upper()}{first[1:]} limit" if first else "Usage limit"
    resets = next((m[1] for m in (re.search(r"resets (.+?)(?: \([\w/+-]+\))?$", t) for t in said) if m), "")
    now = next(t for t in reversed(said) if LIMIT.match(t))
    others = [t for t in said if not LIMIT.match(t)]   # (the turn's length)
    goes_on = re.search(r"continue automatically at (.+)$", now)
    if now.startswith("Usage limit reset"):
        what, waits = [f"{plan[:1].upper()}{plan[1:]} limit has reset" if plan else f"{name} has reset", "continuing"], False   # (the org's hasn't)
    elif goes_on:
        what, waits = [f"{name} reached", f"continues by itself at {goes_on[1]}"], False
    else:
        what, waits = [f"{name} reached", *([f"resets {resets}"] if resets else []),
                       *(["won't continue by itself"] if now.startswith("Automatic") else []),
                       *(["/usage-credits asks your admin for more"] if any("/usage-credits" in t for t in said) else [])], True
    return " \u00b7 ".join(what + others), waits


class Divider(Gtk.Box):
    """A line across the chat with words in it: a turn's length, a compaction, a command that ended. What comes right after
    one goes into the same line (a line each, under one another, looked like a table); an error keeps its own, but for a
    usage limit: all that's said of it is one line, red only while it waits for you."""

    def __init__(self, item):
        super().__init__(spacing=10, css_classes=["chat-row", "chat-row-divider"])
        self.said, self.error = [item["text"]], bool(item.get("error"))
        self.limit = bool(LIMIT.match(item["text"]))
        self.words = readable(label("", "chat-divider", wrap=True))
        self.words.set_justify(Gtk.Justification.CENTER)
        for w in (box(False, 0, classes=("chat-rule",)), self.words, box(False, 0, classes=("chat-rule",))):
            if w is not self.words:
                w.set_hexpand(True)
                w.set_valign(Gtk.Align.CENTER)
                w.set_size_request(24, -1)
            self.append(w)
        self.say()

    def say(self):
        words, wrong = limit_words(self.said) if self.limit else (" \u00b7 ".join(self.said), self.error)
        self.words.set_text(words)
        (self.words.add_css_class if wrong else self.words.remove_css_class)("chat-divider-error")

    def takes(self, item):
        return item["kind"] == "divider" and item.get("compact") not in ("running", "done") and (self.limit or not self.error) and (not item.get("error") or bool(LIMIT.match(item["text"])))

    def add(self, item, first=False):
        self.said.insert(0 if first else len(self.said), item["text"])
        self.limit = self.limit or bool(LIMIT.match(item["text"]))
        self.say()


def compacted(item):
    """A compaction: a divider, a click on it opens what the agent goes on with. While it runs, the line that says it works has it."""
    if item["compact"] == "running":
        return box(False, 0)
    if not item.get("summary"):
        return Divider(item)
    w = fold(label(item["text"], "chat-divider"), lambda: markdown(item["summary"]), "chat-row-divider")
    w.head.set_tooltip_text("What it goes on with: its own summary of the conversation so far")
    w.head.set_spacing(10)
    for put in (w.head.prepend, w.head.append):
        rule = box(False, 0, classes=("chat-rule",))
        rule.set_hexpand(True)
        rule.set_valign(Gtk.Align.CENTER)
        rule.set_size_request(24, -1)
        put(rule)
    return w


class Note(Gtk.Box):
    """Something said to you or to the agent that's no answer and no message of yours: where things stand after a while
    away, another session's message, a pull request (a click opens it)."""
    WHAT = {"recap": ("\uf1da", "While you were away"), "peer": ("\U000f0369", "From another Claude session"), "pr": ("\uf417", "")}

    def __init__(self, item):
        super().__init__(css_classes=["chat-row", "chat-note-row"])
        glyph, name = self.WHAT.get(item.get("what"), ("\uf05a", "Note"))
        mark, url = icon(glyph, "chat-tool-icon", size=15), str(item.get("url") or "")
        if url:
            where = label(item.get("from", ""), "chat-note-kind", ellipsize=True)
            b = Gtk.Button(child=box(False, 10, mark, label(item["text"], "chat-plan-name"), where, icon("\uf08e", "chat-note-go", size=13)),
                           css_classes=["flat", "chat-plan"], hexpand=True, tooltip_text=url)

            def go(*_):
                try:
                    Gio.AppInfo.launch_default_for_uri(url, None)
                except GLib.Error:
                    pass
            if url.startswith("https://"):
                b.connect("clicked", go)
            return self.append(b)
        mark.set_valign(Gtk.Align.START)
        whose = item.get("from", "")
        words = readable(label(item["text"], "chat-note-text", wrap=True)) if item.get("what") == "recap" else box(True, 0, *markdown(item["text"]))
        inner = box(True, 3, label(name + (f": {whose[:80]}" if whose else ""), "chat-note-kind", ellipsize=True), words)
        inner.set_hexpand(True)
        self.append(box(False, 10, mark, inner, classes=("chat-note",)))
        self.get_first_child().set_hexpand(True)


class Shots(Gtk.Widget):
    """A message's pictures, two to a row, or one where the chat is too narrow for that: side by side whatever the room,
    they kept the chat so wide that the terminals beside it couldn't be. (Not a FlowBox: its rows share their columns, and a
    wide picture under a narrow one stuck out of the bubble.)"""
    GAP = 6

    def __init__(self, shots):
        super().__init__()
        for w in shots:
            w.set_parent(self)

    def rows(self, width):
        """[[(picture, its width, its height)]] in so much room (-1: any)."""
        out = []
        for w in self:
            wide = w.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            one = (w, wide, w.measure(Gtk.Orientation.VERTICAL, wide)[1])
            if out and len(out[-1]) == 1 and (width < 0 or out[-1][0][1] + self.GAP + wide <= width):
                out[-1].append(one)
            else:
                out.append([one])
        return out

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        rows = self.rows(for_size if orientation == Gtk.Orientation.VERTICAL else -1)
        if orientation == Gtk.Orientation.HORIZONTAL:
            return (max((wide for r in rows for _, wide, _ in r), default=0),
                    max((sum(wide for _, wide, _ in r) + self.GAP * (len(r) - 1) for r in rows), default=0), -1, -1)
        high = sum(max(h for _, _, h in r) for r in rows) + self.GAP * max(0, len(rows) - 1)
        return high, high, -1, -1

    def do_size_allocate(self, width, _height, _baseline):
        y = 0
        for r in self.rows(width):
            x, high = 0, max(h for _, _, h in r)
            for w, wide, h in r:
                at = Graphene.Point()
                at.x, at.y = x, y + (high - h) // 2
                w.allocate(wide, h, -1, Gsk.Transform.new().translate(at))
                x += wide + self.GAP
            y += high + self.GAP

    def do_dispose(self):
        while w := self.get_first_child():
            w.unparent()


# ---- your own messages ------------------------------------------------------------------------------
LEADING = 4   # px between the lines of a message being edited


class Mine(Gtk.Box):
    """A message of yours: its bubble at the right and, while you point at it, Copy and Edit under it. Edit makes
    the bubble a box to write in; sent, the conversation goes on from there (what came after it leaves it)."""
    can_edit = lambda item: False            # the window's: whether this one can be edited
    resend = lambda mine, text: None         # the window's: goes back to before it and sends this
    see = lambda widget: None                # the window's: scrolls so all of it shows
    changed = lambda item: None              # the window's: the files it changed, in Changes

    def __init__(self, item, bubble, files, words):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=4, css_classes=["chat-row", "chat-row-user"])
        self.item, self.bubble, self.files, self.words, self.box = item, bubble, files, words, None
        copy = button("", lambda: (copy.get_clipboard().set(words), copy.set_tooltip_text("Copied")), "flat", tooltip="Copy", icon="\uf0c5")
        self.acts = box(False, 2, copy, classes=("chat-acts",))
        if item.get("n"):
            self.acts.prepend(button(f"Prompt {item['n']}", lambda: Mine.changed(item), "flat", "chat-prompt", tooltip="What it changed"))
        if Mine.can_edit(item):
            self.acts.append(button("", self.edit, "flat", tooltip="Edit and send again", icon="\uf044"))
        self.acts.set_halign(Gtk.Align.END)
        bubble.set_halign(Gtk.Align.END)
        self.append(bubble)
        self.append(self.acts)

    def edit(self):
        if self.box:
            return
        self.shown = list(self.bubble)
        self.kept = list(self.files)   # its pictures, less those taken out here
        self.text = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False, css_classes=["chat-edit"])
        # a text box only knows its height once it's been drawn: an unseen label with the same words gives it its size
        size = label("", "chat-edit-size", wrap=True)
        size.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.text.get_buffer().connect("changed", lambda b: (size.set_text(
            b.get_text(b.get_start_iter(), b.get_end_iter(), False) + " "), self.ready()))   # (a last empty line counts too)
        self.shots = box(False, 8, classes=("chat-edit-shots",))
        self.send_btn = button("", self.send, "primary", "am-send", tooltip="Send (Enter)", icon="\uf062")
        self.going = False
        self.text.get_buffer().set_text(self.words)
        room = Gtk.Overlay(child=size)
        room.add_overlay(self.text)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.text.add_controller(keys)
        note = label("Replaces everything after it. Changed files stay.", "chat-edit-note", ellipsize=True)
        self.off_btn = button("Cancel", self.cancel, "flat", "chat-edit-off", tooltip="Leave it as it was (Esc)")
        foot = box(False, 8, note, self.off_btn, self.send_btn)
        for w in foot:
            w.set_valign(Gtk.Align.CENTER)
        self.box = box(True, 12, self.shots, room, foot)
        self.paint_shots()
        folding(True)   # the chat stays where it is
        for w in self.shown:
            w.set_visible(False)
        self.bubble.append(self.box)
        self.wide(True)
        # room between its lines, as an answer has: the same in the label that gives it its height
        one = size.create_pango_layout("A").get_pixel_size()[1]
        self.text.set_pixels_inside_wrap(LEADING)
        self.text.set_pixels_below_lines(LEADING)
        spaced = Pango.AttrList()
        spaced.insert(Pango.attr_line_height_new_absolute((one + LEADING) * Pango.SCALE))
        size.set_attributes(spaced)
        self.text.grab_focus()
        folding(False)
        Mine.see(self.bubble)

    def wide(self, on):
        self.acts.set_visible(not on)
        self.bubble.set_halign(Gtk.Align.FILL if on else Gtk.Align.END)
        for w in (self, self.bubble):
            (w.add_css_class if on else w.remove_css_class)("editing")

    def paint_shots(self):
        """Its pictures, small, each with a cross that takes it out (as the box below has them)."""
        while self.shots.get_first_child():
            self.shots.remove(self.shots.get_first_child())
        for p in self.kept:
            shot = picture(p, 160, 56) or label(os.path.basename(p), "chat-edit-note")
            over = Gtk.Overlay(child=shot, valign=Gtk.Align.CENTER)
            off = button("", lambda p=p: self.drop(p), "am-shot-off", tooltip="Take it out", icon="\uf00d")
            off.set_halign(Gtk.Align.END)
            off.set_valign(Gtk.Align.START)
            over.add_overlay(off)
            self.shots.append(over)
        self.shots.set_visible(self.shots.get_first_child() is not None)

    def drop(self, path):
        self.kept.remove(path)
        self.paint_shots()
        self.ready()
        self.text.grab_focus()

    def ready(self):
        self.send_btn.set_sensitive(bool(self.written() or self.kept))

    def key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.cancel()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not state & Gdk.ModifierType.SHIFT_MASK:
            self.send()
            return True
        return False

    def written(self):
        buf = self.text.get_buffer()
        return buf.get_text(buf.get_start_iter(), buf.get_end_iter(), False).strip()

    def send(self):
        """Its pictures go along, by their paths (as the box below sends them). Waits for the window's word."""
        words, spots, put = self.written(), [], set()
        for m in MARK.finditer(words):   # one among the words goes back there; taken out, its mark goes too
            p = self.files[int(m[1]) - 1] if 0 < int(m[1]) <= len(self.files) else ""
            if p:
                spots.append((m.start(), m.end(), p if p in self.kept else None))
                put.add(p)
        words = put_images(words, spots).strip()
        text = " ".join([quoted(p) for p in self.kept if p not in put] + ([words] if words else []))
        if text and not self.going:
            self.busy(True)
            Mine.resend(self, text)

    def busy(self, on):
        self.going = on
        for w in (self.shots, self.text, self.off_btn):
            w.set_sensitive(not on)
        uikit.busy(self.send_btn, on)
        if not on:
            self.text.grab_focus()

    def cancel(self):
        if self.box and not self.going:
            folding(True)
            self.bubble.remove(self.box)
            self.box = None
            for w in self.shown:
                w.set_visible(True)
            self.wide(False)
            folding(False)


# ---- items ------------------------------------------------------------------------------------------
class Growing(Gtk.Box):
    """An answer as it's being written: what is new is made, the paragraphs over it stay as they are."""

    def __init__(self, text):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-row", "chat-answer"])
        self.parts = []   # [(a paragraph's Markdown, its widgets)]
        self.set(text)

    @staticmethod
    def pieces(text):
        """Its paragraphs; a code block is one, whatever empty lines it has."""
        out, on, code = [], [], False
        for l in text.split("\n"):
            code ^= l.startswith("```")
            if l.strip() or code:
                on.append(l)
            elif on:
                out.append("\n".join(on))
                on = []
        return out + (["\n".join(on)] if on else [])

    def set(self, text):
        now = self.pieces(text)
        same = next((n for n, (p, w) in enumerate(zip(now, self.parts)) if p != w[0]), min(len(now), len(self.parts)))
        for _p, widgets in self.parts[same:]:
            for w in widgets:
                self.remove(w)
                free(w)
        del self.parts[same:]
        if same:
            self.parts[-1][1][-1].remove_css_class("md-last")
        for p in now[same:]:
            widgets = markdown(p)
            for w in widgets:
                self.append(w)
                w.remove_css_class("md-last")
                if self.parts:
                    w.remove_css_class("md-first")
            if widgets:
                self.parts.append((p, widgets))
        if self.parts:
            self.parts[-1][1][-1].add_css_class("md-last")


def item_widget(item):
    kind = item["kind"]
    if kind == "user":
        named, text, marked = place_images(item["text"])
        shots = [numbered(w, n) if marked and n <= len(named) else w
                 for n, w in enumerate((picture(p, 300, 190) for p in named + item.get("files", [])), 1) if w]
        lost = item.get("images", 0) - len(item.get("files", [])) + len(named + item.get("files", [])) - len(shots)
        if shots:
            text = NUMBERED.sub("", text)
        if lost > 0:   # (its file is gone, or the agent doesn't say where it is)
            text = f"{NUMBERED.sub('', text).strip()}\n\n*{'A picture' if lost == 1 else f'{lost} pictures'}, no longer here*".strip()
        bubble = box(True, 0, *(markdown(text) if text.strip() else ()), classes=("chat-user",))
        if shots:
            wall = Shots(shots)
            wall.set_margin_bottom(8 if text.strip() else 0)
            bubble.prepend(wall)
        return Mine(item, bubble, [p for p in named + item.get("files", []) if os.path.exists(p)], NUMBERED.sub("", item["text"] if not named else text).strip())
    if kind == "text":
        # its Copy in the gap under it, while you point at it (each paragraph and list item is a text of its own)
        copy = button("", lambda: (copy.get_clipboard().set(item["text"]), copy.set_tooltip_text("Copied")), "flat",
                      tooltip="Copy the answer", icon="\uf0c5")
        copy.set_halign(Gtk.Align.START)
        w = box(True, 0, *markdown(item["text"], draws=True), box(False, 0, copy, classes=("chat-acts",)), classes=("chat-row", "chat-answer"))
        w.acts = w.get_last_child()   # (only the last answer of a turn keeps its Copy and the room for it: the window's)
        return w
    if kind == "thinking":
        w = label("Thought" + ("" if item.get("text") else ""), "chat-thought")
        if item.get("text"):
            return fold(box(False, 10, icon("\uf0eb", "chat-tool-icon", size=14), w), lambda: markdown(item["text"]), "chat-tool")
        return box(False, 6, label("\uf0eb", "chat-thought"), w, classes=("chat-row",))
    if kind == "divider":
        return compacted(item) if item.get("compact") else Divider(item)
    if kind == "note":
        return Note(item)
    if kind == "tool":
        return tool_widget(item)
    if kind == "plan":
        return PlanRow(item)
    return box(False, 0)


def step_words(s, running=False):
    """A step in a browser (agentmux/browsing.py) in words."""
    return f"{s['now' if running else 'did']} {s['what']}".strip()


def web_words(item):
    """What a call to a browser does: its first step, and how many follow."""
    steps, running = item["web"]["steps"], item.get("result") is None
    if len(steps) > 1 and item["web"]["why"]:   # (its own words for all of it)
        return item["web"]["why"].split("\n")[0]
    s = steps[0] if running else steps[-1]
    return step_words(s, running) + (f", then {len(steps) - 1} more" if running and len(steps) > 1 else "")


def summary(item):
    """A tool call in a few words: its command, file, pattern or address."""
    i, name = item.get("input") or {}, item.get("name", "")
    for key in ("command", "file_path", "path", "pattern", "url", "query", "description", "prompt"):
        if isinstance(i.get(key), str) and i[key].strip():
            v = i[key].strip().split("\n")[0]
            return v.replace(GLib.get_home_dir(), "~") if key in ("file_path", "path") else v
    if name == "Patch":
        paths = [c.get("path", "").replace(GLib.get_home_dir(), "~") for c in i.get("changes") or []]
        return ", ".join(paths[:3]) + (f" +{len(paths) - 3}" if len(paths) > 3 else "")
    if name == "TodoWrite":
        return f"{len(i.get('todos') or [])} to-dos"
    return ""


def told(item):
    """What a tool call does, as words to read: (text, whether it's code). The agent's own description of a command,
    a file by its name, else the command itself."""
    i, name = item.get("input") or {}, item.get("name", "")
    if item.get("web"):
        return web_words(item), False
    if item.get("yours"):
        return f"You ran {summary(item)}", False
    path = i.get("file_path") or i.get("path")
    if name in ("Read", "Edit", "MultiEdit", "Write") and isinstance(path, str) and path:
        return f"{'Read' if name == 'Read' else 'Wrote' if name == 'Write' else 'Edited'} {os.path.basename(path)}", False
    if name == "NotebookEdit" and isinstance(i.get("notebook_path"), str):
        return f"Edited {os.path.basename(i['notebook_path'])}", False
    if name == "Patch":
        paths = [os.path.basename(c.get("path") or "") for c in i.get("changes") or []] or [os.path.basename(f["path"]) for f in (edits.of(item) or {}).get("files", ())]
        return f"Edited {', '.join(paths[:3])}" + (f" and {len(paths) - 3} more" if len(paths) > 3 else "") if paths else "Edited files", False
    if name == "Skill" and i.get("skill"):
        return f"Skill: {i['skill']}", False
    if name == "AskUserQuestion":
        asked = [q.get("question", "") for q in i.get("questions") or [] if isinstance(q, dict)]
        return (asked[0] if asked else "Asked you"), False
    if name == "ToolSearch":
        return "Looked for a tool", False
    words = i.get("description")
    if isinstance(words, str) and words.strip():
        return words.strip().split("\n")[0], False
    if name.startswith("mcp__") and not summary(item):   # "mcp__browser__close_page"
        whose, _, tool = name[5:].removeprefix("hub__").partition("__")
        return f"{spoken(whose)}: {tool.replace('_', ' ').replace('-', ' ')}", False
    return (summary(item) or SAID.get(name) or plainly(name)), bool(summary(item)) and name in ("Bash", "Grep", "Glob")


# tools that say nothing of themselves
SAID = {"TaskStop": "Stopped what ran in the background", "KillShell": "Stopped a command", "TaskOutput": "Read a command's output",
        "BashOutput": "Read a command's output", "SendMessage": "Wrote to an agent", "ListAgents": "Looked at the agents",
        "TodoWrite": "Updated its to-dos", "EnterPlanMode": "Started a plan", "EnterWorktree": "Went to a worktree", "ExitWorktree": "Left the worktree"}


def plainly(name):
    """A tool's name as words: "CronCreate" is Cron create."""
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.replace("_", " "))
    return words[:1].upper() + words[1:].lower() if " " in words else name


def spoken(server):
    """An MCP server's name as words: "plugin_design_figma" is Figma."""
    name = server.rpartition("_")[2] if server.startswith(("plugin_", "claude_ai_")) else server
    return name[:1].upper() + name[1:].replace("-", " ").replace("_", " ")


DOING = {"Bash": ("Running a command", "Running {} commands"), "Task": ("Waiting for an agent", "Waiting for {} agents"),
         "Read": ("Reading a file", "Reading {} files"), "Edit": ("Editing a file", "Editing {} files"),
         "Grep": ("Searching the files",) * 2, "WebSearch": ("Looking on the web",) * 2, "Skill": ("Reading a skill",) * 2,
         "TodoWrite": ("Updating its to-dos",) * 2, "ToolSearch": ("Looking for a tool",) * 2}
SAME = {**dict.fromkeys(EDITS, "Edit"), "Agent": "Task", "Glob": "Grep", "WebFetch": "WebSearch"}


def doing(items, agents=0):
    """What an agent that works is at, from the chat's last items: (words, since when: 0 when that isn't known).
    agents: how many of its own work meanwhile."""
    on = []
    for i in reversed(items):
        if i["kind"] in ("user", "text", "divider"):   # (a step from before that has no result never gets one)
            break
        if i["kind"] == "tool" and i.get("result") is None:
            on.append(i)
    if not on:
        return ("Waiting for an agent" if agents == 1 else f"Waiting for {agents} agents" if agents else "Thinking"), 0
    since = min(i.get("ts") or 0 for i in on)
    if len(on) == 1 and on[0].get("web"):
        return web_words(on[0]), since
    kinds = {SAME.get(i["name"], i["name"]) for i in on}
    if len(kinds) > 1:
        return f"Running {len(on)} steps", since
    kind, given = kinds.pop(), on[0].get("input") or {}
    path = given.get("file_path") or given.get("path")
    if len(on) == 1 and kind in ("Read", "Edit") and isinstance(path, str) and path:
        return f"{'Reading' if kind == 'Read' else 'Editing'} {os.path.basename(path)}", since
    if kind in DOING:
        return DOING[kind][len(on) > 1].format(len(on)), since
    server = kind[5:].removeprefix("hub__").partition("__")[0] if kind.startswith("mcp__") else kind.partition(".")[0]   # (Codex: server.tool)
    return f"Using {spoken(server) if kind.startswith('mcp__') or '.' in kind else plainly(kind)}", since


def compacts(items):
    """Its context is being made smaller, as the chat's last item says (Codex, opencode)."""
    return bool(items) and items[-1].get("compact") == "running"


def lasted(secs):
    """A time that runs: "42s", "3m 49s", "1h 05m"."""
    return f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60:02d}s" if secs < 3600 else f"{secs // 3600}h {secs % 3600 // 60:02d}m"


def did(items):
    """A run of tool calls in words: "Ran 6 commands, read 2 files"."""
    parts, rest = [], {i["name"] for i in items}
    for names, verb, what in DID:
        mine = [i for i in items if i["name"] in names]
        if not mine:
            continue
        rest -= set(names)
        files = {(i.get("input") or {}).get("file_path") for i in mine} if what == "file" else set()
        n = len(files) if files and None not in files else len(mine)   # a file read twice is one file
        parts.append((items.index(mine[0]), f"{verb} {n} {what}{'s' * (n != 1)}" if what else verb))
    if not parts:   # only tools without words of their own
        if len(rest) == 1 and rest <= set(SAID):
            return SAID[rest.pop()]
        used = sorted({spoken(n[5:].removeprefix("hub__").partition("__")[0]) if n.startswith("mcp__") else plainly(n) for n in rest - set(SAID) or rest})
        return f"Used {', '.join(used[:2])}" + (" …" if len(used) > 2 else "")
    words = [w for _, w in sorted(parts)]
    if items[0].get("yours"):
        return f"You {words[0]}"
    words = ", ".join(words[:3]) + (" …" if len(words) > 3 else "")
    return words[:1].upper() + words[1:]


def clip(text, n=TOOL_LINES):
    lines = (text or "").rstrip("\n").split("\n")
    return "\n".join(lines[:n]) + (f"\n… {len(lines) - n} more lines" if len(lines) > n else "")


def tool_widget(item):
    """A tool call as one line (its icon, name, what it was given, how it went); a click opens what it was
    given and what came back."""
    head = box(False, 10)
    head.append(icon(GLYPH.get(item["name"], "\uf013"), "chat-tool-icon", size=14))
    words, code = told(item)
    what = label(words, "chat-tool-what", *(("code",) if code else ()), ellipsize=True)
    what.set_hexpand(False)   # (its arrow right after the words)
    head.append(what)
    status = label("", "chat-tool-status")
    head.append(status)
    body = box(True, 6)
    w = fold(head, lambda: (fill_tool(body, w.item), [body])[1], "chat-tool", opened=False)
    w.item_status, w.item_body = status, body
    update_tool(w, item)
    return w


def update_tool(w, item):
    """A tool call's widget, again for its result."""
    st = w.item_status
    w.item = item
    for c in ("running", "failed", "ok"):
        st.remove_css_class(c)
    if item.get("result") is None or item.get("background"):
        st.set_text("in the background" if item.get("background") else "running…")
        st.add_css_class("running")
    elif item.get("error"):
        st.set_text("failed")
        st.add_css_class("failed")
    else:
        st.set_text("")
    st.set_visible(bool(st.get_text()))   # (empty, it held the arrow away from the words)
    if w.item_body.get_parent():   # (not opened yet: it's filled then)
        fill_tool(w.item_body, item)


def fill_tool(body, item):
    """What a tool call was given and what came back."""
    while body.get_first_child():
        body.remove(body.get_first_child())
    if item["name"] in ("Agent", "Task") and not item.get("error"):   # words, both ways: what it was asked, what it said
        asked, said = (item.get("input") or {}).get("prompt"), item.get("result")
        for name, text in (("Asked", asked), ("Answered", said)):
            if isinstance(text, str) and text.strip():
                body.append(box(True, 4, label(name, "chat-said"), *markdown(text), classes=("chat-agent",)))
        return
    edit = item["name"] in EDITS and edits.of(item)
    if edit:
        import agentcode   # (GtkSourceView: only once there's code to show)
        body.append(agentcode.changes(edit))
    else:
        text = given_text(item, whole=not told(item)[1])
        if text:
            body.append(code_block(clip(text, 12)))
    if item.get("result") and (item.get("error") or not edit):   # an edit's "done" says nothing its diff doesn't
        body.append(code_block(clip(item["result"]), "md-code" + (" chat-error" if item.get("error") else "")))


def given_text(item, whole=False):
    """What a tool was given, as you'd read it: a command whole (unless the head already shows all of it, not `whole`),
    plain fields as "name: value" lines, anything nested as JSON."""
    given = item.get("input") or {}
    if isinstance(given.get("command"), str):
        cmd = given["command"]
        return "" if not whole and "\n" not in cmd and len(cmd) <= 90 else cmd
    if all(isinstance(v, (str, int, float, bool)) and "\n" not in str(v) for v in given.values()):
        return "\n".join(f"{k}: {v}" for k, v in given.items())
    return json.dumps(given, indent=2, ensure_ascii=False)


FOLD_MS = 200
folding = lambda on: None   # the window's: told as a fold starts to move (True) and when it's done (False)
open_file = lambda path: None   # the window's: a file the agent changed, in the files column


class PlanRow(Gtk.Box):
    """A plan it made, where it handed it in: its name and what became of it; a click opens it beside the chat."""
    open_plan = staticmethod(lambda _text: None)   # the window's

    def __init__(self, item):
        super().__init__(css_classes=["chat-row", "chat-plan-row"])
        text, state = item.get("text", ""), item.get("state")
        name = label(plans.title(text) if text.strip() else "Writing a plan\u2026", "chat-plan-name", ellipsize=True)
        said = {"approved": "Approved", "changes": "Sent back", "waiting": "Ready to review"}.get(state, "")
        name.set_hexpand(True)
        b = Gtk.Button(child=box(False, 10, icon("\uf15c", "chat-tool-icon", size=15), label("Plan", "chat-plan-kind"), name,
                                 label(said, "plan-state", f"plan-{state}")), css_classes=["flat", "chat-plan"], hexpand=True,
                       tooltip_text="Open the plan")
        b.set_sensitive(bool(text.strip()))
        b.connect("clicked", lambda *_: self.open_plan(text))
        if text.strip():
            readable(name, lambda: b.emit("clicked"))
        self.append(b)


class Slide(Gtk.Revealer):
    """What a fold opens: it slides out from under its head and back. Closed it's hidden: a Revealer that's only
    closed still took its child's height (a folded plan was 3000 px)."""

    def __init__(self, child):
        super().__init__(transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN, transition_duration=FOLD_MS, child=child,
                         reveal_child=False, visible=False)
        self.moving = False
        self.connect("notify::child-revealed", self.done)

    def open(self, on):
        if on == self.get_reveal_child():
            return
        if not self.moving and self.get_parent() and self.get_parent().get_mapped():   # (not while the chat is being made)
            self.moving = True
            folding(True)
        if on:
            self.set_visible(True)
        self.set_reveal_child(on)

    def done(self, *_):
        if not self.get_reveal_child():
            self.set_visible(False)
        if self.moving:
            self.moving = False
            folding(False)


def turn(widget, on):
    """The head's arrow turns (the style sheet's .open)."""
    (widget.add_css_class if on else widget.remove_css_class)("open")


def fold(head, children, cls, opened=False):
    """A head that opens and closes what's under it (a click on it). children: widgets, or what makes them as it's first
    opened."""
    caret = icon("\uf054", "chat-caret", size=11)
    row = box(False, 6, head, caret, classes=("chat-fold-head",))
    head.set_hexpand(False)   # (set, so that nothing in it makes it wide)
    inside = box(True, 6, *(() if callable(children) else children), classes=("chat-fold-body",))
    body = Slide(inside)
    outer = box(True, 0, row, body, classes=("chat-row", cls))

    def open_(on):
        if on and callable(children) and not inside.get_first_child():
            for w in children():
                inside.append(w)
        body.open(on)
        turn(caret, on)
    outer.open, outer.head = open_, row
    click = Gtk.GestureClick()
    toggle = lambda *_: open_(not body.get_reveal_child())
    click.connect("released", toggle)
    row.add_controller(click)
    readable_all(head, toggle)
    row.set_cursor_from_name("pointer")
    open_(opened)
    return outer


class Clamp(Gtk.Widget):
    """Its child at most `most` px wide, centred in whatever room it has (T3 Code's reading column): long
    lines stay readable on a wide screen. One child; Adwaita's AdwClamp without loading Adwaita."""

    def __init__(self, child, most, least=None):
        """least: it never asks for more than this; a child that can't get as narrow is cut at its end."""
        super().__init__(hexpand=True, vexpand=child.get_vexpand())
        self.child, self.most, self.least = child, most, least
        if least is not None:
            self.set_overflow(Gtk.Overflow.HIDDEN)
        child.set_parent(self)
        self.set_visible(child.get_visible())   # hidden with its child (the composer on the real screen)
        child.connect("notify::visible", lambda c, _p: self.set_visible(c.get_visible()))

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            low, nat, _, _ = self.child.measure(orientation, -1)
            low = low if self.least is None else min(low, self.least)
            return low, max(low, min(nat, self.most)), -1, -1
        # asked without a width, the column's own: a wrapped text on its own answers for its narrowest, a letter a line, and
        # a permission's long command made the window 8000 px tall (the box to write in far under the screen's edge)
        width = max(min(for_size, self.most) if for_size >= 0 else self.most, self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        low, nat, _, _ = self.child.measure(orientation, width)
        return low, nat, -1, -1

    def do_size_allocate(self, width, height, baseline):
        w = max(min(width, self.most), self.child.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        at = Graphene.Point()
        at.x, at.y = max(0, (width - w) // 2), 0   # (one that can't get as narrow is cut at its end, not its start)
        self.child.allocate(w, height, baseline, Gsk.Transform.new().translate(at))

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_dispose(self):
        if self.child:
            self.child.unparent()
            self.child = None


class Sweep:
    """A selection across the texts of the chat (or of a card, a plan: Texts). Each paragraph, list item and table cell is a
    label, and GTK selects in one at a time: a drag that stays in one is left to it; as soon as it reaches another, this takes
    over: it says what's selected (drawn by its Column or Texts), scrolls at the view's edges, and hands it out to Ctrl+C and
    the middle click."""
    EDGE = 28   # px from the view's top and bottom where a drag scrolls

    def __init__(self, chat):
        self.holder, self.parts = chat.weak_ref(), []   # (weak: a card goes, and its own controller holds this)  parts: [(label, from, to)], in bytes of its text
        self.start = self.on = self.at = None   # the press: (label, byte, x, y, on a text); sweeping; the pointer, in the window
        self.tick, self.mine = 0, None   # mine: what the middle click was given
        raw = Gtk.EventControllerLegacy(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        raw.connect("event", self.event)
        chat.add_controller(raw)
        self.primary = Gdk.Display.get_default().get_primary_clipboard()
        hears = []   # (only while it's there: the clipboard outlives every card)
        chat.connect("realize", lambda *_: hears.append(self.primary.connect("changed", self.claimed)))
        chat.connect("unrealize", lambda *_: hears and self.primary.disconnect(hears.pop()))

    chat = property(lambda self: self.holder())

    def claimed(self, clip):
        """Something else was selected, here or in another window: this isn't the selection any more (as GTK's texts do)."""
        if self.parts and not self.start and clip.get_content() is not self.mine:
            self.clear()

    def clear(self):
        self.start = self.on = None
        if self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0
        if self.parts:
            self.parts = []
            self.chat.queue_draw()

    def event(self, c, _e):
        e = c.get_current_event()   # (PyGObject hands the signal's own over as None)
        kind = e.get_event_type() if e else None
        if kind == Gdk.EventType.BUTTON_PRESS and e.get_button() == 1:
            had = any(a != b for _w, a, b in self.parts)
            self.clear()
            self.at = e.get_position()[1:]
            x, y = self.here()
            w, on = self.chat.pick(x, y, Gtk.PickFlags.DEFAULT), False
            while w and w is not self.chat:
                if isinstance(w, (Gtk.Button, Gtk.TextView, Gtk.Scrollbar)) and not (on and w.has_css_class("ask-option")):   # its own press
                    return False
                if isinstance(w, Gtk.Label) and w.get_selectable():
                    on, w.swept = True, had   # (a click that only takes a selection away does nothing else)
                w = w.get_parent()
            spot = self.spot(x, y)
            self.start = spot and (*spot, x, y, on)
        elif kind == Gdk.EventType.MOTION_NOTIFY and self.start:
            if not e.get_modifier_state() & Gdk.ModifierType.BUTTON1_MASK:   # (let go where this didn't hear of it)
                self.start = None
                return False
            self.at = e.get_position()[1:]
            return self.moved()
        elif kind == Gdk.EventType.BUTTON_RELEASE and e.get_button() == 1 and self.start:
            swept, self.start, self.on = self.on, None, None
            if self.tick:
                GLib.source_remove(self.tick)
                self.tick = 0
            if swept and self.parts:
                self.mine = Gdk.ContentProvider.new_for_value(self.text())
                self.primary.set_content(self.mine)
        return False

    def here(self):
        """The pointer on the chat: worked out anew, as the chat scrolls under it."""
        root = self.chat.get_root()
        dx, dy = root.get_surface_transform()
        p = Graphene.Point()
        p.x, p.y = self.at[0] - dx, self.at[1] - dy
        ok, at = root.compute_point(self.chat, p)
        return (at.x, at.y) if ok else (0, 0)

    def moved(self):
        x, y = self.here()
        spot = self.spot(x, y)
        if not spot:
            return False
        first, byte, x0, y0, on = self.start
        if not self.on:
            if spot[0] is first and on or abs(x - x0) + abs(y - y0) < 6:
                return False   # in one text: its own
            self.on = first.swept = True
            for ctl in list(first.observe_controllers()):   # it lets go of the drag
                if isinstance(ctl, Gtk.Gesture):
                    ctl.reset()
            first.select_region(0, 0)
        if not first.is_ancestor(self.chat):   # its message was drawn anew meanwhile
            self.clear()
            return False
        self.parts = self.between((first, byte), spot)
        self.chat.queue_draw()
        if not self.tick and self.edge():
            self.tick = GLib.timeout_add(16, self.roll)
        return True

    def edge(self):
        """How far past the view's edge (or near it) the pointer is: px to scroll by."""
        adj, y = self.chat.adj, self.here()[1]
        if not adj:
            return 0
        top = adj.get_value()
        over = min(0, y - top - self.EDGE) or max(0, y - top - adj.get_page_size() + self.EDGE)
        return max(-30, min(30, over / 3))

    def roll(self):
        by, adj = self.edge() if self.on else 0, self.chat.adj
        was = adj.get_value()
        if by:
            adj.set_value(was + by)
        if not by or adj.get_value() == was:
            self.tick = 0
            return False
        self.moved()
        return True

    # ---- which texts, and where in them ----
    @classmethod
    def texts(cls, w):
        """The texts in w that can be selected and are seen, in reading order."""
        if isinstance(w, Gtk.Label):
            return [w] if w.get_selectable() and w.get_mapped() and w.get_text() else []
        if not w.get_mapped() or isinstance(w, (Gtk.Button, Gtk.TextView)) and not w.has_css_class("ask-option"):   # (a choice is read too)
            return []
        return [t for c in children_of(w) for t in cls.texts(c)]

    def bounds(self, w):
        ok, b = w.compute_bounds(self.chat)
        return (b.get_x(), b.get_y(), b.get_x() + b.get_width(), b.get_y() + b.get_height()) if ok else (0, 0, 0, 0)

    def spot(self, x, y):
        """(the text nearest to that point, the byte there)"""
        rows, best = self.chat.rows, None
        n = bisect.bisect_left(rows, y, key=lambda r: self.bounds(r)[3])
        for near in (rows[n:n + 1], rows[max(0, n - 3):n + 4]):   # (that row, or one with no words: those around it)
            for w in (t for r in near for t in self.texts(r)):
                a, b, c, d = self.bounds(w)
                far = max(b - y, 0, y - d), max(a - x, 0, x - c)
                if best is None or far < best[0]:
                    best = far, w, a, b, d
            if best:
                break
        if not best:
            return None
        _far, w, a, b, d = best
        layout = w.get_layout()
        left, top = w.get_layout_offsets()
        said = layout.get_text().encode()
        if y < b or y > d:
            return w, 0 if y < b else len(said)
        ok, at = w.compute_point(self.chat, Graphene.Point())   # (its own corner: the bounds have its margins' round)
        px, py = (x - at.x, y - at.y) if ok else (x - a, y - b)
        _in, i, after = layout.xy_to_index(int((px - left) * Pango.SCALE), int((py - top) * Pango.SCALE))
        return w, i + len(said[i:].decode()[:after].encode())

    def between(self, one, two):
        rows = self.chat.rows
        row = lambda w: next((n for n, r in enumerate(rows) if w is r or w.is_ancestor(r)), 0)
        a, b = sorted((row(one[0]), row(two[0])))
        them = [t for r in rows[a:b + 1] for t in self.texts(r)]
        if one[0] not in them or two[0] not in them:
            return []
        (i, x), (j, y) = sorted(((them.index(w), at) for w, at in (one, two)))
        return [(w, x if n == i else 0, y if n == j else len(w.get_layout().get_text().encode()))
                for n, w in enumerate(them[i:j + 1], i)]

    def text(self):
        """What's selected, as you'd write it: list marks, a table's cells with tabs, an empty line between paragraphs."""
        def inside(w, cls):
            while w and w is not self.chat and not w.has_css_class(cls):
                w = w.get_parent()
            return w if w is not self.chat else None
        out, last = "", None
        for w, a, b in self.parts:
            if not w.is_ancestor(self.chat):
                continue
            said, item = w.get_layout().get_text().encode()[a:b].decode(errors="ignore"), inside(w, "md-item")
            if not said:
                continue
            if last:
                was, now = self.bounds(last), self.bounds(w)
                level = min(was[3], now[3]) - max(was[1], now[1]) > min(was[3] - was[1], now[3] - now[1]) / 2
                grid, rows = inside(w, "md-table"), inside(w, "md-list")
                if grid and grid is inside(last, "md-table"):
                    out += "\t" if grid.query_child(w)[1] == grid.query_child(last)[1] else "\n"
                else:
                    one = rows and rows is inside(last, "md-list") or item and inside(last, "md-item") or (choice := inside(w, "ask-option")) and choice is inside(last, "ask-option") \
                        or (given := inside(w, "ask-fields")) and given is inside(last, "ask-fields")
                    out += " " if level else "\n" if one else "\n\n"
            if item and not a:
                out += "  " * round(item.get_margin_start() / 18) + item.get_first_child().get_text() + " "
            out, last = out + said, w
        return out

    def draw(self, snap, top, foot):
        """Over the texts, those between top and foot."""
        self.tinted(snap, self.parts, "#6b8fe0", .35, top, foot)

    def tinted(self, snap, parts, colour, alpha, top, foot):
        tint = Gdk.RGBA()
        tint.parse(recolor(colour))
        tint.alpha = alpha
        for w, a, b in parts:
            if a == b or not w.is_ancestor(self.chat) or not w.get_mapped():
                continue
            _x, y0, _x1, y1 = self.bounds(w)
            ok, at = w.compute_point(self.chat, Graphene.Point())
            if not ok or y1 < top or y0 > foot:
                continue
            box = w.get_parent()
            while box is not self.chat and not isinstance(box, Gtk.ScrolledWindow):   # (one that scrolls in it: no further than it shows)
                box = box.get_parent()
            inner = box is not self.chat
            if inner:
                snap.push_clip(box.compute_bounds(self.chat)[1])
            left, over = w.get_layout_offsets()
            it = w.get_layout().get_iter()
            while True:
                line, (_ink, log) = it.get_line_readonly(), it.get_line_extents()
                i, j = max(a, line.start_index), min(b, line.start_index + line.length)
                if i < j:
                    x0, x1 = sorted(line.index_to_x(n, False) / Pango.SCALE for n in (i, j))
                    snap.append_color(tint, Graphene.Rect().init(
                        at.x + left + log.x / Pango.SCALE + x0, at.y + over + log.y / Pango.SCALE, x1 - x0, log.height / Pango.SCALE))
                if not it.next_line():
                    break
            if inner:
                snap.pop()


class Texts(Gtk.Box):
    """A card's or a page's texts, one under the other: a drag selects across them, as in the chat."""
    __gtype_name__ = "ChatTexts"

    def __init__(self, spacing=0, classes=()):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, css_classes=list(classes))
        self.adj = None   # what it scrolls in, if it does
        self.over = None   # over(snapshot): what else is drawn on them (a caret: agentpen.py)
        self.sweep = Sweep(self)

    rows = property(lambda self: [w for w in children_of(self) if w.get_visible()])

    def remove(self, w):
        self.sweep.clear()
        Gtk.Box.remove(self, w)

    def do_snapshot(self, snap):
        Gtk.Box.do_snapshot(self, snap)
        self.sweep.draw(snap, 0, self.get_height())
        if self.over:
            self.over(snap)


_going = []   # rows that left a chat for good, waiting to be freed


def free(w):
    """A row that won't be shown again, its memory given back: its handlers hold it and it holds them, which Python can't see
    through GTK, so every chat closed left 1 to 2 MB behind. A second later (what still moves in it is done), one between frames."""
    def one():
        w = _going.pop(0)
        if not w.get_parent():
            tree = [w]
            for x in tree:   # (it grows as it's read)
                tree += [c for c in children_of(x) if not isinstance(c, (Gtk.Range, Gtk.Scrollbar))]   # (GTK's own parts: its to free)
            for x in tree:
                for c in list(x.observe_controllers()):
                    x.remove_controller(c)
            for x in tree:
                x.run_dispose()
        return bool(_going)
    _going.append(w)
    if len(_going) == 1:
        GLib.timeout_add(1000, lambda: GLib.idle_add(one, priority=GLib.PRIORITY_LOW) and False)


class Column(Gtk.Grid):
    """The chat's items, one under the other. Only those in view and a bit either side are drawn: GTK draws all that
    scrolls, out of view too, and a long conversation took 60 ms and more for every frame of a scroll.
    A grid, for its numbered rows: an older message is GTK's last child, shown first. Put before the others it had GTK
    style every one of them again (0.35 ms each: a long thread stood still as earlier messages came)."""
    __gtype_name__ = "ChatColumn"
    MORE = 320   # px drawn past each edge of the view: little, so what comes in is made a row at a time

    def __init__(self):
        super().__init__(css_classes=["chat"])
        self.adj, self.drawn = None, (0, 0)
        self.rows, self.low, self.head = [], 0, None   # as shown; the first one's number in the grid; what's over them all
        self.sweep = Sweep(self)
        self.finding, self.found, self.pointed = None, {}, (None, 0)   # Ctrl+F (agentfind.py): what's looked for; row -> its matches; the one gone to

    def put(self, w, n):
        w.set_hexpand(True)
        self.attach(w, 0, n, 1, 1)

    def last(self):
        return self.rows[-1] if self.rows else None

    def append(self, w):
        self.rows.append(w)
        self.put(w, self.low + len(self.rows) - 1)

    def prepend(self, w):
        self.low -= 1
        self.rows.insert(0, w)
        self.set_head(self.head)
        self.put(w, self.low)

    def swap(self, was, w):
        """w in the place of was."""
        n = self.rows.index(was)
        self.rows[n] = w
        self.found.pop(was, None)
        if self.pointed[0] is was:
            self.pointed = w, self.pointed[1]
        self.remove(was)
        free(was)
        self.put(w, self.low + n)

    def pop(self, w):
        """One of the last rows goes."""
        n = self.rows.index(w)
        for after in self.rows[n:]:
            self.remove(after)
        del self.rows[n]
        for at in range(n, len(self.rows)):
            self.put(self.rows[at], self.low + at)
        self.found.pop(w, None)

    def drop(self, count):
        """The first `count` rows go."""
        for w in self.rows[:count]:
            self.remove(w)
            free(w)
            self.found.pop(w, None)
        del self.rows[:count]
        self.low += count
        self.set_head(self.head)

    def set_head(self, w):
        if self.head:
            self.remove(self.head)
        self.head = w
        if w:
            self.put(w, self.low - 1)

    def clear(self):
        self.sweep.clear()
        self.set_head(None)
        self.drop(len(self.rows))
        self.low = 0

    # ---- words found (agentfind.py) ----
    def find(self, pattern):
        self.finding, self.found, self.pointed = pattern, {}, (None, 0)
        self.queue_draw()

    def point(self, w, n):
        self.pointed = w, n
        self.queue_draw()

    def matches(self, w):
        """[(label, from, to)] in a message's row, in bytes; looked for once, when it's first drawn or gone to."""
        if w not in self.found:
            out = self.found[w] = []
            if self.finding and (isinstance(w, Mine) or w.has_css_class("chat-answer")):
                for t in Sweep.texts(w):
                    text = t.get_layout().get_text()
                    out += [(t, len(text[:m.start()].encode()), len(text[:m.end()].encode())) for m in self.finding.finditer(text)]
        return self.found[w]

    def place_of(self, w, n):
        """(y, height) of its nth match; of the row's top without one (what matched isn't on show)."""
        found = self.matches(w)
        if not found:
            return w.compute_bounds(self)[1].get_y(), 0
        t, a, _b = found[n]
        at = t.compute_point(self, Graphene.Point())[1]
        spot = t.get_layout().index_to_pos(a)
        return at.y + t.get_layout_offsets()[1] + spot.y / Pango.SCALE, spot.height / Pango.SCALE

    def follow(self, adj):
        self.adj = adj
        self.hears = [adj.connect(signal, self.moved) for signal in ("value-changed", "changed")]

    def end(self):
        """It won't be shown again (it's out of the window): what it follows outlives it."""
        for h in self.hears:
            self.adj.disconnect(h)
        self.clear()
        free(self)

    def moved(self, adj):
        top, page = adj.get_value(), adj.get_page_size()
        near = self.MORE / 2
        if top - near < self.drawn[0] and self.drawn[0] > 0 or top + page + near > self.drawn[1] and self.drawn[1] < adj.get_upper():
            self.queue_draw()

    def do_snapshot(self, snap):
        top, page = self.adj.get_value(), self.adj.get_page_size()
        self.drawn = top - self.MORE, top + page + self.MORE

        def foot(w):
            ok, at = w.compute_bounds(self)
            return at.get_y() + at.get_height() if ok else 0
        if self.head and foot(self.head) >= self.drawn[0]:
            self.snapshot_child(self.head, snap)
        for n in range(bisect.bisect_left(self.rows, self.drawn[0], key=foot), len(self.rows)):
            w = self.rows[n]
            ok, at = w.compute_bounds(self)
            if ok and at.get_y() > self.drawn[1]:
                break
            self.snapshot_child(w, snap)
            if self.finding and (found := self.matches(w)):
                on = self.pointed[1] if w is self.pointed[0] else -1
                self.sweep.tinted(snap, found[:max(0, on)] + found[on + 1:], "#e0af68", .3, *self.drawn)
                if 0 <= on < len(found):
                    self.sweep.tinted(snap, found[on:on + 1], "#e0af68", .65, *self.drawn)
        self.sweep.draw(snap, *self.drawn)


class Rail(Gtk.Box):
    """T3 Code's minimap, at the chat's left edge: a dash for each message of yours, lit while it or its answer is in
    view. Pointed at, it's longer, and a card says what was asked and answered; a click goes there. Over and under
    the dashes, while you point there: the message before and the next one."""
    GAP, LEAST = 8, 5         # px from a dash to the next; closer than LEAST they'd merge: neighbours share one
    NEAR = 1, .667, .417, .333   # how much of its length a dash has, by how far away you point
    ROOM = 118                # px kept free over and under it: a card at either end fits
    OUT = 6                   # px the arrows begin left of the dashes: centred on them
    ABOVE = 28                # px over a message gone to: clear of the edge's fade

    def __init__(self, view, glide, over, column):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-rail"], visible=False)
        self.view, self.glide, self.adj = view, glide, glide.adj
        self.column = column   # the chat's widest, and its own margin: the dashes stay inside what's left of it
        self.margin, self.LONG = 48, 24
        self.turns, self.tops, self.at, self.old = [], None, None, True
        self.before = button("", lambda: self.step(-1), "flat", "chat-rail-step", tooltip="Previous message", icon="\uf077")
        self.after = button("", lambda: self.step(1), "flat", "chat-rail-step", tooltip="Next message", icon="\uf078")
        self.marks = Marks(self)
        for w in (self.before, self.marks, self.after):
            self.append(w)
        for b in (self.before, self.after):
            b.set_halign(Gtk.Align.START)
        self.marks.set_margin_start(self.OUT)
        self.asked = label("", "chat-peek-asked", ellipsize=True)
        self.said = label("", "chat-peek-said", wrap=True)
        self.said.set_lines(3)
        self.said.set_ellipsize(Pango.EllipsizeMode.END)
        self.card = box(True, 4, self.asked, self.said, classes=("chat-peek",))
        self.card.set_can_target(False)
        self.card_at = 0
        over.add_overlay(self)
        over.add_overlay(self.card)
        over.connect("get-child-position", self.place)
        for w in (self.asked, self.said):
            w.set_max_width_chars(1)   # (as wide as the card, whatever they say)
            w.set_hexpand(True)
        self.adj.connect("value-changed", lambda *_: self.marks.queue_draw())
        self.adj.connect("changed", self.moved)
        move = Gtk.EventControllerMotion()
        move.connect("motion", lambda _c, _x, y: self.point(self.turn_at(y)))
        move.connect("leave", lambda *_: self.point(None))
        self.marks.add_controller(move)
        click = Gtk.GestureClick()
        click.connect("released", lambda _g, _n, _x, y: self.go(self.turn_at(y)))
        self.marks.add_controller(click)
        self.marks.set_cursor_from_name("pointer")
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", self.wheel)   # the chat scrolls under the pointer here too
        self.add_controller(wheel)

    def place(self, over, w, at):
        """The dashes: 32 px in, closer to the edge where the chat leaves less; the card beside the one pointed at."""
        if w not in (self, self.card):
            return False
        wide, high = over.get_width(), over.get_height()
        left = min(32, max(0, wide - self.column) // 2 + self.margin - self.LONG - 3)
        if w is self:
            at.x, at.width = left - self.OUT, self.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
            low, nat = self.measure(Gtk.Orientation.VERTICAL, -1)[:2]
            at.height = max(low, min(nat, high - 2 * self.ROOM))
            at.y = (high - at.height) // 2
        else:
            at.x, at.width = left + self.LONG + 8, 320
            at.height = w.measure(Gtk.Orientation.VERTICAL, 320)[1]
            at.y = round(min(max(8, self.card_at - at.height / 2), max(8, high - at.height - 8)))
        return True

    def changed(self):
        """The chat has other items: the dashes are made anew as it's next drawn."""
        self.old = True
        items = self.view.all_items
        self.turns = [n for n, i in enumerate(items) if i["kind"] == "user" and i["id"] in self.view.items]
        self.set_visible(len(self.turns) > 1)
        self.marks.queue_resize()

    def moved(self, *_):
        self.tops = None
        self.marks.queue_draw()

    def places(self):
        """Where each of them begins in the chat."""
        if self.tops is None or self.old:
            self.old = False
            self.tops = []
            for n in self.turns:
                w = self.view.items.get(self.view.all_items[n]["id"])
                ok, at = w.compute_bounds(self.view.chat) if w else (False, None)
                self.tops.append(at.get_y() if ok else 0)
        return self.tops

    def turn_at(self, y):
        n, high = len(self.turns), self.marks.get_height()
        return min(n - 1, max(0, round((y - Marks.EDGE) / max(1, high - 2 * Marks.EDGE) * (n - 1)))) if n else None

    def go(self, i):
        if i is not None and i < len(self.turns):
            self.glide.to(self.places()[i] - self.ABOVE)

    def step(self, way):
        tops, at = self.places(), self.glide.going() + self.ABOVE
        there = [i for i, y in enumerate(tops) if (y < at - 2 if way < 0 else y > at + 2)]
        if there:
            self.go(there[-1] if way < 0 else there[0])

    def wheel(self, ctl, dx, dy):
        if not self.glide.wheel(ctl, dx, dy):
            step = self.adj.get_page_size() ** (2 / 3) if ctl.get_unit() == Gdk.ScrollUnit.WHEEL else 1
            self.adj.set_value(self.adj.get_value() + dy * step)
        return True

    def point(self, i):
        if i == self.at:
            return
        self.at = i
        self.marks.queue_draw()
        if i is None or i >= len(self.turns):
            return self.card.remove_css_class("on")
        items, n = self.view.all_items, self.turns[i]
        till = self.turns[i + 1] if i + 1 < len(self.turns) else len(items)
        said = next((x["text"] for x in reversed(items[n + 1:till]) if x["kind"] == "text" and x["text"].strip()), "")
        self.asked.set_text(plain(NUMBERED.sub("", place_images(items[n]["text"])[1])) or "A picture")
        self.said.set_text(plain(said))
        self.said.set_visible(bool(said))
        ok, at = self.marks.compute_point(self.card.get_parent(), Graphene.Point().init(0, self.marks.y(self.marks.mark(i))))
        self.card_at = at.y if ok else 0
        self.card.queue_allocate()
        self.card.get_parent().queue_allocate()
        self.card.add_css_class("on")


class Marks(Gtk.Widget):
    """The rail's dashes, drawn; each goes to its new length and light over MS."""
    __gtype_name__ = "ChatMarks"
    EDGE, THICK, MS = 5, 2, 150

    def __init__(self, rail):
        super().__init__(vexpand=True, css_classes=["chat-marks"])
        self.rail, self.now, self.tick, self.then = rail, [], 0, 0
        self.round = themelib.style() != themelib.TERMINAL
        self.eased = animations_on()

    def do_measure(self, orientation, _for):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return self.rail.LONG, self.rail.LONG, -1, -1
        nat = max(0, len(self.rail.turns) - 1) * self.rail.GAP + 2 * self.EDGE
        return min(nat, 64), nat, -1, -1

    def count(self):
        room = self.get_height() - 2 * self.EDGE
        return min(len(self.rail.turns), max(2, int(room // self.rail.LEAST) + 1))

    def mark(self, i):
        """The dash a turn is on."""
        n, m = len(self.rail.turns), self.count()
        return i if m >= n else round(i / (n - 1) * (m - 1))

    def y(self, k):
        return self.EDGE + k / max(1, self.count() - 1) * (self.get_height() - 2 * self.EDGE)

    def goals(self):
        """[(length, light)] of each dash as things are."""
        rail, adj = self.rail, self.rail.adj
        tops, top = rail.places(), adj.get_value()
        foot, m = top + adj.get_page_size(), self.count()
        lit = set()
        for i, y in enumerate(tops):
            if y < foot and (i + 1 == len(tops) or tops[i + 1] > top):
                lit.add(self.mark(i))
        at = None if rail.at is None or rail.at >= len(tops) else self.mark(rail.at)
        return [(rail.LONG * rail.NEAR[min(3, abs(k - at)) if at is not None else 3],
                 .56 if k in lit else .5 if k == at else .15) for k in range(m)]

    def do_snapshot(self, snap):
        if len(self.rail.turns) < 2:
            return
        goals, clock = self.goals(), self.get_frame_clock()
        time = clock.get_frame_time() / 1000
        share = 1 - math.exp(-min(50, time - self.then) / (self.MS / 4)) if self.tick else 0
        self.then = time
        if len(goals) != len(self.now) or not self.eased:
            self.now = goals
        moving = False
        for k, (goal, was) in enumerate(zip(goals, self.now)):
            new = tuple(g if abs(g - w) < e else w + (g - w) * share for g, w, e in zip(goal, was, (.3, .02)))
            moving |= new != goal
            self.now[k] = new
        ink = self.get_color()
        for k, (long, light) in enumerate(self.now):
            r = Graphene.Rect().init(0, round(self.y(k)) - self.THICK / 2, long, self.THICK)
            c = ink.copy()
            c.alpha = ink.alpha * light
            if self.round:
                shape = Gsk.RoundedRect()
                shape.init_from_rect(r, self.THICK / 2)
                snap.push_rounded_clip(shape)
            snap.append_color(c, r)
            if self.round:
                snap.pop()
        if moving and not self.tick:
            self.tick = self.add_tick_callback(self.again)
        elif not moving and self.tick:
            self.remove_tick_callback(self.tick)
            self.tick = 0

    def again(self, *_):
        self.queue_draw()
        return True


def plain(text, most=600):
    """An answer's first words without their Markdown, on one line."""
    text = re.sub(r"^\s*(```.*|#{1,6}\s+|>\s?|[-*+]\s+|\|?[\s:|-]+\|[\s:|-]*$)", "", text[:most], flags=re.M)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    return " ".join(re.sub(r"\*\*|__|`|~~|(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", text).replace("|", " ").split())


class Steps(Gtk.Box):
    """A run of the agent's steps between two things it said (tool calls, thoughts) as one folded line: what was
    done in words, and its newest step ("Ran 8 commands, read 1 file   Read the Ports panel"); a single step is
    its own words. A click opens them."""

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-row", "chat-steps"])
        self.first = None   # (the first of them: yours and the agent's aren't told together)
        self.all, self.items, self.rows = [], [], None   # its steps; the tool calls of them; their widgets, once opened
        self.mark = box(False, 0, classes=("chat-tool-icon",))
        self.caret = icon("\uf054", "chat-caret", size=11)
        self.what = label("", "chat-steps-what", ellipsize=True)   # (a long one kept the chat from getting narrower)
        self.what.set_hexpand(False)
        self.latest = label("", "chat-tool-what", ellipsize=True)
        self.latest.set_hexpand(False)
        self.state = label("", "chat-steps-state")   # closed, it still says a step runs or failed
        self.head = box(False, 10, self.mark, self.what, self.latest, self.state, self.caret, classes=("chat-fold-head",))
        self.body = box(True, 2, classes=("chat-fold-body",))
        self.append(self.head)
        self.slide = Slide(self.body)
        self.append(self.slide)
        self.changes = None   # the files they changed, with the code (agentcode.Changes), once there are any
        click = Gtk.GestureClick()
        toggle = lambda *_: self.open(not self.slide.get_reveal_child())
        click.connect("released", toggle)
        self.head.add_controller(click)
        for w in (self.what, self.latest, self.state):
            readable(w, toggle)
        self.head.set_cursor_from_name("pointer")

    def takes(self, item):
        return not item.get("web") and bool((self.first or item).get("yours")) == bool(item.get("yours"))

    def open(self, on):
        if on and self.rows is None:   # made when first opened: closed, a long run costs one line
            self.rows = {}
            for item in self.all:
                self.row(item)
        self.slide.open(on)
        turn(self.caret, on)
        turn(self.latest, on)   # (it fades: open, the steps say it; its room stays, so nothing moves)

    def opened(self):
        return self.slide.get_reveal_child()

    def row(self, item):
        self.rows[item["id"]] = w = item_widget(item)
        self.body.append(w)
        self.alone()

    def alone(self):
        """A single step is what the line above already says: opened, it shows what's in it, not its name again."""
        for w in self.rows.values():
            if hasattr(w, "head"):
                one = len(self.rows) == 1
                if one:
                    w.open(True)
                w.head.set_visible(not one)

    def add(self, *items):
        """More steps at its end."""
        self.first = self.first or next(iter(items), None)
        for item in items:
            self.all.append(item)
            if item["kind"] == "tool":
                self.items.append(item)
            if self.rows is not None:
                self.row(item)
        self.coded(items)
        self.paint()

    @staticmethod
    def wrote(item):
        """What a step changed in files: one that's done, and went well. Yours aren't the agent's."""
        done = item["kind"] == "tool" and item.get("result") is not None and not item.get("error") and not item.get("yours")
        return edits.of(item) if done else None

    def coded(self, items):
        """The code those of its steps wrote, under the line."""
        if any(self.wrote(i) for i in items):
            if self.changes is None:
                import agentcode
                self.changes = agentcode.Changes()
                self.append(self.changes)
            self.changes.take([e for e in map(self.wrote, self.items) if e])

    def update(self, item):
        """One of them again, for its result."""
        for had in (self.all, self.items):
            n = next((n for n in range(len(had) - 1, -1, -1) if had[n]["id"] == item["id"]), None)
            if n is not None:
                had[n] = item
        if self.rows and item["id"] in self.rows:
            update_tool(self.rows[item["id"]], item)
        self.coded([item])
        self.paint()

    def paint(self):
        running = any(i.get("result") is None for i in self.items)
        behind = not running and any(i.get("background") for i in self.items)
        failed = sum(i.get("result") is not None and bool(i.get("error")) for i in self.items)
        self.state.set_text("running\u2026" if running else "in the background" if behind else "" if not failed else "failed" if len(self.items) == 1 else f"{failed} failed")
        self.state.set_visible(running or behind or bool(failed))
        (self.state.add_css_class if failed and not running and not behind else self.state.remove_css_class)("failed")
        self.latest.set_visible(False)
        if not self.items:
            show_icon(self.mark, "\U000f0369", size=14)
            return self.what.set_text("Thought")
        words, code = told(self.items[-1])
        one = len(self.items) == 1
        self.what.set_text(words if one else did(self.items))
        self.what.set_width_chars(-1 if one else 12)
        (self.what.add_css_class if one and code else self.what.remove_css_class)("code")
        self.latest.set_text("" if one or words.lower() in self.what.get_text().lower() else words)
        self.latest.set_visible(bool(self.latest.get_text()))
        (self.latest.add_css_class if code else self.latest.remove_css_class)("code")
        # only edits that went well: the files under it say all that the line would
        told_ = self.changes and self.changes.get_visible() and len(self.items) == len(self.all) and all(
            i["name"] in EDITS and self.wrote(i) for i in self.items)
        self.head.set_visible(not told_ or self.opened())
        names = [i["name"] for i in self.items]
        show_icon(self.mark, GLYPH.get(max(names, key=names.count), "\uf013"), size=14)   # what it mostly did


def keyed(text, key, fn, *classes):
    """A button that says its key."""
    b = Gtk.Button(child=box(False, 8, label(text), label(key, "ask-key")), css_classes=list(classes))
    b.connect("clicked", lambda *_: fn())
    return b


# ---- an agent's question ----------------------------------------------------------------------------
READ_MS = 500
TURN_MS = 180   # one question turning into the next in its card, and the card going
LONG_LINES, LONG_CHARS = 12, 900   # more than that of a command scrolls
GO_ON_MS = 200   # a choice is seen lit before the next question comes


def reveal(text):
    """text with what can't be seen in it shown as its code: control and direction-changing characters, zero-width ones
    and odd spaces can make a command read as another one."""
    return "".join(c if c in " \n\t" or unicodedata.category(c) not in ("Cc", "Cf", "Co", "Cs", "Zl", "Zp", "Zs")
                   else f"\u27e8U+{ord(c):04X}\u27e9" for c in text)


def whole(w, lines, chars):
    """A question's text, all of it: past a dozen lines it scrolls, and says how long it is."""
    if lines <= LONG_LINES and chars <= LONG_CHARS:
        return w
    scroll = gliding(Gtk.ScrolledWindow(child=w, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                        max_content_height=260, overlay_scrolling=False))
    return box(True, 6, scroll, label(f"{lines:,} line{'s' * (lines != 1)}, {chars:,} characters: scroll to read all of it", "ask-long"))


def framed(child, lines, chars, head=None):
    """What it was given in one box (head: a line over it), scrolling inside it once it's long; and what to say then."""
    long = lines > LONG_LINES or chars > LONG_CHARS
    if long:
        child = gliding(Gtk.ScrolledWindow(child=child, hscrollbar_policy=Gtk.PolicyType.NEVER, vscrollbar_policy=Gtk.PolicyType.ALWAYS,
                                           propagate_natural_height=True, max_content_height=230, overlay_scrolling=False))
    return box(True, 0, *(w for w in (head, child) if w), classes=("ask-frame",)), \
        f"{lines:,} line{'s' * (lines != 1)}, {chars:,} characters: scroll to read it all" if long else ""


def wants(name):
    """What a tool is for, as the question; one that isn't known by its own name (an MCP server's: with whose it is)."""
    known = {"Bash": "Run this command?", "Read": "Read this file?", "Write": "Write this file?", "Edit": "Change this file?", "MultiEdit": "Change this file?",
             "Patch": "Change these files?", "WebFetch": "Open this page?", "WebSearch": "Search the web?", "NotebookEdit": "Change this notebook?",
             "Agent": "Start an agent?", "Task": "Start an agent?", "Skill": "Use this skill?"}
    if name in known:
        return known[name]
    whose, _, tool = name[5:].removeprefix("hub__").partition("__") if name.startswith("mcp__") else ("", "", name)
    ours = {"browser": "its background browser", "my-chrome": "your Chrome"}.get(whose)
    if ours and tool:
        return f"Use \u201c{reveal(tool).replace('_', ' ')}\u201d in {ours}?"
    return f"Use {reveal(tool)} from {reveal(whose)}?" if whose and tool else f"Use {reveal(name)}?"


def children_of(w):
    c = w.get_first_child()
    while c:
        yield c
        c = c.get_next_sibling()


OWN = object()   # among a question's choices: your own words


def turning():
    """One page after another in the same place: the new one fades in, the height goes along (turn_to)."""
    st = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, transition_duration=TURN_MS if uikit.moves() else 0,
                   vhomogeneous=False, interpolate_size=True)
    st.connect("notify::transition-running", lambda *_: turned(st))
    return st


def turn_to(st, page):
    st.add_child(page)
    st.set_visible_child(page)
    turned(st)


def turned(st):
    """The last page goes once it has faded."""
    if not st.get_transition_running():
        for w in list(children_of(st)):
            if w is not st.get_visible_child():
                st.remove(w)


class AskCard(Gtk.Box):
    """A permission (Deny / Allow / on its screen) or the agent's own question.
    on_answer(answer) with the answer for the daemon: {"allow": bool} / {"answers": {question: label}} / None.
    kind "screen": one that's only on the agent's own screen now ("on": effort.asked's); on_answer(its option's number; 0:
    don't go on by itself after its usage limit)."""

    ring = Gtk.Spinner   # what goes round while an answer is pressed in (agentsgui gives its own)

    resumes = None        # /resume's list (agentresume.Conversations)

    def __init__(self, ask, on_answer):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10,
                         css_classes=["ask-card", "ask-question" if ask["kind"] == "question" else "ask-allow"])
        # nothing for its first half second: a key or click meant for what was there before never answers it
        self.note = None
        self.going, self.waits = 0, False   # a choice about to go on; the box holds a message written before this came
        self.sent, self.penning = False, False   # answered, on its way; you chose to write your own words
        self.ask, self.on_answer = ask, on_answer
        self.qs, self.choices, self.cursor = [], [], None   # its questions; what the arrows go through ([(…, its button)]), and where they are
        self.page, self.turns, self.picked = box(True, 0), None, None   # what it asks goes in there; the option chosen, on its way
        self.fresh()
        if ask["kind"] == "screen":   # one answer can lead to another question: the card stays, what's in it turns (become)
            self.turns = turning()
            self.turns.add_child(self.page)
        self.slides = Gtk.Revealer(child=self.turns or self.page, reveal_child=True, transition_duration=TURN_MS if uikit.moves() else 0,
                                   transition_type=Gtk.RevealerTransitionType.SLIDE_UP)
        self.append(self.slides)
        if ask["kind"] == "question":
            self.question()
        else:
            self.permission()

    def fresh(self):
        self.since = GLib.get_monotonic_time()
        self.set_can_target(False)
        GLib.timeout_add(READ_MS, lambda: self.unread() or self.set_can_target(True) or False)

    def unread(self):
        """In its first half second (counted again from each question)."""
        return GLib.get_monotonic_time() - self.since < (READ_MS - 20) * 1000

    def become(self, ask, on_answer):
        """The next question on its screen, in the same card: it fades in where the last one was, the height goes along."""
        self.ask, self.on_answer = ask, on_answer
        self.choices, self.cursor, self.picked = [], None, None
        self.remove_css_class("ask-limit")
        self.page = box(True, 0)
        self.permission()
        self.more(getattr(self, "behind", 0))
        self.fresh()
        turn_to(self.turns, self.page)

    def leave(self, done):
        """Answered, nothing more asked: it slides away, then done()."""
        self.keys, self.choices = {}, []
        self.set_can_target(False)
        if not self.get_mapped() or not uikit.moves():
            return done()
        self.add_css_class("ask-gone")
        self.slides.set_reveal_child(False)
        GLib.timeout_add(TURN_MS + 20, lambda: done() or False)

    def limit(self, on):
        """Its usage limit: nothing to answer, so one line, when it goes on and how long that is, and the way to stop it."""
        self.add_css_class("ask-limit")
        said = readable(label("", "ask-count", ellipsize=True))
        self.inner = Texts(1, ("ask-limit-words",))
        self.inner.append(readable(label(on["title"], "ask-title", ellipsize=True)))
        self.inner.append(said)
        self.inner.set_hexpand(True)
        tile = box(False, 0, icon("\uf017", "ask-icon", size=18), classes=("plan-tile", "ask-limit-tile"))
        tile.get_first_child().set_hexpand(True)
        tile.set_hexpand(False)
        row = box(False, 12, tile, self.inner, classes=("ask-limit-row",))
        self.keys = {}
        if on["limit"]:
            def stop():   # (once)
                self.keys = {}
                quiet.set_sensitive(False)
                self.on_answer(0)
            quiet = keyed("Don't continue", "Alt+N", stop, "ask-deny")
            quiet.set_tooltip_text("It then waits for you, also after the reset")
            self.keys = {"n": stop}
            row.append(quiet)
        for w in self.screen_button():
            row.append(w)
        for w in children_of(row):
            w.set_valign(Gtk.Align.CENTER)
        self.page.append(row)
        def tell():
            when, left = on["when"], effort.left_until(on["when"])
            said.set_text(" \u00b7 ".join(x for x in (
                (f"Continues by itself at {when}" if when else "Continues by itself in a moment") if on["limit"] else when and f"Resets at {when}",
                left and f"in {left}", "" if on["limit"] else "write to it then to go on") if x))
            return True
        clock = [0]
        def seen(on_it):   # (counted down only while it's looked at)
            if clock[0]:
                GLib.source_remove(clock[0])
            clock[0] = GLib.timeout_add_seconds(20, tell) if on_it and tell() else 0
        self.connect("map", lambda *_: seen(True))
        self.connect("unmap", lambda *_: seen(False))
        tell()

    def permission(self):
        """What it wants to do in plain words, all of what it was given, then Deny and Allow."""
        self.set_spacing(0)
        if "limit" in (self.ask.get("on") or {}):
            return self.limit(self.ask["on"])
        item = {"name": self.ask.get("tool", ""), "input": self.ask.get("input") or {}}
        given, name = item["input"], item["name"]
        edit = name in EDITS
        top = readable(label(wants(name) if name else (self.ask.get("on") or {}).get("title") or "It asks you something on its screen", "ask-title", wrap=True))
        top.set_hexpand(True)
        top.set_tooltip_text(reveal(name))
        shield = icon("\U000f0582" if themelib.style() != themelib.TERMINAL else "\uf132", "ask-icon", size=16)
        self.count = label("", "ask-count")
        self.page.append(box(False, 8, shield, top, self.count, *self.screen_button(), classes=("ask-bar", "ask-wants")))
        self.inner = Texts(8, ("ask-body", "ask-given"))
        why = given.get("description")
        why = why.strip() if isinstance(why, str) and name == "Bash" else ""   # (another tool's is one of the things it was given)
        why = (self.ask.get("on") or {}).get("why") or why   # (its screen's: why it asks)
        if why:
            self.inner.append(readable(label(reveal(why), "ask-why", wrap=True)))
        # all of what it may do, never a part: the file or command, then every other thing it was given
        main = "notebook_path" if name == "NotebookEdit" else "file_path" if edit else next((k for k in ("command", "url", "file_path", "path") if isinstance(given.get(k), str)), None)
        said = {main, *(("description",) if why else ()), *(("old_string", "new_string", "content", "edits", "changes", "patch", "new_source") if edit else ())}
        rest = [(k, v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)) for k, v in given.items()
                if k not in said and v is not None and v != "" and not (edit and k == "replace_all" and v is False)]
        first, long = reveal(str(given.get(main) or "")), ""
        if edit:
            import agentcode
            files = (edits.of(item, whole=True) or {}).get("files") or []
            diff = [(sign, t) for f in files for _n, sign, t in f["rows"]]
            head = None
            if first:
                home = GLib.get_home_dir() + "/"
                path = label("~/" + first[len(home):] if first.startswith(home) else first, "ask-file", "mono", wrap=True)
                readable(path)
                path.set_wrap_mode(Pango.WrapMode.CHAR)
                path.set_hexpand(True)
                head = box(False, 8, path, *(label(f"{c}{n}", f"am-{k}") for c, k, n in
                           (("+", "adds", sum(sign == "+" for sign, _ in diff)), ("\u2212", "dels", sum(sign == "-" for sign, _ in diff))) if n),
                           classes=("ask-frame-head",))
            code = []
            for f in files:
                if len(files) > 1 or f["path"] != str(given.get(main) or ""):   # (which one, where the line over them doesn't say it)
                    said = {"new": "New: ", "gone": "Delete: ", "moved": "Move: "}.get(f["state"], "") + (f"{reveal(f['was'])} \u2192 " if f.get("was") else "")
                    path = readable(label(said + reveal(f["path"]), "ask-file", "ask-file-in", "mono", wrap=True))
                    path.set_wrap_mode(Pango.WrapMode.CHAR)
                    code.append(path)
                if f["rows"]:
                    code.append(agentcode.Code(f["rows"], f["path"]))
            frame, long = framed(box(True, 0, *code) if code else None, len(diff), sum(len(t) for _, t in diff), head)
            self.inner.append(frame)
        elif first:
            words = label(first, "mono", "ask-code", wrap=True)
            words.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            words.set_attributes(Pango.AttrList.from_string("0 -1 insert-hyphens false"))
            selectable(words)
            words.set_valign(Gtk.Align.CENTER)
            frame, long = framed(copied(words, str(given[main])), first.count("\n") + 1, len(first))
            self.inner.append(frame)
        if rest:   # beside their names, apart from the command: they aren't part of it
            grid = Gtk.Grid(column_spacing=14, row_spacing=4, css_classes=["ask-fields"])
            for y, (k, v) in enumerate(rest):
                key, words = readable(label(reveal(k).replace("_", " "), "ask-field")), label(reveal(v), "ask-value", wrap=True)
                key.set_valign(Gtk.Align.START)
                words.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                words.set_hexpand(True)
                selectable(words)
                grid.attach(key, 0, y, 1, 1)
                grid.attach(words, 1, y, 1, 1)
            lines, chars = sum(v.count("\n") + 1 for _, v in rest), sum(len(v) for _, v in rest)
            if lines > LONG_LINES or chars > LONG_CHARS:
                grid, more = framed(grid, lines, chars)
                long = long or more
            self.inner.append(grid)
        self.page.append(self.inner)
        if self.ask["kind"] == "screen":
            return self.page.append(self.screen_options(long))
        self.keys = {"y": lambda: self.on_answer({"allow": True}), "n": lambda: self.on_answer({"allow": False})}
        note = label(long, "ask-long")
        note.set_hexpand(True)
        self.page.append(box(False, 8, note, keyed("Deny", "Alt+N", self.keys["n"], "ask-deny"), keyed("Allow", "Alt+Y", self.keys["y"], "primary"),
                        classes=("ask-foot",)))

    def screen_options(self, long):
        """What its screen lets you choose, by its numbers; none it could read: only the way there."""
        self.keys = {}
        if not self.ask.get("on"):
            return box(False, 8, keyed("Open its screen", "Ctrl+T", lambda: self.on_answer(None), "primary"), classes=("ask-foot",))
        on = self.ask["on"]
        def pick(n):   # (once: a second press would be the next question's)
            if self.picked or self.unread():
                return
            self.keys = {}
            b, self.choices = self.choices[n - 1][1], []
            self.picked = b
            opts.add_css_class("ask-answering")
            b.add_css_class("picked")
            def works():   # (most are taken at once: no spinner for those)
                if self.picked is b:
                    row = b.get_child()
                    row.remove(row.get_last_child())
                    row.append(self.ring())
                return False
            GLib.timeout_add(uikit.BUSY_AFTER, works)
            self.on_answer(n)
        if self.ask["on"].get("cut") and not self.ask.get("tool"):
            long = "Only its end is here. Its screen has all of it (Ctrl+T)"
        self.opts = opts = Texts(0, ("ask-options", "ask-screen-options"))
        if long:
            opts.append(label(long, "ask-long"))
        for n, says in enumerate(self.ask["on"]["options"], 1):
            words, key = label(reveal(says), "ask-option-label", wrap=True), label(f"Alt+{n}" if n < 10 else "", *(("ask-key",) if n < 10 else ()))
            words.set_hexpand(True)
            words.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            key.set_valign(Gtk.Align.CENTER)
            about = (on.get("about") or [""] * n)[n - 1]
            says = box(True, 1, words, *([label(reveal(about), "ask-field", wrap=True)] if about else []))
            says.set_valign(Gtk.Align.CENTER)
            b = Gtk.Button(child=box(False, 10, says, key), css_classes=["flat", "ask-option"])
            for w in children_of(says):   # (a drag selects its words, a click chooses it)
                readable(w, lambda b=b: b.emit("clicked"))
            b.connect("clicked", lambda _b, n=n: pick(n))
            self.keys[str(n)] = lambda n=n: pick(n)
            self.choices.append((None, b))
            opts.append(b)
        if on.get("resume"):
            import agentresume
            def go(c):   # (one that's open in another thread: that thread is shown)
                self.keys, self.picked = {}, c
                self.on_answer({"resume": c["id"], "open": c["open"]})
            self.resumes = agentresume.Conversations(self.ask["thread"], go, lambda: self.keys.get("n", lambda: None)())
            opts.append(self.resumes)
        if on.get("panel"):   # one you opened yourself (/resume, /status…): nothing waits, so it can also just go
            def shut():   # (once)
                if self.picked or self.unread():
                    return
                self.keys = {}
                self.picked = quiet
                quiet.set_sensitive(False)
                self.on_answer(0)
            quiet = keyed("Close it", "Alt+N", shut, "ask-deny")
            self.keys["n"] = shut
            opts.append(box(False, 8, quiet, keyed("Open its screen", "Ctrl+T", lambda: self.on_answer(None), "primary"), classes=("ask-foot",)))
        return opts

    def more(self, n):
        """How many others wait behind this one."""
        self.behind, said = n, getattr(self, "of", "")
        self.count.set_text(" \u00b7 ".join(x for x in (said, f"{n} more waiting" if n else "") if x))

    def key(self, keyval):
        """Alt+Y / Alt+N, or Alt+1…9 for an option of the question shown: True if it was one."""
        fn = self.keys.get(chr(keyval).lower() if 0 < keyval < 128 else "")
        if fn and GLib.get_monotonic_time() - self.since > READ_MS * 1000:
            fn()
        return bool(fn)

    def screen_button(self):
        """Answer it on the agent's own screen instead (not for an app thread: it has none)."""
        return [] if self.ask.get("terminal") is False else \
            [button("", lambda: self.on_answer(None), "flat", "ask-screen", tooltip="Answer on its screen", icon="\uea85")]

    # ---- the agent's own question, as T3 Code's: one at a time over the box, a click on a choice goes on ----
    def question(self):
        self.set_spacing(0)
        self.qs = (self.ask.get("input") or {}).get("questions") or []
        self.behind = 0
        self.at, self.given, self.own = 0, [[] for _ in self.qs], ["" for _ in self.qs]
        self.spare = {}   # your own words for a question you then chose something else for: one click brings them back
        self.skipped = set()   # the questions you leave unanswered: sent as "" (each agent is told its own way)
        self.reviewed = False   # all answered once: a changed answer goes back to the review, not on through the rest
        self.top_said, self.top_more = label("", "ask-head", ellipsize=True), label("", "ask-head-more", ellipsize=True)
        self.top_said.set_hexpand(False)
        self.count = label("", "ask-count")
        head = Gtk.Button(child=box(False, 8, self.top_said, self.top_more),
                          css_classes=["flat", "ask-top"], hexpand=True, tooltip_text="Show or hide the question")
        shut = button("", lambda: head.emit("clicked"), "flat", "ask-screen", tooltip="Show or hide the question")
        shut.set_child(icon("\uf078", "ask-caret", size=12))
        head.connect("clicked", lambda *_: self.fold(self.body.get_visible()))
        for w in (self.top_said, self.top_more):
            readable(w, lambda: head.emit("clicked"))
        self.cursor = None   # the choice the arrows are at
        self.before = button("", lambda: self.step(-1), "flat", "ask-screen", "ask-step", tooltip="The question before (\u2190)", icon="\uf053")
        self.after = button("", lambda: self.step(1), "flat", "ask-screen", "ask-step", tooltip="The next one (\u2192)", icon="\uf054")
        for w in (self.before, self.after):
            w.set_visible(len(self.qs) > 1)
        self.page.append(box(False, 2, head, self.before, self.count, self.after, shut, *self.screen_button(), classes=("ask-bar",)))
        self.steps = turning()
        self.back = button("Back", lambda: self.show_question(self.at - 1), "flat")
        self.send = keyed("", "Alt+Y", self.forward, "primary")   # (the key only where it sends)
        self.send_said, self.send_key = children_of(self.send.get_child())
        self.skip_btn = keyed("Skip", "Alt+S", self.skip, "flat")
        self.skip_btn.set_tooltip_text("Leave this question unanswered")
        self.note = label("The box below holds a message, not this answer", "ask-count", xalign=0, ellipsize=True)
        self.note.set_hexpand(True)
        self.note.set_opacity(0)
        self.foot = box(False, 8, self.note, self.back, self.skip_btn, self.send, classes=("ask-foot",))
        self.body = box(True, 0, self.steps, self.foot)
        self.page.append(self.body)
        self.show_question(0)

    def new_page(self):
        self.inner = Texts(0, ("ask-body",))
        self.scroll = gliding(Gtk.ScrolledWindow(child=self.inner, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, max_content_height=340))
        self.inner.adj = self.scroll.get_vadjustment()

    waits = property(lambda self: self._waits)

    @waits.setter
    def waits(self, on):
        self._waits = on
        if self.note:
            self.note.set_opacity(1 if on else 0)

    def fold(self, shut):
        self.body.set_visible(not shut)
        (self.add_css_class if shut else self.remove_css_class)("folded")
        self.top_more.set_text(self.qs[self.at].get("question", "") if shut and self.at < len(self.qs) else "")

    def reviewing(self):
        """The last step: every answer, before they're sent."""
        return len(self.qs) > 1 and self.at == len(self.qs)

    def show_review(self):
        """Each question with your answer; a click (or its Alt+number) goes back to it. Nothing is sent before Send answers."""
        self.stop_going()
        self.at, self.reviewed, self.penning = len(self.qs), True, False
        self.new_page()
        self.keys, self.choices, self.cursor = {}, [], None
        self.top_said.set_text("Review your answers")
        self.of = ""
        self.before.set_sensitive(True)
        self.after.set_sensitive(False)
        self.more(self.behind)
        rows = box(True, 0, classes=("ask-options", "ask-review"))
        for n, q in enumerate(self.qs):
            back = lambda n=n: self.show_question(n)
            asked = label(inline(q.get("question", "")), "ask-option-sub", wrap=True, markup=True)
            said = label(self.answer_of(n) or ("Skipped" if n in self.skipped else "Not answered yet"), "ask-option-label", wrap=True)
            says = box(True, 2, asked, said)
            for w in (asked, said):
                w.set_hexpand(True)
                w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
                readable(w, back)
            key = label(f"Alt+{n + 1}", "ask-key") if n < 9 else None
            if key:
                key.set_valign(Gtk.Align.START)
                self.keys[str(n + 1)] = back
            pen = icon("\uf044", "ask-change", size=13)
            pen.set_valign(Gtk.Align.START)
            b = Gtk.Button(child=box(False, 10, says, pen, *([key] if key else [])), css_classes=["flat", "ask-option", *(["on"] if self.answer_of(n) else [])],
                           tooltip_text="Change this answer")
            b.connect("clicked", lambda _b, back=back: back())
            self.choices.append((None, b))
            rows.append(b)
        self.inner.append(rows)
        turn_to(self.steps, self.scroll)
        self.paint_choice()
        self.fold(False)
        self.stepped()

    def parts(self, n):
        """What's chosen for question n, in the order it's listed, and your own words: they take a single choice's place, and go
        with the ticked ones."""
        order = [o.get("label", "") for o in self.qs[n].get("options") or []]
        return [] if self.own[n] and not self.qs[n].get("multiSelect") else sorted(self.given[n], key=order.index), self.own[n]

    def answer_of(self, n):
        picked, own = self.parts(n)
        return ", ".join([*picked, *([own] if own else [])])

    def sent_as(self, n):
        """As Claude Code itself joins several: one with a comma in it stands in quotes."""
        picked, own = self.parts(n)
        every = [*picked, *([own] if own else [])]
        return every[0] if len(every) == 1 else ", ".join(json.dumps(x, ensure_ascii=False) if "," in x else x for x in every)

    def words(self):
        """Your own words for the question shown: what the window's box holds meanwhile."""
        return self.own[self.at] if self.at < len(self.qs) else ""

    def wrote(self, text):
        """The window's box, as you write in it: it's this question's answer (nothing in it: what was chosen before is again)."""
        if self.sent or self.at >= len(self.qs) or self.ask.get("must") or text == self.own[self.at]:
            return
        self.stop_going()
        self.own[self.at] = text
        if text:
            self.skipped.discard(self.at)
            self.spare.pop(self.at, None)
        self.paint_choice()

    def write_own(self):
        """Its row clicked: the box is where you write."""
        if self.sent:
            return
        self.stop_going()
        if not self.own[self.at] and self.spare.get(self.at):
            self.own[self.at] = self.spare.pop(self.at)
        self.penning = True
        self.paint_choice()
        self.writes()

    writes = lambda self: None   # the window's: the caret in its box, with your words for this question

    def take(self, old):
        """The same questions asked again somewhere else (its hook gave up, agentmuxd started again): all you had chosen."""
        self.given, self.own, self.skipped, self.spare, self.reviewed = old.given, old.own, old.skipped, old.spare, old.reviewed
        self.show_review() if old.at >= len(self.qs) else self.show_question(old.at)

    def again(self):
        """It didn't take them: yours to send once more."""
        self.sent = False
        self.set_can_target(True)
        self.show_review() if len(self.qs) > 1 else self.show_question(0)

    def settled(self, n):
        """Question n is answered, or skipped."""
        return bool(self.answer_of(n)) or n in self.skipped

    def todo(self):
        """The first question neither answered nor skipped, None when there is none."""
        return next((n for n in range(len(self.qs)) if not self.settled(n)), None)

    def step(self, by):
        """The question before or after, answered or not; after the last one, the review."""
        at = self.at + by
        if len(self.qs) > 1 and 0 <= at <= len(self.qs):
            self.show_review() if at == len(self.qs) else self.show_question(at)

    def arrow(self, keyval):
        """While nothing is written: Left / Right between the questions, Up / Down among the choices, Enter or Space takes
        the one they're at. True if it was one of these."""
        if self.qs and keyval in (Gdk.KEY_Left, Gdk.KEY_Right):
            self.step(1 if keyval == Gdk.KEY_Right else -1)
            return len(self.qs) > 1
        if not self.choices or self.qs and not self.body.get_visible():
            return False
        if keyval in (Gdk.KEY_Up, Gdk.KEY_Down):
            down, last = keyval == Gdk.KEY_Down, len(self.choices) - 1
            self.point((0 if down else last) if self.cursor is None else max(0, min(last, self.cursor + (1 if down else -1))))
            return True
        if self.cursor is None or keyval not in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space) \
                or GLib.get_monotonic_time() - self.since < READ_MS * 1000:
            return False
        b = self.choices[self.cursor][1]
        if self.qs and keyval != Gdk.KEY_space and b.has_css_class("on") and not self.reviewing():   # it's chosen: Enter goes on
            return False
        b.emit("clicked")
        return True

    def point(self, n):
        self.cursor = n
        for i, (_c, b) in enumerate(self.choices):
            (b.add_css_class if i == n else b.remove_css_class)("at")
        if not self.qs:   # (a list from its screen: all of it is shown)
            return
        ok, at = self.choices[n][1].compute_bounds(self.inner)
        if ok:   # (the first one with the question over it)
            adj = self.scroll.get_vadjustment()
            adj.clamp_page(at.get_y() if n else 0, at.get_y() + at.get_height())

    stepped = lambda self: None   # the window's: another step is shown (its box says what can be written)

    def show_question(self, at):
        self.stop_going()
        self.at, self.penning = at, False
        self.new_page()
        self.keys, self.choices, self.cursor = {}, [], None
        self.before.set_sensitive(at > 0)
        self.after.set_sensitive(True)
        q = self.qs[at] if self.qs else {}
        self.top_said.set_text(q.get("header") or "Question")
        self.of = f"{at + 1}/{len(self.qs)}" if len(self.qs) > 1 else ""
        self.more(self.behind)
        asked = readable(label(inline(q.get("question", "")), "ask-asked", wrap=True, markup=True))
        opts = box(True, 0, classes=("ask-options",))
        self.inner.append(asked)
        self.inner.append(opts)
        for n, o in enumerate(q.get("options") or [], 1):
            choice = o.get("label", "")
            b = Gtk.Button(css_classes=["flat", "ask-option"])
            dot = box(False, 0, *([icon("\uf00c", "ask-tick", size=11)] if q.get("multiSelect") else []), classes=("ask-check" if q.get("multiSelect") else "ask-radio",))
            dot.set_valign(Gtk.Align.START)
            says = box(True, 2, label(choice, "ask-option-label", wrap=True),
                       *([label(o["description"], "ask-option-sub", wrap=True)] if o.get("description") not in (None, "", choice) else []))
            for w in (asked, *children_of(says)):   # (a wrapped label asks for a part of the width only)
                w.set_hexpand(True)
                w.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            for w in children_of(says):
                readable(w, lambda b=b: b.emit("clicked"))
            key = label(f"Alt+{n}", "ask-key") if n < 10 else None
            if key:
                key.set_valign(Gtk.Align.START)
                self.keys[str(n)] = lambda c=choice: self.choose(c)
            b.set_child(box(False, 10, dot, says, *([key] if key else [])))
            b.connect("clicked", lambda _b, c=choice: self.choose(c))
            self.choices.append((choice, b))
            opts.append(b)
            if isinstance(o.get("preview"), str) and o["preview"].strip():   # what that choice would look like
                shown = reveal(o["preview"].strip("\n"))
                pre = whole(code_block(shown), shown.count("\n") + 1, len(shown))
                pre.add_css_class("ask-preview")
                opts.append(pre)
        if self.qs and not self.ask.get("must"):
            opts.append(self.own_row(q, len(self.choices) + 1))
        turn_to(self.steps, self.scroll)
        self.paint_choice()
        self.fold(False)
        self.stepped()

    def own_row(self, q, n):
        """The last choice: your own words, as you write them in the window's box."""
        dot = box(False, 0, *([icon("\uf00c", "ask-tick", size=11)] if q.get("multiSelect") else []), classes=("ask-check" if q.get("multiSelect") else "ask-radio",))
        dot.set_valign(Gtk.Align.START)
        b = Gtk.Button(css_classes=["flat", "ask-option", "ask-write"])
        self.own_said = readable(label("", "ask-option-label", wrap=True), lambda: b.emit("clicked"))
        self.own_said.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        self.own_said.set_hexpand(True)
        self.own_said.set_valign(Gtk.Align.START)
        key = label(f"Alt+{n}", "ask-key") if n < 10 else None
        if key:
            key.set_valign(Gtk.Align.START)
            self.keys[str(n)] = self.write_own
        b.set_child(box(False, 10, dot, self.own_said, *([key] if key else [])))
        b.connect("clicked", lambda *_: self.write_own())
        self.choices.append((OWN, b))
        return b

    def paint_choice(self):
        """Which are chosen (none while you write your own), and what can be pressed."""
        many, sends = len(self.qs) > 1, self.at >= len(self.qs) - (len(self.qs) == 1)
        self.back.set_visible(self.at > 0)
        self.send_said.set_text(("Send answers" if many else "Send answer") if sends else "Next" if self.next_one() is not None else "Review")
        self.send_key.set_visible(sends)
        if sends:
            self.keys["y"] = self.forward
        skips = bool(self.qs) and not self.reviewing() and not self.ask.get("must")   # (must: agentmux's own, which needs one)
        self.skip_btn.set_visible(skips)
        if skips:
            self.keys["s"] = self.skip
        if self.reviewing():
            return self.send.set_sensitive(self.todo() is None)
        for c, b in self.choices:
            own = self.own[self.at]
            on = bool(own) if c is OWN else c in self.parts(self.at)[0]
            (b.add_css_class if on else b.remove_css_class)("on")
            if c is OWN:
                self.own_said.set_text(reveal(own) or ("Write it in the box below\u2026" if self.penning else "Write your own answer"))
                (b.add_css_class if self.penning else b.remove_css_class)("penning")
        self.send.set_sensitive(bool(self.qs) and self.settled(self.at))

    def choose(self, choice):
        """A click or its key. One choice: it lights up a moment, then the next question or the review comes (another one
        meanwhile takes its place). It never sends: a single question waits for Send answer."""
        if self.sent:
            return
        q, had = self.qs[self.at], self.given[self.at]
        self.skipped.discard(self.at)
        self.penning = False
        if q.get("multiSelect"):
            had.remove(choice) if choice in had else had.append(choice)
            self.paint_choice()
            return self.stepped()
        if self.own[self.at]:
            self.spare[self.at], self.own[self.at] = self.own[self.at], ""
        self.given[self.at] = [choice]
        self.paint_choice()
        self.stepped()
        self.stop_going()
        if len(self.qs) > 1:
            self.going = GLib.timeout_add(GO_ON_MS, self.gone_on)

    def gone_on(self):
        self.going = 0
        self.forward()
        return False

    def stop_going(self):
        if self.going:
            GLib.source_remove(self.going)
            self.going = 0

    def skip(self):
        """No answer to the question shown, and on to the next; a single one goes back to the agent at once."""
        self.stop_going()
        if self.sent or self.reviewing():
            return
        if self.own[self.at]:
            self.spare[self.at] = self.own[self.at]
        self.given[self.at], self.own[self.at] = [], ""
        self.skipped.add(self.at)
        self.forward()

    def say_own(self, words):
        """Your own words for the question shown, written in the message box."""
        self.stop_going()
        self.skipped.discard(self.at)
        self.own[self.at] = words
        self.forward()

    def next_one(self):
        """The question that comes after this one: the one below it, else one you passed over; None: the review."""
        if self.at < len(self.qs) - 1 and not self.reviewed:
            return self.at + 1
        return next((n for n in range(len(self.qs)) if n != self.at and not self.settled(n)), None)

    def forward(self):
        self.stop_going()
        if self.sent:
            return
        if not self.reviewing():
            if not self.qs or not self.settled(self.at):
                return
            if self.next_one() is not None:
                return self.show_question(self.next_one())
            if len(self.qs) > 1:
                return self.show_review()
        elif self.todo() is not None:   # nothing goes with one neither answered nor skipped
            return self.show_question(self.todo())
        self.sent, self.keys = True, {}
        self.set_can_target(False)
        self.send_said.set_text("Sending\u2026")
        self.send_key.set_visible(False)
        self.send.set_sensitive(False)
        self.on_answer({"answers": {q.get("question", ""): self.sent_as(n) for n, q in enumerate(self.qs)},
                        "each": [{"picked": p, "own": own} for p, own in map(self.parts, range(len(self.qs)))]})
