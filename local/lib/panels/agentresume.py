# agentresume.py — /resume in the agentmux app (agentchat.AskCard): every conversation of the thread's folder, by day, with
# a search over their names and your first and last words in them. Claude Code's own list shows as many as its screen is
# tall, by names like "/clear (Branch 8)"; this one is read from its files (agentmux/oldthreads.py: resumable).
# Up / Down and Enter choose from the search box, Esc clears it, then closes the card.
import datetime, threading

import uikit
from gtkkit import Gdk, GLib, Gtk, box, clear, gliding, icon, label
import oldthreads

TALL = 380   # px: as tall as the list gets, then it scrolls


def day(ts):
    """The heading it stands under."""
    then, now = datetime.date.fromtimestamp(ts), datetime.date.today()
    n = (now - then).days
    return "Today" if n <= 0 else "Yesterday" if n == 1 else "Last 7 days" if n < 7 else "Last 30 days" if n < 30 else \
        then.strftime("%B" if then.year == now.year else "%B %Y")


def when(ts):
    then, n = datetime.datetime.fromtimestamp(ts), (datetime.date.today() - datetime.date.fromtimestamp(ts)).days
    clock = then.strftime("%I:%M %p").lstrip("0")
    return clock if n <= 1 else f"{then:%a} {clock}" if n < 7 else f"{then.day} {then:%b}"


def size(n):
    return f"{n / 1e6:.0f} MB" if n >= 999_500 else f"{max(1, round(n / 1000))} KB"


class Conversations(Gtk.Box):
    """pick(the conversation) once one is chosen; leave(): Esc in the empty search."""

    def __init__(self, thread, pick, leave):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["ask-resume"])
        self.pick, self.leave, self.all, self.rows, self.at, self.taken = pick, leave, [], [], 0, None
        self.entry = uikit.search("Search your conversations", self.find)
        self.entry.set_hexpand(True)
        self.entry.set_search_delay(60)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.entry.add_controller(keys)
        self.count = label("", "ask-count")
        self.list = box(True, 0)
        self.scroll = gliding(Gtk.ScrolledWindow(child=self.list, hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True,
                                                 max_content_height=TALL))
        self.append(box(False, 10, self.entry, self.count))
        self.append(self.scroll)
        self.list.append(label("Reading your conversations\u2026", "ask-long"))
        def read():
            try:
                got = oldthreads.resumable(thread)
            except Exception as e:   # (a file it can't make sense of: its own screen still has the list)
                print(f"agentresume: {e!r}", flush=True)
                got = None
            GLib.idle_add(self.show_all, got)
        threading.Thread(target=read, daemon=True).start()

    def show_all(self, got):
        self.all = got or []
        self.find(self.entry.get_text(), "Couldn't read them here: its screen has the list" if got is None else "No other conversation in this folder yet")
        return False

    def find(self, text, none="Nothing found"):
        words = text.lower().split()
        found = [c for c in self.all if all(w in c["words"] for w in words)]
        clear(self.list)
        self.rows, under = [], None
        for c in found:
            if day(c["used"]) != under:
                under = day(c["used"])
                self.list.append(label(under, "ask-resume-day"))
            self.list.append(self.row(c))
        if not found:
            self.list.append(label(none, "ask-long"))
        self.count.set_text(f"{len(found)} of {len(self.all)}" if words else str(len(self.all) or ""))
        self.scroll.get_vadjustment().set_value(0)
        self.point(0)

    def row(self, c):
        name = label(c["title"], "ask-option-label", ellipsize=True)
        name.set_hexpand(True)
        name.set_tooltip_text(c["title"])
        top = box(False, 10, name)
        if c["open"] is not None:
            top.append(label("Open" if c["open"] else "Open elsewhere", "ask-resume-open"))
        top.append(label(when(c["used"]), "ask-field"))
        said = c["last"] or c["asked"]
        under = label(f"You: {said}" if said and said != c["title"] else "Nothing more was said", "ask-field", ellipsize=True)
        under.set_hexpand(True)
        under.set_tooltip_text(said or None)
        b = Gtk.Button(child=box(True, 1, top, box(False, 10, under, label(size(c["size"]), "ask-field"))), css_classes=["flat", "ask-option"], focusable=False)
        b.connect("clicked", lambda _b: self.take(c, b))
        self.rows.append((c, b))
        return b

    def take(self, c, b):
        if self.taken:   # (once)
            return
        self.taken = b
        b.add_css_class("picked")
        self.list.add_css_class("ask-answering")
        self.entry.set_sensitive(False)
        self.pick(c)

    def point(self, n):
        self.at = max(0, min(n, len(self.rows) - 1))
        for i, (_c, b) in enumerate(self.rows):
            (b.add_css_class if i == self.at else b.remove_css_class)("at")
        if self.rows:
            ok, at = self.rows[self.at][1].compute_bounds(self.list)
            if ok:   # (the first with its heading)
                self.scroll.get_vadjustment().clamp_page(at.get_y() if self.at else 0, at.get_y() + at.get_height())

    def key(self, _c, keyval, _code, state):
        step = {Gdk.KEY_Up: -1, Gdk.KEY_Down: 1, Gdk.KEY_Page_Up: -7, Gdk.KEY_Page_Down: 7}.get(keyval)
        if step:
            self.point(self.at + step)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if self.rows:
                self.rows[self.at][1].emit("clicked")
            return True
        if keyval == Gdk.KEY_Escape and not self.entry.get_text():
            self.leave()
            return True
        return False
