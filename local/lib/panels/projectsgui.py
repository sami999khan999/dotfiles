#!/usr/bin/env python3
# projectsgui.py — the Projects panel (Super + Ctrl + P): every project in ~/code, from the `projects`
# list (~/code/.projects/projects.json, private), with its git details. Running it again closes it.
#
#   left   the ~/code tree, all of it or one GitHub account's / org's (the dropdown by the search): groups fold (←/→, Enter or a click on the group); a repo shows its branch and
#          a dot when it has uncommitted changes; a cloud for a listed project that isn't cloned on this
#          PC; ⚠ a local-only folder (no git remote: only the SSD and the HDD backup have it)
#   right  the selected project: its branch and what it needs, in the list's words; open it in VS Code, a terminal or agentmux;
#          Start / Stop it (r: `projects up` / `down` — its docker compose services, its dev commands in agentmux terminals,
#          VS Code; a green ▶ in the list while it runs); Sync, GitHub; what's rarely done in its ⋯ menu. Tabs:
#          Changes (what this PC and GitHub don't both have, each part with its button: files not committed, commits not
#          pushed by branch, what Sync would bring), Conflicts (only while there are any),
#          .env (its .env files: keys, what the example has that they lack, the encrypted copy for the other
#          PC — envgui.py's EnvEditor, as in the .env panel),
#          Graph (the history of every branch as lanes, like VS Code's Git Graph; or one branch) and
#          Branches (each local branch next to its remote: in sync / to push / to pull / diverged…).
#   + New  a new project (empty, from a template, or cloned: one of your GitHub repos not in the list yet,
#          or any URL; optionally a new GitHub repo), recorded
#          in the list. Clone missing: the listed projects that aren't on this PC, with progress.
#   setup  on a PC without the list: restore it from its repo URL and clone everything, or start a new one.
#
# Opening runs `projects scan` in the background (the list follows ~/code); selecting a project fetches
# it if its last fetch is over 10 minutes old, so "to pull" is current. The tabs' counts follow each repo's
# .git (a commit, push or fetch anywhere) and are redone when the workspace shows again (edits; a fetch of
# the repos not fetched for an hour). Every git call runs in a thread.
# The data, clone, new and pull are the `projects` command's.
import importlib.machinery, importlib.util, os, re, subprocess, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gtkkit import (Stays, Gdk, Gio, GLib, Gtk, Pango, View, box, button, clear, dropdown, icon, label, recolor, rgbf, rule_heading, wrap_box,
                    run, scrolled, setting_row, styled, switch, themelib)
from uiframe import LIST, card, mark, split, tile
from uikit import beside, busy, carded, empty, empty_row, failed, field, form_head, loading, part, tiles
from keys import fuzzy
import envgui
import folds
import popups

MODERN = True   # one layout in every style
from keysgui import marked

_loader = importlib.machinery.SourceFileLoader("projects", os.path.expanduser("~/.local/bin/projects"))
pj = importlib.util.module_from_spec(importlib.util.spec_from_loader("projects", _loader))
_loader.exec_module(pj)

AGENTMUX = os.path.expanduser("~/.local/bin/agentmux")
HIT = recolor("#7aa2f7")   # matched letters, as in the shortcut list
HISTORY = 300              # commits in the graph
STALE = 600                # seconds: an older fetch is redone when the project is selected
FOLDED = {"templates"}   # groups that start folded
LATEST = 12               # commits under a project that has nothing to push
STALE_ALL = 3600          # seconds: when the panel opens, repos fetched longer ago than this are fetched
# the list's tabs (1-4): every project, or only those that need something: work not on GitHub yet
# (uncommitted or unpushed), GitHub ahead of you (Sync brings it), what needs merging by hand
FILTERS = [("all", "All"), ("changes", "Changes"), ("behind", "Behind"), ("conflicts", "Conflicts")]
EMPTY = {"changes": "Everything is committed and pushed.", "behind": "Everything is up to date with GitHub.",
         "conflicts": "Nothing to merge by hand."}
G_PIN = "\U000f0403"             # a pinned project (nf-md-pin)
G_RUNNING = "\u25b6"            # ▶ a project running something (its compose services, its dev terminals)
RUNNING_EVERY = 10               # seconds between looks at what runs, while the panel shows
# a project's status (projects mark; the dropdown on its page): its name and colour, in pj.STATUSES' order
STATUS = {"in-progress": ("In progress", "#7aa2f7"), "active": ("Active", "#9ece6a"), "testing": ("Testing", "#73daca"),
          "blocked": ("Blocked", "#f7768e"), "planned": ("Planned", "#7dcfff"), "idea": ("Idea", "#bb9af7"),
          "paused": ("Paused", "#e0af68"), "done": ("Done", "#737aa2")}
BY_STATUS = "\u00a7status"       # the sort dropdown's "by status" (its other values: a folder tree, one status)
PINNED, FOUND = "\u00a7pinned", "\u00a7found"   # the pinned / search results' folders: they fold apart from the tree's
FOLDED.add(f"{BY_STATUS}/done")   # by status, Done starts folded
INDENT = 18 + 8                  # a tree level: .pj-glyph's width + the rows' spacing
G_OPEN, G_SHUT = "", ""         # folder open / closed
G_REPO = "\uf401"                # a git repo (nf-oct-repo), in the folders' icon column
G_MISSING, G_LOCAL = "", ""   # cloud download, warning
# graph: lane colours (Tokyo Night; the theme recolours them), lane width and row height in px
LANES = ["#7aa2f7", "#bb9af7", "#9ece6a", "#ff9e64", "#7dcfff", "#e0af68", "#73daca", "#f7768e"]
LANE_W, ROW_H, MAX_LANES = 14, 24, 10
NEW_FOLDER = "New folder…"
CSS = """
.tree > row { padding: 3px 10px; }
.tree > row.group-row { padding-top: 6px; }
.tree > row.hint-row { padding: 14px 10px; }
/* the tabs over the list: tighter than a page's, so four and Sync fit the column */
.pj-filters { padding: 0; }
.pj-filters .tab { padding: 6px 8px; }
.pj-filters .tab:disabled { color: #3b4261; background: transparent; }
button.pj-sync { padding: 4px 10px; }
button.pj-sync.busy { color: #6b8fe0; }   /* syncing: its progress, not greyed out (a click does nothing then) */
.pj-status { font-size: 9pt; }
.pj-glyph { min-width: 18px; }
.graph > row { padding: 0 10px 0 0; min-height: 24px; }
.graph > row:hover, .branch-list > row:hover { background: alpha(#292e42, .45); }
.branch-list > row { padding: 5px 4px; }
.hash { color: #e0af68; }
.chip { padding: 0 5px; font-size: 9pt; }
button.branch-chip { padding: 1px 6px; min-height: 0; margin-left: -6px; }
.branch-head { font-size: 9pt; }
/* the header's two cards, Status and Branches: side by side, the same width and height */
/* not ".card": GTK themes give that class a background of their own */
.pj-card { border: 1px solid alpha(#3b4261, .7); padding: 10px 14px; }
.card-title { color: #a9b1d6; font-weight: 700; }
/* main heads the branch card, the other branches under it, set off by a rule */
separator.branch-rule { background: alpha(#3b4261, .5); min-height: 1px; margin: 3px 0; }
.dot-col { min-width: 10px; }
button.branch-chip:hover { background: alpha(#c0caf5, .1); }
.chip-local { background: alpha(#6b8fe0, .2); color: #7aa2f7; }
.chip-remote { background: alpha(#565f89, .2); color: #565f89; }
.chip-remote.same { color: #a9b1d6; }
.chip-head { color: #9ece6a; border: 1px solid alpha(#9ece6a, .6); }
.chip-tag { background: alpha(#e0af68, .14); color: #e0af68; }
.state { padding: 1px 7px; background: alpha(#c0caf5, .06); }
.form-label { color: #a9b1d6; min-width: 120px; }
.tabs.inner { padding: 0; margin-top: 14px; }
/* the panel's own popups (Move, Delete…): a dimmed panel, a bordered card in the middle */
.folders { background: #16161e; border: 1px solid alpha(#3b4261, .7); }
.folders > row { padding: 4px 10px; }
.folders > row:selected { background: #292e42; }
button.danger-fill { background: alpha(#f7768e, .16); color: #f7768e; }
button.danger-fill:hover { background: alpha(#f7768e, .26); }
button.danger-fill:disabled { background: alpha(#c0caf5, .04); color: #565f89; }
.changes > row { padding: 2px 4px; }
.changes > row.activatable:hover { background: #292e42; }
.st { min-width: 22px; font-weight: 700; }
"""


# ---- the graph ----------------------------------------------------------------------------------
def graph_rows(commits):
    """Lanes for a topo-ordered history ([{"hash", "parents"}], newest first), one dict per commit:
    col (its lane), colour (an index), top / bottom: the lines in the row's upper / lower half as
    (from lane, to lane, colour index), width (lanes used). A lane is the commit it waits for: a commit
    takes the lane waiting for it (the others waiting join it), its first parent continues that lane
    and each other parent joins the lane already waiting for it, or opens one."""
    lanes, colours, rows, nxt = [], [], [], 0

    def free_lane():
        if None in lanes:
            return lanes.index(None)
        lanes.append(None)
        colours.append(0)
        return len(lanes) - 1

    for c in commits:
        h, parents = c["hash"], c["parents"]
        waiting = [i for i, x in enumerate(lanes) if x == h]
        if waiting:
            col = waiting[0]
        else:                       # a branch tip: a new lane
            col = free_lane()
            colours[col], nxt = nxt, nxt + 1
        top = [(i, col if x == h else i, colours[i]) for i, x in enumerate(lanes) if x is not None]
        colour, width = colours[col], len(lanes)
        for i in waiting:
            lanes[i] = None
        bottom = [(i, i, colours[i]) for i, x in enumerate(lanes) if x is not None]
        if parents:
            lanes[col] = parents[0]
            bottom.append((col, col, colour))
            for p in parents[1:]:
                if p in lanes:
                    j = lanes.index(p)
                else:
                    j = free_lane()
                    lanes[j], colours[j], nxt = p, nxt, nxt + 1
                bottom.append((col, j, colours[j]))
        width = max(width, len(lanes))
        while lanes and lanes[-1] is None:
            lanes.pop()
            colours.pop()
        rows.append({"col": col, "colour": colour, "top": top, "bottom": bottom, "width": width})
    return rows


def lane_x(i):
    return 9 + i * LANE_W


def draw_graph_row(cr, h, r, is_head):
    mid = h / 2
    cr.set_line_width(1.6)

    def edge(a, b, colour, y0, y1):
        if a >= MAX_LANES or b >= MAX_LANES:
            return
        cr.set_source_rgb(*rgbf(LANES[colour % len(LANES)]))
        cr.move_to(lane_x(a), y0)
        if a == b:
            cr.line_to(lane_x(b), y1)
        else:
            ym = (y0 + y1) / 2
            cr.curve_to(lane_x(a), ym, lane_x(b), ym, lane_x(b), y1)
        cr.stroke()
    for a, b, c in r["top"]:
        edge(a, b, c, 0, mid)
    for a, b, c in r["bottom"]:
        edge(a, b, c, mid, h)
    if r["col"] < MAX_LANES:
        x = lane_x(r["col"])
        cr.arc(x, mid, 4.5, 0, 6.3)
        if is_head:   # HEAD: a ring
            cr.set_source_rgb(*rgbf("#1a1b26"))
            cr.fill_preserve()
            cr.set_line_width(2.2)
        cr.set_source_rgb(*rgbf(LANES[r["colour"] % len(LANES)]))
        cr.stroke() if is_head else cr.fill()


def ref_chips(decor, remote_names, local_names, most=3):
    """%D ("HEAD -> dev, origin/dev, tag: v1") as chip labels: the first few, then "+N" (a commit many
    branches point at would otherwise push the subject out)."""
    chips = []
    for ref in filter(None, (r.strip() for r in decor.split(","))):
        if ref.startswith("HEAD -> "):
            chips.append(label("HEAD", "chip", "chip-head"))
            chips.append(label(ref[8:], "chip", "chip-local"))
        elif ref == "HEAD":
            chips.append(label("HEAD", "chip", "chip-head"))
        elif ref.startswith("tag: "):
            chips.append(label(ref[5:], "chip", "chip-tag"))
        elif ref.partition("/")[0] in remote_names:
            if ref.endswith("/HEAD"):
                continue
            same = ref.partition("/")[2] in local_names   # the local branch is here too: in step
            chips.append(label(ref, "chip", "chip-remote", *(("same",) if same else ())))
        else:
            chips.append(label(ref, "chip", "chip-local"))
    if len(chips) > most:
        names = ", ".join(c.get_text() for c in chips[most:])
        chips = chips[:most] + [label(f"+{len(chips) - most}", "chip", "chip-remote")]
        chips[-1].set_tooltip_text(names)
    for c in chips:   # cut here: an ellipsizing label would be squeezed to "…" by the subject next to it
        c.set_text(short(c.get_text(), 20))
    return chips


# ---- small helpers ------------------------------------------------------------------------------
def short(text, n):
    return text if len(text) <= n else text[:n - 1] + "…"


def web_url(url):
    """The repo's web page for an https or git@ remote ("" if it isn't a known host)."""
    u = url.removesuffix(".git")
    if u.startswith("git@"):
        host, _, path = u[4:].partition(":")
        u = f"https://{host}/{path}"
    return u if u.startswith("https://") else ""


def git_lines(path, *args):
    ok, out = pj.git(path, *args)
    return out.splitlines() if ok and out else []


def ago(secs):
    if secs is None:
        return "never checked"
    for n, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if secs >= n:
            return f"checked {int(secs // n)} {unit} ago"
    return "checked just now"


