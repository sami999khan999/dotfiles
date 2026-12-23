#!/usr/bin/env panel
# tokensgui.py — Tokens (Super + Ctrl + Y): where the agents' tokens go, per project, day, hour, model,
# harness, account and PC, from every harness's own logs (tokenlib.py; nothing here calls a model).
# Running it again closes it.
#
#   top       the range's totals: work (input + cache writes + output), output, cache reads (counted
#             apart: they're most of every raw count), the API-price cost (a subscription pays none of
#             it), sessions
#   Daily     a bar per day (per hour for Today), stacked by project, harness, model, account or PC
#   When      hour × weekday: when the tokens are spent; beside it the split by the other kinds
#   Projects  every project in the range; Enter (or a click) opens it: its own days, models and sessions
#
#   1–5  range (today, 7 / 30 / 90 days, all)   g  stack by   F5  read the logs again, sync
#   Backspace  back from a project   Esc  close
# Opens with the range, stacking and PC last picked (~/.local/state/tokens/panel.json), on what the db has,
# then reads what's new in the logs and syncs with the other PCs (in a
# thread), and draws again.
import json, math, os, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.expanduser("~/.local/lib/tokens"))
import gi
gi.require_version("PangoCairo", "1.0")
from gi.repository import PangoCairo
from gtkkit import (Gdk, GLib, Graphene, Gtk, Pango, View, box, button, clear, dropdown, label, recolor, rgbf,
                    rule_heading, run, scrolled, wrap_box)
import themelib   # on the path through gtkkit
import tokenlib as tl

RANGES = [(1, "Today"), (7, "7 days"), (30, "30 days"), (90, "90 days"), (0, "All time")]
GROUPS = [("project", "Stack by project"), ("harness", "Stack by harness"), ("model", "Stack by model"),
          ("account", "Stack by account")]
SERIES = ("#6b8fe0", "#9ece6a", "#e0af68", "#bb9af7", "#7dcfff", "#ff9e64", "#73daca")
OTHER = "#565f89"
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
ROUND = themelib.style() != themelib.TERMINAL   # Modern: its own font, rounded marks, small gaps
FONT = "Geist 8.5" if ROUND else "JetBrainsMono Nerd Font 8"
INFO_FONT = "Geist 10" if ROUND else "JetBrainsMono Nerd Font 10"   # the hovered bar's breakdown: a size up from the axes
# what was picked (range, stack by, PC), so the panel opens the way it was left
CHOICES = os.path.expanduser("~/.local/state/tokens/panel.json")

CSS = """
.stat { padding: 10px 14px; border: 1px solid alpha(#3b4261, .7); background: alpha(#292e42, .35); }
.stat-name { color: #565f89; font-size: 9pt; }
.stat-sub { color: #565f89; font-size: 9pt; }
.legend { font-size: 9pt; color: #a9b1d6; }
/* the table's headings: the same font as its rows (so the fixed-width columns line up), dim,
   indented as a list row is */
.col-head { padding: 2px 12px; }
.col-head label { color: #565f89; }
.share trough { background: #292e42; border: none; padding: 0; min-height: 3px; }
.share block { min-height: 3px; border: none; }
.share block.empty { background: transparent; }
.share block.filled { background: #6b8fe0; }
.split-row { padding: 2px 0; }
.empty-note { color: #565f89; padding: 40px 0; }
"""


def mark(cr, x, y, w, h, r=0, foot=True):
    """A rectangle's path; in a rounded style its corners by r (foot False: the lower ones stay square)."""
    r = min(r, w / 2, h / 2) if ROUND else 0
    if not r:
        return cr.rectangle(x, y, w, h)
    low = r if foot else 0
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    cr.arc(x + w - low, y + h - low, low, 0, math.pi / 2)
    cr.arc(x + low, y + h - low, low, math.pi / 2, math.pi)
    cr.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    cr.close_path()


def text(cr, s, x, y, colour, align=0.0):
    """Small text at (x, y) (its top), aligned 0 left / .5 centre / 1 right."""
    layout = PangoCairo.create_layout(cr)
    layout.set_font_description(Pango.FontDescription(FONT))
    layout.set_text(s, -1)
    w, _h = layout.get_pixel_size()
    cr.set_source_rgb(*rgbf(colour))
    cr.move_to(x - w * align, y)
    PangoCairo.show_layout(cr, layout)


