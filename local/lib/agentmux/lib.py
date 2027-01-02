#!/usr/bin/env python3
# lib.py — what agentmux's parts share: the two tmux servers, threads, projects, harnesses, the
# VS Code kittys (kitty-pair) and adopting an agent running in one of them.
#
# Two tmux servers:
#   agents    (tmux -L agents)    every thread is a session here: an agent (claude, opencode…) or a
#             project's terminals. The kitty beside a VS Code window attaches to one of them, and
#             agentmux attaches to the same one from its middle pane: two clients, one process.
#   agentmux  (tmux -L agentmux)  the workspace itself: projects pane, agents pane, the nested client
#             showing the thread, the terminals column. Only layout; nothing runs here for long.
import contextlib, copy, datetime, fcntl, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time

import limits

HOME = os.path.expanduser("~")
HOSTNAME = os.uname().nodename   # socket.gethostname(), without importing socket
CONF = f"{HOME}/.config/agentmux"
# AGENTMUX_NS=<name>: a sandbox beside the real agentmux, for working on agentmux while agents run in
# it: its own tmux servers (agents-<name>, agentmux-<name>), state, runtime and cache folders, tmux
# configs that call the launcher in AGENTMUX_BIN (not ~/.local/bin/agentmux, the live code), and no
# notifications or VS Code kittys. Unset (always, outside development): the real one, as before.
NS = re.sub(r"[^a-z0-9]", "", os.environ.get("AGENTMUX_NS", "").lower())
_NS = f"-{NS}" if NS else ""
BIN = (NS and os.environ.get("AGENTMUX_BIN")) or f"{HOME}/.local/bin/agentmux"
RUN = f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/agentmux{_NS}"
STATE = f"{os.environ.get('XDG_STATE_HOME', HOME + '/.local/state')}/agentmux{_NS}/state.json"
CACHE = f"{os.environ.get('XDG_CACHE_HOME', HOME + '/.cache')}/agentmux{_NS}"
SOCK_AGENTS, SOCK_APP = f"agents{_NS}", f"agentmux{_NS}"


def _tmux_conf():
    """Where the two tmux configs are read from: config/agentmux, or in a sandbox a copy of the
    AGENTMUX_CONF folder's (the worktree's) whose commands run AGENTMUX_BIN."""
    if not NS:
        return CONF
    src, out = os.environ.get("AGENTMUX_CONF", CONF), f"{RUN}/conf"
    os.makedirs(out, exist_ok=True)
    for name in ("app.conf", "agents.conf"):
        text = open(f"{src}/{name}").read().replace("~/.local/bin/agentmux", BIN)
        with contextlib.suppress(OSError), open(f"{out}/{name}", "w") as f:   # (it's there already when Codex's sandbox runs this)
            f.write(text)
    return out


TMUX_CONF = _tmux_conf()
AGENTS = ["tmux", "-L", SOCK_AGENTS, "-f", f"{TMUX_CONF}/agents.conf"]
APP = ["tmux", "-L", SOCK_APP, "-f", f"{TMUX_CONF}/app.conf"]
SEP = "·"              # session names: "<project>·<n>", "<project>·terms" (tmux forbids . and :)
WATCH = "_watch"       # hidden session the sidebars' control-mode clients sit on
WORKING = "◐◓◑◒⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"   # spinner glyphs harnesses put in their title while busy

# name -> (label, command). Offered only when the command exists.
HARNESSES = {
    "claude": ("Claude Code", "claude"),
    "opencode": ("opencode", "opencode"),
    "agy": ("Antigravity (agy)", "agy"),
    # --no-daemon: else every Codex shares one server, started in whichever thread came first. Its hooks then report for
    # that thread, and once that folder is deleted (a worktree) no Codex starts any more ("failed to load workspace")
    "codex": ("Codex", "codex --no-daemon"),
}
# how each takes a first message on its command line ($p)
PROMPT_ARGS = {"claude": '"$p"', "codex": '"$p"', "opencode": '--prompt "$p"', "agy": '--prompt-interactive "$p"'}
# how each continues the latest session in the folder it starts in; None: it can't, start fresh
CONTINUE_ARGS = {"claude": "--continue", "opencode": "--continue", "codex": "resume --last", "agy": "--continue"}
# how each reopens one exact session ({} its id). Claude Code, Codex and agy tell us the id through their
# hooks; opencode has none, so agentmux names its session itself when it starts the thread (--session
# creates it under that id)
RESUME_ARGS = {"claude": "--resume {}", "codex": "resume {}", "agy": "--conversation {}", "opencode": "--session {}"}
# the process name the agent runs as, when it isn't the command (node-based CLIs)
PROCESS = {"claude": {"claude"}, "opencode": {"opencode", ".opencode"}, "agy": {"agy", "antigravity"},
           "codex": {"codex", "node"}}


def installed_harnesses():
    return [(k, label) for k, (label, cmd) in HARNESSES.items() if shutil.which(cmd.split()[0])]


# ---- running things ----------------------------------------------------------------------------
def log_error(where, what, error=None):
    """An exception (the one being handled) into errors.log: what agentmuxd and the window print goes nowhere."""
    import traceback
    said = f"{where} {what}\n{''.join(traceback.format_exception(error or sys.exception()))}"
    if said == log_error.last:   # (one at each move of the mouse: 500 of them in a moment)
        return
    log_error.last = said
    try:
        os.makedirs(CACHE, exist_ok=True)
        with open(f"{CACHE}/errors.log", "a") as f:
            f.write(f"--- {time.strftime('%F %T')} {said}")
    except OSError:
        pass


log_error.last = ""


def log_uncaught(where):
    """Those nothing handles, too: in a timer, in a signal's handler (GLib only prints them), in a thread."""
    import threading
    sys.excepthook = lambda _kind, e, _tb: log_error(where, "uncaught", e)
    threading.excepthook = lambda a: a.exc_value and log_error(where, f"in {a.thread.name if a.thread else 'a thread'}", a.exc_value)


def run(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout.rstrip("\n")
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def agents(*args):
    return run(AGENTS + list(args))


FS, RS = "\x1f", "\x1e"   # field / record separators in what a subscription tells


def each_session(fields):
    """A subscription's format: a record of fields for each session, and before them how many there are (whole_list)."""
    return "#{server_sessions}" + RS + "#{S:" + FS.join(fields).replace("\t", FS) + RS + "}"


def whole_list(value, fields):
    """The records of an each_session value. tmux gives a format 100 ms and drops what's left of it, saying nothing: with
    many threads on a busy PC the last ones were missing, as if they had been closed. Then they're asked for one by one."""
    plain = lambda s: s.replace("\\037", FS).replace("\\036", RS)
    count, _, recs = plain(value).partition(RS)
    if not count.isdigit() or recs.count(RS) < int(count):
        rc, out = agents("list-sessions", "-F", FS.join(fields).replace("\t", FS) + RS)
        if rc == 0:
            recs = plain(out).replace("\n", "")
    return [r for r in recs.split(RS) if r]


def app(*args):
    return run(APP + list(args))


def no_tmux_env():
    """Environment for a tmux client started from inside tmux (nested clients, popups)."""
    env = dict(os.environ)
    env.pop("TMUX", None)
    env.pop("TMUX_PANE", None)
    return env


# ---- state (projects opened, current project and thread, column widths) -----------------------
# state.json is read and written by several processes at once (both sidebars, the agents' hooks,
# agentmux itself). Saving swaps in a whole new file (never a half-written one: a reader that caught
# one got {} and a save then wrote that back, dropping the project order), under a lock, and writes
# only the keys this process changed, on top of the file as it is then (no lost updates).
class State(dict):
    """state.json as loaded; .loaded is what it held then (save_state's diff)."""


def _read_text():
    try:
        with open(STATE) as f:
            return f.read()
    except OSError:
        return ""


def _parse(text):
    try:
        data = json.loads(text) if text else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _read_state():
    return _parse(_read_text())


def read_state():
    """state.json for reading only: parsed again only when the file changed (a save swaps in a new file).
    Shared between callers: never change it (load_state for that)."""
    try:   # each save swaps in a new file: its inode tells saves apart that one mtime tick can't
        st = os.stat(STATE)
        stamp = (st.st_ino, st.st_size, st.st_mtime_ns)
    except OSError:
        stamp = None
    hit = _memo.get("state")
    if hit and hit[0] == stamp and stamp:
        return hit[1]
    data = _read_state()
    _memo["state"] = (stamp, data)
    return data


@contextlib.contextmanager
def _state_lock():
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def load_state():
    text = _read_text()
    s = State(_parse(text))
    s.loaded = _parse(text)   # save_state's base: parsed twice, far cheaper than a deepcopy of a big state
    return s


def save_state(state):
    with _state_lock():
        current = _read_state()
        base = getattr(state, "loaded", {})
        for k in set(base) | set(state):
            if k not in state:
                current.pop(k, None)
            elif k not in base or base[k] != state[k]:
                current[k] = state[k]
        _write_state(current)
    if isinstance(state, State):
        state.loaded = copy.deepcopy(current)


def _write_state(current):
    tmp = f"{STATE}.{os.getpid()}.tmp"
    with open(tmp, "w") as f:
        json.dump(current, f, indent=1)
    os.replace(tmp, STATE)   # STATE is a plain file in ~/.local/state, not a dotfiles symlink


def edit_state(fn):
    """fn(state dict) run on the file's current content and written back, all under the lock: for what two
    processes may change at once inside one key (the queue). Returns what fn returns."""
    with _state_lock():
        current = _read_state()
        out = fn(current)
        _write_state(current)
    return out


def update_state(**changes):
    s = load_state()
    s.update(changes)
    save_state(s)
    return s



def tidy():
    """agentmux's folders for you alone (0700: names of projects and threads, agents' replies, pasted pictures), and
    what was only passing through gone after a day. agentmuxd runs it at its start and every few hours."""
    import glob
    for d in (RUN, os.path.dirname(STATE), CACHE, os.path.dirname(ACCOUNTS)):
        with contextlib.suppress(OSError):
            if os.stat(d).st_mode & 0o077:
                os.chmod(d, 0o700)
    for path in glob.glob(f"{RUN}/pasted/*") + glob.glob(f"{RUN}/prompt-*"):
        with contextlib.suppress(OSError):
            if time.time() - os.stat(path).st_mtime > 86400:
                os.unlink(path)


# ---- its share of the CPU ------------------------------------------------------------------------
# What agents run has a small one (setup/systemd/tmux-pane-memory.conf: 30, a window 100), and what is started from a tmux
# pane is counted as that: an app or a tmux server an agent (re)started had no more than each of its builds, and every key
# waited behind them. So each moves itself to a scope of its own, however it was started.
def own_share(name, weight, pid=0):
    """This process (or pid), alone: what it started before stays where it is. Only counts while every core is busy."""
    pid = pid or os.getpid()
    try:
        with open(f"/proc/{pid}/cgroup") as f:
            if f"/app-agentmux.{name}-" in f.read():
                return
    except OSError:
        return
    run(["busctl", "--user", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
         "StartTransientUnit", "ssa(sv)a(sa(sv))", f"app-agentmux.{name}{_NS}-{pid}.scope", "fail", "5",
         "Description", "s", f"agentmux: {name}", "PIDs", "au", "1", str(pid), "Slice", "s", "app-graphical.slice",
         "CPUWeight", "t", str(weight), "MemoryLow", "t", str(1 << 30), "0"], timeout=3)


def share_server():
    """The agents' tmux server: every key and every line of every thread goes through it."""
    rc, pid = agents("display-message", "-p", "#{pid}")
    if rc == 0 and pid.strip().isdigit():
        own_share("threads", 400, int(pid))


# ---- threads -----------------------------------------------------------------------------------
# What the agent's screen says, read by tmux itself (no process, no polling of ours), as a fallback
# and for what an agent's hooks don't report. near(): the pattern within the pane's last lines, so
# the same words in the agent's output don't count. Per agent (the session's @harness):
#   busy: the status line offers to interrupt ("esc to interrupt", opencode "esc interrupt"); agy's
#         says "esc to cancel" while it works ("? for shortcuts" when idle); Claude Code also lists a
#         running background subagent above its prompt ("◯ general-purpose  <task>  12s"), even
#         when the subagent itself waits on a background shell (its hooks then say it stopped)
#   asks: a dialog waits for you: Claude's dialogs and agy's say "Esc to cancel" (Claude's startup "Trust
#         this folder?" anywhere on screen: it's drawn at the top); Codex asks to
#         "Press a number to choose" (permissions, questions) or "Implement this plan?"; opencode shows
#         "Permission required"; every agy dialog has a "↑/↓ Navigate · …" line
#         just above its footer
# The title's spinner alone isn't enough: inside tmux Claude Code keeps ✳ in its title while working.
def near(pattern, lines):
    return f"#{{e|>:#{{C/i:{pattern}}},#{{e|-:#{{pane_height}},{lines}}}}}"


def per_harness(cases, default):
    out = default
    for harness, fmt in reversed(cases):
        out = f"#{{?#{{==:#{{@harness}},{harness}}},{fmt},{out}}}"
    return out


def anywhere(pattern):
    return f"#{{?#{{C/i:{pattern}}},1,0}}"


def row(regex):
    return f"#{{?#{{C/r:{regex}}},1,0}}"


# A panel you opened with a command (/resume, /status, /mcp…) takes the keys like a dialog. Claude Code's begins under a line of ▔
# and ends in its keys (wrapped in a narrow pane, "esc to" / "close"), wherever on the screen that is; its side question's card does too, and is not one. Not while agentmux
# itself has one open, to press something in it (typing). (While it answers, that card has "esc to close" alone in its keys: told by its question.)
CLAUDE_PANEL = "#{&&:#{&&:" + row("^▔▔▔▔▔▔▔▔") + "," + row("^([^│]*[^│a-z])?esc( to( (close|go( back)?|cancel|exit))?)? *$") + "},#{&&:#{!:" + row("to (scroll|copy) .*esc to close|^  /btw ") + "},#{!:#{@pressing}}}}"
# That card, and the panel it is on a wide screen, cover or empty the status line ("esc to interrupt"): then the line of its
# spinner tells ("✢ Baking… (11s · ↓ 82 tokens)"; once it's over that has no "…").
CLAUDE_ASIDE = "#{&&:" + row("^[·✢✳✶✻✽*] [^│]*…( |$)") + "," + row("^  /btw |esc to (go back|stop)( |$)") + "}"
CODEX_PANEL = "#{&&:" + row("· esc close *$|enter resume +esc exit") + ",#{!:#{@pressing}}}"
OPENCODE_PANEL = "#{&&:" + row("[^ ]          +esc *$") + ",#{!:#{@pressing}}}"   # (its list's name, "esc" at the other end)


# agy draws only as tall as its content (blank rows below), so its footer is found anywhere on screen
BUSY = per_harness([("agy", "#{?#{&&:" + anywhere("esc to cancel") + ",#{!:" + anywhere("↑/↓ navigate") + "}},1,0}"),
                    ("claude", "#{||:#{||:" + near("esc*interrupt", 6) + "," + near("◯ ", 10) + "}," + CLAUDE_ASIDE + "}"),
                    # (its first Esc makes that "esc again to interrupt", cut in the middle when there's no room)
                    ("opencode", "#{||:" + near("esc*interrupt", 6) + "," + near("esc ag*errupt", 6) + "}")],
                   near("esc*interrupt", 6))
ASKS = per_harness([("codex", "#{||:#{||:#{||:" + near("esc to cancel", 4) + "," + near("press a number to choose", 10) + "}," + near("implement this plan", 16) + "},#{||:"
                     # as it starts: its folder's trust, hooks that changed
                     + "#{&&:" + anywhere("hooks need review") + "," + anywhere("enter confirm") + "},"
                     + "#{||:" + CODEX_PANEL + ",#{&&:" + anywhere("trust this folder") + "," + anywhere("enter continue") + "}}}}"),
                    # (its question: the last line; a permission's stands under a file's changes, however long)
                    ("opencode", "#{||:" + near("enter * esc dismiss", 5) + ",#{||:" + near("allow once*always allow", 5) + ",#{||:" + near("esc close", 5) + "," + OPENCODE_PANEL + "}}}"),
                    # "3": at its prompt. No hook of its tells of a turn you stopped: it would be "working" for ever
                    ("agy", "#{?" + anywhere("↑/↓ navigate") + ",1,#{?#{&&:" + anywhere("? for shortcuts") + ",#{!:" + anywhere("esc to cancel")
                     + "}},3,}}"),
                    # Claude's "Trust this folder?" fills a new thread's screen from the top: not near the bottom
                    # and its "This session belongs to another account" (whose conversation it is: yours to answer)
                    # "2": nothing to answer, it waits for its usage limit to reset (its line there says "esc to cancel" too)
                    ("claude", "#{?#{||:#{&&:" + anywhere("session belongs to another") + "," + anywhere("exit claude code")
                     + "},#{&&:" + anywhere("copy this session to") + "," + anywhere("go back") + "}},1,"
                     # "Resume this conversation?", of a long one left for days: high up too, when little is over it
                     + "#{?#{&&:" + anywhere("resume this conversation?") + "," + anywhere("enter to confirm*esc to resume") + "},1,"
                     + "#{?#{||:" + near("continuing automatically*esc to cancel", 7) + "," + near("usage limit reached*limit resets", 7) + "},2,"
                     + "#{||:#{||:" + CLAUDE_PANEL + "," + near("esc to cancel", 6) + "," + near("esc to exit", 6) + "}," + "#{&&:" + anywhere("yes, i trust this") + ","
                     + anywhere("enter to confirm") + "}}}}}")],
                   near("esc to cancel", 6))
# Both of them in one, a tab between. Every thread is asked once a second, by each sidebar and agentmuxd, and tmux does nothing
# else meanwhile (keys and screens wait): each word BUSY and ASKS look for is a search of the whole screen, up to ten of them,
# 30 ms for 37 threads. So first one search for any of their words, and theirs only where it finds some (5 ms). A word new in
# them needs its part here too: a regex, minding the case (without, it takes twice as long), of the letters that don't vary.
MARKS = per_harness([("claude", "errupt|◯ |sc to |  /btw |xit [Cc]laude|o back|imit resets|nter to confirm|▔▔▔▔"),
                     ("codex", "errupt|sc to cancel|number to choose|mplement this|need review|nter continue|sc close|sc exit"),
                     ("opencode", "errupt|sc dismiss|lways allow|sc close|   esc"),
                     ("agy", "sc to cancel|avigate|for shortcuts")],
                    "errupt|sc to cancel")
SCREEN = "#{?#{C/r:" + MARKS + "}," + BUSY + "\t" + ASKS + ",0\t0}"
# reported: the state the agent's hooks last reported (agentmux notify sets @agent_state); subs: how
# many of its subagents run (@subagents); turn_at: when its turn started, from an agent whose hooks say so
FIELDS = ["name", "project", "harness", "kind", "title", "attached", "command", "created", "activity", "busy",
          "asks", "reported", "subs", "account", "turn_at", "pane"]
FORMAT = "\t".join(["#{session_name}", "#{@project}", "#{@harness}", "#{@kind}", "#{pane_title}",
                    "#{session_attached}", "#{pane_current_command}", "#{session_created}",
                    "#{session_activity}", SCREEN, "#{@agent_state}", "#{@subagents}", "#{@account}", "#{@turn_at}", "#{pane_id}"])


def threads():
    """Every session on the agents server, as dicts (FIELDS), oldest first. Hidden ones left out."""
    rc, out = agents("list-sessions", "-F", FORMAT)
    if rc != 0:
        return []
    rows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) != len(FIELDS):
            continue
        t = dict(zip(FIELDS, parts))
        if t["name"].startswith("_"):
            continue
        for k in ("attached", "created", "activity"):
            t[k] = int(t[k] or 0)
        rows.append(t)
    return ordered(rows)


def ordered(ts, state=None):
    """Threads in the Threads list's order: pinned ones first, settled ones then snoozed ones last (group());
    within each, the ones moved by hand (state "thread_order", Shift+↑↓ or a drag in the sidebar) in their
    places, the rest after them, oldest first (a new one goes last)."""
    state = state or load_state()
    at = {n: i for i, n in enumerate(state.get("thread_order", []))}
    out = sorted(ts, key=lambda t: (group(t, state), at.get(t["name"], len(at)), t["created"]))
    subs = state.get("subthreads", {})
    if not subs:
        return out
    # a subthread right under the thread it works for (its parent's place decides; theirs among themselves)
    here = {t["name"] for t in out}
    up = {t["name"]: (subs.get(t["name"]) or {}).get("parent") for t in out}
    kids = {}
    for t in out:
        if up[t["name"]] in here:
            kids.setdefault(up[t["name"]], []).append(t)
    return [x for t in out if up[t["name"]] not in here for x in [t] + kids.get(t["name"], [])]


# ---- marks: pinned, snoozed, settled, shelved (said Archived; state "marks": thread -> {"pin": 1, "snooze": until, "settle": 1,
# "shelve": 1}) ----
# Pinned threads list first; settled ones (done for now) at the bottom, dimmed, until their next turn;
# snoozed ones fold into one row until their time comes, or sooner when they need you or fail.
def marks(name, state=None):
    return dict((state or load_state()).get("marks", {}).get(name) or {})


def set_mark(name, **changes):
    """Set (a value) or clear (None / False / 0) a thread's marks."""
    def change(s):
        all_ = s.setdefault("marks", {})
        m = {**(all_.get(name) or {}), **changes}
        m = {k: v for k, v in m.items() if v}
        if m:
            all_[name] = m
        else:
            all_.pop(name, None)
    edit_state(change)


def snooze_until(name, state=None, t=None):
    """When the thread's snooze ends (0: not snoozed): past, or it asks you something / failed, it's awake."""
    until = marks(name, state).get("snooze", 0)
    if until <= time.time() or (t and state_of(t) in ("needs", "error")):
        return 0
    return until


def group(t, state):
    """0 pinned, 1 the rest, 2 settled, 3 snoozed (an awake one as it was), 4 shelved."""
    m = (state.get("marks", {}) or {}).get(t["name"]) or {}
    if not m:
        return 1
    if snooze_until(t["name"], state, t):
        return 3
    return 0 if m.get("pin") else 2 if m.get("settle") else 4 if m.get("shelve") else 1


SHELVE_DAYS = 3   # an open thread left waiting this long is shelved (folded at the bottom), if the option's on


def shelved(t, state, active, st):
    """Folded into the Threads list's Shelved row: shelved by hand (A), or (option auto-shelve) waiting or
    exited, not pinned, nothing done for SHELVE_DAYS. Working, needing you or just finished: never."""
    if st in ("working", "needs", "error", "done"):
        return False
    m = (state.get("marks", {}) or {}).get(t["name"]) or {}
    if m.get("shelve"):
        return True
    active = max(active or 0, m.get("unshelved") or 0)   # unshelved by hand: its days count from then
    return not m.get("pin") and active and time.time() - active > SHELVE_DAYS * 86400 and option("auto-shelve")


