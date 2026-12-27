# agentcomplete.py — the composer's suggestions in the agentmux app (agentsgui.py): "/" at the start of a
# message lists the agent's commands (its own and your custom ones, skills), "@" lists the project's files.
# Up / Down choose, Tab or Enter puts it in, Esc closes. Nothing is sent: it only writes into the box, and
# the agent reads the command or path as it would from its own prompt.
import functools, os, re, subprocess, threading

from gtkkit import GLib, Gtk, Pango, box, gliding, icon, label, recolor
from keysgui import marked
import lib

# each agent's own commands (the ones worth typing; the rest are on its real screen)
BUILTIN = {
    "claude": [("btw", "a question beside the conversation, while it works too"), ("clear", "a new conversation"), ("compact", "summarise the conversation so far"),
               ("context", "what fills the context"), ("model", "choose the model"), ("cost", "what it has cost"),
               ("review", "review a pull request"), ("init", "write a CLAUDE.md"), ("memory", "edit its memory files"),
               ("resume", "go back to an earlier conversation"), ("rewind", "go back to an earlier point"),
               ("plan", "plan before doing"), ("agents", "its subagents"), ("mcp", "its MCP servers"),
               ("permissions", "what it may do unasked"), ("hooks", "its hooks"), ("usage", "its plan's limits"),
               ("status", "version, model, account"), ("export", "save the conversation"),
               ("add-dir", "another folder it may work in"), ("login", "log in"), ("doctor", "check the install")],
    "codex": [("btw", "a question beside the conversation, while it works too (its /side)"), ("new", "a new conversation"), ("compact", "summarise the conversation so far"), ("model", "choose the model"),
              ("review", "review the current changes"), ("diff", "the git diff"), ("status", "session and limits"),
              ("init", "write an AGENTS.md"), ("mention", "attach a file"), ("approvals", "what it may do unasked"),
              ("mcp", "its MCP tools"), ("undo", "undo its last turn")],
    "opencode": [("btw", "a question beside the conversation, while it works too"), ("new", "a new session"), ("compact", "summarise the session"), ("models", "choose the model"),
                 ("undo", "undo the last message"), ("redo", "redo it"), ("share", "share the session"),
                 ("init", "write an AGENTS.md"), ("sessions", "earlier sessions")],
    "agy": [("btw", "a question beside the conversation, while it works too"), ("clear", "a new conversation"), ("model", "choose the model"), ("compact", "summarise the conversation"),
            ("help", "its commands")],
}
SHOWN = 40     # files at most (the list scrolls)
TALL = 330     # px: as tall as the list gets


@functools.lru_cache(256)
def about(path, _changed):
    """What a skill or a command of yours is for: the first sentence of its description."""
    try:
        with open(path) as f:
            m = re.match(r"---\n(?:.*\n)*?description:[ \t]*[>|]?-?\s*(.+)", f.read(4000))
    except (OSError, UnicodeDecodeError):
        return ""
    return re.split(r"(?<=[.!?])\s", m[1].strip("\"' "))[0].rstrip(".")[:120] if m else ""


def what_for(path):
    try:
        return about(path, os.stat(path).st_mtime)
    except OSError:
        return ""


def commands(harness, project, account_dir=None):
    """[(name, what, whose)] for "/": the agent's own (whose ""), then yours: commands and skills (Claude Code's
    ~/.claude/commands, the project's .claude/commands, and the skills in ~/.claude/skills)."""
    out = [(n, w[0].upper() + w[1:], "") for n, w in BUILTIN.get(harness, [])]
    seen = {n for n, _, _ in out}

    def add(name, path, whose):
        if name not in seen:
            seen.add(name)
            out.append((name, what_for(path), whose))

    def names(folder):
        try:
            return sorted(os.listdir(folder))
        except OSError:
            return []
    if harness == "claude":
        home = account_dir or os.path.expanduser("~/.claude")
        for folder, whose in ((f"{home}/commands", "command"), (f"{project}/.claude/commands", "project command")):
            for f in names(folder):
                if f.endswith(".md"):
                    add(f[:-3], f"{folder}/{f}", whose)
        for folder, whose in ((f"{home}/skills", "skill"), (os.path.expanduser("~/.claude/skills"), "skill"), (f"{project}/.claude/skills", "project skill")):
            for d in names(folder):
                if os.path.isfile(f"{folder}/{d}/SKILL.md"):
                    add(d, f"{folder}/{d}/SKILL.md", whose)
    elif harness == "codex":
        folder = os.path.expanduser("~/.codex/prompts")
        for f in names(folder):
            if f.endswith(".md"):
                add(f"prompts:{f[:-3]}", f"{folder}/{f}", "prompt")
    return out


def hits(query, name):
    """Where the letters typed are in a name: together, else one after the other."""
    q, k = query.lower(), name.lower()
    at = k.find(q)
    if at >= 0:
        return set(range(at, at + len(q)))
    out, at = set(), -1
    for ch in q:
        at = k.find(ch, at + 1)
        if at < 0:
            return set()
        out.add(at)
    return out


