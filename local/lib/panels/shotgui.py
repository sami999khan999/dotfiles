#!/usr/bin/env python3
# shotgui.py — Screenshot & draw (Super + Shift + D): the screen freezes, you pick a part of it and draw on it right
# there: pen, marker, line, arrow, box, circle, text, step numbers, hiding a part. Then it's saved and copied, only
# copied, sent to the phone, or pinned: the picture stays on top of every workspace. The plain screenshot
# (screenshot.sh, Super + Shift + S) stays the quick one.
#   shotgui.py              freeze and pick (run again: cancelled)
#   shotgui.py --wait 3     in 3 seconds (T while picking: time to open a menu that a key would close)
# Picking: drag an area, click a window, F the whole screen. Then Enter saves and copies; the letters are in the tooltips.
# One window per screen on the layer above everything (gtk4-layer-shell), showing grim's picture of it: taken before GTK
# starts, so it's the screen as it was at the key. It never opens warm (local/bin/panel): the layer library must be
# loaded before GTK. Tool, colour and thickness are remembered in ~/.local/state/screenshot/state.json.
import fcntl, io, json, math, os, signal, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(os.path.dirname(HERE), "hypr")]
import hyprsock

RUN = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
LOCK = f"{RUN}/screenshot-draw.lock"
STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "screenshot", "state.json")
SCRIPT = os.path.expanduser("~/.config/hypr/scripts/screenshot.sh")
LSEND = os.path.expanduser("~/.local/bin/lsend")


def only_one():
    """The lock's file; None when one was already up: that one is closed instead."""
    f = open(LOCK, "a+")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.seek(0)
        pid = f.read().strip()
        if pid.isdigit():   # it holds the lock, so the number is its own
            os.kill(int(pid), signal.SIGTERM)
        return None
    f.truncate(0)
    f.write(str(os.getpid()))
    f.flush()
    return f


def grab():
    """Every screen's picture being taken: [(Hyprland's monitor, grim, its file)]. The files have no name, in memory."""
    out = []
    for m in hyprsock.query("monitors") or []:
        f = tempfile.TemporaryFile(dir=RUN)
        out.append((m, subprocess.Popen(["grim", "-t", "ppm", "-o", m["name"], "-"], stdout=f), f))
    return out


held, shots, clients = None, [], []
if __name__ == "__main__":
    held = only_one()
    if not held:
        sys.exit()
    if sys.argv[1:2] == ["--wait"]:
        time.sleep(float(sys.argv[2]))
    shots, clients = grab(), hyprsock.query("clients") or []

import ctypes
ctypes.CDLL("libgtk4-layer-shell.so")   # before GTK loads Wayland's library, or it can't make a layer window
from dataclasses import dataclass, replace

import cairo
import numpy as np
import gi
gi.require_version("GLibUnix", "2.0")
gi.require_version("Gtk4LayerShell", "1.0")
gi.require_version("PangoCairo", "1.0")
from gtkkit import Gdk, Gio, GLib, Graphene, Gtk, Pango, box, button, hint_markup, install_css, rgbf
from gi.repository import GLibUnix, Gtk4LayerShell as Layer, PangoCairo
from tips import Tips

# What's drawn is part of the picture, not of the desktop: strong colours that show on any page, the same in every theme
COLOURS = [("#ff3b30", "Red"), ("#ff9500", "Orange"), ("#ffd60a", "Yellow"), ("#30d158", "Green"), ("#0a84ff", "Blue"),
           ("#bf5af2", "Violet"), ("#ffffff", "White"), ("#111111", "Black")]
SIZES = [(2, "Thin"), (4, "Medium"), (8, "Thick")]
THIN, THICK = 1, 24
TOOLS = [("move", "\U000f01be", "Move and resize", "V"), ("pen", "\U000f03eb", "Pen", "P"), ("marker", "\uf1fc", "Marker", "M"),
         ("line", "\U000f055e", "Line", "L"), ("arrow", "\U000f005c", "Arrow", "A"), ("box", "\U000f0763", "Box", "R"),
         ("circle", "\U000f0766", "Circle", "O"), ("text", "\uf031", "Text", "T"),
         ("number", "\U000f0ca1", "Step number", "N"), ("hide", "\uf070", "Hide what's under it", "H")]
FILLED = "\U000f0764"      # a full square: boxes and circles filled in
TWO = {"line", "arrow", "box", "circle", "hide"}   # shapes of two points
HANDLES = [(0, 0), (.5, 0), (1, 0), (1, .5), (1, 1), (.5, 1), (0, 1), (0, .5)]
CURSORS = ["nw-resize", "n-resize", "ne-resize", "e-resize", "se-resize", "s-resize", "sw-resize", "w-resize"]
NEAR = 9                   # px round a handle that take hold of it
MOVED = 4                  # px before a click is a drag
GAP = 10                   # px between the selection and its toolbar
BLOCK = 14                 # px of a hidden part's squares

CSS = """
window.panel.shot, window.panel.shot-pin { background: transparent; backdrop-filter: none; }
.shot-bar, .shot-hint { background: var(--raised); border: 1px solid alpha(var(--text), .14); border-radius: 12px; padding: 6px; }
.shot-hint { padding: 8px 16px; }
.shot-bar button { min-width: 20px; min-height: 22px; padding: 5px 6px; }
.shot-bar image.icon { color: var(--text-2); }   /* one grey: the colours here are the ones to draw with */
.shot-bar button.on { background: alpha(var(--text), .16); }
.shot-bar button.done { padding: 5px 14px; }
.shot-bar .split { min-width: 1px; margin: 5px 5px; background: alpha(var(--text), .14); }
.shot-pin-frame { outline: 2px solid mix(var(--bg), var(--text), .45); outline-offset: -2px; }   /* shows on a light and a dark page; drawn over the edge, as a border would shrink the picture */
.shot-pin button { background: var(--raised); margin: 6px; padding: 3px; min-width: 18px; min-height: 18px; }
"""


# ---- what's drawn -----------------------------------------------------------------------------------------------

def opposite(rgb):
    """Black or white, whichever shows on that colour."""
    return (.07,) * 3 if sum(c * k for c, k in zip(rgb, (.3, .59, .11))) > .6 else (1, 1, 1)


