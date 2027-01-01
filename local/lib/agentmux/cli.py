#!/usr/bin/env python3
"""agentmux — an agent-first, project-based tmux (Super + A, or workspace 1 in waybar).

  agentmux                     open the workspace (builds it the first time, then reattaches)
  agentmux project <dir>       switch to a project (opens it if it isn't yet)
  agentmux show <thread>       show a thread in the middle
  agentmux new-thread [h] [--account a] [--worktree] [--mode m]
                               new agent thread in the current project (h: claude, opencode, agy, codex;
                               without it a picker asks; a: on that account, not the default), also
                               opened in the project's VS Code kitty; --worktree: in a git worktree of its own
                               on a new branch am/<repo>-<n> (not in the kitty)
  agentmux new                 Super + N on its workspace: opens the agentmux app, or a new thread if it's open
  agentmux open                project picker (a folder browser; the first time it asks for the
                               projects folder, then opens there)
  agentmux term                new terminal (full height, listed at the right) in the terminals column (opens it)
  agentmux split-term [pane]   split a terminal (the shown one), stacked
  agentmux next-term [1|-1]    show the next / previous terminal
  agentmux next-thread [1|-1]  show the project's next / previous thread, as the Threads list has them (Ctrl+Tab);
                               with Projects focused, the next / previous project
  agentmux move [1|-1]         move the focused sidebar's selected row, else the shown thread, down / up its
                               list (Alt+Shift+↑↓); the order is kept
  agentmux thread <n>          show the project's nth thread (Ctrl+1 … Ctrl+9); with Projects focused, the nth project
  agentmux collapse-list collapse|expand
                               the terminal list down to its icons, or back to its width
  agentmux collapse projects|agents collapse|expand|toggle
                               a sidebar down to a strip of its rows' icons, or back to its width
  agentmux close-term [pane]   close a terminal of the column (the focused one; a split half, else the terminal)
  agentmux close-thread        close the selected row of the focused sidebar, else the shown thread (asks)
  agentmux close-project <dir> close a project: ends its threads and terminals, drops it from the list
  agentmux run <dir> <name> <command>
                               a project's dev command (projects up): a terminal named "▶ <name>" in its
                               terminals, the command typed into its shell (Ctrl+C, ↑ and Enter run it again);
                               agentmux switches to the project with its terminals shown. Already there: left alone
  agentmux stop-run <dir> [name]
                               Ctrl+C to those terminals (all the ▶ ones without a name), closed once it's stopped
  agentmux focus projects|agents|main|terms
  agentmux maximize [role]     the focused panel (or role's) takes the whole width; again: back
  agentmux click <range>       a status-bar button
  agentmux reload              refresh everything without closing it (Ctrl+Alt+R)
  agentmux quit [--yes]        really close it (Ctrl+Alt+Q; closing the window only detaches): a popup
                               asks first, listing what's still running; ends the workspace, its threads
                               and terminals. Threads also open in a VS Code kitty keep running there;
                               the others are remembered and come back the next time it opens
  agentmux speak <pane>        the read-aloud key (Ctrl+Alt+L) in a thread: Audio Cursor reads the
                               selection in the project's VS Code window, or by itself when none
                               is open (nothing selected: play / pause)
  agentmux diff [thread]       the Changes panel (Ctrl+Alt+G): which prompt of which thread changed what; rewind to
                               before a prompt, Commit…, VS Code
  agentmux queue [thread]      the queue (Ctrl+Alt+J): messages for a thread (the shown one), typed in one at a
                               time as it finishes a turn; queue add <thread> <text>, queue send <thread>,
                               queue now <thread> [n]: without waiting for the turn to end, queue back
                               <thread>: what Claude Code hasn't read yet, out of its own queue again (JSON)
  agentmux attention [--raise]  the next thread that needs you, failed or finished, in any project (Ctrl+Alt+U)
  agentmux restart [thread]    an agent that quit, again on its last conversation
  agentmux copy-reply [thread] its agent's last answer to the clipboard
  agentmux voice [on|off|test|stop|panel]
                               say out loud what happened to a thread (none: whether it does); test: hear it now;
                               stop: what it says now; panel: the Voice panel (Super + Alt + V), with all its settings
  agentmux close-done          close the project's settled and finished threads (asks first)
  agentmux rename [thread] [name]
                               the thread's own name (none: the naming popup; empty: the agent's title again)
  agentmux note [thread] [text]
                               your note on the thread, under its name (none: the note popup; empty: no note)
  agentmux details [thread] [--term|--gtk]
                               the thread in numbers: prompts, context, tokens, cost, time, files, commits
  agentmux spawn <claude|codex|agy|opencode> <prompt file | -> [--worktree]
                               (from inside a thread) hand a task to another agent: it opens as this thread's
                               subthread, and its reply is typed back here once, when it finishes
  agentmux tell <n> <prompt file | ->
                               more work for subthread #n (when it's at its prompt), reported back the same way
  agentmux result <n>          where subthread #n's last reply was saved
  agentmux read <n> [how many | all]
                               (from inside a thread) thread n's last turn, once you named that thread in a message
                               ("see thread 2"): no other can be read, and thread n isn't woken or told
  agentmux mark pin|settle|shelve|snooze|wake [thread]
                               pin a thread (listed first), settle it (done for now: dimmed, last), archive it (shelve)
                               (folded at the bottom until it works again), snooze it (30 min, 2 h,
                               tomorrow 9:00: folded away; it wakes early if it needs you)
  agentmux reopen <conversation id>
                               a closed thread's conversation back as a thread
  agentmux checkpoints on|off [dir] | [thread]
                               checkpoints as each turn starts, on / off for a project; or list a thread's
  agentmux settings            the settings panel (Ctrl+Alt+S): shortcuts, notifications, options
  agentmux apply-keys          bind the shortcuts from the settings (config/agentmux/settings.json)
  agentmux focus-next          focus the next part (Projects, Threads, the thread, terminals)
  agentmux notify --from <agent>
                               an agent's hook (claude, codex, agy): the thread's state for the
                               sidebars, and a notification when it needs you, finished or failed
  agentmux notify-screen <thread> needs|done|exited
                               the same, for what a sidebar saw on screen
  agentmux clear-notices <thread>
                               dismiss its "needs your input" / error notifications (no longer true)
  agentmux hooks               install those hooks in each agent's own config, and its browser (idempotent)
  agentmux paste <pane>        Ctrl+V in a Codex / agy thread: the clipboard's text, as a terminal paste
  agentmux account             the accounts (logins) of each agent that can have several, * the default
  agentmux account add <shown name> [h]
                               a new account (h: claude): start a thread on it and log in there
  agentmux account login <account> [h]
                               log it in (in a terminal: the Accounts panel's Log in opens one); running
                               threads are left alone, agy's too
  agentmux account remove <account> [h]
                               forget it on every PC, log it out on this one (not main, not in use)
  agentmux account name <account> <shown name> [h]
                               the name it's shown by ("" : its own again)
  agentmux account default <name> [h]
                               the account new threads start on
  agentmux usage <h> [account] an account's usage asked live (a thread's turn ended), the sidebars redrawn
  agentmux usage all           every account's, asked live (agentmux-usage.timer, as each account's day
                               begins, at its weekly reset's time of day: where the Accounts panel's
                               daily budget counts from)
  agentmux usage enable        that timer (setup/install.sh enables it)
  agentmux clean-old [-n]      delete the conversations and plans not used for the time set in the Threads panel
                               (agentmux-clean.timer, once a day while it's on there); -n: only list them
  agentmux account pick        the Accounts panel (Ctrl+Alt+K): usage, the default, the shown thread's
  agentmux account switch [thread] [name]
                               the thread (the shown one) goes on with its conversation on another
                               account (the next one); the default stays

Layout (tmux -L agentmux):  Projects | Agents | the thread | terminal | terminal list
Threads are sessions on the agents server (tmux -L agents): the middle pane and the terminals column
are nested clients of them, as is the kitty beside a VS Code window, so the same agent shows live in
both places. See local/lib/agentmux/lib.py.
"""
import contextlib, json, os, re, shlex, subprocess, sys, time   # hashlib, shutil, socket: where used (a hook starts this per tool call)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "theme"))
try:   # the colour theme (local/bin/theme): colours here are Tokyo Night's, recolored to the active theme's
    from themelib import recolor
except ImportError:
    def recolor(text, tid=None):
        return text

HERE = os.path.dirname(os.path.abspath(__file__))
SELF = lib.BIN
PANELS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "panels")
SESSION = "main"
WIDTHS = {"projects": 24, "agents": 32, "terms": 0.32, "termlist": 18}   # columns; terms: share of the screen
MIN = {"projects": 20, "agents": 24, "termlist": 4}   # narrower than this, a sidebar collapses to its strip
MAX = {"projects": 40, "agents": 50}                  # and it's never dragged wider than this
ICONS_ONLY = 9   # the terminal list narrower than this shows only icons (termlist.py)
MIN_TERM = 20    # the terminal itself (left of its list) is never dragged narrower
COLLAPSED = 5    # the collapsed list: its icons in the middle column; a collapsed sidebar is as wide


def opt(name):
    return lib.app("show-option", "-gqv", name)[1]


def set_opt(name, value):
    lib.app("set-option", "-g", name, value)


def pane(role):
    """The pane id of a role, if that pane is still there."""
    pid = opt(f"@p_{role}")
    # a pane that's gone: tmux still answers rc 0, with nothing printed
    if pid and lib.app("display-message", "-p", "-t", pid, "#{pane_id}")[1] == pid:
        return pid
    return None


def nested(name, hint=True):
    """Command for a pane that shows a thread: a client of the agents server (TMUX unset, so tmux
    allows the nesting). hint: when the thread ends the pane shows the keys instead of closing
    (the middle pane); without it the pane closes (the terminals column). The middle pane's client runs
    in imgrelay.py, which gets the agents' pictures through this second tmux."""
    attach = " ".join(shlex.quote(a) for a in lib.AGENTS + ["attach", "-t", f"={name}"])
    relay = f"python3 -IS {HERE}/imgrelay.py " if hint else ""
    return f"env -u TMUX -u TMUX_PANE {relay}{attach}" + (f"; {idle_cmd()}" if hint else "")


def client_in(tty):
    """The agents server's client shown on a pane's tty (its name, for switch-client), or None: the
    client itself, or imgrelay.py with the client on a pty of its own."""
    rc, out = lib.agents("list-clients", "-F", "#{client_tty} #{client_pid}")
    clients = [c.split() for c in out.splitlines()] if rc == 0 and tty else []
    clients = [c for c in clients if len(c) == 2]   # a control-mode client (the sidebars') has no tty
    for name, _ in clients:
        if name == tty:
            return name
    for name, pid in clients:
        try:
            with open(f"/proc/{pid}/stat") as f:
                parent = f.read().rsplit(")", 1)[1].split()[1]
            with open(f"/proc/{parent}/cmdline") as f:
                relay = "imgrelay.py" in f.read()
            if relay and os.readlink(f"/proc/{parent}/fd/0") == tty:
                return name
        except (OSError, IndexError):
            pass
    return None


def swap_client(role, session):
    """Point the nested client in role's pane at session, without restarting it: the pane redraws once
    with the new content (a respawn showed a blank pane, then the attach drawing it). False when the pane
    has no client of the agents server (the home screen, say): then it's respawned."""
    p = pane(role)
    if not p:
        return False
    tty = lib.app("display-message", "-p", "-t", p, "#{pane_tty}")[1]
    client = client_in(tty)
    if not client:
        return False
    return lib.agents("switch-client", "-c", client, "-t", f"={session}")[0] == 0


def idle_cmd():
    """The middle pane with no thread: the home screen (prompt box, threads)."""
    return f"exec python3 {HERE}/home.py"


def poke():
    """Wake the sidebars: the current project or thread changed."""
    for role in ("projects", "agents", "home"):
        p = opt(f"@pid_{role}")
        if p.isdigit():
            try:
                os.kill(int(p), 10)
            except OSError:
                pass


def where():
    s = lib.load_state()
    project = s.get("project", "")
    thread = s.get("threads", {}).get(project, "")
    label = ""
    if thread:
        t = next((t for t in lib.threads() if t["name"] == thread), None)
        if t:
            label = f"#{thread.rsplit(lib.SEP, 1)[-1]} {lib.HARNESSES.get(t['harness'], (t['harness'] or 'shell',))[0]}"
            if t["harness"] in lib.ACCOUNT_AGENTS:
                label += f" · {lib.account_label(t['harness'], t['account'])}"
    set_opt("@project_name", lib.project_name(project) if project else "")
    set_opt("@thread_label", label)
    lib.app("refresh-client", "-S")


# ---- building the workspace -------------------------------------------------------------------
def build():
    try:
        cols, lines = os.get_terminal_size()
    except OSError:
        cols, lines = 200, 50
    s = lib.load_state()
    py = f"exec python3 {HERE}/sidebar.py"   # exec: the shell tmux starts it with doesn't stay around
    rc, p0 = lib.app("new-session", "-d", "-s", SESSION, "-x", str(cols), "-y", str(lines - 1),
                     "-P", "-F", "#{pane_id}", f"{py} projects")
    sw = {role: side_width(role) for role in ("projects", "agents")}
    _, p1 = lib.app("split-window", "-h", "-t", p0, "-l", str(max(cols - sw["projects"] - 1, 20)),
                    "-P", "-F", "#{pane_id}", f"{py} agents")
    _, p2 = lib.app("split-window", "-h", "-t", p1, "-l", str(max(cols - sw["projects"] - sw["agents"] - 2, 20)),
                    "-P", "-F", "#{pane_id}", idle_cmd())
    for role, pid, label in (("projects", p0, "Projects"), ("agents", p1, "Agents"), ("main", p2, "Thread")):
        set_opt(f"@p_{role}", pid)
        lib.app("set-option", "-p", "-t", pid, "@label", label)
    for role, pid in (("projects", p0), ("agents", p1)):
        if role in hidden():
            lib.app("kill-pane", "-t", pid)
    mark_closed()
    lib.app("select-pane", "-t", p2)
    project = s.get("project")
    if project and os.path.isdir(project):
        switch_project(project, build_only=True)
    where()


def widths():
    w = {**WIDTHS, **lib.load_state().get("widths", {})}
    for role, low in MIN.items():
        w[role] = min(max(int(w.get(role) or 0), low), MAX.get(role, 999))
    w["terms"] = min(max(float(w.get("terms") or WIDTHS["terms"]), 0.15), 0.6)
    return w


def collapsed():
    """The sidebars folded to a strip of icons with their ‹ (sidebar.py): they stay folded until opened."""
    return set(lib.load_state().get("collapsed", []))


def side_width(role):
    """A sidebar's width: the strip while it's collapsed, else its remembered width."""
    return COLLAPSED if role in collapsed() else widths()[role]


def collapse_side(role, how):
    """A sidebar's ‹ / › (or c): fold it to the strip of its icons, or open it to its remembered width.
    The other sidebar keeps its width: the columns freed or taken are the thread's."""
    s = lib.load_state()
    c = set(s.get("collapsed", []))
    fold = role not in c if how == "toggle" else how == "collapse"
    (c.add if fold else c.discard)(role)
    s["collapsed"] = sorted(c)
    lib.save_state(s)   # first: save-widths (the resize hook) reads it
    for r in (role, "agents" if role == "projects" else "projects"):
        if pane(r):
            lib.app("resize-pane", "-t", pane(r), "-x", str(side_width(r)))


def hidden():
    """The panels closed with Ctrl+Alt+1/2/3 or their ×: they stay closed until toggled back."""
    return set(lib.load_state().get("hidden", []))


