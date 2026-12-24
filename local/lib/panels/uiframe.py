# uiframe.py — the Modern style's bigger parts, after DevFlow's app (overviewgui.py uses them all):
#
#   Frame(sidebar, stage)      a lighter frame with the sidebar, and a rounded stage; point_at(row) opens the
#                              stage's edge into that row of the sidebar (the current page's), sliding there
#                              nav: its list, whose selected row that is, also as it scrolls (nav_list(), nav_row())
#   Bars(colour, words)        a bar chart: .set([(label, tooltip's title, value)])
#   Ring(parts, big, small, whole)   parts of a whole, [(name, value, colour)], a number in its middle
#   Year(days)                 a year of days ({date: number}), darker to brighter
#
# The stage's parts, so every Modern panel is built alike (their look is in the style's gtk.css):
#   stage(lead, title, actions, *cards, back=, after=)   a page: its head (back, icon, title, what's beside it, the
#                              actions at the right) over the cards, which scroll
#   card(*children), titled(title, sub, *right), section(title, sub, child, *right)   a card; a card's head; both
#   spread(*cards)             cards side by side, the same width;  stats([(name, value, note)]) number tiles in a row
#   pill(text, colour)         a short state in its colour;  tile(glyph) an icon in a square of its own
#   mark(rel)                  a project's letters in a square of its colour
#   table(columns, rows, on_open)   rows of fixed columns that line up, a click opening one
#   tiles(items, on_open)      a grid of tiles: an icon in a square, a name, a line under it
#
# Drawn with GTK's own shapes, not cairo: they stay on the graphics chip and are only made again when something
# changes. Colours are Tokyo Night's, through recolor. Every chart says its exact values in a tooltip.
import datetime, math

from gtkkit import Gdk, GLib, Graphene, Gsk, Gtk, Pango, box, button, icon, label, recolor, scrolled
from uikit import moves

SLIDE = 180_000   # µs, the current row's change of place


def frame_rgba():
    """The window's frame: the Terminal style's background, as gtk.css's window.panel.windowed (keep the two alike)."""
    return rgba("#16161e")


def stage_rgba():
    """The page beside the sidebar: a step deeper than the frame (gtk.css's --stage)."""
    c = rgba("#16161e")
    c.red, c.green, c.blue = (v * (1 - .38) for v in (c.red, c.green, c.blue))
    return c


def rgba(colour, alpha=1.0):
    c = Gdk.RGBA()
    c.parse(recolor(colour))
    c.alpha = alpha
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


def rounded(builder, x, y, w, h, r, square_foot=False):
    shape, zero, r = Gsk.RoundedRect(), Graphene.Size().init(0, 0), Graphene.Size().init(r, r)
    shape.init(rect(x, y, w, h), r, r, *((zero, zero) if square_foot else (r, r)))
    builder.add_rounded_rect(shape)


def split(side, stage):
    """A workspace app in a style: its list on the window's frame, the page on a card beside it (its view says
    framed = False: the window adds no card of its own)."""
    side.add_css_class("split-side")
    stage.add_css_class("win-card")
    stage.add_css_class("split-stage")
    return box(False, 0, side, stage)


def card(*children, spacing=12):
    return box(True, spacing, *children, classes=("card", "big"))


def titled(title, sub, *right):
    """A card's head: its name, a quieter line under it, what can be done at the right."""
    names = box(True, 2, label(title, "bold"), *([label(sub, "setting-sub", ellipsize=True)] if sub else []))
    names.set_hexpand(True)
    for w in right:
        w.set_valign(Gtk.Align.START)
    return box(False, 12, names, *right)


def section(title, sub, child, *right):
    return card(titled(title, sub, *right), child)


def spread(*cards, spacing=14):
    row = box(False, spacing, *cards)
    row.set_homogeneous(True)
    return row


def stat(name, value, note="", *classes):
    """A number tile: what it counts, the number, a line about it (classes colour that line)."""
    return card(label(name, "setting-sub"), label(value, "stat"), label(note, "setting-sub", *classes, ellipsize=True),
                spacing=2)


def stats(items):
    """[(name, value, note)] or (name, value, note, colour class) as tiles in a row."""
    return spread(*(stat(*it) for it in items))


