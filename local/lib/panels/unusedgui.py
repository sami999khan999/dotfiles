#!/usr/bin/env panel
# unusedgui.py — Unused (Super + Ctrl + Shift + U): what runs on this PC and isn't used, and stopping it. Running it again
# closes it.
#
#   the line on top   what the unused things hold together, and Stop all (each in its own way, nothing forced)
#   Unused            apps nobody looked at, threads that finished, what agents left running, dev servers, stacks, services
#   Standby           quiet because that's their job (the backup, LocalSend…), or kept by you
#   In use / System   all the rest that runs, each with why
#   the kinds         only agent threads, apps, dev servers… of every list (the lists' numbers are then theirs)
#   a row             its logo or its kind's icon, what it is, its kind, why it's there, what it holds, and its button: Sleep (a thread: it wakes with its conversation when
#                     you open it), Close (a window: it may ask you to save), Stop. One that won't stop when asked gets Force
#   Keep              never list that one as unused (Standby has it then)
#   keys              f the next list   / search   d the row's button   k keep   Enter go to its window
#
# How each is judged: unusedlib.py. It's read every 10 s while the panel shows; `unused.timer` looks every 10 min otherwise.
import os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import unusedlib
import agentlogos
from gtkkit import Gdk, Gio, GLib, Gtk, Stays, View, box, button, clear, dropdown, icon, icon_name, label, run, scrolled, undock
from uiframe import pill, tile
from uikit import busy, confirm, empty, failed, loading
from unusedlib import TYPES, size

TABS = (("unused", "Unused"), ("waiting", "Standby"), ("used", "In use"), ("system", "System"))
AFTER = [(30, "after 30 minutes"), (60, "after 1 hour"), (180, "after 3 hours"), (720, "after 12 hours"), (1440, "after a day")]
NAMES = dict(TYPES)
LIST = {"unused": "unused", "waiting": "on standby", "used": "in use", "system": "in System"}
GLYPHS = {"agent": "\U000f0369", "app": "\uf2d0", "panel": "\U000f0570", "terminal": "\uf120", "background": "\U000f06a9", "command": "\uf121",
          "server": "\U000f0200", "container": "\uf308", "service": "\uf013", "root": "\uf2db", "desktop": "\uf108"}
OWN = {   # what has an icon of its own, by its window's class, its unit or its name
    "sami.projects": "\U000f082e", "sami.databases": "\uf1c0", "sami.files": "\uf07b", "sami.docker": "\uf308", "sami.dokploy": "\uf308",
    "sami.controlcenter": "\uf1de", "panels.documents": "\uf1c1", "codesync": "\uf0c7", "lsend": "\U000f011c", "downloads": "\uf0ed",
    "mcphub": "\U000f0002", "warp-svc": "\uf0c2", "NetworkManager": "\uf1eb", "bluetooth": "\uf293", "cups": "\U000f042a", "upower": "\U000f0079",
    "power-profiles-daemon": "\uf0e7", "docker": "\uf308", "containerd": "\uf308", "libvirtd": "\uf108", "systemd-timesyncd": "\uf017",
    "systemd-resolved": "\U000f0337", "avahi-daemon": "\U000f0318", "polkit": "\U000f0582", "greetd": "\U000f0004", "systemd-logind": "\U000f0004"}
SAYS = {"Sound": "\uf028", "Notifications": "\uf0f3", "The launcher": "\uf002", "The wallpaper": "\uf03e", "Locks the screen": "\U000f099d",
        "Asks for your password": "\U000f0582", "Keeps passwords": "\uf084", "The volume": "\uf028", "Recently closed": "\uf1da",
        "File dialogs": "\uf07b", "The bar's play": "\uf04b", "Settings": "\uf013", "Runs agentmux": "\U000f0369", "Holds the agents": "\U000f0369",
        "Shows the agents": "\U000f0369"}   # a part of the desktop, by what it's said to do
HUES = {   # an icon's colour, the thing's own; what isn't here is grey, as the plain cogs, chips and screens are
    "green": "\uf1c0\uf0c7\U000f0200\U000f0079\uf04b", "blue": "\uf07b\uf0ed\uf0c2\uf1eb\uf293\uf2d0\uf03e\uf121",
    "cyan": "\uf308\U000f011c\U000f0337\U000f0318\uf028", "violet": "\uf1de\U000f0002\U000f0570\uf002\uf1da\U000f0369\uf0e7", "red": "\uf1c1\U000f0582\U000f099d",
    "pink": "\U000f082e\uf0f3\uf084\U000f06a9\uf017\U000f0004\U000f042a"}
