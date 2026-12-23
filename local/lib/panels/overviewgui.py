#!/usr/bin/env panel
# overviewgui.py — Overview (GTK 4): your projects at a glance. Numbers, your commits by day, projects by status,
# a year of commits; every project in a list, and a page for each. Everything is read from ~/code's own git and the
# project list (local/bin/projects), nothing is fetched and nothing is changed: syncing and committing are the
# Projects panel's (projectsgui.py).
# The first panel drawn for the Modern style, after DevFlow's app: a frame that holds the sidebar, and a rounded
# stage whose edge opens into the current page's row. Its charts and frame are the reusable parts (uiframe.py).
#
#   Ctrl K  search     ↑ ↓  the pages     Alt ←  back     F5  read again     Esc  close
import datetime, importlib.machinery, importlib.util, os, subprocess, sys, threading, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("DOTFILES_STYLE", "modern")   # it has no Terminal version (yet)
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
from gtkkit import Gdk, GLib, Gtk, View, box, button, icon, label, run, scrolled
from uikit import pages, search, segments
from uiframe import Bars, Frame, Ring, Year

_path = os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "bin", "projects")
_loader = importlib.machinery.SourceFileLoader("projects", _path)
pj = importlib.util.module_from_spec(importlib.util.spec_from_loader("projects", _loader))
_loader.exec_module(pj)

DAY = 86400
READERS = 3          # git processes at once: the disk is quick, the PC stays usable
# the statuses in the ring's order (Tokyo Night's colours): green and amber look alike to many, so never neighbours
STATUS = {"active": ("Active", "#9ece6a", "green"), "in-progress": ("In progress", "#7aa2f7", "accent"),
          "blocked": ("Blocked", "#f7768e", "red"), "testing": ("Testing", "#7dcfff", "cyan"),
          "paused": ("Paused", "#e0af68", "amber"), "planned": ("Planned", "#bb9af7", "magenta"),
          "idea": ("Idea", "#a9b1d6", "sub"), "done": ("Done", "#565f89", "dim")}
MARKS = ["blue", "green", "violet", "amber", "red", "cyan"]
RANGES = [("2w", "2 weeks"), ("3m", "3 months"), ("1y", "1 year")]
CSS = """
.stage-head { padding: 20px 28px 14px 28px; }
.stage-head .title { font-size: 18px; font-weight: 600; font-variation-settings: "opsz" 18; }
.stage-body { padding: 4px 28px 28px 28px; }
.brand { font-size: 15px; font-weight: 600; }
.brand-mark { background: var(--accent); color: var(--on-accent); border-radius: var(--r); min-width: 30px; min-height: 30px; }
.brand-mark .icon { color: var(--on-accent); }
.nav-title { padding: 0 12px; min-height: 26px; }
button.nav { background: transparent; border-color: transparent; box-shadow: none; border-radius: 10px; padding: 0 10px 0 12px;
             min-height: 32px; color: var(--text-2); font-weight: 400; }
button.nav:hover { background: var(--hover); color: var(--text); }
button.nav:active { background: var(--pressed); box-shadow: none; }
button.nav.on { background: transparent; color: var(--text); font-weight: 500; }
button.nav.on .icon { color: var(--accent-text); }
.nav-count { background: var(--hover); border-radius: 99px; padding: 1px 7px; }
.stat { font-size: 26px; font-weight: 600; line-height: 1.2; font-variation-settings: "opsz" 26; }
.big.card { padding: 16px 18px; border-radius: 16px; }
.fact { background: var(--hover); border-radius: 10px; min-width: 34px; min-height: 34px; }
.pill { font-size: 12px; font-weight: 500; border-radius: 99px; padding: 2px 9px; background: alpha(currentColor, .14); }
.mark { border-radius: 7px; min-width: 26px; min-height: 26px; font-size: 10px; font-weight: 700; color: var(--mark); background: alpha(var(--mark), .18); }
.mark.blue { --mark: var(--accent-text); } .mark.green { --mark: var(--success); } .mark.violet { --mark: var(--special); }
.mark.amber { --mark: var(--warning); } .mark.red { --mark: var(--danger); } .mark.cyan { --mark: var(--info); }
.dot { min-width: 8px; min-height: 8px; border-radius: 99px; }
list.rows > row { padding: 9px 12px; border-radius: 10px; }
""" + "".join(f".dot.{k} {{ background: {c}; }}\n" for k, (_n, c, _t) in STATUS.items())


