#!/usr/bin/env panel
# themegui.py — the colour theme picker (GTK 4): Super + Shift + T, or Settings → Theme & fonts. Running
# it again closes it.
#
# Every theme beside each other: a small desktop drawn in its colours and in the panel style in use, its name, what
# it's like, its colours. Enter, a double-click or the button uses the chosen one: `theme apply <id>`
# (local/bin/theme) makes the files and reloads what's running. Under them the panel style, for every theme.
#
#   ← →  choose     Enter  use it     s  the other panel style     Esc  close
import math, os, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import hushed, Gdk, GLib, Gtk, View, box, button, label, run

from gtkkit import themelib
from uikit import style_choice

THEME = os.path.expanduser("~/.local/bin/theme")
MODERN = True   # one layout in every style
W, H = 290, 168   # a preview at least: three themes share the window's width, more scroll
CSS = """
.theme-card { border: 1px solid alpha(#3b4261, .7); padding: 10px; }
.theme-card:hover { background: alpha(#292e42, .35); }
.theme-card.chosen { border-color: #6b8fe0; background: alpha(#292e42, .5); }
.theme-name { font-weight: 700; font-size: 12pt; }
.theme-on { color: #9ece6a; }
"""
STRIP = ("base", "overlay", "accent", "alert", "green", "amber", "magenta", "cyan")   # the dots under a name


def hexrgb(h):
    return tuple(int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))


def sketch(colors):
    """A small desktop in the theme's colours: the bar, a window with its list, two cards. Modern's shapes are
    round, Terminal's square with a line under each title."""
    c = {k: hexrgb(v) for k, v in colors.items()}
    area = Gtk.DrawingArea(content_width=W, content_height=H)

    def draw(_a, cr, w, h):
        def rect(col, x, y, rw, rh, r=0, line=None):
            r = r if MODERN else 0
            cr.new_sub_path()
            if r:
                for cx, cy, a in ((x + rw - r, y + r, -90), (x + rw - r, y + rh - r, 0), (x + r, y + rh - r, 90), (x + r, y + r, 180)):
                    cr.arc(cx, cy, r, math.radians(a), math.radians(a + 90))
                cr.close_path()
            else:
                cr.rectangle(x, y, rw, rh)
            cr.set_source_rgb(*c[col])
            cr.fill_preserve() if line else cr.fill()
            if line:
                cr.set_source_rgb(*c[line])
                cr.set_line_width(1)
                cr.stroke()
        rect("bg", 0, 0, w, h, 8)
        for i in range(5):   # the bar: workspaces, a title, the clock
            rect("accent" if i == 0 else "muted", 12 + i * 12, 8, 6, 6, 3)
        rect("subtext", w / 2 - 24, 10, 48, 3, 1)
        rect("muted", w - 44, 10, 32, 3, 1)
        x, y, ww, wh = 10.5, 22.5, w - 21, h - 33
        rect("base", x, y, ww, wh, 7, "line")
        side = 78
        rect("text", x + 10, y + 11, 34, 4, 2)
        if not MODERN:
            rect("line", x + 10, y + 21, ww - 20, 1)
            rect("accent", x + 10, y + 20, 34, 2)
            rect("line", x + side, y + 28, 1, wh - 36)
        for i in range(5):
            top = y + 30 + i * 18
            if i == 1:
                rect("overlay", x + 6, top - 6, side - 12, 16, 4)
            rect("accent" if i == 1 else "muted", x + 11, top, 5, 5, 2)
            rect("text" if i == 1 else "subtext", x + 22, top + 1, (34, 40, 28, 36, 24)[i], 3, 1)
        cx, cw = x + side + 8, (ww - side - 24) / 2
        for i, (a, b) in enumerate((("green", .7), ("amber", .45))):   # two readings
            px = cx + i * (cw + 8)
            rect("surface", px, y + 28.5, cw, 38, 5, "line")
            rect("muted", px + 8, y + 37, 22, 3, 1)
            rect("overlay", px + 8, y + 52, cw - 16, 4, 2)
            rect(a, px + 8, y + 52, (cw - 16) * b, 4, 2)
        rect("surface", cx, y + 74.5, cw * 2 + 8, wh - 83, 5, "line")
        for i, dot in enumerate(("alert", "magenta", "cyan")):
            ty = y + 84 + i * 13
            if ty + 6 < y + wh - 10:
                rect(dot, cx + 8, ty, 5, 5, 2)
                rect("subtext", cx + 20, ty + 1, (70, 52, 84)[i], 3, 1)
        rect("accent", cx + cw * 2 - 32, y + wh - 24, 32, 11, 4)
    area.set_draw_func(draw)
    return area


