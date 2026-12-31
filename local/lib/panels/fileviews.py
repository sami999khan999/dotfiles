# fileviews.py — files that aren't only text, drawn to be read: what the app's file column (codepane.py) shows for a PDF,
# Markdown, a picture, a table, a Word or PowerPoint file, a notebook, an archive, a video or a sound.
#   kind(path)                "pdf", "md", … or "" (text, or nothing we draw)
#   SOURCE                    the kinds that are text too: they can be read as code as well
#   read(kind, path)          what's needed of it (in a thread); raises ValueError with what to say when it can't be shown
#   make(kind, data, path, zoom, said, go)    its widget: zoomed(z) sizes it, close() ends what it runs, scroller is what
#                             scrolls; said(words) is told what it is (the status bar), go(path) opens a file a link names
# Nothing in a file is run and nothing is fetched: a picture from the web in a README stays its words.
import csv, html, io, json, os, re, tarfile, threading, zipfile
from urllib.parse import quote, unquote
from xml.etree import ElementTree

import gi
from gtkkit import Gdk, Gio, GLib, Gtk, Pango, box, clear, label, scrolled
from gi.repository import GObject, Graphene, Gsk
import agentchat
import uikit

KINDS = {"pdf": "pdf", "ipynb": "book", "docx": "doc", "pptx": "doc",
         **dict.fromkeys(("md", "markdown", "mdx"), "md"), **dict.fromkeys(("csv", "tsv", "xlsx"), "table"),
         **dict.fromkeys(("png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico", "avif", "heic", "jxl", "tif", "tiff"), "image"),
         **dict.fromkeys(("mp4", "mkv", "webm", "mov", "avi", "m4v", "mp3", "ogg", "opus", "flac", "wav", "m4a"), "media"),
         **dict.fromkeys(("zip", "whl", "jar", "tar", "tgz", "tbz2", "txz"), "archive")}
TEXTS = {"md", "markdown", "mdx", "csv", "tsv", "svg", "ipynb"}
ROWS, COLUMNS = 5000, 60      # of a table shown
MOST = 40 << 20               # bytes read of one part of a file
WIDE = 820                    # px a page of words gets at most
HERE = "https://this.folder/"   # a link to a file beside it, as the chat's Markdown lets it through (only web links are links there)


def ending(path):
    name = os.path.basename(path).lower()
    return "tar" if re.search(r"\.tar\.(gz|bz2|xz)$", name) else name.rsplit(".", 1)[-1] if "." in name else ""


def kind(path):
    return KINDS.get(ending(path), "")


def is_text(path):
    return not kind(path) or ending(path) in TEXTS


def human(n):
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1000 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000


# ---- reading ---------------------------------------------------------------------------------------
def words_of(path):
    if os.path.getsize(path) > MOST:
        raise ValueError(f"Too big to show ({human(os.path.getsize(path))})")
    with open(path, encoding="utf-8-sig", errors="replace") as f:
        return f.read()


def read(kind, path):
    try:
        return {"pdf": read_pdf, "md": lambda p: tidy(words_of(p)), "book": read_book, "doc": read_doc, "table": read_table, "image": read_image,
                "media": lambda p: None, "archive": read_archive}[kind](path)
    except (OSError, GLib.Error, zipfile.BadZipFile, tarfile.TarError, ElementTree.ParseError, KeyError, IndexError, TypeError, AttributeError,
            json.JSONDecodeError, csv.Error, EOFError, RuntimeError, NotImplementedError) as e:
        print(f"fileviews: {path}: {e!r}", flush=True)
        raise ValueError("It can't be shown here") from e


def read_image(path):
    import imagegui
    what, drawn = imagegui.decode(path)
    if what == "anim":
        return what, drawn, drawn.get_width(), drawn.get_height()
    from gi.repository import GdkPixbuf
    w, h = (GdkPixbuf.Pixbuf.get_file_info(path)[1:] if ending(path) == "svg" else (0, 0))
    return what, drawn, w or drawn.get_width(), h or drawn.get_height()


