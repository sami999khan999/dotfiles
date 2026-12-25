#!/usr/bin/env panel
# launchergui.py — the app launcher as a GTK window (Tokyo Night), in place of walker's: Super + Space and the
# bar's logo. Running it again closes it.
#
#   type        search the apps: name first (whole, start, a word's start), then what they're for (generic
#               name, keywords, command), then letters in order (ffx: Firefox); each app's own actions too
#               (firefox private: New private window). The apps you open most come first, here and empty
#   =           a calculator (= 2^10, = sqrt(2) * 3; a plain 12*7 too): Enter copies the result
#   @           search the web; the last row offers it for anything typed
#   keys        ↑↓ select   Enter open   Esc close
#
# Apps open through uwsm (`uwsm app -- <id>.desktop`), each in its own scope like the rest of the desktop's.
# How often each was opened is in ~/.local/state/launcher.json (per PC: not in the repo).
import ast, json, math, operator, os, re, subprocess, sys, time, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, Gio, GLib, Gtk, View, box, label, run, scrolled, themelib

MODERN = True   # one layout in every style

USAGE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "launcher.json")
SEARCH = "https://www.google.com/search?q="
MAX_ROWS = 60   # a search shows the best ones; the empty list shows every app
G_LOGO, G_CALC, G_WEB, G_ACTION = "", "\U000f00ec", "\U000f059f", "\U000f0142"

CSS = """
.launch-search { margin: 12px 14px 6px 14px; font-size: 12pt; min-height: 32px; }
.launch-list > row { padding: 6px 14px; }
.launch-name { color: #c0caf5; }
.launch-what { color: #565f89; }
.launch-glyph { color: #6b8fe0; font-size: 16pt; min-width: 32px; }
.launch-empty { color: #565f89; padding: 18px; }
"""

# the calculator: arithmetic and math's functions, nothing else (an ast walk, never eval)
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow,
       ast.USub: operator.neg, ast.UAdd: operator.pos}
NAMES = {"pi": math.pi, "e": math.e, "tau": math.tau}
FUNCS = {"sqrt": math.sqrt, "sin": math.sin, "cos": math.cos, "tan": math.tan, "asin": math.asin,
         "acos": math.acos, "atan": math.atan, "log": math.log10, "ln": math.log, "log2": math.log2,
         "exp": math.exp, "abs": abs, "round": round, "floor": math.floor, "ceil": math.ceil}
# a sum typed without = : a digit and an operator (an app's name that only looks like one, 7-zip, doesn't calculate)
LOOKS_LIKE_MATH = re.compile(r"(?=.*\d)(?=.*[+\-*/%^×÷(]).*")


def calculate(text):
    """The value of an arithmetic expression, or None. ^ is a power, as on a calculator."""
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            left, right = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(right) > 1000:
                raise ValueError   # 9^9^9 would never finish
            return OPS[type(n.op)](left, right)
        if isinstance(n, ast.UnaryOp) and type(n.op) in OPS:
            return OPS[type(n.op)](ev(n.operand))
        if isinstance(n, ast.Name) and n.id in NAMES:
            return NAMES[n.id]
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in FUNCS and not n.keywords:
            return FUNCS[n.func.id](*map(ev, n.args))
        raise ValueError
    try:
        value = ev(ast.parse(text.replace("^", "**").replace("×", "*").replace("÷", "/"), mode="eval").body)
    except (SyntaxError, ValueError, TypeError, ZeroDivisionError, OverflowError, RecursionError):
        return None
    try:   # a float past 1e308, an int past Python's 4300 digits: nothing to show
        if isinstance(value, float):
            if not math.isfinite(value):
                return None
            return str(int(value)) if value.is_integer() and abs(value) < 1e15 else f"{value:.10g}"
        return str(value)
    except (ValueError, OverflowError):
        return None


def load_usage():
    try:
        with open(USAGE) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def save_usage(usage):
    os.makedirs(os.path.dirname(USAGE), exist_ok=True)
    with open(USAGE, "w") as f:
        json.dump(usage, f)


def frecency(entry, now):
    """How much an app is yours: times opened, worth less the longer ago it was last."""
    if not entry:
        return 0.0
    age = now - entry.get("t", 0)
    return entry.get("n", 0) * (1.0 if age < 7 * 86400 else 0.5 if age < 30 * 86400 else 0.25)


