# popups.py — what opens over a panel, kept inside its window. gtkkit puts both in place for every panel (at its
# end, and ViewHost.build_window), so a panel's code stays GTK's own:
#
#   pop.popup()             a menu that has no room on its side of the button opens on the one with the most, and scrolls
#                           if it's still too tall. GTK lets it run off the screen: the last items were cut
#   Gtk.AlertDialog(…)      a question (message, detail, buttons) in the window, the rest blurred and darkened,
#                           as the screen is behind a popup. GTK's is a
#                           window of its own, which Hyprland gave another size than its contents: a frame off its card
#   Layer                   the same for a panel's own dialog, with fields or a list in it (Projects, Commit)
#
# A menu a Gtk.MenuButton opens doesn't come through popup(): pick.set_create_popup_func(lambda b: fit(b.get_popover())).
from gi.repository import Gdk, GLib, Graphene, Gsk, Gtk, Pango

import tips
from themelib import recolor

EDGE = 8   # px between a menu and the window's edge

CSS = """
.ask { background: #1a1b26; border: 1px solid alpha(#3b4261, .7); }
.ask-paper { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.ask-question { font-weight: 700; font-size: 12pt; }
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
    if pop.get_root():   # typing leaves GTK's focus rings on: a click then drew one round the button and the first row. A key brings it back
        pop.get_root().set_focus_visible(False)


def soft(host):
    """A picture of what the window shows, blurred as the screen is behind a popup (None: the blur is off, Appearance, or
    nothing is drawn yet). Made once, a quarter of the size: blurring the page itself was done again at each frame."""
    from gtkkit import backdrop_setting, blur_settings
    blur, page = blur_settings(), host.outer
    w, h, small = page.get_width(), page.get_height(), .25
    if not backdrop_setting()[0] or not blur["enabled"] or not w or not host.win.get_renderer():
        return None
    radius = int(blur["size"]) * 2 ** int(blur["passes"]) * 2 * small   # (gtkkit's Backdrop)
    back, far = Gdk.RGBA(), 3 * radius
    back.parse(recolor("#16161e"))
    snap = Gtk.Snapshot()
    snap.push_blur(radius)
    snap.append_color(back, Graphene.Rect().init(-far, -far, w * small + 2 * far, h * small + 2 * far))   # the edges fade to it, not to nothing
    snap.save()
    snap.scale(small, small)
    Gtk.WidgetPaintable.new(page).snapshot(snap, w, h)
    snap.restore()
    snap.pop()
    return host.win.get_renderer().render_texture(snap.to_node(), Graphene.Rect().init(0, 0, w * small, h * small))


class Layer(Gtk.Box):
    """A dialog over a panel's window, looking as a popup does: an icon and the title, what it says on a page, the buttons
    under it, the window behind blurred. fill() it, open(host), close(); up: it's open. Both ways it moves (.ask in the
    style, only with animations on). beside: called for a click next to it."""
    __gtype_name__ = "DialogLayer"
    GOES = 150   # ms the closing takes (the style's)

    def __init__(self, wide=-1, beside=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["ask-dim"])
        self.up, self.over, self.host, self.picture, self.going = False, None, None, None, 0
        self.card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, css_classes=["ask"], halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER,
                            vexpand=True, margin_start=16, margin_end=16, margin_top=16, margin_bottom=16)
        self.card.set_size_request(wide, -1)
        self.append(self.card)
        click = Gtk.GestureClick()
        click.connect("pressed", lambda _g, _n, x, y: beside and self.pick(x, y, Gtk.PickFlags.DEFAULT) is self and beside())
        self.add_controller(click)

    def fill(self, title, widgets, buttons, icon="", spacing=10):
        """title: words, or a head of its own. icon: a glyph before the words."""
        from gtkkit import icon as drawn
        while w := self.card.get_first_child():
            self.card.remove(w)
        if isinstance(title, str):
            words = Gtk.Label(label=title, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, max_width_chars=44, hexpand=True,
                              css_classes=["ask-question"])   # (.ask-title is agentmux's own card's)
            title = Gtk.Box(spacing=12)
            if icon:
                glyph = drawn(icon, "head-icon")
                glyph.set_valign(Gtk.Align.START)
                glyph.set_margin_top(3)   # level with the title's first line
                title.append(glyph)
            title.append(words)
        title.add_css_class("ask-head-row")
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing, css_classes=["ask-paper"])
        for w in widgets:
            page.append(w)
        row = Gtk.Box(spacing=8, css_classes=["ask-buttons"])
        row.append(Gtk.Box(hexpand=True))
        for b in buttons:
            row.append(b)
        for w in (title, *([page] if widgets else []), row):
            self.card.append(w)

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        whole, dark = Graphene.Rect().init(0, 0, w, h), Gdk.RGBA()
        if self.host:   # the first frame: the page under it has just been drawn (asked before, it's empty when a redraw is due)
            self.picture, self.host = soft(self.host), None
        if self.picture:
            snap.append_scaled_texture(self.picture, Gsk.ScalingFilter.LINEAR, whole)
        dark.parse(recolor("#0e0e13"))
        dark.alpha = .3 if self.picture else .72
        snap.append_color(dark, whole)
        Gtk.Box.do_snapshot(self, snap)

    def open(self, host):
        if self.up:
            return
        if self.over:   # still on its way out
            self.gone()
        self.up, self.over, self.under = True, host.over, host.outer
        self.host = host
        self.under.set_can_focus(False)   # the keys stay on the question
        self.set_can_target(True)
        self.over.add_overlay(self)
        self.insert_before(self.over, host.toast)   # messages and tooltips stay over it
        self.moving = host.win.has_css_class("motion")
        self.add_css_class("shown") if not self.moving else GLib.timeout_add(16, lambda: (self.up and self.add_css_class("shown")) and False)

    def close(self):
        """What's under it is there to use at once; it fades over that."""
        if not self.up:
            return
        self.up = False
        self.under.set_can_focus(True)
        self.set_can_target(False)
        self.remove_css_class("shown")
        if self.moving:
            self.going = GLib.timeout_add(self.GOES, lambda: (setattr(self, "going", 0), self.gone()) and False)
        else:
            self.gone()

    def gone(self):
        if self.going:
            GLib.source_remove(self.going)
            self.going = 0
        if self.over:
            self.over.remove_overlay(self)
        self.over = self.picture = self.host = None
        return False