def pill(text, colour=""):
    """A short state (running, 3 behind…): green, amber, red, accent or quiet."""
    w = label(text, "pill", *([colour] if colour else []))
    w.set_valign(Gtk.Align.CENTER)
    w.set_halign(Gtk.Align.START)
    return w


MARKS = ["blue", "green", "violet", "amber", "red", "cyan"]


def mark(rel, *classes):
    """A project's square: its letters, in a colour that is always its own (rel: its path under ~/code)."""
    name = rel.rsplit("/", 1)[-1]
    words = [w for w in name.replace("_", "-").replace(".", "-").split("-") if w]
    letters = ("".join(w[0] for w in words[:2]) if len(words) > 1 else name[:2]).upper()
    w = label(letters, "mark", MARKS[sum(map(ord, rel)) % len(MARKS)], *classes, xalign=0.5)
    w.set_valign(Gtk.Align.CENTER)
    return w


def tile(glyph, *classes):
    """An icon in a small square of its own."""
    return Gtk.CenterBox(center_widget=icon(glyph), css_classes=["fact", *classes], valign=Gtk.Align.CENTER,
                         halign=Gtk.Align.START)


def stage(lead, title, actions=(), *cards, back=None, after=()):
    """A page of the stage: its head (back, the icon, the title, after it what belongs to it such as a pill, the
    actions at the right) and under it the cards, scrolling. page.head, page.body: to fill them again."""
    head = box(False, 10, classes=("stage-head",))
    if back:
        head.append(button("", back, "small", icon="\uf060", tooltip="Back (Alt ←)"))
    if lead:
        head.append(icon(lead, "stage-icon") if isinstance(lead, str) else lead)
    name = label(title, "title", ellipsize=True)
    name.set_hexpand(False)
    head.append(name)
    for w in after:
        head.append(w)
    head.append(Gtk.Box(hexpand=True))
    for w in actions:
        head.append(w)
    for w in list(head):
        w.set_valign(Gtk.Align.CENTER)
    body = box(True, 14, *cards, classes=("stage-body",))
    page = box(True, 0, head)
    page.head, page.title, page.body = head, name, body
    page.scroller = scrolled(body)
    page.scroller.set_vexpand(True)
    page.append(page.scroller)
    return page


def table(columns, rows, on_open=None):
    """columns: [(title, width or None: the one that takes the rest, xalign)]; rows: [(key, [cell…])], a cell a
    string or a widget. A ListBox whose rows line up; a click (Enter) on one calls on_open(key)."""
    lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["mtable"])
    if on_open:
        lst.connect("row-activated", lambda _l, row: row.key is not None and on_open(row.key))

    def line(cells, *classes):
        out = box(False, 12, classes=("mrow", *classes))
        for (_title, width, xalign), cell in zip(columns, cells):
            w = cell if isinstance(cell, Gtk.Widget) else label(str(cell), xalign=xalign, ellipsize=width is not None and xalign == 0)
            w.set_hexpand(width is None)
            if width:
                w.set_size_request(width, -1)
                if hasattr(w, "set_max_width_chars"):   # its width, not its text's: a long one is cut, not pushed into the next
                    w.set_max_width_chars(1)
            out.append(w)
        return out
    head = Gtk.ListBoxRow(child=line([label(t, "chead", xalign=x) for t, _w, x in columns], "mhead"), activatable=False)
    head.key = None
    lst.append(head)
    for key, cells in rows:
        row = Gtk.ListBoxRow(child=line(cells), activatable=on_open is not None)
        row.key = key
        lst.append(row)
    return lst


def tiles(items, on_open=None, width=230):
    """items: [(key, glyph, name, line under it)] as a grid of tiles; a click on one calls on_open(key)."""
    grid = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, homogeneous=True, max_children_per_line=12,
                       column_spacing=8, row_spacing=8, valign=Gtk.Align.START, css_classes=["mtiles"])
    if on_open:
        grid.connect("child-activated", lambda _g, child: on_open(child.key))
    for key, glyph, name, note in items:
        words = box(True, 1, label(name, ellipsize=True), *([label(note, "setting-sub", ellipsize=True)] if note else []))
        words.set_valign(Gtk.Align.CENTER)
        child = Gtk.FlowBoxChild(child=box(False, 10, tile(glyph), words, classes=("mtile",)), tooltip_text=name)
        child.set_size_request(width, -1)
        child.key = key
        grid.append(child)
    return grid


