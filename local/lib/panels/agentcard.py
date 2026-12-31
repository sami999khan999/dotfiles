# agentcard.py — the card at the chat's top right in the agentmux app (agentsgui.py), after T3 Code's: the thread's
# folder in VS Code, its branch (a click: the others, to switch to or make), Commit, and what isn't committed yet. Then
# what it used and uses: the browser, MCP servers, agents it started, its context, CPU and memory (activity()).
#
#   look(folder)               what git says about it, for the card (a thread: a few git commands)
#   Card(app)                  the card; paint(facts) fills it. In its place while the chat has the room for both, else
#                              in a menu under the header's button
#   branch_menu(app, anchor)   the branches; app.switch(name, how) does it. In a folder of several repos: a part
#                              for each; (…, repo): that one's first
#   switch(root, name, how)    git switch, which refuses rather than lose a change. (ok, what to say, files in the way)
import os, re, subprocess, time

from gtkkit import GLib, Gtk, box, button, clear, icon, label, scrolled
import agentchat, agentstats, lib, plans, themelib

WIDE = 264              # the card's width
ASIDE = WIDE + 14 + 12  # what the chat makes way for: the card, its margin, a gap
NEW_FILES, NEW_BYTES = 200, 1 << 20   # untracked files whose lines are counted, and how large one may be


# ---- git -------------------------------------------------------------------------------------------------
def root_of(folder):
    """The checkout a folder is in ("" if none): threads in the same one share its files and its branch."""
    at = os.path.realpath(folder or "/")
    while at != "/":
        if os.path.exists(os.path.join(at, ".git")):
            return at
        at = os.path.dirname(at)
    return ""


def roots_of(folder):
    """The checkouts a thread in that folder works in: the one it's in, else those directly inside it."""
    root = root_of(folder)
    return [root] if root else lib.nested_repos(folder)


def known(folder):
    """What can be said of a folder without asking git, until look() has (files None: not known yet)."""
    one = lambda root: {"root": root, "branch": lib.git_branch(root, whole=True), "files": None, "adds": 0, "dels": 0, "ahead": 0}
    root = root_of(folder)
    return {"folder": folder, **(one(root) if root else together([one(r) for r in lib.nested_repos(folder)]))}


def together(repos):
    """The facts of a folder that isn't a repo: those of each one inside it, and their sum. No root: nothing is done to them all."""
    if not repos:
        return {"root": ""}
    return {"root": "", "repos": repos, "branch": lib.repos_text([r["root"] for r in repos], whole=True),
            "files": None if any(r["files"] is None for r in repos) else sum(r["files"] for r in repos),
            **{k: sum(r[k] for r in repos) for k in ("adds", "dels", "ahead")}}


def log_of(root):
    """The file git adds a line to at each commit and switch: followed, so the card is right whoever did it."""
    git = os.path.join(root, ".git")
    try:
        if os.path.isfile(git):
            git = os.path.join(root, open(git).read().split(":", 1)[1].strip())
    except (OSError, IndexError):
        return ""
    return os.path.join(git, "logs", "HEAD")


def branch_of(root):
    """The branch's whole name (a commit's short one when on none)."""
    rc, name = lib.git(root, "symbolic-ref", "-q", "--short", "HEAD")
    return name if rc == 0 else lib.git(root, "rev-parse", "--short", "HEAD")[1]


def look(folder):
    root = root_of(folder)
    return {"folder": folder, **(look_at(root) if root else together([look_at(r) for r in lib.nested_repos(folder)]))}


def look_at(root):
    files = adds = dels = 0
    rc, out = lib.git(root, "diff", "--numstat", "-M", "HEAD", "--")
    if rc:   # no commit yet
        rc, out = lib.git(root, "diff", "--numstat", "--cached", "--")
    for line in out.splitlines() if rc == 0 else []:
        a, d = line.split("\t")[:2]
        files, adds, dels = files + 1, adds + (int(a) if a.isdigit() else 0), dels + (int(d) if d.isdigit() else 0)
    rc, out = lib.git(root, "ls-files", "-z", "--others", "--exclude-standard")
    new = [f for f in out.split("\0") if f] if rc == 0 else []
    for f in new[:NEW_FILES]:
        path = os.path.join(root, f)
        try:
            if os.path.isfile(path) and os.path.getsize(path) <= NEW_BYTES:
                with open(path, "rb") as fh:
                    data = fh.read()
                adds += 0 if b"\0" in data[:8000] else data.count(b"\n") + (data[-1:] not in (b"", b"\n"))
        except OSError:
            pass
    rc, ahead = lib.git(root, "rev-list", "--count", "@{u}..HEAD")
    return {"root": root, "branch": branch_of(root), "files": files + len(new), "adds": adds, "dels": dels,
            "ahead": int(ahead) if rc == 0 and ahead.isdigit() else 0}