@dataclass(frozen=True)
class Shape:
    """One thing drawn, in the screen's own px. Never changed, only replaced: undo keeps the lists as they were."""
    kind: str
    points: tuple
    colour: str
    width: float
    text: str = ""        # a text's words, a step's number
    fill: bool = False

    def layout(self, cr=None):
        cr = cr or cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
        layout = PangoCairo.create_layout(cr)
        font = Pango.FontDescription.from_string("Sans Bold")
        font.set_absolute_size((self.radius() * 1.15 if self.kind == "number" else 13 + self.width * 2.5) * Pango.SCALE)
        layout.set_font_description(font)
        layout.set_text(self.text, -1)
        return layout

    def radius(self):
        return 11 + self.width * 1.2

    def bounds(self):
        """x, y, width, height of all it draws."""
        xs, ys = [p[0] for p in self.points], [p[1] for p in self.points]
        x, y, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
        if self.kind == "text":
            w, h = self.layout().get_pixel_size()
            pad = 4
        elif self.kind == "number":
            pad = self.radius() + 2
        elif self.kind == "hide":
            pad = 0
        else:
            pad = {"marker": self.width * 2.5, "arrow": self.head() + self.width}.get(self.kind, self.width) + 2
        return x - pad, y - pad, w + 2 * pad, h + 2 * pad

    def head(self):
        return 9 + self.width * 2.6

    def path(self, cr):
        pts = self.points
        (x, y), (x2, y2) = pts[0], pts[-1]
        if self.kind == "box":
            cr.rectangle(min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y))
        elif self.kind == "circle":
            cr.save()
            cr.translate((x + x2) / 2, (y + y2) / 2)
            cr.scale(max(abs(x2 - x) / 2, .5), max(abs(y2 - y) / 2, .5))
            cr.new_sub_path()
            cr.arc(0, 0, 1, 0, 2 * math.pi)
            cr.restore()
        elif self.kind in ("pen", "marker"):
            cr.move_to(x, y)
            for (ax, ay), (bx, by) in zip(pts[1:], pts[2:]):   # through the middles, each point pulling: no corners
                mx, my = (ax + bx) / 2, (ay + by) / 2
                px, py = cr.get_current_point()
                cr.curve_to(px + (ax - px) * 2 / 3, py + (ay - py) * 2 / 3, mx + (ax - mx) * 2 / 3, my + (ay - my) * 2 / 3, mx, my)
            cr.line_to(x2, y2)
        else:
            cr.move_to(x, y)
            cr.line_to(x2, y2)

    def draw(self, cr, shot):
        cr.save()
        cr.set_line_cap(cairo.LINE_CAP_ROUND)
        cr.set_line_join(cairo.LINE_JOIN_ROUND)
        cr.set_line_width(self.width)
        rgb = [int(self.colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        cr.set_source_rgb(*rgb)
        (x, y), (x2, y2) = self.points[0], self.points[-1]
        if self.kind == "hide":
            shot.squares(cr, min(x, x2), min(y, y2), abs(x2 - x), abs(y2 - y))
        elif self.kind == "text":
            layout = self.layout(cr)
            cr.move_to(x, y)
            PangoCairo.layout_path(cr, layout)   # an outline first: words over words couldn't be read
            cr.set_line_width(4)
            cr.set_source_rgb(*opposite(rgb))
            cr.stroke()
            cr.set_source_rgb(*rgb)
            cr.move_to(x, y)
            PangoCairo.show_layout(cr, layout)
        elif self.kind == "number":
            cr.arc(x, y, self.radius(), 0, 2 * math.pi)
            cr.fill()
            layout = self.layout(cr)
            w, h = layout.get_pixel_size()
            cr.set_source_rgb(*opposite(rgb))
            cr.move_to(x - w / 2, y - h / 2)
            PangoCairo.show_layout(cr, layout)
        elif self.kind == "arrow":
            angle, long = math.atan2(y2 - y, x2 - x), math.hypot(x2 - x, y2 - y)
            head = min(self.head(), long)
            cr.move_to(x, y)
            cr.line_to(x2 - math.cos(angle) * head * .8, y2 - math.sin(angle) * head * .8)   # not through the tip
            cr.stroke()
            cr.move_to(x2, y2)
            for side in (-.45, .45):
                cr.line_to(x2 - math.cos(angle + side) * head, y2 - math.sin(angle + side) * head)
            cr.close_path()
            cr.fill()
        else:
            if self.kind == "marker":
                cr.set_source_rgba(*rgb, .4)
                cr.set_line_width(self.width * 5)
            self.path(cr)
            if self.fill and self.kind in ("box", "circle"):
                cr.fill_preserve()
            cr.stroke()
        cr.restore()

    def under(self, x, y):
        """Whether a click there is on it."""
        if self.kind in ("text", "number", "hide"):
            bx, by, w, h = self.bounds()
            return bx <= x <= bx + w and by <= y <= by + h
        cr = cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1))
        cr.set_line_width(self.width * (5 if self.kind == "marker" else 1) + 10)
        self.path(cr)
        return cr.in_stroke(x, y) or (self.fill and self.kind in ("box", "circle") and cr.in_fill(x, y))

    def by(self, dx, dy):
        return replace(self, points=tuple((x + dx, y + dy) for x, y in self.points))


