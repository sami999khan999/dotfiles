#!/usr/bin/env panel
# gallerygui.py — the design gallery (GTK 4): the panels' shared components, a page each, in every state, with made-up
# data, to look at a style (config/themes/styles/) and a colour theme together. Its two choices at the top open the
# gallery again in that pair, without touching the desktop's. Usually seen in the browser, where a saved
# stylesheet shows at once: `uipreview` (local/bin/uipreview). Nothing in it does anything.
#
#   ↑ ↓  the pages     Esc  close
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import (hushed, GLib, Gtk, Pango, View, box, button, dropdown, icon, label, rule_heading, run, scrolled, setting_row,
                    slider, spin, switch, themelib, wrap_box)
import popups
import uiframe
from uikit import Reorder, Span, actions, busy, carded_rows, confirm, empty, failed, field, group, item, loading, off, pages, password, readonly, search, segments, text_area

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


WIDE = -1   # Modern: as wide as the page


def disabled(w):
    w.set_sensitive(False)
    return w


def card(*children):
    return box(True, 6, *children, classes=("card",))


def example(title, note, *widgets):
    """A component in one use: what it is, when to use it, and it."""
    head = box(True, 2, label(title, "bold"), *([] if hushed(note) else [label(note, "setting-sub", wrap=True)]))
    head.set_tooltip_text(note if hushed(note) else None)
    c = card(head, Gtk.Box(height_request=2), row(*widgets))
    c.set_size_request(WIDE, -1)
    return c


