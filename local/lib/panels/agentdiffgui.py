#!/usr/bin/env panel
# agentdiffgui.py — agentmux's diff panel (Ctrl+Alt+G in agentmux: `agentmux diff`): what a thread changed in
# its folder, a popup like every other panel (the screen blurred behind it; Esc or a click outside closes it).
#   agentdiffgui.py <thread>
#   left   what to compare, in the dropdown: Last turn (its folder now against the checkpoint made as the
#          thread's last turn began), Since turn N (any earlier checkpoint), Uncommitted (against HEAD), Branch
#          (against where it left the base branch); under it the files changed, each with its +/- lines
#   right  the selected file's name, folder and counts, over its diff (diffview.py: the words that changed
#          picked out)
#   bottom Rewind (on a turn: the folder's files back to how they were as it began; asks once, red; a
#          checkpoint of now is made first, so it can be undone from the same list), Commit… (commitgui.py on
#          the thread's folder), VS Code (opens the folder); a worktree thread also has Merge (its branch into
#          the project's current branch, asks once; refused with uncommitted work on either side)
# Checkpoints (lib.checkpoint) are made by agentmux as each turn starts, once on for the project: the button
# under the files turns them on when there are none. Everything here is git on local files: the agent hears
# nothing of it.
import os, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import Gdk, GLib, Gtk, Pango, View, box, button, clear, dropdown, label, run, scrolled
from gtkkit import themelib
import diffview
import lib
import uiframe

CODE = os.path.expanduser(os.environ.get("PROJECTS_ROOT", "~/code"))   # Commit's projects folder (bin/projects ROOT)
ARM_SECONDS = 3
MODERN = True   # one layout in every style
CSS = diffview.CSS + """
.diff-files { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.diff-files > row { padding: 3px 8px; }
.diff-files > row:selected { background: #292e42; }
button.small { padding: 2px 10px; min-height: 0; }
.diff-name { color: #c0caf5; }
.diff-dir { color: #565f89; font-size: 9pt; }
.diff-head { min-height: 28px; }
.diff-head .diff-name { font-weight: 700; }
.diff-note { padding: 6px 6px 6px 10px; border: 1px solid alpha(#3b4261, .7); }
"""


def base_branch(path):
    """The branch this one would merge into: the remote's default, else main / master (not the current one)."""
    rc, ref = lib.git(path, "symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD")
    if rc == 0 and ref:
        return ref
    current = lib.git(path, "branch", "--show-current")[1]
    for name in ("main", "master"):
        if name != current and lib.git(path, "rev-parse", "-q", "--verify", f"refs/heads/{name}")[0] == 0:
            return name
    return ""


