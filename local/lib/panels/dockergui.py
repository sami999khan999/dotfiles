#!/usr/bin/env python3
# dockergui.py — the Docker panel as a GTK window (Tokyo Night, plain). Workspace 9's app
# (config/hypr/workspaces.conf); tiled, so running it again just brings it up.
# The Dokploy window (class sami.dokploy) opens with it on workspace 9, in the same process (gtkkit's
# WindowsApp; `dockergui.py --dokploy` brings it up, or back): the same window for Dokploy's own containers
# and the apps it deployed, its on / off switch in the header and what it's doing (dokployctl). The Docker
# window leaves those containers out.
#
#   tabs   Containers · Images · Volumes · Networks (1-4)
#   header Docker itself on / off, or unlocked when it's locked (dockerlock: your password, for an hour)
#   left   a search box and a filter (all / running / stopped, in use / unused), then the tab's list:
#          containers grouped by compose project, each project a row of its own (its − / + button,
#          Enter or double-click collapses it), like Docker Desktop; a dot per row says its state
#   right  the selected item: details, what you can do with it, then a pane below — a container's
#          Logs / Env / Mounts / Inspect, an image's layers, a volume's or network's users — with a
#          filter of its own (and Errors, on the logs)
# The divider between the two sides can be dragged, and the one between the details and the pane below.
#
# The data and the docker commands are dockerpanel.py's (its DockerPanel is the model here:
# it polls docker in background threads); this only draws them. Full-screen things (logs in
# less, exec, compose logs, lazydocker) open in a terminal popup over the blurred backdrop (termgui.py).
import json, os, re, shlex, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dockerlogs
import dockerpanel as dp
import folds
from gtkkit import (Gdk, GLib, Gtk, Pango, View, box, button, clear, hypr_socket, icon, label, recolor, run_windows, scrolled, styled,
                    themelib, wrap_box)
import popups   # (after gtkkit, which puts the theme's folder on the path popups needs)
from uiframe import card, mark, split, spread

MODERN = True   # one layout in every style

# a style's buttons: an icon for what a container is told, by the word they start with
ACT_ICONS = {"Start": "\uf04b", "Stop": "\uf04d", "Restart": "\uf021", "Pause": "\U000f03e4", "Resume": "\uf04b", "Pull": "\uf019",
             "Rebuild": "\U000f08ea", "Logs": "\uf15c", "Shell": "\uf120", "Run": "\uf04b", "Open": "\uf08e", "Folder": "\uf07b",
             "VS": "\U000f0a1e", "Copy": "\uf0c5", "Delete": "\uf1f8"}
TAB_NAMES = {"containers": "Containers", "images": "Images", "volumes": "Volumes", "networks": "Networks",
             "dokploy": "Apps"}   # the Dokploy window's one tab
# the list's filter, per tab: (key, label); the first is everything
FILTERS = {"containers": (("all", "All"), ("running", "Running"), ("stopped", "Stopped")),
           "images": (("all", "All"), ("used", "In use"), ("unused", "Unused")),
           "volumes": (("all", "All"), ("used", "In use"), ("unused", "Unused")),
           "networks": (("all", "All"), ("used", "In use"), ("unused", "Unused"))}
FILTERS["dokploy"] = FILTERS["containers"]
# the list's columns, per tab (the name first): (title, width), as cols() draws the rows
COLUMNS = {"containers": (("CPU", -6), ("MEM", -6), ("PORT", -10)),
           "images": (("SIZE", -10), ("CREATED", -14)),
           "volumes": (("USED BY", 18), ("SIZE", -10)),
           "networks": (("DRIVER", 8), ("SUBNET", 16), ("#", -3))}
COLUMNS["dokploy"] = COLUMNS["containers"]
PANES = (("logs", "Logs"), ("env", "Env"), ("mounts", "Mounts"), ("inspect", "Inspect"))
FILES = os.path.expanduser("~/.local/lib/panels/filesgui.py")
TERM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "termgui.py")
DOT = "●"
# what system/root-setup.sh installs for Docker: the network kept out, Dokploy off at boot
GUARDS = ("/usr/local/lib/dotfiles/docker-firewall", "/etc/systemd/system/docker.service.d/dotfiles.conf")

CSS = """
/* each project (or group) starts with space and a thin line, so the groups read as blocks */
.group-row, .project-row { margin-top: 10px; padding-top: 10px; border-top: 1px solid alpha(#3b4261, .7); }
.group-row.first, .project-row.first { margin-top: 0; border-top: none; }
.fold { min-width: 18px; min-height: 0; padding: 0 2px; border: none; color: #565f89; }
.fold:hover { color: #c0caf5; background: transparent; }
.red { color: #f7768e; }
.kv-key { color: #565f89; }
textview, textview text { background: transparent; color: #c0caf5; }
.list-tools { padding: 10px 12px 8px 12px; }
.col-head { padding: 2px 12px 6px 12px; border-bottom: 1px solid alpha(#3b4261, .7); }
/* the rows' size: the columns are counted in characters, a smaller font made them narrower */
.col-head label { color: #565f89; font-weight: 700; }
.chip { padding: 3px 10px; color: #565f89; background: transparent; }
.chip:hover { color: #a9b1d6; background: alpha(#c0caf5, .06); }
.chip.on { color: #c0caf5; background: #292e42; }
/* the lower pane's bar: tabs (their underline on its line) or a title, the filter centred in 40px */
.pane-bar { padding: 0 20px; min-height: 40px; border-bottom: 1px solid alpha(#3b4261, .7); }
.pane-bar .tab { padding: 10px 10px 9px 10px; }
.pane-bar .section { padding: 10px 0; }
.pane-bar entry { min-height: 20px; padding: 2px 8px; margin: 6px 0; }
paned > separator { background: alpha(#3b4261, .7); min-width: 1px; min-height: 1px; }
.off-icon { font-size: 44px; color: #565f89; }
.off-card .heading { font-size: 18px; }
"""


def fit(text, n):
    text = str(text)
    return text if len(text) <= n else text[:n - 1] + "…"


def size_bytes(s):
    """'1.2GB' / '768.4MiB' → bytes (docker's sizes, to add up); 0 when it's not a size."""
    m = re.match(r"([\d.]+)\s*([kKMGT]?)i?B", (s or "").strip())
    if not m:
        return 0
    return float(m.group(1)) * 1024 ** "BKMGT".index(m.group(2).upper() or "B")


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def dot_class(c):
    """A container's dot: green up, amber on its way (starting, restarting, paused), red failed, dim stopped."""
    _, _, words = dp.status(c)
    if words == "unhealthy" or words.startswith("exited ("):
        return "red"
    if words in ("starting", "restarting", "paused"):
        return "amber"
    return "green" if c["State"] == "running" else "dim"


def in_lines(segments):
    """[(text, tag)] split into lines, each a list of segments (the newline kept on its last one)."""
    lines, cur = [], []
    for text, tag in segments:
        parts = text.split("\n")
        for i, part in enumerate(parts):
            last = i == len(parts) - 1
            if part or not last:
                cur.append((part + ("" if last else "\n"), tag))
            if not last:
                lines.append(cur)
                cur = []
    if cur:
        lines.append(cur)
    return lines