def nav_list():
    """A sidebar's list. A row's widget may be anything; nav_row() makes the usual ones."""
    return Gtk.ListBox(css_classes=["nav"], selection_mode=Gtk.SelectionMode.SINGLE)


def nav_row(lead, name, number=None):
    """lead: a glyph, or a widget (a dot, a mark)."""
    words = label(name, ellipsize=True)
    words.set_hexpand(True)
    line = box(False, 10, icon(lead) if isinstance(lead, str) else lead, words)
    if number is not None:
        line.append(label(f"{number}", "micro", "nav-count", "numbers"))
        line.get_last_child().set_valign(Gtk.Align.CENTER)
    return Gtk.ListBoxRow(child=line)


def nav_title(text):
    return Gtk.ListBoxRow(child=label(text, "caption", "nav-title"), selectable=False, activatable=False, css_classes=["nav-head"])


class _FrameLayout(Gtk.LayoutManager):
    """The sidebar always as wide as it is, whatever its rows would like; the stage has the rest."""
    __gtype_name__ = "ModernFrameLayout"

    def do_measure(self, frame, way, _for):
        side, stage = frame.side.measure(way, -1), frame.stage.measure(way, -1)
        if way == Gtk.Orientation.HORIZONTAL:
            return frame.wide + stage[0], frame.wide + stage[1], -1, -1
        return max(side[0], stage[0]), max(side[1], stage[1]), -1, -1

    def do_allocate(self, frame, w, h, _baseline):
        frame.side.measure(Gtk.Orientation.HORIZONTAL, -1)   # GTK wants a size asked for before it's given
        frame.stage.measure(Gtk.Orientation.HORIZONTAL, -1)
        frame.side.allocate(frame.wide, h, -1, None)
        frame.stage.allocate(w - frame.wide, h, -1, Gsk.Transform.new().translate(Graphene.Point().init(frame.wide, 0)))


