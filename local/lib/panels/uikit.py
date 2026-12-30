# uikit.py — the reusable components built from gtkkit's controls: what panels otherwise each made themselves.
# Every one is on its page of the gallery (gallerygui.py, `uipreview`), in every state, and works in both styles.
#
#   busy(button, True)            working: the button keeps its width, shows a spinner, takes no clicks
#   confirm(text, ask, fn, …)     a button that asks once: press, then press again within 3 s
#   actions(cancel, …, save)      the buttons under a form or a dialog, on the right, the main one last
#   field(title, control, …)      a control with its name above, help or an error below: f.error("…"), f.error(None)
#   search(placeholder, …)        Escape clears it, and leaves it when it's empty
#   password(…), readonly(text)   a hidden text with its eye; a value to select and copy, not to change
#   text_area(…)                  several lines; .text() and .set_text()
#   choice(options, …)            segments for a few short options, a dropdown for more (Terminal: always a dropdown)
#   item(lead, title, sub, …)     a list's row: an icon, two lines, what can be done at the right
#   empty(glyph, title, text, …)  nothing here: why, and the button that starts it
#   loading(text)                 a spinner, once it takes longer than half a second
#   failed(text, retry)           what went wrong, and Try again
#   carded(page)                  a page of rule_heading()s and setting_row()s, each heading's rows made one card
#   carded_rows(list)             the same for a list whose headings are rows of it
#   style_choice(view, file)      Terminal / Modern: for the panels that switch it
#   group(title, *rows, note=)    gtkkit's setting rows on one topic; off(row, why) turns one off and says why
#   pages()                       a Gtk.Stack whose pages fade into each other
#   segments(options, …)          one of 2 to 5, all in view (more: gtkkit's dropdown)
#   Span(times, current, …)       a stretch of time: ready ones, or a first and a last day clicked in one calendar
#   Reorder(moved, order, units)  a list whose rows are dragged to another place: the row is lifted, the others make room
import calendar, datetime, math, os, subprocess

from gtkkit import hushed, Gdk, GLib, Graphene, Gsk, Gtk, animations_on, box, button, dropdown, gliding, icon, label, rule_heading, themelib

BUSY_AFTER = 500   # ms: anything quicker shows no spinner (it would only flash)


def moves():
    """Whether anything may animate: a style that does, and Settings → Animations on."""
    return themelib.style() != themelib.TERMINAL and animations_on()


def pages():
    return Gtk.Stack(hexpand=True, transition_type=Gtk.StackTransitionType.CROSSFADE if moves() else Gtk.StackTransitionType.NONE,
                     transition_duration=130)


def busy(b, on):
    """While a button's work runs. The spinner is the one thing that may turn: it goes when the work ends."""
    if on == getattr(b, "is_busy", False):
        return
    b.is_busy = on
    if on:
        b.idle_child = b.get_child()
        b.set_size_request(b.get_width() or b.measure(Gtk.Orientation.HORIZONTAL, -1)[1], -1)
        b.set_can_target(False)
        b.add_css_class("busy")

        def show():
            b.busy_timer = 0
            b.set_child(Gtk.Spinner(spinning=True, halign=Gtk.Align.CENTER))
            return False
        b.busy_timer = GLib.timeout_add(BUSY_AFTER, show)
    else:
        if b.busy_timer:
            GLib.source_remove(b.busy_timer)
        b.set_child(b.idle_child)
        b.set_size_request(-1, -1)
        b.set_can_target(True)
        b.remove_css_class("busy")


def confirm(text, ask, fn, *classes, icon=None, seconds=3):
    """Asks before what can't be undone, on the button itself: the first press turns it red and says `ask`, a
    second one within `seconds` does it. It never gets narrower than either text, so nothing beside it moves."""
    pages = Gtk.Stack(hhomogeneous=True, transition_type=Gtk.StackTransitionType.NONE)
    for name, t in (("idle", text), ("ask", ask)):
        made = button(t, lambda: None, icon=icon)
        face = made.get_child()
        made.set_child(None)
        face.set_halign(Gtk.Align.CENTER)
        pages.add_named(face, name)
    timer = [0]

    def calm():
        if timer[0]:
            GLib.source_remove(timer[0])
            timer[0] = 0
        pages.set_visible_child_name("idle")
        b.remove_css_class("armed")

    def late():
        timer[0] = 0
        calm()
        return False

    def press():
        if timer[0]:
            calm()
            fn()
        else:
            b.add_css_class("armed")
            pages.set_visible_child_name("ask")
            timer[0] = GLib.timeout_add(int(seconds * 1000), late)
    b = button("", press, *(classes or ("danger",)))
    b.set_child(pages)
    b.connect("unrealize", lambda *_: calm())   # closed while asking: no timer left behind
    return b


