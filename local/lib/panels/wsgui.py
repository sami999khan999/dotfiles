#!/usr/bin/env panel
# wsgui.py — the workspace groups manager as a GTK window (Tokyo Night). `wsgroups` opens it
# (Super + Ctrl + G, or the waybar groups icon); running it again closes it.
#
#   left   the ten workspaces: the bar's icon, name, its apps and how many windows are open, its number
#   right  the selected one: go there or open its apps, its open windows in their order, its setup (Save shows once
#          something is changed)
#
# All the logic (workspaces.conf, launching, tidying) is wsgroups' own; this only draws it.
# The Control Center still embeds the terminal version (wsgroups.UI).
import os, re, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, hypr_events, icon, label, rule_heading, run, scrolled, setting_row, themelib
import popups   # (after gtkkit, which puts the theme's folder on the path popups needs)
import uiframe
from uikit import Reorder


def load_wsgroups():
    sys.path.insert(0, os.path.expanduser("~/.local/lib/hypr"))
    import wsgroups
    return wsgroups


MODERN = True   # one layout in every style
G_DRAG = "\U000f01dd"   # a window row's grip (nf-md-drag)
CSS = """
.win-order > row { padding: 6px 8px; }
.drag-handle { min-width: 14px; }
.win-key { min-width: 20px; }
.ws-lead { min-width: 22px; color: #a9b1d6; }
.ws-lead.here { color: #6b8fe0; }
.ws-lead.none, .ws-none { color: #565f89; }
.ws-list > row { padding: 6px 12px; }
"""


def app_names(classes):
    """A group's window classes as the apps they are: "sami.files|org.kde.dolphin" is "Files, Dolphin"."""
    known = {"agentmux": "agentmux", "agentmux.app": "agentmux app", "code": "VS Code", "vscode": "VS Code", "google-chrome": "Chrome", "controlcenter": "Control Center"}
    names = []
    for cls in classes.split("|"):
        last = cls.rsplit(".", 1)[-1]
        names.append(known.get(cls.lower()) or known.get(last.lower(), last[:1].upper() + last[1:]))
    return ", ".join(dict.fromkeys(names))


