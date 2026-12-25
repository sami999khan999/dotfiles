#!/usr/bin/env panel
# mychromegui.py — my-chrome's question: may this agent use this site, or do this step, in your Chrome? A popup like
# every panel's; local/lib/mychrome/host.py opens it and reads the answer:
#   mychromegui.py '{"kind": …, "agent": …, "project": …, "site": …, "url": …, "why": …, "step": …, "reason": …}'
#     site     a site it hasn't used: once / session / always
#     step     something others see, that costs money or can't be undone: yes
#     tab      the tab you're on, given to it: yes          resume   after you pressed Stop: yes
# It prints the answer's word; closing it any way (Esc, a click on the backdrop) is no. No has the keyboard when it
# opens and the buttons wait a moment, so what you were typing can't answer it. When the host hangs up (stdin
# closes: the agent gave up, or two minutes went by) it goes.
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gi.repository import Pango
from gtkkit import GLib, Gtk, View, box, button, label, run, scrolled

CSS = """
.ask-page { padding: 18px 24px 14px 24px; }
.ask-site { font-size: 15pt; font-weight: 700; }
.ask-said { background: alpha(#c0caf5, .04); border: 1px solid alpha(#3b4261, .7); padding: 8px 12px; }
"""
WAIT_MS = 600      # before a button can be pressed


class Ask(View):
    icon = "\uf268"   # nf-fa-chrome
    title = "Your Chrome"
    interval = 0
    floats = False    # a question: over its backdrop in every style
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
                   "step": [("Allow", "yes", "primary")], "tab": [("Give it", "yes", "primary")],
                   "resume": [("Let it go on", "yes", "primary")]}[kind]
        self.no = button("No", self.close, "flat")
        self.buttons = [self.no] + [button(t, lambda a=a: self.answer(a), c) for t, a, c in answers]
        foot = box(False, 8, Gtk.Box(hexpand=True), *self.buttons, classes=("ask-page",))
        for b in self.buttons:
            b.set_sensitive(False)
        GLib.timeout_add(WAIT_MS, self.ready)
        GLib.unix_fd_add_full(GLib.PRIORITY_DEFAULT, 0, GLib.IOCondition.HUP | GLib.IOCondition.ERR, lambda *_: self.close() or False)
        return box(True, 0, scrolled(page), foot)

    def ready(self):
        for b in self.buttons:
            b.set_sensitive(True)
        self.no.grab_focus()
        return False

    def answer(self, word):
        print(word, flush=True)
        self.close()


def main():
    run(Ask(json.loads(sys.argv[1])), "panels.mychrome", (560, 380))


if __name__ == "__main__":
    main()
