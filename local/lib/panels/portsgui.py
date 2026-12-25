#!/usr/bin/env panel
# portsgui.py — Ports (Super + Ctrl + O): everything listening on this PC, by what it is. Running it again
# closes it.
#
#   a row    the port, who can reach it (this PC only / the network), what it is — a dev server with its
#            project in ~/code (from its folder), an app or service (usage.py: its cgroup), a Docker
#            container with its compose project — and how long it's been up
#   filter   All / Dev (your processes in ~/code, agentmux terminals) / Docker / System, a search, the order,
#            and Show all: also the random high ports apps (VS Code, Chrome, the agents) open for themselves
#   keys     Enter / o open http://localhost:<port>   y copy the URL   d (twice) stop it   a show all   / search
#
# Its buttons are on the selected row. Stop: a dev server is sent SIGTERM (its whole job when it's one a shell
# started, so `pnpm dev` and its node go together); a container is `docker stop`ped. One still listening after that
# gets Kill in Stop's place (Shift+d: at once). A system service (root's: no process to see) can't be stopped from
# here. `ss` is asked every 2 s while the panel shows; docker at most every 10 s.
#
# System's Ports page is this view too (embedded: it reads in System's thread, without the tiles).
import os, re, signal, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import usage
import uiframe
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, dropdown, icon, label, run, scrolled, themelib
from uikit import empty_row
MODERN = True   # one layout in every style

CODE = os.path.expanduser("~/code")
HOME = os.path.expanduser("~")
DOCKER_EVERY = 10
FILTERS = (("all", "All"), ("dev", "Dev"), ("docker", "Docker"), ("system", "System"))
KIND_NAMES = {"dev": "Dev servers", "docker": "Docker", "app": "Apps", "system": "System services"}
SORTS = [("kind", "By kind"), ("port", "By port"), ("name", "By name"), ("new", "Newest first")]
try:   # from here up the kernel hands out random ports
    EPHEMERAL = int(open("/proc/sys/net/ipv4/ip_local_port_range").read().split()[0])
except (OSError, ValueError, IndexError):
    EPHEMERAL = 32768
# root's services, by port (no process to name them by: ss shows only your own processes)
KNOWN = {22: "SSH", 53: "DNS (systemd-resolved)", 631: "Printing (CUPS)", 5353: "mDNS (Avahi / resolved)",
         5355: "LLMNR (systemd-resolved)", 53317: "LocalSend (lsend)", 323: "Time (chrony)"}
DOCKER_PORT = re.compile(r"(?:[\d.]+|\[::\]):(\d+)(?:-(\d+))?->(\d+)(?:-(\d+))?/(tcp|udp)")
G_DEV, G_DOCKER, G_APP, G_SYSTEM = "", "", "", ""   # code, docker, window, cog

CSS = """
.port-list > row { padding: 7px 12px; }
.port-num { font-weight: 700; min-width: 80px; }
.port-glyph { min-width: 20px; color: #565f89; }
.port-name { color: #c0caf5; }
.port-where { color: #565f89; }
.port-wide { color: #e0af68; }
.chip { padding: 3px 10px; color: #565f89; background: transparent; }
.chip:hover { color: #a9b1d6; background: alpha(#c0caf5, .06); }
.chip.on { color: #c0caf5; background: #292e42; }
.port-tools { padding: 0 0 8px 0; }
.port-acts button { min-height: 0; padding: 1px 9px; }
.port-foot { padding: 8px 12px 0 12px; }
"""


def ago(seconds):
    if seconds < 90:
        return f"{int(seconds)}s"
    if seconds < 5400:
        return f"{int(seconds // 60)}m"
    if seconds < 172800:
        return f"{int(seconds // 3600)}h"
    return f"{int(seconds // 86400)}d"


def counted(things, word):
    return f"{len(things)} {word}{'s' * (len(things) != 1)}"


def plain(name):
    return re.sub(r"[\W_]", "", name).casefold()


def docker_up(status):
    """docker ps's "Up 49 minutes (healthy)" as ago() says it: 49m (unhealthy kept: it matters)."""
    m = re.match(r"(?:About )?(an?|\d+) (second|minute|hour|day|week|month)", status)
    if not m:
        return status
    n = 1 if m.group(1) in ("a", "an") else int(m.group(1))
    secs = n * {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 604800, "month": 2592000}[m.group(2)]
    return ago(secs) + (" unhealthy" if "unhealthy" in status else "")


