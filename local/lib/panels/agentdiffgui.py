#!/usr/bin/env panel
# agentdiffgui.py — agentmux's diff panel (Ctrl+Alt+G in agentmux: `agentmux diff`): what a thread changed in
# its folder, a popup like every other panel (the screen blurred behind it; Esc or a click outside closes it).
#   agentdiffgui.py <thread>
#   left   what to compare, in the dropdown: Last turn (its folder now against the checkpoint made as the
#          thread's last turn began), Since turn N (any earlier checkpoint), Uncommitted (against HEAD), Branch
#          (against where it left the base branch); under it the files changed, each with its +/- lines
#   right  the selected file's diff (diffview.py, as Commit draws it)
#   bottom Rewind (on a turn: the folder's files back to how they were as it began; asks once, red; a
#          checkpoint of now is made first, so it can be undone from the same list), Commit… (commitgui.py on
#          the thread's folder), VS Code (opens the folder); a worktree thread also has Merge (its branch into
#          the project's current branch, asks once; refused with uncommitted work on either side)
# Checkpoints (lib.checkpoint) are made by agentmux as each turn starts, once on for the project: the button
# at the left turns them on when there are none. Everything here is git on local files: the agent hears
# nothing of it.
import os, sys, threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import GLib, Gtk, Pango, View, box, button, clear, dropdown, label, run, scrolled
import diffview
import lib

CODE = os.path.expanduser(os.environ.get("PROJECTS_ROOT", "~/code"))   # Commit's projects folder (bin/projects ROOT)
ARM_SECONDS = 3
CSS = diffview.CSS + """
.diff-files { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.diff-files > row { padding: 3px 8px; }
.diff-files > row:selected { background: #292e42; }
button.small { padding: 2px 10px; min-height: 0; }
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
    icon = "\U000f08aa"   # file-compare
    interval = 0
    css = CSS
    hints = [("↑↓", "files"), ("Esc", "close")]

    def __init__(self, name):
        super().__init__()
        self.name = name
        self.path = lib.thread_dir(name) or ""
        self.title = "Changes"
        self.subtitle = f"{lib.project_name(self.path)} · thread #{name.rsplit(lib.SEP, 1)[-1]}" if self.path else name
        self.source = "turn"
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
        self.rewind_btn = button("Rewind", self.ask_rewind, "flat", "danger",
                                 tooltip="this folder's files back to how they were as that turn began (asks once)")
        self.rewind_btn.set_sensitive(False)
        gap = box(False, 0)
        gap.set_hexpand(True)
        actions = box(False, 6, self.rewind_btn, gap, button("Commit…", self.commit, "flat"),
                      button("VS Code", self.vscode, "flat"))
        if self.worktree:   # a worktree thread: its branch into the main checkout's (asks once)
            self.merge_btn = button("Merge", self.ask_merge, "flat",
                                    tooltip="this worktree's committed work into the project's current branch")
            actions.insert_child_after(self.merge_btn, gap)
        file_list = scrolled(self.files)
        file_list.add_css_class("files-frame")   # Modern's border: outside of what fades at the edges
        left = box(True, 10, self.sources, self.summary, file_list, actions, classes=("side",))
        left.set_size_request(340, -1)
        left.set_hexpand(False)   # set, so the file names' ellipsizing (hexpand) doesn't widen the column
        left.set_margin_end(4)
        self.diff = diffview.make()
        self.diff_title = label("", "dim", ellipsize=True)
        self.diff_title.set_ellipsize(Pango.EllipsizeMode.START)
        right = box(True, 10, self.diff_title, box(True, 0, scrolled(self.diff), classes=("diff-box",)))
        right.set_hexpand(True)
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
        if not self.cps:   # nothing per turn yet: say why, and offer it
            on = lib.checkpoints_on(self.path)
            note = ("Checkpoints are on: the next turn makes one." if on else
                    "No checkpoints: turn them on to see each turn's changes and rewind one.")
            text = label(note, "dim", wrap=True)
            text.set_max_width_chars(36)   # a wrapped label's natural width is its whole text: it widened the column
            text.set_margin_top(8)
            self.sources.append(text)
            if not on:
                turn_on = button("Turn on for this project", self.turn_on, "flat")
                turn_on.set_halign(Gtk.Align.START)
                self.sources.append(turn_on)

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
        for st, path, old, adds, dels in rows:
            letter, cls = diffview.kind(" " + st)
            row = Gtk.ListBoxRow()
            name = label(path, ellipsize=True)
            name.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
            line = box(False, 8, label(letter, "st", cls), name)
            if adds not in ("", "-", "0"):
                line.append(label(f"+{adds}", "adds"))
            if dels not in ("", "-", "0"):
                line.append(label(f"-{dels}", "dels"))
            row.set_child(line)
            row.path, row.old = path, old
            self.files.append(row)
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
            self.diff_title.set_text("")
            diffview.paint(self.diff, "", empty="(nothing changed)")

    def show_diff(self, row):
        if self.shown == row.path:
            return
        self.shown = row.path
        self.diff_title.set_text(f"{row.old} → {row.path}" if row.old else row.path)
        base, now = self.base, self.now

        def go():
            rc, text = lib.git(self.path, "diff", "-M", "--no-color", "--no-ext-diff", base, now, "--",
                               *([row.old] if row.old else []), row.path)
            if row.path == self.shown:
                GLib.idle_add(lambda: diffview.paint(self.diff, text if rc == 0 else "git diff failed") and False)
        threading.Thread(target=go, daemon=True).start()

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


def make(name):
    return AgentDiff(name)


def main():
    if len(sys.argv) < 2:
        sys.exit("agentdiffgui.py <thread>")
    run(make(sys.argv[1]), "panels.agentdiff", (1100, 680))


if __name__ == "__main__":
    main()