def nice_step(top, lines=3):
    """A round gridline step so `lines` of them cover top: 1, 2 or 5 × a power of ten."""
    raw = max(top / lines, 1)
    mag = 10 ** math.floor(math.log10(raw))
    return next(m * mag for m in (1, 2, 5, 10) if m * mag >= raw)


def scale(slots):
    """The chart's gridline step and its top value, from the tallest bar."""
    peak = max((sum(d.values()) for _l, _t, d in slots), default=0) or 1
    step = nice_step(peak)
    return step, step * max(math.ceil(peak / step), 1)


class BarChart(Gtk.DrawingArea):
    """Stacked bars: slots = [(label, tip, {series: value})], series in stacking order with colours. Each bar
    gets at least MIN_SLOT px: a range with more bars than fit grows wider than the window and scrolls
    (chart() puts it in a horizontal scroller beside a fixed Axis)."""

    BOTTOM, TOP, MIN_SLOT = 18, 6, 22

    def __init__(self, height=210):
        super().__init__(hexpand=True, content_height=height)
        self.slots, self.order, self.colours, self.hover = [], [], {}, -1
        self.set_draw_func(self.draw)
        self.view = None   # the scroller's hadjustment (chart()): the info box stays in what's visible
        motion = Gtk.EventControllerMotion()
        motion.connect("motion", lambda _c, x, _y: self.hovered(self.slot_at(x)))
        motion.connect("leave", lambda _c: self.hovered(-1))
        self.add_controller(motion)

    def set_data(self, slots, order, colours):
        self.slots, self.order, self.colours = slots, order, colours
        self.set_size_request(len(slots) * self.MIN_SLOT, -1)
        self.queue_draw()

    def slot_at(self, x):
        n = len(self.slots)
        if not n or x < 0:
            return -1
        return min(int(x / (self.get_width() / n)), n - 1)

    def hovered(self, i):
        if i != self.hover:
            self.hover = i
            self.queue_draw()

    def draw(self, _a, cr, w, h):
        n = len(self.slots)
        if not n:
            return
        step, top = scale(self.slots)
        plot_h = h - self.BOTTOM - self.TOP
        line = rgbf("#3b4261")
        for i in range(int(top / step) + 1):   # gridlines (their values are the Axis's)
            y = round(h - self.BOTTOM - i * step / top * plot_h) + 0.5
            cr.set_source_rgba(*line, 0.9 if i == 0 else 0.35)
            cr.rectangle(0, y, w, 1)
            cr.fill()
        slot = w / n
        bw = max(slot * 0.72, 1)
        if 0 <= self.hover < n:
            cr.set_source_rgba(*rgbf("#292e42"), 0.6)
            cr.rectangle(self.hover * slot, self.TOP, slot, plot_h)
            cr.fill()
        for i, (_l, _t, d) in enumerate(self.slots):
            x = i * slot + (slot - bw) / 2
            y = h - self.BOTTOM
            for s in self.order:
                v = d.get(s, 0)
                if not v:
                    continue
                bh = v / top * plot_h
                cr.set_source_rgb(*rgbf(self.colours[s]))
                last = s == next(k for k in reversed(self.order) if d.get(k))
                mark(cr, x, y - bh, bw, max(bh - (0 if last or not ROUND or bh < 3 else 1), 0), 4 if last else 0, foot=False)
                cr.fill()
                y -= bh
        every = max(math.ceil(48 / slot), 1)   # a label needs ~48 px
        for i in range(n - 1, -1, -every):     # from the newest back, so today always has one
            text(cr, self.slots[i][0], (i + 0.5) * slot, h - self.BOTTOM + 3, "#565f89", 0.5)
        if 0 <= self.hover < n and sum(self.slots[self.hover][2].values()):
            self.draw_info(cr, w, slot)

    def draw_info(self, cr, w, slot):
        """The hovered bar's breakdown, drawn in the chart beside the bar (on the side with room, inside
        what the scroller shows). Drawn, not a tooltip or popover: those kept the first bar's size as the
        pointer moved on (a longer day overflowed, a shorter one stretched) and could be cut by the window."""
        _l, title, d = self.slots[self.hover]
        esc = GLib.markup_escape_text
        rows = [f"<b>{esc(title)}</b>  {tl.human(sum(d.values()))}"]
        rows += [f"<span foreground='{self.colours[k]}'>■</span> {esc(k)}  {tl.human(d[k])}"
                 for k in sorted(d, key=lambda k: -d[k]) if d[k]]
        layouts = []
        for r in rows:
            layout = PangoCairo.create_layout(cr)
            layout.set_font_description(Pango.FontDescription(INFO_FONT))
            layout.set_markup(recolor(r), -1)
            layouts.append(layout)
        pad = 12
        line_h = max(l.get_pixel_size()[1] for l in layouts) + 4
        bw = max(l.get_pixel_size()[0] for l in layouts) + 2 * pad
        bh = line_h * len(layouts) + 2 * pad - 4
        # what's on screen, in the bars' coordinates: the scroller's view, and inside the window (the
        # chart can reach past the window's edge, which cut the box off)
        left, right = 0, w
        if self.view and self.view.get_page_size():
            left, right = self.view.get_value(), self.view.get_value() + self.view.get_page_size()
        root = self.get_root()
        ok, at = self.compute_point(root, Graphene.Point()) if root else (False, None)
        if ok:
            left, right = max(left, -at.x + 4), min(right, root.get_width() - at.x - 24)
        x = (self.hover + 1) * slot + 8                      # right of the bar, else left of it
        if x + bw > right:
            x = self.hover * slot - 8 - bw
        x = max(min(x, right - bw), left)
        y = self.TOP
        cr.set_source_rgba(*rgbf("#16161e"), 0.96)
        mark(cr, x, y, bw, bh, 8)
        cr.fill()
        cr.set_source_rgba(*rgbf("#3b4261"), 0.9)
        cr.set_line_width(1)
        mark(cr, x + 0.5, y + 0.5, bw - 1, bh - 1, 8)
        cr.stroke()
        cr.set_source_rgb(*rgbf("#c0caf5"))
        for i, layout in enumerate(layouts):
            cr.move_to(x + pad, y + pad - 2 + i * line_h)
            PangoCairo.show_layout(cr, layout)


