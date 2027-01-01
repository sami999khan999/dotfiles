"""oldthreads.py: every conversation the agents keep on this PC and every plan they wrote, for the Threads panel
(panels/threadsgui.py): listed by project, deleted by hand or by themselves after a while. No GTK here.

  oldthreads.py            what there is, by project
  oldthreads.py clean      (agentmux-clean.timer, once a day while it's switched on) delete what wasn't used for the time set
  oldthreads.py clean -n   what that would delete now

Never deleted: a thread that is open (also in a closed project: it comes back with it), one an agent runs now, one used in
the last minutes, and Claude's memories, which lie beside its conversations. The tokens are counted first (tokens): the
usage outlives the log. Codex, opencode and Antigravity delete theirs with their own command, since each keeps a database
of them; Claude Code has none, its files of that conversation go.

Claude Code deletes conversations and plans by itself after 30 days, open threads' too (cleanupPeriodDays). keep_claudes()
sets that so far off that only what's chosen here counts; it's done when you use the panel's switch, never unasked."""
import glob, json, os, re, shutil, sqlite3, subprocess, sys, time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tokens")]
import lib

HOME = lib.HOME
CLAUDE = f"{HOME}/.claude"
AGY = f"{HOME}/.gemini/antigravity-cli"
OPENCODE = f"{HOME}/.local/share/opencode/opencode.db"
CODEX = f"{HOME}/.codex"
REAL_STATE = f"{os.environ.get('XDG_STATE_HOME', HOME + '/.local/state')}/agentmux/state.json"   # (a sandbox's own knows none of your threads)
SETTINGS = f"{os.path.dirname(lib.STATE)}/clean.json"   # per PC: switched on here, it deletes nothing on the other one
KNOWN = f"{lib.CACHE}/conversations.json"   # what was read of each file, while it doesn't change
DEFAULTS = {"threads_on": False, "threads_days": 30, "plans_on": False, "plans_days": 30, "last": None}   # each its own switch and time
FOREVER = 3650      # days: what Claude Code itself says to set to keep them
JUST = 600          # s: used this recently, it may still be at work, whoever runs it
TMP, NOWHERE = "Temporary folders", "No project"
UUID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")
PASTED = re.compile(r"/?(run/user/\d+/|tmp/)\S*")
UNITS = f"{HOME}/.config/systemd/user"
SERVICE = """[Unit]
Description=agentmux: delete the conversations and plans that weren't used for the time set (the Threads panel)

[Service]
Type=oneshot
ExecStart=%h/.local/bin/agentmux clean-old
Nice=10
"""
TIMER = """[Unit]
Description=agentmux clean-old once a day

[Timer]
OnCalendar=daily
RandomizedDelaySec=10min
Persistent=true

[Install]
WantedBy=timers.target
"""


# ---- what's open -----------------------------------------------------------------------------------
def _states():
    out = []
    for path in {lib.STATE, REAL_STATE}:
        try:
            with open(path) as f:
                out.append(json.load(f))
        except FileNotFoundError:
            pass   # (one that can't be read raises: then nothing is known to be closed, and nothing may be deleted)
    return out


def _running():
    """The conversations a Claude Code has open now, in agentmux or not: it notes each in its account's folder."""
    out = set()
    for path in glob.glob(f"{CLAUDE}/sessions/*.json") + glob.glob(f"{lib.ACCOUNTS}/claude/*/sessions/*.json"):
        try:
            with open(path) as f:
                d = json.load(f)
            if os.path.exists(f"/proc/{int(d['pid'])}"):
                out.add(d.get("sessionId"))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return out


def open_ids():
    """{conversation: the thread it's open in ("": outside agentmux)}."""
    out = dict.fromkeys(_running() - {None}, "")
    for s in _states():
        for where in ("sessions", "app_threads"):
            for name, rec in (s.get(where) or {}).items():
                for k in ("id", "sid"):
                    if isinstance(rec, dict) and rec.get(k):
                        out[rec[k]] = name
    return out