def next_snooze(now=None):
    """The next snooze length after the one set (none → 30 min → 2 h → tomorrow 9:00 → none): (until, words)."""
    import datetime
    now = now or time.time()
    morning = datetime.datetime.combine(datetime.date.fromtimestamp(now) + datetime.timedelta(days=1),
                                        datetime.time(9)).timestamp()
    return [(now + 1800, "30 min"), (now + 7200, "2 h"), (morning, "tomorrow 9:00"), (0, "")]


def move_item(key, among, item, to, keep=None):
    """Moves item to place `to` of `among` (a list as the sidebar shows it, which state[key] orders:
    "order" for projects, "thread_order" for threads) and saves the new order. Only among's places
    in the whole list change (another project's threads keep theirs); keep: the names still alive
    (the rest are dropped, so closed threads don't pile up)."""
    s = load_state()
    full = [x for x in dict.fromkeys(s.get(key, [])) if keep is None or x in keep]
    full += [x for x in among if x not in full]
    seq = [x for x in among if x != item]
    seq.insert(max(0, min(to, len(seq))), item)
    slots = [i for i, x in enumerate(full) if x in among]   # among's places, in the order shown
    for i, x in zip(slots, seq):
        full[i] = x
    update_state(**{key: full})


def mark_project(path, mark):
    """The app's list: a project "pin"ned to its top, "archive"d behind a line at its end (its threads go on), or "" neither
    (state "project_marks")."""
    def put(s):
        marks = s.setdefault("project_marks", {})
        marks.pop(path, None)
        if mark:
            marks[path] = mark
    edit_state(put)


def subagents_of(t):
    try:
        return int(t.get("subs") or 0)
    except ValueError:
        return 0


SCREEN_READ = {"claude", "codex", "opencode"}   # agents whose dialogs ASKS recognises on screen
HOOK_DONE = {"claude", "codex", "agy"}           # agents whose hooks say when they finished (agentmux hooks)


def state_of(t):
    """needs (a permission prompt or question waits for you), error (it stopped on an error), limit (Claude Code waits for
    its usage limit to reset, then goes on by itself), working,
    idle, asleep (not started since a restart: wake), or shell (no agent running in it). The screen and the hooks' report together: a dialog on
    screen always counts; a reported "needs" / "error" until the agent works again; "working" from the
    screen, or from the hooks for an agent whose screen we can't read (agy)."""
    if t.get("reported") == "asleep":   # its agent hasn't been started since the restart (doze)
        return "asleep"
    if t.get("command") in SHELLS:
        return "shell"
    busy, said = str(t.get("busy")) == "1", t.get("reported", "")
    # a dialog is on screen or not: for an agent whose screen we read, that decides (a reported "needs"
    # stays set when you dismiss the dialog with Esc: no hook fires for that)
    if str(t.get("asks")) == "1" or (said == "needs" and not busy and t.get("harness") not in SCREEN_READ):
        return "needs"
    if t.get("harness") == "codex" and re.match(r"\[ .? ?\] Action Required", t.get("title", "")):   # (a question it goes on past)
        return "needs"
    if str(t.get("asks")) == "2" and not busy:
        return "limit"
    if said == "error" and not busy:
        return "error"
    if busy or (t.get("title", "")[:1] in WORKING) or (said == "working" and t.get("harness") == "agy" and str(t.get("asks")) != "3"):
        return "working"
    if subagents_of(t) or said == "background":   # its prompt is idle, but subagents / background work run
        return "working"
    return "idle"


# each state's glyph and colour, wherever a thread is listed (the sidebars, the home screen)
STATE_GLYPH = {"needs": ("!", "red"), "error": ("✗", "red"), "working": ("◐", "green"), "done": ("✓", "amber"), "limit": ("\uf017", "amber"),
               "idle": ("✳", "sub"), "asleep": ("\uf186", "muted"), "shell": ("$", "muted")}
RESTS = ("idle", "asleep")   # nothing to do for it, nothing it waits for


# interactive shells: a thread showing one has no agent running. Not "sh": that's the wrapper an
# agent runs under (new_thread), which tmux names the pane after while the agent is up.
SHELLS = {"fish", "bash", "zsh"}
# the programs agents run as, for one started by hand in a VS Code kitty's thread (no @harness).
# Not node: a dev server runs as node as often as an npm-installed agent (Codex here is its binary)
AGENT_PROCESSES = set().union(*PROCESS.values()) - {"node"}


def runs_agent(t):
    """A thread the sidebars, the home screen and the project's resume count as an agent's: one agentmux
    started for an agent (@harness; it stays listed after the agent quits, to restart or close it), or a
    VS Code kitty's thread while an agent runs in it. What else runs in a kitty (a dev server, tests,
    a build) is that kitty's terminal, not a thread."""
    return t.get("kind") == "agent" and (bool(t.get("harness")) or t.get("command") in AGENT_PROCESSES)


def clean_title(title):
    """The thread's title without the harness's spinner / status glyph; "" while it has none of its
    own (tmux's default title is the host name)."""
    t = re.sub(r"^\[ .? ?\] Action Required( \| )?", "", title or "")   # (Codex's, while it waits for an answer)
    t = re.sub(r"^(?:\W*\d+ needs? you · )?Antigravity CLI(?: · |$)", "", t)   # (agy's own, before the title)
    t = re.sub(r"^[^\w(\[]+\s*", "", t).strip()
    return "" if t == HOSTNAME else t


def project_name(path):
    return os.path.basename(path.rstrip("/")) or path


def session_base(path):
    """The project's name as a session name: tmux can't target a name with . or : in it (it reads
    them as window / pane separators), so they become _ ("my.app" -> "my_app·1")."""
    # (a leading _ is dropped: names starting with _ are agentmux's hidden sessions, e.g. ".app")
    return re.sub(r"[.:]", "_", project_name(path)).lstrip("_") or "project"


def next_name(path):
    s = read_state()   # taken too: the app's own, and a remembered thread's that isn't back yet (a VS Code kitty that opened
    base = session_base(path)   # first after a restart got its name, and that thread was never restored)
    used = {t["name"] for t in threads()} | set(s.get("app_threads", {})) | set(s.get("sessions", {}))
    n = 1
    while f"{base}{SEP}{n}" in used:
        n += 1
    return f"{base}{SEP}{n}"


def new_session(name, path, kind, harness="", command=None, project=None, account=""):
    """A detached session on the agents server, started in path and tagged with its project (path
    itself unless project says otherwise: a VS Code kitty's new tab in a subfolder) and the account its
    agent runs on. command: argv to run instead of the login shell (run directly, not through it). An
    agent thread is remembered for its project (remember_agent)."""
    project = project or path
    # a terminals session's shells skip fish's greeting (config.fish): a new terminal opens clean, at its prompt
    env = ["-e", "AGENTMUX_TERM=1"] if kind == "terms" else []
    agents("new-session", "-d", "-s", name, "-c", path, *env, *(command or []))
    for opt, val in (("@project", project), ("@kind", kind), ("@harness", harness), ("@account", account)):
        agents("set-option", "-t", f"={name}:", opt, val)
    if kind == "agent" and harness:
        remember_agent(project, harness)


# ---- settings (config/agentmux/settings.json, edited in the settings panel: Ctrl+Alt+S) ----------
SETTINGS = f"{HOME}/.config/agentmux/settings.json"
# every shortcut: id -> (what it does, agentmux command or tmux command, default key in tmux's names)
ACTIONS = [
    ("focus-projects", "Focus Projects", "focus projects", "C-M-p"),
    ("focus-threads", "Focus Threads", "focus agents", "C-M-a"),
    ("focus-thread", "Focus the thread", "focus main", "C-M-m"),
    ("focus-terminals", "Focus the terminals", "focus terms", "C-M-e"),
    ("focus-next", "Focus the next part", "focus-next", "C-M-f"),
    ("new-thread", "New thread", "new-thread", "C-M-n"),
    ("accounts", "Accounts: usage, the default one, the thread on another (same conversation)", "account pick", "C-M-k"),
    ("open-project", "Open project", "open", "C-M-o"),
    ("diff", "Changes: which prompt changed what (rewind, commit)", "diff", "C-M-g"),
    ("queue", "Queue a message for the thread: typed in when its turn ends", "queue", "C-M-j"),
    ("details", "The thread's details: prompts, context, tokens, cost, time, commits", "details", "C-M-v"),
    ("attention", "Next thread that needs you, failed or finished (any project)", "attention", "C-M-u"),
    ("switch", "Go to any thread: type part of its name or project (every project)", "switch", "C-M-Space"),
    ("new-terminal", "New terminal", "term", "C-M-t"),
    ("split-terminal", "Split terminal", "split-term", "C-M-d"),
    ("next-thread", "Next thread (Projects focused: next project)", "next-thread 1", "C-Tab"),
    ("previous-thread", "Previous thread (Projects focused: previous project)", "next-thread -1", "C-BTab"),
    ("move-up", "Move up the list (the selected row in a sidebar, else the shown thread)", "move -1", "M-S-Up"),
    ("move-down", "Move down the list (the selected row in a sidebar, else the shown thread)", "move 1", "M-S-Down"),
    ("next-terminal", "Next terminal", "next-term 1", "C-M-Down"),
    ("previous-terminal", "Previous terminal", "next-term -1", "C-M-Up"),
    ("close-terminal", "Close terminal", "close-term", "C-M-w"),
    ("close-thread", "Close (selected row or thread)", "close-thread", "C-M-x"),
    ("toggle-projects", "Show / hide Projects", "toggle projects", "C-M-1"),
    ("toggle-threads", "Show / hide Threads", "toggle agents", "C-M-2"),
    ("toggle-terminals", "Show / hide terminals", "toggle terms", "C-M-3"),
    ("maximize", "Maximize the focused panel (again: back)", "maximize", "C-M-z"),
    ("resize-left", "Narrower (focused column)", "tmux:resize-pane -L 3", "C-M-Left"),
    ("resize-right", "Wider (focused column)", "tmux:resize-pane -R 3", "C-M-Right"),
    ("settings", "Settings", "settings", "C-M-s"),
    ("reload", "Reload agentmux", "reload", "C-M-r"),
    ("quit", "Quit agentmux (asks first; the threads come back next time)", "quit", "C-M-q"),
    ("help", "Show the shortcuts", "click help", "C-M-?"),
    # bound on the agents server (agents:), so it works wherever a thread shows: agentmux and the
    # kitty beside VS Code. Reads the selection in the project's VS Code window (Audio Cursor).
    ("read-aloud", "Read the selection aloud", "agents:speak", "C-M-l"),
]
# the other settings: id -> (section, label, default)
OPTIONS = [
    ("notify-needs", "Notifications", "When an agent needs you (permission, question)", True),
    ("notify-done", "Notifications", "When an agent finishes", True),
    ("notify-error", "Notifications", "When an agent stops on an error", True),
    ("notify-exited", "Notifications", "When an agent quits", True),
    ("notify-done-quick", "Notifications", "Also when a turn took under a minute (off: only longer ones)", True),
    ("voice", "Voice", "Say it out loud too (voice.py)", True),
    ("voice-reply", "Voice", "And read the first sentence of the answer when an agent finishes", False),
    ("resume-on-open", "Projects", "Opening a project resumes its agents' last sessions", True),
    ("start-all", "Threads", "Start every thread's agent after a restart (off: each when you open or message it)", False),
    ("subthread-hint", "Threads", "Tell an agent how to hand a task to another (one line, only on messages naming one)", True),
    ("auto-shelve", "Threads", f"Archive threads left waiting {SHELVE_DAYS} days (folded at the bottom of Threads)", True),
    ("thread-numbers", "Threads", "Ctrl+1 … Ctrl+9 show the project's 1st … 9th thread (Projects focused: project)", True),
]
VOICE = {   # the Voice panel (voice.py)
    "name": "en-US-JennyNeural", "volume": 80, "speed": 1.1,
    "kinds": ["needs", "done", "error", "exited"],   # what it speaks about
    "parts": ["agent", "number"],   # what it says beside the project: the agent and its account, the thread's number, its title
    "muted": [], "says": {},   # the projects it says nothing about, and how to say a project's name
    "dnd": True, "mic": True, "hours": False, "from": 22, "to": 8,   # quiet: do not disturb, the microphone in use, these hours
}


def load_settings():
    """{"keys": {id: key}, "options": {id: bool}, "voice": {…}}, defaults filled in for whatever the file leaves out."""
    try:
        s = json.load(open(SETTINGS))
    except (OSError, ValueError):
        s = {}
    keys = {a: k for a, _, _, k in ACTIONS}
    keys.update({a: k for a, k in s.get("keys", {}).items() if a in keys})
    opts = {o: d for o, _, _, d in OPTIONS}
    opts.update({o: bool(v) for o, v in s.get("options", {}).items() if o in opts})
    voice = {**VOICE, **s.get("voice", {})}
    voice["muted"] = [os.path.expanduser(p) for p in voice["muted"]]
    voice["says"] = {os.path.expanduser(p): said for p, said in voice["says"].items()}
    return {"keys": keys, "options": opts, "voice": voice}


def save_settings(settings):
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    voice = settings["voice"]
    short = lambda p: p.replace(HOME + "/", "~/", 1)   # (the same projects on every PC)
    settings = {**settings, "voice": {**voice, "muted": [short(p) for p in voice["muted"]], "says": {short(p): t for p, t in voice["says"].items()}}}
    with open(SETTINGS, "w") as f:   # in place: config/agentmux is a dotfiles symlink
        json.dump(settings, f, indent=2)
        f.write("\n")


def option(name):
    return load_settings()["options"].get(name, True)


# keys: tmux's names ("C-M-p", "M-F1", "C-M-Left") <-> how they're shown and typed ("Ctrl+Alt+P")
_SPECIAL = {"left": "Left", "right": "Right", "up": "Up", "down": "Down", "space": "Space", "tab": "Tab",
            "enter": "Enter", "return": "Enter", "esc": "Escape", "escape": "Escape", "home": "Home", "end": "End",
            "pageup": "PPage", "pgup": "PPage", "pagedown": "NPage", "pgdn": "NPage", "delete": "DC", "del": "DC",
            "insert": "IC", "backspace": "BSpace"}
_SHOW = {"Left": "←", "Right": "→", "Up": "↑", "Down": "↓", "PPage": "PgUp", "NPage": "PgDn", "DC": "Delete",
         "IC": "Insert", "BSpace": "Backspace", "Escape": "Esc", "BTab": "Shift+Tab"}


def key_label(key):
    """"C-M-p" -> "Ctrl+Alt+P"."""
    parts, mods = key.split("-"), []
    while len(parts) > 1 and parts[0] in ("C", "M", "S"):
        mods.append({"C": "Ctrl", "M": "Alt", "S": "Shift"}[parts.pop(0)])
    name = "-".join(parts)
    if len(name) == 1 and name.isupper():
        mods.append("Shift")
    name = _SHOW.get(name, name.upper() if len(name) == 1 else name)
    return "+".join(mods + [name])


def parse_key(text):
    """"ctrl+alt+p" / "Alt+F2" / "C-M-p" -> tmux's name ("C-M-p"), or None if it isn't a key."""
    text = text.strip()
    if re.fullmatch(r"((C|M|S)-)*\S+", text) and "+" not in text:
        parts = text.split("-")
    else:
        parts = [p for p in re.split(r"\s*\+\s*", text) if p]
    if not parts:
        return None
    *mods, name = parts
    order = {"C": 0, "M": 1, "S": 2}
    out = []
    for m in mods:
        m = {"ctrl": "C", "control": "C", "c": "C", "alt": "M", "meta": "M", "m": "M", "shift": "S", "s": "S"}.get(m.lower())
        if not m:
            return None
        if m not in out:
            out.append(m)
    low = name.lower()
    if low in _SPECIAL:
        name = _SPECIAL[low]
    elif re.fullmatch(r"f([1-9]|1[0-2])", low):
        name = low.upper()
    elif len(name) == 1 and name.isprintable():
        name = name.lower()
    else:
        return None
    if "S" in out and len(name) == 1 and name.isalpha():   # tmux calls Shift+k "K"
        out.remove("S")
        name = name.upper()
    if "S" in out and name == "Tab":   # and Shift+Tab "BTab" (Ctrl+Shift+Tab arrives as C-BTab)
        out.remove("S")
        name = "BTab"
    return "-".join(sorted(out, key=order.get) + [name])


# ---- accounts: more than one login per agent ----------------------------------------------------
# An account is a config folder the agent runs with (ACCOUNT_ENV). "main" is the agent's own
# (~/.claude, ~/.codex); the others are folders in ACCOUNTS/<harness>/<name>, per PC: a login never
# goes in the repo. Everything but the login is shared with main through symlinks (ACCOUNT_SHARED):
# settings and hooks, skills, plugins and the conversations, so a thread switched to another account
# goes on with the same conversation (--resume). state "account": harness -> the default one, which new
# threads start on (agentmux account default); a thread keeps the one it started on (@account) until
# it's switched (agentmux account switch), which leaves the default as it is.
# agy's folder is GEMINI_HOME, and AGY_CLI_FORCE_FILE_TOKEN_STORAGE has it keep that folder's login there, in a
# file of its own (as Claude Code and Codex do), not in the one keyring entry all its folders share: that one
# stays main's. Every login is made, kept and renewed by the agent itself; agentmux never touches one.
ACCOUNTS = f"{os.environ.get('XDG_DATA_HOME', HOME + '/.local/share')}/agentmux/accounts"
ACCOUNT_ENV = {"claude": "CLAUDE_CONFIG_DIR", "codex": "CODEX_HOME"}
ACCOUNT_HOME = {"claude": f"{HOME}/.claude", "codex": f"{HOME}/.codex", "agy": f"{HOME}/.gemini"}
# a trailing / is a folder (made in main if it isn't there yet: a link to nothing can't be made into one)
ACCOUNT_SHARED = {"claude": ["settings.json", "CLAUDE.md", "keybindings.json", "history.jsonl", "skills/",
                             "plugins/", "agents/", "commands/", "output-styles/", "projects/", "file-history/",
                             "todos/", "plans/", "session-env/", "paste-cache/", "ide/"],
                  "codex": ["config.toml", "hooks.json", "AGENTS.md", "history.jsonl", "session_index.jsonl",
                            "sessions/", "rules/", "skills/", "plugins/", "prompts/"],
                  "agy": ["config/"] + [f"antigravity-cli/{x}" for x in (   # (never antigravity-oauth-token*: the login)
                      "settings.json", "history.jsonl", "conversations/", "brain/", "conversation_summaries.db",
                      "annotations/", "implicit/", "media_cas/")]}
# what an account's own ~/.claude.json starts with, from main's: no login or account ids (its own
# /login fills those in), but the look, the MCP servers and each folder's trust and permissions
ACCOUNT_SEED = {"claude": (f"{HOME}/.claude.json", ".claude.json", ["theme", "mcpServers", "projects", "editorMode"])}
ACCOUNT_AGENTS = ["claude", "codex", "agy"]   # the agents that can have several accounts, in the panel's order


def accounts(harness):
    """The harness's accounts in the order accounts.json lists them (yours, order_accounts; a new one last;
    main first when it isn't in there). One added on another PC gets its folder here the first time it's
    used; one removed on another PC is gone here too."""
    if harness not in ACCOUNT_AGENTS:
        return ["main"]
    names = list(account_names().get(harness, {}))
    return names if "main" in names else ["main", *names]


def order_accounts(harness, order):
    """List the harness's accounts in that order everywhere, on every PC. One not in it (added meanwhile) goes last."""
    names, now = account_names(), accounts(harness)
    order = [a for a in order if a in now]
    names[harness] = {a: names.get(harness, {}).get(a, "") for a in order + [a for a in now if a not in order]}
    save_account_names(names)


def new_account(harness, name=""):
    """Add an account shown as name (any text; none: its own until it's logged in, then named after its
    email, name_from_email). Its own name (its folder's, a thread's @account) is made from it: letters,
    digits and -, unique. Returns (account, error)."""
    name = name.strip()
    if len(name) > NAME_MAX:
        return None, f"A name is at most {NAME_MAX} characters"
    if any(account_label(harness, a).lower() == name.lower() for a in accounts(harness)):
        return None, f"There's already an account called {name}"
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20].strip("-") or "account"   # (no name: account)
    account, n = base, 2
    while account == "main" or account in accounts(harness) or os.path.exists(account_dir(harness, account)):
        account, n = f"{base}-{n}", n + 1
    err = add_account(harness, account)
    if err:
        return None, err
    if name:
        set_account_label(harness, account, name)
    return account, None


def name_from_email(harness, account):
    """A just logged in account without a name of its own is named after its email (before the @;
    "sami 2" if another account has that name). Returns the account it duplicates (the same email), if any."""
    email = account_login(harness, account).get("email", "")
    if "@" not in email:
        return None
    for other in accounts(harness):
        if other != account and account_login(harness, other).get("email") == email:
            return other
    if not account_names().get(harness, {}).get(account):
        base = email.split("@")[0][:NAME_MAX - 2]
        taken = {account_label(harness, o).lower() for o in accounts(harness) if o != account}
        name, n = base, 2
        while name.lower() in taken:
            name, n = f"{base} {n}", n + 1
        set_account_label(harness, account, name)
    return None


def remove_account(harness, account):
    """Forget an account on every PC (its accounts.json entry) and its login on this one (its folder,
    its login with it): its conversations stay, they're main's. Not main (the agent's own login: log
    out in the agent), not one a thread runs on. Returns an error or None."""
    if account == "main":
        return "That's the agent's own login: log out in the agent instead"
    shown = account_label(harness, account)
    if any(t["harness"] == harness and (t["account"] or "main") == account for t in threads()):
        return f"{shown} has threads: close them or switch them to another account first"
    folder = account_dir(harness, account)
    if os.path.isdir(folder):   # its own files and links into main's: the links go, not what they point at
        shutil.rmtree(folder)
    names = account_names()
    names.get(harness, {}).pop(account, None)
    save_account_names(names)
    if default_account(harness) == account:
        set_default_account(harness, "main")
    return None


def account_env(harness, account):
    """What the agent runs with to be on that account: its folder ({} for main, the agent's own)."""
    if account == "main" or harness not in ACCOUNT_AGENTS:
        return {}
    folder = account_dir(harness, account)
    if harness == "agy":
        return {"GEMINI_HOME": f"{folder}/.gemini", "AGY_CLI_FORCE_FILE_TOKEN_STORAGE": "1"}
    return {ACCOUNT_ENV[harness]: folder}


def login_command(harness, account):
    """(argv, env changes) of the agent's own login, into the account's own folder, touching nothing that runs."""
    argv = {"claude": ["claude", "auth", "login"], "codex": ["codex", "login"], "agy": ["agy", "login"]}.get(harness)
    return argv, account_env(harness, account)


