#!/usr/bin/env python3
# sidebar.py — agentmux's two sidebars:  sidebar.py projects  |  sidebar.py agents
# In the panels' look (term.py): icon + title with the blue-then-grey underline, #292e42 selection
# rows, blue rule headings, key hints on the last line.
#
# Kept current without polling: a tmux control-mode client on the agents server subscribes to one
# format listing every thread (refresh-client -B); tmux re-checks it once a second and sends a line
# only when something changed (a thread opened or closed, a title flipped between working and idle).
# The sidebar sleeps in select() on that, the keyboard and SIGUSR1 (agentmux: the current project or
# thread changed). No processes are started while nothing happens.
#
# keys   ↑↓ / j k  move     ↵ / click  open     x or the selected row's ×: close it (asks under the
#        row: y / ↵ / the red button closes, n / Esc / a click elsewhere cancels)
#        /  search as you type (Esc clears; `>words` searches the threads' prompts)   f / F  filter   S  sort
#        (view.py: the line under the header shows them; a click on a part changes it, × clears)
#        projects: o open project     threads: n new · ↵ on a ⚠ row adopts it · r rescan the VS Code kittys
#                 a every project's threads · p pin · z snooze · s settle · A archive · e name it · N note
#                 i details (I: the other style's) · R restart an agent that quit · y copy its last answer
#                 X close the settled and finished threads (asks)
#        c or the header's ‹: collapse to a strip of the rows' icons (› or c again: back to its width)
#        Shift+↑↓ / K J, Alt+Shift+↑↓ (agentmux move) or a drag: move the project / thread up or down the list (the order is kept:
#        state "order" / "thread_order"); a row held on ↑ more / ↓ more keeps going, the list scrolling with it
import os, subprocess, sys, textwrap, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
import view as views   # search, filter, sort: which rows show, in what order
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "panels"))
import usage   # a thread's CPU, from its pane's cgroup (each tmux pane is one): file reads only
from term import CLOSE, LOG, PAD, App, Line, fit, header, is_close, is_fold, marked, rule, width
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tokens"))
try:
    import tokenlib   # a thread's tokens so far, from the usage db its hook keeps (tokens)
except ImportError:   # not linked yet (setup/install.sh): no count
    tokenlib = None

AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
ASKED = ["#{session_name}", "#{@project}", "#{@harness}", "#{@kind}", "#{pane_title}",
         "#{session_attached}", "#{pane_current_command}", "#{session_created}",
         "0", lib.SCREEN, "#{@agent_state}", "#{@subagents}", "#{@account}", "#{pane_pid}"]
SUB = lib.each_session(ASKED)
# "0": lib.FIELDS' activity, not shown here; #{session_activity} changed on every redraw of an agent's
# screen (an idle one's too), and each change rebuilt the sidebars. #{pane_pid} never changes (no
# extra updates): its cgroup is where the thread's CPU is read
# the filter tabs under the search, as the Projects panel's (the other filters: the More filters dropdown)
TABS = {"projects": [("all", "All"), ("working", "Working"), ("changes", "Changes"), ("sync", "Sync")],
        "threads": [("all", "All"), ("working", "Working"), ("needs", "Needs you"), ("done", "Done")]}
EDGE_EVERY = 0.12   # s: a row dragged onto the list's edge moves a place this often
LIMIT_BAR = 6   # columns of a thread's usage bar
BUSY_CPU = 10   # % of one core: a thread using this much shows it, e.g. "· vitest 180%"
CTX_WARN, CTX_FULL = 60, 80   # % of its context window: amber, then red with "compact?"
SUB_INDENT = 2     # a subthread's row, under its parent's ("↳ ")
PIN = "\uf08d"     # a pinned thread's mark, beside its number
MARK_KEYS = {"p": "pin", "z": "snooze", "s": "settle"}   # on a thread's row in Threads
COLD = "\u2744"   # ❄: idle past its prompt cache's lifetime, the next message reads the whole context at full price
# needs: a permission prompt or question waits for you; working: the agent is running; done: it
# finished since you last looked at that thread; idle: waiting for you, already seen; shell: it quit
STATE_GLYPH = lib.STATE_GLYPH
STATE_WORD = {"needs": "needs you", "error": "error", "working": "working", "done": "done", "limit": "usage limit", "idle": "waiting",
              "asleep": "asleep", "shell": "agent exited"}
RANK = {"needs": 0, "error": 1, "working": 2, "done": 3, "limit": 4, "idle": 5, "asleep": 6, "shell": 7}   # a badge: its most urgent thread
FOLD, UNFOLD = "\ueab5", "\ueab6"   # chevrons: ‹ collapses the sidebar to its strip, › opens it
STRIP = 9   # narrower than this (collapsed: agentmux COLLAPSED), only the rows' icons are drawn
SHORT = {"claude": "claude", "opencode": "opencode", "codex": "codex", "agy": "agy", "shell": "shell"}


def spawn(*argv):
    """agentmux <argv>, on its own: its output to errors.log, never onto the pane (a failing child's
    traceback was printed over the Projects list)."""
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        err = open(LOG, "a")
    except OSError:
        err = subprocess.DEVNULL
    try:
        subprocess.Popen([AGENTMUX, *argv], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=err)
    finally:
        if err is not subprocess.DEVNULL:
            err.close()


def ago(ts):
    """How long since ts, short: now, 5m, 3h, 2d."""
    s = max(time.time() - ts, 0) if ts else 0
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= size:
            return f"{int(s // size)}{unit}"
    return "now"


class Row:
    def __init__(self, text, action=None, glyph="", gfg="muted", fg="sub", right="", rfg="muted",
                 bold=False, kind="item", detail=None, sub=False):
        self.text, self.action, self.glyph, self.gfg, self.fg = text, action, glyph, gfg, fg
        self.sub = sub   # a subthread: indented under its parent, behind a ↳
        self.right, self.rfg, self.bold, self.kind = right, rfg, bold, kind
        # dim lines under the name: a list of lines, each [(text, colour)] (one line: just the list)
        self.detail = ([detail] if detail and isinstance(detail[0], tuple) else detail) or []
        self.meta = {}       # what's known of the project / thread, for the search, filters and sorts (view.py)
        self.hits, self.snip, self.lone = set(), "", False   # set by view.apply


def wrap_name(text, room, room2):
    """A name too long for room on two lines, broken after a - _ . or space where there's one; the second
    line has room2 (no × beside it), cut with … if it's still too long. One that fits, as it is."""
    if width(text) <= room or room < 4:
        return [text]
    head = fit(text, room + 1)[:-1]   # the most that fits, without the …
    cut = max(head.rfind(c) for c in "-_. ")
    first = head[:cut + 1] if cut >= room // 3 else head
    return [first.rstrip(), fit(text[len(first):].lstrip(), room2)]


def where_is(path):
    """A project's parent folder, short: relative to the projects root if it's inside it, else ~/…"""
    parent, root = os.path.dirname(path), lib.projects_root()
    if root and (parent + "/").startswith(root.rstrip("/") + "/"):
        return os.path.relpath(parent, root) if parent != root else os.path.basename(root)
    return parent.replace(lib.HOME, "~", 1)


