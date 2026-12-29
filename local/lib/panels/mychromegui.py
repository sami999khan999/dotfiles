#!/usr/bin/env panel
# mychromegui.py — my-chrome's question: may this agent use this site, or do this step, in your Chrome? A popup like
# every panel's; local/lib/mychrome/host.py opens it and reads the answer:
#   mychromegui.py '{"kind": …, "agent": …, "project": …, "site": …, "url": …, "why": …, "step": …, "reason": …}'
#     site     a site it hasn't used: once / session / always
#     step     something others see, that costs money or can't be undone: yes, or repeat / free ("repeat": true, "free": [kinds]: may be offered)
#     tab      the tab you're on, given to it: yes          resume   after you pressed Stop: yes
# It prints the answer's word; closing it any way (Esc, a click on the backdrop) is no. No has the keyboard when it
# opens and the buttons wait a moment, so what you were typing can't answer it. When the host hangs up (stdin
# closes: the agent gave up, or two minutes went by) it goes.
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gi.repository import Pango
from gtkkit import GLib, Gtk, View, box, button, icon, label, run, scrolled
import themelib   # after gtkkit, which knows where it is
import uikit
from uiframe import stacked

CSS = """
.ask-page { padding: 18px 24px 14px 24px; }
.ask-site { font-size: 15pt; font-weight: 700; }
.ask-said { background: alpha(#c0caf5, .04); border: 1px solid alpha(#3b4261, .7); padding: 8px 12px; }
"""
WAIT_MS = 600      # before a button can be pressed
MODERN = True   # one layout in every style
# how long a site is allowed for: the answer's word, its name, what it means
LONG = [("once", "Once", "Until it goes to another site."),
        ("session", "This session", "Until this agent's session ends."),
        ("always", "Always", "Every agent, from now on, without asking.")]
# a step again: the same one for a while, or all of its kind on this site from now on; host.py says when each may be offered
AGAIN, FREE = ("repeat", "For 10 minutes"), ("free", "Always here")
KINDS = {"save": "save changes", "upload": "upload pictures, videos and sound", "post": "post, send and share"}


