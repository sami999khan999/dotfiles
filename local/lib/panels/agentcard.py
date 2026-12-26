# agentcard.py — the card at the chat's top right in the agentmux app (agentsgui.py), after T3 Code's: the thread's
# folder in VS Code, its branch (a click: the others, to switch to or make), Commit, and what isn't committed yet.
#
#   look(folder)               what git says about it, for the card (a thread: a few git commands)
#   Card(app)                  the card; paint(facts) fills it. In its place while the chat has the room for both, else
#                              in a menu under the header's button
#   branch_menu(app, anchor)   the branches; app.switch(name, how) does it
#   switch(root, name, how)    git switch, which refuses rather than lose a change. (ok, what to say, files in the way)
import os, re, subprocess, time

from gtkkit import GLib, Gtk, box, button, clear, icon, label, scrolled
import agentchat, lib, plans, themelib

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
    if not root:
        return {"folder": folder, "root": ""}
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
    return {"folder": folder, "root": root, "branch": branch_of(root), "files": files + len(new), "adds": adds, "dels": dels,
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


SAID = {"approved": "Approved", "changes": "Sent back"}   # what became of a plan; else it waits for you
PLANS_HIGH = 200   # px of the card its plans take at most, then they scroll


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
        self.leaving = code, self.commit, self.changes   # what opens a window of its own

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

    def plans(self, rows):
        """How many plans the thread made (each with its versions), and what became of the last one; open, all of them."""
        self.rows = rows
        self.plan.set_visible(bool(rows))
        self.line.set_visible(bool(rows) or self.branch.get_visible())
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

    def paint(self, facts):
        repo = bool(facts.get("root"))
        for w in (self.branch, self.commit, self.changes):
            w.set_visible(repo)
        self.line.set_visible(repo or self.plan.get_visible())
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
def branch_menu(app, anchor):
    """What can be switched to, under a heading each: here, only on GitHub. Those open in another worktree can't be (git
    allows a branch in one folder at a time): one line at the end, which shows them, as finding one does."""
    root = app.facts.get("root")
    if not root:
        return
    busy, others = app.sharing(root)
    find = Gtk.SearchEntry(placeholder_text="Find or create a branch", css_classes=["am-branch-find"])
    rows = Gtk.ListBox(css_classes=["am-branches"], selection_mode=Gtk.SelectionMode.BROWSE)
    room = scrolled(rows)
    room.set_propagate_natural_height(True)
    room.set_max_content_height(340)
    note = f"\u201c{busy}\u201d is working in this folder. You can switch once it's done." if busy else \
        f"{others} other thread{'s' * (others != 1)} in this folder will switch too" if others else ""
    said = box(False, 8, slot("\uf071" if busy else "\uea74", 14), label(note, "am-branch-says", wrap=True), classes=("am-branch-note", *(("warn",) if busy else ())))
    said.set_visible(bool(note))
    said.get_last_child().set_max_width_chars(28)
    in_card = anchor.has_css_class("am-info-row")
    pop = Gtk.Popover(css_classes=["am-menu", "am-branch-menu"], has_arrow=False, position=Gtk.PositionType.BOTTOM,
                      halign=Gtk.Align.END if in_card else Gtk.Align.FILL)
    pop.set_child(box(True, 0, *((said, find) if busy else (find,)), room, *(() if busy else (said,))))
    pop.get_child().set_size_request(WIDE - 2, -1)
    if in_card:
        card = anchor.get_ancestor(Card)
        (ok, edge), (ok2, at) = card.compute_bounds(card), anchor.compute_bounds(card)
        if ok and ok2:
            pop.get_child().set_size_request(round(edge.get_width()) - 2, -1)   # as wide as the card, edge on edge
            pop.set_offset(round(edge.get_x() + edge.get_width() - at.get_x() - at.get_width()), 2)
    known, naming, whole = branches(root), [], []

    def head(text):
        r = Gtk.ListBoxRow(child=label(text, "am-branch-head"), activatable=False, selectable=False, css_classes=["am-branch-group"])
        r.does = None, "head", ""
        return r

    def line(name, how, where=""):
        glyph = {"new": "\uf067", "name": "\uf067", "remote": "\uf0c2", "more": "\uf07b", "elsewhere": "\uf07b"}.get(how, "\ue725")
        words = label({"new": f"Create \u201c{name}\u201d", "name": "New branch"}.get(how, name), "am-branch-name", ellipsize=True)
        words.set_hexpand(True)
        end = icon("\uf00c", "am-tick", size=14) if how == "here" else icon("\uf078", "am-caret", size=11) if how == "more" else None
        r = Gtk.ListBoxRow(child=box(False, 10, slot(glyph, 14), words, *([end] if end else [])), css_classes=[f"am-is-{how}"],
                           tooltip_text={**dict.fromkeys(("new", "name"), f"From {app.facts.get('branch')}, as it is now"), "remote": f"{name}: a copy here that follows {where}",
                                         "more": "git allows a branch in one folder at a time", "elsewhere": f"{name}: open in {where.replace(lib.HOME, '~', 1)}"}.get(how, name))
        r.does = name, how, where
        r.set_sensitive(how in ("here", "more") or not busy and how != "elsewhere")
        return r

    def fill(*_):
        clear(rows)
        asked = re.sub(r"\s+", "-", find.get_text().strip())
        words = asked.lower().split("-") if asked else []
        some = [b for b in known if all(w in b[0].lower() for w in words)][:200] if not naming else []
        if not asked and not naming:
            rows.append(line("", "name"))
        elif asked and asked not in {b[0] for b in known}:
            rows.append(line(asked, "new"))
        for title, hows in (("Branches", ("here", "local")), ("On GitHub", ("remote",)), ("Open in another folder", ("elsewhere",))):
            these = [b for b in some if b[1] in hows]
            if not these:
                continue
            if "elsewhere" in hows and not asked and not whole:
                rows.append(line(f"{len(these)} open in {'other folders' if len(these) > 1 else 'another folder'}", "more"))
                continue
            rows.append(head(title))
            for b in these:
                rows.append(line(*b))
        can = [r for r in iter_rows(rows) if r.get_sensitive() and r.does[1] not in ("here", "head", "more")]
        first = next((r for r in can if r.does[1] != "new"), can[0] if can else None)   # (Enter goes to one there is, before a new one)
        rows.select_row(first if asked else None)

    def go(_l, r):
        if r.does[1] == "head":
            return
        if r.does[1] == "more":
            whole.append(True)
            fill()
            return find.grab_focus()
        if r.does[1] == "name":   # the field is its name now
            naming.append(True)
            find.set_property("placeholder-text", "Name the new branch")
            find.grab_focus()
            return fill()
        pop.popdown()
        if r.does[1] != "here":
            app.switch(*r.does)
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
