#!/usr/bin/env panel
# updatesgui.py — Updates (Super + Ctrl + U): what pacman and paru would update, what to watch out for, and
# the snapshots to go back to. Running it again closes it.
#
#   Updates    the repo packages (checkupdates: a copy of the package lists, nothing locked) and the AUR
#              ones (paru -Qua); the ones worth a look first, in amber with why (the kernel, the graphics
#              stack, Hyprland, the core, Python's version…); Arch's news since the last full upgrade above
#              (a manual intervention is announced there). Update all runs `paru -Syu` in a tmux session of
#              its own (`tmux -L update`), shown in the terminal popup (termgui.py) where sudo asks for the
#              password: closing the popup only detaches it, and Super + Ctrl + U while it runs shows it again.
#   Snapshots  snap-pac takes a snapshot of / before and after every pacman run, and grub-btrfs lists them
#              in the boot menu: boot one from GRUB's “Arch Linux snapshots” submenu, then make it stay with
#              btrfs-assistant (Restore). Listing them needs system/root-setup.sh's snapper step once.
#
# Nothing runs in the background: the lists are made when the panel opens (F5 again).
import datetime, json, os, re, subprocess, sys, threading, time
import xml.etree.ElementTree as ET
from urllib.request import urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, label, rule_heading, run, scrolled, themelib
from uikit import empty, loading

MODERN = themelib.style() != themelib.TERMINAL

TERM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "termgui.py")
NEWS = "https://archlinux.org/feeds/news/"
PACMAN_LOG = "/var/log/pacman.log"
# the update's own tmux server: no user config (a bare terminal, no status line), scrolling with the wheel
TMUX = ["tmux", "-L", "update", "-f", "/dev/null"]
# packages worth a look before updating: (name pattern, why)
WATCH = [(r"linux(-cachyos)?(-lts)?(-headers)?", "the kernel: in use after a reboot (the LTS one stays bootable)"),
         (r"nvidia.*", "the graphics driver: reboot after"),
         (r"(lib32-)?(mesa|vulkan-.+)", "the graphics stack: reboot after if the screen misbehaves"),
         (r"hyprland|aquamarine|hypr(utils|lang|graphics|cursor|wayland-scanner)|xdg-desktop-portal-hyprland",
          "Hyprland: a new version can change the config's syntax (hyprctl configerrors after, then log out and in)"),
         (r"systemd|glibc|gcc-libs|openssl", "the core system: reboot after"),
         (r"grub|mkinitcpio|limine|dracut", "the boot loader / initramfs"),
         (r"gtk4|glib2|python-gobject|webkitgtk.*|vte4", "the panels run on it: reopen them after"),
         (r"tmux", "agentmux runs on it: agentmux reload after"),
         (r"waybar", "the bar: systemctl --user restart waybar after"),
         (r"docker|containerd", "Docker: the containers restart")]

CSS = """
.upd-page { padding: 14px 22px; }
.upd-ver { color: #565f89; }
.upd-new { color: #c0caf5; }
.upd-why { color: #e0af68; margin-top: 10px; }
.upd-why.first { margin-top: 0; }
.upd-aur { color: #bb9af7; }
.news { padding: 8px 12px; border: 1px solid alpha(#e0af68, .7); }
.news-title { color: #e0af68; font-weight: 700; }
.snap-list > row { padding: 5px 12px; }
.snap-num { color: #565f89; }
.upd-tools { padding: 6px 0; }
.upd-tools button { min-height: 0; padding: 4px 12px; }
.upd-bar { border-bottom: 1px solid alpha(#c0caf5, .07); padding-right: 22px; }
.upd-bar .tabs { border-bottom: none; }
.upd-failed { padding: 8px 12px; border: 1px solid alpha(#f7768e, .7); }
"""


def last_upgrade():
    """When the last full upgrade (pacman -Syu) started, as a datetime, or None."""
    try:
        with open(PACMAN_LOG, errors="replace") as f:
            stamps = [l[1:25] for l in f if "starting full system upgrade" in l]
        return datetime.datetime.fromisoformat(stamps[-1]) if stamps else None
    except (OSError, ValueError):
        return None


