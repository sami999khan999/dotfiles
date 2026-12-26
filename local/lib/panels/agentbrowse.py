# agentbrowse.py — an agent's work in a browser, as a card in the chat (agentsgui.py): which browser (its own in the
# background, or your Chrome), the page it's on, what it does there in words, and the newest picture it took. A click opens
# every step, each with its own picture and, once opened, what was sent and what came back.
#
#   runs(items)   a run of the agent's steps as widgets: a card for each stretch in a browser, a Steps line for the rest.
#                 The words and pictures are the item's "web" (agentmux/browsing.py)
import os, re

import agentchat
from gtkkit import GLib, Gio, Gtk, box, button, clear, icon, label, show_icon

WHO = {"browser": ("\uf2d0", "Background browser"), "my-chrome": ("\uf268", "Your Chrome")}
KIND = {"go": "\uf0c1", "read": "\uf15c", "look": "\uf03e", "click": "\U000f037d", "type": "\U000f030c", "wait": "\uf017", "script": "\uf121",
        "size": "\U000f0379", "tabs": "\uf2d0", "other": "\uf013"}
THUMB = 136, 85   # the card's picture
SHOT = 260, 170   # a step's


def runs(items):
    out = []
    for i in items:
        if not out or not (out[-1][0].takes(i)):
            out.append((new(i), []))
        out[-1][1].append(i)
        out[-1][0].first = out[-1][0].first or i
    for w, mine in out:
        w.add(*mine)
    return [w for w, _ in out]


def new(item):
    return Browse(item["web"]["who"]) if item.get("web") else agentchat.Steps()


def address(url):
    return re.sub(r"^https?://(?:www\.)?", "", url).split("?")[0].split("#")[0].rstrip("/")


def open_page(url):
    if url.startswith(("http://", "https://")):   # (what a page calls itself is its own word: nothing but web pages)
        try:
            Gio.AppInfo.launch_default_for_uri(url, None)
        except GLib.Error:
            pass


