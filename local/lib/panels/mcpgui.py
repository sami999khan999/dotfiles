#!/usr/bin/env panel
# mcpgui.py — the MCP panel (GTK 4): the tool servers every agent has, in one place (local/lib/mcphub), and under them each
# agent, with what it has besides (Claude Code's for each of its accounts), to look at. Super + Ctrl + X;
# running it again closes it. What's changed here is in the threads already open too, at their next step.
#
#   Add       paste an address, a command, a `claude mcp add …` line or JSON; or take one over that an agent has by itself
#   A server  on / off, its tools on / off (each costs tokens), in which projects, its keys, signing in, how it runs
#   keys      ↑↓ select   n add   Space on / off   r read its tools again   Esc close
#
# Nothing here calls a model. A server is started to read its tools when it's added and on "Read again", never by itself.
import os, subprocess, sys, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(HERE, "..", "agentmux"), os.path.join(HERE, "..", "mcphub")]
from gtkkit import Gdk, GLib, Gtk, Stays, View, WrapLayout, box, button, clear, dropdown, label, run, scrolled, setting_row, switch
import uiframe, uikit
import found, hublib, oauth, upstream
import agentlogos, agentstats, lib

ADD, CHECK, AGAIN, SIGN, SERVER, SITE = "\uf067", "\uf00c", "\uf021", "\uf084", "\uf233", "\uf0ac"
AGENT = "\U000f06a9"
CLAUDE_AI = "https://claude.ai/plugins/yours"
IDLE = [(5, "5 minutes"), (15, "15 minutes"), (60, "an hour"), (0, "never")]


def many(n, what):
    return f"{n:,} {what}{'' if n == 1 else 's'}"


class Pairs(Gtk.Box):
    """Keys (environment) or headers: a name and a hidden value a line, an empty one at the end."""
    def __init__(self, values, name, value):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.hints, self.lines = (name, value), []
        for k, v in values.items():
            self.line(k, v)
        self.line()

    def line(self, k="", v=""):
        key, secret = Gtk.Entry(text=k, placeholder_text=self.hints[0], width_chars=22), uikit.password(self.hints[1])
        secret.set_text(v)
        secret.set_hexpand(True)
        pair = (key, secret)
        self.lines.append(pair)
        self.append(box(False, 8, key, secret))
        key.connect("changed", lambda *_: pair is self.lines[-1] and key.get_text() and self.line())

    def values(self):
        return {k.get_text().strip(): v.get_text().strip() for k, v in self.lines if k.get_text().strip()}


