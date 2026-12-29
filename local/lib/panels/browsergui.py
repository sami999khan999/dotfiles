#!/usr/bin/env panel
# browsergui.py — the Browser panel (GTK 4): the agents' two browser tools, seen and controlled. Super + Ctrl + Shift + B;
# running it again closes it.
#
#   At work          who uses your Chrome now, what it did last, what it may do without asking; stop it, see its tab
#   Permissions      what agents may do on a site without asking: save, upload, post, delete
#   Sites            the ones always allowed, the ones blocked, the ones allowed until a session ends
#   Activity         what was done in your Chrome (30 days: ~/.local/state/my-chrome)
#   Hidden browser   the Chromes of their own that threads have open; close one, when they stop by themselves
#   keys             ↑↓ page   s stop all   / search the activity   Esc close
#
# What's allowed here is the user's own list (sites.json); each step is decided in mychrome/host.py with rules.py. It follows
# host.py's changes over its socket; only the hidden browsers are looked for on a timer, while their page shows.
import copy, datetime, json, os, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(HERE, "..", "agentmux"), os.path.join(HERE, "..", "mychrome")]
from gtkkit import Gdk, GLib, Gtk, Stays, View, box, button, clear, dropdown, hypr_socket, label, run, setting_row, switch
import uiframe, uikit
import host, rules, state