def started(pid):
    """Seconds since the process started (its starttime in /proc, after boot), or None."""
    try:
        fields = open(f"/proc/{pid}/stat").read().rsplit(")", 1)[1].split()
        boot = float(open("/proc/uptime").read().split()[0])
        return boot - int(fields[19]) / os.sysconf("SC_CLK_TCK")
    except (OSError, IndexError, ValueError):
        return None


def project_of(path):
    """The ~/code project a folder is in, as its path under ~/code (the folder itself when it's a repo's
    subfolder: the nearest one with a .git or a package.json), or ""."""
    path = os.path.realpath(path or "")
    if not path.startswith(CODE + "/"):
        return ""
    top, d = path, path
    while d.startswith(CODE + "/"):   # the outermost one: a monorepo's apps/web is the monorepo
        if os.path.exists(f"{d}/.git") or os.path.exists(f"{d}/package.json"):
            top = d
        d = os.path.dirname(d)
    return os.path.relpath(top, CODE)


def listening():
    """[(proto, address, port, pid or None)]: ss's listening TCP and bound UDP sockets, without multicast
    and IPv4 / IPv6 twins of the same thing."""
    try:
        out = subprocess.run(["ss", "-Hltunp"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    seen, rows = set(), []
    for line in out.splitlines():
        f = line.split()
        if len(f) < 5:
            continue
        addr, _, port = f[4].rpartition(":")
        addr = addr.strip("[]").split("%")[0]
        if not port.isdigit() or addr.startswith(("224.", "ff0", "239.")):
            continue
        m = re.search(r"pid=(\d+)", line)
        pid = int(m.group(1)) if m else None
        key = (f[0], int(port), pid)
        if key in seen:
            continue
        seen.add(key)
        rows.append((f[0], addr, int(port), pid))
    return rows


class Ports(View):
    title, subtitle = "Ports", "what listens on this PC"
    icon = "\U000f0318"   # nf-md-lan
    interval = 2.0
    css = CSS
    hints = [("Enter", "open"), ("y", "copy URL"), ("d", "stop (twice)"), ("f", "filter"), ("a", "show all"),
             ("/", "search"), ("Esc", "close")]
    embedded = False      # a page of System: it calls gather() in its thread, then take()
    on_process = None     # System: Process on a row, called with its PID

    def __init__(self):
        super().__init__()
        self.only, self.query = "all", ""
        self.rows, self.shown_sig = [], None
        self.docker, self.docker_at = {}, 0   # (proto, host port) -> container info
        self.armed = None                     # (key, time): Stop pressed once
        self.asked = set()                    # keys asked to stop: one still here can be killed
        self.sort, self.every = "kind", False

    def build(self):
        self.search = Gtk.SearchEntry(placeholder_text="search  (/)", hexpand=True)
        self.search.connect("search-changed", lambda e: self.set_query(e.get_text()))
        self.search.connect("stop-search", lambda e: (e.set_text(""), self.list.grab_focus()))
        self.search.connect("activate", lambda *_: self.list.grab_focus())
        self.chips = {}
        chips = box(False, 2, classes=("chips",))
        for key, text in FILTERS:
            b = button(text, lambda key=key: self.set_only(key), "chip")
            b.set_focusable(False)
            self.chips[key] = b
            chips.append(b)
        self.all_check = Gtk.CheckButton(label="Show all", tooltip_text=f"also the random ports ({EPHEMERAL} and up) "
                                         "apps open for themselves (a)")
        self.all_check.set_focusable(False)
        self.all_check.connect("toggled", lambda b: self.set_every(b.get_active()))
        order = dropdown(SORTS, self.sort, self.set_sort)
        order.set_tooltip_text("the order")
        tools = self.tools = box(False, 10, self.search, chips, order, self.all_check, classes=("port-tools",))
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.add_css_class("port-list")
        self.list.set_activate_on_single_click(False)
        self.list.connect("row-activated", lambda _l, row: self.open_url(row.item))
        self.hidden_note = label("", "dim", "setting-sub", "port-foot")
        self.summary, self.summary_sig = box(False, 0, classes=("port-sum",)), None   # Modern: the counts as tiles over the list
        if MODERN:
            self.search.set_placeholder_text("Search ports, programs, projects")
            self.summary.set_margin_bottom(14)
        self.summary.set_visible(MODERN and not self.embedded)
        rows = scrolled(self.list)
        if MODERN:   # the rows on a card
            rows = box(True, 0, rows, classes=("files-frame",))
        page = box(True, 0, self.summary, tools, rows, self.hidden_note)
        for edge in ("top", "start", "end", "bottom"):
            getattr(page, f"set_margin_{edge}")(24 if MODERN and edge in ("start", "end") else 16)
        self.list.connect("row-selected", lambda *_: self.paint_actions())
        if self.embedded:
            return page
        self.refresh()
        GLib.idle_add(lambda: self.list.grab_focus() and False)
        return page

    # ---- what listens ----------------------------------------------------------------------------
    def containers(self):
        """Docker's published ports: (proto, host port) -> {name, project, folder, status} (cached)."""
        if time.time() - self.docker_at < DOCKER_EVERY:
            return self.docker
        self.docker_at, found = time.time(), {}
        fmt = '{{.Names}}\t{{.Ports}}\t{{.Label "com.docker.compose.project"}}\t' \
              '{{.Label "com.docker.compose.project.working_dir"}}\t{{.Status}}'
        try:
            out = subprocess.run(["docker", "ps", "--format", fmt], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.TimeoutExpired):
            out = ""
        for line in out.splitlines():
            name, ports, project, folder, status = (line.split("\t") + [""] * 5)[:5]
            for lo, hi, _in_lo, _in_hi, proto in DOCKER_PORT.findall(ports):
                for port in range(int(lo), int(hi or lo) + 1):
                    found[(proto, port)] = {"name": name, "project": project, "folder": folder,
                                            "status": status.removeprefix("Up ")}
        self.docker = found
        return found

    def gather(self):
        docker = self.containers()
        items = []
        for proto, addr, port, pid in listening():
            wide = addr in ("0.0.0.0", "::", "*")
            item = {"key": (proto, port, pid), "proto": proto, "port": port, "wide": wide, "pid": pid, "age": None,
                    "tip": ""}
            c = docker.get((proto, port))
            if c:
                rel = project_of(c["folder"])
                item.update(kind="docker", name=c["name"], where=(rel or c["project"] or "container"),
                            up=docker_up(c["status"]), container=c["name"],
                            tip=f"container {c['name']} · up {c['status']}")
            elif pid:
                cwd = os.path.realpath(f"/proc/{pid}/cwd") if os.path.exists(f"/proc/{pid}/cwd") else ""
                rel = project_of(cwd)
                cg = usage.cgroup_of(pid)
                group, what = usage.describe(cg, [str(pid)]) if cg else ("", "app")
                prog = usage.label_of(pid)
                if re.match(r"v?\d", prog):   # a process titled by its version (Next.js: "next-server (v16)")
                    prog = os.path.basename(usage.read(f"/proc/{pid}/cmdline").split("\0")[0].split()[0] or prog)
                dev = bool(rel) or what == "agent" or group.startswith("agentmux")
                t = started(pid)
                item.update(kind="dev" if dev else "app", name=prog,
                            where=rel or (group if group and group != prog else
                                          {"service": "user service", "system": "system"}.get(what, cwd.replace(HOME, "~"))),
                            up=ago(t) if t is not None else "", age=t,
                            tip=f"PID {pid}\n{' '.join(usage.read(f'/proc/{pid}/cmdline').replace(chr(0), ' ').split())[:400]}")
            else:
                item.update(kind="system", name=KNOWN.get(port, "system service"), where="root", up="")
            # what a person calls it first: a dev server's project, then the program that serves it
            dev = item["kind"] == "dev" and item["where"]
            item["title"], item["sub"] = (item["where"], item["name"]) if dev else (item["name"], item["where"])
            if item["kind"] == "app" and plain(item["title"]) == plain(item["sub"]):   # "video-grabber", "Video Grabber"
                item["title"], item["sub"] = max(item["title"], item["sub"], key=lambda t: t != t.lower()), "app"
            items.append(item)
        order = {"dev": 0, "docker": 1, "app": 2, "system": 3}
        items.sort(key=lambda i: (order[i["kind"]], i["port"]))
        return items

    def refresh(self):
        self.take(self.gather())

    def take(self, rows):
        self.rows = rows
        self.asked &= {i["key"] for i in rows}
        self.paint()

    def show_of(self, pid):
        """Only this process's ports (System: Enter on a process)."""
        self.set_only("all")
        self.search.set_text("")
        i = next((i for i in self.rows if i["pid"] == pid), None)
        if i and self.random(i):
            self.all_check.set_active(True)
        n = 0
        while (row := self.list.get_row_at_index(n)) is not None:
            if row.item and row.item["pid"] == pid:
                self.list.select_row(row)
                row.grab_focus()
                return True
            n += 1
        return False

    def random(self, i):
        """A port an app was handed for itself: not what this list is for, unless a container publishes it."""
        return i["port"] >= EPHEMERAL and i["port"] not in KNOWN and i["kind"] != "docker"

    def passes(self, i):
        if self.only == "dev" and i["kind"] != "dev":
            return False
        if self.only == "docker" and i["kind"] != "docker":
            return False
        if self.only == "system" and i["kind"] not in ("system", "app"):
            return False
        hay = f"{i['port']} {i['name']} {i['where']} {i['proto']} {i['pid'] or ''}".casefold()
        return all(w in hay for w in self.query.casefold().split())

    def ordered(self, rows):
        key = {"port": lambda i: i["port"], "name": lambda i: (i["title"].casefold(), i["port"]),
               "new": lambda i: (i["age"] is None, i["age"] or 0)}.get(self.sort)
        return sorted(rows, key=key) if key else rows   # by kind: as gather() has them

    def paint(self):
        shown = self.ordered([i for i in self.rows if self.passes(i)])
        hidden = 0
        if not self.every and not self.query:   # a search looks through them all
            kept = [i for i in shown if not self.random(i)]
            hidden, shown = len(shown) - len(kept), kept
        self.hidden_note.set_visible(bool(hidden))
        self.hidden_note.set_text(f"{hidden} random port{'s' * (hidden != 1)} apps opened for themselves not shown")
        sig = (self.only, self.query, self.sort, self.every, frozenset(self.asked), tuple((i["key"], i["name"], i["where"], i["up"]) for i in shown))
        for key, b in self.chips.items():
            (b.add_css_class if key == self.only else b.remove_css_class)("on")
        n = {k: sum(i["kind"] == k for i in self.rows) for k in ("dev", "docker")}
        # Modern: the tiles have the counts; the title says what the panel is for
        self.set_subtitle("" if MODERN else
                          f"{len(self.rows)} listening · {n['dev']} dev · {n['docker']} docker")
        if MODERN and not self.embedded:
            self.paint_summary(n)
        if sig == self.shown_sig:
            return
        self.shown_sig = sig
        keep = self.list.get_selected_row().item["key"] if self.list.get_selected_row() else None
        clear(self.list)
        last_kind = None
        for i in shown:
            if MODERN and self.sort == "kind" and self.only == "all" and not self.query and i["kind"] != last_kind:
                head = Gtk.ListBoxRow(selectable=False, activatable=False, css_classes=["port-head"])
                head.item = None
                head.set_child(label(KIND_NAMES[i["kind"]], "caption"))
                self.list.append(head)
            last_kind = i["kind"]
            row = Gtk.ListBoxRow()
            row.item = i
            row.set_tooltip_text(i["tip"] or None)
            if MODERN:
                row.set_child(self.modern_line(i))
                self.list.append(row)
                if i["key"] == keep:
                    self.list.select_row(row)
                continue
            glyph = {"dev": G_DEV, "docker": G_DOCKER, "app": G_APP, "system": G_SYSTEM}[i["kind"]]
            port = label(f"{i['port']}" + ("" if i["proto"] == "tcp" else "/udp"), "port-num")
            reach = label("network" if i["wide"] else "this PC", "port-wide" if i["wide"] else "port-where")
            reach.set_tooltip_text("reachable from other machines on the network" if i["wide"]
                                   else "only from this PC (localhost)")
            name = label(i["title"], "port-name", ellipsize=True)
            name.set_width_chars(26)   # a column: the projects line up under each other
            name.set_max_width_chars(26)
            name.set_hexpand(False)
            where = label(i["sub"], "port-where", ellipsize=True)
            where.set_hexpand(True)
            up = label(i["up"], "dim", xalign=1.0)
            up.set_width_chars(4)
            reach.set_width_chars(8)
            reach.set_xalign(1.0)
            line = box(False, 12, (icon if MODERN else label)(glyph, "port-glyph"), port, name, where)
            line.acts = box(False, 4, classes=("port-acts",))   # the selected row's buttons (paint_actions)
            line.acts.set_valign(Gtk.Align.CENTER)
            for w in (line.acts, reach, up):
                line.append(w)
            row.set_child(line)
            self.list.append(row)
            if i["key"] == keep:
                self.list.select_row(row)
        if not shown:
            none = empty_row("\uf002", "No port matches") if self.query or self.only != "all" else \
                empty_row(self.icon, "Nothing is listening", "A server you start shows up here")
            none.item = None
            self.list.append(none)
        if self.list.get_selected_row() is None and shown:
            n_row = 0
            while (r := self.list.get_row_at_index(n_row)) is not None and r.item is None:
                n_row += 1
            if r is not None:
                self.list.select_row(r)
        self.paint_actions()

    def paint_summary(self, n):
        """Modern: how many listen, the dev servers, the containers, and how many the network can reach."""
        wide = sum(i["wide"] for i in self.rows)
        sig = (len(self.rows), n["dev"], n["docker"], wide)
        if sig == self.summary_sig:
            return
        self.summary_sig = sig
        clear(self.summary)
        self.summary.append(uiframe.stats([
            ("Listening", str(len(self.rows)), f"{sum(i['kind'] in ('app', 'system') for i in self.rows)} apps and services"),
            ("Dev servers", str(n["dev"]), counted({i['where'] for i in self.rows if i['kind'] == 'dev'}, "project")),
            ("Docker", str(n["docker"]), counted({i['where'] for i in self.rows if i['kind'] == 'docker'}, "stack")),
            ("Open to the network", str(wide), "other machines can reach" if wide else "all local only",
             *(("amber",) if wide else ()))]))
        self.summary.get_first_child().set_hexpand(True)

    def modern_line(self, i):
        """Modern: the kind's icon in its colour, the port, the program over its project, and only a port the
        network can reach says so (local is the usual: "this PC" on every row was noise)."""
        glyph = {"dev": G_DEV, "docker": G_DOCKER, "app": G_APP, "system": G_SYSTEM}[i["kind"]]
        pic = Gtk.CenterBox(center_widget=icon(glyph), css_classes=["fact", "port-kind", i["kind"]],
                            valign=Gtk.Align.CENTER)
        port = label(f"{i['port']}" + ("" if i["proto"] == "tcp" else "/udp"), "port-num")
        names = box(True, 1, label(i["title"], "port-name", ellipsize=True),
                    label(i["sub"], "setting-sub", ellipsize=True))
        names.set_hexpand(True)
        names.set_valign(Gtk.Align.CENTER)
        line = box(False, 14, pic, port, names)
        if i["wide"]:
            reach = uiframe.pill("open to the network", "amber")
            reach.set_tooltip_text("reachable from other machines on the network")
            line.append(reach)
        up = label(i["up"], "setting-sub", xalign=1.0)
        up.set_width_chars(4)
        up.set_valign(Gtk.Align.CENTER)
        acts = box(False, 6, classes=("port-acts",))   # the selected row's Open / Copy URL / Stop (paint_actions)
        acts.set_valign(Gtk.Align.CENTER)
        line.append(acts)
        line.append(up)
        line.acts = acts
        return line

    def selected(self):
        row = self.list.get_selected_row()
        return row.item if row else None

    def paint_actions(self):
        """The selected row's buttons, on the row they act on."""
        if getattr(self, "acts_on", None) is not None:
            clear(self.acts_on)
        row = self.list.get_selected_row()
        self.acts_on = getattr(row.get_child(), "acts", None) if row else None
        i = self.selected()
        if not i or self.acts_on is None:
            return
        sure = self.armed and self.armed[0] == i["key"] and time.time() - self.armed[1] < 3
        kill = i["key"] in self.asked
        what = "Kill" if kill else "Stop"
        stop = button(f"Click again to {what.lower()}" if sure else what, lambda: self.stop(i), "flat",
                      "armed" if sure else "danger", tooltip="it was asked to stop and still listens: force it (d, twice)"
                      if kill else "d, twice")
        stop.set_sensitive(i["kind"] != "system")
        web = i["proto"] == "tcp"
        for b, on in ((button("Open", lambda: self.open_url(i), "primary", tooltip="Enter"), web),
                      (button("Copy URL", lambda: self.copy(i), "flat", tooltip="y"), web),
                      (button("Process", lambda: self.on_process(i["pid"]), "flat", tooltip="this process in Processes"),
                       bool(self.on_process and i["pid"])),
                      (stop, True)):
            b.set_focusable(False)
            b.set_visible(on)
            self.acts_on.append(b)

    # ---- actions ---------------------------------------------------------------------------------
    def url(self, i):
        return f"http://localhost:{i['port']}"

    def open_url(self, i):
        if i and i["proto"] == "tcp":
            subprocess.Popen(["xdg-open", self.url(i)], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.say(f"opened {self.url(i)}")

    def copy(self, i):
        self.window.get_clipboard().set(self.url(i))
        self.say(f"copied {self.url(i)}")

    def stop(self, i, force=False):
        """Twice within 3 s: a container is docker stopped, a process gets SIGTERM — its whole job when a
        shell started it as one (its own process group, not the shell's session). SIGKILL when it was asked
        before and still listens, or with force."""
        if i["kind"] == "system":
            return
        if not (self.armed and self.armed[0] == i["key"] and time.time() - self.armed[1] < 3):
            self.armed = (i["key"], time.time())
            self.say(f"press again to {'kill' if force or i['key'] in self.asked else 'stop'} {i['name']} on {i['port']}")
            GLib.timeout_add(3100, lambda: self.paint_actions() or False)
            return self.paint_actions()
        self.armed = None
        if i["kind"] == "docker":
            subprocess.Popen(["docker", "stop", i["container"]], stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
            self.docker_at = 0
            self.say(f"stopping {i['container']}…")
            return
        sig = signal.SIGKILL if force or i["key"] in self.asked else signal.SIGTERM
        try:
            pgid, sid = os.getpgid(i["pid"]), os.getsid(i["pid"])
            if pgid != sid and pgid != os.getpgid(0):
                os.killpg(pgid, sig)
            else:
                os.kill(i["pid"], sig)
            self.asked.add(i["key"])
            self.say(f"{'killed' if sig == signal.SIGKILL else 'asked'} {i['name']}"
                     f"{'' if sig == signal.SIGKILL else ' to stop'} (port {i['port']})")
        except OSError as e:
            self.say(f"couldn't stop it: {e.strerror}", "bad")
        if not self.embedded:   # System reads again by itself
            GLib.timeout_add(600, lambda: self.refresh() or False)

    def set_only(self, key):
        self.only = key
        self.paint()

    def set_sort(self, key):
        self.sort = key
        self.paint()
        self.list.grab_focus()

    def set_every(self, on):
        self.every = on
        self.paint()

    def set_query(self, text):
        self.query = text.strip()
        self.paint()

    def leave_text(self):
        self.list.grab_focus()

    def key(self, keyval, state):
        if self.typing():
            return False
        i = self.selected()
        if keyval in (Gdk.KEY_slash, Gdk.KEY_KP_Divide):
            self.search.grab_focus()
        elif keyval == Gdk.KEY_f:
            keys = [k for k, _ in FILTERS]
            self.set_only(keys[(keys.index(self.only) + 1) % len(keys)])
        elif keyval == Gdk.KEY_o and i:
            self.open_url(i)
        elif keyval == Gdk.KEY_y and i:
            self.copy(i)
        elif keyval == Gdk.KEY_a:
            self.all_check.set_active(not self.every)
        elif keyval in (Gdk.KEY_d, Gdk.KEY_D, Gdk.KEY_Delete) and i:
            self.stop(i, force=bool(state & Gdk.ModifierType.SHIFT_MASK))
        else:
            return False
        return True


def make():
    return Ports()


def main():
    run(make(), "panels.ports", (900, 640))


if __name__ == "__main__":
    main()
