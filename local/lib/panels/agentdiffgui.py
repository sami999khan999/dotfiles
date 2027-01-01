#!/usr/bin/env panel
# agentdiffgui.py — agentmux's Changes panel (Ctrl+Alt+G in agentmux: `agentmux diff`): which prompt of which thread
# changed what, a popup like every other panel (the screen blurred behind it; Esc or a click outside closes it).
#   agentdiffgui.py <thread> [prompts | prompt:<n> | uncommitted | commit | branch] [repo]
#   left   Prompts: every prompt of the project's threads (closed ones of the last days too) that changed files, the newest first ("Thread #2 · Prompt 21", its
#          time and words); one opens onto the files it changed, only its own (agentmux/prompts.py, from the agents' logs).
#          Not committed (against HEAD), its files under the prompts that changed them; Commits, each opening onto its files; Not pushed (on
#          main: against origin's) or Since main (on another branch: against where it left main)
#          A project of several repos side by side has them in a dropdown over these three: one is shown and
#          committed at a time (it opens on the first with changes)
#   right  the selected file's name, folder and counts, over its diff (diffview.py: the words that changed
#          picked out). Nothing changed: it says so, and leads to what there is to see (blank_page); the files'
#          list and Commit… are only there with something for them
#   bottom Rewind (on a prompt of this thread: the folder's files back to how they were as it was sent, so whatever came
#          after goes too; asks once, red; a checkpoint of now is made first), Commit… (commitgui.py on
#          the thread's folder), VS Code (opens the folder); a worktree thread also has Merge (its branch into
#          the project's current branch, asks once; refused with uncommitted work on either side)
# Checkpoints (lib.checkpoint) are made by agentmux as each turn starts, once on for the project: the button
# under the files turns them on when there are none. Everything here is git on local files: the agent hears
# nothing of it.
import os, sys, threading, time, types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "agentmux"))
from gtkkit import FadeViewport, Gdk, GLib, Gtk, Pango, Stays, View, box, button, clear, dropdown, label, run, scrolled
from gtkkit import themelib
import diffview
import folds
import lib
import prompts
import uiframe
import uikit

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
.diff-files > row.under { padding-left: 27px; }
.diff-by { color: #a9b1d6; font-weight: 700; }
.diff-when { color: #565f89; font-size: 9pt; }
.diff-note { padding: 6px 6px 6px 10px; border: 1px solid alpha(#3b4261, .7); }
"""


EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # git's own name for no files: what a first commit is against


KINDS = {"new": "A", "gone": "D", "moved": "R"}   # a prompt's file: git's letters (else M)
SLACK = 10   # seconds between a prompt's own time and its checkpoint's


PAGE = 100   # commits listed at a time
MANY = 3000   # new files: past this they're counted, not read (a project with 46,700, its build folders not in
              # .gitignore, was copied into git, 4.7 GB, before anything showed)


def new_files(path):
    """How many files git doesn't know yet (and isn't told to ignore)."""
    rc, out = lib.git(path, "ls-files", "-o", "--exclude-standard")
    return out.count("\n") + 1 if rc == 0 and out else 0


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


def since_base(path):
    """What the last tab shows, in words: (its name, the end of "12 files …", said when there's nothing). On the base branch
    itself that's what isn't pushed; on another, all it has that the base doesn't."""
    base = base_branch(path)
    name = base.removeprefix("origin/")
    if base != name and lib.git(path, "branch", "--show-current")[1] == name:
        return "Not pushed", "not pushed", "Everything is pushed"
    return f"Since {name or 'the start'}", f"changed since {name}", f"No changes since {name}"


def group(key, name, when, text, title, rows, prompt=None, base="", upto=""):
    """A prompt or a commit in the list. rows: its files, (letter, path, old path, adds, dels[, the lines, how many cut, the other
    working folder it's in or ""]), None: not
    asked yet; no name: its files alone, with no heading. prompt: prompts.py's; base, upto: the commits its files' diffs are between."""
    return types.SimpleNamespace(key=key, name=name, when=when, text=text, title=title, rows=rows, prompt=prompt, base=base, upto=upto)


def _number(n):
    return int(n) if n.isdigit() else 0


class AgentDiff(View):
    framed = False        # Modern: the files are on the window, the diff on its page (uiframe.split)
    icon = "\U000f08aa"   # file-compare
    interval = 0
    css = CSS
    hints = [("↑↓", "files"), ("Esc", "close")]

    def __init__(self, name, source="prompts", repo=""):
        super().__init__()
        self.name = name
        self.folder = lib.thread_dir(name) or ""   # the thread's; path: the repo shown, itself unless it holds several
        self.repos = lib.nested_repos(self.folder) if self.folder else []
        self.path = repo if repo in self.repos else self.repos[0] if self.repos else self.folder
        self.chosen = repo in self.repos or not self.repos   # else the first with changes, once read
        self.reading = 0
        self.title = "Changes"
        self.subtitle = f"{lib.project_name(self.folder)} · thread #{name.rsplit(lib.SEP, 1)[-1]}" if self.path else name
        self.want = int(source[7:]) if source.startswith("prompt:") else None   # the prompt it opens on (the chat's)
        self.source = source if source in ("uncommitted", "commit", "branch") else "prompts"   # ("uncommitted": the app's card)
        self.prompts, self.prompt = [], None   # those that changed files; whose file is shown
        self.groups, self.open, self.at = [], set(), None   # what's listed; the open ones' keys; (group, file) shown
        self.log = (0, 0, [])   # commits: how many, how many not pushed, those listed
        self.cps = []          # the thread's checkpoints, oldest first
        self.base = ""         # the commit compared against, and the snapshot of now
        self.now = ""
        self.last = None       # the last commit's subject and age
        self.shown, self.home = None, ""   # the file shown; the other working folder it's in
        self.armed = None
        st = lib.load_state()
        rec = st.get("sessions", {}).get(name) or st.get("app_threads", {}).get(name) or {}
        self.worktree, self.project = rec.get("worktree", ""), rec.get("project") or self.folder

    # ---- layout ---------------------------------------------------------------------------------------
    def build(self):
        self.repo_pick = box(True, 0)
        self.repo_pick.set_visible(bool(self.repos))
        self.sources = box(True, 0)
        self.files = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.files.add_css_class("diff-files")
        self.files.connect("row-selected", lambda _l, row: row is not None and self.show_diff(row))
        self.files.connect("row-activated", lambda _l, row: self.activated(row))
        self.summary = label("", "dim", ellipsize=True)
        self.summary.set_hexpand(True)
        self.total = box(False, 8)
        self.note = box(False, 8, classes=("diff-note",))   # no checkpoints yet: what they'd give, and the switch
        self.rewind_btn = button("Rewind", self.ask_rewind, "flat", "danger",
                                 tooltip="This folder's files back to how they were before this prompt: what came after it goes too, other threads' work as well")
        self.rewind_btn.set_sensitive(False)
        gap = box(False, 0)
        gap.set_hexpand(True)
        actions = box(False, 6, self.rewind_btn, gap, button("VS Code", self.vscode, "flat", tooltip="Open this file there"),
                      commit := button("Commit…", self.commit, "primary"))
        self.commit_btn = commit
        if self.worktree:   # a worktree thread: its branch into the main checkout's (asks once)
            self.merge_btn = button("Merge", self.ask_merge, "flat",
                                    tooltip="this worktree's committed work into the project's current branch")
            actions.insert_child_after(self.merge_btn, gap)
        file_list = scrolled(self.files)
        file_list.add_css_class("files-frame")   # Modern's border: outside of what fades at the edges
        self.listed = box(True, 10, box(False, 8, self.summary, self.total), file_list)
        self.unlisted = box(True, 0)   # in its place with no files: the buttons stay at the bottom
        self.unlisted.set_vexpand(True)
        self.unlisted.set_visible(False)
        left = box(True, 10, self.repo_pick, self.sources, self.listed, self.unlisted, self.note, actions, classes=("side",))
        left.set_size_request(340, -1)
        left.set_hexpand(False)   # set, so the file names' ellipsizing (hexpand) doesn't widen the column
        left.set_margin_end(4)
        self.diff = diffview.make()
        self.diff_title = box(False, 8, classes=("diff-head",))
        self.code = box(True, 10, self.diff_title, box(True, 0, diffview.framed(self.diff), classes=("diff-box",)))
        self.blank = box(True, 0)
        self.blank.set_vexpand(True)
        self.blank.set_visible(False)
        right = box(True, 0, self.code, self.blank)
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
            for w in (self.commit_btn, self.rewind_btn, self.note):
                w.set_visible(False)
            self.blank_page("That thread isn't running")
        else:
            self.rewind_btn.set_visible(False)
            self.commit_btn.set_visible(False)
            self.note.set_visible(False)
            self.show_blank(True)   # until it's read
            self.blank.append(uikit.loading("Reading the changes"))
            self.load()
        return page

    def paint_sources(self):
        clear(self.repo_pick)
        self.repo_pick.set_visible(bool(self.repos) and self.source != "prompts")   # (a prompt's files are of any of them)
        if self.repos:
            self.repo_pick.append(dropdown([(r, f"{os.path.basename(r)} \u00b7 {lib.git_branch(r, whole=True) or 'no branch'}") for r in self.repos],
                                           self.path, self.pick_repo))
        clear(self.sources)
        opts = [("prompts", "Prompts")]
        if self.now:
            opts.append(("uncommitted", "Not committed"))
        if self.last:
            opts.append(("commit", "Commits"))
        if self.on_branch or self.source == "branch":
            opts.append(("branch", since_base(self.path)[0]))
        self.sources.append(uikit.segments(opts, self.source, self.pick_source))
        clear(self.note)
        on = lib.checkpoints_on(self.folder)
        self.note.set_visible(self.source == "prompts" and not self.cps and not on and bool(self.now) and bool(self.prompts))   # (no git, no checkpoints)
        if not self.cps:   # nothing to go back to yet
            text = label("To undo what a prompt changed", "dim", wrap=True)
            text.set_max_width_chars(28)   # a wrapped label's natural width is its whole text: it widened the column
            text.set_hexpand(True)
            self.note.append(text)
            if not on:
                turn_on = button("Turn on", self.turn_on, tooltip="Rewind, from the next prompt on: this project's files are saved as each one is sent")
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
    def load(self, repo=""):
        """The checkpoints, a snapshot of now and the files changed against the chosen source (a thread: git)."""
        self.summary.set_text("Reading…")
        self.reading += 1
        this, wanted, paths = self.reading, self.source, [repo or self.path] if repo or self.chosen else self.repos

        def read(path):
            cps, source = lib.checkpoints(self.name, path), wanted
            many = new_files(path)
            now = lib.snapshot(path, new=many <= MANY)
            base = self.base_of(path, source, cps)
            upto = lib.git(path, "rev-parse", "HEAD")[1] if source == "commit" else now
            return path, cps, source, base, upto, (*self.around(path, now), many if many > MANY else 0), self.changed(path, base, upto) if base and upto else []

        def go():
            first = None
            made = prompts.of_project(self.project) if wanted in ("prompts", "uncommitted") else []
            who = prompts.uncommitted(self.folder, made) if wanted == "uncommitted" else {}
            for path in paths:
                got = read(path)
                first = first or got
                if got[-1]:
                    break
            else:
                got = first
            log = self.commits(got[0]) if wanted == "commit" else (0, 0, [])
            GLib.idle_add(lambda: this == self.reading and self.loaded(*got, made, who, log) and False)   # (not when another was picked meanwhile)
        threading.Thread(target=go, daemon=True).start()

    @staticmethod
    def commits(path, skip=0):
        """(how many the branch has, how many of them aren't pushed, the next PAGE: [(sha, short, when, by, parents, subject)])."""
        count = lambda *what: _number(lib.git(path, "rev-list", "--count", *what)[1])
        rc, out = lib.git(path, "log", f"--skip={skip}", f"-{PAGE}", "--format=%H%x1f%h%x1f%ct%x1f%an%x1f%P%x1f%s")
        log = [(s, short, int(at), who, up, said) for s, short, at, who, up, said in (l.split("\x1f", 5) for l in out.splitlines())] if rc == 0 and out else []
        return count("HEAD"), count("@{upstream}..HEAD"), log

    @staticmethod
    def around(path, now):
        """What else there is to see: (the last commit's subject and age or None, whether something isn't committed,
        the files changed on this branch)."""
        rc, said = lib.git(path, "log", "-1", "--format=%s%x09%cr")
        if rc != 0 or not said:
            return None, bool(now), 0
        subject, _, ago = said.rpartition("\t")
        dirty = bool(now) and lib.git(path, "diff", "--quiet", "HEAD", now)[0] != 0
        base = AgentDiff.base_of(path, "branch", [])
        return (subject, ago), dirty, len(lib.git(path, "diff", "--name-only", base, now)[1].splitlines()) if base and now else 0

    @staticmethod
    def base_of(path, source, cps):
        if source == "uncommitted":
            return lib.git(path, "rev-parse", "-q", "--verify", "HEAD")[1]
        if source == "commit":
            return lib.git(path, "rev-parse", "-q", "--verify", "HEAD^")[1] or EMPTY_TREE
        if source == "branch":
            base = base_branch(path)
            return lib.git(path, "merge-base", base, "HEAD")[1] if base else ""
        return ""

    @staticmethod
    def changed(where, base, now):
        """[(status letter, path, old path, adds, dels)] between two commits."""
        rc, names = lib.git(where, "diff", "--name-status", "-M", base, now)
        rc2, nums = lib.git(where, "diff", "--numstat", "-M", base, now)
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

    def loaded(self, path, cps, source, base, now, around, rows, made, who, log):
        self.path, self.chosen, self.prompts, self.prompt, self.who = path, True, made, None, who
        self.log, self.at, self.groups = log, None, []
        self.cps, self.source, self.base, self.now = cps, source, base, now
        self.last, dirty, on_branch, left_out = around
        self.on_branch, self.left_out, self.dirty = on_branch, left_out, dirty or bool(left_out)
        dirty = dirty or bool(left_out)
        self.commit_btn.set_visible(dirty)   # (nothing to commit: no button)
        self.paint_sources()
        clear(self.files)
        self.shown = None
        self.disarm()
        self.rewind_btn.set_visible(False)
        if source == "prompts":
            return self.show_prompts()
        if source == "commit" and log[2]:
            return self.show_commits()
        what = {"uncommitted": "not committed", "commit": "", "branch": since_base(self.path)[1]}[source]
        self.summary.set_text(f"{len(rows)} file{'s' * (len(rows) != 1)} {what}" + (f" · {left_out:,} new ones left out" if left_out else ""))
        self.summary.set_tooltip_text("Too many new files to read them all: a build folder git should ignore, as a rule" if left_out else None)
        if rows:
            self.groups = self.by_prompt(rows) if source == "uncommitted" and made else [group("", "", "", "", "", rows)]
            for g in self.groups:
                g.base, g.upto = base, now
            self.show_groups(self.groups[0])
            for w in self.counts(sum(_number(r[3]) for r in rows), sum(_number(r[4]) for r in rows)):
                self.total.append(w)
        elif not base:
            self.blank_page("Nothing to compare against" if now else "Not a git repository",
                            "Its first commit isn't made yet" if now and not self.last else None)
        else:
            title = {"uncommitted": "Everything is committed", "commit": "No commits yet",
                     "branch": since_base(path)[2]}[source]
            if left_out and source == "uncommitted":
                title = f"Only new files: {left_out:,}, too many to show"
            self.blank_page(title, "A build folder git should ignore, as a rule" if left_out and source == "uncommitted" else " · ".join(self.last) if self.last and source == "uncommitted" else None)

    def rows(self):
        return [r for r in self.files if isinstance(r, Gtk.ListBoxRow)]

    def file_row(self, st, path, old, adds, dels, wide):
        letter, cls = diffview.kind(" " + st)
        row = Gtk.ListBoxRow(child=box(False, 8, label(letter, "st", cls), *self.named(path), *self.counts(adds, dels, wide)),
                             tooltip_text=f"{old} \u2192 {path}" if old else path)
        row.path, row.old, row.adds, row.dels = path, old, adds, dels
        return row

    def by_prompt(self, rows):
        """What isn't committed, under the prompt that changed it, the newest first."""
        by, made = {}, {(p["no"], p["n"], p["ts"]): p for p in self.prompts}
        for r in rows:
            by.setdefault(tuple(self.who.get(os.path.relpath(os.path.join(self.path, r[1]), self.folder), ())), []).append(r)
        out = []
        for who, some in sorted(by.items(), key=lambda x: -x[0][2] if x[0] else 0):
            p = made.get(who, {})
            out.append(group(who, prompts.of_file(who), f"{len(some)} file{'s' * (len(some) != 1)}", p.get("text", ""), p.get("title", ""), some))
        return out

    def root_of(self, p):
        """The folder a prompt's file shown is in: the project's, this thread's own worktree, or another one the agent worked in."""
        return self.home or (self.folder if p["of"] == self.name else self.project)

    # ---- the list: prompts or commits, each opening onto its files ------------------------------------
    def show_prompts(self):
        self.groups = [group((p["thread"], p["n"]), prompts.of_file((p["no"], p["n"])), _when(p["ts"]), p["text"], p["title"],
                             [(KINDS.get(f["state"], "M"), f["place"], None, str(f["adds"]), str(f["dels"]), f["rows"], f["cut"], f["in"]) for f in p["files"]], prompt=p)
                       for p in self.prompts]
        mine = [g for g in self.groups if g.key[0] == self.name]
        first = next((g for g in mine if g.key[1] == self.want), None) if self.want else (mine or self.groups or [None])[0]
        want, self.want = self.want, None
        if not self.prompts:
            ways = [button("See what's not committed", lambda: self.pick_source("uncommitted"))] if self.dirty else []
            return self.blank_page("No prompt has changed a file yet", None, *ways)
        self.summary.set_text(f"{len(self.prompts)} prompt{'s' * (len(self.prompts) != 1)} changed files")
        self.summary.set_tooltip_text("Of this project's threads, the newest first")
        self.show_groups(first)
        if not first:   # (the list stays: another one is a click away)
            self.blank_page(f"Prompt {want} changed no files")
            self.listed.set_visible(True)
            self.unlisted.set_visible(False)

    def show_commits(self):
        """Every commit of the branch, the newest first, PAGE at a time; one's files are asked of git as it opens."""
        many, ahead, _log = self.log
        self.groups = self.commit_groups()
        self.summary.set_text(f"{many:,} commit{'s' * (many != 1)}" + (f" \u00b7 {ahead} not pushed" if ahead else ""))
        self.summary.set_tooltip_text("Of the branch this folder is on, the newest first")
        self.show_groups(self.groups[0])

    def commit_groups(self):
        _many, ahead, log = self.log
        return [group(sha, said, _when(at), f"{who} \u00b7 {short}" + (" \u00b7 not pushed" if i < ahead else ""), said,
                      None, base=f"{sha}^" if parents else EMPTY_TREE, upto=sha) for i, (sha, short, at, who, parents, said) in enumerate(log)]

    def show_groups(self, first):
        clear(self.total)
        self.show_blank(False)
        self.open = {first.key} if first else set()
        self.paint_groups()
        if first:
            self.select_in(first)

    def files_in(self, g):
        if g.rows is None:
            g.rows = self.changed(self.path, g.base, g.upto)
        return g.rows

    def paint_groups(self):
        chosen = self.at
        clear(self.files)
        for g in self.groups:
            if g.name:
                name = label(g.name, "diff-by", ellipsize=True)
                name.set_hexpand(True)
                words = box(True, 1, box(False, 8, name, label(g.when, "diff-when")), *([label(g.text, "diff-dir", ellipsize=True)] if g.text else []))
                words.set_hexpand(True)
                head = Gtk.ListBoxRow(child=box(False, 8, folds.caret(g.key, g.key in self.open), words), selectable=False,
                                      tooltip_text="\n".join(filter(None, (g.title, g.text[:400]))))
                head.group, head.more = g, False
                self.files.append(head)
                if g.key not in self.open:
                    continue
            rows = self.files_in(g)
            wide = tuple(max([len(r[i]) + 1 for r in rows if _number(r[i])], default=0) for i in (3, 4))
            for r in rows:
                row = self.file_row(*r[:5], wide)
                row.group, (row.rows, row.cut, row.home) = g, r[5:] or (None, 0, "")
                if row.home:
                    row.set_tooltip_text(f"{row.path}\nin {row.home.replace(lib.HOME, '~', 1)}")
                if g.name:
                    row.add_css_class("under")
                self.files.append(row)
                if (g.key, row.path) == chosen:
                    self.files.select_row(row)
            if not rows:
                self.files.append(none := Gtk.ListBoxRow(child=label("No files", "diff-dir"), selectable=False, activatable=False, css_classes=["under"]))
                none.group, none.more = None, False
        if self.source == "commit" and len(self.groups) < self.log[0]:
            older = Gtk.ListBoxRow(child=label("Older commits", "diff-when", xalign=.5), selectable=False)
            older.group, older.more = None, True
            self.files.append(older)

    def older(self):
        """The next commits, under those there are."""
        path, had, this = self.path, len(self.groups), self.reading

        def go():
            log = self.commits(path, had)
            GLib.idle_add(lambda: this == self.reading and had == len(self.groups) and came(log) and False)

        def came(log):
            view = self.files.get_ancestor(FadeViewport)
            opened, at = self.open, view and view.get_vadjustment()
            self.log = (log[0], log[1], self.log[2] + log[2])
            known = {g.key: g for g in self.groups}
            self.groups += [g for g in self.commit_groups() if g.key not in known]
            self.open = opened
            top = at.get_value() if at else 0
            self.paint_groups()
            if at:
                GLib.idle_add(lambda: at.set_value(top) and False)
        threading.Thread(target=go, daemon=True).start()

    def head_of(self, g):
        return next((r for r in self.rows() if r.group is g and not r.get_selectable()), None)

    def select_in(self, g):
        """One just opened: its first file."""
        row = next((r for r in self.rows() if r.group is g and r.get_selectable()), None)
        if row:
            self.show_blank(False)
            self.files.select_row(row)
            row.grab_focus()

    def activated(self, row):
        if row.get_selectable():
            return
        if row.more:
            return self.older()
        g = row.group
        self.open ^= {g.key}
        folds.fold(row, self.paint_groups, g.key)
        if g.key in self.open:
            self.select_in(g)
        elif (again := self.head_of(g)):   # (the keys go on from there)
            again.grab_focus()

    def around_of(self, p):
        """The checkpoints either side of a prompt: (the one as it was sent, the next one's commit or now)."""
        cps = lib.checkpoints(p["of"], self.path) if p["of"] else []
        before = [c for c in cps if c[2] <= p["ts"] + SLACK]
        after = [c for c in cps if c[2] > p["ts"] + SLACK]
        return before[-1] if before else None, after[0][1] if after else self.now

    def show_blank(self, on):
        for w, shown in ((self.blank, on), (self.unlisted, on), (self.code, not on), (self.listed, not on)):
            w.set_visible(shown)

    def blank_page(self, title, text=None, *ways):
        clear(self.blank)
        self.blank.append(uikit.empty("\uf00c" if ways else "\U000f08aa", title, Stays(text) if text else None, *ways))
        self.show_blank(True)

    def show_diff(self, row):
        g, prompt = row.group, row.group.prompt
        if self.at == (g.key, row.path):
            return
        if self.prompt is not prompt:
            self.disarm()
        self.at, self.shown, self.prompt, self.home = (g.key, row.path), row.path, prompt, row.home
        self.base = g.base
        self.back = self.around_of(prompt)[0] if prompt and prompt["of"] == self.name else None
        self.rewind_btn.set_visible(bool(self.back))
        self.rewind_btn.set_sensitive(bool(self.back))
        clear(self.diff_title)
        copy = button("", lambda: self.copy_path(row.path), "flat", tooltip="Copy its path", icon="\uf0c5")
        copy.set_valign(Gtk.Align.CENTER)
        whole = button("", self.open_code, "flat", tooltip="Open in agentmux: the code beside the project's folders", icon="\U000f03cc")
        whole.set_valign(Gtk.Align.CENTER)
        name, folder = self.named(row.path)
        if row.old:
            folder.set_text(f"was {row.old}")
        for w in (name, folder, *self.counts(row.adds, row.dels), copy, whole):
            self.diff_title.append(w)
        base, now, at = g.base, g.upto, self.at
        if row.rows:
            text = prompts.diff(row.rows) + (f"\n\u2026 {row.cut:,} more lines" if row.cut else "")
            GLib.idle_add(lambda: at == self.at and diffview.paint(self.diff, text, path=row.path) and False)
            return
        if prompt:   # its agent noted only the name: what became of it until the next prompt
            cp, now = self.around_of(prompt)
            base = cp and cp[1]
            if not base or not now or self.root_of(prompt) != self.path:
                diffview.paint(self.diff, "", empty="Its agent noted that it changed this file, not what", path=row.path)
                return

        def go():
            rc, text = lib.git(self.path, "diff", diffview.context(os.path.join(self.path, row.path)), "-M", "--no-color", "--no-ext-diff", base, now, "--",
                               *([row.old] if row.old else []), row.path)
            if at == self.at:
                GLib.idle_add(lambda: diffview.paint(self.diff, text if rc == 0 else "git diff failed", path=row.path) and False,
                              priority=GLib.PRIORITY_DEFAULT)   # (before a long file's layout is done)
        threading.Thread(target=go, daemon=True).start()

    def open_code(self):
        """The file in the app's files column (codeopen.py), against what it's compared with here."""
        import subprocess
        subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)), "codeopen.py"), self.root_of(self.prompt) if self.prompt else self.path, self.shown or "",
                          *(["--against", self.base] if self.base and self.source in ("commit", "branch") else [])], start_new_session=True)

    def copy_path(self, path):
        Gdk.Display.get_default().get_clipboard().set(path)
        self.say("Path copied", "ok")

    def pick_repo(self, repo):
        """(self.path changes once it's read: Rewind goes with what's shown.)"""
        self.disarm()
        self.load(repo)

    def pick_source(self, value):
        if value != self.source:
            self.source = value
            self.load()

    # ---- actions ------------------------------------------------------------------------------------
    def turn_on(self):
        lib.set_checkpoints(self.folder, True)
        self.say("On: from the next prompt")
        self.paint_sources()

    def ask_rewind(self):
        """Asked once: the first press turns the button red, the same again within 3 s rewinds."""
        if self.armed != self.back:
            self.armed = self.back
            self.rewind_btn.add_css_class("armed")
            self.say(f"Press Rewind again: all files back to how they were at {_when(self.back[2])}", "bad", ARM_SECONDS)
            GLib.timeout_add_seconds(ARM_SECONDS, lambda: self.disarm() and False)
            return
        self.disarm()
        commit = self.back[1]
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
                          os.path.relpath(self.path, CODE), *([self.shown] if self.shown and self.source == "uncommitted" else [])],
                         start_new_session=True)
        self.close()

    def vscode(self):
        import subprocess
        subprocess.Popen(["code", self.folder, *([os.path.join(self.root_of(self.prompt) if self.prompt else self.path, self.shown)] if self.shown else [])],
                         start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()


def _when(t):
    if not t:
        return ""
    at, today = time.localtime(t), time.localtime()
    return time.strftime("%H:%M" if at[:3] == today[:3] else "%-d %b %H:%M", at)


def make(name, *source):
    return AgentDiff(name, *source)


def main():
    if len(sys.argv) < 2:
        sys.exit("agentdiffgui.py <thread>")
    run(make(*sys.argv[1:4]), "panels.agentdiff", (0.80, 0.86))


if __name__ == "__main__":
    main()