class AgentDiff(View):
    framed = False        # Modern: the files are on the window, the diff on its page (uiframe.split)
    icon = "\U000f08aa"   # file-compare
    interval = 0
    css = CSS
    hints = [("↑↓", "files"), ("Esc", "close")]

    def __init__(self, name, source="turn"):
        super().__init__()
        self.name = name
        self.path = lib.thread_dir(name) or ""
        self.title = "Changes"
        self.subtitle = f"{lib.project_name(self.path)} · thread #{name.rsplit(lib.SEP, 1)[-1]}" if self.path else name
        self.source = source   # what it opens on ("uncommitted": the app's card)
        self.cps = []          # the thread's checkpoints, oldest first
        self.base = ""         # the commit compared against, and the snapshot of now
        self.now = ""
        self.shown = None
        self.armed = None
        st = lib.load_state()
        self.worktree = (st.get("sessions", {}).get(name) or st.get("app_threads", {}).get(name) or {}).get("worktree", "")

    # ---- layout ---------------------------------------------------------------------------------------
    def build(self):
        self.sources = box(True, 0)
        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.files.add_css_class("diff-files")
        self.files.connect("row-selected", lambda _l, row: row is not None and self.show_diff(row))
        self.summary = label("", "dim", ellipsize=True)
        self.summary.set_hexpand(True)
        self.total = box(False, 8)
        self.note = box(False, 8, classes=("diff-note",))   # no checkpoints yet: what they'd give, and the switch
        self.rewind_btn = button("Rewind", self.ask_rewind, "flat", "danger",
                                 tooltip="this folder's files back to how they were as that turn began (asks once)")
        self.rewind_btn.set_sensitive(False)
        gap = box(False, 0)
        gap.set_hexpand(True)
        actions = box(False, 6, self.rewind_btn, gap, button("VS Code", self.vscode, "flat", tooltip="Open this file there"),
                      button("Commit…", self.commit, "primary"))
        if self.worktree:   # a worktree thread: its branch into the main checkout's (asks once)
            self.merge_btn = button("Merge", self.ask_merge, "flat",
                                    tooltip="this worktree's committed work into the project's current branch")
            actions.insert_child_after(self.merge_btn, gap)
        file_list = scrolled(self.files)
        file_list.add_css_class("files-frame")   # Modern's border: outside of what fades at the edges
        left = box(True, 10, self.sources, box(False, 8, self.summary, self.total), file_list, self.note, actions, classes=("side",))
        left.set_size_request(340, -1)
        left.set_hexpand(False)   # set, so the file names' ellipsizing (hexpand) doesn't widen the column
        left.set_margin_end(4)
        self.diff = diffview.make()
        self.diff_title = box(False, 8, classes=("diff-head",))
        right = box(True, 10, self.diff_title, box(True, 0, diffview.framed(self.diff), classes=("diff-box",)))
        right.set_hexpand(True)
        if MODERN:
            for w, edges in ((left, (16, 14, 4, 10)), (right, (16, 16, 14, 16))):
                for edge, px in zip(("start", "end", "top", "bottom"), edges):
                    getattr(w, f"set_margin_{edge}")(px)
            page = uiframe.split(left, box(True, 0, right))
        else:
            page = box(False, 18, left, right)
            for edge in ("start", "end", "top", "bottom"):
                getattr(page, f"set_margin_{edge}")(18)
        if not self.path:
            self.summary.set_text("That thread isn't running.")
        else:
            self.load()
        return page

    def paint_sources(self):
        clear(self.sources)
        opts = [("turn", "Last turn")] if self.cps else []
        opts += [(f"cp:{n}", f"Since turn {n} · {_hm(t)}") for n, _, t in reversed(self.cps[:-1])]
        opts += [("uncommitted", "Uncommitted")]
        base = base_branch(self.path)
        if base:
            opts.append(("branch", f"Branch, against {base}"))
        if self.source not in [v for v, _ in opts]:
            self.source = opts[0][0]
        self.sources.append(dropdown(opts, self.source, self.pick_source))
        clear(self.note)
        self.note.set_visible(not self.cps)
        if not self.cps:   # nothing per turn yet: say why, and offer it
            on = lib.checkpoints_on(self.path)
            text = label("Turns show here from the next one on." if on else "See and rewind each turn's changes", "dim", wrap=True)
            text.set_max_width_chars(28)   # a wrapped label's natural width is its whole text: it widened the column
            text.set_hexpand(True)
            self.note.append(text)
            if not on:
                turn_on = button("Turn on", self.turn_on, tooltip="A checkpoint of this project's files as each turn starts")
                turn_on.set_valign(Gtk.Align.CENTER)
                self.note.append(turn_on)

    @staticmethod
    def named(path):
        """A file: its name, then its folder, quieter (a long folder loses its start)."""
        folder, name = os.path.split(path)
        name, folder = label(name, "diff-name", ellipsize=True), label(folder, "diff-dir", ellipsize=True)
        name.set_hexpand(False)
        name.set_width_chars(min(len(name.get_text()), 24))   # the folder gives way first
        name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        folder.set_hexpand(True)
        folder.set_ellipsize(Pango.EllipsizeMode.START)
        return name, folder

    @staticmethod
    def counts(adds, dels, wide=(0, 0)):
        """+ and - lines, each in a column of its own (wide: their characters)."""
        out = []
        for sign, n, cls, chars in (("+", adds, "adds", wide[0]), ("\u2212", dels, "dels", wide[1])):
            some = str(n) not in ("", "-", "0")
            if some or chars:
                w = label(f"{sign}{n}" if some else "", cls, xalign=1.0)
                w.set_width_chars(chars)
                out.append(w)
        return out

    # ---- reading ------------------------------------------------------------------------------------
    def load(self):
        """The checkpoints, a snapshot of now and the files changed against the chosen source (a thread: git)."""
        self.summary.set_text("Reading…")

        def go():
            cps = lib.checkpoints(self.name, self.path)
            now = lib.snapshot(self.path)
            source = self.source
            if not cps and (source == "turn" or source.startswith("cp:")):   # no turns kept: what's uncommitted
                source = "uncommitted"
            base = self.base_of(source, cps)
            rows = self.changed(base, now) if base and now else []
            GLib.idle_add(lambda: self.loaded(cps, source, base, now, rows) and False)
        threading.Thread(target=go, daemon=True).start()

    def base_of(self, source, cps):
        if source == "turn":
            return cps[-1][1] if cps else ""
        if source.startswith("cp:"):
            n = int(source[3:])
            return next((sha for m, sha, _ in cps if m == n), "")
        if source == "uncommitted":
            return lib.git(self.path, "rev-parse", "-q", "--verify", "HEAD")[1]
        if source == "branch":
            base = base_branch(self.path)
            return lib.git(self.path, "merge-base", base, "HEAD")[1] if base else ""
        return ""

    def changed(self, base, now):
        """[(status letter, path, old path, adds, dels)] between two commits."""
        rc, names = lib.git(self.path, "diff", "--name-status", "-M", base, now)
        rc2, nums = lib.git(self.path, "diff", "--numstat", "-M", base, now)
        counts = {}
        for line in nums.splitlines() if rc2 == 0 else []:
            a, d, p = (line.split("\t", 2) + ["", "", ""])[:3]
            counts[p.split(" => ")[-1].rstrip("}")] = (a, d)
        rows = []
        for line in names.splitlines() if rc == 0 else []:
            parts = line.split("\t")
            st, path, old = parts[0][:1], parts[-1], parts[1] if len(parts) > 2 else None
            a, d = counts.get(path, ("", ""))   # a rename's numstat names it "a => b": no counts shown for it
            rows.append((st, path, old, a, d))
        return rows

    def loaded(self, cps, source, base, now, rows):
        self.cps, self.source, self.base, self.now = cps, source, base, now
        self.paint_sources()
        clear(self.files)
        self.shown = None
        number = lambda n: int(n) if n.isdigit() else 0
        wide = tuple(max([len(r[i]) + 1 for r in rows if number(r[i])], default=0) for i in (3, 4))
        for st, path, old, adds, dels in rows:
            letter, cls = diffview.kind(" " + st)
            row = Gtk.ListBoxRow(child=box(False, 8, label(letter, "st", cls), *self.named(path), *self.counts(adds, dels, wide)),
                                 tooltip_text=f"{old} \u2192 {path}" if old else path)
            row.path, row.old, row.adds, row.dels = path, old, adds, dels
            self.files.append(row)
        clear(self.total)
        for w in self.counts(sum(number(r[3]) for r in rows), sum(number(r[4]) for r in rows)):
            self.total.append(w)
        what = {"turn": "since the last turn began", "uncommitted": "not committed",
                "branch": "on this branch"}.get(source, f"since turn {source[3:]} began")
        self.summary.set_text(f"{len(rows)} file{'s' * (len(rows) != 1)} changed {what}" if base else
                              "Nothing to compare against" if now else "Not a git repository")
        on_turn = source == "turn" or source.startswith("cp:")
        self.rewind_btn.set_sensitive(on_turn)
        self.rewind_btn.set_visible(on_turn)   # a disabled red button still looked like one to press
        self.rewind_btn.set_label("Rewind" if source == "turn" else f"Rewind to turn {source[3:]}"
                                  if source.startswith("cp:") else "Rewind")
        self.disarm()
        first = self.files.get_row_at_index(0)
        if first:
            self.files.select_row(first)
            self.files.grab_focus()
        else:
            clear(self.diff_title)
            diffview.paint(self.diff, "", empty="(nothing changed)")

    def show_diff(self, row):
        if self.shown == row.path:
            return
        self.shown = row.path
        clear(self.diff_title)
        copy = button("", lambda: self.copy_path(row.path), "flat", tooltip="Copy its path", icon="\uf0c5")
        copy.set_valign(Gtk.Align.CENTER)
        whole = button("", self.open_code, "flat", tooltip="Open in a window: the code beside the project's folders", icon="\U000f03cc")
        whole.set_valign(Gtk.Align.CENTER)
        name, folder = self.named(row.path)
        if row.old:
            folder.set_text(f"was {row.old}")
        for w in (name, folder, *self.counts(row.adds, row.dels), copy, whole):
            self.diff_title.append(w)
        base, now = self.base, self.now

        def go():
            rc, text = lib.git(self.path, "diff", diffview.context(os.path.join(self.path, row.path)), "-M", "--no-color", "--no-ext-diff", base, now, "--",
                               *([row.old] if row.old else []), row.path)
            if row.path == self.shown:
                GLib.idle_add(lambda: diffview.paint(self.diff, text if rc == 0 else "git diff failed", path=row.path) and False,
                              priority=GLib.PRIORITY_DEFAULT)   # (before a long file's layout is done)
        threading.Thread(target=go, daemon=True).start()

    def open_code(self):
        """The file in the Code window (codegui.py), against what it's compared with here."""
        import subprocess
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "codegui.py"), self.path, self.shown or "",
                          *(["--against", self.base] if self.base and self.source != "uncommitted" else [])], start_new_session=True)

    def copy_path(self, path):
        Gdk.Display.get_default().get_clipboard().set(path)
        self.say("Path copied", "ok")

    def pick_source(self, value):
        if value != self.source:
            self.source = value
            self.load()

    # ---- actions ------------------------------------------------------------------------------------
    def turn_on(self):
        lib.set_checkpoints(self.path, True)
        self.say("Checkpoints on: each turn from now on")
        self.paint_sources()

    def ask_rewind(self):
        """Asked once: the first press turns the button red, the same again within 3 s rewinds."""
        if self.armed != self.source:
            self.armed = self.source
            self.rewind_btn.add_css_class("armed")
            self.say("Press Rewind again to put the files back (a checkpoint of now is kept)", "bad", ARM_SECONDS)
            GLib.timeout_add_seconds(ARM_SECONDS, lambda: self.disarm() and False)
            return
        self.disarm()
        commit = self.base
        self.rewind_btn.set_sensitive(False)

        def go():
            ok, msg = lib.rewind(self.name, self.path, commit)
            GLib.idle_add(lambda: self.rewound(ok, msg) and False)
        threading.Thread(target=go, daemon=True).start()

    def ask_merge(self):
        if self.armed != "merge":
            self.disarm()
            self.armed = "merge"
            self.merge_btn.add_css_class("armed")
            self.say("Press Merge again to merge this branch into the project's", "bad", ARM_SECONDS)
            GLib.timeout_add_seconds(ARM_SECONDS, lambda: self.disarm() and False)
            return
        self.disarm()

        def go():
            ok, msg = lib.merge_worktree(self.worktree)
            GLib.idle_add(lambda: (self.say(msg, "ok" if ok else "bad", 8), self.load()) and False)
        threading.Thread(target=go, daemon=True).start()

    def rewound(self, ok, msg):
        self.say(msg, "ok" if ok else "bad", 6)
        self.load()

    def disarm(self):
        self.armed = None
        self.rewind_btn.remove_css_class("armed")
        if self.worktree:
            self.merge_btn.remove_css_class("armed")

    def commit(self):
        """Commit (commitgui.py) on the thread's folder: its path from the projects folder, which reaches
        any folder ("../dotfiles")."""
        import subprocess
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "commitgui.py"),
                          os.path.relpath(self.path, CODE), *([self.shown] if self.shown else [])],
                         start_new_session=True)
        self.close()

    def vscode(self):
        import subprocess
        subprocess.Popen(["code", self.path, *([os.path.join(self.path, self.shown)] if self.shown else [])],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()


def _hm(t):
    import time
    return time.strftime("%H:%M", time.localtime(t))


def make(name, *source):
    return AgentDiff(name, *source)


def main():
    if len(sys.argv) < 2:
        sys.exit("agentdiffgui.py <thread>")
    run(make(*sys.argv[1:3]), "panels.agentdiff", (1100, 680))


if __name__ == "__main__":
    main()