class Workspaces(View):
    framed = False   # Modern: the list is on the frame, the page on its card (uiframe.split)
    title, subtitle = "Workspaces", "Super + X, then Super + Q…P switches windows"
    hints = [("1-0", "select"), ("Enter", "save"), ("l", "launch"), ("g", "go"), ("t", "tidy"), ("Esc", "close")]
    popup = "~/.local/bin/wsgroups"
    icon = "\U000f0570"   # nf-md-view_carousel, as in waybar
    css = CSS

    def __init__(self, ws):
        super().__init__()
        self.ws = ws
        self.groups, self.clients, self.active = {}, [], 1
        self.sel = None
        self.armed = 0          # GLib source id while "Remove" waits for its second click
        self.win_list = None

    # ---- data ------------------------------------------------------------------------------------
    def load(self):
        self.groups = self.ws.groups()
        self.clients = self.ws.query("clients") or []
        self.active = (self.ws.query("activeworkspace") or {}).get("id", 1)

    def windows(self, n):
        return self.ws.windows(n, self.clients)

    def apps(self):
        """Open apps, one per class, for the "Use an open app" menu."""
        seen = {}
        for c in sorted(self.clients, key=lambda c: c["class"].lower()):
            if c["class"] and c["workspace"]["id"] > 0 and not c["class"].startswith(("panels.", "TUI.float")):
                seen.setdefault(c["class"], c)
        return list(seen.values())

    # ---- layout ----------------------------------------------------------------------------------
    def header_extra(self):
        return [button("Tidy", self.tidy, "flat", tooltip="Move every open window to its app's workspace (t)")]

    def build(self):
        self.load()
        if self.compact:
            # the card follows Hyprland's events instead of a 2 s timer (it shows no titles, so a window
            # opened, closed or moved and a workspace switch are all that change it; a saved group
            # reloads the config)
            self.interval = 0
            self.queued = False
            hypr_events(self.window, (b"openwindow>>", b"closewindow>>", b"movewindowv2>>", b"workspace>>",
                                      b"focusedmon>>", b"configreloaded>>"), self.changed)
            return self.build_hub() if MODERN else self.build_tile()
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["ws-list"])
        self.list.connect("row-selected", lambda _l, row: row and self.select(row.ws))
        self.rows = {}
        for n in range(1, 11):
            row = Gtk.ListBoxRow()
            row.ws = n
            self.rows[n] = row
            self.list.append(row)
        side = box(True, 0, scrolled(self.list), classes=("side",))
        side.set_size_request(290, -1)
        self.list.set_margin_top(8)

        self.detail = box(True, 0)
        for edge in ("start", "end", "top", "bottom"):
            getattr(self.detail, f"set_margin_{edge}")(24 if MODERN and edge in ("start", "end") else 20)
        self.paint_rows()
        start = self.active if 1 <= self.active <= 10 else 1
        self.list.select_row(self.rows[start])
        GLib.idle_add(lambda: self.rows[start].grab_focus() and False)
        if MODERN:
            return uiframe.split(side, scrolled(self.detail))
        return box(False, 0, side, scrolled(self.detail))

    def build_tile(self):
        """The Control Center card: the ten workspaces — dot on the current one, name, window
        class, a dot per open window — and the selected one's launch command below. Adding,
        editing and removing apps happen in the full window (a / e / d open it)."""
        self.hints = [("↑↓", "select"), ("a", "add app"), ("e", "edit"), ("d", "delete"), ("l", "launch"),
                      ("g", "go"), ("t", "tidy")]
        self.tile_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.tile_list.connect("row-selected", lambda _l, row: row and self.tile_select(row.ws))
        self.tile_list.connect("row-activated", lambda _l, row: self.ws.go(row.ws))
        self.tile_rows = {}
        for n in range(1, 11):
            row = Gtk.ListBoxRow()
            row.ws = n
            self.tile_rows[n] = row
            self.tile_list.append(row)
        self.tile_detail = box(True, 2)
        self.tile_detail.set_margin_top(10)
        self.paint_tile()
        self.sel = self.active if 1 <= self.active <= 10 else 1
        self.tile_list.select_row(self.tile_rows[self.sel])
        GLib.idle_add(lambda: self.tile_rows[self.sel].grab_focus() and False)
        return box(True, 0, self.tile_list, self.tile_detail)

    def build_hub(self):
        """The Control Center card in a style: the ten workspaces as tiles, five and five, each with its bar icon, name
        and what's open. A click goes there; the arrows choose one for the keys, as on the other card."""
        self.subtitle = ""
        self.hints = [("Enter", "go"), ("l", "launch"), ("t", "tidy"), ("e", "edit")]
        self.sel = self.active if 1 <= self.active <= 10 else 1
        self.tile_list = Gtk.FlowBox(orientation=Gtk.Orientation.VERTICAL, homogeneous=True, min_children_per_line=5,
                                     max_children_per_line=5, row_spacing=2, column_spacing=8,
                                     selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["ws-hub"])
        self.tile_list.connect("selected-children-changed",
                               lambda f: [setattr(self, "sel", c.ws) for c in f.get_selected_children()])
        self.tile_list.connect("child-activated", lambda _f, c: self.ws.go(c.ws))
        self.tile_rows = {}
        for n in range(1, 11):
            tile = Gtk.FlowBoxChild()
            tile.ws = n
            self.tile_rows[n] = tile
            self.tile_list.append(tile)
        self.paint_tile()
        self.tile_list.select_child(self.tile_rows[self.sel])
        return self.tile_list

    def paint_hub(self):
        for n, tile in self.tile_rows.items():
            g, count = self.groups.get(n), len(self.windows(n))
            sub = "Not used" if not g else "Not open" if not count else "1 window" if count == 1 else f"{count} windows"
            name = label(g["name"] if g else f"Workspace {n}", "bold", ellipsize=True)
            pic = box(False, 0, icon(g and g.get("icon") or "\U000f0570", size=18), classes=("ws-pic",))
            pic.set_valign(Gtk.Align.CENTER)
            text = box(True, 0, name, label(sub, "setting-sub"))
            text.set_valign(Gtk.Align.CENTER)
            key = label(str(n % 10), "keycap")
            key.set_valign(Gtk.Align.CENTER)
            tile.set_child(box(False, 11, pic, text, key))
            for cls, on in (("here", n == self.active), ("closed", not count)):
                (tile.add_css_class if on else tile.remove_css_class)(cls)

    def paint_tile(self):
        if MODERN:
            return self.paint_hub()
        names = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # the class column lines up
        for n, row in self.tile_rows.items():
            g, count = self.groups.get(n), len(self.windows(n))
            here = label("\u25cf" if n == self.active else " ", "accent", "ws-here")
            num = label(str(n % 10), "accent" if g else "dim", "ws-num")
            name = label(g["name"] if g else "—", "bold" if g else "dim")
            names.add_widget(name)
            cls = label(app_names(g["cls"]) if g else "unassigned", "sub" if g else "dim", ellipsize=True)
            dots = (label("\u25cf" * min(count, 4), "green") if count else label("\u25cb", "dim"))
            line = box(False, 10, here, num, name, cls, dots)
            if count:
                line.append(label(str(count), "dim"))
            row.set_child(line)
        self.paint_tile_detail()

    def tile_select(self, n):
        self.sel = n
        self.paint_tile_detail()

    def paint_tile_detail(self):
        clear(self.tile_detail)
        n, g = self.sel or 1, self.groups.get(self.sel or 1)
        wins = len(self.windows(n))
        title = f"Workspace {n % 10}" + (f" · {g['name']}" if g else "")
        self.tile_detail.append(rule_heading(title, f"{wins} open" if wins else ""))
        if g:
            self.tile_detail.append(box(False, 12, label("launch", "dim"),
                                        label(" ; ".join(g["launch"]) or "nothing", ellipsize=True)))
        else:
            self.tile_detail.append(label("No app yet. Press a to put an open one here.", "dim"))

    def paint_rows(self):
        """The list: each workspace's icon (the bar's; in the accent where you are), name, apps and windows, number."""
        for n, row in self.rows.items():
            g, count = self.groups.get(n), len(self.windows(n))
            lead = box(False, 0, icon(g and g.get("icon") or "\U000f0570", size=18),
                       classes=("ws-lead", *(["here"] if n == self.active else [] if g else ["none"])))
            lead.set_valign(Gtk.Align.CENTER)
            open_now = "Not open" if not count else "1 window" if count == 1 else f"{count} windows"
            text = box(True, 0, label(g["name"] if g else f"Workspace {n}", "bold" if g else "ws-none", ellipsize=True),
                       label(f"{open_now} · {app_names(g['cls'])}" if g else "Not used" if not count else open_now, "setting-sub", ellipsize=True))
            text.set_hexpand(True)
            row.set_child(box(False, 12, lead, text, label(str(n % 10), "accent" if n == self.active else "dim")))
            row.set_tooltip_text(f"Super + Ctrl + {n % 10}" + (" · you're here" if n == self.active else ""))

    def select(self, n):
        self.sel = n
        self.disarm()
        self.paint_detail()

    def paint_detail(self):
        clear(self.detail)
        n, g = self.sel, self.groups.get(self.sel)
        names = box(True, 1, label(g["name"] if g else "Not used yet", "heading", *(["display"] if MODERN else []), ellipsize=True),
                    label(f"Workspace {n}" + (" · you're here" if n == self.active else ""), "setting-sub"))
        names.set_hexpand(True)
        head = box(False, 8, names)
        if g and g["launch"]:
            head.append(button("Open its apps", self.launch, *(["flat"] if MODERN else []), tooltip="Start its commands (l)"))
        if n != self.active:
            head.append(button("Go there", self.go, "primary", tooltip="Switch to this workspace (g)"))
        for w in head:
            w.set_valign(Gtk.Align.CENTER)
        self.detail.append(head)

        self.win_box = box(True, 0)
        self.detail.append(self.win_box)
        self.paint_windows()

        self.fields, rows = {}, []
        pick = Gtk.MenuButton(label="Add", tooltip_text="Put an app that's open now on this workspace")
        pick.set_popover(self.app_menu())
        pick.set_create_popup_func(lambda b: popups.fit(b.get_popover()))
        for key, title, sub, value, hint in (
                ("name", "Name", "", g["name"] if g else "", "Web"),
                ("cls", "Apps", "Their windows always open here", g["cls"] if g else "", "several: a|b"),
                ("launch", "Starts with", "What runs when it's empty", " ; ".join(g["launch"]) if g else "", "several: a ; b"),
                ("new", "Super + N", "Opens another window", (g.get("new") or "") if g else "", "same as Starts with")):
            entry = Gtk.Entry(text=value, placeholder_text=hint, tooltip_text=value or None)
            entry.set_size_request(210 if key == "cls" else 270, -1)
            entry.connect("activate", lambda *_: self.save())
            entry.connect("changed", lambda *_: self.show_save())
            self.fields[key] = entry
            rows.append(setting_row(title, sub, *([box(False, 6, entry, pick)] if key == "cls" else [entry])))
            rows[-1].get_last_child().set_hexpand(False)
            rows[-1].get_first_child().set_valign(Gtk.Align.CENTER)
        self.detail.append(rule_heading("Setup", spaced=True))
        setup = box(True, 0, *rows, classes=("card", "group", "ws-setup") if MODERN else ())
        self.detail.append(setup)

        self.remove_btn = button("Remove", self.remove, "flat", "danger", tooltip="Stop using this workspace for these apps (Delete)")
        self.remove_btn.set_visible(bool(g))
        spacer = label("")
        spacer.set_hexpand(True)
        self.save_btns = box(False, 8, button("Undo", self.paint_detail, "flat", tooltip="Back to what's saved"),
                             button("Save", self.save, "primary", tooltip="Enter in a field, or Ctrl + S"))
        acts = box(False, 8, self.remove_btn, spacer, self.save_btns)
        acts.set_margin_top(12)
        self.detail.append(acts)
        self.show_save()

    def show_save(self):
        self.save_btns.set_visible(self.edited())

    def paint_windows(self):
        """The workspace's open windows in their Super + Q…P order. Drag a row (by anywhere on it) to its
        new place, or Alt + ↑ ↓ on the focused one (wsgroups place); a click focuses the window."""
        clear(self.win_box)
        wins = self.windows(self.sel)
        self.win_box.append(rule_heading("Open windows", "drag to reorder" if len(wins) > 1 and not MODERN else "", spaced=True))
        if not wins:
            self.win_box.append(label("Nothing is open here", "dim"))
            return
        self.win_list = Reorder(lambda row, to: self.place(row.address, to), self.number, css_classes=["win-order", *(["card"] if MODERN else [])])
        self.win_list.set_activate_on_single_click(True)
        self.win_list.connect("row-activated", lambda _l, row: self.focus(row.address))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # before the list's own ↑ ↓
        keys.connect("key-pressed", self.order_key)
        self.win_list.add_controller(keys)
        for i, w in enumerate(wins):
            key = label("", "keycap" if MODERN else "accent", "win-key", xalign=0.5)
            key.set_valign(Gtk.Align.CENTER)
            title = label(w["title"] or w["class"], ellipsize=True)
            title.set_hexpand(True)
            line = box(False, 12, label(G_DRAG, "dim", "drag-handle"), key, title,
                       label(app_names(w["class"]), "dim", ellipsize=True))
            line.set_hexpand(True)
            line.get_last_child().set_max_width_chars(16)
            line.get_last_child().set_width_chars(16)   # a column: the titles end in one place
            line.get_last_child().set_xalign(1.0)
            row = Gtk.ListBoxRow(child=line, tooltip_text="Super + this letter, in the window switcher (Super + X) · click to focus · drag (or Alt + \u2191\u2193) to reorder")
            row.address, row.index, row.key = w["address"], i, key
            row.set_cursor_from_name("grab")
            self.win_list.append(row)
        self.number(self.win_list.rows())
        self.win_box.append(self.win_list)

    def number(self, rows):
        """Each window's key, by its place: while one is dragged they already say what they will be."""
        for i, row in enumerate(rows):
            row.key.set_text("QWERTYUIOP"[i] if i < 10 else "")

    # ---- reordering: drag a row (uikit.Reorder), or Alt + ↑ ↓ ------------------------------------------
    def order_key(self, _ctl, keyval, _code, state):
        if not state & Gdk.ModifierType.ALT_MASK or keyval not in (Gdk.KEY_Up, Gdk.KEY_Down):
            return False
        row = self.window.get_focus()
        while row is not None and not isinstance(row, Gtk.ListBoxRow):
            row = row.get_parent()
        if row is not None and hasattr(row, "address"):
            self.place(row.address, row.index + (-1 if keyval == Gdk.KEY_Up else 1))
        return True

    def place(self, address, to):
        """A window to place `to` in the Super + Q…P order (only the list is drawn again: the form above
        keeps what's being typed); the moved row keeps the keyboard."""
        if self.ws.place(address, to):
            self.clients = self.ws.query("clients") or []
            self.paint_windows()
            row = next((r for r in self.win_list.rows() if r.address == address), None)
            if row is not None:
                row.grab_focus()
        elif self.win_list:
            self.win_list.rest()   # refused: as it was
            self.number(self.win_list.rows())
            self.win_list.queue_draw()

    def app_menu(self):
        pop = Gtk.Popover()
        menu = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        menu.set_activate_on_single_click(True)
        for c in self.apps():
            owner = next((ws for ws, g in self.groups.items() if self.ws.matches(c, g["cls"])), None)
            line = box(False, 12, label(c["class"]),
                       label(f"workspace {owner % 10}" if owner else "", "dim"))
            row = Gtk.ListBoxRow(child=line)
            row.app = c
            menu.append(row)

        def picked(_l, row):
            pop.popdown()
            self.use_app(row.app)
        menu.connect("row-activated", picked)
        pop.set_child(menu if menu.get_first_child() else label("no apps open", "dim"))
        return pop

    def changed(self, _event):
        if not self.queued and getattr(self.host, "shown", True):   # hidden: shown_changed() refreshes
            self.queued = True                                       # once it's back

            def later():
                self.queued = False
                self.refresh()
                return False
            GLib.timeout_add(50, later)   # one refresh for a burst (a move is several events)

    # ---- actions ---------------------------------------------------------------------------------
    def refresh(self):
        """Every 2 s (the card: on Hyprland's events): counts and window list follow what's open. The
        form is left alone while it's being edited, so a refresh never eats what you typed."""
        # the card shows no titles: a terminal's changing title doesn't rebuild its ten rows
        seen = lambda: (self.groups, [(c["address"], c["workspace"]["id"], "" if self.compact else c["title"])
                                      for c in self.clients], self.active)
        if self.win_list and self.win_list.held:   # a window is being dragged: not rebuilt under it
            return
        old = seen()
        self.load()
        new = seen()
        if new != old and self.compact:
            self.paint_tile()
            return
        elif new != old:
            self.paint_rows()
            if not self.typing() and not self.edited():
                self.paint_detail()

    def edited(self):
        g = self.groups.get(self.sel) or {}
        now = self.form()
        return (now["name"], now["cls"], now["launch"], now["new"]) != \
            (g.get("name", ""), g.get("cls", ""), g.get("launch", []), g.get("new", "") or "")

    def form(self):
        f = {k: e.get_text().strip() for k, e in self.fields.items()}
        f["launch"] = [c.strip() for c in f["launch"].split(";") if c.strip()]
        return f

    def reload(self, msg, kind="ok"):
        self.load()
        if self.compact:
            self.paint_tile()
        else:
            self.paint_rows()
            self.paint_detail()
        self.say(msg, kind)

    def save(self):
        f = self.form()
        if not f["name"] or not f["cls"]:
            self.say("Name and window class are both needed", "bad")
            return
        try:
            re.compile(f["cls"])
        except re.error:
            self.say(f"Not a valid class pattern: {f['cls']}", "bad")
            return
        self.groups = self.ws.groups()
        self.groups[self.sel] = {**self.groups.get(self.sel, {}), "name": f["name"], "cls": f["cls"], "launch": f["launch"], "new": f["new"]}
        self.ws.write_conf(self.groups)
        self.reload(f"Saved workspace {self.sel % 10}")

    def use_app(self, c):
        groups = self.ws.groups()
        err = self.ws.assign(groups, self.sel, c["class"], c.get("pid"))
        if err:
            self.say(err, "bad")
            return
        self.ws.write_conf(groups)
        self.reload(f"{c['class']} now opens on workspace {self.sel % 10}")

    def launch(self):
        started = self.ws.launch(self.sel, force=True)
        self.say("Launched" if started else "Nothing to launch: set a launch command first",
                 "ok" if started else "bad")

    def go(self):
        self.ws.go(self.sel)
        self.close()

    def focus(self, address):
        self.ws.dispatch(f'hl.dsp.focus({{ window = "address:{address}" }})')
        self.close()

    def tidy(self):
        moved = self.ws.tidy()
        GLib.timeout_add(300, lambda: self.reload(f"Moved {moved} window(s) to their workspaces") and False)

    def remove(self):
        if not self.armed:      # first click arms it, a second one within 3 s removes
            self.remove_btn.set_label("Click again to remove")
            self.remove_btn.add_css_class("armed")
            self.armed = GLib.timeout_add(3000, self.disarm)
            return
        self.disarm()
        name = self.groups[self.sel]["name"]
        groups = self.ws.groups()
        groups.pop(self.sel, None)
        self.ws.write_conf(groups)
        self.reload(f"Removed {name} from workspace {self.sel % 10}")

    def disarm(self):
        if self.armed:
            GLib.source_remove(self.armed)
            self.armed = 0
        if getattr(self, "remove_btn", None):
            self.remove_btn.set_label("Remove")
            self.remove_btn.remove_css_class("armed")
        return False

    def key(self, keyval, state):
        if state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_s, Gdk.KEY_S):
            self.save()
            return True
        if self.typing():
            return False
        name = Gdk.keyval_name(keyval) or ""
        if self.compact:   # the card: go / launch / tidy here, editing in the full window
            if name.isdigit():
                (self.tile_list.select_child if MODERN else self.tile_list.select_row)(self.tile_rows[int(name) or 10])
            elif name in ("g", "Return"):
                self.ws.go(self.sel)
            elif name == "l":
                self.say("Launched" if self.ws.launch(self.sel, force=True) else "Nothing to launch")
            elif name == "t":
                self.tidy()
            elif name in ("a", "e", "d"):
                subprocess.Popen([os.path.expanduser(self.popup)], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                return False
            return True
        if name.isdigit():
            self.list.select_row(self.rows[int(name) or 10])
            return True
        actions = {"l": self.launch, "g": self.go, "t": self.tidy, "Delete": self.remove}
        if name in actions:
            actions[name]()
            return True
        return False


def make(ws=None):
    """The view, for run() here and for the Control Center."""
    return Workspaces(ws or load_wsgroups())


def main(ws=None):
    run(make(ws), "panels.workspaces", (940, 680))


if __name__ == "__main__":
    main()