CHROME, WORK, SITES, LOG, GHOST = "\uf268", "\uf245", "\uf0ac", "\uf1da", "\uf21b"
MAY = "\uf084"
PAGES = [("work", WORK, "At work"), ("may", MAY, "Permissions"), ("sites", SITES, "Sites"), ("log", LOG, "Activity"), ("hidden", GHOST, "Hidden browser")]
IDLE = [(5, "5 minutes"), (15, "15 minutes"), (30, "30 minutes"), (60, "an hour"), (0, "never")]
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
        self.sel, self.over, self.timer, self.ending = "work", threading.Event(), 0, 0
        self.day, self.agent, self.site, self.only, self.find = None, "", "", False, ""
        self.at = None                          # the site Permissions shows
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
        if self.sel in ("work", "sites", "may") and not self.typing():
            self.paint()
        return False

    def sessions(self):
        return (self.now or {}).get("sessions", [])

    # ---- pages -----------------------------------------------------------------------------------------
    def show(self, key):
        self.rest()
        self.sel = key
        if key == "hidden":
            self.look()
            self.timer = GLib.timeout_add_seconds(5, self.look)
        self.paint()

    def rest(self):
        for t in ("timer", "ending"):
            if getattr(self, t):
                GLib.source_remove(getattr(self, t))
                setattr(self, t, 0)

    def paint(self):
        old = self.page.get_first_child()
        at = old.scroller.get_vadjustment().get_value() if old and getattr(old, "key", None) == self.sel else 0
        clear(self.page)
        new = {"work": self.work, "may": self.may, "sites": self.sites, "log": self.log, "hidden": self.hidden}[self.sel]()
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

    # ---- at work ---------------------------------------------------------------------------------------
    def work(self):
        on, them = state.is_on(), self.sessions()
        pill = uiframe.pill("Off", "quiet") if not on else uiframe.pill("Connected", "green") if self.now \
            else uiframe.pill("Not connected", "amber") if self.known else uiframe.pill("…", "quiet")
        stop = button("Stop all", self.stop_all, "danger", tooltip="Stop every agent in your Chrome (s)")
        stop.set_sensitive(any(not s["stopped"] and s["tabs"] for s in them))
        cards = [uikit.group("Your Chrome", setting_row("Agents may use it", "Off: no agent can, until you switch it on again, also after a restart. "
                                                        "They still ask you for each site", switch(on, self.turn)), *self.connection(), *self.refused(them))]
        for s in them:
            cards.append(self.one(s))
        if not them and self.known:
            cards.append(uikit.empty(CHROME, "No agent is using your Chrome", Stays("Ask one to \u201cuse my Chrome to \u2026\u201d") if on and self.now else None))
        ends = [g["until"] for s in them for g in s.get("grants", []) if g["until"] > time.time()]
        if self.ending:
            GLib.source_remove(self.ending)
        self.ending = GLib.timeout_add(int((min(ends) - time.time()) * 1000) + 500, self.ended) if ends else 0
        return uiframe.stage(CHROME, "At work", [stop], *cards, after=[pill])

    def ended(self):
        self.ending = 0
        if self.sel == "work":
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

    def refused(self, them):
        if not any(s.get("refused") for s in them):
            return []
        return [setting_row("You said No", Stays("An agent can't ask for the same thing again for 10 minutes"),
                            button("Let them ask", lambda: self.do(lambda: state.tell("ask-again"), "They can ask again")))]

    def one(self, s):
        sid, last = s.get("id"), s.get("last")
        end = button("Stop", lambda: self.do(lambda: state.tell("stop", session=sid), f"{s['agent']} stopped"), "danger",
                     tooltip="It lets go of its tabs, and has to ask you before it goes on")
        end.set_sensitive(bool(sid) and not s["stopped"])
        rows = [line(state.words(last) if last else "Nothing done yet", f"Last step, at {clock(last['time'])}" if last else None,
                     *([uiframe.pill("Stopped", "red")] if s["stopped"] else []), end)]
        pages = sorted(s.get("pages", []), key=lambda p: p["tab"] != s.get("current"))
        for p in pages:
            now = [uiframe.pill("Working here", "quiet")] if len(pages) > 1 and p["tab"] == s.get("current") else []
            rows.append(line(p["title"] or "A page", p["url"], *now, button("Go to tab", lambda t=p["tab"]: self.reveal(t))))
        for g in s.get("grants", []):
            if g["until"] > time.time():
                rows.append(line(g["what"], f"Without asking on {g['site']} until {clock(g['until'])}",
                                 button("Ask again", lambda g=g: self.do(lambda: state.tell("end", session=sid, grant=g["id"])))))
        return uikit.group(f"{s['agent']}{' in ' + s['project'] if s['project'] else ''}", *rows)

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

    # ---- permissions -----------------------------------------------------------------------------------
    def may(self):
        free, mine = host.load_free(), host.load_sites()
        them = dict.fromkeys([*(x for s in self.sessions() for x in s.get("sites", [])), *state.used(), *free, *mine["always"]])
        them = [s for s in them if not rules.blocked(s, **mine)]
        if not them:
            return uiframe.stage(MAY, "Permissions", [], uikit.empty(MAY, "No site yet", Stays("Once an agent has used a site, you choose here what it may do there without asking")))
        if self.at not in them:
            self.at = them[0]
        now, site = free.get(self.at, []), self.at

        def go(s):
            self.at = s
            self.paint()
        rows = [setting_row(name, Stays(note), switch(k in now, lambda on, k=k: self.allow(site, k, on))) for k, name, note in KINDS]
        rows.append(setting_row("Always asked", Stays("Paying, signing out, deleting an account or a whole project, Yes / OK / Confirm, "
                                                      "and what can't be read from the page")))
        cards = [uikit.group(f"Without asking on {site}", *rows)]
        others = [(s, g) for s, g in sorted(free.items()) if g and s != site]
        if others:
            cards.append(uikit.group("Other sites", *(line(s, ", ".join(n for k, n, _ in KINDS if k in g), button("Change", lambda s=s: go(s))) for s, g in others)))
        return uiframe.stage(MAY, "Permissions", [dropdown([(s, s) for s in them], self.at, go, search=len(them) > 7)], *cards)

    def allow(self, site, kind, on):
        name = next(n for k, n, _ in KINDS if k == kind)
        self.do(lambda: host.set_free(site, [kind], on), f"{name}: {'not asked' if on else 'asked'} on {site}")

    # ---- sites -----------------------------------------------------------------------------------------
    def sites(self):
        mine = host.load_sites()
        cards = [self.adding()]

        for title, where, note, none in (("Always allowed", "always", "Ask about it again", "No site: each is asked about"),
                                         ("Blocked by you", "blocked", "Not blocked any more", "No site")):
            cards.append(uikit.group(title, *([line(s, None, button("Remove", lambda s=s: self.put(s, None), tooltip=note)) for s in mine[where]] or [line(none)])))
        some = [(s, site) for s in self.sessions() for site in s.get("sites", [])]
        if some:
            cards.append(uikit.group("Allowed until a session ends", *(
                line(site, f"{s['agent']} in {s['project']}",
                     button("Remove", lambda s=s, site=site: self.do(lambda: state.tell("forget", session=s["id"], site=site), f"{site} is asked about again"),
                            tooltip="Ask about it again")) for s, site in some)))
        cards.append(uikit.group("Always blocked", setting_row("Every site with \u201cbank\u201d in its name", None),
                                 setting_row("Password managers and payments", Stays(", ".join(sorted(rules.BLOCKED))))))
        return uiframe.stage(SITES, "Sites", [], *cards)

    def adding(self):
        name = Gtk.Entry(placeholder_text="github.com", hexpand=True)

        def put(where):
            if name.get_text().strip():
                self.put(name.get_text().strip(), where)
        name.connect("activate", lambda *_: self.say("Allow it always, or block it?"))
        return uikit.group("Add a site", box(False, 8, name, button("Always allow", lambda: put("always"), tooltip="Every agent may use it without asking. Risky steps on it are still asked about"),
                                button("Block", lambda: put("blocked"), "danger", tooltip="No agent may use it, nor ask"), classes=("setting",)))

    def put(self, site, where):
        self.do(lambda: state.put_site(site, where) and None, {"always": "Allowed for every agent", "blocked": "Blocked", None: "Taken off the list"}[where])

    # ---- activity --------------------------------------------------------------------------------------
    def log(self):
        days = state.days()
        if not days:
            return uiframe.stage(LOG, "Activity", [], uikit.empty(LOG, "Nothing yet", Stays("What agents do in your Chrome is kept here for 30 days")))
        if self.day not in days:
            self.day = days[0]
        self.all = state.entries(self.day)
        who = sorted({f"{e.get('agent')} in {e.get('project')}" for e in self.all})
        where = sorted({e["site"] for e in self.all if e.get("site")})
        self.agent = self.agent if self.agent in who else ""
        self.site = self.site if self.site in where else ""

        def pick(name):
            def go(v):
                setattr(self, name, v)
                self.paint() if name == "day" else self.fill()
            return go
        search = self.searching = uikit.search("Search", lambda t: (setattr(self, "find", t.strip().lower()), self.fill()))
        search.set_text(self.find)
        search.set_hexpand(True)
        asked = Gtk.ToggleButton(label="Only what you were asked", active=self.only)
        asked.connect("toggled", lambda b: (setattr(self, "only", b.get_active()), self.fill()))
        self.table = box(True, 10)
        page = uiframe.stage(LOG, "Activity", [button("Open folder", lambda: subprocess.Popen(["xdg-open", host.STATE], start_new_session=True),
                                                      tooltip="The log's files")],
                             box(False, 8, dropdown([(d, day_name(d)) for d in days], self.day, pick("day")),
                                 dropdown([("", "Every agent"), *((w, w) for w in who)], self.agent, pick("agent")),
                                 dropdown([("", "Every site"), *((w, w) for w in where)], self.site, pick("site"))),
                             box(False, 8, search, asked), self.table)
        self.fill()
        return page

    def fill(self):
        clear(self.table)
        them = []
        for e in self.all:
            if (self.agent and f"{e.get('agent')} in {e.get('project')}" != self.agent) or (self.site and e.get("site", e.get("about")) != self.site) \
                    or (self.only and not e.get("asked")):
                continue
            what = state.words(e)
            if self.find and self.find not in f"{what} {e.get('site') or ''} {' '.join(e.get('files') or [])}".lower():
                continue
            them.append((e, what))
        rows = []
        for e, what in them[:MOST]:
            text = label(what, ellipsize=True)
            text.set_tooltip_text("\n".join([what, *(e.get("files") or []), *([e["url"]] if e.get("url") else [])]))
            answer = SAID.get(e.get("answer")) or ((e["by"].capitalize(), "quiet") if e.get("by") else None)
            place = label(e.get("site") or (e.get("about") if e.get("asked") != "resume" else "") or "", "dim", ellipsize=True)
            # (the pill in a box: a cell is as wide as its column)
            rows.append((None, [e.get("at", "")[:5], text, place, box(False, 0, uiframe.pill(*answer)) if answer else ""]))
        if not rows:
            self.table.append(uikit.empty(LOG, "Nothing like that on this day"))
            return
        self.table.append(uiframe.card(uiframe.table([("At", 46, 0), ("What", None, 0), ("Site", 150, 0), ("You said", 120, 0)], rows)))
        if len(them) > MOST:
            self.table.append(label(f"The newest {MOST} of {len(them)}: search or filter for the others", "setting-sub", xalign=0.5))

    # ---- hidden browsers -------------------------------------------------------------------------------
    def look(self):
        """Which are open, off the main thread; again every 5 s while this page shows."""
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
            if mark == self.turned and self.sel == "hidden" and not self.over.is_set():
                # only what's shown: a new picture for the same thing would close an open menu
                same = self.open is not None and [(b["pid"], round(b["memory"] / 5e6)) for b in them] == [(b["pid"], round(b["memory"] / 5e6)) for b in self.open]
                self.open = them
                if not same:
                    self.paint()
            return False
        threading.Thread(target=go, daemon=True).start()
        return True

    def hidden(self):
        now, them = state.hidden_settings(), self.open
        idle = int(now["idle"])
        rows = [setting_row("Stop it after", "Without a call for this long its Chrome closes; the thread's next call opens a new, empty one. "
                            "For browsers opened from now on", dropdown(IDLE if idle in dict(IDLE) else [(idle, f"{idle} minutes"), *IDLE], idle, lambda v: state.set_hidden(idle=v))),
                setting_row("Show its window", "To watch an agent click around. For browsers opened from now on", switch(now["show"], lambda on: state.set_hidden(show=on)))]
        cards = [uikit.group("A thread's own browser", *rows)]
        if them is None:
            cards.append(uikit.loading("Looking"))
        elif not them:
            cards.append(uikit.empty(GHOST, "None is open", Stays("An agent opens one when it tests a page. It never sees your logins or tabs")))
        else:
            cards.append(uikit.group("Open now", *(
                line(b["thread"] or os.path.basename(b["project"]) or b["project"],
                     f"{os.path.basename(b['project']) + ' · ' if b['thread'] else ''}{'since' if b['thread'] else 'Since'} {clock(b['since'])} · {b['memory'] / 1e6:,.0f} MB",
                     uikit.confirm("Close", "Close it?", lambda b=b: self.shut(b), "danger")) for b in them)))
        return uiframe.stage(GHOST, "Hidden browser", [], *cards)

    def shut(self, b):
        def go():
            state.close_hidden(b)
            time.sleep(1)      # its Chrome goes with it
            GLib.idle_add(lambda: self.sel == "hidden" and self.look() and False)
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