class Shot:
    """One screen's picture: its pixels, and the size it's shown at."""

    def __init__(self, ppm, scale):
        magic, size, _max, rest = ppm.split(b"\n", 3)
        assert magic == b"P6", "not a picture from grim"
        self.wide, self.high = (int(n) for n in size.split())
        self.scale = scale
        self.pixels = np.frombuffer(rest, np.uint8, self.wide * self.high * 3).reshape(self.high, self.wide, 3)
        self.texture = Gdk.MemoryTexture.new(self.wide, self.high, Gdk.MemoryFormat.R8G8B8,
                                             GLib.Bytes.new(self.pixels.tobytes()), self.wide * 3)

    def surface(self, pixels):
        """Those pixels for cairo (which wants blue first, and a fourth byte)."""
        high, wide = pixels.shape[:2]
        data = np.full((high, wide, 4), 255, np.uint8)
        data[..., :3] = pixels[..., ::-1]
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, wide, high, wide * 4)

    def part(self, x, y, w, h):
        """The px of the picture under that part of the screen: left, top, right, bottom."""
        s = self.scale
        left, top = max(0, round(x * s)), max(0, round(y * s))
        return left, top, max(left + 1, min(self.wide, round((x + w) * s))), max(top + 1, min(self.high, round((y + h) * s)))

    def squares(self, cr, x, y, w, h):
        """That part in large squares, each the average of what's under it."""
        left, top, right, bottom = self.part(x, y, w, h)
        cut = self.pixels[top:bottom, left:right].astype(np.uint32)
        if not cut.size:
            return
        n = max(2, round(BLOCK * self.scale))
        rows, cols = np.arange(0, cut.shape[0], n), np.arange(0, cut.shape[1], n)
        total = np.add.reduceat(np.add.reduceat(cut, rows, 0), cols, 1)
        count = np.outer(np.diff([*rows, cut.shape[0]]), np.diff([*cols, cut.shape[1]]))[..., None]
        cr.save()
        cr.rectangle(x, y, w, h)
        cr.clip()
        cr.translate(left / self.scale, top / self.scale)
        cr.scale(n / self.scale, n / self.scale)
        cr.set_source_surface(self.surface((total // count).astype(np.uint8)))
        cr.get_source().set_filter(cairo.FILTER_NEAREST)
        cr.get_source().set_extend(cairo.EXTEND_PAD)
        cr.paint()
        cr.restore()

    def render(self, sel, shapes):
        """The picked part with what's drawn on it, at the screen's full sharpness."""
        left, top, right, bottom = self.part(*sel)
        out = self.surface(self.pixels[top:bottom, left:right])
        cr = cairo.Context(out)
        cr.translate(-left, -top)
        cr.scale(self.scale, self.scale)
        for s in shapes:
            s.draw(cr, self)
        out.flush()
        return out


# ---- the frozen screen ------------------------------------------------------------------------------------------

def rgba(colour, alpha=1.0):
    c = Gdk.RGBA()
    c.red, c.green, c.blue, c.alpha = *rgbf(colour), alpha
    return c


def rect(x, y, w, h):
    return Graphene.Rect().init(x, y, w, h)


class Canvas(Gtk.Widget):
    """The picture, the selection and the drawings. GTK keeps what each finished drawing looks like (nodes), so a
    stroke being drawn redraws only itself."""
    __gtype_name__ = "ShotCanvas"

    def __init__(self, app, shot, windows):
        super().__init__(hexpand=True, vexpand=True)
        self.app, self.shot, self.windows = app, shot, windows   # windows: their (x, y, w, h) here, the front one first
        self.sel, self.over = None, None      # the selection; the window under the mouse while there's none
        self.shapes, self.past, self.future = [], [], []
        self.live = None                      # what's being drawn, or the text being typed
        self.typing, self.replaced = False, None
        self.chosen = None                    # the drawing a click took (tool "move")
        self.doing, self.nodes = None, {}
        drag = Gtk.GestureDrag(button=1)
        drag.connect("drag-begin", self.press)
        drag.connect("drag-update", self.drag)
        drag.connect("drag-end", self.release)
        self.add_controller(drag)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda _c, x, y: self.point(x, y))
        motion.connect("motion", lambda _c, x, y: self.point(x, y))
        motion.connect("leave", lambda *_: self.look_at(None))
        self.add_controller(motion)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL | Gtk.EventControllerScrollFlags.DISCRETE)
        wheel.connect("scroll", lambda _c, _dx, dy: self.app.thicker(-dy) or True)
        self.add_controller(wheel)
        self.set_cursor_from_name("crosshair")

    # ---- drawing it ----
    def node(self, shape):
        if shape not in self.nodes:
            snap = Gtk.Snapshot()
            shape.draw(snap.append_cairo(rect(*shape.bounds())), self.shot)
            self.nodes[shape] = snap.to_node()
        return self.nodes[shape]

    def do_snapshot(self, snap):
        w, h = self.get_width(), self.get_height()
        snap.append_texture(self.shot.texture, rect(0, 0, w, h))
        lit = self.sel or self.over
        dim = rgba("#16161e", .55 if self.sel else .4)
        if not lit:
            snap.append_color(dim, rect(0, 0, w, h))
            return
        x, y, sw, sh = lit
        for r in ((0, 0, w, y), (0, y + sh, w, h - y - sh), (0, y, x, sh), (x + sw, y, w - x - sw, sh)):
            if r[2] > 0 and r[3] > 0:
                snap.append_color(dim, rect(*r))
        snap.push_clip(rect(*lit))
        for s in self.shapes:
            if s is not self.replaced and (node := self.node(s)):
                snap.append_node(node)
        if self.live and (self.live.kind != "text" or self.live.text):
            self.live.draw(snap.append_cairo(rect(*self.live.bounds())), self.shot)
        snap.pop()
        accent = rgba("#6b8fe0")
        self.frame(snap, accent, x - 1, y - 1, sw + 2, sh + 2, 1 if self.sel else 2)
        if self.typing:
            layout, text = self.live.layout(), self.live.text
            caret, *marked = self.app.editor.places()
            tx, ty = self.live.points[0]
            for i in range(*marked):   # the selected letters
                if text[i] != "\n":
                    at = layout.index_to_pos(len(text[:i].encode()))
                    snap.append_color(rgba("#6b8fe0", .45), rect(tx + at.x / Pango.SCALE, ty + at.y / Pango.SCALE, at.width / Pango.SCALE, at.height / Pango.SCALE))
            at = layout.get_cursor_pos(len(text[:caret].encode()))[0]
            snap.append_color(rgba("#6b8fe0"), rect(tx + at.x / Pango.SCALE, ty + at.y / Pango.SCALE, 2, at.height / Pango.SCALE))
        if self.chosen in self.shapes:
            bx, by, bw, bh = self.chosen.bounds()
            self.frame(snap, accent, bx - 2, by - 2, bw + 4, bh + 4, 1)
        if self.sel:
            for fx, fy in HANDLES:
                hx, hy = x + sw * fx, y + sh * fy
                snap.append_color(rgba("#16161e"), rect(hx - 5, hy - 5, 10, 10))
                snap.append_color(accent, rect(hx - 4, hy - 4, 8, 8))
        self.size_label(snap, x, y, sw, sh)

    def frame(self, snap, colour, x, y, w, h, thick):
        for r in ((x, y, w, thick), (x, y + h - thick, w, thick), (x, y, thick, h), (x + w - thick, y, thick, h)):
            snap.append_color(colour, rect(*r))

    def size_label(self, snap, x, y, w, h):
        left, top, right, bottom = self.shot.part(x, y, w, h)
        layout = self.create_pango_layout(f"{right - left} × {bottom - top}")
        lw, lh = layout.get_pixel_size()
        lx, ly = max(0, min(x, self.get_width() - lw - 14)), y - lh - 14
        if ly < 0:
            lx, ly = lx + 8, y + 8
        snap.append_color(rgba("#16161e", .85), rect(lx, ly, lw + 14, lh + 6))
        snap.save()
        snap.translate(Graphene.Point().init(lx + 7, ly + 3))
        snap.append_layout(layout, rgba("#c0caf5"))
        snap.restore()

    # ---- the mouse ----
    def window_at(self, x, y):
        return next((r for r in self.windows if r[0] <= x < r[0] + r[2] and r[1] <= y < r[1] + r[3]),
                    (0, 0, self.get_width(), self.get_height()))

    def handle_at(self, x, y):
        if self.sel:
            sx, sy, w, h = self.sel
            for i, (fx, fy) in enumerate(HANDLES):
                if max(abs(sx + w * fx - x), abs(sy + h * fy - y)) <= NEAR:
                    return i
        return None

    def in_sel(self, x, y):
        sx, sy, w, h = self.sel
        return sx <= x <= sx + w and sy <= y <= sy + h

    def shape_at(self, x, y, kind=None):
        return next((s for s in reversed(self.shapes) if s.under(x, y) and kind in (None, s.kind)), None)

    def look_at(self, window):
        if window != self.over:
            self.over = window
            self.queue_draw()

    def point(self, x, y):
        """The mouse is there: what a press would do, as its cursor."""
        if self.doing:
            return
        if not self.sel:
            self.look_at(None if self.app.busy_elsewhere(self) else self.window_at(x, y))
            return
        i = self.handle_at(x, y)
        name = "crosshair"
        if i is not None:
            name = CURSORS[i]
        elif self.app.tool == "move" and self.in_sel(x, y):
            name = "grab" if self.shape_at(x, y) else "move"
        elif self.app.tool == "text" and self.in_sel(x, y):
            name = "text"
        self.set_cursor_from_name(name)

    def press(self, _g, x, y):
        if self.app.busy_elsewhere(self):
            return
        if self.typing and self.live.text and self.live.under(x, y):   # in the text being typed: the caret goes there
            self.at, self.doing = (x, y), ("caret", self.letter_at(x, y))
            self.app.editor.select(self.doing[1], self.doing[1])
            return
        self.end_text()
        self.app.take(self)
        self.at, tool = (x, y), self.app.tool
        if not self.sel:
            self.doing = ("pick", None)
            return
        i, hit = self.handle_at(x, y), self.shape_at(x, y)
        self.chosen, was = None, self.chosen
        if i is not None:
            self.chosen, self.doing = was, ("resize", (HANDLES[i], self.sel))
        elif not self.in_sel(x, y):   # outside: another part, what's drawn stays where it is on the screen
            self.doing = ("pick", self.sel)
        elif tool == "move" and hit:
            self.chosen, self.doing = hit, ("carry", hit)
        elif tool == "move":
            self.doing = ("shift", self.sel)
        elif tool == "text":
            self.start_text(x, y)
        elif tool == "number":
            n = max((int(s.text) for s in self.shapes if s.kind == "number"), default=0) + 1
            self.live, self.doing = self.new(((x, y),), str(n)), ("place", None)
        else:
            self.live, self.doing = self.new(((x, y),) * (2 if tool in TWO else 1)), ("draw", None)
        self.app.show_bar(self.doing is None or self.doing[0] not in ("resize", "shift", "pick"))
        self.queue_draw()

    def new(self, points, text=""):
        a = self.app
        return Shape(a.tool, tuple(points), a.colour, a.width, text, a.fill and a.tool in ("box", "circle"))

    def drag(self, gesture, dx, dy):
        if not self.doing:
            return
        what, was = self.doing
        w, h = self.get_width(), self.get_height()
        (ax, ay), x, y = self.at, self.at[0] + dx, self.at[1] + dy
        cx, cy = max(0, min(x, w)), max(0, min(y, h))
        straight = bool(gesture.get_current_event_state() & Gdk.ModifierType.SHIFT_MASK)
        if what == "pick":
            if self.sel == was and max(abs(dx), abs(dy)) < MOVED:
                return
            self.over = None
            self.sel = self.whole(min(ax, cx), min(ay, cy), max(ax, cx), max(ay, cy))
            self.app.show_bar(False)
        elif what == "resize":
            (fx, fy), (sx, sy, sw, sh) = was
            x1, x2 = (cx if fx == 0 else sx), (cx if fx == 1 else sx + sw)
            y1, y2 = (cy if fy == 0 else sy), (cy if fy == 1 else sy + sh)
            self.sel = self.whole(min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2))
        elif what == "shift":
            sx, sy, sw, sh = was
            self.sel = round(max(0, min(sx + dx, w - sw))), round(max(0, min(sy + dy, h - sh))), sw, sh
        elif what == "carry":
            self.live, self.replaced = was.by(dx, dy), was
            self.chosen = None
        elif what == "caret":
            self.app.editor.select(was, self.letter_at(x, y))
        elif what == "place":
            self.live = replace(self.live, points=((x, y),))
        elif self.live.kind in TWO:
            if straight:
                x, y = self.level(ax, ay, x, y)
            self.live = replace(self.live, points=((ax, ay), (x, y)))
        elif straight:   # a pen or marker held straight: a line from where it began
            self.live = replace(self.live, points=((ax, ay), self.level(ax, ay, x, y)))
        elif math.dist(self.live.points[-1], (x, y)) >= 2:
            self.live = replace(self.live, points=(*self.live.points, (x, y)))
        self.queue_draw()

    def level(self, ax, ay, x, y):
        """Shift: a square, a circle, or a line at a multiple of 45°."""
        dx, dy = x - ax, y - ay
        if self.live.kind in ("box", "circle", "hide"):
            side = max(abs(dx), abs(dy))
            return ax + math.copysign(side, dx), ay + math.copysign(side, dy)
        angle = round(math.atan2(dy, dx) / (math.pi / 4)) * math.pi / 4
        long = math.hypot(dx, dy)
        return ax + math.cos(angle) * long, ay + math.sin(angle) * long

    def whole(self, x1, y1, x2, y2):
        x1, y1 = round(x1), round(y1)
        return x1, y1, max(1, round(x2) - x1), max(1, round(y2) - y1)

    def release(self, _g, dx, dy):
        if not self.doing:
            return
        (what, was), self.doing = self.doing, None
        if what == "pick" and max(abs(dx), abs(dy)) < MOVED and not was:   # a click: the window under it
            self.pick(self.window_at(*self.at))
        elif what == "carry" and self.replaced:
            self.keep([self.live if s is was else s for s in self.shapes])
            self.chosen = self.live
        elif what in ("draw", "place"):
            if self.live.kind not in TWO or math.dist(*self.live.points) >= 3:
                self.keep([*self.shapes, self.live])
        if what == "caret":   # still being typed
            return
        self.live = self.replaced = None
        self.app.show_bar(bool(self.sel))
        self.queue_draw()

    def pick(self, sel):
        self.over, self.sel = None, sel
        self.app.take(self)
        self.app.show_bar(True)
        self.queue_draw()

    # ---- what's been drawn ----
    def keep(self, shapes):
        self.past.append(self.shapes)
        self.shapes, self.future = shapes, []
        self.nodes = {s: n for s, n in self.nodes.items() if s in shapes}

    def step(self, back):
        self.end_text()
        source, other = (self.past, self.future) if back else (self.future, self.past)
        if source:
            other.append(self.shapes)
            self.shapes, self.chosen = source.pop(), None
            self.queue_draw()

    def remove(self):
        if self.chosen in self.shapes:
            self.keep([s for s in self.shapes if s is not self.chosen])
            self.chosen = None
            self.queue_draw()

    def restyle(self, **what):
        """A new colour or thickness, also for the drawing that's chosen or the text being typed."""
        if self.typing:
            self.live = replace(self.live, **what)
        elif self.chosen in self.shapes:
            new = replace(self.chosen, **what)
            self.keep([new if s is self.chosen else s for s in self.shapes])
            self.chosen = new
        self.queue_draw()

    # ---- text ----
    def start_text(self, x, y):
        """Typed right on the picture; a click on a text goes on with that one."""
        self.replaced = self.shape_at(x, y, "text")
        self.live = self.replaced or self.new(((x, y - 14),))
        self.typing = True
        self.app.editor.begin(self.live.text)

    def typed(self, text):
        """The editor has something else in it, or its caret moved."""
        if self.typing:
            self.live = replace(self.live, text=text)
            self.queue_draw()

    def letter_at(self, x, y):
        """Which place between the letters is nearest, in the text being typed."""
        tx, ty = self.live.points[0]
        _in, index, after = self.live.layout().xy_to_index(int((x - tx) * Pango.SCALE), int((y - ty) * Pango.SCALE))
        return len(self.live.text.encode()[:index].decode()) + after

    def end_text(self):
        if not self.typing:
            return
        self.typing = False
        self.app.editor.end()
        live, old, self.live, self.replaced = self.live, self.replaced, None, None
        if live != old and (live.text.strip() or old):
            rest = [s for s in self.shapes if s is not old]
            self.keep([*rest, live] if live.text.strip() else rest)
        self.queue_draw()