def poppler(path):
    gi.require_version("Poppler", "0.18")
    from gi.repository import Poppler
    return Poppler.Document.new_from_file(Gio.File.new_for_path(path).get_uri(), None)


def read_pdf(path):
    try:
        doc = poppler(path)
    except GLib.Error as e:
        raise ValueError("It's locked with a password" if "ncrypted" in e.message else "It can't be shown here") from e
    return [tuple(doc.get_page(i).get_size()) for i in range(doc.get_n_pages())]


def part(z, name):
    """One file of a zipped one, never more than there's room for."""
    if z.getinfo(name).file_size > MOST:
        raise ValueError("Too big to show")
    return z.read(name)


def cell(text):
    return " ".join(str(text).split()).replace("|", "\\|")


def md_table(rows):
    across = max(map(len, rows))
    line = lambda r: "| " + " | ".join(cell(x) for x in [*r, *[""] * (across - len(r))]) + " |"
    return "\n".join([line(rows[0]), "|" + "---|" * across, *map(line, rows[1:])])


def read_doc(path):
    """A Word or PowerPoint file's words as Markdown: headings, lists, tables, bold. (Not its look: its own app has that.)"""
    tag = lambda e: e.tag.rsplit("}", 1)[-1]
    of = lambda e, name: [x for x in e.iter() if tag(x) == name]
    attr = lambda e, name: next((v for k, v in e.attrib.items() if k.rsplit("}", 1)[-1] == name), "")
    with zipfile.ZipFile(path) as z:
        if ending(path) == "pptx":
            out, names = [], [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
            for i, name in enumerate(sorted(names, key=lambda n: int(re.findall(r"\d+", n)[0])), 1):
                said = [s for p in of(ElementTree.fromstring(part(z, name)), "p") if (s := "".join(t.text or "" for t in of(p, "t")).strip())]
                out += [f"## {i}. {said[0] if said else 'A slide without words'}", *[f"- {s}" for s in said[1:]], "---"]
            return "\n\n".join(out[:-1])
        body = of(ElementTree.fromstring(part(z, "word/document.xml")), "body")[0]

    def said(p):
        words = ""
        for r in of(p, "r"):
            text = "".join("\n" if tag(t) == "br" else "\t" if tag(t) == "tab" else t.text or "" for t in r if tag(t) in ("t", "br", "tab"))
            bold = any(tag(b) == "b" and attr(b, "val") not in ("0", "false") for x in r if tag(x) == "rPr" for b in x)
            words += f"**{text}**" if bold and text.strip() and text == text.strip() else text
        return words.replace("****", "")
    out = []
    for e in body:
        if tag(e) == "p" and (words := said(e).strip()):
            look = next((attr(s, "val") for s in of(e, "pStyle")), "")
            deep = re.fullmatch(r"[Hh]eading ?([1-6])", look)
            listed = bool(of(e, "numPr"))
            out.append("#" * int(deep[1]) + " " + words.replace("**", "") if deep else f"# {words.replace('**', '')}" if look == "Title" else
                       f"- {words}" if listed else words)
        elif tag(e) == "tbl":
            rows = [[" ".join(filter(None, map(said, of(c, "p")))) for c in r if tag(c) == "tc"] for r in e if tag(r) == "tr"]
            if rows:
                out.append(md_table(rows))
    return "\n\n".join(out).replace("\n\n- ", "\n- ") or "*Nothing written in it*"


def read_book(path):
    d, out = json.loads(words_of(path)), []
    lang = ((d.get("metadata") or {}).get("kernelspec") or {}).get("language") or "python"
    joined = lambda x: "".join(x) if isinstance(x, list) else str(x or "")
    fence = lambda text, of="": f"~~~{of}\n" + text.strip("\n").replace("\n~~~", "\n ~~~") + "\n~~~"
    for c in d.get("cells") or []:
        text = joined(c.get("source"))
        if c.get("cell_type") == "markdown":
            out.append(tidy(text))
        elif text.strip():
            out.append(fence(text, lang))
        for o in c.get("outputs") or []:
            data = o.get("data") or {}
            shown = joined(o.get("text") or data.get("text/plain") or o.get("evalue"))
            if shown.strip():
                out.append(fence(re.sub(r"\x1b\[[\d;]*m", "", shown[:20000])))
    return "\n\n".join(out)


def read_table(path):
    if ending(path) != "xlsx":
        text = words_of(path)
        first = text.split("\n", 1)[0]
        split = "\t" if ending(path) == "tsv" else max(",;\t|", key=first.count)
        rows = []
        for r in csv.reader(io.StringIO(text), delimiter=split):
            rows.append(r[:COLUMNS])
            if len(rows) > ROWS:
                break
        return [("", rows)]
    tag = lambda e: e.tag.rsplit("}", 1)[-1]
    with zipfile.ZipFile(path) as z:
        xml = lambda n: ElementTree.fromstring(part(z, n))
        shared = [] if "xl/sharedStrings.xml" not in z.namelist() else \
            ["".join(t.text or "" for t in s.iter() if tag(t) == "t") for s in xml("xl/sharedStrings.xml") if tag(s) == "si"]
        where = {r.get("Id"): r.get("Target") for r in xml("xl/_rels/workbook.xml.rels")}
        out = []
        for s in [s for s in xml("xl/workbook.xml").iter() if tag(s) == "sheet"]:
            at = where[next(v for k, v in s.attrib.items() if k.endswith("}id"))]
            rows = []
            for r in (e for e in xml(at.lstrip("/") if at.startswith("/") else f"xl/{at}").iter() if tag(e) == "row"):
                row = []
                for c in r:
                    letters = re.match(r"[A-Z]*", c.get("r") or "")[0]
                    x = 0
                    for ch in letters:
                        x = x * 26 + ord(ch) - 64
                    if x > COLUMNS:
                        break
                    row += [""] * (x - 1 - len(row))   # (the empty ones aren't written)
                    v = next((e.text or "" for e in c if tag(e) == "v"), "")
                    row.append(shared[int(v)] if c.get("t") == "s" and v else "".join(t.text or "" for t in c.iter() if tag(t) == "t")
                               if c.get("t") == "inlineStr" else v)
                rows.append(row)
                if len(rows) > ROWS:
                    break
            out.append((s.get("name") or "Sheet", rows))
        return out


def read_archive(path):
    if ending(path) in ("zip", "whl", "jar"):
        with zipfile.ZipFile(path) as z:
            rows = [[i.filename, human(i.file_size), "%d-%02d-%02d" % i.date_time[:3]] for i in z.infolist()[:ROWS]]
    else:
        import datetime
        rows = []
        with tarfile.open(path) as t:
            for i in t:
                rows.append([i.name + "/" * i.isdir(), human(i.size), f"{datetime.date.fromtimestamp(i.mtime)}"])
                if len(rows) > ROWS:
                    break
    return [("", [["Name", "Size", "Changed"], *rows])]


# ---- Markdown, as GitHub has it: with HTML in it ------------------------------------------------------
PICTURE = "\ue010"   # a line of its own: this, the picture's path, this, its width


def tidy(text):
    """A README's Markdown without its HTML: that becomes the Markdown for it, or goes. Code is left alone."""
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if m:   # what's said about the file at its top
        text = f"~~~yaml\n{m[1]}\n~~~\n{text[m.end():]}"
    parts = re.split(r"(?ms)(^[ \t]*(?:```|~~~).*?^[ \t]*(?:```|~~~)[ \t]*$|`[^`\n]+`)", text)
    return re.sub(r"\n{3,}", "\n\n", "".join(p if i % 2 else _plain(p) for i, p in enumerate(parts)))


def _plain(t):
    def attr(tag, name):
        m = re.search(rf"\b{name}\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s>]+))", tag, re.I)
        return html.unescape(next((g for g in m.groups() if g is not None), "")) if m else ""

    def image(src, alt, wide=""):
        if re.match(r"[a-z][\w+.-]*:", src, re.I):   # (nothing is fetched: a badge is its words)
            return f" `{alt.strip()}` " if alt.strip() else ""
        return f"\n\n{PICTURE}{unquote(src.split('?')[0].split('#')[0])}{PICTURE}{re.sub(r'[^0-9%]', '', wide)}\n\n"
    t = re.sub(r"<!--.*?-->", "", t, flags=re.S)
    t = re.sub(r"\[\s*!\[([^\]]*)\]\(([^)\s]+)[^)]*\)\s*\]\([^)]*\)", lambda m: image(m[2], m[1]), t)   # a badge with a link
    t = re.sub(r"!\[([^\]]*)\]\(([^)\s]+)[^)]*\)", lambda m: image(m[2], m[1]), t)
    t = re.sub(r"<img\b[^>]*>", lambda m: image(attr(m[0], "src"), attr(m[0], "alt"), attr(m[0], "width")), t, flags=re.I)
    t = re.sub(r"<h([1-6])\b[^>]*>(.*?)</h\1>", lambda m: f"\n\n{'#' * int(m[1])} {' '.join(m[2].split())}\n\n" if m[2].strip() else "", t, flags=re.S | re.I)
    t = re.sub(r"<a\b[^>]*>(.*?)</a>", lambda m: m[1] if PICTURE in m[1] or "`" in m[1] or not m[1].strip() or not attr(m[0], "href") else
               f"[{' '.join(m[1].split())}]({attr(m[0], 'href')})", t, flags=re.S | re.I)
    for tag, mark in (("b|strong", "**"), ("i|em", "*"), ("code|kbd|samp", "`")):
        t = re.sub(rf"<({tag})\b[^>]*>\s*(.*?)\s*</\1>", lambda m, k=mark: f"{k}{m[2]}{k}" if m[2] else "", t, flags=re.S | re.I)
    t = re.sub(r"<summary\b[^>]*>\s*(.*?)\s*</summary>", lambda m: "\n\n**" + m[1].replace("**", "") + "**\n\n", t, flags=re.S | re.I)
    t = re.sub(r"<br\s*/?>[ \t]*\n?", "\n", t, flags=re.I)
    t = re.sub(r"[ \t]*<li\b[^>]*>\s*", "\n- ", t, flags=re.I)
    t = re.sub(r"[ \t]*</?(p|div|table|thead|tbody|tr|ul|ol|details|center|picture|section|blockquote)\b[^>]*>[ \t]*", "\n\n", t, flags=re.I)
    t = re.sub(r"[ \t]*</?(?:td|th|source|sub|sup|span|font|hr|li|small|u|s|del|ins|a|video)\b[^>]*>", "", t, flags=re.I)
    t = re.sub(r"(?m)^(>\s*)\[!(\w+)\]\s*$", lambda m: f"{m[1]}**{m[2].capitalize()}**  ", t)
    t = re.sub(r"(?m)^(\s*[-*+] )\[([ xX])\] ", lambda m: m[1] + ("\u2611 " if m[2] != " " else "\u2610 "), t)
    # a link to a file beside it (not #a-heading: there's nowhere to go)
    t = re.sub(r"\[([^\]\n]+)\]\(#[^)]*\)", r"\1", t)
    t = re.sub(r"\[([^\]\n]+)\]\((?![a-zA-Z][\w+.-]*:)([^)\s#]+)(#[^)\s]*)?\)", lambda m: f"[{m[1]}]({HERE}{quote(unquote(m[2]))})", t)
    return html.unescape(t)


# ---- the widgets -----------------------------------------------------------------------------------
class Shown(Gtk.Box):
    """What each of them is. zoomed(z): 1 is its usual size; close(): it goes."""
    scroller = None

    def __init__(self, said):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.said = said

    def zoomed(self, z):
        pass

    def close(self):
        pass


class Shot(Gtk.Widget):
    """A picture in a page, as wide as there's room and as tall as that makes it (a Gtk.Picture asks for no height of its own)."""
    __gtype_name__ = "FilePageShot"

    def __init__(self, drawn, w, h):
        super().__init__(css_classes=["file-shot"], overflow=Gtk.Overflow.HIDDEN)
        self.drawn, self.w, self.h = drawn, max(1, w), max(1, h)

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, way, room):
        if way == Gtk.Orientation.HORIZONTAL:
            return min(40, self.w), self.w, -1, -1
        tall = round(self.h * min(1, (room if room > 0 else self.w) / self.w))
        return tall, tall, -1, -1

    def do_snapshot(self, snap):
        k = min(1, self.get_width() / self.w)
        w, h = self.w * k, self.h * k
        snap.append_scaled_texture(self.drawn, Gsk.ScalingFilter.TRILINEAR, Graphene.Rect().init((self.get_width() - w) / 2, 0, w, h))