def agy_who(account, ask=False):
    """The email agy says that account is signed in as (`agy login --status`: half a second), "" signed out. The last
    answer is kept (a day at most); ask: asked now."""
    import glob
    path = f"{CACHE}/agy-who.json"
    try:
        known = json.load(open(path))
    except (OSError, ValueError):
        known = {}
    if account != "main" and not glob.glob(f"{account_dir('agy', account)}/.gemini/antigravity-cli/antigravity-oauth-token*"):
        return ""   # never signed in (whether the file is there, never what's in it)
    hit = known.get(account)
    if hit and not ask and time.time() - hit[1] < 86400:
        return hit[0]
    try:
        r = subprocess.run(["agy", "login", "--status"], capture_output=True, text=True, timeout=20,
                           env=dict(os.environ, **account_env("agy", account)))
    except (OSError, subprocess.SubprocessError):
        return hit[0] if hit else ""
    m = re.search(r"Signed in as (\S+@\S+)", r.stdout + r.stderr)
    who = m.group(1) if m else "logged in" if r.returncode == 0 else ""
    if not who and "not signed in" not in r.stdout + r.stderr and hit:   # no network: what it said last
        return hit[0]
    os.makedirs(CACHE, exist_ok=True)
    known[account] = [who, time.time()]
    with open(path, "w") as f:
        json.dump(known, f)
    return who


def ensure_account(harness, account):
    """An account listed in accounts.json but new to this PC gets its folder before an agent runs on it."""
    if account == "main":
        return
    if not os.path.isdir(account_dir(harness, account)):
        add_account(harness, account)
    elif harness == "agy" and not os.path.isdir(f"{account_dir(harness, account)}/.gemini"):   # from before they had one
        share_account(harness, account)


def default_account(harness):
    a = load_state().get("account", {}).get(harness, "main")
    return a if a in accounts(harness) else "main"


def account_dir(harness, account):
    """The account's folder (agy's is a home: its files are in .gemini there)."""
    return ACCOUNT_HOME.get(harness, f"{ACCOUNTS}/{harness}/main") if account == "main" \
        else f"{ACCOUNTS}/{harness}/{account}"


def share_account(harness, account):
    """The links from an account's folder into main's, for everything but the login."""
    home, folder = ACCOUNT_HOME.get(harness), account_dir(harness, account) + ("/.gemini" if harness == "agy" else "")
    for item in ACCOUNT_SHARED.get(harness, []):
        name = item.rstrip("/")
        if item.endswith("/"):
            os.makedirs(f"{home}/{name}", exist_ok=True)
        os.makedirs(os.path.dirname(f"{folder}/{name}"), mode=0o700, exist_ok=True)
        if not os.path.lexists(f"{folder}/{name}"):
            os.symlink(f"{home}/{name}", f"{folder}/{name}")


def add_account(harness, account):
    """A new account's folder, sharing everything but the login with main. Returns an error or None."""
    if harness not in ACCOUNT_AGENTS:
        return f"{HARNESSES.get(harness, (harness,))[0]} has one account only"
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", account) or account == "main":
        return "An account's name is letters, digits, - or _ (and not main)"
    folder = account_dir(harness, account)
    if os.path.exists(folder):
        return f"{account} already exists"
    os.makedirs(folder)
    names = account_names()
    if account not in names.get(harness, {}):   # listed on every PC from now on
        names.setdefault(harness, {})[account] = ""
        save_account_names(names)
    share_account(harness, account)
    if harness in ACCOUNT_SEED:
        src, dest, keys = ACCOUNT_SEED[harness]
        try:
            main = json.load(open(src))
        except (OSError, ValueError):
            main = {}
        with open(f"{folder}/{dest}", "w") as f:
            json.dump({k: main[k] for k in keys if k in main}, f, indent=2)
    return None


# config/agentmux/accounts.json: harness -> account -> the name it's shown by ("": its own). In the
# repo, so every PC lists the same accounts under the same names (logged in on each PC by itself: a
# login never goes in the repo). The account itself (its folder, a thread's @account) keeps its own
# name: main, or the one it was added as.
ACCOUNT_NAMES = f"{CONF}/accounts.json"
NAME_MAX = 24   # an account's name, at most: it shares a sidebar line with the agent and the state


def account_names():
    try:
        return json.load(open(ACCOUNT_NAMES))
    except (OSError, ValueError):
        return {}


def save_account_names(names):
    with open(ACCOUNT_NAMES, "w") as f:   # in place: config/agentmux is a dotfiles symlink
        json.dump(names, f, indent=2, ensure_ascii=False)   # in their order: the panel lists them so
        f.write("\n")


def account_label(harness, account):
    # the names file read again only when it changed: the sidebar asks for every thread on every redraw
    names = memoized("account-names", [ACCOUNT_NAMES], account_names)
    name = names.get(harness, {}).get(account or "main") or account or "main"
    return name if len(name) <= NAME_MAX else name[:NAME_MAX - 1] + "…"   # one longer from before the limit


def set_account_label(harness, account, name):
    """Show the account as name ("" or its own: back to its own)."""
    names = account_names()
    name = name.strip()[:NAME_MAX]
    if account == "main" and "main" not in names.get(harness, {}):   # listed from now on: where it was, first
        names[harness] = {"main": "", **names.get(harness, {})}
    names.setdefault(harness, {})[account] = "" if name == account else name
    save_account_names(names)


def set_default_account(harness, account):
    s = load_state()
    s.setdefault("account", {})[harness] = account
    save_state(s)


def account_config(harness, account):
    """The account's own settings file, where the agent keeps who's logged in and its last usage."""
    return f"{HOME}/.claude.json" if account == "main" else f"{account_dir(harness, account)}/.claude.json"


def jwt_claims(token):
    """What a JWT says about its holder (read, not verified: it's our own login file)."""
    import base64
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except (IndexError, ValueError):
        return {}


def account_login(harness, account):
    """Who an account is logged in as: {"email", "org", "plan"}; {} when logged out. Claude Code: its .claude.json
    says who, its login file only has to be there (never opened). agy: what `agy login --status` says. Codex: the id
    token in its auth.json, the only place it writes who. A login's own tokens are never kept, used or sent (the agents'
    terms: "may not collect, store, or intermediate … session tokens"; MANUAL "Rules agentmux keeps")."""
    folder = account_dir(harness, account)
    try:
        if harness == "agy":
            who = agy_who(account)
            return {"email": who, "org": "", "plan": ""} if who else {}   # (it never says which: free_plan)
        if harness == "claude":
            if not os.path.exists(f"{folder}/.credentials.json"):
                return {}
            try:
                me = json.load(open(account_config(harness, account))).get("oauthAccount") or {}
            except (OSError, ValueError):
                me = {}
            if not me:   # logged out: Claude Code empties it
                return {}
            return {"email": me.get("emailAddress", "logged in"), "org": me.get("organizationName", ""),
                    "plan": (me.get("organizationType") or "").removeprefix("claude_")}
        if harness == "codex":
            a = json.load(open(f"{folder}/auth.json"))
            t = a.get("tokens") or {}
            if not t.get("access_token"):
                return {"email": "API key", "plan": "api"} if a.get("OPENAI_API_KEY") else {}
            claims = jwt_claims(t.get("id_token", ""))
            return {"email": claims.get("email", "logged in"), "org": "",
                    "plan": claims.get("https://api.openai.com/auth", {}).get("chatgpt_plan_type", "")}
    except (OSError, ValueError):
        pass
    return {}


# Usage is only ever what the agents write themselves: Claude Code's status line and .claude.json (its own
# /usage asked for a new one, claude_asks), the rate_limits in Codex's session logs, agy's own `agy usage`.
# agentmux never asks their servers with a login.
# agy's is its own `agy usage --json` (a quota per group of models, each naming the models it covers):
# the client asks, with the login it renews itself, so agentmux never calls Google for agy. Only for
# the account agy is on; the others show their last reading. A few seconds' run: after a turn at most
# every AGY_USAGE_EVERY seconds
AGY_USAGE_EVERY = 300
CLAUDE_USAGE_EVERY = 300   # as long as a reading of Claude's is new enough: asking starts a Claude Code (2 s)
AGY_SPAN = {"5h": "5-hour", "weekly": "weekly", "daily": "daily", "monthly": "monthly"}


def agy_window_name(name):
    """agy's windows as "<group> · <span>" ("Gemini · weekly", "Claude and GPT · 5-hour"): a group per
    kind of model, each with its own limits (a weekly one; a 5-hour one too on a paid plan). Readings from
    before were "Gemini Models" (its weekly) or "Claude and GPT models · 5h"."""
    group, _, span = name.partition(" · ")
    group = re.sub(r"\s+models$", "", group.strip(), flags=re.I)
    return f"{group} · {AGY_SPAN.get(span.strip(), span.strip() or 'weekly')}"


def window_span(name):
    """A window's span ("5-hour", "weekly"…), whatever group it's of (agy's "Gemini · weekly")."""
    return name.rpartition(" · ")[2]
USAGE_CACHE = f"{CACHE}/usage.json"


def free_plan(harness, plan, windows):
    """Whether an account is on its agent's free plan. agy doesn't name its plan: only a paid one has a 5-hour limit."""
    if harness == "agy":
        return bool(windows) and not any(window_span(w[0]) == "5-hour" for w in windows)
    return (plan or "").lower() == "free"


def window_name(seconds):
    return {18000: "5-hour", 604800: "weekly", 2592000: "monthly"}.get(seconds) or \
        (f"{seconds // 86400}-day" if seconds >= 86400 else f"{max(seconds // 3600, 1)}-hour")


def account_usage(harness, account, live=False):
    """{"windows": [(name, percent, reset time, what it covers)], "at": when it was read}, {} when not known. live: agy
    is asked (`agy usage`), Claude Code too (claude_asks), Codex's session logs are read. Claude Code's are what it last
    gave its status line command (limits.py) or keeps in .claude.json, whichever is newer. The last reading is kept (USAGE_CACHE). A window
    whose reset time has passed is back at 0. "today": {window: [percent, reset, read at, day began]} where
    each stood as its day began (day_start), {} before the first reading of that day."""
    from datetime import datetime
    key = f"{harness}/{account}"
    if live and harness == "claude":
        claude_asks(account)
    try:
        cache = json.load(open(USAGE_CACHE))
    except (OSError, ValueError):
        cache = {}
    windows, at = cache.get(key, {}).get("windows", []), cache.get(key, {}).get("at", 0)
    if harness == "claude":   # Claude Code's own, if newer
        try:
            saved = json.load(open(account_config(harness, account))).get("cachedUsageUtilization") or {}
        except (OSError, ValueError):
            saved = {}
        if saved.get("fetchedAtMs", 0) / 1000 > at:
            windows, at = None, saved["fetchedAtMs"] / 1000
            raw = saved.get("utilization") or {}
        try:
            given = json.load(open(limits.FILE)).get(account) or {}
        except (OSError, ValueError):
            given = {}
        if given.get("at", 0) > at:
            windows, at = None, given["at"]
            raw = {f: {"utilization": given[f][0],
                       "resets_at": datetime.fromtimestamp(given[f][1]).astimezone().isoformat() if given[f][1] else ""}
                   for f in limits.FIELDS if f in given}
    if live and harness == "agy" and agy_who(account, ask=True):
        # (usage looks in $HOME/.gemini whatever GEMINI_HOME says: the account's folder is laid out as a home)
        home = {} if account == "main" else {"HOME": account_dir(harness, account)}
        try:
            out = subprocess.run([HARNESSES["agy"][1], "usage", "--json"], capture_output=True, text=True, timeout=60,
                                 env=dict(os.environ, **account_env(harness, account), **home)).stdout
            data = (json.loads(out).get("command") or {}).get("data") or {}
            if isinstance(data.get("groups"), list):
                windows, at, raw = None, time.time(), data
        except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
            pass
    if live and harness == "codex":   # the newest rate_limits Codex logged on this account's threads
        found = codex_limits(account)
        if found and found[1] > at:
            windows, at, raw = None, found[1], found[0]
    if windows is None:   # an answer to read: Claude's five_hour / seven_day, Codex's primary / secondary
        windows = []
        if harness == "claude":
            for name, field in (("5-hour", "five_hour"), ("weekly", "seven_day")):
                w = raw.get(field) or {}
                if w.get("utilization") is not None:
                    try:
                        reset = datetime.fromisoformat(w["resets_at"]).timestamp() if w.get("resets_at") else 0
                    except ValueError:
                        reset = 0
                    windows.append((name, float(w["utilization"]), reset, ""))
        elif harness == "agy":   # a window per group's bucket: "Gemini Models", what models it covers
            for g in raw.get("groups") or []:
                covers = (g.get("description") or "").replace("Models within this group: ", "")
                buckets = g.get("buckets") or []
                for b in buckets:
                    left, when = b.get("remaining_fraction"), b.get("reset_time")
                    if left is None:
                        continue
                    try:   # a full quota's reset is just "a week from now", moving on every ask (agy itself
                        # says "Quota available"): its week only starts with the first use
                        reset = datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp() \
                            if when and float(left) < 1 else 0
                    except ValueError:
                        reset = 0
                    name = agy_window_name(f"{g.get('name', '')} · {b.get('window', '')}")
                    windows.append((name, round((1 - float(left)) * 100, 1), reset, covers))
            spans = list(AGY_SPAN.values())   # in a group: 5-hour, then weekly (as Claude's)
            windows.sort(key=lambda w: spans.index(window_span(w[0])) if window_span(w[0]) in spans else len(spans))
            groups = list(dict.fromkeys(w[0].partition(" · ")[0] for w in windows))   # groups in agy's order
            windows.sort(key=lambda w: groups.index(w[0].partition(" · ")[0]))
        else:   # Codex's own rate_limits: primary / secondary, each a window in minutes
            for field in ("primary", "secondary"):
                w = raw.get(field) or {}
                if w.get("used_percent") is not None:
                    windows.append((window_name(int(w.get("window_minutes") or 0) * 60), float(w["used_percent"]),
                                    w.get("resets_at") or 0, ""))
        if windows:   # read again under the lock: the panel asks every account at once, agentmux after turns
            import fcntl
            os.makedirs(os.path.dirname(USAGE_CACHE), exist_ok=True)
            with open(USAGE_CACHE + ".lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                try:
                    cache = json.load(open(USAGE_CACHE))
                except (OSError, ValueError):
                    cache = {}
                old = cache.get(key, {})
                cache[key] = {"windows": windows, "at": at, "day": day_start(old, windows, at)}
                with open(USAGE_CACHE, "w") as f:
                    json.dump(cache, f)
    if not windows:
        return {}
    now = time.time()
    windows = [(list(w) + [""])[:4] for w in windows]   # a cache from before "what it covers"
    if harness == "agy":
        windows = [(agy_window_name(n), p, r, c) for n, p, r, c in windows]
    day = (cache.get(key, {}).get("day") or {}).get("start", {})
    return {"windows": [(n, 0.0, 0, c) if r and r < now else (n, p, r, c) for n, p, r, c in windows], "at": at,
            "today": {n: day[n] for n, _, r, _ in windows if n in day and same_day(day[n], r, now)}}


def claude_asks(account):
    """Claude Code asked for an account's limits: its own /usage, opened in a Claude Code nobody sees, which asks
    its server with its own login and keeps the answer in .claude.json (cachedUsageUtilization). No model runs, no
    5-hour window starts, no conversation is kept. True once a new reading is there. It never answers a question: any
    screen but the empty message box (a folder to trust, a login) and it gives up."""
    if not account_login("claude", account):
        return False
    config = account_config("claude", account)

    def read():
        try:
            return json.load(open(config))
        except (OSError, ValueError):   # (being written)
            return {}

    def kept():
        return (read().get("cachedUsageUtilization") or {}).get("fetchedAtMs", 0) / 1000
    if time.time() - kept() < 60:   # it wouldn't ask again so soon: this is its newest
        return True
    trusted = [f for f, p in read().get("projects", {}).items()
               if isinstance(p, dict) and p.get("hasTrustDialogAccepted") and not f.startswith("/tmp/") and os.path.isdir(f)]
    if not trusted:
        return False
    # a tmux of its own, not the threads': gone with it. --safe-mode: no hooks (it's no thread), servers or skills
    folder = tempfile.mkdtemp(prefix="agentmux-usage-")   # its socket's
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "AGENTMUX", "TMUX"))}
    env.update(account_env("claude", account), CLAUDE_CODE_SKIP_PROMPT_HISTORY="1", DISABLE_AUTOUPDATER="1")

    def tmux(*args):
        try:
            return subprocess.run(["tmux", "-S", f"{folder}/tmux", "-f", "/dev/null", *args], capture_output=True, text=True, env=env, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return ""

    def until(test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            if test():
                return True
            time.sleep(.2)
        return False

    def box():
        """What's in its message box; None: no box on its screen."""
        rows = tmux("capture-pane", "-p", "-t", "usage").splitlines()
        return next((r[1:].strip() for n, r in enumerate(rows) if n and r.startswith("\u276f") and rows[n - 1].startswith("\u2500\u2500\u2500")), None)
    began = time.time()
    try:
        tmux("new-session", "-d", "-s", "usage", "-x", "110", "-y", "50", "-c", min(trusted, key=len),
             HARNESSES["claude"][1], "--safe-mode", "--tools", "")
        if not until(lambda: box() is not None, 15):
            return False
        tmux("send-keys", "-t", "usage", "-l", "/usage")
        if not until(lambda: box() == "/usage", 3):
            return False
        tmux("send-keys", "-t", "usage", "Enter")
        if not until(lambda: kept() >= began, 12):
            return False
    finally:
        tmux("kill-server")
        shutil.rmtree(folder, ignore_errors=True)
    limits.asked(account, read().get("cachedUsageUtilization") or {})
    return True


def codex_limits(account):
    """(rate_limits, when) from the newest session log of a Codex thread on that account (Codex writes them
    after each turn), or None. Sessions are shared between accounts, so only that account's threads count."""
    s = load_state()
    recs = list(s.get("sessions", {}).values()) + s.get("archived", [])
    files = [conversation_file("codex", r.get("project", ""), r["id"]) for r in recs
             if r.get("harness") == "codex" and (r.get("account") or "main") == account and r.get("id")]
    if accounts("codex") == ["main"]:   # one account: every log is its own, run from agentmux or not
        import glob
        files += glob.glob(f"{HOME}/.codex/sessions/*/*/*/rollout-*.jsonl")
    files = sorted({f for f in files if f and os.path.exists(f)}, key=os.path.getmtime, reverse=True)
    for f in files[:3]:
        with open(f, "rb") as fh:
            fh.seek(max(os.path.getsize(f) - 400_000, 0))
            for raw in reversed(fh.read().splitlines()):
                if b'"rate_limits"' in raw:
                    try:
                        d = json.loads(raw)
                    except ValueError:
                        continue
                    limits = (d.get("payload") or {}).get("rate_limits")
                    if limits:
                        return limits, os.path.getmtime(f)
    return None


def day_begin(reset, now=None):
    """When a window's day began: the last time before now at its reset's time of day (a weekly limit
    that resets Sunday 19:00 has days from 19:00 to 19:00, the last one ending as it resets); midnight
    for a window not counting yet."""
    now = now or time.time()
    if not reset or reset <= now:
        return time.mktime(time.strptime(time.strftime("%Y-%m-%d"), "%Y-%m-%d"))
    return reset + (now - reset) // 86400 * 86400   # whole days back from the reset


def same_day(start, reset, now):
    """Whether a day_start reading is of the window's current day (its reset time wobbles by moments)."""
    return len(start) > 3 and abs(start[3] - day_begin(reset, now)) < 3600


def given_back(before, now):
    """Whether a limit was reset before its time: less of it used than before, by more than a rounding."""
    return before - now > 2


def day_start(old, windows, at):
    """Where each window stood as its day began (day_begin): {"start": {name: [percent, reset, read at,
    day began]}}. The reading nearest that: the last one before it or the day's first (the usage timer
    reads every account then, so usually that one; a PC that was off or asleep reads when it's back). A
    window that has reset since the last reading, at its time or before it (Anthropic sometimes gives
    everyone their limits back), stood at 0 when it did. The Accounts panel's daily
    budget counts from it, and says "since" when the nearest reading is far from the day's start."""
    now, before = time.time(), {w[0]: w for w in old.get("windows", [])}
    kept = (old.get("day") or {}).get("start", {})
    start = {}
    for name, pct, reset, *_ in windows:
        began, prev = day_begin(reset, now), before.get(name)
        high = prev and prev[2] and given_back(prev[1], pct)   # (what's kept may have missed it: read by an older version)
        if name in kept and same_day(kept[name], reset, now):
            back = high or given_back(kept[name][0], pct)
            start[name] = [0.0, reset, old.get("at", 0) if high else kept[name][2], began] if back else kept[name]
            continue
        if high and prev[2] > now:
            start[name] = [0.0, reset, max(old.get("at", 0), began), began]
            continue
        if prev and prev[2] and prev[2] < now:   # it reset after that reading: 0 from then
            then = [0.0, reset, prev[2]]
        else:
            then = [prev[1], prev[2], old.get("at", 0)] if prev else None
        start[name] = (then if then and began - then[2] <= at - began else [pct, reset, at]) + [began]
    return {"start": start}


# ---- what a thread runs on: its model, how far its account is into its limit --------------------
# Read from files (the conversation, the usage caches) and read again only when they change: the
# sidebars redraw often. agentmux usage refreshes an account's usage live after a thread's turn.
_memo = {}


def memoized(key, paths, fn):
    """fn()'s value, worked out again only once one of paths has changed (its mtime)."""
    stamp = []
    for p in paths:
        try:
            stamp.append(os.stat(p).st_mtime_ns)
        except OSError:
            stamp.append(0)
    hit = _memo.get(key)
    if hit and hit[0] == stamp:
        return hit[1]
    value = fn()
    _memo[key] = (stamp, value)
    return value


def conversation_file(harness, project, sid):
    """Where the agent keeps that conversation (None: unknown)."""
    if harness == "claude":
        return f"{HOME}/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", project) + f"/{sid}.jsonl"
    if harness == "codex":   # found once: its folder is the day it started
        if ("codexfile", sid) not in _memo:
            import glob
            _memo[("codexfile", sid)] = next(iter(glob.glob(f"{HOME}/.codex/sessions/*/*/*/rollout-*-{sid}.jsonl")), None)
        return _memo[("codexfile", sid)]
    if harness == "agy":
        return f"{HOME}/.gemini/antigravity-cli/conversations/{sid}.db"
    return None


SIDE_AGENTS = 8   # as many of a thread's own agents are listed: the newest (and those at work)


def side_agent_file(rec, aid):
    """The conversation of an agent Claude Code started by itself in the session rec (its Agent tool)."""
    if not rec.get("id") or not re.fullmatch(r"[A-Za-z0-9_-]+", aid):
        return None
    return conversation_file("claude", rec_dir(rec), rec["id"])[:-len(".jsonl")] + f"/subagents/agent-{aid}.jsonl"


def side_agent_began(log):
    """When an agent of Claude Code's own was given its task. Its log opens with what it got of the conversation that started it,
    under the times that had there (a list read two hours before): the task is the first thing said to it. "": not written yet."""
    with open(log) as f:
        for line in f:
            if not line.endswith("\n"):
                break
            m = json.loads(line)
            if m.get("type") == "user":
                return m.get("timestamp", "")
    return ""


def side_agent_cut(log):
    """Was an agent of Claude Code's own interrupted? Its .meta.json never says so: the last line of its log does."""
    at, key = os.stat(log).st_mtime, ("sideagent-cut", log)
    if _memo.get(key, (0,))[0] != at:
        with open(log, "rb") as f:
            f.seek(max(0, os.path.getsize(log) - 8192))   # (that line is a short one)
            last = (f.read().splitlines() or [b""])[-1]
        cut = False
        if b"[Request interrupted by user" in last:
            try:
                m = json.loads(last)
                said = (m.get("message") or {}).get("content")
                said = said if isinstance(said, str) else next((c.get("text", "") for c in said or [] if c.get("type") == "text"), "")
                cut = m.get("type") == "user" and said.startswith("[Request interrupted by user")
            except ValueError:   # longer than that: not it
                pass
        _memo[key] = at, cut
    return _memo[key][1]


def side_agents(rec, since, hidden=()):
    """The agents Claude Code started by itself in a thread's session, oldest first: [{"id", "title", "state", "at", "n"}],
    from the files it keeps on each. n: the how manieth it was, those hidden or no longer listed counted too. Only its own, not those of its agents. since: when the thread was opened (one that
    never finished before that was cut off, and isn't at work)."""
    path = side_agent_file(rec, "x")
    out = []
    try:
        files = [e for e in os.scandir(os.path.dirname(path)) if e.name.endswith(".meta.json")] if path else []
    except OSError:
        return []
    for e in files:
        try:
            key = ("sideagent", e.path)
            at = e.stat().st_mtime
            log = e.path[:-len(".meta.json")] + ".jsonl"
            if _memo.get(key, (0,))[0] != at:
                with open(e.path) as f:
                    meta = json.load(f)
                began = side_agent_began(log)
                if began:
                    _memo[key] = at, meta, began
                else:   # asked again the next time; until then, since its files are there
                    began = datetime.datetime.fromtimestamp(at, datetime.timezone.utc).isoformat()
            else:
                _at, meta, began = _memo[key]
            if meta.get("spawnDepth", 1) != 1:
                continue
            on = not meta.get("finished") and not meta.get("stoppedByUser") and os.stat(log).st_mtime > since \
                and not side_agent_cut(log)
        except (OSError, ValueError, AttributeError):   # being written: listed the next time
            continue
        out.append({"id": e.name[len("agent-"):-len(".meta.json")], "title": meta.get("description") or "Agent",
                    "state": "working" if on else "idle", "at": began})
    out.sort(key=lambda a: a["at"])
    for n, a in enumerate(out, 1):
        a["n"] = n
    out = [a for a in out if a["id"] not in hidden]
    return [a for n, a in enumerate(out) if n >= len(out) - SIDE_AGENTS or a["state"] == "working"]


def hide_side_agent(name, aid, hide=True):
    """One of a thread's own agents out of the list (its conversation stays Claude Code's); aid None: all of them back."""
    def change(s):
        gone = s.setdefault("hidden_agents", {})
        gone[name] = [] if aid is None else [a for a in gone.get(name, []) if a != aid] + ([aid] if hide else [])
        if not gone[name]:
            del gone[name]
    edit_state(change)


def forget_side_agents(name):
    """What was kept on a closed thread's agents: your names for them, which are hidden."""
    s = read_state()
    if name in s.get("hidden_agents", {}) or any(n.startswith(name + "@") for n in s.get("names", {})):
        def change(s):
            s.get("hidden_agents", {}).pop(name, None)
            for n in [n for n in s.get("names", {}) if n.startswith(name + "@")]:
                del s["names"][n]
        edit_state(change)


def pretty_model(m):
    """claude-opus-5-5 -> Opus 5.5, gpt-6-luna -> GPT-6 Luna, gemini-3.7-flash-medium -> Gemini 3.7 Flash."""
    m = re.sub(r"-\d{8}$", "", m)   # a date
    c = re.fullmatch(r"claude-([a-z]+)-(\d+)(?:-(\d+))?", m)
    if c:
        return f"{c[1].capitalize()} {c[2]}" + (f".{c[3]}" if c[3] else "")
    g = re.fullmatch(r"gpt-([\d.]+)(?:-(.+))?", m)
    if g:
        return f"GPT-{g[1]}" + (" " + g[2].replace("-", " ").title() if g[2] else "")
    g = re.fullmatch(r"gemini-([\d.]+)-([a-z]+).*", m)
    if g:
        return f"Gemini {g[1]} {g[2].capitalize()}"
    return m


def thread_model(harness, rec):
    """The model the thread's conversation last used (rec: its state "sessions" entry), "" if unknown."""
    path = conversation_file(harness, rec_dir(rec), rec.get("id", "")) if rec else None
    if not path:
        return ""

    def read():
        try:
            if harness == "agy":   # its last generation's settings, a protobuf blob: the model id in it
                import sqlite3
                db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.2)
                row = db.execute("SELECT data FROM gen_metadata ORDER BY idx DESC LIMIT 1").fetchone()
                db.close()
                ids = re.findall(rb"\b((?:gemini|claude|gpt)-[a-z0-9][a-z0-9.-]*)", row[0] if row else b"")
                return pretty_model(max(ids, key=len).decode()) if ids else ""
            with open(path, "rb") as f:   # the last "model", read back from the end a chunk at a time
                end, tail = os.path.getsize(path), b""   # (a big tool output can fill the last few)
                while end > 0 and len(tail) < 4 << 20:
                    start = max(0, end - (256 << 10))
                    f.seek(start)
                    tail = f.read(end - start) + tail
                    found = [m for m in re.findall(rb'"model":\s*"([^"]+)"', tail) if not m.startswith(b"<")]
                    if found:
                        return pretty_model(found[-1].decode())
                    end = start
            return ""
        except (OSError, ValueError, Exception):   # sqlite3.Error too: a busy or odd file is just unknown
            return ""
    return memoized(("model", path), [path], read)