# ---- which project ---------------------------------------------------------------------------------
class Where:
    """A folder -> its project's name, the same as in the Tokens panel."""

    def __init__(self, states):
        import tokenlib
        self.names = tokenlib.Projects()
        self.mine = {}
        folders = set()
        for s in states:
            for rec in [*(s.get("sessions") or {}).values(), *(s.get("archived") or [])]:
                if rec.get("id") and rec.get("project"):
                    self.mine[rec["id"]] = rec["project"]
            folders |= {*s.get("projects", []), *s.get("order", [])}
        import hashlib
        self.trees = {hashlib.sha1(os.path.realpath(p).encode()).hexdigest()[:6]: p for p in folders}

    def __call__(self, sid, cwd):
        cwd = self.mine.get(sid) or cwd or ""
        m = re.search(r"/agentmux[^/]*/worktrees/(.+)-([0-9a-f]{6})(/|$)", cwd)   # a worktree's: its project
        if m:
            cwd = self.trees.get(m[2]) or f"{HOME}/code/{m[1]}"
        if not cwd:
            return NOWHERE
        return TMP if re.match(r"/(var/)?tmp(/|$)", cwd) else self.names.name(cwd)


# ---- the conversations -----------------------------------------------------------------------------
def _tree(path):
    """The bytes in a folder."""
    total = 0
    for at, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += os.lstat(f"{at}/{f}").st_size
            except OSError:
                pass
    return total


def _words(text):
    """A title or a message as one line, without the paths of the pictures pasted into it."""
    return " ".join(PASTED.sub(" ", text or "").split())[:200]


def _title(text):
    """The same for a title: "" for one that says nothing (a branch of a cleared conversation)."""
    text = re.sub(r"\s*\((Branch|Fork)( \d+)?\)$", "", _words(text)).lstrip("/")
    return "" if text.lower() in ("", "clear", "branched session") else text


def _json_lines(data):
    for raw in data.split(b"\n"):
        if raw[:1] == b"{":
            try:
                yield json.loads(raw)
            except ValueError:   # cut at the end of what was read
                continue


def _said(d):
    """What you typed, in a line of Claude Code's or Codex's ("" for any other)."""
    if d.get("isMeta") or d.get("isSidechain"):
        return ""
    m = d.get("message")
    c = m.get("content") if d.get("type") == "user" and isinstance(m, dict) else None
    if isinstance(c, list):
        c = " ".join(str(p.get("text") or "") for p in c if isinstance(p, dict) and p.get("type") == "text")
    text = _words(lib._prompt(c)) if isinstance(c, str) else ""
    return "" if text.startswith("This session is being continued") else text   # (its summary, after a compaction)


def _read_claude(path, size):
    """{cwd, title, asked, last, slug} from the file's two ends: some are over 100 MB."""
    folder = os.path.basename(os.path.dirname(path))
    out = {"cwd": "", "title": "", "asked": "", "last": "", "slug": []}
    with open(path, "rb") as f:
        head = f.read(1 << 20)
        f.seek(max(len(head), size - (1 << 20)))
        tail = f.read()
    named = given = ""
    for d in _json_lines(head + b"\n" + tail):
        if not isinstance(d, dict):
            continue
        cwd = d.get("cwd")
        if cwd and (not out["cwd"] or re.sub(r"[^A-Za-z0-9]", "-", out["cwd"]) != folder):   # where it started: its folder's name
            out["cwd"] = cwd if not out["cwd"] or re.sub(r"[^A-Za-z0-9]", "-", cwd) == folder else out["cwd"]
        if d.get("slug") and d["slug"] not in out["slug"]:
            out["slug"].append(d["slug"])
        if d.get("type") == "ai-title":
            named = d.get("aiTitle") or named
        elif d.get("type") == "custom-title":
            given = d.get("customTitle") or given
        elif d.get("type") == "last-prompt":
            out["last"] = _words(d.get("lastPrompt")) or out["last"]
        elif not out["asked"]:
            out["asked"] = _said(d)
    out["title"] = _title(given) or _title(named)
    return out