def pending():
    """([(name, old, new, aur)], [what couldn't be asked]) from checkupdates (repos) and paru -Qua (AUR)."""
    out, failed = [], []
    for cmd, aur in ((["checkupdates"], False), (["paru", "-Qua"], True)):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        except (OSError, subprocess.TimeoutExpired):
            failed.append("the AUR" if aur else "pacman's repos")
            continue
        text = r.stdout
        # checkupdates ends with 2 when there's nothing to update, 1 when it failed (offline, another check running);
        # paru -Qua with 1 for nothing, so only its error says it failed
        if (r.returncode == 1 and not aur) or (aur and r.returncode and "error" in r.stderr.lower()):
            failed.append("the AUR" if aur else "pacman's repos")
        for line in text.splitlines():
            m = re.match(r"(\S+) (\S+) -> (\S+)", line)
            if m:
                out.append((m.group(1), m.group(2), m.group(3), aur))
    return out, failed


def why(name, old, new):
    """Why a package is worth a look, or ""."""
    if name == "python":
        mm = lambda v: ".".join(v.split(".")[:2])
        return f"Python {mm(old)} → {mm(new)}: what pip installed for {mm(old)} won't load" if mm(old) != mm(new) else ""
    return next((reason for pat, reason in WATCH if re.fullmatch(pat, name)), "")


def news():
    """[(title, link, datetime)] of Arch's news feed, newest first ([] offline)."""
    try:
        root = ET.fromstring(urlopen(NEWS, timeout=10).read())
    except Exception:
        return []
    items = []
    for it in root.iter("item"):
        try:
            when = datetime.datetime.strptime(it.findtext("pubDate"), "%a, %d %b %Y %H:%M:%S %z")
        except (TypeError, ValueError):
            continue
        items.append((it.findtext("title") or "", it.findtext("link") or "", when))
    return items


def snapshots():
    """(rows, problem): snapper's root snapshots newest first, a pre / post pair as one row: {number, pre,
    date, what}; problem when the user can't list them (snapper's ALLOW_USERS)."""
    try:
        r = subprocess.run(["snapper", "--jsonout", "-c", "root", "list"], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired):
        return [], "snapper isn't installed"
    if r.returncode:
        return [], "Run system/root-setup.sh once (pkexec) to let you list them: " + (r.stderr or r.stdout).strip()
    snaps = json.loads(r.stdout or "{}").get("root", [])
    pre = {s["number"]: s for s in snaps if s.get("type") == "pre"}
    rows, paired = [], set()
    for s in snaps:
        if s["number"] == 0:
            continue
        if s.get("type") == "post" and s.get("pre-number") in pre:
            p = pre[s["pre-number"]]
            paired.add(p["number"])
            rows.append({"number": f"{p['number']}–{s['number']}", "date": s.get("date", ""),
                         "what": p.get("description") or s.get("description") or ""})
        elif s.get("type") != "pre":
            rows.append({"number": str(s["number"]), "date": s.get("date", ""), "what": s.get("description", "")})
    rows += [{"number": str(n), "date": p.get("date", ""), "what": (p.get("description") or "") + " (no after)"}
             for n, p in pre.items() if n not in paired]
    return sorted(rows, key=lambda r: r["date"], reverse=True), ""