_files = {}   # project -> [paths], read once per project (git's list, so ignored files stay out)


def files(project, ready):
    """The project's files (tracked and new, not ignored); ready() is called on the main thread once read."""
    if project in _files:
        return _files[project]
    _files[project] = []

    def read():
        out, inside = [], lib.nested_repos(project)
        try:
            for repo in inside or [project]:   # several repos side by side: the files of each, under its folder
                got = subprocess.run(["git", "-C", repo, "ls-files", "--cached", "--others", "--exclude-standard"],
                                     capture_output=True, text=True, timeout=10).stdout.splitlines()
                out += [f"{os.path.basename(repo)}/{f}" for f in got] if inside else got
            out += [e.name for e in os.scandir(project) if e.is_file()] if inside else []   # and those beside them
        except (OSError, subprocess.TimeoutExpired):
            pass
        if not out:   # not a git repo: two levels of the folder
            for root, dirs, names in os.walk(project):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "vendor")]
                if root.count(os.sep) - project.count(os.sep) > 2:
                    dirs[:] = []
                out += [os.path.relpath(os.path.join(root, n), project) for n in names]
        _files[project] = out[:50_000]
        GLib.idle_add(ready)
    threading.Thread(target=read, daemon=True).start()
    return []


def forget(project):
    _files.pop(project, None)


def rank(query, items, key):
    """Best first: the name starting with it, then containing it, then its letters in order."""
    q = query.lower()
    scored = []
    for it in items:
        k = key(it).lower()
        base = k.rsplit("/", 1)[-1]
        if base.startswith(q):
            s = 0
        elif q in base:
            s = 1
        elif q in k:
            s = 2
        elif re.search(".*?".join(map(re.escape, q)), k):
            s = 3
        else:
            continue
        scored.append((s, len(k), it))
    scored.sort(key=lambda x: (x[0], x[1]))
    return [it for _, _, it in scored[:SHOWN]]