def _claude(known):
    for path in glob.glob(f"{CLAUDE}/projects/*/*.jsonl"):
        sid = os.path.basename(path)[:-6]
        if not UUID.fullmatch(sid):
            continue
        try:
            st = os.stat(path)
            stamp = [st.st_size, st.st_mtime_ns]
            was = known["old"].get(path)
            info = was[1] if was and was[0] == stamp and "last" in was[1] else _read_claude(path, st.st_size)
        except OSError:
            continue
        known["new"][path] = [stamp, info]
        yield {"harness": "claude", "id": sid, "cwd": info["cwd"], "title": info["title"], "asked": info["asked"], "last": info["last"], "slug": info["slug"],
               "used": st.st_mtime, "size": st.st_size + _tree(path[:-6]) + _tree(f"{CLAUDE}/file-history/{sid}"), "path": path}


def _rows(path, sql):
    if not os.path.exists(path):
        return []
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    try:
        return db.execute(sql).fetchall()
    finally:
        db.close()


def _codex(_known):
    about = {}
    for path in sorted(glob.glob(f"{CODEX}/state_*.sqlite")):
        try:
            for sid, cwd, title, name, asked in _rows(path, "SELECT id, cwd, title, name, first_user_message FROM threads"):
                about[sid] = (cwd, name or title, asked)
        except sqlite3.Error:   # another version's layout: the files still say most of it
            continue
    for path in glob.glob(f"{CODEX}/sessions/*/*/*/rollout-*.jsonl"):
        sid = path[:-6][-36:]
        if not UUID.fullmatch(sid):
            continue
        try:
            st = os.stat(path)
            cwd, title, asked = about.get(sid) or ("", "", "")
            if not cwd:
                with open(path) as f:
                    cwd = (json.loads(f.readline()).get("payload") or {}).get("cwd") or ""
        except (OSError, ValueError, AttributeError):
            continue
        yield {"harness": "codex", "id": sid, "cwd": cwd, "title": _words(title), "asked": _words(asked), "used": st.st_mtime, "size": st.st_size, "path": path}


def _opencode(_known):
    try:
        rows = _rows(OPENCODE, "SELECT s.id, s.directory, s.title, s.time_updated, (SELECT coalesce(sum(length(m.data)), 0) FROM session_message m "
                               "WHERE m.session_id = s.id) FROM session_v2 s WHERE s.parent_id IS NULL")
    except sqlite3.Error:
        return
    for sid, cwd, title, used, size in rows:
        yield {"harness": "opencode", "id": sid, "cwd": cwd, "title": _words(title), "asked": "", "used": (used or 0) / 1000, "size": size, "path": ""}


def _agy(_known):
    about = {}
    try:
        for sid, title, preview, uris in _rows(f"{AGY}/conversation_summaries.db", "SELECT conversation_id, title, preview, workspace_uris FROM conversation_summaries"):
            where = json.loads(uris or "[]")
            about[sid] = (where[0].removeprefix("file://") if where else "", title or preview, preview)
    except (sqlite3.Error, ValueError):
        pass
    for path in glob.glob(f"{AGY}/conversations/*.db"):
        sid = os.path.basename(path)[:-3]
        try:
            st = os.stat(path)
        except OSError:
            continue
        cwd, title, asked = about.get(sid) or ("", "", "")
        yield {"harness": "agy", "id": sid, "cwd": cwd, "title": _words(title), "asked": _words(asked), "used": st.st_mtime,
               "size": st.st_size + _tree(f"{AGY}/brain/{sid}"), "path": path}