def actions(*buttons):
    row = box(False, 8, *buttons, classes=("actions",))
    row.set_halign(Gtk.Align.END)
    return row


def field(title, control, help=None, optional=False):
    """The error takes the help's place, so a form moves only when there was no help. It goes as soon as the
    text changes: check again when the user leaves the field or saves, not on every key."""
    name = box(False, 6, label(title, "field-title"))
    if optional:
        name.append(label("optional", "setting-sub"))
    about = help if hushed(help) else None
    help = None if about else help
    note = label(help or "", "setting-sub", wrap=True)
    under = Gtk.Revealer(child=note, reveal_child=bool(help), transition_duration=150 if moves() else 0)
    f = box(True, 6, name, control, under, classes=("field",))
    f.set_tooltip_text(about)
    control.update_property([Gtk.AccessibleProperty.LABEL], [title])

    def error(text):
        for w, cls in ((control, "invalid"), (note, "red")):
            (w.add_css_class if text else w.remove_css_class)(cls)
        if text or help:   # without either, the words stay while it closes
            note.set_label(text or help)
        under.set_reveal_child(bool(text or help))
        control.update_state([Gtk.AccessibleState.INVALID],
                             [int(Gtk.AccessibleInvalidState.TRUE if text else Gtk.AccessibleInvalidState.FALSE)])
    f.error = error
    f.control = control
    changed = control.buffer if isinstance(control, TextArea) else control
    if isinstance(control, (Gtk.Editable, TextArea)):
        changed.connect("changed", lambda *_: control.has_css_class("invalid") and error(None))
    return f


def search(placeholder="Search", on_change=None, leave=None):
    """on_change(text) once typing pauses. Escape clears; on an empty one it calls `leave` (back to the list)."""
    e = Gtk.SearchEntry(placeholder_text=placeholder)
    if on_change:
        e.connect("search-changed", lambda w: on_change(w.get_text()))
    e.connect("stop-search", lambda w: w.set_text("") if w.get_text() else leave and leave())
    return e


def password(placeholder=""):
    return Gtk.PasswordEntry(placeholder_text=placeholder, show_peek_icon=True)


def readonly(text):
    return Gtk.Entry(text=text, editable=False, css_classes=["readonly"])


class TextArea(Gtk.Overlay):
    """Grows from `lines` to `most` lines with its text, then scrolls. Tab goes on to the next control. pad: px over and
    under the text (more, for one with a button in it)."""

    def __init__(self, text="", placeholder="", lines=3, most=8, pad=7):
        super().__init__(css_classes=["area"])
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                 left_margin=11, right_margin=11, top_margin=pad, bottom_margin=pad)
        self.buffer = self.view.get_buffer()
        line = self.view.create_pango_layout("Ag").get_pixel_size()[1]
        self.set_child(gliding(Gtk.ScrolledWindow(child=self.view, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                                  min_content_height=line * lines + 2 * pad, max_content_height=line * most + 2 * pad)))
        hint = self.hint = label(placeholder, "area-hint", ellipsize=True)
        hint.set_can_target(False)
        hint.set_valign(Gtk.Align.START)
        hint.set_margin_start(11)
        hint.set_margin_top(pad)
        self.add_overlay(hint)
        self.buffer.connect("changed", lambda b: hint.set_visible(b.get_char_count() == 0))
        self.set_text(text)

    def text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), False)

    def set_text(self, text):
        self.buffer.set_text(text)


def text_area(text="", placeholder="", lines=3, most=8, pad=7):
    return TextArea(text, placeholder, lines, most, pad)


def segments(options, current, on_change):
    """options: [(value, text)]. Left / Right move between them, as in any group of choices."""
    row = box(False, 0, classes=("segments",))
    row.set_halign(Gtk.Align.START)
    row.set_valign(Gtk.Align.CENTER)
    first = None
    for value, text in options:
        b = Gtk.ToggleButton(label=text, active=value == current, group=first)
        first = first or b
        b.connect("toggled", lambda w, v=value: w.get_active() and on_change(v))
        row.append(b)
    return row


def _day(d, year=True):
    return f"{d.day} {d:%b}" + (f" {d.year}" if year else "")


