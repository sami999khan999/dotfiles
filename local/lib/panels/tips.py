# tips.py — the panels' own tooltips, in both styles. gtkkit puts one Tips on every window (ViewHost.build_window),
# so a widget only needs what it always had: button(…, tooltip="Mute (m)") or set_tooltip_text().
#
# GTK gives each tooltip a small window of its own (a popup surface), which came out stretched and without its
# background. This one is a label inside the panel's window: always sharp, never outside it. A key at the end in
# brackets, or a tooltip that is only a key, is drawn as a key cap.
#
# A menu (a popover) is a surface of its own that a label in the window can't lie over: its items' tooltips are a small
# popover beside it (MenuTips), in the same look.
#
# A widget whose tooltip depends on where the mouse is (a chart, a label that's cut) has tip_at(x, y) instead:
# the text or None, or (text, (x, y, width, height)) for a part of it.
import re

from gi.repository import Gdk, GLib, Graphene, Gtk, Pango

DELAY, NEXT = 450, 60       # ms before the first; moving on to another widget while one shows, or just did
GAP, EDGE = 6, 8            # px from its widget, and from the window's edge
WIDE = 46                   # characters to a line
KEY = r"(?:(?:Ctrl|Shift|Alt|Super)(?: ?\+ ?|$))*(?:Enter|Esc|Del|Delete|Space|Tab|Backspace|Home|End|F\d{1,2}|[A-Za-z0-9/?.,\[\]+-]|[←→↑↓]{1,2})?"
KEYS = rf"{KEY}(?: / {KEY})*"

CSS = """
.tip { background: #1f2233; color: #c0caf5; border: 1px solid #3b4261; padding: 5px 9px; }
.tip .cap { color: #a9b1d6; background: #292e42; border: 1px solid #3b4261; padding: 0 5px; font-size: 9pt; }
.tip .press { color: #a9b1d6; }
"""


def parts(text):
    """(what it says, its keys): "Mute (m)" is ("Mute", "m"), "Ctrl+O" is ("", "Ctrl+O")."""
    text = text.strip()
    if text and re.fullmatch(KEYS, text):
        return "", text
    m = re.fullmatch(rf"(.*\S) \(({KEYS})\)", text, re.S)
    return (m[1][0].upper() + m[1][1:], m[2]) if m and m[2] else (text, "")


def snug(label, text, wide):
    """The text in the label, broken where it wraps: a label that wraps by itself is as wide as if it hadn't, and the
    tooltip had an empty strip at its right."""
    layout = label.create_pango_layout(text)
    layout.set_wrap(Pango.WrapMode.WORD_CHAR)
    layout.set_width(layout.get_context().get_metrics(None, None).get_approximate_char_width() * wide)
    raw = text.encode()
    lines = [raw[l.start_index:l.start_index + l.length].decode().rstrip() for l in layout.get_lines_readonly()]
    label.set_text("\n".join(lines))