# ---- the plans -------------------------------------------------------------------------------------
def _plans(threads):
    """Claude Code's plans folder and what Antigravity wrote in a conversation's own. Codex and opencode keep a plan only in
    the conversation itself: it's there, and goes with it."""
    import plans
    by_id = {t["id"]: t for t in threads}
    by_slug = {s: t for t in threads for s in t.get("slug", ())}
    for path in glob.glob(f"{CLAUDE}/plans/*.md") + glob.glob(f"{AGY}/brain/*/*plan*.md"):
        name = os.path.basename(path)[:-3]
        mine = path.startswith(CLAUDE)
        m = re.search(r"-of-(" + UUID.pattern + r")$", name)
        sid = m[1] if m else "" if mine else path.split("/")[-2]
        t = by_id.get(sid) or by_slug.get(name)
        try:
            st = os.stat(path)
            with open(path, errors="replace") as f:
                title = plans.title(f.read(20000))
        except OSError:
            continue
        yield {"harness": "claude" if mine else "agy", "id": path, "path": path, "title": title, "asked": t["title"] if t else "",
               "project": t["project"] if t else NOWHERE, "used": st.st_mtime, "size": st.st_size,
               "open": t["open"] if t else None, "sid": t["id"] if t else sid}


def look():
    """(threads, plans), each newest first: dicts with harness, id, title, asked (your first message), project, cwd, used (epoch),
    size (bytes), path, open (None: closed, else the thread it's open in, "" outside agentmux)."""
    states = _states()
    where, now_open = Where(states), open_ids()
    try:
        with open(KNOWN) as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {}
    try:
        with open(lib.TITLES) as f:
            called = json.load(f)
    except (OSError, ValueError):
        called = {}
    names = {(s.get("sessions", {}).get(n) or {}).get("id"): text for s in states for n, text in s.get("names", {}).items()}
    known, threads = {"old": old if isinstance(old, dict) else {}, "new": {}}, []
    for read in (_claude, _codex, _opencode, _agy):
        for t in read(known):
            t["title"] = names.get(t["id"]) or t["title"] or _title(called.get(t["id"])) or t["asked"] or ("Nothing asked in it" if t["size"] < 20000 else "Untitled")
            t["project"] = where(t["id"], t["cwd"])
            t["open"] = now_open.get(t["id"])
            threads.append(t)
    if known["new"] != known["old"]:
        os.makedirs(lib.CACHE, exist_ok=True)
        with open(f"{KNOWN}.{os.getpid()}", "w") as f:
            json.dump(known["new"], f)
        os.replace(f"{KNOWN}.{os.getpid()}", KNOWN)
    threads.sort(key=lambda t: -t["used"])
    return threads, sorted(_plans(threads), key=lambda p: -p["used"])


def resumable(name):
    """The conversations Claude Code can go back to in that thread (those of its folder), newest first, as look() has them, with
    "words": what a search looks in. Not the one it's in, nor those nothing was said in (each /clear leaves one)."""
    now = (lib.read_state().get("sessions", {}).get(name) or {}).get("id")
    threads = [t for t in look()[0] if t["harness"] == "claude"]
    folder = next((os.path.dirname(t["path"]) for t in threads if t["id"] == now), None)
    if not folder:   # (nothing said in it yet: by where it runs)
        cwd = lib.agents("display-message", "-p", "-t", f"={name}:", "#{pane_current_path}")[1].strip()
        folder = f"{CLAUDE}/projects/" + re.sub(r"[^A-Za-z0-9]", "-", cwd)
    return [{**t, "words": f"{t['title']} {t['asked']} {t['last']}".lower()} for t in threads
            if os.path.dirname(t["path"]) == folder and t["id"] != now and (t["asked"] or t["last"])]


# ---- deleting --------------------------------------------------------------------------------------
def kept(x, now_open=None):
    """Why it can't be deleted ("" if it can)."""
    if x["open"] is not None or (now_open and (x["id"] in now_open or x.get("sid") in now_open)):
        return "open"
    return "just used" if time.time() - x["used"] < JUST else ""


