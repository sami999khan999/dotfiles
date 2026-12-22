# tokenlib.py — token usage per project, read from every agent harness's own logs: Claude Code
# (~/.claude/projects/*.jsonl, every agentmux account shares it), Codex (~/.codex/sessions), opencode
# (its SQLite db) and Antigravity (~/.gemini/antigravity-cli/brain/*/transcript.jsonl). Pure reading:
# nothing here calls a model, so tracking tokens costs none.
#
# Kept as hourly buckets (hour × harness × session × project × model) in ~/.local/share/tokens/usage.db,
# and synced between PCs through the private project-list repo: each PC writes only its own
# ~/code/.projects/usage/<pc>/<YYYY-MM>.jsonl (so git never conflicts), committed and pushed with
# `projects`' own helpers, and reads the other PCs' files into the same table. Numbers and project
# names only, never what was said. Claude Code deletes old transcripts, so the db and the synced files
# are what keeps the history: rows are never dropped because their source went. Only a start date drops
# any: config/tokens/settings.json "since" (local midnight, every PC's), nothing before it is kept (forget_old).
#
# A PC is its hostname. Renamed, it takes its rows out of the old name's folder by itself
# (follow_rename): two PCs once shared one name, and each knows which of the mixed rows are its own.
#
# Used by `tokens` (local/bin/tokens, main() below), the Tokens panel (panels/tokensgui.py), and agentmux:
# its notify hook calls update() after each turn, its home and sidebar read totals.
import fcntl, glob, json, os, re, socket, sqlite3, sys, time
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
CODE = f"{HOME}/code"
LIST_DIR = os.path.expanduser(os.environ.get("PROJECTS_DIR", f"{CODE}/.projects"))
SYNC_DIR = f"{LIST_DIR}/usage"
DB = os.path.expanduser(os.environ.get("TOKENS_DB", "~/.local/share/tokens/usage.db"))
LOCK = os.path.expanduser("~/.local/state/tokens/lock")
SETTINGS = os.path.expanduser("~/.config/tokens/settings.json")
PRICES = os.path.expanduser("~/.config/tokens/prices.json")
ACCOUNTS = os.path.expanduser("~/.config/agentmux/accounts.json")
AGENTMUX_STATE = f"{os.environ.get('XDG_STATE_HOME', HOME + '/.local/state')}/agentmux/state.json"
AGENTMUX_ACCOUNTS = f"{HOME}/.local/share/agentmux/accounts"
PROJECTS_CMD = os.path.expanduser("~/.local/bin/projects")
PC = os.environ.get("TOKENS_PC") or socket.gethostname().split(".")[0]
SYNC_EVERY = 30 * 60            # an update syncs at most this often; `tokens sync` always does
HARNESSES = {"claude": "Claude Code", "codex": "Codex", "opencode": "opencode", "agy": "Antigravity"}

# the columns summed per bucket; "work" (what the headline counts) is input + cache writes + output:
# cache reads are ~90 % of every raw count and cost a tenth or less, so they're shown on their own
SUMS = ("input", "output", "cache_read", "cache_write", "cache_write_1h", "reasoning", "own_cost", "msgs")
COLS = ("pc", "hour", "harness", "session", "project", "model", "account") + SUMS
SHORT = {"input": "i", "output": "o", "cache_read": "cr", "cache_write": "cw", "cache_write_1h": "c1",
         "reasoning": "r", "own_cost": "$", "msgs": "n"}

SCHEMA = """
CREATE TABLE IF NOT EXISTS usage (
    pc TEXT, hour INTEGER, harness TEXT, session TEXT, project TEXT, model TEXT, account TEXT DEFAULT '',
    input INTEGER DEFAULT 0, output INTEGER DEFAULT 0, cache_read INTEGER DEFAULT 0,
    cache_write INTEGER DEFAULT 0, cache_write_1h INTEGER DEFAULT 0, reasoning INTEGER DEFAULT 0,
    own_cost REAL DEFAULT 0, msgs INTEGER DEFAULT 0,
    PRIMARY KEY (pc, hour, harness, session, project, model));
CREATE INDEX IF NOT EXISTS usage_hour ON usage (hour);
CREATE INDEX IF NOT EXISTS usage_session ON usage (session);
CREATE TABLE IF NOT EXISTS files (path TEXT PRIMARY KEY, ino INTEGER, off INTEGER, ctx TEXT);
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);
"""


def start_hour():
    """The first hour counted (settings.json "since", a local date), or 0: everything."""
    try:
        return int(datetime.fromisoformat(json.load(open(SETTINGS))["since"]).timestamp()) // 3600
    except (OSError, ValueError, KeyError, TypeError):
        return 0


START = start_hour()


# ---- the db ---------------------------------------------------------------------------------------
def connect():
    os.makedirs(os.path.dirname(DB), exist_ok=True)
    db = sqlite3.connect(DB, timeout=30)
    db.executescript(SCHEMA)
    return db


def meta(db, k, default=None):
    row = db.execute("SELECT v FROM meta WHERE k = ?", (k,)).fetchone()
    return json.loads(row[0]) if row else default


def set_meta(db, k, v):
    db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (k, json.dumps(v)))


def month_of(hour):
    return datetime.fromtimestamp(hour * 3600, timezone.utc).strftime("%Y-%m")


def month_hours(month):
    """[first, end) hours of a UTC month "YYYY-MM"."""
    y, m = map(int, month.split("-"))
    start = datetime(y, m, 1, tzinfo=timezone.utc)
    end = datetime(y + (m == 12), m % 12 + 1, 1, tzinfo=timezone.utc)
    return int(start.timestamp()) // 3600, int(end.timestamp()) // 3600


