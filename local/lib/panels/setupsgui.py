#!/usr/bin/env panel
# setupsgui.py — Setups (Super + Ctrl + R, the bar's briefcase): work environments saved by name — which
# windows, on which workspace, each Chrome window's tabs, each VS Code window's folder, each terminal's
# folder, agentmux's project — and opened again in one go. `setupsgui.py --login` is the same panel after a
# login (sessionlib.py ask): the last session selected, Enter opens it again, Esc leaves everything closed.
#
#   left   Recently closed (closedlib.py: the windows closed since the login, Super + Z reopens the latest),
#          Last session (what the last Log out / Restart / Shutdown left; this PC's), then your setups
#   right  the selected one's workspaces, folded: a click shows its windows (× takes one out, + Add a window
#          puts an open window or an app in that workspace)
#
# Keys: Enter (or a double-click) open · r record the desktop as a new setup · n new empty setup · a add (an open window, a whole
# workspace, an app) · u update from the desktop · F2 rename · Delete delete (u and Delete ask once).
# Opening is sessionlib's, in the background (the unit setups-restore): one window at a time, the next once the
# last one is up and the CPU has calmed down, each on its workspace while you stay on yours; what's open already
# is left alone. The panel follows it (the backdrop goes dark until it's done; Stop stops it); closed, the
# restore carries on, and the panel opened again shows how far it got. Setups live in
# ~/code/.projects/setups.json (the private project-list repo): pulled when the panel opens, committed and
# pushed after each change, so both PCs have the same ones.
import os, sys, threading, time, uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, Gio, GLib, Gtk, View, box, button, clear, icon, label, rule_heading, run, scrolled, show_icon, hypr_events
import uiframe
from gtkkit import themelib
from uikit import empty
import closedlib
import folds
import sessionlib

MODERN = True   # one layout in every style


def drawn(glyph, *classes):
    """An item's icon: Modern's in its colour, Terminal's a dim glyph."""
    return icon(glyph, *classes) if MODERN else label(glyph, *classes, "dim")

ICON = "\U000f0814"   # nf-md-briefcase_outline, as in waybar
LAST = "last"         # the Last session's id in the list
CLOSED = "closed"     # Recently closed's
ACTIONS = {"poweroff": "Shutdown", "reboot": "Restart", "logout": "Log out"}
# a window's state while its setup opens: its sign, its colour, the word
SAYS = {"wait": ("\U000f0150", "dim", "waiting"),       # nf-md-clock_outline
        "busy": ("\U000f0453", "amber", "opening\u2026"),   # nf-md-refresh
        "done": ("\U000f012c", "green", "open"),          # nf-md-check
        "stuck": ("\U000f0026", "red", "didn't open")}    # nf-md-alert
CSS = """
.end-row { padding: 5px 2px; border-bottom: 1px solid alpha(#c0caf5, .04); }
.ws-group .end-row { padding: 5px 10px 5px 34px; } .ws-group .end-row:last-child { border-bottom: none; }
.end-row.waits { opacity: .6; } .end-row.opens { background: alpha(#e0af68, .06); }
.end-status { min-width: 84px; }
.end-glyph { min-width: 18px; }
.end-row button { padding: 0 8px; min-height: 0; }
.setup-list > row { padding: 8px 14px; }
.setup-head { min-height: 36px; margin-bottom: 10px; }
.pick-row { padding: 3px 2px; }
.ws-group { border: 1px solid alpha(#3b4261, .7); margin-bottom: 8px; }
button.ws-head { padding: 7px 10px; }
.ws-num { min-width: 18px; color: #6b8fe0; font-weight: bold; } .ws-name { color: #c0caf5; font-weight: bold; }
.ws-chevron, .ws-icon, .ws-count, .ws-more { color: #a9b1d6; font-weight: normal; } .ws-count.green { color: #9ece6a; }
button.ws-add { margin: 2px 0 4px 24px; font-weight: normal; }
.ws-more { margin: 8px 0 6px 2px; } .ws-empty flowboxchild { padding: 0; }
.setup-progress { margin-bottom: 14px; } .setup-now { color: #a9b1d6; }
progressbar.setup-bar trough { min-height: 4px; background: #292e42; border: none; border-radius: 0; }
progressbar.setup-bar progress { min-height: 4px; background: #6b8fe0; border: none; border-radius: 0; }
"""


def shown_name(item):
    return sessionlib.NAMES.get(item["class"]) or item["name"]   # (one saved before it had a better name)


