"""limits.py — `agentmux limits`: Claude Code's status line command. Claude Code hands it its own 5-hour and
weekly limits after each answer (its documented `rate_limits`), kept here per account for lib.account_usage;
it prints nothing, so no status line shows. No login is used and nothing is asked of a server.

Kept light (no lib): Claude Code runs it at every change of a conversation."""
import fcntl, json, os, sys, time

CACHE = os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache")
FILE = f"{CACHE}/agentmux/claude-limits.json"   # {account: {"five_hour": [percent, reset], "seven_day": …, "at", "seen"}}
FIELDS = {"five_hour": "5-hour", "seven_day": "weekly"}


def merge(rec, data, now):
    """The account's record with what one conversation reports. An idle conversation keeps reporting what its
    last answer said, hours old: taken only if it has had an answer since (its API time grew), or if it is
    further along than what's known (a later window, or more used in the same one). True if it's news."""
    seen, sid = rec.setdefault("seen", {}), data.get("session_id", "")
    spent = (data.get("cost") or {}).get("total_api_duration_ms") or 0
    if seen.get(sid) == spent:   # nothing new since it last said so (a limit given back early would go up again)
        return False
    answered = sid in seen and spent > seen[sid]
    seen.pop(sid, None)
    seen[sid] = spent   # the newest last: the oldest go
    for old in list(seen)[:-60]:
        del seen[old]
    news = False
    for field in FIELDS:
        w = (data.get("rate_limits") or {}).get(field) or {}
        if w.get("used_percentage") is None:
            continue
        new, known = [float(w["used_percentage"]), w.get("resets_at") or 0], rec.get(field)
        same = known and abs(new[1] - known[1]) < 120   # its reset time wobbles by a second or so
        if not known or answered or (new[0] > known[0] if same else new[1] > known[1]):
            rec[field], news = new, True
    if news:
        rec["at"] = now
    return news


def change(account, fn):
    """fn(the account's record), kept."""
    os.makedirs(os.path.dirname(FILE), mode=0o700, exist_ok=True)
    with open(FILE + ".lock", "w") as lock:   # several conversations at once
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            with open(FILE) as f:
                every = json.load(f)
        except (OSError, ValueError):
            every = {}
        rec = every.get(account)
        if rec is None:   # the first time: what agentmux knew, so an idle conversation can't put an old one back
            rec = every[account] = {}
            try:
                with open(f"{CACHE}/agentmux/usage.json") as f:
                    had = {w[0]: w[1:3] for w in json.load(f)[f"claude/{account}"]["windows"]}
                rec.update({k: had[n] for k, n in FIELDS.items() if n in had})
            except (OSError, ValueError, KeyError):
                pass
        fn(rec)
        with open(FILE + ".new", "w") as f:
            json.dump(every, f)
        os.replace(FILE + ".new", FILE)


def asked(account, saved):
    """What Claude Code's /usage just answered (lib.claude_asks), kept here too: an idle conversation's old
    reading is then measured against it."""
    from datetime import datetime
    at, raw = saved.get("fetchedAtMs", 0) / 1000, saved.get("utilization") or {}

    def put(rec):
        if at <= rec.get("at", 0):   # a thread has answered since
            return
        for field in FIELDS:
            w = raw.get(field) or {}
            if w.get("utilization") is None:
                continue
            try:
                reset = datetime.fromisoformat(w["resets_at"]).timestamp() if w.get("resets_at") else 0
            except ValueError:
                reset = 0
            rec[field], rec["at"] = [float(w["utilization"]), reset], at
    change(account, put)


def main():
    try:
        data = json.load(sys.stdin)
    except ValueError:
        return
    if not data.get("rate_limits"):   # before a conversation's first answer, or an API key
        return
    folder = os.environ.get("CLAUDE_CONFIG_DIR", "").rstrip("/")
    account = "main" if folder in ("", os.path.expanduser("~/.claude")) else os.path.basename(folder)
    change(account, lambda rec: merge(rec, data, time.time()))