class Gallery(View):
    title = "Gallery"
    icon = "\U000f03d8"   # palette
    subtitle = "components, with made-up data"
    framed = False   # Modern: the list is on the window, the page on its card (uiframe.split)
    interval = 0
    hints = [("↑↓", "pages"), ("Tab", "the next control"), ("Esc", "close")]
    css = CSS + "".join(f".swatch-{role} {{ background: #{hexa}; }}\n"
                        for role, hexa in themelib.load(themelib.BASE)["colors"].items())
    # (group, [(name, icon, what fills it)]): a new component gets its page here
    pages = [("Foundations", [("Colours", "\U000f03d8", "colours"), ("Text", "\uf031", "text"), ("Icons", "\uf0c8", "icons")]),
             ("Components", [("Buttons", "\uf245", "buttons"), ("Fields", "\uf246", "fields"),
                             ("Settings", "\uf1de", "settings"), ("Lists", "\uf03a", "lists"), ("States", "\uf05a", "states"), ("Dialogs", "\uf27a", "dialogs"),
                             ("Pages", "\uf2d0", "stage_parts")])]

    def header_extra(self):
        return [dropdown([(s, themelib.style_info(s).get("name", "Terminal")) for s in themelib.styles()],
                         themelib.style(), lambda v: again("DOTFILES_STYLE", v)),
                dropdown([(t, themelib.load(t)["name"]) for t in themelib.ids()],
                         themelib.active(), lambda v: again("DOTFILES_THEME", v))]

    def build(self):
        self.stack = pages()
        side = Gtk.ListBox()
        start = os.environ.get("GALLERY_PAGE", "Buttons")
        chosen = None
        for group, entries in self.pages:
            side.append(Gtk.ListBoxRow(child=label(group, "dim", "side-group"), selectable=False, activatable=False))
            for name, glyph, fill in entries:
                r = Gtk.ListBoxRow(child=box(False, 10, icon(glyph, "sub"), label(name)))
                r.page = name
                side.append(r)
                body = box(True, 12, label(name, "heading"), *getattr(self, fill)())
                body.set_margin_start(24)
                body.set_margin_end(24)
                body.set_margin_top(20)
                body.set_margin_bottom(24)
                body.set_size_request(560, -1)
                if False:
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
        if True:
            side.set_margin_start(10)
            side.set_margin_end(10)
            return uiframe.split(left, box(True, 0, self.stack))
        return box(False, 0, left, self.stack)

    def colours(self):
        chips = wrap_box(8, 8)
        for role in themelib.load(themelib.BASE)["colors"]:
            chips.append(box(True, 2, Gtk.Box(css_classes=["gallery-swatch", f"swatch-{role}"]), label(role, "setting-sub")))
        return (chips,)

    def text(self):
        def style(name, what, *samples):
            """What it's for at the left, it at the right, as in a type specimen."""
            about = box(True, 0, label(name, "bold"), label(what, "setting-sub", wrap=True))
            about.set_size_request(310 if themelib.style() == themelib.TERMINAL else 230, -1)   # its letters are wider
            about.set_hexpand(False)
            line = box(False, 24, about, box(True, 4, *samples), classes=("setting",))
            line.get_last_child().set_valign(Gtk.Align.CENTER)
            return line
        scale = group("Styles",
                      style("Display", "20, semibold. An empty page, a dialog", label("No projects yet", "display")),
                      style("Heading", "16, semibold. A page, a section", label("Notifications", "heading")),
                      style("Name", "14, medium. What a row is about", label("Gap between windows", "bold")),
                      style("Text", "14. What you read", label("Your files were copied to the backup drive.")),
                      style("Explanation", "12, quiet. Under a name",
                            label("Space between tiled windows, in pixels. Large gaps leave less room on a small screen.", "setting-sub", wrap=True)),
                      style("Caption", "12, medium, quiet. A group, a column", label("Last week", "caption")),
                      style("Micro", "11, medium, quiet. Counts and keys", label("Ctrl + K", "micro")),
                      style("Code", "Ids, paths, addresses", label("~/code/my-project   192.168.1.20:8080", "mono")),
                      style("Numbers", "All digits the same width, so they line up", label("1,284", "readout"), label("37 %", "readout-small")),
                      note="Two sizes do nearly everything: 14 for what you use, 12 for what explains it.")
        real = example("Together", "Three steps from strong to quiet; colour only where it means something.",
                       box(True, 3, box(False, 8, label("my-project", "bold"), label("main", "mono", "dim"), label("●  Running", "green")),
                           label("Started 2 hours ago. Uses 1.2 GB of memory, a little more than last week.", "setting-sub")),
                       box(False, 16, label("Done", "green"), label("Waiting", "amber"), label("Failed", "red"), label("A link", "accent")))
        scale.set_size_request(WIDE, -1)
        def narrow(text, *classes, end=False):
            w = label(text, *classes, ellipsize=True)
            if end:
                w.set_ellipsize(Pango.EllipsizeMode.START)
            w.set_max_width_chars(26)
            w.set_hexpand(False)
            return w
        cut = example("Too long for its place", "Fades out where it's cut. Point at it for the whole text. A path keeps its end, where the name is.",
                      narrow(LONG), narrow("~/code/clients/2026/my-project/apps/web/src/index.tsx", "mono", end=True), narrow("This one fits"))
        return scale, real, cut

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
        def work(b):
            busy(b, True)
            GLib.timeout_add(2000, lambda: busy(b, False) or False)
        # never a spinner that just stays: each of its frames is drawn, and sent to the browser, for as long as it shows
        go = button("Press me", lambda: work(go), icon="\uf021")
        return (example("Kinds", "One main button per view. The others are quieter, and red is only for what destroys something. Point at one, press and hold it.",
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
                example("Not now", "Off, and working (press the last one). A working button keeps its width and takes no clicks.",
                        disabled(button("Restore", nothing, "primary")), disabled(button("Open", nothing)),
                        go),
                example("Ask first", "For what can't be undone: press it, then press again within 3 seconds.",
                        confirm("Delete", "Really delete?", nothing, "danger", icon="\uf1f8"),
                        confirm("Clear all", "Clear all?", nothing, "flat", "danger")),
                card(box(True, 2, label("Under a form", "bold"), label("On the right, the main one last.", "setting-sub")),
                     actions(button("Cancel", nothing, "flat"), button("Save as…", nothing), button("Save", nothing, "primary"))))

    def dialogs(self):
        """Over the page, which is blurred and darkened behind them (popups.py)."""
        def ask(message, detail, does, main=0, icon=""):
            return lambda: Gtk.AlertDialog(message=message, detail=detail, buttons=["Cancel", does], cancel_button=0,
                                           default_button=main, icon=icon).choose(self.host.win, None, nothing)

        def form(title, does, kind, *widgets, wide=560, icon=""):
            """One with more in it than words. widgets: what makes each."""
            def show():
                d = popups.Layer(wide, lambda: d.close())
                no = button("Cancel", d.close)
                d.fill(title, [w() for w in widgets], [no, *(button(t, d.close, kind) for t in does)], icon)
                d.open(self.host)
                no.grab_focus()
            return show

        def words(text, cls="sub"):
            return lambda: label(text, cls, wrap=True)

        def entry(name, optional=False, **kw):
            return lambda: field(name, Gtk.Entry(**kw), optional=optional)
        return (example("agentmux", "Red ends something, and Enter says no. The accent colour goes on.",
                        button("Close a thread\u2026", ask("Close Shadow flicker?", "Its agent stops. The conversation is kept: reopen it from the project's closed threads.", "Close thread", icon="\uf27a")),
                        button("Close a project\u2026", ask("Close dotfiles?", "Its 3 threads and its terminals stop. Their conversations are kept.", "Close project", icon="\uf07b")),
                        button("Close a terminal\u2026", ask("Close this terminal?", "\u201cnpm run dev\u201d is running in it and stops.", "Close it", icon="\uf120")),
                        button("Switch branch\u2026", ask("Can't switch to main yet", "It would overwrite changes that aren't committed: notes.md. Nothing was touched. Commit them first.", "Commit\u2026", 1, "\ue725"))),
                example("Projects", "Some have fields, or a warning in red.",
                        button("Move\u2026", form("Move atlas", ["Move"], "primary", entry("Name", text="atlas"),
                                               entry("New folder inside it", True, placeholder_text="e.g. archive"), icon="\uf07b")),
                        button("Delete the folder\u2026", form("Delete atlas?", ["Delete folder"], "danger-fill", words("~/code/atlas goes, and it's dropped from the list."),
                                                            words("Only this copy has: 1 stash.", "red"),
                                                            words("If codesync backs it up, the HDD copy goes to its trash (kept 30 days).", "dim"), icon="\uf1f8")),
                        button("Delete on GitHub\u2026", form("Delete sami/atlas on GitHub?", ["Delete on GitHub"], "danger-fill",
                                                           words("The repository goes with its issues, pull requests, releases and wiki. GitHub can restore it for 90 days."),
                                                           entry("Type its name to delete it", placeholder_text="sami/atlas"), icon="\uf1f8")),
                        button("GitHub permission\u2026", form("GitHub needs your permission first", ["Grant permission"], "primary",
                                                            words("gh can't delete repositories yet. Grant it once (a browser page asks you), then delete again."), icon="\uf023")),
                        button("Remove from the list\u2026", form("Remove atlas from the list?", ["Remove"], "danger-fill",
                                                               words("It's dropped from the list. Nothing else changes: on GitHub, or on another PC."), icon="\uf1f8"))),
                example("Commit", "Two answers that both throw changes away.",
                        button("Discard changes\u2026", form("Discard changes?", ["Discard notes.md", "Discard 3 ticked files"], "danger-fill",
                                                          words("The file goes back to how the last commit has it (a new file is removed). Kept in a git stash: git stash pop in the project brings it back."), wide=520, icon="\uf0e2"))),
                example("A very long name", "It wraps, and is never cut.",
                        button("Delete it\u2026", ask(f"Delete {LONG}?", "It goes for good.", "Delete", icon="\uf1f8"))))

    def fields(self):
        def wide(w, px=340):
            w.set_size_request(px, -1)
            return w

        def checked(f, ok, text):   # as a form does: when the user leaves the field
            leave = Gtk.EventControllerFocus()
            leave.connect("leave", lambda *_: f.error(None if ok(f.control.get_text()) else text))
            f.control.add_controller(leave)
            return f
        port = checked(field("Port", wide(Gtk.Entry(text="80a")), "From 1 to 65535."),
                       lambda t: t.isdigit() and 1 <= int(t) <= 65535, "Use a number from 1 to 65535.")
        port.error("Use a number from 1 to 65535.")
        some = Gtk.CheckButton(label="Some of them", inconsistent=True)
        few = [(str(i), f"Option {i}") for i in range(5)]
        zones = [(z, z) for z in ("Africa/Cairo", "America/New_York", "Asia/Dhaka", "Asia/Tokyo", "Australia/Sydney",
                                  "Europe/Berlin", "Europe/London", "Europe/Paris", "Pacific/Auckland", LONG)]
        return (example("Text", "The name above, help below. Most fields are required, so the optional ones say so.",
                        field("Name", wide(Gtk.Entry(placeholder_text="my-project")), "Also the folder's name."),
                        field("Description", wide(Gtk.Entry()), "Shown in the project list.", optional=True)),
                example("Something is wrong", "Says how to fix it, in the help's place. It goes as soon as the text changes.", port),
                example("Search and password", "Search has a clear button, and Escape clears it. The eye shows the password.",
                        wide(search("Search projects")), wide(password("Password"))),
                example("Long text", "Grows with the text up to eight lines, then scrolls.",
                        wide(text_area(placeholder="What changed, and why"), 690)),
                example("Can't be changed", "Off for now, or read-only: that one can still be selected and copied.",
                        wide(disabled(Gtk.Entry(text="Not available"))), wide(readonly("192.168.1.20:8080"))),
                example("Number", "Minus and plus repeat while held.", spin(0, 100, 1, 12, nothing), disabled(spin(0, 100, 1, 12, nothing))),
                example("One of a few", "2 to 5 short choices, all in view.",
                        segments([("day", "Day"), ("week", "Week"), ("month", "Month")], "week", nothing)),
                example("A stretch of time", "Ready ones, or a first and a last day",
                        Span([("any", "Any time"), ("week", "Last 7 days")], "any", nothing)),
                example("One of many", "A dropdown. With more than 7 choices it has a search box. A long name fades out, whole in its tooltip.",
                        dropdown(few, "2", nothing), wide(dropdown(zones, "Asia/Dhaka", nothing, search=True), 260),
                        disabled(dropdown(few, "0", nothing))),
                example("Checkboxes", "Several from a short list, saved with a form. What works at once is a switch.",
                        Gtk.CheckButton(label="Checked", active=True), Gtk.CheckButton(label="Not checked"), some,
                        disabled(Gtk.CheckButton(label="Off for now"))))

    def settings(self):
        groups = (group("Windows",
                        setting_row("Gap between windows", "Space between tiled windows, in pixels", spin(0, 40, 1, 2, nothing)),
                        setting_row("Blur", "Behind see-through windows", switch(True, nothing)),
                        setting_row("Shadows", None, switch(False, nothing)),
                        setting_row("Darken", "How dark the screen behind a popup gets", slider(0, 1, .05, .4, nothing))),
                  group("Notifications",
                        setting_row("Position", None, segments([("l", "Left"), ("c", "Centre"), ("r", "Right")], "r", nothing)),
                        setting_row("Sound", "Played for each one", dropdown([("none", "None"), ("soft", "Soft"), ("bell", "Bell")], "soft", nothing)),
                        note="What pops up in the corner, and for how long."),
                  group("Long names, and what can't be used",
                        off(setting_row("Night light", "Warmer colours in the evening", switch(False, nothing)), "This screen doesn't support it."),
                        setting_row(LONG, "And an explanation long enough to wrap onto a second line when the window is "
                                    "as narrow as it gets on a small screen, which it does here.", button("Change…", nothing))))
        for g in groups:
            g.set_size_request(WIDE, -1)
        return groups

    def lists(self):
        self.tabs = [button(t, nothing, "tab", *(("on",) if i == 0 else ())) for i, t in enumerate(("Apps", "Memory", "Ports"))]
        items = Gtk.ListBox()
        items.append(Gtk.ListBoxRow(child=rule_heading("Containers", "3"), selectable=False, activatable=False))
        for name, note, glyph in (("postgres", "running · 2 h", "\uf1c0"), ("redis", "stopped", "\uf1c0"), (LONG, "running · 4 d", "\uf308")):
            items.append(item(icon(glyph, "dim"), name, note, button("Logs", nothing, "flat"), button("Stop", nothing)))
        items.select_row(items.get_row_at_index(1))
        carded_rows(items)
        order = Reorder(lambda row, to: (order.remove(row), order.insert(row, to), order.rest()))
        for name in ("Drag me", "Or me", "To another place"):
            order.append(item(icon("\U000f01dd", "dim"), name))
        return box(False, 0, *self.tabs, classes=("tabs",)), items, order

    def states(self):
        return (card(loading("Reading your containers")),
                card(empty("\uf019", "No downloads yet", "Files you download appear here.", button("Add a link", nothing, "primary"))),
                card(failed("Its service isn't running.", nothing, title="Couldn't reach Docker")))

    def stage_parts(self):
        """The Modern stage's parts (uiframe): how every panel's pages are built."""
        page = uiframe.stage("\uf308", "my-project", [button("Stop all", nothing), button("Logs", nothing, "flat")],
                             uiframe.stats([("Running", "5", "of 6 containers"), ("CPU", "3.2%", "all of them"),
                                            ("Memory", "412 MB", "1.3% of RAM", "amber")]),
                             uiframe.section("Containers", "A click opens one", uiframe.table(
                                 [("", 14, 0), ("Name", 200, 0), ("State", 160, 0), ("CPU", 60, 1.0), ("Ports", None, 0)],
                                 [(1, [label("\u25cf", "green"), "postgres", "healthy", "0.4%", "5432"]),
                                  (2, [label("\u25cf", "dim"), LONG, "exited", "", ""])], nothing)),
                             uiframe.section("Tables", "Tiles", uiframe.tiles(
                                 [(i, "\uf0ce", n, "table") for i, n in enumerate(("account", "activity_log", "billing_rate"))], nothing)),
                             after=[uiframe.pill("running 5/6", "green")])
        page.set_size_request(760, 640)
        return (page,)

def make():
    return Gallery()


def main():
    run(make(), "panels.gallery", (1040, 660))


if __name__ == "__main__":
    main()