def item_glyph(item, groups=None):
    """Its icon: its kind's, else its workspace group's (Projects, Databases…), else a box."""
    if item["class"] == "agentmux.app":
        return "\U000f167a"
    if item["kind"] == "app":
        g = next((g for g in (groups or {}).values() if sessionlib.wsgroups.matches({"class": item["class"]}, g["cls"])), None)
        if g and g.get("icon"):
            return g["icon"]
    return {"chrome": "\U000f02af", "code": "\U000f0a1e", "kitty": "",        # google-chrome, vscode, terminal
            "agentmux": "\U000f167a"}.get(item["kind"], "\U000f03d6")               # robot, package


def ws_label(ws, groups):
    if ws.lstrip("-").isdigit():
        g = groups.get(int(ws))
        return f"Workspace {ws}" + (f" · {g['name']}" if g else "")
    return ws.removeprefix("special:").capitalize()


class Setups(View):
    subtitle = "work environments, opened in one go"
    framed = False   # Modern: the list is on the frame, the page on its card (uiframe.split)
    icon = ICON
    title = "Setups"
    interval = 0
    css = CSS

    def __init__(self, login=False):
        super().__init__()
        self.login = login
        self.setups = sessionlib.load_setups()
        self.session, asking = sessionlib.last_session()
        self.closed = [] if login else closedlib.groups()   # newest first
        self.selected = LAST if self.session and (login or not self.setups) else \
            (self.setups[0]["id"] if self.setups else CLOSED if self.closed else None)
        self.opening = None     # the restore under way (sessionlib's job) while the panel follows it
        self.watching = False   # Hyprland's windows followed
        self.monitor = None     # watching sessionlib.RESTORE for its progress
        self.picking = False
        self.renaming = None    # the Gtk.Entry while a name is typed
        self.armed = None       # (action, setup id) asked once: the same again within 3 s does it
        self.head_buttons = {}  # action -> its header button (turns red when armed)
        self.expanded = {}      # setup id -> the workspaces shown open (all start collapsed)
        self.pick_ws = None     # the workspace the Add picker adds to (None: each window's own)
        self.groups = sessionlib.wsgroups.groups()
        self.status_rows = {}   # item index -> (its sign's box, its word) while its workspace is shown open
        self.ws_counts = {}     # workspace -> (its header's count, its items)
        self.now_open, self.seen, self.marking = set(), None, 0
        self.normal_hints = [("Enter", "restore"), ("Esc", "not now")] if login else \
            [("Enter", "open"), ("r", "record"), ("n", "new"), ("a", "add"), ("u", "update"), ("F2", "rename"),
             ("Del", "delete"), ("Esc", "close")]
        self.hints = self.normal_hints
        if login:
            self.subtitle = "open again what was open before?"

    # ---- data --------------------------------------------------------------------------------------------
    def session_items(self):
        s = self.session or {}
        # a list saved before items existed: one entry per app
        return s.get("items") or [{"kind": "app", "detail": "", **a} for a in s.get("apps", [])]

    def current(self):
        """(name, items, is it a saved setup) of the selected one; while a restore is under way, what it opens."""
        if self.opening:
            return self.opening["name"], self.opening["items"], False
        if self.selected == LAST and self.session:
            when = time.strftime("%a %H:%M", time.localtime(self.session.get("at", 0)))
            return f"Last session · {ACTIONS.get(self.session.get('action'), 'ended')} {when}", self.session_items(), False
        s = self.setup(self.selected)
        return (s["name"], s["items"], True) if s else ("", [], False)

    def setup(self, sid):
        return next((s for s in self.setups if s["id"] == sid), None)

    def changed(self, message):
        """Save setups.json, then commit + push it in the background (the other PC pulls it)."""
        sessionlib.save_setups(self.setups)

        def push():
            problem = sessionlib.push_setups(message)
            if problem:
                GLib.idle_add(self.say, f"saved here, not synced: {problem}", "bad", 8)
        threading.Thread(target=push, daemon=True).start()

    def pull(self):
        """In a thread: what the other PC changed; the list redrawn if anything did."""
        sessionlib.pull_setups()
        if sessionlib.load_setups() != self.setups:
            def apply():
                if self.opening or self.renaming:   # not now: once the restore / the name is done
                    GLib.timeout_add(1000, apply)
                    return False
                fresh = sessionlib.load_setups()   # read again: a change made here since is in it too
                if fresh != self.setups:
                    self.setups = fresh
                    if self.selected not in (LAST, CLOSED, None) and not self.setup(self.selected):
                        self.selected = self.setups[0]["id"] if self.setups else (LAST if self.session else None)
                    self.paint()
                return False
            GLib.idle_add(apply)

    # ---- layout ------------------------------------------------------------------------------------------
    def build(self):
        if self.login:
            sessionlib.answered()   # offered once: opened or not, it isn't asked about again
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["setup-list"])
        self.list.connect("row-selected", self.row_selected)
        # a click only selects (it opened the setup at once); Enter, a double-click or Open opens it
        self.list.set_activate_on_single_click(False)
        self.list.connect("row-activated", lambda *_: self.open_selected())
        self.list.set_margin_top(8)
        record = button("Record current", lambda: self.record(), "flat", tooltip="The desktop now, as a new setup (r)")
        new = button("New", lambda: self.new(), "flat", tooltip="An empty setup, to add windows to (n)")
        side = box(True, 0, scrolled(self.list), box(False, 4, record, new), classes=("side",))
        side.get_last_child().set_margin_start(10)
        side.get_last_child().set_margin_bottom(10)
        side.set_size_request(260, -1)
        self.detail = box(True, 0)
        for edge in ("start", "end", "top", "bottom"):
            getattr(self.detail, f"set_margin_{edge}")(18)
        job = sessionlib.restoring()
        if job:   # opened again while one is under way: follow it
            self.selected = job["sid"]
            self.follow(job)
        else:
            self.paint()
        threading.Thread(target=self.pull, daemon=True).start()
        page = self.page = scrolled(self.detail)
        page.connect("map", lambda *_: self.watching or self.watch())
        page.set_hexpand(True)   # the detail takes the rest of the width (a wrapped line otherwise wraps per word)
        if MODERN:
            return uiframe.split(side, page)
        return box(False, 0, side, page)

    def watch(self):
        self.watching = True
        hypr_events(self.page.get_root(), (b"openwindow>>", b"closewindow>>"), self.windows_changed)

    def paint(self):
        self.paint_list()
        self.paint_detail()

    def paint_list(self):
        self.painting = True
        clear(self.list)
        entries = []
        if self.closed:
            n = sum(len(g) for g in self.closed)
            entries.append((CLOSED, "Recently closed", f"{n} window{'s' * (n != 1)} · Super + Z"))
        if self.session:
            when = time.strftime("%a %H:%M", time.localtime(self.session.get("at", 0)))
            entries.append((LAST, "Last session", f"{ACTIONS.get(self.session.get('action'), 'ended')} · {when}"))
        for s in self.setups:
            n = len(s["items"])
            entries.append((s["id"], s["name"], f"{n} window{'s' * (n != 1)}"))
        for sid, name, sub in entries:
            row = Gtk.ListBoxRow(child=box(True, 1, label(name, "dim" if sid in (LAST, CLOSED) and not MODERN else "sub", ellipsize=True),
                                           label(sub, "dim", ellipsize=True)))
            row.sid = sid
            self.list.append(row)
            if sid == self.selected:
                self.list.select_row(row)
                GLib.idle_add(lambda r=row: r.grab_focus() and False)
        self.painting = False

    def row_selected(self, _l, row):
        if row and not self.painting and row.sid != self.selected and not self.opening:
            self.selected, self.picking, self.armed = row.sid, False, None
            self.cancel_rename()
            self.paint_detail()

    def paint_detail(self):
        clear(self.detail)
        self.status_rows, self.ws_counts, self.seen = {}, {}, None
        self.head_buttons = {}
        if self.picking:
            return self.paint_picker()
        if self.selected == CLOSED and not self.opening:
            return self.paint_closed()
        if self.selected is None:
            self.detail.append(empty(self.icon, "No setups yet", "A setup opens the same windows again, where they were",
                                     button("Record current", lambda: self.record(), "primary", tooltip="The desktop now, as a new setup (r)"),
                                     button("Start an empty one", lambda: self.new(), tooltip="To add windows to (n)")))
            return
        name, items, saved = self.current()
        head = box(False, 8, classes=("setup-head",))
        if self.renaming:
            if self.renaming.get_parent():   # still in the header painted before: one parent at a time
                self.renaming.get_parent().remove(self.renaming)
            head.append(self.renaming)
        else:
            # the list beside it says when the last session ended
            head.append(label(name.split(" · ")[0] if self.selected == LAST else name, "display", ellipsize=True))
            head.get_last_child().set_hexpand(True)
        if self.opening:
            open_b = button("Stop", self.stop, "primary", tooltip="Nothing more opens; what's open stays")
        else:
            open_b = button("Restore" if self.selected == LAST else "Open", lambda: self.open_selected(), "primary")
            open_b.set_sensitive(bool(items))
        if saved and not self.opening:
            for text, act, tip in (("Add", lambda: self.start_picking(), "An open window, a whole workspace, an app (a)"),
                                   ("Update", self.update, "Replace its windows with the desktop now (u)"),
                                   ("Rename", self.rename, "F2"), ("Delete", self.delete, "Delete")):
                b = button(text, lambda f=act: self.from_header(f), "flat", tooltip=tip)
                if self.armed and self.armed[0] == getattr(act, "__name__", ""):
                    b.add_css_class("armed")
                self.head_buttons[getattr(act, "__name__", text)] = b
                head.append(b)
        elif self.selected == LAST and not self.opening and items:
            head.append(button("Save as setup", lambda: self.record(items=items), "flat"))
        head.append(open_b)
        self.detail.append(head)
        if self.opening:
            self.paint_progress()
        used = {it["workspace"] for it in items}
        names = self.workspaces(items, saved)
        for ws in names:
            if ws in used:
                self.paint_workspace(ws, items, saved)
        if len(names) > len(used):
            self.paint_empty([ws for ws in names if ws not in used], not items)
        if self.selected == LAST and (self.session or {}).get("threads"):
            self.detail.append(rule_heading("Agent threads", str(len(self.session["threads"])), spaced=True))
            self.sheet().append(box(False, 10, drawn("\U000f167a", "end-glyph"), label("agentmux", "sub"),
                                   label(", ".join(self.session["threads"]), "dim", ellipsize=True),
                                   label("back with agentmux", "dim", xalign=1.0), classes=("end-row",)))
        self.mark_open()

    def sheet(self):
        """What a list of windows goes in: a card in Modern, the page itself in Terminal."""
        if not MODERN:
            return self.detail
        card = box(True, 0, classes=("card", "setup-sheet"))
        self.detail.append(card)
        return card

    # ---- Recently closed ---------------------------------------------------------------------------------
    def paint_closed(self):
        """What closed since the login, newest first; windows closed together are one entry, reopened together."""
        head = box(False, 8, label("Recently closed", "display" if MODERN else "bold", ellipsize=True),
                   classes=("setup-head",))
        head.get_last_child().set_hexpand(True)
        head.append(button("Clear", self.forget_closed, "flat", tooltip="Forget these windows"))
        head.append(button("Reopen last", lambda: self.reopen(self.closed[0]), "primary", tooltip="Enter, or Super + Z anywhere"))
        self.detail.append(head)
        sheet = self.sheet()
        for group in self.closed:
            when = time.strftime("%H:%M", time.localtime(group[0]["at"]))
            if len(group) > 1:
                line = box(False, 10, label(f"{len(group)} windows closed together · {when}", "accent"), classes=("pick-row",))
                line.get_last_child().set_hexpand(True)
                line.append(button("Reopen all", lambda g=group: self.reopen(g), "flat"))
                sheet.append(line)
            for entry in group:
                item = entry["item"]
                detail = label(item.get("detail", ""), "dim", ellipsize=True)
                detail.set_hexpand(True)
                sheet.append(box(False, 10, drawn(item_glyph(item, self.groups), "end-glyph"), label(shown_name(item), "sub"),
                                       detail, label(f"{ws_label(item['workspace'], self.groups)} · {when}", "dim"),
                                       button("Reopen", lambda e=entry: self.reopen([e]), "flat"), classes=("end-row",)))

    def reopen(self, entries):
        """In a unit of its own, as a restore: it goes on once the panel is closed."""
        if closedlib.start_reopen([e["id"] for e in entries]):
            self.close()
        else:
            self.say("couldn't reopen it (systemd-run failed)", "bad", 8)

    def forget_closed(self):
        closedlib.clear()
        self.closed = []
        self.selected = self.setups[0]["id"] if self.setups else (LAST if self.session else None)
        self.paint()

    def workspaces(self, items, saved):
        """The workspaces to list: a setup's all ten (so an empty one can be filled) and any other it uses;
        the last session's, and any while opening, only those with windows."""
        names = [str(n) for n in range(1, 11)] if saved and not self.opening else []
        for it in items:
            if it["workspace"] not in names:
                names.append(it["workspace"])
        return sorted(names, key=lambda w: sessionlib.ws_order({"workspace": w}))

    def paint_workspace(self, ws, items, saved):
        """One workspace: a header (click: open / close) with what's in it and how much of that is open; open,
        its windows (× takes one out) and + Add a window. All open while the setup is opening."""
        mine = [i for i, it in enumerate(items) if it["workspace"] == ws]
        shown = bool(self.opening) or ws in self.expanded.get(self.selected, set())
        group = self.groups.get(int(ws)) if ws.lstrip("-").isdigit() else None
        count = label("", "ws-count", xalign=1.0)
        line = box(False, 10)
        if not self.opening:
            line.append(folds.caret(("ws", self.selected, ws), shown, "ws-chevron", size=14))
        if group:
            line.append(label(ws, "ws-num", xalign=0.5))
            line.get_last_child().set_valign(Gtk.Align.CENTER)
        line.append(label(group["name"] if group else ws_label(ws, self.groups), "ws-name"))
        if not shown:   # its windows' icons, while they aren't listed under it
            line.append(box(False, 8, *(icon(item_glyph(items[i], self.groups), "ws-icon") for i in mine)))
        line.append(Gtk.Box(hexpand=True))
        line.append(count)
        head = Gtk.Button(child=line, css_classes=["flat", "ws-head"])
        head.connect("clicked", lambda *_: self.toggle_ws(ws))
        head.set_can_target(not self.opening)
        self.ws_counts[ws] = (count, mine)
        group_box = box(True, 0, head, classes=("ws-group",))
        self.detail.append(group_box)
        if not shown:
            return
        for i in mine:
            group_box.append(self.item_row(i, items[i], saved))
        if saved and not self.opening:
            add = button("Add a window", lambda: self.start_picking(ws), "flat", "ws-add", icon="\uf067")
            add.set_halign(Gtk.Align.START)
            group_box.append(add)

    def paint_empty(self, names, nothing):
        """The workspaces the setup leaves empty, on one line: a click picks windows for that one."""
        self.detail.append(label("Nothing in it yet. Add windows to a workspace:" if nothing else "Add to an empty workspace",
                                 "ws-more"))
        flow = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=10, column_spacing=6, row_spacing=6,
                           halign=Gtk.Align.START, css_classes=["ws-empty"])
        for ws in names:
            g = self.groups.get(int(ws))
            b = button(f"{ws}  {g['name']}" if g else ws, lambda ws=ws: self.start_picking(ws), "small", tooltip="Add windows to it")
            flow.append(Gtk.FlowBoxChild(child=b, focusable=False))
        self.detail.append(flow)

    def paint_progress(self):
        """Over the windows while they open: how many are, and which one is on its way."""
        self.bar = Gtk.ProgressBar(css_classes=["setup-bar"])
        self.bar_text = label("", "setup-now", ellipsize=True)
        self.detail.append(box(True, 8, self.bar, self.bar_text, classes=("setup-progress",)))

    def mark_open(self):
        """Each window's state, where it is on the page: while opening how far it got, else whether it's open now."""
        items = self.current()[1]
        if self.opening:
            states = {int(i): st for i, st in self.opening["states"].items()}
            for i in self.status_rows:
                self.set_state(i, *states.get(i, ("wait", "")))
            self.now_open = {i for i, (st, _t) in states.items() if st == "done"}
            failed = [i for i, (st, _t) in states.items() if st == "stuck"]
            busy = next((i for i, (st, _t) in states.items() if st == "busy"), None)
            self.bar.set_fraction((len(self.now_open) + len(failed)) / max(1, len(items)))
            self.bar_text.set_text(" · ".join([f"{len(self.now_open)} of {len(items)} open"]
                                              + ([f"{len(failed)} didn't open"] if failed else [])
                                              + ([f"opening {shown_name(items[busy])}"] if busy is not None else [])))
            if busy is not None and busy != self.seen:
                self.seen = busy
                GLib.idle_add(self.bring, busy)
        else:
            self.now_open = sessionlib.open_now(items)
            for i in self.status_rows:
                self.set_state(i, "done" if i in self.now_open else None, "open now")
        for count, mine in self.ws_counts.values():
            n = len(self.now_open & set(mine))
            count.set_text(f"{n} of {len(mine)} open" if n or self.opening else f"{len(mine)} window{'s' * (len(mine) != 1)}")
            (count.add_css_class if n == len(mine) else count.remove_css_class)("green")

    def bring(self, i):
        """The row being opened, into view."""
        row = self.status_rows.get(i)
        found, at = row[0].get_parent().get_parent().compute_bounds(self.detail) if row else (False, None)
        if found:
            adj = self.page.get_vadjustment()
            y, h = at.get_y() + 18, at.get_height()
            if y < adj.get_value() or y + h > adj.get_value() + adj.get_page_size() - 40:
                adj.set_value(max(0, y - adj.get_page_size() / 3))
        return False

    def windows_changed(self, *_):
        """A window opened or closed: what's open now said again, in place."""
        if not self.marking and not self.opening:
            def mark():
                self.marking = 0
                if not self.opening and not self.picking and self.ws_counts:
                    self.mark_open()
                return False
            self.marking = GLib.timeout_add(300, mark)

    def toggle_ws(self, ws):
        if self.opening:
            return
        shown = self.expanded.setdefault(self.selected, set())
        shown.symmetric_difference_update({ws})
        head = self.ws_counts[ws][0].get_ancestor(Gtk.Button)
        folds.fold(head, self.paint_detail, (self.selected, ws))

    def item_row(self, i, item, saved):
        detail = label(item.get("detail", ""), "dim", "end-detail", ellipsize=True)
        detail.set_hexpand(True)
        slot, status = box(False, 0, classes=("end-mark",)), label("", "end-status")
        slot.set_valign(Gtk.Align.CENTER)
        row = box(False, 10, drawn(item_glyph(item, self.groups), "end-glyph"), label(shown_name(item), "sub"), detail, box(False, 8, slot, status),
                  classes=("end-row",))
        self.status_rows[i] = (slot, status)
        if saved and not self.opening:
            row.append(button("\u00d7", lambda i=i: self.remove(i), "flat", tooltip="Remove from this setup"))
        return row

    def set_state(self, i, state, text):
        """A row's state at its right, a sign and a word (None: nothing to say)."""
        slot, status = self.status_rows[i]
        row = slot.get_parent().get_parent()
        glyph, colour, said = SAYS.get(state, ("", "dim", ""))
        for w in (slot, status):
            for c in ("dim", "amber", "green", "red"):
                w.remove_css_class(c)
            w.add_css_class(colour)
        (row.add_css_class if state == "wait" else row.remove_css_class)("waits")
        (row.add_css_class if state == "busy" else row.remove_css_class)("opens")
        show_icon(slot, glyph, size=14) if glyph else clear(slot)
        slot.glyph = glyph
        slot.set_visible(bool(glyph))
        status.set_text(text if text in ("open now", "already open", "stopped") else said)
        status.set_visible(bool(glyph))
        status.set_tooltip_text(text or None)

    # ---- the Add picker ----------------------------------------------------------------------------------
    def paint_picker(self):
        s = self.setup(self.selected)
        where = f" · {ws_label(self.pick_ws, self.groups)}" if self.pick_ws else ""
        head = box(False, 8, label(f"Add to {s['name']}{where}", "bold"), classes=("setup-head",))
        head.get_last_child().set_hexpand(True)
        head.append(button("Done", lambda: self.stop_picking(), "primary"))
        self.detail.append(head)
        items = sessionlib.capture()
        self.detail.append(rule_heading("Open windows", f"{len(items)}", spaced=True))
        sheet = self.sheet()
        last_ws = None
        for item in items:
            if item["workspace"] != last_ws:
                last_ws = item["workspace"]
                same = [it for it in items if it["workspace"] == last_ws]
                line = box(False, 10, label(ws_label(last_ws, self.groups), "accent"), classes=("pick-row",))
                line.get_last_child().set_hexpand(True)
                line.append(button(f"Add the workspace ({len(same)})", lambda w=same: self.add(w), "flat"))
                sheet.append(line)
            line = box(False, 10, drawn(item_glyph(item, self.groups), "end-glyph"), label(shown_name(item), "sub"),
                       label(item.get("detail", ""), "dim", ellipsize=True), classes=("end-row",))
            line.get_last_child().set_hexpand(True)
            line.append(button("Add", lambda it=item: self.add([it]), "flat"))
            sheet.append(line)
        self.detail.append(rule_heading("Apps", spaced=True))
        sheet = self.sheet()
        for cls, name, argv in self.known_apps():
            line = box(False, 10, label(name, "sub"), label(" ".join(argv), "dim", ellipsize=True),
                       classes=("end-row",))
            line.get_last_child().set_hexpand(True)
            line.append(button("Add", lambda c=cls, n=name, a=argv: self.add([sessionlib.app_item(c, n, a)]), "flat"))
            sheet.append(line)

    def known_apps(self):
        """The apps this desktop knows how to start: the workspace groups' and the app hotkeys' (apps.conf)."""
        apps, seen = [], set()
        for n, g in sorted(self.groups.items()):
            for cls, cmd in zip(g["cls"].split("|"), g["launch"]):
                if cls not in seen and not cls.startswith(sessionlib.SKIP):
                    seen.add(cls)
                    apps.append((cls, sessionlib.name_of({"class": cls, "title": ""}) if not cls.startswith("sami.")
                                 else g["name"], [os.path.expanduser(a) for a in cmd.split()]))
        try:
            for line in open(os.path.expanduser("~/.config/hypr/apps.conf")):
                parts = [p.strip() for p in line.split("|")]
                if len(parts) == 3 and not line.lstrip().startswith("#") and parts[1] not in seen:
                    seen.add(parts[1])
                    apps.append((parts[1], sessionlib.name_of({"class": parts[1], "title": ""}),
                                 [os.path.expanduser(a) for a in parts[2].split()]))
        except OSError:
            pass
        return apps

    # ---- actions -----------------------------------------------------------------------------------------
    def open_selected(self):
        if self.selected == CLOSED and self.closed and not self.opening:
            return self.reopen(self.closed[0])
        name, items, _saved = self.current()
        if self.opening or self.picking or self.renaming or not items or sessionlib.restoring():
            return
        if not sessionlib.start_restore(self.selected, name, items):
            self.say("couldn't start the restore (systemd-run failed)", "bad", 8)
            return
        self.follow(sessionlib.restore_job())

    def follow(self, job):
        """Show a restore under way, and follow its progress (sessionlib writes RESTORE after each step)."""
        self.opening = job
        self.paint()
        self.hints = [("Esc", "close · it carries on")]
        self.host.show_hints()
        self.host.set_backdrop_opaque(True)   # the windows open behind it unseen, the screen stays still
        self.monitor = Gio.File.new_for_path(sessionlib.RESTORE).monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self.monitor.connect("changed", self.restore_changed)
        self.restore_changed()

    def restore_changed(self, *_):
        job = sessionlib.restore_job()
        if not self.opening or not job:
            return
        self.opening = job
        self.mark_open()
        self.set_subtitle("opening\u2026")
        if job["state"] in ("done", "stopped"):
            self.monitor.cancel()
            self.monitor = None
            self.host.set_backdrop_opaque(False)
            failed = [shown_name(job["items"][int(i)]) for i, (state, _t) in job["states"].items() if state == "stuck"]
            if job["state"] == "done" and not failed:
                self.set_subtitle(f"{job['name']} is open")
                GLib.timeout_add(1500, lambda: self.close() or False)
                return
            done = sum(state == "done" for state, _t in job["states"].values())
            self.set_subtitle(f"{'stopped' if job['state'] == 'stopped' else 'finished'} · {done} of {len(job['items'])} open")
            if failed:   # (it stays, to say so)
                self.say(f"{', '.join(failed)} didn't open", "bad", 12)
            self.opening = None
            self.hints = self.normal_hints
            self.host.show_hints()
            self.paint()

    def stop(self):
        """Stop the restore: the window being opened is waited for (its workspace rules put back), nothing
        more opens. systemctl waits for the unit, so in a thread; the panel hears it in RESTORE."""
        def end():
            sessionlib.stop_restore()
            GLib.idle_add(lambda: self.restore_changed() or False)   # it may have been over already: nothing written then
        threading.Thread(target=end, daemon=True).start()
        self.set_subtitle("stopping…")

    def record(self, items=None):
        """The desktop now (or the Last session's list) as a new setup; its name typed next."""
        items = items if items is not None else sessionlib.capture()
        s = {"id": uuid.uuid4().hex[:12], "name": self.free_name(), "created": time.time(), "updated": time.time(),
             "items": items}
        self.setups.append(s)
        self.selected = s["id"]
        self.changed(f"record {s['name']}")
        self.paint_list()
        self.rename()

    def new(self):
        self.record(items=[])

    def free_name(self):
        names = {s["name"] for s in self.setups}
        n = 1
        while f"Setup {n}" in names:
            n += 1
        return f"Setup {n}"

    def from_header(self, action):
        """A header button pressed while the name is being typed: the name is kept first (the header
        stays as it is: no jump), then the button does its thing."""
        if self.renaming:
            s = self.setup(self.selected)
            text = self.renaming.get_text().strip()
            if s and text and text != s["name"]:
                old, s["name"] = s["name"], text
                self.changed(f"rename {old} to {text}")
                self.paint_list()
            self.renaming = None
            self.paint_detail()
            if action == self.rename:   # Rename again: done renaming
                return
        action()

    def ask_once(self, action):
        """True the second time within 3 s (the button turns red the first time; nothing else redrawn)."""
        if self.armed == (action, self.selected):
            self.armed = None
            return True
        self.armed = (action, self.selected)
        b = self.head_buttons.get(action)
        if b:
            b.add_css_class("armed")

        def disarm(armed=self.armed):
            if self.armed == armed:
                self.armed = None
                b = self.head_buttons.get(action)
                if b:
                    b.remove_css_class("armed")
        GLib.timeout_add(3000, lambda: disarm() or False)
        self.say("again to confirm", "ok", 3)
        return False

    def update(self):
        s = self.setup(self.selected)
        if s and self.ask_once("update"):
            s["items"], s["updated"] = sessionlib.capture(), time.time()
            self.changed(f"update {s['name']}")
            self.paint()

    def delete(self):
        s = self.setup(self.selected)
        if s and self.ask_once("delete"):
            self.setups.remove(s)
            self.selected = self.setups[0]["id"] if self.setups else (LAST if self.session else None)
            self.changed(f"delete {s['name']}")
            self.paint()

    def rename(self):
        s = self.setup(self.selected)
        if not s:
            return
        entry = Gtk.Entry(text=s["name"], hexpand=True)
        entry.connect("activate", lambda e: self.finish_rename(e.get_text()))
        self.renaming = entry
        self.paint_detail()
        GLib.idle_add(lambda: entry.grab_focus() and entry.select_region(0, -1) or False)

    def finish_rename(self, text):
        s = self.setup(self.selected)
        self.renaming = None
        if s and text.strip() and text.strip() != s["name"]:
            old, s["name"] = s["name"], text.strip()
            self.changed(f"rename {old} to {s['name']}")
        self.paint()

    def cancel_rename(self):
        if self.renaming:
            self.renaming = None
            self.paint_detail()

    def start_picking(self, ws=None):
        """The Add picker: into workspace ws (a workspace's + Add a window), else each window to its own."""
        if self.setup(self.selected):
            self.picking, self.pick_ws = True, ws
            self.paint_detail()

    def stop_picking(self):
        if self.pick_ws:   # back to that workspace, open, with what was just added in it
            self.expanded.setdefault(self.selected, set()).add(self.pick_ws)
        self.picking, self.pick_ws = False, None
        self.paint()

    def add(self, items):
        s = self.setup(self.selected)
        if s:
            items = [dict(it, workspace=self.pick_ws) if self.pick_ws else dict(it) for it in items]
            s["items"] = sorted(s["items"] + items, key=sessionlib.ws_order)
            s["updated"] = time.time()
            self.changed(f"add {', '.join(it['name'] for it in items)} to {s['name']}")
            self.say(f"added {len(items)} to {s['name']}", "ok", 3)
            self.paint_list()

    def remove(self, i):
        s = self.setup(self.selected)
        if s:
            gone = s["items"].pop(i)
            self.changed(f"{s['name']}: remove {gone['name']}")
            self.paint()

    def key(self, keyval, state):
        if self.renaming:
            if keyval == Gdk.KEY_Escape:
                self.cancel_rename()
                return True
            return False
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.open_selected()
            return True
        if self.login or self.opening or self.typing():
            return False
        actions = {Gdk.KEY_r: self.record, Gdk.KEY_n: self.new, Gdk.KEY_a: lambda: self.start_picking(),
                   Gdk.KEY_u: self.update, Gdk.KEY_F2: self.rename, Gdk.KEY_Delete: self.delete}
        if keyval in actions:
            actions[keyval]()
            return True
        if keyval == Gdk.KEY_Escape and self.picking:
            self.stop_picking()
            return True
        return False



def make(login=False):
    return Setups(login)


def main():
    login = "--login" in sys.argv
    if login and not sessionlib.last_session()[1]:
        return
    run(make(login), "panels.setups", (900, 560))


if __name__ == "__main__":
    main()