class Editor(Gtk.TextView):
    """What the text tool types into: GTK's own text editor, unseen, so every key does what it does in any app (a word
    deleted or jumped over, a selection, copy and paste, undo, accents made of two keys). The Canvas draws what's in it."""
    __gtype_name__ = "ShotEditor"

    def __init__(self, changed):
        super().__init__(opacity=0, can_target=False, focusable=False, accepts_tab=False, halign=Gtk.Align.START, valign=Gtk.Align.START)
        self.set_size_request(1, 1)
        self.changed, self.words = changed, self.get_buffer()
        self.words.connect("changed", lambda *_: self.tell())
        self.words.connect("notify::cursor-position", lambda *_: self.tell())
        self.words.connect("mark-set", lambda _b, _at, mark: self.tell() if mark.get_name() == "selection_bound" else None)

    def tell(self):
        self.changed(self.words.get_text(*self.words.get_bounds(), True))

    def begin(self, text):
        self.words.begin_irreversible_action()   # undo stops at the text as it was
        self.words.set_text(text)
        self.words.end_irreversible_action()
        self.set_focusable(True)
        self.grab_focus()

    def end(self):
        self.set_focusable(False)
        self.get_root().set_focus(None)

    def places(self):
        """The caret, and from where to where is selected, counted in letters."""
        some = self.words.get_selection_bounds()
        return (self.words.props.cursor_position, *((i.get_offset() for i in some) if some else (0, 0)))

    def select(self, start, end):
        """From start to end, where the caret is."""
        self.words.select_range(self.words.get_iter_at_offset(end), self.words.get_iter_at_offset(start))