class Frame(Gtk.Box):
    __gtype_name__ = "ModernFrame"
    SIDE, TOP, GAP, R, TAB_R = 224, 2, 6, 10, 10   # TOP: the window's title bar is above it

    def __init__(self, side, stage, nav=None, width=SIDE):
        super().__init__(layout_manager=_FrameLayout())
        self.side, self.stage, self.wide = side, stage, width
        view = nav.get_ancestor(Gtk.ScrolledWindow) if nav else None
        # a list with nothing over it starts below the stage's round corner: the first row's curve ran into it
        first = bool(view) and view in (side, side.get_first_child())
        for edge, px in (("start", 12), ("top", self.TOP + self.R + self.TAB_R if first else 6), ("bottom", 16)):
            getattr(side, f"set_margin_{edge}")(px)
        for edge, px in (("top", self.TOP), ("bottom", self.GAP), ("end", self.GAP)):
            getattr(stage, f"set_margin_{edge}")(px)
        self.append(side)
        self.append(stage)
        self.row, self.at, self.start, self.began, self.tick = None, None, 0, 0, 0
        self.view = None   # what the rows scroll in: the opening is cut at its edges, as they are
        if nav:
            nav.connect("row-selected", self.selected)
            self.view = nav.get_ancestor(Gtk.ScrolledWindow)
            if self.view:
                self.view.get_vadjustment().connect("value-changed", lambda *_: self.queue_draw())

    def selected(self, _nav, row):
        self.point_at(row)
        if row and self.view:   # chosen by a search or a key, it may be further down than what shows
            GLib.idle_add(self.into_view, row)

    def into_view(self, row):
        ok, b = row.compute_bounds(self.view)
        if ok and b.get_height():
            a, edge = self.view.get_vadjustment(), 30   # clear of the fading edge
            under, over = b.get_y() + b.get_height() + edge - self.view.get_height(), edge - b.get_y()
            if under > 0 or over > 0:
                a.set_value(a.get_value() + (under if under > 0 else -over))
        return False

    def point_at(self, row):
        """row: the sidebar's widget for the current page (None: the page has none, the edge is closed)."""
        self.row, self.start, self.began = row, self.at, 0
        if self.at is not None and row and moves() and not self.tick:
            self.tick = self.add_tick_callback(self.slide)
        self.queue_draw()

    def slide(self, _w, clock):
        now = clock.get_frame_time()
        self.began = self.began or now
        self.queue_draw()
        if now - self.began < SLIDE:
            return True
        self.tick = self.start = self.began = 0
        return False

    def place(self):
        """The current row's (top, height), on its way there while it slides."""
        ok, b = self.row.compute_bounds(self) if self.row else (False, None)
        if not ok or not b.get_height():
            return None, 0
        y = b.get_y()
        if self.tick and self.start is not None:
            t = min((self.get_frame_clock().get_frame_time() - self.began) / SLIDE, 1) if self.began else 0
            y = self.start + (y - self.start) * (1 - (1 - t) ** 3)
        return y, b.get_height()

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        snap.append_color(frame_rgba(), rect(0, 0, w, h))
        path = Gsk.PathBuilder()
        left, r = self.wide, self.TAB_R
        rounded(path, left, self.TOP, w - left - self.GAP, h - self.TOP - self.GAP, self.R)
        stage = stage_rgba()
        snap.append_fill(path.to_path(), Gsk.FillRule.WINDING, stage)
        self.at, tall = self.place()
        if self.at is not None:
            y, x, end = self.at, 12, left + 1   # a pixel into the stage: no seam
            # the curves only as big as the straight edge between the row and the stage's round corners
            over = max(0, min(r, y - self.TOP - self.R))
            under = max(0, min(r, h - self.GAP - self.R - y - tall))
            tab = Gsk.PathBuilder()
            tab.move_to(end, y - over)
            tab.line_to(left, y - over)
            tab.arc_to(left, y, left - over, y)              # the edge curves out into the row…
            tab.line_to(x + r, y)
            tab.arc_to(x, y, x, y + r)
            tab.line_to(x, y + tall - r)
            tab.arc_to(x, y + tall, x + r, y + tall)
            tab.line_to(left - under, y + tall)
            tab.arc_to(left, y + tall, left, y + tall + under)   # …and back
            tab.line_to(end, y + tall + under)
            tab.close()
            ok, seen = self.view.compute_bounds(self) if self.view else (False, None)
            if ok:
                snap.push_clip(rect(0, seen.get_y() - r, end, seen.get_height() + 2 * r))
            snap.append_fill(tab.to_path(), Gsk.FillRule.WINDING, stage)
            if ok:
                snap.pop()
        Gtk.Box.do_snapshot(self, snap)


class Chart(Gtk.Widget):
    """What the drawn ones share: small text, and a tooltip for the part under the mouse."""

    def __init__(self, **kw):
        super().__init__(has_tooltip=True, css_classes=["setting-sub"], **kw)
        self.connect("query-tooltip", self.ask)

    def ask(self, _w, x, y, _keyboard, tip):
        found = self.under(x, y)
        if not found:
            return False
        text, area = found
        tip.set_text(text)
        spot = Gdk.Rectangle()
        spot.x, spot.y, spot.width, spot.height = map(int, area)
        tip.set_tip_area(spot)
        return True

    def write(self, snap, text, x, y, align=0.0, colour="#737aa2", size=None, bold=False):
        """text with its middle line at y; align 0 starts at x, 1 ends there, .5 is centred on it."""
        lay = self.create_pango_layout(text)
        if size or bold:
            font = self.get_pango_context().get_font_description().copy()
            if size:
                font.set_absolute_size(size * Pango.SCALE)
            if bold:
                font.set_weight(Pango.Weight.SEMIBOLD)
            lay.set_font_description(font)
        tw, th = lay.get_pixel_size()
        snap.save()
        snap.translate(Graphene.Point().init(round(x - tw * align), round(y - th / 2)))
        snap.append_layout(lay, rgba(colour) if colour != "#737aa2" else self.get_color())
        snap.restore()
        return tw