def last_json(path, needle, test=lambda d: True, limit=8 << 20):
    """The last line of a JSONL file that contains needle (bytes) and passes test, parsed; read back from
    the end a chunk at a time (at most limit bytes), so a long conversation costs only its tail."""
    with open(path, "rb") as f:
        end, rest, read = os.path.getsize(path), b"", 0
        while end > 0 and read < limit:
            start = max(0, end - (256 << 10))
            f.seek(start)
            chunk = f.read(end - start) + rest
            read += end - start
            lines = chunk.split(b"\n")
            rest = lines.pop(0) if start > 0 else b""   # its start is in the chunk before
            for line in reversed(lines):
                if needle in line:
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if test(d):
                        return d
            end = start
    return None


def claude_window(model):
    """A Claude model's context window: 1M from Opus / Sonnet 4.6 on, 200K before them and for Haiku 4.5
    (platform.claude.com/docs/en/models/overview, 2026-12-22); 0 if it isn't a Claude model."""
    m = re.match(r"claude-(?:(\d)-(?:\d-)?[a-z]+|([a-z]+)-(\d+)(?:-(\d+))?)", model or "")
    if not m:
        return 0
    if m[1]:   # claude-3-…: the old naming
        return 200_000
    minor = int(m[4]) if m[4] and len(m[4]) <= 2 else 0   # claude-opus-4-20250514: a date, not a minor
    version = int(m[3]) + minor / 10
    return 200_000 if version <= 4.5 else 1_000_000


_compact_set = [None, {}]   # its settings file's time, what it says


def claude_compacts(model, used=0):
    """The tokens at which Claude Code compacts a conversation by itself: what its context is full against. It leaves
    33K free of its window, which is 400K on today's 1M models unless /autocompact set another (kept in settings.json,
    which the accounts share), and the whole 1M for a conversation resumed when already past that
    (code.claude.com/docs/en/model-config, "Default auto-compact thresholds", 2026-12-26). 0 if it isn't a Claude model."""
    window = claude_window(model)
    if not window:
        return 0
    path = f"{HOME}/.claude/settings.json"
    try:
        at = os.stat(path).st_mtime_ns
        if at != _compact_set[0]:
            with open(path) as f:
                _compact_set[:] = at, json.load(f)
    except (OSError, ValueError):
        pass
    given = _compact_set[1]
    if given.get("autoCompactEnabled") is False:
        return window
    own = ((given.get("modelSettings") or {}).get(model) or {}).get("autoCompactWindow") or given.get("autoCompactWindow")
    if isinstance(own, int) and own >= 100_000:
        window = min(window, own)
    elif window == 1_000_000 and not re.match(r"claude-(opus|sonnet)-4-6", model) and used <= 400_000:
        window = 400_000
    return window - 33_000


def _iso(ts):
    from datetime import datetime
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0


def thread_context(harness, rec):
    """How full the thread's context is, from its conversation's last answer: {"used": tokens it held,
    "window": how many it holds (Claude's: until it compacts; 0: unknown), "ended": when that answer came (epoch), "ttl": how long the
    prompt cache keeps it (s)}, or {} when unknown. Read from the agent's own files, again only once they
    change; nothing is asked of the agent."""
    if not rec or not rec.get("id"):
        return {}
    sid, project = rec["id"], rec_dir(rec)   # Claude's are per folder
    try:
        if harness == "claude":
            path = conversation_file(harness, project, sid)
            def read():
                d = last_json(path, b'"usage"', lambda d: not d.get("isSidechain")
                              and isinstance((d.get("message") or {}).get("usage"), dict))
                if not d:
                    return {}
                u, model = d["message"]["usage"], d["message"].get("model", "")
                made = u.get("cache_creation") or {}
                # the cache's lifetime: what this answer wrote it with (1 h or 5 min); all read: as before
                ttl = 3600 if made.get("ephemeral_1h_input_tokens") else 300 if made.get("ephemeral_5m_input_tokens") \
                    else 3600 if rec.get("ttl") == 3600 else 300
                used = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                         "cache_creation_input_tokens", "output_tokens"))
                return {"used": used, "window": claude_compacts(model, used), "ended": _iso(d.get("timestamp")), "ttl": ttl}
        elif harness == "codex":
            path = conversation_file(harness, project, sid)
            if not path:
                return {}
            def read():
                d = last_json(path, b'"token_count"', lambda d: ((d.get("payload") or {}).get("info") or {})
                              .get("last_token_usage"))
                if not d:
                    return {}
                info = d["payload"]["info"]
                u = info["last_token_usage"]   # its input counts the cached part too
                return {"used": int(u.get("input_tokens") or 0) + int(u.get("output_tokens") or 0),
                        "window": int(info.get("model_context_window") or 0), "ended": _iso(d.get("timestamp")),
                        "ttl": 300}
        elif harness == "agy":   # each account keeps its own brain/; the logs name no model: no window
            import glob
            path = next(iter(glob.glob(f"{HOME}/.gemini/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")
                             + glob.glob(f"{ACCOUNTS}/agy/*/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")), None)
            if not path:
                return {}
            def read():
                d = last_json(path, b'"input_tokens"')
                if not d:
                    return {}
                used = sum(int(d.get(k) or 0) for k in ("input_tokens", "cache_read_tokens", "output_tokens"))
                return {"used": used, "window": 0, "ended": _iso(d.get("created_at")), "ttl": 300}
        elif harness == "opencode":
            path = f"{HOME}/.local/share/opencode/opencode.db"
            def read():
                import sqlite3
                db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.2)
                row = db.execute("SELECT data FROM session_message WHERE session_id = ? AND type = 'assistant' "
                                 "AND json_extract(data, '$.tokens') IS NOT NULL ORDER BY rowid DESC LIMIT 1", (sid,)).fetchone()
                db.close()
                d = json.loads(row[0]) if row else {}
                t = d.get("tokens")
                if not isinstance(t, dict):
                    return {}
                cache = t.get("cache") or {}
                used = sum(int(x or 0) for x in (t.get("input"), t.get("output"), cache.get("read"), cache.get("write")))
                created = (d.get("time") or {}).get("created") or 0
                return {"used": used, "window": claude_window((d.get("model") or {}).get("id", "")),
                        "ended": created / 1000, "ttl": 300}
            return memoized(("ctx", sid), [path, path + "-wal"], read)
        else:
            return {}
        return memoized(("ctx", path), [path], read) if path else {}
    except Exception:   # a busy, odd or newer file is just unknown: never break a redraw
        return {}


def opencode_parts(db, mid, d):
    """An opencode message's content, in order: since 2.6 its parts are rows of their own (session_part), before that
    they were in the message (d: its data)."""
    if d.get("content"):
        return [c for c in d["content"] if isinstance(c, dict)]
    try:
        return [json.loads(r[0]) for r in db.execute("SELECT data FROM session_part WHERE message_id = ? ORDER BY ordinal", (mid,))]
    except Exception:   # an older opencode: no such table
        return []


def last_reply(harness, rec):
    """The thread's last answer as text (what a subthread reports to its parent), from the agent's own
    conversation file; "" when unknown. Its final text only: no tool calls, no thinking."""
    if not rec or not rec.get("id"):
        return ""
    sid, project = rec["id"], rec_dir(rec)
    try:
        if harness == "claude":
            def text(d):
                m = d.get("message") or {}
                return "\n".join(c.get("text", "") for c in m.get("content") or []
                                 if isinstance(c, dict) and c.get("type") == "text").strip()
            d = last_json(conversation_file(harness, project, sid), b'"assistant"',
                          lambda d: d.get("type") == "assistant" and not d.get("isSidechain") and text(d))
            return text(d) if d else ""
        if harness == "codex":   # each turn ends with task_complete, which carries the final message
            path = conversation_file(harness, project, sid)
            d = path and last_json(path, b'"last_agent_message"',
                                   lambda d: (d.get("payload") or {}).get("last_agent_message"))
            return d["payload"]["last_agent_message"].strip() if d else ""
        if harness == "agy":
            import glob
            path = next(iter(glob.glob(f"{HOME}/.gemini/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")
                             + glob.glob(f"{ACCOUNTS}/agy/*/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")), None)
            d = path and last_json(path, b'"PLANNER_RESPONSE"', lambda d: d.get("type") == "PLANNER_RESPONSE"
                                   and str(d.get("content") or "").strip())
            return str(d["content"]).strip() if d else ""
        if harness == "opencode":
            import sqlite3
            db = sqlite3.connect(f"file:{HOME}/.local/share/opencode/opencode.db?mode=ro", uri=True, timeout=0.5)
            try:
                rows = db.execute("SELECT id, data FROM session_message WHERE session_id = ? AND type = 'assistant' "
                                  "ORDER BY rowid DESC LIMIT 20", (sid,)).fetchall()
                for mid, data in rows:
                    said = "\n".join(c.get("text", "") for c in opencode_parts(db, mid, json.loads(data)) if c.get("type") == "text").strip()
                    if said:
                        return said
            finally:
                db.close()
    except Exception:   # unreadable: the report says so, and you can look at the thread
        return ""
    return ""

# ---- a thread's whole conversation (its details, the sidebars' `>` prompt search) -----------------------
# Read from the agent's own files, again only once they change; lines are picked out by a byte search
# before any JSON is parsed (a long thread's file is tens of MB, mostly tool output).
NOT_PROMPTS = ("<command-", "<local-command", "# AGENTS.md", "<environment_context", "<user_instructions",
               "<permissions", "<turn_aborted", "Caveat:", "<system-reminder>", "[Request interrupted",
               "<task-notification>", "<agent-message", "<artifact-content", "<bash-", "<cross-session-message",
               "Another Claude session sent a message:")


def agy_transcript(sid):
    import glob
    return next(iter(glob.glob(f"{HOME}/.gemini/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")
                     + glob.glob(f"{ACCOUNTS}/agy/*/antigravity-cli/brain/{sid}/.system_generated/logs/transcript.jsonl")), None)


# Claude Code puts a long paste between these (more than 3 lines or 800 characters), for itself: its own screen hides them
PASTED = re.compile(r'<pasted_content id="(\w+)"[^>\n]*>\n?(.*?)\n?</pasted_content id="\1">', re.S)


# the line under a message to opencode that names a thread (hint.with_note): not your words
NOTED = re.compile(r"\n\n\[agentmux: the user lets you read thread [^\n]*\]\s*\Z")


def _prompt(text):
    """Your words, or "" for what the agent adds as a user message (a command's output, its instructions file)."""
    text = NOTED.sub("", text or "").strip()
    return "" if not text or text.startswith(NOT_PROMPTS) else PASTED.sub(lambda m: m[2], text).strip()


def _lines(path, needles):
    """The JSON lines of path that contain one of needles (bytes)."""
    with open(path, "rb") as f:
        for raw in f:
            if any(n in raw for n in needles):
                try:
                    yield json.loads(raw)
                except ValueError:
                    continue


def thread_log(harness, rec):
    """A thread's conversation in numbers: {"prompts": [(epoch, your text)], "turns": [(epoch it ended,
    context tokens then, seconds it worked)], "compactions": n, "models": [ids, first used first], "tools":
    tool calls, "first": epoch}. {} when unknown."""
    if not rec or not rec.get("id"):
        return {}
    sid = rec["id"]
    out = {"prompts": [], "turns": [], "compactions": 0, "models": [], "tools": 0, "first": 0}

    def model(m):
        if m and m != "<synthetic>" and m not in out["models"]:
            out["models"].append(m)
    try:
        if harness == "claude":
            path = conversation_file(harness, rec_dir(rec), sid)

            def read():
                used = 0
                for d in _lines(path, (b'"type":"user"', b'"usage"', b'"turn_duration"', b'"compact_boundary"')):
                    if d.get("isSidechain"):
                        continue
                    at = _iso(d.get("timestamp"))
                    out["first"] = out["first"] or at
                    kind = d.get("type")
                    m = d.get("message") if isinstance(d.get("message"), dict) else {}
                    if kind == "user":
                        if d.get("toolUseResult") is not None or d.get("isMeta") or d.get("isCompactSummary"):
                            out["tools"] += d.get("toolUseResult") is not None
                            continue
                        c = m.get("content")
                        if isinstance(c, list):
                            if any(isinstance(x, dict) and x.get("type") == "tool_result" for x in c):
                                out["tools"] += 1
                                continue
                            c = "\n".join(x.get("text", "") for x in c if isinstance(x, dict) and x.get("type") == "text")
                        text = _prompt(c)
                        if text:
                            out["prompts"].append((at, text))
                    elif kind == "assistant" and isinstance(m.get("usage"), dict):
                        u = m["usage"]
                        used = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                                 "cache_creation_input_tokens", "output_tokens"))
                        model(m.get("model"))
                    elif d.get("subtype") == "turn_duration":
                        out["turns"].append((at, used, (d.get("durationMs") or 0) / 1000))
                    elif d.get("subtype") == "compact_boundary":
                        out["compactions"] += 1
                if not out["turns"] and used:   # an older Claude Code: no turn lengths, the last context only
                    out["turns"].append((at, used, 0))
                return out
        elif harness == "codex":
            path = conversation_file(harness, rec_dir(rec), sid)
            if not path:
                return {}

            def read():
                used, started = 0, 0
                for d in _lines(path, (b'"role":"user"', b'"token_count"', b'"task_started"', b'"task_complete"',
                                       b'"compacted"', b'"turn_context"', b'_call"')):
                    p = d.get("payload") or {}
                    at = _iso(d.get("timestamp"))
                    out["first"] = out["first"] or at
                    kind = p.get("type")
                    if d.get("type") == "response_item" and kind == "message" and p.get("role") == "user":
                        text = _prompt("\n".join(c.get("text", "") for c in p.get("content") or []
                                                 if isinstance(c, dict) and c.get("type") == "input_text"))
                        if text:
                            out["prompts"].append((at, text))
                    elif kind == "token_count":
                        u = (p.get("info") or {}).get("last_token_usage") or {}
                        used = int(u.get("input_tokens") or 0) + int(u.get("output_tokens") or 0) or used
                    elif kind == "task_started":
                        started = at
                    elif kind == "task_complete":
                        out["turns"].append((at, used, at - started if started else 0))
                        started = 0
                    elif d.get("type") == "compacted" or kind == "compacted":
                        out["compactions"] += 1
                    elif d.get("type") == "turn_context":
                        model(p.get("model"))
                    elif kind and kind.endswith("_call"):
                        out["tools"] += 1
                return out
        elif harness == "agy":
            path = agy_transcript(sid)
            if not path:
                return {}

            def read():
                used = last = 0
                for d in _lines(path, (b'"USER_INPUT"', b'"input_tokens"', b'"PLANNER_RESPONSE"')):
                    at = _iso(d.get("created_at"))
                    out["first"] = out["first"] or at
                    if d.get("type") == "USER_INPUT" and d.get("source") == "USER_EXPLICIT":
                        c = str(d.get("content") or "")
                        m = re.search(r"<USER_REQUEST>\s*(.*?)\s*</USER_REQUEST>", c, re.S)
                        text = _prompt(m[1] if m else c)
                        if text:
                            if out["prompts"] and used:   # a turn is from one prompt to the next (a response per step)
                                out["turns"].append((last, used, last - out["prompts"][-1][0]))
                            out["prompts"].append((at, text))
                    if d.get("input_tokens"):
                        used = sum(int(d.get(k) or 0) for k in ("input_tokens", "cache_read_tokens", "output_tokens"))
                    last = at
                if out["prompts"] and used:
                    out["turns"].append((last, used, last - out["prompts"][-1][0]))
                return out
        elif harness == "opencode":
            path = f"{HOME}/.local/share/opencode/opencode.db"

            def read():
                import sqlite3
                db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=0.5)
                rows = db.execute("SELECT type, data FROM session_message WHERE session_id = ? ORDER BY rowid", (sid,)).fetchall()
                db.close()
                used = 0
                for kind, data in rows:
                    d = json.loads(data)
                    at = ((d.get("time") or {}).get("created") or 0) / 1000
                    out["first"] = out["first"] or at
                    if kind == "user":
                        text = _prompt(d.get("text") or "\n".join(c.get("text", "") for c in d.get("content") or []
                                                                  if isinstance(c, dict) and c.get("type") == "text"))
                        if text:
                            if used:   # the previous turn ended before this prompt
                                out["turns"].append((at, used, 0))
                            out["prompts"].append((at, text))
                    elif kind == "assistant":
                        t = d.get("tokens")
                        if isinstance(t, dict):
                            cache = t.get("cache") or {}
                            used = sum(int(x or 0) for x in (t.get("input"), t.get("output"), cache.get("read"), cache.get("write")))
                        model((d.get("model") or {}).get("id"))
                        out["tools"] += sum(1 for c in d.get("content") or [] if isinstance(c, dict) and c.get("type") == "tool")
                if used:
                    out["turns"].append((0, used, 0))
                return out
            return memoized(("log", sid), [path, path + "-wal"], read)
        else:
            return {}
        return memoized(("log", path), [path], read) if path and os.path.exists(path) else {}
    except Exception:   # an odd or newer file: unknown, never a broken redraw
        return {}