class Axis(Gtk.DrawingArea):
    """The chart's values, fixed at its left while the bars scroll."""

    WIDTH = 48

    def __init__(self, slots, height=210):
        super().__init__(content_width=self.WIDTH, content_height=height)
        self.slots = slots
        self.set_draw_func(self.draw)

    def draw(self, _a, cr, w, h):
        if not self.slots:
            return
        step, top = scale(self.slots)
        plot_h = h - BarChart.BOTTOM - BarChart.TOP
        for i in range(int(top / step) + 1):
            y = round(h - BarChart.BOTTOM - i * step / top * plot_h) + 0.5
            text(cr, tl.human(i * step), w - 8, y - 7, "#565f89", 1.0)


def chart(slots, order, colours, page):
    """The bars in a horizontal scroller (opened on the newest) beside their fixed Axis. The mouse wheel
    scrolls the page (page: its ScrolledWindow), a sideways scroll or a drag pans the bars."""
    bars = BarChart()
    bars.set_data(slots, order, colours)
    pan = Gtk.ScrolledWindow(hexpand=True, vscrollbar_policy=Gtk.PolicyType.NEVER,
                             hscrollbar_policy=Gtk.PolicyType.AUTOMATIC)
    pan.set_child(bars)
    h = pan.get_hadjustment()
    bars.view = h
    h.connect("value-changed", lambda _a: bars.queue_draw())   # the info box follows what's shown
    at_end = {"done": False}

    def newest(adj):   # once laid out: show the newest bars
        if not at_end["done"] and adj.get_upper() > adj.get_page_size() > 0:
            at_end["done"] = True
            adj.set_value(adj.get_upper() - adj.get_page_size())
    h.connect("changed", newest)

    wheel = Gtk.EventControllerScroll(flags=Gtk.EventControllerScrollFlags.BOTH_AXES)
    wheel.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)

    def scrolled_(_c, dx, dy):
        if dx:
            h.set_value(h.get_value() + dx * 40)
        if dy:
            v = page.get_vadjustment()
            v.set_value(v.get_value() + dy * 50)
        return True
    wheel.connect("scroll", scrolled_)
    pan.add_controller(wheel)

    drag = Gtk.GestureDrag()
    start = {"x": 0.0}
    drag.connect("drag-begin", lambda _g, _x, _y: start.update(x=h.get_value()))
    drag.connect("drag-update", lambda _g, dx, _dy: h.set_value(start["x"] - dx))
    bars.add_controller(drag)
    return box(False, 0, Axis(slots), pan)