class Ask:
    """Gtk.AlertDialog's own calls (choose, choose_finish), drawn in the panel's window. icon: a glyph before the question."""
    def __init__(self, message="", detail="", buttons=(), cancel_button=-1, default_button=-1, icon="", **_):
        self.message, self.detail, self.buttons, self.icon = message, detail, list(buttons) or ["Close"], icon
        self.cancel, self.default = cancel_button, default_button
        self.answer = -1

    def choose(self, parent, _cancellable=None, done=None):
        self.done, self.before = done, parent.get_focus()
        self.made = []
        for i, text in enumerate(self.buttons):
            # what it does stands out: in red when it ends something (No is what Enter does then), else as any main button
            b = Gtk.Button(label=text, css_classes=[] if i == self.cancel else ["primary"] if i == self.default else ["danger-fill"])
            b.connect("clicked", lambda _b, i=i: self.end(i))
            self.made.append(b)
        words = Gtk.Label(label=self.detail or "", xalign=0, wrap=True, max_width_chars=52, hexpand=True, css_classes=["sub"])
        self.layer = Layer(beside=lambda: self.end(self.cancel))
        self.layer.fill(self.message, [words] if self.detail else [], self.made, self.icon)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.layer.add_controller(keys)
        self.layer.open(parent.panel_host)   # every panel's window has it (ViewHost.build_window)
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
        if not self.layer.up:
            return
        self.layer.close()
        self.answer = answer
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