class Ask(View):
    icon = "\uf268"   # nf-fa-chrome
    title = "Your Chrome"
    interval = 0
    floats = False    # a question: over its backdrop in every style
    header = footer = not MODERN      # there the question is the title, and No closes it
    fits = 520
    css = CSS
    hints = [("Tab", "next"), ("Enter", "choose"), ("Esc", "no")]

    def __init__(self, q):
        super().__init__()
        self.q = q
        self.subtitle = q["agent"] + (f" in {q['project']}" if q.get("project") else "")

    def build(self):
        q, kind = self.q, self.q["kind"]
        who = q["agent"]
        page = box(True, 10, classes=("ask-page",))
        head = {"site": f"{who} wants to use", "step": f"{who} wants to do this on {q.get('site')}",
                "tab": f"{who} asks for the tab you're on", "resume": f"You stopped {who}"}[kind]
        page.append(label(head, "sub", wrap=True))
        page.append(label({"site": q.get("site"), "step": q.get("step"), "tab": q.get("site"),
                           "resume": "Let it go on?"}[kind] or "", "ask-site", wrap=True))
        if q.get("note"):
            page.append(label(f"Careful: {q['note']}.", "red", wrap=True))
        if kind == "step":
            page.append(label(f"It asks because this {q['reason']}. " .replace("this the page", "the page")
                              + (q.get("how") or "Allowed for this one time."), "setting-sub", wrap=True))
        elif kind == "site":
            page.append(label("It works there with your login. It still asks before sending, buying, deleting and the like.",
                              "setting-sub", wrap=True))
        elif kind == "tab":
            page.append(label(q.get("step") or "", wrap=True))
            page.append(label("It moves into its tab group. Drag it out to take it back.", "setting-sub", wrap=True))
        if q.get("url"):      # whole: what's sent along in an address shows in it
            url = label(q["url"], "mono", "dim", wrap=True)
            url.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            page.append(url)
        if q.get("why"):      # the agent's words, shown as such
            page.append(box(True, 2, label(f"{who} says", "caption"), label(q["why"], wrap=True), classes=("ask-said",)))
        answers = {"site": [("Always", "always", "flat"), ("This session", "session", "flat"), ("Once", "once", "primary")],
                   "step": [*([(FREE[1], "free", "flat")] if q.get("free") else []), *([(AGAIN[1], "repeat", "flat")] if q.get("repeat") else []), ("Allow", "yes", "primary")], "tab": [("Give it", "yes", "primary")],
                   "resume": [("Let it go on", "yes", "primary")]}[kind]
        self.no = button("No", self.close, "flat")
        self.buttons = [self.no] + [button(t, lambda a=a: self.answer(a), c) for t, a, c in answers]
        foot = box(False, 8, Gtk.Box(hexpand=True), *self.buttons, classes=("ask-page",))
        self.arm()
        return box(True, 0, scrolled(page), foot)

    def build_modern(self):
        """The same question with the panels' own top line, which asks it (who asks at its right), the agent's reason, then
        one row: for a site how long (what each means is its tooltip), No and the yes."""
        q, kind, who = self.q, self.q["kind"], self.q["agent"]
        title, glyph = {"site": (f"Use {q.get('site')}?", "\uf268"), "step": (f"{q.get('step')}?", "\uf245"),
                        "tab": ("Give it this tab?", "\uf2d0"), "resume": (f"Let {who} go on?", "\uf04b")}[kind]
        name = label(title, "title", wrap=True)
        name.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
        name.set_hexpand(True)
        by = label(self.subtitle if len(title) + len(self.subtitle) < 50 else who, "dim")      # a long site needs the room
        by.set_tooltip_text(self.subtitle)
        head = box(False, 10, icon(glyph, "head-icon"), name, by, classes=("head",))
        for w in head:
            w.set_valign(Gtk.Align.START)
        head.get_first_child().set_margin_top(3)      # level with the title's first line
        page = box(True, 14, classes=("ask-body",))
        if kind in ("tab", "resume"):
            page.append(label(q.get("step") or q.get("site") if kind == "tab" else "You stopped it.", wrap=True))
        if q.get("why"):      # the agent's words: in quotes, so they aren't taken for this window's
            page.append(label(f"\u201c{q['why']}\u201d", wrap=True))
        if q.get("note"):
            page.append(box(False, 10, icon("\uf071"), label(f"Careful: {q['note']}.", wrap=True), classes=("ask-care",)))
        if q.get("url") and not self.plain_address():      # whole: what's sent along in an address shows in it
            url = label(q["url"], "mono", "dim", wrap=True)
            url.set_wrap_mode(Pango.WrapMode.CHAR)
            page.append(url)
        if kind == "step":
            page.append(label(f"This {q['reason']}.".replace("This the page", "The page") + (f" {q['how']}" if q.get("how") else ""),
                              "sub", wrap=True))
        self.covers = label("", "amber", wrap=True)      # seen before it's allowed, not only in a tooltip
        self.covers.set_visible(False)
        page.append(self.covers)
        self.no = button("No", self.close, tooltip="No (Esc)")
        self.word = "yes"
        self.yes = button({"tab": "Give it", "resume": "Let it go on"}.get(kind, "Allow"),
                          lambda: self.answer(self.word), "primary")
        foot = box(False, 8, classes=("ask-foot",))
        if kind == "site":      # beside the buttons: it's part of the yes
            self.pick("once")
            pick = uikit.segments([(w, t) for w, t, _m in LONG], "once", self.pick)
            for b, (_w, _t, means) in zip([w for w in pick if isinstance(w, Gtk.ToggleButton)], LONG):
                b.set_tooltip_text(means)
            foot.append(pick)
        elif kind == "step" and (q.get("repeat") or q.get("free")):
            pick = uikit.segments([("yes", "Once"), *([AGAIN] if q.get("repeat") else []), *([FREE] if q.get("free") else [])], "yes", self.pick)
            foot.append(pick)
        self.buttons = [self.no, self.yes]
        for w in (Gtk.Box(hexpand=True), *self.buttons):
            foot.append(w)
        self.arm()
        area = scrolled(page)
        area.set_propagate_natural_height(True)
        return stacked(head, box(True, 0, area, foot, classes=("edge",)))

    def again(self):
        """What allowing it for a while covers."""
        what = f"uploads with this button, only files in {self.q['folder']}" if self.q.get("folder") else "this same step"
        return f"{self.q['agent']} may do {what} on {self.q.get('site')} without asking, for 10 minutes. Stop ends it, and so does the Browser panel."

    def always(self):
        what = " and ".join(KINDS[k] for k in self.q["free"])
        return f"Every agent may {what} on {self.q.get('site')} without asking, from now on. Change it in the Browser panel, Permissions."

    def plain_address(self):
        """Is the address only the site, which the title says already?"""
        q = self.q
        return q["kind"] != "step" and q["url"].rstrip("/") in (f"https://{q.get('site')}", f"https://www.{q.get('site')}")

    def pick(self, word):
        self.word = word
        self.covers.set_visible(word in ("repeat", "free"))
        self.covers.set_label(self.again() if word == "repeat" else self.always() if word == "free" else "")

    def arm(self):
        """The buttons wait a moment, and the host hanging up closes it."""
        for b in self.buttons:
            b.set_sensitive(False)
        GLib.timeout_add(WAIT_MS, self.ready)
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, 0, GLib.IOCondition.HUP | GLib.IOCondition.ERR, lambda *_: self.close() or False)

    def ready(self):
        for b in self.buttons:
            b.set_sensitive(True)
        self.no.grab_focus()
        if MODERN:      # its ring comes with the first Tab: beside the filled button it looked like a second main one
            self.window.set_focus_visible(False)
        return False

    def answer(self, word):
        print(word, flush=True)
        self.close()


def main():
    run(Ask(json.loads(sys.argv[1])), "panels.mychrome", (560, 380))


if __name__ == "__main__":
    main()