class Bars(Chart):
    __gtype_name__ = "ModernBars"
    LEFT, FOOT = 34, 24

    def __init__(self, colour, words):
        super().__init__(height_request=190, hexpand=True)
        self.colour, self.words, self.data, self.over = colour, words, [], None
        move = Gtk.EventControllerMotion()
        move.connect("motion", lambda _c, x, _y: self.point(self.column(x)))
        move.connect("leave", lambda _c: self.point(None))
        self.add_controller(move)

    def set(self, data):
        self.data, self.over = data, None
        top = max((v for *_x, v in data), default=0)
        # steps people count in, at most five of them
        step = next(s * 10 ** e for e in range(9) for s in (1, 2, 5) if s * 10 ** e * 4 >= top)
        self.step, self.top = step, step * max(1, math.ceil(top / step))
        self.queue_draw()

    def point(self, i):
        if i != self.over:   # one redraw for each bar entered, not for each move of the mouse
            self.over = i
            self.queue_draw()

    def column(self, x):
        i = int((x - self.LEFT) // self.slot()) if x >= self.LEFT and self.data else -1
        return i if 0 <= i < len(self.data) else None

    def slot(self):
        return max(1, (self.get_width() - self.LEFT) / max(1, len(self.data)))

    def under(self, x, _y):
        i = self.column(x)
        if i is None:
            return None
        _name, title, v = self.data[i]
        return f"{title}\n{self.words(v)}", (self.LEFT + i * self.slot(), 0, self.slot(), self.get_height() - self.FOOT)

    def do_snapshot(self, snap):
        if not self.data:
            return
        w, low, high = self.get_width(), self.get_height() - self.FOOT, 8
        for n in range(0, self.top + 1, self.step):
            y = round(low - (low - high) * n / self.top)
            snap.append_color(rgba("#c0caf5", .14 if n == 0 else .06), rect(self.LEFT, y, w - self.LEFT, 1))
            self.write(snap, f"{n:,}", self.LEFT - 10, y, 1.0)
        slot, wide = self.slot(), min(24, self.slot() * .56)
        if self.over is not None:
            snap.append_color(rgba("#c0caf5", .05), rect(self.LEFT + self.over * slot, high, slot, low - high))
        bars = Gsk.PathBuilder()
        for i, (*_x, v) in enumerate(self.data):
            if v:
                tall = max(3, (low - high) * v / self.top)
                rounded(bars, self.LEFT + i * slot + (slot - wide) / 2, low - tall, wide, tall, min(4, tall / 2), square_foot=True)
        snap.append_fill(bars.to_path(), Gsk.FillRule.WINDING, rgba(self.colour))
        every = max(1, math.ceil(58 / slot))   # as many labels as fit, always the last
        for i, (name, *_x) in enumerate(self.data):
            if (len(self.data) - 1 - i) % every == 0:
                last = i == len(self.data) - 1 and slot < 40   # its middle would put it past the card's edge
                self.write(snap, name, w if last else self.LEFT + (i + .5) * slot, low + 15, 1.0 if last else .5)


class Ring(Chart):
    __gtype_name__ = "ModernRing"
    SIZE, THICK, GAP = 132, 13, 3

    def __init__(self, parts, big, small, whole):
        super().__init__(width_request=self.SIZE, height_request=self.SIZE, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)
        self.parts, self.big, self.small, self.whole = parts, big, small, max(whole, 1)

    def under(self, x, y):
        dx, dy = x - self.SIZE / 2, y - self.SIZE / 2
        if not self.SIZE / 2 - self.THICK - 4 <= math.hypot(dx, dy) <= self.SIZE / 2 + 2:
            return None
        at, turn = 0, (math.atan2(dx, -dy) / math.tau) % 1
        for name, n, _c in self.parts:
            at += n / self.whole
            if turn < at:
                return f"{name}\n{n} of {self.whole}, {100 * n / self.whole:.0f} %", (x - 4, y - 4, 8, 8)
        return None

    def do_snapshot(self, snap):
        c, r = self.SIZE / 2, (self.SIZE - self.THICK) / 2

        def arc(start, share, colour):
            """A piece of the ring, from start (0 is the top, 1 all the way round), less half the gap at each end."""
            cut = self.GAP / 2 / (math.tau * r)
            a, b = (start + cut) * math.tau, (start + max(share - cut, cut + .002)) * math.tau
            path, steps = Gsk.PathBuilder(), max(1, math.ceil((b - a) / (math.pi / 2)))
            spot = lambda t: (c + r * math.sin(t), c - r * math.cos(t))
            path.move_to(*spot(a))
            for i in range(steps):   # a circle's quarter at most for each curve
                t0, t1 = a + (b - a) * i / steps, a + (b - a) * (i + 1) / steps
                k = 4 / 3 * math.tan((t1 - t0) / 4) * r
                (x0, y0), (x1, y1) = spot(t0), spot(t1)
                path.cubic_to(x0 + k * math.cos(t0), y0 + k * math.sin(t0), x1 - k * math.cos(t1), y1 - k * math.sin(t1), x1, y1)
            snap.append_stroke(path.to_path(), Gsk.Stroke.new(self.THICK), colour)
        at = 0
        for _name, n, colour in self.parts:
            arc(at, n / self.whole, rgba(colour))
            at += n / self.whole
        if at < .999:   # those with no status
            arc(at, 1 - at, rgba("#c0caf5", .09))
        self.write(snap, self.big, c, c - 8, .5, "#c0caf5", 24, True)
        self.write(snap, self.small, c, c + 14, .5)


class Year(Chart):
    __gtype_name__ = "ModernYear"
    WEEKS, LEFT, HEAD, GAP = 53, 34, 20, 3
    LEVELS = (.07, .32, .54, .77, 1.0)   # nothing, then a quarter of the days with commits each

    def __init__(self, days):
        super().__init__(hexpand=True)
        self.days, today = days, datetime.date.today()
        self.first = today - datetime.timedelta((today.weekday() + 1) % 7 + 7 * (self.WEEKS - 1))   # a Sunday
        self.shown = [self.first + datetime.timedelta(i) for i in range((today - self.first).days + 1)]
        some = sorted(days[d] for d in self.shown if days[d]) or [1]
        self.steps = [some[len(some) * q // 4] for q in (1, 2, 3)]

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def pitch(self, width):
        return max(6, (width - self.LEFT) / self.WEEKS)

    def do_measure(self, way, other):
        if way == Gtk.Orientation.HORIZONTAL:
            return self.LEFT + 6 * self.WEEKS, 800, -1, -1
        tall = math.ceil(self.HEAD + 7 * self.pitch(other if other > 0 else 800) + 26)
        return tall, tall, -1, -1

    def under(self, x, y):
        p = self.pitch(self.get_width())
        week, day = (x - self.LEFT) // p, (y - self.HEAD) // p
        i = int(week * 7 + day)
        if week < 0 or not 0 <= day < 7 or not 0 <= i < len(self.shown):
            return None
        d = self.shown[i]
        n = self.days[d]
        words = "No commits" if not n else "1 commit" if n == 1 else f"{n} commits"
        return f"{words}\n{d:%A, %b} {d.day}, {d.year}", (self.LEFT + week * p, self.HEAD + day * p, p, p)

    def do_snapshot(self, snap):
        p = self.pitch(self.get_width())
        side = p - self.GAP
        paths = [Gsk.PathBuilder() for _ in self.LEVELS]   # a shape for each shade: 5 to draw, not 371
        used, month = set(), None
        for i, d in enumerate(self.shown):
            week, day = divmod(i, 7)
            n = self.days[d]
            shade = 0 if not n else 1 + sum(n > s for s in self.steps)
            used.add(shade)
            rounded(paths[shade], self.LEFT + week * p, self.HEAD + day * p, side, side, 3)
            if day == 0 and d.month != month:
                if d.day <= 7 and week < self.WEEKS - 2:   # a month's name over its first whole week
                    self.write(snap, f"{d:%b}", self.LEFT + week * p, 7)
                month = d.month
        ink = lambda s: rgba("#9ece6a" if s else "#c0caf5", self.LEVELS[s])
        for s in used:
            snap.append_fill(paths[s].to_path(), Gsk.FillRule.WINDING, ink(s))
        for day, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
            self.write(snap, name, 0, self.HEAD + day * p + side / 2)
        y, x = self.HEAD + 7 * p + 14, self.get_width() - 4
        x -= self.write(snap, "More", x, y, 1.0) + 8
        for s in reversed(range(len(self.LEVELS))):
            x -= 11
            key = Gsk.PathBuilder()
            rounded(key, x, y - 5, 10, 10, 3)
            snap.append_fill(key.to_path(), Gsk.FillRule.WINDING, ink(s))
            x -= 3
        self.write(snap, "Less", x - 5, y, 1.0)