class Heatmap(Gtk.DrawingArea):
    """Hour × weekday: grid[weekday][hour] = work; the darker, the more."""

    LEFT, TOPM = 34, 16

    def __init__(self):
        super().__init__(hexpand=True, content_height=7 * 18 + self.TOPM)
        self.grid = [[0] * 24 for _ in range(7)]
        self.set_draw_func(self.draw)
        self.set_has_tooltip(True)
        self.connect("query-tooltip", self.tip)

    def set_data(self, grid):
        self.grid = grid
        self.queue_draw()

    def cell(self, w):
        return (w - self.LEFT) / 24, (self.get_height() - self.TOPM) / 7

    def draw(self, _a, cr, w, h):
        cw, ch = self.cell(w)
        top = max(max(row) for row in self.grid) or 1
        accent, track = rgbf("#6b8fe0"), rgbf("#292e42")
        for hr in (0, 6, 12, 18):
            text(cr, f"{hr:02d}", self.LEFT + hr * cw, 0, "#565f89")
        for d in range(7):
            text(cr, WEEKDAYS[d], 0, self.TOPM + d * ch + (ch - 13) / 2, "#565f89")
            for hr in range(24):
                v = self.grid[d][hr]
                x, y = self.LEFT + hr * cw + 1, self.TOPM + d * ch + 1
                if v:
                    cr.set_source_rgba(*accent, 0.15 + 0.85 * (v / top) ** 0.6)
                else:
                    cr.set_source_rgba(*track, 0.5)
                mark(cr, x, y, cw - 2, ch - 2, 3)
                cr.fill()

    def tip(self, _w, x, y, _kb, tooltip):
        cw, ch = self.cell(self.get_width())
        if x < self.LEFT or y < self.TOPM:
            return False
        hr, d = min(int((x - self.LEFT) / cw), 23), min(int((y - self.TOPM) / ch), 6)
        area = Gdk.Rectangle()   # the cell's own tooltip, as BarChart.tip's bars
        area.x, area.y = int(self.LEFT + hr * cw), int(self.TOPM + d * ch)
        area.width, area.height = max(int(cw), 1), max(int(ch), 1)
        tooltip.set_tip_area(area)
        tooltip.set_text(f"{WEEKDAYS[d]} {hr:02d}:00–{hr + 1:02d}:00  {tl.human(self.grid[d][hr])}")
        return True


def key_of(kind):
    """What a row is filed under for each way of splitting."""
    return {"project": lambda r: r["project"],
            "harness": lambda r: tl.HARNESSES.get(r["harness"], r["harness"]),
            "model": lambda r: r["model"],
            "account": lambda r: (f"{tl.HARNESSES.get(r['harness'], r['harness'])} · "
                                  f"{tl.account_label(r['harness'], r['account']) or 'unknown'}"),
            "pc": lambda r: r["pc"]}[kind]


def series(rs, kind):
    """The biggest few of a split, each with its colour; the rest become "other"."""
    totals = {k: sum(tl.work(r) for r in v) for k, v in tl.group(rs, key_of(kind)).items()}
    names = sorted((k for k in totals if totals[k]), key=lambda k: -totals[k])
    keep = names if len(names) <= len(SERIES) else names[:len(SERIES) - 1]
    colours = {k: SERIES[i] for i, k in enumerate(keep)}
    if len(keep) < len(names):
        colours["other"] = OTHER
    return list(colours), colours, (lambda r, f=key_of(kind): f(r) if f(r) in colours else "other")


def ago(t):
    d = time.time() - t
    if d < 3600:
        return "now"
    if d < 86400:
        return f"{int(d // 3600)}h ago"
    return time.strftime("%b %d", time.localtime(t))


