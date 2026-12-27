# agentfind.py — Ctrl+F in the agentmux app (agentsgui.py): words found in the thread shown, in what you and the agent
# said (not in its steps). Enter goes to the match before, Shift+Enter to the next, Esc closes.
#
# The window has a thread's newest items only. The older ones are asked of agentmuxd in pieces while the bar is open, and
# kept as they came: they're searched as text, and get their rows only when a match among them is gone to. The matches are
# looked for in the rows as those are drawn (agentchat.Column), so a long thread costs no more than what's in view.
import re

import agentchat
from gtkkit import Gdk, GLib, Gtk, box, button, icon, label

PIECE = 150    # older items asked for at a time: a few ms to read, for agentmuxd and here
OVER = 12      # items put over the match gone to, so it isn't the first there is
SETTLE = 300   # ms after a key before a match without its row yet is fetched: the next letter may find a nearer one
LINK = re.compile(r"\]\([^)\s]*\)|[*`\[]|~~")


def said(item):
    """An item's words as they're read (about: without Markdown's marks), folded for the search; "" for a step."""
    if item["kind"] not in ("user", "text"):
        return ""
    text = item.get("text") or ""
    return " ".join(LINK.sub("", agentchat.IMAGE.sub("", text) if item["kind"] == "user" else text).split()).lower()