def mark_closed():
    """Status-bar options for the closed panels (each shows a toggle to bring it back). Terminals:
    shown when the current project has shells running behind a closed column."""
    h = hidden()
    for role in ("projects", "agents"):
        set_opt(f"@closed_{role}", "1" if role in h else "")
    project = lib.load_state().get("project", "")
    behind = bool(project) and pane("terms") is None and terms_alive(project)
    set_opt("@closed_terms", "1" if behind else "")
    lib.app("refresh-client", "-S")


# ---- the terminals column, per project ---------------------------------------------------------
# state "terms_open": the projects whose terminals column is shown. Opening it in one project doesn't
# open it in the others; switching to a project shows or hides the column to match. Hidden, a
# project's shells keep running (its "<project>·terms" session).
def terms_shown(project):
    return project in lib.load_state().get("terms_open", [])


def set_terms_shown(project, on):
    s = lib.load_state()
    shown = set(s.get("terms_open", []))
    (shown.add if on else shown.discard)(project)
    s["terms_open"] = sorted(shown)
    lib.save_state(s)


def terms_alive(project):
    """True if the project's terminals session exists (without making one)."""
    name = f"{lib.session_base(project)}{lib.SEP}terms"
    return lib.agents("has-session", "-t", f"={name}")[0] == 0


def ensure_layout():
    """Put back a sidebar that's gone (crashed, or toggled open again): left of the thread, at its
    width. Panels closed on purpose (hidden()) stay closed."""
    main = pane("main")
    if main is None:
        return
    py = f"exec python3 {HERE}/sidebar.py"
    made = False
    closed = hidden()
    for role, label, left_of in (("agents", "Agents", "main"), ("projects", "Projects", "agents")):
        if role not in closed and pane(role) is None:
            target = pane(left_of) or main
            rc, pid = lib.app("split-window", "-h", "-b", "-d", "-t", target, "-l", str(side_width(role)),
                              "-P", "-F", "#{pane_id}", f"{py} {role}")
            if rc == 0:
                set_opt(f"@p_{role}", pid)
                lib.app("set-option", "-p", "-t", pid, "@label", label)
                made = True
    if made:   # a new pane takes its room from its neighbour: set both widths again
        for role in ("projects", "agents"):
            if pane(role):
                lib.app("resize-pane", "-t", pane(role), "-x", str(side_width(role)))