class Words(Shown):
    """Markdown as the chat draws it, its pictures in it. (Its size is the stylesheet's: codepane's zoom.)"""

    def __init__(self, text, path, said, go):
        super().__init__(said)
        self.go, self.folder = go, os.path.dirname(path)
        page = agentchat.Texts(0, ("chat-answer", "file-page"))
        for i, bit in enumerate(re.split(rf"{PICTURE}([^{PICTURE}\n]*){PICTURE}(\d*%?)", text)):
            if i % 3 == 0:
                for w in agentchat.markdown(bit.strip("\n")) if bit.strip() else ():
                    page.append(w)
                    self.linked(w)
            elif i % 3 == 1:
                at = os.path.normpath(os.path.join(self.folder, bit.lstrip("/")))
                shot = self.picture(at) if os.path.isfile(at) else None
                if shot:
                    page.append(shot)
        self.scroller = scrolled(agentchat.Clamp(page, WIDE, 200))
        page.adj = self.scroller.get_vadjustment()
        self.append(self.scroller)
        n = len(re.findall(r"\w+", text))
        said(f"{n:,} word{'s' * (n != 1)}")

    def picture(self, at):
        try:
            _what, drawn, w, h = read_image(at)
        except (ValueError, GLib.Error, OSError):
            return None
        if _what == "anim":
            drawn = Gdk.Texture.new_for_pixbuf(drawn.get_static_image())
        return agentchat.Clamp(Shot(drawn, w, h), min(w, WIDE), 40)

    def linked(self, w):
        """Its links to files go there; the rest open as always."""
        if isinstance(w, Gtk.Label):
            if HERE in w.get_label():
                w.set_markup(w.get_label().replace(f'title="{HERE}', 'title="'))
                w.connect("activate-link", lambda _w, uri: uri.startswith(HERE) and (self.go(os.path.normpath(os.path.join(
                    self.folder, unquote(html.unescape(uri[len(HERE):])).lstrip("/")))) or True))
            return
        for c in agentchat.children_of(w):
            self.linked(c)