def apps():
    """Every app the menu shows, as dicts with what the search looks at."""
    out, seen = [], set()
    for info in Gio.AppInfo.get_all():
        aid = info.get_id() or ""
        if not info.should_show() or not aid or aid in seen:
            continue
        seen.add(aid)
        generic = info.get_generic_name() if isinstance(info, Gio.DesktopAppInfo) else ""
        keywords = info.get_keywords() if isinstance(info, Gio.DesktopAppInfo) else []
        actions = [(a, info.get_action_name(a)) for a in info.list_actions()] if isinstance(info, Gio.DesktopAppInfo) else []
        out.append({"id": aid, "name": info.get_display_name() or aid, "info": info,
                    "what": generic or info.get_description() or "",
                    "also": " ".join([generic or "", *keywords, os.path.basename(info.get_executable() or ""),
                                      aid.removesuffix(".desktop")]).lower(),
                    "about": (info.get_description() or "").lower(), "actions": actions})
    return out


def fuzzy(q, text):
    """Letters of q in order in text (ffx in firefox): a score, higher when they're close together, or None."""
    pos, last, gaps = 0, -1, 0
    for ch in q:
        pos = text.find(ch, pos)
        if pos < 0:
            return None
        if last >= 0:
            gaps += pos - last - 1
        last, pos = pos, pos + 1
    return max(0, 60 - gaps * 4)


def match(q, name, also, about):
    """How well one search word fits an app: a score, or None."""
    words = re.split(r"[\s\-_.]+", name)
    if name == q:
        return 1000
    if name.startswith(q):
        return 900
    if any(w.startswith(q) for w in words):
        return 800
    if q in name:
        return 700
    if any(w.startswith(q) for w in also.split()):
        return 550
    if q in also:
        return 500
    if len(q) > 1 and (f := fuzzy(q, name)) is not None:
        return 300 + f
    if len(q) > 2 and q in about:
        return 200
    return None