def tilde(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path.startswith(home) else path


def against_main(b):
    """(text, colour class, explanation) for how a local branch stands against main."""
    main = b.get("main")
    if b.get("vs_main") is None:
        return "", "dim", ""
    ahead, behind = b["vs_main"]
    if ahead:
        return f"{ahead} not in {main}", "sub", f"{ahead} commit{'s' * (ahead > 1)} on {b['name']} that {main} doesn't have yet"
    if behind:
        return f"in {main}", "dim", f"all of {b['name']} is in {main}; {main} has {behind} newer commit{'s' * (behind > 1)}"
    return f"same as {main}", "dim", f"{b['name']} and {main} are the same"


def other_repo(b, remotes):
    """The remote a branch not on this PC is on, when that's another repo than the project's own (origin), else ""."""
    return "" if b["local"] or "origin" not in remotes else \
        next((r for r in remotes if r != "origin" and b["name"].startswith(f"{r}/")), "")


def branch_state(b, alone=0):
    """(text, colour class) for a branch_states() row; alone: how many of its commits are on no remote (pj.unpushed)."""
    if not b["local"]:
        return "remote only", "dim"
    if b["gone"]:
        return "remote deleted", "red"
    if not b["upstream"]:
        return (f"↑{alone} to push", "amber") if alone else ("local only", "dim")
    if b["ahead"] and b["behind"]:
        return f"↑{b['ahead']} ↓{b['behind']} diverged", "red"
    if b["ahead"]:
        return f"↑{b['ahead']} to push", "amber"
    if b["behind"]:
        return f"↓{b['behind']} to pull", "cyan"
    return "in sync", "green"


def para(text, *classes):
    """A popup's paragraph: wraps at the card's width instead of widening it."""
    l = label(text, *classes, wrap=True)
    l.set_max_width_chars(62)
    l.set_wrap_mode(Pango.WrapMode.WORD_CHAR)   # a long path breaks too
    return l


def sync_summary(reps):
    """One line for what pj.sync() did across one or more repos."""
    n = lambda key: sum(len(r[key]) for r in reps)
    bits = [f"{n('updated')} branch{'es' * (n('updated') != 1)} updated"]
    if n("created"):
        bits.append(f"{n('created')} new")
    if n("deleted"):
        bits.append(f"{n('deleted')} deleted (gone on GitHub, all in another branch there)")
    skipped = [f"{b} ({why})" for r in reps for b, why in r["skipped"]]
    if skipped:
        bits.append("skipped " + ", ".join(skipped[:3]) + ("…" if len(skipped) > 3 else ""))
    if n("diverged"):
        bits.append(f"{n('diverged')} diverged: see Conflicts")
    errors = [r["error"] for r in reps if r["error"]]
    if errors:
        if len(errors) == len(reps):
            return "GitHub couldn't be reached" if len(reps) > 1 else f"GitHub couldn't be reached ({errors[0]})"
        bits.append(f"{len(errors)} couldn't be reached ({errors[0]})")
    bits += sorted({r["note"] for r in reps if r["note"]})
    return ", ".join(bits)


def set_health(p, h):
    """A Project's numbers from pj.health(). Set in one dict update: it's called from git threads, and
    field by field the tree, painted meanwhile on the main thread, could show half old, half new."""
    p.__dict__.update(branch=h["branch"], dirty=h["dirty"], unpushed=h["unpushed"], main=h["main"], behind=h["behind"],
                      out_of_date=h["out_of_date"], conflicts=h["diverged"] + h["unmerged"],
                      to_sync=h["to_sync"], behind_branches=h["behind_branches"], new_branches=h["new_branches"])


def recount(p):
    """Its numbers read again. Two at once (a watch and the live look): the one that began last is right."""
    p.asked = mine = p.asked + 1
    h = pj.health(p.rel)
    if p.asked == mine:
        set_health(p, h)


def needs(p):
    """What a project needs, in the words the list and its page both say: [(words, colour class, explanation)]."""
    s = lambda n, one, many: f"{n} {one if n == 1 else many}"
    return [(words, cls, tip) for show, words, cls, tip in (
        (p.dirty, f"{p.dirty} changed", "amber", s(p.dirty, "file isn't", "files aren't") + " committed"),
        (p.unpushed, f"{p.unpushed} to push", "amber", s(p.unpushed, "commit is", "commits are") + " only on this PC"),
        (p.to_sync, f"{p.to_sync} to pull", "cyan", "behind GitHub: " + ", ".join(
            f"{b} ↓{n}" for b, n in sorted(p.behind_branches.items())) + " (Sync brings them down)"),
        (p.new_branches, s(p.new_branches, "new branch", "new branches"), "cyan", "on GitHub, not here yet (Sync makes them)"),
        (p.conflicts, f"⚠ {p.conflicts} to merge", "red", "needs merging by hand: see its Conflicts tab")) if show]


HEX = {"amber": "#e0af68", "cyan": "#7dcfff", "red": "#f7768e"}


MAX_CHANGES = 300   # rows in the Changes tab: a build folder git doesn't ignore is 46,000 files, and drawing them all froze the panel


def status_lines(path):
    """`git status --porcelain` lines as git writes them: XY, a space, the path. Not git_lines(): its
    strip() takes the first line's leading space (" M a.txt", modified but not staged) with it."""
    try:
        r = subprocess.run(["git", "-C", path, "status", "--porcelain=v1", "-uall"], capture_output=True,
                           text=True, timeout=20, env=dict(os.environ, GIT_OPTIONAL_LOCKS="0"))
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [l for l in r.stdout.splitlines() if len(l) > 3]


def children(widget):
    child = widget.get_first_child()
    while child is not None:
        yield child
        child = child.get_next_sibling()


class Project:
    """One project row: rel (path under ~/code), kind repo / missing / local, the list's entry."""
    def __init__(self, rel, kind, entry):
        self.rel, self.kind, self.entry = rel, kind, entry
        self.path = f"{pj.ROOT}/{rel}"
        self.name = os.path.basename(rel)
        self.dirty = 0      # changed files (count_changes, live)
        self.unpushed = 0   # commits on no remote
        self.asked = 0      # recount(): how often it was asked
        self.main, self.behind = "", 0   # the main branch, and how far it's behind origin's (last fetch)
        self.out_of_date = 0   # what Sync would bring (branches behind GitHub, branches new there)
        self.to_sync, self.behind_branches, self.new_branches = 0, {}, 0   # its commits, by branch; new branches
        self.conflicts = 0     # diverged branches + files left with conflicts: merging by hand
        self.branch = pj.current_branch(self.path) if kind == "repo" else ""


def status_pick(current, on_change):
    """The status dropdown: each with its colour's dot, the same as in the list, so its menu is also what the dots mean."""
    names = {"No status": "", **{name: colour for name, colour in STATUS.values()}}
    dd = dropdown([("", "No status")] + [(k, name) for k, (name, _c) in STATUS.items()], current, on_change)
    dd.set_enable_search(False)   # (nine words)
    dd.add_css_class("pj-mark-pick")

    def dress(dot, name):
        colour = names.get(name.get_text(), "")
        dot.set_markup(f"<span foreground='{recolor(colour or '#565f89')}'>{chr(0x25cf) if colour else chr(0x25cb)}</span>")

    def made(ticked):
        def setup(_f, item):
            item.set_child(box(False, 8, label("", "pj-dot"), label(""), *([icon("\uf00c", "tick", size=14)] if ticked else [])))
            if ticked:
                item.get_child().get_last_child().set_halign(Gtk.Align.END)
                item.get_child().get_last_child().set_hexpand(True)

        def bind(_f, item):
            dot, name = list(children(item.get_child()))[:2]
            name.set_text(item.get_item().get_string())
            dress(dot, name)
            if ticked:
                item.get_child().get_last_child().set_opacity(1 if dd.get_selected_item() == item.get_item() else 0)
        f = Gtk.SignalListItemFactory()
        f.connect("setup", setup)
        f.connect("bind", bind)
        return f
    dd.set_factory(made(False))
    dd.set_list_factory(made(True))
    return dd


def owner_of(p):
    """The owner filter's key for a project: its GitHub account or org (lower case: GitHub ignores case),
    §other for a remote elsewhere, §local for a folder with no remote."""
    if p.kind == "local":
        return "§local"
    repo = pj.github_repo(p.entry.get("url", ""))
    return repo.split("/")[0].lower() if repo else "§other"


def load_projects(known=()):
    """known: the projects as they were. One that's still there stays the same object, with its numbers: git threads hold on
    to it, and a new one would show none until it's counted."""
    data = pj.load()
    known = {(p.rel, p.kind): p for p in known}
    out = {}

    def add(e, kind):
        p = known.get((e["path"], kind))
        if p:
            p.entry, p.branch = e, pj.current_branch(p.path) if kind == "repo" else ""
        out[e["path"]] = p or Project(e["path"], kind, e)
    for e in data["projects"]:
        add(e, "repo" if pj.is_repo(f"{pj.ROOT}/{e['path']}") else "missing")
    for e in data["local_only"]:
        add(e, "local")
    return [out[k] for k in sorted(out)]


class Projects(View):
    title, subtitle = "Projects", ""
    icon = "\uea62"
    interval = 2   # refresh(): the shown project's git status, live
    css = CSS + envgui.CSS
    framed = False   # Modern: the list is on the frame, the page on its card (uiframe.split)
    hints = [("Enter", "VS Code"), ("t", "terminal"), ("a", "agent"), ("r", "start / stop"), ("c", "commit"), ("s", "sync"), ("u", "push"), ("p", "pin"), ("m", "move"), ("n", "new"),
             ("Tab", "next tab"), ("←→", "fold"), ("/", "search"), ("?", "ask")]

    def __init__(self):
        super().__init__()
        self.projects = load_projects()
        self.list_seen = self.list_stamp()
        self.folded = set(FOLDED)
        self.open_repos = set()   # (project, remote): another repo's branches, shown (Branches tab)
        self.selected = None          # rel of the project shown on the right
        self.ref = ""                 # the graph's branch ("" = every branch)
        self.gen = 0                  # detail loads: only the newest one draws
        self.rows = {}                # rel -> (row, dot label) for in-place updates
        self.fetched = {}             # rel -> when a fetch was last tried
        self.unreached = set()        # those whose last fetch failed (offline)
        self.working = {}             # rel -> what runs on it (a push, a sync…), one at a time
        self.locks = {}               # rel -> its lock: two gits writing in one repo fail each other
        self.fetching = set()
        self.fetched_all = 0          # when the stale repos were last fetched (on opening; again on showing, at most hourly)
        self.counted_all = time.time()   # when every repo was last counted (again on showing, at most every 2 min)
        self.watches = {}             # rel -> its .git's file monitors (watch_repos)
        self.git_moved = set()        # repos whose .git changed: counted again shortly (or once shown)
        self.git_timer = 0
        self.counting, self.count_again = threading.Lock(), False   # count_changes() runs / asked again meanwhile
        self.running, self.running_at = {}, 0   # pj.running_all(): what each project runs; when it was looked at
        self.shown_rel = None         # the project on the page: the same one again isn't blanked first
        self.tree_seen = None         # what the tree shows (paint_tree skips a repaint that changes nothing)
        self.branch_names = []        # for the graph's branch filter
        self.org = ""                 # the tree's owner filter: an owner_of() key ("" = every owner)
        self.syncing = False          # Sync all is running
        self.sync_done = (0, 0)       # its progress: (repos done, of)
        self.filter = "all"           # the list's tab (FILTERS)
        self.busy = False             # a clone / create is running
        self.stop = None              # the clone run's stop event
        self.clones = {}              # rel -> "" while it's cloned from its page, or why that failed
        self.start = None             # the New form's "Start from" (None until it's built)
        self.gh_admin = {}            # owner/name -> may this account delete it on GitHub
        self.pinned = pj.load()["pinned"]
        self.marks = pj.load()["status"]   # rel -> its status (STATUS)
        self.sort = ""                # the sort dropdown: "" the folders, BY_STATUS, or one status's projects only

    # ---- layout ----------------------------------------------------------------------------------
    def header_extra(self):
        self.new_btn = button("New" if MODERN else "+ New", self.show_new, "flat", tooltip="n: a new project", icon=styled("\uf067"))
        ask = button("Ask", self.ask, "flat", tooltip="?: a read-only chat about your projects", icon=styled("\U000f0674"))
        self.missing_btn = button("", self.clone_missing, "flat", tooltip="clone the listed projects that aren't here")
        self.update_counts()
        return [self.missing_btn, ask, self.new_btn]

    def build(self):
        self.search = Gtk.Entry(placeholder_text=styled("Search projects") or "/ search", hexpand=True)
        self.search.connect("changed", lambda *_: self.search_changed())
        self.search.connect("activate", lambda *_: self.focus_list())
        self.search.set_icon_tooltip_text(Gtk.EntryIconPosition.SECONDARY, "clear (Esc)")
        self.search.connect("icon-release", lambda e, _pos: (e.set_text(""), e.grab_focus()))
        down = Gtk.EventControllerKey()
        down.connect("key-pressed", lambda _c, k, _code, _s: k == Gdk.KEY_Down and self.focus_list())
        self.search.add_controller(down)
        self.tree = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        self.tree.add_css_class("tree")
        self.tree.set_activate_on_single_click(False)
        self.tree.connect("row-selected", lambda _l, row: row and self.picked(row))
        self.tree.connect("row-activated", lambda _l, row: self.activated(row))
        click = Gtk.GestureClick()   # a single click on a group folds it
        click.connect("released", self.tree_clicked)
        self.tree.add_controller(click)
        self.org_box = box(False, 0)   # the owner filter, above the search (paint_orgs)
        self.filter_btns = {}
        bar = box(False, 0, classes=("chips",) if MODERN else ("tabs", "pj-filters"))
        for i, (key, _name) in enumerate(FILTERS, 1):
            self.filter_btns[key] = button("", lambda k=key: self.set_filter(k), "tab", tooltip=str(i))
            bar.append(self.filter_btns[key])
        bar.append(Gtk.Box(hexpand=True))
        self.sync_btn = button("\uf021 Sync", self.sync_all, "flat", "pj-sync",
                               tooltip="Sync every project: GitHub's changes down, every branch (never merges, "
                                       "pushes or touches uncommitted work)")
        bar.append(self.sync_btn)
        self.sort_box = box(False, 0)   # the sort dropdown, under the tabs (paint_sort)
        if MODERN:   # the search with Sync beside it, the filters as one control, the two dropdowns side by side
            bar.remove(self.sync_btn)
            bar.remove(bar.get_last_child())
            for b in self.filter_btns.values():
                b.remove_css_class("tab")
                b.add_css_class("chip")
                b.set_hexpand(True)
            picks = box(False, 6, self.org_box, self.sort_box, classes=("pj-picks",))
            picks.set_homogeneous(True)
            top = box(True, 8, box(False, 6, self.search, self.sync_btn), bar, picks)
        else:
            picks = box(False, 6, self.org_box, self.sort_box)   # side by side: two more projects in the list
            picks.set_homogeneous(True)
            top = box(True, 6, self.search, bar, picks)
        top.set_margin_bottom(8)
        left = box(True, 0, top, scrolled(self.tree))
        left.add_css_class("side")
        left.set_size_request(LIST - 2 * 8 if MODERN else 400, -1)   # (its margins)
        left.set_hexpand(False)   # its rows expand; without this the column takes a share of the spare width
        for edge in ("start", "end", "top"):
            getattr(left, f"set_margin_{edge}")(14 if not MODERN else 4 if edge == "top" else 8)

        self.pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, hexpand=True, vexpand=True,
                               hhomogeneous=False)
        self.pages.add_named(self.build_detail(), "detail")
        self.pages.add_named(self.build_new(), "new")
        self.pages.add_named(self.build_setup(), "setup")
        self.pages.add_named(self.build_progress(), "progress")
        self.pages.add_named(empty(self.icon, "No project chosen", "Pick one on the left"), "empty")
        for name in ("detail", "new", "setup", "progress", "empty"):
            page = self.pages.get_child_by_name(name)
            for edge in ("start", "end", "top") + (("bottom",) if MODERN else ()):   # Modern: its card clear of the page's edge
                getattr(page, f"set_margin_{edge}")(20)

        self.paint_orgs()
        self.paint_sort()
        self.paint_tree()
        self.watch_repos()
        if os.path.exists(pj.LIST):
            self.pages.set_visible_child_name("empty")
            self.wait_for("project")   # the first one's page, picked by focus_list below
            threading.Thread(target=self.background, daemon=True).start()
        else:
            self.show_setup()
        GLib.idle_add(lambda: (self.update_counts(), self.focus_list()) and False)
        # the panel's popups (Move, Delete…) are a card over the dimmed panel, not windows of their own:
        # a window of this class would be tiled on the workspace like the panel itself
        self.dialog = popups.Layer(560)
        self.content = split(left, box(True, 0, self.pages)) if MODERN else box(False, 0, left, self.pages)
        return self.content

    def build_detail(self):
        self.heading = label("", "heading", ellipsize=True)
        self.where = label("", "dim", ellipsize=True)
        # the name row: Pin, Move… and the deletes at its right end, away from the everyday buttons
        self.manage = box(False, 4)
        self.manage.set_valign(Gtk.Align.START)
        self.title_col = box(True, 0, self.heading, self.where)
        self.title_col.set_hexpand(True)
        # two cards across the page's width: Status (the checked-out branch's state, the remotes) and
        # Branches (every local branch against main; a click on one shows its history, Graph)
        # the state chips wrap onto a second line rather than widen the card (and the window, on a small screen)
        self.chips = wrap_box(8, 6)
        self.fetched_lbl = label("", "dim")
        self.urls = box(True, 2)
        self.note = label("", "sub" if MODERN else "amber", wrap=True)
        self.away = box(True, 0)   # in the tabs' place, when there's no git here: what to do about it
        self.status = box(True, 8, self.card_head("Status", self.fetched_lbl), self.chips, self.urls, self.note,
                          classes=("pj-card",))
        self.cards = box(False, 12, self.status)
        self.cards.set_homogeneous(True)
        self.cards.set_margin_top(14)
        self.actions = box(False, 8)
        self.actions.set_margin_top(14)

        self.tab_btns = {}
        bar = box(False, 0, classes=("tabs", "inner"))
        for name, title in (("changes", "Changes"), ("branches", "Branches"), ("graph", "Graph"), ("env", ".env"),
                            ("conflicts", "Conflicts")):
            b = button(title, lambda n=name: self.switch_tab(n), "tab")
            self.tab_btns[name] = b
            bar.append(b)
        self.tab_btns["conflicts"].set_visible(False)   # (paint_conflicts)
        self.filter_box = box(False, 8)
        self.filter_box.set_margin_start(16)
        self.filter_box.set_valign(Gtk.Align.CENTER)
        bar.append(self.filter_box)
        self.tabs_bar = bar

        self.graph = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.graph.add_css_class("graph")
        self.branch_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.branch_list.add_css_class("branch-list")
        self.branch_list.connect("row-activated", lambda _l, row: self.fold_repo(row.repo) if row.repo else self.show_graph_of(row.ref, tab=True))
        self.tab_pages = Gtk.Stack(transition_type=Gtk.StackTransitionType.NONE, vexpand=True,
                                   hhomogeneous=False)   # sized by the shown tab, not the widest one
        self.change_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.change_list.add_css_class("changes")
        self.change_list.connect("row-activated", lambda _l, row: hasattr(row, "path") and self.ask_commit(row.path))   # its diff in Commit
        self.tab_pages.add_named(scrolled(self.change_list), "changes")
        self.conflict_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, css_classes=["changes"])
        self.tab_pages.add_named(scrolled(self.conflict_list), "conflicts")
        self.env_page = box(True, 8, classes=("pj-env",))
        self.env_editor = envgui.EnvEditor(self.say, lambda rel: self.load_env(rel))
        self.tab_pages.add_named(scrolled(self.env_page), "env")
        self.tab_pages.add_named(scrolled(self.graph), "graph")
        self.tab_pages.add_named(scrolled(self.branch_list), "branches")
        self.tab_pages.set_margin_top(6)
        self.live = None   # the shown project's (status, HEAD, refs) at the last look: refresh() redraws on a change
        self.live_busy = False
        self.switch_tab("changes")
        if MODERN:   # no cards: the state is under the name, the branches have their tab, the page is the tab's
            for w in (self.heading, self.where, self.fetched_lbl, self.urls, self.chips, self.note):
                w.get_parent().remove(w)
            self.heading.add_css_class("display")
            self.heading.set_hexpand(True)
            self.chips = wrap_box(8, 2)   # (one line of words, no chips: say_state)
            self.chips.add_css_class("pj-facts")
            self.chips.set_size_request(-1, 20)   # there before git has answered: nothing below it jumps
            self.manage.set_valign(Gtk.Align.CENTER)
            # after Overview: the project's mark, its name over its state in one line of words, its controls at the end;
            # the tabs on a card with the rest of the height. Where it is only repeats the name: in its tooltip
            self.mark_slot = box(False, 0)
            self.mark_slot.set_valign(Gtk.Align.CENTER)
            names = box(True, 2, self.heading, self.chips)
            names.set_hexpand(True)
            self.note.set_margin_top(12)
            self.away.set_margin_top(16)
            self.actions.set_margin_top(16)
            self.tabs_bar.remove_css_class("inner")
            tabs = box(True, 0, self.tabs_bar, self.tab_pages, classes=("pj-tabcard",))   # (on the page itself: a card there was a frame in a frame)
            tabs.set_vexpand(True)
            tabs.set_margin_top(16)
            self.tabs_card = tabs
            return box(True, 0, box(False, 14, self.mark_slot, names, self.manage), self.note, self.actions, tabs, self.away)
        return box(True, 0, box(False, 12, self.title_col, self.manage), self.cards, self.actions, self.tabs_bar,
                   self.tab_pages, self.away)

    def card_head(self, title, right):
        """A card's title line: its name, dim text at the right end."""
        right.set_hexpand(True)
        right.set_xalign(1.0)
        return box(False, 8, label(title, "card-title"), right)

    def switch_tab(self, name):
        self.tab = name
        self.tab_pages.set_visible_child_name(name)
        for n, b in self.tab_btns.items():
            (b.add_css_class if n == name else b.remove_css_class)("on")
        self.filter_box.set_visible(name == "graph")

    def leave_text(self):
        """A click outside a text field: out of the search, to the list (the panel's keys t, a, c… work there)."""
        w = self.window.get_focus()
        if w is not None and (w is self.search or w.is_ancestor(self.search)):
            self.focus_list()
        else:
            super().leave_text()

    def search_changed(self):
        """The cross at the search's right end, while there's something to clear."""
        self.search.set_icon_from_icon_name(Gtk.EntryIconPosition.SECONDARY,
                                            "edit-clear-symbolic" if self.search.get_text() else None)
        self.paint_tree()

    def focus_list(self):
        row = self.tree.get_selected_row() or self.first_project() or self.tree.get_row_at_index(0)
        if row:
            self.tree.select_row(row)
            row.grab_focus()
        if not self.current():
            self.ready("project")
        return True

    def first_project(self):
        """The first project row (the panel opens on it rather than on the first group)."""
        i = 0
        while (row := self.tree.get_row_at_index(i)) is not None:
            if row.kind == "project":
                return row
            i += 1
        return None

    def update_counts(self):
        n = {k: sum(p.kind == k for p in self.projects) for k in ("repo", "missing", "local")}
        bits = [f"{len(self.projects)} projects"]
        if n["local"]:
            bits.append(f"{n['local']} not on GitHub")
        if self.host:
            self.set_subtitle(" · ".join(bits) if self.projects else "no list yet")
        self.missing_btn.set_label(f"Clone missing ({n['missing']})")
        self.missing_btn.set_visible(n["missing"] > 0)
        self.new_btn.set_visible(os.path.exists(pj.LIST))

    # ---- background: scan the folder, then each repo's changed files ------------------------------
    def background(self):
        lines = pj.scan(quiet=True)
        if lines:
            GLib.idle_add(self.reload)
        self.count_changes()

    def list_stamp(self):
        try:
            return os.stat(pj.LIST).st_mtime_ns
        except OSError:
            return None

    def disk_changed(self):
        """A listed project cloned or gone since the panel looked (a stat per project: cheap enough for
        refresh's every 2 s)."""
        return any((p.kind == "repo") != pj.is_repo(p.path) for p in self.projects if p.kind in ("repo", "missing"))

    def reload(self, select=None):
        self.list_seen = self.list_stamp()
        self.projects = load_projects(self.projects)
        data = pj.load()
        self.pinned, self.marks = data["pinned"], data["status"]
        self.paint_orgs()
        self.paint_sort()
        if select:
            self.selected = None
            parts = select.split("/")
            for i in range(1, len(parts)):
                self.folded.discard("/".join(parts[:i]))
        self.paint_tree()
        self.update_counts()
        self.watch_repos()
        if select:
            self.select_rel(select)
        threading.Thread(target=self.count_changes, daemon=True).start()
        self.check_running()
        return False

    def check_running(self):
        """What each project runs (two calls: docker compose ls, tmux), in a thread: the ▶ in the list, the
        Start / Stop button."""
        self.running_at = time.time()

        def go():
            found = pj.running_all()
            GLib.idle_add(self.got_running, found)
        threading.Thread(target=go, daemon=True).start()

    def got_running(self, found):
        if found != self.running:
            self.running = found
            self.paint_tree(keep_scroll=True)
            p = self.current()
            if p and self.pages.get_visible_child_name() == "detail":
                self.paint_actions(p)
        return False

    # ---- the tabs' counts follow every repo: a watch on its .git, nothing polled -------------------
    def watch_repos(self):
        """A commit, checkout, pull, push or fetch anywhere (VS Code, a terminal, an agent) writes in the
        repo's .git (index, HEAD, its branches): that repo is counted again (git_changed).
        Edits alone don't touch .git: those are counted when the workspace shows (shown_changed)."""
        want = {p.rel: p.path for p in self.projects if p.kind == "repo"}
        for rel in [r for r in self.watches if r not in want]:
            for m in self.watches.pop(rel).values():
                m.cancel()
        for rel, path in want.items():
            if rel not in self.watches:
                self.watch(rel, path)

    def watch(self, rel, path):
        """A monitor sees only its own folder, and feat/x is a file in refs/heads/feat: every folder of the branches, of
        each remote too; again when one is made or goes."""
        old, now = self.watches.get(rel, {}), {}
        git = pj.git_dir(path)
        folders = [git]
        for top in ("refs/heads", "refs/remotes"):
            folders += [d for d, _dirs, _files in os.walk(os.path.join(git, top))]
        for d in folders:
            m = old.pop(d, None)
            if m is None:
                m = Gio.File.new_for_path(d).monitor_directory(Gio.FileMonitorFlags.WATCH_MOVES, None)
                m.connect("changed", lambda _m, f, new, what, r=rel, p=path, d=d: self.git_changed(r, p, d, new or f, what))
            now[d] = m
        for m in old.values():
            m.cancel()
        self.watches[rel] = now

    def git_changed(self, rel, path, folder, file, what):
        """file: by its new name when it's a rename (git writes x.lock, then calls it x)."""
        name = file.get_basename()
        if name.endswith(".lock") or name in ("FETCH_HEAD", "gc.log", "gc.pid"):   # (what a fetch brings moves a branch, which tells)
            return
        made = what in (Gio.FileMonitorEvent.CREATED, Gio.FileMonitorEvent.MOVED_IN)
        if rel in self.watches and "/refs/" in folder + "/" and (file.get_path() in self.watches[rel] or made and os.path.isdir(file.get_path())):
            self.watch(rel, path)
        self.git_moved.add(rel)
        self.count_soon()

    def count_soon(self):
        if self.git_moved and not self.git_timer and getattr(self.host, "shown", True):   # a burst of writes: one count
            self.git_timer = GLib.timeout_add(1000, self.count_moved)

    def count_moved(self):
        self.git_timer = 0
        busy_now = {r for r in self.git_moved if self.syncing or r in self.fetching or r in self.working}
        moved = [p for p in self.projects if p.kind == "repo" and p.rel in self.git_moved - busy_now]
        self.git_moved = busy_now   # (counted once that's done, never forgotten)
        if moved:
            def go():
                with ThreadPoolExecutor(4) as pool:
                    list(pool.map(recount, moved))
                GLib.idle_add(lambda: self.paint_tree(keep_scroll=True))
            threading.Thread(target=go, daemon=True).start()
        self.count_soon()
        return False

    def shown_changed(self, shown):
        """Back on screen: what changed meanwhile. The repos whose .git moved; every repo if it's been a
        couple of minutes (edits); fetched again if it's been an hour (Behind)."""
        if not shown:
            return
        self.check_running()
        if time.time() - self.counted_all > 120:
            self.git_moved.clear()
            threading.Thread(target=self.count_changes, daemon=True).start()
        self.count_soon()

    def count_changes(self):
        """Every repo's health (changed files, unpushed commits, main behind), then the tree again (the
        Changes section is made of it). Then the repos not fetched for a while are fetched, quietly, so
        "main behind" is current, and those are looked at again. One run at a time: reloads in a row
        each started one, 8 threads of git processes per repo on top of each other."""
        if not self.counting.acquire(blocking=False):
            self.count_again = True
            return
        try:
            self.count_changes_once()
        finally:
            self.counting.release()
        if self.count_again:   # a reload came meanwhile: once more, for the list as it is now
            self.count_again = False
            self.count_changes()

    def count_changes_once(self):
        self.counted_all = time.time()
        repos = [p for p in self.projects if p.kind == "repo"]

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(recount, repos))
        GLib.idle_add(lambda: self.paint_tree(keep_scroll=True))
        stale = [p for p in repos if (pj.fetched_ago(p.path) or STALE_ALL + 1) > STALE_ALL
                 and p.rel not in self.fetching]
        if not stale or time.time() - self.fetched_all < STALE_ALL:
            return
        self.fetched_all = time.time()   # when the panel opens; then on showing, at most hourly (shown_changed)

        def fetch(p):
            self.fetch_quietly(p)
            recount(p)
        with ThreadPoolExecutor(8) as pool:
            list(pool.map(fetch, stale))
        GLib.idle_add(lambda: self.paint_tree(keep_scroll=True))

    def lock(self, p):
        return self.locks.setdefault(p.rel, threading.Lock())

    def fetch_quietly(self, p):
        """In a thread: whether GitHub (or its remote) answered."""
        self.fetching.add(p.rel)
        try:
            with self.lock(p):
                ok, _ = pj.fetch(p.path, timeout=120)
        finally:
            self.fetched[p.rel] = time.time()
            self.fetching.discard(p.rel)
        (self.unreached.discard if ok else self.unreached.add)(p.rel)
        return ok

    def paint_orgs(self):
        """The owner filter: every GitHub account / org in the list with its project count, then other
        remotes and local-only folders. A filter whose owner is gone from the list goes back to all."""
        counts, names = {}, {}
        for p in self.projects:
            k = owner_of(p)
            counts[k] = counts.get(k, 0) + 1
            if k[0] != "§":
                names.setdefault(k, pj.github_repo(p.entry["url"]).split("/")[0])
        names.update({"§other": "other remotes", "§local": "local only"})
        keys = sorted(k for k in counts if k[0] != "§") + [k for k in ("§other", "§local") if k in counts]
        if self.org not in counts:
            self.org = ""
        clear(self.org_box)
        dd = dropdown([("", "All owners")] + [(k, f"{names[k]}\t{counts[k]}") for k in keys], self.org,
                      self.pick_org)
        dd.set_tooltip_text("only one GitHub account's or org's projects")
        dd.add_css_class("filter")   # (its arrow beside its words)
        dd.set_halign(Gtk.Align.START)
        dd.set_hexpand(True)
        self.org_box.append(dd)

    def pick_org(self, key):
        self.org = key
        self.paint_tree()
        self.focus_list()

    def paint_sort(self):
        """The sort dropdown: the folder tree, sections by status, or one status's projects only (with
        how many have it). A status no project has any more goes back to the folders."""
        counts = {}
        for p in self.projects:
            if p.rel in self.marks:
                counts[self.marks[p.rel]] = counts.get(self.marks[p.rel], 0) + 1
        if self.sort in STATUS and self.sort not in counts:
            self.sort = ""
        clear(self.sort_box)
        dd = dropdown([("", "By folder"), (BY_STATUS, "By status")]
                      + [(k, f"Only {name.lower()}\t{counts[k]}") for k, (name, _c) in STATUS.items() if k in counts],
                      self.sort, self.pick_sort)
        dd.set_tooltip_text("the list by folder or by status (set on a project's page), or one status only")
        dd.add_css_class("filter")
        dd.set_halign(Gtk.Align.END)
        dd.set_hexpand(True)
        self.sort_box.append(dd)

    def pick_sort(self, key):
        self.sort = key
        self.paint_tree()
        self.focus_list()

    def status_rank(self, rel):
        st = self.marks.get(rel)
        return pj.STATUSES.index(st) if st in STATUS else len(pj.STATUSES)

    def shown(self):
        """The projects the owner filter and the sort dropdown's one status let through."""
        return [p for p in self.projects if (not self.org or owner_of(p) == self.org)
                and (self.sort not in STATUS or self.marks.get(p.rel) == self.sort)]

    # ---- the tree --------------------------------------------------------------------------------
    def needing(self, projects):
        """{tab: [rel]}: the projects each filter tab shows."""
        repos = [p for p in projects if p.kind == "repo"]
        return {"all": [p.rel for p in projects],
                "changes": [p.rel for p in repos if p.dirty or p.unpushed],
                "behind": [p.rel for p in repos if p.out_of_date],
                "conflicts": [p.rel for p in repos if p.conflicts]}

    def layout(self):
        """[(kind, key, depth, extra)] in on-screen order: kind is hint, group or project. A search is the
        matches in their folders, best first. All: the pinned projects in their folders, then the tree (each
        project once); another tab: just its projects, flat, by top folder."""
        q = self.search.get_text().strip()
        projects = self.shown()
        if q:
            found = {}
            for p in projects:
                m = fuzzy(q, p.name, p.rel)
                if m:
                    found[p.rel] = m
            best = sorted(found, key=lambda r: (-found[r][0], r))
            return self.nest(best, FOUND, found.get)
        if self.filter != "all":
            items = self.needing(projects)[self.filter]
            if not items:
                return [("hint", EMPTY[self.filter], 0, None)]
            rank = (lambda r: (self.status_rank(r), r)) if self.sort == BY_STATUS else None
            return [("project", r, 0, "where") for r in sorted(items, key=rank)]
        if self.sort == BY_STATUS:
            return self.status_layout(projects)
        by_rel = {p.rel: p for p in projects}
        pinned = [r for r in self.pinned if r in by_rel]
        rest = [p.rel for p in projects if p.rel not in pinned]   # a pinned one is at the top already
        return self.nest(pinned, PINNED, lambda r: "pinned") + self.nest(rest, "", lambda r: None)

    def nest(self, rels, section, extra):
        """rels in their folders: each folder where its first project comes, all of its projects under it.
        A folder's key is its path (after section, so a pinned folder folds apart from the tree's one); its
        extra is how many projects it holds. A project's extra is extra(rel)."""
        root = {}
        for r in rels:
            node = root
            for d in r.split("/")[:-1]:
                node = node.setdefault(("dir", d), {})
            node[("project", r)] = None
        count = lambda node: sum(1 if sub is None else count(sub) for sub in node.values())
        out = []
        def walk(node, path, depth):
            for (kind, name), sub in node.items():
                if kind == "project":
                    out.append(("project", name, depth, extra(name)))
                    continue
                key = f"{path}/{name}" if path else name
                out.append(("group", key, depth, count(sub)))
                if key not in self.folded:
                    walk(sub, key, depth + 1)
        walk(root, section, 0)
        return out

    def status_layout(self, projects):
        """Sort by status: a section per status, under way first, then those with none; each project once
        (pinned or not), with its folder."""
        out = []
        for key in pj.STATUSES + [""]:
            rels = sorted(p.rel for p in projects if self.marks.get(p.rel, "") == key)
            if not rels:
                continue
            group = f"{BY_STATUS}/{key or 'none'}"
            name, colour = STATUS.get(key, ("No status", "#737aa2"))
            out.append(("group", group, 0, (name, colour, len(rels))))
            if group not in self.folded:
                out += [("project", r, 0, "where") for r in rels]
        return out

    def set_filter(self, key):
        self.filter = key
        self.paint_tree()
        self.focus_list()

    def paint_filters(self):
        """The tabs: each with how many it would show (an empty one greyed out), the current one marked."""
        counts = {k: len(v) for k, v in self.needing(self.shown()).items()}
        for key, name in FILTERS:
            b = self.filter_btns[key]
            n = counts[key]
            b.set_label(f"{name} {n}" if n or key == "all" else name)
            b.set_sensitive(bool(n) or key in ("all", self.filter))
            b.set_visible(bool(n) or key in ("all", "changes", self.filter))   # nothing behind, no conflicts: no tab for it
            (b.add_css_class if key == self.filter else b.remove_css_class)("on")
        self.sync_btn.set_label("\uf021 {} / {}".format(*self.sync_done) if self.syncing else "\uf021" if MODERN else "\uf021 Sync")
        (self.sync_btn.add_css_class if self.syncing else self.sync_btn.remove_css_class)("busy")
        if MODERN:
            return
        n = sum(p.kind == "repo" for p in self.projects)   # as wide as its longest count: the tabs never move
        self.sync_btn.get_child().set_width_chars(len(f"\uf021 {n} / {n}"))

    def paint_tree(self, keep_scroll=False):
        # nothing it shows changed (a sync or a live check that found the same): no rebuild, no flicker
        self.paint_filters()
        seen = (self.layout(), self.selected, self.syncing, tuple(self.pinned), tuple(sorted(self.marks.items())), self.filter,
                tuple(sorted(self.running)),
                tuple((p.rel, p.kind, p.branch, p.dirty, p.unpushed, p.out_of_date, p.to_sync, p.conflicts) for p in self.projects))
        if keep_scroll and seen == self.tree_seen:
            return False
        self.tree_seen = seen
        adj = self.tree.get_parent().get_vadjustment() if keep_scroll and self.tree.get_parent() else None
        top = adj.get_value() if adj else 0
        clear(self.tree)
        self.rows = {}
        by_rel = {p.rel: p for p in self.projects}
        first, picked = None, False
        for kind, key, depth, extra in self.layout():
            if kind == "hint":
                row = Gtk.ListBoxRow(child=label(key, "dim", wrap=True), selectable=False, activatable=False)
                row.add_css_class("hint-row")
            elif kind == "group":
                shut = key in self.folded
                if isinstance(extra, tuple):   # a status's section: its name in its colour
                    name, colour, n = extra
                    title = label(f"<span foreground='{recolor(colour)}'>{GLib.markup_escape_text(name)}</span>",
                                  "bold", markup=True)
                else:
                    n = extra
                    title = label(os.path.basename(key), "bold")
                line = box(False, 8, (icon if MODERN else label)(G_SHUT if shut else G_OPEN, "accent", "pj-glyph"), title, label(str(n), "dim"))
                row = Gtk.ListBoxRow(child=line)
                row.add_css_class("group-row")
            else:
                row = Gtk.ListBoxRow(child=self.project_line(by_rel[key], extra))
                self.rows.setdefault(key, []).append(row)
                first = first or row
            row.kind, row.key, row.extra = kind, key, extra
            # a level is a glyph and its gap: a folder's rows start right under the folder's name
            row.get_child().set_margin_start(depth * INDENT)
            self.tree.append(row)
            if kind == "project" and key == self.selected and not picked:
                self.tree.select_row(row)
                picked = True
        if self.search.get_text().strip() and first:
            self.tree.select_row(first)
        if adj:   # put the view back where it was as the new rows are laid out, in that same frame
            def back(a):
                a.set_value(min(top, max(a.get_upper() - a.get_page_size(), 0)))
            hid = adj.connect("changed", back)
            GLib.timeout_add(300, lambda: adj.handler_is_connected(hid) and adj.disconnect(hid) and False)
            back(adj)
        return False

    def project_line(self, p, match):
        """A project's row: its icon (a pin when pinned), its name (with its folder in a filtered list, the
        letters a search matched marked), the branch at the right when it isn't the main one; under it, in words, what needs doing:
        17 changed · 3 to push · 5 to pull · 2 new branches · ⚠ 1 to merge. Nothing to do: one line."""
        if p.kind == "repo":
            # the branch only when it isn't main: that's the case worth seeing (main on every row was noise)
            # (main isn't known until its health is in: main / master stand for it till then)
            off_main = p.branch not in ((p.main,) if p.main else ("", "main", "master"))
            glyph, gclass, right, rclass = G_REPO, "dim", p.branch if off_main else "", "dim"
        elif p.kind == "missing":
            glyph, gclass, right, rclass = G_MISSING, "dim", "not cloned", "dim"
        else:
            glyph, gclass, right, rclass = G_LOCAL, "amber", "local only", "amber"
        if match == "pinned":
            glyph, gclass = G_PIN, "accent"
        if match == "where":   # out of its folder: the folder (dim) before the name
            parent = os.path.dirname(p.rel)
            if parent and os.path.basename(parent).replace("-", "_") in p.name.replace("-", "_"):   # housefind/housefind_1
                parent = os.path.dirname(parent)
            name = text = label((f"<span foreground='{recolor('#737aa2')}'>{GLib.markup_escape_text(parent)}/</span>"
                                 if parent else "") + GLib.markup_escape_text(p.name), markup=True, ellipsize=True)
            name.set_ellipsize(Pango.EllipsizeMode.START)   # a long path loses its start, never the name
        elif match and match != "pinned":   # a search's: the folder is the row above
            name = text = label(marked(p.name, match[1], HIT), markup=True, ellipsize=True)
        else:
            name = text = label(p.name, *(("dim",) if p.kind == "missing" else ()), ellipsize=True)
        name.set_max_width_chars(10)   # the column keeps its width: long names ellipsize instead
        text.set_hexpand(True)
        if MODERN:   # as Overview's sidebar: the project's letters in its colour, not a git icon
            lead = mark(p.rel, *(("pj-mark", "faded") if p.kind == "missing" else ("pj-mark",)))
            if match == "pinned":
                lead.set_tooltip_text("pinned")
        else:
            lead = (icon if MODERN else label)(glyph, gclass, "pj-glyph")
        line = box(False, 10 if MODERN else 8, lead, text)
        if right:
            branch = label(right, rclass, ellipsize=True)
            branch.set_max_width_chars(14)   # a long branch name doesn't squeeze the project's
            branch.set_hexpand(False)   # the spare width is the name's (sharing it cut names that fit)
            branch.set_xalign(1.0)
            if p.kind == "repo":
                branch.set_tooltip_text(f"checked out: {right} (not the main branch)")
            line.append(branch)
        if p.rel in self.running:
            run = self.running[p.rel]
            going = label(G_RUNNING, "green")
            going.set_tooltip_text("running: " + ", ".join(run["commands"] + (["its docker services"] if run["compose"] else [])))
            line.append(going)
        # its status at the right end, lined up down the list (by status, its section says it)
        if p.rel in self.marks and self.marks[p.rel] in STATUS and self.sort != BY_STATUS:
            name, colour = STATUS[self.marks[p.rel]]
            if MODERN:   # the colour on a dot, its word in the dot's tooltip: a column of words was noise
                dot = label(f"<span foreground='{recolor(colour)}'>\u25cf</span>", "pj-status", "pj-dot", markup=True)
                dot.set_tooltip_text(name)
                line.append(dot)
            else:
                line.append(label(f"<span foreground='{recolor(colour)}'>{name.lower()}</span>", "pj-status", markup=True))
        said = needs(p)
        if not said:
            return line
        # under the name: what it needs, then the branch (beside the name it was cut)
        words = [f"<span foreground='{recolor(HEX[cls])}'>{GLib.markup_escape_text(text)}</span>" for text, cls, _tip in said]
        if right and p.kind == "repo":
            line.remove(branch)
            words.append(f"<span foreground='{recolor('#737aa2')}'>{GLib.markup_escape_text(right)}</span>")
        status = label(f"<span foreground='{recolor('#3b4261')}'> \u00b7 </span>".join(words), "pj-status", markup=True, ellipsize=True)
        status.set_tooltip_text("\n".join([f"{text}: {tip}" for text, _cls, tip in said] + ([f"checked out: {right}"] if right else [])))
        status.set_margin_start(24 + 10)   # under the name: past its mark and the gap
        return box(True, 1, line, status)

    def tree_clicked(self, gesture, _n, x, y):
        hit = self.tree.pick(x, y, Gtk.PickFlags.DEFAULT)
        while hit is not None and not isinstance(hit, (Gtk.Button, Gtk.ListBoxRow)):
            hit = hit.get_parent()
        if isinstance(hit, Gtk.Button):
            return   # a button in a section's header (Sync all): it does its own thing, no folding
        row = self.tree.get_row_at_y(int(y))
        if row and row.kind == "group":
            self.fold(row.key)

    def fold(self, key, shut=None):
        shut = key not in self.folded if shut is None else shut
        (self.folded.add if shut else self.folded.discard)(key)
        head = next((r for r in self.tree if r.key == key), None)
        folds.fold(head, lambda: self.paint_tree(keep_scroll=True), key)   # the list stays where it was: the folded group under the pointer
        self.select_rel(key)

    def select_rel(self, key):
        i = 0
        while (row := self.tree.get_row_at_index(i)) is not None:
            if row.key == key:
                self.tree.select_row(row)
                row.grab_focus()
                return
            i += 1

    def activated(self, row):
        if row.kind == "group":
            self.fold(row.key)
        elif row.kind == "project":
            self.open_code()

    def picked(self, row):
        page = self.pages.get_visible_child_name()
        if row.kind != "project" or (self.busy and page in ("progress", "new", "setup")):
            return   # keep a running clone / create in view
        if page in ("new", "progress") and row.key == self.selected:
            return   # the list was repainted, not clicked: the form being filled (a clone run's result) stays
        if row.key != self.selected or page != "detail":
            self.selected, self.ref = row.key, ""
            self.show_detail()

    def current(self):
        return next((p for p in self.projects if p.rel == self.selected), None)

    # ---- the detail page -------------------------------------------------------------------------
    def show_detail(self, fetch=True):
        p = self.current()
        if not p:
            return
        self.pages.set_visible_child_name("detail")
        self.gen += 1
        gen = self.gen
        self.live = None
        # the same project again (a sync, a commit, a live change): what's on the page stays until each part
        # is replaced by its new content, so nothing blanks in between; another project starts empty
        same = p.rel == self.shown_rel
        self.shown_rel = p.rel
        self.heading.set_text(p.name)
        self.where.set_text(tilde(p.path))
        if MODERN and not same:
            clear(self.mark_slot)
            self.mark_slot.append(mark(p.rel, "big"))
        if not same:
            clear(self.chips)
            self.fetched_lbl.set_text("")
            clear(self.change_list)
            self.change_list.append(Gtk.ListBoxRow(child=label("Reading its changes…", "dim"), activatable=False))
            clear(self.conflict_list)
        clear(self.urls)
        e = p.entry
        has_git = p.kind == "repo" or (p.kind == "local" and e.get("git"))
        if p.kind != "local":
            def bare(url):   # the card is half the page: no scheme or .git (the tooltip has it all)
                return url.removeprefix("https://").removeprefix("http://").removesuffix(".git")
            self.urls.append(label(bare(e["url"]), "sub", ellipsize=True))
            for name, url in e.get("remotes", {}).items():
                self.urls.append(label(f"{name}  {bare(url)}", "dim", ellipsize=True))
            for w in children(self.urls):
                w.set_hexpand(True)
                w.set_tooltip_text(e["url"] if w is self.urls.get_first_child() else None)
        if MODERN:
            remotes = {"origin": e["url"], **e.get("remotes", {})} if p.kind != "local" else {}
            self.heading.set_tooltip_text("\n".join([tilde(p.path), *(f"{name}: {url}" for name, url in remotes.items())]))
            if not has_git:   # (git's state comes with paint_git)
                self.say_state(("Not cloned", "dim") if p.kind == "missing" else (tilde(p.path), "dim"))
        self.paint_actions(p)
        self.note.set_text("No git remote: only this SSD and the HDD backup have it. Add a remote and push it to keep it safe.")
        self.note.set_visible(p.kind == "local" and has_git)
        self.cards.set_visible(has_git)
        self.actions.set_visible(p.kind != "missing")
        if not MODERN and p.kind == "missing":   # (its Status card, with the address, isn't there)
            self.where.set_text(f"{tilde(p.path)} \u00b7 {bare(e['url'])}")
        self.paint_away(p, has_git)
        self.tabs_bar.set_visible(has_git)
        if MODERN:   # no git: not an empty card
            self.tabs_card.set_visible(has_git)
        self.tab_pages.set_visible(has_git)
        if not same or not has_git:
            clear(self.graph)
            clear(self.branch_list)
            clear(self.filter_box)
        if not has_git:
            self.ready("project")
            return
        if fetch:
            self.fetch_if_old(p)
        threading.Thread(target=self.load_git, args=(p, gen), daemon=True).start()
        self.load_env(p.rel)

    def paint_away(self, p, has_git):
        """The page of a project with nothing to show from git: one that's only listed (its Clone), or a plain folder."""
        clear(self.away)
        self.away.set_visible(not has_git)
        if has_git:
            return
        if p.kind == "local":
            says = empty(G_LOCAL, "Not in git yet", Stays("Only this SSD and the HDD backup have it") if MODERN else
                         "Only this SSD and the HDD backup have it. Put it in git and push it to keep it safe.")
        else:
            if not MODERN:
                clear(self.chips)
                self.chips.append(label("Not cloned", "state", "dim"))
            clone = button("Clone", self.clone, "primary", tooltip="Every branch, into its folder")
            web = [button("Open on GitHub", self.open_web, tooltip="g", icon=styled("\uf08e"))] if web_url(p.entry["url"]) else []
            went = self.clones.get(p.rel)   # None: not started, "": under way, else what went wrong
            says = (empty(G_MISSING, "This project isn't on this PC", f"Clone brings it with every branch into {tilde(p.path)}", clone, *web) if went is None else
                    failed(went, self.clone, title=f"{p.name} couldn't be cloned") if went else loading(f"Cloning {p.name}\u2026"))
        page = card(says) if MODERN else says
        page.set_vexpand(True)
        self.away.append(page)

    def load_env(self, rel):
        """The .env tab: the project's files and their sync state (a thread: a keyed hash of each file)."""
        def go():
            status, examples = envgui.project_state(rel)
            GLib.idle_add(self.paint_env, rel, status, examples)
        threading.Thread(target=go, daemon=True).start()

    def paint_env(self, rel, status, examples):
        if rel != self.selected:
            return False
        clear(self.env_page)
        banner = self.env_editor.banner(lambda: self.load_env(rel)) if status else None
        if banner:
            self.env_page.append(banner)
        self.env_page.append(self.env_editor.view(rel, status, examples))
        todo = sum(st["state"] not in ("synced", "") or bool(st["missing"]) for st in status) + len(examples)
        self.tab_btns["env"].set_label(f".env {todo}" if todo else ".env")
        return False

    def fetch_if_old(self, p):
        """The project on the page is checked again every STALE s, as long as it's looked at."""
        stale = pj.fetched_ago(p.path)
        if (p.kind == "repo" and (stale is None or stale > STALE) and time.time() - self.fetched.get(p.rel, 0) > STALE
                and p.rel not in self.fetching and p.rel not in self.working and not self.syncing):
            self.fetching.add(p.rel)

            def go():
                self.fetch_quietly(p)
                recount(p)
                GLib.idle_add(self.after_fetch, p)
            threading.Thread(target=go, daemon=True).start()

    def after_fetch(self, p):
        self.paint_tree(keep_scroll=True)
        if p.rel == self.selected and self.pages.get_visible_child_name() == "detail":
            self.show_detail(fetch=False)
        return False

    def checked(self, p):
        """When GitHub was last asked, or what's being done about it now."""
        when = ago(pj.fetched_ago(p.path))
        return ("syncing\u2026" if self.syncing else self.working.get(p.rel) or ("checking GitHub\u2026" if p.rel in self.fetching else
                f"GitHub couldn't be reached, {when}" if p.rel in self.unreached else when))

    def paint_actions(self, p):
        """The project's buttons: opening it at the left, its GitHub side at the right; what's rarely done is in the menu."""
        clear(self.actions)
        clear(self.manage)
        self.sync_here = None
        if p.kind != "missing":   # (its page has Clone: paint_away)
            on = p.rel in self.running
            for b in (button("VS Code", self.open_code, "primary", tooltip="Enter", icon=styled("\U000f0a1e")),
                      button("Terminal", self.open_term, "flat", tooltip="t", icon=styled("\U000f018d")),
                      button("Agent", self.open_agent, "flat", tooltip="a: an agentmux thread here", icon=styled("\U000f06a9")),
                      button("Stop" if on else "Start", self.start_stop, "flat", *(("danger",) if on else ()),
                             tooltip="r: " + ("stop its dev terminals and docker services" if on else
                                              "its docker services, its dev commands in agentmux, VS Code"),
                             icon=styled("\uf0c8" if on else "\uf04b")),
                      Gtk.Box(hexpand=True)):
                self.actions.append(b)
        if p.kind == "repo":
            self.sync_here = button("Sync", self.sync_one, "flat", tooltip="s: bring GitHub's changes down (every branch; never merges, "
                                    "pushes or touches your edits)", icon=styled("\uf021"))
            self.actions.append(self.sync_here)
            busy(self.sync_here, p.rel in self.working or self.syncing)
            if web_url(p.entry["url"]):
                self.actions.append(button("GitHub", self.open_web, "flat", tooltip="g", icon=styled("\uf08e")))
        if p.kind == "missing":   # nothing here: only the list entry (a repo that's gone, say)
            self.manage.append(button("Remove from list", self.ask_forget, "flat", "danger", "pj-tool", tooltip="Only the list forgets it: GitHub keeps it", icon=styled("\uf00d")))
        else:
            mark = status_pick(self.marks.get(p.rel, ""), lambda key, rel=p.rel: self.set_mark(rel, key))
            mark.set_tooltip_text("Its status: the dot in the list (on every PC)")
            self.manage.append(mark)
            pinned = p.rel in self.pinned
            self.manage.append(button("", self.toggle_pin, "flat", "pj-tool", *(["pinned"] if pinned else []), icon=styled("\uf08d"),
                                      tooltip="Unpin (p)" if pinned else "Pin: first in the list, on every PC (p)"))
            self.more_btn = button("", self.more_menu, "flat", "pj-tool", tooltip="What Start runs, move, delete", icon=styled("\uf141"))
            self.manage.append(self.more_btn)
        # Delete on GitHub: only once GitHub says this account may (admin on the repo); asked in a thread. A cloned project has it in its menu
        self.gh_btn = button("Delete on GitHub", self.ask_delete_github, "flat", "danger", "pj-tool", icon=styled("\uf1f8"))
        self.gh_btn.set_visible(False)
        self.manage.append(self.gh_btn)
        repo = pj.github_repo(p.entry.get("url", "")) if p.kind != "local" else None

        def allowed():
            self.gh_btn.set_visible(self.gh_admin[repo] and p.kind == "missing")
        if repo:
            if repo in self.gh_admin:
                allowed()
            else:
                def ask(rel=p.rel):
                    self.gh_admin[repo] = pj.can_delete_on_github(p.entry["url"])
                    GLib.idle_add(lambda: (self.selected == rel and allowed()) and False)
                threading.Thread(target=ask, daemon=True).start()

    def more_menu(self):
        """What's done with a project now and then; the deletes last, on their own."""
        p = self.current()
        if not p:
            return
        repo = pj.github_repo(p.entry.get("url", "")) if p.kind == "repo" else None
        pop = Gtk.Popover(has_arrow=False)
        pop.set_parent(self.more_btn)
        col = box(True, 0)
        for text, fn, key, cls in (("What Start runs\u2026", self.ask_run_setup, "", ""), ("Move\u2026", self.ask_move, "m", ""), ("", None, "", ""),
                                   ("Delete the folder\u2026", self.ask_delete, "Delete", "red"),
                                   *((("Delete on GitHub\u2026", self.ask_delete_github, "", "red"),) if self.gh_admin.get(repo) else ())):
            if fn is None:
                col.append(Gtk.Separator(css_classes=["branch-rule"]))
                continue
            row = box(False, 24, label(text, *([cls] if cls else [])), label(key, "dim"))
            row.get_first_child().set_hexpand(True)
            b = Gtk.Button(child=row, css_classes=["flat", "menu-btn"])
            b.connect("clicked", lambda _b, fn=fn: (pop.popdown(), fn()))
            col.append(b)
        pop.set_child(col)
        pop.connect("closed", lambda w: GLib.idle_add(lambda: w.unparent() and False))
        pop.popup()

    def load_git(self, p, gen):
        """What the detail page shows from git (in this thread), then the graph."""
        seen = self.look(p)   # what the live checks compare against: before the reading, so nothing done meanwhile is missed
        branches = pj.branch_states(p.path)
        main = pj.default_branch(p.path)
        # each local branch against main: how many of its commits main lacks, how many of main's it lacks
        base = (f"refs/heads/{main}" if any(b["local"] and b["name"] == main for b in branches)
                else f"refs/remotes/origin/{main}") if main else ""
        for b in branches:
            b["main"], b["vs_main"] = main, None
            if base and b["local"] and b["name"] != main:
                out = git_lines(p.path, "rev-list", "--left-right", "--count", f"{base}...refs/heads/{b['name']}")
                if out and len(out[0].split()) == 2:
                    behind, ahead = (int(x) for x in out[0].split())
                    if behind and not ahead and pj.git(p.path, "diff", "--quiet", base, f"refs/heads/{b['name']}")[0]:
                        behind = 0   # main is ahead only by merge commits of this branch: the same files
                    b["vs_main"] = (ahead, behind)
        recount(p)
        known = (branches, pj.unpushed(p.path) if p.kind == "repo" else [], pj.incoming(p.path), self.latest(p))
        self.git_seen = (p.rel, gen, *known)   # live_seen() redraws with these when only files changed
        changes = status_lines(p.path)
        GLib.idle_add(lambda: gen == self.gen and setattr(self, "live", seen) and False)
        GLib.idle_add(lambda: self.paint_tree(keep_scroll=True))   # (its line there: the same numbers, at once)
        GLib.idle_add(self.paint_git, p, gen, *known[:2])
        GLib.idle_add(self.paint_changes, p, gen, changes, *known[1:])
        GLib.idle_add(lambda: self.ready("project") or False)
        clashes = pj.conflicts(p.rel)
        GLib.idle_add(self.paint_conflicts, p, gen, clashes)
        self.load_graph(p, gen, self.ref)

    def latest(self, p):
        sep = "\x1f"
        return [dict(zip(("short", "subject", "when"), l.split(sep))) for l in
                git_lines(p.path, "log", f"-n{LATEST}", f"--format=%h{sep}%s{sep}%cr")]

    # ---- live: the shown project's git status, every `interval` s while the panel shows --------------
    def look(self, p):
        """What changes when you work in it: the working tree, HEAD, the branches (a commit, a checkout,
        a pull, an edit)."""
        return ("\n".join(status_lines(p.path)), "\n".join(git_lines(p.path, "rev-parse", "HEAD")),
                "\n".join(git_lines(p.path, "for-each-ref", "--format=%(refname) %(objectname) %(upstream)", "refs/heads", "refs/remotes")))

    def refresh(self):
        # the list or ~/code changed outside the panel (projects delete / move / clone on the command line,
        # the other PC's changes pulled): show it, not what was there when the panel opened
        if (self.list_stamp() != self.list_seen or self.disk_changed()) and not self.busy:
            self.reload()
        if time.time() - self.running_at > RUNNING_EVERY:
            self.check_running()
        p = self.current()
        if not p or p.kind != "repo" or self.pages.get_visible_child_name() != "detail":
            return
        self.fetch_if_old(p)
        if getattr(self, "checked_lbl", None) and self.checked_lbl.get_text() != self.checked(p):   # (its minutes go by)
            self.checked_lbl.set_text(self.checked(p))
        if self.live_busy or self.dialog.up or p.rel in self.working:
            return
        self.live_busy = True
        gen = self.gen

        def go():
            seen = self.look(p)
            GLib.idle_add(self.live_seen, p, gen, seen)
        threading.Thread(target=go, daemon=True).start()

    def live_seen(self, p, gen, seen):
        self.live_busy = False
        if gen != self.gen or p.rel != self.selected:
            return False
        before, self.live = self.live, seen
        if before is None or before == seen:
            return False
        self.live_busy = True   # something changed: read again (no fetch), and no other look till that's painted

        def again():
            try:
                known = getattr(self, "git_seen", None)
                if seen[1:] == before[1:] and known and known[:2] == (p.rel, gen):
                    # only files changed (an edit, a save): HEAD and the branches are as they were, so the
                    # branches, conflicts and the 300-commit graph stay; the state line and Changes are redrawn
                    recount(p)
                    GLib.idle_add(lambda: self.paint_tree(keep_scroll=True))
                    GLib.idle_add(self.paint_git, p, gen, *known[2:4])
                    GLib.idle_add(self.paint_changes, p, gen, seen[0].split("\n") if seen[0] else [], *known[3:])
                else:
                    self.load_git(p, gen)
            finally:
                GLib.idle_add(lambda: setattr(self, "live_busy", False) and False)
        threading.Thread(target=again, daemon=True).start()
        return False

    def paint_conflicts(self, p, gen, c):
        """The Conflicts tab: files left with conflicts in the folder (from a merge or pull you started),
        then each branch where you and GitHub both have new commits, with the files that would clash.
        Nothing here is merged automatically: VS Code is where you merge and resolve."""
        if gen != self.gen:
            return False
        clear(self.conflict_list)
        n = len(c["unmerged"]) + len(c["diverged"])
        self.tab_btns["conflicts"].set_label(f"Conflicts {n}" if n else "Conflicts")
        self.tab_btns["conflicts"].set_visible(bool(n))   # (none: no tab for it, as in the list)
        if not n and self.tab == "conflicts":
            self.switch_tab("changes")
        def files(names, letter):
            for f in names:
                self.conflict_list.append(Gtk.ListBoxRow(child=box(False, 10, label(letter, "st", "red"), label(f, ellipsize=True)), activatable=False))

        def code():
            return button("Open in VS Code", self.open_code, "part-act", tooltip="Enter")
        if c["unmerged"]:
            self.part_row("A merge isn't finished", f"{len(c['unmerged'])} file{'s' * (len(c['unmerged']) > 1)}", "Settle these in VS Code, then commit",
                          code(), into=self.conflict_list)
            files(c["unmerged"], "U")
        for name, ahead, behind, clash in c["diverged"]:
            self.part_row(name, f"{ahead} of yours, {behind} on GitHub", "You both changed the same lines: pull it in VS Code and settle these files"
                          if clash else "Nothing clashes: pull it in VS Code and it merges by itself", code(), into=self.conflict_list)
            files(clash, "!")
        return False

    def part_row(self, title, count, sub, *buttons, lead=None, into=None):
        """A part of the Changes (or Conflicts) tab begins: what it is and how much, why, and the button that deals with it."""
        names = box(True, 1, box(False, 8, label(title, "bold"), label(count, "dim")), *([label(sub, "setting-sub", ellipsize=True)] if sub else []))
        names.set_hexpand(True)
        line = box(False, 12, *([lead] if lead else []), names, *buttons)
        for w in children(line):
            w.set_valign(Gtk.Align.CENTER)
        (into or self.change_list).append(Gtk.ListBoxRow(child=line, activatable=False, css_classes=["part-row"]))

    def commit_rows(self, commits, n):
        for c in commits:
            line = box(False, 12, label(c["short"], "hash"), label(c["subject"], ellipsize=True), label(c["when"], "dim", "pj-when"))
            line.get_first_child().get_next_sibling().set_hexpand(True)
            self.change_list.append(Gtk.ListBoxRow(child=line, activatable=False))
        self.more_row(n - len(commits))

    def more_row(self, n):
        if n > 0:
            self.change_list.append(Gtk.ListBoxRow(child=label(f"and {n:,} more", "dim"), activatable=False))

    def paint_changes(self, p, gen, lines, away, coming, latest):
        """The Changes tab, live: all that this PC and GitHub don't both have, each part with its button. The files not
        committed, the commits not pushed (by branch), what GitHub has that isn't here; none of it: the latest commits."""
        if gen != self.gen:
            return False
        room = self.change_list.get_parent().get_vadjustment() if self.change_list.get_parent() else None
        top = room.get_value() if room else 0
        clear(self.change_list)
        what = {"M": ("modified", "amber"), "A": ("added", "green"), "D": ("deleted", "red"),
                "R": ("renamed", "cyan"), "C": ("copied", "cyan"), "U": ("conflict", "red"), "?": ("new", "green"),
                "T": ("type changed", "amber")}
        s = lambda n, one: f"{n:,} {one}{'s' * (n != 1)}"
        stuck = p.rel in self.working
        lines = [l for l in lines if len(l) >= 4]
        if p.conflicts:
            self.part_row("To merge by hand", "", "You and GitHub both changed the same branch, or a merge isn't finished",
                          button("See conflicts", lambda: self.switch_tab("conflicts"), "part-act"))
        if lines:
            self.part_row("Not committed", s(len(lines), "file"), "", button("Commit\u2026", self.ask_commit, "part-act", tooltip="c"))
        for l in lines[:MAX_CHANGES]:
            x, y, path = l[0], l[1], l[3:]
            code = "U" if "U" in (x, y) or (x, y) in (("A", "A"), ("D", "D")) else (x if x not in " ?" else y)
            word, colour = what.get(code, ("changed", "amber"))
            staged = x not in " ?" and code != "U"
            row = box(False, 10, label(code if code != "?" else "+", "st", colour),
                      label(path.replace(" -> ", "  →  "), ellipsize=True),
                      label(word + (" · staged" if staged else ""), "dim", "pj-when"))
            row.get_first_child().get_next_sibling().set_hexpand(True)
            item = Gtk.ListBoxRow(child=row, tooltip_text="Its changes, in Commit")
            item.path = path.split(" -> ")[-1]
            self.change_list.append(item)
        self.more_row(len(lines) - MAX_CHANGES)
        for b in away:
            both = b["branch"] in self.split_now
            push = button("Push", lambda b=b: self.push(b["branch"]), "part-act", tooltip=("u: push" if b["head"] else "Push") + f" {b['branch']} to GitHub" + ("" if b["upstream"] else ": a new branch there"))
            busy(push, stuck)
            self.part_row("Not pushed", s(b["n"], "commit"), b["branch"] + (": GitHub has newer commits too, merge them first" if both else " was deleted on GitHub" if b["gone"] else
                          " is ahead of GitHub" if b["upstream"] else " isn't on GitHub yet"), *([] if both else [push]))
            self.commit_rows(b["commits"], b["n"])
        for i, b in enumerate(coming["behind"]):
            sync = button("Sync", self.sync_one, "part-act", tooltip="s: bring it down")
            busy(sync, stuck)
            self.part_row("New on GitHub", s(b["n"], "commit"), f"{b['branch']} is behind", *([] if i else [sync]))
            self.commit_rows(b["commits"], b["n"])
        if coming["new"]:
            sync = button("Sync", self.sync_one, "part-act", tooltip="s: make them here")
            busy(sync, stuck)
            self.part_row("Branches only on GitHub", str(len(coming["new"])), ", ".join(coming["new"]), *([] if coming["behind"] else [sync]))
        if not (lines or away or coming["behind"] or coming["new"] or p.conflicts):
            if p.kind == "repo":
                self.part_row("Everything is committed and pushed", "", "", lead=icon("\uf058", "green", size=20))
        if not away and latest:
            self.part_row("Latest commits", "", "")
            self.commit_rows(latest, len(latest))
        n = len(lines) + sum(b["n"] for b in away)   # as the list's Changes has them
        self.tab_btns["changes"].set_label(f"Changes {n:,}" if n else "Changes")
        if room and top:   # (a file saved meanwhile: the list stays where it was)
            GLib.idle_add(lambda: room.set_value(top) and False)
        return False

    def load_graph(self, p, gen, ref):
        sep = "\x1f"
        fmt = sep.join(["%H", "%P", "%h", "%D", "%s", "%an", "%cr"])
        local = set(git_lines(p.path, "for-each-ref", "--format=%(refname:lstrip=2)", "refs/heads"))
        # a branch by its full name: a tag may have the same
        which = [f"refs/heads/{ref}" if ref in local else ref] if ref else ["--branches", "--remotes", "--tags", "HEAD"]
        lines = git_lines(p.path, "log", "--topo-order", f"-n{HISTORY}", f"--format={fmt}", *which, "--")
        commits = []
        for l in lines:
            f = (l.split(sep) + [""] * 7)[:7]
            commits.append({"hash": f[0], "parents": f[1].split(), "short": f[2], "decor": f[3],
                            "subject": f[4], "author": f[5], "when": f[6]})
        head = git_lines(p.path, "rev-parse", "HEAD")
        remotes = set(pj.remotes(p.path))
        GLib.idle_add(self.paint_graph, gen, ref, commits, graph_rows(commits), head[0] if head else "",
                      remotes, local)

    def paint_git(self, p, gen, branches, away):
        """The line under the name, in the list's own words, and the branches."""
        if gen != self.gen:
            return False
        cur = next((b for b in branches if b["head"]), None)
        said = [(cur["name"] if cur else "no branch checked out", "bold"), *((text, cls) for text, cls, _tip in needs(p))]
        if len(said) == 1 and p.kind == "repo":
            said.append(("up to date", "green"))
        self.say_state(*said, *([(self.checked(p), "dim")] if p.kind == "repo" else []))
        self.checked_lbl = self.chips.get_last_child().get_first_child() if p.kind == "repo" else None
        self.split_now = {b["name"] for b in branches if b["ahead"] and b["behind"]}   # (a push would be refused)
        self.away_now = {b["branch"]: b["n"] for b in away}
        self.paint_branches(branches)
        n = sum(b["local"] for b in branches)
        self.tab_btns["branches"].set_label(f"Branches {n}" if n > 1 else "Branches")
        self.branch_names = [b["name"] for b in branches]
        self.paint_filter()
        return False

    def say_state(self, *said):
        """The line under the name: (words, colour class) each, a dot between two; a project in a folder of its own kind
        (todo-app/server) begins with that folder, which the name doesn't say."""
        p = self.current()
        said = ([(os.path.dirname(p.rel), "dim")] if p and os.path.dirname(p.rel) and p.kind != "local" else []) + list(said)
        clear(self.chips)
        for i, (text, cls) in enumerate(said):   # (the dot goes with the words before it when the line wraps)
            self.chips.append(box(False, 8, label(text, cls), *([label("\u00b7", "dim")] if i + 1 < len(said) else [])))

    def fold_repo(self, key):
        self.open_repos ^= {key}
        head = next((r for r in children(self.branch_list) if r.repo == key), None)
        folds.fold(head, lambda: self.paint_branches(self.branches), key)

    def paint_branches(self, branches):
        """The project's branches; those of another repo it's also connected to come last, folded under that repo's name."""
        clear(self.branch_list)
        self.branches, p = branches, self.current()
        remotes = pj.remotes(p.path) if p else {}
        others = {}
        for b in branches:
            others.setdefault(other_repo(b, remotes), []).append(b)
        self.add_branches(others.pop("", []))
        for remote, theirs in sorted(others.items()):
            key = (p.rel, remote)
            shown = key in self.open_repos
            repo = "/".join(re.split(r"[:/]", pj.norm_url(remotes[remote]))[-2:])
            line = box(False, 8, folds.caret(key, shown), label(repo, "bold", ellipsize=True), label(str(len(theirs)), "dim"))
            row = Gtk.ListBoxRow(child=line, tooltip_text=f"Branches of another GitHub repo this folder is connected to ({remote})")
            row.ref, row.repo = "", key
            self.branch_list.append(row)
            if shown:
                self.add_branches(theirs, f"{remote}/")

    def add_branches(self, branches, prefix=""):
        p = self.current()

        def column(widget, width):
            """A fixed-width cell, so the rows line up as a table (and long names don't widen the window)."""
            cell = box(False, 0, widget)
            cell.set_size_request(width, -1)
            cell.set_hexpand(False)   # a fixed column: the spare width goes to the gap before the buttons
            if not widget.get_hexpand():   # a chip keeps its size; text fills the cell and ellipsizes
                widget.set_halign(Gtk.Align.START)
            return cell
        for b in branches:
            alone = getattr(self, "away_now", {}).get(b["name"], 0) if b["local"] else 0
            text, cls = branch_state(b, alone)
            name = label(b["name"].removeprefix(prefix), *(("bold",) if b["head"] else ("dim",) if not b["local"] else ()),
                         ellipsize=True)
            name.set_max_width_chars(1)   # natural width ~0: the cell's size decides, the text is cut
            name.set_hexpand(True)
            when = label(b["date"], "dim", ellipsize=True)
            when.set_max_width_chars(1)
            when.set_hexpand(True)
            against, acls, tip = against_main(b)
            vs = label(against, acls)
            vs.set_tooltip_text(tip or None)
            state = label(text, "state", cls)
            if b["local"] and b["upstream"] and b["upstream"].partition("/")[2] != b["name"]:
                state.set_tooltip_text(f"It follows {b['upstream']}")
            elif b["local"] and not b["upstream"] and not alone:
                state.set_tooltip_text("This branch isn't on GitHub. All its commits are in another branch, here or there")
            mine = column(name, 220)
            mine.set_hexpand(True)
            line = box(False, 12, label("●" if b["head"] else "", "accent", "pj-here"), mine, column(state, 128), column(vs, 120), column(when, 110))
            acts = box(False, 4)
            acts.set_size_request(150, -1)   # (the columns stay in line whatever a row offers)
            acts.set_halign(Gtk.Align.END)
            acts.append(Gtk.Box(hexpand=True))
            if not b["head"]:
                acts.append(button("Check out", lambda b=b: self.checkout(b), "flat", "row-act"))
            if b["local"] and b["behind"] and not b["ahead"] and not b["gone"]:
                acts.append(button("Pull", lambda b=b: self.pull(b["name"]), "part-act"))
            elif alone and p.kind == "repo" and b["name"] not in self.split_now:
                acts.append(button("Push", lambda b=b: self.push(b["name"]), "part-act"))
            for w in children(acts):
                if p.rel in self.working and isinstance(w, Gtk.Button):
                    w.set_sensitive(False)
            line.append(acts)
            for w in children(line):
                w.set_valign(Gtk.Align.CENTER)
            row = Gtk.ListBoxRow(child=line, tooltip_text="click: its history in the graph")
            row.ref, row.repo = b["name"], None
            self.branch_list.append(row)

    def paint_graph(self, gen, ref, commits, rows, head, remotes, local):
        if gen != self.gen or ref != self.ref:
            return False
        clear(self.graph)
        lanes = min(MAX_LANES, max((r["width"] for r in rows), default=1))
        width = lane_x(lanes - 1) + 12
        for c, r in zip(commits, rows):
            area = Gtk.DrawingArea(content_width=width, content_height=ROW_H, valign=Gtk.Align.FILL)   # (the row's whole height: the lines meet)
            area.set_draw_func(lambda _a, cr, _w, h, r=r, is_head=c["hash"] == head: draw_graph_row(cr, h, r, is_head))
            line = box(False, 8, area, label(c["short"], "hash"), *ref_chips(c["decor"], remotes, local),
                       label(c["subject"], ellipsize=True), label(short(c["author"], 14), "dim", "pj-when"),
                       label(c["when"], "dim", "pj-when", "pj-ago", xalign=1.0))
            for w in list(children(line))[1:]:
                w.set_valign(Gtk.Align.CENTER)
            self.graph.append(Gtk.ListBoxRow(child=line, activatable=False))
        if not commits:
            self.graph.append(empty_row("\uf417", "No commits yet"))
        return False

    def show_graph_of(self, ref, tab=False):
        p = self.current()
        if not p:
            return
        if tab:   # a branch's name (the table, the Branches tab): the Graph tab on it; only the graph reloads
            self.switch_tab("graph")
        if ref != self.ref or tab:
            self.ref = ref
            if tab:
                self.paint_filter()   # the filter shows that branch (from the dropdown itself it already does)
            threading.Thread(target=self.load_graph, args=(p, self.gen, ref), daemon=True).start()

    def paint_filter(self):
        """The graph's branch filter, showing self.ref."""
        clear(self.filter_box)
        pick = dropdown([("", "All branches")] + [(n, n) for n in self.branch_names], self.ref, self.show_graph_of)
        pick.add_css_class("filter")
        self.filter_box.append(pick)

    # ---- actions ---------------------------------------------------------------------------------
    def launch(self, *argv):
        subprocess.Popen(["uwsm", "app", "--", *argv], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def open_popup(self, *argv):
        """One of the popups beside this file: it has a systemd unit of its own already (local/bin/panel)."""
        subprocess.Popen(argv, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def terminal(self, argv, title):
        """A program in a floating terminal (TUI.float: windowrules float and centre it)."""
        self.launch("kitty", "--class", "TUI.float", "--title", title, "-e", *argv)

    def openable(self):
        p = self.current()
        return p if p and p.kind != "missing" and self.pages.get_visible_child_name() == "detail" else None

    def open_code(self):
        if p := self.openable():
            self.launch("code", p.path)
            self.close()

    def open_term(self):
        if p := self.openable():
            self.launch("kitty", "--directory", p.path)
            self.close()

    def open_agent(self):
        if p := self.openable():
            subprocess.Popen([AGENTMUX, "project", p.path], start_new_session=True)
            self.close()

    def open_web(self):
        p = self.current()
        if p and p.kind != "local" and web_url(p.entry["url"]):
            subprocess.Popen(["xdg-open", web_url(p.entry["url"])], start_new_session=True)

    def toggle_pin(self):
        p = self.current()
        if not p or p.kind == "missing":
            return
        on = p.rel not in self.pinned
        self.pinned = [r for r in self.pinned if r != p.rel] + ([p.rel] if on else [])   # shown at once
        self.paint_tree(keep_scroll=True)
        self.paint_actions(p)

        def save():
            problem = pj.pin(p.rel, on)
            if problem:
                GLib.idle_add(lambda: self.say(f"{p.name}: {problem}", "bad") and False)
        threading.Thread(target=save, daemon=True).start()

    def set_mark(self, rel, key):
        """A project's status from its page's dropdown: shown at once, saved to the list in a thread."""
        if key:
            self.marks[rel] = key
        else:
            self.marks.pop(rel, None)
        self.paint_sort()
        self.paint_tree(keep_scroll=True)

        def save():
            problem = pj.mark(rel, key)
            if problem:
                GLib.idle_add(lambda: self.say(f"{os.path.basename(rel)}: {problem}", "bad") and False)
        threading.Thread(target=save, daemon=True).start()

    # ---- the popups: move, delete, delete on GitHub, forget ------------------------------------------
    def open_dialog(self, title, *widgets, focus=None, handlers=(), width=560, icon=""):
        """handlers: (widget, handler id) pairs, disconnected when the popup goes: a list being
        destroyed emits row-selected for its rows, and a handler still connected then reached into the
        half-destroyed list (SIGSEGV in gtk_list_box_remove_all)."""
        self.drop_handlers()
        self.handlers = list(handlers)
        win_w = self.window.get_width() if self.host and self.window else 1180
        self.dialog.card.set_size_request(min(width, max(win_w - 80, 360)), -1)   # never wider than the panel
        *said, buttons = widgets   # (dialog_buttons)
        self.dialog.fill(title, said, buttons, icon)
        self.dialog.open(self.host)
        GLib.idle_add(lambda: (focus or self.dialog.card).grab_focus() and False)

    def close_dialog(self):
        self.drop_handlers()
        self.dialog.close()
        self.focus_list()

    def drop_handlers(self):
        for widget, hid in getattr(self, "handlers", []):
            widget.disconnect(hid)
        self.handlers = []

    def dialog_buttons(self, *buttons):
        return button("Cancel", self.close_dialog, tooltip="Esc"), *buttons

    def run_job(self, start, work, after=None):
        """Close the popup, say(start), run work() -> (ok, message) in a thread, say how it went, then
        after(ok) (default: reload the list)."""
        self.close_dialog()
        self.say(start, seconds=300)

        def go():
            ok, msg = work()
            GLib.idle_add(lambda: (self.say(msg, "ok" if ok else "bad", seconds=8),
                                   (after or (lambda ok: self.reload()))(ok)) and False)
        threading.Thread(target=go, daemon=True).start()

    # ---- Start / Stop (projects up / down) -----------------------------------------------------------
    def start_stop(self):
        p = self.current()
        if not p or p.kind == "missing":
            return
        if p.rel in self.running:
            self.run_job(f"stopping {p.name}…", lambda: pj.down(p.rel, report=lambda m: None),
                         after=lambda ok: self.check_running())
        else:
            self.run_job(f"starting {p.name}…", lambda: pj.up(p.rel, report=lambda m: None),
                         after=lambda ok: self.check_running())

    def ask_run_setup(self):
        """Run setup: its own popup (runsetupgui.py): what Start starts, found or saved for both PCs."""
        p = self.current()
        if not p or p.kind == "missing":
            return
        proc = subprocess.Popen([os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                 "runsetupgui.py"), p.rel], start_new_session=True, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)

        def follow():
            # a line ("env") each time it makes a .env: the .env tab follows at once, not when it's shown next
            for _ in proc.stdout:
                GLib.idle_add(lambda: self.load_env(p.rel) and False)
            proc.wait()
        threading.Thread(target=follow, daemon=True).start()

    def busy_note(self, p):
        """A red line naming what runs in the project (moving or deleting it would break it), or None."""
        busy = pj.busy_in(p.rel)
        return para(f"{', '.join(busy)} {'are' if len(busy) > 1 else 'is'} running in it: close "
                     f"{'them' if len(busy) > 1 else 'it'} first.", "red") if busy else None

    def ask_move(self):
        """Move: the folder tree of ~/code (pick where it goes), a new folder inside the picked one if
        you want one, its own name; the line under them shows where it ends up."""
        p = self.current()
        if not p or p.kind == "missing":
            return
        own = lambda g: g == p.rel or g.startswith(p.rel + "/")
        folders = [""] + sorted(g for g in pj.groups() if not own(g))
        tree = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        tree.add_css_class("folders")
        for g in folders:
            depth = g.count("/") + 1 if g else 0
            line = box(False, 8, icon("\uf07b") if MODERN else label("\uf07b", "accent"), label(os.path.basename(g) or "~/code", *(() if g else ("bold",))))
            line.set_margin_start(depth * 18)
            row = Gtk.ListBoxRow(child=line)
            row.rel = g
            tree.append(row)
        scroll = scrolled(tree, vexpand=False)   # the folder tree: up to 260 px, less on a small window
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(max(min(260, (self.window.get_height() if self.host and self.window else 680) - 460), 120))
        new_dir = Gtk.Entry(placeholder_text="new folder inside it (optional)", hexpand=True)
        name = Gtk.Entry(text=p.name, hexpand=True)
        where = para("", "sub")
        move_btn = button("Move", lambda: go(), "primary")

        def target():
            row = tree.get_selected_row()
            parts = [row.rel if row else "", new_dir.get_text().strip().strip("/"), name.get_text().strip().strip("/")]
            return "/".join(x for x in parts if x)

        def update(*_):
            t = target()
            taken = t != p.rel and os.path.exists(f"{pj.ROOT}/{t}")
            where.set_text("stays where it is" if t == p.rel else f"{tilde(pj.ROOT)}/{t}" +
                           ("   (taken)" if taken else ""))
            move_btn.set_sensitive(bool(name.get_text().strip()) and t != p.rel and not taken and not busy)

        def go():
            if move_btn.get_sensitive():
                t = target()
                self.run_job(f"moving {p.name}…", lambda: pj.move(p.rel, t),
                             lambda ok: self.reload(select=t if ok else p.rel))
        handlers = [(tree, tree.connect("row-selected", update))]
        for e in (new_dir, name):
            handlers += [(e, e.connect("changed", update)), (e, e.connect("activate", lambda *_: go()))]
        busy = self.busy_note(p)
        here = folders.index(os.path.dirname(p.rel)) if os.path.dirname(p.rel) in folders else 0
        tree.select_row(tree.get_row_at_index(here))
        update()
        if MODERN:
            return self.open_dialog(self.move_head(p), *self.move_form(p, tree, scroll, new_dir, name, where), *([busy] if busy else []),
                                    self.dialog_buttons(move_btn), focus=tree, handlers=handlers)
        self.open_dialog(f"Move {p.name}", para(f"from {tilde(p.path)}", "dim"), scroll,
                         box(False, 10, label("New folder", "form-label"), new_dir),
                         box(False, 10, label("Name", "form-label"), name),
                         box(False, 10, label("Goes to", "form-label"), where),
                         *([busy] if busy else []),
                         para("Its HDD backup copy moves with it (codesync), and the list records it.", "dim"),
                         self.dialog_buttons(move_btn), focus=tree, handlers=handlers)

    def move_head(self, p):
        """Modern's Move: whose it is, as on its page: the mark, the name, what comes along."""
        words = para(f"Move {p.name}", "ask-question")
        words.set_tooltip_text("Its HDD backup copy moves with it (codesync), and the list records it")
        words.set_valign(Gtk.Align.CENTER)
        words.set_hexpand(True)
        return box(False, 14, mark(p.rel, "big"), words)

    def move_form(self, p, tree, scroll, new_dir, name, where):
        """Where to (the tree), then the name and a new folder side by side, then the way it goes: from, to."""
        tree.add_css_class("move-tree")
        new_dir.set_placeholder_text("e.g. archive")
        fields = beside(field("Name", name), field("New folder inside it", new_dir, optional=True))
        way = Gtk.Grid(column_spacing=14, row_spacing=6, css_classes=["move-way"])
        for i, (word, w) in enumerate((("From", para(tilde(p.path), "sub")), ("To", where))):
            way.attach(label(word, "setting-sub"), 0, i, 1, 1)
            w.set_hexpand(True)
            way.attach(w, 1, i, 1, 1)
        parts = (field("Folder", scroll), fields, way)
        for w in parts[:2]:   # a field keeps room for its help under it: the last needs none
            w.set_margin_top(8)
        return parts

    def ask_commit(self, path=None):
        """Commit: its own popup (commitgui.py), like every other panel; the live look sees the result.
        From a file in the Changes tab: that file's diff shown first."""
        p = self.current()
        if p and p.kind == "repo":
            self.open_popup(os.path.join(os.path.dirname(os.path.abspath(__file__)), "commitgui.py"), p.rel,
                        *([path] if path else []))

    def ask(self):
        """Ask: a read-only chat about the projects, its own popup (askgui.py), about the selected one first."""
        p = self.current()
        self.open_popup(os.path.join(os.path.dirname(os.path.abspath(__file__)), "askgui.py"),
                    *([p.rel] if p else []))

    def ask_delete(self):
        p = self.current()
        if not p or p.kind == "missing":
            return
        risk, busy = pj.at_risk(p.rel), self.busy_note(p)
        lines = [para(f"{tilde(p.path)} goes, and it's dropped from the list.", "sub")]
        if risk:
            lines.append(para("Only this copy has: " + ", ".join(risk) + ".", "red"))
        if busy:
            lines.append(busy)
        lines.append(para("If codesync backs it up, the HDD copy goes to its trash (kept 30 days).", "dim"))
        go = button("Delete folder", lambda: self.run_job(f"deleting {p.name}…", lambda: pj.delete(p.rel),
                                                          lambda ok: (self.reload(), ok and self.pages.set_visible_child_name("empty"))),
                    "danger-fill")
        go.set_sensitive(not busy)
        self.open_dialog(f"Delete {p.name}?", *lines, self.dialog_buttons(go), focus=go, icon="\uf1f8")

    def ask_delete_github(self):
        p = self.current()
        repo = pj.github_repo(p.entry.get("url", "")) if p else None
        if not repo:
            return
        short = repo.split("/")[1]
        confirm = Gtk.Entry(placeholder_text=f"type {short} to confirm", hexpand=True)
        go = button("Delete on GitHub", lambda: start(), "danger-fill")
        go.set_sensitive(False)
        handlers = [(confirm, confirm.connect("changed", lambda e: go.set_sensitive(e.get_text().strip() == short))),
                    (confirm, confirm.connect("activate", lambda *_: go.get_sensitive() and start()))]

        def start():
            self.close_dialog()
            self.say(f"deleting {repo} on GitHub…", seconds=120)

            def work():
                ok, msg, scope = pj.delete_on_github(p.rel) if p.kind != "missing" else self.delete_missing_on_github(repo)
                GLib.idle_add(lambda: self.after_github(p, repo, ok, msg, scope) and False)
            threading.Thread(target=work, daemon=True).start()
        here = ("The folder here stays: its GitHub remote is removed and it becomes local-only."
                if p.kind != "missing" else "It isn't cloned here: it's dropped from the list too.")
        self.open_dialog(f"Delete {repo} on GitHub?",
                         para("The repository goes with its issues, pull requests, releases and wiki. GitHub can "
                               "restore it for 90 days (Settings → Repositories → Deleted repositories).", "sub"),
                         para(here, "dim"), confirm, self.dialog_buttons(go), focus=confirm, handlers=handlers, icon="\uf1f8")

    def delete_missing_on_github(self, repo):
        r = subprocess.run(["gh", "repo", "delete", repo, "--yes"], capture_output=True, text=True, timeout=60)
        if r.returncode:
            return False, pj.last_line(r.stderr, "gh failed"), "delete_repo" in r.stderr
        data = pj.load()
        data["projects"] = [e for e in data["projects"] if pj.github_repo(e["url"]) != repo]
        pj.save(data)
        pj.commit(f"deleted {repo} on GitHub")
        return True, f"{repo} deleted on GitHub (GitHub can restore it for 90 days)", False

    def after_github(self, p, repo, ok, msg, scope):
        if scope:   # gh's token can't delete repos: grant it once, in a terminal (a browser login)
            self.say("")
            self.open_dialog("GitHub needs your permission first",
                             para("gh can't delete repositories yet. Grant it once (gh auth refresh adds the "
                                   "delete_repo scope; a browser page asks you), then delete again.", "sub"),
                             self.dialog_buttons(button("Grant permission", lambda: (
                                 self.terminal(["gh", "auth", "refresh", "-h", "github.com", "-s", "delete_repo"],
                                               "gh auth refresh"), self.close_dialog()), "primary")), icon="\uf023")
            return
        self.say(msg, "ok" if ok else "bad", seconds=10)
        if ok:
            self.gh_admin.pop(repo, None)
            self.reload(select=p.rel if p.kind != "missing" else None)

    def ask_forget(self):
        p = self.current()
        if not p:
            return

        def work():
            data = pj.load()
            data["projects"] = [e for e in data["projects"] if e["path"] != p.rel]
            pj.save(data)
            problem = pj.commit(f"forget {p.rel}")
            return True, f"{p.name}: dropped from the list" + (f" ({problem})" if problem else "")
        self.open_dialog(f"Remove {p.name} from the list?",
                         para("It's dropped from the list. Nothing else changes: on GitHub, or on another PC.",
                               "sub"),
                         self.dialog_buttons(button("Remove", lambda: self.run_job("removing it from the list…", work), "danger-fill")), icon="\uf1f8")

    def git_job(self, start, work):
        """say(start), run work(p) -> (ok, message) in a thread, report it, count the project again and redraw it. One at a
        time per project: its buttons turn meanwhile."""
        p = self.current()
        if not p:
            return
        if self.syncing or p.rel in self.working:
            self.say(f"{p.name}: {'syncing every project' if self.syncing else self.working[p.rel]} first", "bad")
            return
        self.working[p.rel] = start
        self.say(start, seconds=300)
        self.show_detail(fetch=False)

        def run_it():
            try:
                with self.lock(p):
                    ok, msg = work(p)
                recount(p)
            except Exception as e:   # (its buttons come back whatever happened)
                ok, msg = False, str(e)
            GLib.idle_add(done, ok, msg)

        def done(ok, msg):
            self.working.pop(p.rel, None)
            self.say(f"{p.name}: {msg}", "ok" if ok else "bad", seconds=10)
            self.paint_tree(keep_scroll=True)
            if p.rel == self.selected and self.pages.get_visible_child_name() == "detail":
                self.show_detail(fetch=False)
            return False
        threading.Thread(target=run_it, daemon=True).start()

    # ---- Sync: GitHub's side down, never merging or pushing (pj.sync) -------------------------------
    def synced(self, p):
        """In a thread: pj.sync, and what it says about whether GitHub answers."""
        rep = pj.sync(p.rel)
        self.fetched[p.rel] = time.time()
        (self.unreached.add if rep["error"] else self.unreached.discard)(p.rel)
        return rep

    def sync_one(self):
        p = self.current()
        if p and p.kind == "repo":
            def work(p):
                rep = self.synced(p)
                return not rep["error"], sync_summary([rep])
            self.git_job(f"syncing {p.name}\u2026", work)

    def sync_all(self):
        """Every repo, 8 at a time, the progress in the status line; then a summary."""
        if self.syncing:
            return
        repos = [p for p in self.projects if p.kind == "repo"]
        self.syncing, done, reps = True, [0], []
        self.sync_done = (0, len(repos))
        lock = threading.Lock()

        def one(p):
            try:
                with self.lock(p):
                    rep = self.synced(p)
                recount(p)
            except Exception as e:   # (one repo that can't be read doesn't stop the count)
                rep = {"updated": [], "created": [], "deleted": [], "skipped": [], "diverged": [], "error": str(e), "note": ""}
            with lock:
                reps.append(rep)
                done[0] += 1
                n = done[0]
            GLib.idle_add(self.sync_progress, n, len(repos))

        def go():
            with ThreadPoolExecutor(8) as pool:
                list(pool.map(one, repos))
            self.fetched_all = self.counted_all = time.time()
            GLib.idle_add(finished)

        def finished():
            self.syncing = False
            self.say(sync_summary(reps), "bad" if any(r["error"] for r in reps) else "ok", seconds=15)
            self.paint_tree(keep_scroll=True)
            if self.current() and self.pages.get_visible_child_name() == "detail":
                self.show_detail(fetch=False)
            return False
        self.say(f"syncing {len(repos)} projects\u2026", seconds=300)
        self.paint_filters()   # the button says so at once
        if self.sync_here:
            busy(self.sync_here, True)
        threading.Thread(target=go, daemon=True).start()

    def sync_progress(self, n, total):
        """A repo synced: the button and status line count up, the tabs and the list follow as it goes."""
        self.sync_done = (n, total)
        if self.syncing:
            self.say(f"syncing {n} / {total}…", seconds=300)
            self.paint_tree(keep_scroll=True)   # repaints only what changed; the tabs' counts always
        return False

    def fetch(self):
        p = self.openable()
        if p and p.kind == "repo":
            def work(p):
                ok = pj.fetch(p.path)[0]
                return ok, "checked GitHub" if ok else "GitHub couldn't be reached"
            self.git_job(f"checking {p.name}\u2026", work)

    def pull(self, branch=None):
        p = self.openable()
        if p and p.kind == "repo":
            b = branch or p.branch
            self.git_job(f"pulling {b}…", lambda p: pj.pull_ff(p.path, b))

    def push(self, branch=None):
        p = self.openable()
        if p and p.kind == "repo":
            b = branch or p.branch
            self.git_job(f"pushing {b}…", lambda p: pj.push(p.path, b))

    def checkout(self, b):
        p = self.openable()
        if not p:
            return
        if pj.state(p.rel)[0]:
            self.say(f"{p.name} has uncommitted changes: commit or stash them before switching", "bad")
            return
        name = b["name"] if b["local"] else b["name"].partition("/")[2]   # a remote one: a local tracking branch

        def work(p):
            ok, out = pj.git(p.path, "switch", "-q", name)
            return ok, f"on {name}" if ok else pj.last_line(out, "switch failed")
        self.git_job(f"switching to {name}…", work)

    def clone(self):
        p = self.current()
        if not p or p.kind != "missing" or self.busy or self.clones.get(p.rel) == "":
            return
        self.clones[p.rel] = ""
        self.paint_away(p, False)
        self.say(f"cloning {p.name}…", seconds=600)

        def work():
            ok, detail = pj.clone_one(p.entry, lambda text: GLib.idle_add(
                lambda: self.say(f"cloning {p.name}… {text}", seconds=600) and False))
            msg = f"cloned {p.name}, {detail}" if ok else f"{p.name}: {detail}"
            def done():
                self.clones[p.rel] = None if ok else detail
                self.say(msg, "ok" if ok else "bad")
                here = self.pages.get_visible_child_name() == "detail"   # (you may have moved on, or be filling the New form)
                self.reload(select=self.selected if here else None)
                return False
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    # ---- + New -----------------------------------------------------------------------------------
    def build_new(self):
        self.new_name = Gtk.Entry(placeholder_text="my-app", hexpand=True)
        self.new_name.connect("changed", lambda *_: self.new_preview())
        self.new_name.connect("activate", lambda *_: self.create())
        self.folder_box = box(False, 0)
        self.new_folder = Gtk.Entry(placeholder_text="clients/acme", hexpand=True)
        self.new_folder.connect("changed", lambda *_: self.new_preview())
        self.start_box = box(False, 0)
        self.new_url = Gtk.Entry(placeholder_text="https://github.com/owner/repo.git", hexpand=True)
        self.new_url.connect("changed", lambda *_: self.new_preview())
        self.repo_box = box(False, 0)
        self.owner_box = box(False, 0)
        self.gh_switch = switch(True, lambda on: self.new_preview())
        self.private_switch = switch(True, lambda on: self.new_preview())
        self.preview = label("", "dim", wrap=True)
        self.create_btn = button("Create", self.create, "primary")
        if MODERN:
            return self.build_new_modern()

        for e in (self.new_name, self.new_folder, self.new_url):
            e.set_hexpand(False)
            e.set_size_request(300, -1)
        # each setting on a line with what it means, not labels beside a field as wide as the window
        self.folder_row2 = setting_row("New folder", "made in ~/code", self.new_folder)
        self.url_row = setting_row("URL", "of the repo to clone", self.new_url)
        self.repo_row = setting_row("Repo", "one of yours that isn't here yet", self.repo_box)
        self.gh_repo_row = setting_row("Create a GitHub repo", "and push the first commit to it", self.gh_switch)
        self.owner_row = setting_row("Owner", "your account, or an organisation you're in", self.owner_box)
        self.private_row = setting_row("Private", "only you, and who you invite, can see it", self.private_switch)
        self.gh_head = rule_heading("GitHub", spaced=True)
        self.preview.add_css_class("bare")
        self.preview.set_margin_top(16)
        buttons = box(False, 8, self.create_btn, button("Cancel", self.leave_page, "flat"), classes=("bare",))
        buttons.set_margin_top(12)
        page = box(True, 0, label("New project", "heading", "bare"),
                   rule_heading("Project", spaced=True),
                   setting_row("Name", "also its folder's name", self.new_name),
                   setting_row("Folder", "where in ~/code it goes", self.folder_box), self.folder_row2,
                   setting_row("Start from", "", self.start_box), self.url_row, self.repo_row,
                   self.gh_head, self.gh_repo_row, self.owner_row, self.private_row, self.preview, buttons)
        carded(page)
        page.set_size_request(640, -1)
        page.set_halign(Gtk.Align.START)
        page.set_valign(Gtk.Align.START)
        return scrolled(page)   # a hidden page's height counts too: it made the whole window taller than the screen

    def build_new_modern(self):
        """The page's whole width: what to start from as tiles, then the project beside GitHub and what Create makes."""
        head = form_head("New project", "A folder in ~/code with git in it", button("Cancel", self.leave_page, "flat"), self.create_btn)
        self.template_box = box(False, 0)
        self.template_row = field("Template", self.template_box)
        self.url_row = field("URL", self.new_url)
        self.repo_row = field("Repo", self.repo_box, "One of yours that isn't here yet")
        self.folder_row2 = field("New folder", self.new_folder, "Made in ~/code")
        self.name_row = field("Name", self.new_name, "Also its folder's name")
        fields = part(self.template_row, self.url_row, self.repo_row, self.name_row,
                     field("Folder", self.folder_box, "Where in ~/code it goes"), self.folder_row2)
        self.gh_repo_row = setting_row("Create a GitHub repo", "and push the first commit to it", self.gh_switch)
        self.owner_row = setting_row("Owner", "your account, or an organisation you're in", self.owner_box)
        self.private_row = setting_row("Private", "only you, and who you invite, can see it", self.private_switch)
        for w in (self.gh_repo_row, self.owner_row, self.private_row):
            w.get_first_child().set_valign(Gtk.Align.CENTER)
        self.gh_head = box(True, 0, self.gh_repo_row, self.owner_row, self.private_row, classes=("card", "group"))   # hidden whole when it clones
        self.goes = label("", "new-goes", ellipsize=True)
        lines = box(True, 2, self.goes, self.preview)
        lines.set_hexpand(True)
        makes = box(False, 12, tile("\uf07b"), lines, classes=("card", "new-makes"))
        makes.set_tooltip_text("What Create makes")
        return scrolled(box(True, 20, head, self.start_box, beside(fields, box(True, 20, self.gh_head, makes), spacing=20)))

    def start_tiles(self, templates):
        """Modern's Start from: a tile each, the chosen one outlined. Template only when ~/code/templates has one."""
        self.template = templates[0] if templates else ""
        clear(self.template_box)
        if templates:
            pick = dropdown([(t, t) for t in templates], self.template,
                            lambda t: (setattr(self, "template", t), self.pick_start(f"t:{t}")))
            pick.set_hexpand(True)
            self.template_box.append(pick)

        def chosen(key):
            self.pick_start(f"t:{self.template}" if key == "template" else key)
            (self.new_url if key == "clone" else self.new_name).grab_focus()
        tiles([("empty", "\uf067", "Empty", "A README and git"),
               *([("template", "\uf0c5", "Template", "A copy of one of yours")] if templates else []),
               ("github", "\uf0ed", "Clone from GitHub", "A repo of yours"),
               ("clone", "\uf0c1", "Clone a URL", "Any git repo")], "empty", chosen, into=self.start_box)

    def show_new(self):
        if self.busy or not os.path.exists(pj.LIST):
            return
        for e in (self.new_name, self.new_url, self.new_folder):
            e.set_text("")
        here = self.current()
        # ~/code itself, or the selected project's folder when it's one of several repos (frontend + backend)
        group = os.path.dirname(here.rel) if here else ""
        folders = pj.groups()
        self.folder = group if group in folders else ""
        clear(self.folder_box)
        self.folder_box.append(dropdown([("", "~/code")] + [(f, f) for f in folders] + [(NEW_FOLDER, NEW_FOLDER)], self.folder,
                                        lambda f: (setattr(self, "folder", f), self.new_preview())))
        tdir = f"{pj.ROOT}/templates"
        # a folder without a file in it isn't one (Docker leaves empty, root-owned folders where a compose
        # file mounted a file that wasn't there)
        templates = sorted(n for n in os.listdir(tdir) if not n.startswith(".") and os.path.isdir(f"{tdir}/{n}")
                           and any(fs for _, _, fs in os.walk(f"{tdir}/{n}"))) if os.path.isdir(tdir) else []
        self.start = "empty"
        clear(self.start_box)
        if MODERN:
            self.start_tiles(templates)
            self.folder_box.get_first_child().set_hexpand(True)
        else:
            self.start_box.append(dropdown([("empty", "Empty (README + git)")]
                                           + [(f"t:{t}", f"Template: {t}") for t in templates]
                                           + [("github", "Clone from GitHub"), ("clone", "Clone a URL")], "empty",
                                           self.pick_start))
        self.repos = None             # the GitHub repos not in the list, asked once "Clone from GitHub" is picked
        self.repo = None
        self.owner = None   # not known yet
        clear(self.owner_box)
        self.owner_box.append(label("loading…", "dim"))
        threading.Thread(target=lambda: GLib.idle_add(self.paint_owners, pj.gh_owners()), daemon=True).start()
        self.pages.set_visible_child_name("new")
        self.new_preview()
        GLib.idle_add(lambda: self.new_name.grab_focus() and False)

    def pick_start(self, start):
        self.start = start
        if start == "github" and self.repos is None:
            self.repos = []
            clear(self.repo_box)
            self.repo_box.append(label("loading your repos…", "dim"))
            threading.Thread(target=lambda: GLib.idle_add(self.paint_repos, pj.gh_repos()), daemon=True).start()
        self.new_preview()

    def paint_repos(self, repos):
        self.repos = repos
        clear(self.repo_box)
        if repos:
            self.repo_box.append(dropdown([("", "pick a repo (type to search)")]
                                          + [(r["url"], r["name"] + ("  · private" if r["private"] else ""))
                                             for r in repos], "",
                                          lambda url: (setattr(self, "repo", next((r for r in repos if r["url"] == url), None)),
                                                       self.new_preview()), search=True))
            self.repo_box.get_first_child().set_hexpand(MODERN)
        else:
            self.repo_box.append(label("every repo of yours is in the list already, or gh isn't logged in "
                                       "(gh auth login)", "amber", wrap=True))
        self.new_preview()
        return False

    def clone_url(self):
        """The URL the form clones ("" when it doesn't clone, or nothing's picked yet)."""
        if self.start == "github":
            return self.repo["url"] if self.repo else ""
        return self.new_url.get_text().strip() if self.start == "clone" else ""

    def paint_owners(self, owners):
        clear(self.owner_box)
        if owners:
            self.owner = owners[0]
            self.owner_box.append(dropdown([(o, o) for o in owners], self.owner,
                                           lambda o: (setattr(self, "owner", o), self.new_preview())))
        else:
            self.owner = ""
            self.owner_box.append(label("gh isn't logged in (gh auth login): no GitHub repo", "amber", wrap=MODERN))
            self.gh_switch.set_active(False)
        self.new_preview()
        return False

    def new_rel(self):
        """(folder, name) the form would create; the name comes from the URL when cloning without one."""
        folder = self.new_folder.get_text().strip().strip("/") if self.folder == NEW_FOLDER else self.folder
        name = self.new_name.get_text()
        if not name.strip() and self.clone_url():
            name = pj.repo_name(self.clone_url())
        return folder, pj.kebab(name)

    def new_preview(self):
        if self.start is None:
            return
        cloning = self.start in ("clone", "github")
        self.folder_row2.set_visible(self.folder == NEW_FOLDER)
        self.url_row.set_visible(self.start == "clone")
        self.repo_row.set_visible(self.start == "github")
        for w in (self.gh_head, self.gh_repo_row):
            w.set_visible(not cloning)
        if self.gh_repo_row.get_parent().has_css_class("group"):   # Modern: its card too
            self.gh_repo_row.get_parent().set_visible(not cloning)
        for w in (self.owner_row, self.private_row):   # nothing to choose without a repo
            w.set_visible(not cloning and self.gh_switch.get_active())
        folder, name = self.new_rel()
        rel = f"{folder}/{name}" if folder else name
        problem = ("a name" if not name else "a folder" if self.folder == NEW_FOLDER and not folder else
                   "a repo" if self.start == "github" and not self.repo else
                   "a URL" if cloning and not self.clone_url() else "")
        exists = not problem and os.path.exists(f"{pj.ROOT}/{rel}")
        if problem:
            self.preview.set_text(f"Give it {problem} to create it." if problem != "a repo" else "Pick a repo to clone it.")
        elif exists:
            self.preview.set_text("It already exists: another name, or another folder." if MODERN else f"~/code/{rel} already exists.")
        else:
            gh = self.gh_switch.get_active() and self.owner
            what = ((f"{self.repo['name']}, " if self.start == "github" else "") + "cloned with every branch" if cloning else
                    f"GitHub: {self.owner}/{name}, {'private' if self.private_switch.get_active() else 'public'}"
                    if gh else "asking GitHub who you are…" if self.gh_switch.get_active() and self.owner is None else
                    "on this PC only, no GitHub repo")
            self.preview.set_text(what[0].upper() + what[1:] if MODERN else f"Creates ~/code/{rel} · {what}")
        if MODERN:
            self.template_row.set_visible(self.start.startswith("t:"))
            self.new_name.set_placeholder_text((pj.repo_name(self.clone_url()) if self.clone_url() else "the repo's own") if cloning else "my-app")
            self.goes.set_text(f"~/code/{rel}" if name else f"~/code/{folder}/…" if folder else "~/code/…")
            self.preview.set_css_classes(["amber"] if exists else ["setting-sub"])
        waiting = not cloning and self.gh_switch.get_active() and self.owner is None   # it would skip the repo asked for
        self.create_btn.set_sensitive(not problem and not exists and not waiting and not self.busy)

    def create(self):
        if self.busy or not self.create_btn.get_sensitive():
            return
        folder, name = self.new_rel()
        rel = f"{folder}/{name}" if folder else name
        start, url = self.start, self.clone_url()
        owner = self.owner if self.gh_switch.get_active() else ""
        private = self.private_switch.get_active()
        self.busy = True
        self.create_btn.set_sensitive(False)

        def say(msg):
            GLib.idle_add(lambda: self.say(msg, seconds=300) and False)

        def work():
            if start in ("clone", "github"):
                say(f"cloning into {rel}…")
                ok, detail = pj.clone_one({"path": rel, "url": url}, lambda text: say(f"cloning into {rel}… {text}"))
                if ok:
                    pj.scan(quiet=True)
                msg = f"cloned {rel}, {detail}" if ok else detail
            else:
                ok, msg = pj.new_project(rel, start[2:] if start.startswith("t:") else "", owner, private, say=say)
            GLib.idle_add(self.created, ok, msg, rel)
        threading.Thread(target=work, daemon=True).start()

    def created(self, ok, msg, rel):
        self.busy = False
        self.say(msg, "ok" if ok else "bad", seconds=8)
        if ok or os.path.exists(f"{pj.ROOT}/{rel}"):
            self.reload(select=rel)
        else:
            self.new_preview()
        return False

    def leave_page(self):
        if self.busy:
            return
        self.pages.set_visible_child_name("empty")
        if self.current():
            self.show_detail(fetch=False)
        self.focus_list()

    # ---- a new PC: the setup page ----------------------------------------------------------------
    def build_setup(self):
        """The list's URL and Restore (filled in when gh finds a code-projects repo); a new list is the
        small button under it. GitHub only shows up when gh isn't logged in (private repos need it)."""
        self.gh_state = label("checking GitHub…", "dim", wrap=True)
        self.gh_login_btn = button("Log in to GitHub", lambda: self.terminal(["gh", "auth", "login"], "gh auth login"))
        self.gh_row = box(False, 8, self.gh_login_btn, button("Check again", self.check_gh, "flat"))
        self.list_url = Gtk.Entry(placeholder_text="https://github.com/<you>/code-projects", hexpand=True)
        self.list_url.connect("activate", lambda *_: self.restore())
        restore = box(False, 8, self.list_url, button("Restore", self.restore, "primary",
                                                      tooltip="clone the list, then every project in it"))
        restore.set_margin_top(16)
        fresh = button("Start a new list instead", self.create_list, "flat",
                       tooltip="a private GitHub repo listing what's in ~/code now")
        fresh.set_halign(Gtk.Align.START)
        fresh.set_margin_top(8)
        return box(True, 6, label("Set up Projects on this PC", "heading"),
                   label("Paste your project list's URL: every project in it is cloned back.", "sub", wrap=True),
                   self.gh_state, self.gh_row, restore, fresh)

    def show_setup(self):
        for w in children(self.pages.get_child_by_name("setup")):
            if isinstance(w, Gtk.Label) and w.get_wrap():
                w.set_max_width_chars(80)   # a paragraph's natural width, not one long line
        self.pages.set_visible_child_name("setup")
        self.check_gh()

    def check_gh(self):
        self.gh_state.set_text("checking GitHub…")

        def work():
            user = pj.gh_login()
            GLib.idle_add(self.paint_gh, user, pj.list_url() if user else "")
        threading.Thread(target=work, daemon=True).start()

    def paint_gh(self, user, url):
        if user:
            self.gh_state.set_text("" if url else f"No code-projects repo under {user} on GitHub.")
        else:
            self.gh_state.set_text("Log in to GitHub first: your list is a private repo.")
        self.gh_state.set_visible(bool(self.gh_state.get_text()))
        self.gh_row.set_visible(not user)
        if url and not self.list_url.get_text():
            self.list_url.set_text(url)
        return False

    def restore(self):
        if self.busy:
            return
        url = self.list_url.get_text().strip()
        self.busy = True
        self.say("getting the list…", seconds=300)
        threading.Thread(target=lambda: GLib.idle_add(self.restored, pj.get_list(url)), daemon=True).start()

    def restored(self, problem):
        if problem:
            self.busy = False
            self.say(problem, "bad", seconds=10)
            return False
        self.say("putting what's already in ~/code where the list says…", seconds=300)

        def work():
            # the list's folder structure: what's here moves to its listed folder, the rest to
            # unsorted/ and into the list (the scan records it and pushes)
            moves = pj.arrange(report=lambda line: None)
            pj.scan(quiet=True)
            GLib.idle_add(self.arranged, moves)
        threading.Thread(target=work, daemon=True).start()
        return False

    def arranged(self, moves):
        self.busy = False
        self.reload()
        self.clone_missing()
        if moves:
            unsorted = sum(dst.startswith(pj.UNSORTED + "/") for _, dst in moves)
            self.say(f"moved {len(moves) - unsorted} project(s) to their listed folders, "
                     f"{unsorted} not in the list to {pj.UNSORTED}/ (now listed)", seconds=12)
        return False

    def create_list(self):
        if self.busy:
            return
        self.busy = True
        self.say("creating the list…", seconds=300)
        threading.Thread(target=lambda: GLib.idle_add(self.list_created, *pj.init_list()), daemon=True).start()

    def list_created(self, ok, msg):
        self.busy = False
        self.say("List created. Add projects with + New (Clone a URL)." if ok else msg, "ok" if ok else "bad", 10)
        if ok:
            self.reload()
            self.pages.set_visible_child_name("empty")
        return False

    # ---- clone progress --------------------------------------------------------------------------
    def build_progress(self):
        self.prog_title = label("", "heading")
        self.prog_counts = label("", "sub")
        self.prog_counts.set_hexpand(True)
        self.prog_stop = button("Stop", self.stop_clones, "danger", tooltip="finish the running ones, skip the rest")
        self.prog_done = button("Done", self.leave_page, "primary")
        self.prog_list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self.prog_list.add_css_class("branch-list")
        top = box(False, 12, self.prog_counts, self.prog_stop, self.prog_done)
        top.set_margin_top(6)
        lst = scrolled(self.prog_list)
        lst.set_margin_top(12)
        if not MODERN:
            return box(True, 0, self.prog_title, top, lst)
        top.remove(self.prog_counts)   # the buttons beside the title and its counts, a bar for the whole run under them
        self.prog_title.set_hexpand(True)
        top.set_margin_top(0)
        top.set_valign(Gtk.Align.CENTER)
        self.prog_bar = Gtk.ProgressBar(margin_top=14)
        self.prog_list.add_css_class("clones")
        return box(True, 0, box(False, 12, box(True, 2, self.prog_title, self.prog_counts), top), self.prog_bar, lst)

    def clone_missing(self):
        if self.busy:
            return
        todo = pj.missing()
        if not todo:
            self.say("every listed project is already here")
            self.reload()   # the panel thought some weren't: show them
            return
        self.busy = True
        self.stop = threading.Event()
        self.prog_title.set_text(f"Cloning {len(todo)} project{'s' * (len(todo) > 1)}")
        self.prog_state, self.prog_part = {}, {}   # rel -> its spinner and state; how much of it is downloaded (0 to 1)
        self.prog_tally = {"ok": 0, "failed": 0, "skipped": 0}
        clear(self.prog_list)
        for e in todo:
            st = label("waiting", "dim", xalign=1.0, ellipsize=True)   # an error is what gets cut, not the name
            st.set_max_width_chars(1)
            spin = Gtk.Spinner()
            if MODERN:   # as in the list: its letters, its folder dimmed; the spinner by the state, only while it turns
                folder, _, name = e["path"].rpartition("/")
                spin.set_visible(False)
                line = box(False, 10, mark(e["path"], "pj-mark"),
                           label((f"<span foreground='{recolor('#737aa2')}'>{GLib.markup_escape_text(folder)}/</span>"
                                  if folder else "") + GLib.markup_escape_text(name), markup=True), st, spin)
            else:
                line = box(False, 10, spin, label(e["path"]), st)
            self.prog_list.append(Gtk.ListBoxRow(child=line, activatable=False))
            self.prog_state[e["path"]] = (spin, st)
        self.prog_stop.set_visible(True)
        self.prog_stop.set_sensitive(True)
        self.prog_done.set_visible(False)
        self.paint_counts(len(todo))
        self.pages.set_visible_child_name("progress")

        def report(e, state, detail):
            GLib.idle_add(self.progress, e["path"], state, detail, len(todo))

        def work():
            pj.clone_all(todo, report, self.stop)
            GLib.idle_add(self.clones_done)
        threading.Thread(target=work, daemon=True).start()

    def progress(self, rel, state, detail, total):
        spin, st = self.prog_state[rel]
        going = state in ("started", "progress")
        spin.set_spinning(going)
        if MODERN:
            spin.set_visible(going)
        share = re.match(r"(\d+)%", detail) if state == "progress" else None
        if share:
            self.prog_part[rel] = int(share[1]) / 100
        elif not going:
            self.prog_part[rel] = 1
        for c in ("dim", "green", "red"):
            st.remove_css_class(c)
        text, cls = {"started": ("cloning…", "dim"), "progress": (detail, "dim"), "ok": (f"✓ {detail}", "green"),
                     "failed": (f"✗ {detail}", "red"), "skipped": ("skipped", "dim")}[state]
        st.set_text(text)
        st.set_tooltip_text(detail or None)
        st.add_css_class(cls)
        if state in self.prog_tally:
            self.prog_tally[state] += 1
        self.paint_counts(total)
        return False

    def paint_counts(self, total):
        t = self.prog_tally
        bits = [f"{sum(t.values())} of {total}", f"{t['ok']} cloned"]
        if t["failed"]:
            bits.append(f"{t['failed']} failed")
        if t["skipped"]:
            bits.append(f"{t['skipped']} skipped")
        if sum(t.values()) == total and not self.prog_done.get_visible():   # clone_all still brings their .env files: nothing left to stop
            self.prog_stop.set_visible(False)
            bits.append("finishing…")
        self.prog_counts.set_text(" · ".join(bits))
        if MODERN:
            self.prog_bar.set_fraction(sum(self.prog_part.values()) / total)

    def stop_clones(self):
        if self.stop:
            self.stop.set()
            self.prog_stop.set_sensitive(False)
            self.say("stopping after the running clones…")

    def clones_done(self):
        # still busy until the list is repainted, and the focus is Done's: left to GTK, it goes to a project's row,
        # which selects it and leaves this page before the result was seen
        self.prog_done.set_visible(True)
        self.prog_done.grab_focus()
        self.prog_stop.set_visible(False)
        t = self.prog_tally
        self.paint_counts(len(self.prog_state))
        self.prog_title.set_text(f"Cloned {t['ok']} project{'s' * (t['ok'] != 1)}")
        self.say(f"{t['ok']} cloned" + (f", {t['failed']} failed" if t["failed"] else ""),
                 "bad" if t["failed"] else "ok", seconds=10)
        self.projects = load_projects()
        self.paint_tree()
        self.busy = False
        self.update_counts()
        threading.Thread(target=self.count_changes, daemon=True).start()
        return False

    # ---- keys ------------------------------------------------------------------------------------
    def key(self, keyval, state):
        page = self.pages.get_visible_child_name()
        row = self.tree.get_selected_row()
        if self.dialog.up:   # a popup is open: Esc closes it, everything else is its own
            if keyval == Gdk.KEY_Escape:
                self.close_dialog()
                return True
            return False
        if (state & Gdk.ModifierType.CONTROL_MASK and keyval in (Gdk.KEY_s, Gdk.KEY_S) and page == "detail"
                and self.tab == "env"):
            self.env_editor.save_all()
            return True
        if keyval == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
                self.focus_list()
            elif page in ("new", "progress") and not self.busy:
                self.leave_page()
            else:
                self.close()
            return True
        if self.typing():
            return False
        if keyval == Gdk.KEY_slash:
            self.search.grab_focus()
        elif keyval == Gdk.KEY_question:
            self.ask()
        elif keyval == Gdk.KEY_Tab and page == "detail" and self.tabs_bar.get_visible():
            order = [n for n in self.tab_btns if self.tab_btns[n].get_visible()]
            self.switch_tab(order[(order.index(self.tab) + 1) % len(order)])
        elif keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and row and row.kind in ("group", "project"):
            group = row.key if row.kind == "group" else os.path.dirname(row.key)
            if row.kind == "project" and row.extra == "pinned" and group:
                group = f"{PINNED}/{group}"
            if self.sort == BY_STATUS and row.kind == "project":
                group = f"{BY_STATUS}/{self.marks.get(row.key) or 'none'}"
            if group and not self.search.get_text() and self.filter == "all":
                self.fold(group, shut=keyval == Gdk.KEY_Left)
        elif Gdk.KEY_1 <= keyval <= Gdk.KEY_4:
            self.set_filter(FILTERS[keyval - Gdk.KEY_1][0])
        elif keyval == Gdk.KEY_n:
            self.show_new()
        elif keyval == Gdk.KEY_t:
            self.open_term()
        elif keyval == Gdk.KEY_a:
            self.open_agent()
        elif keyval == Gdk.KEY_r and page == "detail":
            self.start_stop()
        elif keyval == Gdk.KEY_s and page == "detail":
            self.sync_one()
        elif keyval == Gdk.KEY_u and page == "detail":
            p = self.current()
            if p and p.kind == "repo" and getattr(self, "away_now", {}).get(p.branch):
                self.push()
            elif p:
                self.say(f"{p.name}: nothing to push on {p.branch or 'this commit'}", "ok")
        elif keyval == Gdk.KEY_f:
            self.fetch()
        elif keyval == Gdk.KEY_g:
            self.open_web()
        elif keyval == Gdk.KEY_c and page == "detail":
            self.ask_commit()
        elif keyval == Gdk.KEY_p and page == "detail":
            self.toggle_pin()
        elif keyval == Gdk.KEY_m and page == "detail":
            self.ask_move()
        elif keyval == Gdk.KEY_Delete and page == "detail":
            self.ask_delete()
        else:
            return False
        return True


def make():
    return Projects()


def main():
    # a workspace app (Projects, 5 by default; workspaces.conf), maximized there like the Docker panel
    run(make(), "sami.projects", (1180, 680), toggle=False)


if __name__ == "__main__":
    main()