def thread_prompts(harness, rec):
    """The texts you sent the thread, oldest first."""
    return [text for _, text in thread_log(harness, rec).get("prompts", [])]


def last_active(t, rec):
    """When the thread last did anything: its conversation file's last change, else when it started."""
    path = None
    if rec and rec.get("id"):
        h = t.get("harness")
        path = agy_transcript(rec["id"]) if h == "agy" else \
            f"{HOME}/.local/share/opencode/opencode.db" if h == "opencode" else conversation_file(h, rec_dir(rec), rec["id"])
    try:
        if path and t.get("harness") != "opencode":   # opencode's one db changes with every thread
            return max(os.stat(path).st_mtime, t.get("created") or 0)
    except OSError:
        pass
    ctx = thread_context(t.get("harness"), rec) if rec else {}
    return max(ctx.get("ended") or 0, t.get("created") or 0)

def thread_details(name):
    """Everything known of one thread, for its details (threadgui.py, details.py): read from the agent's own
    files, the usage db and git, never by asking the agent. {} when there's no such thread."""
    state = read_state()
    t = next((t for t in threads() if t["name"] == name), None)
    rec = state.get("sessions", {}).get(name) or {}
    if not t and not rec:
        return {}
    t = t or {"name": name, "project": rec.get("project", ""), "harness": rec.get("harness", ""), "title": "",
              "account": rec.get("account", ""), "created": 0, "attached": 0, "kind": "agent"}
    h = t["harness"] or ""
    log = thread_log(h, rec) if h else {}
    ctx = thread_context(h, rec) if h else {}
    model = (thread_model(h, rec) if h else "") or configured_model(h) or ""
    used = ctx.get("used") or 0
    turns = log.get("turns", [])
    d = {
        "name": name, "number": name.rsplit(SEP, 1)[-1], "project": t["project"], "harness": h,
        "agent": HARNESSES.get(h, (h or "shell",))[0] if h else "shell",
        "title": state.get("names", {}).get(name) or clean_title(t.get("title", "")) or "",
        "agent_title": clean_title(t.get("title", "")), "note": state.get("notes", {}).get(name, ""),
        "state": state_of(t) if t.get("title") is not None and "busy" in t else "", "sid": rec.get("id", ""),
        "account": account_label(h, t.get("account") or rec.get("account") or "main") if h in ACCOUNT_AGENTS else "",
        "branch": (rec.get("branch") or "").removeprefix("am/"), "folder": rec_dir(rec) or t["project"],
        "worktree": bool(rec.get("worktree")),   # its conversation's start (the session restarts with a reload)
        "created": min([x for x in (t.get("created"), log.get("first")) if x] or [0]),
        "active": last_active(t, rec), "attached": t.get("attached", 0),
        "model": model, "models": log.get("models", []),
        "limit": thread_limit(h, t.get("account") or "main", model) if h in ACCOUNT_AGENTS else None,
        "context": {"used": used, "window": ctx.get("window") or 0, "ended": ctx.get("ended") or 0,
                    "ttl": ctx.get("ttl") or 0, "history": [x[1] for x in turns if x[1]]},
        "prompts": log.get("prompts", []), "turns": len(turns), "compactions": log.get("compactions", 0),
        "tools": log.get("tools", 0), "working": sum(x[2] for x in turns),
        "longest": max([x[2] for x in turns] or [0]),
        "parent": parent_of(name, state), "kids": subthreads_of(name, state),
        "queued": len(queued(name, state)), "marks": marks(name, state),
    }
    d["tokens"] = _thread_tokens(d["sid"])
    d["git"] = _thread_git(d["folder"], d["created"])
    return d


def _thread_tokens(sid):
    """A session's tokens from the usage db (tokens): totals by kind, its cost at API prices, per hour."""
    out = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "reasoning": 0, "cost": 0.0, "msgs": 0,
           "hours": []}
    if not sid:
        return out
    try:
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tokens"))
        import tokenlib
        rows = tokenlib.rows(where="session = ?", args=(sid,))
    except Exception:   # no usage db yet, or tokens not linked
        return out
    hours = {}
    for r in rows:
        for k in ("input", "output", "cache_read", "cache_write", "reasoning", "msgs"):
            out[k] += r.get(k) or 0
        c = tokenlib.cost(r) or 0
        out["cost"] += c
        work = tokenlib.work(r)
        hours[r["hour"]] = (hours.get(r["hour"], (0, 0))[0] + work, hours.get(r["hour"], (0, 0))[1] + c)
    out["hours"] = sorted((h * 3600, w, c) for h, (w, c) in hours.items())
    out["work"] = out["input"] + out["cache_write"] + out["output"]
    return out


def _thread_git(folder, since):
    """What happened in the thread's folder since it started: its commits (newest first), the files they
    touched, and what's changed and not committed yet; of several repos in it, all together, each commit with
    its repo's name. Git asked here, in the details' own process."""
    out = {"repo": False, "commits": [], "files": 0, "added": 0, "removed": 0, "uncommitted": 0}
    repos = nested_repos(folder) if folder else []
    if repos:
        for repo in repos:
            one = _thread_git(repo, since)
            out["repo"] = out["repo"] or one["repo"]
            out["commits"] += [(sha, f"{os.path.basename(repo)}: {subject}", at) for sha, subject, at in one["commits"]]
            for k in ("files", "added", "removed", "uncommitted"):
                out[k] += one[k]
        out["commits"].sort(key=lambda c: -c[2])
        return out
    if not folder or not os.path.isdir(folder):
        return out
    def git(*args):
        try:
            r = subprocess.run(["git", "-C", folder, *args], capture_output=True, text=True, timeout=4)
            return r.stdout if r.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            return None
    if git("rev-parse", "--git-dir") is None:
        return out
    out["repo"] = True
    if since:
        log = git("log", f"--since=@{int(since)}", "--format=\x1e%h\x1f%s\x1f%ct", "--numstat", "-n", "200") or ""
        files = set()
        for chunk in log.split("\x1e")[1:]:
            head, *stats = chunk.strip("\n").split("\n")
            sha, subject, when = (head.split("\x1f") + ["", "", "0"])[:3]
            out["commits"].append((sha, subject, int(when or 0)))
            for line in stats:
                parts = line.split("\t")
                if len(parts) == 3:
                    files.add(parts[2])
                    out["added"] += int(parts[0]) if parts[0].isdigit() else 0
                    out["removed"] += int(parts[1]) if parts[1].isdigit() else 0
        out["files"] = len(files)
    status = git("status", "--porcelain") or ""
    out["uncommitted"] = len([l for l in status.splitlines() if l.strip()])
    return out


CONFIGURED_MODEL = {"claude": f"{HOME}/.claude/settings.json", "agy": f"{HOME}/.gemini/antigravity-cli/settings.json"}


def configured_model(harness):
    """The model the agent is set to start with (a thread that hasn't answered yet), "" if not set:
    Claude Code's "opus[1m]" -> Opus, agy's "Gemini 3.7 Flash (Medium)" -> Gemini 3.7 Flash."""
    path = CONFIGURED_MODEL.get(harness)
    if not path:
        return ""

    def read():
        try:
            m = str(json.load(open(path)).get("model") or "")
        except (OSError, ValueError):
            return ""
        m = re.sub(r"\s*[\[(].*$", "", m)
        return pretty_model(m) if "-" in m else m.capitalize() if m.islower() else m
    return memoized(("configured", path), [path], read)


def thread_limit(harness, account, model=""):
    """(window, percent used) of the thread's account, or None: its shortest window (5-hour, else
    weekly, else monthly…); agy's the tightest of the model's group's (Gemini, or Claude and GPT)."""
    paths = [USAGE_CACHE] + ([account_config(harness, account), limits.FILE] if harness == "claude" else [])
    use = memoized(("usage", harness, account), paths, lambda: account_usage(harness, account))
    windows = use.get("windows") if use else None
    if not windows:
        return None
    if harness == "agy":   # the thread's model's group, its tightest limit
        if model:
            gemini = "gemini" in model.lower()
            windows = [w for w in windows if w[0].lower().startswith("gemini") == gemini] or windows
        name, pct = max(windows, key=lambda w: w[1])[:2]
        return {"5-hour": "5h", "weekly": "wk", "daily": "day"}.get(window_span(name), "wk"), pct
    order = ["5-hour", "weekly", "monthly"]
    name, pct = min(windows, key=lambda w: order.index(w[0]) if w[0] in order else len(order))[:2]
    return {"5-hour": "5h", "weekly": "wk", "monthly": "mo"}.get(name, name), pct


def switch_refusal(name, ts=None):
    """Why thread name can't go onto another account now, or None: it's in a turn."""
    ts = threads() if ts is None else ts
    t = next((t for t in ts if t["name"] == name), None)
    if not t or not t["harness"]:
        return "No agent thread to switch"
    if state_of(t) == "working":
        return f"{name} is working: switch it once it stops"
    return None


def set_account(name, account):
    """Thread name's agent goes on with its conversation on another account (the one it's on now when
    it's out of usage): restarted in place on --resume (or --continue, its id unknown), the same
    thread. The default account stays as it is. Returns an error or None."""
    ts = threads()
    t = next((t for t in ts if t["name"] == name), None)
    if not t or not t["harness"]:
        return "No agent thread to switch"
    harness = t["harness"]
    if account not in accounts(harness):
        return f"No account {account} for {HARNESSES.get(harness, (harness,))[0]}"
    err = switch_refusal(name, ts)
    if err:
        return err
    ensure_account(harness, account)
    restart_agent(t, account)
    return None


def restart_agent(t, account):
    """Thread t's agent again, on account, on its conversation (--resume; --continue, its id unknown;
    a fresh one if it hasn't said anything yet)."""
    name, harness = t["name"], t["harness"]
    rec = load_state().get("sessions", {}).get(name)
    sid = rec.get("id") if rec else None
    fresh = False
    if sid and not session_exists(thread_dir(t["name"]) or t["project"], harness, sid):
        # its id came at start (SessionStart) but nothing is on disk until the first message: --continue
        # would take the project's latest conversation, another thread's
        sid, fresh = None, True
    script = agent_script(harness, account, resume=not sid and not fresh, session=sid)
    agents("respawn-pane", "-k", "-t", f"={name}:", "sh", "-c", script, "agentmux", "")
    agents("set-option", "-t", f"={name}:", "@account", account)
    agents("set-option", "-t", f"={name}:", "@agent_state", "")   # its usage-limit error is the old account's
    agents("set-option", "-t", f"={name}:", "@woke", str(int(time.time())))
    if rec:   # reopened on this account after a restart
        remember_session(name, rec["project"], harness, rec["id"], account)


# ---- the agents a project uses ------------------------------------------------------------------
# state "agents": project -> the agents used there, oldest first. Opening a project with nothing
# running resumes each of them (agentmux resume_latest). Closing a thread on purpose forgets its
# agent; closing the project, an agent quitting, a restart don't.
def remember_agent(path, harness):
    s = load_state()
    used = s.setdefault("agents", {}).setdefault(path, [])
    if harness in used:
        used.remove(harness)
    used.append(harness)
    save_state(s)


def mark_finished(names, done, key="finished"):
    """state "finished": threads whose agent finished its work since you last looked at them (the
    sidebars mark them when a thread goes from working to idle, and unmark them once it is shown)."""
    s = load_state()
    have = set(s.get(key, []))
    new = (have | set(names)) if done else (have - set(names))
    if new != have:
        s[key] = sorted(new)
        save_state(s)
    return new - have   # the ones marked just now (both sidebars see a finish; only one acts on it)


def project_agents(path):
    return list(load_state().get("agents", {}).get(path, []))


# ---- each thread's own conversation ---------------------------------------------------------------
# state "sessions": thread name -> {project, harness, id, account}: the conversation running in it, as the agent's
# hooks report it (agentmux notify; Claude Code and Codex send their session id). After the agents server
# is gone (a restart, a logout) agentmux reopens every thread on the conversation it had, under the same
# name (agentmux restore). Closing a thread on purpose, or quitting its agent, forgets it.
def rec_dir(rec):
    """The folder a thread's agent ran in (a session record's): its worktree, the folder it was started in
    when that isn't the project (a subthread in its parent's worktree, a VS Code kitty's tab in a subfolder),
    or the project. Claude Code files conversations by that folder."""
    return rec.get("worktree") or rec.get("cwd") or rec.get("project", "")


# ---- a thread's own name (state "names": thread -> the name you gave it), shown instead of its title ----
def set_thread_name(name, text):
    text = " ".join(text.split())[:60]

    def change(s):
        names = s.setdefault("names", {})
        if text:
            names[name] = text
        else:
            names.pop(name, None)
    edit_state(change)


def set_note(name, text):
    """Your note on a thread (state "notes"), shown under its name in Threads; "" takes it away."""
    text = " ".join(text.split())[:120]

    def change(s):
        notes = s.setdefault("notes", {})
        if text:
            notes[name] = text
        else:
            notes.pop(name, None)
    edit_state(change)


def reply_snippet(name):
    """The start of thread name's last answer, in plain words, for a notification ("" if unknown)."""
    rec = read_state().get("sessions", {}).get(name)
    text = last_reply((rec or {}).get("harness", ""), rec) if rec else ""
    return __import__("notices").first_words(text)


def thread_title(t, state=None):
    """What a thread is called: the name you gave it, else its agent's title ("" if neither)."""
    return ((state or read_state()).get("names", {}).get(t["name"]) or clean_title(t.get("title", "")))


def remember_session(name, project, harness, sid, account="", **extra):
    """The thread's conversation (state "sessions"), its other keys (worktree, pinned…) kept unless the
    thread is now another agent's or another project's."""
    s = load_state()
    old = s.get("sessions", {}).get(name) or {}
    keep = old if old.get("project") == project and old.get("harness") == harness else {}
    if keep.get("id") and keep["id"] != sid:   # (/clear, /resume: Changes still says which thread's prompts those were)
        keep = {**keep, "was": [i for i in keep.get("was", []) if i not in (keep["id"], sid)][-9:] + [keep["id"]]}
    want = {**keep, "project": project, "harness": harness, "id": sid, "account": account or "main", **extra}
    if old != want:
        s.setdefault("sessions", {})[name] = want
        save_state(s)


def codex_side(sid, of):
    """Whether Codex's conversation sid is a side chat (/side) of the one named of: a fork that only stands beside it.
    None: another one it hasn't written yet (its next hook tells)."""
    import glob
    if not of or sid == of:
        return False
    for path in glob.glob(f"{HOME}/.codex/sessions/*/*/*/rollout-*-{sid}.jsonl"):   # (shared by all accounts)
        try:
            with open(path) as f:
                meta = json.loads(f.readline()).get("payload") or {}
        except (OSError, ValueError, AttributeError):
            continue
        return bool(meta.get("attached_thread")) and meta.get("forked_from_id") == of
    return None


def forget_session(name):
    s = load_state()
    if name in s.get("sessions", {}):
        del s["sessions"][name]
        save_state(s)


def restored():
    """True once this agents server has its threads back: a new one (after a restart, a quit) hasn't."""
    return bool(agents("show-options", "-gqv", "@restored")[1].strip())


def set_restored(on=True):
    agents("set-option", *(["-g", "@restored", "1"] if on else ["-gu", "@restored"]))


def session_exists(path, harness, sid):
    """True if the agent still has that conversation on disk (so --resume won't just fail)."""
    if harness == "claude":
        return os.path.exists(f"{HOME}/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", path) + f"/{sid}.jsonl")
    if harness == "codex":
        import glob
        return bool(glob.glob(f"{HOME}/.codex/sessions/*/*/*/rollout-*-{sid}.jsonl"))
    if harness == "agy":
        return os.path.exists(f"{HOME}/.gemini/antigravity-cli/conversations/{sid}.db")
    if harness == "opencode":   # stored in its database: --session reopens it, or starts it afresh
        return True
    return False


def forget_thread(name):
    """A thread is being closed on purpose: its conversation isn't reopened after a restart, and its
    agent is no longer one the project uses, unless another thread of it is still open there. Its
    checkpoints go too."""
    folder = thread_dir(name)
    if folder:
        drop_checkpoints(name, folder)
    if queued(name):   # what was queued for it goes with it
        set_queue(name, [])
    if marks(name):
        set_mark(name, pin=None, snooze=None, settle=None, zstep=None, shelve=None, unshelved=None)
    if read_state().get("notes", {}).get(name):
        set_note(name, "")
    drop_subthread(name)
    archive(name)   # with your name for it, which then goes
    if read_state().get("names", {}).get(name):
        set_thread_name(name, "")
    forget_side_agents(name)
    worktree = (load_state().get("sessions", {}).get(name) or {}).get("worktree")
    if worktree:   # once its agent is gone: the worktree goes if nothing would be lost (tidy_worktree)
        subprocess.Popen(["sh", "-c", 'sleep 2; exec "$0" worktree-tidy "$1"', BIN, worktree], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    forget_session(name)
    ts = threads()
    t = next((t for t in ts if t["name"] == name), None)
    if not t or not t["harness"]:
        return
    if any(o["name"] != name and o["project"] == t["project"] and o["harness"] == t["harness"] for o in ts):
        return
    s = load_state()
    used = s.get("agents", {}).get(t["project"], [])
    if t["harness"] in used:
        used.remove(t["harness"])
        save_state(s)


def sandbox_hooks():
    """A sandbox's Claude Code settings file: the app's question cards through its own launcher (cli._ask_hooks)."""
    import cli
    path = f"{RUN}/claude-hooks.json"
    with open(path, "w") as f:
        json.dump({"hooks": cli._ask_hooks({}, f"{shlex.quote(BIN)} ask")}, f)
    return path


def agent_script(harness, account, prompt_file=None, resume=False, session=None, mode="", model="", level=""):
    """The thread's sh -c script: the agent on that account (its config folder exported, so an agent
    started again by hand in the shell after it quits is on the same one), then a shell."""
    cmd = HARNESSES.get(harness, ("", harness))[1]
    how = PROMPT_ARGS.get(harness, '"$p"')
    if session and RESUME_ARGS.get(harness):
        cmd = f"{cmd} {RESUME_ARGS[harness].format(session)}"
    elif resume and CONTINUE_ARGS.get(harness):
        cmd = f"{cmd} {CONTINUE_ARGS[harness]}"
    if NS and harness == "claude":   # the installed hooks are the live agentmux's: a sandbox's own ask hook, for its threads
        cmd += f" --settings {shlex.quote(sandbox_hooks())}"
    if mode and harness in ("claude", "agy"):   # (effort.STARTS)
        cmd += f" {'--permission-mode' if harness == 'claude' else '--mode'} {shlex.quote(mode)}"
    if model and harness in ("claude", "agy"):   # (for this thread: neither keeps it as its default)
        cmd += f" --model {shlex.quote(model)}"
    if level and harness in ("claude", "agy"):   # (how hard it thinks, for this thread too)
        cmd += f" --effort {shlex.quote(level)}"
    script = 'exec "${SHELL:-/bin/sh}"'
    if cmd:
        if prompt_file and how:
            script = f'p=$(cat "$1"); rm -f "$1"; {cmd} {how}; ' + script
        else:
            script = f"{cmd}; " + script
    if harness in ACCOUNT_AGENTS:
        env = account_env(harness, account)   # main: the names cleared, so a thread never inherits another's
        script = "".join(f"export {k}={shlex.quote(v)}; " for k, v in env.items()) + script if env else \
            f"unset {' '.join(account_env(harness, '-'))}; {script}"
    return script


# ---- asleep: after a restart a thread is there, its agent isn't started until it's needed ----------
# An agent waiting at its prompt takes ~85 MB (its MCP servers too), and most of the reopened ones aren't used that
# day. So the thread's pane runs a small shell that waits on a pipe, then starts the agent as it would have been.
# Opening it wakes it (a client attached to it: the workspace, a VS Code kitty; or the app shows it), so does typing
# into it (type_message). An agent that runs is put to sleep only by you, in the Unused panel (put_to_sleep).
def bell(name):
    return f"{RUN}/wake-{hashlib.sha1(name.encode()).hexdigest()[:12]}"


def doze(name, script):
    """The sh -c script of a thread that sleeps, then runs `script`."""
    pipe = shlex.quote(bell(name))
    return f"printf '\\n  Asleep: it starts when you open it\\n'; rm -f {pipe}; mkfifo -m 600 {pipe}; trap : INT; read -r _ < {pipe}; " \
           f"trap - INT; rm -f {pipe}; clear; {script}"


def cant_sleep(t, state=None):
    """Why this thread's agent can't be ended now and started again later as it was ("": it can). Only Claude Code's: what's
    written in its box can be read."""
    s, name = state or load_state(), t["name"]
    rec = s.get("sessions", {}).get(name) or {}
    if t["harness"] != "claude":
        return "Only Claude Code's threads can sleep"
    if state_of(t) != "idle" or str(t.get("subs") or "0") != "0" or t.get("reported") == "background":
        return "Its agent isn't done"
    if t["attached"]:
        return "It's open in a terminal"
    if s.get("threads", {}).get(s.get("project", "")) == name:
        return "It's the thread you have open"
    if queued(name, s):
        return "A message waits in its queue"
    if not rec.get("id") or not session_exists(rec_dir(rec), "claude", rec["id"]):
        return "It has no conversation yet to come back to"
    box = claude_box(name)
    return "" if box == "" else "Something is written in its box" if box else "Something is open on its screen"


def put_to_sleep(name):
    """An idle thread's agent ended, its pane waiting as after a restart: opening it starts it on its conversation again.
    "" when it's done, else why not."""
    with typing(name):   # (nothing is being typed into it)
        t = next((t for t in threads() if t["name"] == name), None)
        if not t or (why := cant_sleep(t)):
            return why if t else "It isn't there any more"
        account, sid = t["account"] or "main", load_state()["sessions"][name]["id"]
        title = t.get("title", "")
        # asleep is said first: a pane back at a shell is an agent that quit, and its conversation would be forgotten
        agents("set-option", "-t", f"={name}:", "@agent_state", "asleep")
        for hook in WAKERS:
            agents("set-hook", "-t", f"={name}:", hook, f"run-shell -b {shlex.quote(shlex.join([BIN, 'wake', name]))}")
        script = agent_script("claude", account, session=sid)
        if agents("respawn-pane", "-k", "-t", f"={name}:", "sh", "-c", doze(name, script), "agentmux", "")[0]:
            agents("set-option", "-t", f"={name}:", "@agent_state", "")
            return "Its terminal couldn't be reached"
        agents("set-option", "-t", f"={name}:", "@agent_state", "asleep")   # (its last hook may have said something else)
        if title:
            agents("select-pane", "-t", f"={name}:", "-T", title)
    return ""


def wake(name):
    """The agent of a thread that sleeps, started. True if it slept."""
    with open(f"{bell(name)}.lock", "w") as f:   # (opened in two places at once: started once)
        fcntl.flock(f, fcntl.LOCK_EX)
        if agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}")[1].strip() != "asleep":
            return False
        end = time.time() + 2
        while True:
            try:   # (only a pipe somebody reads opens like this)
                pipe = os.open(bell(name), os.O_WRONLY | os.O_NONBLOCK)
            except OSError:
                if time.time() < end:   # its shell may still be starting
                    time.sleep(0.05)
                    continue
                t = next((t for t in threads() if t["name"] == name), None)   # it's gone: the agent is started over it
                if t:
                    restart_agent(t, t["account"] or "main")
                break
            os.write(pipe, b"\n")
            os.close(pipe)
            break
        for hook in WAKERS:
            agents("set-hook", "-u", "-t", f"={name}:", hook)
        agents("set-option", "-t", f"={name}:", "@woke", str(int(time.time())))
        agents("set-option", "-t", f"={name}:", "@agent_state", "")
    return True