ABOUT = {"Sleep": "Ends its agent. Opening the thread starts it again with the same conversation (d)",
         "Close": "Closes its window, as you would: it may ask you to save (d)", "Stop": "Asks it to end (d, twice)",
         "Force": "It didn't end when asked: this ends it at once, and what it hasn't saved is lost (d, twice)"}

CSS = """
.un-page { padding: 16px 24px; }
.un-head { padding: 0 0 14px 0; }
.un-total { font-size: 20px; font-weight: 600; color: #c0caf5; }
.un-tools { padding: 0 0 10px 0; }
.un-list > row { padding: 7px 10px; }
.un-name { color: #c0caf5; }
.un-where { color: #565f89; }
.un-mem { color: #c0caf5; }
.un-kind .pill { min-width: 0; }
.un-acts button { min-height: 26px; padding: 0 10px; }
.un-list > row.calm:not(:hover):not(:selected) .un-acts { opacity: 0; }
"""


_logos = {}   # an app's id, window class and program -> its icon


def logo(names):
    """An installed app's own icon, by any of these names (None: it has none)."""
    if not _logos:
        _logos[""] = None
        for a in Gio.AppInfo.get_all():
            if pic := a.get_icon():
                also = a.get_startup_wm_class() if hasattr(a, "get_startup_wm_class") else ""
                for n in (also, (a.get_id() or "").removesuffix(".desktop"), os.path.basename((a.get_executable() or "").strip('"'))):
                    _logos.setdefault((n or "").casefold(), pic)
    return next((pic for n in names if (pic := _logos.get(n.casefold()))), None)


def face_of(i):
    """Its logo, else an icon of its own, else its kind's: drawn as an app's, white on a filled square."""
    pic = agentlogos.agent(i["harness"], 28) if i.get("harness") else None
    if not pic and (found := logo(i["apps"])):
        pic = Gtk.Image(gicon=found, pixel_size=30)
    if pic:
        return Gtk.CenterBox(center_widget=pic, css_classes=["un-logo"], valign=Gtk.Align.CENTER)
    unit = (i.get("unit") or "").split("@")[0].removesuffix(".service")
    glyph = OWN.get(i.get("class")) or OWN.get(unit) or (i["type"] == "desktop" and next((g for w, g in SAYS.items() if i["why"].startswith(w)), None))
    glyph = glyph or GLYPHS[i["type"]]
    t = tile(glyph, "un-tile", next((hue for hue, its in HUES.items() if glyph in its), "grey"), *(("bare",) if glyph in "\uf120\uf121" else ()))
    t.set_center_widget(icon(glyph, size=26 if glyph in "\uf120\uf121" and icon_name(glyph) else 20))
    return t


def plural(n, word):
    return f"{n} {word}{'s' * (n != 1)}"