def iso_hour(ts):
    try:
        return int(datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()) // 3600
    except (AttributeError, ValueError):
        return None


class Buckets:
    """What one run read, summed per bucket before it touches the db."""

    def __init__(self):
        self.rows = {}

    def add(self, hour, harness, session, project, model, account="", **n):
        if hour is None or hour < START:
            return
        key = (hour, harness, session or "", project, model or "?")
        row = self.rows.get(key)
        if row is None:
            row = self.rows[key] = {"account": account or "", **dict.fromkeys(SUMS, 0)}
        elif account and not row["account"]:
            row["account"] = account
        for k, v in n.items():
            row[k] += v or 0
        row["msgs"] += 1


def store(db, buckets, pc=PC):
    """Add a run's buckets to the table; returns the months touched."""
    sql = (f"INSERT INTO usage ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))}) "
           "ON CONFLICT (pc, hour, harness, session, project, model) DO UPDATE SET "
           + ", ".join(f"{k} = {k} + excluded.{k}" for k in SUMS)
           + ", account = CASE WHEN excluded.account != '' THEN excluded.account ELSE account END")
    db.executemany(sql, [(pc, *key, row["account"], *(row[k] for k in SUMS)) for key, row in buckets.rows.items()])
    return {month_of(k[0]) for k in buckets.rows}


# ---- projects: the same repo is one name on every PC ---------------------------------------------
def norm_url(url):
    u = url.strip().lower()
    u = re.sub(r"^[a-z+]+://", "", u)
    u = re.sub(r"^[^@/]+@", "", u).replace(":", "/")
    return re.sub(r"(\.git)?/*$", "", u)


class Projects:
    """A cwd → a project name: the git repo it's in, named as in ~/code/.projects/projects.json (by its
    remote, so a repo at different paths on two PCs is one project); else the repo's folder; outside
    any repo, the folder itself (~, ~/scratch/x)."""

    def __init__(self):
        self.cache = {}
        self.by_url, self.by_base = {}, {}
        try:
            listed = json.load(open(f"{LIST_DIR}/projects.json")).get("projects", [])
        except (OSError, ValueError):
            listed = []
        bases = {}
        for p in listed:
            if p.get("url"):
                self.by_url[norm_url(p["url"])] = p["path"]
            bases.setdefault(os.path.basename(p["path"]), []).append(p["path"])
        self.by_base = {b: ps[0] for b, ps in bases.items() if len(ps) == 1}

    def name(self, cwd):
        if not cwd:
            return "unknown"
        if cwd not in self.cache:
            self.cache[cwd] = self._name(os.path.normpath(cwd))
        return self.cache[cwd]

    def _name(self, cwd):
        root = cwd
        while root not in (HOME, "/", ""):
            if os.path.exists(f"{root}/.git"):
                url = remote_url(root)
                if url and norm_url(url) in self.by_url:
                    return self.by_url[norm_url(url)]
                return os.path.relpath(root, CODE) if root.startswith(CODE + "/") else os.path.basename(root)
            root = os.path.dirname(root)
        if cwd == HOME:
            return "~"
        if cwd.startswith(CODE + "/"):   # a folder that's gone (moved, deleted): by its name if it's listed
            rel = os.path.relpath(cwd, CODE)
            return self.by_base.get(os.path.basename(cwd), rel)
        if cwd.startswith(HOME + "/"):
            return "~/" + os.path.relpath(cwd, HOME)
        return "/" + cwd.strip("/").split("/")[0]   # outside home (an agent test in /tmp): one name for all


def remote_url(root):
    """origin's url (or the first remote's) from the repo's config, without starting git."""
    git = f"{root}/.git"
    try:
        if os.path.isfile(git):   # a worktree or submodule: "gitdir: …", its config in the common dir
            gd = open(git).read().split(":", 1)[1].strip()
            git = os.path.normpath(os.path.join(root, gd))
            if os.path.isfile(f"{git}/commondir"):
                git = os.path.normpath(os.path.join(git, open(f"{git}/commondir").read().strip()))
        text = open(f"{git}/config").read()
    except (OSError, IndexError):
        return ""
    urls, remote = {}, None
    for line in text.splitlines():
        line = line.strip()
        m = re.match(r'\[remote "(.+)"\]', line)
        if m:
            remote = m.group(1)
        elif line.startswith("["):
            remote = None
        elif remote and line.startswith("url"):
            urls.setdefault(remote, line.split("=", 1)[1].strip())
    return urls.get("origin") or next(iter(urls.values()), "")


