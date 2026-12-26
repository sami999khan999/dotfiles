# popups.py — what opens over a panel, kept inside its window. gtkkit puts both in place for every panel (at its
# end, and ViewHost.build_window), so a panel's code stays GTK's own:
#
#   pop.popup()             a menu that has no room on its side of the button opens on the one with the most, and scrolls
#                           if it's still too tall. GTK lets it run off the screen: the last items were cut
#   Gtk.AlertDialog(…)      a question (message, detail, buttons) as a card in the window, the rest dimmed. GTK's is a
#                           window of its own, which Hyprland gave another size than its contents: a frame off its card
#
# A menu a Gtk.MenuButton opens doesn't come through popup(): pick.set_create_popup_func(lambda b: fit(b.get_popover())).
from gi.repository import Gdk, Graphene, Gtk

import tips

EDGE = 8   # px between a menu and the window's edge

CSS = """
.ask-dim { background: alpha(#16161e, .72); }
.ask { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); padding: 20px 22px; }
.ask-title { font-weight: 700; font-size: 12pt; }
"""

_popup = Gtk.Popover.popup
_scrolled = None   # gtkkit.scrolled, given by install()


def fit(pop):
    """Before pop opens: above or below its button, where it fits or there's the most room, scrolling if it's taller."""
    parent = pop.get_parent()
    win = parent.get_root() if parent else None
    if win is None or not win.get_height():
        return
    pointed, at = pop.get_pointing_to()
    if not pointed:
        at = Gdk.Rectangle()
        at.width, at.height = parent.get_width(), parent.get_height()
    ok, top = parent.compute_point(win, Graphene.Point().init(at.x, at.y))
    child = pop.get_child()
    if not ok or not child:
        return
    if not hasattr(pop, "fit_side"):
        pop.fit_side = pop.get_position()   # its own, whichever it got the last time
    if getattr(pop, "fit_scroll", None) is child:
        child.set_max_content_height(-1)   # its whole height again, for the measuring
    tall = pop.get_first_child().measure(Gtk.Orientation.VERTICAL, -1)[1]   # its frame: closed, pop itself says 0
    TOP, BOTTOM = Gtk.PositionType.TOP, Gtk.PositionType.BOTTOM
    side, room = pop.fit_side, win.get_height() - 2 * EDGE
    if side in (TOP, BOTTOM):
        space = {TOP: top.y - EDGE, BOTTOM: win.get_height() - EDGE - (top.y + at.height)}
        if tall > space[side]:
            side = max(space, key=space.get)
        room = space[side]
        pop.set_position(side)
    if tall <= room:
        return
    around = tall - child.measure(Gtk.Orientation.VERTICAL, -1)[1]
    if not isinstance(child, Gtk.ScrolledWindow):
        pop.set_child(None)
        child = pop.fit_scroll = _scrolled(child)
        child.set_propagate_natural_height(True)
        child.set_propagate_natural_width(True)
        pop.set_child(child)
    elif getattr(pop, "fit_scroll", None) is not child:
        return   # a list that scrolls by itself, with a height of its own
    child.set_max_content_height(max(int(room - around), 80))


def popup(pop):
    fit(pop)
    tips.on_menu(pop)
    if pop.get_root():
        pop.get_root().menu_up = pop   # (tips.py: none under it)
    _popup(pop)


class Ask:
    """Gtk.AlertDialog's own calls (choose, choose_finish), drawn in the panel's window."""
    def __init__(self, message="", detail="", buttons=(), cancel_button=-1, default_button=-1, **_):
        self.message, self.detail, self.buttons = message, detail, list(buttons) or ["Close"]
        self.cancel, self.default = cancel_button, default_button
        self.answer = -1

    def choose(self, parent, _cancellable=None, done=None):
        host = parent.panel_host   # every panel's window has it (ViewHost.build_window)
        self.done, self.over, self.under = done, host.over, host.outer
        self.before = parent.get_focus()
        title = Gtk.Label(label=self.message, xalign=0, wrap=True, max_width_chars=44, css_classes=["ask-title"])
        words = Gtk.Label(label=self.detail or "", xalign=0, wrap=True, max_width_chars=52, css_classes=["sub"],
                          visible=bool(self.detail))
        row = Gtk.Box(spacing=8, halign=Gtk.Align.END, margin_top=10)
        self.made = []
        for i, text in enumerate(self.buttons):
            # what it does stands out, in red: a question is only asked before something ends
            b = Gtk.Button(label=text, css_classes=["flat"] if i == self.cancel else ["danger"])
            b.connect("clicked", lambda _b, i=i: self.end(i))
            row.append(b)
            self.made.append(b)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, css_classes=["ask"], halign=Gtk.Align.CENTER,
                       valign=Gtk.Align.CENTER, margin_start=16, margin_end=16, margin_top=16, margin_bottom=16)
        for w in (title, words, row):
            card.append(w)
        self.dim = Gtk.Box(css_classes=["ask-dim"])
        card.set_hexpand(True)
        self.dim.append(card)
        beside = Gtk.GestureClick()   # a click beside the card: no
        beside.connect("pressed", lambda _g, _n, x, y: self.dim.pick(x, y, Gtk.PickFlags.DEFAULT) is self.dim and self.end(self.cancel))
        self.dim.add_controller(beside)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.dim.add_controller(keys)
        self.under.set_can_focus(False)   # the keys stay on the question
        self.over.add_overlay(self.dim)
        self.made[max(self.default, 0)].grab_focus()

    def key(self, _c, keyval, _code, _state):
        if keyval == Gdk.KEY_Escape:
            self.end(self.cancel)
        elif keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Left, Gdk.KEY_Right):
            now = next((i for i, b in enumerate(self.made) if b.has_focus()), 0)
            back = keyval in (Gdk.KEY_ISO_Left_Tab, Gdk.KEY_Left)
            self.made[(now + (-1 if back else 1)) % len(self.made)].grab_focus()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            return False   # the button with the focus
        return True

    def end(self, answer):
        if self.dim is None:
            return
        self.under.set_can_focus(True)
        self.over.remove_overlay(self.dim)
        self.dim, self.answer = None, answer
        if self.before and self.before.get_root():
            self.before.grab_focus()
        if self.done:
            self.done(self, None)

    def choose_finish(self, _result):
        return self.answer


def install(scrolled):
    global _scrolled
    _scrolled = scrolled
    Gtk.Popover.popup = popup
    Gtk.AlertDialog = Ask