class Image(Shown):
    """A picture: as wide as there's room (never blown up), or zoomed from there."""

    def __init__(self, data, path, zoom, said):
        super().__init__(said)
        what, drawn, self.w, self.h = data
        self.z, self.tick = zoom, 0
        self.shot = Gtk.Picture(can_shrink=True, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER, css_classes=["file-shot"])
        self.scroller = Gtk.ScrolledWindow(child=self.shot, hexpand=True, vexpand=True)
        self.append(self.scroller)
        for a in (self.scroller.get_hadjustment(), self.scroller.get_vadjustment()):
            a.connect("notify::page-size", lambda *_: GLib.idle_add(self.fit))
        if what == "anim":
            self.frames = drawn.get_iter(None)
            self.shot.connect("map", lambda *_: self.play())
            self.shot.connect("unmap", lambda *_: self.close())
            self.shot.set_paintable(Gdk.Texture.new_for_pixbuf(self.frames.get_pixbuf()))
        else:
            self.shot.set_paintable(drawn)
        said(f"{self.w:,} \u00d7 {self.h:,} \u00b7 {human(os.path.getsize(path))}")

    def play(self):
        self.close()

        def step():
            self.frames.advance(None)
            self.shot.set_paintable(Gdk.Texture.new_for_pixbuf(self.frames.get_pixbuf()))
            self.tick = GLib.timeout_add(max(20, self.frames.get_delay_time()), step)
            return False
        self.tick = GLib.timeout_add(max(20, self.frames.get_delay_time()), step)

    def close(self):
        if self.tick:
            GLib.source_remove(self.tick)
            self.tick = 0

    def fit(self):
        wide, high = (a.get_page_size() - 32 for a in (self.scroller.get_hadjustment(), self.scroller.get_vadjustment()))
        if wide > 0 and high > 0:
            k = min(1, wide / max(1, self.w), high / max(1, self.h)) * self.z
            self.shot.set_size_request(max(1, round(self.w * k)), max(1, round(self.h * k)))
        return False

    def zoomed(self, z):
        self.z = z
        self.fit()