class Completer:
    """Watches the composer's text: "/word" at its start or "@word" before the cursor opens the list."""

    def __init__(self, text_view, anchor, context):
        self.view, self.context = text_view, context   # context() -> (harness, project, account dir)
        # drawn in the window itself, over the rest: as a popup of its own it changed size at every letter, and Hyprland
        # showed the last picture of it stretched to the new size
        self.anchor, self.over = anchor, None
        self.quiet = None   # words put in the box, not typed: nothing is suggested for them (hush)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE, can_focus=False)
        self.list.connect("row-activated", lambda _l, row: self.take(row))
        self.room = gliding(Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER, propagate_natural_height=True, vexpand=True, child=self.list))
        self.pop = box(True, 0, self.room, label("\u2191\u2193 move    Enter use it    Esc close", "am-complete-keys"), classes=("am-complete",))
        self.pop.set_overflow(Gtk.Overflow.HIDDEN)
        self.pop.set_visible(False)
        self.pointer = None   # the pointer chooses too (one row lit, not two), once it's really moved
        moves = Gtk.EventControllerMotion()
        moves.connect("motion", self.pointed)
        self.pop.add_controller(moves)
        away = Gtk.EventControllerFocus()   # writing somewhere else: it's done
        away.connect("leave", lambda *_: self.close())
        text_view.add_controller(away)
        self.token, self.rows = None, []
        text_view.get_buffer().connect("changed", lambda *_: GLib.idle_add(self.update))

    def word(self):
        """("/" or "@", what follows, start iter) for the word being typed, or None."""
        buf = self.view.get_buffer()
        at = buf.get_iter_at_mark(buf.get_insert())
        before = buf.get_text(buf.get_start_iter(), at, False)
        m = re.search(r"(?:^|\s)([@/])([^\s@]*)$", before)
        if not m or m.group(1) == "/" and m.start(1) != 0:   # a command only at the very start
            return None
        start = buf.get_iter_at_offset(len(before) - len(m.group(2)) - 1)
        return m.group(1), m.group(2), start

    def hush(self):
        """What's in the box now was put there whole (an earlier message): no list until it's changed."""
        self.quiet = self.view.get_buffer().props.text
        self.close()

    def update(self):
        w = self.word()
        if self.quiet is not None and self.quiet != self.view.get_buffer().props.text:
            self.quiet = None
        if not w or self.quiet is not None:
            return self.close()
        sign, query, _ = w
        harness, project, account_dir = self.context()
        if sign == "/":
            items = commands(harness, project or "", account_dir)
            items = rank(query, items, lambda c: c[0]) if query else items
            rows = [(f"/{n}", what, f"/{n} ", whose) for n, what, whose in items]
        else:
            if not project:
                return self.close()
            paths = files(project, self.update)
            rows = [(os.path.basename(p), os.path.dirname(p), f"@{p} ", None) for p in (rank(query, paths, lambda p: p) if query else paths[:SHOWN])]
        if not rows:
            return self.close()
        self.show(rows, query)
        return False

    def show(self, rows, query=""):
        """rows: (name, what it's for or a file's folder, the text it puts in, whose: None for a file)."""
        while self.list.get_first_child():
            self.list.remove(self.list.get_first_child())
        self.rows = rows
        names = Gtk.SizeGroup(mode=Gtk.SizeGroupMode.HORIZONTAL)   # what they're for, all in one column
        for name, what, _, whose in rows:
            shown = name if len(name) <= 40 else name[:39] + "\u2026"
            lead = 1 if whose is not None else 0   # (the / isn't searched)
            words = label(marked(shown, {n + lead for n in hits(query, shown[lead:])} if query else (), recolor("#6b8fe0")),
                          "am-complete-name", markup=True)
            line = box(False, 14, words)
            if whose is None:
                line.prepend(icon("\uf15b", "am-complete-icon", size=14))
                line.set_spacing(10)
            else:
                names.add_widget(words)
            about = label(what, "am-complete-what", ellipsize=True)
            if whose is None:
                about.set_ellipsize(Pango.EllipsizeMode.START)
            about.set_hexpand(True)
            line.append(about)
            if whose:
                line.append(label(whose, "am-complete-whose"))
            row = Gtk.ListBoxRow(child=line)
            row.set_tooltip_text(what if whose else None)
            self.list.append(row)
        yours = next((n for n, x in enumerate(rows) if x[3]), None) if not query else None
        self.list.set_header_func(lambda row, _before: row.set_header(
            label("Yours", "am-complete-head") if row.get_index() == yours else None))
        self.list.select_row(self.list.get_row_at_index(0))
        self.room.get_vadjustment().set_value(0)
        if not self.over:   # the window's outermost layer
            w = self.anchor
            while w := w.get_parent():
                if isinstance(w, Gtk.Overlay):
                    self.over = w
            if not self.over:
                return
            self.over.add_overlay(self.pop)
            self.over.connect("get-child-position", self.place)
        self.pop.set_visible(True)
        self.pop.queue_resize()

    def pointed(self, _c, x, y):
        was, self.pointer = self.pointer, (x, y)
        if was in (None, (x, y)):
            return
        at = self.pop.translate_coordinates(self.list, x, y)
        row = at and self.list.get_row_at_y(int(at[1]))
        if row and row is not self.list.get_selected_row():
            self.list.select_row(row)

    def place(self, over, w, at):
        """Above the box or under it, where there's more room; a list longer than that scrolls."""
        if w is not self.pop:
            return False
        ok, b = self.anchor.compute_bounds(over)
        if not ok:
            return False
        inset, gap = 12, 6
        above, below = b.get_y() - gap - 8, over.get_height() - b.get_y() - b.get_height() - gap - 8
        width = max(int(b.get_width()) - 2 * inset, self.pop.measure(Gtk.Orientation.HORIZONTAL, -1)[0])
        least, wanted = self.pop.measure(Gtk.Orientation.VERTICAL, width)[:2]
        at.width, at.height = width, max(least, min(wanted, TALL, int(max(above, below))))
        at.x = int(b.get_x()) + inset
        at.y = int(b.get_y()) - gap - at.height if above >= below else int(b.get_y() + b.get_height()) + gap
        return True

    def close(self):
        if self.pop.get_visible():
            self.pop.set_visible(False)
            self.pointer = None
        return False

    def open(self):
        return self.pop.get_visible()

    def move(self, by):
        row = self.list.get_selected_row()
        n = (row.get_index() if row else -1) + by
        n = max(0, min(len(self.rows) - 1, n))
        row = self.list.get_row_at_index(n)
        self.list.select_row(row)
        ok, b = row.compute_bounds(self.list)
        if ok:   # kept in sight in a list that scrolls
            self.room.get_vadjustment().clamp_page(b.get_y(), b.get_y() + b.get_height())

    def take(self, row=None):
        """The chosen one in place of the word being typed."""
        row = row or self.list.get_selected_row()
        w = self.word()
        if not row or not w:
            return self.close()
        buf = self.view.get_buffer()
        end = buf.get_iter_at_mark(buf.get_insert())
        buf.delete(w[2], end)
        buf.insert_at_cursor(self.rows[row.get_index()][2])
        self.close()
        self.view.grab_focus()

    def key(self, keyval):
        """Keys while the list is open: True when used."""
        from gtkkit import Gdk
        if not self.open():
            return False
        if keyval in (Gdk.KEY_Down, Gdk.KEY_Up):
            self.move(1 if keyval == Gdk.KEY_Down else -1)
        elif keyval in (Gdk.KEY_Tab, Gdk.KEY_Return, Gdk.KEY_KP_Enter):
            self.take()
        elif keyval == Gdk.KEY_Escape:
            self.close()
        else:
            return False
        return True
