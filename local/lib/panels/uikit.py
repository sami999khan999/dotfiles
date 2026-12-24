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
import os, subprocess

from gtkkit import GLib, Gtk, animations_on, box, button, dropdown, icon, label, rule_heading, themelib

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
    note = label(help or "", "setting-sub", wrap=True)
    under = Gtk.Revealer(child=note, reveal_child=bool(help), transition_duration=150 if moves() else 0)
    f = box(True, 6, name, control, under, classes=("field",))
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
    """Grows from `lines` to `most` lines with its text, then scrolls. Tab goes on to the next control."""

    def __init__(self, text="", placeholder="", lines=3, most=8):
        super().__init__(css_classes=["area"])
        self.view = Gtk.TextView(wrap_mode=Gtk.WrapMode.WORD_CHAR, accepts_tab=False,
                                 left_margin=11, right_margin=11, top_margin=7, bottom_margin=7)
        self.buffer = self.view.get_buffer()
        line = self.view.create_pango_layout("Ag").get_pixel_size()[1]
        self.set_child(Gtk.ScrolledWindow(child=self.view, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                          min_content_height=line * lines + 14, max_content_height=line * most + 14))
        hint = label(placeholder, "area-hint")
        hint.set_can_target(False)
        hint.set_valign(Gtk.Align.START)
        hint.set_margin_start(11)
        hint.set_margin_top(7)
        self.add_overlay(hint)
        self.buffer.connect("changed", lambda b: hint.set_visible(b.get_char_count() == 0))
        self.set_text(text)

    def text(self):
        return self.buffer.get_text(*self.buffer.get_bounds(), False)

    def set_text(self, text):
        self.buffer.set_text(text)


def text_area(text="", placeholder="", lines=3, most=8):
    return TextArea(text, placeholder, lines, most)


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


def choice(options, current, on_change):
    if themelib.style() != themelib.TERMINAL and 2 <= len(options) <= 4 and sum(len(t) for _v, t in options) <= 28:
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


def _notice(lead, title, text, buttons, *classes):
    lead.set_halign(Gtk.Align.CENTER)
    b = box(True, 4, lead, label(title, "bold", xalign=0.5, wrap=True), *([label(text, "setting-sub", xalign=0.5, wrap=True)] if text else []),
            classes=("notice", *classes))
    if buttons:
        row = box(False, 8, *buttons)
        row.set_halign(Gtk.Align.CENTER)
        row.set_margin_top(10)
        b.append(row)
    b.set_valign(Gtk.Align.CENTER)
    b.set_vexpand(True)
    return b


def empty(glyph, title, text=None, *buttons):
    return _notice(icon(glyph, "notice-icon", size=28), title, text, buttons)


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
    if themelib.style() == themelib.TERMINAL:
        return page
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
    if themelib.style() == themelib.TERMINAL:
        return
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
    if themelib.style() == themelib.TERMINAL:
        return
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
    head = box(True, 2, rule_heading(title), *([label(note, "setting-sub", wrap=True)] if note else []))
    return box(True, 8, head, rows)


def off(row, why):
    """A row that can't be used now: its controls off, and the reason in place of the explanation."""
    text = row.get_first_child()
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