# ---- reading the logs -----------------------------------------------------------------------------
def new_lines(db, path, wanted):
    """The complete lines appended to path since the last run that contain one of `wanted` (bytes),
    and the file's saved context (a dict the reader keeps between runs). None if nothing's new. A
    file replaced or cut shorter is read again from the start."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    row = db.execute("SELECT ino, off, ctx FROM files WHERE path = ?", (path,)).fetchone()
    off, ctx = 0, {}
    if row and row[0] == st.st_ino and row[1] <= st.st_size:
        if row[1] == st.st_size:
            return None
        off, ctx = row[1], json.loads(row[2] or "{}")
    lines = []
    with open(path, "rb") as f:
        f.seek(off)
        for line in f:
            if not line.endswith(b"\n"):   # still being written: next time
                break
            off += len(line)
            if any(w in line for w in wanted):
                lines.append(line)
    return lines, ctx, (st.st_ino, off)


def done_file(db, path, ctx, where):
    db.execute("INSERT OR REPLACE INTO files VALUES (?, ?, ?, ?)", (path, where[0], where[1], json.dumps(ctx)))


def claude_files():
    roots = {os.path.realpath(f"{HOME}/.claude/projects")}
    roots |= {os.path.realpath(p) for p in glob.glob(f"{AGENTMUX_ACCOUNTS}/claude/*/projects")}
    for root in sorted(roots):
        yield from glob.glob(f"{root}/*/*.jsonl")
        yield from glob.glob(f"{root}/*/*/subagents/*.jsonl")   # a session's subagents count to it


def read_claude(db, out, projects, owners):
    """Claude Code: one line per assistant message part; a reply split over several lines repeats its
    usage, so each message id counts once. The project is where the session started: a later cwd is
    wherever a command cd'd to (a scratch folder in /tmp). The account is the login's own id (a
    session-owner line: the same on every PC, so one account used on two PCs is one); owners gets each
    session's, for its rows read before the line came."""
    for path in claude_files():
        got = new_lines(db, path, (b'"usage"', b'"accountUuid"'))
        if not got:
            continue
        lines, ctx, where = got
        recent = ctx.setdefault("ids", [])
        for line in lines:
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d.get("accountUuid") and d.get("type") == "session-owner":   # the login this session runs on
                ctx["acct"] = d["accountUuid"]
                owners[d.get("sessionId") or ""] = d["accountUuid"]
                continue
            m = d.get("message")
            if d.get("type") != "assistant" or not isinstance(m, dict) or not isinstance(m.get("usage"), dict):
                continue
            mid = m.get("id") or d.get("uuid")
            if mid in recent:
                continue
            recent.append(mid)
            del recent[:-30]
            if m.get("model") == "<synthetic>":   # Claude Code's own placeholder replies, no API call
                continue
            u = m["usage"]
            cwd = ctx.setdefault("cwd", d.get("cwd"))
            out.add(iso_hour(d.get("timestamp")), "claude", d.get("sessionId"), projects.name(cwd),
                    m.get("model"), ctx.get("acct", ""), input=u.get("input_tokens"), output=u.get("output_tokens"),
                    cache_read=u.get("cache_read_input_tokens"), cache_write=u.get("cache_creation_input_tokens"),
                    cache_write_1h=(u.get("cache_creation") or {}).get("ephemeral_1h_input_tokens"),
                    reasoning=(u.get("output_tokens_details") or {}).get("thinking_tokens"))
        done_file(db, path, ctx, where)


def codex_roots():
    yield f"{HOME}/.codex", "main"
    for d in sorted(glob.glob(f"{AGENTMUX_ACCOUNTS}/codex/*")):
        yield d, os.path.basename(d)


def read_codex(db, out, projects):
    """Codex: token_count events (the last call's usage, and the running total, which repeats when an
    event is sent twice). Its input counts the cached part too: here input is the uncached rest."""
    for root, account in codex_roots():
        for path in glob.glob(f"{root}/sessions/*/*/*/*.jsonl") + glob.glob(f"{root}/archived_sessions/*.jsonl"):
            got = new_lines(db, path, (b'"token_count"', b'"session_meta"', b'"turn_context"'))
            if not got:
                continue
            lines, ctx, where = got
            for line in lines:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                t, p = d.get("type"), d.get("payload") or {}
                if t == "session_meta":
                    ctx.setdefault("sid", p.get("id"))
                    ctx.setdefault("cwd", p.get("cwd"))
                elif t == "turn_context":
                    ctx["model"] = p.get("model") or ctx.get("model")
                    ctx["cwd"] = p.get("cwd") or ctx.get("cwd")
                elif t == "event_msg" and p.get("type") == "token_count" and p.get("info"):
                    total = p["info"].get("total_token_usage")
                    if total == ctx.get("total"):
                        continue
                    ctx["total"] = total
                    u = p["info"].get("last_token_usage") or {}
                    cached = u.get("cached_input_tokens") or 0
                    sid = ctx.get("sid") or re.sub(r".*-([0-9a-f-]{36})\.jsonl$", r"\1", path)
                    out.add(iso_hour(d.get("timestamp")), "codex", sid, projects.name(ctx.get("cwd")),
                            ctx.get("model"), account, input=max((u.get("input_tokens") or 0) - cached, 0),
                            output=u.get("output_tokens"), cache_read=cached,
                            cache_write=u.get("cache_write_input_tokens"), reasoning=u.get("reasoning_output_tokens"))
            done_file(db, path, ctx, where)


def replace_sessions(db, harness, buckets):
    """For the harnesses read whole each time (opencode, Antigravity: small, and rewritten in place):
    their sessions read now replace what was kept of them; a session gone from its source stays."""
    sessions = {k[2] for k in buckets.rows}
    months = set()
    for s in sessions:
        months |= {month_of(h) for (h,) in db.execute(
            "SELECT DISTINCT hour FROM usage WHERE pc = ? AND harness = ? AND session = ?", (PC, harness, s))}
        db.execute("DELETE FROM usage WHERE pc = ? AND harness = ? AND session = ?", (PC, harness, s))
    return months | store(db, buckets)


def changed(db, key, paths):
    """True if any of paths changed (size, mtime) since the signature saved under key; saves the new one."""
    sig = []
    for p in sorted(paths):
        try:
            st = os.stat(p)
            sig.append([p, st.st_size, st.st_mtime_ns])
        except OSError:
            pass
    if meta(db, key) == sig:
        return False
    set_meta(db, key, sig)
    return True


