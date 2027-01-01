#!/usr/bin/env python3
# filesgui.py — Files, the file manager (Super + E, workspace 7): the panels' look, in every colour theme.
#   filesgui.py [folder]      opens there (the running one goes there: xdg-open of a folder lands here)
# Places and drives on the left; a path bar, the folder as a sortable table (folders first) or a grid of icons and
# the pictures themselves (the two buttons beside the filter, Ctrl+1 / Ctrl+2), a filter.
# Open, rename, new folder / file (the + button, Ctrl+Shift+N / Ctrl+N), copy / cut / paste (also to and from other apps, as file URIs), to the
# trash (permanently with Shift+Delete, or where a drive has no trash, after asking), a terminal here.
# The folder is watched: what changes in it shows by itself. A details pane (Ctrl+I) on the right: what's
# selected (or the folder) — size (a folder's added up), dates, permissions, owner, an image's size.
# In the filter ↑ / ↓ move through what matches and Enter opens it. Remembered (~/.local/state/files): the
# last folder, list or grid, whether hidden files show and whether the details pane does.
import collections, functools, gc, grp, itertools, json, os, pwd, shutil, stat, subprocess, sys, threading, time, unicodedata

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Stays, Gdk, Gio, GLib, Gtk, Pango, PanelApp, View, box, button, clear, collect, draw_icon, icon, label, scrolled, styled, themelib
from uiframe import split
from uikit import empty, segments
from gi.repository import GdkPixbuf, GObject, Graphene

HOME = os.path.expanduser("~")
MODERN = True   # one layout in every style
DRAWN = themelib.style() != themelib.TERMINAL   # the list's icons: the style's pictures, or the font's glyphs
STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or f"{HOME}/.local/state", "files", "state.json")
G_FOLDER, G_FILE, G_LINK = "\uf07b", "\uf15b", "\uf0c1"
G_HOME, G_DRIVE, G_ROOT, G_UP = "\uf015", "\uf0a0", "\uf0a0", "\uf062"
G_INFO, G_MANY, G_NEW = "\uf05a", "\uf0c5", "\uf067"
G_LIST, G_GRID, G_SORT = "\uf03a", "\U000f0570", "\uf0dc"
TILE_W, TILE_H = 112, 76   # a grid tile's picture, px
THUMBS_KEPT = 400
THUMB_THREADS = 3
THUMB_SLOW = 0.03          # s: a picture that takes longer is kept in ~/.cache/thumbnails, for the next time
ICON_BYTES = 64 << 10      # a file over this isn't a picture smaller than its tile
FIRST, STEP = 60, 40       # a big folder's first files, shown before the rest are in; then so many between two frames…
READY = 260                # …until GTK has all the rows it keeps ready out of sight: the others cost it next to nothing
THUMB_MAX = 100 << 20      # a bigger picture file keeps its icon: it isn't worth decoding for a tile
SORTS = (("name", "Name"), ("size", "Size"), ("mtime", "Modified"), ("type", "Type"))
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()   # English, like the rest (not the locale's)
# a file's glyph and its colour, by extension (Nerd Font; the rest: G_FILE, dim)
KINDS = [({"png", "jpg", "jpeg", "gif", "webp", "svg", "bmp", "ico", "avif", "heic"}, "\uf1c5", "magenta"),
         ({"mp4", "mkv", "webm", "mov", "avi"}, "\uf1c8", "magenta"),
         ({"mp3", "flac", "ogg", "wav", "m4a", "opus"}, "\uf1c7", "magenta"),
         ({"zip", "tar", "gz", "xz", "zst", "bz2", "7z", "rar", "tgz"}, "\uf1c6", "amber"),
         ({"pdf"}, "\uf1c1", "red"),
         ({"py", "js", "ts", "tsx", "jsx", "lua", "sh", "fish", "rs", "go", "c", "h", "cpp", "java", "rb", "php",
           "html", "css", "scss", "vue", "svelte"}, "\uf121", "cyan"),
         ({"json", "toml", "yaml", "yml", "conf", "ini", "jsonc", "xml", "env", "lock"}, "\ue615", "amber"),
         ({"md", "txt", "rst", "log", "csv"}, "\uf15c", "sub")]
CSS = """
.files-side > row { padding: 5px 10px; }
.files-side > row.place-head { padding: 12px 10px 4px 10px; }
.place-head-text { color: #565f89; font-weight: 700; font-size: 9pt; }
.place-glyph { min-width: 18px; color: #6b8fe0; }
.crumbs button.flat { padding: 3px 6px; }
.crumbs button.flat, .crumbs button.flat label { color: #a9b1d6; font-weight: 400; }
.crumbs button.flat:hover label { color: #c0caf5; }
.crumbs button.crumb-here label { color: #c0caf5; font-weight: 700; }
.crumbs button.crumb-start .icon { margin-right: 0; }
.crumbs button.crumb-start label.icon { color: #6b8fe0; }
.crumbs button.crumb-start.crumb-here .icon { margin-right: 6px; }
.crumb-sep { color: #565f89; font-size: 7pt; }
.files columnview, .files columnview listview { background: transparent; color: #c0caf5; }
.files columnview > header > button { background: transparent; border: none; box-shadow: none; color: #a9b1d6; padding: 4px 8px; }
.files columnview > header > button:hover { color: #c0caf5; }
.files columnview > header > button label { color: #a9b1d6; font-size: 9pt; opacity: 1; }
.files columnview listview { padding-top: 3px; }
.files columnview listview > row { padding: 0; margin-bottom: 2px; }
.files columnview listview > row:hover { background: alpha(#292e42, .45); }
.files columnview listview > row:selected { background: #292e42; color: #c0caf5; }
.files columnview listview > row > cell { padding: 3px 8px; }
.files columnview rubberband { background: alpha(#6b8fe0, .14); border: 1px solid alpha(#6b8fe0, .7); }   /* drag to select */
.files gridview { background: transparent; color: #c0caf5; }
.files gridview > child { padding: 0; margin: 2px; background: transparent; }
.files gridview > child:hover { background: alpha(#292e42, .45); }
.files gridview > child:selected { background: #292e42; color: #c0caf5; }
.files gridview rubberband { background: alpha(#6b8fe0, .14); border: 1px solid alpha(#6b8fe0, .7); }
.file-tile { padding: 10px 8px 8px 8px; }
.tile-glyph { font-size: 32pt; }
.view-switch button { padding: 2px 9px; }
.file-glyph { min-width: 18px; }
.prompt { border-bottom: 1px solid alpha(#3b4261, .7); padding: 2px 2px 8px 2px; }
.menu-btn { padding: 4px 14px; }
popover.files-menu > contents { padding: 4px; }
.info { color: #565f89; padding-top: 6px; }
button.danger-fill { background: alpha(#f7768e, .16); color: #f7768e; }
button.danger-fill:hover { background: alpha(#f7768e, .26); }
.files-details { border-left: 1px solid alpha(#3b4261, .7); }
.details-glyph { font-size: 30pt; }
.details-name { color: #c0caf5; font-weight: 700; }
.details-key { color: #565f89; }
.details-val { color: #a9b1d6; }
"""


