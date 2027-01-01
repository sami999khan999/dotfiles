#!/usr/bin/env panel
# threadsgui.py — the Threads panel (GTK 4): every conversation the agents keep on this PC and the plans they wrote, by
# project, deleted by hand or by themselves after a while. Super + Ctrl + Shift + A; running it again closes it.
#
#   All projects, a project     its threads, or its plans: by when they were last used, by agent, by words, by size
#   Automatic deletion          the threads, the plans: each on or off, after how long
#   keys                        ↑↓ project   t threads   p plans   / search   Ctrl+A select all   Del delete   F5 read again   Esc close
#
# What there is, what may go and how it goes is agentmux/oldthreads.py's: an open thread is never deleted. Read once as it
# opens, in a thread of its own; nothing is watched.
import datetime, os, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(HERE, "..", "agentmux")]
from gtkkit import Gdk, GLib, Gtk, Stays, View, box, button, clear, dropdown, label, run, scrolled, setting_row, switch
import uiframe, uikit
import lib, oldthreads

THREADS, PLAN, AUTO, FOLDER = "\uf086", "\uf0f6", "\uf017", "\uf07b"
ALL, CLOCK = "", "\0auto"     # the sidebar's rows that are no project
FEW, MOST = 5, 200            # rows of a project among all of them; of one by itself
DAY = 86400
TIMES = [("any", "Any time"), ("today", "Today"), ("in7", "Last 7 days"), ("in30", "Last 30 days"), ("out7", "Not in 7 days"),
         ("out30", "Not in 30 days")]
SORTS = [("new", "Newest first"), ("old", "Oldest first"), ("size", "Largest first")]
AFTER = [(7, "7 days"), (14, "14 days"), (30, "30 days"), (60, "60 days"), (90, "90 days"), (180, "6 months"), (365, "a year")]
AGENTS = {**{h: name for h, (name, _) in lib.HARNESSES.items()}, "agy": "Antigravity"}


def human(n):
    return f"{n / 1e9:.1f} GB" if n >= 1e9 else f"{n / 1e6:.0f} MB" if n >= 9.5e6 else f"{n / 1e6:.1f} MB" if n >= 1e5 else f"{max(1, round(n / 1e3))} KB"


def count(n, what):
    return f"{n:,} {what}{'' if n == 1 else 's'}"


def ago(at):
    days = (datetime.date.today() - datetime.date.fromtimestamp(at)).days
    if days < 2:
        return ("Today " if days < 1 else "Yesterday ") + time.strftime("%H:%M", time.localtime(at))
    return f"{days} days ago" if days < 31 else time.strftime("%-d %b %Y", time.localtime(at))


def weight(them):
    return human(sum(x["size"] for x in them))


