# agentaside.py — side questions in the agentmux app (agentsgui.py): "/btw …" in the box asks the thread's agent something
# beside its conversation, while it works too. What you asked and its answer stand on a card over the box to write in and
# never get into the chat, as the agent itself keeps them out of the conversation.
#
#   Asides(again, close)   again(): the box begins "/btw "; close(): agentmuxd forgets them
#   paint(items)           [{"id", "q", "a", "state": "asking" | "done" | "error", "why"}], oldest first; [] hides it
import agentchat
from gtkkit import GLib, Gtk, box, button, icon, label, scrolled

TALL = 360   # px: as tall as the answers get, then they scroll


class Asides(Gtk.Box):
    def __init__(self, again, close):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["am-aside"], visible=False)
        self.items, self.rows, self.close = [], {}, close
        self.copy = button("", self.copied, "flat", "am-aside-act", tooltip="Copy the answer", icon="\uf0c5")
        self.more = button("Ask another", again, "flat", "am-aside-more", tooltip="Another side question (/btw)")
        title = label("Side question", "am-aside-title")
        title.set_hexpand(False)
        about = label("Not part of the conversation", "am-aside-about", ellipsize=True)
        about.set_hexpand(True)
        self.append(box(False, 8, icon("\uf27a", "am-aside-icon", size=15), title, about, self.more, self.copy,
                        button("", close, "flat", "am-aside-act", tooltip="Close (Esc)", icon="\uf00d"), classes=("am-aside-head",)))
        self.inside = agentchat.Texts(0, ("am-aside-list",))
        self.room = scrolled(self.inside)
        self.room.set_propagate_natural_height(True)
        self.room.set_max_content_height(TALL)
        self.inside.adj = self.room.get_vadjustment()
        self.follow = False   # the newest question is brought to the top of what's in view, as its answer makes room for it
        self.inside.adj.connect("changed", lambda *_: self.follow and GLib.idle_add(self.show_last))
        self.append(self.room)

    def paint(self, items):
        new = [i for i in items if i["id"] not in self.rows]
        for k in [k for k in self.rows if k not in {i["id"] for i in items}]:
            self.inside.remove(self.rows.pop(k)[0])
        for i in items:
            shown = (i["state"], i.get("a"), i.get("why"))
            had = self.rows.get(i["id"])
            if had and had[1] == shown:
                continue
            row = self.row(i)
            if had:
                self.inside.insert_child_after(row, had[0])
                self.inside.remove(had[0])
            else:
                self.inside.append(row)
            self.rows[i["id"]] = (row, shown)
        self.items = items
        self.set_visible(bool(items))
        if items:
            asking = items[-1]["state"] == "asking"
            self.more.set_visible(not asking)
            self.copy.set_visible(bool(items[-1].get("a")) and not asking)
        self.follow = self.follow or bool(new)
        if self.follow and items and not asking:
            GLib.timeout_add(400, self.rest)

    def rest(self):   # (from here on it stays where you scroll it)
        self.follow = self.asking
        return False

    def show_last(self):
        if self.items and self.items[-1]["id"] in self.rows:
            ok, at = self.rows[self.items[-1]["id"]][0].compute_bounds(self.inside)
            if ok:
                self.room.get_vadjustment().set_value(at.get_y())
        return False

    def row(self, i):
        # as the chat has them: your bubble at the right, the answer's own look
        asked = box(True, 0, *agentchat.markdown(i["q"]), classes=("chat-user",))
        asked.set_halign(Gtk.Align.END)
        asked = box(True, 0, asked, classes=("chat-row", "chat-row-user"))
        said = []
        if i.get("a"):
            said = [box(True, 0, *agentchat.markdown(i["a"], draws=i["state"] == "done"), classes=("chat-row", "chat-answer"))]
        elif i["state"] == "asking":
            wait = label("Answering\u2026", "am-aside-wait")
            said = [box(False, 8, Gtk.Spinner(spinning=True, valign=Gtk.Align.CENTER), wait, classes=("chat-answer",))]
        if i["state"] == "error":
            said.append(agentchat.readable(label(i.get("why") or "It gave no answer", "am-aside-why", wrap=True)))
        return box(True, 0, asked, *said, classes=("am-aside-row",))

    def copied(self):
        if self.items:
            self.get_clipboard().set(self.items[-1].get("a") or "")
            self.copy.set_tooltip_text("Copied")

    asking = property(lambda self: bool(self.items) and self.items[-1]["state"] == "asking")