class Docker(View):
    title, subtitle = "Docker", "containers, images, volumes, networks"
    icon = ""   # nf-linux-docker, as the terminal panel
    framed = False   # Modern: the list is on the frame, the details on their card (uiframe.split)
    interval = 1.0
    css = CSS
    tab_list = dp.TABS
    hints = [("1-4", "tabs"), ("/", "search"), ("f", "filter"), ("s", "start/stop"), ("r", "restart"), ("p", "pause"),
             ("l", "logs"), ("e", "shell"), ("x", "run…"), ("w", "pane"), ("y", "copy ID"), ("d", "delete"),
             ("Enter", "collapse"), ("L", "lazydocker")]
    list_hints = hints
    off_hints = [("Enter", "start")]   # the card's (see build)

    def __init__(self):
        super().__init__()
        self.model = dp.DockerPanel(self.tab_list[0])   # polls docker in its own threads
        self.model.say = self.model_say          # its messages go to our status line
        self.model.external = self.terminal      # its "full screen" programs open in a terminal
        self.ticking = False
        self.boot = None                         # Docker at boot, for the card while it's off
        self.shown_rows = None                   # [(kind, id)] the list was last built from
        self.detail_for = None                   # what the right side shows: (tab, id)
        self.actions_sig = None
        self.text_key = None
        self.folded = set()                      # compose projects shown as just their row
        self.stacks_up = None                    # the ones that ran since the window opened (fold_stopped)
        self.armed = None                        # (ID, time): Remove was pressed once
        self.query = ""                          # the list's search
        self.only = {t: "all" for t in dp.ALL_TABS}  # the list's filter, per tab
        self.powering = ""                       # "starting…" / "stopping…" while Docker switches
        self.pane = "logs"                       # a container's lower pane
        self.pane_query, self.errors_only = "", False
        self.inspected = {}                      # (ID, State) → docker inspect, for Env / Mounts / Inspect
        self.inspecting = set()

    # ---- plumbing --------------------------------------------------------------------------------
    def model_say(self, msg, color=dp.ACCENT):
        """dockerpanel's say() (act() reports with it), from any thread."""
        GLib.idle_add(lambda: self.say(msg, "bad" if color == dp.RED else "ok") and False)

    def terminal(self, argv, title="docker"):
        """A program in a terminal popup over the blurred backdrop, like every panel popup."""
        self.launch(sys.executable, TERM, title, "--", *argv)

    def launch(self, *argv):
        subprocess.Popen(["uwsm", "app", "--", *argv], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def bring_up(self, cls, *args):
        """The other window of workspace 9 (Docker / Dokploy) in front, its workspace shown; closed: open it."""
        try:
            win = next((c for c in json.loads(hypr_socket("j/clients") or "[]") if c["class"] == cls), None)
        except ValueError:
            win = None
        if win:
            hypr_socket(f'dispatch hl.dsp.focus({{ window = "address:{win["address"]}" }})')
        else:
            self.launch(sys.executable, os.path.abspath(__file__), *args)

    def header_extra(self):
        self.prune_btn = button("", self.prune, "flat", "danger")
        self.prune_btn.set_visible(False)
        self.power_btn = button("", self.power, "flat")
        return [self.prune_btn, self.power_btn,
                button("Dokploy", lambda: self.bring_up("sami.dokploy", "--dokploy"), "flat",
                       tooltip="Its window, next to this one on workspace 9")]

    # ---- layout ----------------------------------------------------------------------------------
    def build_main(self):
        self.tabs = {}
        bar = box(False, 0, classes=("tabs",))
        for i, t in enumerate(self.tab_list, 1):
            b = button("", lambda t=t: self.switch(t), "tab", tooltip=f"{i}")
            b.set_focusable(False)   # its key is its number; the keyboard stays in the list
            self.tabs[t] = b
            bar.append(b)

        self.search = Gtk.SearchEntry(placeholder_text=styled("Search") or "search  (/)", hexpand=True)
        self.search.connect("search-changed", lambda e: self.set_query(e.get_text()))
        self.search.connect("stop-search", lambda *_: self.leave_search())
        self.search.connect("activate", lambda *_: self.list.grab_focus())
        keys = Gtk.EventControllerKey()   # ↓ from the search goes into the list
        keys.connect("key-pressed", lambda _c, k, _code, _s: k == Gdk.KEY_Down and self.list.grab_focus())
        self.search.add_controller(keys)
        self.chips = box(False, 2, classes=("chips",))
        tools = box(False, 10, self.search, self.chips, classes=("list-tools",))
        self.col_head = box(False, 0, classes=("col-head",))

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.set_activate_on_single_click(False)
        self.list.connect("row-selected", self.on_select)
        self.list.connect("row-activated", lambda _l, row: self.fold(row.eid))
        if MODERN:   # the numbers say what they are (3.5%, 18M): no Terminal-style column titles over them
            self.col_head.set_visible(False)
            tools.set_margin_bottom(6)
        left = box(True, 0, tools, self.col_head, scrolled(self.list))
        left.set_size_request(400, -1)

        self.heading = label("", "heading", ellipsize=True)
        self.state = label("", "dim", ellipsize=True)
        self.kv = Gtk.Grid(column_spacing=16, row_spacing=4)
        self.kv.set_margin_top(16 if MODERN else 12)
        self.actions = box(True, 6)   # set_actions: the main buttons, then a row of quieter ones
        self.actions.set_margin_top(16)
        if MODERN:   # the state as a pill beside the name, not a line under it
            self.heading.set_hexpand(False)
            self.state.set_valign(Gtk.Align.CENTER)
            self.state.set_halign(Gtk.Align.START)
            self.state.set_hexpand(False)
            self.state.add_css_class("state-pill")
            self.heading.add_css_class("display")
            # the numbers as Overview's tiles (set_tiles), up to four, between the name and the facts
            self.tile_cells = []
            for _ in range(4):
                name, value, note = label("", "setting-sub"), label("", "stat"), label("", "setting-sub", ellipsize=True)
                self.tile_cells.append((card(name, value, note, spacing=2), name, value, note))
            self.tiles = spread(*(t[0] for t in self.tile_cells), spacing=12)
            self.tiles.set_margin_top(16)
            self.tiles.set_visible(False)
            self.where = label("", "setting-sub", ellipsize=True, xalign=0.0)   # a stack's folder, under its name
            self.where.set_margin_top(4)
            self.where.set_visible(False)
            top = box(True, 0, box(False, 10, self.heading, self.state), self.where, self.tiles, self.kv, self.actions)
        else:
            top = box(True, 0, self.heading, self.state, self.kv, self.actions)
        for edge in ("start", "end", "top"):
            getattr(top, f"set_margin_{edge}")(20)
        top.set_margin_bottom(14)

        # the lower pane's bar: its title (or a container's Logs / Env / Mounts / Inspect), its filter
        self.lower_title = label("", "section", "flush")
        self.pane_tabs = {}
        pane_tabs = box(False, 0)
        for key, text in PANES:
            b = button(text, lambda key=key: self.set_pane(key), "tab")
            b.set_focusable(False)
            self.pane_tabs[key] = b
            pane_tabs.append(b)
        self.pane_tabs_box = pane_tabs
        self.pane_filter = Gtk.SearchEntry(placeholder_text=styled("Filter") or "filter  (Ctrl+F)")
        self.pane_filter.set_size_request(220, -1)
        self.pane_filter.connect("search-changed", lambda e: self.set_pane_query(e.get_text()))
        self.pane_filter.connect("stop-search", lambda e: (e.set_text(""), self.list.grab_focus()))
        self.errors_btn = Gtk.ToggleButton(label="Errors", tooltip_text="Only errors and warnings")
        self.errors_btn.add_css_class("flat")
        self.errors_btn.set_focusable(False)
        self.errors_btn.set_valign(Gtk.Align.CENTER)
        self.errors_btn.connect("toggled", lambda b: self.set_errors(b.get_active()))
        spacer = Gtk.Box(hexpand=True)
        pane_bar = box(False, 8, self.lower_title, pane_tabs, spacer, self.errors_btn, self.pane_filter,
                       classes=("pane-bar",))
        pane_bar.set_valign(Gtk.Align.CENTER)

        self.text = Gtk.TextView(editable=False, cursor_visible=False, monospace=True,
                                 wrap_mode=Gtk.WrapMode.WORD_CHAR, left_margin=20, right_margin=20,
                                 top_margin=6, bottom_margin=10)
        buf = self.text.get_buffer()
        for name, props in {"dim": {"foreground": recolor("#737aa2")}, "red": {"foreground": recolor("#f7768e")},
                            "accent": {"foreground": recolor("#6b8fe0")}, "sub": {"foreground": recolor("#a9b1d6")},
                            "green": {"foreground": recolor("#9ece6a")}, "amber": {"foreground": recolor("#e0af68")},
                            "bold": {"weight": Pango.Weight.BOLD}}.items():
            buf.create_tag(name, **props)
        self.text_scroll = scrolled(self.text)
        lower = self.text_scroll
        if MODERN:   # a stack's containers as a table (a click opens one), not lines of monospace text
            self.table = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["ctable"])
            self.table.connect("row-activated", lambda _l, row: self.open_container(row.cid))
            self.table_sig = None
            self.lower = Gtk.Stack(vexpand=True)
            self.lower.add_named(self.text_scroll, "text")
            table_scroll = scrolled(self.table)
            table_scroll.set_propagate_natural_height(True)   # as tall as its rows: a short stack's card ends under them
            table_scroll.set_max_content_height(2000)
            self.lower.add_named(table_scroll, "table")
            lower = self.lower

        # the details above, the pane below, the divider between them draggable: until it's dragged the
        # details take what they need (fit_split); scrolled, so dragged up they still show, scrolling
        self.top = top
        right = self.split = Gtk.Paned(orientation=Gtk.Orientation.VERTICAL, wide_handle=False,
                                       start_child=scrolled(top, vexpand=False),
                                       end_child=box(True, 0, pane_bar, lower), resize_start_child=False,
                                       shrink_start_child=True, shrink_end_child=False)
        right.set_hexpand(True)
        self.split_dragged = False
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # a press on the divider
        drag.connect("drag-begin", lambda _g, _x, y: abs(y - right.get_position()) < 8
                     and setattr(self, "split_dragged", True))
        right.add_controller(drag)
        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL, start_child=left, end_child=right,
                          resize_start_child=False, shrink_start_child=False, shrink_end_child=False,
                          wide_handle=False)
        paned.set_position(560)
        self.update()
        GLib.idle_add(lambda: self.list.grab_focus() and False)
        if MODERN:   # the tabs are the list's: over it, not over the details
            lower_card = right.get_end_child()   # the containers, logs…: on a card, as Projects' tabs
            lower_card.add_css_class("card")
            lower_card.add_css_class("dock-lower")
            for edge, px in (("start", 20), ("end", 20), ("bottom", 20), ("top", 4)):
                getattr(lower_card, f"set_margin_{edge}")(px)
            # in a holder, so the card can end under a short table (fit_lower) and not fill the window with black
            right.set_end_child(None)
            self.lower_card = lower_card
            right.set_end_child(box(True, 0, lower_card))
            self.fit_lower(getattr(self, "lower_short", False))
            left.prepend(bar)
            left.add_css_class("split-side")
            for w in ("win-card", "split-stage"):
                right.add_css_class(w)
            paned.set_position(500)
            return paned
        return box(True, 0, bar, paned)

    def build(self):
        """The tabs, list and details while there's something to show; while Docker (or Dokploy, in its
        window) is off, only a card in the middle: what's off, a few details, the button that starts it."""
        main = self.build_main()
        self.off_icon = label(self.icon, "off-icon", xalign=0.5)
        self.off_heading = label("", "heading", xalign=0.5)
        self.off_state = label("", "dim", xalign=0.5)
        self.off_kv = Gtk.Grid(column_spacing=16, row_spacing=4, halign=Gtk.Align.CENTER)
        self.off_kv.set_margin_top(18)
        self.off_btn = button("", self.power, "primary")
        self.off_btn.set_halign(Gtk.Align.CENTER)
        self.off_btn.set_margin_top(22)
        if MODERN:   # what it is and the one thing to do; the facts under it, a line each
            self.off_icon = box(False, 0, icon(self.icon, size=28), classes=("off-pic",))
            self.off_icon.set_halign(Gtk.Align.CENTER)
            self.off_heading.set_margin_top(12)
            self.off_heading.add_css_class("display")
            self.off_kv.set_row_spacing(0)
            self.off_kv.set_column_spacing(0)
            self.off_kv.set_margin_top(26)
            self.off_kv.set_size_request(460, -1)
            self.off_btn.set_margin_top(16)
        parts = (self.off_btn, self.off_kv) if MODERN else (self.off_kv, self.off_btn)
        card = box(True, 4, self.off_icon, self.off_heading, self.off_state, *parts, classes=("off-card",))
        card.set_halign(Gtk.Align.CENTER)
        card.set_valign(Gtk.Align.CENTER)
        card.set_vexpand(True)
        self.off_keys = None
        self.stack = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE, vexpand=True)
        self.stack.add_named(main, "main")
        self.stack.add_named(box(True, 0, card, classes=("win-card", "off-page")) if MODERN else card, "off")
        self.update()
        return self.stack

    def card(self):
        """(heading, line, [(key, value)], button, working) while the card shows, else None."""
        if not self.model.docker_off:
            self.boot = None
            return None
        if self.boot is None:   # once each time it goes off: is-enabled isn't asked every second
            r = subprocess.run(["systemctl", "is-enabled", "docker.service", "docker.socket"],
                               capture_output=True, text=True)
            service, sock = (r.stdout.split() + ["", ""])[:2]
            self.boot = ("starts at boot" if service == "enabled" else
                         "starts with the first docker command (its socket)" if sock == "enabled" else
                         "off: starts only from here")
        what, verb = self.model.off_words()
        return (what, "Your password opens it for an hour. Its containers keep running" if self.model.locked else
                "Its containers, images and volumes show once it's on: your password, for an hour",
                [("Service", "docker.service"), ("Data", "/var/lib/docker"), ("At boot", self.boot),
                 ("Dokploy", "stays off: start it from its window")],
                self.powering or verb, bool(self.powering))

    def paint_off(self):
        card = self.card()
        if MODERN:   # the card has the button: not a second one in the title bar
            self.power_btn.set_visible(not card)
        self.stack.set_visible_child_name("off" if card else "main")
        hints = self.off_hints if card else self.list_hints
        if hints is not self.hints:   # the list's keys only while there's a list
            self.hints = hints
            if self.host and not self.host.status_timer:   # not over a message: that shows them after
                self.host.show_hints()
        if not card:
            return
        heading, state, pairs, text, working = card
        self.off_heading.set_text(heading)
        self.off_state.set_text(state)
        keys = [k for k, _ in pairs]
        if keys != self.off_keys:   # the rows made again only when they change, as in kv_rows
            self.off_keys = keys
            clear(self.off_kv)
            self.off_vals = []
            for i, k in enumerate(keys):
                self.off_kv.attach(label(k, "kv-key"), 0, i, 1, 1)
                self.off_vals.append(label("", ellipsize=True))
                self.off_kv.attach(self.off_vals[-1], 1, i, 1, 1)
                if MODERN:
                    self.off_vals[-1].set_xalign(1.0)
                    for w in (self.off_vals[-1], self.off_kv.get_child_at(0, i)):
                        w.add_css_class("off-fact")
        for lab, (_, v) in zip(self.off_vals, pairs):
            lab.set_text(v)
        self.off_btn.set_label(text)
        self.off_btn.set_sensitive(not working)

    def leave_text(self):
        self.list.grab_focus()

    # ---- refresh ---------------------------------------------------------------------------------
    def refresh(self):
        """docker ps runs in a thread (it can take a while when docker is busy); the stats,
        resources and logs threads are dockerpanel's own."""
        if self.ticking:
            return
        if not self.model.due():   # docker ps only after a docker event, or every 10 s: else just
            self.update()          # draw what the stats / logs threads brought (no thread a second)
            return
        self.ticking = True

        def work():
            self.model.tick()
            GLib.idle_add(self.after_tick)
        threading.Thread(target=work, daemon=True).start()

    def shown_changed(self, shown):
        """Workspace 9 hidden: the model's watchers wait (stats, system df, logs); shown: all at once."""
        m = self.model
        if shown:
            m.changed = True
            m.awake.set()
            m.refresh.set()
            self.refresh()
        else:
            m.awake.clear()

    def after_tick(self):
        self.ticking = False
        self.update()
        return False

    def update(self):
        m = self.model
        for t, b in self.tabs.items():
            b.set_label(f"{TAB_NAMES[t]} {len(m.entries(t))}")
            (b.add_css_class if t == m.tab else b.remove_css_class)("on")
        self.paint_prune()
        self.paint_power()
        self.paint_summary()
        self.paint_tools()
        self.paint_list()
        self.paint_detail()
        if hasattr(self, "stack"):   # not during build_main()
            self.paint_off()

    def paint_summary(self):
        """The header's line: what's running, and what the images and volumes take on disk."""
        m = self.model
        if m.error:
            self.set_subtitle(m.off_words()[0] if m.docker_off else "docker isn't answering")
            return
        shown = m.entries("containers")
        up = sum(c["State"] == "running" for c in shown)
        bits = [f"{up} running · {len(shown) - up} stopped"]
        if m.images:
            bits.append(f"images {human(sum(size_bytes(i['size']) for i in m.images))}")
        if m.volumes and any(v["size"] for v in m.volumes):
            bits.append(f"volumes {human(sum(size_bytes(v['size']) for v in m.volumes))}")
        self.set_subtitle((" · " if MODERN else "   ·   ").join(bits))

    def paint_prune(self):
        """The header's red button: Delete stopped (containers) or Delete dangling (images), twice."""
        m = self.model
        what = self.prunable()
        key = f"prune-{m.tab}"
        sure = self.armed and self.armed[0] == key and time.time() - self.armed[1] < 3
        noun = "stopped" if m.tab == "containers" else "dangling"
        self.prune_btn.set_label(f"Click again: delete {len(what)}" if sure else f"Delete {noun} ({len(what)})")
        self.prune_btn.set_tooltip_text(
            "Delete every stopped container, twice to confirm (D); their volumes and images stay"
            if m.tab == "containers" else "Delete every untagged image no container uses, twice to confirm (D)")
        self.prune_btn.set_visible(bool(what))
        if MODERN and self.prune_btn.has_css_class("flat"):   # red only once pressed: a standing red button in the title shouted
            (self.prune_btn.add_css_class if sure else self.prune_btn.remove_css_class)("danger")

    def paint_power(self):
        """The header's Docker switch: Turn off (twice: every container stops) or Start Docker."""
        m = self.model
        sure = self.armed and self.armed[0] == "power" and time.time() - self.armed[1] < 3
        text = self.powering or (m.off_words()[1] if m.docker_off else
                                 "Click again: stop Docker" if sure else "Turn off Docker")
        self.power_btn.set_label(text)
        self.power_btn.set_sensitive(not self.powering)
        self.power_btn.set_tooltip_text("Your password, for an hour" if m.locked else
                                        "Start Docker (and the containers set to restart): your password, for an hour" if m.docker_off else
                                        "Stop Docker and every container, twice to confirm; Dokploy goes off too")
        for cls, on in (("danger", sure), ("primary", m.docker_off)):
            (self.power_btn.add_css_class if on else self.power_btn.remove_css_class)(cls)

    def power(self):
        """Docker unlocked and on (dockerlock), or off: systemctl on docker.service and its socket (else a docker
        command would start it again). Stopping runs `dokployctl down` first (docker.service's ExecStop)."""
        m = self.model
        on = m.docker_off
        if self.powering:
            return
        if not on and not (self.armed and self.armed[0] == "power" and time.time() - self.armed[1] < 3):
            return self.arm("power", "press again to stop Docker and every container")
        self.armed = None
        self.powering = ("Unlocking…" if m.locked else "Starting…") if on else "Stopping…"
        # one unit per call: polkit's rule sees which unit only then (systemd refuses a call with two). The
        # socket goes first when stopping, or a docker command meanwhile starts the service right back
        units = ["docker.socket", "docker.service"]

        def work():
            for command in [["dockerlock", "unlock"]] if on else [["systemctl", "stop", unit] for unit in units]:
                r = subprocess.run(command, capture_output=True, text=True)
                if r.returncode:
                    break

            def done():
                self.powering = ""
                if r.returncode:
                    self.say((r.stderr.strip().splitlines() or ["it didn't work"])[-1], "bad")
                else:
                    self.say("Docker is open for an hour" if on else "Docker stopped")
                m.changed = True
                m.refresh.set()
                self.refresh()
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()
        self.update()

    def paint_tools(self):
        """The filter chips and the column titles, for this tab (made again only when it changes)."""
        m = self.model
        sig = (m.tab, self.only[m.tab])
        if getattr(self, "tools_sig", None) == sig:
            return
        self.tools_sig = sig
        clear(self.chips)
        for key, text in FILTERS[m.tab]:
            b = button(text, lambda key=key: self.set_only(key), "chip", tooltip="f cycles")
            b.set_focusable(False)
            if key == self.only[m.tab]:
                b.add_css_class("on")
            self.chips.append(b)
        clear(self.col_head)
        self.col_head.append(self.cols(styled("Name") or "NAME", *[(t if not MODERN or t == "CPU" else t.capitalize(), w, ())
                                                                       for t, w in COLUMNS[m.tab]], dot=" "))

    # ---- the list --------------------------------------------------------------------------------
    def passes(self, e, words=None):
        """The tab's filter, then the search: every word somewhere in the entry's name, image, project,
        ports (containers), ref (images), subnet and members (networks)."""
        m, only = self.model, self.only[self.model.tab]
        if m.tab in dp.CONTAINER_TABS:
            on = e["State"] == "running"
            hay = (e["short"], e["Names"], e["Image"], e["project"], e["Ports"], e["Status"])
        elif m.tab == "images":
            on, hay = bool(e["used"]), (e["ref"], e["ID"])
        elif m.tab == "volumes":
            on, hay = bool(e["used"]), (e["short"], e["ID"], e["project"])
        else:
            on, hay = bool(e["members"]), (e["name"], e["subnet"], e["project"], *(n for n, _ in e["members"]))
        if only != "all" and on != (only in ("running", "used")):
            return False
        words = self.query.casefold().split() if words is None else words
        text = " ".join(hay).casefold()
        return all(w in text for w in words)

    def layout(self):
        """[(kind, id, payload)] in on-screen order: kind is header, project or entry. Searching or
        filtering shows a collapsed project's matches too."""
        m, out = self.model, []
        words = self.query.casefold().split()
        narrowed = bool(words) or self.only[m.tab] != "all"
        for title, note, group in m.groups():
            project = m.tab in dp.CONTAINER_TABS and group[0]["project"]
            named = project and words and all(w in project.casefold() for w in words)
            shown = [e for e in group if self.passes(e, [] if named else words)]
            if not shown:
                continue
            if project:
                out.append(("project", dp.PROJECT + project, project))
                if project in self.folded and not narrowed:
                    continue
            else:
                if m.tab == "volumes":
                    used, size = sum(bool(e["used"]) for e in group), sum(size_bytes(e["size"]) for e in group)
                    note = " · ".join(x for x in ("all in use" if used == len(group) else f"{used} of {len(group)} in use" if used
                                                  else "not in use", human(size) if size else "") if x)
                out.append(("header", None, (title, note)))
            out += [("entry", e["ID"], e) for e in shown]
        return out

    def fold_stopped(self):
        """A stopped stack starts folded: what runs is what you look for. One that starts unfolds."""
        m = self.model
        if m.tab not in dp.CONTAINER_TABS or not m.items:
            return
        if self.stacks_up is None:
            self.folded |= {c["project"] for c in m.items if c["project"]} - m.was_up
            self.stacks_up = set()
        self.folded -= m.was_up - self.stacks_up
        self.stacks_up |= m.was_up

    def paint_list(self):
        was = set(self.folded)
        self.fold_stopped()
        opened = [dp.PROJECT + p for p in was - self.folded]
        if len(opened) == 1 and self.shown_rows:   # a stack that started slides open, as with a click
            at = next((i for i, (_, eid) in enumerate(self.shown_rows) if eid == opened[0]), None)
            shape = [(k, i) for k, i, _ in self.layout()]
            if at is not None and shape[:at + 1] == self.shown_rows[:at + 1]:   # (one that moved up the list too has no place to slide from)
                return folds.fold(self.list.get_row_at_index(at), self.fill_list, opened[0])
        self.fill_list()

    def fill_list(self):
        m, rows = self.model, self.layout()
        shape = [(k, i) for k, i, _ in rows]
        if shape != self.shown_rows:          # new / removed / folded rows: build the list again
            self.shown_rows = shape
            self.building = True
            clear(self.list)
            for kind, eid, _ in rows:
                row = Gtk.ListBoxRow(selectable=kind != "header", activatable=kind == "project")
                row.eid = eid
                if kind in ("header", "project"):
                    row.add_css_class("group-row" if kind == "header" else "project-row")
                    if not self.list.get_first_child():
                        row.add_css_class("first")
                self.list.append(row)
            self.building = False
        if not rows:
            clear(self.list)
            self.shown_rows = None
            text = m.off_words()[0] if m.docker_off else m.error or (
                f"nothing matches “{self.query}”" if self.query else
                "Reading…" if m.tab not in dp.CONTAINER_TABS and not m.read else
                "nothing here" if self.only[m.tab] == "all" else "none like that")
            self.list.append(Gtk.ListBoxRow(child=label(text, "red" if m.error and not m.docker_off else "dim"),
                                            selectable=False))
            return
        ids = [i for _, i, _ in rows if i]
        if m.sel[m.tab] not in ids:   # the selection was filtered out: the first that shows
            m.sel[m.tab] = ids[0]
        sel_row = None
        row = self.list.get_first_child()
        for kind, eid, payload in rows:
            sig = self.row_sig(kind, eid, payload)
            if getattr(row, "sig", None) != sig:   # a row's widgets are made again only when it changed
                row.sig = sig
                row.set_child(self.row_content(kind, eid, payload))
            if eid and eid == m.sel[m.tab]:
                sel_row = row
            row = row.get_next_sibling()
        if sel_row is not None and self.list.get_selected_row() is not sel_row:
            self.building = True
            self.list.select_row(sel_row)
            self.building = False

    def cols(self, name, *tail, dim=False, name_cls=(), dot=None):
        """A list line: a dot (glyph, colour class), the name, then fixed-width columns (the font is
        monospace). dot=" " keeps its room (the column titles)."""
        n = label(name, *name_cls, ellipsize=True)
        if dim:
            n.add_css_class("dim")
        line = box(False, 14, n)
        if dot is not None:
            glyph, cls = (dot, ()) if isinstance(dot, str) else dot
            d = label(glyph, *cls)
            d.set_width_chars(1)
            line.prepend(d)
            line.set_spacing(10)
        for text, width, cls in tail:
            short = abs(width) <= 12   # a number's column keeps its width, so the rows line up; a longer text gives way
            lab = label(text, *cls, xalign=1.0 if width < 0 else 0.0, ellipsize=not short)
            lab.set_hexpand(False)
            lab.set_width_chars(abs(width))
            lab.set_max_width_chars(abs(width))
            line.append(lab)
        return line

    def row_sig(self, kind, eid, p):
        """What a row shows, to compare: its payload and the model's live parts it draws (busy, the
        stats as shown, the project's states, folded)."""
        m = self.model
        if kind == "project":
            return (p, m.busy.get(eid), p in self.folded, tuple(c["State"] for c in m.items if c["project"] == p))
        if kind == "entry" and m.tab in dp.CONTAINER_TABS:
            st = m.stats.get(eid)
            shown = (f"{dp.percent(st['CPUPerc']):.1f}", dp.short_size(st["MemUsage"])) if st else None
            return (repr(p), m.busy.get(eid), shown)
        return (repr(p), m.busy.get(eid))

    def row_content(self, kind, eid, p):
        m = self.model
        if kind == "header":
            title, note = p
            line = self.cols(title[:1].upper() + title[1:] if m.tab != "volumes" else title, (note, -26, ("dim",)), name_cls=("bold",))
            if MODERN and m.tab == "volumes":
                line.prepend(mark(title, "dock-mark"))
                line.set_spacing(8)
            return line
        if kind == "project":
            group = [c for c in m.items if c["project"] == p]
            up = sum(c["State"] == "running" for c in group)
            if eid in m.busy:
                note, cls = m.busy[eid], ("accent",)
            else:
                note = f"{up} of {len(group)} running" if up else f"stopped · {len(group)}"
                cls = ("green",) if up == len(group) else ("yellow",) if up else ("dim",)
                if MODERN:
                    note, cls = f"{up} of {len(group)} running" if up else "stopped", ("sub",) if up else ("dim",)
            folded = p in self.folded
            line = self.cols(p, (note, -30, cls), name_cls=("bold",))
            toggle = button("" if MODERN else "+" if folded else "−", lambda: self.fold(eid), "flat", "fold",
                            tooltip="Expand (Enter)" if folded else "Collapse (Enter)")
            if MODERN:
                toggle.set_child(folds.caret(("docker", p), not folded))
            if MODERN:   # a stack's letters in its colour, as a project's in Projects and Overview
                line.prepend(mark(p, "dock-mark", *(() if up else ("faded",))))
            line.prepend(toggle)
            line.set_spacing(8)
            return line
        e = p
        if m.tab in dp.CONTAINER_TABS:
            return self.container_line(e)
        busy = (m.busy[e["ID"]], -30, ("accent",)) if e["ID"] in m.busy else None
        if m.tab == "images":
            name = e["ref"] if not e["dangling"] else f"<none> {e['ID']}"
            dot = (DOT, ("green",) if e["used"] else ("amber",) if e["dangling"] else ("dim",))
            return self.cols(name, *([busy] if busy else [(human(size_bytes(e["size"])), -10, ()),
                                                          (e["created"], -17 if MODERN else -14, ("dim",))]), dim=not e["used"], dot=dot)
        if m.tab == "volumes":
            users = ", ".join(m.short(n, e["project"]) for n in e["used"])   # none: the grey dot says it
            line = self.cols(e["short"], *([busy] if busy else [(users, 18, ("dim",)), (human(size_bytes(e["size"])) if e["size"] else "…", -10, ())]),
                             dim=not e["used"], dot=(DOT, ("green",) if e["used"] else ("dim",)))
            if MODERN:
                line.set_margin_start(28)   # under its project's name, as a stack's containers
            return line
        return self.cols(e["name"], *([busy] if busy else [(e["driver"], 8, ("dim",)), (e["subnet"], 16, ()),
                                                           (str(len(e["members"])), -3, ("dim",))]),
                         dim=not e["members"], dot=(DOT, ("green",) if e["members"] else ("dim",)))

    def container_line(self, c):
        line = self.container_cols(c)
        if MODERN and c.get("project"):   # under its stack's name, past the chevron: the list reads as a tree
            line.set_margin_start(28)
        return line

    def container_cols(self, c):
        m = self.model
        _, _, words = dp.status(c)
        running = c["State"] == "running"
        bad = words == "unhealthy" or words.startswith("exited (")
        dot = (DOT, (dot_class(c),))
        if c["ID"] in m.busy:
            return self.cols(c["short"], (m.busy[c["ID"]], -32, ("accent",)), dim=not running, dot=dot)
        if not running:
            when = re.sub(r"^Exited \(\d+\) ", "", c["Status"])
            if MODERN:   # the dot says stopped; only an error's code is worth words
                code = re.match(r"exited \((\d+)\)", words)
                return self.cols(c["short"], ((f"exit {code[1]} · " if code else "") + when, -32,
                                              ("red",) if bad else ("quiet",)), dim=True, dot=dot)
            return self.cols(c["short"], (f"{words} · {when}", -32, ("red",) if bad else ("dim",)), dim=True, dot=dot)
        s = m.stats.get(c["ID"])
        cpu = f"{dp.percent(s['CPUPerc']):.1f}%" if s else "…"
        mem = dp.short_size(s["MemUsage"]) if s else "…"
        pp = dp.ports(c["Ports"])
        port = (pp[0][0] + ("+" if len(pp) > 1 else "")) if pp else ""
        state = "unhealthy" if bad else words if words != "running" else ""
        if MODERN and state == "healthy":   # the green dot says it, on every running row
            state = ""
        return self.cols(c["short"], (cpu, -6, ()), (mem, -6, ()), (state or port, -10, ("red",) if bad else ("dim",)), dot=dot)

    def on_select(self, _list, row):
        if getattr(self, "building", False) or row is None or not row.eid:
            return
        self.model.sel[self.model.tab] = row.eid
        self.armed = None
        self.paint_detail()

    def switch(self, tab):
        if tab != self.model.tab:
            self.model.tab = tab
            self.shown_rows = None
            self.model.refresh.set()   # Volumes: their sizes now, not in up to 30 s
            self.update()

    def set_query(self, text):
        self.query = text.strip()
        self.update()

    def leave_search(self):
        self.search.set_text("")
        self.list.grab_focus()

    def set_only(self, key):
        self.only[self.model.tab] = key
        self.update()

    def cycle_only(self):
        keys = [k for k, _ in FILTERS[self.model.tab]]
        self.set_only(keys[(keys.index(self.only[self.model.tab]) + 1) % len(keys)])
        self.say(f"showing {dict(FILTERS[self.model.tab])[self.only[self.model.tab]].lower()}")

    def fold(self, eid):
        if eid and dp.is_project({"ID": eid}):
            name = eid[len(dp.PROJECT):]
            self.folded ^= {name}
            folds.fold(next((r for r in self.list if getattr(r, "eid", None) == eid), None), self.update, eid)

    def move(self, step):
        ids = [i for k, i, _ in self.layout() if i]
        if ids:
            cur = self.model.sel[self.model.tab]
            i = ids.index(cur) if cur in ids else 0
            self.model.sel[self.model.tab] = ids[max(0, min(len(ids) - 1, i + step))]
            self.update()

    # ---- the details -----------------------------------------------------------------------------
    def paint_detail(self):
        m = self.model
        e = m.current()
        key = (m.tab, e["ID"] if e else None)
        if key != self.detail_for:
            self.detail_for, self.actions_sig, self.text_key = key, None, None
        container = bool(e) and m.tab in dp.CONTAINER_TABS and not dp.is_project(e)
        self.pane_tabs_box.set_visible(container)
        self.lower_title.set_visible(not container)
        self.errors_btn.set_visible(container and self.pane == "logs")
        for k, b in self.pane_tabs.items():
            (b.add_css_class if k == self.pane else b.remove_css_class)("on")
        if not e:
            self.kv_rows([])
            self.heading.set_text(m.off_words()[0] if m.docker_off else
                                  "Docker isn't answering" if m.error else "Nothing selected")
            self.state.set_text("Your password shows its containers, images and volumes" if m.docker_off else m.error)
            self.set_state_class("dim")
            self.set_actions(("none", m.docker_off, m.locked, self.powering), lambda: [
                self.act_button(self.powering or m.off_words()[1], self.power, "primary", busy=bool(self.powering))]
                if m.docker_off else [])
            self.lower_title.set_text("")
            self.set_text([])
            if MODERN:
                self.where.set_visible(False)
            self.set_tiles([])
            self.lower_shown(False)   # not the last tab's
            self.fit_split()
            return
        if MODERN:
            self.lower.set_visible_child_name("text")
            self.fit_lower(False)
            self.lower_shown(True)
            self.set_tiles([])   # the pages with numbers set them again
            self.where.set_visible(False)
        if dp.is_project(e):
            self.project_detail(e)
        else:
            {"containers": self.container_detail, "images": self.image_detail, "volumes": self.volume_detail,
             "networks": self.network_detail, "dokploy": self.container_detail}[m.tab](e)
        self.fit_split()

    def fit_lower(self, short):
        """Modern: the lower card as tall as a table's rows, or the whole height for logs and text."""
        self.lower_short = short   # the first paint comes before the card is made: build_main applies it then
        if not hasattr(self, "lower_card"):
            return
        self.lower_card.set_vexpand(not short)
        self.lower_card.set_valign(Gtk.Align.START if short else Gtk.Align.FILL)
        self.lower.set_vexpand(not short)
        self.lower.set_vhomogeneous(False)

    def lower_shown(self, shown):
        """Modern: no lower card on a page with nothing to put in it (a volume no container uses)."""
        if hasattr(self, "lower_card"):
            self.lower_card.set_visible(shown)

    def set_tiles(self, items):
        """Modern: [(name, value, note)] as number tiles; none hides them. Only their text changes each second."""
        if not MODERN:
            return
        self.tiles.set_visible(bool(items))
        for i, (tile, name, value, note) in enumerate(self.tile_cells):
            tile.set_visible(i < len(items))
            if i < len(items):
                for w, text in zip((name, value, note), items[i]):
                    if w.get_text() != text:
                        w.set_text(text)

    def fit_split(self):
        """The divider under the details, as tall as they are, until it's dragged: then it stays put."""
        if self.split_dragged:
            return
        width = (self.top.get_width() or 600) + self.top.get_margin_start() + self.top.get_margin_end()   # (measure counts them)
        need = self.top.measure(Gtk.Orientation.VERTICAL, width)[1]
        if need != self.split.get_position():
            self.split.set_position(need)

    def set_state_class(self, cls):
        for c in ("dim", "green", "amber", "red", "accent"):
            (self.state.add_css_class if c == cls else self.state.remove_css_class)(c)

    @staticmethod
    def takes(stats):
        """What some containers take together: ("8.3%", "86.2 MB", "0.6%"), their CPU, memory and its share of the RAM."""
        return (f"{sum(dp.percent(s['CPUPerc']) for s in stats):.1f}%", human(sum(size_bytes(s["MemUsage"].split("/")[0]) for s in stats)),
                f"{sum(dp.percent(s['MemPerc']) for s in stats):.1f}%")

    def kv_rows(self, pairs, tips={}, wrong=()):
        """The key / value grid: built again only when its keys change; every second it's just the
        values' text. tips: key -> the whole story; wrong: the keys whose value needs you."""
        keys = [k for k, _ in pairs]
        if keys != getattr(self, "kv_keys", None):
            self.kv_keys = keys
            clear(self.kv)
            self.kv_vals = []
            for i, k in enumerate(keys):
                c, i = (i % 2 * 2, i // 2) if MODERN else (0, i)   # a style: two pairs a row, the logs get the height
                self.kv.attach(label(k, "kv-key"), c, i, 1, 1)
                self.kv_vals.append(label("", ellipsize=True, wrap=False))
                self.kv_vals[-1].set_selectable(True)   # an ID, an IP, a path: copied from here
                self.kv_vals[-1].set_can_focus(False)
                self.kv_vals[-1].set_hexpand(True)   # the two columns share the width
                self.kv.attach(self.kv_vals[-1], c + 1, i, 1, 1)
        for lab, (_, v) in zip(self.kv_vals, pairs):
            if lab.get_text() != v:
                lab.set_text(v)
        for lab, k in zip(self.kv_vals, keys):
            if k in tips or lab.has_css_class("amber"):
                lab.set_tooltip_text(tips.get(k))
                (lab.add_css_class if k in wrong else lab.remove_css_class)("amber")

    def set_actions(self, sig, make):
        """The buttons, from make(): built only when what you can do changes, so an open Exec popover
        survives refreshes. Built every refresh and thrown away, the Exec popovers piled up (about
        7 MB a minute, 1 GB after a couple of hours) and each one ran a docker exec to find the shell."""
        if sig == self.actions_sig:
            return
        self.actions_sig = sig
        clear(self.actions)
        main = wrap_box(8, 8)   # wraps onto a second line in a narrow window
        links, end = box(False, 2), box(False, 2)
        for b in make():
            b.set_focusable(False)   # Enter belongs to the list
            (end if b.has_css_class("delete") else links if b.has_css_class("flat") else main).append(b)
        if MODERN:   # one row: what to do, then the quieter links and Delete at its end
            if not main.get_first_child():   # only links (a volume): at the left like any page's buttons
                links.set_hexpand(True)
                links.set_margin_start(-10)
                self.actions.append(box(False, 6, links, end))
                return
            main.set_hexpand(True)
            for w in (links, end):   # on the first line, if a narrow window wraps the main ones
                w.set_valign(Gtk.Align.START)
            self.actions.append(box(False, 6, main, links, end))
            return
        self.actions.append(main)
        if links.get_first_child() or end.get_first_child():
            links.set_margin_start(-10)   # the links' text under the buttons' (flat ones pad 10px less)
            self.actions.append(box(False, 0, links, Gtk.Box(hexpand=True), end))

    def set_text(self, segments, key=None, follow=False):
        """The lower pane: [(text, tag or None)], only the lines with the pane's filter in them. Only
        rewritten when its content changed; follow: kept at the end while it was there (logs)."""
        q = self.pane_query.casefold()
        key = (key if key is not None else "".join(t for t, _ in segments), q)
        if key == self.text_key:
            return
        self.text_key = key
        if q:
            lines = [ln for ln in in_lines(segments) if q in "".join(t for t, _ in ln).casefold()]
            segments = [s for ln in lines for s in ln] or [(f"no line has “{self.pane_query}”", "dim")]
        adj = self.text_scroll.get_vadjustment()
        at_end = self.text_scroll.glide.going() >= adj.get_upper() - adj.get_page_size() - 40
        buf = self.text.get_buffer()
        buf.set_text("")
        for text, tag in segments:
            if tag:
                buf.insert_with_tags_by_name(buf.get_end_iter(), text, tag)
            else:
                buf.insert(buf.get_end_iter(), text)
        if follow and at_end:
            GLib.idle_add(lambda: self.text.scroll_to_iter(buf.get_end_iter(), 0, False, 0, 1) and False)

    def container_table(self, group):
        """Modern: a stack's containers as rows (state dot, name, state, CPU, memory, ports) under the pane's
        filter; built again only when what they show changes."""
        m, q = self.model, self.pane_query.casefold()
        rows = []
        for c in group:
            if q and q not in c["short"].casefold():
                continue
            _, _, words = dp.status(c)
            s = m.stats.get(c["ID"]) if c["State"] == "running" else None
            if c["State"] != "running":   # when it stopped, and its code only if it failed
                code = re.match(r"exited \((\d+)\)", words)
                words = (f"exit {code[1]} · " if code else "stopped · ") + re.sub(r"^Exited \(\d+\) ", "", c["Status"])
            rows.append((c["ID"], c["short"], dot_class(c), m.busy.get(c["ID"], words), c["ID"] in m.busy,
                         f"{dp.percent(s['CPUPerc']):.1f}%" if s else "", dp.short_size(s["MemUsage"]) if s else "",
                         "  ".join(h for h, _, _ in dp.ports(c["Ports"]))))
        self.lower.set_visible_child_name("table")
        self.fit_lower(True)
        if rows == self.table_sig:
            return
        self.table_sig = rows
        clear(self.table)

        def cells(*items):   # (widget, width): fixed columns, so every row's line up; the last one takes the rest
            for w, width in items:
                w.set_hexpand(width is None)
                if width:
                    w.set_size_request(width, -1)
            return box(False, 24, *(w for w, _ in items), classes=("crow",))
        # only the columns something fills: a stopped stack had empty CPU / Memory / Ports
        live = any(r[5] for r in rows)
        has_ports = any(r[7] for r in rows)
        cols = [("", 14, None), ("Name", 190, None), ("State", 180 if live or has_ports else None, None)]
        if live:
            cols += [("CPU", 60, 1.0), ("Memory", 70, 1.0)]
        if has_ports:
            cols.append(("Ports", None, None))
        widths = [w for _, w, _ in cols]
        head = cells(*zip([label(t, "chead", **({"xalign": x} if x else {})) for t, _, x in cols], widths))
        head.add_css_class("chead-row")
        self.table.append(Gtk.ListBoxRow(child=head, activatable=False))
        for cid, name, dot, state, busy, cpu, mem, ports in rows:
            cells_ = [label(DOT, dot if dot in ("red", "amber", "green") else "dim"),
                      label(name, "cname", ellipsize=True),
                      label(state, "accent" if busy else "red" if dot == "red" else "quiet", ellipsize=True)]
            if live:
                cells_ += [label(cpu, xalign=1.0), label(mem, xalign=1.0)]
            if has_ports:
                cells_.append(label(ports, "accent", ellipsize=True))
            line = cells(*zip(cells_, widths))
            row = Gtk.ListBoxRow(child=line)
            row.cid = cid
            self.table.append(row)
        if not rows:
            self.table.append(Gtk.ListBoxRow(child=label(f"no container has “{self.pane_query}”", "dim", "cempty"),
                                             activatable=False))

    def open_container(self, cid):
        """A row of a stack's table: that container's own page (its logs, env…)."""
        self.model.sel[self.model.tab] = cid
        self.update()

    def act_button(self, text, fn, *cls, tooltip=None, busy=False):
        if text.startswith("Stop"):   # the filled button is for getting something going
            cls = tuple(c for c in cls if c != "primary")
        glyph = styled(ACT_ICONS.get(text.split()[0]))
        if glyph and "flat" in cls and "delete" not in cls:   # the links at the row's end: their icon, what they do on pointing
            b = button("", fn, *cls, tooltip=tooltip or text, icon=glyph)
        else:
            b = button(text, fn, *cls, tooltip=tooltip, icon=glyph)
        b.set_sensitive(not busy)
        return b

    def container_detail(self, c):
        m = self.model
        _, _, words = dp.status(c)
        running = c["State"] == "running"
        paused = c["State"] == "paused"
        busy = c["ID"] in m.busy
        self.heading.set_text(c["Names"])
        self.state.set_text(m.busy[c["ID"]] if busy else words)
        self.set_state_class("accent" if busy else dot_class(c))
        pairs = [("Image", c["Image"]), ("ID", c["ID"][:12]),
                 ("Up", re.sub(r"^Up |\s*\(.*\)$", "", c["Status"])) if running else ("Status", c["Status"])]
        pp = dp.ports(c["Ports"])
        if pp:
            pairs.append(("Ports", "  ".join(f"{h}→{p}" + ("" if t == "tcp" else f"/{t}") for h, p, t in pp)))
        s = m.stats.get(c["ID"]) if running else None
        if s:
            pairs += [("CPU", f"{dp.percent(s['CPUPerc']):.1f}%"),
                      ("Memory", s["MemUsage"].replace(" / ", " of ")),
                      ("Net I/O", s["NetIO"].replace(" / ", " in · ") + " out")]
        info = self.inspect_of(c)
        if info:
            nets = (info.get("NetworkSettings") or {}).get("Networks") or {}
            ips = "  ".join(f"{n} {v.get('IPAddress')}" for n, v in nets.items() if v.get("IPAddress"))
            if ips:
                pairs.append(("Networks", ips))
            policy = ((info.get("HostConfig") or {}).get("RestartPolicy") or {}).get("Name") or "no"
            pairs.append(("Restart", f"{policy} · restarted {info.get('RestartCount', 0)}×"))
        if c["workdir"]:
            pairs.append(("Project", c["workdir"].replace(dp.HOME, "~")))
        if MODERN and s:   # a running one's numbers as tiles
            used, _, of = s["MemUsage"].partition(" / ")
            got, _, sent = s["NetIO"].partition(" / ")
            self.set_tiles([("CPU", f"{dp.percent(s['CPUPerc']):.1f}%", "of one core" if dp.percent(s['CPUPerc']) <= 100 else "several cores"),
                            ("Memory", human(size_bytes(used)), f"of {human(size_bytes(of))}" if of else ""),
                            ("Network", human(size_bytes(got)), f"in · {human(size_bytes(sent))} out"),
                            ("Up", re.sub(r"^Up |\s*\(.*\)$", "", c["Status"]), "since it started")])
            pairs = [(k, v) for k, v in pairs if k not in ("CPU", "Memory", "Net I/O", "Up")]
        self.kv_rows(pairs)

        # Swarm starts a stopped task again: an app's service is scaled instead, Dokploy's own is its switch
        task = bool(c.get("swarm"))

        def make():
            if task and c["dokploy"] == "core":
                buttons = [self.act_button("Stop Dokploy" if running else "Start Dokploy",
                                           lambda: self.model.dokploy_switch(not running), "primary", busy=busy,
                                           tooltip="Dokploy's own service: Dokploy and its apps, on or off")]
            elif task:
                buttons = [self.act_button("Stop" if running else "Start",
                                           lambda: self.model.dokploy_app(c, "stop" if running else "start"),
                                           "primary", busy=busy, tooltip="Its service scaled to 0, or back (s)"),
                           self.act_button("Restart", lambda: self.model.dokploy_app(c, "restart"), busy=busy,
                                           tooltip="A new container for its service (r)")]
            else:
                buttons = [self.act_button("Stop" if running or paused else "Start", lambda: self.container_action("s", c),
                                           "primary", tooltip="s", busy=busy),
                           self.act_button("Restart", lambda: self.container_action("r", c), tooltip="r", busy=busy)]
            if (running or paused) and not task:
                buttons.append(self.act_button("Resume" if paused else "Pause", lambda: self.container_action("p", c),
                                               tooltip="Freeze its processes, or let them go on (p)", busy=busy))
            buttons.append(self.act_button("Logs", lambda: self.full_logs(c), tooltip="Full screen, following (l)"))
            if running:
                buttons += [self.act_button("Shell", lambda: self.model.run_shell(c), tooltip="Its shell, in a terminal (e)"),
                            self.exec_button(c)]
            if pp:
                buttons.append(self.act_button("Open port", lambda: self.container_action("o", c), tooltip="o"))
            buttons.append(self.act_button("Copy ID", lambda: self.copy(c["ID"], "ID"), "flat", tooltip="Copy its ID (y)"))
            if not task:
                buttons.append(self.remove_button(c, busy))
            return buttons
        self.set_actions((c["ID"], c["State"], busy, bool(pp), self.armed_on(c)), make)
        self.container_pane(c, info)

    def container_pane(self, c, info):
        """A container's lower pane: its logs, or what docker inspect says (Env / Mounts / all of it)."""
        m = self.model
        if self.pane == "logs":
            if m.logs_for != c["ID"]:
                self.set_text([("loading…", "dim")], key=("loading", c["ID"]))
            elif not m.logs:
                self.set_text([("no output yet", "dim")], key=("empty", c["ID"]))
            else:
                self.set_text(self.log_segments(m.logs), key=(c["ID"], id(m.logs), self.errors_only), follow=True)
            return
        if info is None:
            self.set_text([("loading…", "dim")], key=("inspecting", c["ID"]))
            return
        seg = []
        if self.pane == "env":
            for var in (info.get("Config") or {}).get("Env") or []:
                k, _, v = var.partition("=")
                seg += [(k, "accent"), ("=", "dim"), (v + "\n", None)]
        elif self.pane == "mounts":
            for mnt in info.get("Mounts") or []:
                src = mnt.get("Name") or mnt.get("Source", "")
                seg += [(f"{mnt.get('Type', ''):<7}", "dim"), (src.replace(dp.HOME, "~"), None), ("  →  ", "dim"),
                        (mnt.get("Destination", ""), "accent"), ("" if mnt.get("RW", True) else "  read-only", "amber"),
                        ("\n", None)]
        else:
            seg = [(json.dumps(info, indent=2) + "\n", None)]
        self.set_text(seg or [("none", "dim")], key=(self.pane, c["ID"], id(info)))

    def inspect_of(self, c):
        """docker inspect for the container, cached while its state stays (fetched in a thread)."""
        key = (c["ID"], c["State"])
        if key in self.inspected:
            return self.inspected[key]
        if key not in self.inspecting:
            self.inspecting.add(key)

            def work():
                try:
                    info = json.loads(dp.docker("inspect", c["ID"]).stdout or "[{}]")[0]
                except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                    info = {}

                def done():
                    self.inspecting.discard(key)
                    for k in [k for k in self.inspected if k[0] == c["ID"]]:
                        del self.inspected[k]   # its older state's
                    if len(self.inspected) > 30:
                        self.inspected.pop(next(iter(self.inspected)))
                    self.inspected[key] = info
                    self.paint_detail()
                    return False
                GLib.idle_add(done)
            threading.Thread(target=work, daemon=True).start()
        return None

    def set_pane(self, key):
        self.pane = key
        self.text_key = None
        self.paint_detail()

    def cycle_pane(self):
        keys = [k for k, _ in PANES]
        self.set_pane(keys[(keys.index(self.pane) + 1) % len(keys)])

    def set_pane_query(self, text):
        self.pane_query = text.strip()
        self.paint_detail()

    def set_errors(self, on):
        self.errors_only = on
        self.paint_detail()

    def log_segments(self, records):
        out = []
        for r in records[-300:]:
            if self.errors_only and r.level not in ("error", "warn"):
                continue
            out.append((f"{r.time or '':<8}  ", "dim"))
            badge = {"error": "ERR", "warn": "WRN", "info": "INF", "debug": "DBG", "trace": "TRC"}.get(r.level, "   ")
            out.append((f"{badge}  ", "red" if r.level == "error" else "amber" if r.level == "warn" else "dim"))
            out.append((r.msg, "red" if r.level == "error" else None))
            for k, v in r.fields:
                out.append((f"  {k}=", "dim"))
                out.append((v if " " not in v else f'"{v}"', "red" if k in ("err", "error", "exception") else "sub"))
            if r.count > 1:
                out.append((f"  ×{r.count}", "dim"))
            out.append(("\n", None))
        return out or [("no errors or warnings", "dim")]

    def project_detail(self, p):
        if p["project"] == dp.DOKPLOY:
            return self.dokploy_detail(p)
        m = self.model
        group = p["containers"]
        up = [c for c in group if c["State"] == "running"]
        busy = p["ID"] in m.busy
        workdir = group[0]["workdir"]
        self.heading.set_text(p["project"])
        self.state.set_text(m.busy[p["ID"]] if busy else
                            f"{len(up)} of {len(group)} running" if up else "stopped")
        self.set_state_class("accent" if busy else "green" if len(up) == len(group) else "amber" if up else "dim")
        pairs = [("Folder", workdir.replace(dp.HOME, "~") or "—")]
        stats = [m.stats[c["ID"]] for c in up if c["ID"] in m.stats]
        cpu, mem, ram = self.takes(stats)
        if stats:
            pairs.append(("Using", f"{cpu} CPU · {mem} memory, {ram} of RAM"))
        pp = [f"{h} {c['short']}" for c in up for h, _, _ in dp.ports(c["Ports"])]
        if pp:
            pairs.append(("Ports", "  ".join(pp)))
        if MODERN and not up:   # stopped: its containers are what there is to see, the pill says the rest
            failed = [c["short"] for c in group if dp.status(c)[2].startswith("exited (")]
            pairs = [("Failed", ", ".join(failed) + ": see the logs")] if failed else []
        elif MODERN:   # what it takes altogether; the table under it has each container's
            pairs = []
            if stats:
                net = [sum(size_bytes(s["NetIO"].partition(" / ")[i]) for s in stats) for i in (0, 2)]
                self.set_tiles([("CPU", cpu, "of one core" if float(cpu[:-1]) <= 100 else "several cores"),
                                ("Memory", mem, f"{ram} of RAM"), ("Network", human(net[0]), f"in \u00b7 {human(net[1])} out")])
        if MODERN:
            self.where.set_text(workdir.replace(dp.HOME, "~") or "no folder")
            self.where.set_visible(True)
        dokploy = group[0]["dokploy"] == "app"
        if dokploy:
            pairs.append(("Deployed by", "Dokploy: redeploy, update or delete it there"))
        self.kv_rows(pairs)
        has_files = bool(self.compose_files(p)) and not dokploy
        here = bool(workdir) and os.path.isdir(workdir)
        self.set_actions((p["ID"], bool(up), busy, self.armed_on(p), has_files, here, dokploy), lambda: [
            self.act_button("Stop all" if up else "Start all", lambda: self.project_action("s", p), "primary",
                            tooltip="s", busy=busy),
            self.act_button("Restart all", lambda: self.project_action("r", p), tooltip="r", busy=busy),
            *([] if MODERN and not has_files else [   # Modern: not shown where they never work (Dokploy's apps)
                self.act_button("Pull & up", lambda: self.project_action("U", p), busy=busy or not has_files,
                                tooltip="Pull newer images, then recreate what changed (U)"),
                self.act_button("Rebuild", lambda: self.project_action("B", p), busy=busy or not has_files,
                                tooltip="Build its images again, then recreate (B)")]),
            self.act_button("Logs", lambda: self.project_logs(p["project"]), tooltip="Every container's logs, following (l)"),
            self.act_button("Folder", lambda: self.launch("python3", FILES, workdir), "flat", busy=not here,
                            tooltip="Open its folder in Files (F)"),
            self.act_button("VS Code", lambda: self.launch("code", workdir), "flat", busy=not here,
                            tooltip="Open its folder in VS Code (C)"),
            *([] if dokploy else [self.remove_button(p, busy, "Delete all", "Stop and delete its containers and "
                                  "network, twice to confirm (d); volumes stay (start it again from the project: "
                                  "docker compose up)")])])
        self.lower_title.set_text("Containers")
        if MODERN:
            return self.container_table(group)
        seg = []
        for c in group:
            _, _, words = dp.status(c)
            s = m.stats.get(c["ID"]) if c["State"] == "running" else None
            pp = dp.ports(c["Ports"])
            seg.append((f"{DOT} ", {"red": "red", "amber": "amber", "green": "green"}.get(dot_class(c), "dim")))
            seg.append((f"{fit(c['short'], 22):<24}", None if c["State"] == "running" else "dim"))
            seg.append((f"{fit(m.busy.get(c['ID'], words), 14):<16}",
                        "accent" if c["ID"] in m.busy else "dim"))
            if s:
                seg.append((f"{dp.percent(s['CPUPerc']):>5.1f}%  {dp.short_size(s['MemUsage']):>6}  ", "sub"))
            if pp:
                seg.append((" ".join(h for h, _, _ in pp), "accent"))
            seg.append(("\n", None))
        self.set_text(seg)

    def dokploy_detail(self, p):
        """Dokploy's group: on / off, where it is, what it runs, and whether this PC keeps it safe."""
        m = self.model
        core = p["containers"]
        busy = p["ID"] in m.busy
        svcs = {s["name"]: s for s in m.dokploy}
        dash = svcs.get("dokploy")
        on, ready = bool(dash and dash["desired"]), bool(dash and dash["running"])
        router = next((c for c in core if c["Names"] == dp.dokployctl.TRAEFIK), None)
        apps = {}
        for c in m.items:
            if c["dokploy"] == "app":
                a = apps.setdefault(c["project"] or c["swarm"], [0, 0])
                a[0] += c["State"] == "running"
                a[1] += 1
        self.heading.set_text("Dokploy")
        self.state.set_text(m.busy[p["ID"]] if busy else "on" if ready else "starting…" if on else "off")
        self.set_state_class("accent" if busy else "green" if ready else "amber" if on else "dim")
        version = dash["image"].rpartition(":")[2].split("@")[0] if dash and ":" in dash["image"] else "—"
        # its services by name, how many of each run only where some don't
        own = "  ".join(n if s["running"] == s["desired"] else f"{n} {s['running']}/{s['desired']}" for n, s in svcs.items() if s["core"])
        up = sum(1 for r, _ in apps.values() if r)
        stats = [m.stats[c["ID"]] for c in core if c["ID"] in m.stats and c["State"] == "running"]
        cpu, mem, ram = self.takes(stats)
        safe = all(os.path.exists(f) for f in GUARDS)
        # what's rarely needed whole is in the tooltip: the lines stay short enough to read at once
        pairs = [("Services", own or "\u2014"),
                 ("Router", "Traefik on ports 80, 443" if router and router["State"] == "running" else
                  f"Traefik {router['State'] if router else 'missing'}"),
                 ("Reached from", "this PC only" if safe else "the whole network!"),
                 ("At boot", "stays off" if safe else "may start with Docker!"),
                 ("Version", version), ("Data", dp.dokployctl.DATA)]
        fix = "\nTo change that: system/root-setup.sh"
        tips = {"Reached from": "Its ports answer this PC only; the apps go out through Tailscale" if safe else "Its ports are open to the LAN" + fix,
                "At boot": "It starts only from here, or with dokployctl up" if safe else "Docker may start it" + fix}
        address = dp.dokployctl.URL + ("" if ready else "  (when it's on)")
        if MODERN:
            self.where.set_text(address)
            self.where.set_visible(True)
            self.set_tiles([("Apps", str(len(apps)), f"{up} running" if apps else "none deployed yet"),
                            *([("CPU", cpu, "of one core" if float(cpu[:-1]) <= 100 else "several cores"), ("Memory", mem, f"{ram} of RAM")] if stats else [])])
        else:
            pairs = [("Dashboard", address), ("Apps", f"{len(apps)} deployed \u00b7 {up} running" if apps else "none yet"),
                     *([("Using", f"{cpu} CPU \u00b7 {mem} memory, {ram} of RAM")] if stats else []), *pairs]
        self.kv_rows(pairs, tips, () if safe else ("Reached from", "At boot"))

        def make():
            switch = self.act_button("Stop Dokploy" if on else "Start Dokploy", lambda: m.dokploy_switch(not on),
                                     "primary", busy=busy, tooltip="Dokploy and its apps, on or off (s)")
            dashboard = self.act_button("Open dashboard", lambda: self.open_url(dp.dokployctl.URL), *(("primary",) if on else ()),
                                        busy=not ready, tooltip=dp.dokployctl.URL)
            return [*((dashboard, switch) if on else (switch, dashboard)),   # what you'd do next comes first
                    self.act_button("Logs", self.dokploy_logs, busy=not on, tooltip="The dashboard's logs (l)"),
                    self.act_button("Folder", lambda: self.launch("python3", FILES, dp.dokployctl.DATA), "flat",
                                    tooltip="Its data: /etc/dokploy"),
                    self.act_button("Copy URL", lambda: self.copy(dp.dokployctl.URL, "URL"), "flat", tooltip="Copy the dashboard's address")]
        self.set_actions((p["ID"], on, ready, busy), make)
        self.lower_title.set_text("Its apps")
        seg = []
        for name, (running, total) in sorted(apps.items()):
            seg += [(f"{DOT} ", "green" if running == total else "amber" if running else "dim"),
                    (f"{fit(name, 30):<32}", None if running else "dim"),
                    (f"app · {running}/{total} running\n", "dim")]
        if not apps:
            seg.append(("No apps yet: deploy one from the dashboard.\n", "dim"))
        self.set_text(seg)

    def open_url(self, url):
        subprocess.Popen(["xdg-open", url], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.say(f"opened {url}")

    def dokploy_logs(self):
        script = (f"docker service logs --follow --tail 200 dokploy 2>&1 | "
                  f"less -R --mouse +F {shlex.quote('-PsDokploy logs · F follow · Ctrl+C stop following · / search · q close$')}")
        self.terminal(["sh", "-c", script], "Dokploy logs")

    def compose_files(self, p):
        """The project's compose files that are still there (compose up needs them), or []."""
        files = p["containers"][0].get("configs") or []
        return [f for f in files if os.path.isfile(f)]

    def image_detail(self, i):
        m = self.model
        busy = i["ID"] in m.busy
        self.heading.set_text(i["ref"] if not i["dangling"] else f"<none> {i['ID']}")
        self.state.set_text(m.busy[i["ID"]] if busy else "in use" if i["used"] else
                            "dangling" if i["dangling"] else "unused")
        self.set_state_class("accent" if busy else "green" if i["used"] else "amber" if i["dangling"] else "dim")
        self.kv_rows([("ID", i["ID"]), ("Size", i["size"]), ("Created", i["created"]),
                      ("Used by", ", ".join(i["used"]) or "no containers")])
        self.set_actions((i["ID"], busy, self.armed_on(i)), lambda: [
            self.act_button("Pull", lambda: self.key_action("u"), "primary", tooltip="Pull a newer version (u)",
                            busy=busy or i["dangling"]),
            self.act_button("Run", lambda: self.run_image(i), busy=busy,
                            tooltip="Run it once in a terminal, removed when it ends (n)"),
            self.act_button("Copy ID", lambda: self.copy(i["ref"] if not i["dangling"] else i["ID"], "name"), "flat",
                            tooltip="Copy its name (y)"),
            self.remove_button(i, busy)])
        self.lower_title.set_text("Layers")
        layers = m.history.get(i["ID"])
        if layers is None:
            self.set_text([("loading…", "dim")], key=("loading", i["ID"]))
            return
        seg = []
        for size, cmd in layers:
            seg.append((f"{dp.short_size(size) if size != '0B' else '·':>6}  ", None))
            seg.append((cmd + "\n", "dim"))
        self.set_text(seg)

    def volume_detail(self, v):
        m = self.model
        busy = v["ID"] in m.busy
        self.heading.set_text(v["short"])
        self.state.set_text(m.busy[v["ID"]] if busy else "in use" if v["used"] else "unused")
        self.set_state_class("accent" if busy else "green" if v["used"] else "dim")
        self.kv_rows([("Name", v["ID"]), ("Size", v["size"] or "…"), ("Driver", v["driver"]),
                      ("Project", v["project"] or "—"), ("Mountpoint", v["mount"])])
        self.set_actions((v["ID"], busy, self.armed_on(v)), lambda: [
            button("Copy name", lambda: self.copy(v["ID"], "name"), "flat", tooltip="y"), self.remove_button(v, busy)])
        self.lower_title.set_text(f"Used by ({len(v['used'])})")
        self.set_text([(n + "\n", None) for n in v["used"]] or [("no containers", "dim")])
        if MODERN:
            self.lower_shown(bool(v["used"]))

    def network_detail(self, n):
        m = self.model
        busy = n["ID"] in m.busy
        self.heading.set_text(n["name"])
        self.state.set_text(m.busy[n["ID"]] if busy else f"{n['driver']} · {n['scope']}")
        self.set_state_class("accent" if busy else "green" if n["members"] else "dim")
        self.kv_rows([("ID", n["ID"]), ("Subnet", n["subnet"] or "—"), ("Gateway", n["gateway"] or "—"),
                      ("Internal", "yes" if n["internal"] else "no"), ("Project", n["project"] or "—"),
                      ("Created", n["created"])])
        builtin = n["name"] in dp.BUILTIN_NETWORKS
        self.set_actions((n["ID"], busy, self.armed_on(n)), lambda: [
            button("Copy ID", lambda: self.copy(n["ID"], "ID"), "flat", tooltip="y"),
            *([] if builtin else [self.remove_button(n, busy)])])
        self.lower_title.set_text(f"Containers ({len(n['members'])})")
        seg = []
        for name, ip in n["members"]:
            seg += [(f"{name:<36}", None), (ip + "\n", "dim")]
        self.set_text(seg or [("none attached", "dim")])
        if MODERN:
            self.lower_shown(bool(seg))

    def remove_button(self, e, busy, text="Delete", tooltip="Press twice to delete (d)"):
        """Delete (an image, volume, network, container; a project's Delete all): the first press arms
        it, red, for 3 s; the second deletes."""
        sure = self.armed_on(e)
        return self.act_button("Click again to delete" if sure else text, lambda: self.remove(e),
                               "danger", "armed" if sure else "flat", "delete", tooltip=tooltip, busy=busy)

    def armed_on(self, e):
        return bool(self.armed and self.armed[0] == e["ID"] and time.time() - self.armed[1] < 3)

    def disarm(self, key):
        """The armed Delete goes back to normal after its 3 s."""
        if self.armed and self.armed[0] == key:
            self.armed = None
            self.update()
        return False

    def arm(self, key, msg):
        self.armed = (key, time.time())
        self.say(msg)
        GLib.timeout_add(3100, self.disarm, key)
        self.update()

    def prunable(self):
        """What the header's Delete button would sweep: stopped containers, or dangling images no
        container uses."""
        m = self.model
        if m.tab == "containers":
            return [c for c in m.entries("containers") if c["State"] in ("exited", "created", "dead")]
        if m.tab == "images":
            return [i for i in m.images if i["dangling"] and not i["used"]]
        return []

    # ---- actions ---------------------------------------------------------------------------------
    def copy(self, text, what):
        self.window.get_clipboard().set(text)
        self.say(f"{what} copied: {text}")

    def container_action(self, k, c):
        m = self.model
        if k == "s":
            if c["State"] in ("running", "paused"):
                m.act([c["ID"]], "stopping…", ["stop", c["ID"]], f"stopped {c['short']}")
            else:
                m.act([c["ID"]], "starting…", ["start", c["ID"]], f"started {c['short']}")
        elif k == "r":
            m.act([c["ID"]], "restarting…", ["restart", c["ID"]], f"restarted {c['short']}")
        elif k == "p":
            if c["State"] == "paused":
                m.act([c["ID"]], "resuming…", ["unpause", c["ID"]], f"resumed {c['short']}")
            elif c["State"] == "running":
                m.act([c["ID"]], "pausing…", ["pause", c["ID"]], f"paused {c['short']}")
            else:
                self.say("only a running container can be paused")
        elif k == "o":
            pp = dp.ports(c["Ports"])
            if not pp:
                self.say("no published ports")
                return
            url = f"http://localhost:{pp[0][0].split('-')[0]}"
            subprocess.Popen(["xdg-open", url], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say(f"opened {url}")
        self.update()

    def project_action(self, k, p):
        """Like Docker Desktop's project row: stop if anything runs, else start everything.
        Only the rows that will change say so; the project row says what's happening. U / B: compose up
        from its files, pulling newer images or building them again."""
        name, group = p["project"], p["containers"]
        running = [c for c in group if c["State"] == "running"]
        if name == dp.DOKPLOY:
            if k == "s":
                on = bool(next((s for s in self.model.dokploy if s["name"] == "dokploy" and s["desired"]), None))
                self.model.dokploy_switch(not on)
            elif k == "l":
                self.dokploy_logs()
            self.update()
            return
        if k in ("U", "B", "d") and group[0]["dokploy"] == "app":
            self.say(f"{name} is Dokploy's: redeploy or delete it from its dashboard")
            return
        if k in ("U", "B"):
            files = self.compose_files(p)
            if not files:
                self.say(f"{name}'s compose file isn't there any more", "bad")
                return
            cmd = ["compose", "-p", name, "--project-directory", group[0]["workdir"] or os.path.dirname(files[0]),
                   *[a for f in files for a in ("-f", f)], "up", "-d"]
            doing, done = ("pulling…", "pulled and up") if k == "U" else ("building…", "rebuilt and up")
            cmd += ["--pull", "always"] if k == "U" else ["--build"]
            self.model.act({c["ID"]: doing for c in group} | {p["ID"]: doing}, doing, cmd, f"{name}: {done}")
            self.update()
            return
        if k == "s":
            doing, verb, done, rows = ("stopping…", "stop", "stopped", running) if running else \
                ("starting…", "start", "started", group)
        else:
            doing, verb, done, rows = "restarting…", "restart", "restarted", group
        labels = {c["ID"]: doing for c in rows} | {p["ID"]: doing}
        self.model.act(labels, doing, ["compose", "-p", name, verb], f"{name}: {done}")
        self.update()

    def run_image(self, i):
        """The image's own command, once, in a terminal (docker run --rm -it): gone when it ends."""
        ref = i["ref"] if not i["dangling"] else i["ID"]
        script = (f'printf "\\033[2J\\033[H\\033[38;2;107;143;224mrun\\033[0m %s \\033[2m%s\\033[0m\\n\\n" '
                  f'{shlex.quote(ref)} {shlex.quote("removed when it ends · Ctrl+C stops it")}; '
                  f'docker run --rm -it {shlex.quote(ref)}; s=$?; '
                  f'printf "\\n\\033[2m── exit %s · Enter to close ──\\033[0m" $s; read _')
        self.terminal(["sh", "-c", script], f"run {ref}")

    def remove(self, e):
        """Twice (the button or d) within 3 s: delete the container (stopped first if it runs), the
        project's containers (compose down: volumes stay), the image, volume or network."""
        m = self.model
        project = dp.is_project(e)
        if (e["containers"][0]["dokploy"] if project else e.get("dokploy") == "core" or e.get("is_service")):
            self.say("that's Dokploy's: stop Dokploy here, delete apps from its dashboard")
            return
        name = e["project"] if project else {"containers": e.get("short"), "images": e.get("ref"),
                                             "volumes": e.get("short"), "networks": e.get("name")}.get(m.tab)
        if not name:
            return
        if m.tab == "networks" and e["name"] in dp.BUILTIN_NETWORKS:
            self.say(f"{name} is built into docker and can't be removed")
            return
        if not self.armed_on(e):
            what = f"all of {name}'s containers (volumes stay)" if project else name
            return self.arm(e["ID"], f"press again (or d) to delete {what}")
        self.armed = None
        if project:
            labels = {c["ID"]: "deleting…" for c in e["containers"]} | {e["ID"]: "deleting…"}
            m.act(labels, "deleting…", ["compose", "-p", name, "down", "--remove-orphans"], f"{name}: deleted")
        else:
            cmd = {"containers": ["rm", "-f", e["ID"]], "images": ["rmi", e["ID"]],
                   "volumes": ["volume", "rm", e["ID"]], "networks": ["network", "rm", e["ID"]]}[m.tab]
            m.act([e["ID"]], "deleting…", cmd, f"deleted {name}")
        self.update()

    def prune(self):
        """The header's Delete (D), twice: every stopped container, or every dangling image no container
        uses, at once, each named (not docker … prune: one that changes meanwhile isn't swept up unseen)."""
        m = self.model
        what, key = self.prunable(), f"prune-{m.tab}"
        if not what:
            return
        noun = "stopped containers (volumes stay)" if m.tab == "containers" else "dangling images"
        if not (self.armed and self.armed[0] == key and time.time() - self.armed[1] < 3):
            return self.arm(key, f"press again (or D) to delete {len(what)} {noun}")
        self.armed = None
        ids = [e["ID"] for e in what]
        cmd = ["rm", *ids] if m.tab == "containers" else ["rmi", *ids]
        m.act(dict.fromkeys(ids, "deleting…"), "deleting…", cmd,
              f"deleted {len(ids)} {'stopped container' if m.tab == 'containers' else 'dangling image'}"
              f"{'s' * (len(ids) != 1)}")
        self.update()

    # ---- exec ------------------------------------------------------------------------------------
    def exec_button(self, c):
        """Run…: a command in it, a small form in a popover (Shell is the button next to it)."""
        m = self.model
        entry = Gtk.Entry(placeholder_text="a command, e.g. env", hexpand=True)
        root = Gtk.CheckButton(label="as root")
        pop = Gtk.Popover()

        def go(*_):
            if not entry.get_text().strip():
                return
            pop.popdown()
            m.run_exec(c, entry.get_text().strip(), root.get_active())

        entry.connect("activate", go)
        presets = Gtk.FlowBox(selection_mode=Gtk.SelectionMode.NONE, max_children_per_line=6)
        for cmd in m.exec_history[:4] + [x for x in dp.EXEC_PRESETS if x not in m.exec_history]:
            presets.append(button(cmd, lambda cmd=cmd: entry.set_text(cmd), "flat"))
        form = box(True, 8, label(f"Run in {c['short']}", "dim"), entry, presets,
                   box(False, 8, root, label(""), button("Run", go, "primary")))
        form.set_size_request(420, -1)
        pop.set_child(form)
        pop.connect("show", lambda *_: entry.grab_focus())

        mb = Gtk.MenuButton(label="Run…", tooltip_text="Run a command in it (x)")
        if MODERN:   # a label as its child: no empty arrow box after it, a gap in the row of buttons
            mb.set_child(box(False, 8, icon(ACT_ICONS["Run"]), label("Run…"), classes=("button-content",)))
        mb.set_popover(pop)
        mb.set_create_popup_func(lambda b: popups.fit(b.get_popover()))
        self.exec_menu = mb
        return mb

    # ---- full-screen views -----------------------------------------------------------------------
    def full_logs(self, c):
        """Formatted logs in less, following (F / Ctrl+C toggle). dockerlogs.py writes to a file
        that less follows, in its own session so Ctrl+C in less doesn't stop it; stopped, and the file
        gone, however less ends (q, or the popup closed: a hang-up)."""
        script = (f'f=$(mktemp); trap \'kill -- -$p 2>/dev/null; rm -f "$f"\' EXIT; trap exit HUP TERM; '
                  f'setsid {shlex.quote(sys.executable)} {shlex.quote(dp.DOCKERLOGS)} --follow '
                  f'{shlex.quote(c["ID"])}{" --service" if c.get("is_service") else ""} --width "$(tput cols)" >"$f" 2>/dev/null & p=$!; sleep 0.4; '
                  f'less -R --mouse +F {shlex.quote("-Ps" + c["Names"] + " logs · F follow · Ctrl+C stop following · / search · q close$")} "$f"')
        self.terminal(["sh", "-c", script], f"{c['short']} logs")

    def project_logs(self, name):
        script = (f"docker compose --ansi always -p {shlex.quote(name)} logs --follow --tail 200 2>&1 | "
                  f"less -R --mouse +F {shlex.quote(f'-Ps{name} logs · F follow · Ctrl+C stop following · / search · q close$')}")
        self.terminal(["sh", "-c", script], f"{name} logs")

    # ---- keys ------------------------------------------------------------------------------------
    def key_action(self, k):
        """The TUI's letter keys, for the selected item."""
        m = self.model
        e = m.current()
        if not e:
            return
        if k == "y":
            if dp.is_project(e):
                self.copy(e["project"], "name")
            else:
                self.copy({"images": e.get("ref") if not e.get("dangling") else e["ID"]}.get(m.tab, e["ID"]),
                          "name" if m.tab in ("images", "volumes") else "ID")
            return
        if e["ID"] in m.busy:
            return
        if dp.is_project(e):
            if k in ("s", "r", "U", "B") or (k == "l" and e["project"] == dp.DOKPLOY):
                self.project_action(k, e)
            elif k == "l":
                self.project_logs(e["project"])
            elif k == "d":
                self.remove(e)
            elif k in ("F", "C") and e["containers"][0]["workdir"]:
                self.launch(*(["python3", FILES] if k == "F" else ["code"]), e["containers"][0]["workdir"])
        elif k == "d":
            self.remove(e)
        elif m.tab in dp.CONTAINER_TABS:
            if k in ("s", "r", "p") and e.get("swarm"):
                if e["dokploy"] == "core":
                    if k == "s":
                        m.dokploy_switch(e["State"] != "running")
                elif k in ("s", "r") and e["ID"] not in m.busy:
                    m.dokploy_app(e, "restart" if k == "r" else "stop" if e["State"] == "running" else "start")
            elif k in ("s", "r", "o", "p"):
                self.container_action(k, e)
            elif k == "l":
                self.full_logs(e)
            elif k in ("e", "x"):
                if e["State"] != "running":
                    self.say("start the container first (s)")
                elif k == "e":
                    m.run_shell(e)
                elif getattr(self, "exec_menu", None):
                    self.exec_menu.popup()
        elif m.tab == "images" and k == "u":
            if e["dangling"]:
                self.say("an untagged image can't be pulled")
            else:
                m.act([e["ID"]], "pulling…", ["pull", e["ref"]], f"pulled {e['ref']}")
        elif m.tab == "images" and k == "n":
            self.run_image(e)
        self.update()

    def key(self, keyval, state):
        """While the card shows: Enter (or s) starts what's off; the list's keys have nothing to act on."""
        if self.stack.get_visible_child_name() == "off":
            if Gdk.keyval_name(keyval) in ("Return", "KP_Enter", "s") and self.off_btn.get_sensitive():
                self.power()
                return True
            return False
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        if ctrl and keyval in (Gdk.KEY_f, Gdk.KEY_F):
            self.pane_filter.grab_focus()
            return True
        if self.typing():
            return False
        name = Gdk.keyval_name(keyval) or ""
        m = self.model
        tabs = self.tab_list
        if name in ("1", "2", "3", "4") and int(name) <= len(tabs):
            self.switch(tabs[int(name) - 1])
        elif name in ("Tab", "Right"):
            self.switch(tabs[(tabs.index(m.tab) + 1) % len(tabs)])
        elif name in ("ISO_Left_Tab", "Left"):
            self.switch(tabs[(tabs.index(m.tab) - 1) % len(tabs)])
        elif name in ("slash", "KP_Divide"):
            self.search.grab_focus()
        elif name == "Escape" and self.query:
            self.leave_search()
        elif name == "f":
            self.cycle_only()
        elif name == "w" and m.tab in dp.CONTAINER_TABS:
            self.cycle_pane()
        elif name in ("j", "k"):
            self.move(1 if name == "j" else -1)
        elif name in ("g", "G"):
            self.move(-10**6 if name == "g" else 10**6)
        elif name == "L":
            self.terminal(["lazydocker"], "lazydocker")
        elif name in ("s", "r", "l", "e", "x", "o", "u", "d", "p", "y", "n", "U", "B", "F", "C"):
            self.key_action(name)
        elif name == "D" and m.tab in ("containers", "images"):
            self.prune()
        else:
            return False
        return True


class Dokploy(Docker):
    """The Dokploy window: Docker's, with only the apps Dokploy deployed, and Dokploy on / off in the header.
    Its own containers (dashboard, Postgres, Traefik) aren't listed: the header switches Dokploy."""
    title, subtitle = "Dokploy", "Dokploy and its apps"
    icon = "\uf0ee"   # nf-fa-cloud_upload
    tab_list = ["dokploy"]
    hints = list_hints = [h for h in Docker.hints if h[0] not in ("1-4", "L")]

    def card(self):
        """Docker's card while Docker is off; Dokploy's while Dokploy is (and while it starts from there)."""
        m = self.model
        on, _ready, busy = self.dokploy_state()
        boot = ("At boot", "off: starts only from here (or dokployctl up)")
        if m.docker_off:
            what, verb = m.off_words()
            return (what, "Dokploy runs in Docker: " + ("unlock" if m.locked else "start") + " Docker, then Dokploy",
                    [("Dashboard", dp.dokployctl.URL), ("Data", dp.dokployctl.DATA), boot],
                    self.powering or verb, bool(self.powering))
        if not any(s["name"] == "dokploy" for s in m.dokploy) or on or busy == "stopping…":
            return None
        apps = sorted({c["project"] or c["swarm"] for c in self.apps()})
        return ("Dokploy is off", "Its dashboard and apps start together",
                [("Dashboard", dp.dokployctl.URL), ("Version", dp.dokployctl.version(m.dokploy) or "—"),
                 ("Apps", ", ".join(apps) if apps else "none yet"), ("Data", dp.dokployctl.DATA), boot],
                busy.capitalize() or "Start Dokploy", bool(busy))
    def header_extra(self):
        self.prune_btn = button("", self.prune)   # nothing to sweep here: Dokploy deletes its own
        self.power_btn = button("", self.power, "flat")
        self.dash_btn = button("Open dashboard", lambda: self.open_url(dp.dokployctl.URL), "flat", tooltip=dp.dokployctl.URL)
        return [self.power_btn, self.dash_btn,
                button("Docker", lambda: self.bring_up("sami.docker"), "flat",
                       tooltip="Its window, next to this one on workspace 9")]

    def dokploy_state(self):
        """(on, ready, busy label or "")."""
        m = self.model
        dash = next((s for s in m.dokploy if s["name"] == "dokploy"), None)
        return bool(dash and dash["desired"]), bool(dash and dash["running"]), m.busy.get(dp.PROJECT + dp.DOKPLOY, "")

    def apps(self):
        return [c for c in self.model.entries("dokploy") if c["dokploy"] == "app"]

    def layout(self):
        """Without Dokploy's own group (its row and containers); with no apps, the details show Dokploy itself."""
        return [r for r in super().layout() if r[1] != dp.PROJECT + dp.DOKPLOY
                and not (r[0] == "entry" and r[2]["dokploy"] == "core")]

    def update(self):
        super().update()
        self.tabs["dokploy"].set_label(f"Apps {len(self.apps())}")
        e, m = self.model.current(), self.model   # its own page has both as buttons, the card that shows while it's off too
        here = not m.error and (m.docker_off or bool(self.card()) or bool(e) and e["ID"] == dp.PROJECT + dp.DOKPLOY)
        for b in (self.power_btn, self.dash_btn):
            b.set_visible(not here)

    def paint_prune(self):
        self.prune_btn.set_visible(False)

    def paint_power(self):
        """Stop Dokploy / Start Dokploy; Start Docker while Docker is off (this window has nothing else to do)."""
        m = self.model
        if m.docker_off or m.error:
            return super().paint_power()
        on, _ready, busy = self.dokploy_state()
        installed = any(s["name"] == "dokploy" for s in m.dokploy)
        self.power_btn.set_label(busy.capitalize() or ("Stop Dokploy" if on else
                                                         "Start Dokploy" if installed else "Not installed"))
        self.power_btn.set_sensitive(installed and not busy)
        self.power_btn.set_tooltip_text("Dokploy and its apps, on or off" if installed else
                                        "Install it with system/dokploy-setup.sh")
        self.power_btn.remove_css_class("danger")
        (self.power_btn.add_css_class if installed and not on else self.power_btn.remove_css_class)("primary")

    def power(self):
        if self.model.docker_off or self.model.error:
            return super().power()
        on, _ready, busy = self.dokploy_state()
        if not busy:
            self.model.dokploy_switch(not on)
            self.update()

    def paint_summary(self):
        """The header's line: on or off, then what runs."""
        m = self.model
        if m.error:
            return super().paint_summary()
        on, ready, busy = self.dokploy_state()
        shown = self.apps()
        up = sum(c["State"] == "running" for c in shown)
        apps = {c["project"] or c["swarm"] for c in shown}
        state = busy or ("on" if ready else "starting…" if on else "off")
        self.set_subtitle((" · " if MODERN else "   ·   ").join([state, f"{up} running · {len(shown) - up} stopped",
                                         f"{len(apps)} app{'' if len(apps) == 1 else 's'}"]))


def make(dokploy=False):
    return Dokploy() if dokploy else Docker()


def main():
    # both windows in one process (one Python + GTK instead of two); each keeps its own model, since a
    # model holds its window's tab, selection and log stream
    run_windows({"": (Docker, "sami.docker", (1280, 720)), "--dokploy": (Dokploy, "sami.dokploy", (1280, 720))})


if __name__ == "__main__":
    main()
