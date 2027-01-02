#!/usr/bin/env panel
# browsergui.py — the Browser panel (GTK 4): the agents' two browser tools, seen and controlled. Super + Ctrl + Shift + B;
# running it again closes it.
#
#   Now              your Chrome: who uses it, what it did last; stop it, see its tab. The hidden browsers that threads have
#                    open: close one, when they close by themselves
#   Sites            each site agents used: ask first, allowed or blocked, and (its arrow) what they may do there without asking
#   Activity         what was done in your Chrome and in the hidden browsers, as it happens (30 days: ~/.local/state/my-chrome)
#   keys             ↑↓ page   s stop all   / search the activity   Esc close
#
# What's allowed here is the user's own list (sites.json); each step is decided in mychrome/host.py with rules.py. It follows
# host.py's changes over its socket; only the hidden browsers are looked for on a timer, while Now shows.
import copy, datetime, json, os, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(HERE, "..", "agentmux"), os.path.join(HERE, "..", "mychrome")]
from gtkkit import Gdk, Gio, GLib, Gtk, Stays, View, box, button, clear, dropdown, hypr_socket, label, run, setting_row, switch
import folds, uiframe, uikit
import host, rules, state

CHROME, WORK, SITES, LOG = "\uf268", "\uf245", "\uf0ac", "\uf1da"
PAGES = [("now", WORK, "Now"), ("sites", SITES, "Sites"), ("log", LOG, "Activity")]
HOW = [("", "Ask first"), ("always", "Allowed"), ("blocked", "Blocked")]
IDLE = [(5, "5 minutes"), (15, "15 minutes"), (30, "30 minutes"), (60, "An hour"), (0, "Never")]
SAID = {"no": ("No", "red"), "yes": ("Allowed", "green"), "once": ("Once", "green"), "session": ("This session", "green"),
        "always": ("Always", "green"), "repeat": ("For 10 minutes", "green")}
KINDS = [("save", "Save changes", "Buttons that say Save"),
         ("upload", "Upload pictures, videos and sound", "Other files, and hidden ones, are still asked about"),
         ("post", "Post, send and share", "Others see it: posts, messages, comments, forms, applications"),
         ("delete", "Delete things", "It can't always be undone. An account, a profile or a whole project is still asked about")]
MOST = 200      # rows of the activity shown at once


def clock(at):
    return time.strftime("%H:%M", time.localtime(at))


def line(title, sub=None, *controls):
    """A row about a thing (a tab, a site, a browser): a setting's row, but its lines are cut where they don't fit. Every
    page is groups of rows like these: the heading above its card, words on the buttons, no icons."""
    row = uikit.item(None, title, Stays(sub) if sub else None, *controls)
    row.add_css_class("setting")
    name = row.get_first_child().get_first_child()
    name.remove_css_class("bold")
    name.add_css_class("setting-title")
    return row


def day_name(day):
    ago = (datetime.date.today() - datetime.date.fromisoformat(day)).days
    return {0: "Today", 1: "Yesterday"}.get(ago) or datetime.date.fromisoformat(day).strftime("%a %-d %b")