class Dot(Gtk.Widget):
    """A round sample in a button of the toolbar: a colour, or a thickness."""
    __gtype_name__ = "ShotDot"

    def __init__(self, size, colour=None):
        super().__init__(halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        self.size, self.colour = size, colour
        self.set_size_request(16, 16)

    def do_snapshot(self, snap):
        cr = snap.append_cairo(rect(0, 0, 16, 16))
        cr.arc(8, 8, self.size / 2, 0, 2 * math.pi)
        cr.set_source_rgb(*(int(self.colour[i:i + 2], 16) / 255 for i in (1, 3, 5)) if self.colour else rgbf("#c0caf5"))
        cr.fill_preserve()
        cr.set_source_rgba(*rgbf("#c0caf5"), .35)   # black shows on a dark bar too
        cr.set_line_width(1)
        cr.stroke()


def layer(win, name, monitor, level):
    Layer.init_for_window(win)
    Layer.set_namespace(win, name)
    Layer.set_layer(win, level)
    Layer.set_monitor(win, monitor)
    Layer.set_exclusive_zone(win, -1)   # over the bar, not beside it


class Pin:
    """A picture kept in sight, over every workspace: dragged anywhere, on any screen or across two, the wheel makes it
    smaller or larger, a double click (or its pen) goes back to drawing on it, a right click closes it. A layer window belongs to one screen, so it has one on each
    screen it's on, every one showing its part."""

    def __init__(self, app, canvas, surface):
        self.app, self.zoom, self.held, self.away, self.windows = app, 1.0, None, False, {}
        self.drag, self.down, self.clicked = None, False, 0
        info, sel = canvas.info, canvas.sel
        self.canvas = canvas   # its picture and drawings, for edit()
        self.x, self.y, self.w, self.h = info["x"] + sel[0], info["y"] + sel[1], sel[2], sel[3]   # on the whole desktop
        self.texture = self.of(surface)
        app.hold()   # also while a screen is unplugged
        self.listed = Gdk.Display.get_default().get_monitors()
        self.watch = self.listed.connect("items-changed", lambda *_: GLib.idle_add(self.put))
        self.put()

    def of(self, surface):
        return Gdk.MemoryTexture.new(surface.get_width(), surface.get_height(), Gdk.MemoryFormat.B8G8R8X8,
                                     GLib.Bytes.new(bytes(surface.get_data())), surface.get_stride())

    def edit(self):
        """Back to the frozen screen it was cut from, with everything drawn still there to change."""
        if self.app.reopen(self):
            self.away, self.held = True, None
            for win in self.windows.values():
                win.set_visible(False)

    def back(self, canvas=None, surface=None):
        """On the screen again after edit(): as it was, or (canvas) with what's drawn now."""
        self.away = False
        if canvas:
            (x, y, _w, _h), (nx, ny, self.w, self.h) = self.canvas.sel, canvas.sel
            self.x, self.y = self.x + (nx - x) * self.zoom, self.y + (ny - y) * self.zoom   # what it shows stays in place
            self.canvas, self.texture = canvas, self.of(surface)
            for win in self.windows.values():
                win.picture.set_paintable(self.texture)
        self.put()

    def window(self, monitor):
        win = Gtk.Window(application=self.app, title="Pinned screenshot", decorated=False, css_classes=["panel", "shot-pin"])
        win.picture = Gtk.Picture(paintable=self.texture, can_shrink=True, css_classes=["shot-pin-frame"])
        shut = box(False, 0, button("", self.edit, icon="\U000f03eb", tooltip="Draw on it again (double click)"),
                   button("", self.close, icon="\uf00d", tooltip="Close (right click)"))
        shut.set_halign(Gtk.Align.END)
        shut.set_valign(Gtk.Align.START)
        shut.set_visible(False)
        over = Gtk.Overlay(child=win.picture)
        over.add_overlay(shut)
        win.set_child(over)
        layer(win, "screenshot-pin", monitor, Layer.Layer.TOP)
        Layer.set_anchor(win, Layer.Edge.LEFT, True)
        Layer.set_anchor(win, Layer.Edge.TOP, True)
        click = Gtk.GestureClick(button=0)
        click.connect("pressed", lambda g, *_: self.press(win, g) if g.get_current_button() == 1 else self.close())
        click.connect("released", lambda *_: self.release())
        win.picture.add_controller(click)
        wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.VERTICAL)
        wheel.connect("scroll", lambda _c, _dx, dy: self.resize(dy) or True)
        win.add_controller(wheel)
        motion = Gtk.EventControllerMotion()
        motion.connect("enter", lambda *_: shut.set_visible(True))
        motion.connect("leave", lambda *_: shut.set_visible(False))
        win.add_controller(motion)
        return win

    def put(self):
        """Where it is now, on every screen it touches."""
        if not self.texture or self.away:   # closed meanwhile, or being drawn on
            return False
        screens = {m: m.get_geometry() for m in (self.listed.get_item(i) for i in range(self.listed.get_n_items()))}
        for m in [m for m in self.windows if m not in screens]:
            self.windows.pop(m).destroy()
        if not screens:
            return False
        w, h = self.w * self.zoom, self.h * self.zoom

        def shown(r):   # how much of it is on that screen, across and down
            return min(self.x + w, r.x + r.width) - max(self.x, r.x), min(self.y + h, r.y + r.height) - max(self.y, r.y)
        if not any(min(shown(r)) >= min(40, w, h) for r in screens.values()):   # never all of it off the screens
            r = max(screens.values(), key=lambda r: min(shown(r)))
            self.x = max(r.x + 40 - w, min(self.x, r.x + r.width - 40))
            self.y = max(r.y + 40 - h, min(self.y, r.y + r.height - 40))
        for m, r in screens.items():
            win, on = self.windows.get(m), min(shown(r)) > 0 or self.held   # (dragged: a part waits on every screen)
            if on and not win:
                win = self.windows[m] = self.window(m)
            if not win:
                continue
            win.picture.set_size_request(round(w), round(h))
            win.set_default_size(round(w), round(h))
            Layer.set_margin(win, Layer.Edge.LEFT, round(self.x - r.x))
            Layer.set_margin(win, Layer.Edge.TOP, round(self.y - r.y))
            if on:
                win.present()
            else:
                win.set_visible(False)
        return False

    # asked of Hyprland: in its own window the mouse is where it is from a corner that moves with it (as windock.py)
    # Carried by a drag and drop, of a kind no app takes: past the edge of a screen Hyprland tells a layer window that the
    # button was released, and nobody when it really is, but the end of a drag is always told. Begun 15 ms after
    # the press, moved or not: a quick mouse is out of a small pin before GTK sees it move. Not at once: a drag begun after
    # the button is up again (the shortest clicks) would only end at the next click.
    def press(self, win, click):
        mouse = hyprsock.query("cursorpos")
        if mouse and not self.held:
            self.down = True
            GLib.timeout_add(15, lambda: self.down and self.hold(win, click.get_device(), mouse) and False)

    def release(self):
        if self.down and not self.held:
            self.down = False
            self.clicks()

    def clicks(self):
        """Clicked; twice: drawn on again. (Counted here: GTK doesn't hear the end of a click that became a drag.)"""
        now = time.monotonic()
        twice, self.clicked = now - self.clicked < .4, now
        if twice:
            self.clicked = 0
            GLib.idle_add(lambda: self.edit() and False)

    def hold(self, win, device, mouse):
        self.down = False
        kind = Gdk.ContentProvider.new_for_bytes("application/x-screenshot-pin", GLib.Bytes.new(b"pin"))
        self.drag = Gdk.Drag.begin(win.get_surface(), device, kind, Gdk.DragAction.MOVE, 0, 0)
        if not self.drag:
            return
        self.drag.connect("cancel", lambda *_: self.let_go())
        self.drag.connect("dnd-finished", lambda *_: self.let_go())
        self.held, self.start, self.moved = (mouse["x"] - self.x, mouse["y"] - self.y), mouse, False
        GLib.timeout_add(12, self.move)   # only until it's let go of
        self.put()

    def move(self):
        mouse = self.held and hyprsock.query("cursorpos")
        if mouse:
            at = mouse["x"] - self.held[0], mouse["y"] - self.held[1]
            self.moved = self.moved or max(abs(mouse[k] - self.start[k]) for k in "xy") >= MOVED
            if self.moved and at != (self.x, self.y):
                self.x, self.y = at
                self.put()
        return bool(self.held)

    def let_go(self):
        if self.held:
            self.move()
            self.held = self.drag = None
            self.put()
            if self.moved:
                self.clicked = 0
            else:
                self.clicks()

    def resize(self, dy):
        least = min(1, 60 / min(self.w, self.h))
        self.zoom = max(least, min(3, self.zoom * (1 - .08 * dy)))
        self.put()

    def close(self):
        if not self.texture:
            return
        self.texture = self.held = None
        self.listed.disconnect(self.watch)
        for win in self.windows.values():
            win.destroy()
        self.app.release()


