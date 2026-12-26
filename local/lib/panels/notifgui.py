#!/usr/bin/env panel
# notifgui.py — the notification panel (GTK, Tokyo Night): the bell beside the clock, or Super + Ctrl + N.
# Running it again closes it. Opens in the middle, like every panel (modules/windowrules.lua).
#
# Every notification since the log began (config/hypr/scripts/notifications.py keeps it: swaync logs each one), by day,
# newest first: one row per thread (or per app and title) a day, its earlier ones behind "3 earlier"; the day's
# screenshots together, as pictures. A dot marks what came since the panel last opened. A click opens what it's
# about: the thread, the picture, else the app's window. At the top: all, agents or screenshots; Clear all. At the
# bottom: do not disturb, and what notifies at all (Settings: an app's; agentmux's settings: which agent events).
#
#   Enter  open the selected one     Delete  dismiss it (with its earlier ones)     Tab  all, agents, screenshots
#   Esc  close
import datetime, importlib.machinery, importlib.util, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import (GLib, Gdk, Gtk, View, box, button, fading_lines, hypr_query, hypr_socket, icon, label, rule_heading,
                    run, scrolled, switch, themelib)
from gi.repository import GdkPixbuf
from uikit import carded_rows, empty, segments
import folds, lib, notices, uiframe

_loader = importlib.machinery.SourceFileLoader("notifications", os.path.expanduser("~/.config/hypr/scripts/notifications.py"))
notes = importlib.util.module_from_spec(importlib.util.spec_from_loader("notifications", _loader))
_loader.exec_module(notes)

AGENTMUX = os.path.expanduser("~/.local/bin/agentmux")
IMAGES = os.path.join(os.path.dirname(os.path.abspath(__file__)), "imagegui.py")
# a glyph per app (the rest get the bell)
ICONS = {"agentmux": "\U000f06a9", "Spotify": "\U000f04c7", "codesync": "\U000f0167", "stacks": "\uf308", "devservers": "\uf233", "Google Chrome": "\uf268"}
KINDS = [("", "All"), ("agent", "Agents"), ("shot", "Screenshots")]
# a day's screenshots, whole (never cropped): how many across, each one's place, how many at first and with each "more"
SHOTS = {"": (3, (126, 78), 3), "shot": (2, (194, 116), 10)}

CSS = """
.notes-bar { padding: 4px 0 10px 0; }
.note { padding: 9px 12px; }
.note-lead { min-width: 32px; }
.note-icon { color: #6b8fe0; }
.note.urgent .note-icon, .note.urgent .note-summary { color: #f7768e; }
.note-summary { font-weight: 700; }
.note-body { color: #a9b1d6; }
.note-meta { color: #565f89; font-size: 9pt; }
.note-dot { min-width: 7px; min-height: 7px; border-radius: 99px; background: #6b8fe0; }
/* the × takes the time's place on the row you're at */
button.note-x { min-width: 22px; min-height: 22px; padding: 0; opacity: 0; }
row:hover button.note-x, row:selected button.note-x { opacity: 1; }
row:hover .note-when, row:selected .note-when { opacity: 0; }
button.note-more { padding: 0; min-height: 0; color: #6b8fe0; font-size: 9pt; font-weight: normal; background: none; }
button.note-shot { padding: 0; min-width: 0; min-height: 0; border: 1px solid #3b4261; background: #292e42; }
button.note-shot:hover { border-color: #6b8fe0; }
.notes-foot { padding: 8px 0 2px 0; }
.dnd-label { color: #a9b1d6; }
"""


def when(ts):
    """5m, 3h, or the time of day for older ones today; HH:MM on earlier days (the day is the heading)."""
    age = time.time() - ts
    if age < 60:
        return "now"
    if age < 3600:
        return f"{int(age // 60)}m"
    return datetime.datetime.fromtimestamp(ts).strftime("%H:%M")


def day(ts):
    d = datetime.date.fromtimestamp(ts)
    today = datetime.date.today()
    return "Today" if d == today else "Yesterday" if d == today - datetime.timedelta(days=1) else d.strftime("%a %d %b")


