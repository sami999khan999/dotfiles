# agentcomplete.py — the composer's suggestions in the agentmux app (agentsgui.py): "/" at the start of a
# message lists the agent's commands (its own and your custom ones, skills), "@" lists the project's files.
# Up / Down choose, Tab or Enter puts it in, Esc closes. Nothing is sent: it only writes into the box, and
# the agent reads the command or path as it would from its own prompt.
import os, re, subprocess, threading

from gtkkit import GLib, Gtk, box, label

# each agent's own commands (the ones worth typing; the rest are on its real screen)
BUILTIN = {
    "claude": [("clear", "a new conversation"), ("compact", "summarise the conversation so far"),
               ("context", "what fills the context"), ("model", "choose the model"), ("cost", "what it has cost"),
               ("review", "review a pull request"), ("init", "write a CLAUDE.md"), ("memory", "edit its memory files"),
               ("resume", "go back to an earlier conversation"), ("rewind", "go back to an earlier point"),
               ("plan", "plan before doing"), ("agents", "its subagents"), ("mcp", "its MCP servers"),
               ("permissions", "what it may do unasked"), ("hooks", "its hooks"), ("usage", "its plan's limits"),
               ("status", "version, model, account"), ("export", "save the conversation"),
               ("add-dir", "another folder it may work in"), ("login", "log in"), ("doctor", "check the install")],
    "codex": [("new", "a new conversation"), ("compact", "summarise the conversation so far"), ("model", "choose the model"),
              ("review", "review the current changes"), ("diff", "the git diff"), ("status", "session and limits"),
              ("init", "write an AGENTS.md"), ("mention", "attach a file"), ("approvals", "what it may do unasked"),
              ("mcp", "its MCP tools"), ("undo", "undo its last turn")],
    "opencode": [("new", "a new session"), ("compact", "summarise the session"), ("models", "choose the model"),
                 ("undo", "undo the last message"), ("redo", "redo it"), ("share", "share the session"),
                 ("init", "write an AGENTS.md"), ("sessions", "earlier sessions")],
    "agy": [("clear", "a new conversation"), ("model", "choose the model"), ("compact", "summarise the conversation"),
            ("help", "its commands")],
}
SHOWN = 8


def commands(harness, project, account_dir=None):
    """[(name, what)] for "/": the agent's own, then your custom commands and skills (Claude Code's
    ~/.claude/commands, the project's .claude/commands, and the skills in ~/.claude/skills)."""
    out = list(BUILTIN.get(harness, []))
    if harness == "claude":
        home = account_dir or os.path.expanduser("~/.claude")
        for folder, what in ((f"{home}/commands", "your command"), (f"{project}/.claude/commands", "project command")):
            try:
                out += [(f[:-3], what) for f in sorted(os.listdir(folder)) if f.endswith(".md")]
            except OSError:
                pass
        for folder in (f"{home}/skills", os.path.expanduser("~/.claude/skills"), f"{project}/.claude/skills"):
            try:
                out += [(d, "skill") for d in sorted(os.listdir(folder))
                        if os.path.isfile(f"{folder}/{d}/SKILL.md") and (d, "skill") not in out]
            except OSError:
                pass
    elif harness == "codex":
        try:
            out += [(f"prompts:{f[:-3]}", "your prompt") for f in sorted(os.listdir(os.path.expanduser("~/.codex/prompts")))
                    if f.endswith(".md")]
        except OSError:
            pass
    return out


_files = {}   # project -> [paths], read once per project (git's list, so ignored files stay out)


def files(project, ready):
    """The project's files (tracked and new, not ignored); ready() is called on the main thread once read."""
    if project in _files:
        return _files[project]
    _files[project] = []

    def read():
        try:
            out = subprocess.run(["git", "-C", project, "ls-files", "--cached", "--others", "--exclude-standard"],
                                 capture_output=True, text=True, timeout=10).stdout.splitlines()
        except (OSError, subprocess.TimeoutExpired):
            out = []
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
        self.pop = Gtk.Popover(autohide=False, has_arrow=False, position=Gtk.PositionType.TOP,
                               css_classes=["am-complete"])
        self.pop.set_parent(anchor)
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.list.connect("row-activated", lambda _l, row: self.take(row))
        self.pop.set_child(self.list)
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

    def update(self):
        w = self.word()
        if not w:
            return self.close()
        sign, query, _ = w
        harness, project, account_dir = self.context()
        if sign == "/":
            items = rank(query, commands(harness, project or "", account_dir), lambda c: c[0]) if query \
                else commands(harness, project or "", account_dir)[:SHOWN]
            rows = [(f"/{n}", what, f"/{n} ") for n, what in items]
        else:
            if not project:
                return self.close()
            paths = files(project, self.update)
            rows = [(p, "", f"@{p} ") for p in (rank(query, paths, lambda p: p) if query else paths[:SHOWN])]
        if not rows:
            return self.close()
        self.show(rows)
        return False

    def show(self, rows):
        while self.list.get_first_child():
            self.list.remove(self.list.get_first_child())
        self.rows = rows
        for name, what, _ in rows:
            line = box(False, 8, label(name, "am-complete-name", ellipsize=True), label(what, "am-complete-what"))
            line.get_first_child().set_hexpand(not what)   # what it does right after its name
            self.list.append(Gtk.ListBoxRow(child=line))
        self.list.select_row(self.list.get_row_at_index(0))
        if not self.pop.get_visible():
            self.list.set_size_request(max(280, self.pop.get_parent().get_width() - 60), -1)   # nearly the box's width
            self.pop.popup()

    def close(self):
        if self.pop.get_visible():
            self.pop.popdown()
        return False

    def open(self):
        return self.pop.get_visible()

    def move(self, by):
        row = self.list.get_selected_row()
        n = (row.get_index() if row else -1) + by
        n = max(0, min(len(self.rows) - 1, n))
        self.list.select_row(self.list.get_row_at_index(n))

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