class Threads(View):
    title = "Threads"
    icon = THREADS
    framed = False
    interval = 0
    hints = [("t p", "threads, plans"), ("/", "search"), ("Ctrl+A", "select all"), ("Del", "delete"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.threads, self.plans, self.trouble = None, [], ""
        self.sel, self.what = ALL, "threads"
        self.time, self.agent, self.find, self.sort = "any", "", "", "new"      # time: one of TIMES, or two dates
        self.picked = set()             # the ids of what's selected
        self.doing = None               # (done, of) while it deletes
        self.filling, self.asking, self.rows = False, None, {}
        self.reading = False            # a plan's text is on the page

    def build(self):
        self.list = uiframe.nav_list()
        self.list.connect("row-selected", lambda _l, row: row and not self.filling and self.go(row.key))
        self.page = box(True, 0)
        self.page.set_hexpand(True)
        frame = uiframe.Frame(box(True, 0, scrolled(self.list)), self.page, self.list, width=250)
        self.fill_list()
        self.paint()
        self.wait_for("threads")
        self.read()
        return frame

    def read(self):
        def work():
            try:
                got, bad = oldthreads.look(), ""
            except Exception as e:      # said on the page, not a page that waits for ever
                got, bad = ([], []), str(e) or type(e).__name__
            GLib.idle_add(came, got, bad)

        def came(got, bad):
            same = self.threads is not None and [[(x["id"], x["open"], x["used"]) for x in them] for them in got] == \
                [[(x["id"], x["open"], x["used"]) for x in them] for them in (self.threads, self.plans)] and bad == self.trouble
            self.threads, self.plans = got
            self.trouble = bad
            self.picked &= {x["id"] for x in [*self.threads, *self.plans]}
            if self.sel not in (ALL, CLOCK) and not any(x["project"] == self.sel for x in [*self.threads, *self.plans]):
                self.sel = ALL
            self.fill_list()
            if not same and not self.reading and not self.doing:
                self.paint()
            self.ready("threads")
            return False
        threading.Thread(target=work, daemon=True).start()

    # ---- what's shown ----------------------------------------------------------------------------------
    def all(self):
        return (self.threads if self.what == "threads" else self.plans) or []

    def span(self):
        """(from, to) in epoch seconds, of the time that's chosen."""
        now, t = time.time(), self.time
        if isinstance(t, tuple):
            a, b = t
            return time.mktime(a.timetuple()), time.mktime((b + datetime.timedelta(days=1)).timetuple())
        if t == "today":
            return time.mktime(datetime.date.today().timetuple()), now + DAY
        if t.startswith("in"):
            return now - int(t[2:]) * DAY, now + DAY
        return 0, now - int(t[3:]) * DAY if t.startswith("out") else now + DAY

    def matching(self):
        """What the filters leave, of every project."""
        a, b = self.span()
        words = self.find.lower().split()
        them = [x for x in self.all() if a <= x["used"] < b and (not self.agent or x["harness"] == self.agent)
                and all(w in f"{x['title']} {x['asked']} {x['project']}".lower() for w in words)]
        return sorted(them, key=lambda x: {"new": -x["used"], "old": x["used"], "size": -x["size"]}[self.sort])

    def here(self):
        return [x for x in self.matching() if self.sel in (ALL, x["project"])]

    def fill_list(self):
        """The projects, the last used first; their numbers are what the filters leave."""
        projects = list(dict.fromkeys(x["project"] for x in sorted([*(self.threads or []), *self.plans], key=lambda x: -x["used"])))
        projects.sort(key=lambda p: p in (oldthreads.TMP, oldthreads.NOWHERE))      # those last
        if self.rows and projects == [k for k in self.rows if k not in (ALL, CLOCK)]:
            return self.numbers()       # the same rows: the keyboard stays on its own
        self.filling = True
        clear(self.list)
        self.rows = {}

        def add(key, glyph, name, n=None):
            row = self.rows[key] = uiframe.nav_row(glyph, name, n)
            row.key = key
            self.list.append(row)
        add(ALL, THREADS, "All projects", "")
        add(CLOCK, AUTO, "Automatic deletion")
        if projects:
            self.list.append(uiframe.nav_title("Projects"))
        for p in projects:
            add(p, FOLDER, p.rsplit("/", 1)[-1], "")
            self.rows[p].set_tooltip_text(p if "/" in p else None)
        self.numbers()
        self.list.select_row(self.rows[self.sel])
        self.filling = False

    def numbers(self):
        got = {}
        for x in self.matching():
            got[x["project"]] = got.get(x["project"], 0) + 1
        for key, row in self.rows.items():
            if key != CLOCK:
                n = got.get(key, 0) if key != ALL else sum(got.values())
                number = row.get_child().get_last_child()
                number.set_label(f"{n}")
                number.set_visible(bool(n))

    def go(self, key):
        if key == self.sel:     # the list says it again when it takes the keyboard: that's no change
            return
        self.sel = key
        self.picked.clear()
        self.paint()

    def show(self, key):
        self.list.select_row(self.rows[key])

    # ---- a project's page, and everybody's -------------------------------------------------------------
    def paint(self):
        old = self.page.get_first_child()
        at = old.scroller.get_vadjustment().get_value() if old and getattr(old, "key", None) == (self.sel, self.what) else 0
        clear(self.page)
        self.asking, self.reading = None, False
        new = self.auto() if self.sel == CLOCK else self.threads_page()
        new.key = (self.sel, self.what)
        self.page.append(new)
        if at:      # the same page again: where it was
            GLib.idle_add(lambda: new.scroller.get_vadjustment().set_value(at) or False)

    def threads_page(self):
        name = "All projects" if self.sel == ALL else self.sel.rsplit("/", 1)[-1]
        self.sum = uiframe.pill("", "quiet")
        kinds = uikit.segments([("threads", "Threads"), ("plans", "Plans")], self.what, self.turn_to)
        page = uiframe.stage(THREADS if self.sel == ALL else FOLDER, name, [kinds], after=[self.sum])

        def pick(field):
            def chosen(v):
                setattr(self, field, v)
                self.refilter()
            return chosen
        self.searching = uikit.search("Search", lambda t: t.strip() != self.find and (setattr(self, "find", t.strip()), self.refilter()))
        self.searching.set_text(self.find)
        self.searching.set_hexpand(True)
        self.when = uikit.Span(TIMES, self.time, pick("time"))
        filters = box(False, 8, self.when, dropdown([("", "Every agent"), *AGENTS.items()], self.agent, pick("agent")),
                      dropdown(SORTS, self.sort, pick("sort")), self.searching, classes=("th-filters",))
        page.insert_child_after(filters, page.head)
        self.body, self.bar = page.body, box(False, 8, classes=("th-bar",))
        page.append(self.bar)
        self.fill()
        return page

    def turn_to(self, what):
        if what != self.what:
            self.what = what
            self.picked.clear()
            self.numbers()
            self.fill()
            self.page.get_first_child().key = (self.sel, what)

    def refilter(self):
        self.picked.clear()     # never something you don't see any more
        self.numbers()
        self.fill()

    def fill(self):
        clear(self.body)
        self.checks = {}
        them = self.here()
        noun = self.what[:-1]
        self.sum.set_text(f"{count(len(them), noun)}, {weight(them)}" if them else "")
        self.sum.set_visible(bool(them))
        if self.threads is None:
            self.body.append(uikit.loading("Reading the threads"))
        elif self.trouble:
            self.body.append(uikit.failed(self.trouble, self.read, "The threads couldn't be read"))
        elif not them:
            filtered = self.time != "any" or self.agent or self.find
            self.body.append(uikit.empty(THREADS if noun == "thread" else PLAN, f"No {noun} like that" if filtered else f"No {noun}s here",
                                         "Codex and opencode keep a plan in its thread, not in a file" if noun == "plan" else None))
        elif self.sel != ALL:
            self.body.append(uiframe.card(self.table(them[:MOST])))
            if len(them) > MOST:
                self.body.append(label(f"{MOST} of {len(them)}: search or filter for the others", "setting-sub", xalign=0.5))
        else:
            by = {}
            for x in them:
                by.setdefault(x["project"], []).append(x)
            if self.sort == "size":
                by = dict(sorted(by.items(), key=lambda kv: -sum(x["size"] for x in kv[1])))
            for p, mine in by.items():
                more = [button(f"All {len(mine)}", lambda p=p: self.show(p), "small")] if len(mine) > FEW else []
                self.body.append(uiframe.section(p.rsplit("/", 1)[-1], Stays(f"{count(len(mine), noun)}, {weight(mine)}"), self.table(mine[:FEW], head=False), *more))
        self.paint_bar()

    def table(self, them, head=True):
        plans = self.what == "plans"
        rows = []
        for x in them:
            why = oldthreads.kept(x)
            check = Gtk.CheckButton(active=x["id"] in self.picked, sensitive=not why, valign=Gtk.Align.CENTER)
            check.update_property([Gtk.AccessibleProperty.LABEL], [f"Select {x['title']}"])
            check.connect("toggled", lambda c, i=x["id"]: self.pick(i, c.get_active()))
            self.checks[x["id"]] = check
            title = label(x["title"], ellipsize=True)
            title.set_tooltip_text("\n".join(filter(None, [
                x["title"], f"From the thread \u201c{x['asked']}\u201d" if plans and x["asked"] else "",
                f"First message: {x['asked']}" if not plans and x["asked"] and x["asked"] != x["title"] else "",
                x["path"].replace(lib.HOME, "~", 1) if plans else x["cwd"].replace(lib.HOME, "~", 1)])))
            name = box(False, 8, title)
            title.set_hexpand(not why)
            if why:
                state = uiframe.pill("Open" if why == "open" else "Just used", "green" if why == "open" else "quiet")
                state.set_tooltip_text((f"Open in agentmux as {x['open']}: close it there first" if x["open"] else "An agent has it open: close it first")
                                       if why == "open" else "Used in the last 10 minutes")
                name.append(state)
                name.append(Gtk.Box(hexpand=True))
            cells = [check, name, label(AGENTS.get(x["harness"], x["harness"]), "dim", ellipsize=True), label(ago(x["used"]), "dim"), label(human(x["size"]), "dim", xalign=1)]
            if plans:
                cells.append(button("Read", lambda x=x: self.read_plan(x), "small"))
            rows.append((None if why else x["id"], cells))
        columns = [("", 30, 0), ("Plan" if plans else "Thread", None, 0), ("Agent", 96, 0), ("Last used" if not plans else "Written", 112, 0), ("Size", 62, 1)]
        lst = uiframe.table(columns + ([("", 56, 0)] if plans else []), rows, lambda i: self.checks[i].set_active(not self.checks[i].get_active()))
        if not head:
            lst.remove(lst.get_first_child())
        return lst

    # ---- a plan, read ----------------------------------------------------------------------------------
    def read_plan(self, x):
        import agentchat
        try:
            with open(x["path"], errors="replace") as f:
                text = f.read()
        except OSError as e:
            return self.say(e.strerror or "It can't be read", "bad")
        gone = uikit.confirm("Delete", "Delete it?", lambda: self.delete([x]), "danger")
        gone.set_sensitive(not oldthreads.kept(x))
        clear(self.page)
        self.asking, self.reading = gone, True
        words = box(True, 0, *agentchat.markdown(text), classes=("chat-answer", "th-plan"))
        self.page.append(uiframe.stage(None, x["title"], [gone], words, back=self.paint))

    # ---- choosing, deleting ----------------------------------------------------------------------------
    def pick(self, i, on):
        if self.filling:
            return
        (self.picked.add if on else self.picked.discard)(i)
        self.paint_bar()

    def pick_all(self, on=True):
        self.picked = {x["id"] for x in self.here() if not oldthreads.kept(x)} if on else set()
        self.filling = True
        for i, c in self.checks.items():
            c.set_active(i in self.picked)
        self.filling = False
        self.paint_bar()

    def paint_bar(self):
        clear(self.bar)
        self.asking = None
        may = [x for x in self.here() if not oldthreads.kept(x)]
        mine = [x for x in may if x["id"] in self.picked]
        self.bar.set_visible(bool(may) or bool(self.doing))
        if self.doing:
            self.bar.append(label(f"Deleting {self.doing[0]} of {self.doing[1]}", "dim"))
            return
        said = label(f"{len(mine):,} selected, {weight(mine)}" if mine else "Open threads can't be selected" if len(may) < len(self.here()) else "", "dim")
        said.set_hexpand(True)
        self.bar.append(said)
        if mine:
            self.bar.append(button("Clear", lambda: self.pick_all(False), "flat"))
        if len(mine) < len(may):
            self.bar.append(button(f"Select all {len(may)}", self.pick_all, tooltip="Also those the page doesn't show (Ctrl+A)"))
        if mine:
            self.asking = uikit.confirm("Delete", f"Delete {len(mine)} for good?", lambda: self.delete(mine), "danger")
            self.bar.append(self.asking)

    def delete(self, them):
        if self.doing:
            return
        self.doing = (0, len(them))

        def step(n, of):
            self.doing = (n, of)
            if self.sel != CLOCK and self.bar.get_first_child():
                self.bar.get_first_child().set_text(f"Deleting {n} of {of}")
            return False

        def work():
            try:
                out, bad = oldthreads.delete(them, lambda n, of: GLib.idle_add(step, n, of)), ""
            except Exception as e:
                out, bad = {"gone": [], "kept": [], "bad": []}, str(e) or type(e).__name__
            GLib.idle_add(done, out, bad)

        def done(out, bad):
            self.doing = None
            self.picked.clear()
            gone = {x["id"] for x in out["gone"]}
            self.threads = [t for t in self.threads if t["id"] not in gone]
            self.plans = [p for p in self.plans if p["id"] not in gone]
            left = [f"{count(len(out['kept']), 'thread')} in use, kept"] if out["kept"] else []
            if out["bad"]:
                left.append(f"{len(out['bad'])} not deleted: {out['bad'][0][1]}")
            if bad:
                self.say(f"Nothing was deleted: {bad}", "bad", 8)
            else:
                self.say(". ".join([f"{len(gone)} deleted, {weight(out['gone'])} free", *left]), "bad" if out["bad"] else "ok", 8 if left else 4)
            self.paint()
            self.read()
            return False
        self.paint()
        threading.Thread(target=work, daemon=True).start()

    # ---- by itself -------------------------------------------------------------------------------------
    def auto(self):
        s = oldthreads.settings()
        cards = [self.rule(s, "threads", "Threads", "Delete old threads", "Not used for", "Counted from the last time a thread was used",
                           "Once a day, for good, on this PC only. Threads that are open stay, also those of a closed project; Claude's memories are never touched"),
                 self.rule(s, "plans", "Plans", "Delete old plans", "Not changed for", "Counted from the last change to the plan; reading it isn't one",
                           "Once a day, for good, on this PC only. A plan stays while its thread is open. Antigravity's also go with their thread")]
        if s["last"]:
            n, bad = s["last"]["count"], s["last"].get("bad")
            cards.append(uikit.group("Last run", setting_row(ago(s["last"]["at"]), Stays(
                (f"{n} deleted, {human(s['last']['size'])}" if n else "Nothing was old enough") + (f", {bad} couldn't be deleted" if bad else "")))))
        claude = oldthreads.claude_days()
        if claude < max(s[f"{w}_days"] if s[f"{w}_on"] else oldthreads.FOREVER for w in ("threads", "plans")) and os.path.isdir(oldthreads.CLAUDE):
            cards.append(uikit.group("Claude Code", setting_row(
                f"It deletes its own after {claude} days", Stays("Its threads and plans, open ones too, whatever is set above. Using a switch above stops that as well"),
                button("Stop that", self.stop_claude, tooltip="Sets cleanupPeriodDays to 10 years in Claude Code's settings, for all your accounts"))))
        on = [w for w in ("threads", "plans") if s[f"{w}_on"]]
        return uiframe.stage(AUTO, "Automatic deletion", [], *cards, after=[
            uiframe.pill("On" if len(on) == 2 else f"On for {on[0]}", "green") if on else uiframe.pill("Off", "quiet")])

    def rule(self, s, what, name, title, after, counted, about):
        """The switch of the threads, or of the plans, its time, and what that means now."""
        on, days = s[f"{what}_on"], s[f"{what}_days"]

        def put(v):
            try:
                oldthreads.save(**{f"{what}_days": v})
            except OSError as e:
                self.say(str(e), "bad", 6)
            self.paint()
        rows = [setting_row(title, about, switch(on, lambda v: self.turn(what, v))),
                setting_row(after, counted, dropdown(AFTER if days in dict(AFTER) else sorted([*AFTER, (days, f"{days} days")]), days, put))]
        if self.threads is not None and not self.trouble:
            old = oldthreads.old(self.threads if what == "threads" else self.plans, days)
            rows.append(setting_row("Old enough now", Stays((f"{count(len(old), what[:-1])}, {weight(old)}" + (". They go at the next daily run" if on else "")) if old else "None"),
                                    *([button("See them", lambda: self.see(days, what == "threads"))] if old else [])))
        return uikit.group(name, *rows)

    def see(self, days, threads):
        key = f"out{days}"
        if key in dict(TIMES):
            self.time = key
        else:
            self.time = (datetime.date.fromtimestamp(min(x["used"] for x in [*self.threads, *self.plans])), datetime.date.today() - datetime.timedelta(days=days + 1))
        self.what, self.agent, self.find = "threads" if threads else "plans", "", ""
        self.numbers()
        self.show(ALL)

    def turn(self, what, on):
        try:
            oldthreads.turn(what, on)
            self.say(f"On: old {what} go once a day" if on else f"Off: {what} aren't deleted by themselves")
        except (OSError, ValueError) as e:
            self.say(f"That didn't work: {e}", "bad", 8)
        GLib.idle_add(lambda: self.sel == CLOCK and self.paint() and False)

    def stop_claude(self):
        try:
            oldthreads.keep_claudes()
            self.say("Claude Code keeps its threads now")
        except (OSError, ValueError) as e:
            self.say(f"Claude Code's settings couldn't be changed: {e}", "bad", 8)
        self.paint()

    # ---- keys ------------------------------------------------------------------------------------------
    def key(self, keyval, state):
        if self.typing():
            return False
        if self.reading and keyval != Gdk.KEY_Delete:
            if keyval == Gdk.KEY_BackSpace or keyval == Gdk.KEY_Left and state & Gdk.ModifierType.ALT_MASK:
                self.paint()
                return True
            return False
        on_page = self.sel != CLOCK and self.threads is not None and not self.doing
        if keyval == Gdk.KEY_F5:
            self.read()
        elif not on_page:
            return False
        elif keyval == Gdk.KEY_Delete and self.asking:
            self.asking.emit("clicked")
        elif keyval == Gdk.KEY_a and state & Gdk.ModifierType.CONTROL_MASK:
            self.pick_all()
        elif keyval in (Gdk.KEY_t, Gdk.KEY_p):
            self.what = "threads" if keyval == Gdk.KEY_t else "plans"
            self.picked.clear()
            self.numbers()
            self.paint()
        elif keyval == Gdk.KEY_slash:
            self.searching.grab_focus()
        else:
            return False
        return True


def make():
    return Threads()


if __name__ == "__main__":
    run(make(), "panels.threads", (1080, 700))