class Mcp(View):
    title = "MCP servers"
    icon = SERVER
    framed = False
    interval = 0
    hints = [("↑↓", "select"), ("n", "add"), ("Space", "on / off"), ("r", "read again"), ("Esc", "close")]
    css = """
    .mcp-dot { font-size: 8pt; color: #565f89; }
    .mcp-dot.on { color: #9ece6a; }
    .mcp-dot.bad { color: #e0af68; }
    .mcp-from { color: #a9b1d6; }
    .mcp-tools > .setting { padding-top: 6px; padding-bottom: 6px; }
    """

    def __init__(self):
        super().__init__()
        self.sel, self.trouble, self.work, self.stop = None, {}, {}, None   # server -> why it doesn't work; -> what's being done
        self.elsewhere = None   # what the agents have by themselves, once read
        self.chats = None       # what each Claude account's newest chat had, once read (found.chats)
        self.adding = None      # the form's servers
        self.unsigned = False   # those not signed in are shown
        self.who = lib.default_account("claude")   # the Claude account looked at

    def build(self):
        self.list = uiframe.nav_list()
        self.list.connect("row-selected", lambda _l, row: row and not self.filling and self.show(row.key))
        add = button("Add a server", lambda: self.show(None), icon=ADD)
        add.set_margin_end(12)
        side = box(True, 8, scrolled(self.list), add)
        self.page = box(True, 0)
        self.page.set_hexpand(True)
        self.filling = False
        frame = uiframe.Frame(side, self.page, self.list, width=250)
        first = hublib.servers()
        self.show(first[0]["id"] if first else None)
        threading.Thread(target=lambda: GLib.idle_add(self.others_read, found.agents(), found.chats()), daemon=True).start()
        return frame

    # ---- the list --------------------------------------------------------------------------------------
    def fill(self):
        self.filling = True
        clear(self.list)
        self.list.append(uiframe.nav_title("Every agent"))
        for s in hublib.servers():
            dot = label("\u25cf", "mcp-dot", *(["bad"] if self.ill(s) else ["on"] if s["on"] else []))
            row = uiframe.nav_row(dot, s["name"], len(hublib.listed(s["id"]).get("tools", [])) - len(s["off"]) if s["on"] else "off")
            row.key = s["id"]
            self.list.append(row)
            if s["id"] == self.sel:
                self.list.select_row(row)
        self.list.append(uiframe.nav_title("Each agent"))
        shared = sum(s["on"] for s in hublib.servers())
        for h, name in lib.installed_harnesses():
            has = self.of(h)
            row = uiframe.nav_row(agentlogos.agent(h, 16) or AGENT, name.partition(" (")[0], None if has is None else shared + sum(len(has[k]) for k in ("connected", "own", "with")))
            row.key = ("agent", h)
            self.list.append(row)
            if row.key == self.sel:
                self.list.select_row(row)
        if self.sel is None:
            self.list.unselect_all()
        self.filling = False

    def ill(self, s):
        return self.trouble.get(s["id"]) or not hublib.listed(s["id"])

    def show(self, sid):
        self.sel = sid
        self.fill()
        s = sid and hublib.server(sid)
        clear(self.page)
        self.page.append(self.agent(sid[1]) if isinstance(sid, tuple) else self.server(s) if s else self.form())

    # ---- one agent: what it has besides the servers here ---------------------------------------------------
    def of(self, h):
        """{"own": from its settings [(server, places)], "connected": the account's connectors, "with": what comes with Claude Code and
        its plugins, "waiting": those that want a sign-in, "at": when its chat said so (None: none has)}, or None: not read yet.
        Claude Code's are the account's that's looked at; the other agents' accounts share one settings file."""
        if self.elsewhere is None:
            return None
        name = lib.HARNESSES[h][0].partition(" (")[0]
        folder = lib.account_dir("claude", self.who) if h == "claude" and self.who != "main" else None
        own = [(s, places) for s, places in self.elsewhere if any(where == name and (how[1].get("CLAUDE_CONFIG_DIR") if h == "claude" else None) == folder
                                                                  for where, how in places)]
        at, has, waiting = self.chats.get(self.who, (None, [], [])) if h == "claude" else (None, [], [])
        known = {n.lower().replace("-", " ") for n in [*(s["name"] for s, _p in own), *(s["name"] for s in hublib.servers())]}   # (an older chat had them by itself)
        return {"own": own, "at": at, "connected": [agentstats.named(n) for n in has if n.startswith("claude_ai_")], "waiting": sorted(map(agentstats.named, waiting)),
                "with": sorted(n for n in (agentstats.named(n) for n in has if not n.startswith("claude_ai_")) if n.lower().replace("-", " ") not in known)}

    def look_at(self, account):
        self.who = account
        self.show(self.sel)

    @staticmethod
    def source(title, about, what, *right):
        """A line of an agent's card: where these come from, their names (a widget, or a list of them), what can be done."""
        name = label(title, "mcp-from")
        name.set_size_request(104, -1)
        name.set_tooltip_text(about)
        if isinstance(what, list):
            names, what = what, Gtk.Box(layout_manager=WrapLayout(6, 6))
            for n in names:
                what.append(uiframe.pill(n, "quiet"))
        what.set_hexpand(True)
        for w in (name, what, *right):
            w.set_valign(Gtk.Align.CENTER)
        return box(False, 16, name, what, *right, classes=("setting",))

    def agent(self, h):
        name, has, claude = lib.HARNESSES[h][0].partition(" (")[0], self.of(h), h == "claude"
        accounts, picks = lib.accounts("claude") if claude else [], []
        if len(accounts) > 1:
            picks = [dropdown([(a, "\t".join(filter(None, [lib.account_label("claude", a), lib.account_login("claude", a).get("email")]))) for a in accounts],
                              self.who, self.look_at)]
        lines = []
        if has and claude:
            site = button("Manage", lambda: subprocess.Popen(["xdg-open", CLAUDE_AI], start_new_session=True), "flat", icon=SITE,
                          tooltip="Connect or disconnect them on claude.ai. It opens as the account your Chrome is signed in with")
            if has["at"]:
                at = time.localtime(has["at"])
                when = time.strftime("%H:%M", at) if time.time() - has["at"] < 43200 else f"{at.tm_mday} {time.strftime('%b', at)}"
                lines.append(self.source("claude.ai", f"This account's own, connected on claude.ai. As its newest chat had them, {when}", has["connected"] or label("None", "dim"), site))
            else:
                lines.append(self.source("claude.ai", "", label("Not known until its next chat", "dim"), site))
        if has:
            if has["with"]:
                lines.append(self.source("Built in", "They come with Claude Code and its plugins", has["with"]))
            for s, places in has["own"]:
                lines.append(self.own(s, places))
            every = [s["name"] for s in hublib.servers() if s["on"]]
            if every:
                lines.append(self.source("Every agent", "The servers at the top of the list", every))
            if has["waiting"]:
                def flip():
                    self.unsigned = not self.unsigned
                    self.show(self.sel)
                lines.append(self.source("Not signed in", "They have no tools until you sign in, with /mcp in a chat",
                                         has["waiting"] if self.unsigned else label(many(len(has["waiting"]), "server"), "dim"),
                                         button("Hide" if self.unsigned else "Show", flip, "flat")))
        card = uikit.loading("Reading what it has") if has is None else box(True, 0, *lines, classes=("card", "group")) if lines else \
            uikit.empty(AGENT, "No servers", Stays("Add one, and every agent has it"))
        return uiframe.stage(agentlogos.agent(h, 20) or AGENT, name, picks, card)

    def own(self, s, places):
        """One from the agent's own settings, to take over."""
        where = os.path.basename(s["projects"][0]) if s["projects"] else ""
        what = [s["name"] + (f" \u00b7 only in {where}" if where else "")]
        if self.here(s):
            twice = uiframe.pill("Twice", "amber")
            twice.set_tooltip_text("Every agent has it too, so its tools are there twice")
            return self.source("Own settings", "Added to this agent by itself", what, twice)
        return self.source("Own settings", "Added to this agent by itself", what, self.mover(s, places))

    @staticmethod
    def here(s):
        """The panel has the same one: moved, it would be here twice."""
        return any((h["url"], h["command"]) == (s["url"], s["command"]) for h in hublib.servers())

    def mover(self, s, places):
        return button("Move here", lambda: self.move(s, places), "flat", tooltip="Every agent gets it from here, and it's taken out of that agent's own settings")

    # ---- one server ------------------------------------------------------------------------------------
    def server(self, s):
        sid, got, bad, doing = s["id"], hublib.listed(s["id"]), self.trouble.get(s["id"]), self.work.get(s["id"])
        tools = sorted(got.get("tools", []), key=lambda t: t["name"])
        state = uiframe.pill(doing, "accent") if doing else uiframe.pill("Needs a sign-in" if isinstance(bad, upstream.SignIn) else "Not working", "amber") if bad \
            else uiframe.pill("On", "green") if s["on"] else uiframe.pill("Off", "quiet")
        again = button("", lambda: self.read(s), "flat", icon=AGAIN, tooltip="Read its tools again (r)")
        again.set_sensitive(not doing)
        cards = []
        if bad and not doing:
            fix = button("Sign in", lambda: self.sign_in(s), "primary", icon=SIGN) if isinstance(bad, upstream.SignIn) else button("Try again", lambda: self.read(s))
            fix.set_valign(Gtk.Align.CENTER)
            why = label("It wants you to sign in. That opens its page in your browser, once for all agents." if isinstance(bad, upstream.SignIn) else str(bad), wrap=True)
            why.set_hexpand(True)
            why.set_selectable(True)
            cards.append(uiframe.card(box(False, 12, why, fix)))
        elif doing and self.stop:
            wait = label("If it needs a sign-in, its page opens in your browser", wrap=True)
            wait.set_hexpand(True)
            cards.append(uiframe.card(box(False, 12, wait, button("Stop", self.stop.set))))
        if tools:
            names, whole = hublib.tokens(sid, s["off"])
            cards.append(uiframe.stats([("Tools", f"{len(tools) - len(s['off'])}", f"of {len(tools)}" if s["off"] else "all of them on"),
                                        ("In each thread", f"~{names:,}", "tokens, names only"),
                                        ("All of it", f"~{whole:,}", "tokens, if loaded whole")]))
        where = [uiframe.pill(os.path.basename(p) or p) for p in s["projects"]]
        for w, p in zip(where, s["projects"]):
            w.set_tooltip_text(p.replace(hublib.HOME, "~", 1))
        rows = [setting_row("Projects", "Only threads in these get its tools: fewer tokens in the others", *where, self.projects(s))]
        if s["kind"] == "stdio":
            rows += [setting_row("One for all threads", "One process instead of one for each thread that uses it: less memory, but the threads share what it remembers "
                                 "(a login, an open page)", switch(s["shared"], lambda on: self.change(s, shared=on))),
                     setting_row("Stop it after", "Minutes without a call. It starts again at the next one", dropdown(IDLE, s["idle"], lambda v: self.change(s, idle=v)))]
        # here, not at the end: that's under all of its tools
        rows.append(setting_row("Remove this server", Stays("Every agent loses it, and its keys and sign-in go too. The switch at the top only turns it off"),
                                uikit.confirm("Remove", "Sure?", lambda: self.remove(s), "danger")))
        cards.append(uikit.group("Where and how", *rows))
        cards.append(self.connection(s))
        if tools:
            cards.append(self.tools(s, tools))
        return uiframe.stage(SITE if s["kind"] == "http" else SERVER, s["name"], [again, switch(s["on"], lambda on: self.change(s, on=on))], *cards, after=[state])

    def projects(self, s):
        options = [(p, lib.project_name(p)) for p in lib.projects()]
        options += [(p, os.path.basename(p)) for p in s["projects"] if p not in dict(options)]

        def pick(p):
            now = s["projects"]
            self.change(s, projects=[] if p == "" else [x for x in now if x != p] if p in now else [*now, p] if p else now)
        return dropdown([(None, "Change" if s["projects"] else "Every project"), *([("", "Every project")] if s["projects"] else []),
                         *((p, f"Not {n}" if p in s["projects"] else f"{'Also' if s['projects'] else 'Only'} {n}") for p, n in options)], None, pick)

    def connection(self, s):
        what = s["url"] if s["kind"] == "http" else " ".join(s["command"])
        address = Gtk.Entry(text=what, hexpand=True)
        name = Gtk.Entry(text=s["name"])
        pairs = Pairs(s["headers"], "Header", "Value") if s["kind"] == "http" else Pairs(s["env"], "KEY", "Value")
        first = uikit.field("Address" if s["kind"] == "http" else "Command", address)

        def keep():
            try:
                new = found.parse(address.get_text())[0]
            except ValueError as e:
                return first.error(str(e))
            if new["kind"] != s["kind"]:
                return first.error("Add it as a new server")
            s.update(name=name.get_text().strip() or s["name"], url=new["url"], command=new["command"], **{"headers" if s["kind"] == "http" else "env": pairs.values()})
            hublib.save(s)
            self.read(s)
        return uiframe.section("Connection", None, box(True, 12, first, uikit.beside(uikit.field("Name", name)), uikit.field(
            "Headers" if s["kind"] == "http" else "Keys", pairs, "Kept on this PC, only yours to read; never in your dotfiles")), button("Save and try", keep))

    def tools(self, s, tools):
        def flip(name, on):
            off = [n for n in s["off"] if n != name] + ([] if on else [name])
            self.change(s, quiet=True, off=off)
        rows = box(True, 0, classes=("card", "group", "mcp-tools"))

        def paint(text=""):
            clear(rows)
            for t in tools:
                if all(w in (t["name"] + (t.get("description") or "")).lower() for w in text.lower().split()):
                    row = setting_row(t["name"], (t.get("description") or "").strip()[:600], switch(t["name"] not in s["off"], lambda on, n=t["name"]: flip(n, on)))
                    rows.append(row)
            rows.set_visible(rows.get_first_child() is not None)
        paint()
        everything = button("All off" if len(s["off"]) < len(tools) else "All on", lambda: self.change(s, off=[t["name"] for t in tools] if len(s["off"]) < len(tools) else []), "flat")
        name = label("Tools", "rule-title")
        name.set_hexpand(True)
        head = box(False, 8, name, *([uikit.search("Find a tool", paint)] if len(tools) > 8 else []), everything)
        return box(True, 8, head, rows)

    def change(self, s, quiet=False, **what):
        s.update(what)
        hublib.save(s)
        if quiet:   # (the page stays: another switch may be next)
            self.fill()
        else:
            self.show(s["id"])

    def remove(self, s):
        hublib.remove(s["id"])
        self.trouble.pop(s["id"], None)
        left = hublib.servers()
        self.show(left[0]["id"] if left else None)
        self.say(f"{s['name']} is removed from every agent")

    # ---- the work: in a thread, a server may take a while ------------------------------------------------
    def job(self, sid, words, fn, done):
        """fn() -> (what it gave, None) or (None, why not), then done(that) here."""
        if self.work.get(sid):
            return
        self.work[sid] = words

        def go():
            try:
                r = fn(), None
            except Exception as e:
                r = None, e if str(e) else type(e).__name__
            GLib.idle_add(over, r)

        def over(r):
            self.work.pop(sid, None)
            self.stop = None
            done(*r)
            return False
        threading.Thread(target=go, daemon=True).start()

    def read(self, s, sign=False):
        def go():
            if sign:
                header = getattr(self.trouble.get(s["id"]), "header", "")
                oauth.sign_in(s["id"], s["url"], header, stop=stop)
            hublib.keep(s["id"], *upstream.read(s))

        def done(_r, why):
            if why:
                self.trouble[s["id"]] = why
            else:
                self.trouble.pop(s["id"], None)
                self.say(f"{s['name']}: {many(len(hublib.listed(s['id'])['tools']), 'tool')}")
            if self.sel == s["id"]:
                self.show(s["id"])
            else:
                self.fill()
        stop = self.stop = threading.Event() if sign else None
        self.job(s["id"], "Signing in" if sign else "Reading its tools", go, done)
        self.show(s["id"])

    def sign_in(self, s):
        self.read(s, sign=True)

    # ---- adding ------------------------------------------------------------------------------------------
    def form(self):
        self.paste = uikit.text_area("", "https://…   or   npx -y …   or   claude mcp add …   or   { \"mcpServers\": … }", lines=3, most=10)
        self.asked = box(True, 14)
        self.first = uikit.field("What its page tells you to use", self.paste, "Its address, its command, a line for Claude Code or Codex, or the JSON for any agent")
        self.go = button("Add", self.add, "primary", icon=ADD)
        self.go.set_sensitive(False)
        self.adding = []
        self.paste.buffer.connect("changed", lambda *_: self.pasted())
        self.others = box(True, 0)
        page = uiframe.stage(ADD, "Add a server", [self.go], uikit.part(self.first), self.asked, self.others)
        self.others_shown()
        GLib.idle_add(lambda: self.paste.view.grab_focus() and False)
        return page

    def pasted(self):
        """The names and keys of what's in the box, to look over before it's added."""
        clear(self.asked)
        try:
            self.adding = [(s, None, None) for s in found.parse(self.paste.text())]
        except ValueError:
            self.adding = []
        self.go.set_sensitive(bool(self.adding))
        for n, (s, *_x) in enumerate(self.adding):
            name = Gtk.Entry(text=s["name"])
            web = s["kind"] == "http"
            pairs = Pairs(s["headers"] if web else s["env"], "Header" if web else "KEY", "Value")
            what = uikit.readonly(s["url"] if web else " ".join(s["command"]))
            self.asked.append(uikit.part(uikit.beside(uikit.field("Name", name), uikit.field("Address" if web else "It runs", what)),
                                         uikit.field("Headers" if web else "Keys", pairs, "Only if its page asks for them. If it needs a sign-in, that comes by itself" if web
                                                     else "Only if its page asks for them. Kept on this PC, only yours to read", optional=True)))
            self.adding[n] = (s, name, pairs)

    def add(self):
        if not self.adding:
            try:
                found.parse(self.paste.text())
            except ValueError as e:
                self.first.error(str(e))
            return
        new = []
        for s, name, pairs in self.adding:
            s["name"] = name.get_text().strip() or s["name"]
            s["headers" if s["kind"] == "http" else "env"] = pairs.values()
            new.append(self.put(s))
        for s in new:
            self.read(s)
        self.show(new[0]["id"])

    @staticmethod
    def put(s):
        s["id"] = hublib.new_id(s["name"])
        hublib.save(s)
        return s

    def others_read(self, them, chats):
        self.elsewhere, self.chats = them, chats
        if isinstance(self.sel, tuple):
            self.show(self.sel)
        else:
            self.fill()
        if self.sel is None:
            self.others_shown()
        return False

    def other(self, s, places):
        words = " and ".join(sorted({w for w, _how in places})) + (f", in {os.path.basename(s['projects'][0])}" if s["projects"] else "")
        if self.here(s):
            return setting_row(s["name"], Stays(f"{words}. Every agent has it too, so its tools are there twice"))
        return setting_row(s["name"], Stays(words), self.mover(s, places))

    def others_shown(self):
        clear(self.others)
        if self.elsewhere:
            self.others.append(uikit.group("Only one agent has these", *(self.other(s, places) for s, places in self.elsewhere)))

    def move(self, s, places):
        """Here first, and only once it works out of the agents' own settings; if it doesn't, all as it was."""
        first = next(e for e in self.elsewhere if e[0] is s)
        self.elsewhere = [e for e in self.elsewhere if e[0] is not s]
        self.put(s)

        def go():
            try:
                hublib.keep(s["id"], *upstream.read(s))
            except upstream.SignIn as e:   # (the agents keep their sign-ins for themselves)
                oauth.sign_in(s["id"], s["url"], e.header, stop=stop)
                hublib.keep(s["id"], *upstream.read(s))
            return found.take_out(places)

        def done(bad, why):
            if why:
                hublib.remove(s["id"])
                self.elsewhere.append(first)
                self.sel = None if self.sel == s["id"] else self.sel
                self.say(f"{s['name']} stays where it was: {why}", "bad", 8)
            elif bad:
                self.say(f"{s['name']} is here, but couldn't be taken out of {' and '.join(sorted(set(bad)))}", "bad", 8)
            else:
                self.say(f"{s['name']} is for every agent now")
            self.show(self.sel)
        stop = self.stop = threading.Event() if s["kind"] == "http" else None
        self.job(s["id"], "Moving it here", go, done)
        self.show(s["id"])

    # ---- keys --------------------------------------------------------------------------------------------
    def key(self, keyval, state):
        if self.typing():
            return False
        s = self.sel and hublib.server(self.sel)
        if keyval == Gdk.KEY_n:
            self.show(None)
        elif keyval == Gdk.KEY_r and s:
            self.read(s)
        elif keyval == Gdk.KEY_space and s and not isinstance(self.window.get_focus(), (Gtk.Button, Gtk.Switch)):
            self.change(s, on=not s["on"])
        else:
            return False
        return True


def make():
    return Mcp()


if __name__ == "__main__":
    run(make(), "panels.mcp", (940, 660))