def read_opencode(db, projects):
    path = f"{HOME}/.local/share/opencode/opencode.db"
    if not os.path.exists(path) or not changed(db, "src:opencode", [path, path + "-wal"]):
        return set()
    out = Buckets()
    try:
        src = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=10)
        rows = src.execute("SELECT m.session_id, m.data, s.directory FROM session_message m "
                           "JOIN session_v2 s ON s.id = m.session_id WHERE m.type = 'assistant'").fetchall()
        src.close()
    except sqlite3.Error:   # a newer opencode with another layout: nothing from it rather than a crash
        return set()
    for sid, data, cwd in rows:
        try:
            d = json.loads(data)
        except ValueError:
            continue
        t = d.get("tokens")
        if not isinstance(t, dict):
            continue
        created = (d.get("time") or {}).get("created")
        cache = t.get("cache") or {}
        out.add(int(created / 1000) // 3600 if created else None, "opencode", sid, projects.name(cwd),
                (d.get("model") or {}).get("id"), "main", input=t.get("input"), output=t.get("output"),
                cache_read=cache.get("read"), cache_write=cache.get("write"), reasoning=t.get("reasoning"),
                own_cost=d.get("cost"))
    return replace_sessions(db, "opencode", out)


def agy_roots():
    yield f"{HOME}/.gemini", "main"
    for d in sorted(glob.glob(f"{AGENTMUX_ACCOUNTS}/agy/*")):
        yield d, os.path.basename(d)


def read_agy(db, projects):
    """Antigravity: a transcript per conversation, its model steps carrying their usage; its
    workspace is in conversation_summaries.db. Its logs name no model."""
    months = set()
    for root, account in agy_roots():
        base = f"{root}/antigravity-cli"
        paths = glob.glob(f"{base}/brain/*/.system_generated/logs/transcript.jsonl")
        if not paths or not changed(db, f"src:agy:{base}", paths):
            continue
        where = {}
        try:
            src = sqlite3.connect(f"file:{base}/conversation_summaries.db?mode=ro", uri=True, timeout=10)
            for cid, uris in src.execute("SELECT conversation_id, workspace_uris FROM conversation_summaries"):
                ws = json.loads(uris or "[]")
                where[cid] = ws[0].removeprefix("file://") if ws else ""
            src.close()
        except (sqlite3.Error, ValueError):
            pass
        out = Buckets()
        for path in paths:
            cid = path.split("/brain/")[1].split("/")[0]
            try:
                lines = open(path, "rb").read().splitlines()
            except OSError:
                continue
            for line in lines:
                if b'"input_tokens"' not in line:
                    continue
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                out.add(iso_hour(d.get("created_at")), "agy", cid, projects.name(where.get(cid)), "antigravity",
                        account, input=int(d.get("input_tokens") or 0), output=int(d.get("output_tokens") or 0),
                        cache_read=int(d.get("cache_read_tokens") or 0))
        months |= replace_sessions(db, "agy", out)
    return months


PLANS = {"claude_pro": "Pro", "claude_max": "Max", "claude_team": "Team", "claude_enterprise": "Enterprise"}
_logins = None


def claude_logins():
    """This PC's Claude logins: {account id: {"label", "plan", "folder"}}, from each config folder's
    .claude.json (~/.claude.json for the default one), named as agentmux names them (accounts.json).
    Folders agentmux names come first: a copied folder logged in to the same account doesn't rename it."""
    try:
        names = json.load(open(ACCOUNTS)).get("claude", {})
    except (OSError, ValueError):
        names = {}
    folders = [("main", f"{HOME}/.claude.json")] + [(os.path.basename(d), f"{d}/.claude.json")
                                                    for d in sorted(glob.glob(f"{AGENTMUX_ACCOUNTS}/claude/*"))]
    folders.sort(key=lambda f: f[0] not in names)
    out = {}
    for name, path in folders:
        try:
            a = json.load(open(path)).get("oauthAccount") or {}
        except (OSError, ValueError):
            continue
        uid = a.get("accountUuid")
        if uid and uid not in out:
            out[uid] = {"label": names.get(name) or name, "folder": name,
                        "plan": PLANS.get(a.get("organizationType") or a.get("billingType") or "", "")}
    return out


def logins(db=None):
    """Every login's label: this PC's, and the other PCs' from their sync files (kept in meta)."""
    global _logins
    if _logins is None:
        known = {}
        try:
            own = db or connect()
            known = meta(own, "logins", {}) or {}
            if db is None:
                own.close()
        except sqlite3.Error:
            pass
        _logins = {**known, **claude_logins()}
    return _logins


def agentmux_accounts(db):
    """agentmux knows which login a thread's session runs on: it fills in a session whose log didn't say
    (a Claude session from before its session-owner line, a Codex account folder). A Claude folder is
    turned into its login's id, so it's the same account as the logs name."""
    try:
        sessions = json.load(open(AGENTMUX_STATE)).get("sessions", {})
    except (OSError, ValueError):
        return set()
    by_folder = {v["folder"]: uid for uid, v in claude_logins().items()}
    months = set()
    for rec in sessions.values():
        sid, account = rec.get("id"), rec.get("account") or "main"
        if not sid:
            continue
        if rec.get("harness") == "claude":
            account = by_folder.get(account, "")
            if not account:
                continue
        months |= fill_account(db, sid, account)
    return months


def fill_account(db, sid, account):
    """Set the account of a session's rows that have none; returns the months changed."""
    hours = [h for (h,) in db.execute("SELECT hour FROM usage WHERE pc = ? AND session = ? AND account = ''",
                                      (PC, sid))]
    if hours:
        db.execute("UPDATE usage SET account = ? WHERE pc = ? AND session = ? AND account = ''", (account, PC, sid))
    return {month_of(h) for h in hours}


# ---- update and sync ------------------------------------------------------------------------------
class Locked(Exception):
    pass