class Themes(View):
    floats = False   # picked from and gone: over its backdrop in every style
    title = "Theme"
    icon = "\U000f03d8"   # palette
    subtitle = "colours of the whole desktop"
    interval = 0
    hints = [("←→", "choose"), ("Enter", "use it"), ("Esc", "close")]
    css = CSS

    def __init__(self):
        super().__init__()
        self.ids = themelib.ids()
        self.now = themelib.active()
        self.chosen = self.ids.index(self.now)
        self.cards = []
        self.next_style = None

    def build(self):
        self.row = box(False, 16)
        self.row.set_homogeneous(True)
        self.row.set_valign(Gtk.Align.CENTER)
        for edge in ("start", "end"):
            getattr(self.row, f"set_margin_{edge}")(20)
        # no scrollbar (EXTERNAL): it was drawn over the cards, and the row follows the chosen one by itself
        self.scroller = Gtk.ScrolledWindow(vscrollbar_policy=Gtk.PolicyType.NEVER,
                                           hscrollbar_policy=Gtk.PolicyType.EXTERNAL, vexpand=True, child=self.row)
        for i, tid in enumerate(self.ids):
            self.cards.append(self.card(i, tid))
            self.row.append(self.cards[-1])
        self.use = button("Use", self.apply, "primary", tooltip="Enter")
        self.use.set_focusable(False)
        foot = box(False, 12)
        if len(themelib.styles()) > 1:
            control, self.next_style = style_choice(self, __file__)
            self.hints = [*self.hints[:2], ("s", "panel style"), self.hints[-1]]
            foot.append(label("Panel style", "dim"))
            foot.append(control)
        gap = Gtk.Box(hexpand=True)
        foot.append(gap)
        foot.append(self.use)
        for w in foot:
            w.set_valign(Gtk.Align.CENTER)
        for edge in ("start", "end"):
            getattr(foot, f"set_margin_{edge}")(20)
        foot.set_margin_bottom(16)
        page = box(True, 16, self.scroller, foot)
        page.set_margin_top(16)
        # the keys before any widget: the header's Close button has the focus when the window opens,
        # and would take Enter for itself
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", lambda _c, keyval, _code, state: self.key(keyval, state))
        self.window.add_controller(keys)
        self.show_chosen()
        return page

    def card(self, i, tid):
        data = themelib.load(tid)
        name = label(data["name"], "theme-name")
        name.set_hexpand(True)
        top = box(False, 8, name, *([label("In use", "theme-on")] if tid == self.now else []))
        top.set_margin_top(10)
        about = label(data.get("description", ""), "setting-sub", wrap=True)
        about.set_max_width_chars(1)   # as wide as the preview, on as many lines as it takes
        about.set_valign(Gtk.Align.START)
        about.set_vexpand(True)
        about.set_visible(not hushed(data.get("description")))
        strip = Gtk.DrawingArea(content_width=len(STRIP) * 20, content_height=10, halign=Gtk.Align.START)
        colors = {**data["colors"], **data.get("shown", {})}
        strip.set_draw_func(self.draw_strip, colors)
        strip.set_margin_top(8)
        card = box(True, 2, sketch(colors), top, about, strip, classes=("theme-card",))
        if not about.get_visible():
            card.set_tooltip_text(data["description"])
        click = Gtk.GestureClick()
        click.connect("pressed", lambda _g, n, *_: self.click(i, n))
        card.add_controller(click)
        return card

    def draw_strip(self, _a, cr, _w, h, colors):
        for n, role in enumerate(STRIP):
            cr.set_source_rgb(*hexrgb(colors[role]))
            if MODERN:
                cr.arc(n * 20 + h / 2, h / 2, h / 2, 0, math.tau)
            else:
                cr.rectangle(n * 20, 0, 16, h)
            cr.fill()

    def show_chosen(self):
        for i, card in enumerate(self.cards):
            (card.add_css_class if i == self.chosen else card.remove_css_class)("chosen")
        now = self.ids[self.chosen] == self.now
        self.use.set_label(f"Use {themelib.load(self.ids[self.chosen])['name']}")
        self.use.set_opacity(0 if now else 1)   # its card says "In use"; the room stays, so nothing moves
        self.use.set_sensitive(not now)
        GLib.idle_add(self.follow)

    def follow(self):
        """More themes than fit: the chosen one in view."""
        ok, at = self.cards[self.chosen].compute_bounds(self.row)
        if ok:
            self.scroller.get_hadjustment().clamp_page(at.get_x(), at.get_x() + at.get_width() + 40)
        return False

    def move(self, step):
        self.chosen = (self.chosen + step) % len(self.ids)
        self.show_chosen()

    def click(self, i, times):
        self.chosen = i
        self.show_chosen()
        if times == 2:
            self.apply()

    def apply(self):
        tid = self.ids[self.chosen]
        self.close()
        if tid != self.now:   # the popup first: applying restarts the bar and the apps behind it
            subprocess.Popen([THEME, "apply", tid], start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def key(self, keyval, state):
        if keyval in (Gdk.KEY_Left, Gdk.KEY_h):
            self.move(-1)
        elif keyval in (Gdk.KEY_Right, Gdk.KEY_l):
            self.move(1)
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.apply()
        elif keyval == Gdk.KEY_s and self.next_style:
            self.next_style()
        else:
            return False
        return True


def make():
    return Themes()


def main():
    run(make(), "panels.theme", (1060, 480))


if __name__ == "__main__":
    main()