class Launcher(View):
    floats = False   # picked from and gone: over its backdrop in every style
    framed = False   # Modern: the search is on the window, the list on its page (uiframe.stacked)
    title, icon = "Apps", G_LOGO
    interval = 0
    css = CSS
    hints = [("↑↓", "select"), ("Enter", "open"), ("=", "calculate"), ("@", "web search"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.usage = load_usage()
        self.apps = apps()
        self.subtitle = f"{len(self.apps)} apps"

    def build(self):
        self.search = Gtk.SearchEntry(placeholder_text="Search apps · = calculate · @ the web", hexpand=True,
                                      css_classes=["launch-search"])
        self.search.connect("search-changed", lambda *_: self.fill())
        self.search.connect("activate", lambda *_: self.open())
        self.search.connect("stop-search", lambda *_: self.close())   # Esc: the field has the keys, gtkkit doesn't see it
        keys = Gtk.EventControllerKey()   # ↑↓ from the field move through the list
        keys.connect("key-pressed", self.search_key)
        self.search.add_controller(keys)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, css_classes=["launch-list"])
        self.list.connect("row-activated", lambda _l, row: self.open(row))
        self.scroller = scrolled(self.list)
        self.fill()
        GLib.idle_add(lambda: self.search.grab_focus() and False)
        if MODERN:
            from uiframe import stacked
            return stacked(self.search, box(True, 0, self.scroller, classes=("launch-page",)))
        return box(True, 0, self.search, self.scroller)

    def leave_text(self):
        self.search.grab_focus()   # the keys always type into the search

    # ---- the rows ------------------------------------------------------------------------------
    def results(self, text):
        """[(kind, data)] for what's typed: kind is app, action, calc or web."""
        q = text.strip()
        if q.startswith("@"):
            return [("web", q[1:].strip())] if q[1:].strip() else []
        if q.startswith("="):
            value = calculate(q[1:])
            return [("calc", (q[1:].strip(), value))] if q[1:].strip() else []
        now = time.time()
        rank = {a["id"]: frecency(self.usage.get(a["id"]), now) for a in self.apps}
        if not q:
            return [("app", a) for a in sorted(self.apps, key=lambda a: (-rank[a["id"]], a["name"].lower()))]
        out = []
        if LOOKS_LIKE_MATH.match(q) and (value := calculate(q)) is not None:
            out.append((10_000, "calc", (q, value)))
        words = q.lower().split()
        for a in self.apps:
            name = a["name"].lower()
            scores = [match(w, name, a["also"], a["about"]) for w in words]
            if None not in scores:
                bonus = 25 * math.log1p(rank[a["id"]])   # among equal fits, the one you use
                out.append((min(scores) + bonus, "app", a))
            # its actions, matched on "app action": firefox private, or just the action's words
            for act, act_name in a["actions"]:
                hay = f"{name} {act_name.lower()}"
                if all(w in hay for w in words) and any(w in act_name.lower() for w in words):
                    out.append((150 + 25 * math.log1p(rank[a["id"]]), "action", (a, act, act_name)))
        out.sort(key=lambda r: -r[0])
        rows = [(kind, data) for _s, kind, data in out[:MAX_ROWS]]
        rows.append(("web", q))
        return rows

    def fill(self):
        while (row := self.list.get_first_child()) is not None:
            self.list.remove(row)
        rows = self.results(self.search.get_text())
        for kind, data in rows:
            self.list.append(self.row(kind, data))
        if not rows:
            self.list.append(Gtk.ListBoxRow(child=label("Type something to calculate or search", "launch-empty"),
                                            selectable=False, activatable=False))
        first = self.list.get_row_at_index(0)
        if first is not None and first.get_selectable():
            self.list.select_row(first)
        self.scroller.get_vadjustment().set_value(0)

    def row(self, kind, data):
        if kind == "app":
            icon, name, what = self.app_icon(data["info"]), data["name"], data["what"]
        elif kind == "action":
            a, _act, act_name = data
            icon, name, what = self.app_icon(a["info"]), act_name, a["name"]
        elif kind == "calc":
            expr, value = data
            icon = label(G_CALC, "launch-glyph", xalign=0.5)
            name, what = (f"= {value}", f"{expr} · Enter copies it") if value is not None else ("= …", "not a sum I can do")
        else:
            icon, name, what = label(G_WEB, "launch-glyph", xalign=0.5), f"Search the web for “{data}”", "in the browser"
        line = box(False, 12, icon, label(name, "launch-name"), label(what, "launch-what", ellipsize=True))
        row = Gtk.ListBoxRow(child=line)
        row.kind, row.data = kind, data
        if kind == "calc" and data[1] is None:
            row.set_activatable(False)
        return row

    @staticmethod
    def app_icon(info):
        gicon = info.get_icon()
        if gicon is None:
            return label(G_ACTION, "launch-glyph", xalign=0.5)
        img = Gtk.Image.new_from_gicon(gicon)
        img.set_pixel_size(32)
        return img

    def search_key(self, _ctl, keyval, _code, _state):
        steps = {Gdk.KEY_Down: 1, Gdk.KEY_Up: -1, Gdk.KEY_Page_Down: 8, Gdk.KEY_Page_Up: -8}
        if keyval not in steps:
            return False
        cur = self.list.get_selected_row()
        i = (cur.get_index() if cur else -1) + steps[keyval]
        count = 0
        while self.list.get_row_at_index(count) is not None:
            count += 1
        if count:
            row = self.list.get_row_at_index(max(0, min(count - 1, i)))
            if row.get_selectable():
                self.list.select_row(row)
                # keep it in view: the list scrolls only for the focused row, and the field has the focus
                ok, rect = row.compute_bounds(self.list)
                if ok:
                    adj = self.scroller.get_vadjustment()
                    top, bottom = rect.get_y(), rect.get_y() + rect.get_height()
                    if top < adj.get_value():
                        adj.set_value(top)
                    elif bottom > adj.get_value() + adj.get_page_size():
                        adj.set_value(bottom - adj.get_page_size())
        return True

    # ---- opening ----------------------------------------------------------------------------------
    def open(self, row=None):
        row = row or self.list.get_selected_row()
        if row is None or not getattr(row, "kind", None):
            return
        kind, data = row.kind, row.data
        if kind == "calc":
            if data[1] is None:
                return
            subprocess.run(["wl-copy", "--", data[1]], stdin=subprocess.DEVNULL, timeout=5)
        elif kind == "web":
            subprocess.Popen(["xdg-open", SEARCH + urllib.parse.quote_plus(data)], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            app = data if kind == "app" else data[0]
            target = app["id"] if kind == "app" else f"{app['id']}:{data[1]}"
            subprocess.Popen(["uwsm", "app", "--", target], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.used(app["id"])
        self.close()

    def used(self, aid):
        usage = load_usage()   # read again: another launcher may have written meanwhile
        entry = usage.setdefault(aid, {"n": 0})
        entry["n"], entry["t"] = entry.get("n", 0) + 1, int(time.time())
        try:
            save_usage(usage)
        except OSError:
            pass


def make():
    return Launcher()


def main():
    run(make(), "panels.launcher", (640, 560))


if __name__ == "__main__":
    main()