class Updates(View):
    title, subtitle = "Updates", "pacman, paru, snapshots"
    icon = "\U000f06b0"   # nf-md-update
    interval = 0
    css = CSS
    hints = [("Tab", "updates / snapshots"), ("u", "update all"), ("F5", "check again"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.tab = "updates"
        self.updates, self.items, self.problem = None, [], ""

    def build(self):
        self.tabs = {}
        bar = box(False, 0, classes=("tabs",))
        for key, text in (("updates", "Updates"), ("snapshots", "Snapshots")):
            b = button(text, lambda key=key: self.switch(key), "tab")
            b.set_focusable(False)
            self.tabs[key] = b
            bar.append(b)
        self.stack = Gtk.Stack(vexpand=True)
        self.upd_page = box(True, 8, classes=("upd-page",))
        self.snap_page = box(True, 8, classes=("upd-page",))
        self.stack.add_named(scrolled(self.upd_page), "updates")
        self.stack.add_named(scrolled(self.snap_page), "snapshots")
        # one line over the lists: the tabs, and what can be done with the one shown
        bar.set_hexpand(True)
        self.actions = box(False, 8, classes=("upd-tools",))
        self.actions.set_valign(Gtk.Align.CENTER)
        page = box(True, 0, box(False, 0, bar, self.actions, classes=("upd-bar",)), self.stack)
        self.switch("updates")
        self.check()
        return page

    def switch(self, tab):
        self.tab = tab
        self.stack.set_visible_child_name(tab)
        for k, b in self.tabs.items():
            (b.add_css_class if k == tab else b.remove_css_class)("on")
        self.paint_actions()

    # ---- checking ----------------------------------------------------------------------------------
    def check(self):
        self.updates = None
        clear(self.upd_page)
        # Modern: the shared waiting state (a spinner and its words in the middle), not a line of text
        self.upd_page.append(loading("Checking pacman and the AUR") if MODERN else label("checking pacman and the AUR…", "dim"))
        clear(self.snap_page)
        self.snap_page.append(loading("Reading the snapshots") if MODERN else label("reading the snapshots…", "dim"))
        self.set_subtitle("checking…")
        self.paint_actions()

        def work():
            got = (pending(), news(), last_upgrade(), snapshots())
            GLib.idle_add(self.checked, *got)
        threading.Thread(target=work, daemon=True).start()

    def checked(self, asked, items, last, snaps):
        self.updates, failed = asked
        self.paint_updates(self.updates, items, last, failed)
        self.paint_snapshots(*snaps)
        self.paint_actions()
        return False

    # ---- drawing -----------------------------------------------------------------------------------
    def paint_updates(self, updates, items, last, failed):
        clear(self.upd_page)
        if failed:   # a list that isn't whole must say so: it read "up to date" offline
            words = label(f"Couldn't check {' or '.join(failed)}: this list isn't complete.", "red", wrap=True)
            words.set_hexpand(True)
            self.upd_page.append(box(False, 12, words, button("Try again", self.check), classes=("upd-failed",)))
        since = (datetime.datetime.now(datetime.timezone.utc) - last).days if last else None
        watch = [(u, why(*u[:3])) for u in updates]
        flagged = [(u, w) for u, w in watch if w]
        n = f"{len(updates)} update{'s' * (len(updates) != 1)}"
        self.set_subtitle(("couldn't check everything" if failed else f"{n} · {len(flagged)} to watch") +
                          (f" · last full upgrade {since} days ago" if since is not None else ""))
        fresh = [n for n in items if last and n[2] > last] if last else items[:3]
        for title, link, when in fresh[:4]:
            t = label(title, "news-title", wrap=True)
            more = button("Read", lambda link=link: self.open(link), "flat")
            self.upd_page.append(box(True, 2, box(False, 8, t, more), label(f"Arch news · {when:%d %b %Y}", "dim"),
                                     classes=("news",)))
            t.set_hexpand(True)
        if not updates:
            if not failed:
                self.upd_page.append(empty("\uf00c", "Everything is up to date"))
            return
        # both lists' columns line up: one size group per column
        self.cols = [Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in range(2)]
        if flagged:
            self.upd_page.append(rule_heading("Worth a look", f"{len(flagged)} · what to do after", spaced=True))
            groups = {}
            for u, w in flagged:   # one line of advice over all the packages it's about (the kernel's four)
                groups.setdefault(w, []).append(u)
            for i, (reason, us) in enumerate(groups.items()):
                self.upd_page.append(label(reason, "upd-why", *(("first",) if i == 0 else ()), wrap=True))
                self.upd_page.append(self.package_list(us))
        rest = [u for u, w in watch if not w]
        if rest:
            self.upd_page.append(rule_heading("The rest" if flagged else "Packages", f"{len(rest)} · nothing to do", spaced=bool(flagged)))
            self.upd_page.append(self.short_list(rest))

    def package_list(self, rows):
        """name, old → new (AUR), in columns."""
        grid = Gtk.Grid(column_spacing=14, row_spacing=3)
        for i, (name, old, new, aur) in enumerate(rows):
            n, o = label(name, ellipsize=True), label(old, "upd-ver")
            n.set_hexpand(False)
            n.set_size_request(280, -1)
            self.cols[0].add_widget(n)
            self.cols[1].add_widget(o)
            for c, w in enumerate((n, o, label("→", "upd-ver"), label(new, "upd-new"))):
                grid.attach(w, c, i, 1, 1)
            if aur:
                grid.attach(label("AUR", "upd-aur"), 4, i, 1, 1)
        return grid

    def short_list(self, rows):
        """Name and new version (the old one in its tooltip), in two columns: a full upgrade is hundreds of them."""
        grid = Gtk.Grid(column_spacing=32, row_spacing=3, column_homogeneous=True)
        half = (len(rows) + 1) // 2 if len(rows) > 6 else len(rows)
        for i, (name, old, new, aur) in enumerate(rows):
            n = label(name, ellipsize=True)
            n.set_hexpand(True)
            v = label(new, "upd-new" if not MODERN else "upd-ver", xalign=1.0)
            line = box(False, 10, n, *([label("AUR", "upd-aur")] if aur else []), v)
            line.set_tooltip_text(f"{name}\n{old} → {new}")
            grid.attach(line, i // half, i % half, 1, 1)
        if half == len(rows):   # a few: half the width, not a version at the far end of the window
            grid.attach(Gtk.Box(), 1, 0, 1, 1)
        return grid

    def paint_snapshots(self, rows, problem):
        clear(self.snap_page)
        if problem:
            self.snap_page.append(label(problem, "upd-why", wrap=True))
            return
        lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        lst.add_css_class("snap-list")
        cols = [Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL) for _ in range(2)]
        for r in rows[:60]:
            num, date = label(r["number"], "snap-num", "numbers"), label(r["date"][:16], "dim", "numbers")
            cols[0].add_widget(num)
            cols[1].add_widget(date)
            lst.append(Gtk.ListBoxRow(child=box(False, 16, num, date, label(r["what"], ellipsize=True)), activatable=False))
        self.snap_page.append(rule_heading("Going back after a bad update"))
        steps = box(True, 4)
        for i, step in enumerate((
                "Reboot, pick “Arch Linux snapshots” in GRUB and boot the one from before the update. It's read-only: "
                "a look whether it works.",
                "Open btrfs-assistant → Snapper, Restore that snapshot, and reboot."), 1):
            text = label(step, wrap=True)
            text.set_hexpand(True)
            n = label(f"{i}", "dim", "numbers")
            n.set_valign(Gtk.Align.START)
            steps.append(box(False, 12, n, text))
        steps.append(label("Only the system goes back: your home folder isn't in the snapshots.", "dim", wrap=True))
        self.snap_page.append(steps)
        self.snap_page.append(rule_heading("Snapshots", f"{len(rows)} · before and after every pacman run", spaced=True))
        self.snap_page.append(lst)

    def paint_actions(self):
        clear(self.actions)
        self.actions.append(button("Check again", self.check, "flat", tooltip="F5"))
        if self.tab == "updates":
            up = button("Update all", self.update_all, "primary", tooltip="u: paru -Syu in a terminal popup")
            up.set_sensitive(bool(self.updates))
            self.actions.append(up)
        else:
            self.actions.append(button("Open btrfs-assistant", self.open_assistant, "primary",
                                       tooltip="browse and restore snapshots (asks for your password)"))

    # ---- actions -----------------------------------------------------------------------------------
    def open(self, link):
        subprocess.Popen(["xdg-open", link], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def update_all(self):
        """paru -Syu in its tmux session (sudo asks there), shown in the terminal popup; this panel closes so
        it's the one on screen. Already running: just shows it."""
        if not self.updates and not updating():
            return
        if not updating():
            script = ('printf "\\033[38;2;107;143;224mupdate\\033[0m \\033[2m%s\\033[0m\\n\\n" '
                      '"closing this window doesn\'t stop it: Super + Ctrl + U shows it again · snapshots before and '
                      'after: Super + Ctrl + U → Snapshots"; paru -Syu; s=$?; '
                      'printf "\\n\\033[2m── done (%s) · then: hyprctl configerrors, and reboot if the kernel or '
                      'drivers changed · Enter to close ──\\033[0m" $s; read _')
            subprocess.run(TMUX + ["new-session", "-d", "-s", "update", "-x", "140", "-y", "40", "sh", "-c", script,
                                   ";", "set", "-g", "status", "off", ";", "set", "-g", "mouse", "on",
                                   ";", "set", "-g", "history-limit", "20000", ";", "set", "-sg", "escape-time", "0",
                                   ";", "set", "-g", "default-terminal", "tmux-256color"])
        show_update()
        self.close()

    def open_assistant(self):
        subprocess.Popen(["uwsm", "app", "--", "btrfs-assistant-launcher"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()

    def key(self, keyval, state):
        if keyval == Gdk.KEY_Tab:
            self.switch("snapshots" if self.tab == "updates" else "updates")
        elif keyval == Gdk.KEY_F5:
            self.check()
        elif keyval == Gdk.KEY_u and self.tab == "updates":
            self.update_all()
        else:
            return False
        return True


def updating():
    """An update started from here still runs (its tmux session is there, the popup closed or not)."""
    return subprocess.run(TMUX + ["has-session", "-t", "update"], stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL).returncode == 0


def show_update():
    """The update's terminal popup, attached to its session where it was left."""
    subprocess.Popen(["uwsm", "app", "--", sys.executable, TERM, "update", "--", *TMUX, "attach", "-t", "update"],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make():
    return Updates()


def main():
    if updating():   # Super + Ctrl + U during an update: back to it, not the list
        return show_update()
    run(make(), "panels.updates", (900, 640))


if __name__ == "__main__":
    main()