class Sidebar(App):
    focused = False   # until tmux says so: a sidebar starts without the keyboard
    motion = True     # the hovered row shows its ×

    def __init__(self, role):
        super().__init__()
        self.role = role
        self.kind = "threads" if role == "agents" else "projects"   # the list's name in view.py
        self.rows, self.sel, self.threads = [], 0, []
        self.scroll = 0   # the first laid-out line shown (render keeps the selection in view)
        self.free = False  # the wheel scrolled the view: it stays put until the selection moves
        self.unshared, self.unshared_at = [], 0
        self.msg, self.confirm = "", None
        self.ask_at, self.buttons_at, self.button_y, self.button_x = set(), None, None, None   # the open question's lines
        self.close_ys = {}    # screen row -> the row whose × is drawn there (the selected and the hovered one)
        self.hover = None     # the row under the pointer
        self.drag = None      # (the item held, the pointer's last row on screen) while a row is dragged
        self.edge = 0         # -1 / 1: the held row is on the list's top / bottom edge (it keeps moving)
        self.list_top = self.list_end = 0   # the list's first / last line on screen (render)
        self.more_up = self.more_down = False   # rows hidden above / below
        self.last_state = {}  # thread -> its state on the previous update (to see work finish)
        self.cpu = {}         # thread -> (pct, busiest command, (usec, time) of the reading)
        self.tokens = {}, 0   # session id -> work so far; the usage db's mtime they were read at
        self.working = False  # a thread of the shown project is working (its CPU is followed)
        self.cold_at = None   # when the next shown thread's prompt cache runs out (a timer for its ❄)
        self.oc_state = {}    # opencode thread -> its last state: its turns start on screen (no hooks)
        self.turn_at = {}     # thread -> when its current turn started (seen here; unknown after a reload)
        self.show_snoozed = False   # the snoozed threads' row opened (Enter on it)
        self.show_shelved = False   # the shelved threads' row opened
        # search, filter, sort (view.py): filter / sort / scope kept in state, the search text for now
        kept = lib.read_state().get(f"view_{role}") or {}
        self.view = {**views.EMPTY, **{k: kept[k] for k in ("filter", "sort", "scope") if k in kept}, "q": ""}
        self.typing = False   # / was pressed: letters go to the search
        self.to_first = False   # the search changed: the selection goes to the first match
        self.metas = []       # every item's meta on the last build (the filters offered skip empty ones)
        self.counts = (0, 0)  # (rows shown, rows in all) on the last build
        self.bar_rows = {}    # the search box's, tabs' and dropdowns' screen rows -> their clickable parts
        self.menu = None      # the open dropdown: "filter" / "sort"
        self.proj_cost, self.cost_at = {}, None   # project -> today's API-price $; what it was read for
        self.cost_busy, self.tok_names = False, None   # tok_names: tokenlib's project names (cached remotes)
        self.wake_at = None   # when the next snoozed thread wakes (a timer to unfold it then)
        self.ticks = usage.Sampler()   # its per-process ticks name what's busy
        self.ctl, self.buf, self.sub_value = None, "", None   # the subscription's last value
        self.lost = 0   # reconnects in a row without hearing from the server (the pause grows)
        self.project = None
        self.ys = {}   # screen row -> index in self.rows (for clicks)
        self.width = 80
        # git status of the projects runs in a thread (one per project, up to 2 s each, used to run
        # inside the redraw); it wakes the loop through this pipe when it's done
        self.git_r, self.git_w = os.pipe()
        self.git_busy = False
        self.watch(self.git_r, self.git_done)

    # ---- the control-mode client ----
    def connect(self):
        lib.agents("new-session", "-d", "-s", lib.WATCH)   # an invisible session to sit on
        lib.share_server()
        if self.ctl:   # the last client, gone: closed and reaped (not left a zombie with open pipes)
            self.fds.pop(self.ctl.stdout.fileno(), None)
            for f in (self.ctl.stdin, self.ctl.stdout):
                try:
                    f.close()
                except OSError:
                    pass
            self.ctl.wait()
        self.ctl = subprocess.Popen(lib.AGENTS + ["-C", "attach", "-t", f"={lib.WATCH}"],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1,
                                    env=lib.no_tmux_env())
        self.ctl.stdin.write(f"refresh-client -B 'threads::{SUB}'\n")
        self.ctl.stdin.flush()
        os.set_blocking(self.ctl.stdout.fileno(), False)
        self.watch(self.ctl.stdout.fileno(), self.read_ctl)

    def read_ctl(self):
        """The control client's output. Only a change in the subscription's value redraws: the
        client also hears of every window rename, copy-mode scroll and paste buffer on the server.
        False (no redraw) otherwise."""
        try:
            chunk = self.ctl.stdout.read() or ""
        except (OSError, ValueError, TypeError):
            chunk = ""
        if not chunk and self.ctl.poll() is not None:   # server gone: start over in a moment
            self.lost += 1
            time.sleep(min(self.lost, 10))   # longer each time it's still gone
            self.buf = ""
            self.connect()
            return False
        self.lost = 0
        self.buf += chunk
        *lines, self.buf = self.buf.split("\n")
        changed = False
        for line in lines:
            if line.startswith("%subscription-changed threads ") and " : " in line:
                value = line.split(" : ", 1)[1]
                if value != self.sub_value:
                    self.sub_value = value
                    self.parse_threads(lib.whole_list(value, ASKED))
                    changed = True
        return changed

    def parse_threads(self, recs):
        rows = []
        for rec in recs:
            parts = rec.split(lib.FS)
            if len(parts) != 15 or parts[0].startswith("_"):
                continue
            t = dict(zip(lib.FIELDS[:-1], parts[:14]))
            t["pid"] = parts[14]
            for k in ("attached", "created", "activity"):
                t[k] = int(t[k] or 0)
            rows.append(t)
        self.threads = sorted(rows, key=lambda t: t["created"])
        # an agent that went from working to idle has finished its work: marked "done" until it's looked
        # at. The notifications come from the agents' hooks (agentmux notify) or, for what only the
        # screen shows (a dialog waiting for you, the agent quitting), from here: agentmux notify-screen,
        # sent once per occurrence even though both sidebars see it.
        now = {t["name"]: lib.state_of(t) for t in rows if lib.runs_agent(t)}
        was = lambda n: self.last_state.get(n)
        finished = [n for n, st in now.items() if st == "idle" and was(n) == "working"]
        tell = self.role == "agents"   # both sidebars see the same change: only the threads one starts
        if finished:                   # the notification processes (the marks both make: each draws them)
            lib.mark_finished(finished, True)
            harness = {t["name"]: t["harness"] for t in rows}
            for n in finished:   # an agent without a finish hook (opencode): notified from here
                if tell and harness.get(n) not in lib.HOOK_DONE:
                    spawn("notify-screen", n, "done")
        working = [n for n, st in now.items() if st == "working"]
        self.turn_at = {n: self.turn_at.get(n) or (time.time() if self.last_state and was(n) != "working" else None)
                        for n in working}
        if working:   # a new turn: done / error marks and their notices start over
            for key in ("finished", "told_done", "errored"):
                lib.mark_finished(working, False, key=key)
        if self.last_state:   # not on the first update: it's what changed that counts
            for n, st in now.items():
                if tell and st == "needs" and was(n) not in (None, "needs"):
                    spawn("notify-screen", n, "needs")
                if tell and st == "shell" and was(n) not in (None, "shell"):
                    spawn("notify-screen", n, "exited")
        lib.mark_finished([n for n, st in now.items() if st != "needs"], False, key="asked")
        # no longer waiting on you (answered, or the thread ended): its notification goes away
        for n in [n for n, st in self.last_state.items() if tell and st in ("needs", "error") and now.get(n) not in ("needs", "error")]:
            spawn("clear-notices", n)
        lib.mark_finished([n for n, st in now.items() if st != "shell"], False, key="exited")
        self.last_state = now

    # ---- what's listed ----
    def build(self):
        state = lib.read_state()   # only read here (the changes below go through lib's own saves)
        project = state.get("project", "")
        jump = project != self.project or state.get("threads", {}).get(project) != getattr(self, "shown", None)
        if project != self.project:
            self.project = project
            self.scan_unshared(force=True)
        self.shown = state.get("threads", {}).get(project)
        finished = set(state.get("finished", []))
        if self.shown in finished:   # it's on screen: seen
            lib.mark_finished([self.shown], False)
            finished.discard(self.shown)

        looked = {}   # each thread's state, worked out once per redraw (the Projects list asks six times)

        def look(t):
            if t["name"] not in looked:
                st = lib.state_of(t)
                looked[t["name"]] = "done" if st in lib.RESTS and t["name"] in finished else st
            return looked[t["name"]]
        rows = []
        # the bar's agentmux icon (both sidebars keep it: either may be hidden; it's written only on a change)
        lib.bar_update([(look(t), t, state.get("names", {}).get(t["name"]) or lib.clean_title(t["title"]))
                        for t in self.threads if lib.runs_agent(t)])
        if self.role == "agents":
            # opencode has no hooks (every project's, whichever is open): its turn starts when its screen says
            # working, and its checkpoint (agentmux checkpoint, which checks whether it's wanted) starts from here, once
            for t in self.threads:
                if t["harness"] == "opencode":
                    st = look(t)
                    if st == "working" and self.oc_state.get(t["name"], "working") != "working":
                        spawn("checkpoint", t["name"])
                    elif st in ("idle", "done") and self.oc_state.get(t["name"]) == "working":   # its turn ended
                        if lib.queued(t["name"], state):   # your next queued message
                            spawn("queue", "send", t["name"])
                        if (state.get("subthreads", {}).get(t["name"]) or {}).get("report"):   # its reply, to its parent
                            spawn("report", t["name"])
                    self.oc_state[t["name"]] = st
        if self.role == "projects":
            listed = lib.projects(self.threads)   # the subscription's list: no tmux call per redraw
            repos = []   # the ones that are git repos (their status asked again in git_refresh)
            for p in listed:
                ts = [t for t in self.threads if t["project"] == p and lib.runs_agent(t)]
                busy = sum(look(t) == "working" for t in ts)
                asks = sum(look(t) == "needs" for t in ts)
                errs = sum(look(t) == "error" for t in ts)
                done = sum(look(t) == "done" for t in ts)
                cur = p == project
                glyph, gfg = (("●", "red") if asks or errs else ("●", "green") if busy else ("●", "amber") if done
                              else ("●", "accent") if cur else ("○" if ts else "·", "muted"))
                # line 2: git (branch, changed files, commits ahead / behind) and VS Code; line 3: threads
                git = []
                branch, its = lib.git_branch(p), [p]
                if not branch and (inside := lib.nested_repos(p)):   # several repos side by side: their numbers added up
                    branch, its = lib.repos_text(inside), inside
                if branch:
                    repos += its
                    known = [lib.git_status(r, wait=False) or {} for r in its]   # what's known; git_refresh() asks again
                    st = {k: sum(x.get(k, 0) for x in known) for k in ("changes", "ahead", "behind")}
                    git.append(("\ue0a0 " + branch, "sub" if cur else "muted"))
                    if st.get("changes"):
                        git.append((f" ~{st['changes']}", "amber"))
                    if st.get("ahead"):
                        git.append((f" ↑{st['ahead']}", "green"))
                    if st.get("behind"):
                        git.append((f" ↓{st['behind']}", "red"))
                else:   # not a repo: say so, and where it is unless that's the projects root itself
                    git.append(("no git repo", "muted"))
                    parent, root = os.path.dirname(p), lib.projects_root()
                    if not root or parent.rstrip("/") != root.rstrip("/"):
                        git.append((" · " + where_is(p), "muted"))
                if lib.in_vscode(p):
                    git.append(("  \U000f0a1e", "accent"))   # open in VS Code
                # line 3: the agents, one badge each in the colour of its busiest thread
                agents, spin = {}, {}
                for t in ts:
                    key = t["harness"] or "shell"
                    agents.setdefault(key, []).append(look(t))
                    if look(t) == "working" and t["title"][:1] in lib.WORKING:   # its own spinner: it turns
                        spin[key] = t["title"][:1]
                badges = []
                for key, states in sorted(agents.items(), key=lambda kv: min(RANK[x] for x in kv[1])):
                    best = min(states, key=RANK.get)
                    g, fg = STATE_GLYPH[best]
                    g = spin.get(key, g) if best == "working" else g
                    badges += [(f"{g} {SHORT.get(key, key)}" + (f"×{len(states)}" if len(states) > 1 else ""), fg), (" ", "muted")]
                work = badges[:-1] or [("no agents", "muted")]
                usd = self.proj_cost.get(p, 0)
                if usd >= 0.01:   # today's spend on it at API prices (all its sessions, closed ones too)
                    work += [("  ", "muted"), (f"${usd:.2f} today", "muted")]
                # right of the name: "working" while any agent there is, else "done" if one finished
                right, rfg = (("needs you", "red") if asks else ("error", "red") if errs else ("working", "green") if busy
                              else ("done", "amber") if done
                              else ("idle", "muted") if ts else ("", "muted"))
                row = Row(lib.project_name(p), ("project", p), glyph, gfg, "text" if cur else "sub",
                          right, rfg, bold=cur, detail=[git, work])
                sessions = state.get("sessions", {})
                names, notes = state.get("names", {}), state.get("notes", {})
                row.meta = {"key": p, "name": row.text, "branch": branch or "",
                            "fields": [where_is(p), branch or ""] + [x for t in ts for x in (
                                lib.clean_title(t["title"]), names.get(t["name"], ""), notes.get(t["name"], ""))],
                            "rank": min([RANK[look(t)] for t in ts] or [9]), "busy": busy, "done": done,
                            "threads": len(ts), "changes": st.get("changes", 0) if branch else 0,
                            "ahead": st.get("ahead", 0) if branch else 0, "behind": st.get("behind", 0) if branch else 0,
                            "vscode": lib.in_vscode(p), "repo": bool(branch), "cost": usd,
                            "active": max([lib.last_active(t, sessions.get(t["name"])) for t in ts] or [0])}
                rows.append(row)
            self.git_refresh(repos)
            self.cost_refresh(listed)
            self.metas = [r.meta for r in rows]
            shown, _ = views.apply(self.view, rows, "projects")
            self.counts = (len(shown), len(rows))
            rows = shown
            if not listed:
                rows += [Row("Nothing open yet", kind="note"), Row("", kind="gap")]
            elif not shown:
                rows += [Row("Nothing matches", kind="note"), Row("Esc clears the search" if self.view["q"]
                                                                   else "f: another filter", kind="note")]
            rows.append(Row("Open project", ("open",), "+", "accent", "accent"))
        else:
            every = self.view.get("scope") == "all"   # a: every project's threads in one list
            if not project and not every:
                rows += [Row("Pick a project", kind="note"), Row("on the left", kind="note")]
            else:
                shown = state.get("threads", {}).get(project, "")
                sessions = state.get("sessions", {})
                notes = state.get("notes", {})
                mine = lib.ordered([t for t in self.threads if (every or t["project"] == project)
                                    and lib.runs_agent(t)], state)
                if every:   # by project (in the Projects list's order), each project's in its own order
                    at = {p: i for i, p in enumerate(lib.projects(self.threads))}
                    mine.sort(key=lambda t: at.get(t["project"], len(at)))
                self.cpu = {k: v for k, v in self.cpu.items() if k in {t["name"] for t in mine}}
                self.working = any(look(t) == "working" for t in mine)
                self.cold_at, now = None, time.time()
                self.wake_at = None
                names = {t["name"] for t in mine}
                items = []
                for t in mine:
                    st = look(t)
                    grp = lib.group(t, state)   # 0 pinned, 1, 2 settled, 3 snoozed, 4 shelved
                    until = lib.snooze_until(t["name"], state, t) if grp == 3 else 0
                    rec = sessions.get(t["name"])
                    active = lib.last_active(t, rec)
                    # the one on screen is never folded away: you're looking at it
                    fold = "snoozed" if until else "shelved" if t["name"] != shown and lib.shelved(t, state, active, st) else None
                    if until:
                        self.wake_at = min(self.wake_at or until, until)
                    parent = lib.parent_of(t["name"], state)
                    meta = {"key": t["name"], "state": st, "rank": RANK[st], "created": t["created"], "active": active,
                            "harness": t["harness"] or "", "pinned": grp == 0, "fold": fold, "ctx": None,
                            "cold": False, "cost": 0, "tokens": 0, "note": notes.get(t["name"], ""),
                            "branch": (rec or {}).get("branch", "").removeprefix("am/"), "parent": parent in names and parent,
                            "kids": bool(lib.subthreads_of(t["name"], state, mine)), "project": t["project"],
                            "unfolded": (fold == "snoozed" and self.show_snoozed) or (fold == "shelved" and self.show_shelved),
                            "prompts": lambda h=t["harness"], r=rec: lib.thread_prompts(h, r)}
                    glyph, gfg = STATE_GLYPH[st]
                    if st == "working" and t["title"][:1] in lib.WORKING:
                        glyph = t["title"][:1]   # its spinner: it turns while it works
                    label = lib.HARNESSES.get(t["harness"], (t["harness"],))[0] if t["harness"] else "shell"
                    title = state.get("names", {}).get(t["name"]) or \
                        ("shell" if st == "shell" else (lib.clean_title(t["title"]) or label))   # your name for it first
                    cur = t["name"] == shown
                    # line 2: the agent, the account, what it's doing, how long the thread
                    # has been up (its activity time says nothing: an idle agent's screen still redraws),
                    # other views of it. Line 3: the model and how far its account is into its limit
                    what = (STATE_WORD[st], STATE_GLYPH[st][1])
                    took = ago(self.turn_at.get(t["name"]) or 0) if st == "working" else "now"
                    if took != "now":   # how long this turn has run (a minute in: shown from then)
                        what = (f"{STATE_WORD[st]} {took}", STATE_GLYPH[st][1])
                    short = SHORT.get(t["harness"], t["harness"] or "shell")
                    # which agent, unless the title already says it: once the agent names the thread
                    # after the task nothing else would
                    info = [] if title == label or st == "shell" else [(short, "sub"), (" · ", "line")]
                    if every:   # whose it is, first: the list mixes projects
                        info = [(lib.project_name(t["project"]), "accent" if t["project"] == project else "sub"),
                                (" · ", "line")] + info
                    if t["harness"] in lib.ACCOUNT_AGENTS:   # which login it's on
                        info += [(lib.account_label(t["harness"], t["account"]), "accent"), (" · ", "line")]
                    branch = (sessions.get(t["name"]) or {}).get("branch")
                    if branch:   # a worktree thread: its own branch and folder
                        info += [("\ue0a0 " + branch.removeprefix("am/"), "green"), (" · ", "line")]
                    pct, busy = self.thread_cpu(t)
                    if pct >= BUSY_CPU:   # its CPU, a full core or more in amber: it's what slows the PC.
                        # In place of "working" (the spinner says so): a narrow sidebar cuts the line's end
                        if st != "working":
                            info += [what, (" · ", "line")]
                        info += [(f"{pct:.0f}%", "amber" if pct >= 100 else "muted"), (f" {busy}", "muted")]
                    else:
                        info.append(what)
                    if st == "shell" and t["harness"]:   # the agent quit: R starts it again on its conversation
                        info.append((" · R restarts", "muted"))
                    subs = lib.subagents_of(t)
                    if subs:
                        info.append((f" · {subs} agent{'s' * (subs > 1)}", "green"))
                    kids = lib.subthreads_of(t["name"], state, mine)
                    if kids:   # threads it handed tasks to (agentmux spawn), listed under it
                        info.append((f" · {len(kids)} sub", "accent"))
                    waiting = len(lib.queued(t["name"], state))
                    if waiting:   # messages you queued for it (Ctrl+Alt+J), typed in as its turns end
                        info.append((f" · \u29d7 {waiting} queued", "accent"))
                    # the least needed last, each only if it fits whole (a narrow sidebar cut it mid-word)
                    up = ago(t["created"])
                    room = self.width - (PAD + 1) - 1
                    for extra in ([f"up {up}"] if up != "now" else []) + \
                            ([f"{t['attached']} views"] if t["attached"] > 1 else []):
                        if sum(width(x) for x, _ in info) + 3 + width(extra) <= room:
                            info += [(" · ", "line"), (extra, "muted")]
                    detail = [info]
                    if meta["note"]:   # your note on it, first under the name
                        detail.insert(0, [("\u270e " + meta["note"], "amber")])
                    if t["harness"] and st != "shell":
                        model = lib.thread_model(t["harness"], rec) or lib.configured_model(t["harness"]) or short
                        line = []
                        limit = lib.thread_limit(t["harness"], t["account"] or "main", model) \
                            if t["harness"] in lib.ACCOUNT_AGENTS else None
                        if limit:   # a bar of its most used window, in the panels' level colours; first,
                            # so a narrow sidebar cuts the model's name rather than the limit
                            used = min(max(limit[1], 0), 100)
                            fg = "green" if used < 60 else "amber" if used < 85 else "red"
                            fill = round(used / 100 * LIMIT_BAR)
                            line += [("━" * fill, fg), ("━" * (LIMIT_BAR - fill), "line"),
                                     (f" {used:.0f}%", fg), (f" {limit[0]}", "muted"), (" · ", "line")]
                        # how full its context is (its window's %, or the tokens when the window isn't known),
                        # ❄ once its prompt cache has run out: the next message reads all of it at full price
                        ctx = lib.thread_context(t["harness"], rec)
                        if ctx.get("used"):
                            expires = ctx["ended"] + ctx["ttl"]
                            cold = st != "working" and ctx["ended"] and now >= expires
                            if st != "working" and ctx["ended"] and not cold:
                                self.cold_at = min(self.cold_at or expires, expires)
                            pct = ctx["used"] * 100 / ctx["window"] if ctx["window"] else None
                            meta["ctx"], meta["cold"] = pct, bool(cold)
                            fg = "muted" if pct is None or pct < CTX_WARN else "amber" if pct < CTX_FULL else "red"
                            text = f"ctx {pct:.0f}%" if pct is not None else f"ctx {tokenlib.human(ctx['used']) if tokenlib else ctx['used']}"
                            line += ([(COLD + " ", "accent")] if cold else []) + [(text, fg)] + \
                                ([(" compact?", "red")] if pct is not None and pct >= CTX_FULL else []) + [(" · ", "line")]
                        tok, usd, meta["tokens"] = self.thread_tokens(rec)
                        meta["cost"] = usd
                        # its tokens before the model: a narrow sidebar cuts the model's name, already known;
                        # its API-price equivalent after them, only when it all fits
                        line += [(f"{tok} tok", "muted"), (" · ", "line")] if tok else []
                        room = self.width - (PAD + 1) - 1
                        if usd >= 0.01 and sum(width(x) for x, _ in line) + width(model) + 10 <= room:
                            line += [(f"${usd:.2f}", "muted"), (" · ", "line")]
                        detail.append(line + [(model, "sub")])
                    num = "#" + t["name"].rsplit(lib.SEP, 1)[-1]
                    right = (f"zz {time.strftime('%H:%M', time.localtime(until))} " if until else
                             PIN + " " if grp == 0 else "") + num
                    settled = (grp == 2 or fold == "shelved") and not cur   # done for now: dimmed, at the bottom
                    row = Row(title, ("show", t["name"]), glyph, "muted" if settled else gfg,
                              "muted" if settled else "text" if cur else "sub", right, bold=cur,
                              detail=[[(x, "line" if settled else fg) for x, fg in line] for line in detail]
                              if settled else detail, sub=bool(meta["parent"]))
                    meta["name"] = title
                    meta["fields"] = [lib.clean_title(t["title"]), meta["note"], short, label, num, meta["branch"],
                                      lib.account_label(t["harness"], t["account"]) if t["harness"] in lib.ACCOUNT_AGENTS else "",
                                      lib.project_name(t["project"]) if every else ""] + \
                        ([model] if t["harness"] and st != "shell" else [])
                    row.meta = meta
                    items.append(row)
                self.metas = [r.meta for r in items]
                shown_rows, folded = views.apply(self.view, items, "threads")
                self.counts = (len(shown_rows), len(items))
                rows += shown_rows
                # snoozed / shelved threads folded into a row each: Enter (or a click) opens it
                for fold, opened in (("snoozed", self.show_snoozed), ("shelved", self.show_shelved)):
                    n = folded.get(fold, 0) + (sum(1 for r in shown_rows if r.meta["fold"] == fold) if opened else 0)
                    if n and not self.view["q"] and self.view["filter"] != fold:
                        rows.append(Row(f"{n} {'archived' if fold == 'shelved' else fold}", (fold,), "▸" if not opened else "▾",
                                        "muted", "muted", "hide" if opened else "show"))
                if not mine:
                    rows.append(Row("No threads yet", kind="note"))
                elif not shown_rows and not folded:
                    rows += [Row("Nothing matches", kind="note"), Row("Esc clears the search" if self.view["q"]
                                                                       else "f: another filter", kind="note")]
                if self.unshared:
                    rows.append(Row("", kind="gap"))
                    rows.append(Row("In VS Code · not shared", kind="rule"))
                    for sock, wid, title, harness in self.unshared:
                        rows.append(Row(lib.clean_title(title) or harness, ("adopt", sock, wid, title, harness),
                                        "⚠", "amber", "sub", "adopt", "amber"))
                rows.append(Row("", kind="gap"))
                rows.append(Row("New thread", ("new",), "+", "accent", "accent"))
        # The selection is kept as the item, not its row number (a project coming or going above it
        # moved it onto another row, or onto "+ Open project"). Without the keyboard it marks the
        # current project / thread; while you move through the list it stays where you put it.
        held = self.rows[self.sel].action if self.rows and 0 <= self.sel < len(self.rows) else None
        current = ("project", project) if self.role == "projects" else ("show", self.shown)
        actions = [r.action for r in rows]
        self.rows = rows
        if jump:   # another project / thread: the view goes back to it
            self.free = False
        first = next((n for n, r in enumerate(rows) if r.meta), None)
        if self.to_first and first is not None:   # the search changed: its best match
            self.sel, self.free = first, False
        elif (jump or not self.focused) and current in actions and not self.typing:
            self.sel = actions.index(current)
        elif held in actions:
            self.sel = actions.index(held)
        elif first is not None and held and held[0] in ("project", "show"):   # filtered away: the first one shown
            self.sel = first
        self.to_first = False
        self.sel = max(0, min(self.sel, len(rows) - 1))
        if rows and not rows[self.sel].action:
            self.move(1)

    def git_refresh(self, paths):
        """The projects whose git status is over 30 s old, asked again in a thread (one at a time). Not
        while agentmux can't be seen: coming back (the window gets focus: app.conf's client-focus-in hook
        signals this sidebar) redraws, and that asks again."""
        stale = [p for p in paths if lib.git_stale(p)]
        if not stale or self.git_busy or not lib.on_screen():
            return
        self.git_busy = True

        def work():
            try:
                for p in stale:
                    lib.git_status(p)
            finally:
                self.git_busy = False
                os.write(self.git_w, b"g")
        threading.Thread(target=work, daemon=True).start()

    def cost_refresh(self, paths):
        """Each project's spend today at API prices (every session of it, closed ones too), from the usage
        db, matched to it as the Tokens panel names projects. Read again in a thread once the db changed
        (the hook writes it as each turn ends) or the day did."""
        if not tokenlib or self.cost_busy:
            return
        try:
            key = (os.stat(tokenlib.DB).st_mtime, tokenlib.day_start(), tuple(paths))
        except OSError:
            return
        if key == self.cost_at:
            return
        self.cost_at, self.cost_busy = key, True

        def work():
            try:
                self.tok_names = self.tok_names or tokenlib.Projects()   # its git remotes asked once per project
                spent = {}
                for r in tokenlib.rows(since=key[1]):
                    spent[r["project"]] = spent.get(r["project"], 0) + (tokenlib.cost(r) or 0)
                self.proj_cost = {p: spent.get(self.tok_names.name(p), 0) for p in paths}
            except Exception:   # an unreadable db: no costs, the list as before
                self.proj_cost = {}
            finally:
                self.cost_busy = False
                os.write(self.git_w, b"c")
        threading.Thread(target=work, daemon=True).start()

    def git_done(self):
        os.read(self.git_r, 512)   # new git numbers: redrawn

    def scan_unshared(self, force=False):
        """Agents running straight in this project's VS Code kitty (asks kitty: on project change, on
        r, and when the sidebar gets the keyboard if the last look is over 30 s old; never on a timer)."""
        project = lib.load_state().get("project", "")
        if self.role != "agents" or not project:
            self.unshared = []
            return
        if force or time.time() - self.unshared_at > 30:
            self.unshared = lib.unshared_agents(project)
            self.unshared_at = time.time()

    # ---- drawing ----
    def render(self, w, h):
        self.width = w
        self.close_ys = {}
        self.build()
        if w < STRIP:
            return self.render_strip(w, h)
        if not self.focused:
            self.typing = False   # the keyboard went elsewhere: the search stays, its cursor goes
        shown, total = self.counts
        count = (f"{shown}/{total}" if shown != total else str(total)) if total else ""
        if self.role == "projects":
            lines = header("", "Projects", count, w, closable=True, fold=FOLD)
        else:
            every = self.view.get("scope") == "all"   # the bar says so: the header gives the count
            where = "all projects" if every else fit(lib.project_name(self.project), w - 20) if self.project else ""
            tally = count if every or shown != total else ""
            lines = header("\U000f06a9", "Threads", where + ("  " if where and tally else "") + tally, w,
                           closable=True, fold=FOLD)
        bar = self.view_lines(w)
        self.bar_rows = {len(lines) + n: p for n, p in self.bar_rows.items()}
        lines += bar
        # every row laid out first (owner: the row each line belongs to), then the part that fits is
        # shown, scrolled so the selected row is always in view; "↑ more" / "↓ more" where it's cut
        self.ys = {}
        self.ask_at, self.buttons_at = set(), None
        body, owner, close_at = [], [], {}
        pinned = []   # [(line, row)]: + Open project / + New thread, at the bottom, never scrolled away
        for i, r in enumerate(self.rows):
            if r.kind == "gap":
                body.append(Line()); owner.append(None)
                continue
            if r.kind == "rule":
                body.append(rule(r.text, w, "amber")); owner.append(None)
                continue
            if r.kind == "note":
                body.append(Line().pad(PAD + 2).add(r.text, "muted")); owner.append(None)
                continue
            sel = i == self.sel
            bg = "overlay" if sel else ("hover" if i == self.hover else None)
            closable = (sel or i == self.hover) and r.action and r.action[0] in ("project", "show")
            right, rfg = (CLOSE, "muted") if closable else (r.right, r.rfg)   # the selected one: × closes it
            # narrow: the state at the right (idle, 2m…) gives way before the name is cut; the × stays
            if right and not closable and width(r.text) + 1 + width(right) > w - (PAD + 2) - PAD:
                right = ""
            bar = ("▎", "accent") if sel else (" ", None)   # a blue edge marks the selected row
            ind = SUB_INDENT if r.sub else 0
            l = Line(bg).add(*bar).pad(PAD - 1)
            if r.sub:
                l.add("\u21b3 ", "line")
            l.add(r.glyph or " ", r.gfg).add(" ")
            room = w - (PAD + 2) - PAD - ind - (width(right) + 1 if right else 0)
            # a long name wraps to a second line (a narrow sidebar), rather than ending in … at a few letters
            names = [r.text] if r.action in (("open",), ("new",)) else wrap_name(r.text, room, w - (PAD + 2) - PAD - ind)
            first = fit(names[0], room)
            marked(l, first, {n for n in r.hits if n < len(first)}, r.fg if not sel else "text", bold=r.bold)
            if right:
                l.right(right, rfg, w)
            if r.action in (("open",), ("new",)):
                pinned.append((l, i))
                continue
            if closable:
                close_at[len(body)] = i
            body.append(l); owner.append(i)
            for more in names[1:]:   # under the first, where the name starts
                body.append(Line(bg).add(*bar).pad(PAD + 1 + ind).add(more, r.fg if not sel else "text", bold=r.bold))
                owner.append(i)
            if r.snip:   # the prompt of yours a `>` search found
                body.append(Line(bg).add(*bar).pad(PAD + 1 + ind).add(fit("\u203a " + r.snip, w - (PAD + 1 + ind) - 1), "accent"))
                owner.append(i)
            for detail in r.detail:   # the dim lines under the name
                d = Line(bg).add(*bar).pad(PAD + 1 + ind)
                for text, fg in detail:
                    d.add(fit(text, max(w - d.w - 1, 0)), fg)
                body.append(d); owner.append(i)
            if self.confirm and self.confirm["action"] == r.action:
                self.confirm_lines(body, owner, i, w)
            if r.detail:
                body.append(Line()); owner.append(None)   # air between projects / threads
        while body and owner[-1] is None and not body[-1].parts:   # the gap that led to a pinned row
            body.pop(); owner.pop()
        foot = len(pinned) + 1   # the message line, then the pinned rows on the last line(s)
        room = max(h - len(lines) - foot, 1)
        # kept in view: the open question with its row (it may not be the selected one: a hovered
        # row's ×), else the selected row. Last line last: a question taller than the room keeps its buttons.
        asked = [i for i, r in enumerate(self.rows) if self.confirm and r.action == self.confirm["action"]]
        keep = asked[0] if asked else self.sel
        mine = [n for n, o in enumerate(owner) if o == keep]
        if self.confirm:
            self.free = False   # an open question is always shown
        if len(body) <= room:
            self.scroll = 0
        elif mine and not self.free:
            first, last = mine[0], mine[-1]
            if first < self.scroll + 1:
                self.scroll = max(first - 1, 0)
            if last >= self.scroll + room - 1:
                self.scroll = last - room + 2
        self.scroll = max(0, min(self.scroll, max(len(body) - room, 0)))
        top = len(lines)
        self.button_y = None
        for n in range(self.scroll, min(len(body), self.scroll + room)):
            if owner[n] is not None and n not in self.ask_at:
                self.ys[len(lines)] = owner[n]
            if n in close_at:
                self.close_ys[len(lines)] = close_at[n]
            if n == self.buttons_at:
                self.button_y = len(lines)
            lines.append(body[n])
        self.list_top, self.list_end = top, len(lines) - 1   # the list's first and last line on screen
        self.more_up, self.more_down = self.scroll > 0, self.scroll + room < len(body)
        if self.more_up:
            lines[top] = Line().pad(PAD + 2).add("↑ more", "muted")
            self.ys.pop(top, None)
        if self.more_down:
            lines[-1] = Line().pad(PAD + 2).add("↓ more", "muted")
            self.ys.pop(len(lines) - 1, None)
        while len(lines) < h - foot:
            lines.append(Line())
        # the bottom: a message when there is one (else air), then the pinned rows on the pane's
        # last line. No key hints: every row has its × and its + rows, and a question opens under
        # its row with its own buttons (confirm_lines).
        lines.append(Line().pad(PAD).add(fit(self.msg, w - 2 * PAD), "muted"))
        for l, i in pinned:
            self.ys[len(lines)] = i
            lines.append(l)
        return lines

    def view_lines(self, w):
        """Under the header, as the Projects panel has them (square, in the Terminal look): the search box, the
        filter tabs with their counts as one bar, then two dropdowns: more filters, and the sort. An open
        dropdown lists its choices under it (the current one ticked). Clickable parts go in bar_rows:
        {line: [(x0, x1, what)]}, what "q", ("tab", id), ("menu", "filter" | "sort"), ("pick", kind, id)."""
        v, kind = self.view, self.kind
        typing = self.typing and self.focused
        out, rows, room = [], {}, w - 2 * PAD
        flts = views.filters(kind, self.metas)
        count = {f[0]: sum(1 for m in self.metas if f[2](m)) for f in flts}
        # the search: an input drawn as text on a 1px rule (the line colour, accent while typing): no band,
        # so it sits light on the sidebar; Sort at its end
        rule = "accent" if typing else "line"
        sort_on = v["sort"] != "manual"
        f = Line().pad(PAD)
        x0 = f.w
        bg = None
        f.add(" \uf002  ", "accent" if typing or v["q"] else "muted", bg, bold=rule)
        if v["q"] or typing:
            fits = room - 8
            q = v["q"]
            f.add(q if width(q) <= fits else "\u2026" + q[-(fits - 1):], "text", bg, bold=rule)
            if typing:
                f.add("\u258f", "accent", bg, bold=rule)
        else:
            f.add(f"Search {kind}", "muted", bg, bold=rule)
        f.add(" " * max(PAD + room - 3 - f.w, 0), bg=bg, bold=rule)
        parts = [(x0, f.w, "q")]
        xs = f.w
        opened = self.menu == "sort"
        f.add(" \uf0dc ", "green" if sort_on else "text" if opened else "muted", bg, bold=rule)
        parts.append((xs, f.w, ("menu", "sort")))
        rows[len(out)] = parts
        out.append(f)
        # the filter tabs: a word and its count (the count dimmer), the chosen one bright and underlined in
        # accent, empty ones dim; at the right end ▾ the other filters (the one picked there in amber)
        tabs = [(t, name) for t, name in TABS[kind] if t in count]
        gap = 3
        while True:
            extra_on = v["filter"] not in dict(tabs)
            last = (views.label(kind, "filter", v["filter"], self.metas) + f" {count.get(v['filter'], 0)} \u25be") \
                if extra_on else "\u25be"
            words = [(name, str(count[t])) for t, name in tabs]
            used = sum(width(a) + 1 + len(b) for a, b in words) + gap * (len(words) - 1) + width(last) + 2
            if not tabs or used <= room - 1:
                break
            if gap > 2:
                gap -= 1
                continue
            tabs.pop()
        l, parts = Line().pad(PAD + 1), []
        for n, ((t, _), (name, num)) in enumerate(zip(tabs, words)):
            on = v["filter"] == t
            x = l.w
            under = "accent" if on else False
            l.add(name, "text" if on else "sub" if count[t] else "muted", bold=under)
            l.add(" ", bold=under)
            l.add(num, "accent" if on else "muted", bold=under)
            parts.append((x - 1, l.w + 1, ("tab", t)))
            if n < len(tabs) - 1:
                l.add(" " * gap)
        opened = self.menu == "filter"
        l.pad(PAD + room - width(last) - 1 - l.w)
        x = l.w
        l.add(fit(last, PAD + room - x), "amber" if extra_on else "text" if opened else "muted", bold=extra_on)
        parts.append((x - 1, PAD + room, ("menu", "filter")))
        more = [f for f in flts if f[0] not in dict(tabs)]
        rows[len(out)] = parts
        out.append(l)
        if self.menu:   # the open dropdown's choices, under it
            choices = [(f[0], f[1], count.get(f[0])) for f in more] if self.menu == "filter" else \
                [(s_[0], s_[1], None) for s_ in views.SORTS[kind]]
            now = v["filter"] if self.menu == "filter" else v["sort"]
            if self.menu == "filter" and kind == "threads":   # every project's threads (a): a choice of its own
                choices.insert(0, ("@scope", "Every project's threads", None))
            for cid, name, n in choices:
                on = cid == now or (cid == "@scope" and v.get("scope") == "all")
                l = Line().pad(PAD).add(" \u2713 " if on else "   ", "accent", "hover")
                l.add(fit(name, room - 10), "text" if on else "muted" if n == 0 else "sub", "hover", bold=on)
                tail = f"{n} " if n is not None else ""
                l.add(" " * max(PAD + room - width(tail) - l.w, 0), bg="hover").add(tail, "muted", "hover")
                rows[len(out)] = [(PAD, PAD + room, ("pick", self.menu, cid))]
                out.append(l)
        out.append(Line())
        self.bar_rows = rows
        return out

    def bar_click(self, what):
        """A click on the search box, a tab, a dropdown or one of its choices."""
        v = self.view
        if what == "q":
            self.typing, self.menu = True, None
            return
        kind, arg = what[0], what[1]
        if kind == "menu":
            self.menu = None if self.menu == arg else arg
            return
        self.menu = None
        if kind == "tab":
            v["filter"] = "all" if v["filter"] == arg and arg != "all" else arg
        elif kind == "pick" and what[2] == "@scope":
            v["scope"] = "project" if v.get("scope") == "all" else "all"
        elif kind == "pick":
            v["filter" if arg == "filter" else "sort"] = what[2]
        self.save_view()

    def save_view(self):
        self.to_first, self.free = True, False
        kept = {k: self.view[k] for k in ("filter", "sort", "scope")}
        lib.edit_state(lambda s: s.__setitem__(f"view_{self.role}", kept))

    def set_query(self, q, typing=None):
        self.view["q"] = q
        self.to_first, self.free = True, False
        if typing is not None:
            self.typing = typing

    def change_view(self, what, step=1):
        """f / F: the next filter (those no row passes skipped); S: the next sort; a: this project or all;
        clear: back to none of them."""
        v = self.view
        if what == "filter":
            v["filter"] = views.cycle(self.kind, "filter", v["filter"], step, self.metas)
        elif what == "sort":
            v["sort"] = views.cycle(self.kind, "sort", v["sort"], step, self.metas)
        elif what == "scope" and self.role == "agents":
            v["scope"] = "project" if v.get("scope") == "all" else "all"
        elif what.startswith("off-"):   # a chip's ×: that one off
            v[what[4:]] = views.EMPTY[what[4:]]
        elif what == "clear":
            self.view = {**views.EMPTY}
            self.typing = False
        self.to_first, self.free = what != "clear", False
        kept = {k: self.view[k] for k in ("filter", "sort", "scope")}
        lib.edit_state(lambda s: s.__setitem__(f"view_{self.role}", kept))

    def manual(self):
        """Rows are moved by hand only in their own order (no sort, no search reordering them)."""
        return self.view["sort"] == "manual" and not self.view["q"]

    def render_strip(self, w, h):
        """Collapsed: › (opens it again) over a strip with a row per project / thread, its state glyph
        and its initial / number (the selected one with the blue edge, a row of air between them), and
        + Open project / + New thread on the last line. A click opens one, as in the full sidebar."""
        self.ys, self.confirm = {}, None
        lines = [Line().pad((w - 1) // 2).add(UNFOLD, "accent"), Line(), Line()]
        items = [i for i, r in enumerate(self.rows) if r.action and r.action[0] in ("project", "show")]
        room = max((h - len(lines) - 1) // 2, 1)
        at = items.index(self.sel) if self.sel in items else 0
        if len(items) <= room:
            self.scroll = 0
        elif not self.free:
            self.scroll = min(max(self.scroll, at - room + 1), at)
        self.scroll = max(0, min(self.scroll, max(len(items) - room, 0)))
        for i in items[self.scroll:self.scroll + room]:
            r = self.rows[i]
            sel = i == self.sel
            tag = lib.project_name(r.action[1])[:1].upper() if r.action[0] == "project" else r.right.lstrip("#")
            l = Line("overlay" if sel else ("hover" if i == self.hover else None))
            l.add("▎" if sel else " ", "accent").add(r.glyph or " ", r.gfg).add(" ").add(fit(tag, w - 3), "text" if sel else r.fg, bold=r.bold)
            self.ys[len(lines)] = i
            lines += [l, Line()]
        if self.scroll > 0:
            lines[3] = Line().pad((w - 1) // 2).add("↑", "muted")
            self.ys.pop(3, None)
        if self.scroll + room < len(items):
            lines[-2] = Line().pad((w - 1) // 2).add("↓", "muted")
            self.ys.pop(len(lines) - 2, None)
        lines = lines[:h - 1]
        while len(lines) < h - 1:
            lines.append(Line())
        plus = next((i for i, r in enumerate(self.rows) if r.action in (("open",), ("new",))), None)
        if plus is not None:
            self.ys[len(lines)] = plus
            lines.append(Line("hover" if plus == self.hover else None).pad((w - 1) // 2).add("+", "accent"))
        return lines

    # ---- acting ----
    def act(self, action):
        if not action:
            return
        kind = action[0]
        if kind == "project":
            spawn("project", action[1])
        elif kind == "open":
            spawn("open")
        elif kind == "show":
            spawn("show", action[1])
        elif kind == "new":
            spawn("new-thread")
        elif kind == "snoozed":
            self.show_snoozed = not self.show_snoozed
        elif kind == "shelved":
            self.show_shelved = not self.show_shelved
        elif kind == "adopt":
            _, sock, wid, title, harness = action
            detail = "It restarts in tmux, in the same kitty, with the same conversation."
            if title[:1] in lib.WORKING:
                detail = "It's working right now: the turn is cut short. " + detail
            self.ask(f"Adopt “{lib.clean_title(title) or harness}”?", detail, "Adopt",
                     lambda: self.do_adopt(sock, wid, title, harness))

    def do_adopt(self, sock, wid, title, harness):
        name, self.msg = lib.adopt(sock, wid, title, harness, self.project)
        self.scan_unshared(force=True)
        if name:
            spawn("show", name)

    def key(self, k):
        if self.confirm and isinstance(k, tuple) and k[0] in ("hover", "wheel", "drag", "release"):
            self.still = k[0] != "wheel"   # moving the pointer (or letting go of the ×) leaves the question open
            return
        if self.confirm:   # y / Enter / the red button: do it; anything else (n, Esc, a click away) cancels
            fn, self.confirm = self.confirm["fn"], None
            if isinstance(k, tuple) and k[0] == "click" and k[2] == self.button_y:
                (yes_x, cancel_x) = self.button_x
                if yes_x[0] <= k[1] < yes_x[1]:
                    fn()
            elif k in ("y", "Y", "enter"):
                fn()
            return
        self.msg = ""
        sel = self.rows[self.sel].action if self.rows else None
        meta = self.rows[self.sel].meta if self.rows and 0 <= self.sel < len(self.rows) else {}
        q = self.view["q"]
        if self.typing and isinstance(k, str):   # the search has the letters
            if k == "esc":
                return self.set_query("", typing=False)
            if k == "enter":   # its selected match opened; the search stays until Esc or ×
                self.typing = False
                return self.act(sel)
            if k == "backspace":
                return self.set_query(q[:-1]) if q else setattr(self, "typing", False)
            if k == "ctrl-u":
                return self.set_query("")
            if k == "ctrl-w":
                return self.set_query(q.rstrip().rsplit(" ", 1)[0] if " " in q.rstrip() else "")
            if len(k) == 1 and k.isprintable():
                return self.set_query(q + k)
        if isinstance(k, tuple) and k[0] == "click" and k[2] in self.bar_rows and self.width >= STRIP:
            what = next((p[2] for p in self.bar_rows[k[2]] if p[0] <= k[1] < p[1]), None)
            if what:
                self.bar_click(what)
            else:
                self.still = True
            return
        if self.menu and (k == "esc" or isinstance(k, tuple) and k[0] == "click"):   # a click elsewhere closes it
            self.menu = None
            if k == "esc":
                return
        if k == "/":
            self.typing = True
        elif k == "esc":
            if q:
                self.set_query("")
            elif views.is_set(self.view):
                self.change_view("clear")
            else:
                self.still = True
        elif k in ("f", "F"):
            self.change_view("filter", 1 if k == "f" else -1)
        elif k == "S":
            self.change_view("sort")
        elif self.role == "agents" and k == "a":
            self.change_view("scope")
        elif self.role == "agents" and k in ("i", "I") and sel and sel[0] == "show":   # its details
            spawn("details", sel[1], *([] if k == "i" else ["--term" if not self.terminal_style() else "--gtk"]))
        elif self.role == "agents" and k == "N" and sel and sel[0] == "show":   # your note on it
            spawn("note", sel[1])
        elif self.role == "agents" and k == "A" and sel and sel[0] == "show":   # shelve / unshelve
            spawn("mark", "shelve", sel[1], *(["aged"] if meta.get("fold") == "shelved" else []))
        elif k in ("down", "j"):
            self.move(1)
        elif k in ("up", "k"):
            self.move(-1)
        elif k in ("enter", "l", "right"):
            self.act(sel)
        elif isinstance(k, tuple) and k[0] == "click" and k[2] == 0 and self.width < STRIP:
            spawn("collapse", self.role, "expand")
        elif isinstance(k, tuple) and k[0] == "click" and is_fold(k, self.width):
            spawn("collapse", self.role, "collapse")
        elif k == "c":
            spawn("collapse", self.role, "toggle")
        elif isinstance(k, tuple) and k[0] == "click" and is_close(k, self.width):
            spawn("toggle", self.role)
        elif isinstance(k, tuple) and k[0] == "click" and k[2] in self.close_ys and k[1] >= self.width - PAD - 2:
            i = self.close_ys[k[2]]   # a row's × (the selected or the hovered one): ask, don't open it
            self.ask_close(self.rows[i].action, i)
        elif isinstance(k, tuple) and k[0] == "hover":
            i = self.ys.get(k[2])
            if i == self.hover:
                self.still = True   # same row: nothing to redraw
            self.hover = i
        elif isinstance(k, tuple) and k[0] == "click":
            i = self.ys.get(k[2])
            if i is not None:
                self.sel = i
                if self.movable(self.rows[i].action):   # held and moved: a drag (drag_to)
                    self.drag = (self.rows[i].action if self.manual() else "sorted", k[2])
                self.act(self.rows[i].action)
        elif isinstance(k, tuple) and k[0] == "drag":
            self.drag_to(k[2])
        elif isinstance(k, tuple) and k[0] == "release":
            self.still, self.drag, self.edge = self.drag is None, None, 0
        elif k in ("shift-up", "shift-down", "K", "J"):
            self.shift(sel, -1 if k in ("shift-up", "K") else 1)
        elif isinstance(k, tuple) and k[0] == "wheel":   # scrolls the view; the highlight stays put
            self.scroll += 3 * k[1]
            self.free = True
        elif self.role == "projects" and k == "o":
            self.act(("open",))
        elif k in ("x", "delete") and self.width >= STRIP:   # the strip has no room for the question
            self.ask_close(sel)
        elif self.role == "agents" and k == "n":
            self.act(("new",))
        elif self.role == "agents" and k in MARK_KEYS and sel and sel[0] == "show":   # pin / snooze / settle
            spawn("mark", MARK_KEYS[k], sel[1])
        elif self.role == "agents" and k == "e" and sel and sel[0] == "show":   # your own name for it
            spawn("rename", sel[1])
        elif self.role == "agents" and k == "R" and sel and sel[0] == "show":   # its agent quit: again
            spawn("restart", sel[1])
        elif self.role == "agents" and k == "y" and sel and sel[0] == "show":   # its last answer, copied
            spawn("copy-reply", sel[1])
        elif self.role == "agents" and k == "X":   # the settled and finished ones, all at once (asks)
            spawn("close-done")
        elif self.role == "agents" and k == "r":
            self.scan_unshared(force=True)
            self.msg = "rescanned"

    # ---- moving a project / thread up or down the list ----
    @staticmethod
    def movable(action):
        return bool(action) and action[0] in ("project", "show")

    def shift(self, action, d):
        """Shift+↑↓: the selected project / thread one place up or down."""
        if not self.movable(action):
            return
        if not self.manual():
            self.msg = "Moving needs Sort: Manual (S), no search"
            return
        among = [r.action for r in self.rows if r.action and r.action[0] == action[0]]
        to = among.index(action) + d
        if 0 <= to < len(among):
            self.place(action, to, among)

    def drag_to(self, y):
        """The held row follows the pointer: over another of its kind, it takes that one's place. Only
        toward where the pointer is going (rows of different heights swapped back and forth otherwise).
        Held on the list's edge (↑ more / ↓ more, or past it) while more is hidden that way: it keeps
        moving a place at a time and the list scrolls with it (edge_step, every EDGE_EVERY s)."""
        if not self.drag:
            self.still = True
            return
        action, last = self.drag
        if action == "sorted":   # the list is in another order: where it lands would mean nothing
            if y != last:
                self.msg = "Dragging needs Sort: Manual (S), no search"
            return
        self.drag = (action, y)
        self.edge = -1 if y <= self.list_top and self.more_up else 1 if y >= self.list_end and self.more_down else 0
        if self.edge:
            return self.edge_step()
        i = self.ys.get(y)
        among = [r.action for r in self.rows if r.action and r.action[0] == action[0]]
        target = self.rows[i].action if i is not None else None
        if target not in among or target == action or action not in among:
            self.still = True
            return
        to, at = among.index(target), among.index(action)
        if (to > at) == (y > last):
            self.place(action, to, among)
        else:
            self.still = True

    def edge_step(self):
        """The held row one place further toward the edge it's held on; the list follows it (place() puts
        the selection on it and render keeps that in view). Repeated by tick() while it's held there."""
        action = self.drag[0] if self.drag else None
        among = [r.action for r in self.rows if r.action and action and r.action[0] == action[0]]
        if not self.edge or action not in among:
            self.edge = 0
            return
        to = among.index(action) + self.edge
        if 0 <= to < len(among):
            self.place(action, to, among)
        else:
            self.edge = 0

    def tick(self):
        if self.edge and self.drag:
            self.edge_step()

    def terminal_style(self):
        try:
            import themelib
            return themelib.style() == themelib.TERMINAL
        except ImportError:
            return True

    def place(self, action, to, among):
        """Saves the list with action moved to place `to`; the home screen's thread list follows."""
        names = [a[1] for a in among]
        if action[0] == "project":
            lib.move_item("order", names, action[1], to)
        else:
            lib.move_item("thread_order", names, action[1], to, keep={t["name"] for t in self.threads})
            pid = lib.app("show-option", "-gqv", "@pid_home")[1].strip()
            if pid.isdigit():
                try:
                    os.kill(int(pid), 10)
                except OSError:
                    pass
        self.sel = next((n for n, r in enumerate(self.rows) if r.action == action), self.sel)
        self.free = False

    def ask_close(self, sel, row=None):
        """x or the ×: close the selected project or thread, once confirmed. The question says what
        ends: the threads and which agents, a view in the VS Code kitty."""
        if not sel:
            return
        if sel[0] == "project":
            ts = [t for t in self.threads if t["project"] == sel[1] and lib.runs_agent(t)]
            agents = sorted({SHORT.get(t["harness"], t["harness"] or "shell") for t in ts})
            what = (f"Ends {len(ts)} thread{'s' * (len(ts) != 1)} ({', '.join(agents)}) and its terminals"
                    if ts else "Ends its terminals")
            detail = what + ". Threads open in VS Code stay."
            self.ask(f"Close {lib.project_name(sel[1])}?", detail, "Close",
                     lambda p=sel[1]: spawn("close-project", p), row)
        elif sel[0] == "show":
            t = next((t for t in self.threads if t["name"] == sel[1]), {})
            label = lib.HARNESSES.get(t.get("harness"), (t.get("harness") or "shell",))[0]
            title = lib.clean_title(t.get("title", "")) or label
            detail = f"Ends {label} in it." if t.get("harness") else "Ends its shell."
            if t.get("attached", 0) > 1:
                detail += " It's also open in the VS Code kitty: that view closes too."
            self.ask(f"Close #{sel[1].rsplit(lib.SEP, 1)[-1]} {title}?", detail, "Close",
                     lambda n=sel[1]: (lib.forget_thread(n), lib.agents("kill-session", "-t", f"={n}"),
                                       spawn("clear-notices", n)), row)

    def ask(self, title, detail, yes, fn, row=None):
        """A question about a row (the selected one unless given), shown under it with its buttons
        (confirm_lines)."""
        self.confirm = {"title": title, "detail": detail, "yes": yes, "fn": fn,
                        "action": self.rows[self.sel if row is None else row].action}   # the item, not its row

    def on_signal(self):
        """agentmux close-thread (Ctrl+Alt+X, remappable) asks a sidebar to close something: the
        selected row, or a given thread (state "ask"); agentmux move (Alt+Shift+↑↓) to move the selected
        row (state "move"). Only the sidebar it names acts on it."""
        mv = lib.load_state().get("move")
        if mv and mv.get("role") == self.role:
            lib.update_state(move=None)
            self.build()
            self.shift(self.rows[self.sel].action if self.rows else None, mv.get("step", 1))
        ask = lib.load_state().get("ask")
        if not ask or ask.get("role") != self.role:
            return
        lib.update_state(ask=None)
        self.build()
        want = ("show", ask["thread"]) if ask.get("thread") else None
        i = next((n for n, r in enumerate(self.rows) if r.action == want), self.sel) if want else self.sel
        if self.rows and self.rows[i].action and self.rows[i].action[0] in ("project", "show"):
            self.sel = i
            self.ask_close(self.rows[i].action, i)

    def confirm_lines(self, body, owner, i, w):
        """The open question under row i: the question, what it does (wrapped), then its two flat
        buttons as text (red: do it; dim: cancel), like the GTK panels' header buttons. Part of the
        row's band, with a red edge from the title to the buttons. Text buttons, not filled ones: a
        filled cell runs to the line's edges while text keeps a few pixels, so this way the band has
        the same space above the title and below the buttons."""
        c = self.confirm
        bar = ("▎", "red")
        inner = max(w - PAD - 3, 8)
        texts = [(t, "text", True) for t in textwrap.wrap(c["title"], inner)]
        texts += [(t, "sub", False) for t in textwrap.wrap(c["detail"], inner)]
        self.ask_at = set()
        for text, fg, bold in texts:
            body.append(Line("overlay").add(*bar).pad(PAD + 1).add(text, fg, bold=bold)); owner.append(i)
            self.ask_at.add(len(body) - 1)
        body.append(Line("overlay").add(*bar)); owner.append(i); self.ask_at.add(len(body) - 1)
        l = Line("overlay").add(*bar).pad(PAD + 1)
        x0 = l.w
        l.add("y ", "muted").add(c["yes"], "red", bold=True)
        x1 = l.w
        l.add("   ")
        c0 = l.w
        l.add("n ", "muted").add("Cancel", "sub")
        self.button_x = ((x0, x1), (c0, l.w))
        body.append(l); owner.append(i)
        self.buttons_at = len(body) - 1
        self.ask_at.add(self.buttons_at)

    def move(self, d):
        """The next selectable row that way (↑↓); at either end it stays. The view follows it again."""
        self.free = False
        i = self.sel + d
        while 0 <= i < len(self.rows):
            if self.rows[i].action:
                self.sel = i
                return
            i += d

    def thread_tokens(self, rec):
        """(a thread's work so far (input + cache writes + output, as the Tokens panel counts it), "" if
        none; its API-price equivalent in $; the work as a number): read again only once the usage db
        changed (the hook writes it as each turn ends)."""
        if not tokenlib or not rec or not rec.get("id"):
            return "", 0, 0
        try:
            mtime = os.stat(tokenlib.DB).st_mtime
        except OSError:
            return "", 0, 0
        cache, at = self.tokens
        if mtime != at:
            cache, at = {}, mtime
            self.tokens = cache, at
        if rec["id"] not in cache:
            cache[rec["id"]] = tokenlib.session_work(rec["id"]), tokenlib.session_cost(rec["id"])
        work, usd = cache[rec["id"]]
        return (tokenlib.human(work) if work else ""), usd, work

    def thread_cpu(self, t):
        """(% of one core, what's busiest) of a thread since its last reading, at most every 2 s (a
        redraw can come several times a second); its cgroup counts finished processes too."""
        pct, busy, last = self.cpu.get(t["name"], (0.0, "", None))
        if last and time.time() - last[1] < 2:
            return pct, busy
        path = usage.cgroup_of(t["pid"])
        if not path:
            return 0.0, ""
        new, now_last = usage.group_cpu(path, last)
        top = self.ticks.top(usage.read(f"{usage.ROOT}/{path}/cgroup.procs").split(),
                             now_last[1] - last[1] if last else 0, n=1)
        busy = top[0][0] if top else busy or "cpu"
        self.cpu[t["name"]] = (new, busy, now_last)
        return new, busy

    def timeout(self):
        if self.edge and self.drag:   # a row held on the list's edge: it keeps going (edge_step)
            return EDGE_EVERY
        # threads: every 5 s while one works or shows its CPU, so the number comes, follows it and goes
        # once the thread is quiet (a look at /proc and its cgroup: tmux isn't asked), else no timer.
        # projects: once a minute, so the git numbers (asked in a thread) don't go stale
        if self.role == "projects":
            return 60
        busy = self.working or any(c[0] >= BUSY_CPU for c in self.cpu.values())
        # and once when a thread's prompt cache runs out (its ❄) or its snooze ends: single wake-ups, not a poll
        due = [max(1, int(at - time.time()) + 1) for at in (self.cold_at, self.wake_at) if at]
        return min([5] * busy + due) if busy or due else None

    def on_focus(self):
        if self.focused:
            self.scan_unshared()


if __name__ == "__main__":
    side = Sidebar(sys.argv[1] if len(sys.argv) > 1 else "agents")
    lib.app("set-option", "-g", f"@pid_{side.role}", str(os.getpid()))
    side.connect()
    side.run()