def agentmux_thread(item):
    """The agentmux thread a notification is about: kept with it; one from before that says it: "Claude Code · inkwell #2" -> "inkwell·2" (the
    project's folder name as agentmux names its sessions: lib.session_base)."""
    if item.get("thread"):
        return item["thread"]
    m = re.search(r"· (.+) #(\d+)$", item["summary"])
    if item["app"] != "agentmux" or not m:
        return None
    return re.sub(r"[.:]", "_", m[1]).lstrip("_") + "·" + m[2]


def read(item):
    """An entry as the panel shows it: kind (agent, shot, other), group (what it's folded with), head, sub, text. Those
    from before the popups said what happened first are put the same way."""
    head, body = item["summary"] or item["app"], item["body"]
    if item["app"] == "agentmux":
        thread = agentmux_thread(item)
        sub, _, text = body.partition("\n")
        old = re.search(r"^(.+?) · (.+) #\d+$", item["summary"])
        if old:
            what, _, title = sub.partition(" · ")
            where = old[2]
            head = {"Finished": f"{where} is done", "Agent exited": f"{where}: the agent quit", "Needs your input": f"{where} needs you"}.get(what)
            if not head:
                head, text = f"{where} needs you" if re.search("permission|approv", what, re.I) else f"{where} ran into an error", what
            sub = " · ".join(w for w in (old[1], notices.title_words(title)) if w)
        elif sub.endswith("…"):   # (a title cut short: what was typed to start the thread)
            sub = sub.partition(" · ")[0]
        if head.endswith(" is done"):
            text = notices.first_words(text)
        return {"kind": "agent", "group": ("agent", thread or head), "head": head, "sub": sub, "text": text}
    path = item.get("file") or (os.path.expanduser(body) if head.startswith("Screenshot") and body.startswith(("~/", "/")) else "")
    if path or head.startswith("Screenshot "):
        return {"kind": "shot", "group": ("shot",), "head": "Screenshot", "sub": "", "text": "", "file": path}
    return {"kind": "other", "group": (item["app"], head), "head": head, "sub": "" if item["app"] in ("notify-send", head) else item["app"], "text": body}


def project_of(thread, open_threads):
    """Its folder: the open thread's, else the one with that name in ~/code or your home."""
    if thread in open_threads:
        return open_threads[thread]
    name = thread.rsplit(lib.SEP, 1)[0]
    return next((p for p in (f"{lib.HOME}/code/{name}", f"{lib.HOME}/{name}") if os.path.isdir(p)), "")


def app_window(app):
    """The address of the app's most recently used window ("Google Chrome" -> class google-chrome), or None."""
    plain = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    found = [c for c in hypr_query("clients") or [] if plain(app) and plain(c.get("class", "")) == plain(app)]
    return min(found, key=lambda c: c["focusHistoryID"])["address"] if found else None


MODERN = True   # one layout in every style