def human(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def when(t):
    lt, now = time.localtime(t), time.localtime()
    hm = f"{lt.tm_hour:02d}:{lt.tm_min:02d}"
    if lt[:3] == now[:3]:
        return f"Today {hm}"
    if time.localtime(time.time() - 86400)[:3] == lt[:3]:
        return f"Yesterday {hm}"
    day = f"{lt.tm_mday:02d} {MONTHS[lt.tm_mon - 1]}"
    return f"{day} {hm}" if lt.tm_year == now.tm_year else f"{day} {lt.tm_year}"


def when_full(t):
    lt = time.localtime(t)
    return f"{lt.tm_mday} {MONTHS[lt.tm_mon - 1]} {lt.tm_year}, {lt.tm_hour:02d}:{lt.tm_min:02d}"


def plural(n, word):
    return f"{n:,} {word}{'s' * (n != 1)}"


BY_EXT = {ext: (glyph, cls) for exts, glyph, cls in KINDS for ext in exts}


@functools.lru_cache(1000)
def type_name(ctype):
    return Gio.content_type_get_description(ctype)


def kind_of(name, is_dir):
    if is_dir:
        return G_FOLDER, "accent", "Folder"
    ext = name.rsplit(".", 1)[-1].lower() if "." in name[1:] else ""
    glyph, cls = BY_EXT.get(ext, (G_FILE, "dim"))
    ctype = Gio.content_type_guess(name, None)[0]
    return glyph, cls, type_name(ctype) if ctype else (ext.upper() or "File")


ARCHIVES = (".zip", ".tar", ".tar.gz", ".tgz", ".tar.xz", ".txz", ".tar.zst", ".tzst", ".tar.bz2", ".tbz2",
            ".7z", ".rar", ".gz", ".xz", ".zst", ".bz2", ".cpio", ".iso", ".jar", ".apk", ".deb")


def is_archive(name, is_dir):
    return not is_dir and name.lower().endswith(ARCHIVES)


def archive_stem(name):
    """The name without its archive extension ("a.tar.gz" → "a"); the name as it is otherwise."""
    low = name.lower()
    ext = max((x for x in ARCHIVES if low.endswith(x)), key=len, default="")
    return name[:len(name) - len(ext)] or name if ext else name


def bsdtar_error(stderr):
    """bsdtar's first complaint, without its name (its last line is only "Error exit delayed…")."""
    first = next((l for l in stderr.splitlines() if l.strip()), "bsdtar failed")
    return first.removeprefix("bsdtar: ")


def free_name(folder, name):
    """name in folder, or "name (2)", "name (3)"… if it's taken."""
    if not os.path.lexists(os.path.join(folder, name)):
        return name
    stem, dot, ext = name.rpartition(".") if "." in name[1:] else (name, "", "")
    for n in range(2, 10000):
        cand = f"{stem} ({n}){dot}{ext}"
        if not os.path.lexists(os.path.join(folder, cand)):
            return cand
    return name


class Entry(GObject.Object):
    """One row: a file or folder of the shown folder."""
    def __init__(self, folder, de):
        super().__init__()
        self.name, self.path = de.name, os.path.join(folder, de.name)
        self.link = de.is_symlink()
        try:
            self.is_dir = de.is_dir()   # a link to a folder is a folder
            st = de.stat()
            self.size, self.mtime = st.st_size, st.st_mtime
        except OSError:   # a broken link
            self.is_dir, self.size, self.mtime = False, 0, 0
        self.glyph, self.cls, self.type = kind_of(self.name, self.is_dir)
        self.count = None   # a folder's item count, filled in after
        self.hidden = self.name.startswith(".")
        self.key = self.name.casefold()


SORT_KEYS = {"name": lambda e: e.key, "size": lambda e: (e.count if e.is_dir else e.size) or 0,
             "mtime": lambda e: e.mtime, "type": lambda e: e.type.casefold()}


class Thumbs:
    """The pictures in a grid's tiles, made in a few threads: only those in view and a view's height either way, the nearest
    first (GTK's grid has hundreds of tiles ready out of sight: a folder of screenshots made them all, the ones in view
    last). They end when there's nothing left to make: a closed file picker leaves none behind."""
    def __init__(self):
        self.scroller, self.looking, self.threads = None, 0, 0
        self.lock = threading.Lock()
        self.want, self.busy = [], set()   # busy: what's being made
        self.made = collections.OrderedDict()   # (path, mtime) → its texture, None: it can't be drawn
        self.tiles = {}   # (path, mtime) → the tiles showing it

    def show(self, tile, e):
        """The entry's picture in a tile, now or once it's made; the tile keeps its icon until then."""
        self.drop(tile)
        if e.is_dir or not e.mtime or e.size > THUMB_MAX or e.glyph not in (KINDS[0][1], KINDS[1][1]):
            return
        key = tile.key = (e.path, e.mtime)
        if key in self.made:
            self.made.move_to_end(key)
            tile.picture(self.made[key])
            return
        self.tiles.setdefault(key, set()).add(tile)
        self.look_soon()

    def follow(self, scroller):
        """The scroller the tiles are in: another part of it in view wants other pictures."""
        self.scroller = scroller.weak_ref()   # (weak: its adjustment holds this, a closed picker would never go)
        scroller.connect("map", lambda *_: self.look_soon())
        for what in ("value-changed", "changed"):
            scroller.get_vadjustment().connect(what, lambda *_: self.look_soon())

    def look_soon(self):
        if self.tiles and not self.looking:   # not put off by each step of a scroll: pictures come while it moves
            self.looking = GLib.timeout_add(40, self.look)

    def look(self, wait=40):
        self.looking = 0
        scroller, near = self.scroller(), []
        if not scroller or not scroller.get_mapped():   # the list is shown: looked at again once the grid is
            return False
        height, unplaced = scroller.get_height(), False
        for key, tiles in self.tiles.items():
            for tile in tiles:
                if not tile.get_mapped():
                    continue
                if not tile.get_height():   # not laid out yet: it says it's at the top, as all of them do
                    unplaced = True
                    continue
                ok, at = tile.compute_bounds(scroller)
                if ok:
                    top = at.get_y()
                    away = max(top - height, -top - at.get_height(), 0)   # 0: in view
                    if away <= height:
                        near.append((away, top, at.get_x(), key))
        if unplaced and not near and wait < 10000:   # a busy PC may take a while to lay them out
            self.looking = GLib.timeout_add(wait, self.look, wait * 2)
        near.sort(reverse=True)   # the threads take from the end
        with self.lock:
            self.want = [n[-1] for n in near if n[-1] not in self.busy]
            more = min(len(self.want), THUMB_THREADS - self.threads)
            if more <= 0:
                return False
            self.threads += more
        import imagegui   # here, not in the thread: it defines widgets
        for _ in range(more):
            threading.Thread(target=self.work, args=(imagegui,), daemon=True).start()
        return False

    def drop(self, tile):
        """The tile shows something else, or went out of view: what nobody waits for isn't made."""
        key, tile.key = tile.key, None
        tile.picture(None)
        waiting = self.tiles.get(key)
        if waiting:
            waiting.discard(tile)
            if not waiting:
                del self.tiles[key]
                with self.lock:
                    if key in self.want:
                        self.want.remove(key)

    def work(self, images):
        while True:
            with self.lock:
                if not self.want:
                    self.threads -= 1
                    return
                key = self.want.pop()
                self.busy.add(key)
            path, mtime = key
            tex = None
            try:
                pb = images.cached_thumb(path, mtime)   # a video only has the one another app made
                if not pb and kind_of(path, False)[0] == KINDS[0][1]:
                    began = time.monotonic()
                    w = h = 0
                    if os.path.getsize(path) < ICON_BYTES:   # asking a photo's size decodes all of it, a second time
                        _fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
                    if 0 < w <= TILE_W and 0 < h <= TILE_H:   # an icon: its own size, not blown up
                        pb = GdkPixbuf.Pixbuf.new_from_file(path)
                    else:
                        pb = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, TILE_W * 2, TILE_H * 2, True)
                        pb = pb.apply_embedded_orientation() or pb
                        if time.monotonic() - began > THUMB_SLOW:
                            images.keep_thumb(path, mtime, pb)
                if pb:
                    tex = images.texture(pb.apply_embedded_orientation() or pb)
            except (GLib.Error, OSError, TypeError):
                pass
            GLib.idle_add(self.done, key, tex)

    def done(self, key, tex):
        with self.lock:
            self.busy.discard(key)
        self.made[key] = tex
        while len(self.made) > THUMBS_KEPT:
            self.made.popitem(last=False)
        for tile in self.tiles.pop(key, ()):
            tile.picture(tex)
        return False


def letters(text):
    """The text's characters as they're seen: a mark (a vowel sign, an accent, a joined emoji) stays with its letter."""
    out = []
    for c in text:
        if out and (unicodedata.category(c)[0] == "M" or c == "\u200d" or out[-1][-1] == "\u200d"):
            out[-1] += c
        else:
            out.append(c)
    return out


def most(n, fits):
    """The largest i up to n with fits(i), 0 if none: a longer text is never narrower."""
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        lo, hi = (mid, hi) if fits(mid) else (lo, mid - 1)
    return lo


def name_lines(name, width, wide):
    """A file's name in one or two lines, as file managers write it: broken after a space, _ or - or before the
    extension (inside a word only when there's no such place), and one that's still too long is shortened in the
    middle of its second line, so its end stays: the number and the extension tell alike names apart.
    wide(text): its width in px."""
    if wide(name) <= width:
        return [name]
    chars = letters(name)
    full = max(most(len(chars), lambda i: wide("".join(chars[:i])) <= width), 1)
    dot = len(letters(os.path.splitext(name)[0]))
    at = next((i for i in range(full, 0, -1) if chars[i - 1] in " _-" or i == dot < len(chars)), 0)
    if at < full * .4:   # nearly a whole line lost
        at = full
    first, rest = "".join(chars[:at]).rstrip(), chars[at:]
    if wide("".join(rest)) <= width:
        return [first, "".join(rest).lstrip()]
    end = most(len(rest), lambda i: wide("".join(rest[len(rest) - i:])) <= width * .55)
    end = "".join(rest[len(rest) - end:]).lstrip()
    start = most(len(rest), lambda i: wide("".join(rest[:i]) + "\u2026" + end) <= width)
    return [first, "".join(rest[:start]).rstrip() + "\u2026" + end]


class TileName(Gtk.Widget):
    """A tile's name (name_lines), centred. Drawn here, not a label's: where it breaks depends on the width it gets."""
    __gtype_name__ = "TileName"

    def __init__(self):
        super().__init__()
        self.text = ""
        self.broken = {}   # width → its lines: GTK asks several times for each picture of the window

    def set_text(self, text):
        if text != self.text:
            self.text = text
            self.broken.clear()
            self.queue_resize()
            self.queue_draw()

    def do_css_changed(self, change):
        self.broken.clear()   # another font, maybe
        Gtk.Widget.do_css_changed(self, change)

    def lines(self, width):
        if width in self.broken:
            return self.broken[width]
        layout = self.create_pango_layout("")

        def wide(text):
            layout.set_text(text, -1)
            return layout.get_pixel_size()[0]
        self.broken[width] = lines = name_lines(self.text, width, wide)
        return lines

    def do_get_request_mode(self):
        return Gtk.SizeRequestMode.HEIGHT_FOR_WIDTH

    def do_measure(self, orientation, for_size):
        if orientation == Gtk.Orientation.HORIZONTAL:
            return 0, 0, -1, -1   # as wide as the picture over it
        text = "\n".join(self.lines(for_size if for_size > 0 else TILE_W))
        h = self.create_pango_layout(text).get_pixel_size()[1]
        return h, h, -1, -1

    def do_snapshot(self, snap):
        width = self.get_width()
        layout = self.create_pango_layout("\n".join(self.lines(width)))
        layout.set_width(width * Pango.SCALE)
        layout.set_alignment(Pango.Alignment.CENTER)
        snap.append_layout(layout, self.get_color())


class Tile(Gtk.Box):
    """A file in the grid: its icon or its picture, its name under it in two lines."""
    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6, css_classes=["file-tile"])
        self.key = None   # what Thumbs knows its picture by
        self.glyph = Gtk.Image(pixel_size=48, css_classes=["icon", "file-icon"]) if DRAWN else label("", "tile-glyph", xalign=0.5)
        self.pic = Gtk.Picture(content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True, visible=False)
        for w in (self.glyph, self.pic):
            w.set_size_request(TILE_W, TILE_H)
            w.set_halign(Gtk.Align.CENTER)
            self.append(w)
        self.name = TileName()
        self.append(self.name)

    def picture(self, tex):
        self.pic.set_paintable(tex)
        self.pic.set_visible(tex is not None)
        self.glyph.set_visible(tex is None)