def branches(root):
    """[(name, how, where)], newest first: how "here", "local", "remote" (only on a remote: where is its whole name) or
    "elsewhere" (open in another worktree: where is its folder)."""
    rc, out = lib.git(root, "for-each-ref", "--sort=-committerdate", "--format=%(refname)%09%(worktreepath)", "refs/heads", "refs/remotes")
    now, mine, theirs = branch_of(root), [], []
    for line in out.splitlines() if rc == 0 else []:
        ref, _, tree = line.partition("\t")
        if ref.startswith("refs/heads/"):
            name = ref[11:]
            mine.append((name, "here" if name == now else "elsewhere" if tree else "local", tree))
        else:
            remote, _, name = ref[13:].partition("/")
            if name and name != "HEAD":
                theirs.append((name, "remote", f"{remote}/{name}"))
    have = {n for n, *_ in mine}
    out = mine
    for b in theirs:
        if b[0] not in have:
            have.add(b[0])
            out.append(b)
    return sorted(out, key=lambda b: b[1] != "here")


def switch(root, name, how, where=""):
    if how == "new" and lib.git(root, "check-ref-format", "--branch", name)[0]:
        return False, f"\u201c{name}\u201d can't be a branch's name", []
    args = {"new": ["-c", name], "remote": ["--track", "-c", name, where]}.get(how, [name])
    try:
        r = subprocess.run(["git", "-C", root, "switch", *args], capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, env={**os.environ, "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"})
    except (OSError, subprocess.SubprocessError):
        return False, "git didn't finish: look at the folder before going on", []
    if r.returncode == 0:
        return True, f"Now on {name}", []
    if "would be overwritten" in r.stderr or "would lose" in r.stderr:
        return False, "", re.findall(r"^\t(.+)$", r.stderr, re.M)
    said = [re.sub(r"^(fatal|error): ", "", l) for l in r.stderr.splitlines() if l.startswith(("fatal:", "error:"))]
    return False, (said or ["git couldn't switch"])[0], []


# ---- the card --------------------------------------------------------------------------------------------
def slot(glyph, size):
    """An icon in a place of one width (a font's are as wide as they're drawn)."""
    w = icon(glyph, size=size)
    w.set_size_request(size, -1)
    w.set_halign(Gtk.Align.CENTER)
    at = box(False, 0, w)
    at.set_size_request(size + (4 if isinstance(w, Gtk.Label) and themelib.style() == themelib.TERMINAL else 0), -1)
    w.set_hexpand(True)
    at.set_hexpand(False)
    return at


def counts(into, facts):
    """+ and - lines into a box."""
    clear(into)
    for sign, key in (("+", "adds"), ("\u2212", "dels")):
        if facts.get(key):
            into.append(label(f"{sign}{facts[key]:,}".replace(",", "\u2009"), f"am-{key}"))
    into.set_visible(bool(into.get_first_child()))


def tokens(n):
    return f"{n / 1e6:.1f}M".replace(".0M", "M") if n >= 999_500 else f"{n / 1000:.0f}k" if n >= 1000 else str(n)


def size(n):
    return f"{n / 1e9:.1f} GB" if n >= 999.5e6 else f"{n / 1e6:.0f} MB"


SAID = {"approved": "Approved", "changes": "Sent back"}   # what became of a plan; else it waits for you
FEW = 5            # branches a repo shows beside others, until "more" or a search
PLANS_HIGH = 200   # px of the card its plans take at most, then they scroll
REPOS_HIGH = 260   # and its repos, when the folder holds several