def count(n, one, many=None):
    return f"{n:,} {one if n == 1 else many or one + 's'}"


def ago(ts):
    """When something happened, in as few words as it takes."""
    if not ts:
        return "no commits"
    s = max(0, time.time() - ts)
    for size, name in ((365 * DAY, "year"), (30 * DAY, "month"), (7 * DAY, "week"), (DAY, "day"), (3600, "hour"), (60, "minute")):
        if s >= size:
            return count(int(s // size), name) + " ago"
    return "just now"


def nice(day, year=False):
    return f"{day:%b} {day.day}" + (f", {day.year}" if year else "")


class Commit:
    __slots__ = ("rel", "ts", "day", "mine", "who", "what")

    def __init__(self, rel, ts, who, email, what):
        self.rel, self.ts, self.who, self.what = rel, ts, who, what
        self.day = datetime.date.fromtimestamp(ts)
        # one person commits under several addresses here; the login name is in all of them
        self.mine = os.environ.get("USER", "") in f"{who} {email}".lower()


class Data:
    """What git and the project list say. read() is slow (a git per project) and runs in a thread."""

    def __init__(self):
        listed = pj.load()
        self.repos = sorted(pj.walk()[0], key=str.lower)
        self.status = {r: s for r, s in listed["status"].items() if s in STATUS}
        self.pinned = [r for r in listed["pinned"] if r in self.repos]
        self.urls = {p["path"]: p.get("url", "") for p in listed["projects"]}
        self.commits, self.last, self.branch = [], {}, {}
        self.changed, self.ahead = None, None   # rel -> how many; None until read
        self.read_at = 0

    def read(self):
        seen = set()   # a repo cloned twice, or a worktree, has the same commits

        def log(rel):
            ok, out = pj.git(f"{pj.ROOT}/{rel}", "log", "--branches", "--remotes", "--since=53 weeks ago",
                             "--format=%H%x1f%ct%x1f%an%x1f%ae%x1f%s")
            latest = pj.git(f"{pj.ROOT}/{rel}", "log", "-1", "--format=%ct")[1] if ok and not out else ""
            return rel, out if ok else "", latest
        with ThreadPoolExecutor(READERS) as pool:
            for rel, out, latest in pool.map(log, self.repos):
                self.branch[rel] = pj.current_branch(f"{pj.ROOT}/{rel}")
                mine = []
                for line in out.splitlines():
                    sha, ts, who, email, what = line.split("\x1f", 4)
                    mine.append(int(ts))
                    if sha not in seen:
                        seen.add(sha)
                        self.commits.append(Commit(rel, int(ts), who, email, what))
                self.last[rel] = max(mine) if mine else int(latest) if latest.isdigit() else 0
        self.commits.sort(key=lambda c: -c.ts)
        self.read_at = time.time()

    def read_changes(self):
        def look(rel):
            path = f"{pj.ROOT}/{rel}"
            ok, out = pj.git(path, "status", "--porcelain")
            _ok, ahead = pj.git(path, "rev-list", "--count", "--branches", "--not", "--remotes")
            has_remote = bool(self.urls.get(rel))   # without one nothing can be pushed: not "waiting"
            return rel, len(out.splitlines()) if ok else 0, int(ahead) if has_remote and ahead.isdigit() else 0
        with ThreadPoolExecutor(READERS) as pool:
            found = list(pool.map(look, self.repos))
        self.changed = {r: c for r, c, _a in found if c}
        self.ahead = {r: a for r, _c, a in found if a}

    def by_day(self, rel=None):
        return Counter(c.day for c in self.commits if c.mine and (rel is None or c.rel == rel))


def series(days, span):
    """[(label, what the tooltip says, commits)] for the bars: by day, week or month."""
    today = datetime.date.today()
    if span == "2w":
        when = [today - datetime.timedelta(d) for d in range(13, -1, -1)]
        return [("Today" if d == today else nice(d), f"{d:%A}, {nice(d)}", days[d]) for d in when]
    if span == "3m":
        monday = today - datetime.timedelta(today.weekday())
        out = []
        for w in range(12, -1, -1):
            start = monday - datetime.timedelta(7 * w)
            out.append((nice(start), f"Week of {nice(start)}", sum(days[start + datetime.timedelta(i)] for i in range(7))))
        return out
    months, y, m = [], today.year, today.month
    for _ in range(12):
        months.append((y, m))
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    total = Counter()
    for d, n in days.items():
        total[d.year, d.month] += n
    return [(f"{datetime.date(y, m, 1):%b}", f"{datetime.date(y, m, 1):%B %Y}", total[y, m]) for y, m in reversed(months)]


def streaks(days):
    """(days in a row up to now, since when; the longest, until when)."""
    one, today = datetime.timedelta(1), datetime.date.today()
    d = today if days[today] else today - one   # today isn't over: yesterday's streak still stands
    now = 0
    while days[d - one * now]:
        now += 1
    best, end, run_, before = 0, None, 0, None
    for d in sorted(d for d, n in days.items() if n):
        run_ = run_ + 1 if before and d - before == one else 1
        before = d
        if run_ > best:
            best, end = run_, d
    return now, d and (today if days[today] else today - one) - one * max(now - 1, 0), best, end


def spread(*cards, spacing=14):
    row = box(False, spacing, *cards)
    row.set_homogeneous(True)
    return row


def card(*children, spacing=12):
    return box(True, spacing, *children, classes=("card", "big"))


def titled(title, sub, *right):
    names = box(True, 2, label(title, "bold"), label(sub, "setting-sub", ellipsize=True))
    names.set_hexpand(True)
    for w in right:
        w.set_valign(Gtk.Align.START)
    return box(False, 12, names, *right)


def stat(name, value, note, *classes):
    return card(label(name, "setting-sub"), label(value, "stat"), label(note, "setting-sub", *classes, ellipsize=True), spacing=2)


def tile(glyph, *classes):
    """An icon in a small square of its own."""
    return Gtk.CenterBox(center_widget=icon(glyph), css_classes=classes, valign=Gtk.Align.CENTER, halign=Gtk.Align.START)


def mark(rel):
    """A project's square: its letters, in a colour that is always its own."""
    name = rel.rsplit("/", 1)[-1]
    words = [w for w in name.replace("_", "-").replace(".", "-").split("-") if w]
    letters = ("".join(w[0] for w in words[:2]) if len(words) > 1 else name[:2]).upper()
    w = label(letters, "mark", MARKS[sum(map(ord, rel)) % len(MARKS)], xalign=0.5)
    w.set_valign(Gtk.Align.CENTER)
    return w


def pill(status):
    name, _colour, text = STATUS[status]
    w = label(name, "pill", text)
    w.set_valign(Gtk.Align.CENTER)
    return w


class Overview(View):
    title = "Overview"
    icon = "\U000f0570"
    header = footer = False
    interval = 0
    css = CSS

    # -- the frame --
    def build(self):
        self.data, self.page, self.before = Data(), "home", []
        self.span, self.buttons, self.reading, self.serial = "2w", {}, False, 0
        self.stack = pages()
        self.stack.set_vexpand(True)
        self.find = search("Search projects", on_change=self.searched)
        self.find.set_margin_end(12)
        self.side = box(True, 2)
        self.side.set_vexpand(True)
        self.read_label = label("Reading your projects", "setting-sub", ellipsize=True)
        self.read_label.set_hexpand(True)
        again = button("", self.read, "flat", "small", icon="\uf021", tooltip="Read again (F5)")
        brand = box(False, 10, tile("\uea62", "brand-mark"), label("Projects", "brand"))
        brand.set_margin_start(6)
        foot = box(False, 8, self.read_label, again)
        foot.set_margin_start(12)
        foot.set_margin_end(12)
        self.frame = Frame(box(True, 14, brand, self.find, self.side, foot), self.stack)
        self.fill_side()
        self.go("home", keep=False)
        self.read()
        # GTK gives a new window's keyboard to its first field: the arrows then moved in the search, not the pages
        self.frame.connect("map", lambda *_: GLib.idle_add(lambda: self.window.set_focus(None) or False))
        return self.frame

    def fill_side(self):
        while w := self.side.get_first_child():
            self.side.remove(w)
        self.buttons = {}
        n = Counter(self.data.status.get(r) for r in self.data.repos)

        def entry(page, lead, name, number=None):
            words = label(name, ellipsize=True)
            words.set_hexpand(True)
            line = box(False, 10, lead, words)
            if number is not None:
                line.append(label(f"{number}", "micro", "nav-count", "numbers"))
                line.get_last_child().set_valign(Gtk.Align.CENTER)
            b = Gtk.Button(child=line, css_classes=["nav"])
            b.connect("clicked", lambda *_: self.pick(page))
            b.set_margin_end(12)
            self.buttons[page] = b
            self.side.append(b)

        def heading(text):
            w = label(text, "caption", "nav-title")
            w.set_margin_top(10)
            self.side.append(w)
        entry("home", icon("\uf015"), "Home")
        entry("all", icon("\uf07b"), "All projects", len(self.data.repos))
        heading("Status")
        for key in ("active", "in-progress", "paused", "done"):
            if n[key]:
                dot = Gtk.Box(css_classes=["dot", key], valign=Gtk.Align.CENTER, margin_start=4, margin_end=4)
                entry(f"is:{key}", dot, STATUS[key][0], n[key])
        if self.data.pinned:
            heading("Pinned")
            for rel in self.data.pinned[:5]:
                entry(f"at:{rel}", mark(rel), rel)

    # -- moving around --
    def go(self, page, keep=True):
        if page == self.page and self.stack.get_visible_child():
            return
        if keep:
            self.before.append(self.page)
        self.page = page
        self.draw()

    def pick(self, page):
        """A row of the sidebar: the whole page, not what a search left of it."""
        self.find.set_text("")
        self.go(page)

    def back(self):
        if self.before:
            self.page = self.before.pop()
            self.draw()

    def draw(self, same=False):
        """The current page, made anew. same: its numbers changed, it stays where it was scrolled to."""
        old = self.stack.get_visible_child()
        at = old.scroller.get_vadjustment().get_value() if same and old else 0
        kind, _, what = self.page.partition(":")
        new = {"home": self.home, "all": self.list_page, "is": self.list_page, "at": self.project}[kind](what)
        self.serial += 1
        self.stack.add_named(new, str(self.serial))
        if same:
            self.stack.set_visible_child_full(str(self.serial), Gtk.StackTransitionType.NONE)
            GLib.idle_add(lambda: new.scroller.get_vadjustment().set_value(at) or False)
        else:
            self.stack.set_visible_child(new)
        if old:   # gone once it has faded out
            GLib.timeout_add(200, lambda: old.get_parent() and self.stack.remove(old) or False)
        for page, b in self.buttons.items():
            (b.add_css_class if page == self.page else b.remove_css_class)("on")
        self.frame.point_at(self.buttons.get(self.page))

    def searched(self, text):
        if text and self.page.partition(":")[0] not in ("all", "is"):
            self.go("all")
        elif getattr(self, "rows", None):
            self.narrow()

    def key(self, keyval, state):
        ctrl, alt = state & Gdk.ModifierType.CONTROL_MASK, state & Gdk.ModifierType.ALT_MASK
        if ctrl and keyval in (Gdk.KEY_k, Gdk.KEY_f):
            self.find.grab_focus()
        elif keyval == Gdk.KEY_F5:
            self.read()
        elif alt and keyval == Gdk.KEY_Left:
            self.back()
        elif keyval in (Gdk.KEY_Up, Gdk.KEY_Down) and not self.typing():
            order = list(self.buttons)
            at = order.index(self.page) if self.page in order else 0
            self.pick(order[(at + (1 if keyval == Gdk.KEY_Down else -1)) % len(order)])
        else:
            return False
        return True

    # -- reading --
    def read(self):
        if self.reading:
            return
        self.reading = True
        self.read_label.set_text("Reading your projects")

        def work():
            try:
                fresh = Data()
                fresh.read()
                GLib.idle_add(self.got, fresh, False)
                fresh.read_changes()
                GLib.idle_add(self.got, fresh, True)
            except Exception as e:   # what's shown stays; F5 tries again
                print(f"overview: {e!r}", file=sys.stderr)
                GLib.idle_add(self.failed)
        threading.Thread(target=work, daemon=True).start()

    def failed(self):
        self.reading = False
        self.read_label.set_text("Couldn't read them. F5 tries again")
        return False

    def got(self, fresh, whole):
        if not whole and self.data.changed is not None:   # reading again: the numbers known stay until the new ones
            return False
        self.data = fresh
        if whole:
            self.reading = False
            self.read_label.set_text(f"Read at {datetime.datetime.now():%H:%M}")
        self.fill_side()
        self.draw(same=True)
        return False

    # -- pages --
    def stage(self, lead, title, actions, *cards, after=()):
        head = box(False, 10)
        if self.before:
            head.append(button("", self.back, "small", icon="\uf060", tooltip="Back (Alt ←)"))
        head.append(lead)
        name = label(title, "title", ellipsize=True)
        name.set_hexpand(False)
        head.append(name)
        for w in after:
            head.append(w)
        head.append(Gtk.Box(hexpand=True))
        for w in (*actions, button("", self.close, "flat", icon="\uf00d", tooltip="Close (Esc)")):
            head.append(w)
        for w in list(head):
            w.set_valign(Gtk.Align.CENTER)
        head.add_css_class("stage-head")
        body = box(True, 14, *cards, classes=("stage-body",))
        page = box(True, 0, head)
        page.scroller = scrolled(body)
        page.append(page.scroller)
        return page

    def week(self, rel=None):
        """(your commits in the last 7 days, how that compares)."""
        days, today = self.data.by_day(rel), datetime.date.today()
        now, then = (sum(days[today - datetime.timedelta(d + s)] for d in range(7)) for s in (0, 7))
        return now, f"{then:,} the week before"

    def chart(self, rel=None):
        days = self.data.by_day(rel)
        bars = Bars("#7aa2f7", lambda n: count(n, "commit"))
        # a quiet project opens on the shortest time that has something to show
        first = next((s for s, _n in RANGES[[s for s, _n in RANGES].index(self.span):] if any(v for *_x, v in series(days, s))), "1y")
        sub = label("", "setting-sub")

        def show(span):
            got = series(days, span)
            bars.set(got)
            sub.set_text("Reading" if not self.data.read_at else
                         f"{count(sum(v for *_x, v in got), 'commit')}, by {dict(zip(('2w', '3m', '1y'), ('day', 'week', 'month')))[span]}")
        names = box(True, 2, label("Your commits", "bold"), sub)
        names.set_hexpand(True)
        show(first)

        def chosen(span):   # only a choice is kept: what a quiet or still empty chart opened on isn't one
            self.span = span
            show(span)
        return card(box(False, 12, names, segments(RANGES, first, chosen)), bars)

    def home(self, _what):
        d, ready = self.data, bool(self.data.read_at)
        n = Counter(d.status.get(r) for r in d.repos)
        going = n["active"] + n["in-progress"]
        now, change = self.week()

        def waiting(found, one, none):
            """A number that is read last: a dash until then."""
            if found is None:
                return "–", "Reading", ()
            return str(len(found)), f"{count(sum(found.values()), one)}" if found else none, ("amber",) if found else ()
        numbers = spread(stat("Commits in 7 days", f"{now:,}" if ready else "–", change if ready else "Reading"),
                         stat("Going on", str(going), f"{n['in-progress']} in progress, {n['active']} active"),
                         *(stat(name, v, note, *cls) for name, (v, note, cls) in
                           (("Not committed", waiting(d.changed, "changed file", "All committed")),
                            ("Not pushed", waiting(d.ahead, "commit", "All on GitHub")))))
        parts = [(STATUS[k][0], n[k], STATUS[k][1]) for k in STATUS if n[k]]
        legend = box(True, 9)
        for key in STATUS:
            if n[key]:
                name = label(STATUS[key][0], "sub")
                name.set_hexpand(True)
                legend.append(box(False, 10, Gtk.Box(css_classes=["dot", key], valign=Gtk.Align.CENTER), name, label(str(n[key]), "bold", "numbers")))
        if n[None]:
            name = label("Not set", "dim")
            name.set_hexpand(True)
            legend.append(box(False, 10, Gtk.Box(css_classes=["dot"], valign=Gtk.Align.CENTER), name, label(str(n[None]), "dim", "numbers")))
        legend.set_valign(Gtk.Align.CENTER)
        legend.set_hexpand(True)
        ring = card(titled("Projects", "By status"), box(False, 22, Ring(parts, str(len(d.repos)), "projects", len(d.repos)), legend))
        ring.get_last_child().set_vexpand(True)
        ring.set_size_request(330, -1)
        chart = self.chart()
        chart.set_hexpand(True)
        return self.stage(icon("\uf015", "sub"), "Home",
                          [button("All projects", lambda: self.go("all"), "primary", icon="\uf07b")],
                          numbers, box(False, 14, chart, ring), self.year())

    def year(self):
        days = self.data.by_day()
        since = datetime.date.today() - datetime.timedelta(364)
        within = {d: n for d, n in days.items() if d >= since and n}
        total, busiest = sum(within.values()), max(within, key=within.get, default=None)
        now, start, best, end = streaks(days)

        def fact(glyph, name, value, note):
            return box(False, 12, tile(glyph, "fact"), box(True, 1, label(name, "setting-sub"), label(value, "bold"), label(note, "setting-sub", ellipsize=True)))
        facts = spread(fact("\uf06d", "Streak", count(now, "day"), f"Since {nice(start)}" if now else "Commit today to start one"),
                       fact("\uf091", "Longest streak", count(best, "day"), f"Until {nice(end)}" if end else "None yet"),
                       fact("\uf274", "Busiest day", count(within[busiest], "commit") if busiest else "None yet", nice(busiest, True) if busiest else ""),
                       fact("\uea62", "Projects worked on", str(len({c.rel for c in self.data.commits if c.mine and c.day >= since})), "In the last year"))
        facts.set_margin_top(6)
        return card(titled("Your year", f"{count(total, 'commit')} on {count(len(within), 'day')}" if self.data.read_at else "Reading"), Year(days), facts)

    def list_page(self, status):
        """Every project, or a status's: the last one worked on first. The sidebar's search narrows it."""
        d = self.data
        rels = sorted((r for r in d.repos if not status or d.status.get(r) == status), key=lambda r: -d.last.get(r, 0))
        self.rows = Gtk.ListBox(css_classes=["rows"], selection_mode=Gtk.SelectionMode.NONE)
        for rel in rels:
            folder, _, name = rel.rpartition("/")
            names = box(True, 1, label(name, "bold", ellipsize=True), label(folder or "~/code", "setting-sub", ellipsize=True))
            names.set_hexpand(True)
            line = box(False, 12, mark(rel), names)
            if (d.changed or {}).get(rel):
                line.append(label(count(d.changed[rel], "change"), "setting-sub", "amber"))
            if d.status.get(rel) and not status:
                line.append(pill(d.status[rel]))
            when = label(ago(d.last[rel]) if rel in d.last else "", "setting-sub", xalign=1.0)
            when.set_size_request(96, -1)
            line.append(when)
            r = Gtk.ListBoxRow(child=line)
            r.rel = rel
            self.rows.append(r)
        self.rows.connect("row-activated", lambda _l, r: self.go(f"at:{r.rel}"))
        self.rows.set_filter_func(lambda r: self.find.get_text().strip().lower() in r.rel.lower())
        self.none = box(True, 4, label("", "bold", xalign=0.5, wrap=True), label("Try part of its name or its folder's.", "setting-sub", xalign=0.5))
        self.none.set_margin_top(28)
        self.none.set_margin_bottom(28)
        self.how_many = label("", "dim")
        holder = box(True, 0, self.rows, self.none, classes=("card", "big"))
        page = self.stage(icon("\uf07b", "sub"), STATUS[status][0] if status else "All projects", [], holder, after=[self.how_many])
        self.narrow()
        return page

    def narrow(self):
        self.rows.invalidate_filter()
        text = self.find.get_text().strip()
        shown, r = 0, self.rows.get_first_child()
        while r:
            shown += text.lower() in r.rel.lower()
            r = r.get_next_sibling()
        self.how_many.set_text(str(shown))
        self.rows.set_visible(bool(shown))
        self.none.set_visible(not shown)
        self.none.get_first_child().set_text(f"No results for “{text}”" if text else "No projects here")

    def project(self, rel):
        d, path = self.data, f"{pj.ROOT}/{rel}"
        now, change = self.week(rel)
        days = d.by_day(rel)
        changed, ahead = (None if x is None else x.get(rel, 0) for x in (d.changed, d.ahead))
        numbers = spread(stat("Commits in 7 days", str(now), change),
                         stat("In the last year", f"{sum(days.values()):,}", "Your commits"),
                         stat("Not committed", "–" if changed is None else str(changed),
                              "Changed files" if changed else "All committed" if changed == 0 else "Reading", *(("amber",) if changed else ())),
                         stat("Not pushed", "–" if ahead is None else str(ahead),
                              "Only on this PC" if ahead else "Reading" if ahead is None else
                              "All on GitHub" if d.urls.get(rel) else "No remote", *(("amber",) if ahead else ())))
        latest = box(True, 0)
        for c in [c for c in d.commits if c.rel == rel][:8]:
            what = label(c.what, ellipsize=True)
            what.set_hexpand(True)
            latest.append(box(False, 12, icon("\uf417", "dim"), box(True, 1, what, label(f"{c.who}, {ago(c.ts)}", "setting-sub")), classes=("setting",)))
        if not latest.get_first_child():
            latest.append(label("No commits in the last year.", "dim"))
        url = d.urls.get(rel, "")
        if url.startswith("git@"):
            url = "https://" + url[4:].replace(":", "/", 1)
        actions = [button("GitHub", lambda: self.launch("xdg-open", url.removesuffix(".git")), icon="\uf08e")] if url.startswith("https://github.com/") else []
        actions.append(button("Open in VS Code", lambda: self.launch("code", path), "primary", icon="\uf121"))
        after = [label(d.branch.get(rel, ""), "mono", "dim")] + ([pill(d.status[rel])] if rel in d.status else [])
        return self.stage(mark(rel), rel.rsplit("/", 1)[-1], actions, numbers, self.chart(rel),
                          card(titled("Latest commits", "Everyone's, on every branch"), latest), after=after)

    def launch(self, *command):
        subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()


def make():
    return Overview()


def main():
    run(make(), "panels.overview", (1200, 690))


if __name__ == "__main__":
    main()