class Span(Gtk.MenuButton):
    """A stretch of time, in one button that says it. times: [(value, text)], the ready ones; current: one of them, or
    (first, last), two dates. on_change(value or (first, last)). In its calendar the first click is a day, the second
    makes it a stretch; no day after today."""
    __gtype_name__ = "DotSpan"

    def __init__(self, times, current, on_change):
        super().__init__(css_classes=["span"], valign=Gtk.Align.CENTER)
        self.times, self.value, self.on_change = times, current, on_change
        self.start = None       # the first day, while the last isn't clicked yet
        self.words = label("", ellipsize=True)
        self.words.set_hexpand(True)
        self.set_child(box(False, 8, icon("\uf073"), self.words, icon("\uf078", "span-arrow")))
        self.ready = box(True, 2, classes=("span-times",))
        self.month_name = label("", "bold", xalign=0.5)
        self.month_name.set_hexpand(True)
        self.next = button("\u2192", lambda: self.turn(1), "flat", "small", tooltip="Next month")
        self.days = Gtk.Grid(column_homogeneous=True, row_spacing=2)
        self.note = label("", "setting-sub", xalign=0.5)
        month = box(True, 8, box(False, 4, button("\u2190", lambda: self.turn(-1), "flat", "small", tooltip="Previous month"), self.month_name, self.next),
                    self.days, self.note, classes=("span-month",))
        self.pop = Gtk.Popover(child=box(False, 0, self.ready, month), css_classes=["span-pop"])
        self.set_popover(self.pop)
        import popups
        self.set_create_popup_func(lambda _b: (self.opened(), popups.fit(self.pop)))
        self.say()

    def say(self):
        v = self.value
        if isinstance(v, tuple):
            a, b = v
            self.words.set_text(_day(a) if a == b else f"{_day(a, a.year != b.year)} \u2013 {_day(b)}")
        else:
            self.words.set_text(dict(self.times).get(v, ""))

    def opened(self):
        self.start = None
        at = self.value[1] if isinstance(self.value, tuple) else datetime.date.today()
        self.month = at.replace(day=1)
        self.paint()

    def turn(self, by):
        n = self.month.year * 12 + self.month.month - 1 + by
        self.month = datetime.date(n // 12, n % 12 + 1, 1)
        self.paint()

    def choose(self, value):
        self.value, self.start = value, None
        self.say()
        self.pop.popdown()
        self.on_change(value)

    def click(self, day):
        if self.start is None:
            self.start = day
            self.paint()
        else:
            self.choose((min(self.start, day), max(self.start, day)))

    def paint(self):
        for old in list(self.ready):
            self.ready.remove(old)
        for v, text in self.times:
            on = v == self.value and self.start is None
            tick = icon("\uf00c", "span-tick")
            tick.set_opacity(1 if on else 0)
            words = label(text)
            words.set_hexpand(True)
            b = Gtk.Button(child=box(False, 12, words, tick), css_classes=["flat", *(["on"] if on else [])])
            b.connect("clicked", lambda _b, v=v: self.choose(v))
            self.ready.append(b)
        for old in list(self.days):
            self.days.remove(old)
        today = datetime.date.today()
        self.month_name.set_text(f"{self.month:%B %Y}")
        self.next.set_sensitive(self.month < today.replace(day=1))
        a, b = (self.start, self.start) if self.start else self.value if isinstance(self.value, tuple) else (None, None)
        weeks = calendar.Calendar(calendar.SUNDAY).monthdatescalendar(self.month.year, self.month.month)
        for x, d in enumerate(weeks[0]):
            self.days.attach(label(f"{d:%a}"[:2], "chead", xalign=0.5), x, 0, 1, 1)
        for y in range(6):      # always six: the next month's button stays where it is
            for x in range(7):
                d = weeks[y][x] if y < len(weeks) else None
                if d is None or d.month != self.month.month:
                    self.days.attach(Gtk.Box(css_classes=["span-none"]), x, y + 1, 1, 1)
                    continue
                looks = ["flat", "span-day"]
                if a and a <= d <= b:
                    looks += ["in"] + (["first"] if d == a else []) + (["last"] if d == b else [])
                if d == today:
                    looks.append("today")
                cell = Gtk.Button(label=str(d.day), css_classes=looks, sensitive=d <= today)
                cell.update_property([Gtk.AccessibleProperty.LABEL], [_day(d)])
                cell.connect("clicked", lambda _b, d=d: self.click(d))
                self.days.attach(cell, x, y + 1, 1, 1)
        self.note.set_text(f"From {_day(self.start)} to\u2026" if self.start else "Click the first day, then the last")


def choice(options, current, on_change):
    if 2 <= len(options) <= 4 and sum(len(t) for _v, t in options) <= 28:
        return segments(options, current, on_change)
    return dropdown(options, current, on_change)


def item(lead, title, sub=None, *controls):
    """lead: an icon or a mark (None: none). Its lines fade where they're cut."""
    text = box(True, 1, label(title, "bold", ellipsize=True), *([label(sub, "setting-sub", ellipsize=True)] if sub else []))
    text.set_hexpand(True)
    row = box(False, 12, *([lead] if lead else []), text, *controls, classes=("item",))
    for w in (row.get_first_child(), text, *controls):
        w.set_valign(Gtk.Align.CENTER)
    return row


def _notice(lead, title, text, buttons, *classes, about=None):
    lead.set_halign(Gtk.Align.CENTER)
    b = box(True, 4, lead, label(title, "bold", xalign=0.5, wrap=True), *([label(text, "setting-sub", xalign=0.5, wrap=True)] if text else []),
            classes=("notice", *classes))
    if about:
        b.set_tooltip_text(about)
    if buttons:
        row = box(False, 8, *buttons)
        row.set_halign(Gtk.Align.CENTER)
        row.set_margin_top(10)
        b.append(row)
    b.set_valign(Gtk.Align.CENTER)
    b.set_vexpand(True)
    return b


def empty(glyph, title, text=None, *buttons):
    """text: Stays(…) when it's a reason; what it only explains is the tooltip in Modern."""
    about = text if hushed(text) else None
    return _notice(icon(glyph, "notice-icon", size=28), title, None if about else text, buttons, about=about)


def empty_row(glyph, title, text=None, *buttons):
    """empty() as the only row of a list."""
    return Gtk.ListBoxRow(child=empty(glyph, title, text, *buttons), selectable=False, activatable=False)


def failed(text, retry=None, title="That didn't work"):
    return _notice(icon("\uf071", "notice-icon", "red", size=28), title, text, [button("Try again", retry)] if retry else [])


def loading(text="Loading"):
    """Its spinner waits: what comes within half a second shows none. It goes with the box, so it never turns unseen."""
    spin = Gtk.Spinner(width_request=20, height_request=20)
    b = _notice(spin, text, None, ())
    b.set_opacity(0)
    timer = [0]

    def show():
        timer[0] = 0
        b.set_opacity(1)
        spin.start()
        return False

    def hide(*_):
        if timer[0]:
            GLib.source_remove(timer[0])
            timer[0] = 0
        spin.stop()
    b.connect("map", lambda *_: timer.__setitem__(0, GLib.timeout_add(BUSY_AFTER, show)))
    b.connect("unmap", hide)
    return b


def carded(page):
    """Modern: what follows each rule_heading() goes into one card, a line between the rows. Text right after the
    heading explains the group and stays above its card; text after the last row stays below it. Terminal: as it was.
    The rows stay the same widgets, so a page that fills or changes them later doesn't notice."""
    card, last = None, None
    for w in list(page):
        if w.has_css_class("rule-head"):
            card = last = None
            continue
        if w.has_css_class("setting-sub"):   # a note
            w.add_css_class("below" if card else "above")
            last = w
            continue
        if w.has_css_class("bare"):   # stands by itself: a page's own head, the button under a form
            card = last = None
            continue
        if w.has_css_class("page-title") or isinstance(w, Gtk.FlowBox):
            continue
        if card is None:
            before = w.get_prev_sibling()
            page.remove(w)
            card = box(True, 0, classes=("card", "group"))
            page.insert_child_after(card, before)
        else:
            page.remove(w)
            if last:   # a note between rows belongs to the row above it
                page.remove(last)
                last.remove_css_class("below")
                card.append(box(True, 0, last, classes=("part",)))
        last = None
        if not (w.has_css_class("setting") or w.has_css_class("capture") or w.has_css_class("banner")):
            w.add_css_class("part-rows")
        card.append(w)
    return page


def grouped(page):
    """Modern: setting rows that follow each other in a page without headings go into one card. After every repaint."""
    card = None
    for w in list(page):
        if not w.has_css_class("setting"):
            card = None
            continue
        if card is None:
            card = box(True, 0, classes=("card", "group"))
            page.insert_child_after(card, w.get_prev_sibling())
        page.remove(w)
        card.append(w)


def carded_rows(lst):
    """Modern: in a list whose headings are rows, the rows under each heading look like one card. After every rebuild."""
    lst.add_css_class("cards")
    rows = list(lst)

    def plain(i):   # a heading, or what isn't in a card (an empty state)
        if not 0 <= i < len(rows):
            return True
        child = rows[i].get_child()
        return child.has_css_class("rule-head") or child.has_css_class("notice")
    for i, row in enumerate(rows):
        for name, on in (("in", not plain(i)), ("first", not plain(i) and plain(i - 1)), ("last", not plain(i) and plain(i + 1))):
            (row.add_css_class if on else row.remove_css_class)(name)


def style_choice(view, file):
    """The style of every panel: (the control, what goes to the next one, for a key). Choosing one closes this panel and opens it again in it (`theme style`): a window keeps
    the style it was made in."""
    here = os.path.dirname(os.path.abspath(__file__))
    ids = themelib.styles()

    def pick(sid):
        if sid != themelib.style():
            subprocess.Popen(["sh", "-c", '"$0" style "$1"; exec "$2"', os.path.join(here, "..", "..", "bin", "theme"), sid,
                              os.path.abspath(file)], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            view.close()
    return (segments if len(ids) <= 4 else dropdown)(
        [(i, themelib.style_info(i).get("name", "Terminal")) for i in ids], themelib.style(), pick), \
        lambda: pick(ids[(ids.index(themelib.style()) + 1) % len(ids)])


def group(title, *rows, note=None):
    """Modern puts the rows in one card with a line between them; Terminal keeps its rule and lines."""
    for r in rows:   # a title without an explanation: level with a taller control
        r.get_first_child().set_valign(Gtk.Align.CENTER)
    rows = box(True, 0, *rows, classes=("card", "group"))
    head = box(True, 2, rule_heading(title), *([label(note, "setting-sub", wrap=True)] if note and not hushed(note) else []))
    head.set_tooltip_text(note if hushed(note) else None)
    return box(True, 8, head, rows)


def form_head(title, sub, *buttons):
    """A form page's head: what it makes or changes, its buttons at the right end, the main one last. sub: Stays(…) for
    where it goes; an explanation is the title's tooltip."""
    note = label("" if hushed(sub) else sub, "setting-sub", ellipsize=True)
    note.set_visible(bool(note.get_text()))
    note.connect("notify::label", lambda w, _p: w.set_visible(bool(w.get_text())))
    words = box(True, 2, label(title, "heading", "display"), note)
    words.set_hexpand(True)
    words.set_valign(Gtk.Align.CENTER)
    words.set_tooltip_text(sub if hushed(sub) else None)
    for b in buttons:
        b.set_valign(Gtk.Align.CENTER)
    head = box(False, 8, words, *buttons)
    head.note = note   # what came of a button (a test) can take its place
    return head


def tiles(options, current, on_change, into=None):
    """A form's first choice, as tiles over its whole width. options: [(value, glyph, title, sub)]."""
    row, first = into or box(False, 12), None
    row.set_spacing(12)
    row.set_homogeneous(True)
    for value, glyph, title, sub in options:
        pic = Gtk.CenterBox(center_widget=icon(glyph), css_classes=["fact"], valign=Gtk.Align.CENTER)
        b = Gtk.ToggleButton(child=box(False, 12, pic, label(title, "bold", ellipsize=True)), active=value == current, group=first,
                             css_classes=["choice-tile"], tooltip_text=sub)
        first = first or b
        b.connect("toggled", lambda w, v=value: w.get_active() and on_change(v))
        row.append(b)
    return row


def beside(*widgets, spacing=14):
    """Equal widths next to each other, from the top: a form's columns (spacing 20), two short fields in one line."""
    row = box(False, spacing, *widgets)
    row.set_homogeneous(True)
    for w in widgets:
        w.set_valign(Gtk.Align.START)
    return row


def part(*fields):
    """A form's fields that belong together, on a card. No heading: their names say it."""
    return box(True, 14, *fields, classes=("card", "form-card"))


def off(row, why):
    """A row that can't be used now: its controls off, and the reason in place of the explanation."""
    text = row.get_first_child()
    if hushed(why):   # (what it explained is no use while it's off)
        row.set_tooltip_text(why)
        row.add_css_class("off")
        for c in list(row)[1:]:
            c.set_sensitive(False)
        return row
    old = text.get_first_child().get_next_sibling()
    if old:
        text.remove(old)
    text.append(label(why, "setting-sub", wrap=True))
    row.add_css_class("off")
    c = text.get_next_sibling()
    while c:
        c.set_sensitive(False)
        c = c.get_next_sibling()
    return row


class Curtain(Gtk.Widget):
    """Its child as seen down to an edge: show(px), None for all of it. What's below the edge is cut, the child itself
    stays as it is; whoever has several moves one edge over all of them (agentsgui's projects fold so)."""
    __gtype_name__ = "DotCurtain"

    def __init__(self, child):
        super().__init__(overflow=Gtk.Overflow.HIDDEN)
        self.child, self.px = child, None
        child.set_parent(self)

    def show(self, px):
        if px != self.px:
            self.px = px
            self.queue_resize()

    def full(self):
        return self.child.measure(Gtk.Orientation.VERTICAL, -1)[1]

    def do_measure(self, way, size):
        low, nat, _, _ = self.child.measure(way, size)
        if way == Gtk.Orientation.VERTICAL and self.px is not None:
            low = nat = min(nat, self.px)
        return low, nat, -1, -1

    def do_size_allocate(self, w, h, _base):
        self.child.allocate(w, max(h, self.child.measure(Gtk.Orientation.VERTICAL, w)[0]), -1, None)

    def do_dispose(self):
        if self.child:
            self.child.unparent()
            self.child = None
        Gtk.Widget.do_dispose(self)


class Reorder(Gtk.ListBox):
    """A list whose rows are dragged to another place, by anywhere on them. The row itself is lifted onto a card
    (.lift-card) and follows the mouse, never leaving the list; the others move aside, so the gap is where it will land;
    let go, it settles there, then moved(row, to) is called. Near an edge the list scrolls. Esc puts it back.

    order(rows)   told each new order meanwhile (a row's number can follow)
    units(row)    what row moves among: a list of units, each the rows that go together (a heading and its rows), row
                  in one of them; `to` is a place among them. The rest of the list stays, faded. None: it can't be
                  dragged. Without units: every row by itself, among all of them.
    done()        it's over, moved or not

    `held` is True from the lift until it has settled: don't rebuild the list then."""
    __gtype_name__ = "DotReorder"
    FAR, EASE = 6, 45_000    # px before a press is a drag; µs in which a row does two thirds of its way
    EDGE, SPEED = 40, 900    # px from the edge of what's seen where the list starts to scroll; px a second at the edge
    PAD = 6                  # px of that space the card keeps under the last row
    ASIDE = .4               # how much of the rows that can't make way is still seen

    def __init__(self, moved, order=None, units=None, done=None, **kw):
        super().__init__(**{"selection_mode": Gtk.SelectionMode.NONE, **kw})
        self.moved, self.order, self.units, self.done = moved, order, units, done
        self.held, self.row, self.tick, self.last = False, None, 0, 0
        self.over = False   # this press has had its drag (put back with Esc, or not one to drag)
        self.off = []       # unit -> px it's drawn away from its place
        self.card = self.scroller = self.keys = None
        drag = self.drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        drag.connect("drag-begin", lambda *_: setattr(self, "over", False))
        drag.connect("drag-update", self.pulled)
        drag.connect("drag-end", lambda *_: self.let_go())
        drag.connect("cancel", lambda *_: self.let_go(back=True))
        self.add_controller(drag)
        self.connect("unmap", lambda *_: self.rest())

    def rows(self):
        out, child = [], self.get_first_child()
        while child:
            if isinstance(child, Gtk.ListBoxRow):
                out.append(child)
            child = child.get_next_sibling()
        return out

    # ---- the mouse ----
    def pulled(self, drag, _dx, dy):
        if self.over:
            return
        if self.row is None:
            ok, _x, y = drag.get_start_point()
            row = self.get_row_at_y(int(y)) if ok and not self.held else None
            if row is None or abs(dy) < self.FAR:
                return
            if not self.lift(row, y):
                self.over = True
                return
            drag.set_state(Gtk.EventSequenceState.CLAIMED)   # no longer a click on the row
        self.pull(dy)

    def lift(self, row, y=0):
        """False: it has nowhere to go."""
        self.all = self.rows()
        units = self.units(row) if self.units else [[r] for r in self.all]
        units = [[r for r in u if r.get_visible()] for u in units or []]
        if len(units) < 2:
            return False
        self.rest()
        self.held, self.row, self.list, self.press = True, row, units, y
        self.at = self.to = next(i for i, u in enumerate(units) if row in u)
        ends = [(u[0].compute_bounds(self)[1], u[-1].compute_bounds(self)[1]) for u in units]
        self.tops = [(a.get_y(), b.get_y() + b.get_height() - a.get_y()) for a, b in ends]
        # what's between two places stays between them, whichever units they hold
        self.gaps = [b[0] - a[0] - a[1] for a, b in zip(self.tops, self.tops[1:])] + [0]
        moving = {r for u in units for r in u}
        self.still, self.aside = [r for r in self.all if r not in moving], 0.0
        self.off = [0.0] * len(units)
        # (a unit may end in a row that is only space, .spacer: moved with it, only PAD of it on the card)
        last = units[self.at][-1]
        self.spare = max(0, last.get_height() - self.PAD) if getattr(last, "spacer", False) else 0
        for r in units[self.at]:
            r.add_css_class("lifted")
        self.add_css_class("moving")   # (the row under the mouse isn't pointed at)
        # what it lies on: solid, or the rows it passes over show through it
        self.card = Gtk.Box(css_classes=["lift-card"], can_target=False)
        self.card.set_parent(self)
        self.place_card()
        root = self.get_root()
        root.lifted = self   # (no tooltip meanwhile: tips.py)
        self.keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # Esc is this one's first
        self.keys.connect("key-pressed", lambda _c, key, *_: key == Gdk.KEY_Escape and self.let_go(back=True))
        root.add_controller(self.keys)
        self.scroller = self.get_ancestor(Gtk.ScrolledWindow)
        if self.scroller:
            bar = self.scroller.get_vadjustment()
            self.seen, self.follow = bar.get_value(), bar.connect("value-changed", self.scrolled)
        self.set_cursor_from_name("grabbing")
        return True

    def place_card(self):
        r = self.list[self.at][0].compute_bounds(self)[1]
        w, h = max(1, round(r.get_width())), max(1, round(self.tops[self.at][1] - self.spare))
        self.card.measure(Gtk.Orientation.HORIZONTAL, -1)
        self.card.measure(Gtk.Orientation.VERTICAL, w)
        self.card.allocate(w, h, -1, Gsk.Transform().translate(Graphene.Point().init(r.get_x(), r.get_y())))

    def do_size_allocate(self, w, h, base):
        Gtk.ListBox.do_size_allocate(self, w, h, base)
        if self.card:
            self.place_card()

    def pull(self, dy):
        self.dy = dy
        top, high = self.tops[self.at]
        first, (end, tall) = self.tops[0][0], self.tops[-1]
        self.reach = first - top, end + tall - high - top
        here = self.off[self.at] = max(self.reach[0], min(dy, self.reach[1]))
        # a unit makes way once the lifted one is half over it
        to = self.at
        for i, (y, h) in enumerate(self.tops):
            if i > self.at and top + here + high > y + h / 2:
                to = max(to, i)
            elif i < self.at and top + here < y + h / 2:
                to = min(to, i)
        if to != self.to:
            self.to = to
            self.told()
        self.go()

    def told(self):
        if self.order:
            self.order([r for i in self.now() for r in self.list[i]])

    def now(self):
        """The units (by their number) in the order they'd have now."""
        out = [i for i in range(len(self.list)) if i != self.at]
        out.insert(self.to, self.at)
        return out

    def let_go(self, back=False):
        """Settles in the gap, or back where it was. True: there was a drag to end (Esc is used up)."""
        if self.row is None or not self.held:
            return False
        if back and self.to != self.at:
            self.to = self.at
            self.told()
        self.row, self.set_down, self.over = None, self.row, back
        self.loosen()
        self.go()
        return True

    def loosen(self):
        """The window as it was before the lift."""
        root = self.get_root()
        if self.keys:
            if root:
                root.remove_controller(self.keys)
                root.lifted = None
            self.keys = None
        if self.scroller:
            self.scroller.get_vadjustment().disconnect(self.follow)
            self.scroller = None
        self.set_cursor(None)

    # ---- the list scrolling under it ----
    def scrolled(self, bar):
        """The wheel, or an edge: the row stays under the mouse."""
        by, self.seen = bar.get_value() - self.seen, bar.get_value()
        if self.row is not None and by:
            self.pull(self.dy + by)

    def edge(self):
        """How fast to scroll (px a second), the mouse being where it is."""
        if self.row is None or not self.scroller:
            return 0
        ok, at = self.compute_point(self.scroller, Graphene.Point().init(0, self.press + self.dy))
        if not ok:
            return 0
        bar, here, seen = self.scroller.get_vadjustment(), self.off[self.at], self.scroller.get_height()
        up, down = self.EDGE - at.y, at.y - seen + self.EDGE
        # as far as it can go, and until its own end is in sight
        top = at.y - self.press - self.dy + self.tops[self.at][0] + here
        if up > 0 and (here > self.reach[0] or top < 0) and bar.get_value() > bar.get_lower():
            return -self.SPEED * min(1, up / self.EDGE)
        if down > 0 and (here < self.reach[1] or top + self.tops[self.at][1] > seen) and bar.get_value() < bar.get_upper() - bar.get_page_size():
            return self.SPEED * min(1, down / self.EDGE)
        return 0

    # ---- the movement ----
    def goals(self):
        """Where each unit is on its way to, from its own place."""
        out, y = [0.0] * len(self.list), self.tops[0][0]
        for place, i in enumerate(self.now()):
            out[i] = y - self.tops[i][0]
            y += self.tops[i][1] + self.gaps[place]
        return out

    def smooth(self):
        root = self.get_root()
        return bool(root and root.has_css_class("motion") and animations_on())

    def go(self):
        if self.tick:
            return
        if self.smooth() or self.edge():
            self.last = 0
            self.tick = self.add_tick_callback(self.step)
        if not self.smooth():
            self.near(1)
            if self.row is None:
                self.settled()

    def near(self, part):
        """Everything that much of its way further; True: all of it is there."""
        there = True
        for i, goal in enumerate(self.goals()):
            if i == self.at and self.row is not None:   # in your hand
                continue
            left = goal - self.off[i]
            self.off[i] = goal if abs(left) < .5 else self.off[i] + left * part
            there = there and self.off[i] == goal
        goal = 1.0 if self.row is not None else 0.0
        left = goal - self.aside
        self.aside = goal if abs(left) < .02 else self.aside + left * part
        self.queue_draw()
        return there and self.aside == goal

    def step(self, _w, clock):
        now = clock.get_frame_time()
        past = min(now - self.last, 32_000) if self.last else 0
        self.last = now
        speed = self.edge()
        if speed:
            bar = self.scroller.get_vadjustment()
            bar.set_value(bar.get_value() + speed * past / 1e6)   # -> scrolled -> pull
        there = self.near(1 - math.exp(-past / self.EASE) if self.smooth() else 1) and not speed
        if there:
            self.tick = 0
            if self.row is None:
                self.settled()
        return not there

    def settled(self):
        if not self.held:
            return
        row, at, to = self.set_down, self.at, self.to
        self.put_down()
        if to == at:
            self.off = []
            self.queue_draw()
        def tell():   # drawn in their new places until the list is made again
            if to != at:
                self.moved(row, to)
            if self.done:
                self.done()
        GLib.idle_add(lambda: tell() and False)

    def put_down(self):
        self.held = False
        for r in self.list[self.at]:
            r.remove_css_class("lifted")
        self.remove_css_class("moving")
        if self.card:
            self.card.unparent()
            self.card = None

    def rest(self):
        """Every row in its own place, at once."""
        if self.tick:
            self.remove_tick_callback(self.tick)
        if self.held:
            self.loosen()
            self.put_down()
        self.tick, self.off, self.row = 0, [], None

    def do_snapshot(self, snap):
        if self.off and not self.held and self.rows() != self.all:   # made again since
            self.off = []
        if not self.off:
            return Gtk.ListBox.do_snapshot(self, snap)
        if self.held:   # the gap it will land in
            r = self.list[self.at][0].compute_bounds(self)[1]
            shape, tint = Gsk.RoundedRect(), self.get_color()
            shape.init_from_rect(Graphene.Rect().init(r.get_x(), r.get_y() + self.goals()[self.at], r.get_width(), self.tops[self.at][1] - self.spare),
                                 8 if moves() else 0)
            tint.alpha *= .05
            snap.push_rounded_clip(shape)
            snap.append_color(tint, shape.bounds)
            snap.pop()
        if self.still:
            snap.push_opacity(1 - (1 - self.ASIDE) * self.aside)
            for r in self.still:
                self.snapshot_child(r, snap)
            snap.pop()
        for i in [i for i in range(len(self.list)) if i != self.at] + [self.at]:   # the lifted one over the others
            snap.save()
            snap.translate(Graphene.Point().init(0, self.off[i]))
            if i == self.at and self.card:
                self.snapshot_child(self.card, snap)
            for r in self.list[i]:
                self.snapshot_child(r, snap)
            snap.restore()