class Unused(View):
    title, subtitle = "Unused", "what runs and isn't used"
    icon = "\uf186"
    interval = 10
    css = CSS
    hints = [("f", "next list"), ("d", "stop"), ("k", "keep"), ("/", "search"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.tab, self.only, self.query, self.items, self.set = "unused", "", "", None, unusedlib.config()
        self.reading, self.working, self.stubborn, self.rows = False, set(), set(), {}
        self.order = None   # what the list shows now: (tab, its keys)

    def build(self):
        self.total = label("", "un-total", ellipsize=True)
        self.note = label("", "setting-sub", ellipsize=True)
        words = box(True, 2, self.total, self.note)
        words.set_hexpand(True)
        words.set_valign(Gtk.Align.CENTER)
        self.all = box()   # Stop all, made again when their number changes
        self.all.set_valign(Gtk.Align.CENTER)
        self.chips, chips = {}, box(False, 2, classes=("chips",))
        for key, text in TABS:
            b = self.chips[key] = button(text, lambda key=key: self.switch(key), "chip")
            b.set_focusable(False)
            chips.append(b)
        self.search = Gtk.SearchEntry(placeholder_text="Search", hexpand=True)
        self.search.connect("search-changed", lambda e: self.find(e.get_text()))
        self.search.connect("stop-search", lambda e: (e.set_text(""), self.list.grab_focus()))
        self.search.connect("activate", lambda *_: self.list.grab_focus())
        options = AFTER if self.set["after"] in dict(AFTER) else sorted([*AFTER, (self.set["after"], f"after {self.set['after']} minutes")])
        after = dropdown(options, self.set["after"], self.set_after)
        after.set_tooltip_text("How long nothing must have used it")
        self.bell = button("", self.ring, "flat", "un-bell", icon="\uf0f3", tooltip="Notifications")
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["un-list"])
        self.list.set_activate_on_single_click(False)
        self.list.connect("row-activated", lambda _l, row: self.go_to(row.item))
        self.stack = Gtk.Stack(vexpand=True)
        self.notice = box(True)
        self.notice.set_focusable(True)
        self.stack.add_named(box(True, 0, scrolled(self.list), classes=("files-frame",)), "list")
        self.stack.add_named(self.notice, "notice")
        self.say_instead(loading("Looking at what runs"))
        self.paint_bell()
        self.kinds = dropdown([("", "All kinds"), *TYPES], "", self.set_only)
        self.kinds.set_tooltip_text("Only this kind")
        for w in (after, self.bell):
            w.set_valign(Gtk.Align.CENTER)
        self.pills = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # the kinds in a column
        page = box(True, 0, box(False, 10, words, self.bell, after, self.all, classes=("un-head",)),
                   box(False, 10, chips, self.search, self.kinds, classes=("un-tools",)), self.stack, classes=("un-page",))
        self.refresh()
        GLib.idle_add(lambda: self.list.grab_focus() and False)   # (not the search: letters are keys here)
        return page

    # ---- reading -----------------------------------------------------------------------------------
    def refresh(self):
        if self.reading or self.working:   # (a row being stopped stays as it is until it's done)
            return
        self.reading = True

        def work():
            try:
                got = unusedlib.look()
            except Exception as e:   # (never a panel that waits for ever)
                got = e
            GLib.idle_add(self.read, got)
        threading.Thread(target=work, daemon=True).start()

    def read(self, got):
        self.reading = False
        if isinstance(got, Exception):
            self.order = None
            self.say_instead(failed(f"{type(got).__name__}: {got}", self.refresh, "What runs couldn't be read"))
            return False
        if not self.working:
            self.items = got
            self.stubborn &= {i["key"] for i in got}
            self.paint()
        return False

    # ---- drawing -----------------------------------------------------------------------------------
    def say_instead(self, w):
        typed = self.search.has_focus() or self.search.get_focus_child() is not None
        clear(self.notice)
        self.notice.append(w)
        self.stack.set_visible_child_name("notice")
        if not typed:   # (the list goes, and GTK hands its keyboard to the search: letters would be typed there)
            self.notice.grab_focus()

    def paint(self):
        if self.items is None:
            return
        mine = [i for i in self.items if self.only in ("", i["type"])]   # (the line on top and Stop all are the chosen kind's)
        idle = [i for i in mine if i["verdict"] == "unused"]
        for key, text in TABS:
            b = self.chips[key]
            b.set_label(f"{text} {sum(i['verdict'] == key for i in mine)}")
            (b.add_css_class if key == self.tab else b.remove_css_class)("on")
        ram = sum(i["mem"] for i in idle)
        self.total.set_text(f"{size(ram)} held by {len(idle)} unused {self.word(len(idle))}" if idle else
                            f"No unused {self.word(0)}" if self.only else "Nothing is running unused")
        self.note.set_text(f"{len(mine)} {self.word(len(mine))} run{'s' * (len(mine) == 1)}, {size(sum(i['mem'] for i in mine))} together" if mine else "None runs now")
        if (self.only, n := len(idle)) != getattr(self, "offered", None):
            self.offered = self.only, n
            clear(self.all)
            if n > 1:
                self.all_button = confirm(f"Stop all {n}", "Click again to stop", self.stop_all, "primary")
                self.all_button.set_tooltip_text("Threads sleep, windows close, the rest is asked to end. Nothing is forced")
                self.all.append(self.all_button)
        words = self.query.casefold().split()
        shown = [i for i in mine if (words or i["verdict"] == self.tab) and
                 all(w in f"{i['name']} {i['where']} {i['why']} {NAMES[i['type']]} {i['command']}".casefold() for w in words)]   # (a search looks through all)
        now = (self.tab, self.only, self.query, [i["key"] for i in shown])
        if self.order and self.order[:3] == now[:3] and sorted(self.order[3]) == sorted(now[3]) and \
                all(self.rows[i["key"]].face == self.face(i) for i in shown):   # the same ones: only their words, in their places
            for i in shown:
                self.fill(self.rows[i["key"]], i)
            return
        self.order = now
        keep = self.list.get_selected_row()
        keep, at = (keep.item["key"], keep.get_index()) if keep else (None, 0)
        clear(self.list)
        self.rows = {i["key"]: self.row(i) for i in shown}
        for r in self.rows.values():
            self.list.append(r)
        if not shown:
            return self.say_instead(self.nothing())
        self.stack.set_visible_child_name("list")
        if not self.typing():
            self.list.grab_focus()
        self.list.select_row(self.rows.get(keep) or self.list.get_row_at_index(min(at, len(shown) - 1)))

    def nothing(self):
        if self.query:
            return empty("\uf002", f"Nothing that runs matches “{self.query}”" + (f" among the {self.word(0)}" if self.only else ""))
        if self.only:
            n = {k: sum(i["type"] == self.only and i["verdict"] == k for i in self.items) for k in LIST}
            return empty(GLYPHS[self.only], f"No {self.word(0)} {LIST[self.tab]}", Stays(", ".join(f"{n[k]} {t}" for k, t in LIST.items() if n[k]) or "None runs now"),
                         button("Show all kinds", lambda: self.kinds.set_selected(0)))
        if self.tab != "unused":
            return empty("\uf186", "Nothing here")
        since, after = time.time() - self.set["since"], self.set["after"] * 60
        said = f"Watching since {time.strftime('%H:%M', time.localtime(self.set['since']))}: most things can only be told after {unusedlib.span(after)}" \
            if since < after else f"All that runs was used in the last {unusedlib.span(after)}, or is meant to wait"
        return empty("\uf058", "Nothing is running unused", Stays(said))

    def word(self, n):
        """What the chosen kind is called, for n of them."""
        return {"": "thing", "desktop": "part of the desktop"}.get(self.only, NAMES[self.only].lower() if self.only else "").replace("part", "part" + "s" * (n != 1)) + \
            "s" * (n != 1 and self.only != "desktop")

    def face(self, i):
        """What a row is made of; anything else of it is only words."""
        return i["act"], i["kept"], i["verdict"], i["key"] in self.stubborn, i["type"]

    def row(self, i):
        r = Gtk.ListBoxRow()
        r.face = self.face(i)
        r.name, r.why, r.mem = label("", "un-name", "bold", ellipsize=True), label("", "setting-sub", ellipsize=True), label("", "un-mem", "numbers", xalign=1.0)
        words = box(True, 1, r.name, r.why)
        words.set_hexpand(True)
        words.set_valign(Gtk.Align.CENTER)
        r.mem.set_width_chars(8)
        acts = box(False, 6, classes=("un-acts",))
        acts.set_valign(Gtk.Align.CENTER)
        r.act = None
        if i["verdict"] == "unused" or i["kept"]:
            acts.append(button("Don't keep" if i["kept"] else "Keep", lambda: self.keep(r.item), "flat",
                               tooltip="You keep it: list it as unused again (k)" if i["kept"] else "Never list this one as unused (k)"))
        if i["act"]:
            what = "Force" if i["key"] in self.stubborn else i["act"]
            go = lambda: self.stop(r.item)
            r.act = button(what, go) if what in ("Sleep", "Close") else confirm(what, "Sure?", go, *(("danger",) if what == "Force" else ("quiet",)))
            r.act.set_tooltip_text(ABOUT[what] + (". It asks for your password" if i["kind"] == "root" else ""))
        end = r.act or Gtk.Box()   # (its place stays, so what they hold lines up)
        end.set_size_request(76, -1)
        acts.append(end)
        if i["verdict"] != "unused":   # seen only on the row pointed at or chosen: nothing in use is closed by a stray click
            r.add_css_class("calm")
        kind = box(False, 0, pill(NAMES[i["type"]]), classes=("un-kind", i["type"]))
        self.pills.add_widget(kind)
        r.set_child(box(False, 12, face_of(i), words, kind, r.mem, acts))
        self.fill(r, i)
        return r

    def fill(self, r, i):
        r.item = i
        r.name.set_text(i["name"])
        r.why.set_text(" · ".join(filter(None, (i["why"], i["where"]))))
        r.mem.set_text(size(i["mem"]))
        r.set_tooltip_text("\n".join(filter(None, (i["where"], plural(len(i["pids"]), "process").replace("processs", "processes") + f", {i['cpu']:.1f}% of a core", i["command"][:200]))))

    def paint_bell(self):
        on = self.set["notify"]
        self.bell.set_child(icon("\uf0f3" if on else "\uf1f6"))
        self.bell.set_tooltip_text("You're told once a day when unused things hold over 1 GB: turn it off" if on else
                                   "You aren't told of anything: tell me once a day when unused things hold over 1 GB")

    # ---- doing -------------------------------------------------------------------------------------
    def switch(self, tab):
        self.tab = tab
        if self.query:
            self.search.set_text("")
        self.paint()

    def set_only(self, kind):
        self.only = kind
        self.paint()

    def find(self, text):
        self.query = text.strip()
        self.paint()

    def set_after(self, minutes):
        self.set["after"] = minutes
        unusedlib.set_config(after=minutes)
        self.refresh()

    def ring(self):
        self.set["notify"] = not self.set["notify"]
        unusedlib.set_config(notify=self.set["notify"])
        self.paint_bell()

    def keep(self, i):
        unusedlib.keep(i, not i["kept"])
        self.say(f"{i['name']} can be listed as unused again" if i["kept"] else f"{i['name']} is kept: it's in Standby")
        self.refresh()

    def go_to(self, i):
        if i and i.get("windows"):
            undock(i["windows"][0])
            self.close()

    def stop(self, i):
        r = self.rows.get(i["key"])
        if i["key"] in self.working or not r:
            return
        self.work([i], r.act)

    def stop_all(self):
        self.work([i for i in self.items if i["verdict"] == "unused" and i["act"] and self.only in ("", i["type"])], self.all_button)

    def work(self, items, b):
        """Each stopped in turn, in a thread; what happened is said when all are done."""
        if self.working:
            return self.say("One moment: something is being stopped")
        self.working = {i["key"] for i in items}
        busy(b, True)
        force = len(items) == 1 and items[0]["key"] in self.stubborn

        def go():
            done = []
            for i in items:
                try:
                    done.append((i, *unusedlib.stop(i, force)))
                except Exception as e:
                    done.append((i, False, f"{i['name']}: {e}"))
            GLib.idle_add(over, done)

        def over(done):
            busy(b, False)
            self.working = set()
            bad = [(i, words) for i, ok, words in done if not ok]
            self.stubborn |= {i["key"] for i, words in bad if words.endswith("didn't stop when asked")}
            if len(done) == 1:
                self.say(done[0][2], "bad" if bad else "ok", 6)
            else:
                freed = sum(i["mem"] for i, ok, _w in done if ok)
                self.say(f"{len(done) - len(bad)} stopped, {size(freed)} freed" + (f". {bad[0][1]}" + (f", and {len(bad) - 1} more" if bad[1:] else "") if bad else ""),
                         "bad" if bad else "ok", 8)
            self.refresh()
            return False
        threading.Thread(target=go, daemon=True).start()

    # ---- keys --------------------------------------------------------------------------------------
    def leave_text(self):
        self.list.grab_focus()

    def key(self, keyval, state):
        if self.typing():
            return False
        row = self.list.get_selected_row()
        if keyval in (Gdk.KEY_slash, Gdk.KEY_KP_Divide):
            self.search.grab_focus()
        elif keyval == Gdk.KEY_f:
            keys = [k for k, _ in TABS]
            self.switch(keys[(keys.index(self.tab) + 1) % len(keys)])
        elif keyval in (Gdk.KEY_d, Gdk.KEY_Delete) and row and row.act:
            row.act.emit("clicked")
        elif keyval == Gdk.KEY_k and row and (row.item["verdict"] == "unused" or row.item["kept"]):
            self.keep(row.item)
        else:
            return False
        return True


def make():
    return Unused()


def main():
    run(make(), "panels.unused", (900, 640))


if __name__ == "__main__":
    main()
