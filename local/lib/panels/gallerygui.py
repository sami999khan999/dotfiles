#!/usr/bin/env panel
# gallerygui.py — the design gallery (GTK 4): the panels' shared components, a page each, in every state, with made-up
# data, to look at a style (config/themes/styles/) and a colour theme together. Its two choices at the top open the
# gallery again in that pair, without touching the desktop's. Usually seen in the browser, where a saved
# stylesheet shows at once: `uipreview` (local/bin/uipreview). Nothing in it does anything.
#
#   ↑ ↓  the pages     Esc  close
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (GLib, Gtk, View, box, button, dropdown, icon, label, rule_heading, run, scrolled, setting_row,
                    slider, spin, switch, themelib, wrap_box)
from uikit import actions, busy, confirm

LONG = "A very long name that never fits its row, such as a_download_with_no_spaces_in_it-2026-12-23-final.tar.zst"
CSS = """
.gallery-swatch { min-width: 54px; min-height: 34px; }
.gallery-block { background: alpha(#c0caf5, .08); min-height: 12px; }
.gallery-icon { min-width: 92px; }
"""


def nothing(*_):
    pass


def again(name, value):
    """This process again with another style or theme: colours in markup and drawings are read once."""
    os.environ[name] = value
    os.execv(sys.executable, [sys.executable, *sys.argv])


def row(*widgets):
    r = wrap_box(10, 10)
    for w in widgets:
        w.set_valign(Gtk.Align.CENTER)
        r.append(w)
    return r


def disabled(w):
    w.set_sensitive(False)
    return w


def card(*children):
    return box(True, 6, *children, classes=("card",))


def example(title, note, *widgets):
    """A component in one use: what it is, when to use it, and it."""
    c = card(label(title, "bold"), label(note, "dim", wrap=True), Gtk.Box(height_request=4), row(*widgets))
    c.set_size_request(760, -1)
    return c