def _drop(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.unlink(path)


class Silent(OSError):
    """An agent's own command that isn't there or doesn't answer: the others of its conversations needn't wait for it too."""


def _run(*cmd):
    exe = shutil.which(cmd[0]) or next((p for p in (f"{HOME}/.local/bin/{cmd[0]}", f"{HOME}/.opencode/bin/{cmd[0]}", f"{HOME}/.bun/bin/{cmd[0]}") if os.path.exists(p)), None)
    if not exe:   # (a timer's PATH is a short one)
        raise Silent(f"{cmd[0]} isn't installed, and only it can delete its conversations")
    try:
        r = subprocess.run([exe, *cmd[1:]], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL, cwd=HOME)
    except subprocess.TimeoutExpired:
        raise Silent(f"{cmd[0]} didn't answer") from None
    if r.returncode:
        said = [x.strip() for x in (r.stderr or r.stdout).splitlines() if x.strip()]
        raise OSError(next((x for x in said if "rror:" in x), said[-1] if said else f"{cmd[0]} failed")[:200])


def _delete_thread(t):
    sid = t["id"]
    if t["harness"] == "claude":
        if not UUID.fullmatch(sid) or os.path.basename(t["path"]) != f"{sid}.jsonl":
            raise OSError("not a conversation")
        base = t["path"][:-6]
        for path in [base, f"{CLAUDE}/file-history/{sid}", f"{CLAUDE}/session-env/{sid}", f"{CLAUDE}/tasks/{sid}", f"{lib.RUN}/prompts/{sid}.json", *glob.glob(f"{lib.ACCOUNTS}/claude/*/tasks/{sid}"),
                     *glob.glob(f"{base}.orphaned-*.jsonl"), *glob.glob(f"{base}.jsonl.superseded-*"), t["path"]]:   # itself last: cut short, it's still listed
            _drop(path)
    elif t["harness"] == "codex":
        _run("codex", "delete", "--force", sid)
    elif t["harness"] == "opencode":
        _run("opencode", "session", "delete", sid)
    elif t["harness"] == "agy":
        _run("agy", "conversations", "clean", "--yes", sid)
    if t["path"] and os.path.exists(t["path"]):
        raise OSError("it's still there")


def delete(items, step=None):
    """Delete threads and plans of look(). step(done, of) after each. {"gone": [items], "kept": [items], "bad": [(item, why)]}."""
    out = {"gone": [], "kept": [], "bad": []}
    if any("cwd" in x for x in items):
        import tokenlib
        tokenlib.update(sync_after=False)   # raises if it can't: then their tokens would be lost
    now_open, silent = open_ids(), {}
    for n, x in enumerate(items, 1):
        try:
            if "cwd" in x and x["harness"] in silent:
                raise OSError(silent[x["harness"]])
            x = {**x, "used": os.stat(x["path"]).st_mtime if x["path"] else x["used"]}   # as it is now, not when it was listed
            if n % 20 == 0:
                now_open = open_ids()
            if kept(x, now_open):
                out["kept"].append(x)
            else:
                if "cwd" in x:
                    _delete_thread(x)
                else:
                    for path in (x["path"], f"{x['path']}.metadata.json"):
                        _drop(path)
                out["gone"].append(x)
        except FileNotFoundError:
            out["gone"].append(x)   # somebody else did
        except OSError as e:
            if isinstance(e, Silent):
                silent[x["harness"]] = str(e)
            out["bad"].append((x, str(e)))
        if step:
            step(n, len(items))
    gone = {x["id"] for x in out["gone"]}

    def forget(s):   # what agentmux offers under Closed
        s["archived"] = [a for a in s.get("archived", []) if a.get("id") not in gone]
    if any(a.get("id") in gone for a in lib.read_state().get("archived", [])):
        lib.edit_state(forget)
    return out


# ---- by itself -------------------------------------------------------------------------------------
def settings():
    try:
        with open(SETTINGS) as f:
            s = json.load(f)
        if "on" in s:       # from when plans went with the threads' switch
            s = {"threads_on": s["on"], "threads_days": s.get("days", 30), "plans_on": s["on"] and s.get("plans", True), "plans_days": s.get("days", 30), "last": s.get("last")}
        return {**DEFAULTS, **s}
    except FileNotFoundError:
        return dict(DEFAULTS)
    except (OSError, ValueError):   # not readable: rather off than with a guessed time
        return dict(DEFAULTS)


def save(**changes):
    s = {**settings(), **changes}
    os.makedirs(os.path.dirname(SETTINGS), exist_ok=True)
    with open(f"{SETTINGS}.new", "w") as f:
        json.dump(s, f, indent=1)
    os.replace(f"{SETTINGS}.new", SETTINGS)
    return s


def turn(what, on):
    """The switch of "threads" or "plans". Their timer runs only while one is on; either way Claude Code's own clean-up
    stops deciding."""
    keep_claudes()
    mine, on = on, on or settings()["plans_on" if what == "threads" else "threads_on"]
    if on:
        os.makedirs(UNITS, exist_ok=True)
        for unit, text in (("agentmux-clean.service", SERVICE), ("agentmux-clean.timer", TIMER)):
            with open(f"{UNITS}/{unit}", "w") as f:
                f.write(text)
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
    r = subprocess.run(["systemctl", "--user", "enable" if on else "disable", "--now", "agentmux-clean.timer"], capture_output=True, text=True)
    if r.returncode and on:
        raise OSError(r.stderr.strip() or "its timer didn't start")
    save(**{f"{what}_on": mine})


def claude_days():
    """After how many days Claude Code deletes conversations by itself."""
    try:
        with open(f"{CLAUDE}/settings.json") as f:
            return int(json.load(f).get("cleanupPeriodDays") or 30)
    except (OSError, ValueError, TypeError, AttributeError):
        return 30


def keep_claudes():
    """Claude Code's own clean-up put off for good (every account shares this file). Raises when its settings can't be read."""
    path = f"{CLAUDE}/settings.json"
    if not os.path.isdir(CLAUDE) or claude_days() >= FOREVER:
        return
    try:
        with open(path) as f:
            s = json.load(f)
    except FileNotFoundError:
        s = {}
    s["cleanupPeriodDays"] = FOREVER
    text = json.dumps(s, indent=2, ensure_ascii=False) + "\n"
    with open(path, "w") as f:   # in place: it may be a link
        f.write(text)


def old(items, days):
    """Those the daily run deletes once their switch is on."""
    before = time.time() - days * 86400
    return [x for x in items if x["used"] < before and not kept(x)]


def clean(dry=False):
    s = settings()
    if not dry and not s["threads_on"] and not s["plans_on"]:
        return print("automatic deletion is off")
    threads, plans = look()
    items = (old(threads, s["threads_days"]) if dry or s["threads_on"] else []) + (old(plans, s["plans_days"]) if dry or s["plans_on"] else [])
    if dry:
        for x in items:
            print(f"{time.strftime('%Y-%m-%d', time.localtime(x['used']))}  {x['size'] / 1e6:8.1f} MB  {x['harness']:8} {x['project']}: {x['title'][:70]}")
        said = [f"{what} after {s[what + '_days']} days ({'on' if s[what + '_on'] else 'off'})" for what in ("threads", "plans")]
        return print(f"{len(items)} old enough: {', '.join(said)}")
    out = delete(items) if items else {"gone": [], "bad": []}
    save(last={"at": time.time(), "count": len(out["gone"]), "size": sum(x["size"] for x in out["gone"]), "bad": len(out["bad"])})
    print(f"{len(out['gone'])} deleted")
    for x, why in out["bad"]:
        print(f"{x['title'][:60]}: {why}", file=sys.stderr)


def show():
    threads, plans = look()
    for what, them in (("threads", threads), ("plans", plans)):
        print(f"{len(them)} {what}, {sum(x['size'] for x in them) / 1e6:,.0f} MB")
        for p in sorted({x["project"] for x in them}):
            mine = [x for x in them if x["project"] == p]
            print(f"  {p:40} {len(mine):4}  {sum(x['size'] for x in mine) / 1e6:8,.0f} MB  {sum(x['open'] is not None for x in mine)} open")


if __name__ == "__main__":
    clean("-n" in sys.argv) if sys.argv[1:2] == ["clean"] else show()