class Page(Gtk.Widget):
    """One page of a PDF: white, until its picture is there."""
    __gtype_name__ = "FilePdfPage"

    def __init__(self, size):
        super().__init__(halign=Gtk.Align.CENTER, css_classes=["file-pdf-page"], overflow=Gtk.Overflow.HIDDEN)
        self.size, self.k, self.drawn, self.at, self.marks, self.on = size, 1, None, 0, [], None

    def sized(self, k):
        self.k = k
        self.set_size_request(round(self.size[0] * k), round(self.size[1] * k))

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        area = Graphene.Rect().init(0, 0, w, h)
        paper = Gdk.RGBA()
        paper.parse("white")
        snap.append_color(paper, area)
        if self.drawn:
            snap.append_texture(self.drawn, area)
        for n, (x1, y1, x2, y2) in enumerate(self.marks):   # what was looked for (a PDF counts from its foot)
            c = Gdk.RGBA()
            c.parse("rgba(255,150,0,.55)" if n == self.on else "rgba(255,220,0,.35)")
            snap.append_color(c, Graphene.Rect().init(x1 * self.k, h - y2 * self.k, (x2 - x1) * self.k, (y2 - y1) * self.k))


class Pdf(Shown):
    """Its pages under each other, as wide as there's room. Those in sight are drawn, by a thread of its own (poppler works on
    a document in one at a time), and given back once they're far."""
    GAP, EDGE = 12, 16

    def __init__(self, sizes, path, zoom, said):
        super().__init__(said)
        self.z, self.path, self.want, self.ready, self.ended, self.hits, self.nth = zoom, path, [], threading.Condition(), False, [], -1
        self.pages = [Page(s) for s in sizes]
        self.inner = box(True, self.GAP, *self.pages)
        for edge in ("top", "bottom", "start", "end"):
            getattr(self.inner, f"set_margin_{edge}")(self.EDGE)
        self.scroller = Gtk.ScrolledWindow(child=self.inner, hexpand=True, vexpand=True)
        self.append(self.scroller)
        self.wide, self.adj = 0, self.scroller.get_vadjustment()
        self.scroller.get_hadjustment().connect("notify::page-size", lambda *_: GLib.idle_add(self.fit))
        self.adj.connect("value-changed", lambda *_: self.look())
        self.adj.connect("changed", lambda *_: GLib.idle_add(self.look))
        threading.Thread(target=self.work, daemon=True).start()

    def close(self):
        with self.ready:
            self.ended = True
            self.ready.notify()

    def fit(self, force=False):
        wide = self.scroller.get_hadjustment().get_page_size() - 2 * self.EDGE
        if self.pages and wide > 0 and (force or abs(wide - self.wide) > 1):
            self.wide, at = wide, self.place()
            for p in self.pages:
                p.sized(min(wide / max(q.size[0] for q in self.pages), 1.6) * self.z)
            GLib.timeout_add(30, lambda: self.back(*at) or False)   # (once it has its new height)
        return False

    def tops(self):
        y = self.EDGE
        for p in self.pages:
            h = round(p.size[1] * p.k)
            yield y, h
            y += h + self.GAP

    def place(self):
        """(the page at the top of the view, how far down it)."""
        for i, (y, h) in enumerate(self.tops()):
            if y + h > self.adj.get_value():
                return i, (self.adj.get_value() - y) / max(1, h)
        return 0, 0

    def back(self, i, far):
        y, h = list(self.tops())[i]
        self.adj.set_value(y + far * h if i or far > 0 else 0)
        self.look()

    def look(self):
        if self.ended or not self.wide:
            return False
        top, high, want, now = self.adj.get_value(), self.adj.get_page_size(), [], 1
        scale = self.get_scale_factor()
        for i, (y, h) in enumerate(self.tops()):
            p, away = self.pages[i], max(y - top - high, top - y - h, 0)
            if y <= top + high / 2:
                now = i + 1
            if away > 3 * high:
                p.drawn, p.at = None, 0
            elif away < high and p.at != p.k * scale:
                want.append((away, i, p.k * scale))
        self.said(f"Page {now} of {len(self.pages)}")
        with self.ready:
            self.want = sorted(want)
            self.ready.notify()
        return False

    def work(self):
        import cairo
        doc = poppler(self.path)
        while True:
            with self.ready:
                while not self.want and not self.ended:
                    self.ready.wait()
                if self.ended:
                    return
                job = self.want.pop(0)
            if job[0] == "find":
                hits = []
                for i in range(len(self.pages)):
                    if self.ended:
                        return
                    hits += [(i, (r.x1, min(r.y1, r.y2), r.x2, max(r.y1, r.y2))) for r in doc.get_page(i).find_text(job[1])]
                GLib.idle_add(job[2], job[1], hits)
                continue
            _away, i, k = job
            page = doc.get_page(i)
            w, h = page.get_size()
            draw = min(k, (16e6 / (w * h)) ** .5)   # (16 million points at most, 64 MB)
            pic = cairo.ImageSurface(cairo.FORMAT_ARGB32, max(1, round(w * draw)), max(1, round(h * draw)))
            c = cairo.Context(pic)
            c.set_source_rgb(1, 1, 1)
            c.paint()
            c.scale(pic.get_width() / w, pic.get_height() / h)
            page.render(c)
            pic.flush()
            drawn = Gdk.MemoryTexture.new(pic.get_width(), pic.get_height(), Gdk.MemoryFormat.B8G8R8A8_PREMULTIPLIED,
                                          GLib.Bytes.new(bytes(pic.get_data())), pic.get_stride())
            GLib.idle_add(self.drew, i, k, drawn)

    def drew(self, i, k, drawn):
        p = self.pages[i]
        p.drawn, p.at = drawn, k
        p.queue_draw()
        return False

    def zoomed(self, z):
        self.z = z
        self.fit(True)

    def find(self, text, done):
        """done(how many): marked, the first gone to."""
        self.sought = text

        def found(what, hits):
            if what == self.sought and not self.ended:
                self.hits, self.nth = hits, -1
                for i, p in enumerate(self.pages):
                    p.marks, p.on = [r for j, r in hits if j == i], None
                    p.queue_draw()
                self.step(1)
                done()
            return False
        if not text:
            return found(text, [])
        with self.ready:
            self.want = [w for w in self.want if w[0] != "find"]
            self.want.insert(0, ("find", text, found))
            self.ready.notify()

    def step(self, by):
        if not self.hits:
            return
        if self.nth >= 0:
            self.pages[self.hits[self.nth][0]].on = None
            self.pages[self.hits[self.nth][0]].queue_draw()
        self.nth = (self.nth + by) % len(self.hits)
        i, r = self.hits[self.nth]
        p = self.pages[i]
        p.on = [j for j, _ in self.hits[:self.nth]].count(i)
        p.queue_draw()
        self.adj.set_value(list(self.tops())[i][0] + (p.size[1] - r[3]) * p.k - self.adj.get_page_size() / 3)