WAKERS = ("client-attached", "client-session-changed")   # tmux's hooks: somebody looks at it
BOX = re.compile(r"\s*[❯>›┃]")   # the mark the agents' boxes to write in begin with
SETTLES = {"codex": 2.5}   # s its box stands before it's believed: Codex draws it first, then may ask about its hooks


def ready(name, most=45):
    """Woken if it sleeps, and until its box can be written in when it was woken a moment ago. False: it isn't there."""
    out = agents("display-message", "-p", "-t", f"={name}:", "#{@agent_state}\t#{@woke}\t#{@harness}")[1].split("\t")
    if out[0] != "asleep" and out[-1].strip() == "opencode":
        until = time.time() + 25
        while not opencode_open(screen := agents("capture-pane", "-p", "-t", f"={name}:")[1]) and not DIALOG.search(screen):
            if time.time() > until:
                return False
            time.sleep(0.2)
    if out[0] == "asleep":
        wake(name)
    elif len(out) < 2 or not out[1].strip().isdigit() or time.time() - int(out[1]) > most:
        return True
    end, seen = time.time() + most, None
    settled = SETTLES.get(out[-1].strip(), 0.6)
    while time.time() < end:
        at = agents("display-message", "-p", "-t", f"={name}:", "#{cursor_y}")[1].strip()
        rows = agents("capture-pane", "-p", "-t", f"={name}:")[1].splitlines()
        if DIALOG.search("\n".join([r for r in rows if r.strip()][-10:])):   # (it asks something first: yours to answer)
            return True
        there = at.isdigit() and int(at) < len(rows) and BOX.match(rows[int(at)])
        seen = (seen or time.time()) if there else None
        if seen and time.time() - seen > settled:   # there, and still there
            agents("set-option", "-u", "-t", f"={name}:", "@woke")
            return True
        time.sleep(0.1)
    return False


TITLES = f"{CACHE}/titles.json"   # conversation -> what its agent called it


def keep_titles(rows, sessions, had):
    """The titles of the threads that run, kept by their conversation (had: what's kept already, brought up to date)."""
    now = dict(had)
    for t in rows:
        sid, title = (sessions.get(t["name"]) or {}).get("id"), clean_title(t.get("title", ""))
        if sid and title and title != now.get(sid) and t.get("reported") != "asleep" and title not in {x[0] for x in HARNESSES.values()}:
            now.pop(sid, None)   # (a new one goes last)
            now[sid] = title
    if now != had:
        now = dict(list(now.items())[-300:])
        os.makedirs(CACHE, exist_ok=True)
        with open(f"{TITLES}.new", "w") as f:
            json.dump(now, f)
        os.replace(f"{TITLES}.new", TITLES)
    return now


def last_title(harness, rec):
    """What the agent last called that conversation, for a thread that sleeps ("" if it isn't known): as agentmuxd saw it,
    else Claude Code's file has it."""
    try:
        with open(TITLES) as f:
            seen = json.load(f).get(rec.get("id") or "-")
        if seen:
            return str(seen)
    except (OSError, ValueError, AttributeError):
        pass
    if harness != "claude" or not rec.get("id"):
        return ""
    import mmap
    path = f"{HOME}/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", rec_dir(rec)) + f"/{rec['id']}.jsonl"
    try:
        with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as m:
            end = len(m)
            while (at := m.rfind(b'"type":"ai-title"', 0, end)) >= 0:
                start, stop = m.rfind(b"\n", 0, at) + 1, m.find(b"\n", at)
                try:
                    d = json.loads(m[start:stop if stop >= 0 else len(m)])
                    if isinstance(d, dict) and d.get("type") == "ai-title":
                        return str(d.get("aiTitle") or "")
                except ValueError:
                    pass   # (the words inside a message)
                end = start
    except (OSError, ValueError):
        pass
    return ""


def new_thread(path, harness, prompt_file=None, resume=False, session=None, name=None, account=None, cwd=None, branch="", mode="",
               asleep=False, yours=False, model="", level=""):
    """A new agent thread in path running the harness: a fresh session, (resume) the latest one of
    that agent in path, or (session) that exact conversation. prompt_file's text, if given, is its
    first message (the file is removed). Quitting the agent leaves a shell in the thread. Any number
    of threads, of any agent, per project: each is its own session named <project>·<n> (name: that
    one, if it's free). account: the one it runs on (by default the harness's default account). cwd: the
    folder it runs in when that isn't the project (a worktree thread's own, its branch named). mode: the one Claude Code or agy
    starts in, model: the one it starts on, level: how hard it thinks there ("": its usual ones; starts.py). asleep: its agent only starts once it's needed (wake).
    yours: the first message is your own words (not a task from another thread), so a thread it names may be read."""
    if not name or agents("has-session", "-t", f"={name}")[0] == 0:
        name = next_name(path)
    drop_checkpoints(name, path)   # an earlier thread's of the same name
    if not session and not resume:   # a new thread: nothing left from an earlier one of that name that
        drop_subthread(name)         # ended without being closed (a crash): its subthread links, queue, marks
        if queued(name):
            set_queue(name, [])
        if marks(name):
            set_mark(name, pin=None, snooze=None, settle=None, zstep=None, shelve=None, unshelved=None)
    if yours and prompt_file and harness == "opencode":   # (the others' hooks see to it)
        import hint
        with open(prompt_file) as f:
            text = f.read()
        with open(prompt_file, "w") as f:
            f.write(hint.with_note(name, harness, text, BIN if NS else "agentmux"))
    if read_state().get("notes", {}).get(name):
        set_note(name, "")
        if read_state().get("names", {}).get(name):
            set_thread_name(name, "")
    if account not in accounts(harness):
        account = default_account(harness)
    ensure_account(harness, account)
    if not session and not resume and harness == "opencode":   # no hooks to tell its id: name it now
        session = opencode_id()
        if model:
            import starts
            starts.opencode_session(session, cwd or path, model, level)
    cmd = HARNESSES.get(harness, ("", harness))[1]
    script = agent_script(harness, account, prompt_file, resume, session, mode, model, level)
    new_session(name, cwd or path, "agent", harness, ["sh", "-c", doze(name, script) if asleep else script, "agentmux", prompt_file or ""],
                project=path, account=account)
    if asleep:
        agents("set-option", "-t", f"={name}:", "@agent_state", "asleep")
        title = last_title(harness, load_state().get("sessions", {}).get(name) or {})
        if title:
            agents("select-pane", "-t", f"={name}:", "-T", title)
        for hook in WAKERS:
            agents("set-hook", "-t", f"={name}:", hook, f"run-shell -b {shlex.quote(shlex.join([BIN, 'wake', name]))}")
    if cwd and branch:   # a worktree thread: its folder kept with its conversation, so it reopens there
        remember_session(name, path, harness, session or "", account, worktree=cwd, branch=branch)
    elif session:   # its conversation, to reopen after a restart (the others report theirs: agentmux notify)
        remember_session(name, path, harness, session, account, **({"cwd": cwd} if cwd else {}))
    return name


def opencode_id():
    """A new opencode session id made the way opencode makes them (its id.ts, "descending"): "ses_",
    the inverted millisecond time x 4096 as 6 bytes of hex, 14 random base-62 characters. opencode's
    free models refuse a session whose id isn't in that form ("only from within OpenCode")."""
    import secrets, string
    now = ~(int(time.time() * 1000) * 0x1000 + 1) & 0xFFFFFFFFFFFF
    letters = string.digits + string.ascii_uppercase + string.ascii_lowercase
    return "ses_" + f"{now:012x}" + "".join(secrets.choice(letters) for _ in range(14))


def wait_started(name, harness, timeout=3.0):
    """Until the agent runs in the thread (not the shell starting it), so it's shown working, not
    half-started. True if it did within timeout."""
    want = PROCESS.get(harness, {HARNESSES.get(harness, ("", harness))[1]})
    end = time.time() + timeout
    while time.time() < end:
        rc, pid = agents("display-message", "-p", "-t", f"={name}:", "#{pane_pid}")
        if rc == 0 and pid.isdigit() and want & children(int(pid)):
            return True
        time.sleep(0.1)
    return False


def children(pid):
    """Names of a process's children, from /proc (no process started). The thread's pane runs
    `sh -c '<agent>; exec $SHELL'`, and tmux names that pane "sh" while the agent runs under it."""
    try:
        kids = open(f"/proc/{pid}/task/{pid}/children").read().split()
    except OSError:
        return set()
    names = set()
    for k in kids:
        try:
            names.add(open(f"/proc/{k}/comm").read().strip())
        except OSError:
            pass
    return names


def has_history(path, harness):
    """True if the agent has a session to continue in path (only Claude Code's is known on disk;
    the others are assumed to, and start fresh if they don't)."""
    if harness != "claude":
        return True
    folder = f"{HOME}/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", path)
    try:
        return any(f.endswith(".jsonl") for f in os.listdir(folder))
    except OSError:
        return False


def terms_session(path):
    """The project's terminals session (regular shells), made on first use: one window per terminal,
    a split is panes in one window. agentmux shows it with the list of its terminals (termlist.py)."""
    name = f"{session_base(path)}{SEP}terms"
    if agents("has-session", "-t", f"={name}")[0] != 0:
        new_session(name, path, "terms")
    return name


# ---- projects ----------------------------------------------------------------------------------
def projects(known_threads=None):
    """Opened projects: the ones opened by hand, every @project a thread has, and the folders the VS
    Code kittys are in (open in VS Code = open here). Listed in a fixed order (state "order": each
    keeps the place it first got), so they never swap places as threads and VS Code windows come and
    go; a new one goes last. The folder all projects are in is none itself: a kitty waits there until its VS Code
    says its project (it's listed once opened by hand, or with an agent in it)."""
    seen, out = set(), []
    s = read_state()
    hand = s.get("projects", [])
    ts = threads() if known_threads is None else known_threads
    above = s.get("root")
    if above in hand or any(t["project"] == above and runs_agent(t) for t in ts):
        above = None
    for p in hand + [t["project"] for t in ts if t["project"]] + [f for _, f in pair_kittys()]:
        if p and p not in seen and p != above and os.path.isdir(p):
            seen.add(p)
            out.append(p)
    order = [p for p in s.get("order", []) if os.path.isdir(p)]
    new = [p for p in out if p not in order]
    if new or len(order) != len(s.get("order", [])):
        order += new
        update_state(order=order)
    return sorted(out, key=order.index)


_git = {}   # path -> (checked at, changes): git status is cached, the branch is read every time


# ---- checkpoints: the project's files as each turn starts (agentmux checkpoint) -----------------
# A commit object of the whole working tree (untracked files too, not ignored ones) under
# refs/agentmux/<thread>/<n>, made with a copy of the index: the agent's index, HEAD, branch, stash
# and files are never touched (only objects and that ref are written), and no index.lock is taken.
# For the Changes panel's Rewind. On for a project only once turned on (state
# "checkpoints"), and always in a worktree thread's own folder.
CKPT_KEEP = 50   # per thread; older ones are dropped
CKPT_ENV = {"GIT_AUTHOR_NAME": "agentmux", "GIT_AUTHOR_EMAIL": "agentmux@localhost",
            "GIT_COMMITTER_NAME": "agentmux", "GIT_COMMITTER_EMAIL": "agentmux@localhost"}


def git(path, *args, env=None, timeout=60):
    """(rc, stdout) of git in path, without optional locks (it never refreshes the real index)."""
    try:
        r = subprocess.run(["git", "--no-optional-locks", "-C", path, *args], capture_output=True, text=True,
                           timeout=timeout, env={**os.environ, **(env or {})})
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def ckpt_base(name):
    return "refs/agentmux/" + re.sub(r"[^A-Za-z0-9._-]", "-", name) + "/"


def checkpoints_on(path, state=None):
    return bool((state or load_state()).get("checkpoints", {}).get(path))


def set_checkpoints(path, on):
    s = load_state()
    s.setdefault("checkpoints", {})[path] = True if on else None
    s["checkpoints"] = {k: v for k, v in s["checkpoints"].items() if v}
    save_state(s)


def snapshot(path, new=True):
    """A commit of path's working tree as it is now (parent: HEAD), its id; "" if not a repo or it failed.
    new=False: without the files git doesn't know yet (to look at, never to rewind to)."""
    rc, index = git(path, "rev-parse", "--path-format=absolute", "--git-path", "index")
    if rc != 0:
        return ""
    os.makedirs(RUN, exist_ok=True)
    tmp = f"{RUN}/ckpt-{os.getpid()}.index"
    try:
        if os.path.exists(index):   # its stat data: only changed files are read again
            shutil.copyfile(index, tmp)
        env = {**CKPT_ENV, "GIT_INDEX_FILE": tmp}
        if git(path, "add", "-A" if new else "-u", "--", ".", env=env, timeout=120)[0] != 0:
            return ""
        rc, tree = git(path, "write-tree", env=env)
        if rc != 0:
            return ""
        rc, head = git(path, "rev-parse", "-q", "--verify", "HEAD")
        rc, commit = git(path, "commit-tree", "--no-gpg-sign", tree, *(["-p", head] if rc == 0 else []),
                         "-m", "agentmux checkpoint", env=CKPT_ENV)
        return commit if rc == 0 else ""
    finally:
        with contextlib.suppress(OSError):
            os.unlink(tmp)


def checkpoints(name, path):
    """[(n, commit, epoch)] of a thread's checkpoints, oldest first."""
    rc, out = git(path, "for-each-ref", "--format=%(refname:lstrip=-1) %(objectname) %(committerdate:unix)",
                  ckpt_base(name))
    rows = [l.split() for l in out.splitlines()] if rc == 0 else []
    return sorted((int(n), sha, int(t)) for n, sha, t in rows if n.isdigit())


def checkpoint(name, path):
    """A new checkpoint of the thread's folder, unless nothing changed since its last one; its number or 0."""
    commit = snapshot(path)
    if not commit:
        return 0
    have = checkpoints(name, path)
    if have and git(path, "rev-parse", f"{have[-1][1]}^{{tree}}")[1] == git(path, "rev-parse", f"{commit}^{{tree}}")[1]:
        return 0
    n = have[-1][0] + 1 if have else 1
    git(path, "update-ref", f"{ckpt_base(name)}{n:05d}", commit)
    for old_n, _, _ in have[:max(0, len(have) + 1 - CKPT_KEEP)]:
        git(path, "update-ref", "-d", f"{ckpt_base(name)}{old_n:05d}")
    return n


def checkpoint_folder(name, folder):
    """A turn starts: a checkpoint of the thread's folder, in each of its repos when it holds several."""
    for repo in git_dirs(folder) if folder else []:
        checkpoint(name, repo)


# ---- the archive: closed threads whose conversation can be reopened (state "archived", newest first) ----
ARCHIVE_KEEP = 40


def archive(name):
    """A thread being closed on purpose: its conversation kept in the archive (the home screen's Closed,
    `agentmux reopen`), if the agent told agentmux which one it was."""
    rec = load_state().get("sessions", {}).get(name) or {}
    if not rec.get("id") or not rec.get("harness"):
        return
    t = next((t for t in threads() if t["name"] == name), None)
    item = {k: rec[k] for k in ("project", "harness", "id", "account", "worktree", "branch", "cwd") if rec.get(k)}
    item.update(title=thread_title(t) if t else "", closed=int(time.time()))

    def add(s):
        old = [a for a in s.get("archived", []) if a.get("id") != item["id"]]
        s["archived"] = ([item] + old)[:ARCHIVE_KEEP]
    edit_state(add)


def archived(project, state=None):
    return [a for a in (state or load_state()).get("archived", []) if a.get("project") == project]


def unarchive(sid):
    """The archived conversation sid, taken out of the archive (None: not there)."""
    def take(s):
        items = s.get("archived", [])
        hit = next((a for a in items if a.get("id") == sid), None)
        if hit:
            s["archived"] = [a for a in items if a is not hit]
        return hit
    return edit_state(take)


def thread_dir(name):
    """The folder a thread runs in (its session's: the project, or its worktree; an app thread's, which
    has no session, from its record)."""
    app = read_state().get("app_threads", {}).get(name)
    if app:
        return app.get("worktree") or app.get("project", "")
    rc, out = agents("display-message", "-p", "-t", f"={name}:", "#{session_path}")
    return out if rc == 0 else ""


def wants_checkpoints(name, state=None):
    """The folder to checkpoint as the thread starts a turn, "" if not: a worktree thread's own folder, or
    the project when checkpoints are on for it."""
    state = state or load_state()
    rec = state.get("sessions", {}).get(name) or state.get("app_threads", {}).get(name) or {}
    if rec.get("worktree"):
        return rec["worktree"]
    folder = thread_dir(name)
    return folder if folder and checkpoints_on(folder, state) else ""


def rewind_refusal(name, path):
    """Why the thread's folder can't be rewound now ("" if it can): not while its agent works, nor while
    another running thread works in the same folder (its files would change under it)."""
    ts = threads()
    me = next((t for t in ts if t["name"] == name), None)
    if me and state_of(me) == "working":
        return "it's working: wait for its turn to end"
    for t in ts:
        if t["name"] == name or not runs_agent(t):
            continue
        folder = thread_dir(t["name"])
        if folder == path or path in nested_repos(folder):   # (there, or in the project around it)
            return f"thread #{t['name'].rsplit(SEP, 1)[-1]} works in the same folder"
    return ""


def rewind(name, path, commit):
    """The folder's files back to checkpoint commit: changed and deleted ones restored, files made since
    deleted (ignored ones, like node_modules, untouched: a checkpoint never had them). A checkpoint of now
    is made first, so the rewind itself can be undone from the same list. The index, HEAD and the
    conversation are left alone. (ok, message)."""
    why = rewind_refusal(name, path)
    if why:
        return False, why
    checkpoint(name, path)
    now = snapshot(path)
    if not now:
        return False, "couldn't read the folder's files"
    rc, made = git(path, "diff", "--no-renames", "--name-only", "--diff-filter=A", "-z", commit, now)
    rc2, err = git(path, "restore", f"--source={commit}", "--worktree", "--", ".")
    if rc2 != 0:   # a path git can't restore: say so, nothing deleted
        return False, err or "git restore failed"
    gone = 0
    for rel in filter(None, made.split("\0")):
        with contextlib.suppress(OSError):
            os.unlink(os.path.join(path, rel))
            gone += 1
    return True, "files rewound" + (f", {gone} new file{'s' * (gone != 1)} removed" if gone else "")


# ---- worktree threads: a thread in its own folder and branch (git worktree), beside the project ----
# The folders are outside the projects folder (~/code: the project list and codesync would take them for
# projects), one per project and thread number: ~/.local/share/agentmux/worktrees/<repo>-<id>/<n>.
WORKTREES = f"{os.environ.get('XDG_DATA_HOME', HOME + '/.local/share')}/agentmux{_NS}/worktrees"


def checkouts(project):
    """[(repo, its branch)] a thread in the project's own folder works on: the repo it's in (it may be a subfolder of
    it), or each one it holds (nested_repos); [] for a folder in no repo. Read from files, no process."""
    repos = nested_repos(project)
    if not repos:
        at = os.path.realpath(project or "/")
        while at != "/" and not os.path.exists(os.path.join(at, ".git")):
            at = os.path.dirname(at)
        repos = [at] if at != "/" else []
    return [(r, git_branch(r, True) or "no branch") for r in repos]


def new_worktree(project):
    """(folder to run in, branch, error): a new worktree of the project's repo on a new branch am/<repo>-<n>
    from its HEAD (named by number: no model names it). The folder is the project's place in it (the project
    may be a subfolder of the repo). A project of several repos gets a folder with a worktree of each, side by side as
    there and on the same branch name, or none at all; what else lies in the project (its AGENTS.md, a compose file) is
    linked beside them."""
    import hashlib
    repos = nested_repos(project)
    if repos:
        root = os.path.realpath(project)
    else:
        rc, root = git(project, "rev-parse", "--show-toplevel")
        if rc != 0:
            return "", "", "not a git repository"
    name = re.sub(r"[^A-Za-z0-9._-]", "-", os.path.basename(root))
    home = f"{WORKTREES}/{name}-{hashlib.sha1(root.encode()).hexdigest()[:6]}"
    n = 1
    while os.path.exists(f"{home}/{n}") or any(git(r, "rev-parse", "-q", "--verify", f"refs/heads/am/{name}-{n}")[0] == 0
                                               for r in repos or [root]):
        n += 1
    folder, branch = f"{home}/{n}", f"am/{name}-{n}"
    os.makedirs(folder if repos else home, exist_ok=True)
    made = []
    for r in repos or [root]:
        to = f"{folder}/{os.path.basename(r)}" if repos else folder
        if git(r, "worktree", "add", "-q", "-b", branch, to, "HEAD", timeout=300)[0] != 0:
            for repo, tree in made:   # (just made, nothing in them yet)
                git(repo, "worktree", "remove", tree)
                git(repo, "branch", "-D", branch)
            if repos:
                with contextlib.suppress(OSError):
                    os.rmdir(folder)
            return "", "", "git worktree add failed" + (f" in {os.path.basename(r)}" if repos else "")
        made.append((r, to))
    if not repos:
        return os.path.normpath(os.path.join(folder, os.path.relpath(project, root))), branch, ""
    for e in os.listdir(root):
        if not os.path.lexists(f"{folder}/{e}"):
            os.symlink(f"{root}/{e}", f"{folder}/{e}")
    return folder, branch, ""


def worktree_root(folder):
    """(the worktree's top folder, the main checkout's) for a folder inside a worktree."""
    top = git(folder, "rev-parse", "--show-toplevel")[1]
    common = git(folder, "rev-parse", "--path-format=absolute", "--git-common-dir")[1]
    return top, os.path.dirname(common) if common else ""