class Browser(View):
    title = "Browser"
    icon = CHROME
    framed = False
    interval = 0
    css = ".stage-head { min-height: 32px; }"      # as with a button in it: the title stays where it is from page to page
    hints = [("↑↓", "page"), ("s", "stop all"), ("/", "search"), ("Esc", "close")]

    def __init__(self):
        super().__init__()
        self.now, self.raw, self.known = None, None, False      # host.py's state; whether it's known yet
        self.sel, self.over, self.timer, self.ending, self.again, self.mon = "now", threading.Event(), 0, 0, 0, None
        self.day, self.agent, self.only, self.find = None, "", "", ""
        self.at = None                          # the site whose steps are shown
        self.open, self.turned = None, 0        # the hidden browsers, once read; which reading is the latest

    def build(self):
        self.list = uiframe.nav_list()
        self.rows = {}
        for key, glyph, name in PAGES:
            row = self.rows[key] = uiframe.nav_row(glyph, name)
            row.key = key
            self.list.append(row)
        self.list.connect("row-selected", lambda _l, row: row and self.show(row.key))
        self.page = box(True, 0)
        self.page.set_hexpand(True)
        frame = uiframe.Frame(self.list, self.page, self.list, width=210)
        self.list.select_row(self.rows[self.sel])
        self.list.connect("unrealize", lambda *_: self.leave())
        self.wait_for("chrome", "hidden")
        self.follow()
        return frame

    def follow(self):
        threading.Thread(target=state.follow, args=(lambda now: GLib.idle_add(self.came, now), self.over), daemon=True).start()

    def leave(self):
        self.over.set()
        self.rest()

    def came(self, now):
        if self.over.is_set() or (self.known and now == self.raw):
            return False
        self.raw = copy.deepcopy(now)
        for s in (now or {}).get("sessions", []):      # when, not how long: nothing has to count down
            for g in s.get("grants", []):
                g["until"] = time.time() + g["left"]
        self.now, self.known = now, True
        if self.sel in ("now", "sites") and not self.typing():
            self.paint()
        self.ready("chrome")
        return False

    def sessions(self):
        return (self.now or {}).get("sessions", [])

    # ---- pages -----------------------------------------------------------------------------------------
    def show(self, key):
        self.rest()
        self.sel = key
        if key == "now":
            self.look()
            self.timer = GLib.timeout_add_seconds(5, self.look)
        if key == "log":
            os.makedirs(host.STATE, mode=0o700, exist_ok=True)
            self.mon = Gio.File.new_for_path(host.STATE).monitor_directory(Gio.FileMonitorFlags.NONE, None)
            self.mon.connect("changed", self.written)
        self.paint()

    def rest(self):
        if self.mon:
            self.mon.cancel()
            self.mon = None
        for t in ("timer", "ending", "again"):
            if getattr(self, t):
                GLib.source_remove(getattr(self, t))
                setattr(self, t, 0)

    def paint(self):
        old = self.page.get_first_child()
        at = old.scroller.get_vadjustment().get_value() if old and getattr(old, "key", None) == self.sel else 0
        clear(self.page)
        new = {"now": self.current, "sites": self.sites, "log": self.log}[self.sel]()
        new.key = self.sel
        self.page.append(new)
        if at:      # the same page again: where it was
            GLib.idle_add(lambda: new.scroller.get_vadjustment().set_value(at) or False)

    def do(self, fn, said=None):
        """Something for host.py or a file: off the main thread, then the page again."""
        def go():
            try:
                out, bad = fn(), None
            except (OSError, ValueError) as e:
                out, bad = None, str(e)
            if isinstance(out, dict) and out.get("error"):
                bad = out["error"]
            GLib.idle_add(done, bad)

        def done(bad):
            if bad:
                self.say(bad, "bad", 6)
            elif said:
                self.say(said)
            if not self.over.is_set():
                self.paint()
            return False
        threading.Thread(target=go, daemon=True).start()

    # ---- now -------------------------------------------------------------------------------------------
    def current(self):
        on, them = state.is_on(), self.sessions()
        pill = uiframe.pill("Off", "quiet") if not on else uiframe.pill("Connected", "green") if self.now \
            else uiframe.pill("Not connected", "amber") if self.known else None
        yours = [setting_row("Agents can use your Chrome", Stays("With your logins. They ask you before using a new site"), *([pill] if pill else []), switch(on, self.turn)),
                 *self.connection()]
        if on and self.now and not them:
            yours.append(line("No agent is using it", "One that does shows here, with its tabs"))
        ends = [g["until"] for s in them for g in s.get("grants", []) if g["until"] > time.time()]
        ends += [r["until"] for s in them for r in state.refusals(s)]
        if self.ending:
            GLib.source_remove(self.ending)
        self.ending = GLib.timeout_add(int((min(ends) - time.time()) * 1000) + 500, self.ended) if ends else 0
        stop = [button("Stop all", self.stop_all, "danger", tooltip="Stop every agent in your Chrome (s)")] if any(not s["stopped"] and s["tabs"] for s in them) else []
        return uiframe.stage(WORK, "Now", stop, uikit.group("Your Chrome", *yours), *map(self.one, them), self.hidden())

    def ended(self):
        self.ending = 0
        if self.sel == "now":
            self.paint()
        return False

    def connection(self):
        _, packed = state.packed()
        if not self.now:
            return [setting_row("Not connected", Stays(state.why_not()))] if self.known else []
        if packed and self.now["version"] != packed:
            return [setting_row("An update is waiting", Stays(f"Chrome has {self.now['version']} of Desktop Companion, {packed} is ready. "
                                "It comes by itself, or press Update in chrome://extensions"))]
        return []

    def refused(self, s):
        """What you said No to, and until when this agent can't ask for it again."""
        if not s.get("refused"):
            return []
        them = state.refusals(s)
        about = ", ".join(r["about"] for r in them)
        until = f"until {clock(max(r['until'] for r in them))}" if them else "for 10 minutes"
        return [line(f"You said No to {about}" if about else "You said No", f"{s['agent']} can't ask again {until}",
                     button("Let it ask", lambda: self.do(lambda: state.tell("ask-again", session=s.get("id")), f"{s['agent']} can ask again")))]

    def one(self, s):
        """An agent: what it has open and did last, then (set in) its tabs, what you refused it and what it needn't ask."""
        sid, last, pages = s.get("id"), s.get("last"), sorted(s.get("pages", []), key=lambda p: p["tab"] != s.get("current"))
        end = button("Stop", lambda: self.do(lambda: state.tell("stop", session=sid), f"{s['agent']} stopped"), "danger",
                     tooltip="It lets go of its tabs, and has to ask you before it goes on")
        what = "You stopped it" if s["stopped"] else f"Using {len(pages)} tab{'s' * (len(pages) > 1)}" if pages else "No tab open"
        head = line(what, f"Last step at {clock(last['time'])}: {state.words(last)}" if last else "Nothing done yet",
                    *([end] if sid and not s["stopped"] else []))
        rows = []
        for p in pages:
            now = [uiframe.pill("Current tab", "quiet")] if len(pages) > 1 and p["tab"] == s.get("current") else []
            row = line(p["title"] or "A page", rules.shown(rules.site(p["url"])) or p["url"], *now, button("Go to tab", lambda t=p["tab"]: self.reveal(t)))
            row.set_tooltip_text(p["url"] or None)
            rows.append(row)
        rows += self.refused(s)
        for g in s.get("grants", []):
            if g["until"] > time.time():
                rows.append(line(f"Doesn't ask for: {g['what']}", f"On {rules.shown(g['site'])}, until {clock(g['until'])}",
                                 button("Ask me again", lambda g=g: self.do(lambda: state.tell("end", session=sid, grant=g["id"])))))
        for w in rows:
            w.get_first_child().set_margin_start(20)
        return uikit.group(f"{s['agent']}{' in ' + s['project'] if s['project'] else ''}", head, *rows)

    def turn(self, on):
        self.do(lambda: state.turn(on), "Agents can ask to use your Chrome" if on else "Off: no agent can use your Chrome")

    def stop_all(self):
        self.do(lambda: state.tell("stop"), "All agents stopped")

    def reveal(self, tab):
        """In front of its window, and the workspace that's on."""
        def go():
            out = state.tell("reveal", tab=tab)
            if not out or out.get("error"):
                return out or {"error": "Chrome isn't connected"}
            GLib.idle_add(self.to_chrome)
        self.do(go)

    def to_chrome(self):
        """The window whose title is that tab's comes first; Chrome has set it by now, or any Chrome window does."""
        try:
            them = [c for c in json.loads(hypr_socket("j/clients")) if c["class"] == "google-chrome"]
        except (OSError, ValueError, TypeError):
            return False
        if them:
            c = min(them, key=lambda c: c["focusHistoryID"])
            hypr_socket(f'dispatch hl.dsp.focus({{ window = "address:{c["address"]}" }})')
            self.close()
        return False

    # ---- sites -----------------------------------------------------------------------------------------
    def sites(self):
        """One list: the sites you decided about first, then those agents used lately."""
        free, mine = host.load_free(), host.load_sites()
        now = {}        # site -> the sessions that have your yes
        for s in self.sessions():
            for site in s.get("sites", []):
                now.setdefault(site, []).append(s)
        chosen = sorted({*mine["always"], *mine["blocked"], *(s for s, g in free.items() if g)})
        them = [s for s in dict.fromkeys([*chosen, *now, *state.used()]) if s in mine["blocked"] or not rules.blocked(s, **mine)]
        rows = [w for s in them for w in self.about(s, mine, free.get(s, []), now.get(s, []))]
        ever = setting_row("Never allowed", Stays("Banks, password managers and payment sites"))
        ever.set_tooltip_text("Every site with \u201cbank\u201d in its name, " + ", ".join(sorted(rules.BLOCKED)))
        return uiframe.stage(SITES, "Sites", [], self.adding(),
                             uikit.group("Your sites", *(rows or [line("No site yet", "The ones agents use come here by themselves")])),
                             uikit.group("On every site", ever, setting_row("Always asked", Stays("Paying, signing out, deleting an account or a whole project"))))

    def about(self, site, mine, free, now):
        """A site's row and, while it's open, what may be done there without asking."""
        how = next((k for k in ("blocked", "always") if site in mine[k]), "")
        pick = dropdown(HOW, how, lambda v: self.put(site, v or None))
        if how == "blocked":
            return [line(rules.shown(site), None, pick)]
        said = ["Doesn't ask to " + ", ".join(free)] if free else []
        if now and not how:
            said.append(f"Allowed for {', '.join(s['agent'] for s in now)} until its session ends")
        again = [button("Ask again", lambda: self.do(lambda: [state.tell("forget", session=s["id"], site=site) for s in now] and None, f"{rules.shown(site)} is asked about again"))] \
            if now and not how else []
        on = self.at == site
        more = Gtk.Button(child=folds.caret(f"site:{site}", on), css_classes=["flat"], tooltip_text="What agents may do there without asking")
        row = line(rules.shown(site), " \u00b7 ".join(said) or None, *again, pick, more)

        def turn(*_):
            self.at = None if on else site
            folds.fold(row, self.paint, f"site:{site}")
        more.connect("clicked", turn)
        steps = [setting_row(name, note, switch(k in free, lambda v, k=k: self.allow(site, k, v))) for k, name, note in KINDS] if on else []
        for w in steps:
            w.get_first_child().set_margin_start(20)
        return [row, *steps]

    def allow(self, site, kind, on):
        name = next(n for k, n, _ in KINDS if k == kind)
        self.do(lambda: host.set_free(site, [kind], on), f"{name}: {'not asked' if on else 'asked'} on {rules.shown(site)}")

    def adding(self):
        name = Gtk.Entry(placeholder_text="github.com", hexpand=True)

        def put(where):
            if name.get_text().strip():
                self.put(name.get_text().strip(), where)
        name.connect("activate", lambda *_: self.say("Allow it always, or block it?"))
        return uikit.group("Add a site", box(False, 8, name, button("Allow", lambda: put("always"), tooltip="Every agent may use it without asking. Risky steps on it are still asked about"),
                                button("Block", lambda: put("blocked"), "danger", tooltip="No agent may use it, nor ask"), classes=("setting",)))

    def put(self, site, where):
        name = rules.shown(site)
        self.do(lambda: state.put_site(site, where) and None, {"always": f"{name}: allowed for every agent", "blocked": f"{name}: blocked", None: f"{name}: asked about first"}[where])

    def written(self, *_):
        """A step was logged: shown with those that come right after it."""
        if not self.again:
            self.again = GLib.timeout_add(400, self.newer)

    def newer(self):
        self.again, days = 0, state.days()
        if self.seen_days != days or self.whose(state.entries(self.day)) != self.whose(self.all):      # a day, or an agent, to choose
            if self.day == (self.seen_days or [None])[0]:
                self.day = None      # (the newest stays the newest)
            if not self.typing():
                self.paint()
                return False
        self.all = state.entries(self.day or days[0])
        self.fill()
        return False

    @staticmethod
    def whose(entries):
        return sorted({f"{e.get('agent')} in {e.get('project')}" for e in entries})

    # ---- activity --------------------------------------------------------------------------------------
    def log(self):
        days = self.seen_days = state.days()
        if not days:
            return uiframe.stage(LOG, "Activity", [], uikit.empty(LOG, "Nothing yet", Stays("What agents do in your Chrome and in their hidden browsers is kept here for 30 days")))
        if self.day not in days:
            self.day = days[0]
        self.all = state.entries(self.day)
        who = self.whose(self.all)
        self.agent = self.agent if self.agent in who else ""

        def pick(name):
            def go(v):
                setattr(self, name, v)
                self.paint() if name == "day" else self.fill()
            return go
        search = self.searching = uikit.search("Search, or a site", lambda t: (setattr(self, "find", t.strip().lower()), self.fill()))
        search.set_text(self.find)
        search.set_hexpand(True)
        which = dropdown([("", "Every browser"), ("yours", "Your Chrome"), ("hidden", "Hidden browsers"), ("asked", "Asked you")], self.only, pick("only"))
        self.table = box(True, 10)
        page = uiframe.stage(LOG, "Activity", [button("Open folder", lambda: subprocess.Popen(["xdg-open", host.STATE], start_new_session=True),
                                                      tooltip="The log's files")],
                             box(False, 8, dropdown([(d, day_name(d)) for d in days], self.day, pick("day")),
                                 *([dropdown([("", "Every agent"), *((w, w) for w in who)], self.agent, pick("agent"))] if len(who) > 1 else []), which, search),
                             self.table)
        self.fill()
        return page

    def fill(self):
        them = []
        for e in self.all:
            if (self.agent and f"{e.get('agent')} in {e.get('project')}" != self.agent) \
                    or (self.only == "asked" and not e.get("asked")) or (self.only in ("yours", "hidden") and self.only != e.get("browser", "yours")):
                continue
            what = state.words(e)
            if self.find and self.find not in f"{what} {e.get('site') or e.get('about') or ''} {' '.join(e.get('files') or [])}".lower():
                continue
            them.append((e, what))
        rows = []
        for e, what in them[:MOST]:
            text = label(what, ellipsize=True)
            text.set_tooltip_text("\n".join([what, *(e.get("files") or []), *([e["url"]] if e.get("url") else [])]))
            answer = SAID.get(e.get("answer")) or ((e["by"].capitalize(), "quiet") if e.get("by") else None)
            place = label(rules.shown(e.get("site")) or (e.get("about") if e.get("asked") != "resume" else "") or "", "dim", ellipsize=True)
            # (the pill in a box: a cell is as wide as its column)
            rows.append((None, [e.get("at", "")[:5], text, place, label("Hidden" if e.get("browser") else "Yours", "dim"), box(False, 0, uiframe.pill(*answer)) if answer else ""]))
        clear(self.table)
        if not rows:
            self.table.append(uikit.empty(LOG, "Nothing like that on this day"))
            return
        self.table.append(uiframe.card(uiframe.table([("At", 46, 0), ("What", None, 0), ("Site", 130, 0), ("Browser", 60, 0), ("You said", 104, 0)], rows)))
        if len(them) > MOST:
            self.table.append(label(f"The newest {MOST} of {len(them)}: search or filter for the others", "setting-sub", xalign=0.5))

    # ---- hidden browsers -------------------------------------------------------------------------------
    def look(self):
        """Which are open, off the main thread; again every 5 s while Now shows."""
        self.turned += 1
        mark = self.turned

        def go():
            them = state.hidden()
            names = {}
            if any(b["pane"] for b in them):
                import lib
                names = {t["pane"]: lib.thread_title(t) or t["name"] for t in lib.threads()}
            for b in them:
                b["thread"] = names.get(b["pane"], "")
            GLib.idle_add(read, them)

        def read(them):
            if mark == self.turned and self.sel == "now" and not self.over.is_set():
                # only what's shown: a new picture for the same thing would close an open menu
                same = self.open is not None and [(b["pid"], round(b["memory"] / 2e7)) for b in them] == [(b["pid"], round(b["memory"] / 2e7)) for b in self.open]
                self.open = them
                if not same:
                    self.paint()
                self.ready("hidden")
            return False
        threading.Thread(target=go, daemon=True).start()
        return True

    def hidden(self):
        now, them = state.hidden_settings(), self.open
        idle = int(now["idle"])
        rows = [line(b["thread"] or os.path.basename(b["project"]) or b["project"],
                     f"{os.path.basename(b['project']) + ' · ' if b['thread'] else ''}{'open' if b['thread'] else 'Open'} since {clock(b['since'])} · {b['memory'] / 1e6:,.0f} MB",
                     uikit.confirm("Close", "Close it?", lambda b=b: self.shut(b), "danger")) for b in them or []]
        if not rows:
            rows = [line("No hidden browser open" if them is not None else "Looking\u2026", "Agents test pages in one. It never sees your logins or tabs")]
        return uikit.group("Hidden browsers", *rows,
                           setting_row("Close when unused for", "The thread's next call opens a new, empty one. For browsers opened from now on",
                                       dropdown(IDLE if idle in dict(IDLE) else [(idle, f"{idle} minutes"), *IDLE], idle, lambda v: state.set_hidden(idle=v))),
                           setting_row("Show the window", "To watch an agent click around. For browsers opened from now on", switch(now["show"], lambda on: state.set_hidden(show=on))))

    def shut(self, b):
        def go():
            state.close_hidden(b)
            time.sleep(1)      # its Chrome goes with it
            GLib.idle_add(lambda: self.sel == "now" and self.look() and False)
        self.do(go, "Closed. Its next call opens a new one")

    # ---- keys ------------------------------------------------------------------------------------------
    def key(self, keyval, _state):
        if self.typing():
            return False
        if keyval == Gdk.KEY_s and any(not s["stopped"] and s["tabs"] for s in self.sessions()):
            self.stop_all()
        elif keyval == Gdk.KEY_slash:
            self.list.select_row(self.rows["log"])
            if state.days():
                self.searching.grab_focus()
        else:
            return False
        return True


def make():
    return Browser()


if __name__ == "__main__":
    run(make(), "panels.browser", (940, 660))