class Card(Gtk.Box):
    """The rows: a glyph, words, what there is to say at the right."""

    def __init__(self, app, hide=None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["am-info"])
        self.set_size_request(WIDE, -1)
        code, self.code, _ = self.row("\ue70c", "Open in VS Code", app.open_code, "The thread's folder there")
        top = box(False, 2, code)
        code.set_hexpand(True)
        if hide:
            top.append(button("", hide, "flat", "am-info-hide", tooltip="Minimize to the header", icon="\uf068"))
        self.append(top)
        self.line = box(False, 0, classes=("am-info-line",))
        self.append(self.line)
        self.branch, self.on, more = self.row("\ue725", "", lambda: branch_menu(app, self.branch), "Switch to another branch, or make one")
        more.append(icon("\uf078", "am-caret", size=11))
        self.commit, _, self.ahead = self.row("\uf417", "Commit & push", app.commit, "Opens Commit on this folder")
        self.changes, self.what, self.nums = self.row("\uf440", "Changes", app.uncommitted, "What isn't committed yet")
        for w in (self.branch, self.commit, self.changes):
            self.append(w)
        self.repos, self.repo_rows = box(True, 0), {}   # a folder of several repos: each one's rows, by its root
        self.repo_room = scrolled(self.repos, vexpand=False)
        self.repo_room.set_propagate_natural_height(True)
        self.repo_room.set_max_content_height(REPOS_HIGH)
        self.repo_room.set_visible(False)
        self.append(self.repo_room)
        self.leave = lambda: None   # called when one of those opens a window
        self.app, self.rows, self.shown = app, [], None   # the thread's plans, each the row of its versions; what's drawn of them
        self.plan, self.plan_said, self.plan_state = self.row("\uf15c", "Plan", self.open_plans, "The plans of this thread")
        self.plan.set_visible(False)
        self.append(self.plan)
        self.list = box(True, 0, classes=("am-info-plans",))
        room = scrolled(self.list, vexpand=False)
        room.set_propagate_natural_height(True)
        room.set_max_content_height(PLANS_HIGH)
        self.slide = agentchat.Slide(room)
        self.append(self.slide)
        self.open = bool(lib.read_state().get("app_plans_open"))
        self.versions = set()   # the plans (by their first version) whose versions are shown
        self.used, self.now = box(False, 0, classes=("am-info-line",)), None   # the line over what it used; what activity() drew
        self.web, _, self.web_said = self.row("\U000f059f", "Browser", lambda: app.panel("browsergui.py"), "")
        self.mcp, _, self.mcp_said = self.row("\U000f0200", "MCP servers", self.server_menu, "The tool servers it can use")
        self.servers = [], [], {}   # what its menu lists (server_menu)
        self.kids, _, self.kids_said = self.row("\U000f06a9", "Subagents", app.show_kids, "")
        self.uses = box(False, 0, classes=("am-info-line",))
        self.ctx, *self.ctx_bar = self.gauge("Context", app.details)
        self.cpu, *self.cpu_bar = self.gauge("CPU")
        self.mem, *self.mem_bar = self.gauge("Memory")
        for w in (self.used, self.web, self.mcp, self.kids, self.uses, self.ctx, self.cpu, self.mem):
            w.set_visible(False)
            self.append(w)
        self.leaving = code, self.commit, self.changes, self.web   # what opens a window of its own

    def high(self):
        """px it takes with its margin, also while it's hidden (GTK says 0 then)."""
        out, child = 28, self.get_first_child()   # its padding, its margin over it
        while child:
            out += child.measure(Gtk.Orientation.VERTICAL, -1)[1] if child is not self.slide else 0   # (it's as long as it is open)
            child = child.get_next_sibling()
        return out

    @staticmethod
    def row(glyph, text, fn, tip):
        words, end = label(text, "am-info-words", ellipsize=True), box(False, 6, classes=("am-info-end",))
        words.set_hexpand(True)
        b = Gtk.Button(child=box(False, 10, slot(glyph, 16), words, end), css_classes=["flat", "am-info-row"], tooltip_text=tip)
        b.connect("clicked", lambda *_: fn())
        return b, words, end

    @staticmethod
    def gauge(name, fn=None):
        """A name, a bar and a number: (the row, its bar, its number)."""
        what, words = label(name, "am-info-gauge"), label("", "am-info-quiet", "am-info-number", xalign=1.0)
        bar = Gtk.LevelBar(min_value=0, max_value=1, css_classes=["am-ctx"], valign=Gtk.Align.CENTER, hexpand=True)
        for offset in ("low", "high", "full"):   # (GTK's own colours for a level: ours are by class)
            bar.remove_offset_value(offset)
        what.set_size_request(58, -1)
        words.set_size_request(82, -1)
        for w in (what, words):
            w.set_hexpand(False)
        inner = box(False, 8, what, bar, words)
        if not fn:
            inner.add_css_class("am-info-still")
            return inner, bar, words
        b = Gtk.Button(child=inner, css_classes=["flat", "am-info-row", "am-info-use"])
        b.connect("clicked", lambda *_: fn())
        return b, bar, words

    @staticmethod
    def fill(bar, words, part, text):
        bar.set_value(max(0.0, min(1.0, part)))
        words.set_text(text)

    def activity(self, a):
        """What the thread used and uses: {"tally" (agentmux/tally.py), "stats" (agentstats.read), "servers": [(id, name)] its
        project has, "elsewhere": [(name, projects)] of other projects', "own": [(id, name)] its agent has besides, "agent": its name, "agents": (all, working), "context", "window"}. A row with nothing to say isn't there."""
        if a == self.now:
            return
        self.now = a
        many = lambda n, what: f"{n} {what}{'s' * (n != 1)}"
        tally, stats = a["tally"], a["stats"]
        web, mcp = tally.get("web") or {}, tally.get("mcp") or {}
        # the browser: the dot while its hidden one is open, or it's at work in yours
        calls, hidden, yours = sum(web.values()), stats.get("browser"), stats.get("chrome")
        clear(self.web_said)
        if hidden or yours:
            self.web_said.append(box(False, 0, classes=("am-info-on",)))
            self.web_said.get_last_child().set_valign(Gtk.Align.CENTER)
            pages = tally.get("pages") or 0
            now = (many(pages, "page") if pages else "Open") if hidden else "In use"
        self.web_said.append(label(f"{now} \u00b7 {many(calls, 'call')}" if hidden or yours else many(calls, "call"), "am-info-quiet"))
        self.web.set_visible(bool(calls or hidden or yours))
        self.web.set_tooltip_text("\n".join([
            f"Its hidden browser: {many(web.get('browser', 0), 'call')}, {'open now' if hidden else 'closed'}",
            f"Your Chrome: {many(web.get('my-chrome', 0), 'call')}{', in use now' if yours else ''}"]))
        # MCP servers: how many in all; open, each of them, by who has it
        used = {s for s in mcp if s not in dict(a["servers"])}
        own = {**dict(a["own"]), **{s: agentstats.named(s) for s in used}}
        account = {s: n for s, n in own.items() if s.startswith("claude_ai_")}
        self.servers = [("Every agent", dict(a["servers"])), ("Your Claude account", account),
                        (f"Only {a['agent']}", {s: n for s, n in own.items() if s not in account})], a["elsewhere"], mcp
        count = len(a["servers"]) + len(own)
        clear(self.mcp_said)
        self.mcp_said.append(label(f"{len(mcp)} of {count} used" if mcp else str(count), "am-info-quiet"))
        self.mcp_said.append(icon("\uf078", "am-caret", size=11))
        self.mcp.set_visible(bool(count or a["elsewhere"]))
        total, on = a["agents"]
        clear(self.kids_said)
        self.kids_said.append(label(f"{on} working \u00b7 {total}" if on else str(total), "am-info-quiet"))
        self.kids.set_visible(bool(total))
        self.kids.set_tooltip_text(f"{many(total, 'subagent')} it started" + (f", {on} working" if on else "") + ": show or fold them in the list")
        # what it takes
        self.ctx.set_visible(bool(a["context"] and a["window"]))
        if a["context"] and a["window"]:
            part = a["context"] / a["window"]
            self.fill(*self.ctx_bar, part, f"{tokens(a['context'])} / {tokens(a['window'])}")
            for w in self.ctx_bar:
                for c, is_on in (("warn", .75 <= part < .9), ("high", part >= .9)):
                    (w.add_css_class if is_on else w.remove_css_class)(c)
            self.ctx.set_tooltip_text(f"Its context: {a['context']:,} of {a['window']:,} tokens")
        for w in (self.cpu, self.mem):
            w.set_visible(bool(stats))
        if stats:
            self.fill(*self.cpu_bar, stats["cpu"] / 100 / agentstats.CORES, f"{stats['cpu']}%")
            self.cpu.set_tooltip_text(f"This thread and what it started. 100% is one whole core; the bar is all {agentstats.CORES}")
            self.fill(*self.mem_bar, stats["memory"] / agentstats.RAM, size(stats["memory"]))
            self.mem.set_tooltip_text(f"This thread and what it started, of this PC's {size(agentstats.RAM)}")
        self.used.set_visible(any(w.get_visible() for w in (self.web, self.mcp, self.kids)))
        self.uses.set_visible(any(w.get_visible() for w in (self.ctx, self.cpu, self.mem)))

    def server_menu(self):
        """Each MCP server the thread can use, by who has it, over the card as its branches are."""
        groups, others, mcp = self.servers
        rows = box(True, 0, classes=("am-info-servers",))
        for head, some in groups:
            if some:
                rows.append(label(head, "am-info-group"))
            for s, name in sorted(some.items(), key=lambda x: (-mcp.get(x[0], 0), x[1].lower())):
                n = mcp.get(s, 0)
                rows.append(self.server_row(name, f"{n} call{'s' * (n != 1)}" if n else "", bool(n)))
        if others:
            rows.append(label("Only in other projects", "am-info-group"))
            for name, where in others:
                rows.append(self.server_row(name, where, False))
        room = scrolled(rows)
        room.set_propagate_natural_height(True)
        room.set_max_content_height(340)
        pop = Gtk.Popover(css_classes=["am-menu", "am-branch-menu"], has_arrow=False, position=Gtk.PositionType.BOTTOM, halign=Gtk.Align.END)

        def manage():
            pop.popdown()
            self.app.panel("mcpgui.py")
            self.leave()
        more, *_ = self.row("\uf013", "Manage MCP servers", manage, "The MCP panel")
        pop.set_child(box(True, 0, room, box(True, 0, more, classes=("am-info-manage",))))
        (ok, edge), (ok2, at) = self.compute_bounds(self), self.mcp.compute_bounds(self)
        if ok and ok2:   # as wide as the card, edge on edge
            pop.get_child().set_size_request(round(edge.get_width()) - 2, -1)
            pop.set_offset(round(edge.get_x() + edge.get_width() - at.get_x() - at.get_width()), 2)
        pop.set_parent(self.mcp)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()
        self.server_pop = pop

    @staticmethod
    def server_row(name, said, used):
        words, end = label(name, "am-info-words", ellipsize=True), label(said, "am-info-quiet", ellipsize=True, xalign=1.0)
        words.set_hexpand(True)
        end.set_hexpand(False)
        return box(False, 8, words, end, classes=("am-info-server", *(("used",) if used else ())))

    def plans(self, rows):
        """How many plans the thread made (each with its versions), and what became of the last one; open, all of them."""
        self.rows = rows
        self.plan.set_visible(bool(rows))
        self.line.set_visible(bool(rows) or self.branch.get_visible() or self.repo_room.get_visible())
        clear(self.plan_state)
        if rows:
            state, many = rows[-1][-1]["state"], self.many()
            self.plan_said.set_text(f"{len(rows)} plan{'s' * (len(rows) != 1)}" if many else "Plan")
            self.plan_state.append(label(SAID.get(state, "Ready to review"), "am-info-quiet", f"plan-{state}"))
            if many:
                self.plan_state.append(icon("\uf077" if self.open else "\uf078", "am-caret", size=11))
        self.paint_plans()

    def many(self):
        return len(self.rows) > 1 or len(self.rows[0]) > 1 if self.rows else False

    def open_plans(self):
        """A click on the row: its one plan, or the list of them open and shut (kept so)."""
        if not self.many():
            return self.app.open_plan(self.rows[-1][-1]["text"])
        self.open = not self.open
        lib.update_state(app_plans_open=self.open)
        self.plans(self.rows)

    def paint_plans(self):
        """The newest first; one with versions opens too, as each may have another name."""
        on = self.open and self.many()
        reads = self.app.plan_shown()
        now = [[(p["text"], p["state"], p.get("ts")) for p in row] for row in self.rows], reads, set(self.versions)
        if on and now != self.shown:
            self.shown = now
            clear(self.list)
            for row in reversed(self.rows):
                key, last = row[0]["text"], row[-1]
                opened = key in self.versions
                self.list.append(self.plan_row(plans.title(last["text"]), last, reads, len(row), opened, lambda k=key: self.unfold(k)))
                if opened:
                    for n in range(len(row) - 1, -1, -1):
                        self.list.append(self.plan_row(f"{n + 1}.  {plans.title(row[n]['text'])}", row[n], reads, under=True))
        self.slide.open(on)

    def unfold(self, key):
        self.versions ^= {key}
        self.paint_plans()

    def plan_row(self, name, plan, reads, versions=1, opened=False, unfold=None, under=False):
        words = label(name, "am-info-words", ellipsize=True)
        words.set_hexpand(True)
        at = time.strftime("%H:%M", time.localtime(plan["ts"])) if plan.get("ts") else ""
        end = label(at, "am-info-quiet") if under else icon(*{"approved": ("\uf00c", "plan-approved"), "changes": ("\uf0e2", "plan-changes")}.get(plan["state"], ("\uf111", "plan-waiting")), size=12)
        b = Gtk.Button(child=box(False, 8, words, end), css_classes=["flat", "am-info-row", "am-info-plan", *(["under"] if under else []), *(["on"] if plan["text"] == reads and (under or not opened) else [])],
                       tooltip_text=f"{plans.title(plan['text'])}\n{SAID.get(plan['state'], 'Ready to review')}" + (f" \u00b7 {at}" if at else ""), hexpand=True)
        b.connect("clicked", lambda *_: self.app.open_plan(plan["text"]))
        row = box(False, 2, b)
        if versions > 1:
            row.append(button(f"{versions}", unfold, "flat", "am-info-versions", *(["on"] if opened else []), tooltip=f"{versions} versions"))
        return row

    def paint_repos(self, repos):
        """Each repo's name and branch (a click: its branches), and under it what isn't committed yet and Commit.
        The rows are kept while the repos are the same: the branches open over one."""
        if [r["root"] for r in repos] != list(self.repo_rows):
            pop = getattr(self.app, "branch_pop", None)
            if pop and pop.get_parent() and pop.is_ancestor(self.repos):
                pop.popdown()
                pop.unparent()
            clear(self.repos)
            self.repo_rows = {r["root"]: self.repo_row(r["root"]) for r in repos}
        for r in repos:
            on, changes, what, nums, up = self.repo_rows[r["root"]]
            n, ahead = r["files"], r["ahead"]
            on.set_text(r["branch"] or "No branch")
            on.set_tooltip_text(r["branch"])
            commits = f"{ahead} commit{'s' * (ahead != 1)}"
            what.set_text(f"{n} changed file{'s' * (n != 1)}" if n else f"{commits} to push" if ahead else "Changes" if n is None else "No changes")
            (changes.remove_css_class if n or ahead else changes.add_css_class)("quiet")
            counts(nums, r)
            up.set_tooltip_text(f"Commit & push {os.path.basename(r['root'])}" + (f": {commits} not pushed yet" if ahead else ""))
        self.repo_room.set_visible(bool(repos))

    def repo_row(self, root):
        name = os.path.basename(root)

        def away(fn):
            fn(root)
            self.leave()
        head, _, end = self.row("\ue725", name, lambda: branch_menu(self.app, head, root), f"{name}: switch to another branch, or make one")
        on = label("", "am-info-quiet", ellipsize=True, xalign=1.0)
        on.set_max_width_chars(18)
        end.append(on)
        end.append(icon("\uf078", "am-caret", size=11))
        changes, what, nums = self.row("\uf440", "", lambda: away(self.app.uncommitted), f"What isn't committed yet in {name}")
        changes.set_hexpand(True)
        up = button("", lambda: away(self.app.commit), "flat", "am-info-hide", icon="\uf417")
        self.repos.append(head)
        self.repos.append(box(False, 2, changes, up))
        return on, changes, what, nums, up

    def paint(self, facts):
        repo, several = bool(facts.get("root")), facts.get("repos") or []
        self.paint_repos(several)
        for w in (self.branch, self.commit, self.changes):
            w.set_visible(repo)
        self.line.set_visible(repo or bool(several) or self.plan.get_visible())
        if not repo:
            return
        self.on.set_text(facts["branch"] or "No branch")
        n, ahead = facts["files"], facts["ahead"]
        counts(self.nums, facts)
        self.what.set_text(f"{n} changed file{'s' * (n != 1)}" if n else "Changes" if n is None else "No changes")
        clear(self.ahead)
        if ahead:
            self.ahead.append(label(f"\u2191{ahead}", "am-info-quiet"))
        self.commit.set_tooltip_text("Opens Commit on this folder" + (f": {ahead} commit{'s' * (ahead != 1)} not pushed yet" if ahead else ""))
        for w, some in ((self.changes, n), (self.commit, n or ahead)):
            (w.remove_css_class if some else w.add_css_class)("quiet")


