#!/usr/bin/env python3
# ccgui.py — the Control Center as a GTK window: workspace 10's app (tiled, not a popup).
# Five cards, all visible at once, in the look of the terminal version (controlcenter.py):
#
#   ┌──────────── Workspaces ─────────────┐ ┌────────────── System ───────────────┐
#   └─────────────────────────────────────┘ └─────────────────────────────────────┘
#   ┌──── Shortcuts ────┐ ┌────── Audio ──────┐ ┌───── Network ─────┐
#   └───────────────────┘ └───────────────────┘ └───────────────────┘
#
# (Class "cc-card": GTK themes style ".card" with their own background.)
# Every card has the same chrome: icon + title with dim details on the right, an underline that's
# blue under the title, the content, and its own key hints on the last line. The content is the
# panel's compact view (wsgui, sysgui, keysgui, audiogui, netgui with compact=True).
# Click a card (or Tab into it) to focus it: blue border; keys go to it.
import importlib, os, subprocess, sys, time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import GLib, Gtk, View, box, button, icon, label, run, scrolled, themelib
import uiframe

# (module, column, row, width) on a 6-column grid: two cards on top, three below
TILES = [("wsgui", 0, 0, 3), ("sysgui", 3, 0, 3),
         ("keysgui", 0, 1, 2), ("audiogui", 2, 1, 2), ("netgui", 4, 1, 2)]

MODERN = True   # one layout in every style
CSS = """
.cc-card { border: 1px solid alpha(#3b4261, .9); padding: 10px 14px 8px 14px; }
.cc-card.focused { border-color: #6b8fe0; }
.card-icon { color: #6b8fe0; }
.card-title { font-weight: 700; }
.card-line-lead { min-height: 2px; background: #6b8fe0; }
.card-line { min-height: 2px; background: #292e42; }
.card-foot { margin-top: 6px; }
/* the cards' lists are dense, like the terminal: one line per row */
.cc-card list > row { padding: 1px 6px; border-left: none; }
.cc-card list > row:selected { background: #292e42; }
"""