def most_columns():
    """The columns of tiles that fit across the widest screen. GTK keeps 30 rows of as many columns as it may have ready,
    not of those it shows: with 40 allowed that was 1200 tiles."""
    # (the grid is given the number that fits it once it has a width: fit_columns)
    screens = Gdk.Display.get_default().get_monitors()
    return max([s.get_geometry().width for s in screens] or [1920]) // (TILE_W + 4) + 1


class Files(View):
    icon = G_FOLDER
    title = "Files"
    state_file = STATE   # the file picker (pickergui.py) keeps its own
    interval = 0
    css = CSS
    manages = True       # it changes files, and says its counts beside its name (the picker: False)
    hints = [("Enter", "open"), ("Bksp", "back"), ("F2", "rename"), ("Del", "trash"), ("Ctrl+C/X/V", "copy / cut / paste"),
             ("Ctrl+Shift+N / N", "new folder / file"), ("Ctrl+E", "extract"), ("Ctrl+H", "hidden"), ("/", "filter"), ("Ctrl+1 / 2", "list / grid"), ("Ctrl+I", "details"), ("F4", "terminal")]

    def __init__(self, start=None):
        super().__init__()
        try:
            with open(self.state_file) as f:
                self.state = json.load(f)
        except (OSError, ValueError):
            self.state = {}
        self.show_hidden = bool(self.state.get("hidden", False))
        self.gridded = self.state.get("view") == "grid"
        self.thumbs = Thumbs()
        self.cwd = None
        self.start = start if start and os.path.isdir(start) else self.state.get("dir", HOME)
        if not os.access(self.start, os.R_OK | os.X_OK):   # gone or closed to you since: not a blank window
            self.start = HOME
        self.back, self.forward = [], []
        self.clip = None   # ("copy" | "cut", [paths]) we put on the clipboard
        self.monitor = None
        self.gen = 0       # the folder load in flight: an older one's result is dropped
        self.prompt_ok = None
        self.problem = None   # why the folder couldn't be read
        self.details_gen = 0   # the details shown: an older folder tally's result is dropped
        self.details_timer = 0

    # ---- layout ------------------------------------------------------------------------------------
    def build(self):
        self.places = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.places.add_css_class("files-side")
        self.places.connect("row-activated", lambda _l, row: row.path and self.go(row.path))
        side = scrolled(self.places)
        side.add_css_class("side")
        side.set_size_request(210, -1)
        side.set_hexpand(False)
        side.set_margin_top(10)

        self.nav_back = button("\uf060", self.go_back, "flat", tooltip="back (Backspace, Alt+←)")
        self.nav_fwd = button("\uf061", self.go_forward, "flat", tooltip="forward (Alt+→)")
        up = button(G_UP, self.go_up, "flat", tooltip="the folder above (Alt+↑)")
        self.crumbs = box(False, 0, classes=("crumbs",))
        # it never widens the window past a small screen: fit_crumbs() shows what there's room for, and a single
        # name too long for it scrolls, its end in view
        self.crumb_scroll = Gtk.ScrolledWindow(child=self.crumbs, hexpand=True, vscrollbar_policy=Gtk.PolicyType.NEVER,
                                               hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        self.crumb_scroll.set_size_request(190, -1)   # a narrow window: the filter gives way, or the first icon is cut
        self.crumb_scroll.get_hadjustment().connect(   # laid out: the end (after it, or the size it has then wins)
            "changed", lambda a: GLib.idle_add(self.crumbs_laid_out, a))
        self.parts, self.crumb_from, self.fitted = [], (HOME, G_HOME, "Home"), None
        self.crumb_scroll.get_hadjustment().connect("notify::page-size", lambda *_: GLib.idle_add(
            lambda: self.fit_crumbs() and False))   # more or less room: as many folders as fit now
        self.path_entry = Gtk.Entry(hexpand=True)
        self.path_entry.connect("activate", lambda e: self.typed_path(e.get_text()))
        self.path_entry.set_visible(False)
        edit = Gtk.GestureClick()   # a click beside the crumbs: type a path (as Ctrl+L)
        edit.connect("released", lambda *_: self.edit_path())
        self.crumb_scroll.add_controller(edit)
        self.filter = Gtk.SearchEntry(placeholder_text=styled("Filter this folder") or "/ filter")
        self.filter.set_size_request(180, -1)
        self.filter.connect("search-changed", lambda *_: self.filtered())
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # before the entry's own
        keys.connect("key-pressed", lambda _c, keyval, _code, _state: self.filter_key(keyval))
        self.filter.add_controller(keys)
        # New: a full folder has no empty part left to right-click
        self.new_btn = button(G_NEW, lambda: self.pop_menu(self.new_items(), self.new_btn), "flat",
                              tooltip="new folder (Ctrl+Shift+N) or file (Ctrl+N)")
        self.sort_btn = button("", lambda: self.pop_menu(self.sort_items(), self.sort_btn), "flat", icon=G_SORT,
                               tooltip="sort by")   # the grid has no column titles to click
        self.views = segments([("list", G_LIST), ("grid", G_GRID)], "grid" if self.gridded else "list",
                              lambda v: self.set_view(v == "grid"))
        self.views.add_css_class("view-switch")
        self.view_btns = (self.views.get_first_child(), self.views.get_last_child())
        for b, tip in zip(self.view_btns, ("list (Ctrl+1)", "grid (Ctrl+2)")):
            b.set_tooltip_text(tip)
        self.details_btn = Gtk.ToggleButton(label=G_INFO, tooltip_text="details (Ctrl+I)")
        self.details_btn.add_css_class("flat")
        bar = box(False, 4, self.nav_back, self.nav_fwd, up, self.crumb_scroll, self.path_entry, self.new_btn,
                  self.filter, self.sort_btn, self.views, self.details_btn)

        self.store = Gio.ListStore(item_type=Entry)
        self.filt = Gtk.CustomFilter.new(self.visible)
        filtered = Gtk.FilterListModel(model=self.store, filter=self.filt)
        self.table = Gtk.ColumnView(reorderable=False, show_row_separators=False, enable_rubberband=True)
        cols = {}
        self.size_cells = set()   # the Size column's cells in use
        for title, kind, width in (("Name", "name", 0), ("Size", "size", 110), ("Modified", "mtime", 130 if DRAWN else 150),
                                   ("Type", "type", styled(150) or 190)):
            factory = Gtk.SignalListItemFactory()
            factory.connect("setup", self.cell_setup, kind)
            factory.connect("bind", self.cell_bind, kind)
            if kind == "size":
                factory.connect("bind", lambda _f, item: self.size_cells.add(item))
                factory.connect("unbind", lambda _f, item: self.size_cells.discard(item))
            col = Gtk.ColumnViewColumn(title=title, factory=factory, expand=not width, resizable=True)
            if width:
                col.set_fixed_width(width)
            col.set_sorter(Gtk.CustomSorter.new(
                lambda a, b, _u, k=SORT_KEYS[kind]: (lambda x, y: (x > y) - (x < y))(k(a), k(b))))
            self.table.append_column(col)
            cols[kind] = col
        self.cols = cols
        dirs_first = Gtk.CustomSorter.new(lambda a, b, _u: int(b.is_dir) - int(a.is_dir))
        sorter = Gtk.MultiSorter()
        sorter.append(dirs_first)        # folders stay first whichever way a column sorts
        sorter.append(self.table.get_sorter())
        self.sorted = Gtk.SortListModel(model=filtered, sorter=sorter)
        self.sel = Gtk.MultiSelection(model=self.sorted)
        self.sel.connect("selection-changed", lambda *_: (self.update_info(), self.details_soon()))
        self.table.sort_by_column(cols["name"], Gtk.SortType.ASCENDING)
        self.table.connect("activate", lambda _t, pos: self.open_entry(self.sorted.get_item(pos)))
        tiles = Gtk.SignalListItemFactory()
        tiles.connect("setup", self.tile_setup)
        tiles.connect("bind", self.tile_bind)
        tiles.connect("unbind", lambda _f, item: self.thumbs.drop(item.get_child()))
        self.grid = Gtk.GridView(factory=tiles, enable_rubberband=True, min_columns=1, max_columns=most_columns())
        self.grid.connect("activate", lambda _g, pos: self.open_entry(self.sorted.get_item(pos)))
        self.scrolls, self.fitting = {}, 0
        for w in (self.table, self.grid):
            empty = Gtk.GestureClick(button=3)   # right click on the empty part: the folder's menu
            empty.connect("pressed", lambda g, _n, x, y: self.menu(None, g.get_widget(), x, y))
            w.add_controller(empty)
            self.scrolls[w] = scrolled(w)
            self.scrolls[w].add_css_class("files")
        self.thumbs.follow(self.scrolls[self.grid])
        self.scrolls[self.grid].get_hadjustment().connect("notify::page-size", lambda *_: self.fit_soon())
        self.empty_note = box(True, 0)   # over the empty list, its middle; a right click goes through to the folder's menu
        self.empty_note.set_can_target(False)
        listing = self.listing = Gtk.Overlay()
        self.show_view()
        listing.add_overlay(self.empty_note)

        # the question bar under the toolbar: a name to type (rename, new folder) or a yes / no
        self.prompt_text = label("", "sub")
        self.prompt_entry = Gtk.Entry(hexpand=True)
        self.prompt_entry.connect("activate", lambda *_: self.prompt_go())
        self.prompt_yes = button("OK", self.prompt_go, "primary")
        self.prompt = box(False, 8, self.prompt_text, self.prompt_entry, self.prompt_yes,
                          button("Cancel", self.prompt_close, "flat"), classes=("prompt",))
        self.prompt.set_visible(False)
        self.info = label("", "info", ellipsize=True)

        main = box(True, 8, bar, self.prompt, listing, self.info)
        main.set_hexpand(True)
        self.main = main
        for edge in ("start", "end", "top", "bottom"):
            getattr(main, f"set_margin_{edge}")(12)
        # the details pane, on the right: what's selected, or the folder
        self.details_body = box(True, 10)
        for edge in ("start", "end", "top", "bottom"):
            getattr(self.details_body, f"set_margin_{edge}")(14)
        self.details = scrolled(self.details_body)
        self.details.add_css_class("files-details")
        self.details.set_size_request(290, -1)
        self.details.set_hexpand(False)
        self.details.set_margin_top(10)
        self.details.set_visible(bool(self.state.get("details", False)))
        self.details_btn.set_active(self.details.get_visible())
        self.cols["type"].set_visible(not self.details.get_visible())   # the details say it: the names get its room
        self.details_btn.connect("toggled", lambda b: self.toggle_details(b.get_active()))
        self.paint_places()
        self.wait_for("files")
        GLib.idle_add(lambda: self.go(self.start, remember=False) and False)
        self.info.set_visible(not self.manages)   # else beside the title: the path is in the bar already
        if MODERN:   # Files, and the file picker's dialog: the places on the window, the files on the page
            self.framed = False
            side.set_margin_top(0)
            self.details.set_margin_top(0)
            # the path as an address bar, the toolbar over a line; the details on the same page, past a line
            self.crumb_scroll.add_css_class("pathbar")
            bar.add_css_class("files-bar")
            stage = box(False, 0, main, self.details)   # the card around the page's margins, not inside them
            stage.set_hexpand(True)
            return split(side, stage)
        return box(False, 0, side, main, self.details)

    # ---- list or grid --------------------------------------------------------------------------------
    def show_view(self):
        """The table or the grid over the same files, order and selection; the other one has none, so it does no work."""
        self.lister, other = (self.grid, self.table) if self.gridded else (self.table, self.grid)
        other.set_model(None)
        self.lister.set_model(self.sel)
        self.list_scroll = self.scrolls[self.lister]
        self.listing.set_child(self.list_scroll)
        self.fit_soon()
        self.sort_btn.set_visible(self.gridded)

    def set_view(self, grid):
        if grid == self.gridded:
            return
        self.gridded = grid
        self.show_view()
        self.view_btns[grid].set_active(True)   # (by its key: the button follows)
        self.save_state()
        bits = self.sel.get_selection()
        if self.sorted.get_n_items():   # what's selected stays in view
            self.scroll_to(bits.get_nth(0) if bits.get_size() else 0, Gtk.ListScrollFlags.FOCUS)
        self.lister.grab_focus()

    def scroll_to(self, pos, flags=Gtk.ListScrollFlags.NONE):
        self.lister.scroll_to(pos, *(() if self.gridded else (None,)), flags, None)   # (a table's has a column too)

    def sort_items(self):
        """The grid's order, the table's columns: the one it's in shows which way, and picked again it turns round."""
        by = self.table.get_sorter()
        now, up = by.get_primary_sort_column(), by.get_primary_sort_order() == Gtk.SortType.ASCENDING

        def pick(kind):
            same = self.cols[kind] is now
            first_up = kind in ("name", "type")   # the newest and the largest are what's looked for
            self.table.sort_by_column(self.cols[kind], Gtk.SortType.ASCENDING if (not up if same else first_up)
                                      else Gtk.SortType.DESCENDING)
            if self.sorted.get_n_items():
                self.scroll_to(0)
        return [(text, lambda kind=kind: pick(kind), ("↑" if up else "↓") if self.cols[kind] is now else "")
                for kind, text in SORTS]

    def fit_columns(self):
        """As many columns as fit: fewer tiles for GTK to keep ready out of sight (see most_columns)."""
        self.fitting = 0
        tile, width = self.grid.get_first_child(), self.scrolls[self.grid].get_width()
        if tile and width and self.gridded:
            n = width // max(tile.measure(Gtk.Orientation.HORIZONTAL, -1)[0], TILE_W)   # (GTK's own sum)
            if n and n != self.grid.get_max_columns():
                self.grid.set_max_columns(n)
        return False

    def fit_soon(self):
        if not self.fitting:
            self.fitting = GLib.idle_add(self.fit_columns)

    def tile_setup(self, _f, item):
        w = Tile()
        self.menu_on(w, item)
        item.set_child(w)

    def tile_bind(self, _f, item):
        e, w = item.get_item(), item.get_child()
        self.draw_glyph(w.glyph, e)
        w.name.set_text(e.name + (" →" if e.link else ""))
        w.set_tooltip_text(e.name + (f" → {os.path.realpath(e.path)}" if e.link else ""))
        w.set_opacity(0.6 if e.hidden else 1.0)
        self.thumbs.show(w, e)

    def menu_on(self, w, item):
        menu = Gtk.GestureClick(button=3)   # right click on a row: its menu (selected first)
        menu.connect("pressed", lambda g, _n, x, y: self.row_menu(g, item, x, y))
        w.add_controller(menu)

    def draw_glyph(self, w, e):
        drawn = e.glyph if not e.link or e.is_dir else G_LINK
        if DRAWN:
            draw_icon(w, drawn) or draw_icon(w, G_FILE)
        else:
            w.set_text(drawn)
            for c in ("accent", "magenta", "amber", "red", "cyan", "sub", "dim"):
                w.remove_css_class(c)
            w.add_css_class(e.cls)

    def cell_setup(self, _f, item, kind):
        if kind == "name":
            w = box(False, 8, Gtk.Image(pixel_size=16, css_classes=["icon", "file-icon"]) if DRAWN else label("", "file-glyph"), label("", ellipsize=True))
            if isinstance(w.get_last_child(), Gtk.Label):   # a fading one keeps the name's start in view: fades can't be in the middle
                w.get_last_child().set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        else:
            w = label("", "dim" if kind != "size" else "sub", ellipsize=True)
            if kind == "size":
                w.set_xalign(1.0)
        self.menu_on(w, item)
        item.set_child(w)

    def cell_bind(self, _f, item, kind):
        e, w = item.get_item(), item.get_child()
        if kind == "name":
            glyph, name = w.get_first_child(), w.get_last_child()
            self.draw_glyph(glyph, e)
            name.set_text(e.name + (" →" if e.link else ""))   # a link shows → (its target in the tooltip)
            name.set_tooltip_text(os.path.realpath(e.path) if e.link else None)
            name.set_opacity(0.6 if e.hidden else 1.0)
        elif kind == "size":
            w.set_text(("" if e.count is None else f"{e.count} item{'s' * (e.count != 1)}") if e.is_dir else human(e.size))
        elif kind == "mtime":
            w.set_text(when(e.mtime) if e.mtime else "")
        else:
            w.set_text(e.type)

    # ---- places ------------------------------------------------------------------------------------
    def paint_places(self):
        clear(self.places)
        dirs = {}
        try:   # the XDG folders, by their configured names
            for line in open(f"{HOME}/.config/user-dirs.dirs"):
                if line.startswith("XDG_") and "=" in line:
                    k, v = line.split("=", 1)
                    dirs[k[4:-4]] = os.path.expandvars(v.strip().strip('"'))
        except OSError:
            pass
        places = [(G_HOME, "Home", HOME)]
        for key, title, glyph in (("DESKTOP", "Desktop", "\uf108"), ("DOCUMENTS", "Documents", "\uf15c"),
                                  ("DOWNLOAD", "Downloads", "\uf019"), ("PICTURES", "Pictures", "\uf03e"),
                                  ("MUSIC", "Music", "\uf001"), ("VIDEOS", "Videos", "\uf03d")):
            p = dirs.get(key)
            if p and os.path.isdir(p) and p != HOME:
                places.append((glyph, title, p))
        for glyph, title, p in (("\uf121", "code", f"{HOME}/code"), ("\uf013", "dotfiles", f"{HOME}/dotfiles")):
            if os.path.isdir(p):
                places.append((glyph, title, p))
        drives = [(G_ROOT, "Root", "/")]
        try:
            for line in open("/proc/mounts"):
                mp = line.split()[1].replace("\\040", " ")
                if mp.startswith(("/mnt/", "/media/", f"/run/media/{os.environ.get('USER', '')}/")):
                    drives.append((G_DRIVE, os.path.basename(mp), mp))
        except OSError:
            pass
        for head, rows in ((styled("Places") or "PLACES", places), (styled("Drives") or "DRIVES", drives)):
            h = Gtk.ListBoxRow(child=label(head, "place-head-text"), selectable=False, activatable=False)
            h.add_css_class("place-head")
            h.path = None
            self.places.append(h)
            for glyph, title, p in rows:
                row = Gtk.ListBoxRow(child=box(False, 8, (icon if MODERN else label)(glyph, "place-glyph"), label(title, ellipsize=True)))
                row.set_tooltip_text(p)
                row.path = p
                self.places.append(row)

    def mark_place(self):
        """The place the folder is in (the deepest one that holds it) is the selected row."""
        best, best_len = None, -1
        row = self.places.get_first_child()
        while row:
            p = getattr(row, "path", None)
            if p and (self.cwd == p or self.cwd.startswith(p.rstrip("/") + "/")) and len(p) > best_len:
                best, best_len = row, len(p)
            row = row.get_next_sibling()
        self.places.select_row(best)

    # ---- going places -----------------------------------------------------------------------------
    def go(self, path, remember=True, keep=None):
        """Show path (a folder). keep: names to select again (a reload of the same folder)."""
        path = os.path.abspath(os.path.expanduser(path))
        if not os.path.isdir(path):
            self.say(f"not a folder: {path}", "bad")
            return
        if not os.access(path, os.R_OK | os.X_OK):
            self.say(f"no permission to open {path}", "bad")
            return
        same = path == self.cwd
        if remember and self.cwd and not same:
            self.back.append(self.cwd)
            self.forward.clear()
        if not same:
            self.filter.set_text("")
            self.prompt_close()
        self.cwd = path
        self.paint_crumbs()
        self.mark_place()
        self.nav_back.set_sensitive(bool(self.back))
        self.nav_fwd.set_sensitive(bool(self.forward))
        if not self.host.filled:
            if not self.manages:
                self.set_subtitle(path.replace(HOME, "~", 1))
        self.watch(path)
        self.save_state()
        self.gen += 1
        gen, scroll = self.gen, self.list_scroll.get_vadjustment().get_value() if same else 0
        threading.Thread(target=self.load, args=(path, gen, keep, scroll), daemon=True).start()

    def load(self, path, gen, keep, scroll):
        problem = None
        try:
            with os.scandir(path) as it:
                entries = [Entry(path, de) for de in it]
        except OSError as e:
            problem = e.strerror
            GLib.idle_add(lambda: self.say(f"can't read {path}: {e.strerror}", "bad") and False)
            entries = []
        GLib.idle_add(self.loaded, gen, entries, keep, scroll, problem)
        for e in entries:   # then each folder's item count (one listing each), shown as they come
            if gen != self.gen:
                return
            if e.is_dir:
                try:
                    e.count = len(os.listdir(e.path))
                except OSError:
                    e.count = None
        if any(e.is_dir for e in entries):   # it draws every row again
            GLib.idle_add(self.counted, gen)

    def loaded(self, gen, entries, keep, scroll, problem=None):
        if gen != self.gen:
            return False
        self.problem = problem
        self.fit_soon()   # it may have got wider with no tile in it to go by
        if keep is None and len(entries) > FIRST * 3:   # the top of it is drawn, then the rest goes in under it
            self.in_order(entries)
            first = list(itertools.islice(filter(self.visible, entries), FIRST))
            self.store.splice(0, self.store.get_n_items(), first)
            if first:
                self.scroll_to(0, Gtk.ListScrollFlags.FOCUS)
                self.lister.grab_focus()
                shown = set(first)
                rest = [e for e in entries if e not in shown]
                self.once_drawn(lambda: self.load_rest(gen, rest))
                self.ready("files")
                return False
        self.store.splice(0, self.store.get_n_items(), entries)
        if keep:   # a reload: the same files selected, the list where it was
            for i in range(self.sorted.get_n_items()):
                if self.sorted.get_item(i).name in keep:
                    self.sel.select_item(i, False)
            GLib.idle_add(lambda: self.list_scroll.get_vadjustment().set_value(scroll) and False)
        elif self.sorted.get_n_items():
            self.scroll_to(0, Gtk.ListScrollFlags.FOCUS)
        self.update_info()
        self.details_soon()
        if not keep:
            self.lister.grab_focus()
        self.ready("files")
        return False

    def once_drawn(self, fn):
        """fn, once the window has drawn what it has now (or in 0.3 s: one out of sight draws nothing)."""
        clock, left = self.host.win.get_frame_clock(), [fn]

        def go():
            if left:
                if clock:
                    clock.disconnect(on)
                left.pop()()
            return False
        if clock:
            on = clock.connect("after-paint", lambda *_: GLib.idle_add(go) and None)
            self.lister.queue_draw()
        GLib.timeout_add(300, go)

    def load_rest(self, gen, rest):
        if gen != self.gen:
            return False
        n = self.store.get_n_items()
        if n < READY and len(rest) > STEP:
            self.store.splice(n, 0, rest[:STEP])
            self.once_drawn(lambda: self.load_rest(gen, rest[STEP:]))
        else:
            self.store.splice(n, 0, rest)
            self.update_info()
            self.details_soon()
        return False

    def in_order(self, entries):
        """Sorted as the list will be: its top is known before GTK has them all, and GTK's sort has little left to do."""
        by = self.table.get_sorter()
        kind = next((k for k, col in self.cols.items() if col is by.get_primary_sort_column()), "name")
        entries.sort(key=SORT_KEYS[kind], reverse=by.get_primary_sort_order() == Gtk.SortType.DESCENDING)
        entries.sort(key=lambda e: not e.is_dir)

    def counted(self, gen):
        """The folders' item counts are in: the Size column says them (the grid has none), the order by size follows."""
        if gen != self.gen:
            return False
        if self.table.get_sorter().get_primary_sort_column() is self.cols["size"]:
            self.store.items_changed(0, self.store.get_n_items(), self.store.get_n_items())
        else:
            for item in self.size_cells:
                self.cell_bind(None, item, "size")
        return False

    def shown_changed(self, shown):
        if shown and getattr(self, "stale", False):
            self.stale = False
            self.reload()

    def watch(self, path):
        """Changes in the folder (made here or elsewhere) reload it, a quarter second after the last."""
        if self.monitor and getattr(self, "watching", None) == path:
            return   # the same folder reloaded: its monitor stays
        self.watching = path
        if self.monitor:
            self.monitor.cancel()
        self.reload_timer = 0
        try:
            self.monitor = Gio.File.new_for_path(path).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
        except GLib.Error:
            self.monitor = None
            return

        def changed(*_):
            if self.reload_timer:
                GLib.source_remove(self.reload_timer)
            self.reload_timer = GLib.timeout_add(250, self.reload)
        self.monitor.connect("changed", changed)

    def reload(self):
        self.reload_timer = 0
        if not getattr(self.host, "shown", True):   # its workspace is hidden: once it shows again
            self.stale = True
            return False
        if self.cwd and os.path.isdir(self.cwd):
            self.go(self.cwd, remember=False, keep={e.name for e in self.selected()})
        elif self.cwd:   # the folder itself went: the nearest one still there
            p = self.cwd
            while p != "/" and not os.path.isdir(p):
                p = os.path.dirname(p)
            self.go(p, remember=False)
        return False

    def go_back(self):
        if self.back:
            self.forward.append(self.cwd)
            self.go(self.back.pop(), remember=False)

    def go_forward(self):
        if self.forward:
            self.back.append(self.cwd)
            self.go(self.forward.pop(), remember=False)

    def go_up(self):
        if self.cwd != "/":
            child = os.path.basename(self.cwd)
            self.go(os.path.dirname(self.cwd), keep={child})

    def paint_crumbs(self):
        clear(self.crumbs)
        self.path_entry.set_visible(False)
        self.crumb_scroll.set_visible(True)
        at_home = self.cwd == HOME or self.cwd.startswith(HOME + "/")
        # (where it starts, its icon, its name), then the folders below it
        self.crumb_from = (HOME, G_HOME, "Home") if at_home else ("/", G_ROOT, "Root")
        parts, base = [], self.crumb_from[0]
        for name in self.cwd[len(base):].strip("/").split("/"):
            if name:
                base = os.path.join(base, name)
                parts.append((name, base))
        self.parts = parts
        self.fit_crumbs()

    def fit_crumbs(self):
        """As many of the last folders as the box has room for, after the icon of where it starts; the ones between
        are in the menu of a …. Scrolled instead, the first one was cut at the box's edge."""
        room = self.crumb_scroll.get_hadjustment().get_page_size()   # 0 before the window is laid out
        for keep in range(min(len(self.parts), 6), -1, -1):
            if self.parts and not keep:
                break   # the folder itself is always named
            self.fill_crumbs(self.parts[len(self.parts) - keep:], self.parts[:len(self.parts) - keep])
            if not room or self.crumbs.measure(Gtk.Orientation.HORIZONTAL, -1)[1] <= room:
                break

    def crumbs_laid_out(self, a):
        """Still too long (they were measured before the box had its last width): once more, now that it has."""
        if a.get_upper() > a.get_page_size() + 1 and self.fitted != (self.cwd, a.get_page_size()):
            self.fitted = (self.cwd, a.get_page_size())
            self.fit_crumbs()
        a.set_value(a.get_upper())
        return False

    def fill_crumbs(self, parts, hidden):
        clear(self.crumbs)
        path, glyph, name = self.crumb_from
        first = button("" if self.parts else name, lambda: self.go(path), "flat", "crumb-start", icon=glyph, tooltip=name)
        if not self.parts:
            first.add_css_class("crumb-here")
        self.crumbs.append(first)
        if hidden:
            self.crumbs.append(icon("\uf054", "crumb-sep", size=9))
            more = button("", lambda: self.crumb_menu(more, hidden), "flat", "crumb-more", icon="\uf141",
                          tooltip=hidden[-1][1].replace(HOME, "~", 1))
            self.crumbs.append(more)
        for i, (name, p) in enumerate(parts):
            self.crumbs.append(icon("\uf054", "crumb-sep", size=9))
            b = button(name, lambda p=p: self.go(p), "flat")
            if i == len(parts) - 1:
                b.add_css_class("crumb-here")   # where you are
            self.crumbs.append(b)

    def crumb_menu(self, anchor, folders):
        """The folders there's no room for, in the path's order."""
        self.pop_menu([(name, lambda p=p: self.go(p), "") for name, p in folders], anchor)

    def edit_path(self):
        self.crumb_scroll.set_visible(False)
        self.path_entry.set_visible(True)
        self.path_entry.set_text(self.cwd.replace(HOME, "~", 1) + ("/" if self.cwd != "/" else ""))
        self.path_entry.grab_focus()
        self.path_entry.set_position(-1)

    def typed_path(self, text):
        p = os.path.expanduser(text.strip())
        if os.path.isdir(p):
            self.go(p)
        elif os.path.exists(p):   # a file: its folder, with it selected
            self.go(os.path.dirname(p), keep={os.path.basename(p)})
        else:
            self.say(f"no such folder: {text}", "bad")
            return
        self.paint_crumbs()

    # ---- what's shown -------------------------------------------------------------------------------
    def visible(self, e):
        if e.hidden and not self.show_hidden:
            return False
        q = self.filter.get_text().strip().casefold() if hasattr(self, "filter") else ""
        return not q or q in e.key

    def refilter(self):
        self.filt.changed(Gtk.FilterChange.DIFFERENT)
        self.update_info()

    def filtered(self):
        """Typed in the filter: the first match selected, so Enter opens it and ↑ / ↓ go on from there."""
        self.refilter()
        if self.filter.get_text().strip() and self.sorted.get_n_items():
            self.sel.select_item(0, True)
            self.scroll_to(0)

    def filter_key(self, keyval):
        """Keys in the filter: ↑ / ↓ (Page Up / Down) move through the matches, the typing stays here;
        Enter opens the one selected (as Enter in the list)."""
        n = self.sorted.get_n_items()
        step = {Gdk.KEY_Down: 1, Gdk.KEY_Up: -1, Gdk.KEY_Page_Down: 10, Gdk.KEY_Page_Up: -10}.get(keyval)
        if step:
            if n:
                bits = self.sel.get_selection()
                if not bits.get_size():
                    i = 0 if step > 0 else n - 1
                else:   # from the last selected going down, the first going up
                    i = bits.get_nth(bits.get_size() - 1 if step > 0 else 0) + step
                i = max(0, min(n - 1, i))
                self.sel.select_item(i, True)
                self.scroll_to(i)
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            if n and not self.selected():
                self.sel.select_item(0, True)
            if self.selected():
                self.enter()
            return True
        return False

    def toggle_hidden(self):
        self.show_hidden = not self.show_hidden
        self.save_state()
        self.refilter()
        self.say("hidden files " + ("shown" if self.show_hidden else "hidden"))

    def selected(self):
        bits = self.sel.get_selection()
        return [self.sorted.get_item(bits.get_nth(i)) for i in range(bits.get_size())]

    def update_info(self):
        n = self.sorted.get_n_items()
        items = [self.sorted.get_item(i) for i in range(n)]
        dirs = sum(e.is_dir for e in items)
        bits = [f"{dirs} folder{'s' * (dirs != 1)}", f"{n - dirs} file{'s' * (n - dirs != 1)}"]
        hidden = 0 if self.show_hidden else sum(1 for e in self.store if e.hidden)
        if hidden and not self.filter.get_text():
            bits.append(f"{hidden} hidden")
        other = self.store.get_n_items() - n - hidden   # the picker's file-type filter
        if other > 0 and not self.filter.get_text():
            bits.append(f"{other} of other types")
        sel = self.selected()
        if sel:
            size = sum(e.size for e in sel if not e.is_dir)
            bits.append(f"{len(sel)} selected" + (f", {human(size)}" if size else ""))
        try:
            st = os.statvfs(self.cwd)
            bits.append(f"{human(st.f_bavail * st.f_frsize)} free")
        except (OSError, TypeError):
            pass
        self.info.set_text("  ·  ".join(bits))
        if self.manages:
            self.set_subtitle(" · ".join(bits))
        q = self.filter.get_text().strip()
        clear(self.empty_note)
        if not n:
            if self.problem:
                note = empty("\uf071", "This folder can't be opened", Stays(self.problem))
            elif q:
                note = empty("\uf002", f"Nothing matches “{q}”", "Esc clears the filter")
            elif other > 0:
                note = empty(G_FOLDER, "Nothing to choose here", Stays(f"{plural(other, 'file')} of other types"))
            elif hidden:
                note = empty(G_FOLDER, "Only hidden files here", f"Ctrl+H shows {'it' if hidden == 1 else f'all {hidden}'}")
            else:
                note = empty(G_FOLDER, "This folder is empty", "Ctrl+Shift+N makes a folder in it")
            self.empty_note.append(note)

    def save_state(self):
        self.state.update(dir=self.cwd, hidden=self.show_hidden, details=self.details.get_visible(),
                          view="grid" if self.gridded else "list")
        try:
            os.makedirs(os.path.dirname(self.state_file), exist_ok=True)
            with open(self.state_file, "w") as f:
                json.dump(self.state, f)
        except OSError:
            pass

    # ---- doing things -------------------------------------------------------------------------------
    def launch(self, *argv):
        subprocess.Popen(["uwsm", "app", "--", *argv], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_entry(self, e):
        if e is None:
            return
        if e.is_dir:
            self.go(e.path)
        elif is_archive(e.name, e.is_dir):   # nothing opens a zip here: opening one extracts it
            self.extract([e])
        else:   # its default app (mimeapps.list)
            self.launch("xdg-open", e.path)

    def enter(self):
        """Enter in the filter: what Enter in the list does."""
        self.open_selected()

    def open_selected(self):
        sel = self.selected()
        if len(sel) == 1 and sel[0].is_dir:
            self.go(sel[0].path)
        for e in sel:
            if not e.is_dir:
                self.open_entry(e)

    def terminal(self):
        self.launch("kitty", "--directory", self.cwd)

    def ask(self, text, on_ok, name=None, ok="OK", danger=False):
        """The question bar: a name to type (name: its starting text) or a yes / no. on_ok(name or None)."""
        self.prompt_text.set_text(text)
        self.prompt_entry.set_visible(name is not None)
        self.prompt_yes.set_label(ok)
        (self.prompt_yes.add_css_class if danger else self.prompt_yes.remove_css_class)("danger-fill")
        (self.prompt_yes.remove_css_class if danger else self.prompt_yes.add_css_class)("primary")
        self.prompt_ok = on_ok
        self.prompt.set_visible(True)
        if name is not None:
            self.prompt_entry.set_text(name)
            self.prompt_entry.grab_focus()
            stem = name.rfind(".") if "." in name[1:] else len(name)   # the name selected, not its extension
            self.prompt_entry.select_region(0, stem)
        else:
            self.prompt_yes.grab_focus()

    def prompt_go(self):
        fn = self.prompt_ok
        value = self.prompt_entry.get_text().strip() if self.prompt_entry.get_visible() else None
        if self.prompt_entry.get_visible() and not value:
            return
        self.prompt_close()
        if fn:
            fn(value)

    def prompt_close(self):
        self.prompt_ok = None
        self.prompt.set_visible(False)
        self.lister.grab_focus()

    def rename(self):
        sel = self.selected()
        if len(sel) != 1:
            self.say("select one file to rename", "bad")
            return
        e = sel[0]

        def done(new):
            if "/" in new or new in (".", ".."):
                self.say("a name can't have / in it", "bad")
            elif new != e.name and os.path.lexists(os.path.join(self.cwd, new)):
                self.say(f"“{new}” is already here", "bad")
            elif new != e.name:
                try:
                    os.rename(e.path, os.path.join(self.cwd, new))
                    self.go(self.cwd, remember=False, keep={new})
                except OSError as err:
                    self.say(f"couldn't rename: {err.strerror}", "bad")
        self.ask(f"Rename “{e.name}” to", done, name=e.name, ok="Rename")

    def new_folder(self, file=False):
        def done(name):
            if "/" in name:
                self.say("a name can't have / in it", "bad")
                return
            name = free_name(self.cwd, name)
            try:
                if file:
                    open(os.path.join(self.cwd, name), "x").close()
                else:
                    os.mkdir(os.path.join(self.cwd, name))
                self.go(self.cwd, remember=False, keep={name})
            except OSError as err:
                self.say(f"couldn't make it: {err.strerror}", "bad")
        self.ask("New file" if file else "New folder", done, name="new file.txt" if file else "New folder",
                 ok="Create")

    # ---- archives (bsdtar: libarchive, which pacman needs, reads zip, tar.*, 7z, rar; it refuses ".." and
    # absolute paths in an archive, so nothing lands outside the folder) ---------------------------------
    def extract(self, entries=None):
        archives = [e for e in entries or self.selected() if is_archive(e.name, e.is_dir)]
        if not archives:
            self.say("select an archive to extract", "bad")
            return
        dest = self.cwd
        self.say(f"extracting {plural(len(archives), 'archive')}…", seconds=600)

        def work():
            names, errors = set(), []
            for e in archives:
                # into a hidden folder first: an archive holding one thing comes out as that thing, one
                # holding several as a folder named after the archive (not files strewn over this one)
                tmp = os.path.join(dest, free_name(dest, f".extracting {e.name}"))
                try:
                    os.mkdir(tmp)
                    r = subprocess.run(["bsdtar", "-xf", e.path, "-C", tmp], capture_output=True, text=True)
                    if r.returncode:
                        raise OSError(0, bsdtar_error(r.stderr))
                    inside = os.listdir(tmp)
                    if len(inside) == 1:
                        name = free_name(dest, inside[0])
                        os.rename(os.path.join(tmp, inside[0]), os.path.join(dest, name))
                        os.rmdir(tmp)
                    else:
                        name = free_name(dest, archive_stem(e.name))
                        os.rename(tmp, os.path.join(dest, name))
                    names.add(name)
                except OSError as err:
                    shutil.rmtree(tmp, ignore_errors=True)
                    errors.append(f"{e.name}: {err.strerror or err}")

            def after():
                self.say(errors[0] if errors else f"extracted {plural(len(names), 'item')}", "bad" if errors else "ok")
                if self.cwd == dest:
                    self.go(dest, remember=False, keep=names)
                return False
            GLib.idle_add(after)
        threading.Thread(target=work, daemon=True).start()

    def compress(self):
        sel = self.selected()
        if not sel:
            return
        dest = self.cwd
        base = archive_stem(sel[0].name) if len(sel) == 1 else os.path.basename(dest.rstrip("/")) or "Archive"

        def done(name):
            if "/" in name:
                self.say("a name can't have / in it", "bad")
                return
            name = free_name(dest, name if name.lower().endswith(".zip") else name + ".zip")
            self.say(f"compressing {plural(len(sel), 'item')}…", seconds=600)

            def work():
                # links stored as links; the names relative to here, so the zip holds them as they're shown
                r = subprocess.run(["bsdtar", "-a", "-cf", os.path.join(dest, name), "-C", dest, "--",
                                    *[e.name for e in sel]], capture_output=True, text=True)

                def after():
                    if r.returncode:
                        try:
                            os.remove(os.path.join(dest, name))   # half a zip is no use
                        except OSError:
                            pass
                        self.say(f"couldn't compress: {bsdtar_error(r.stderr)}", "bad")
                    else:
                        self.say(f"made “{name}”", "ok")
                    if self.cwd == dest:
                        self.go(dest, remember=False, keep={name})
                    return False
                GLib.idle_add(after)
            threading.Thread(target=work, daemon=True).start()
        self.ask("Compress to", done, name=base + ".zip", ok="Compress")

    def trash(self, permanent=False):
        sel = self.selected()
        if not sel:
            return
        what = f"“{sel[0].name}”" if len(sel) == 1 else f"{len(sel)} items"
        if permanent:
            self.ask(f"Delete {what} permanently? This can't be undone.", lambda _v: self.delete_now(sel),
                     ok="Delete", danger=True)
            return

        def work():
            stuck = []
            for e in sel:
                try:
                    Gio.File.new_for_path(e.path).trash(None)
                except GLib.Error:
                    stuck.append(e)   # no trash on that drive (or no permission)

            def after():
                if stuck:
                    names = f"“{stuck[0].name}”" if len(stuck) == 1 else f"{len(stuck)} items"
                    self.ask(f"{names} can't go to the trash here. Delete permanently?",
                             lambda _v: self.delete_now(stuck), ok="Delete", danger=True)
                else:
                    self.say(f"{what} moved to the trash")
                return False
            GLib.idle_add(after)
        threading.Thread(target=work, daemon=True).start()

    def delete_now(self, entries):
        def work():
            errors = []
            for e in entries:
                try:
                    if e.is_dir and not e.link:
                        shutil.rmtree(e.path)
                    else:
                        os.remove(e.path)
                except OSError as err:
                    errors.append(f"{e.name}: {err.strerror}")
            GLib.idle_add(lambda: self.say(errors[0] if errors else f"deleted {len(entries)} item"
                                           + "s" * (len(entries) != 1), "bad" if errors else "ok") and False)
        threading.Thread(target=work, daemon=True).start()

    # ---- details -------------------------------------------------------------------------------------
    def toggle_details(self, on=None):
        on = not self.details.get_visible() if on is None else on
        if self.details_btn.get_active() != on:
            self.details_btn.set_active(on)   # calls back here, once
            return
        self.details.set_visible(on)
        self.cols["type"].set_visible(not on)
        self.details_gen += 1   # hidden: a tally still running stops
        self.save_state()
        self.details_soon()

    def details_soon(self):
        """Repaint the details a moment after the selection settles (arrowing through a list, a rubberband)."""
        if self.details_timer:
            GLib.source_remove(self.details_timer)
        self.details_timer = GLib.timeout_add(80, self.paint_details) if self.details.get_visible() else 0

    def paint_details(self):
        """The one selected (the folder shown when nothing is), or what several add up to."""
        self.details_timer = 0
        self.details_gen += 1   # a tally still adding up the last one stops
        if not self.cwd:
            return False
        clear(self.details_body)
        grid = Gtk.Grid(column_spacing=10, row_spacing=6)
        rows = [0]

        def row(key, value):
            v = label(value, "details-val", wrap=True)
            v.set_selectable(True)
            v.set_hexpand(True)
            grid.attach(label(key, "details-key"), 0, rows[0], 1, 1)
            grid.attach(v, 1, rows[0], 1, 1)
            rows[0] += 1
            return v

        sel = self.selected()
        if len(sel) > 1:
            dirs = [e for e in sel if e.is_dir and not e.link]
            self.details_head(G_MANY, "accent", f"{len(sel)} items")
            self.details_acts(sel)
            row("Selected", ", ".join(filter(None, (dirs and plural(len(dirs), "folder"),
                                                    len(sel) > len(dirs) and plural(len(sel) - len(dirs), "file")))))
            files = sum(e.size for e in sel if e not in dirs)
            size = row("Size", "counting…" if dirs else human(files))
            if dirs:
                self.tally([e.path for e in dirs], files, len(sel) - len(dirs), size, row("Inside", ""))
            self.details_body.append(grid)
            return False

        path = sel[0].path if sel else self.cwd
        name = os.path.basename(path) or "/"
        try:
            lst = os.lstat(path)
            st = os.stat(path) if stat.S_ISLNK(lst.st_mode) else lst
        except OSError as err:   # gone, or a broken link
            self.details_head(G_LINK if os.path.islink(path) else G_FILE, "dim", name)
            row("Error", err.strerror)
            self.details_body.append(grid)
            return False
        is_dir, link = stat.S_ISDIR(st.st_mode), stat.S_ISLNK(lst.st_mode)
        glyph, cls, kind = kind_of(name, is_dir)
        self.details_head(glyph, cls, name)
        self.details_acts(sel)
        row("Type", f"Link to {kind.lower()}" if link else kind)
        if is_dir:
            try:
                row("Contains", plural(len(os.listdir(path)), "item"))
            except OSError:
                pass
            self.tally([path], 0, 0, row("Size", "counting…"), row("Inside", ""))
        else:
            row("Size", human(st.st_size) + (f" ({st.st_size:,} bytes)" if st.st_size >= 1024 else ""))
            if glyph == KINDS[0][1]:   # a picture: its size in pixels (read from its header)
                try:
                    fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
                except (GLib.Error, TypeError):   # unreadable, or no loader for it
                    fmt = None
                if fmt:
                    row("Dimensions", f"{w} × {h}")
        if not sel:   # what's selected is in the folder the path bar names
            row("Location", (os.path.dirname(path) or "/").replace(HOME, "~", 1))
        if link:
            row("Points to", os.readlink(path))
        row("Modified", when_full(st.st_mtime))
        try:   # the birth time: Gio has it (statx), os.stat doesn't
            info = Gio.File.new_for_path(path).query_info("time::created", Gio.FileQueryInfoFlags.NONE, None)
            if info.has_attribute("time::created"):
                row("Created", when_full(info.get_attribute_uint64("time::created")))
        except GLib.Error:
            pass
        row("Opened", when_full(st.st_atime))
        may = [w for w, bit in (("read", os.R_OK), ("change", os.W_OK)) if os.access(path, bit)]
        if not is_dir and os.access(path, os.X_OK):
            may.append("run")
        row("You can", f"{', '.join(may) or 'do nothing with it'} ({stat.S_IMODE(st.st_mode):o})").set_tooltip_text(
            stat.filemode(st.st_mode))
        try:
            owner = pwd.getpwuid(st.st_uid).pw_name
        except KeyError:
            owner = str(st.st_uid)
        try:
            group = grp.getgrgid(st.st_gid).gr_name
        except KeyError:
            group = str(st.st_gid)
        row("Owner", owner if owner == group else f"{owner}, group {group}")
        if not is_dir:
            ctype = Gio.content_type_guess(name, None)[0]
            if ctype:
                row("MIME type", Gio.content_type_get_mime_type(ctype) or ctype)
        self.details_body.append(grid)
        return False

    def details_acts(self, sel):
        """What's done most with what's selected, a click away (the rest: right click)."""
        if not self.manages:
            return
        acts = [button("Open", self.open_selected, "primary", tooltip="Enter"),
                button("Rename", self.rename, tooltip="F2") if len(sel) == 1 else button("Copy", self.copy, tooltip="Ctrl+C"),
                button("Trash", self.trash, "danger", tooltip="move to the trash (Del)")] if sel else [
                button("Open terminal", self.terminal, tooltip="in this folder (F4)")]
        row = box(False, 8, *acts)
        row.set_halign(Gtk.Align.CENTER)
        row.set_margin_bottom(4)
        self.details_body.append(row)

    def details_head(self, glyph, cls, name):
        g = icon(glyph, "details-glyph", size=44) if MODERN else label(glyph, "details-glyph", cls, xalign=0.5)
        if MODERN:   # it draws the icon in a square: only as wide as it
            g.set_halign(Gtk.Align.CENTER)
        n = label(name, "details-name", wrap=True, xalign=0.5)
        n.set_selectable(True)
        n.set_justify(Gtk.Justification.CENTER)
        self.details_body.append(box(True, 6, g, n))

    def tally(self, folders, size, files, size_label, count_label):
        """Add up the folders in a thread (each file once, links not followed, not into another drive) on top
        of size / files already counted; the labels show the totals as they grow. A repaint stops it."""
        gen = self.details_gen

        def show(size, files, dirs, done):
            if gen == self.details_gen:
                size_label.set_text(human(size) + ("" if done else "…"))
                count_label.set_text(f"{plural(files, 'file')}, {plural(dirs, 'folder')}")
            return False

        def work(size, files):
            dirs, last, seen = 0, time.monotonic(), set()
            for top in folders:
                try:
                    dev = os.stat(top).st_dev
                except OSError:
                    continue
                stack = [top]
                while stack:
                    if gen != self.details_gen:
                        return
                    try:
                        with os.scandir(stack.pop()) as it:
                            for de in it:
                                try:
                                    st = de.stat(follow_symlinks=False)
                                except OSError:
                                    continue
                                if stat.S_ISDIR(st.st_mode):
                                    if st.st_dev == dev:
                                        dirs += 1
                                        stack.append(de.path)
                                elif st.st_nlink < 2 or (st.st_dev, st.st_ino) not in seen:   # a hard link once
                                    if st.st_nlink > 1:
                                        seen.add((st.st_dev, st.st_ino))
                                    files += 1
                                    size += st.st_size
                    except OSError:
                        continue
                    if time.monotonic() - last > 0.3:
                        last = time.monotonic()
                        GLib.idle_add(show, size, files, dirs, False)
            GLib.idle_add(show, size, files, dirs, True)
        threading.Thread(target=work, args=(size, files), daemon=True).start()

    # ---- the clipboard: our own list, and file URIs for other apps ------------------------------------
    def copy(self, cut=False):
        sel = self.selected()
        if not sel:
            return
        paths = [e.path for e in sel]
        self.clip = ("cut" if cut else "copy", paths)
        uris = "\r\n".join(Gio.File.new_for_path(p).get_uri() for p in paths)
        gnome = ("cut" if cut else "copy") + "\n" + "\n".join(Gio.File.new_for_path(p).get_uri() for p in paths)
        provider = Gdk.ContentProvider.new_union([
            Gdk.ContentProvider.new_for_bytes("x-special/gnome-copied-files", GLib.Bytes.new(gnome.encode())),
            Gdk.ContentProvider.new_for_bytes("text/uri-list", GLib.Bytes.new(uris.encode())),
            Gdk.ContentProvider.new_for_bytes("text/plain;charset=utf-8", GLib.Bytes.new("\n".join(paths).encode()))])
        self.window.get_clipboard().set_content(provider)
        self.say(f"{'cut' if cut else 'copied'} {len(paths)} item{'s' * (len(paths) != 1)}" + (" (paste moves them)" if cut else ""))

    def copy_path(self):
        sel = self.selected()
        text = "\n".join(e.path for e in sel) if sel else self.cwd
        self.window.get_clipboard().set(text)
        self.say(f"path copied: {text if len(sel) <= 1 else f'{len(sel)} paths'}")

    def paste(self):
        """Ours first; else file URIs another app copied (Dolphin, a browser's download…)."""
        if self.clip:
            mode, paths = self.clip
            self.paste_paths(paths, move=mode == "cut")
            return
        cb = self.window.get_clipboard()

        def got(_cb, res):
            try:
                text = cb.read_text_finish(res) or ""
            except GLib.Error:
                text = ""
            paths = [Gio.File.new_for_uri(u.strip()).get_path() if u.strip().startswith("file://") else u.strip()
                     for u in text.splitlines() if u.strip()]
            paths = [p for p in paths if p and os.path.exists(p)]
            if paths:
                self.paste_paths(paths, move=False)
            else:
                self.say("nothing to paste", "bad")
        cb.read_text_async(None, got)

    def paste_paths(self, paths, move):
        dest = self.cwd
        for p in paths:
            if os.path.isdir(p) and (dest == p or dest.startswith(p.rstrip("/") + "/")):
                self.say(f"can't put “{os.path.basename(p)}” inside itself", "bad")
                return
        self.say(f"{'moving' if move else 'copying'} {len(paths)} item{'s' * (len(paths) != 1)}…", seconds=600)

        def work():
            done, errors, names = 0, [], set()
            for p in paths:
                if move and os.path.dirname(p.rstrip("/")) == dest:
                    continue   # already here
                name = free_name(dest, os.path.basename(p.rstrip("/")))
                target = os.path.join(dest, name)
                try:
                    if move:
                        shutil.move(p, target)
                    elif os.path.isdir(p) and not os.path.islink(p):
                        shutil.copytree(p, target, symlinks=True)
                    else:
                        shutil.copy2(p, target, follow_symlinks=False)
                    done += 1
                    names.add(name)
                except (OSError, shutil.Error) as err:
                    errors.append(f"{os.path.basename(p)}: {getattr(err, 'strerror', None) or err}")

            def after():
                if move and not errors:
                    self.clip = None   # moved: nothing left to paste
                self.say(errors[0] if errors else f"{'moved' if move else 'copied'} {done} item{'s' * (done != 1)}",
                         "bad" if errors else "ok")
                if self.cwd == dest:
                    self.go(dest, remember=False, keep=names)
                return False
            GLib.idle_add(after)
        threading.Thread(target=work, daemon=True).start()

    # ---- the right-click menu ------------------------------------------------------------------------
    def row_menu(self, gesture, item, x, y):
        gesture.set_state(Gtk.EventSequenceState.CLAIMED)   # not the folder's menu as well
        pos = item.get_position()
        if not self.sel.is_selected(pos):
            self.sel.select_item(pos, True)
        _ok, pt = gesture.get_widget().compute_point(self.lister, Graphene.Point().init(x, y))
        self.menu(self.selected(), self.lister, pt.x, pt.y)

    def menu(self, sel, parent, x, y):
        items = []
        if sel:
            items += [("Open", self.open_selected, "Enter"), ("Details", lambda: self.toggle_details(True), "Ctrl+I"),
                      None,
                      ("Cut", lambda: self.copy(cut=True), "Ctrl+X"), ("Copy", self.copy, "Ctrl+C"),
                      ("Copy path", self.copy_path, "Ctrl+Shift+C"), None]
            if any(is_archive(e.name, e.is_dir) for e in sel):
                items.append(("Extract here", self.extract, "Ctrl+E"))
            items.append(("Compress to zip…", self.compress, "Ctrl+Shift+E"))
            if len(sel) == 1:
                items.append(("Rename…", self.rename, "F2"))
            items += [("Move to trash", self.trash, "Del"), ("Delete permanently…", lambda: self.trash(True), "Shift+Del"),
                      None, *self.new_items()]   # here too: a full folder has no empty part to right-click
        else:
            items += [*self.new_items(), None, ("Paste", self.paste, "Ctrl+V"), ("Copy path", self.copy_path, "Ctrl+Shift+C"), None,
                      ("Open terminal here", self.terminal, "F4"), ("Details", lambda: self.toggle_details(True), "Ctrl+I"),
                      ("Hide hidden files" if self.show_hidden else "Show hidden files", self.toggle_hidden, "Ctrl+H")]
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        self.pop_menu(items, parent, rect)

    def new_items(self):
        return [("New folder…", self.new_folder, "Ctrl+Shift+N"), ("New file…", lambda: self.new_folder(file=True), "Ctrl+N")]

    def pop_menu(self, items, parent, rect=None):
        """items: (text, fn, key) or None for a line; under parent, at rect (else the whole of parent)."""
        pop = Gtk.Popover(has_arrow=False)
        pop.add_css_class("files-menu")
        pop.set_parent(parent)
        if rect:
            pop.set_pointing_to(rect)
        col = box(True, 0)
        for it in items:
            if it is None:
                sep = Gtk.Separator()
                sep.set_margin_top(3)
                sep.set_margin_bottom(3)
                col.append(sep)
                continue
            text, fn, key = it
            row = box(False, 24, label(text, *(("red",) if "Delete" in text else ())), label(key, "dim"))
            row.get_first_child().set_hexpand(True)
            b = Gtk.Button(child=row)
            b.add_css_class("flat")
            b.add_css_class("menu-btn")
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            col.append(b)
        pop.set_child(col)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    # ---- keys -----------------------------------------------------------------------------------------
    def key(self, keyval, state):
        ctrl = bool(state & Gdk.ModifierType.CONTROL_MASK)
        shift = bool(state & Gdk.ModifierType.SHIFT_MASK)
        alt = bool(state & Gdk.ModifierType.ALT_MASK)
        k = Gdk.keyval_to_lower(keyval)
        if keyval == Gdk.KEY_Escape:
            if self.prompt.get_visible():
                self.prompt_close()
            elif self.path_entry.get_visible():
                self.paint_crumbs()
                self.lister.grab_focus()
            elif self.filter.get_text():
                self.filter.set_text("")
                self.lister.grab_focus()
            else:
                self.sel.unselect_all()
            return True
        if ctrl and k == Gdk.KEY_l:
            self.edit_path()
            return True
        if ctrl and k == Gdk.KEY_f:
            self.filter.grab_focus()
            return True
        if ctrl and k == Gdk.KEY_i:
            self.toggle_details()
            return True
        if ctrl and k in (Gdk.KEY_1, Gdk.KEY_2):
            self.set_view(k == Gdk.KEY_2)
            return True
        if self.typing():
            return False
        if alt and keyval == Gdk.KEY_Left or keyval == Gdk.KEY_BackSpace:
            self.go_back()
        elif alt and keyval == Gdk.KEY_Right:
            self.go_forward()
        elif alt and keyval == Gdk.KEY_Up:
            self.go_up()
        elif keyval == Gdk.KEY_slash:
            self.filter.grab_focus()
        elif ctrl and k == Gdk.KEY_h:
            self.toggle_hidden()
        elif ctrl and shift and k == Gdk.KEY_n:
            self.new_folder()
        elif ctrl and k == Gdk.KEY_n:
            self.new_folder(file=True)
        elif ctrl and shift and k == Gdk.KEY_c:
            self.copy_path()
        elif ctrl and k == Gdk.KEY_c:
            self.copy()
        elif ctrl and k == Gdk.KEY_x:
            self.copy(cut=True)
        elif ctrl and k == Gdk.KEY_v:
            self.paste()
        elif ctrl and shift and k == Gdk.KEY_e:
            self.compress()
        elif ctrl and k == Gdk.KEY_e:
            self.extract()
        elif keyval == Gdk.KEY_F2:
            self.rename()
        elif keyval == Gdk.KEY_Delete:
            self.trash(permanent=shift)
        elif keyval == Gdk.KEY_F4:
            self.terminal()
        elif keyval == Gdk.KEY_F5:
            self.reload()
        else:
            return False
        return True


class FilesApp(PanelApp):
    """The panels' window, also taking a folder to open: `filesgui.py <folder>` (xdg-open of a folder)
    sends it to the running one, which goes there."""
    def __init__(self, view):
        super().__init__(view, "sami.files", (1200, 720), toggle=False)
        self.set_flags(Gio.ApplicationFlags.HANDLES_OPEN)

    def do_open(self, files, _n, _hint):
        self.activate()
        p = files[0].get_path() if files else None
        if p:
            GLib.idle_add(lambda: (self.view.go(p) if os.path.isdir(p) else
                                   self.view.go(os.path.dirname(p), keep={os.path.basename(p)})) and False)


def main():
    gc.disable()   # as gtkkit.run: the collector only on the main loop (GTK is main-thread only)
    GLib.timeout_add_seconds(30, collect)
    FilesApp(Files()).run(sys.argv)


if __name__ == "__main__":
    main()