class Row(GObject.Object):
    __gtype_name__ = "FileTableRow"

    def __init__(self, n, cells):
        super().__init__()
        self.n, self.cells = n, cells


class Table(Shown):
    """Rows and columns, the first row their names; a sheet each for a workbook."""

    def __init__(self, sheets, path, said):
        super().__init__(said)
        self.sheets, self.holder = sheets, box(True, 0)
        if len(sheets) > 1:
            from gtkkit import dropdown
            pick = dropdown([(i, name) for i, (name, _rows) in enumerate(sheets)], 0, self.show)
            pick.set_halign(Gtk.Align.START)
            self.append(box(False, 0, pick, classes=("file-sheets",)))
        self.append(self.holder)
        self.show(0)

    def show(self, at):
        clear(self.holder)
        rows = self.sheets[at][1]
        if not rows:
            self.said("Empty")
            return self.holder.append(uikit.empty("\uf0ce", "Nothing in it"))
        head, body = rows[0], rows[1:ROWS + 1]
        store = Gio.ListStore(item_type=Row)
        store.splice(0, 0, [Row(i, r) for i, r in enumerate(body, 1)])
        view = Gtk.ColumnView(model=Gtk.NoSelection(model=store), css_classes=["file-table"])
        across = max(map(len, rows))
        number = re.compile(r"[-+$\u20ac\u00a3]?[\d.,\s]+%?$")
        for x in range(-1, across):
            some = [r[x] for r in body[:60] if x < len(r) and r[x]] if x >= 0 else []
            right = x < 0 or bool(some) and all(number.match(s) for s in some)
            make = Gtk.SignalListItemFactory()
            make.connect("setup", lambda _f, item, right=right, x=x: item.set_child(Gtk.Label(
                xalign=1 if right else 0, ellipsize=Pango.EllipsizeMode.END, single_line_mode=True, css_classes=["file-cell", *(["file-nth"] if x < 0 else [])])))

            def fill(_f, item, x=x):
                row, w = item.get_item(), item.get_child()
                text = str(row.n) if x < 0 else row.cells[x] if x < len(row.cells) else ""
                w.set_text(" ".join(text.split())[:300])
                w.set_tooltip_text(text[:2000] if len(text) > 30 else None)
            make.connect("bind", fill)
            name = "" if x < 0 else head[x] if x < len(head) else ""
            col = Gtk.ColumnViewColumn(title=" ".join(name.split())[:60], factory=make, resizable=x >= 0)
            longest = max([len(name) + 1, *map(len, some)]) if x >= 0 else len(str(len(body)))
            col.set_fixed_width(max(44, min(280, 22 + 8 * longest)))
            view.append_column(col)
        self.scroller = Gtk.ScrolledWindow(child=view, hexpand=True, vexpand=True)
        self.holder.append(self.scroller)
        more = "+" if len(rows) > ROWS else ""
        self.said(f"{len(body):,}{more} row{'s' * (len(body) != 1)} \u00b7 {across} column{'s' * (across != 1)}")


class Media(Shown):
    """A video or a sound, with its controls: it plays when you press it, and stops once it's out of sight."""

    def __init__(self, path, said):
        super().__init__(said)
        self.stream = Gtk.MediaFile.new_for_filename(path)
        if ending(path) in ("mp3", "ogg", "opus", "flac", "wav", "m4a"):
            self.append(uikit.empty("\uf001", os.path.basename(path), None))
            play = Gtk.MediaControls(media_stream=self.stream, css_classes=["file-sound"])
        else:
            play = Gtk.Video(media_stream=self.stream, autoplay=False, hexpand=True, vexpand=True)
        self.append(play)
        self.connect("unmap", lambda *_: self.stream.pause())
        said(human(os.path.getsize(path)))

    def close(self):
        self.stream.pause()
        self.stream.clear()


def make(kind, data, path, zoom, said, go):
    if kind == "pdf":
        return Pdf(data, path, zoom, said)
    if kind == "image":
        return Image(data, path, zoom, said)
    if kind in ("table", "archive"):
        return Table(data, path, said)
    if kind == "media":
        return Media(path, said)
    return Words(data, path, said, go)