class ControlCenter(View):
    title, subtitle = "Control Center", ""
    interval = 0.5   # how often to check which cards are due a refresh
    header = False   # the cards have their own
    footer = False   # …and their own key hints

    def __init__(self):
        super().__init__()
        self.views = [importlib.import_module(m).make() for m, *_ in TILES]
        for v in self.views:
            v.compact = True   # before their css: a card may need less of it than its panel
        self.css = CSS + "".join(v.css for v in self.views)
        self.current = self.views[0]
        self.cards, self.infos, self.foots = {}, {}, {}
        self.last = {}   # view -> time of its last refresh

    @property
    def hints(self):
        return self.current.hints

    def build(self):
        # tight from top to bottom: all five cards on a 768 px screen, under the bar
        grid = Gtk.Grid(row_spacing=10, column_spacing=14, row_homogeneous=True, column_homogeneous=True)
        for edge, px in (("start", 14), ("end", 14), ("top", 8), ("bottom", 8)):
            getattr(grid, f"set_margin_{edge}")(px)
        for v, (_, col, row, width) in zip(self.views, TILES):
            v.host = self.host           # say(), typing(), close() go to this window
            v.on_change = lambda v=v: self.paint_chrome(v)   # a card that updates on its own (no timer)
            grid.attach(self.card(v), col, row, width, 1)
        self.focus(self.current)
        GLib.idle_add(self.settle, grid)
        # the focused card's mark goes with the keyboard at once: at the next refresh it hopped, a second after opening
        self.window.connect("notify::focus-widget", lambda *_: self.follow_focus())
        if MODERN:   # a dashboard, after Overview: a greeting over the cards, the bigger windows a click away
            for edge in ("start", "end", "top", "bottom"):   # the same room on every side of the page
                getattr(grid, f"set_margin_{edge}")(8)
            grid.set_row_spacing(8)
            grid.set_column_spacing(8)
            self.hello, self.today = label("", "title"), label("", "setting-sub")
            self.greet()
            self.today.set_valign(Gtk.Align.BASELINE_CENTER)
            self.hello.set_hexpand(False)
            words = box(False, 12, self.hello, self.today)   # one line: the height is the cards'
            words.set_hexpand(True)
            head = box(False, 8, words, *(button(text, lambda f=f: self.launch(f), "flat", icon=glyph)
                                          for text, glyph, f in (("Overview", "\U000f0570", "overviewgui.py"),
                                                                 ("Themes", "\U000f03d8", "themegui.py"),
                                                                 ("Settings", "\uf013", "settingsgui.py"))),
                       classes=("stage-head", "cc-head"))
            for w in list(head)[1:]:
                w.set_valign(Gtk.Align.CENTER)
            return uiframe.stacked(head, box(True, 0, grid, classes=("cc-page",)))
        return grid

    def greet(self):
        now = datetime.now()
        part = "morning" if 5 <= now.hour < 12 else "afternoon" if now.hour < 18 else "evening"
        self.hello.set_text(f"Good {part}")
        self.today.set_text(f"{now:%A} {now.day} {now:%B}")

    def card(self, v):
        lead = box(False, 10, icon(v.icon, "card-icon"), label(v.title, "card-title"))
        info = label("", "dim", xalign=1.0, ellipsize=True)
        self.infos[v] = info
        # the underline: blue under the icon and title, dark grey after
        under_lead = Gtk.Box(css_classes=["card-line-lead"])
        group = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)
        group.add_widget(lead)
        group.add_widget(under_lead)
        underline = box(False, 0, under_lead, Gtk.Box(hexpand=True, css_classes=["card-line"]))
        underline.set_margin_top(6)
        underline.set_margin_bottom(10)
        content = v.build()
        if v.title in ("System", "Network", "Workspaces"):   # the other two scroll: a card's never taller than its place
            content = scrolled(content)
        content.set_vexpand(True)
        foot = label("", "card-foot", markup=True, ellipsize=True)
        if v.hints:   # its keys (System's line is its load): Modern shows them on the focused card only
            foot.add_css_class("keys")
        self.foots[v] = foot
        if MODERN:   # no line under the title: the card's edge is enough
            underline = Gtk.Box(height_request=8)
            lead.set_margin_start(2)
        if not MODERN:
            top = box(False, 12, lead, info)
        else:   # a card's head as Overview's: its icon in a square, the name, what it says under it, and
            # the whole panel a click away, for what the card leaves out
            info.set_xalign(0)
            info.set_hexpand(True)
            words = box(True, 1, label(v.title, "card-title"), info)
            words.set_hexpand(True)
            top = box(False, 12, uiframe.tile(v.icon, "card-pic"), words,
                      button("", lambda: self.open_panel(v), "flat", "small", icon="\uf08e", tooltip=f"Open {v.title}"))
            for w in list(top):
                w.set_valign(Gtk.Align.CENTER)
            underline = Gtk.Box(height_request=9)
        card = box(True, 0, top, underline, content, foot, classes=("cc-card",))
        card.set_hexpand(True)
        click = Gtk.GestureClick()   # a click anywhere in the card focuses it
        click.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        click.connect("pressed", lambda *_, v=v: self.focus(v))
        card.add_controller(click)
        self.cards[v] = card
        self.paint_chrome(v)
        return card

    def open_panel(self, v):
        self.launch(next(m for (m, *_), view in zip(TILES, self.views) if view is v) + ".py")

    def launch(self, file):
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), file)], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def paint_chrome(self, v):
        self.infos[v].set_text(v.tile_info)
        if MODERN:   # a card with nothing to say keeps its name level with its icon
            self.infos[v].set_visible(bool(v.tile_info))
        self.foots[v].set_markup(v.tile_footer)

    def settle(self, grid):
        """Every card starts at its top, and stays put when focus moves inside it: GTK otherwise
        scrolls a card to whatever widget gets the keyboard."""
        def walk(w):
            if isinstance(w, Gtk.Viewport):
                w.set_scroll_to_focus(False)
            if isinstance(w, Gtk.ScrolledWindow):
                w.get_vadjustment().set_value(0)
            c = w.get_first_child()
            while c:
                walk(c)
                c = c.get_next_sibling()
        walk(grid)
        return False

    def focus(self, v):
        self.cards[self.current].remove_css_class("focused")
        self.current = v
        self.cards[v].add_css_class("focused")

    def follow_focus(self):
        """Tab moves the keyboard between cards: the focused card is the one holding it."""
        w = self.window.get_focus() if self.window else None
        while w is not None:
            for v, card in self.cards.items():
                if w is card:
                    if v is not self.current:
                        self.focus(v)
                    return
            w = w.get_parent()

    def refresh(self):
        self.follow_focus()
        now = time.time()
        for v in self.views:
            if v.interval and now - self.last.get(v, 0) >= v.interval:
                self.last[v] = now
                v.refresh()
                self.paint_chrome(v)

    def hidden_refresh(self):
        """Workspace 10 isn't on a screen: only the cards that keep a history sample, on their schedule."""
        now = time.time()
        for v in self.views:
            if v.hidden_interval and now - self.last.get(v, 0) >= v.hidden_interval:
                self.last[v] = now
                v.hidden_refresh()

    @property
    def hidden_interval(self):
        # hidden, the window's timer goes at the pace of the cards that sample (the network graphs), or stops
        return min((v.hidden_interval for v in self.views if v.hidden_interval), default=0)

    def shown_changed(self, shown):
        now = time.time()
        if shown and MODERN:
            self.greet()
        for v in self.views:
            v.shown_changed(shown)
            if shown:
                self.last[v] = now
                self.paint_chrome(v)

    def key(self, keyval, state):
        self.follow_focus()
        handled = self.current.key(keyval, state)
        self.paint_chrome(self.current)
        return handled


def make():
    return ControlCenter()


def main():
    run(make(), "sami.controlcenter", (1356, 731), toggle=False)


if __name__ == "__main__":
    main()