class Browse(agentchat.Steps):
    def __init__(self, who):
        Gtk.Box.__init__(self, orientation=Gtk.Orientation.VERTICAL, css_classes=["chat-row", "chat-browse"])
        self.who, self.first = who, None
        self.all, self.items, self.rows = [], [], None
        self.shown, self.url = None, ""   # the picture on it; the page's address
        glyph, name = WHO[who]
        self.thumb = box(False, 0, classes=("chat-browse-thumb",))
        self.thumb.set_visible(False)
        self.state = label("", "chat-steps-state")
        self.page = label("", "chat-browse-page", ellipsize=True)
        self.page.set_hexpand(False)
        self.at = button("", lambda: open_page(self.url), "flat", "chat-browse-at", tooltip="Open it in your Chrome")
        self.at.set_child(label("", ellipsize=True))
        self.at.set_hexpand(False)
        self.what = label("", "chat-browse-what", ellipsize=True)
        self.what.set_hexpand(False)
        self.count = label("", "chat-browse-count")
        self.caret = icon("\uf054", "chat-caret", size=11)
        top = box(False, 8, icon(glyph, "chat-tool-icon", size=14), label(name, "chat-browse-who"), self.state)
        middle = box(False, 8, self.page, self.at)
        words = box(True, 2, top, middle, box(False, 8, self.what, self.count))
        words.set_hexpand(True)
        words.set_valign(Gtk.Align.CENTER)
        self.middle = middle
        self.caret.set_valign(Gtk.Align.CENTER)
        self.head = box(False, 14, self.thumb, words, self.caret, classes=("chat-browse-head",))
        self.body = box(True, 2, classes=("chat-browse-body",))
        self.append(self.head)
        self.slide = agentchat.Slide(self.body)
        self.append(self.slide)
        click = Gtk.GestureClick()
        toggle = lambda *_: self.open(not self.slide.get_reveal_child())
        click.connect("released", toggle)
        self.head.add_controller(click)
        self.head.set_cursor_from_name("pointer")
        for w in (self.page, self.what):
            agentchat.readable(w, toggle)

    def takes(self, item):
        """Its thoughts in between stay with it."""
        return item["kind"] == "thinking" or (item.get("web") or {}).get("who") == self.who

    def open(self, on):
        if on and self.rows is None:
            self.rows = {}
            for item in self.all:
                self.row(item)
        self.slide.open(on)
        agentchat.turn(self.caret, on)
        (self.add_css_class if on else self.remove_css_class)("open")

    def row(self, item):
        self.rows[item["id"]] = w = call(item) if item.get("web") else agentchat.item_widget(item)
        self.body.append(w)

    def update(self, item):
        for had in (self.all, self.items):
            n = next((n for n in range(len(had) - 1, -1, -1) if had[n]["id"] == item["id"]), None)
            if n is not None:
                had[n] = item
        was = self.rows and self.rows.get(item["id"])
        if was and item.get("web"):
            w = self.rows[item["id"]] = call(item)
            self.body.insert_child_after(w, was)
            self.body.remove(was)
        self.paint()

    def paint(self):
        if not self.items:
            return
        last = self.items[-1]
        running, web = last.get("result") is None, last["web"]
        failed = not running and bool(last.get("error"))
        self.state.set_text("running\u2026" if running else "failed" if failed else "")
        self.state.set_visible(running or failed)
        (self.state.add_css_class if failed else self.state.remove_css_class)("failed")
        title, self.url = next((i["web"]["page"] for i in reversed(self.items) if i["web"]["page"][1]), ["", ""])
        self.page.set_text(title or address(self.url))
        self.page.set_visible(bool(self.url))
        self.at.get_child().set_text(address(self.url) if title else "")
        self.at.set_visible(bool(title and self.url))
        self.middle.set_visible(bool(self.url))
        bad = failed and next((s for s in web["steps"] if s.get("error")), None)
        self.what.set_text(f"{agentchat.step_words(bad, True)}: {bad['error']}" if bad else agentchat.web_words(last))
        (self.what.add_css_class if failed else self.what.remove_css_class)("failed")
        n = sum(len(i["web"]["steps"]) for i in self.items)
        self.count.set_text(f"{n} steps" if n > 1 else "")
        self.count.set_visible(n > 1)
        shot = next((p for i in reversed(self.items) for p in reversed(i["web"]["shots"]) if os.path.exists(p)), None)
        if shot != self.shown:
            self.shown = shot
            clear(self.thumb)
            w = shot and agentchat.picture(shot, *THUMB, least=THUMB[0], top=True)
            if w:
                self.thumb.append(w)
            self.thumb.set_visible(bool(w))


def line(s, running):
    """One step: its mark, what it did, and what went wrong."""
    mark = box(False, 0, classes=("chat-tool-icon",))
    show_icon(mark, KIND.get(s["kind"], KIND["other"]), size=14)
    words = agentchat.step_words(s, running or bool(s.get("error") or s.get("skipped")))   # (it never did)
    what = label(words + (": not reached" if s.get("skipped") else ""), "chat-tool-what", ellipsize=True)
    what.set_hexpand(False)
    row = box(False, 10, mark, what)
    if s.get("skipped"):
        row.add_css_class("skipped")
    if s.get("error"):
        no = label(s["error"], "chat-tool-status", "failed", ellipsize=True)
        no.set_hexpand(False)
        row.append(no)
    return row


def call(item):
    """One call: a line for each thing it did, the pictures it took. The first line opens to what was sent and came back."""
    web, running = item["web"], item.get("result") is None
    lines = [line(s, running) for s in web["steps"]]

    def raw():
        out = []
        secret = any(s["what"].startswith(("a password", "something secret")) for s in web["steps"])
        given = "" if secret else agentchat.given_text(item, whole=True)   # (a password isn't put on the screen)
        if given:
            out.append(agentchat.code_block(agentchat.clip(given, 12)))
        if item.get("result"):
            out.append(agentchat.code_block(agentchat.clip(item["result"], 16), "md-code" + (" chat-error" if item.get("error") else "")))
        return out or [label("Nothing came back", "chat-said")]
    w = box(True, 0, agentchat.fold(lines[0], raw, "chat-tool"), classes=("chat-browse-call",))
    for l in lines[1:]:
        l.add_css_class("chat-browse-line")
        w.append(l)
    shots = [p for p in (agentchat.picture(path, *SHOT) for path in web["shots"]) if p]
    if shots:
        wall = agentchat.Shots(shots)
        wall.add_css_class("chat-browse-shots")
        w.append(wall)
    return w
