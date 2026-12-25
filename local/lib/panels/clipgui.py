#!/usr/bin/env panel
# clipgui.py — Clipboard (Super + V): the clipboard history, kept by elephant's clipboard provider (the same
# one walker -m clipboard shows, Super + Ctrl + V), with pinning, a preview and more.
#
#   top     the search, and what to show: All, Pinned, Text, Images, Links (with counts)
#   left    the history by day, newest first (pinned ones in their place, marked; walker keeps them on top)
#   right   the selected item in full (text, image), its actions under it
# Nothing copied, nothing found, still reading and no answer from elephant each have a page of their own.
#
# Keys: Enter (or a double click) copy and close · Shift+Enter paste into the window under the panel · Ctrl+P pin / unpin · Delete delete
# (a pinned one asks once) · Ctrl+E edit · Ctrl+O open a link · Ctrl+S send to the phone (LocalSend) ·
# Ctrl+1…5 or Ctrl+Tab what to show · Ctrl+Shift+Delete clear the history (pinned items stay; asks once).
# Elephant is driven through its command line (elephant query / activate, a few ms each): nothing polls,
# the list is read again after each change.
import json, os, re, subprocess, sys, threading, time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, GLib, Gtk, Pango, View, box, button, clear, icon, label, run, scrolled, themelib
from uikit import empty, failed, loading, search
from gi.repository import GdkPixbuf

MODERN = True   # one layout in every style
ICON = "\U000f0a38"   # nf-md-clipboard_text_outline
PIN = "\U000f0403"    # nf-md-pin
GLYPH = {"text": "\U000f09a8", "image": "\U000f0976", "link": "\U000f0339"}   # text, image_outline, link_variant
TABS = [("all", "All"), ("pinned", "Pinned"), ("text", "Text"), ("image", "Images"), ("link", "Links")]
TERMINALS = {"kitty", "agentmux", "ghostty", "Alacritty", "konsole"}   # paste there is Ctrl+Shift+V
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
BATCH = 60   # rows drawn at a time (the history can hold thousands): the next ones as the list is scrolled
LINK = re.compile(r"^(https?://|www\.)\S+$")
THUMB = (40, 32)
ROW = 50     # a row's height, about: which pictures are near enough to be read
CSS = """
.clip-tools { padding: 12px 14px; border-bottom: 1px solid alpha(#3b4261, .7); }
.clip-list > row { padding: 7px 12px; }
.clip-day { padding: 12px 12px 4px 12px; }
.clip-lead { min-width: 40px; min-height: 32px; background: #292e42; }
.clip-text { font-family: "JetBrainsMono Nerd Font"; }
.chip { padding: 3px 10px; color: #565f89; background: transparent; }
.chip:hover { color: #a9b1d6; background: alpha(#c0caf5, .06); }
.chip.on { color: #c0caf5; background: #292e42; }
.clip-left { border-right: 1px solid alpha(#3b4261, .7); }
.clip-body { padding: 14px; }
.clip-foot { padding: 10px 14px; border-top: 1px solid alpha(#3b4261, .7); }
"""