def worktrees_in(folder):
    """[(worktree's top, main checkout's, branch)] of a worktree thread's folder: its one, or one per repo of the project."""
    found = [(*worktree_root(d), git(d, "branch", "--show-current")[1]) for d in git_dirs(folder)]
    return [t for t in found if t[0] and t[1] and t[0] != t[1]]


def tidy_worktree(folder):
    """A worktree thread was closed: its worktree and branch go if nothing would be lost (no uncommitted
    change, the branch merged into the main checkout's HEAD); else both stay. Of several repos, all go or
    none does. A message saying which."""
    several, trees = nested_repos(folder), worktrees_in(folder)
    if not trees:
        return ""
    def called(top):
        return f"{os.path.basename(top)}: " if several else ""
    for top, main, branch in trees:
        if git(top, "status", "--porcelain")[1]:
            return f"worktree kept ({called(top)}uncommitted changes): {folder if several else top}"
        if branch and git(main, "merge-base", "--is-ancestor", branch, "HEAD")[0] != 0:
            return f"worktree kept: {called(top)}{branch} isn't merged ({folder if several else top})"
    if several:   # what an agent wrote beside the repos is in no git
        tops = {os.path.basename(top) for top, _, _ in trees}
        own = [e.name for e in os.scandir(folder) if not e.is_symlink() and e.name not in tops]
        if own:
            return f"worktree kept: {own[0]} is in none of its repos ({folder})"
    for top, main, branch in trees:
        if git(main, "worktree", "remove", top)[0] != 0:
            return f"worktree kept: git couldn't remove it ({top})"
        if branch:
            git(main, "branch", "-d", branch)
    if several:   # only the links to the project's own files are left
        for e in list(os.scandir(folder)):
            if e.is_symlink():
                os.unlink(e.path)
        with contextlib.suppress(OSError):
            os.rmdir(folder)
    return f"worktree {trees[0][2] or folder} removed (merged)"


def merge_worktree(folder):
    """The worktree's branch merged into the main checkout's current branch: (ok, message). Only committed
    work goes; refused while the main checkout has uncommitted changes or a thread works there (its files
    would change under it); a conflict is undone (merge --abort). Of several repos, each one's into its own:
    all are looked at first, so one that can't be merged leaves the others as they are too."""
    several, trees = nested_repos(folder), worktrees_in(folder)
    if not trees:
        return False, "not a worktree"
    def called(main):
        return f"{os.path.basename(main)}: " if several else ""
    for top, main, _ in trees:
        if git(top, "status", "--porcelain")[1]:
            return False, f"{called(main)}commit the worktree's changes first (Commit…)"
    if several:   # (those with nothing new have nothing to be refused for)
        trees = [t for t in trees if git(t[1], "merge-base", "--is-ancestor", t[2], "HEAD")[0] != 0]
        if not trees:
            return True, "nothing new to merge"
    mains = [main for _, main, _ in trees]
    for main in mains:
        if git(main, "status", "--porcelain", "--untracked-files=no")[1]:
            return False, f"{called(main)}the main checkout has uncommitted changes"
    for t in threads():
        if runs_agent(t) and state_of(t) == "working":
            at = thread_dir(t["name"])
            if not at.startswith(WORKTREES) and any(at.startswith(m) or several and at == os.path.dirname(m) for m in mains):
                return False, f"thread #{t['name'].rsplit(SEP, 1)[-1]} is working in the main checkout"
    def clash(main, branch):
        return f"{called(main)}{branch} doesn't merge cleanly into {git(main, 'branch', '--show-current')[1] or 'HEAD'}: merge it by hand"
    if several:
        for _, main, branch in trees:   # tried without touching any file
            if git(main, "merge-tree", "--write-tree", "HEAD", branch)[0] != 0:
                return False, clash(main, branch)
    done = []
    for _, main, branch in trees:
        rc, out = git(main, "merge", "--no-edit", branch, env=CKPT_ENV if not git(main, "config", "user.email")[1] else None)
        if rc != 0:
            git(main, "merge", "--abort")
            return False, clash(main, branch) + (f" ({', '.join(done)} merged)" if done else "")
        done.append(os.path.basename(main))
    into = git(mains[0], "branch", "--show-current")[1] or "HEAD"
    return True, f"{trees[0][2]} merged in {', '.join(done)}" if several else f"{trees[0][2]} merged into {into}"


# ---- the message queue: what you wrote for a thread while it worked, typed in once it's idle ----------
# state "queue": thread -> [texts], oldest first. One goes in each time the thread finishes a turn (its
# Stop hook; opencode: its screen, seen by the Threads sidebar), never while it asks you something or
# after an error. Only your own text: agentmux adds nothing to it.
def queued(name, state=None):
    return list((state or load_state()).get("queue", {}).get(name, []))


def set_queue(name, items):
    def change(s):
        q = s.setdefault("queue", {})
        if items:
            q[name] = list(items)
        else:
            q.pop(name, None)
    edit_state(change)


def unqueue(name, n, text):
    """The queue's message n taken off it. False: it isn't there any more (it was sent just now)."""
    def take(s):
        items = s.get("queue", {}).get(name) or []
        if not 0 <= n < len(items) or items[n] != text:
            return False
        del items[n]
        if not items:
            s["queue"].pop(name, None)
        return True
    return edit_state(take)


def queue_pop(name):
    """The thread's oldest queued message, taken off the queue (None: none)."""
    def take(s):
        q = s.get("queue", {})
        items = q.get(name) or []
        if not items:
            return None
        first = items.pop(0)
        if not items:
            q.pop(name, None)
        return first
    return edit_state(take)


# any dialog of any agent, wherever it's drawn: a startup one (Claude's "Trust this folder?") sits at the top
# of a tall pane, above the rows ASKS looks at
DIALOG = re.compile(r"esc to cancel|enter to confirm|enter confirm|enter continue|yes, i trust this|press a number to choose|"
                    r"esc to exit|implement this plan|permission required|allow once\s+always allow|(?:↑↓ select|⇆ tab)\s+enter \w+\s+esc dismiss|enter confirm\s+esc close|enter done\s+esc close|"
                    r"session belongs to another|copy this session to|\u2191/\u2193 navigate", re.I)


LIMIT_WAIT = re.compile(r"continuing (automatically|shortly)", re.I)   # "… at 12:20am · esc to cancel": no dialog, it takes messages
AGY_WORKS = re.compile(r"^esc to cancel\s{2,}\S.* \u00b7 ")   # agy's last line while it works, its model after it: it takes messages too


CLOSES = re.compile(r"^\s*closes in \d+ ?s\b", re.I)   # a notice of Claude Code's own ("Autocompact now defaults to…"), gone after a countdown


def notice_over(name, most=90):
    """Waits while a notice that closes by itself is on the thread's screen: it asks nothing of the work, and refusing your
    message for it left you looking for a question. Never answered here: its choices are settings of yours."""
    end = time.time() + most
    while time.time() < end:
        rows = [r for r in agents("capture-pane", "-p", "-t", f"={name}:")[1].splitlines() if r.strip()]
        if not rows or not CLOSES.match(rows[-1]):
            return
        time.sleep(0.5)


# the last row of a panel of the agent's own (CLAUDE_PANEL…), and over opencode's its name
PANEL_FOOT = re.compile(r"^(?!.*(?:\u2502|to copy|tab to browse|to scroll)).*\besc to (?:close|go back|cancel|exit)\s*$|\u00b7 esc close\s*$|enter resume\s+esc exit")
PANEL_HEAD = re.compile(r"^\s*(\S.*?\S) {10,}esc\s*$")


def foot(rows):
    """The rows right above the end of what's drawn, as one: a panel's keys, on as many rows as the pane is narrow."""
    out = []
    for r in reversed(rows):
        if r.strip():
            out.insert(0, r.strip())
        elif out:
            break
    return " ".join(" ".join(out[-4:]).split())


def shows_panel(rows):
    """It has a panel of its own open: what's typed goes into that (its search, its keys)."""
    keys_row = foot(rows)
    rows = [r for r in rows if r.strip()]
    keys = next((i for i in range(len(rows) - 1, max(-1, len(rows) - 5), -1) if rows[i].startswith("Keyboard: ")), None)   # (agy's)
    if keys is not None and re.search(r"\besc (close|go back)\b", " ".join(rows[keys:]), re.I):
        return True
    return bool(rows) and (bool(PANEL_FOOT.search(keys_row)) or any(re.search(r"enter resume\s+esc exit", r) for r in rows[-3:])
                           or any(PANEL_HEAD.match(r) for r in rows))


def shows_dialog(name):
    """True if the thread's screen shows a dialog (or can't be read): nothing is typed into it then, as
    its Enter would answer the dialog."""
    rc, screen = agents("capture-pane", "-p", "-t", f"={name}:")
    rows = [r for r in screen.splitlines() if r.strip() and not LIMIT_WAIT.search(r) and not AGY_WORKS.match(r)][-10:]   # a dialog is the last thing drawn
    return rc != 0 or bool(DIALOG.search("\n".join(rows))) or shows_panel(screen.splitlines())


def plain(text):
    """text without control characters (new lines and tabs stay). An "end of paste" code hidden in something you copied
    would end the bracketed paste early, and what follows it would be pressed as keys, Enter too."""
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]", "", re.sub(r"\r\n?", "\n", text))


@contextlib.contextmanager
def pressing(name):
    """A panel agentmux opens in the thread meanwhile isn't a question to you (CLAUDE_PANEL)."""
    agents("set-option", "-t", f"={name}:", "@pressing", "1")
    try:
        yield
    finally:
        agents("set-option", "-u", "-t", f"={name}:", "@pressing")


@contextlib.contextmanager
def typing(name, most=25):
    """One at a time types into a thread (the window, a queue, a hook): a message to one of its agents takes a few
    steps, and another's words in between would land in the wrong box."""
    with open(f"{RUN}/typing-{re.sub(r'[^A-Za-z0-9]', '-', name)}-{hashlib.sha1(name.encode()).hexdigest()[:8]}", "w") as f:
        end = time.time() + most
        while True:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.time() > end:   # (whoever holds it is stuck: better typed than lost)
                    break
                time.sleep(0.05)
        with pressing(name):
            yield


def type_message(name, text):
    """text into the thread's agent as you'd type it: pasted (bracketed, so its new lines don't send it
    early), then Enter. Not while a dialog is on its screen (False)."""
    import aside
    with typing(name, 60):   # (one that wakes takes its time)
        aside.close_card(name)   # (a side question's card open there takes the keys: the message would be lost)
        if not ready(name):
            return False
        notice_over(name)
        if shows_dialog(name) or not Tasks(name).to_main():
            return False
        return paste_message(name, text)


def send_waiting(name):
    """What you sent Claude Code while it worked, read right away: its own send-now key (Ctrl+X Ctrl+S gets through every
    terminal; Ctrl+Enter doesn't). A command that runs goes on in the background, an answer being written is cut short.
    Not while a dialog is on its screen (False)."""
    with typing(name):
        if shows_dialog(name) or not Tasks(name).to_main():
            return False
        return agents("send-keys", "-t", f"={name}:", "C-x", "C-s")[0] == 0


def claude_box(name):
    """What's written in Claude Code's own box, "" for its grey hint, None when it isn't on screen."""
    rows = agents("capture-pane", "-e", "-p", "-t", f"={name}:")[1].splitlines()
    bare = [re.sub(r"\x1b\[[0-9;:]*m", "", r) for r in rows]
    at = max((i for i, r in enumerate(bare) if r.startswith("\u276f")), default=None)
    foot = next((i for i in range(at + 1, len(bare)) if bare[i].startswith("\u2500\u2500")), None) if at is not None else None
    if foot is None:
        return None
    words = [re.sub(r"\x1b\[(?:0;)?2m.*?(?=\x1b\[(?:0|22)?m|$)", "", r) for r in rows[at:foot]]
    said = "\n".join(re.sub(r"\x1b\[[0-9;:]*m", "", r) for r in words)[1:].strip()
    return "" if said == "Press up to edit queued messages" else said


def take_waiting(name):
    """What you sent Claude Code that it hasn't read, taken back out of its own queue to be changed: (your messages, why
    not). Its \u2191 puts all of them in its box (never only one), its log says each word for word, then the box is emptied by
    keys that do nothing in an empty one: Ctrl+C or Esc would stop its work."""
    import aside
    rec = load_state().get("sessions", {}).get(name) or {}
    log = conversation_file("claude", rec_dir(rec), rec["id"]) if rec.get("harness") == "claude" and rec.get("id") else None
    with typing(name):
        aside.close_card(name)
        if not log or not os.path.exists(log) or shows_dialog(name) or not Tasks(name).to_main():
            return [], "The agent has a question or a menu open. Answer that first."
        if claude_box(name) != "":   # (it would be taken for a message of the queue)
            return [], "Something is written in the agent's own box. Send or clear that first."
        begun = os.path.getsize(log)
        def back():
            with open(log, "rb") as f:
                f.seek(begun)
                lines = f.read().split(b"\n")[:-1]
            return [d for d in (json.loads(l) for l in lines if b'"queue-operation"' in l) if d.get("operation") == "popAll"]
        agents("send-keys", "-t", f"={name}:", "Up")
        took = Tasks.until(back, 2) or []
        if took:   # (one line each: all of them written)
            time.sleep(0.15)
            took = back()
        if any(not isinstance(d.get("content"), str) for d in took):   # (a version that doesn't say them: left where you can see them)
            return [], "It's in the agent's own box now: change it on its screen."
        end = time.time() + 8
        while claude_box(name) and time.time() < end:   # (nothing taken: it had read them, and \u2191 brought up an old one)
            was = claude_box(name)
            agents("send-keys", "-t", f"={name}:", "C-e", "C-k", "C-u", "BSpace")
            Tasks.until(lambda: claude_box(name) != was, 0.4)
    said = [t for t in (_prompt(d["content"]) for d in took) if t]
    return said, "" if said else "The agent has just read it."


def stop_agent(name):
    """What it does stopped, as Esc in its own window does (opencode wants it twice, the second within seconds)."""
    import aside
    aside.close_card(name)   # (a side question's card open there: Esc would only close that)
    agents("send-keys", "-t", f"={name}:", "Escape")
    end = time.time() + 0.8
    while agents("display-message", "-p", "-t", f"={name}:", "#{@harness}")[1].strip() == "opencode" and time.time() < end:
        time.sleep(0.08)
        if re.search(r"esc ag.*errupt", agents("capture-pane", "-p", "-t", f"={name}:")[1]):
            agents("send-keys", "-t", f"={name}:", "Escape")
            break


def pieces(text):
    """text in pastes of at most two line breaks and 600 characters. Claude Code takes a longer one for something copied
    from elsewhere and tells the agent so (PASTED): your own message isn't. A cut falls inside a word, not before it: a
    piece that is only an image's path would be taken as the image."""
    out, piece, breaks, since = [], "", 0, 0   # since: characters after the last line break
    for c in text:
        if breaks == 2 and (c == "\n" or since == 3) or len(piece) == 600:
            out.append(piece)
            piece, breaks, since = "", 0, 0
        piece += c
        breaks, since = (breaks + 1, 0) if c == "\n" else (breaks, since + 1)
    return out + [piece]


def paste_message(name, text):
    text = plain(text)
    claude = (load_state().get("sessions", {}).get(name) or {}).get("harness") == "claude"
    buffer = f"agentmux-queue-{name}"   # (its own: two messages sent at once to two threads would swap places in one)
    for piece in pieces(text) if claude and len(text) <= 8000 else [text]:   # (longer: it is a paste, and folded on its screen)
        try:
            subprocess.run(AGENTS + ["load-buffer", "-b", buffer, "-"], input=piece.encode(), timeout=5)
        except (OSError, subprocess.SubprocessError):
            return False
        agents("paste-buffer", "-p", "-d", "-b", buffer, "-t", f"={name}:")
    opencode = agents("display-message", "-p", "-t", f"={name}:", "#{@harness}")[1].strip() == "opencode"
    if opencode and not opencode_has(name, text):
        return False
    time.sleep(0.3)   # the agent takes the paste in before the Enter that sends it
    rows = [r for r in agents("capture-pane", "-p", "-t", f"={name}:")[1].splitlines() if r.strip()]
    if rows and re.match(r"\s*enter (confirm|continue)\b", rows[-1]):   # a question came up meanwhile: that Enter would answer it
        return False
    if agents("send-keys", "-t", f"={name}:", "Enter")[0] != 0:
        return False
    return not opencode or opencode_took(name, text)


def opencode_open(screen):
    """Whether opencode takes a message now. Just started, it shows its box seconds before it has its model: what's typed
    before is lost, and Enter opens its sign-in instead. Nor while a menu lies over the box (its lower edge is broken)."""
    rows = screen.splitlines()
    foot = next((n for n in range(len(rows) - 1, 0, -1) if re.match(r"\s*\u2579\u2580", rows[n])), 0)
    return bool(foot and re.match(r"\s*\u2579\u2580+(?!.*\u2580)", rows[foot]) and " \u00b7 " in rows[foot - 1] and "No provider" not in rows[foot - 1])


def opencode_box(rows):
    """What's written in opencode's box: the last block with a bar at its left, without the line of its model under it."""
    foot = next((n for n in range(len(rows) - 1, -1, -1) if rows[n].lstrip().startswith("\u2579")), 0)
    out = []
    for r in reversed(rows[:foot]):
        if not r.lstrip().startswith("\u2503"):
            break
        out.append(r.lstrip()[1:].strip())
    return " ".join(reversed(out[1:])).strip()


def opencode_holds(name, text):
    """Whether text is in opencode's box, whole or as the mark it puts for a longer one."""
    box = opencode_box(agents("capture-pane", "-p", "-t", f"={name}:")[1].splitlines())
    return "[Pasted ~" in box or " ".join(text.split())[:16] in box


def opencode_has(name, text):
    end = time.time() + 4
    while time.time() < end:
        if opencode_holds(name, text):
            return True
        time.sleep(0.1)
    return False


def opencode_took(name, text):
    """Whether opencode sent what was typed. Just started, it lets an Enter go by (the message stayed in its box, unsent):
    then once more, until the box is empty."""
    end = time.time() + 12
    while time.time() < end:
        time.sleep(0.4)
        if not opencode_holds(name, text):
            return True
        if not opencode_open(agents("capture-pane", "-p", "-t", f"={name}:")[1]):
            return False
        agents("send-keys", "-t", f"={name}:", "Enter")
    return False