class Gallery(View):
    title = "Gallery"
    icon = "\U000f03d8"   # palette
    subtitle = "components, with made-up data"
    interval = 0
    hints = [("↑↓", "pages"), ("Tab", "the next control"), ("Esc", "close")]
    css = CSS + "".join(f".swatch-{role} {{ background: #{hexa}; }}\n"
                        for role, hexa in themelib.load(themelib.BASE)["colors"].items())
    # (group, [(name, icon, what fills it)]): a new component gets its page here
    pages = [("Foundations", [("Colours", "\U000f03d8", "colours"), ("Text", "\uf031", "text"), ("Icons", "\uf0c8", "icons")]),
             ("Components", [("Buttons", "\uf245", "buttons"), ("Fields", "\uf246", "fields"),
                             ("Settings", "\uf1de", "settings"), ("Lists", "\uf03a", "lists"), ("States", "\uf05a", "states")])]

    def header_extra(self):
        return [dropdown([(s, themelib.style_info(s).get("name", "Terminal")) for s in themelib.styles()],
                         themelib.style(), lambda v: again("DOTFILES_STYLE", v)),
                dropdown([(t, themelib.load(t)["name"]) for t in themelib.ids()],
                         themelib.active(), lambda v: again("DOTFILES_THEME", v))]

    def build(self):
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True)
        side = Gtk.ListBox()
        start = os.environ.get("GALLERY_PAGE", "Buttons")
        chosen = None
        for group, pages in self.pages:
            side.append(Gtk.ListBoxRow(child=label(group, "dim", "side-group"), selectable=False, activatable=False))
            for name, glyph, fill in pages:
                r = Gtk.ListBoxRow(child=box(False, 10, icon(glyph, "sub"), label(name)))
                r.page = name
                side.append(r)
                body = box(True, 12, label(name, "heading"), *getattr(self, fill)())
                body.set_margin_start(24)
                body.set_margin_end(24)
                body.set_margin_top(8)
                body.set_margin_bottom(24)
                body.set_size_request(560, -1)
                body.set_halign(Gtk.Align.START)
                self.stack.add_named(scrolled(body), name)
                if name == start or chosen is None:
                    chosen = r

        def pick(_list, r):
            if r:
                self.stack.set_visible_child_name(r.page)
                os.environ["GALLERY_PAGE"] = r.page   # again() comes back to it
        side.connect("row-selected", pick)
        side.select_row(chosen)
        left = box(True, 0, side, classes=("side",))
        left.set_size_request(200, -1)
        return box(False, 0, left, self.stack)

    def colours(self):
        chips = wrap_box(8, 8)
        for role in themelib.load(themelib.BASE)["colors"]:
            chips.append(box(True, 2, Gtk.Box(css_classes=["gallery-swatch", f"swatch-{role}"]), label(role, "setting-sub")))
        return (chips,)

    def text(self):
        return (label("Heading", "heading"), label("Body text, what most rows say"),
                label("Secondary text", "sub"), label("Quiet text: explanations, times, counts", "dim"),
                row(label("1,284", "readout"), label("37 %", "readout-small"), label("accent", "accent"),
                    label("done", "green"), label("waiting", "amber"), label("failed", "red")))

    def icons(self):
        """The style's own; Terminal shows the same list as glyphs."""
        with open(os.path.join(themelib.STYLES, "modern", "icons.json")) as f:
            named = json.load(f)
        grid = wrap_box(6, 14)
        for code, name in sorted(named.items(), key=lambda kv: kv[1]):
            cell = box(True, 6, icon(chr(int(code, 16)), size=20), label(name, "setting-sub", xalign=0.5), classes=("gallery-icon",))
            grid.append(cell)
        return (grid,)

    def buttons(self):
        working = button("Pull", nothing)
        busy(working, True)

        def work(b):
            busy(b, True)
            GLib.timeout_add(2000, lambda: busy(b, False) or False)
        go = button("Press me", lambda: work(go), icon="\uf021")
        return (example("Kinds", "One main button per view. The others are quieter, and red is only for what destroys something.",
                        button("Restore", nothing, "primary"), button("Open", nothing), button("Cancel", nothing, "flat"),
                        button("Remove", nothing, "danger"), button("Remove", nothing, "flat", "danger")),
                example("With an icon", "The icon helps to find the button; the word says what it does.",
                        button("New project", nothing, "primary", icon="\uf067"), button("Open folder", nothing, icon="\uf07b"),
                        button("Copy", nothing, "flat", icon="\uf0c5"), button("Delete", nothing, "danger", icon="\uf1f8")),
                example("Icon only", "For actions everyone knows, where space is short. The tooltip is its name.",
                        button("", nothing, icon="\uf021", tooltip="Refresh"), button("", nothing, "flat", icon="\uf002", tooltip="Search"),
                        button("", nothing, "flat", icon="\uf013", tooltip="Settings"), button("", nothing, "flat", icon="\uf141", tooltip="More"),
                        button("", nothing, "flat", "danger", icon="\uf1f8", tooltip="Delete")),
                example("Small", "Inside a row or a card's header.",
                        button("Restore", nothing, "primary", "small"), button("Open", nothing, "small"),
                        button("Logs", nothing, "flat", "small"), button("Pull", nothing, "small", icon="\uf019"),
                        button("", nothing, "flat", "small", icon="\uf00d", tooltip="Close")),
                example("Not now", "Off, and working. A working button keeps its width and takes no clicks.",
                        disabled(button("Restore", nothing, "primary")), disabled(button("Open", nothing)),
                        working, go),
                example("Ask first", "For what can't be undone: press it, then press again within 3 seconds.",
                        confirm("Delete", "Really delete?", nothing, "danger", icon="\uf1f8"),
                        confirm("Clear all", "Clear all?", nothing, "flat", "danger")),
                card(label("Under a form", "bold"), label("On the right, the main one last.", "dim"),
                     actions(button("Cancel", nothing, "flat"), button("Save as…", nothing), button("Save", nothing, "primary"))))

    def fields(self):
        search = Gtk.SearchEntry(placeholder_text="Search")
        return (row(Gtk.Entry(placeholder_text="Name"), Gtk.Entry(text="Typed text"), search,
                    disabled(Gtk.Entry(text="Disabled")), spin(0, 100, 1, 12, nothing),
                    dropdown([(str(i), f"Option {i}") for i in range(12)], "2", nothing),
                    Gtk.CheckButton(label="Checked", active=True), Gtk.CheckButton(label="Not checked")),)

    def settings(self):
        return (card(setting_row("Blur", "Behind see-through windows", switch(True, nothing)),
                     setting_row("Shadows", None, switch(False, nothing)),
                     setting_row("Darken", "How dark the screen behind a popup gets", slider(0, 1, .05, .4, nothing)),
                     setting_row(LONG, "And an explanation long enough to wrap onto a second line when the window is "
                                 "as narrow as it gets on a small screen, which it does here.",
                                 button("Change…", nothing))),)

    def lists(self):
        self.tabs = [button(t, nothing, "tab", *(("on",) if i == 0 else ())) for i, t in enumerate(("Apps", "Memory", "Ports"))]
        items = Gtk.ListBox()
        for name, note, state in (("postgres", "2 h", "green"), ("redis", "stopped", "dim"), (LONG, "4 d", "amber")):
            items.append(box(False, 10, label("●", state), label(name, ellipsize=True), label(note, "dim")))
        items.select_row(items.get_row_at_index(0))
        return rule_heading("Containers", "3"), box(False, 0, *self.tabs, classes=("tabs",)), items

    def states(self):
        blocks = [Gtk.Box(css_classes=["gallery-block"]) for _ in range(3)]
        return (card(label("Loading", "dim"), *blocks),
                card(label("No downloads yet", "bold"), label("Files you download appear here.", "dim"),
                     row(button("Add a link", nothing, "primary"))),
                card(box(False, 8, icon("\uf071", "red"), label("Couldn't reach Docker", "red")), label("The service isn't running.", "dim"),
                     row(button("Start it", nothing), button("Try again", nothing, "flat"))))


def make():
    return Gallery()


def main():
    run(make(), "panels.gallery", (900, 660))


if __name__ == "__main__":
    main()