class Tokens(View):
    icon = "\U000f0128"   # nf-md-chart_bar
    title = "Tokens"
    subtitle = "every agent's usage, per project"
    interval = 0
    css = CSS
    hints = [("1–5", "range"), ("g", "stack by"), ("Enter", "open project"), ("F5", "update"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.days, self.kind, self.pc = 7, "project", ""
        try:
            saved = json.load(open(CHOICES))
            if saved.get("days") in dict(RANGES):
                self.days = saved["days"]
            if saved.get("kind") in dict(GROUPS):
                self.kind = saved["kind"]
            self.pc = str(saved.get("pc", ""))
        except (OSError, ValueError, AttributeError):
            pass
        self.detail = None     # a project's name while it's shown
        self.unfolded = set()  # the splits (harness, model…) showing all their rows
        self.busy = False

    # ---- the window ----
    def header_extra(self):
        self.range_dd = dropdown(RANGES, self.days, lambda v: self.set_range(v))
        self.kind_dd = dropdown(GROUPS, self.kind, lambda v: self.set_kind(v))
        out = [self.range_dd, self.kind_dd]
        pcs = self.pcs()
        if self.pc not in pcs:   # a PC no longer in the db: all of them
            self.pc = ""
        if len(pcs) > 1:
            self.pc_dd = dropdown([("", "All PCs")] + [(p, p) for p in pcs], self.pc, lambda v: self.set_pc(v))
            out.append(self.pc_dd)
        for w in out:
            w.set_valign(Gtk.Align.CENTER)
            w.set_focusable(False)
        return out

    @staticmethod
    def pcs():
        try:
            db = tl.connect()
            pcs = [p for (p,) in db.execute("SELECT DISTINCT pc FROM usage ORDER BY pc")]
            db.close()
            return pcs
        except Exception:
            return []

    def build(self):
        self.content = box(True, 0)
        for side in ("start", "end"):
            getattr(self.content, f"set_margin_{side}")(20)
        self.content.set_margin_top(14)
        self.content.set_margin_bottom(16)
        self.scroller = scrolled(self.content)
        self.scroller.set_hexpand(True)
        self.paint()
        GLib.idle_add(self.reload)
        return self.scroller

    def reload(self, sync=True):
        """Read what's new in the logs, draw; then sync with the other PCs, draw again."""
        if self.busy:
            return False
        self.busy = True
        first = not os.path.exists(tl.DB)
        self.set_subtitle("reading the agents' logs for the first time…" if first else "reading what's new…")

        def work():
            problem = ""
            try:
                tl.update(wait=True, sync_after=False)
            except Exception as e:   # a log in a shape the reader didn't expect: say it, show what's there
                problem = f"couldn't read the logs: {e}"
            GLib.idle_add(self.updated, problem, "syncing with the other PCs…" if sync else "")
            if sync:
                try:
                    problem = tl.sync(collect=False)
                except Exception as e:
                    problem = str(e)
                GLib.idle_add(self.updated, problem, "")
            self.busy = False
        threading.Thread(target=work, daemon=True).start()
        return False

    def updated(self, problem, status):
        self.set_subtitle(status or self.subtitle)
        if problem:
            self.say(problem, "bad", 8)
        self.paint()
        return False

    # ---- controls ----
    def remember(self):
        try:
            os.makedirs(os.path.dirname(CHOICES), exist_ok=True)
            with open(CHOICES, "w") as f:
                json.dump({"days": self.days, "kind": self.kind, "pc": self.pc}, f)
        except OSError:
            pass

    def set_range(self, days):
        self.days = days
        self.remember()
        self.paint()

    def set_kind(self, kind):
        self.kind = kind
        self.remember()
        self.paint()

    def set_pc(self, pc):
        self.pc = pc
        self.remember()
        self.paint()

    def open(self, project):
        self.detail = project
        self.hints = [("Backspace", "all projects"), ("1–5", "range"), ("g", "stack by"), ("Esc", "close")]
        self.host.show_hints()
        self.paint()
        self.scroller.get_vadjustment().set_value(0)

    def back(self):
        self.detail = None
        self.hints = type(self).hints
        self.host.show_hints()
        self.paint()

    def key(self, keyval, state):
        if self.typing():
            return False
        ranges = {getattr(Gdk, f"KEY_{i + 1}"): v for i, (v, _t) in enumerate(RANGES)}
        if keyval in ranges:
            self.range_dd.set_selected([v for v, _t in RANGES].index(ranges[keyval]))   # → set_range
            return True
        if keyval == Gdk.KEY_g:
            kinds = [k for k, _t in GROUPS]
            self.kind_dd.set_selected((kinds.index(self.kind) + 1) % len(kinds))
            return True
        if keyval == Gdk.KEY_F5:
            self.reload()
            return True
        if keyval == Gdk.KEY_BackSpace and self.detail:
            self.back()
            return True
        return False

    # ---- what's shown ----
    def since(self):
        return tl.day_start(self.days - 1) if self.days else None

    def load(self):
        where, args = ("pc = ?", (self.pc,)) if self.pc else ("", ())
        if self.detail:
            where = " AND ".join(filter(None, [where, "project = ?"]))
            args = tuple(args) + (self.detail,)
        try:
            return tl.rows(since=self.since(), where=where, args=args)
        except Exception:
            return []

    def paint(self):
        clear(self.content)
        rs = self.load()
        if self.detail:
            back = button("← All projects", lambda: self.back(), "flat")
            back.set_halign(Gtk.Align.START)
            self.content.append(back)
            head = label(self.detail, "heading")
            head.set_margin_top(6)
            head.set_margin_bottom(12)   # off the stat boxes under it
            self.content.append(head)
        if not rs:
            what = "this project" if self.detail else "the agents"
            self.content.append(label(f"No tokens from {what} in this range yet. Usage is read from Claude Code, "
                                      "Codex, opencode and Antigravity's own logs as they're written.",
                                      "empty-note", wrap=True, xalign=0.5))
            return
        self.paint_stats(rs)
        kind = "model" if self.detail and self.kind == "project" else self.kind
        self.paint_daily(rs, kind)
        self.paint_when(rs, kind)
        if self.detail:
            self.paint_sessions(rs)
        else:
            self.paint_projects(rs)

    def paint_stats(self, rs):
        t = tl.total(rs)
        cost = tl.money(t["cost"])
        if t["cost"] is not None and t["unpriced"]:
            cost += "+"
        w1h, of = t["cache_write_1h"], t["cost_of"]
        priced = t["cost"] is not None

        def spent(kind):
            return tl.money(of[kind]) if priced else "no price"
        # (name, figure, under it, tooltip), in plain words: what was read, what was written, what the
        # cache saved and gave back; each with what it cost, the details in the tooltip
        thought = f"\n{tl.human(t['reasoning'])} of it thinking." if t["reasoning"] else ""
        long_cache = f"\n{tl.human(w1h)} of it kept for an hour (dearer than 5 minutes)." if w1h else ""
        unpriced = f"\n{tl.human(t['unpriced'])} tokens have no price (Codex, Antigravity)." if t["unpriced"] else ""
        stats = [("Read", tl.human(t["input"]), spent("input"),
                  "New text the model read: your messages, tool results." + self.rates(rs, "input")),
                 ("Written", tl.human(t["output"]), spent("output"),
                  "What the model wrote: replies, code, tool calls, thinking." + thought + self.rates(rs, "output")),
                 ("Saved to cache", tl.human(t["cache_write"]), spent("cache_write"),
                  "Text stored so later turns can reuse it (the conversation so far, files)." + long_cache
                  + self.rates(rs, "cache_write_5m", "cache_write_1h")),
                 ("Read from cache", tl.human(t["cache_read"]), spent("cache_read"),
                  "The stored text read back on each turn: the cheapest kind." + self.rates(rs, "cache_read")),
                 ("Cost", cost, "at API prices",
                  "What this would cost at API prices: a subscription pays none of it." + unpriced + "\n"
                  f"Prices checked {tl.prices().get('checked', '?')} ({tl.prices().get('source', '')}).")]
        row = box(False, 10)
        for name, value, sub, tip in stats:
            # the caption gives way (… and the tooltip) rather than widen the window past its size rule
            cell = box(True, 2, label(name.capitalize() if ROUND else name.upper(), "stat-name"), label(value, "readout"),
                       label(sub, "stat-sub", ellipsize=True), classes=("stat",))
            cell.set_hexpand(True)
            cell.set_tooltip_text(tip)
            row.append(cell)
        self.content.append(row)

    @staticmethod
    def rates(rs, *fields):
        """The tooltip's price lines: each model in the range and its rate per million tokens."""
        lines = []
        for model in sorted({r["model"] for r in rs if r["harness"] != "opencode"}):
            p = tl.price_of(model)
            if p:
                lines.append(f"{model}: " + " / ".join(f"${p[f]:g}" for f in fields if f in p) + " per M")
        return ("\n\n" + "\n".join(lines)) if lines else ""

    def slots(self, rs, file_under, order):
        """The chart's bars: today's 24 hours, or a bar per day (per week past 120 days)."""
        if self.days == 1:
            start = tl.day_start()
            bars = [(f"{h:02d}", f"{h:02d}:00", {}) for h in range(24)]
            for r in rs:
                i = int((r["hour"] * 3600 - start) // 3600)
                if 0 <= i < 24:
                    d = bars[i][2]
                    d[file_under(r)] = d.get(file_under(r), 0) + tl.work(r)
            return bars
        n = self.days or max(int((time.time() - min(r["hour"] for r in rs) * 3600) // 86400) + 1, 1)
        week = n > 120
        span = 7 if week else 1
        count = math.ceil(n / span)
        starts = [tl.day_start((count - 1 - i) * span + span - 1) for i in range(count)]
        bars = [(time.strftime("%b %d", time.localtime(s)),
                 ("week of " if week else "") + time.strftime("%a %b %d", time.localtime(s)), {}) for s in starts]
        for r in rs:
            t = r["hour"] * 3600
            i = next((j for j in range(count - 1, -1, -1) if t >= starts[j]), None)
            if i is not None:
                d = bars[i][2]
                d[file_under(r)] = d.get(file_under(r), 0) + tl.work(r)
        return bars

    def paint_daily(self, rs, kind):
        order, colours, file_under = series(rs, kind)
        self.content.append(rule_heading("Today by hour" if self.days == 1 else "Daily", "work per " +
                                         ("hour" if self.days == 1 else "day"), spaced=True))
        self.content.append(chart(self.slots(rs, file_under, order), order, colours, self.scroller))
        legend = wrap_box(14, 4)
        legend.set_margin_top(6)
        for s in order:
            legend.append(label(f"<span foreground='{recolor(colours[s])}'>■</span> {GLib.markup_escape_text(s)}",
                                "legend", markup=True))
        self.content.append(legend)

    def paint_when(self, rs, kind):
        grid = [[0] * 24 for _ in range(7)]
        for r in rs:
            t = time.localtime(r["hour"] * 3600)
            grid[t.tm_wday][t.tm_hour] += tl.work(r)
        heat = Heatmap()
        heat.set_data(grid)
        left = box(True, 0, rule_heading("When", "hour × weekday", spaced=True), heat)
        left.set_hexpand(True)
        # beside it, the split by the kinds the chart isn't stacked by
        kinds = [k for k in ("harness", "model", "account") if k != kind]
        if not self.detail and kind != "project":
            kinds = ["project"] + kinds
        right = box(True, 0)
        right.set_hexpand(True)
        for k in kinds[:2]:
            right.append(rule_heading(dict(GROUPS)[k].removeprefix("Stack by ").capitalize(), spaced=True))
            right.append(self.split(rs, k))
        halves = box(False, 28, left, right)
        halves.set_homogeneous(True)   # the heatmap keeps half however wide the split's names are
        self.content.append(halves)

    def split(self, rs, kind, limit=5):
        """A kind's share as a table (name, bar, work, share, cost), the columns lined up row to row. The
        first `limit` rows; a "N more" button shows the rest (and folds them again), kept per kind."""
        totals = {k: tl.total(v) for k, v in tl.group(rs, key_of(kind)).items()}
        names = sorted(totals, key=lambda k: -totals[k]["work"])
        whole = sum(totals[k]["work"] for k in names) or 1
        top = max((totals[k]["work"] for k in names), default=0) or 1
        holder = box(True, 0)

        def fill():
            clear(holder)
            grid = Gtk.Grid(column_spacing=12, row_spacing=4, hexpand=True)
            shown = names if kind in self.unfolded else names[:limit]
            for y, k in enumerate(shown):
                t = totals[k]
                name = label(k, "sub", ellipsize=True)
                name.set_tooltip_text(k)
                bar = Gtk.LevelBar(min_value=0, max_value=1, value=t["work"] / top, css_classes=["share"])
                bar.set_size_request(70, -1)
                bar.set_valign(Gtk.Align.CENTER)
                cells = [name, bar, label(tl.human(t["work"]), xalign=1.0),
                         label(f"{t['work'] / whole:.0%}", "dim", xalign=1.0),
                         label(tl.money(t["cost"]), "amber" if t["cost"] else "dim", xalign=1.0)]
                cells[2].set_width_chars(6)
                cells[3].set_width_chars(4)
                cells[4].set_width_chars(9)
                for x, w in enumerate(cells):
                    grid.attach(w, x, y, 1, 1)
            holder.append(grid)
            if len(names) > limit:
                more = len(names) - limit
                b = button("show less" if kind in self.unfolded else f"{more} more", lambda: toggle(), "flat")
                b.set_halign(Gtk.Align.START)
                b.set_margin_top(2)
                holder.append(b)

        def toggle():
            self.unfolded ^= {kind}
            fill()
        fill()
        return holder

    def columns(self, cells, head=False):
        """A table row: the first cell takes the room, the numbers are fixed width, right-aligned."""
        row = box(False, 14, classes=("col-head",) if head else ())
        for i, (text_, width, cls) in enumerate(cells):
            lab = label(text_, *([cls] if cls and not head else []), xalign=0.0 if i == 0 else 1.0, ellipsize=i == 0)
            if i:
                lab.set_width_chars(width)
                lab.set_hexpand(False)
            row.append(lab)
        return row

    def paint_projects(self, rs):
        span = dict(RANGES)[self.days].lower()
        self.content.append(rule_heading("Projects", f"{len({r['project'] for r in rs})} in {span}", spaced=True))
        today, week = tl.day_start(), tl.day_start(6)
        heads = [("project", 0, ""), (span, 9, "")] + ([("today", 8, "")] if self.days != 1 else [])
        if self.days not in (1, 7):
            heads.append(("7 days", 8, ""))
        heads += [("cache reads", 12, ""), ("cost", 10, ""), ("sessions", 9, ""), ("last", 9, "")]
        head = self.columns(heads, head=True)
        self.content.append(head)
        lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        names = []
        for name, prs in sorted(tl.group(rs, lambda r: r["project"]).items(), key=lambda kv: -tl.total(kv[1])["work"]):
            t = tl.total(prs)
            cells = [(name, 0, "sub"), (tl.human(t["work"]), 9, "bold")]
            if self.days != 1:
                cells.append((tl.human(sum(tl.work(r) for r in prs if r["hour"] * 3600 >= today)), 8, ""))
            if self.days not in (1, 7):
                cells.append((tl.human(sum(tl.work(r) for r in prs if r["hour"] * 3600 >= week)), 8, ""))
            cells += [(tl.human(t["cache_read"]), 12, "dim"), (tl.money(t["cost"]), 10, "amber"),
                      (str(t["sessions"]), 9, "dim"), (ago(max(r["hour"] for r in prs) * 3600 + 3599), 9, "dim")]
            lst.append(self.columns(cells))
            names.append(name)
        lst.connect("row-activated", lambda _l, row: self.open(names[row.get_index()]))
        self.content.append(lst)

    def paint_sessions(self, rs):
        sessions = tl.group(rs, lambda r: (r["pc"], r["session"], r["harness"]))
        self.content.append(rule_heading("Sessions", f"{len(sessions)}, newest first", spaced=True))
        heads = [("started", 0, ""), ("agent", 14, ""), ("account", 12, ""), ("model", 22, ""),
                 ("work", 9, ""), ("cost", 10, ""), ("last", 9, "")]
        self.content.append(self.columns(heads, head=True))
        lst = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        newest = sorted(sessions.items(), key=lambda kv: -max(r["hour"] for r in kv[1]))
        for (pc, _sid, harness), srs in newest[:60]:
            t = tl.total(srs)
            first = min(r["hour"] for r in srs) * 3600
            models = tl.group(srs, lambda r: r["model"])
            model = max(models, key=lambda m: tl.total(models[m])["work"])
            started = time.strftime("%a %b %d %H:00", time.localtime(first)) + (f"  ·  {pc}" if pc != tl.PC else "")
            lst.append(self.columns([(started, 0, "sub"), (tl.HARNESSES.get(harness, harness), 14, "dim"),
                                     (tl.account_label(harness, srs[0]["account"]) or "—", 12, "dim"),
                                     (model[:22], 22, "dim"), (tl.human(t["work"]), 9, "bold"),
                                     (tl.money(t["cost"]), 10, "amber"),
                                     (ago(max(r["hour"] for r in srs) * 3600 + 3599), 9, "dim")]))
        self.content.append(lst)
        if len(newest) > 60:
            self.content.append(label(f"and {len(newest) - 60} older", "dim"))


def make():
    return Tokens()


def main():
    run(make(), "panels.tokens", (1120, 700))


if __name__ == "__main__":
    main()