class Tasks:
    """Claude Code's own /tasks on a thread's screen: where you open one of the agents it started, to write to it or
    to stop it. Each screen is checked before the next key."""

    def __init__(self, name):
        self.name = name

    def rows(self):
        return agents("capture-pane", "-p", "-J", "-t", f"={self.name}:")[1].rstrip().splitlines()

    def press(self, *keys):
        agents("send-keys", "-t", f"={self.name}:", *keys)

    @staticmethod
    def until(test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            got = test()
            if got:
                return got
            time.sleep(0.05)
        return None

    # what it shows: an agent's conversation has a "main" to go back to, above the agents, under its box
    def away(self):
        return any(re.match(r"^\s*(❯ )?◯ main\b", r) for r in self.rows()[-14:])

    def shown(self):
        """The agent whose conversation is open: "its kind  its title  …"."""
        return next((r.split("●", 1)[1].strip() for r in self.rows()[-14:] if re.match(r"^\s*(❯ )?● (?!main\b)", r)), "") if self.away() else ""

    def to_main(self):
        """Back to the thread's own conversation, through the list under the box (Esc would stop an agent at work)."""
        if not self.away():
            return True
        on = lambda: any(re.match(r"^\s*❯ ◯ main\b", r) for r in self.rows()[-14:])
        for _ in range(4):
            if on():
                break
            self.press("Down")
            self.until(on, 0.7)
        if not on():
            return False
        self.press("Enter")
        return bool(self.until(lambda: not self.away(), 4))

    def panel(self):
        """The rows of /tasks (or of the one task it opened at once), [] when it isn't up."""
        rows = self.rows()
        if not rows or "esc to close" not in rows[-1]:
            return []
        at = max((i for i, r in enumerate(rows) if r.startswith("▔")), default=None)
        return [r for r in rows[at + 1:] if r.strip()] if at is not None else []

    def details(self):
        """The one agent whose details /tasks shows ("" if it's a list, or not up). Read once: it can go in between."""
        rows = self.panel()
        return rows[0].strip() if rows and "to go back" in rows[-1] else ""

    def listed(self):
        rows = self.panel()
        return bool(rows) and "to go back" not in rows[-1]

    def leave(self, why):
        for _ in range(3):   # only while it's up: a further Esc would stop the thread
            if not self.panel():
                break
            self.press("Escape")
            self.until(lambda: not self.panel(), 0.6)
        return why

    @staticmethod
    def called(row, title):
        """A row of the list is that agent's (its name may be cut)."""
        said = re.split(r"\s{2,}", re.sub(r"^\s*(❯)?\s*([^\w\s\"'(\[]\s+)?", "", row).strip())[0]
        return said == title or said.endswith("…") and len(said) > 8 and title.startswith(said[:-1])

    def open(self, title):
        """title's conversation on the screen: None, or why not."""
        gone = f"Claude Code no longer lists \u201c{title}\u201d (it lists those of this run of the thread)"
        title = " ".join(title.split())
        boxes = [r for r in self.rows() if r.startswith("❯")]
        if boxes and boxes[-1][1:].strip():   # a draft in its own box would get /tasks added to it
            self.press("C-c")
            time.sleep(0.2)
            self.until(lambda: not any("again to exit" in r for r in self.rows()), 3)
        self.press("-l", "/tasks")
        if not self.until(lambda: any(r.startswith("❯") and r[1:].strip() == "/tasks" for r in self.rows()), 5):
            return "Claude Code didn't answer: try again in a moment"
        time.sleep(0.4)   # (its list of commands)
        self.press("Enter")
        if not self.until(self.panel, 8):
            return "Claude Code didn't open its /tasks"
        time.sleep(0.2)
        one = self.details()
        if one:   # only one runs: it's opened at once
            if one == title:
                return self.foreground(title)
            self.press("Left")
            if not self.until(self.listed, 3):
                return self.leave("Claude Code's /tasks looked different than expected")
        chosen = lambda: next((r for r in self.panel() if r.lstrip().startswith("❯")), "")
        if not any(self.called(r, title) for r in self.panel()):   # among the earlier ones, folded away
            if not self.choose(chosen, lambda r: "Earlier in this session" in r):
                return self.leave(gone)
            self.press("Enter")
            if not self.until(lambda: any(self.called(r, title) for r in self.panel()), 2) \
                    and not self.choose(chosen, lambda r: self.called(r, title)):
                return self.leave(gone)
        if sum(self.called(r, title) for r in self.panel()) > 1:
            return self.leave(f"Two agents are called \u201c{title}\u201d: open the right one on the thread's own screen (/tasks)")
        if not self.choose(chosen, lambda r: self.called(r, title)):
            return self.leave(gone)
        self.press("Enter")
        if not self.until(lambda: self.away() or self.details(), 4):
            return self.leave("Claude Code didn't open that agent")
        return self.foreground(title)

    def choose(self, chosen, wanted):
        for key in ("Down", "Up"):
            for _ in range(80):
                was = chosen()
                if wanted(was):
                    return True
                self.press(key)
                if not self.until(lambda: chosen() != was, 0.4):
                    break   # its end
        return False

    def foreground(self, title):
        """From an agent at work, its details, into its conversation; checked to be the one meant."""
        if not self.away():
            self.press("f")
            if not self.until(self.away, 4):
                return self.leave("Claude Code didn't open that agent")
        if not self.until(lambda: title[:30] in " ".join(self.shown().split()), 2):
            self.to_main()
            return "Claude Code opened another agent: nothing was sent"
        return None


def message_agent(name, title, text):
    """text to one of the agents Claude Code started in the thread, in that agent's own conversation (text None: it's
    stopped). None, or what stopped it. Claude Code then tells the thread what the agent answers, as after its task."""
    if text and re.match(r"/[\w:-]+(\s|$)", text):   # (/clear, /model…: they'd act on the whole thread)
        return "Commands go to its thread: an agent takes messages only"
    with typing(name, 60):
        if not ready(name):
            return "Its thread is still starting"
        if shows_dialog(name):
            return "A dialog is open in its thread: answer that first"
        on = Tasks(name)
        if not on.to_main():
            return "The thread's own screen is busy with something else: look at it (Ctrl+T)"
        why = on.open(title)
        if why:
            return why
        if text is None:
            if any("esc to stop" in r for r in on.rows()[-14:]):
                on.press("Escape")
                on.until(lambda: not any("esc to stop" in r for r in on.rows()[-14:]), 3)
        elif not paste_message(name, text):
            why = "It couldn't be typed in"
        else:
            on.until(lambda: any(r.startswith("❯ Message @") for r in on.rows()[-14:]), 3)   # taken: its box is empty again
        if not on.to_main():
            return why or "Sent, but the thread's own screen still shows the agent: go back to main there"
        return why


def rewind_chat(name, text, later):
    """Claude Code taken back to before your message `text` with its own /rewind (the conversation only: the files stay
    as they are), its box left empty. later: your messages after it, to tell it from others that begin the same. Each
    screen is checked before the next key; None, or what stopped it (then nothing was changed)."""
    squeeze = lambda s: " ".join(s.split())
    first = lambda s: squeeze((s.strip().split("\n") or [""])[0])
    screen = lambda: agents("capture-pane", "-p", "-J", "-t", f"={name}:")[1].splitlines()
    press = lambda *keys: agents("send-keys", "-t", f"={name}:", *keys)
    def menu():
        """The dialog's rows, under its title (the chat above it can say anything)."""
        rows = screen()
        at = max((i for i, r in enumerate(rows) if r.strip() == "Rewind"), default=None)
        return rows[at + 1:] if at is not None else []
    def until(test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            got = test()
            if got:
                return got
            time.sleep(0.05)
        return None
    def leave(why):
        for _ in range(3):   # back a screen, then out; never one more: Esc twice opens it again
            if not menu():
                break
            press("Escape")
            time.sleep(0.4)
        return why
    chosen = lambda: next((r.split("❯", 1)[1].strip() for r in menu() if r.lstrip().startswith("❯")), None)
    if shows_dialog(name):
        return "A dialog is open in it: answer that first"
    boxes = [r for r in screen() if r.startswith("❯")]
    if boxes and boxes[-1][1:].strip():   # a draft in its own box would get /rewind added to it
        press("C-c")
        time.sleep(0.2)
        until(lambda: not any("again to exit" in r for r in screen()), 3)
    press("-l", "/rewind")
    if not until(lambda: any(r.startswith("\u276f") and r[1:].strip() == "/rewind" for r in screen()), 5):
        return "Claude Code didn't answer: try again in a moment"
    time.sleep(0.4)   # (its list of commands)
    press("Enter")
    if not until(lambda: any("to the point before" in r for r in menu()) and chosen(), 10):
        return leave("Claude Code didn't open its /rewind")
    skip = None
    for _ in range(300):
        was = menu()
        press("Up")
        if not until(lambda: menu() != was, 1):
            return leave("Claude Code's /rewind doesn't list that message (compacted since?)")
        row = squeeze(chosen() or "").rstrip("…").strip()
        if not row or not first(text).startswith(row):
            continue
        if skip is None:
            skip = sum(first(l).startswith(row) for l in later)
        if skip:
            skip -= 1
            continue
        break
    else:
        return leave("That message is too far back")
    press("Enter")
    if not until(lambda: any("before you sent this message" in r for r in menu()), 3):
        return leave("Claude Code's /rewind looked different than expected")
    quoted = squeeze(" ".join(r.split("│", 1)[1] for r in menu() if r.lstrip().startswith("│")))
    if first(text)[:40] not in quoted:
        return leave("Claude Code's /rewind showed another message")
    pick = next((m.group(1) for r in menu() if (m := re.search(r"(\d)\. Restore conversation\s*$", r))), None)
    if not pick:
        return leave("Claude Code can't go back to that message")
    press("-l", pick)
    if not until(lambda: not menu(), 5):
        return leave("Claude Code didn't go back")
    time.sleep(0.4)   # it puts the old words in its box: out again
    press("C-c")
    time.sleep(0.3)
    return None


# ---- subthreads: one agent hands a task to another (agentmux spawn), listed under it --------------
# state "subthreads": child -> {"parent": thread, "report": its reply still owed to the parent};
# "spawned": parent -> times of its spawn / tell requests (the hourly limit). Loops can't happen: a
# subthread can't spawn (depth 1), each request is reported once, and reports never ask for more.
SUB_WAITING, SUB_PER_HOUR = 3, 10
REPLIES = f"{CACHE}/replies"


def parent_of(name, state=None):
    return ((state or load_state()).get("subthreads", {}).get(name) or {}).get("parent", "")


def subthreads_of(name, state=None, ts=None):
    """The open threads name handed tasks to, oldest first."""
    live = {t["name"] for t in (threads() if ts is None else ts)}
    return [c for c, r in (state or load_state()).get("subthreads", {}).items()
            if r.get("parent") == name and c in live]


def sub_refusal(parent, state, ts):
    """Why parent can't hand out a task now (None: it can)."""
    if parent_of(parent, state):
        return "a subthread can't hand tasks on: put what you need in your reply instead"
    owed = [c for c in subthreads_of(parent, state, ts) if state["subthreads"][c].get("report")]
    if len(owed) >= SUB_WAITING:
        return f"{SUB_WAITING} subthreads are still working for you: wait for their replies, or ask the user"
    recent = [x for x in state.get("spawned", {}).get(parent, []) if x > time.time() - 3600]
    if len(recent) >= SUB_PER_HOUR:
        return f"{SUB_PER_HOUR} tasks handed out in the last hour: ask the user before giving out more"
    return None


def owe_reply(parent, child):
    """child now works on a task from parent: its next finished turn is reported (once)."""
    def change(s):
        now = time.time()
        spawned = s.setdefault("spawned", {})
        spawned[parent] = [x for x in spawned.get(parent, []) if x > now - 3600] + [now]
        s.setdefault("subthreads", {})[child] = {"parent": parent, "report": True}
    edit_state(change)


def spawn(parent, harness, text, worktree=False):
    """A new thread of harness working on text for thread parent, in its folder (worktree: one of its
    own): (name, None), or (None, why not). The agent is its own interactive CLI, as any thread."""
    ts = threads()
    p = next((t for t in ts if t["name"] == parent), None)
    if not p:
        return None, "not in an agentmux thread"
    if harness not in dict(installed_harnesses()):
        return None, f"{harness} isn't installed: " + ", ".join(k for k, _ in installed_harnesses())
    why = sub_refusal(parent, load_state(), ts)
    if why:
        return None, why
    project, branch = p["project"], ""
    cwd = thread_dir(parent) or project
    if worktree:
        cwd, branch, err = new_worktree(project)
        if err:
            return None, f"no worktree: {err}"
    os.makedirs(RUN, exist_ok=True)   # given on its command line (the thread's script removes the file)
    fd, prompt_file = tempfile.mkstemp(prefix="prompt-", dir=RUN)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    name = new_thread(project, harness, prompt_file, cwd=None if cwd == project else cwd, branch=branch)
    agents("set-option", "-t", f"={name}:", "@parent", parent)
    owe_reply(parent, name)
    return name, None


def report(child, error=""):
    """child's turn ended: if a reply is owed, it goes to a file and one line into the parent's queue
    (typed in when the parent is idle). The parent, or None if nothing was owed."""
    def take(s):
        r = s.get("subthreads", {}).get(child)
        if not r or not r.get("report"):
            return None
        r["report"] = False
        r["reported"] = time.time()   # its "Finished" notification is left out: the parent got the reply
        return r["parent"]
    parent = edit_state(take)
    if not parent:
        return None
    rec = load_state().get("sessions", {}).get(child) or {}
    harness = rec.get("harness") or agents("display-message", "-p", "-t", f"={child}:", "#{@harness}")[1]
    head = f"[agentmux] subthread #{child.rsplit(SEP, 1)[-1]} ({harness})"
    if error:
        line = f"{head} stopped with an error: {' '.join(error.split())[:200]}"
    else:
        text = last_reply(harness, rec) if rec.get("id") else ""
        if text:
            os.makedirs(REPLIES, exist_ok=True)
            path = f"{REPLIES}/{child}.md"
            with open(path, "w") as f:
                f.write(text.rstrip() + "\n")
            line = f"{head} finished. Its reply ({len(text.split())} words): {path}"
        else:
            line = f"{head} finished, but its reply couldn't be read: the user can show you thread #{child.rsplit(SEP, 1)[-1]}"
    set_queue(parent, queued(parent) + [line])
    return parent


def drop_subthread(name):
    """A thread closed: as a child, its owed reply and reply file go; as a parent, its children stay
    as ordinary threads. What it may read, and who may read it, goes too."""
    import across
    across.forget(name)
    def change(s):
        subs = s.get("subthreads", {})
        subs.pop(name, None)
        for c in [c for c, r in subs.items() if r.get("parent") == name]:
            subs.pop(c)
        s.get("spawned", {}).pop(name, None)
    st = load_state()
    kids = [c for c, r in st.get("subthreads", {}).items() if r.get("parent") == name]
    for c in kids:   # their mark goes: they're ordinary threads now, free to hand out tasks
        agents("set-option", "-u", "-t", f"={c}:", "@parent")
    if name in st.get("subthreads", {}) or kids:
        edit_state(change)
    with contextlib.suppress(OSError):
        os.remove(f"{REPLIES}/{name}.md")


def drop_checkpoints(name, path):
    """Forget a thread's checkpoints (it's closed, or its name is used again)."""
    for repo in git_dirs(path):
        for n, _, _ in checkpoints(name, repo):
            git(repo, "update-ref", "-d", f"{ckpt_base(name)}{n:05d}")


REPOS_MAX = 8   # more than this side by side is a folder of projects (~/code), not one project
_nested = {}    # path -> (looked at, its repos)


def nested_repos(path, max_age=15):
    """The repos directly inside a project folder that isn't in one itself (backend and frontend side by side),
    by name; [] for a folder in a repo, one with none, and one with more than REPOS_MAX."""
    now, hit = time.time(), _nested.get(path)
    if hit and now - hit[0] < max_age:
        return list(hit[1])
    top = at = os.path.realpath(path or "/")
    while at != "/" and not os.path.exists(os.path.join(at, ".git")):
        at = os.path.dirname(at)
    found = []
    if at == "/" and top != "/":
        with contextlib.suppress(OSError), os.scandir(top) as it:
            found = sorted((e.path for e in it if not e.name.startswith(".") and e.name != "node_modules"
                            and e.is_dir(follow_symlinks=False) and os.path.exists(os.path.join(e.path, ".git"))), key=str.lower)
    found = found if len(found) <= REPOS_MAX else []
    _nested[path] = (now, found)
    return list(found)


def git_dirs(path):
    """Where git is asked about a folder: the folder itself, or each repo inside it (nested_repos)."""
    return nested_repos(path) or [path]


def repos_text(repos, whole=False):
    """The branches of a project's repos in a few words: "dev \u00b7 2 repos" when all are on one, else each with its own."""
    on = [(os.path.basename(r), git_branch(r, whole) or "no branch") for r in repos]
    if len(on) > 1 and len({b for _, b in on}) == 1:
        return f"{on[0][1]} \u00b7 {len(on)} repos"
    return " \u00b7 ".join(f"{n} {b}" for n, b in on)


def git_branch(path, whole=False):
    """The checked-out branch (or short commit), read from .git/HEAD: no process. whole: with what's before its last /."""
    git = os.path.join(path, ".git")
    try:
        if os.path.isfile(git):   # a worktree / submodule: "gitdir: <path>"
            gd = open(git).read().split(":", 1)[1].strip()
            git = gd if os.path.isabs(gd) else os.path.join(path, gd)
        head = open(os.path.join(git, "HEAD")).read().strip()
    except (OSError, IndexError):
        return ""
    return (head[16:] if whole else head.rsplit("/", 1)[-1]) if head.startswith("ref: refs/heads/") else head[:7]


def git_status(path, max_age=30, wait=True):
    """{changes: files with uncommitted changes, ahead / behind: commits against the upstream} from one
    `git status`, at most once per max_age seconds; None for a folder that isn't a repo. wait=False:
    what's known (maybe old, None if nothing yet), without running git: the sidebars draw with that and
    ask again in a thread (git_stale)."""
    now = time.time()
    hit = _git.get(path)
    if hit and now - hit[0] < max_age or not wait:
        return hit[1] if hit else None
    # --no-optional-locks: a plain status refreshes .git/index, which codesync then saw as a change
    rc, out = run(["git", "--no-optional-locks", "-C", path, "status", "--porcelain=v2", "--branch", "--untracked-files=normal"], timeout=2)
    st = None
    if rc == 0:
        st = {"changes": 0, "ahead": 0, "behind": 0}
        for line in out.splitlines():
            if line.startswith("# branch.ab "):
                a, b = line.split()[2:4]
                st["ahead"], st["behind"] = int(a), -int(b)
            elif not line.startswith("#"):
                st["changes"] += 1
    _git[path] = (now, st)
    return st


def git_stale(path, max_age=30):
    """True if git_status(path) would run git now."""
    hit = _git.get(path)
    return not hit or time.time() - hit[0] >= max_age


def on_screen():
    """True if agentmux can be seen: its window (class agentmux) is on a workspace a screen shows, or a
    tmux client is attached to it somewhere else (another terminal). Asked over Hyprland's socket (no
    process). True whenever that can't be told (no Hyprland), so nothing is ever left stale by mistake."""
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hypr"))
    try:
        import hyprsock
        clients, monitors = hyprsock.query("clients"), hyprsock.query("monitors")
    except Exception:
        return True
    if not isinstance(clients, list) or not isinstance(monitors, list):
        return True
    shown = {m.get("activeWorkspace", {}).get("id") for m in monitors} | \
            {m.get("specialWorkspace", {}).get("id") for m in monitors if m.get("specialWorkspace", {}).get("id")}
    mine = [c for c in clients if c.get("class") == "agentmux"]
    if mine:
        return any(c.get("workspace", {}).get("id") in shown and not c.get("hidden") for c in mine)
    return bool(app("list-clients", "-F", "#{client_name}")[1].strip())   # attached in another terminal


# ---- agentmux on the bar (waybar's custom/agentmux: cats BAR on signal BAR_SIGNAL) ---------------------
BAR, BAR_SIGNAL = f"{RUN}/bar.json", 15
BAR_ICON = "\U000f06a9"   # robot, as the Threads header
BAR_WORD = {"needs": "needs you", "error": "failed", "done": "finished", "working": "working"}


def _markup(text):
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def bar_update(rows):
    """The bar's agentmux icon from [(state, thread, title)] of every thread: red with a count when some
    need you or failed, amber when some finished unseen, green while agents work, hidden otherwise. Written
    (and waybar signalled) only when it changed: the sidebars call this on every redraw."""
    count = {k: sum(st == k for st, _, _ in rows) for k in BAR_WORD}
    urgent = count["needs"] + count["error"]
    cls, n = (("needs", urgent) if urgent else ("done", count["done"]) if count["done"]
              else ("working", count["working"]) if count["working"] else ("", 0))
    lines = [f"<b>Agents</b>  <span alpha='55%'>Ctrl+Alt+U</span>"]
    for st in ("needs", "error", "done", "working"):
        for _, t, title in [r for r in rows if r[0] == st][:6]:
            where = f"{project_name(t['project'])} #{t['name'].rsplit(SEP, 1)[-1]}"
            lines.append(_markup(f"{BAR_WORD[st]}: {where}" + (f" · {title[:40]}" if title else "")))
    lines.append("Click: the next one that needs you" if urgent or count["done"] else "Click: agentmux")
    text = json.dumps({"text": f"{BAR_ICON} {n}" if n else "", "class": cls, "tooltip": "\n".join(lines)})
    try:
        if open(BAR).read() == text:
            return
    except OSError:
        pass
    os.makedirs(RUN, exist_ok=True)
    tmp = f"{BAR}.{os.getpid()}"   # each its own: both sidebars may write at the same moment
    with open(tmp, "w") as f:      # runtime folder, not a dotfiles link: swapped in whole
        f.write(text)
    os.replace(tmp, BAR)
    if not NS:   # a sandbox has no bar of its own
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "hypr"))
        try:
            import waybarsig
            waybarsig.send(BAR_SIGNAL)
        except Exception:
            pass


def in_vscode(path):
    """True if a VS Code window (its kitty-pair kitty) is working in path."""
    return any(f.rstrip("/") == path.rstrip("/") and os.path.exists(sock) for sock, f in pair_kittys())


def projects_root():
    """The folder the project picker opens at (chosen on first use, state "root"); None if unset or gone."""
    root = read_state().get("root")
    return root if root and os.path.isdir(root) else None


def set_projects_root(path):
    update_state(root=path)


# ---- the VS Code kittys (kitty-pair) -----------------------------------------------------------
KRUN = os.environ.get("XDG_RUNTIME_DIR", "/tmp")


def pair_kittys():
    """[(socket, folder)] of the kittys beside VS Code windows that are still running (none to a
    sandbox: they show the real agentmux's threads). Looked at again when the runtime folder changes
    (a kitty came or went) or after 5 s (a .folder file rewritten in place): the Projects sidebar asks
    for every project on every redraw."""
    hit = _memo.get("kittys")
    stamp = (os.stat(KRUN).st_mtime_ns if os.path.isdir(KRUN) else 0, int(time.time() // 5))
    if hit and hit[0] == stamp:
        return hit[1]
    out = _pair_kittys()
    _memo["kittys"] = (stamp, out)
    return out


def _pair_kittys():
    out = []
    if NS:
        return out
    for sock in sorted(os.listdir(KRUN)):
        if not sock.startswith("kitty-pair-") or "." in sock:
            continue
        path = f"{KRUN}/{sock}"
        try:
            folder = open(path + ".folder").read().strip()
        except OSError:
            continue
        out.append((path, folder))
    return out


def kitty(sock, *args, timeout=5):
    return run(["kitty", "@", "--to", f"unix:{sock}", *args], timeout=timeout)


def pair_for(path):
    """The socket of the VS Code kitty working in path, or None."""
    for sock, folder in pair_kittys():
        if folder.rstrip("/") == path.rstrip("/") and kitty(sock, "ls", timeout=2)[0] == 0:
            return sock
    return None


def unshared_agents(path):
    """Agents running straight in a VS Code kitty for path (not in tmux): what Adopt can take in.
    [(socket, window id, title, harness)]"""
    out = []
    for sock, folder in pair_kittys():
        if folder.rstrip("/") != path.rstrip("/"):
            continue
        rc, raw = kitty(sock, "ls", timeout=2)
        if rc != 0:
            continue
        try:
            data = json.loads(raw)
        except ValueError:
            continue
        for osw in data:
            for tab in osw["tabs"]:
                for w in tab["windows"]:
                    names = {os.path.basename(p["cmdline"][0]) for p in w.get("foreground_processes", []) if p.get("cmdline")}
                    if "tmux" in names:
                        continue
                    harness = next((h for h, (_, cmd) in HARNESSES.items() if cmd in names), None)
                    if harness:
                        out.append((sock, w["id"], w.get("title", ""), harness))
    return out


def show_in_pair(name, path):
    """Open the thread as a new tab in the project's VS Code kitty (if there is one): synced both ways."""
    sock = pair_for(path)
    if sock:
        kitty(sock, "launch", "--type=tab", "--cwd", path, *AGENTS, "attach", "-t", f"={name}")
    return bool(sock)


# ---- adopt -------------------------------------------------------------------------------------
def claude_session(cwd, title):
    """The Claude Code session id whose ai-title is title, in cwd's project folder; newest first."""
    folder = f"{HOME}/.claude/projects/" + re.sub(r"[^A-Za-z0-9]", "-", cwd)
    want = f'"aiTitle":{json.dumps(clean_title(title))}'
    try:
        files = sorted((f for f in os.listdir(folder) if f.endswith(".jsonl")),
                       key=lambda f: os.path.getmtime(f"{folder}/{f}"), reverse=True)
    except OSError:
        return None
    for f in files:
        try:
            with open(f"{folder}/{f}", errors="replace") as fh:
                if want in fh.read():
                    return f.removesuffix(".jsonl")
        except OSError:
            continue
    return None


def adopt(sock, window_id, title, harness, path):
    """Restart an agent running straight in a VS Code kitty inside tmux, same conversation:
    /exit it, start a tmux thread in that same kitty tab, resume the session there.
    Returns (thread name, message)."""
    resume = ""
    if harness == "claude":
        sid = claude_session(path, title)
        resume = f"claude --resume {sid}" if sid else "claude --continue"
    else:
        resume = HARNESSES[harness][1]
    match = f"id:{window_id}"
    kitty(sock, "send-text", "--match", match, "/exit\r")
    for _ in range(40):   # wait for its shell prompt (up to 10 s)
        time.sleep(0.25)
        rc, raw = kitty(sock, "ls", "--match", match, timeout=2)
        try:
            w = json.loads(raw)[0]["tabs"][0]["windows"][0]
            names = {os.path.basename(p["cmdline"][0]) for p in w.get("foreground_processes", []) if p.get("cmdline")}
        except (ValueError, IndexError, KeyError):
            names = set()
        if names and names <= SHELLS:
            break
    else:
        return None, "It didn't exit (busy?). Nothing was changed after /exit."
    name = next_name(path)
    new_session(name, path, "agent", harness)
    agents("send-keys", "-t", f"={name}:", resume, "Enter")
    attach = " ".join(AGENTS + ["attach", "-t", f"={name}"])
    kitty(sock, "send-text", "--match", match, f"\x15{attach}\r")
    return name, f"Adopted as {name}: {resume}"