# ---- elephant ----------------------------------------------------------------------------------------------
def elephant(*args, timeout=15):
    """What it prints; None if it failed or didn't answer (on a busy PC it can take seconds)."""
    try:
        done = subprocess.run(["elephant", *args], capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def load():
    """(every item in the history, newest first: dicts with id, kind, text, path, when, pinned; whether it's paused).
    The items are None when elephant didn't answer: not the same as an empty history."""
    # a filter picked in walker (Ctrl+I: only images…) is elephant's state and would hide items here
    state = elephant("state", "--json", "clipboard")
    if state and '"show_combined"' not in state:
        elephant("activate", "clipboard;;show_combined;;")
    found = elephant("query", "--json", "clipboard;;10000;false")
    if state is None or found is None:
        return None, False
    items = []
    for line in found.splitlines():
        try:
            it = json.loads(line)["item"]
        except (ValueError, KeyError):
            continue
        is_file = it.get("preview_type") == "file"
        text = it.get("text", "")
        when = parse_date(it.get("subtext", ""))
        items.append({"id": it["identifier"], "text": text, "path": it.get("preview", "") if is_file else "",
                      "kind": "image" if is_file else "link" if LINK.match(text.strip()) else "text",
                      "when": when, "pinned": "unpin" in it.get("actions", [])})
    # elephant lists pinned items first (pinned_on_top, for walker); here they keep their place in time
    items.sort(key=lambda it: -it["when"])
    return items, '"paused"' in state


def parse_date(text):
    """Elephant's "Tue, 27 Oct 2026 11:11:00 +0600" as a timestamp (by hand: strptime's %a / %b follow the
    locale GTK sets, and this one isn't English); 0 if it isn't one."""
    try:
        _day, d, mon, y, hms, tz = text.split()
        h, mi, se = (int(x) for x in hms.split(":"))
        off = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * (-1 if tz[0] == "-" else 1)
        return datetime(int(y), MONTHS.index(mon) + 1, int(d), h, mi, se, tzinfo=timezone(off)).timestamp()
    except ValueError:
        return 0


def act(item_id, action):
    elephant("activate", f"clipboard;{item_id};{action};;")


def ago(ts):
    if not ts:
        return ""
    s = time.time() - ts
    if s < 60:
        return "now"
    if s < 3600:
        return f"{int(s // 60)} min ago"
    if s < 86400:
        return f"{int(s // 3600)} h ago"
    return time.strftime("%d %b %H:%M", time.localtime(ts))


def day(ts):
    """The heading an item is under."""
    if not ts:
        return "Earlier"
    then, now = datetime.fromtimestamp(ts).date(), datetime.now().date()
    n = (now - then).days
    return "Today" if n <= 0 else "Yesterday" if n == 1 else then.strftime("%A") if n < 7 else \
        f"{then.day} {MONTHS[then.month - 1]}" + (f" {then.year}" if then.year != now.year else "")


def in_row(ts):
    """The time in a row: its day is in the heading."""
    return ago(ts) if time.time() - ts < 3600 else time.strftime("%H:%M", time.localtime(ts)) if ts else ""


def plural(n, what):
    return f"{n:,} {what}{'s' * (n != 1)}"


def about(it):
    """The second line of a row (a picture's size comes with its thumbnail: that's a read from the disk)."""
    if it["kind"] == "link":
        return re.sub(r"^https?://(www\.)?", "", it["text"].strip()).split("/")[0]
    rest = " ".join(l.strip() for l in it["text"].strip().splitlines()[1:6] if l.strip())
    return rest[:200] or plural(len(it["text"]), "character")


def picture_size(path):
    _format, w, h = GdkPixbuf.Pixbuf.get_file_info(path)   # reads the file's head only
    return f"{w} × {h}" if w else "the file is gone"


def thumb(path):
    """The middle of a picture at a row's size (twice as sharp), or None if it can't be read."""
    w, h = (2 * n for n in THUMB)
    try:
        _format, fw, fh = GdkPixbuf.Pixbuf.get_file_info(path)
        k = max(w / fw, h / fh)
        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, max(w, round(fw * k)), max(h, round(fh * k)), False)
        return Gdk.Texture.new_for_pixbuf(pix.new_subpixbuf((pix.get_width() - w) // 2, (pix.get_height() - h) // 2, w, h))
    except (GLib.Error, ZeroDivisionError, TypeError):
        return None


def first_line(text, n=200):
    line = next((l.strip() for l in text.splitlines() if l.strip()), "")
    return line[:n]


def paste_later():
    """Run as `clipgui.py --paste` once the panel has closed: Ctrl+V (Ctrl+Shift+V in a terminal) to the window
    that has the focus again."""
    sys.path.insert(0, os.path.expanduser("~/.local/lib/hypr"))
    import hyprsock
    time.sleep(0.25)   # the popup and its backdrop gone, the focus back on the window under them
    w = hyprsock.query("activewindow") or {}
    cls = w.get("class", "")
    mods = "CTRL SHIFT" if cls in TERMINALS or cls.startswith("code-term-") else "CTRL"
    hyprsock.request(f'dispatch hl.dsp.send_shortcut({{ mods = "{mods}", key = "v" }})')


class Clipboard(View):
    floats = False   # picked from and gone: over its backdrop in every style
    framed = False   # Modern: the search and the list are on the window, the item on its page (uiframe.split)
    icon = ICON
    title = "Clipboard"
    interval = 0
    css = CSS
    KEYS = [("Enter", "copy"), ("Shift+Enter", "paste"), ("Ctrl+P", "pin"), ("Del", "delete"),
            ("Ctrl+E", "edit"), ("Ctrl+1…5", "what to show"), ("Esc", "close")]
    hints = KEYS[-1:]   # until there's something to act on

    def __init__(self):
        super().__init__()
        self.items, self.tab, self.selected = None, "all", None   # items: None until read, or when that failed
        self.armed, self.armed_timer, self.armed_button = None, 0, None
        self.paused = self.painting = False
        self.shown, self.drawn = [], 0       # what the search and the tab leave; how many of them have a row
        self.thumbs, self.pending = {}, []   # path → its small picture; [(row, where it goes, path)] still to read
        self.subtitle = ""

    # ---- layout ------------------------------------------------------------------------------------------
    def header_extra(self):
        self.clear_b = button("Clear history", lambda: self.clear_history(), "flat", "danger",
                              tooltip="Delete everything that isn't pinned (Ctrl+Shift+Delete)")
        self.pause_b = button("Pause", lambda: self.toggle_pause(), "flat", tooltip="Stop keeping what you copy, until Resume")
        for b in (self.clear_b, self.pause_b):
            b.set_visible(False)   # until the history is read
        return [self.clear_b, self.pause_b]

    def build(self):
        self.search = search("Search", lambda _t: self.paint_list(), self.close)
        self.search.set_hexpand(True)
        enter = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # Shift+Enter too
        enter.connect("key-pressed", lambda _c, kv, _k, st: kv in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
                      and (self.copy(paste=bool(st & Gdk.ModifierType.SHIFT_MASK)) or True))
        self.search.add_controller(enter)
        self.chips, chips = {}, box(False, 2, classes=("chips",))
        for key, name in TABS:
            self.chips[key] = button(name, lambda key=key: self.set_tab(key), "chip")
            self.chips[key].set_focusable(False)
            chips.append(self.chips[key])
        self.tools = box(False, 12, self.search, chips, classes=("clip-tools",))

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["clip-list"])
        self.list.set_activate_on_single_click(False)   # a click shows it, a double click copies
        self.list.set_header_func(self.day_heading)
        self.list.connect("row-selected", self.row_selected)
        self.list.connect("row-activated", lambda *_: self.copy())
        self.scroll = scrolled(self.list)
        self.scroll.get_vadjustment().connect("value-changed", self.scrolled_to)
        left = box(True, 0, self.scroll, classes=("clip-left",))
        left.set_size_request(400, -1)
        left.set_hexpand(False)

        self.detail = box(True, 12, classes=("clip-body",))
        self.page = scrolled(self.detail)
        self.page.set_hexpand(True)   # the detail takes the rest of the width (a wrapped line otherwise wraps per word)
        self.foot = box(False, 6, classes=("clip-foot",))
        right = box(True, 0, self.page, self.foot)
        right.set_hexpand(True)

        self.none = box(True, 0)   # the one page of the states with nothing to list
        self.stack = Gtk.Stack(vexpand=True, hhomogeneous=False, vhomogeneous=False)
        self.stack.add_named(self.none, "none")
        if MODERN:
            from uiframe import split
            self.none.add_css_class("win-card")
            self.stack.add_named(split(left, right), "list")
        else:
            self.stack.add_named(box(False, 0, left, right), "list")
        self.tools.set_visible(False)
        self.none.append(loading("Reading the history"))
        self.reload()
        return box(True, 0, self.tools, self.stack)

    def leave_text(self):
        row = self.list.get_selected_row()
        (row.grab_focus() if row else self.window.set_focus(None))

    # ---- data --------------------------------------------------------------------------------------------
    def reload(self, then=None):
        """Read the history in a thread, then repaint (keeping the selection)."""
        def work():
            GLib.idle_add(self.loaded, *load(), then)
        threading.Thread(target=work, daemon=True).start()

    def loaded(self, items, paused, then):
        first = not self.items
        self.items, self.paused = items, paused
        self.pause_b.set_label("Resume" if paused else "Pause")
        self.pause_b.set_visible(bool(items))   # an empty page has its own Resume
        self.clear_b.set_visible(any(not it["pinned"] for it in items or ()))
        self.set_subtitle("" if not items else "paused: new copies aren't kept" if paused else plural(len(items), "copy").replace("copys", "copies"))
        if then:
            then()
        self.paint_list()
        if first and items:
            self.search.grab_focus()

    def try_again(self):
        clear(self.none)
        self.none.append(loading("Reading the history"))
        self.reload()

    def shown_items(self):
        q = self.search.get_text().strip().lower()
        out = []
        for it in self.items or ():
            if self.tab == "pinned" and not it["pinned"] or self.tab not in ("all", "pinned") and it["kind"] != self.tab:
                continue
            if q and (it["kind"] == "image" or q not in it["text"].lower()):
                continue
            out.append(it)
        return out

    def current(self):
        return next((it for it in self.items or () if it["id"] == self.selected), None)

    # ---- painting ----------------------------------------------------------------------------------------
    def paint_list(self):
        for key, name in TABS:
            n = sum(1 for it in self.items or () if key == "all" or (it["pinned"] if key == "pinned" else it["kind"] == key))
            self.chips[key].set_label(f"{name} {n:,}" if n else name)
            (self.chips[key].add_css_class if key == self.tab else self.chips[key].remove_css_class)("on")
        shown = self.shown_items()
        self.tools.set_visible(bool(self.items))
        self.hints = self.KEYS if shown else self.KEYS[-2:] if self.items else self.KEYS[-1:]
        self.host.show_hints()
        self.painting = True
        clear(self.list)
        self.pending = []
        if not shown:
            self.selected = None
            clear(self.none)
            self.none.append(self.nothing())
        elif not any(it["id"] == self.selected for it in shown):
            self.selected = shown[0]["id"]
        self.shown, self.drawn = shown, 0
        at = next((i for i, it in enumerate(shown) if it["id"] == self.selected), 0)
        self.draw_to(at + BATCH)
        if shown:
            self.list.select_row(self.list.get_row_at_index(at))
        self.stack.set_visible_child_name("list" if shown else "none")
        self.painting = False
        self.paint_detail()
        GLib.idle_add(self.read_thumbs, priority=GLib.PRIORITY_DEFAULT)

    def draw_to(self, n):
        """Have the first n rows (or all there are) in the list."""
        for i in range(self.drawn, min(n, len(self.shown))):
            self.list.append(self.row(self.shown[i], i))
            self.drawn = i + 1

    def scrolled_to(self, adj):
        if adj.get_value() + 2 * adj.get_page_size() > adj.get_upper() and self.drawn < len(self.shown) and not self.painting:
            self.draw_to(self.drawn + BATCH)
        self.read_thumbs()

    def nothing(self):
        """What the window says when there's nothing to list, and the way out of it."""
        q = self.search.get_text().strip()
        if self.items is None:
            return failed("The clipboard service didn't answer. What you copied is still there.", self.try_again,
                          "Couldn't read the history")
        if not self.items:
            if self.paused:
                return empty(ICON, "Copying is paused", "What you copy isn't kept until you resume",
                             button("Resume", self.toggle_pause, "primary"))
            return empty(ICON, "Nothing copied yet", "Copy text, a link or a picture in any app and it shows here")
        every = button("Show all", lambda: self.set_tab("all"))
        if q:
            where = "" if self.tab == "all" else f" in {dict(TABS)[self.tab]}"
            return empty("\uf002", f"Nothing matches “{q}”{where}", None, button("Clear search", lambda: self.search.set_text("")),
                         *([every] if where else []))
        glyph, title, text = {
            "pinned": (PIN, "Nothing pinned yet", "Pin what you use often: it stays when the history is cleared"),
            "image": (GLYPH["image"], "No images copied", "A screenshot or a copied picture shows here"),
            "link": (GLYPH["link"], "No links copied", "A copied web address shows here"),
            "text": (GLYPH["text"], "No text copied", None)}[self.tab]
        return empty(glyph, title, text, every)

    def row(self, it, i):
        image = it["kind"] == "image"
        lead = Gtk.Overlay(css_classes=["clip-lead"], valign=Gtk.Align.CENTER, hexpand=False)
        lead.set_size_request(*THUMB)
        glyph = icon(GLYPH[it["kind"]], "dim")
        glyph.set_halign(Gtk.Align.CENTER)
        lead.set_child(glyph)
        sub = label("" if image else about(it), "dim", "setting-sub", ellipsize=True)
        if image and it["path"] in self.thumbs:
            self.put_thumb(lead, sub, it["path"])
        elif image:
            self.pending.append((i, lead, sub, it["path"]))
        text = box(True, 1, label("Image" if image else first_line(it["text"]) or "(blank)", ellipsize=True), sub)
        text.set_hexpand(True)
        text.set_valign(Gtk.Align.CENTER)
        row = Gtk.ListBoxRow(child=box(False, 12, lead, text, *([icon(PIN, "accent")] if it["pinned"] else []),
                                       label(in_row(it["when"]), "dim", "setting-sub")))
        row.item, row.day = it["id"], day(it["when"])
        return row

    def day_heading(self, row, before):
        name = getattr(row, "day", None)
        row.set_header(label(name, "caption", "dim", "clip-day") if name and name != getattr(before, "day", None) else None)

    def put_thumb(self, lead, sub, path):
        pic, size = self.thumbs[path]
        sub.set_text(size)
        if pic:   # over the glyph: an overlay's size doesn't count, so the row's lead keeps its own
            lead.add_overlay(Gtk.Picture(paintable=pic, can_shrink=True))

    def read_thumbs(self):
        """Read the pictures of the rows in view and a page around them, in a thread: a history holds hundreds."""
        adj = self.scroll.get_vadjustment()
        page = adj.get_page_size() or 500
        near = range(int((adj.get_value() - page) // ROW), int((adj.get_value() + 2 * page) // ROW))
        todo = [p for p in self.pending if p[0] in near]
        if not todo:
            return False
        self.pending = [p for p in self.pending if p[0] not in near]

        def work():
            for _i, lead, sub, path in todo:
                got = self.thumbs.get(path) or (thumb(path), picture_size(path))
                GLib.idle_add(done, lead, sub, path, got, priority=GLib.PRIORITY_DEFAULT)

        def done(lead, sub, path, got):
            self.thumbs[path] = got
            self.put_thumb(lead, sub, path)
        threading.Thread(target=work, daemon=True).start()
        return False

    def row_selected(self, _l, row):
        if row is not None and not self.painting and getattr(row, "item", None):
            self.selected = row.item
            self.disarm()
            self.paint_detail()

    def set_tab(self, key):
        if key != self.tab:
            self.tab = key
            self.paint_list()
            self.scroll.get_vadjustment().set_value(0)

    def paint_detail(self):
        clear(self.detail)
        clear(self.foot)
        it = self.current()
        if not it:
            return
        self.page.get_vadjustment().set_value(0)
        facts = [ago(it["when"])]
        if it["kind"] == "image":
            facts.insert(0, picture_size(it["path"]))
        else:
            lines = it["text"].count("\n") + 1
            facts.insert(0, plural(len(it["text"]), "character") + (f", {plural(lines, 'line')}" if lines > 1 else ""))
        self.detail.append(box(False, 8, label({"image": "Image", "link": "Link", "text": "Text"}[it["kind"]], "bold"),
                               label(" · ".join(f for f in facts if f), "dim", "setting-sub", ellipsize=True)))

        self.foot.append(button("Copy", lambda: self.copy(), "primary", tooltip="Enter, or a double click in the list"))
        self.foot.append(button("Paste", lambda: self.copy(paste=True), tooltip="Into the window under this one (Shift+Enter)"))
        rest = box(False, 2)
        rest.set_hexpand(True)
        rest.set_halign(Gtk.Align.END)
        if it["kind"] == "link":
            rest.append(button("Open", lambda: self.open_link(), "flat", tooltip="In the browser (Ctrl+O)"))
        rest.append(button("Unpin" if it["pinned"] else "Pin", lambda: self.toggle_pin(), "flat",
                           tooltip="Pinned ones stay when the history is cleared (Ctrl+P)"))
        rest.append(button("Edit", lambda: self.edit(), "flat", tooltip="In the editor; saved back to the history (Ctrl+E)"))
        rest.append(button("To phone", lambda: self.send_phone(), "flat", tooltip="Send it with LocalSend (Ctrl+S)"))
        self.delete_b = button("Delete", lambda: self.delete(), "flat", "danger", tooltip="Delete")
        rest.append(self.delete_b)
        self.foot.append(rest)

        if it["kind"] == "image":
            pic = Gtk.Picture.new_for_filename(it["path"])
            pic.set_content_fit(Gtk.ContentFit.SCALE_DOWN)
            pic.set_can_shrink(True)
            pic.set_vexpand(True)
            pic.set_size_request(-1, 300)
            self.detail.append(pic)
        else:
            text = it["text"] if len(it["text"]) < 20000 else it["text"][:20000] + "\n…"
            # tabs as spaces: Pango can't wrap at a tab stop, so a spreadsheet row (cells copied as tabs)
            # asked for 1000 px and the window grew past its size rule; spaces wrap, the columns still line up
            body = label(text.expandtabs(8), "clip-text", wrap=True)
            body.set_wrap_mode(Pango.WrapMode.WORD_CHAR)
            body.set_selectable(True)
            body.set_focusable(False)   # selectable labels take the focus (and the keys) otherwise
            body.set_valign(Gtk.Align.START)
            body.set_hexpand(True)
            self.detail.append(body)

    # ---- actions -----------------------------------------------------------------------------------------
    def copy(self, paste=False):
        it = self.current()
        if not it:
            return
        act(it["id"], "copy")
        self.close()
        if paste:   # once the panel is gone and the window under it has the focus again
            subprocess.Popen([sys.executable, os.path.abspath(__file__), "--paste"], start_new_session=True)

    def toggle_pin(self):
        it = self.current()
        if it:
            act(it["id"], "unpin" if it["pinned"] else "pin")
            self.reload()

    def delete(self):
        it = self.current()
        if not it:
            return
        if it["pinned"] and not self.ask("delete", self.delete_b, "Delete?"):
            return
        shown = [i["id"] for i in self.shown_items()]
        pos = shown.index(it["id"]) if it["id"] in shown else 0
        after = shown[pos + 1] if pos + 1 < len(shown) else shown[pos - 1] if pos else None

        def work():
            if it["pinned"]:   # elephant only removes unpinned items
                act(it["id"], "unpin")
            act(it["id"], "remove")
            GLib.idle_add(self.reload, lambda: setattr(self, "selected", after))
        threading.Thread(target=work, daemon=True).start()

    def clear_history(self):
        if not self.clear_b.get_visible() or not self.ask("clear", self.clear_b, "Clear all?"):
            return
        count = sum(not it["pinned"] for it in self.items)

        def work():
            # all at once, pinned items stay: one by one took up to a minute, and closing the window stopped it halfway
            elephant("activate", "clipboard;;remove_all;;")
            GLib.idle_add(self.say, f"Deleted {count} item{'s' * (count != 1)}; pinned ones kept")
            GLib.idle_add(self.reload)
        threading.Thread(target=work, daemon=True).start()

    def ask(self, what, b, question):
        """True if what was asked within the last 3 s (do it); otherwise ask: the button turns red."""
        if self.armed == what:
            self.disarm()
            return True
        self.disarm()
        self.armed, self.armed_button = what, (b, b.get_label())
        b.add_css_class("armed")
        b.set_label(question)
        self.armed_timer = GLib.timeout_add(3000, self.disarm)
        return False

    def disarm(self):
        if self.armed_timer:
            GLib.source_remove(self.armed_timer)
            self.armed_timer = 0
        if self.armed_button:
            b, text = self.armed_button
            b.remove_css_class("armed")
            b.set_label(text)
        self.armed, self.armed_button = None, None
        return False

    def edit(self):
        it = self.current()
        if it:
            threading.Thread(target=act, args=(it["id"], "edit"), daemon=True).start()
            self.close()

    def open_link(self):
        it = self.current()
        if it and it["kind"] == "link":
            url = it["text"].strip()
            url = url if "://" in url else "https://" + url
            subprocess.Popen(["xdg-open", url], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.close()

    def send_phone(self):
        it = self.current()
        if not it:
            return
        path = it["path"]
        if it["kind"] != "image":   # LocalSend sends files: the text as a .txt
            path = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "clipboard.txt")
            with open(path, "w") as f:
                f.write(it["text"])
        subprocess.Popen([os.path.expanduser("~/.local/bin/lsend"), "send", path], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()

    def toggle_pause(self):
        def work():
            elephant("activate", f"clipboard;;{'unpause' if self.paused else 'pause'};;")
            GLib.idle_add(self.reload)
        threading.Thread(target=work, daemon=True).start()

    # ---- keys --------------------------------------------------------------------------------------------
    def move(self, step):
        ids = [it["id"] for it in self.shown]
        if not ids:
            return
        pos = ids.index(self.selected) if self.selected in ids else 0
        pos = max(0, min(len(ids) - 1, pos + step))
        self.draw_to(pos + BATCH // 2)
        row = self.list.get_row_at_index(pos)
        self.list.select_row(row)
        row.grab_focus() if not self.typing() else None
        adj = self.scroll.get_vadjustment()   # keep the selected row in view while the search has the keys
        ok, rect = row.compute_bounds(self.list)
        if ok:
            y, h = rect.get_y(), rect.get_height()
            if y < adj.get_value():
                adj.set_value(y)
            elif y + h > adj.get_value() + adj.get_page_size():
                adj.set_value(y + h - adj.get_page_size())

    def key(self, keyval, state):
        ctrl = state & Gdk.ModifierType.CONTROL_MASK
        shift = state & Gdk.ModifierType.SHIFT_MASK
        name = Gdk.keyval_name(Gdk.keyval_to_lower(keyval)) or ""
        if keyval == Gdk.KEY_Escape:   # the search has the keyboard: gtkkit leaves Esc to the view
            self.search.set_text("") if self.search.get_text() else self.close()
        elif keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.copy(paste=bool(shift))
        elif keyval in (Gdk.KEY_Down, Gdk.KEY_Up, Gdk.KEY_Page_Down, Gdk.KEY_Page_Up):
            self.move({Gdk.KEY_Down: 1, Gdk.KEY_Up: -1, Gdk.KEY_Page_Down: 10, Gdk.KEY_Page_Up: -10}[keyval])
        elif ctrl and name in "12345" and len(name) == 1:
            self.set_tab(TABS[int(name) - 1][0])
        elif ctrl and keyval in (Gdk.KEY_Tab, Gdk.KEY_ISO_Left_Tab):
            keys = [k for k, _ in TABS]
            self.set_tab(keys[(keys.index(self.tab) + (-1 if shift else 1)) % len(keys)])
        elif ctrl and shift and keyval == Gdk.KEY_Delete:
            self.clear_history()
        elif keyval == Gdk.KEY_Delete and (not self.typing() or not self.search.get_text()):
            self.delete()
        elif ctrl and name == "p":
            self.toggle_pin()
        elif ctrl and name == "e":
            self.edit()
        elif ctrl and name == "o":
            self.open_link()
        elif ctrl and name == "s":
            self.send_phone()
        elif not self.typing() and not ctrl and self.items:
            ch = chr(Gdk.keyval_to_unicode(keyval) or 0)
            if not (ch.isprintable() and ch != "\0"):
                return False
            self.search.grab_focus()   # typing anywhere searches
            self.search.set_text(self.search.get_text() + ch)
            self.search.set_position(-1)
        else:
            return False
        return True


def make():
    return Clipboard()


def main():
    if sys.argv[1:] == ["--paste"]:
        return paste_later()
    run(make(), "panels.clip", (1040, 600))


if __name__ == "__main__":
    main()