# ---- the branches ----------------------------------------------------------------------------------------
def branch_menu(app, anchor, repo=""):
    """What can be switched to, under a heading each: here, only on GitHub. Those open in another worktree can't be (git
    allows a branch in one folder at a time): one line at the end, which shows them, as finding one does. A folder of several
    repos: the same for each under its name, the one clicked (repo) first, and what's picked is done in that one only."""
    on = {r["root"]: r["branch"] for r in app.facts.get("repos") or [app.facts] if r.get("root")}
    roots = [repo] * bool(repo) + [r for r in on if r != repo]
    if not roots:
        return
    many = len(roots) > 1
    held = {root: app.sharing(root) for root in roots}   # (who is at work there, how many others are in it)
    at_work = {root: b for root, (b, _) in held.items() if b}
    busy, others = next(iter(at_work.values()), ""), max(n for _, n in held.values())
    shut = len(at_work) == len(roots)   # (one repo still free: its branches can be found and switched to)
    where = "this folder" if shut else " and ".join(os.path.basename(r) for r in at_work)
    find = Gtk.SearchEntry(placeholder_text="Find or create a branch", css_classes=["am-branch-find"])
    rows = Gtk.ListBox(css_classes=["am-branches"], selection_mode=Gtk.SelectionMode.BROWSE)
    room = scrolled(rows)
    room.set_propagate_natural_height(True)
    room.set_max_content_height(340)
    note = f"\u201c{busy}\u201d is working in {where}. You can switch {'' if shut else 'there '}once it's done." if busy else \
        f"{others} other thread{'s' * (others != 1)} in this folder will switch too" if others else ""
    said = box(False, 8, slot("\uf071" if busy else "\uea74", 14), label(note, "am-branch-says", wrap=True), classes=("am-branch-note", *(("warn",) if shut else ())))
    said.set_visible(bool(note))
    said.get_last_child().set_max_width_chars(28)
    in_card = anchor.has_css_class("am-info-row")
    pop = Gtk.Popover(css_classes=["am-menu", "am-branch-menu"], has_arrow=False, position=Gtk.PositionType.BOTTOM,
                      halign=Gtk.Align.END if in_card else Gtk.Align.FILL)
    pop.set_child(box(True, 0, *((said, find) if shut else (find,)), room, *(() if shut else (said,))))
    pop.get_child().set_size_request(WIDE - 2, -1)
    if in_card:
        card = anchor.get_ancestor(Card)
        (ok, edge), (ok2, at) = card.compute_bounds(card), anchor.compute_bounds(card)
        if ok and ok2:
            pop.get_child().set_size_request(round(edge.get_width()) - 2, -1)   # as wide as the card, edge on edge
            pop.set_offset(round(edge.get_x() + edge.get_width() - at.get_x() - at.get_width()), 2)
    known, naming, whole = {root: branches(root) for root in roots}, [], set()   # naming: the repo a new one is for; whole: those shown to the end

    def head(text):
        r = Gtk.ListBoxRow(child=label(text, "am-branch-head"), activatable=False, selectable=False, css_classes=["am-branch-group"])
        r.does, r.root = (None, "head", ""), ""
        return r

    def line(root, name, how, where=""):
        glyph = {"new": "\uf067", "name": "\uf067", "remote": "\uf0c2", "more": "\ue725" if many else "\uf07b", "elsewhere": "\uf07b"}.get(how, "\ue725")
        words = label({"new": f"Create \u201c{name}\u201d", "name": "New branch"}.get(how, name), "am-branch-name", ellipsize=True)
        words.set_hexpand(True)
        end = icon("\uf00c", "am-tick", size=14) if how == "here" else icon("\uf078", "am-caret", size=11) if how == "more" else None
        r = Gtk.ListBoxRow(child=box(False, 10, slot(glyph, 14), words, *([end] if end else [])), css_classes=[f"am-is-{how}"],
                           tooltip_text={**dict.fromkeys(("new", "name"), f"From {on.get(root)}, as it is now"), "remote": f"{name}: a copy here that follows {where}",
                                         "more": "Show all of them" if many else "git allows a branch in one folder at a time", "elsewhere": f"{name}: open in {where.replace(lib.HOME, '~', 1)}"}.get(how, name))
        r.does, r.root = (name, how, where), root
        r.set_sensitive(how in ("here", "more") or not held[root][0] and how != "elsewhere")
        return r

    def part(root, asked, some):
        """One repo's: a new branch, then those there are. Beside other repos only the first few, and no headings of its own."""
        if not asked and not naming:
            rows.append(line(root, "", "name"))
        elif asked and asked not in {b[0] for b in known[root]}:
            rows.append(line(root, asked, "new"))
        if many:
            shown = some if asked or root in whole else [b for b in some if b[1] != "elsewhere"][:FEW]
            for b in shown:
                rows.append(line(root, *b))
            if len(some) > len(shown):
                rows.append(line(root, f"{len(some) - len(shown)} more", "more"))
            return
        for title, hows in (("Branches", ("here", "local")), ("On GitHub", ("remote",)), ("Open in another folder", ("elsewhere",))):
            these = [b for b in some if b[1] in hows]
            if not these:
                continue
            if "elsewhere" in hows and not asked and root not in whole:
                rows.append(line(root, f"{len(these)} open in {'other folders' if len(these) > 1 else 'another folder'}", "more"))
                continue
            rows.append(head(title))
            for b in these:
                rows.append(line(root, *b))

    def fill(*_):
        clear(rows)
        asked = re.sub(r"\s+", "-", find.get_text().strip())
        words = asked.lower().split("-") if asked else []
        for root in naming[-1:] or roots:
            if many:
                rows.append(head(os.path.basename(root)))
            part(root, asked, [b for b in known[root] if all(w in b[0].lower() for w in words)][:200] if not naming else [])
        can = [r for r in iter_rows(rows) if r.get_sensitive() and r.does[1] not in ("here", "head", "more")]
        first = next((r for r in can if r.does[1] != "new"), can[0] if can else None)   # (Enter goes to one there is, before a new one)
        rows.select_row(first if asked else None)

    def go(_l, r):
        if r.does[1] == "head":
            return
        if r.does[1] == "more":
            whole.add(r.root)
            fill()
            return find.grab_focus()
        if r.does[1] == "name":   # the field is its name now
            naming.append(r.root)
            find.set_property("placeholder-text", "Name the new branch" + (f" in {os.path.basename(r.root)}" if many else ""))
            find.grab_focus()
            return fill()
        pop.popdown()
        if r.does[1] != "here":
            app.switch(*r.does, root=r.root)
    rows.connect("row-activated", go)
    find.connect("search-changed", fill)
    find.connect("activate", lambda *_: (fill(), rows.get_selected_row() and go(rows, rows.get_selected_row())))
    find.connect("stop-search", lambda *_: pop.popdown())
    keys = Gtk.EventControllerKey()   # the arrows, from the field
    keys.connect("key-pressed", lambda _c, key, *_: step(rows, {0xff54: 1, 0xff52: -1}.get(key)))
    find.add_controller(keys)
    fill()
    pop.set_parent(anchor)
    pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
    pop.popup()
    find.grab_focus()
    app.branch_pop = pop


def iter_rows(lst):
    r = lst.get_first_child()
    while r:
        if isinstance(r, Gtk.ListBoxRow):
            yield r
        r = r.get_next_sibling()


def step(lst, by):
    if not by:
        return False
    can = [r for r in iter_rows(lst) if r.get_sensitive() and r.get_selectable()]
    if can:
        now = lst.get_selected_row()
        at = can.index(now) + by if now in can else 0 if by > 0 else len(can) - 1
        row = can[max(0, min(at, len(can) - 1))]
        lst.select_row(row)
        ok, r = row.compute_bounds(lst)
        if ok and lst.get_adjustment():
            lst.get_adjustment().clamp_page(r.get_y(), r.get_y() + r.get_height())
    return True