def locked(wait):
    """The run's lock (one update at a time: the panel, a hook and the login sync can overlap)."""
    os.makedirs(os.path.dirname(LOCK), exist_ok=True)
    f = open(LOCK, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
    except BlockingIOError:
        f.close()
        raise Locked()
    return f


def update(wait=True, sync_after=True):
    """Read what's new in every harness's logs into the db. Returns the months changed, or None if
    another run holds the lock and wait is False. Syncs too when the last sync is SYNC_EVERY old."""
    try:
        lock = locked(wait)
    except Locked:
        return None
    with lock:
        db = connect()
        follow_rename(db)
        forget_old(db)
        projects = Projects()
        out, owners = Buckets(), {}
        read_claude(db, out, projects, owners)
        read_codex(db, out, projects)
        months = store(db, out) | read_opencode(db, projects) | read_agy(db, projects)
        for sid, account in owners.items():   # rows read before their session-owner line
            months |= fill_account(db, sid, account)
        months |= agentmux_accounts(db)
        set_meta(db, "dirty", sorted(set(meta(db, "dirty", [])) | months))
        set_meta(db, "updated", time.time())
        db.commit()
        due = time.time() - meta(db, "synced", 0) > SYNC_EVERY
        db.close()
    if sync_after and due:
        sync(collect=False)
    return months


def after_turn():
    """agentmux's hook when a turn ends: read the logs now, before the sidebars redraw for it (so they
    show the turn), unless another run has them. The first run (every log) and a sync (the network)
    don't belong in a hook: they go to a detached `tokens`. Never raises."""
    def spawn(cmd):
        import subprocess
        subprocess.Popen([os.path.expanduser("~/.local/bin/tokens"), cmd, "--quiet"], start_new_session=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if not os.path.exists(DB):
            spawn("update")
            return
        if update(wait=False, sync_after=False) is not None:
            db = connect()
            due = time.time() - meta(db, "synced", 0) > SYNC_EVERY
            db.close()
            if due:
                spawn("sync")
    except Exception:   # a hook never fails the agent's turn over a statistic
        pass


def projects_module():
    """local/bin/projects as a module: its repo helpers commit, push and pull the list repo."""
    from importlib.machinery import SourceFileLoader
    import importlib.util
    loader = SourceFileLoader("projects", PROJECTS_CMD)
    spec = importlib.util.spec_from_loader("projects", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def read_file(path):
    rows = []
    try:
        for line in open(path):
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if d["h"] < START:
                continue
            rows.append((d["h"], d["x"], d.get("s", ""), d.get("p", ""), d.get("m", "?"), d.get("a", ""),
                         *(d.get(SHORT[k], 0) for k in SUMS)))
    except OSError:
        pass
    return rows


def export(db, months):
    """Write this PC's rows of each month to its sync file, and its logins' labels (accounts.json: the
    other PC names an account it never logged in to the same way). A session-hour in the file that the
    db lacks (its log deleted before this db read it, a db rebuilt) is kept."""
    folder = f"{SYNC_DIR}/{PC}"
    os.makedirs(folder, exist_ok=True)
    names = {uid: {"label": v["label"], "plan": v["plan"]} for uid, v in claude_logins().items()}
    path = f"{folder}/accounts.json"
    try:
        same = json.load(open(path)) == names
    except (OSError, ValueError):
        same = False
    if not same:
        with open(path, "w") as f:
            json.dump(names, f, indent=1, sort_keys=True)
            f.write("\n")
    for month in sorted(months):
        lo, hi = month_hours(month)
        rows = db.execute(f"SELECT {', '.join(COLS[1:])} FROM usage WHERE pc = ? AND hour >= ? AND hour < ?",
                          (PC, lo, hi)).fetchall()
        have = {(r[0], r[1], r[2]) for r in rows}
        path = f"{folder}/{month}.jsonl"
        rows += [r for r in read_file(path) if (r[0], r[1], r[2]) not in have]
        if not rows:
            if os.path.exists(path):   # all of it from before the start date
                os.unlink(path)
            continue
        with open(path, "w") as f:   # in place
            for r in sorted(rows, key=lambda r: (r[0], r[1], r[2], r[3], r[4])):
                d = {"h": r[0], "x": r[1], "s": r[2], "p": r[3], "m": r[4], "a": r[5]}
                d.update({SHORT[k]: v for k, v in zip(SUMS, r[6:]) if v})
                f.write(json.dumps(d, separators=(",", ":")) + "\n")


def follow_rename(db):
    """This PC was renamed (its hostname): its rows go under the new name, in the db and from the old
    name's sync files to its own (export, at the next sync). The old folder keeps the rows that weren't this
    PC's (another PC had the same name); left with none, it gets a `moved` note naming the new one, so the
    other PCs drop what they read from it. Called before anything reads or writes rows."""
    old = meta(db, "pc")
    if old is None:   # a db from before names were kept: one name in it, not this one, was this PC's
        names = [n for (n,) in db.execute("SELECT DISTINCT pc FROM usage")]
        old = names[0] if len(names) == 1 else PC
    if old == PC:
        if meta(db, "pc") is None:
            set_meta(db, "pc", PC)
            db.commit()
        return
    db.execute("UPDATE OR REPLACE usage SET pc = ? WHERE pc = ?", (PC, old))
    mine = set(db.execute("SELECT hour, harness, session FROM usage WHERE pc = ?", (PC,)))
    folder, months = f"{SYNC_DIR}/{old}", set()
    for path in glob.glob(f"{folder}/*.jsonl"):
        rows = read_file(path)
        rest = [r for r in rows if (r[0], r[1], r[2]) not in mine]
        if len(rest) == len(rows):
            continue
        months.add(os.path.basename(path)[:-6])
        if not rest:
            os.unlink(path)
            continue
        with open(path, "w") as f:   # in place
            for r in rest:
                d = {"h": r[0], "x": r[1], "s": r[2], "p": r[3], "m": r[4], "a": r[5]}
                d.update({SHORT[k]: v for k, v in zip(SUMS, r[6:]) if v})
                f.write(json.dumps(d, separators=(",", ":")) + "\n")
    if os.path.isdir(folder) and not glob.glob(f"{folder}/*.jsonl"):
        for name in os.listdir(folder):
            os.unlink(f"{folder}/{name}")
        with open(f"{folder}/moved", "w") as f:
            f.write(PC + "\n")
    set_meta(db, "dirty", sorted(set(meta(db, "dirty", [])) | months))
    set_meta(db, "renamed", sorted(set(meta(db, "renamed", [])) | {old}))   # its folder goes with the next commit
    set_meta(db, "pc", PC)
    db.commit()


def forget_old(db):
    """The start date changed: the rows before it go, from the db now and from this PC's sync files at the
    next sync (every month of them is marked dirty). Another PC's files are its own to clean: what's still
    in them is skipped (read_file)."""
    if meta(db, "start", 0) == START:
        return
    db.execute("DELETE FROM usage WHERE hour < ?", (START,))
    months = {os.path.basename(p)[:-6] for p in glob.glob(f"{SYNC_DIR}/{PC}/*.jsonl")}
    set_meta(db, "dirty", sorted(set(meta(db, "dirty", [])) | months))
    set_meta(db, "start", START)
    db.commit()


def import_files(db, own=False):
    """Read the other PCs' sync files that changed into the db, each month replacing what was kept of
    that PC's month. own: also this PC's own files, adding only the session-hours the db lacks (a db
    started afresh gets back the history whose logs are gone)."""
    names = meta(db, "logins", {}) or {}
    for path in glob.glob(f"{SYNC_DIR}/*/accounts.json"):   # the other PCs' logins, for their labels
        if os.path.basename(os.path.dirname(path)) != PC:
            try:
                for uid, v in json.load(open(path)).items():
                    names.setdefault(uid, v)
            except (OSError, ValueError, AttributeError):
                pass
    set_meta(db, "logins", names)
    for folder in sorted(glob.glob(f"{SYNC_DIR}/*/")):
        pc = os.path.basename(folder.rstrip("/"))
        if os.path.exists(f"{folder}moved"):   # that PC is under another name now (follow_rename)
            db.execute("DELETE FROM usage WHERE pc = ?", (pc,))
            continue
        if pc == PC and not own:
            continue
        for path in sorted(glob.glob(f"{folder}*.jsonl")):
            month = os.path.basename(path)[:-6]
            if not re.fullmatch(r"\d{4}-\d{2}", month):
                continue
            lo, hi = month_hours(month)
            if pc == PC:
                have = {r for r in db.execute("SELECT hour, harness, session FROM usage WHERE pc = ? AND hour >= ? "
                                              "AND hour < ?", (PC, lo, hi))}
                rows = [own_login(r) for r in read_file(path) if (r[0], r[1], r[2]) not in have]
            else:
                if not changed(db, f"sync:{path}", [path]):
                    continue
                db.execute("DELETE FROM usage WHERE pc = ? AND hour >= ? AND hour < ?", (pc, lo, hi))
                rows = read_file(path)
            db.executemany(f"INSERT OR REPLACE INTO usage ({', '.join(COLS)}) VALUES ({', '.join('?' * len(COLS))})",
                           [(pc, *r) for r in rows])


def own_login(r):
    """A row this PC wrote before accounts were login ids: its Claude account was agentmux's folder name
    ("account-2"), turned into that folder's login."""
    if r[1] == "claude" and r[5] and not re.fullmatch(r"[0-9a-f-]{36}", r[5]):
        uid = {v["folder"]: u for u, v in claude_logins().items()}.get(r[5], "")
        r = (*r[:5], uid, *r[6:])
    return r


def sync(collect=True):
    """Update, commit and push this PC's months that changed, pull, read the other PCs'. Returns a
    problem to report, or ""."""
    if collect:
        update(sync_after=False)
    if not os.path.isdir(f"{LIST_DIR}/.git"):
        return f"{LIST_DIR} isn't a git repo (projects init / projects clone): usage stays on this PC"
    with locked(True):
        db = connect()
        follow_rename(db)
        forget_old(db)
        problem = ""
        try:
            projects = projects_module()
        except Exception as e:   # no projects command here: nothing to sync through
            return str(e)
        if not meta(db, "restored"):   # a new db: this PC's history from its own files first
            import_files(db, own=True)
            set_meta(db, "restored", True)
            db.commit()
        dirty, renamed = meta(db, "dirty", []), meta(db, "renamed", [])
        if dirty or renamed:
            export(db, dirty)
            problem = projects.commit(f"usage: {PC}" + "".join(f" (was {n})" for n in renamed),
                                      (f"usage/{PC}", *(f"usage/{n}" for n in renamed)))
            if not problem or "push" in problem:   # committed: a push that failed goes with the next one
                set_meta(db, "dirty", [])
                set_meta(db, "renamed", [])
        pulled = projects.list_pull()
        problem = problem or pulled
        import_files(db)
        set_meta(db, "synced", time.time())
        db.commit()
        db.close()
    return problem


def rebuild():
    """Start the db afresh: every log read again from the start, this PC's history whose logs are gone
    and the other PCs' back from the sync files."""
    with locked(True):
        for p in (DB, DB + "-wal", DB + "-shm"):
            if os.path.exists(p):
                os.unlink(p)
    update(sync_after=False)
    if os.path.isdir(SYNC_DIR):
        with locked(True):
            db = connect()
            import_files(db, own=True)
            import_files(db)
            set_meta(db, "restored", True)
            db.commit()
            db.close()


# ---- reading it back ------------------------------------------------------------------------------
_prices = None


def prices():
    global _prices
    if _prices is None:
        try:
            _prices = json.load(open(PRICES))
        except (OSError, ValueError):
            _prices = {"models": {}}
    return _prices


def price_of(model):
    """The model's prices per million tokens, or None. Matched exactly, then without a date suffix, then
    by the longest listed name it starts with."""
    table = prices().get("models", {})
    m = (model or "").lower()
    if m in table:
        return table[m]
    bare = re.sub(r"[-@]\d{8}$", "", m)
    if bare in table:
        return table[bare]
    best = max((k for k in table if m.startswith(k)), key=len, default=None)
    return table.get(best)


PARTS = ("input", "output", "cache_write", "cache_read")


def cost_parts(r):
    """A row's API-price equivalent in dollars, split by kind of token ({PARTS: $}), or None if the model's
    price isn't known. opencode keeps its own total, which it doesn't split: it's all under "input"."""
    if r["harness"] == "opencode":
        return {"input": r["own_cost"] or 0, "output": 0, "cache_write": 0, "cache_read": 0}
    p = price_of(r["model"])
    if not p:
        return None
    w1h = r["cache_write_1h"]
    return {"input": r["input"] * p["input"] / 1e6, "output": r["output"] * p["output"] / 1e6,
            "cache_write": ((r["cache_write"] - w1h) * p.get("cache_write_5m", p["input"] * 1.25)
                            + w1h * p.get("cache_write_1h", p["input"] * 2)) / 1e6,
            "cache_read": r["cache_read"] * p.get("cache_read", p["input"] * 0.1) / 1e6}


def cost(r):
    """A row's API-price equivalent in dollars, or None if the model's price isn't known."""
    parts = cost_parts(r)
    return None if parts is None else sum(parts.values())


def work(r):
    return r["input"] + r["cache_write"] + r["output"]


def rows(since=None, until=None, where="", args=()):
    """Every bucket (dicts, COLS) from `since` (epoch s) on; where/args: an extra SQL condition."""
    db = connect()
    cond, vals = ["1"], []
    if since is not None:
        cond.append("hour >= ?")
        vals.append(int(since) // 3600)
    if until is not None:
        cond.append("hour < ?")
        vals.append(int(until) // 3600)
    if where:
        cond.append(where)
        vals += list(args)
    out = [dict(zip(COLS, r)) for r in db.execute(
        f"SELECT {', '.join(COLS)} FROM usage WHERE {' AND '.join(cond)}", vals)]
    db.close()
    return out


def total(rs):
    """Sums of a list of rows, with work, cost (None if no row's price is known), its split by kind of
    token (cost_of) and the work of rows with no price (unpriced)."""
    t = dict.fromkeys(SUMS, 0)
    t.update(work=0, cost=None, unpriced=0, sessions=len({(r["pc"], r["session"]) for r in rs}),
             cost_of=dict.fromkeys(PARTS, 0.0))
    for r in rs:
        for k in SUMS:
            t[k] += r[k]
        t["work"] += work(r)
        parts = cost_parts(r)
        if parts is None:
            t["unpriced"] += work(r)
        else:
            t["cost"] = (t["cost"] or 0) + sum(parts.values())
            for k, v in parts.items():
                t["cost_of"][k] += v
    return t


def group(rs, key):
    """{key(row): [rows]}."""
    out = {}
    for r in rs:
        out.setdefault(key(r), []).append(r)
    return out


def day_start(days_ago=0):
    """Local midnight, days_ago days back, as epoch seconds."""
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday - days_ago, 0, 0, 0, 0, 0, -1))


def local_day(hour):
    return time.strftime("%Y-%m-%d", time.localtime(hour * 3600))


def session_work(sid):
    """All a session's work (input + cache writes + output) so far: agentmux's sidebar per thread."""
    if not sid or not os.path.exists(DB):
        return 0
    db = sqlite3.connect(DB, timeout=5)
    try:
        n = db.execute("SELECT SUM(input + cache_write + output) FROM usage WHERE session = ?", (sid,)).fetchone()[0]
    except sqlite3.Error:
        n = 0
    db.close()
    return n or 0


def session_cost(sid):
    """A session's API-price equivalent so far in dollars (a subscription pays none of it), 0 when no
    row of it has a known price: agentmux's thread rows and home screen."""
    if not sid or not os.path.exists(DB):
        return 0
    try:
        return sum(c for c in (cost(r) for r in rows(where="session = ?", args=(sid,))) if c)
    except sqlite3.Error:
        return 0


def account_label(harness, account):
    """A login's name: a Claude account (its id) as agentmux names it with its plan, "claude 2 (Pro)", on
    whichever PC it was used; another harness's account folder by agentmux's name; "" when unknown."""
    if not account:
        return ""
    if harness == "claude":
        v = logins().get(account)
        if not v:
            return f"account {account[:6]}"
        return v["label"] + (f" ({v['plan']})" if v.get("plan") else "")
    try:
        return json.load(open(ACCOUNTS)).get(harness, {}).get(account) or account
    except (OSError, ValueError):
        return account


def human(n):
    """1234 → 1.2K, 3400000 → 3.4M."""
    n = n or 0
    for div, unit in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            v = n / div
            return f"{v:.1f}{unit}" if v < 100 else f"{v:.0f}{unit}"
    return str(int(n))


def money(c):
    return "—" if c is None else f"${c:,.2f}" if c < 1000 else f"${c:,.0f}"


# ---- the command ----------------------------------------------------------------------------------
USAGE = """tokens — token usage per project, from every agent harness's logs (nothing here calls a model)

  tokens                      today, this week, this month; the top projects
  tokens projects [-d N]      every project over N days (default 30)
  tokens project NAME [-d N]  one project: its days, models, harnesses, sessions
  tokens update [-q]          read what's new in the logs (agentmux runs it after each turn)
  tokens sync [-q]            update, commit + push this PC's usage, pull the other PCs'
  tokens rebuild              start the db afresh from the logs and the sync files
  --json                      the numbers as JSON (projects, project, and the summary)

Work = input + cache writes + output; cache reads are counted apart (they're most of every raw count).
Cost is the API price equivalent (~/.config/tokens/prices.json); a subscription pays none of it.
"""


def _opts(args):
    days, quiet, as_json, rest = 30, False, False, []
    it = iter(args)
    for a in it:
        if a in ("-d", "--days"):
            days = int(next(it, "30"))
        elif a in ("-q", "--quiet"):
            quiet = True
        elif a == "--json":
            as_json = True
        else:
            rest.append(a)
    return days, quiet, as_json, rest


def _table(head, lines):
    widths = [max(len(str(x)) for x in col) for col in zip(head, *lines)]
    for i, line in enumerate([head] + lines):
        print("  " + "  ".join(str(x).ljust(w) if j == 0 else str(x).rjust(w) for j, (x, w) in enumerate(zip(line, widths))))


def _project_lines(rs, now):
    today, week = day_start(), day_start(6)
    out = []
    for name, prs in sorted(group(rs, lambda r: r["project"]).items(), key=lambda kv: -total(kv[1])["work"]):
        t = total(prs)
        out.append({"project": name, "work": t["work"], "today": sum(work(r) for r in prs if r["hour"] * 3600 >= today),
                    "week": sum(work(r) for r in prs if r["hour"] * 3600 >= week), "cache_read": t["cache_read"],
                    "cost": t["cost"], "sessions": t["sessions"],
                    "last": max(r["hour"] for r in prs) * 3600})
    return out


def main(args):
    cmd = args[0] if args and not args[0].startswith("-") else ""
    days, quiet, as_json, rest = _opts(args[1:] if cmd else args)
    if cmd in ("help", "-h", "--help"):
        print(USAGE, end="")
        return
    if cmd == "update":
        months = update(wait=not quiet)
        if not quiet:
            print("busy: another update is running" if months is None else
                  f"updated ({', '.join(sorted(months)) or 'nothing new'})")
        return
    if cmd == "sync":
        problem = sync()
        if problem and not quiet:
            print(problem, file=sys.stderr)
        return
    if cmd == "rebuild":
        rebuild()
        print("rebuilt")
        return
    update(wait=True, sync_after=False)
    now = time.time()
    if cmd == "projects":
        lines = _project_lines(rows(since=day_start(days - 1)), now)
        if as_json:
            print(json.dumps(lines, indent=1))
            return
        _table(("project", f"{days} days", "7 days", "today", "cost", "sessions", "last"),
               [(l["project"], human(l["work"]), human(l["week"]), human(l["today"]), money(l["cost"]),
                 l["sessions"], time.strftime("%b %d", time.localtime(l["last"]))) for l in lines])
        return
    if cmd == "project":
        name = " ".join(rest)
        rs = rows(since=day_start(days - 1), where="project = ?", args=(name,))
        if not rs:
            print(f"nothing for {name!r} in {days} days (tokens projects lists them)", file=sys.stderr)
            sys.exit(1)
        by_day = {d: total(v) for d, v in group(rs, lambda r: local_day(r["hour"])).items()}
        by_model = {m: total(v) for m, v in group(rs, lambda r: r["model"]).items()}
        by_harness = {HARNESSES.get(h, h): total(v) for h, v in group(rs, lambda r: r["harness"]).items()}
        t = total(rs)
        if as_json:
            print(json.dumps({"project": name, "days": days, "total": t, "by_day": by_day, "by_model": by_model,
                              "by_harness": by_harness}, indent=1))
            return
        print(f"{name}: {human(t['work'])} work · {human(t['cache_read'])} cache reads · {money(t['cost'])} · "
              f"{t['sessions']} sessions, {days} days")
        for title, table in (("day", by_day), ("model", by_model), ("harness", by_harness)):
            print()
            _table((title, "work", "output", "cache reads", "cost"),
                   [(k, human(v["work"]), human(v["output"]), human(v["cache_read"]), money(v["cost"]))
                    for k, v in sorted(table.items(), reverse=title == "day")])
        return
    if cmd:
        print(USAGE, end="", file=sys.stderr)
        sys.exit(2)
    month = rows(since=day_start(29))
    spans = [("today", day_start()), ("7 days", day_start(6)), ("30 days", day_start(29))]
    summary = {k: total([r for r in month if r["hour"] * 3600 >= since]) for k, since in spans}
    top = _project_lines([r for r in month if r["hour"] * 3600 >= day_start(6)], now)[:5]
    if as_json:
        print(json.dumps({"pc": PC, "spans": summary, "top_week": top}, indent=1))
        return
    for k, t in summary.items():
        print(f"  {k:8} {human(t['work']):>7} work  {human(t['cache_read']):>7} cache reads  {money(t['cost']):>9}")
    if top:
        print("\n  this week")
        for l in top:
            print(f"    {l['project'][:28]:28} {human(l['week']):>7}")