def attach():
    if lib.app("has-session", "-t", f"={SESSION}")[0] != 0:
        build()
        if lib.option("resume-on-open"):   # the threads come back while the client attaches
            subprocess.Popen([SELF, "restore"], start_new_session=True,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        ensure_layout()
    apply_keys()
    if lib.projects_root() is None:   # first use: ask for the projects folder once the client is up
        lib.app("set-hook", "-t", SESSION, "client-attached", f"run-shell -b '{SELF} first-run'")
    os.execvp("tmux", lib.APP + ["attach", "-t", f"={SESSION}"])


# ---- actions ----------------------------------------------------------------------------------
def show(name, fresh=False):
    """The thread in the middle pane (the agent itself is untouched). fresh: start its nested client
    again even if one is running there (a reload)."""
    clear_notices(name)   # you're looking at it
    threads = {t["name"]: t for t in lib.threads()}
    t = threads.get(name)
    if not t:
        return
    main = pane("main")
    if main is None:
        return
    st = lib.load_state()
    if t["project"] != st.get("project") and t["project"] in st.get("projects", []):
        # another project's thread (Ctrl+Alt+U, the switcher): that project as a whole, its terminals too
        lib.update_state(threads={**st.get("threads", {}), t["project"]: name})
        switch_project(t["project"])
        if lib.load_state().get("threads", {}).get(t["project"]) == name:
            return
    if fresh or not swap_client("main", name):
        lib.app("respawn-pane", "-k", "-t", main, nested(name))
    lib.app("set-option", "-p", "-t", main, "@label", f"{t['harness'] or 'shell'} · {name}")
    s = lib.load_state()
    s.setdefault("threads", {})[t["project"]] = name
    s["project"] = t["project"]
    lib.save_state(s)
    lib.app("select-pane", "-t", main)
    where()
    poke()


def switch_project(path, build_only=False):
    path = os.path.abspath(os.path.expanduser(path))
    if not build_only:
        ensure_layout()
    s = lib.load_state()
    if path not in s.get("projects", []):
        s.setdefault("projects", []).append(path)
    s["project"] = path
    lib.save_state(s)
    mine = [t["name"] for t in lib.threads() if t["project"] == path and lib.runs_agent(t)]
    last = s.get("threads", {}).get(path)
    target = last if last in mine else (mine[-1] if mine else None)
    if not build_only and lib.option("resume-on-open"):   # threads that should be running but aren't
        target = resume_project(path) or target
    # the terminals column first: this project's own, shown only if it was opened here (its shells ended
    # by themselves since: it stays closed). Then the thread: it's drawn once, at its final width, not
    # drawn and then squeezed or stretched (the flicker between a project with terminals and one without)
    terms = pane("terms")
    show_terms = terms_shown(path) and terms_alive(path)
    if terms_shown(path) and not show_terms:
        set_terms_shown(path, False)
    if not pane("main"):   # only the app is open: no workspace to show a column in (it raised, and a new thread never started)
        pass
    elif show_terms and terms:
        respawn_terms(path)
    elif show_terms:
        open_terms(path)
    elif terms:   # hidden here; that project's shells keep running
        close_terms_column()
    if target:
        show(target)
    elif pane("main"):
        lib.app("respawn-pane", "-k", "-t", pane("main"), idle_cmd())
        lib.app("set-option", "-p", "-t", pane("main"), "@label", "Thread")
        if not build_only and not mine and not lib.project_agents(path):
            # a new project: the home screen asks which agent (its Agents list), with the keyboard
            lib.app("select-pane", "-t", pane("main"))
    mark_closed()
    if not build_only:
        where()
        poke()


def resume_project(path, quiet=False, asleep=False):
    """_resume_project, one at a time: the app restores every project while a message you send already opens one of
    them, and both would start the same conversation."""
    import fcntl
    os.makedirs(lib.RUN, mode=0o700, exist_ok=True)
    with open(f"{lib.RUN}/resume.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _resume_project(path, quiet, asleep)


def _resume_project(path, quiet, asleep):
    """Bring back the project's threads that aren't running: each one remembered with its conversation
    (state "sessions") reopens on that exact conversation under its old name; with nothing remembered
    but no thread open at all, the latest session of every agent used there continues (lib.project_agents;
    none remembered: nothing, the home screen asks). Skipped for an agent whose conversation already
    runs straight in the project's VS Code kitty (it would run twice). asleep: they're there, each agent starts
    once its thread is opened or written to (lib.wake). Returns the thread to show (the one shown last, else the last started) or None."""
    live = {t["name"]: t for t in lib.threads()}
    mine = [n for n, t in live.items() if t["project"] == path and lib.runs_agent(t)]
    saved = sorted(((n, r) for n, r in lib.load_state().get("sessions", {}).items()
                    if r.get("project") == path and n not in live),
                   key=lambda nr: int(nr[0].rsplit(lib.SEP, 1)[-1]) if nr[0].rsplit(lib.SEP, 1)[-1].isdigit() else 0)
    if not saved and mine:
        return None
    installed = {k for k, _ in lib.installed_harnesses()}
    in_kitty = {h for *_, h in lib.unshared_agents(path)}
    running = {r.get("id") for n, r in lib.load_state().get("sessions", {}).items() if n in live}
    started, continued = [], set()
    for name, r in saved:
        harness, sid = r.get("harness"), r.get("id")
        if harness not in installed or harness in in_kitty or sid in running:
            continue
        cwd = r.get("worktree") or r.get("cwd")   # reopened in its folder (Claude keeps its conversation there)
        if cwd and not os.path.isdir(cwd):
            continue
        where = dict(cwd=cwd, branch=r.get("branch", "")) if cwd else {}
        if sid and lib.session_exists(cwd or path, harness, sid):
            started.append((lib.new_thread(path, harness, session=sid, name=name, account=r.get("account", "main"),
                                           asleep=asleep, **where), harness))
        elif harness not in continued or cwd:   # its conversation is gone: the latest one there, once
            continued.add(harness)
            started.append((lib.new_thread(path, harness, resume=True, name=name, account=r.get("account", "main"),
                                           asleep=asleep, **where), harness))
    if not mine and not started:   # nothing remembered thread by thread: the agents used here
        for harness in lib.project_agents(path):
            if harness in installed and harness not in in_kitty and lib.has_history(path, harness):
                started.append((lib.new_thread(path, harness, resume=True, asleep=asleep), harness))
    if not started:
        return None
    if not quiet:
        lib.wait_started(*started[-1])
        names = ", ".join(lib.HARNESSES[h][0] for _, h in started)
        msg(f"Reopened {names} · Ctrl+Alt+N for a new thread")
    last = lib.load_state().get("threads", {}).get(path)
    return last if last in [n for n, _ in started] + mine else started[-1][0]


def restore(show_last=True):
    """agentmux opened on a fresh agents server (after a restart or a logout): every open project gets
    its threads back, the current one first, then the thread you had in front of you is shown. That one's agent
    starts with it; the others sleep until they're opened (option start-all: all start now).
    show_last=False: only the threads, for the app's window (agentmuxd), with no tmux workspace to show one in."""
    lib.set_restored()
    s = lib.load_state()
    current = s.get("project", "")
    projects = [current] + [p for p in s.get("projects", []) if p != current]
    count = 0
    for p in projects:
        if p and os.path.isdir(p):
            before = len(lib.threads())
            resume_project(p, quiet=True, asleep=not lib.option("start-all"))
            count += len(lib.threads()) - before
    if not show_last:
        return
    if current and os.path.isdir(current):
        switch_project(current)
    if count:
        msg(f"Reopened {count} thread{'s' * (count != 1)} where you left them")


def new_from_desktop():
    """Super + N on the Agents workspace (workspaces.conf): the agentmux app if it isn't open, else a new
    thread in the agentmux used last, the app or the tmux one."""
    open_ = [cls for cls, _ in windows()]
    if "agentmux.app" not in open_:
        os.execvp("uwsm", ["uwsm", "app", "--", os.path.expanduser("~/.local/lib/panels/agentsgui.py")])
    if open_[0] == "agentmux":
        return new_thread()
    subprocess.run(["busctl", "--user", "call", *APP, "Activate", "sava{sv}", "new", "0", "0"], capture_output=True)


def new_thread(harness=None, prompt_file=None, account=None, worktree=False, mode="", model="", level=""):
    """A new thread in the shown project (worktree: in a worktree of its own, on a new branch; mode: Claude Code's or agy's, effort.STARTS; model, level: what it starts on and how hard it thinks, in the agent's own words: starts.py)."""
    project = lib.load_state().get("project")
    if not project:   # nothing to start it in: pick a project first
        return popup("project")
    if not harness:
        found = lib.installed_harnesses()
        if len(found) == 1:
            harness = found[0][0]
        else:
            return popup("harness")
    folder = branch = ""
    if harness == "opencode" and model:   # (asked before anything is made)
        import starts
        if not starts.up(True):
            sys.exit("opencode's server doesn't answer: try again in a moment")
    if worktree:
        folder, branch, err = lib.new_worktree(project)
        if err:
            return msg(f"No worktree: {err}")
    try:
        name = lib.new_thread(project, harness, prompt_file, account=account,
                              cwd=folder or None, branch=branch, mode=mode, yours=True, model=model, level=level)
    except RuntimeError as e:
        sys.exit(str(e))
    if prompt_file:   # (agentmuxd tells the app's window which one it is)
        print(name, flush=True)
    lib.wait_started(name, harness)   # show it running, not half-started
    show(name)
    if folder:   # not in the VS Code kitty: that's the project's own folder
        msg(f"{name} started in a worktree · {branch}")
    elif lib.show_in_pair(name, project):
        msg(f"{name} started · also opened in the VS Code kitty")
    else:
        msg(f"{name} started")


def refresh_usage(harness, account):
    """An account's usage asked live (after a thread's turn), at most once a minute, then the sidebars
    redraw their bars."""
    if harness == "claude":   # nothing to ask: its status line command wrote it, up to a moment after the turn's end
        time.sleep(1)
        lib.account_usage(harness, account)
        return poke()
    if time.time() - lib.account_usage(harness, account).get("at", 0) < (lib.AGY_USAGE_EVERY if harness == "agy" else 60):
        return
    lib.account_usage(harness, account, live=True)
    poke()


UNITS = os.path.expanduser("~/.config/systemd/user")
USAGE_SERVICE = """[Unit]
Description=agentmux: every account's usage as its day begins, where the daily budget counts from

[Service]
Type=oneshot
ExecStart=%h/.local/bin/agentmux usage all
Nice=10
"""


def usage_timer():
    """The timer's unit: it fires at each account's day start (its weekly / monthly reset's time of day,
    lib.day_begin; to the minute, its reset wobbles by moments), 00:00 for a window not counting yet."""
    times = set()
    for h in lib.ACCOUNT_AGENTS:
        for a in lib.accounts(h):
            for name, _, reset, _ in lib.account_usage(h, a).get("windows", []):
                if lib.window_span(name) in ("weekly", "monthly"):
                    at = time.localtime(round(reset / 60) * 60 + 30) if reset else None
                    times.add(f"{at.tm_hour:02}:{at.tm_min:02}:30" if at else "00:00:30")
    return ("[Unit]\nDescription=agentmux usage as each account's day begins\n\n[Timer]\n"
            + "".join(f"OnCalendar=*-*-* {t}\n" for t in sorted(times or {"00:00:30"}))
            + "Persistent=true\n\n[Install]\nWantedBy=timers.target\n")


def usage_units():
    """Write the timer's units where they've changed, systemd reloaded for them; True if any had.
    Never from a sandbox (lib.NS): the units are the real agentmux's."""
    if lib.NS:
        return False
    os.makedirs(UNITS, exist_ok=True)
    changed = False
    for unit, text in (("agentmux-usage.service", USAGE_SERVICE), ("agentmux-usage.timer", usage_timer())):
        path = os.path.join(UNITS, unit)
        try:
            if open(path).read() == text:
                continue
        except OSError:
            pass
        with open(path, "w") as f:
            f.write(text)
        changed = True
    if changed:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    return changed



def usage(args):
    """agentmux usage <h> [account] | all | enable."""
    if args[:1] == ["enable"]:   # install.sh runs this on every dotsync: systemd is reloaded only for new units
        if usage_units() or subprocess.run(["systemctl", "--user", "is-enabled", "-q", "agentmux-usage.timer"]).returncode:
            subprocess.run(["systemctl", "--user", "enable", "--now", "agentmux-usage.timer"], check=True,
                           capture_output=True)
        return print("agentmux: every account's usage read as its day begins")
    if args[:1] == ["all"]:   # all at once: one slow answer doesn't hold up the others
        from concurrent.futures import ThreadPoolExecutor
        installed = {k for k, _ in lib.installed_harnesses()}
        keys = [(h, a) for h in lib.ACCOUNT_AGENTS if h in installed for a in lib.accounts(h)]
        with ThreadPoolExecutor(max(len(keys), 1)) as pool:
            list(pool.map(lambda k: lib.account_usage(*k, live=True), keys))
        if usage_units():   # a reset's time of day moved (a new week, an account added): the timer follows
            subprocess.run(["systemctl", "--user", "restart", "agentmux-usage.timer"], capture_output=True)
        return poke()
    refresh_usage(args[0], args[1] if len(args) > 1 else "main")


def account(args):
    """agentmux account [add|use|switch …]: the logins of an agent that can have several (lib.accounts)."""
    sub, rest = (args[0], args[1:]) if args else ("list", [])
    # from a key in agentmux (run-shell on its server): on its status line; typed in a shell: printed
    from_key = not sys.stdout.isatty() and os.path.basename(os.environ.get("TMUX", "").split(",")[0]) == lib.SOCK_APP
    say = msg if from_key else print
    if sub == "list":
        for h in lib.ACCOUNT_AGENTS:
            default = lib.default_account(h)
            say(f"{h}: " + ", ".join(a + (f" ({lib.account_label(h, a)})" if lib.account_label(h, a) != a else "")
                                    + "*" * (a == default) for a in lib.accounts(h)))
    elif sub == "add" and rest:
        h = rest[1] if len(rest) > 1 else "claude"
        a, err = lib.new_account(h, rest[0])
        say(err or f"{rest[0]} added (as {a}): agentmux account default {a} {h}, then a new thread: log in there")
    elif sub == "login" and rest:   # in a terminal: the Accounts panel's Log in page
        import signal   # closed early (Back): the login goes with it
        for sig in (signal.SIGTERM, signal.SIGHUP):
            signal.signal(sig, lambda *_: sys.exit(1))
        wait = "--no-wait" not in rest   # the panel says how it went itself
        rest = [r for r in rest if r != "--no-wait"]
        h = rest[1] if len(rest) > 1 else "claude"
        if rest[0] not in lib.accounts(h):
            sys.exit(f"No account {rest[0]} for {h}")
        lib.ensure_account(h, rest[0])
        print(f"\n  Logging in {lib.HARNESSES[h][0]} account {lib.account_label(h, rest[0])}\n")
        argv, env = lib.login_command(h, rest[0])
        ok = subprocess.run(argv, env=dict(os.environ, **env)).returncode == 0
        if h == "agy":
            lib.agy_who(rest[0], ask=True)
        who = lib.account_login(h, rest[0]).get("email")
        done = f"Logged in as {who}" if ok and who else "Not logged in"
        poke()
        if wait:
            input(f"\n  {done}. Enter closes this window. ")
    elif sub == "remove" and rest:
        h = rest[1] if len(rest) > 1 else "claude"
        if rest[0] not in lib.accounts(h):
            return say(f"No account {rest[0]} for {h}")
        shown = lib.account_label(h, rest[0])
        err = lib.remove_account(h, rest[0])
        say(err or f"{shown} removed: gone from every PC, logged out on this one")
        poke()
    elif sub == "name" and len(rest) >= 2:
        h = rest[2] if len(rest) > 2 else "claude"
        if rest[0] not in lib.accounts(h):
            return say(f"No account {rest[0]} for {h}")
        lib.set_account_label(h, rest[0], rest[1])
        say(f"{rest[0]} is shown as {lib.account_label(h, rest[0])}")
        where()
        poke()
    elif sub == "default" and rest:
        h = rest[1] if len(rest) > 1 else "claude"
        if rest[0] not in lib.accounts(h):
            return say(f"No account {rest[0]} for {h}")
        lib.set_default_account(h, rest[0])
        say(f"{lib.account_label(h, rest[0])} is the default: new {lib.HARNESSES[h][0]} threads start on it")
        poke()
    elif sub == "pick":
        s = lib.load_state()
        popup("account", s.get("threads", {}).get(s.get("project", ""), ""))
    elif sub == "switch":
        s = lib.load_state()
        name = rest[0] if rest else s.get("threads", {}).get(s.get("project", ""), "")
        t = next((t for t in lib.threads() if t["name"] == name and t["harness"]), None)
        if not t:
            return say("No agent thread shown")
        names = lib.accounts(t["harness"])
        if len(names) < 2:
            return say(f"{lib.HARNESSES.get(t['harness'], (t['harness'],))[0]} has one account · agentmux account add <name> adds one")
        cur = t["account"] or "main"
        to = rest[1] if len(rest) > 1 else names[(names.index(cur) + 1) % len(names) if cur in names else 0]
        err = lib.set_account(name, to)
        if err:
            return say(err)
        where()
        poke()
        say(f"{name} goes on on {lib.account_label(t['harness'], to)}")
    else:
        sys.exit(__doc__)


# The column is two panes: the shown terminal (a client of the terms session) and, at its right, the
# list of its terminals (termlist.py), as in VS Code's terminal panel. Its width (state "terms") is the
# two together; the list keeps its own (state "termlist", in columns).
def list_width():
    """The terminal list's width: its icons only while collapsed (state "termlist_collapsed"), else
    the remembered width."""
    return COLLAPSED if lib.load_state().get("termlist_collapsed") else widths()["termlist"]


def collapse_list(how):
    """The list's ‹ / › button: collapse it to its icons, or expand it back to its remembered width
    (one wide enough for the names). Kept for every project and the next time the column opens."""
    lst = pane("termlist")
    collapsed = how == "collapse"
    lib.update_state(termlist_collapsed=collapsed)   # first: save-widths (the resize hook) reads it
    width = widths()["termlist"]
    if not collapsed and width < ICONS_ONLY:   # it was dragged down to the icons: the default width
        width = WIDTHS["termlist"]
    if lst:
        lib.app("resize-pane", "-t", lst, "-x", str(COLLAPSED if collapsed else width))


def termlist_cmd(project):
    return f"exec python3 {HERE}/termlist.py {shlex.quote(project)}"


def column_lock():
    """Held while the column is opened or closed: two at once (a key and a project switch) each saw no
    column and split one, and the first, its @p_terms overwritten, stayed on screen for good."""
    import fcntl
    os.makedirs(lib.RUN, exist_ok=True)
    lock = open(os.path.join(lib.RUN, "terms.lock"), "w")
    fcntl.flock(lock, fcntl.LOCK_EX)
    return lock   # used in a with: closing the file releases the lock


def stray_terms():
    """Terminals or terminal-list panes that no role points at (left by a race like the one above)."""
    keep = {pane("terms"), pane("termlist")}
    rc, out = lib.app("list-panes", "-a", "-F", "#{pane_id}\t#{@label}")
    return [pid for pid, _, label in (line.partition("\t") for line in out.splitlines())
            if (label.startswith("Terminals · ") or label == "Terminal list") and pid not in keep]


def open_terms(project):
    """The terminals column (the project's terminals session and their list), at its remembered width."""
    with column_lock():
        for p in stray_terms():
            lib.app("kill-pane", "-t", p)
        return _open_terms(project)


def _open_terms(project):
    col = pane("terms")
    if col is None:   # its share of the whole window, in columns (a % would be of the middle pane)
        total = int(lib.app("display-message", "-p", "-t", pane("main"), "#{window_width}")[1] or 0)
        cols = max(int(total * widths()["terms"]), 20 + list_width())
        rc, col = lib.app("split-window", "-h", "-d", "-t", pane("main"), "-l", str(cols),
                          "-P", "-F", "#{pane_id}", nested(lib.terms_session(project), hint=False))
        set_opt("@p_terms", col)
        lib.app("set-option", "-p", "-t", col, "@label", f"Terminals · {lib.project_name(project)}")
    if pane("termlist") is None:
        rc, lst = lib.app("split-window", "-h", "-d", "-t", col, "-l", str(list_width()),
                          "-P", "-F", "#{pane_id}", termlist_cmd(project))
        set_opt("@p_termlist", lst)
        lib.app("set-option", "-p", "-t", lst, "@label", "Terminal list")
    return col


def respawn_terms(project):
    """The column shows project's terminals (after a project switch, a reload)."""
    session = lib.terms_session(project)
    if not swap_client("terms", session):
        lib.app("respawn-pane", "-k", "-t", pane("terms"), nested(session, hint=False))
    lib.app("set-option", "-p", "-t", pane("terms"), "@label", f"Terminals · {lib.project_name(project)}")
    if pane("termlist"):
        lib.app("respawn-pane", "-k", "-t", pane("termlist"), termlist_cmd(project))
    else:
        open_terms(project)


def close_terms_column():
    """Hide the column (both its panes); the shells keep running."""
    if opt("@max") == "terms":   # its own window goes with it
        set_opt("@max", "")
    with column_lock():
        save_widths()
        # all its panes in one tmux command: one redraw, and the thread is resized once, not twice
        panes = list(filter(None, (pane("terms"), pane("termlist")))) + stray_terms()
        kill = [a for p in panes for a in (";", "kill-pane", "-t", p)][1:]
        if kill:
            lib.app(*kill)


def terms_closed(project):
    """The list saw the project's last terminal end: the column goes (if that's still the project shown)."""
    set_terms_shown(project, False)
    if lib.load_state().get("project") == project:
        close_terms_column()
    mark_closed()


def show_terms(project):
    """The column shown (opened if it's hidden) and focused; returns its pane."""
    if pane("terms") is None:
        set_terms_shown(project, True)
        open_terms(project)
        mark_closed()
    col = pane("terms")
    lib.app("select-pane", "-t", col)
    return col


def term():
    """A new terminal: a window of its own, full height, in the project folder (the first one comes with
    the session)."""
    project = lib.load_state().get("project")
    if not project:
        return msg("Open a project first (Ctrl+Alt+O)")
    fresh = not terms_alive(project)
    show_terms(project)
    if not fresh:
        lib.agents("new-window", "-t", f"={lib.terms_session(project)}:", "-c", project)


def split_term(target=None):
    """A terminal split in two, stacked (the column is narrow), the new one in the same folder: the
    given pane (a row's split button in the list), else the shown one. The splits share the height
    evenly."""
    project = lib.load_state().get("project")
    if not (project and terms_alive(project)):
        return term()   # nothing to split yet
    show_terms(project)
    if target:   # that terminal's window is shown first
        lib.agents("select-window", "-t", target)
    target = target or f"={lib.terms_session(project)}:"
    lib.agents("split-window", "-v", "-t", target, "-c", "#{pane_current_path}")
    lib.agents("select-layout", "-t", target, "even-vertical")


RUN_MARK = "▶ "   # a terminal agentmux run made: its window's name, shown in the terminal list


def run_windows(project):
    """{name: pane id} of the project's ▶ terminals (none if its terminals session isn't there)."""
    if not terms_alive(project):
        return {}
    rc, out = lib.agents("list-windows", "-t", f"={lib.session_base(project)}{lib.SEP}terms",
                         "-F", "#{window_name}\t#{pane_id}")
    return {n[len(RUN_MARK):]: p for n, p in (l.split("\t", 1) for l in out.splitlines() if "\t" in l)
            if n.startswith(RUN_MARK)} if rc == 0 else {}


def run_command(project, name, command):
    """projects up: the command in a terminal of its own, typed into a shell (so it can be stopped and run
    again there), then agentmux on the project with its terminals shown (when agentmux is open)."""
    project = os.path.abspath(os.path.expanduser(project))
    if name in run_windows(project):
        return
    session = lib.terms_session(project)
    rc, pid = lib.agents("new-window", "-d", "-t", f"={session}:", "-n", RUN_MARK + name, "-c", project,
                         "-P", "-F", "#{pane_id}")
    if rc == 0:
        lib.agents("send-keys", "-t", pid, command, "Enter")
    set_terms_shown(project, True)
    if pane("main") is not None:
        switch_project(project)


def stop_command(project, name=None):
    """projects down: Ctrl+C to the ▶ terminals (or the one named), each closed once its shell is back at
    its prompt (5 s at most, then closed anyway)."""
    project = os.path.abspath(os.path.expanduser(project))
    panes = {n: p for n, p in run_windows(project).items() if name in (None, n)}
    for p in panes.values():
        lib.agents("send-keys", "-t", p, "C-c")
    deadline = time.time() + 5
    while panes and time.time() < deadline:
        time.sleep(0.25)
        for n, p in list(panes.items()):
            rc, cmd = lib.agents("display-message", "-p", "-t", p, "#{pane_current_command}")
            if rc != 0 or cmd in ("fish", "bash", "zsh", "sh"):
                lib.agents("kill-pane", "-t", p)
                del panes[n]
    for p in panes.values():
        lib.agents("kill-pane", "-t", p)


def next_term(step):
    """The next (step 1) or previous (-1) terminal, round again."""
    project = lib.load_state().get("project")
    if not (project and terms_alive(project)):
        return msg("No terminal open (+ terminal: Ctrl+Alt+T)")
    show_terms(project)
    lib.agents("next-window" if step > 0 else "previous-window", "-t", f"={lib.terms_session(project)}")


def project_threads():
    """(the current project's threads in the Threads list's order, the one shown)."""
    s = lib.load_state()
    project = s.get("project")
    mine = [t["name"] for t in lib.threads() if t["project"] == project and lib.runs_agent(t)]
    return mine, s.get("threads", {}).get(project)


def go_project(path):
    """Switch project from the keyboard with Projects focused: the focus stays there (showing the project's
    thread moves it to the thread), so the next key press goes on through the projects."""
    switch_project(path)
    if pane("projects"):
        lib.app("select-pane", "-t", pane("projects"))


def next_thread(step):
    """The next (step 1) or previous (-1) thread of the project, round again; with Projects focused,
    the next / previous project instead."""
    if focused_role() == "projects":
        items, current, go, none = lib.projects(), lib.load_state().get("project"), go_project, "No projects open"
    else:
        (items, current), go, none = project_threads(), show, "No threads here (new thread: Ctrl+Alt+N)"
    if not items:
        return msg(none)
    i = items.index(current) if current in items else -step if step > 0 else 0
    go(items[(i + step) % len(items)])


def nth_thread(n):
    """The project's nth thread (1 = the first in the Threads list); with Projects focused, the nth project."""
    if focused_role() == "projects":
        items, go, what = lib.projects(), go_project, "project"
    else:
        items, go, what = project_threads()[0], show, "thread"
    if 1 <= n <= len(items):
        go(items[n - 1])
    else:
        msg(f"No {what} {n}: there are {len(items)}")


def set_hidden(role, closed):
    s = lib.load_state()
    h = set(s.get("hidden", []))
    (h.add if closed else h.discard)(role)
    s["hidden"] = sorted(h)
    lib.save_state(s)
    mark_closed()


def toggle(role):
    """Ctrl+Alt+1/2/3 or a panel's ×: close it (its width is kept), or bring it back, focused. Closing the
    terminals column only hides it: the shells keep running."""
    if opt("@max"):
        unmaximize()
    p = pane(role)
    project = lib.load_state().get("project")
    if p:
        if role == "terms":
            set_terms_shown(project, False)
            close_terms_column()
        else:
            save_widths()
            set_hidden(role, True)
            lib.app("kill-pane", "-t", p)
        mark_closed()
        for other in ("projects", "agents"):   # the freed columns go to the thread, not to the other sidebar
            if pane(other):
                lib.app("resize-pane", "-t", pane(other), "-x", str(side_width(other)))
        focus("main")
        return
    if role == "terms":
        if project:
            set_terms_shown(project, True)
            open_terms(project)
            mark_closed()
    else:
        set_hidden(role, False)
        ensure_layout()
    if pane(role):   # brought back to be used: it takes the focus
        lib.app("select-pane", "-t", pane(role))


def close_term(target=None):
    """A terminal of the column: the given pane (a row's × in the list), else the focused one; one half
    of a split, else the whole terminal. The last one closes the column."""
    project = lib.load_state().get("project")
    if not (project and pane("terms")):
        return msg("No terminal open (+ terminal: Ctrl+Alt+T)")
    target = target or f"={lib.terms_session(project)}:"
    out = lib.agents("display-message", "-p", "-t", target, "#{session_windows} #{window_panes} #{window_id}")[1].split()
    tabs, panes, window = (int(out[0]), int(out[1]), out[2]) if len(out) == 3 else (0, 0, "")
    if tabs <= 1 and panes <= 1:
        set_terms_shown(project, False)   # the last one: the column closes with it
    lib.agents("kill-pane", "-t", target)
    if panes > 2:   # the splits left share the height again
        lib.agents("select-layout", "-t", window, "even-vertical")


def move(step):
    """Alt+Shift+↑↓ (remappable): with a sidebar focused, its selected row moves (state "move", then a
    poke: the sidebar knows what's selected); else the shown thread moves in the Threads list."""
    role = focused_role()
    if role in ("projects", "agents"):
        lib.update_state(move={"role": role, "step": step})
        return poke()
    items, current = project_threads()
    if current not in items:
        return msg("No thread to move")
    lib.move_item("thread_order", items, current, items.index(current) + step,
                  keep={t["name"] for t in lib.threads()})
    poke()


def close_thread():
    """Ctrl+Alt+X (remappable): close what's selected in the focused sidebar, else the shown thread.
    The sidebar asks under that row, with its Close / Cancel buttons (state "ask", then a poke); with
    Threads closed, tmux asks instead."""
    s = lib.load_state()
    focused = lib.app("display-message", "-p", "#{pane_id}")[1]
    role = next((r for r in ("projects", "agents") if pane(r) and pane(r) == focused), None)
    if role:
        ask = {"role": role}
    else:
        name = s.get("threads", {}).get(s.get("project", ""))
        if not name:
            return msg("No thread to close")
        if pane("agents") is None:
            lib.app("confirm-before", "-p", f"Close thread {name}? Its agent is ended. (y/n)",
                    f"run-shell -b {shlex.quote(f'{SELF} kill-thread {shlex.quote(name)}')}")
            return
        role, ask = "agents", {"role": "agents", "thread": name}
    lib.update_state(ask=ask)
    lib.app("select-pane", "-t", pane(role))   # the y / n go to the sidebar that asks
    poke()


def kill_thread(name):
    lib.forget_thread(name)   # closed on purpose: not resumed next time
    clear_notices(name)
    lib.agents("kill-session", "-t", f"={name}")
    project = lib.load_state().get("project")
    if project:
        switch_project(project)


def in_kitty(name):
    """True if a kitty outside agentmux shows this thread (the one beside VS Code): ending the thread
    would close that kitty too. agentmux's own views are clients inside tmux (tmux-256color)."""
    _, out = lib.agents("list-clients", "-t", f"={name}", "-F", "#{client_termname}")
    return any(t.startswith("xterm-kitty") for t in out.split())


def close_project(path):
    """Its threads and terminals end (not one a VS Code kitty is showing), it leaves the Projects list,
    and if it was the current project agentmux moves to the next open one."""
    path = os.path.abspath(os.path.expanduser(path))
    kept = 0
    for t in lib.threads():
        if t["project"] != path:
            continue
        if t["kind"] == "agent" and in_kitty(t["name"]):
            kept += 1
            continue
        lib.agents("kill-session", "-t", f"={t['name']}")
        clear_notices(t["name"])
    s = lib.load_state()
    s["projects"] = [p for p in s.get("projects", []) if p != path]
    s.get("threads", {}).pop(path, None)
    s.get("project_marks", {}).pop(path, None)
    current = s.get("project") == path
    if current:
        s["project"] = ""
    lib.save_state(s)
    if current:
        rest = [p for p in lib.projects() if p != path]
        if rest:
            switch_project(rest[0])
        elif pane("main"):
            lib.app("respawn-pane", "-k", "-t", pane("main"), idle_cmd())
            where()
    poke()
    name = lib.project_name(path)
    msg(f"Closed {name}" + (f" · {kept} thread{'s' * (kept > 1)} kept: open in VS Code" if kept else ""))


# ---- maximize: one panel takes the whole width (Ctrl+Alt+Z), again puts the layout back ------------
# Projects, Threads and the thread are zoomed (tmux resize-pane -Z). The terminals column is two panes,
# the terminal and its list, that go together: they move to a window of their own ("max") and back.
# Option @max: the maximized role, or "". While it's set no width is remembered (save_widths).
def focused_role():
    current = lib.app("display-message", "-p", "#{pane_id}")[1]
    role = next((r for r in ("projects", "agents", "main", "terms", "termlist") if pane(r) == current), None)
    return "terms" if role == "termlist" else role


def maximize(role=None):
    """Maximize role's panel (the focused one by default), or put the layout back if one is."""
    if opt("@max"):
        unmaximize()
        return
    role = role or focused_role()
    if not role or pane(role) is None:
        return
    set_opt("@max", role)   # first: the resizes that follow mustn't be remembered as widths
    if role == "terms":
        col, lst = pane("terms"), pane("termlist")
        lib.app("break-pane", "-d", "-s", col, "-n", "max")
        if lst:
            lib.app("join-pane", "-h", "-d", "-s", lst, "-t", col, "-l", str(list_width()))
        lib.app("select-window", "-t", col)
    else:
        lib.app("resize-pane", "-Z", "-t", pane(role))
    lib.app("select-pane", "-t", pane(role))
    lib.app("refresh-client", "-S")


def unmaximize():
    """The maximized panel back in the layout, at its remembered width."""
    role = opt("@max")
    if role == "terms" and pane("terms") and pane("main"):
        col, lst = pane("terms"), pane("termlist")
        total = int(lib.app("display-message", "-p", "-t", pane("main"), "#{window_width}")[1] or 0)
        cols = max(int(total * widths()["terms"]), 20 + list_width())
        lib.app("join-pane", "-h", "-d", "-s", col, "-t", pane("main"), "-l", str(cols))
        if lst:
            lib.app("join-pane", "-h", "-d", "-s", lst, "-t", col, "-l", str(list_width()))
        lib.app("select-window", "-t", pane("main"))
        lib.app("select-pane", "-t", col)
    elif role and pane("main"):
        if lib.app("display-message", "-p", "-t", pane("main"), "#{window_zoomed_flag}")[1] == "1":
            lib.app("resize-pane", "-Z", "-t", pane("main"))
    set_opt("@max", "")
    lib.app("refresh-client", "-S")


def focus(role):
    """Focus a part; a closed one (Projects, Threads, the terminals) is brought back first, and a
    maximized other one goes back into the layout."""
    if opt("@max") and opt("@max") != role:
        unmaximize()
    if pane(role) is None and role != "main":
        toggle(role)
    p = pane(role)
    if p:
        lib.app("select-pane", "-t", p)


def first_run():
    """client-attached, while no projects folder is set: open the picker (it asks for the folder)."""
    lib.app("set-hook", "-u", "-t", SESSION, "client-attached")
    if lib.projects_root() is None:
        popup("project")


def popup(kind, *args):
    """A picker (project / harness / account) as a GTK popup over agentmux, the look of every panel
    (blurred backdrop, border); it runs `agentmux project …` / `new-thread …` / `account …` itself
    when you choose."""
    subprocess.Popen([os.path.join(PANELS, "agentpickgui.py"), kind, *args],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def msg(text):
    lib.app("display-message", "-d", "3000", text)


def click(rng):
    {"term": term, "close-term": lambda: close_term(), "thread": new_thread, "open": lambda: popup("project"), "help": help_line,
     "settings": settings, "show-projects": lambda: toggle("projects"), "show-agents": lambda: toggle("agents"),
     "show-terms": lambda: toggle("terms")}.get(rng, lambda: None)()


def still_running():
    """What quitting would cut short: agents at work or waiting on you, and terminals running a
    program (not just their shell). Threads open in a VS Code kitty aren't ended, so not listed."""
    shown = lib.load_state().get("threads", {}).get(lib.load_state().get("project", ""))
    out = []
    for t in lib.threads():
        mine = t["attached"] - (1 if t["name"] == shown else 0)   # viewers besides agentmux's own
        if t["kind"] != "terms" and lib.runs_agent(t) and mine <= 0 and lib.state_of(t) in ("working", "needs"):
            label = lib.HARNESSES.get(t["harness"], (t["harness"] or "agent",))[0]
            out.append(f"{label} in {lib.project_name(t['project'])} is {'working' if lib.state_of(t) == 'working' else 'waiting on you'}")
    rc, panes = lib.agents("list-panes", "-a", "-F", "#{session_name}\t#{pane_current_command}")
    for line in panes.splitlines() if rc == 0 else []:
        name, _, cmd = line.partition("\t")
        if name.endswith(lib.SEP + "terms") and cmd not in lib.SHELLS:
            out.append(f"{cmd} running in {name.rsplit(lib.SEP, 1)[0]}'s terminals")
    return out


def quit_agentmux(args):
    """Ctrl+Alt+Q: asks (a popup saying what's still running), then quit_now in its own session: it
    ends the server this key runs in."""
    if "--now" in args:
        return quit_now()
    if "--yes" not in args:   # the popup (agentpickgui.py quit) runs `agentmux quit --yes` on Quit
        subprocess.Popen([os.path.join(PANELS, "agentpickgui.py"), "quit",
                          *still_running()], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return
    subprocess.Popen([SELF, "quit", "--now"], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def quit_now():
    """The workspace server first: its sidebars stop watching (so the agents ending aren't taken for
    agents that quit, which would forget their conversations) and its window closes. Then, on the
    agents server, every terminals session and every thread nobody else is viewing; what a VS Code
    kitty shows stays. Nothing is forgotten: restore() brings the threads back next time."""
    lib.app("kill-server")
    lib.bar_update([])   # its bar icon goes with it
    time.sleep(0.5)   # its nested clients detach
    for t in lib.threads():
        if t["kind"] == "terms" or t["attached"] == 0:
            lib.agents("kill-session", "-t", f"={t['name']}")
    if not lib.threads():   # nothing left that a VS Code kitty shows: the server too
        lib.agents("kill-server")
    else:
        lib.set_restored(False)


def reload():
    """Ctrl+Alt+R: refresh agentmux in place. Both tmux configs are read again and every pane of the
    workspace is started again: the sidebars, the home screen, and the clients that show the thread
    and the terminals. Those are only views: the agents and shells run on the agents server and
    carry on untouched."""
    lib.app("source-file", f"{lib.TMUX_CONF}/app.conf")
    lib.agents("source-file", f"{lib.TMUX_CONF}/agents.conf")
    apply_keys()
    ensure_layout()
    for role in ("projects", "agents"):
        if pane(role):
            lib.app("respawn-pane", "-k", "-t", pane(role), f"exec python3 {HERE}/sidebar.py {role}")
            lib.app("resize-pane", "-t", pane(role), "-x", str(side_width(role)))   # within MIN and MAX
    s = lib.load_state()
    project = s.get("project", "")
    thread = s.get("threads", {}).get(project)
    if thread and any(t["name"] == thread for t in lib.threads()):
        show(thread, fresh=True)
    elif pane("main"):
        lib.app("respawn-pane", "-k", "-t", pane("main"), idle_cmd())
    if pane("terms") and project:
        respawn_terms(project)
    mark_closed()
    where()
    msg("agentmux reloaded")


# ---- notifications: an agent finished, or needs you ---------------------------------------------
def thread_of_hook():
    """The agentmux thread this hook runs in (Claude Code passes its environment on), or None for a
    Claude Code that isn't running in an agentmux thread."""
    sock = os.environ.get("TMUX", "").split(",")[0]
    if os.path.basename(sock) != lib.SOCK_AGENTS or not os.environ.get("TMUX_PANE"):
        return None
    rc, name = lib.agents("display-message", "-p", "-t", os.environ["TMUX_PANE"], "#{session_name}")
    return name if rc == 0 and name and not name.startswith("_") else None


def watching(name):
    """True if you're looking at that thread right now: agentmux focused and showing it, or the kitty
    beside VS Code that shows it focused."""
    rc, out = lib.run(["hyprctl", "activewindow", "-j"])
    try:
        win = json.loads(out) if rc == 0 else {}
    except ValueError:
        win = {}
    if win.get("class") == "agentmux":
        s = lib.load_state()
        return s.get("threads", {}).get(s.get("project", "")) == name
    if win.get("class") == APP[0]:   # the thread the app shows is its action's state
        rc, out = lib.run(["busctl", "--user", "--json=short", "call", *APP, "Describe", "s", "thread"])
        try:
            return rc == 0 and json.loads(out)["data"][0][2][0]["data"] == name
        except (ValueError, KeyError, IndexError, TypeError):
            return False
    if str(win.get("class", "")).startswith("code-term-"):
        _, pids = lib.agents("list-clients", "-t", f"={name}", "-F", "#{client_pid}")
        for pid in pids.split():
            try:
                if int(open(f"/proc/{pid}/stat").read().split(")")[1].split()[1]) == win.get("pid"):
                    return True   # that tmux client's parent is the focused kitty
            except (OSError, IndexError, ValueError):
                pass
    return False


def send_notification(name, kind, project, harness, title="", note="", said=None):
    """A desktop notification for thread name (kind: needs / done / error / exited; what it says: notices.py);
    clicking it (or its Open button) shows that thread. Detached, so the hook returns at once. A sandbox only logs
    it (lib.NS). said: what it answered, or a function that finds it."""
    import notices
    if lib.NS:
        print("notification: %s: %s" % notices.words(name, kind, project, harness, title, note, said() if callable(said) else said or ""),
              file=sys.stderr)
        return
    if os.fork():
        return
    os.setsid()
    if os.fork():
        os._exit(0)
    urgent = kind in ("needs", "error")
    try:
        said = said() if callable(said) else said or ""
    except Exception:
        said = ""
    summary, body = notices.words(name, kind, project, harness, title, note, said)
    pic = notices.picture(project, harness)
    look = ["-h", f"string:image-path:{pic}"] if pic else []
    # urgent (needs you, an error): stays until you act on it, (critical ones have no timeout in swaync), and goes
    # once it's no longer true (clear_notices: its id, printed first by -p, is kept for that). Its category carries
    # the thread to the notifications panel (scripts/notifications.py)
    p = subprocess.Popen(["notify-send", "-p", "-a", "agentmux", "-c", f"agentmux.{name}", "-u", "critical" if urgent else "normal",
                          *(["-t", "0"] if urgent else []), *look, "-A", "default=Open",
                          *(["-A", "open=Open"] if urgent else []),
                          *(["-A", "restart=Restart"] if kind == "exited" else []), "--", summary, body],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    nid = p.stdout.readline().strip()
    if urgent and nid.isdigit():
        _notice_ids(name, add=nid)
    try:
        __import__("voice").add(name, kind, project, harness, title)
    except Exception:   # (the notification is there to read)
        pass
    out = p.stdout.read()
    p.wait()
    if urgent and nid.isdigit():
        _notice_ids(name, drop=nid)
    if out.strip() == "restart":   # an agent that quit: again, on its conversation
        subprocess.run([SELF, "restart", name], capture_output=True)
    if out.strip() in ("default", "open", "restart"):
        bring_up(name)
    os._exit(0)


def voice_cmd(args):
    """agentmux voice [on|off|test|stop|panel]"""
    import voice
    if args[:1] == ["panel"]:
        return subprocess.Popen([os.path.join(PANELS, "voicegui.py")], start_new_session=True, stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) and None
    if args[:1] == ["stop"]:
        return voice.hush()
    if not voice.installed():
        sys.exit("The voice isn't installed on this PC: run ~/dotfiles/setup/setup-dev.sh")
    if args[:1] == ["test"]:
        return voice.add("", "test")
    if args and args[0] not in ("on", "off"):
        sys.exit("agentmux voice [on|off|test|stop|panel]")
    settings = lib.load_settings()
    if args:
        settings["options"]["voice"] = args[0] == "on"
        lib.save_settings(settings)
    print("on" if settings["options"]["voice"] else "off")


APP = ("agentmux.app", "/agentmux/app", "org.gtk.Actions")   # the agentmux app's own actions (agentsgui.py)


def windows():
    """agentmux's windows, the last used first: [(class, address)] of the app's and the tmux one's."""
    rc, out = lib.run(["hyprctl", "clients", "-j"])
    try:
        found = [c for c in json.loads(out) if c.get("class") in ("agentmux", "agentmux.app")] if rc == 0 else []
    except ValueError:
        found = []
    return [(c["class"], c["address"]) for c in sorted(found, key=lambda c: c.get("focusHistoryID", 99))]


def bring_up(name):
    """Thread name in the agentmux you use: the app or the tmux one, whichever had the focus last (neither open: the
    tmux one is started; a thread only the app has opens there)."""
    cls, address = next(iter(windows()), ("", ""))
    if cls == "agentmux.app":
        r = subprocess.run(["busctl", "--user", "call", *APP, "Activate", "sava{sv}", "thread", "1", "s", name, "0"],
                           capture_output=True)
        if r.returncode == 0:
            subprocess.run(["hyprctl", "dispatch", f'hl.dsp.focus({{ window = "address:{address}" }})'], capture_output=True)
            return
    subprocess.run([SELF, "show", name], capture_output=True)
    raise_agentmux()


def raise_agentmux():
    """agentmux's window to the front (its workspace shown), started if it isn't running."""
    subprocess.run([os.path.expanduser("~/.config/hypr/scripts/focus-or-launch.sh"), "agentmux", "kitty",
                    "--config", os.path.expanduser("~/.config/kitty/agentmux.conf"), "--class", "agentmux",
                    "-e", SELF], capture_output=True)


NOTICES = os.path.join(lib.RUN, "notices")   # <thread>: ids of its urgent notifications still showing


def _notice_ids(name, add=None, drop=None):
    """The ids of thread name's urgent notifications on screen; add / drop one."""
    import fcntl
    os.makedirs(NOTICES, exist_ok=True)
    path = os.path.join(NOTICES, name)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            ids = open(path).read().split()
        except OSError:
            ids = []
        if add and add not in ids:
            ids.append(add)
        if drop in ids:
            ids.remove(drop)
        if add or drop:
            with open(path, "w") as f:
                f.write("\n".join(ids))
    return ids


def clear_notices(name):
    """Thread name no longer needs you (you opened it, answered, or it ended): its "needs your input"
    / error notifications go away instead of waiting on screen."""
    __import__("notices").asking(name, None, None)
    __import__("voice").forget(name)
    for nid in _notice_ids(name):
        subprocess.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                        "org.freedesktop.Notifications", "CloseNotification", "u", nid], capture_output=True)
        _notice_ids(name, drop=nid)


# What each agent's hooks report, as (state, note): state working / needs / done / error, or None to
# ignore the event. One entry point for all of them: agentmux notify --from <harness>, with the hook's
# JSON on stdin. Installed by `agentmux hooks`. opencode has none to offer (its 2.x plugins get no
# session or permission events): the sidebars read its screen instead.
def hook_event(src, event, data):
    if src in ("claude", "codex"):   # subagents: counted while they run (subagents())
        if event == "SubagentStart":
            return "sub+", data.get("agent_id") or ""
        if event == "SubagentStop":
            return "sub-", data.get("agent_id") or ""
        if event == "SessionStart":   # a (re)started agent has none running
            return "sub0", ""
    if src == "claude":
        if event in ("UserPromptSubmit", "PostToolUse"):   # PostToolUse: a permission prompt was answered
            return "working", ""
        if event == "Notification":
            kind, message = data.get("notification_type", ""), data.get("message", "")
            if kind in ("permission_prompt", "elicitation_dialog", "elicitation_url_dialog", "agent_needs_input") \
                    or (not kind and "permission" in message.lower()):
                return "needs", message or "Needs your input"
            return None, ""   # idle_prompt (the finish already said so), auth_success, …
        if event == "Stop":
            return "done", ""
        if event == "StopFailure":
            return "error", data.get("error") or data.get("message") or "Stopped with an error"
    elif src == "codex":
        if event in ("UserPromptSubmit", "PreToolUse"):
            return "working", ""
        if event == "PermissionRequest":
            return "needs", f"Permission: {data.get('tool_name') or 'run a command'}"
        if event == "Stop":
            return "done", ""
    elif src == "agy":
        if event == "PreInvocation":
            return "working", ""
        if event == "Stop":   # terminationReason: NO_TOOL_CALL, MAX_STEPS_EXCEEDED, ERROR …
            if "error" in str(data.get("terminationReason", "")).lower() or data.get("error"):
                return "error", str(data.get("error") or "Stopped with an error")
            # not fully idle: background work goes on, it's done when a later Stop says so
            return ("done", "") if data.get("fullyIdle", True) else ("background", "")
    return None, ""


# A notification of each kind is sent once per occurrence, by whoever notices first: a hook, or a
# sidebar reading the screen. The marks live in the state (lib.mark_finished with these keys) and are
# cleared once the thread moves on (sidebar.parse_threads).
NOTICE_KEY = {"needs": "asked", "done": "told_done", "error": "errored", "exited": "exited"}


def notice(name, kind, note=""):
    """Notify about thread name (kind: needs / done / error / exited), unless already notified for this
    occurrence, or you're looking at it."""
    if not lib.option(f"notify-{kind}") or not lib.mark_finished([name], True, key=NOTICE_KEY[kind]) \
            or watching(name):
        return
    t = next((t for t in lib.threads() if t["name"] == name), None)
    if not t:
        return
    if kind == "done":
        sub = lib.read_state().get("subthreads", {}).get(name) or {}
        if sub.get("report") or sub.get("reported", 0) > time.time() - 30:
            return   # a subthread's finished task goes to the thread that asked for it, not to you
        if not lib.option("notify-done-quick"):   # only turns that took a while (when it's known)
            at = lib.agents("display-message", "-p", "-t", f"={name}:", "#{@turn_at}")[1]
            if at.isdigit() and time.time() - int(at) < 60:
                return
    # what it said, so you can tell whether to look now
    send_notification(name, kind, t["project"], t["harness"], lib.thread_title(t), note,
                      (lambda: lib.reply_snippet(name)) if kind == "done" else None)


def notify(args):
    """A harness hook: record the thread's state for the sidebars (tmux option @agent_state on its
    session; they read it through their subscription) and notify when it needs you, finished or
    failed. Silent outside an agentmux thread (a Claude Code started elsewhere, this one)."""
    src = args[args.index("--from") + 1] if "--from" in args else "claude"
    rest = [a for a in args if not a.startswith("--") and a != src]
    try:
        data = json.loads(sys.stdin.read() or "{}") if not sys.stdin.isatty() else {}
    except ValueError:
        data = {}
    event = rest[0] if rest else data.get("hook_event_name", "")
    name = thread_of_hook()
    if not name:
        return
    if event == "PostToolUse" and \
            lib.agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}")[1] == "working":
        return   # one per tool call: mid-turn nothing changes (only after a permission prompt it does)
    sid = str(data.get("session_id") or data.get("sessionId") or data.get("conversationId") or "")
    if src in lib.RESUME_ARGS and re.fullmatch(r"[A-Za-z0-9-]{8,80}", sid):   # the thread's conversation
        project, harness, account, folder = (lib.agents("display-message", "-p", "-t", f"={name}:",
                                                        "#{@project}\t#{@harness}\t#{@account}\t#{session_path}")[1]
                                             .split("\t") + ["", "", ""])[:4]
        beside = harness == src == "codex" and lib.codex_side(sid, (lib.load_state().get("sessions", {}).get(name) or {}).get("id"))
        if beside:
            return   # a side chat (/side) says so: the thread is still its main conversation
        if project and harness == src and beside is not None:   # and the folder it runs in, if not the project's (Claude files it there)
            lib.remember_session(name, project, harness, sid, account,
                                 cwd=folder if folder and folder.rstrip("/") != project.rstrip("/") else "")
    state, note = hook_event(src, event, data)
    if not state:
        return
    if state.startswith("sub"):
        left = subagents(name, state, note)
        said = lib.agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}")[1]
        if state == "sub-" and left == 0 and said == "background":   # the turn ended earlier: done now
            lib.agents("set-option", "-t", f"={name}:", "@agent_state", "done")
            lib.mark_finished([name], True)
            notice(name, "done")
        return
    if state == "done" and subagents(name) > 0:
        state = "background"   # the turn ended but subagents still run: not done yet
    if state in ("done", "error", "background"):   # its tokens, read before the sidebars redraw for the state
        count_tokens()
    if state == "working":
        start_checkpoint(name)
        if lib.agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}")[1] != "working":
            lib.agents("set-option", "-t", f"={name}:", "@turn_at", str(int(time.time())))   # its turn's start
        if lib.marks(name).get("settle") or lib.marks(name).get("shelve"):   # working again: back in the list
            lib.set_mark(name, settle=None, shelve=None)
    lib.agents("set-option", "-t", f"={name}:", "@agent_state", state)
    if state in ("working", "done", "background"):   # it moved on: "needs your input" / an error is old news
        clear_notices(name)
    if state == "background":
        return
    if state == "working":   # a new turn: earlier notices may be sent again when it gets there
        for key in ("asked", "finished", "told_done", "errored"):
            lib.mark_finished([name], False, key=key)
    else:
        if state == "done":
            lib.mark_finished([name], True)   # the sidebars show it "done" until it's looked at
            if lib.queued(name):   # your next queued message, once it's back at its prompt
                subprocess.Popen(["sh", "-c", 'sleep 1; exec "$0" queue send "$1"', SELF, name], start_new_session=True,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        notice(name, state, note)
        if state in ("done", "error"):   # a subthread that owes its parent a reply: sent (once)
            try:
                reported(lib.report(name, note if state == "error" else ""))
            except Exception:
                log_error()
        if state in ("done", "error"):   # a turn used some of its account's limit (or hit it): the bar
            harness, account = lib.agents("display-message", "-p", "-t", f"={name}:",
                                          "#{@harness}\t#{@account}")[1].partition("\t")[::2]
            if harness in lib.ACCOUNT_AGENTS:
                subprocess.Popen([SELF, "usage", harness, account or "main"], start_new_session=True,
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def log_error():
    """The exception being handled, into errors.log (as term.log_error, without importing a terminal UI)."""
    import traceback
    with contextlib.suppress(OSError):
        os.makedirs(lib.CACHE, exist_ok=True)
        with open(f"{lib.CACHE}/errors.log", "a") as f:
            f.write(time.strftime("%F %T ") + traceback.format_exc() + "\n")


def start_checkpoint(name):
    """A turn starts (the thread wasn't working before): its folder's checkpoint, made by a detached
    `agentmux checkpoint` so the hook returns at once. Prints nothing: what a UserPromptSubmit hook
    prints goes into Claude's context. Any trouble here is only logged, never the hook's."""
    try:
        if lib.agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}")[1] == "working" \
                or not lib.wants_checkpoints(name):
            return
        subprocess.Popen([SELF, "checkpoint", name], start_new_session=True, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        log_error()


def queue_cmd(args):
    """agentmux queue [thread]: the queue popup for the thread (the shown one); queue add <thread> <text>:
    queue a message (sent at once if the thread is idle); queue send <thread>: its next one, if it's idle."""
    s = lib.load_state()
    shown = s.get("threads", {}).get(s.get("project", ""), "")
    if args[:1] == ["add"] and len(args) >= 3:
        lib.set_queue(args[1], lib.queued(args[1]) + [" ".join(args[2:])])
        return send_queued(args[1])
    if args[:1] == ["send"] and len(args) >= 2:
        return send_queued(args[1])
    if args[:1] == ["now"] and len(args) >= 2:
        sys.exit(0 if queue_now(args[1], int(args[2]) if len(args) > 2 else None) else 1)
    if args[:1] == ["back"] and len(args) >= 2:
        said, why = lib.take_waiting(args[1])
        print(json.dumps({"messages": said, "why": why}))
        poke()
        return
    if args[:1] == ["wait"] and len(args) >= 2:   # its first message, held up by a dialog: in once it's gone
        end = time.time() + QUEUE_WAIT
        while lib.queued(args[1]) and time.time() < end and lib.agents("has-session", "-t", f"={args[1]}")[0] == 0:
            send_queued(args[1])
            time.sleep(1.5)
        return
    name = args[0] if args else shown
    if not name:
        return msg("No thread shown: open one first")
    popup("queue", name)


QUEUE_WAIT = 180   # how long a subthread's first message waits for a dialog to be answered (s)


def queue_now(name, n=None):
    """The queue's message n typed in though the thread works (n None: what Claude Code itself still holds). False: a
    dialog is open there, and the message stays in the queue."""
    t = next((t for t in lib.threads() if t["name"] == name), None)
    if not t:
        return False
    if n is not None:
        items = lib.queued(name)
        if not 0 <= n < len(items):
            return False
        text = items.pop(n)
        lib.set_queue(name, items)   # (off it first: the turn may end meanwhile, and it would go twice)
        if not lib.type_message(name, text):
            left = lib.queued(name)
            lib.set_queue(name, left[:n] + [text] + left[n:])
            return False
        poke()
        time.sleep(0.4)   # (it's in Claude Code's own queue then)
    return lib.send_waiting(name) if t["harness"] == "claude" and lib.state_of(t) == "working" else True


def send_queued(name):
    """The thread's next queued message typed in, if it's idle: not while it works, asks you something,
    stopped on an error, or isn't an agent."""
    t = next((t for t in lib.threads() if t["name"] == name), None)
    if not t or lib.state_of(t) not in lib.RESTS or not lib.queued(name) or lib.shows_dialog(name):
        return
    text = lib.queue_pop(name)
    if text:
        import hint
        lib.type_message(name, text if lib.parent_of(name) else hint.with_note(name, t["harness"], text, lib.BIN if lib.NS else "agentmux"))
        poke()


# ---- subthreads: run by an agent in its thread (the hint hook tells it how), or by you -------------
AGENT_WORDS = {"claude": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy", "opencode": "opencode"}


def read_prompt(arg):
    """A task's text: a file (left where it is: the agent may want it) or - for stdin."""
    try:
        text = sys.stdin.read() if arg == "-" else open(os.path.expanduser(arg)).read()
    except OSError as e:
        sys.exit(f"agentmux: can't read the prompt: {e}")
    if not text.strip():
        sys.exit("agentmux: the prompt is empty")
    return text


def spawn_cmd(args):
    """agentmux spawn <agent> <prompt file | -> [--worktree]: a subthread of the thread it runs in."""
    rest = [a for a in args if a != "--worktree"]
    if len(rest) != 2 or rest[0].lower() not in AGENT_WORDS:
        sys.exit("usage: agentmux spawn <claude|codex|agy|opencode> <prompt file | -> [--worktree]")
    parent = thread_of_hook()
    if not parent:
        sys.exit("agentmux spawn: run it from inside an agentmux thread")
    harness = AGENT_WORDS[rest[0].lower()]
    name, err = lib.spawn(parent, harness, read_prompt(rest[1]), "--worktree" in args)
    if err:
        sys.exit(f"agentmux spawn: {err}")
    poke()
    num = name.rsplit(lib.SEP, 1)[-1]
    print(f"Opened subthread #{num} ({harness}). Its reply will be sent to you when it finishes: "
          f"don't wait or poll for it. More work for it later: agentmux tell {num} <prompt file>")


def tell_cmd(args):
    """agentmux tell <n> <prompt file | ->: more work for a subthread of this thread, reported back
    when done. Only when it's at its prompt: one task at a time, each reported once."""
    if len(args) != 2:
        sys.exit("usage: agentmux tell <subthread number> <prompt file | ->")
    parent = thread_of_hook()
    if not parent:
        sys.exit("agentmux tell: run it from inside an agentmux thread")
    child = args[0] if lib.SEP in args[0] else parent.rsplit(lib.SEP, 1)[0] + lib.SEP + args[0].lstrip("#")
    s, ts = lib.load_state(), lib.threads()
    if child not in lib.subthreads_of(parent, s, ts):
        sys.exit(f"agentmux tell: #{args[0]} isn't one of your subthreads (agentmux spawn starts one)")
    if s["subthreads"][child].get("report"):
        sys.exit(f"agentmux tell: #{args[0]} is still on your last task: its reply comes when it's done")
    t = next(t for t in ts if t["name"] == child)
    if lib.state_of(t) not in lib.RESTS:
        sys.exit(f"agentmux tell: #{args[0]} is busy ({lib.state_of(t)}): ask the user")
    why = lib.sub_refusal(parent, s, ts)
    if why:
        sys.exit(f"agentmux tell: {why}")
    text = read_prompt(args[1])
    if not lib.type_message(child, text):
        sys.exit(f"agentmux tell: #{args[0]} shows a dialog: ask the user to answer it first")
    lib.owe_reply(parent, child)
    poke()
    print(f"Sent to subthread #{args[0]}: its reply will be sent to you when it finishes.")


def result_cmd(args):
    """agentmux result <n>: where a subthread's last reported reply is."""
    parent = thread_of_hook() or ""
    child = args[0] if args and lib.SEP in args[0] else parent.rsplit(lib.SEP, 1)[0] + lib.SEP + (args or ["?"])[0].lstrip("#")
    path = f"{lib.REPLIES}/{child}.md"
    print(path if os.path.exists(path) else f"no reply from {child} yet")


def read_cmd(args):
    """agentmux read <n> [how many | all]: another thread of the project, if you named it to this one (across.py)."""
    import across
    given = args[args.index("--pass") + 1:][:1] if "--pass" in args else None
    if given is not None:   # (which thread asks, where no terminal can say)
        at = args.index("--pass")
        args, reader = args[:at] + args[at + 2:], across.holder((given or [""])[0])
    else:
        reader = thread_of_hook()
    if not reader:
        sys.exit("agentmux read: that pass isn't any open thread's" if given else "agentmux read: run it from inside an agentmux thread")
    text, why = across.read(reader, args, given is not None)
    if why:
        sys.exit(f"agentmux read: {why}")
    print(text)


def edited_cmd(args):
    """agentmux edited <thread> [conversation] [position]: for agentmuxd, as a turn ends."""
    import across
    print(json.dumps(across.edited(args[0], args[1] if len(args) > 2 else "", int(args[2]) if len(args) > 2 else None)))


def prompts_cmd(args):
    """agentmux prompts <folder> [--said]: which thread's which prompt changed what isn't committed in each file, for the app's files
    column (--said: with the start of its words)."""
    import prompts
    if not args:
        return print("usage: agentmux prompts <folder> [--said]")
    folder = os.path.abspath(args[0])
    made = prompts.of_project(folder)
    who = prompts.uncommitted(folder, made)
    if "--said" in args:
        said = {(p["no"], p["n"], p["ts"]): p["text"][:300] for p in made}
        who = {f: [*w, said.get(tuple(w), "")] for f, w in who.items()}
    print(json.dumps(who))


def reported(parent):
    """A report was queued for parent: typed in once it's at its prompt (now, if it is)."""
    if parent:
        subprocess.Popen(["sh", "-c", 'sleep 1; exec "$0" queue send "$1"', SELF, parent], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---- getting around: what needs you, an agent that quit, a thread's own name --------------------------
ATTENTION = {"needs": 0, "error": 1, "done": 2}   # the order Ctrl+Alt+U goes through them


def waiting_threads():
    """[(state, thread)] of every project's threads that need you, failed or finished unseen: the most
    urgent first, then the one waiting longest."""
    s = lib.read_state()
    finished = set(s.get("finished", []))
    out = []
    for t in lib.threads():
        if not lib.runs_agent(t):
            continue
        st = lib.state_of(t)
        st = "done" if st in lib.RESTS and t["name"] in finished else st
        if st in ATTENTION:
            out.append((ATTENTION[st], t["activity"], st, t))
    return [(st, t) for _, _, st, t in sorted(out, key=lambda x: x[:2])]


def attention(args):
    """agentmux attention [--raise]: the next thread that needs you, failed or finished, in any project
    (again: the one after it). --raise: agentmux's window to the front too (the bar's click)."""
    if "--raise" in args:
        raise_agentmux()
        for _ in range(30):   # just started: its panes come up first
            if pane("main") is not None:
                break
            time.sleep(0.1)
    names = [t["name"] for _, t in waiting_threads()]
    if not names:
        return msg("Nothing waiting for you")
    s = lib.read_state()
    now = s.get("threads", {}).get(s.get("project", ""))
    show(names[(names.index(now) + 1) % len(names)] if now in names else names[0])


def restart(args):
    """agentmux restart [thread] (the shown one): an agent that quit, started again in its thread on its
    last conversation, account and folder. Only when the thread is back at a plain shell."""
    s = lib.read_state()
    name = args[0] if args else s.get("threads", {}).get(s.get("project", ""), "")
    t = next((t for t in lib.threads() if t["name"] == name), None)
    if not t or not t["harness"]:
        return msg("No agent thread to restart")
    if lib.state_of(t) != "shell":
        return msg(f"#{name.rsplit(lib.SEP, 1)[-1]}: its agent is still running")
    lib.restart_agent(t, t["account"] if t["account"] in lib.accounts(t["harness"]) else lib.default_account(t["harness"]))
    poke()
    msg(f"#{name.rsplit(lib.SEP, 1)[-1]}: {lib.HARNESSES.get(t['harness'], (t['harness'],))[0]} started again")


def rename(args):
    """agentmux rename [thread] [name…]: the thread's own name (no name given: the naming popup; an empty
    one: back to the agent's title)."""
    s = lib.read_state()
    name = args[0] if args else s.get("threads", {}).get(s.get("project", ""), "")
    if not name:
        return msg("No thread shown: open one first")
    if len(args) < 2:
        return popup("rename", name)
    lib.set_thread_name(name, " ".join(args[1:]))
    poke()


def note(args):
    """agentmux note [thread] [text…]: your note on the thread, under its name in Threads (no text: the note
    popup; an empty one: no note)."""
    s = lib.read_state()
    name = args[0] if args else s.get("threads", {}).get(s.get("project", ""), "")
    if not name:
        return msg("No thread shown: open one first")
    if len(args) < 2:
        return popup("note", name)
    lib.set_note(name, " ".join(args[1:]))
    poke()


def details(args):
    """agentmux details [thread] [--term|--gtk]: the thread in numbers (prompts, context, tokens, cost, time,
    files, commits): a window in the Modern style, a page over agentmux in the Terminal one."""
    s = lib.read_state()
    rest = [a for a in args if not a.startswith("--")]
    name = rest[0] if rest else s.get("threads", {}).get(s.get("project", ""), "")
    if not name:
        return msg("No thread shown: open one first")
    try:
        import themelib
        terminal = themelib.style() == themelib.TERMINAL
    except ImportError:
        terminal = True
    term_view = "--term" in args or ("--gtk" not in args and terminal)
    if not term_view:
        return subprocess.Popen([os.path.join(PANELS, "threadgui.py"), name], start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    client = (lib.app("list-clients", "-t", SESSION, "-F", "#{client_name}")[1].split() or [""])[0]
    if not client:   # agentmux isn't on a screen: the window, which needs none
        return subprocess.Popen([os.path.join(PANELS, "threadgui.py"), name], start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    env = [f"AGENTMUX_NS={lib.NS}"] + ([f"AGENTMUX_BIN={lib.BIN}"] if lib.NS else [])
    lib.app("display-popup", "-c", client, "-E", "-w", "84%", "-h", "88%", "-b", "single", "-S", "fg=" + recolor("#3b4261"),
            *[x for e in env for x in ("-e", e)],
            f"exec {shlex.quote(sys.executable)} {shlex.quote(os.path.join(HERE, 'details.py'))} {shlex.quote(name)}")


def copy_reply(args):
    """agentmux copy-reply [thread] (the shown one): its agent's last answer to the clipboard (y in Threads)."""
    s = lib.read_state()
    name = args[0] if args else s.get("threads", {}).get(s.get("project", ""), "")
    rec = s.get("sessions", {}).get(name)
    text = lib.last_reply(rec.get("harness", ""), rec) if rec else ""
    if not text:
        return msg("No answer of its agent's found to copy")
    subprocess.run(["wl-copy"], input=text, text=True)
    msg(f"Copied its last answer ({len(text.split())} words)")


def tidy_candidates(project):
    """The project's threads that are done with: settled, or idle and finished. Never one that works,
    needs you, is pinned or still owes a reply."""
    s = lib.read_state()
    finished, subs = set(s.get("finished", [])), s.get("subthreads", {})
    out = []
    for t in lib.threads():
        if t["project"] != project or not lib.runs_agent(t) or lib.state_of(t) not in lib.RESTS:
            continue
        m = lib.marks(t["name"], s)
        if m.get("pin") or (subs.get(t["name"]) or {}).get("report"):
            continue
        if m.get("settle") or t["name"] in finished:
            out.append(t["name"])
    return out


def close_done(args):
    """agentmux close-done [--yes]: close the shown project's settled and finished threads at once (X in
    Threads; asks first). Each goes to the archive, as a closed thread does: reopen it from home."""
    project = lib.read_state().get("project", "")
    names = tidy_candidates(project)
    if not names:
        return msg("No settled or finished threads to close")
    if "--yes" not in args:
        n = len(names)
        lib.app("confirm-before", "-p", f"Close {n} settled / finished thread{'s' * (n != 1)}? Their conversations are kept. (y/n)",
                f"run-shell -b {shlex.quote(f'{SELF} close-done --yes')}")
        return
    for name in names:
        lib.forget_thread(name)
        clear_notices(name)
        lib.agents("kill-session", "-t", f"={name}")
    switch_project(project)
    msg(f"Closed {len(names)} thread{'s' * (len(names) != 1)}: reopen them from the home screen")


def ask_hook():
    """Claude Code's PermissionRequest / PreToolUse (AskUserQuestion) hook: the agentmux app answers if a
    window is open (client.py); otherwise nothing is printed and Claude Code shows its own dialog."""
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return
    thread = thread_of_hook()
    if thread:
        out = __import__("client").hook_reply(event, thread)
        if out:
            print(out)


def chat_cmd(args):
    """agentmux chat <thread> [--follow]: the thread's conversation as agentmuxd sends it (a check by hand)."""
    import client, select
    c = client.Conn()
    c.send({"op": "watch", "thread": args[0]})
    def show(item):
        text = item.get("text") or item.get("name", "") + " " + json.dumps(item.get("input", {}))[:80]
        print(f"{item['kind']:>9}  {' '.join(text.split())[:110]}")
    while True:
        select.select([c.sock], [], [])
        lines = c.lines()
        if lines is None:
            return
        for m in lines:
            if m.get("ev") == "reset":
                for item in m["items"][-15:]:
                    show(item)
                print(f"  context {m['context']:,} · {m['model']}")
                if "--follow" not in args:
                    return
            elif m.get("ev") == "items":
                for op, item in m["ops"]:
                    show(item) if op == "add" else print(f"{'result':>9}  {item['name']}")


def mark(args):
    """agentmux mark pin|settle|shelve|snooze|wake [thread] (the shown one): pin / settle / shelve flip; snooze
    steps through 30 min, 2 h, tomorrow 9:00, awake."""
    what = args[0] if args else ""
    s = lib.load_state()
    name = args[1] if len(args) > 1 else s.get("threads", {}).get(s.get("project", ""), "")
    m = lib.marks(name, s)
    if not name or what not in ("pin", "settle", "shelve", "snooze", "wake"):
        return print(__doc__)
    if what == "pin":
        lib.set_mark(name, pin=not m.get("pin"), settle=None)
        say = "pinned" if not m.get("pin") else "unpinned"
    elif what == "settle":
        lib.set_mark(name, settle=not m.get("settle"), pin=None)
        say = "settled: done for now" if not m.get("settle") else "back in the list"
    elif what == "shelve":   # shelved by hand, or by age (auto-shelve): A unshelves either
        aged = len(args) > 2 and args[2] == "aged"   # the sidebar saw it shelved by its age
        if m.get("shelve") or aged:   # back in the list; one shelved by age counts its days again from now
            lib.set_mark(name, shelve=None, unshelved=int(time.time()))
            say = "back in the list"
        else:
            lib.set_mark(name, shelve=True, pin=None, unshelved=None)
            say = "archived: folded at the bottom, still open"
    else:
        step = -1 if what == "wake" or not lib.snooze_until(name, s) else m.get("zstep", -1)
        step = 3 if what == "wake" else (step + 1) % 4
        until, words = lib.next_snooze()[step]
        lib.set_mark(name, snooze=until, zstep=step if until else None)
        say = f"snoozed for {words} (until {time.strftime('%a %H:%M', time.localtime(until))})" if until else "awake"
    poke()
    return say


def reopen(sid):
    """A closed thread's conversation back as a thread (the home screen's Closed): in its project, on
    its account, in its worktree if it had one and that's still there."""
    item = lib.unarchive(sid)
    if not item:
        return msg("Not among the closed threads any more")
    cwd = item.get("worktree") or item.get("cwd")
    if cwd and not os.path.isdir(cwd):
        return msg(f"Its folder is gone ({item.get('branch') or cwd}): the conversation lived there")
    name = lib.new_thread(item["project"], item["harness"], session=item["id"], account=item.get("account", "main"),
                          cwd=cwd or None, branch=item.get("branch", ""))
    lib.wait_started(name, item["harness"])
    show(name)
    msg(f"{name} reopened")


def diff_panel(args):
    """Ctrl+Alt+G: the Changes panel (agentdiffgui.py) on a thread (the shown one): what each prompt changed."""
    s = lib.load_state()
    name = args[0] if args else s.get("threads", {}).get(s.get("project", ""), "")
    if not name:
        return msg("No thread shown: open one first")
    subprocess.Popen([os.path.join(PANELS, "agentdiffgui.py"), name, *args[1:3]], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def checkpoints_cmd(args):
    """agentmux checkpoints on|off [dir] (the shown project by default) | <thread>: list them."""
    if args and args[0] in ("on", "off"):
        folder = os.path.abspath(os.path.expanduser(args[1])) if len(args) > 1 else lib.load_state().get("project")
        if folder:
            lib.set_checkpoints(folder, args[0] == "on")
            print(f"checkpoints {args[0]}: {folder}")
        return
    name = args[0] if args else lib.load_state().get("threads", {}).get(lib.load_state().get("project", ""), "")
    folder = lib.thread_dir(name)
    repos = lib.git_dirs(folder) if folder else []
    for repo in repos:
        for n, sha, t in lib.checkpoints(name, repo):
            print(n, sha[:10], time.strftime("%a %H:%M:%S", time.localtime(t)), *([os.path.basename(repo)] if len(repos) > 1 else []))


def count_tokens():
    """The turn's tokens into the usage db (local/lib/tokens/tokenlib.py: the Tokens panel, the sidebar's
    count per thread). Prints nothing, so the agent's context gets nothing from it."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tokens"))
    try:
        import tokenlib
    except ImportError:   # a PC where setup/install.sh hasn't linked it yet
        return
    tokenlib.after_turn()


def subagents(name, change="", agent_id=""):
    """The thread's running subagents (ids, in the state dir; a lock keeps hooks that run at the same
    time from losing one): change "sub+" / "sub-" / "sub0" (reset). Returns how many run; the count
    goes to the sidebars as the session's @subagents."""
    import fcntl
    path = os.path.join(os.path.dirname(lib.STATE), "subagents.json")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            running = json.load(open(path))
        except (OSError, ValueError):
            running = {}
        ids = running.get(name, [])
        if change == "sub+":
            ids.append(agent_id or f"anon-{len(ids)}")
        elif change == "sub-":
            if agent_id in ids:
                ids.remove(agent_id)
            elif ids:   # no id to match: one of them
                ids.pop()
        elif change == "sub0":
            ids = []
        if change:
            running[name] = ids
            if not ids:
                running.pop(name, None)
            _write_json(path, running)
            lib.agents("set-option", "-t", f"={name}:", "@subagents", str(len(ids)))
    return len(ids)


def notify_screen(name, kind):
    """A sidebar saw it on screen (a dialog that waits for you, or the agent quitting: then its
    conversation isn't reopened after a restart)."""
    if kind == "exited":
        lib.forget_session(name)
        clear_notices(name)
    notice(name, kind)


# ---- installing the hooks ------------------------------------------------------------------------
# an absolute path: agy runs hook commands without a shell, so a ~ would never be expanded
HOOK_CMD = os.path.expanduser("~/.local/bin/agentmux") + " notify --from {}"
ASK_CMD = os.path.expanduser("~/.local/bin/agentmux") + " ask"   # the agentmux app's cards: client.py
LIMITS_CMD = os.path.expanduser("~/.local/bin/agentmux") + " limits"   # Claude Code's status line: limits.py
HINT_CMD = os.path.expanduser("~/.local/bin/agentmux") + " hint --from {}"   # subthreads: hint.py


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump(data, f, indent=2)
        f.write("\n")


def _merge_hook_events(hooks, events, command, extra, marker="agentmux notify", matcher=""):
    """Claude / Codex style {"Event": [{"hooks": [{"type": "command", ...}]}]}: one entry per event that
    runs command (for the tools matcher names, if any), older agentmux entries (marker) replaced, everything
    else kept."""
    for event in events:
        entries = [e for e in hooks.get(event, [])
                   if not any(marker in (h.get("command") or "") for h in e.get("hooks", []))]
        entries.append({**({"matcher": matcher} if matcher else {}),
                        "hooks": [{"type": "command", "command": command, **extra}]})
        hooks[event] = entries
    return hooks


def _ask_hooks(hooks, command):
    """Claude Code's questions to the agentmux app (`agentmux ask`): waited for, as its answer is what they
    print. With no window open it returns at once and Claude Code shows its own dialog."""
    wait = {"timeout": 600}   # client.ASK_WAIT is a little less
    # (a plan is waited for a day, client.PLAN_WAIT; any other permission gives up by itself after ASK_WAIT)
    _merge_hook_events(hooks, ("PermissionRequest",), command, {"timeout": 86400}, marker="agentmux ask")
    return _merge_hook_events(hooks, ("PreToolUse",), command, wait, marker="agentmux ask", matcher="AskUserQuestion")


def install_hooks():
    """Each agent's own hooks call `agentmux notify --from <agent>`: Claude Code (~/.claude/settings.json),
    Codex (~/.codex/hooks.json), Antigravity (~/.gemini/config/hooks.json). Safe to run again: it merges,
    never replaces what's there. (opencode: no hooks; the sidebars read its screen.)"""
    if lib.NS:   # the hooks are the real agents': a sandbox never rewrites them
        sys.exit("agentmux hooks: not in a sandbox (AGENTMUX_NS)")
    home = os.path.expanduser("~")
    done = []
    claude = f"{home}/.claude/settings.json"
    try:
        s = json.load(open(claude))
    except (OSError, ValueError):
        s = {}
    s["hooks"] = _merge_hook_events(s.get("hooks", {}), ("UserPromptSubmit", "Notification", "Stop", "StopFailure",
                                                         "SubagentStart", "SubagentStop", "SessionStart", "PostToolUse"),
                                    HOOK_CMD.format("claude"), {"async": True, "timeout": 10})
    # the subthread hint: its own entry, not async (only a waited-for hook's output reaches the agent)
    s["hooks"] = _merge_hook_events(s["hooks"], ("UserPromptSubmit",), HINT_CMD.format("claude"), {"timeout": 5},
                                    marker="agentmux hint")
    s["hooks"] = _ask_hooks(s["hooks"], ASK_CMD)
    if not s.get("statusLine"):   # one of your own is left alone (its limits then aren't read)
        s["statusLine"] = {"type": "command", "command": LIMITS_CMD}
    _write_json(claude, s)
    done.append("Claude Code")

    codex = f"{home}/.codex/hooks.json"
    try:
        c = json.load(open(codex))
    except (OSError, ValueError):
        c = {}
    c["hooks"] = _merge_hook_events(c.get("hooks", {}), ("UserPromptSubmit", "PreToolUse", "PermissionRequest", "Stop",
                                                         "SubagentStart", "SubagentStop", "SessionStart"),
                                    HOOK_CMD.format("codex"), {"async": True, "timeout": 10})
    c["hooks"] = _merge_hook_events(c["hooks"], ("UserPromptSubmit",), HINT_CMD.format("codex"), {"timeout": 5},
                                    marker="agentmux hint")
    _write_json(codex, c)
    # Codex only runs hooks.json with its codex_hooks feature on ([features] in config.toml)
    toml = f"{home}/.codex/config.toml"
    try:
        lines = open(toml).read().splitlines()
    except OSError:
        lines = []
    if not any(l.strip().replace(" ", "") == "codex_hooks=true" for l in lines):
        lines = [l for l in lines if not l.strip().startswith("codex_hooks")]
        if "[features]" in (l.strip() for l in lines):
            lines.insert([l.strip() for l in lines].index("[features]") + 1, "codex_hooks = true")
        else:
            lines += ["", "[features]", "codex_hooks = true"]
        with open(toml, "w") as f:
            f.write("\n".join(lines).lstrip("\n") + "\n")
    done.append("Codex")

    agy = f"{home}/.gemini/config/hooks.json"
    try:
        g = json.load(open(agy))
    except (OSError, ValueError):
        g = {}
    # agy's payload doesn't name its event: each command passes it; and agy wants these flat (no
    # matcher groups: a malformed entry makes it ignore the whole file)
    run = lambda event: [{"type": "command", "command": HOOK_CMD.format("agy") + " " + event, "timeout": 10}]
    g.pop("zzprobe-flat", None)
    hint = [{"type": "command", "command": HINT_CMD.format("agy"), "timeout": 5}]   # prints injectSteps, or nothing
    g["agentmux"] = {"enabled": True, "PreInvocation": run("PreInvocation") + hint, "Stop": run("Stop")}
    _write_json(agy, g)
    done.append("Antigravity")

    print("agentmux hooks installed: " + ", ".join(done))
    install_browser()


# ---- the agents' browsers -----------------------------------------------------------------------
# every agent gets the "browser" MCP server (local/bin/browser-mcp: a throwaway headless Chrome per
# thread) to test the project it works on, and "my-chrome" (local/bin/my-chrome: your own Chrome, asking you first).
# Each through its own CLI where it has one (they write their configs themselves: ~/.claude.json is rewritten by
# every running Claude Code), opencode in its JSON.
BROWSER_CMD = os.path.expanduser("~/.local/bin/browser-mcp")
HUB_CMD = os.path.expanduser("~/.local/bin/mcp-hub")   # every other MCP server, from the MCP panel (local/lib/mcphub)
MY_CHROME_CMD = os.path.expanduser("~/.local/bin/my-chrome")


def my_chrome_installed():
    """The extension is in Chrome's policy (system/root-setup.sh): before that its tools would only cost tokens."""
    try:      # Desktop Companion, one extension for everything (local/lib/chrome)
        ext_id = open(os.path.expanduser("~/.local/share/downloads/chrome/id")).read().strip()
        return bool(ext_id) and ext_id in open("/etc/opt/chrome/policies/managed/downloads.json").read()
    except OSError:
        return False


def install_browser():
    """Register the browsers with Claude Code (main and every account: each has its own ~/.claude.json),
    Codex (its accounts share config.toml), agy and opencode. Safe to run again: only what's missing."""
    install_server("browser", BROWSER_CMD)
    if my_chrome_installed():
        install_server("my-chrome", MY_CHROME_CMD)
    install_server("hub", HUB_CMD)
    import shutil
    if shutil.which("codex"):   # Codex only looks again at a server whose tools changed with this on
        subprocess.run(["codex", "features", "enable", "mcp_tool_list_changed"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        conf = os.path.expanduser("~/.codex/config.toml")
        with open(conf) as f:
            text = f.read()
        if "suppress_unstable_features_warning" not in text:   # (or each start says that it isn't finished)
            with open(conf, "w") as f:
                f.write("suppress_unstable_features_warning = true\n" + text)


def install_server(name, command):
    import shutil
    done = []
    quiet = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if shutil.which("claude"):
        for account in lib.accounts("claude"):
            folder = lib.account_dir("claude", account)
            conf = os.path.expanduser("~/.claude.json") if account == "main" else f"{folder}/.claude.json"
            try:
                have = json.load(open(conf)).get("mcpServers", {}).get(name, {}).get("command")
            except (OSError, ValueError):
                have = None
            if have != command:
                env = dict(os.environ, **({"CLAUDE_CONFIG_DIR": folder} if account != "main" else {}))
                subprocess.run(["claude", "mcp", "remove", "--scope", "user", name], env=env, **quiet)
                subprocess.run(["claude", "mcp", "add", "--scope", "user", name, "--", command], env=env, **quiet)
        done.append("Claude Code")
    if shutil.which("codex"):
        try:
            have = f"[mcp_servers.{name}]" in open(os.path.expanduser("~/.codex/config.toml")).read()
        except OSError:
            have = False
        if not have:
            subprocess.run(["codex", "mcp", "add", name, "--", command], **quiet)
        done.append("Codex")
    if shutil.which("agy"):   # agy's add also updates
        subprocess.run(["agy", "mcp", "add", name, command], **quiet)
        done.append("Antigravity")
    oc = os.path.expanduser("~/.config/opencode/opencode.json")
    try:
        o = json.load(open(oc))
    except (OSError, ValueError):
        o = {"$schema": "https://opencode.ai/config.json"}
    o.setdefault("mcp", {})[name] = {"type": "local", "command": [command], "enabled": True}
    _write_json(oc, o)
    done.append("opencode")
    print(f"agentmux {name} added: " + ", ".join(done))


# ---- shortcuts, status bar, help: all from the settings (lib.load_settings) ---------------------
def apply_keys():
    """Bind the shortcuts the settings name (and unbind the ones bound before), and build the status
    bar's buttons and the help line from them: a remapped key shows right everywhere. Run on start,
    on reload and when the settings panel saves."""
    keys = lib.load_settings()["keys"]
    for old in (opt("@bound_keys") or "").split():
        lib.app("unbind", "-n", old)
    # agents: actions go to the agents server (root and copy-mode tables: a held selection is copy
    # mode there), where the thread's own pane is the current one
    for old in (lib.agents("show-option", "-gqv", "@bound_keys")[1] or "").split():
        lib.agents("unbind", "-n", old)
        lib.agents("unbind", "-T", "copy-mode", old)
    bound, bound_agents = [], []
    for aid, _, cmd, _ in lib.ACTIONS:
        key = keys.get(aid)
        if not key:
            continue
        if cmd.startswith("agents:"):
            run = ["run-shell", "-b", f"{SELF} {cmd[7:]} '#{{pane_id}}'"]
            lib.agents("bind", "-n", key, *run)
            lib.agents("bind", "-T", "copy-mode", key, *run)
            bound_agents.append(key)
            continue
        if cmd.startswith("tmux:"):
            lib.app("bind", "-n", key, *shlex.split(cmd[5:]))
        else:
            lib.app("bind", "-n", key, "run-shell", "-b", f"{SELF} {cmd}")
        bound.append(key)
    if lib.option("thread-numbers"):   # Ctrl+1 … Ctrl+9: the project's threads by their place in the list
        for n in range(1, 10):
            lib.app("bind", "-n", f"C-{n}", "run-shell", "-b", f"{SELF} thread {n}")
            bound.append(f"C-{n}")
    set_opt("@bound_keys", " ".join(bound))
    lib.agents("set-option", "-g", "@bound_keys", " ".join(bound_agents))
    lib.app("set-option", "-g", "status-right", status_right(keys))
    lib.app("refresh-client", "-S")


def status_right(keys):
    """The status bar's buttons, clickable (MouseDown1Status runs agentmux click <range>). When their
    keys share Ctrl+Alt it's said once: "Ctrl+Alt +  N thread · T terminal …"."""
    K, T, D, M = (recolor(c) for c in ("#[fg=#e0af68]", "#[fg=#a9b1d6]", "#[fg=#3b4261]", "#[fg=#565f89]"))
    buttons = [("thread", "new-thread", "thread"), ("term", "new-terminal", "terminal"),
               ("close-term", "close-terminal", "close terminal"), ("open", "open-project", "open project"),
               ("settings", "settings", "settings")]
    closed = [("projects", "toggle-projects", "projects"), ("agents", "toggle-threads", "threads"),
              ("terms", "toggle-terminals", "terminals")]
    labels = {aid: lib.key_label(keys[aid]) for _, aid, _ in buttons + closed if keys.get(aid)}
    common = "Ctrl+Alt+" if labels and all(l.startswith("Ctrl+Alt+") for l in labels.values()) else ""
    short = lambda aid: labels[aid][len(common):] if aid in labels else ""
    out = f"{M}Ctrl+Alt +  " if common else ""
    for role, aid, what in closed:
        out += (f"#{{?#{{@closed_{role}}},#[range=user|show-{role}]{M}▸ {K}{short(aid)} {M}{what}"
                f"#[norange]{D} · ,}}")
    out += f"{D} · ".join(f"#[range=user|{rng}]{K}{short(aid)} {T}{what}#[norange]" for rng, aid, what in buttons)
    return out + " "


def speak(pane_id):
    """The read-aloud key, in a thread (agents server): the selection held in that pane is read by
    Audio Cursor in the VS Code window of the thread's project; with nothing selected the key is
    VS Code's Alt+P (pause, resume, read again). Each VS Code window running Audio Cursor listens on
    $XDG_RUNTIME_DIR/audio-cursor/<pid>.sock and describes itself (folders, last focus) beside it."""
    import hashlib, socket
    # What was selected: tmux's own selection in the pane, or else what a program that does its own
    # mouse selection (Claude Code) copied - it lands in a tmux buffer through OSC 52. A buffer is
    # read once; pressed again the key is play / pause.
    selected = lib.agents("display-message", "-p", "-t", pane_id, "#{selection_present}")[1] == "1"
    if selected:
        lib.agents("send-keys", "-t", pane_id, "-X", "copy-pipe-no-clear")   # the selection -> top buffer
    request = {"action": "toggle"}
    newest = newest_buffer()
    spoken = lib.agents("show-option", "-gqv", "@spoken_buffer")[1]
    if newest and (selected or newest[0] != spoken):
        rc, text = lib.agents("show-buffer", "-b", newest[1])
        if rc == 0 and text.strip():
            request = {"action": "read", "text": text, "label": "agentmux"}
        lib.agents("set-option", "-g", "@spoken_buffer", newest[0])
    # opencode selects with the mouse itself and copies to the clipboard past tmux (no buffer): what it
    # copied since the last read is the selection. Only there, so a copy elsewhere doesn't turn a
    # Claude thread's play / pause into reading it.
    if request["action"] == "toggle" and lib.agents("display-message", "-p", "-t", pane_id, "#{@harness}")[1] == "opencode":
        try:
            clip = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, text=True, timeout=2).stdout
        except (OSError, subprocess.TimeoutExpired):
            clip = ""
        mark = hashlib.sha1(clip.encode()).hexdigest()   # hash() differs per process
        if clip.strip() and mark != lib.agents("show-option", "-gqv", "@spoken_clip")[1]:
            request = {"action": "read", "text": clip, "label": "agentmux"}
        lib.agents("set-option", "-g", "@spoken_clip", mark)
    project = lib.agents("display-message", "-p", "-t", pane_id, "#{@project}")[1] or \
        lib.agents("display-message", "-p", "-t", pane_id, "#{pane_current_path}")[1]
    window = audio_cursor_window(project)
    if not window:
        # no VS Code window open: Audio Cursor's standalone reader (bin/speak.js) reads it instead
        if request["action"] == "read":
            start_standalone_reader(request["text"])
        else:
            lib.agents("display-message", "-d", "3000", "Audio Cursor: select some text to read")
        return
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
            s.settimeout(5)
            s.connect(window["socket"])
            s.sendall((json.dumps(request) + "\n").encode())
            reply = json.loads(s.makefile().readline() or "{}")
    except (OSError, ValueError):
        reply = {"ok": False, "error": "VS Code did not answer"}
    if not reply.get("ok"):
        lib.agents("display-message", "-d", "3000", f"Audio Cursor: {reply.get('error', 'failed')}")


def newest_buffer():
    """(identity, name) of the agents server's newest paste buffer, or None. The identity is its
    name with its creation time: tmux reuses names once old buffers are dropped."""
    rc, out = lib.agents("list-buffers", "-F", "#{buffer_created}\t#{buffer_name}")
    rows = [line.split("\t", 1) for line in out.splitlines() if "\t" in line] if rc == 0 else []
    if not rows:
        return None
    num = lambda n: int("".join(c for c in n if c.isdigit()) or 0)   # buffer251 is newer than buffer250
    created, name = max(rows, key=lambda r: (int(r[0] or 0), num(r[1])))
    return f"{name}@{created}", name


def audio_cursor_window(project):
    """The VS Code window to read in: the one whose folder is the project (or holds it, or lies in
    it, the closest first), else the one focused last."""
    folder = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "audio-cursor")
    windows = []
    for name in os.listdir(folder) if os.path.isdir(folder) else []:
        if not name.endswith(".json"):
            continue
        try:
            w = json.load(open(os.path.join(folder, name)))
            os.kill(int(w["pid"]), 0)   # a window that has gone leaves its file behind
        except (OSError, ValueError, KeyError, TypeError):
            continue
        if os.path.exists(w.get("socket", "")):
            windows.append(w)
    if not windows:
        return None
    project = os.path.realpath(project) if project else ""

    def closeness(w):
        best = -1
        for f in w.get("folders", []):
            f = os.path.realpath(f)
            if f == project:
                best = max(best, 10 ** 6)
            elif project.startswith(f + os.sep):
                best = max(best, len(f))            # the project is inside this folder
            elif f.startswith(project + os.sep) and project:
                best = max(best, len(project) - 1)  # this folder is inside the project
        return best

    # the standalone reader only when no VS Code window is open
    return max(windows, key=lambda w: (not w.get("standalone"), closeness(w), w.get("focusedAt", 0)))


def start_standalone_reader(text):
    """Audio Cursor without VS Code: bin/speak.js of the newest installed extension, the text on its
    stdin. It stays up for a while after reading, so the key pauses, resumes and replays it."""
    import shutil
    import glob, re
    vkey = lambda p: [int(n) for n in re.findall(r"\d+", os.path.basename(p))]
    scripts = sorted(glob.glob(os.path.expanduser("~/.vscode*/extensions/prodigycorp.audio-cursor-*/bin/speak.js")),
                     key=lambda p: vkey(os.path.dirname(os.path.dirname(p))))
    node = shutil.which("node") or next(iter(sorted(glob.glob(
        os.path.expanduser("~/.local/share/mise/installs/node/*/bin/node")), reverse=True)), None)
    if not scripts or not node:
        lib.agents("display-message", "-d", "3000",
                   "Audio Cursor: install the VS Code extension (0.8.5 or later) and node to read aloud")
        return
    log = open(os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "audio-cursor-speak.log"), "a")
    proc = subprocess.Popen([node, scripts[-1]], stdin=subprocess.PIPE, stdout=log, stderr=log,
                            start_new_session=True)
    proc.stdin.write(text.encode())
    proc.stdin.close()


def paste(pane_id):
    """Ctrl+V in a Codex or agy thread (agents.conf): an image on the clipboard goes to the agent as its
    own Ctrl+V (Codex pastes images); text is pasted by tmux, bracketed like a terminal paste, since
    Codex reads Ctrl+V only as an image and agy not at all."""
    _, types = lib.run(["wl-paste", "--list-types"])
    kinds = types.split()
    if any(k.startswith("image/") for k in kinds) or not kinds:
        lib.agents("send-keys", "-t", pane_id, "C-v")
        return
    try:
        text = subprocess.run(["wl-paste", "-n"], capture_output=True, timeout=5).stdout
        subprocess.run(lib.AGENTS + ["load-buffer", "-b", f"agentmux-paste-{pane_id}", "-"], input=text, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return
    lib.agents("paste-buffer", "-p", "-d", "-b", f"agentmux-paste-{pane_id}", "-t", pane_id)


def help_line():
    keys = lib.load_settings()["keys"]
    lib.app("display-message", "-d", "10000", " · ".join(
        f"{lib.key_label(keys[aid])} {label.lower()}" for aid, label, _, _ in lib.ACTIONS if keys.get(aid))
        + " · drag borders to resize")


def focus_next():
    """The next part, left to right (Projects, Threads, the thread, terminals), wrapping around."""
    parts = [p for p in (pane(r) for r in ("projects", "agents", "main", "terms")) if p]
    if not parts:
        return
    if opt("@max"):
        unmaximize()
    current = lib.app("display-message", "-p", "#{pane_id}")[1]
    nxt = parts[(parts.index(current) + 1) % len(parts)] if current in parts else parts[0]
    lib.app("select-pane", "-t", nxt)


def settings():
    """The settings window (local/lib/panels/agentmuxgui.py, like System Settings); again closes it."""
    subprocess.Popen([os.path.join(PANELS, "agentmuxgui.py")], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def save_widths():
    """Remember the sidebar and column widths (after a drag, Ctrl+Alt+←→ or the window resizing). Not
    while a panel is maximized: those widths are the maximized ones. One at a time: a drag fires the
    hook at every step, and a run that finds another going leaves it a note to look once more when
    it's done, instead of all of them racing on state.json."""
    import fcntl
    os.makedirs(lib.RUN, exist_ok=True)
    again = os.path.join(lib.RUN, "save-widths.again")
    with open(os.path.join(lib.RUN, "save-widths.lock"), "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            open(again, "w").close()
            return
        while True:
            save_widths_once()
            try:
                os.remove(again)   # another step came meanwhile: the widths as they are now
            except FileNotFoundError:
                break


def save_widths_once():
    # every pane's width and the window's from one list-panes, the roles' pane ids from one
    # show-options: tmux runs this on every step of a drag or a window resize, and asking per pane
    # (pane(), size()) was some 60 tmux processes each time
    opts = dict(shlex.split(line)[:2] for line in lib.app("show-options", "-g")[1].splitlines()
                if line.startswith("@") and len(shlex.split(line)) >= 2)
    if opts.get("@max"):
        return
    now, total = {}, 0
    for line in lib.app("list-panes", "-a", "-F", "#{pane_id} #{pane_width} #{window_width}")[1].splitlines():
        pid, pw, ww = (line.split() + ["0", "0"])[:3]
        now[pid], total = int(pw), int(ww)
    pane = lambda role: opts.get(f"@p_{role}") if opts.get(f"@p_{role}") in now else None
    size = lambda p: now.get(p, 0) if p else 0
    s = lib.load_state()
    w = s.get("widths", {})
    # the terminal list squeezed below its icons (tmux takes a resize out of the rightmost pane, or a
    # drag went too far): back to its last width. That resize runs this again, with the right widths.
    if pane("termlist") and size(pane("termlist")) < MIN["termlist"]:
        lib.app("resize-pane", "-t", pane("termlist"), "-x", str(list_width()))
        return
    # A sidebar is its collapsed strip or between MIN and MAX wide: dragged narrower than MIN it
    # collapses (dragged MIN wide again it opens), wider than MAX it stops there. The list dragged
    # narrower than its names collapses, and the terminal keeps MIN_TERM.
    want = {}
    # Projects dragged wider takes its columns from Threads (the border they share): Threads gets its own
    # width back (from the thread's), rather than collapsing as if it had been dragged narrow itself
    was = lambda r: COLLAPSED if r in s.get("collapsed", []) else widths()[r]
    if pane("projects") and pane("agents") and size(pane("projects")) > was("projects") \
            and size(pane("agents")) < was("agents"):
        want["agents"] = was("agents")
    for role in ("projects", "agents"):
        width = size(pane(role))
        if role in want:
            continue
        if pane(role) and width < MIN[role] and width != COLLAPSED:
            if role not in s.get("collapsed", []):   # first: the resize below runs this again
                s["collapsed"] = sorted(set(s.get("collapsed", [])) | {role})
                lib.save_state(s)
            want[role] = COLLAPSED
            if role == "projects" and pane("agents"):   # as with its ‹: the columns go to the thread
                want["agents"] = was("agents")
        elif pane(role) and width > MAX[role]:
            want[role] = MAX[role]
    width = size(pane("termlist"))
    if pane("termlist") and width < ICONS_ONLY and width != COLLAPSED:
        s["termlist_collapsed"] = True
        lib.save_state(s)
        want["termlist"] = COLLAPSED
    if pane("terms") and size(pane("terms")) < MIN_TERM:
        want["terms"] = MIN_TERM
    want = {role: x for role, x in want.items() if size(pane(role)) != x}
    if want:
        for role, x in want.items():   # each resize runs this again, with the right widths
            lib.app("resize-pane", "-t", pane(role), "-x", str(x))
        return
    # collapsed, the list's width isn't one to remember; dragged open far enough for the names, it's
    # expanded again
    if s.get("termlist_collapsed") and size(pane("termlist")) >= ICONS_ONLY:
        s["termlist_collapsed"] = False
    # the same for a collapsed sidebar dragged open (its strip is narrower than MIN: never remembered)
    s["collapsed"] = [r for r in s.get("collapsed", []) if size(pane(r)) < MIN[r]]
    for role in ("projects", "agents", "terms", "termlist"):
        width = size(pane(role))
        if width >= MIN.get(role, 8):   # a pane that's gone (or squeezed to nothing) keeps its last width
            if role == "terms":   # the column: the terminal and its list, as a share of the window
                width += size(pane("termlist")) + 1 if pane("termlist") else 0
                width = round(width / total, 2) if total else 0
            if role != "termlist" or not s.get("termlist_collapsed"):
                w[role] = width
    s["widths"] = w
    lib.save_state(s)


def reap():
    """A viewer left (a VS Code kitty closed, agentmux moved on): threads nobody watches that are just
    an idle shell are closed, so they don't pile up. Running agents and terminals stay (agentmux shows
    them)."""
    for t in lib.threads():
        if t["kind"] == "agent" and t["attached"] == 0 and t["command"] in lib.SHELLS:
            lib.agents("kill-session", "-t", f"={t['name']}")


def idle():
    """The middle pane after its thread ended: back to the home screen."""
    os.execvp("python3", ["python3", f"{HERE}/home.py"])


def main(argv):
    if len(argv) == 1:
        import shutil
        if not shutil.which("tmux"):   # only here: every other command comes from tmux or a hook in it
            sys.exit("agentmux needs tmux: sudo pacman -S tmux")
        return attach()
    cmd, args = argv[1], argv[2:]
    pfile = args[args.index("--prompt-file") + 1:args.index("--prompt-file") + 2] if "--prompt-file" in args else []
    acct = args[args.index("--account") + 1:args.index("--account") + 2] if "--account" in args else []
    actions = {
        "project": lambda: switch_project(args[0]), "show": lambda: show(args[0]),
        "new-thread": lambda: new_thread(next((a for a in args if not a.startswith("--") and a not in pfile + acct), None),
                                         pfile[0] if pfile else None, acct[0] if acct else None, "--worktree" in args,
                                         "plan" if "--plan" in args else (args[args.index("--mode") + 1:] or [""])[0] if "--mode" in args else "",
                                         (args[args.index("--model") + 1:] or [""])[0] if "--model" in args else "",
                                         (args[args.index("--effort") + 1:] or [""])[0] if "--effort" in args else ""),
        "worktree-tidy": lambda: msg(lib.tidy_worktree(args[0]) or "worktree left as it is"),
        "open": lambda: popup("project"), "first-run": first_run, "new": new_from_desktop,
        "next-thread": lambda: next_thread(int(args[0]) if args else 1), "thread": lambda: nth_thread(int(args[0])),
        "move": lambda: move(int(args[0]) if args else 1),
        "term": term, "split-term": lambda: split_term(args[0] if args else None), "next-term": lambda: next_term(int(args[0]) if args else 1),
        "close-term": lambda: close_term(args[0] if args else None), "terms-closed": lambda: terms_closed(args[0]),
        "close-thread": close_thread, "collapse-list": lambda: collapse_list(args[0] if args else "collapse"),
        "collapse": lambda: collapse_side(args[0], args[1] if len(args) > 1 else "toggle"),
        "close-project": lambda: close_project(args[0]),
        "kill-thread": lambda: kill_thread(args[0]), "focus": lambda: focus(args[0]),
        "click": lambda: click(args[0] if args else ""), "save-widths": save_widths, "idle": idle, "reap": reap,
        "toggle": lambda: toggle(args[0]), "reload": reload, "restore": lambda: restore("--threads" not in args), "wake": lambda: lib.wake(args[0]), "quit": lambda: quit_agentmux(args), "maximize": lambda: maximize(args[0] if args else None),
        "notify": lambda: notify(args), "notify-screen": lambda: notify_screen(args[0], args[1]),
        "clear-notices": lambda: clear_notices(args[0]),
        "hooks": install_hooks, "apply-keys": apply_keys, "focus-next": focus_next, "settings": settings,
        "speak": lambda: speak(args[0]), "paste": lambda: paste(args[0]), "account": lambda: account(args),
        "usage": lambda: usage(args),
        "clean-old": lambda: __import__("oldthreads").clean("-n" in args),
        "run": lambda: run_command(args[0], args[1], " ".join(args[2:])),
        "stop-run": lambda: stop_command(args[0], args[1] if len(args) > 1 else None),
        "checkpoint": lambda: lib.checkpoint_folder(args[0], lib.wants_checkpoints(args[0])),
        "checkpoints": lambda: checkpoints_cmd(args),
        "diff": lambda: diff_panel(args),
        "queue": lambda: queue_cmd(args),
        "mark": lambda: msg(mark(args) or ""),
        "spawn": lambda: spawn_cmd(args),
        "attention": lambda: attention(args), "bring-up": lambda: bring_up(args[0]),
        "redraw": poke,
        "copy-reply": lambda: copy_reply(args),
        "voice": lambda: voice_cmd(args),
        "switch": lambda: popup("switch"),
        "close-done": lambda: close_done(args),   # a popup changed what the views show (a thread's name)
        "restart": lambda: restart(args),
        "rename": lambda: rename(args),
        "note": lambda: note(args),
        "details": lambda: details(args),
        "ask": ask_hook,
        "daemon": lambda: __import__("daemon").main(),
        "chat": lambda: chat_cmd(args),
        "hint": lambda: __import__("hint").main(argv),
        "tell": lambda: tell_cmd(args),
        "result": lambda: result_cmd(args),
        "read": lambda: read_cmd(args), "edited": lambda: edited_cmd(args), "prompts": lambda: prompts_cmd(args),
        "report": lambda: reported(lib.report(args[0])),
        "reopen": lambda: reopen(args[0]),
    }
    if cmd not in actions:
        sys.exit(__doc__)
    actions[cmd]()


if __name__ == "__main__":
    main(sys.argv)