class Notifications(View):
    title = "Notifications"
    icon = "\U000f009a"
    interval = 2.0
    hints = [("Enter", "open"), ("Delete", "dismiss"), ("Tab", "filter"), ("Esc", "close")]
    css = CSS

    def __init__(self):
        super().__init__()
        self.stamp = None
        data = notes.load()
        self.new_since = data.get("seen", 0)   # what's new is what came since the panel last opened
        self.items = []
        self.kind, self.unfolded = "", set()   # what's listed; the groups whose earlier ones show
        self.shots = {}   # day -> how many of its screenshots show
        self.pictures, self.waiting, self.loading = {}, [], 0   # a project's or a file's -> its texture; still to be read

    def build(self):
        self.picks = segments(KINDS, self.kind, self.show_kind)
        self.clear_all = button("Clear all", self.clear, "flat")
        gap = box(False, 0)
        gap.set_hexpand(True)
        toolbar = box(False, 10, self.picks, gap, self.clear_all, classes=("notes-bar",))
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.connect("row-activated", lambda _l, row: self.open(row.entries))
        page = box(True, 0, toolbar, scrolled(self.list))
        for edge in ("start", "end"):
            getattr(page, f"set_margin_{edge}")(16 if MODERN else 10)
        page.set_margin_top(8)
        self.dnd = switch(notes.silenced(), self.set_dnd)
        self.dnd.set_valign(Gtk.Align.CENTER)
        dnd = label("Do not disturb", "dnd-label")
        dnd.set_hexpand(True)
        for w in (self.dnd, dnd):
            w.set_tooltip_text("Nothing pops up; it's all still kept here (right-click the bell, or Super + Ctrl + ,)")
        page.append(box(False, 8, self.dnd, dnd, label("What notifies:", "dim"),
                        button("Apps", lambda: self.settings([os.path.expanduser("~/.local/lib/panels/settingsgui.py")]), "flat",
                               tooltip="Settings → Power & bar → Notifications: hide an app's notifications, corner, how long they stay"),
                        button("Agents", lambda: self.settings([AGENTMUX, "settings"]), "flat",
                               tooltip="agentmux's settings: needs you · finished · error · quit, each on or off"), classes=("notes-foot",)))
        self.fill()
        GLib.idle_add(lambda: notes.seen() or False)   # opened: everything here has been seen
        return page

    def refresh(self):
        self.fill()
        if self.dnd.get_active() != notes.silenced():   # changed elsewhere (the bell, the key)
            self.dnd.quiet = True
            self.dnd.set_active(notes.silenced())
            self.dnd.quiet = False

    def fill(self):
        try:
            stamp = os.stat(notes.LOG).st_mtime
        except OSError:
            stamp = 0
        if stamp == self.stamp and self.list.get_first_child() is not None:
            return
        self.stamp = stamp
        self.items = list(reversed(notes.load()["items"]))
        kept = self.list.get_selected_row()
        kept = kept.entries[0]["time"] if kept and kept.entries else None
        while (row := self.list.get_first_child()) is not None:
            self.list.remove(row)
        self.waiting = []
        n_new = sum(1 for i in self.items if i["time"] > self.new_since)
        self.set_subtitle(" · ".join((["silenced"] if notes.silenced() else []) + ([f"{n_new} new"] if n_new else [])))
        self.clear_all.set_visible(bool(self.items))
        days = {}   # day -> {group -> its entries}, both newest first
        for item in self.items:
            said = read(item)
            if not self.kind or said["kind"] == self.kind:
                days.setdefault(day(item["time"]), {}).setdefault(said["group"], []).append({**item, "said": said})
        if not days:
            row = Gtk.ListBoxRow(activatable=False, selectable=False)
            row.entries = None
            row.set_child(empty("\uf0f3", "All caught up", "What apps and agents tell you is kept here.") if not self.items else
                          empty("\uf0f3", "None from agents" if self.kind == "agent" else "No screenshots", "The rest is under All."))
            self.list.append(row)
            return
        for n, (name, groups) in enumerate(days.items()):
            head = Gtk.ListBoxRow(activatable=False, selectable=False)
            head.entries = None
            heading = rule_heading(name)
            heading.set_margin_top(12 if n else 4)   # air above all but the first
            head.set_child(heading)
            self.list.append(head)
            for group, entries in groups.items():
                if group == ("shot",):
                    self.list.append(self.shots_row(name, entries))
                    continue
                key = (name, group)
                shown = entries if key in self.unfolded else entries[:1]
                for i, e in enumerate(shown):
                    self.list.append(self.row([e] if len(shown) > 1 else entries, key if not i and len(entries) > 1 else None, len(entries) - 1))
        carded_rows(self.list)
        for row in self.list:
            if kept and row.entries and any(e["time"] == kept for e in row.entries):
                self.list.select_row(row)
                break
        self.start_loading()

    def start_loading(self):
        if self.waiting and not self.loading:
            self.loading = GLib.idle_add(self.load_next, priority=GLib.PRIORITY_LOW)

    def framed_row(self, lead, title, entries, *under):
        """A row: what's at its left, its title with the time at the end (the × in its place on the row you're at)."""
        new = any(e["time"] > self.new_since for e in entries)
        lead_box = Gtk.CenterBox(center_widget=lead, css_classes=["note-lead"], valign=Gtk.Align.START)
        close = button("×", lambda: self.dismiss(entries), "flat", "note-x",
                       tooltip=f"Dismiss these {len(entries)} (Delete)" if len(entries) > 1 else "Dismiss (Delete)")
        close.set_halign(Gtk.Align.END)
        close.set_valign(Gtk.Align.CENTER)
        close.set_focusable(False)
        at = label(when(entries[0]["time"]), "note-meta", "note-when", xalign=1.0)
        at.set_size_request(38, -1)
        end = Gtk.Overlay(child=at, valign=Gtk.Align.CENTER)
        end.add_overlay(close)
        name = label(title, "note-summary", ellipsize=True)
        name.set_hexpand(False)
        dot = box(False, 0, classes=("note-dot",) if new else ())
        dot.set_valign(Gtk.Align.CENTER)
        gap = box(False, 0)
        gap.set_hexpand(True)
        text = box(True, 2, box(False, 8, name, dot, gap, end), *under)
        text.set_hexpand(True)
        row = Gtk.ListBoxRow(child=box(False, 12, lead_box, text,
                                       classes=("note", *(["urgent"] if entries[0].get("urgency") == "critical" else []))))
        row.entries = entries
        return row

    def row(self, entries, fold=None, earlier=0):
        e, said = entries[0], entries[0]["said"]
        lead = icon(ICONS.get(e["app"], "\U000f009a"), "note-icon", size=20)
        under = [label(said["sub"], "note-meta", "note-sub", ellipsize=True)] if said["sub"] else []
        if said["text"]:
            under.append(fading_lines(said["text"], 3, "note-body"))
        if fold:
            more = button("Show less" if fold in self.unfolded else f"{earlier} earlier", lambda: self.fold(fold, more), "flat", "note-more")
            more.set_halign(Gtk.Align.START)
            more.set_focusable(False)
            under.append(more)
        row = self.framed_row(lead, said["head"], entries, *under)
        thread = agentmux_thread(e)
        if thread:
            harness = next((h for h, n in ((h, n[0]) for h, n in lib.HARNESSES.items()) if said["sub"].startswith(n)), "claude")
            self.waiting.append((("project", thread, harness), row.get_child().get_first_child()))
        return row

    def shots_row(self, name, entries):
        """A day's screenshots: the newest as pictures, each opened by a click; the rest behind "more" (under All it goes to
        Screenshots, there it adds the next ones below)."""
        across, size, step = SHOTS[self.kind if self.kind == "shot" else ""]
        there = [e for e in entries if e["said"]["file"] and os.path.isfile(e["said"]["file"])]
        n = len(there or entries)
        row = self.framed_row(icon("\uf030", "note-icon", size=20), f"{n} screenshots" if n > 1 else "Screenshot", entries,
                              *([] if there else [label("No longer there", "note-meta")]))
        if not there:
            return row
        head = row.get_child()   # the pictures go under the whole of it, not beside its icon
        head.remove_css_class("note")
        row.set_child(None)
        grid = Gtk.Grid(column_spacing=8, row_spacing=8, column_homogeneous=True)
        more = button("", lambda: on_more(), "flat", "note-more")
        more.set_halign(Gtk.Align.START)
        more.set_focusable(False)
        shown = 0

        def add(upto):
            nonlocal shown
            for i, e in enumerate(there[shown:upto], shown):
                grid.attach(self.shot(e, size), i % across, i // across, 1, 1)
            shown = max(shown, min(upto, len(there)))
            left = len(there) - shown
            more.set_label(f"{left} more" if self.kind != "shot" else f"Show {min(step, left)} more of {left}")
            more.set_visible(left > 0)

        def on_more():
            if self.kind != "shot":
                return list(self.picks)[[k for k, _ in KINDS].index("shot")].set_active(True)   # → show_kind
            self.shots[name] = shown + step
            add(self.shots[name])
            self.start_loading()

        add(self.shots.get(name, step) if self.kind == "shot" else step)
        row.set_child(box(True, 8, head, grid, more, classes=("note",)))
        return row

    def shot(self, e, size):
        """One picture in its place; under Screenshots with its time."""
        path = e["said"]["file"]
        b = Gtk.Button(css_classes=["flat", "note-shot"], tooltip_text=f"{os.path.basename(path)} · {when(e['time'])}", focusable=False,
                       overflow=Gtk.Overflow.HIDDEN, child=box(False, 0))
        b.get_child().set_size_request(*size)
        b.connect("clicked", lambda _b: self.picture(path))
        self.waiting.append((("shot", path, size), b))
        return box(True, 2, b, label(when(e["time"]), "note-meta")) if self.kind == "shot" else b

    def load_next(self):
        """The pictures, one between two frames: the list is there at once."""
        if not self.waiting:
            self.loading = 0
            return False
        what, holder = self.waiting.pop(0)
        if what not in self.pictures:
            try:
                self.pictures[what] = self.load(what)
            except Exception:   # (unreadable: its icon stays)
                self.pictures[what] = None
        tex = self.pictures[what]
        if tex and what[0] == "project":
            holder.set_center_widget(Gtk.Image(paintable=tex, pixel_size=32) if isinstance(tex, Gdk.Texture) else uiframe.mark(tex, "small"))
        elif tex:
            pic = Gtk.Picture(paintable=tex, content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True, can_target=False)
            pic.set_size_request(*what[2])
            holder.set_child(pic)
        return True

    def load(self, what):
        if what[0] == "shot":
            _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(what[1])
            k = min(1, what[2][0] / w, what[2][1] / h)   # whole, and a small one at its own size
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(what[1], max(1, int(w * k)), max(1, int(h * k)), False)
            return Gdk.Texture.new_for_pixbuf(pix)
        if not hasattr(self, "threads"):
            self.threads = {t["name"]: t["project"] for t in lib.threads()}
        path = project_of(what[1], self.threads)
        file = notices.picture(path, what[2]) if path else None
        return Gdk.Texture.new_from_filename(file) if file else None

    def show_kind(self, kind):
        self.kind, self.stamp, self.shots = kind, None, {}
        self.fill()

    def fold(self, key, more):
        self.unfolded ^= {key}
        self.stamp = None
        folds.fold(more.get_ancestor(Gtk.ListBoxRow), self.fill, key)

    # ---- acting ----
    def picture(self, path):
        subprocess.Popen([IMAGES, path], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()

    def open(self, entries):
        """What the notification is about: an agentmux thread, else the window of the app that sent it (its own
        action and buttons are on the popup only: swaync runs those for the newest one, not for any one)."""
        if not entries:
            return
        item = entries[0]
        if item["said"]["kind"] == "shot":
            path = next((e["said"]["file"] for e in entries if os.path.isfile(e["said"]["file"])), None)
            return self.picture(path) if path else self.say("That picture is gone", "bad")
        thread = agentmux_thread(item)
        if thread:
            subprocess.Popen([AGENTMUX, "bring-up", thread], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif (window := app_window(item["app"])):
            hypr_socket(f'dispatch hl.dsp.focus({{ window = "address:{window}" }})')
        else:
            self.say("Nothing to open: it was only a message")
            return
        self.close()

    def dismiss(self, entries):
        notes.dismiss(*(e["time"] for e in entries))
        self.fill()

    def clear(self):
        notes.clear()
        self.fill()

    def set_dnd(self, on):
        notes.dnd("on" if on else "off")
        self.fill_later()

    def fill_later(self):
        self.stamp = None
        GLib.timeout_add(300, lambda: self.fill() or False)

    def settings(self, cmd):
        subprocess.Popen(cmd, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()

    def key(self, keyval, state):
        row = self.list.get_selected_row()
        if keyval in (Gdk.KEY_Delete, Gdk.KEY_BackSpace) and row is not None and row.entries:
            self.dismiss(row.entries)
            return True
        if keyval == Gdk.KEY_Tab:
            kinds = [k for k, _ in KINDS]
            list(self.picks)[(kinds.index(self.kind) + 1) % len(kinds)].set_active(True)   # → show_kind
            return True
        return False


def make():
    return Notifications()


def main():
    run(make(), "panels.notifications", (460, 620))


if __name__ == "__main__":
    main()