class Find(Gtk.Box):
    def __init__(self, view):
        super().__init__(spacing=4, css_classes=["am-find-bar"], visible=False)
        self.view = view
        self.entry = Gtk.Entry(placeholder_text="Find in this conversation", width_chars=26)
        self.entry.set_hexpand(True)
        self.count = label("", "am-find-count", xalign=1.0)
        self.append(icon("\uf002", size=14))
        self.append(self.entry)
        self.append(self.count)
        for text, glyph, fn in (("The one before (Enter)", "\uf077", lambda: self.step(-1)), ("The next one (Shift+Enter)", "\uf078", lambda: self.step(1)),
                                ("Close (Esc)", "\uf00d", self.close)):
            self.append(button("", fn, "flat", "am-more", tooltip=text, icon=glyph))
        self.entry.connect("changed", lambda *_: self.search(True))
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        self.entry.add_controller(keys)
        self.wait = self.tick = self.late = 0
        self.forget()

    def forget(self):
        self.old = {}          # the items older than the window's, by id
        self.asked = None      # (first, before) of the piece on its way
        self.words = {}        # id -> (its item, its words): an answer still being written is another item each time
        self.hits, self.at, self.nth = [], None, 0   # the messages with a match, oldest first; the id gone to, which of its matches
        self.stop()

    def stop(self):
        """Whatever it was on its way to."""
        if self.wait:
            GLib.source_remove(self.wait)
        if self.late:
            GLib.source_remove(self.late)
        if self.tick:
            self.view.chat.remove_tick_callback(self.tick)
        self.wait = self.tick = self.late = 0

    # ---- open, shut ----
    def open(self):
        if not self.get_visible():
            self.set_visible(True)
            self.forget()
            self.ask()
            self.search(True)
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def close(self, focus=True):
        if self.get_visible():
            self.set_visible(False)
            self.forget()
            self.view.chat.find(None)
            if focus:
                self.view.text.grab_focus()

    def again(self):
        """The thread came anew (it went back to an earlier message): so does all this."""
        if self.get_visible():
            self.forget()
            self.ask()
            self.search(True)

    def key(self, _c, keyval, _code, state):
        if keyval == Gdk.KEY_Escape:
            self.close()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.step(1 if state & Gdk.ModifierType.SHIFT_MASK else -1)
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and not state & Gdk.ModifierType.ALT_MASK:
            self.step(-1 if keyval == Gdk.KEY_Up else 1)
        else:
            return False
        return True

    # ---- the older items ----
    def ask(self):
        before = min(self.old, default=self.view.first)
        self.asked = (max(0, before - PIECE), before) if before > 0 else None
        if self.asked:
            self.view.send({"op": "earlier", "thread": self.view.current, "before": before, "count": PIECE})

    def takes(self, first, items):
        """A piece this asked for (not Show earlier's)?"""
        if (first, first + len(items)) != self.asked or not items:
            return False
        self.old.update((i["id"], i) for i in items)
        self.ask()
        self.search()
        return True

    def keep(self, items):
        """The window lets go of its oldest."""
        if self.get_visible():
            self.old.update((i["id"], i) for i in items)

    def changed(self):
        """More was said meanwhile."""
        if self.get_visible() and not self.late:
            def now():
                self.late = 0
                self.search()
                return False
            self.late = GLib.timeout_add(400, now)

    # ---- the search ----
    def search(self, typed=False):
        """typed: it goes to a match; else (more has come) only the count is new, unless it has none yet."""
        words = " ".join(self.entry.get_text().split())
        low, first = words.lower(), self.view.first
        ids = []
        if low:
            for items in (sorted(i for i in self.old if i < first), self.view.all_items):
                for item in items:
                    item = self.old[item] if isinstance(item, int) else item
                    had = self.words.get(item["id"])
                    if not had or had[0] is not item:
                        had = self.words[item["id"]] = item, said(item)
                    if low in had[1]:
                        ids.append(item["id"])
        self.hits = ids
        if typed:
            self.stop()
            self.view.chat.find(re.compile(r"\s+".join(map(re.escape, words.split())), re.I) if words else None)
        if ids and (typed or self.at is None):
            self.go(self.at if self.at in ids else self.nearest(), None)
        elif not ids:
            self.at = None
        self.paint()

    def nearest(self):
        """The newest match that isn't under what's in view, else the oldest there is under it. At the chat's end (or on its
        way there: a thread just opened), the newest of all."""
        if self.view.stick:
            return self.hits[-1]
        adj, chat = self.view.chat_scroll.get_vadjustment(), self.view.chat
        foot, under = adj.get_value() + adj.get_page_size(), None
        for i in reversed(self.hits):
            w = self.view.items.get(i)
            ok, at = w.compute_bounds(chat) if w else (False, None)
            if not ok:   # no row yet: one that has its row is nearer
                return i if under is None else under
            if at.get_y() < foot:
                return i
            under = i
        return under

    def paint(self):
        """1 is the newest. While older ones are still coming the number may grow."""
        n, more = len(self.hits), "+" if self.asked else ""
        self.count.set_text("" if not self.entry.get_text().strip() else
                            f"{n - self.hits.index(self.at)}/{n}{more}" if self.at in self.hits else "\u2026" if more else "None")
        self.count.set_tooltip_text(f"In {n} message{'s' * (n != 1)}, the newest first" if n else None)

    # ---- going there ----
    def step(self, way):
        """The match before (-1) or after; past the last message with one, round to the other end."""
        if not self.hits:
            return
        if self.at not in self.hits:
            return self.go(self.nearest(), None)
        w = self.view.items.get(self.at)
        nth = self.nth + way
        if w and 0 <= nth < len(self.view.chat.matches(w)):
            return self.go(self.at, nth)
        self.go(self.hits[(self.hits.index(self.at) + way) % len(self.hits)], 0 if way > 0 else None)

    def go(self, at, nth):
        """To that message's nth match (None: its last)."""
        if self.tick:
            self.view.chat.remove_tick_callback(self.tick)
            self.tick = 0
        if self.wait:
            GLib.source_remove(self.wait)
            self.wait = 0
        self.at, self.want = at, nth
        self.paint()
        if self.view.items.get(at):
            return self.there()

        def fetch():
            self.wait = 0
            if at < self.view.first:
                start = max(0, at - OVER)
                items = [self.old[n] for n in range(start, self.view.first) if n in self.old]
                if len(items) == self.view.first - start:   # (all of them, or none: the rows have no gaps)
                    self.view.put_earlier(items, start)
            self.there()
            return False
        self.wait = GLib.timeout_add(SETTLE, fetch)

    def there(self):
        """Shown once its row is made and has its place: asked at each frame until then."""
        def look(*_):
            w = self.view.items.get(self.at)
            if w and w.get_height() and self.view.keep_from_end is None:
                self.tick = 0
                self.show(w)
                return False
            return bool(w or self.view.made)   # (none to come: it shows nothing)
        if look() and not self.tick:
            self.tick = self.view.chat.add_tick_callback(look)

    def show(self, w):
        chat, adj = self.view.chat, self.view.chat_scroll.get_vadjustment()
        found = chat.matches(w)
        self.nth = min(len(found) - 1, len(found) - 1 if self.want is None else self.want) if found else 0
        chat.point(w, self.nth)
        y, high = chat.place_of(w, self.nth)
        top, page = adj.get_value(), adj.get_page_size()
        if not top + 70 < y < top + page - high - 40:   # in view already: nothing moves
            self.view.glide.to(y - page * .35)