class App(Gtk.Application):
    def __init__(self, shots, clients):
        super().__init__(application_id="sami.screenshot", flags=Gio.ApplicationFlags.NON_UNIQUE)
        self.shots, self.clients = shots, clients
        self.screens, self.active, self.bar, self.asked = [], None, None, 0
        self.pinned = None   # the pin being drawn on again
        try:
            with open(STATE) as f:
                kept = json.load(f)
        except (OSError, ValueError):
            kept = {}
        self.tool = kept.get("tool") if kept.get("tool") in {t[0] for t in TOOLS} else "pen"
        self.colour = kept.get("colour") if kept.get("colour") in dict(COLOURS) else COLOURS[0][0]
        width = kept.get("width")
        self.width = max(THIN, min(THICK, width)) if isinstance(width, (int, float)) else 4
        self.fill = kept.get("fill") is True

    def do_activate(self):
        install_css(CSS)
        GLibUnix.signal_add(GLib.PRIORITY_DEFAULT, signal.SIGTERM, self.cancel)   # the shortcut again
        listed = Gdk.Display.get_default().get_monitors()
        monitors = {m.get_connector(): m for m in (listed.get_item(i) for i in range(listed.get_n_items()))}
        self.shots.sort(key=lambda s: not s[0]["focused"])   # the first one opened gets the keys
        for info, grim, f in self.shots:
            if grim.wait() == 0 and info["name"] in monitors:
                f.seek(0)
                ppm, monitor = f.read(), monitors[info["name"]]
                wide = int(ppm.split(b"\n", 2)[1].split()[0])
                self.open_screen(info, monitor, Shot(ppm, wide / monitor.get_geometry().width))
            f.close()
        self.shots = []
        if not self.screens:
            subprocess.Popen(["notify-send", "Screenshot failed", "The screen couldn't be read (grim)."])
            self.quit()

    def open_screen(self, info, monitor, shot):
        canvas = Canvas(self, shot, self.windows_on(info, monitor.get_geometry()))
        canvas.info = info
        over = canvas.overlay = Gtk.Overlay(child=canvas)
        canvas.hint = Gtk.Label(use_markup=True, css_classes=["shot-hint"], can_target=False,
                                halign=Gtk.Align.CENTER, valign=Gtk.Align.START, margin_top=48)
        canvas.hint.set_markup(hint_markup([("Drag", "an area"), ("Click", "a window"), ("F", "whole screen"),
                                            ("T", "in 3 seconds"), ("Esc", "cancel")]))
        over.add_overlay(canvas.hint)
        win = canvas.win = Gtk.ApplicationWindow(application=self, title="Screenshot", child=over, decorated=False)
        win.add_css_class("panel")
        win.add_css_class("shot")
        layer(win, "screenshot-draw", monitor, Layer.Layer.OVERLAY)
        for edge in (Layer.Edge.LEFT, Layer.Edge.RIGHT, Layer.Edge.TOP, Layer.Edge.BOTTOM):
            Layer.set_anchor(win, edge, True)
        # keys go to one of the windows whichever screen is used: key() passes them to the one with the selection
        first = not self.screens
        Layer.set_keyboard_mode(win, Layer.KeyboardMode.EXCLUSIVE if first else Layer.KeyboardMode.NONE)
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.key)
        win.add_controller(keys)
        win.tips = Tips(win, over)
        if first:   # where the keys come in
            self.editor = Editor(lambda text: self.active and self.active.typed(text))
            over.add_overlay(self.editor)
        self.screens.append(canvas)
        if first:   # Hyprland tells a new layer the mouse is on the other screen, until it moves (screenshot.sh)
            win.connect("map", lambda *_: GLib.timeout_add(60, self.nudge))
        win.present()

    def reopen(self, pin):
        """A pin's frozen screen again, on the screen it was taken of (or one as large); False when there's none."""
        global held
        old, listed = pin.canvas, Gdk.Display.get_default().get_monitors()
        size = round(old.shot.wide / old.shot.scale), round(old.shot.high / old.shot.scale)
        fits = [m for m in (listed.get_item(i) for i in range(listed.get_n_items()))
                if (m.get_geometry().width, m.get_geometry().height) == size]
        fits.sort(key=lambda m: m.get_connector() != old.info["name"])
        if self.screens or not fits:
            return False
        held = only_one()
        if not held:
            return False
        self.pinned = pin
        self.open_screen(old.info, fits[0], old.shot)
        canvas = self.screens[0]
        canvas.shapes, canvas.past, canvas.future = old.shapes, [*old.past], [*old.future]
        canvas.pick(old.sel)
        GLib.idle_add(lambda: self.show_bar(True) and False)   # (its place depends on the window's size)
        return True

    def cancel(self):
        """Closed without keeping anything; a pin being drawn on again is as it was."""
        if self.pinned and self.screens:
            pin = self.close_screens()
            pin.back()
        elif not self.pinned:
            self.quit()
        return True

    def close_screens(self):
        """The frozen screen gone, the next screenshot free to open; what was being drawn on again, if anything."""
        for s in self.screens:
            s.win.destroy()
        pin, self.pinned, self.screens, self.active, self.bar = self.pinned, None, [], None, None
        if held:
            held.close()
        return pin

    def nudge(self):
        if at := hyprsock.query("cursorpos"):
            hyprsock.request(f"dispatch hl.dsp.cursor.move({{ x = {int(at['x'])}, y = {int(at['y'])} }})")
        return False

    def windows_on(self, info, size):
        """The windows in sight on that screen, the front one first: x, y, width, height on it."""
        special = (info.get("specialWorkspace") or {}).get("name")
        up = {info["activeWorkspace"]["name"], special} - {"", None}
        found = [c for c in self.clients if c["mapped"] and not c["hidden"] and c["workspace"]["name"] in up and c["monitor"] == info["id"]]
        found.sort(key=lambda c: (c["workspace"]["name"] != special, not c["floating"], not c["fullscreen"], c["focusHistoryID"]))
        out = []
        for c in found:
            (x, y), (w, h) = c["at"], c["size"]
            left, top = max(0, x - info["x"]), max(0, y - info["y"])
            right, bottom = min(size.width, x - info["x"] + w), min(size.height, y - info["y"] + h)
            if right > left and bottom > top:
                out.append((left, top, right - left, bottom - top))
        return out

    # ---- which screen ----
    def busy_elsewhere(self, canvas):
        """Something is drawn on another screen: a click here must not lose it."""
        return bool(self.active and self.active is not canvas and (self.active.shapes or self.active.typing))

    def take(self, canvas):
        """The selection is on this screen now."""
        for c in self.screens:
            c.hint.set_visible(False)
        if self.active is canvas:
            return
        if self.active:
            self.active.sel = None
            self.active.queue_draw()
            self.active.overlay.remove_overlay(self.bar)
        self.active = canvas
        self.bar = self.make_bar()
        canvas.overlay.add_overlay(self.bar)
        self.bar.set_visible(False)
        self.mark()

    # ---- the toolbar ----
    def make_bar(self):
        def small(glyph, what, tip):
            b = button("", what, "flat", icon=glyph, tooltip=tip)
            b.set_focusable(False)   # the keys are the picture's
            return b

        def sample(size, colour, what, tip):
            b = Gtk.Button(child=Dot(size, colour), css_classes=["flat"], focusable=False, tooltip_text=tip)
            b.connect("clicked", lambda *_: what())
            return b

        split = lambda: Gtk.Box(css_classes=["split"])
        self.tool_buttons = {t: small(g, lambda t=t: self.set_tool(t), f"{name} ({key})") for t, g, name, key in TOOLS}
        self.colour_buttons = {c: sample(14, c, lambda c=c: self.set_colour(c), name) for c, name in COLOURS}
        self.size_buttons = {n: sample(4 + n * 1.2, None, lambda n=n: self.set_width(n), f"{name} (the wheel: any thickness)") for n, name in SIZES}
        self.fill_button = small(FILLED, self.set_fill, "Boxes and circles filled in (F)")
        done = button("Save", self.save, "primary", "done", tooltip="Save it and copy it (Enter)")
        done.set_focusable(False)
        return box(True, 4,
                   box(False, 2, *self.tool_buttons.values(), split(),
                       small("\uf0e2", lambda: self.active.step(True), "Undo (Ctrl+Z)"),
                       small("\uf01e", lambda: self.active.step(False), "Redo (Ctrl+Shift+Z)")),
                   box(False, 2, *self.colour_buttons.values(), split(), *self.size_buttons.values(), self.fill_button, split(),
                       small("\uf08d", self.pin, "Pin it on the screen (Ctrl+P)"),
                       small("\U000f011c", self.phone, "Save it and send it to the phone"),
                       small("\uf0c5", self.copy, "Only copy it (Ctrl+C)"), done),
                   classes=("shot-bar",))

    def mark(self):
        """The toolbar's buttons as things are."""
        if not self.bar:
            return
        for buttons, now in ((self.tool_buttons, self.tool), (self.colour_buttons, self.colour), (self.size_buttons, self.width)):
            for value, b in buttons.items():
                (b.add_css_class if value == now else b.remove_css_class)("on")
        (self.fill_button.add_css_class if self.fill else self.fill_button.remove_css_class)("on")

    def show_bar(self, on):
        """Beside the selection, where there's room: under it, over it, else inside at the bottom."""
        if not self.bar:
            return
        self.bar.set_visible(on)
        if not on:
            return
        self.bar.set_halign(Gtk.Align.START)
        self.bar.set_valign(Gtk.Align.START)
        c = self.active
        x, y, w, h = c.sel
        self.bar.set_margin_start(0)   # (its margins count in what it measures)
        self.bar.set_margin_top(0)
        bw, bh = (self.bar.measure(o, -1)[1] for o in (Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL))
        top = y + h + GAP
        if top + bh > c.get_height() - GAP:
            top = y - GAP - bh if y - GAP - bh >= GAP else c.get_height() - bh - 2 * GAP
        self.bar.set_margin_start(round(max(GAP, min(x + w - bw, c.get_width() - bw - GAP))))
        self.bar.set_margin_top(round(top))

    def set_tool(self, tool):
        self.active.end_text()
        self.active.chosen = None
        self.tool = tool
        self.active.queue_draw()
        self.mark()

    def set_colour(self, colour):
        self.colour = colour
        self.active.restyle(colour=colour)
        self.mark()

    def set_width(self, width):
        self.width = width
        self.active.restyle(width=width)
        self.mark()

    def thicker(self, by):
        if self.active and self.active.sel:
            self.set_width(max(THIN, min(THICK, self.width + (1 if by > 0 else -1))))

    def set_fill(self):
        self.fill = not self.fill
        if self.active.chosen and self.active.chosen.kind in ("box", "circle"):
            self.active.restyle(fill=self.fill)
        self.mark()

    # ---- the keys ----
    def key(self, _c, value, _code, state):
        name = Gdk.keyval_name(Gdk.keyval_to_lower(value)) or ""
        ctrl, shift = bool(state & Gdk.ModifierType.CONTROL_MASK), bool(state & Gdk.ModifierType.SHIFT_MASK)
        c, enter = self.active, name in ("Return", "KP_Enter")
        if not c or not c.sel:
            if name == "Escape":
                self.cancel()
            elif name == "t":
                self.later()
            elif name == "f" or enter:
                at = hyprsock.query("cursorpos") or {"x": 0, "y": 0}
                c = next((s for s in self.screens if s.info["x"] <= at["x"] < s.info["x"] + s.get_width()
                          and s.info["y"] <= at["y"] < s.info["y"] + s.get_height()), self.screens[0])
                c.pick((0, 0, c.get_width(), c.get_height()))
            return True
        if c.typing:
            if name == "Escape" or enter and not shift:
                c.end_text()
                return True
            ours = ctrl and (name in ("s", "p") or name == "c" and not self.editor.words.get_has_selection())
            if not ours:   # the rest is the editor's
                return name in ("Tab", "ISO_Left_Tab")
        if name == "Escape":
            if c.shapes and time.monotonic() - self.asked > 3:   # drawings aren't lost to one key
                self.asked = time.monotonic()
                c.hint.set_markup(hint_markup([("Esc", "again: close without saving")]))
                c.hint.set_visible(True)
                GLib.timeout_add(3000, lambda: c.hint.set_visible(False) and False)
            else:
                self.cancel()
        elif ctrl:
            what = {"z": lambda: c.step(not shift), "y": lambda: c.step(False), "c": self.copy, "s": self.save, "p": self.pin}.get(name)
            if what:
                what()
        elif enter:
            self.save()
        elif name in ("Delete", "BackSpace"):
            c.remove()
        elif name == "f":
            self.set_fill()
        else:
            tool = next((t for t, _g, _n, k in TOOLS if k.lower() == name), None)
            if tool:
                self.set_tool(tool)
        return True

    # ---- what becomes of it ----
    def finish(self, then):
        """The frozen screen goes at once; then(the picture) after, as writing a large one takes a moment."""
        c = self.active
        c.end_text()
        for s in self.screens:
            s.win.set_visible(False)
        self.remember()

        def work():
            try:
                stays = then(c.shot.render(c.sel, c.shapes))
            except Exception as e:   # said, not lost with the window already gone
                subprocess.Popen(["notify-send", "Screenshot failed", str(e)])
                self.cancel()
                return False
            if not stays:
                self.quit()
            return False
        GLib.timeout_add(30, work)

    def remember(self):
        os.makedirs(os.path.dirname(STATE), exist_ok=True)
        with open(STATE, "w") as f:
            json.dump({"tool": self.tool, "colour": self.colour, "width": self.width, "fill": self.fill}, f)

    def write(self, picture):
        pictures = subprocess.run(["xdg-user-dir", "PICTURES"], capture_output=True, text=True).stdout.strip()
        folder = os.path.join(pictures or os.path.expanduser("~/Pictures"), "Screenshots")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, time.strftime("screenshot-%Y-%m-%d_%H-%M-%S.png"))
        picture.write_to_png(path)
        return path

    def save(self):
        """Saved, copied and announced as every screenshot is (screenshot.sh)."""
        self.finish(lambda picture: subprocess.Popen([SCRIPT, "saved", self.write(picture)], start_new_session=True) and False)

    def copy(self):
        def then(picture):
            png = io.BytesIO()
            picture.write_to_png(png)
            subprocess.run(["wl-copy", "-t", "image/png"], input=png.getvalue(), check=True)
        self.finish(then)

    def phone(self):
        self.finish(lambda picture: subprocess.Popen([LSEND, "send", self.write(picture)], start_new_session=True) and False)

    def pin(self):
        def then(picture):
            c = self.active
            pin = self.close_screens()
            if pin:
                pin.back(c, picture)
            else:
                Pin(self, c, picture)
            return True
        self.finish(then)

    def later(self):
        for s in self.screens:
            s.win.set_visible(False)
        Gdk.Display.get_default().flush()
        # started again in this process's place (the lock goes with it, and is taken again)
        GLib.timeout_add(50, lambda: os.execv(sys.executable, [sys.executable, os.path.realpath(__file__), "--wait", "3"]))


if __name__ == "__main__":
    App(shots, clients).run([])