class Tips:
    def __init__(self, win, overlay):
        self.win = win
        self.words = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=WIDE)
        self.cap = Gtk.Label(css_classes=["cap"], valign=Gtk.Align.CENTER)
        self.box = Gtk.Box(spacing=8, css_classes=["tip"], can_target=False, visible=False,
                           halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.box.append(self.words)
        self.box.append(self.cap)
        overlay.add_overlay(self.box)
        self.on = None        # (widget, text) it shows or waits to show
        self.timer = 0
        self.last = 0         # when one was last up: the next comes at once
        motion = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", self.moved)
        motion.connect("motion", self.moved)
        motion.connect("leave", lambda *_: self.hide())
        win.add_controller(motion)
        for c in (Gtk.GestureClick(button=0), Gtk.EventControllerKey(),
                  Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)):
            c.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
            c.connect("pressed" if isinstance(c, Gtk.GestureClick) else
                      "key-pressed" if isinstance(c, Gtk.EventControllerKey) else "scroll", self.dismiss)
            win.add_controller(c)

    def dismiss(self, *_):
        """Clicked, typed or scrolled: gone, until the mouse is on something else."""
        on = self.on
        self.hide()
        self.on, self.last = on, 0
        return False

    def find(self, x, y):
        """The innermost widget under the mouse that has something to say: (widget, text, its area in the window)."""
        w = self.win.pick(x, y, Gtk.PickFlags.INSENSITIVE)
        while w is not None and w is not self.win:
            text, part = None, None
            if hasattr(w, "tip_at"):
                ok, p = self.win.compute_point(w, Graphene.Point().init(x, y))
                text = w.tip_at(p.x, p.y) if ok else None
                if isinstance(text, tuple):
                    text, part = text
            else:
                text = w.get_tooltip_text()
            if w.get_has_tooltip():
                w.set_has_tooltip(False)   # GTK's own stays away; the text is kept
            if text:
                ok, r = w.compute_bounds(self.win)
                if ok:
                    area = r.get_x(), r.get_y(), r.get_width(), r.get_height()
                    if part:
                        area = area[0] + part[0], area[1] + part[1], part[2], part[3]
                    return w, text, area
            w = w.get_parent()
        return None

    def moved(self, motion, x, y):
        event = motion.get_current_event()
        if event is not None and event.get_surface() != self.win.get_surface():   # over a menu of the window's
            return self.hide()
        if getattr(self.win, "lifted", None):   # a row is being dragged (uikit.Reorder)
            return self.hide()
        menu = getattr(self.win, "menu_up", None)   # one is open (popups.popup): a tip would lie under it
        if menu is not None and menu.get_mapped():
            return self.hide()
        found = self.find(x, y)
        if not found:
            return self.hide()
        w, text, area = found
        if self.on == (w, text):
            return
        self.hide()
        self.on = (w, text)
        soon = GLib.get_monotonic_time() - self.last < 300_000
        self.timer = GLib.timeout_add(NEXT if soon else DELAY, self.show, w, text, area, x, y)

    def hide(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.box.get_visible():
            self.box.set_visible(False)
            self.box.remove_css_class("shown")
            self.last = GLib.get_monotonic_time()
        self.on = None

    def show(self, w, text, area, x, y):
        self.timer = 0
        if not w.get_mapped():   # redrawn away meanwhile
            self.on = None
            return False
        words, keys = parts(text)
        (self.words.remove_css_class if words else self.words.add_css_class)("press")
        self.cap.set_text(keys)
        self.cap.set_visible(bool(keys))
        self.box.set_margin_start(0)
        self.box.set_margin_top(0)
        self.box.set_visible(True)
        snug(self.words, words or "Press", WIDE)   # (seen first: its font is known then)
        width, height = self.win.get_width(), self.win.get_height()
        wide = min(self.box.measure(Gtk.Orientation.HORIZONTAL, -1)[1], width - 2 * EDGE)
        high = self.box.measure(Gtk.Orientation.VERTICAL, wide)[1]
        ax, ay, aw, ah = area
        middle = x if aw > 200 else ax + aw / 2          # a whole row's: by the mouse
        top, bottom = (y - 8, y + 16) if ah > 80 else (ay, ay + ah)
        below = bottom + GAP
        if below + high > height - EDGE and top - GAP - high >= EDGE:
            below = top - GAP - high
        self.box.set_margin_start(round(max(EDGE, min(middle - wide / 2, width - EDGE - wide))))
        self.box.set_margin_top(round(max(EDGE, min(below, height - EDGE - high))))
        GLib.idle_add(lambda: self.box.add_css_class("shown") and False)
        return False


class MenuTips:
    """The tooltips of what's in a popover: to the right of the item, where the pointer isn't on its way to the next one."""
    def __init__(self, pop):
        self.pop, self.on, self.timer, self.up, self.last = pop, None, 0, None, 0
        motion = Gtk.EventControllerMotion(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        motion.connect("enter", self.moved)
        motion.connect("motion", self.moved)
        motion.connect("leave", lambda *_: self.hide())
        pop.add_controller(motion)
        click = Gtk.GestureClick(button=0, propagation_phase=Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_: self.hide())
        pop.add_controller(click)
        pop.connect("closed", lambda *_: self.hide())

    def moved(self, _c, x, y):
        w = self.pop.pick(x, y, Gtk.PickFlags.INSENSITIVE)
        while w is not None and w is not self.pop and not w.get_tooltip_text():
            w = w.get_parent()
        if w is None or w is self.pop:
            return self.hide()
        if w.get_has_tooltip():
            w.set_has_tooltip(False)   # GTK's own stays away; the text is kept
        if self.on is w:
            return
        soon = GLib.get_monotonic_time() - self.last < 300_000
        self.hide()
        self.on = w
        self.timer = GLib.timeout_add(NEXT if soon else DELAY, self.show, w)

    def hide(self):
        if self.timer:
            GLib.source_remove(self.timer)
            self.timer = 0
        if self.up:
            self.up.popdown()
            self.up.unparent()
            self.up, self.last = None, GLib.get_monotonic_time()
        self.on = None

    def show(self, w):
        self.timer = 0
        ok, r = w.compute_bounds(self.pop)
        if not w.get_mapped() or not ok:
            self.on = None
            return False
        words, keys = parts(w.get_tooltip_text() or "")
        line = Gtk.Box(spacing=8, css_classes=["tip", "shown"])
        if words:
            line.append(Gtk.Label(label=words, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=34))
        if keys:
            line.append(Gtk.Label(label=keys, css_classes=["cap"], valign=Gtk.Align.CENTER))
        at = Gdk.Rectangle()
        at.x, at.y, at.width, at.height = round(r.get_x()), round(r.get_y()), round(r.get_width()), round(r.get_height())
        up = self.up = Gtk.Popover(child=line, autohide=False, has_arrow=False, can_target=False, can_focus=False,
                                   position=Gtk.PositionType.RIGHT, css_classes=["tip-menu"])
        up.set_parent(self.pop)
        up.set_pointing_to(at)
        up.set_offset(GAP + 2, 0)
        if words:
            snug(line.get_first_child(), words, 34)
        SHOW(up)
        return False


SHOW = Gtk.Popover.popup   # GTK's own: popups.popup is for menus


def on_menu(pop):
    if not hasattr(pop, "tips"):
        pop.tips = MenuTips(pop)
