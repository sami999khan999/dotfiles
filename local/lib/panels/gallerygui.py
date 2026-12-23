#!/usr/bin/env panel
# gallerygui.py — the design gallery (GTK 4): every shared piece of the panels on one page, with made-up data, to
# look at a style (config/themes/styles/) and a colour theme together. Its two choices at the top open the
# gallery again in that pair, without touching the desktop's. Usually seen in the browser, where a saved
# stylesheet shows at once: `uipreview` (local/bin/uipreview). Nothing in it does anything.
#
#   Esc  close
import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (Gtk, View, box, button, dropdown, label, rule_heading, run, scrolled, setting_row, slider, spin,
                    switch, themelib, wrap_box)

LONG = "A very long name that never fits its row, such as a_download_with_no_spaces_in_it-2026-12-23-final.tar.zst"
CSS = """
.gallery-swatch { min-width: 54px; min-height: 34px; }
.gallery-block { background: alpha(#c0caf5, .08); min-height: 12px; }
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


class Gallery(View):
    title = "Gallery"
    icon = "\U000f03d8"   # palette
    subtitle = "the shared pieces, with made-up data"
    interval = 0
    hints = [("Tab", "focus the next control"), ("Esc", "close")]
    css = CSS + "".join(f".swatch-{role} {{ background: #{hexa}; }}\n"
                        for role, hexa in themelib.load(themelib.BASE)["colors"].items())

    def header_extra(self):
        return [dropdown([(s, themelib.style_info(s).get("name", "Terminal")) for s in themelib.styles()],
                         themelib.style(), lambda v: again("DOTFILES_STYLE", v)),
                dropdown([(t, themelib.load(t)["name"]) for t in themelib.ids()],
                         themelib.active(), lambda v: again("DOTFILES_THEME", v))]

    def build(self):
        page = box(True, 10, *self.colours(), *self.text(), *self.buttons(), *self.fields(), *self.settings(),
                   *self.lists(), *self.states())
        page.set_margin_start(20)
        page.set_margin_end(20)
        page.set_margin_bottom(20)
        self.scroller = scrolled(page)
        return self.scroller

    def colours(self):
        chips = wrap_box(8, 8)
        for role in themelib.load(themelib.BASE)["colors"]:
            chips.append(box(True, 2, Gtk.Box(css_classes=["gallery-swatch", f"swatch-{role}"]), label(role, "setting-sub")))
        return rule_heading("Colours", f"{len(themelib.load(themelib.BASE)['colors'])} roles"), chips

    def text(self):
        return (rule_heading("Text", spaced=True), label("Heading", "heading"), label("Body text, what most rows say"),
                label("Secondary text", "sub"), label("Quiet text: explanations, times, counts", "dim"),
                row(label("1,284", "readout"), label("37 %", "readout-small"), label("accent", "accent"),
                    label("\uf00c done", "green"), label("\uf071 waiting", "amber"), label("\uf00d failed", "red")))

    def buttons(self):
        return (rule_heading("Buttons", spaced=True),
                row(button("Restore", nothing, "primary"), button("Open", nothing), button("Cancel", nothing, "flat"),
                    button("Delete", nothing, "flat", "danger"), button("Delete?", nothing, "flat", "armed"),
                    disabled(button("Not now", nothing))))

    def fields(self):
        search = Gtk.SearchEntry(placeholder_text="Search")
        return (rule_heading("Fields", spaced=True),
                row(Gtk.Entry(placeholder_text="Name"), Gtk.Entry(text="Typed text"), search,
                    disabled(Gtk.Entry(text="Disabled")), spin(0, 100, 1, 12, nothing),
                    dropdown([(str(i), f"Option {i}") for i in range(12)], "2", nothing),
                    Gtk.CheckButton(label="Checked", active=True), Gtk.CheckButton(label="Not checked")))

    def settings(self):
        return (rule_heading("Settings", spaced=True),
                card(setting_row("Blur", "Behind see-through windows", switch(True, nothing)),
                     setting_row("Shadows", None, switch(False, nothing)),
                     setting_row("Darken", "How dark the screen behind a popup gets", slider(0, 1, .05, .4, nothing)),
                     setting_row(LONG, "And an explanation long enough to wrap onto a second line when the window is "
                                 "as narrow as it gets on a small screen, which it does here.",
                                 button("Change…", nothing))))

    def lists(self):
        self.tabs = [button(t, nothing, "tab", *(("on",) if i == 0 else ())) for i, t in enumerate(("Apps", "Memory", "Ports"))]
        items = Gtk.ListBox()
        for name, note, state in (("postgres", "2 h", "green"), ("redis", "stopped", "dim"), (LONG, "4 d", "amber")):
            items.append(box(False, 10, label("●", state), label(name, ellipsize=True), label(note, "dim")))
        items.select_row(items.get_row_at_index(0))
        return rule_heading("Lists", "3 items", spaced=True), box(False, 0, *self.tabs, classes=("tabs",)), items

    def states(self):
        blocks = [Gtk.Box(css_classes=["gallery-block"]) for _ in range(3)]
        return (rule_heading("States", spaced=True),
                card(label("Loading", "dim"), *blocks),
                card(label("No downloads yet", "bold"), label("Files you download appear here.", "dim"),
                     row(button("Add a link", nothing, "primary"))),
                card(label("\uf071  Couldn't reach Docker", "red"), label("The service isn't running.", "dim"),
                     row(button("Start it", nothing), button("Try again", nothing, "flat"))))


def make():
    return Gallery()


def main():
    run(make(), "panels.gallery", (900, 660))


if __name__ == "__main__":
    main()
