"""prompts.py — which prompt of which thread changed what: "thread #2, prompt 25" and its files, with the lines.

Read from the agents' own logs (across.conversation; edits.py: what each of their steps noted that it changed), so two threads
in one folder are told apart, and a commit takes nothing away: git only knows what the folder looks like. A prompt's number is
its place in its conversation, 1 for the first, as the chat shows it. What a log says is kept until it grows (KEPT, in memory only:
the logs of a busy project are 200 MB). Claude Code notes for a shell command whatever changed in the folder while it ran, other
threads' work too: settle() gives each change to the thread that made it. A project's conversations of the last days that are no longer open are in it too: a thread's own from before a /clear, and closed ones.

  of_project(folder)   [{"thread", "no", "title", "n", "ts", "text", "files", "of"}] (a file's "in":
                       the project's other working folder it's in), the newest first; the prompts that
                       changed something. thread: the open thread's name, else the conversation's id; of: the thread it was, or ""
  diff(rows)           a file's lines as a diff's text
  uncommitted(folder)  {file: [thread's number, prompt's number, when]}: whose lines in it aren't committed yet (`agentmux prompts <folder>`,
                       for the app)"""
import contextlib, json, os, re, time
import across
import edits
import lib
import oldthreads

# whole files that git put there, from a commit made elsewhere: nobody's work here (a merge or a patch of the thread's own is,
# and a file put back with checkout -- is one step among its others)
BROUGHT = re.compile(r"\bgit\b[^\n;|&]*\s(?:pull|switch|stash|clone|rebase|checkout(?![^\n;|&]*(?:\s--\s|\.\w)))\b")
MOST = 80   # prompts
DAYS, CLOSED = 3, 10   # how far back conversations no longer open are read, and how many
KEPT = f"{lib.RUN}/prompts"   # {a conversation's id}.json: what turns_of() read, for as long as its log stays as it was
PICTURE = re.compile(r"\S*/agentmux/pasted/\S+\s*|\[Image #\d+\]\s*")   # a picture sent with it: its path says nothing


def said(text):
    """A prompt in one line, without its pictures' paths."""
    return " ".join(PICTURE.sub("", text).split()) or "A picture"


def of_file(who):
    """What stands over the files a prompt changed: who = [thread's number, prompt's number, …], or nothing."""
    return f"{f'Thread #{who[0]}' if who[0] else 'Closed thread'} \u00b7 Prompt {who[1]}" if who else "Not by a thread"


def number(items):
    """The next prompt's number in that conversation."""
    return next((i.get("n", 0) for i in reversed(items) if i["kind"] == "user"), 0) + 1


def threads(folder):
    """{name: its record} of the project's open threads."""
    st = lib.read_state()
    open_ = {t["name"] for t in lib.threads()}
    some = {n: r for n, r in st.get("sessions", {}).items() if n in open_ and folder in (r.get("project"), lib.rec_dir(r))}
    return {**some, **{n: r for n, r in st.get("app_threads", {}).items() if folder in (r.get("project"), lib.rec_dir(r))}}


def conversations(folder, open_):
    """[(its key, the thread it is or was, that one's number, title, record)]: the open threads', then those no longer open."""
    titles = {t["name"]: lib.thread_title(t) for t in lib.threads()}
    number_of = lambda name: name.rsplit(lib.SEP, 1)[-1]
    out = [(n, n, number_of(n), titles.get(n) or r.get("title", ""), r) for n, r in open_.items()]
    was = {sid: n for n, r in open_.items() for sid in r.get("was", ())}
    now, since, few = {r.get("id") or r.get("sid") for r in open_.values()}, time.time() - DAYS * 86400, 0
    for t in oldthreads.look()[0]:   # (the newest first)
        if t["used"] < since or few == CLOSED:
            break
        if t["id"] in now or t["open"] or folder not in (t["project"], t["cwd"]) or not t["asked"]:
            continue
        few += 1
        name = was.get(t["id"], "")
        out.append((t["id"], name, f"{number_of(name)} (earlier)" if name else "", t["title"], {"harness": t["harness"], "id": t["id"], "project": t["cwd"] or folder}))
    return out


def _steps(items):
    """What the steps changed, those that are done: edits.py's, with "at" and "until", and "told": the words of a shell command that
    was watched (what changed meanwhile may be another's). "mute": one nothing was noted of, since it failed or went on in the
    background; it may have changed files all the same."""
    out = []
    for i in items:
        if i.get("kind") != "tool" or i.get("result") is None:
            continue
        command = str((i.get("input") or {}).get("command") or "") if i.get("name") == "Bash" else ""
        when = {"at": i.get("ts") or 0, "until": i.get("until") or i.get("ts") or 0}
        if command and BROUGHT.search(command):
            continue
        if command and not i.get("edits") and (i.get("error") or "output" in i):
            out.append({**when, "files": [], "more": [], "told": command, "mute": True})
        if i.get("error") and not i.get("edits"):   # (a command that failed may have changed files first: then its agent noted them)
            continue
        e = edits.of(i, whole=True)
        if e:
            out.append({**e, **when, **({"told": command} if command and i.get("edits") else {}), "files": [{"state": "changed", "rows": [], "adds": 0, "dels": 0, "cut": 0, **f} for f in e["files"] if f.get("path")]})
    return out


def _names(command, path):
    """How much of a path a command says: 0 not even the file's name, 2 its folder too…"""
    parts, best, at = path.strip("/").split("/"), 0, -1
    part_of = lambda c: c.isalnum() or c in "_-"
    while best < len(parts) and (at := command.find(parts[-1], at + 1)) >= 0:
        end, n = at + len(parts[-1]), 1
        if command[end:end + 1] and part_of(command[end]) or at and (part_of(command[at - 1]) or command[at - 1] == "."):   # (a longer name)
            continue
        start = at
        while n < len(parts) and command.endswith(parts[-n - 1] + "/", 0, start):
            start -= len(parts[-n - 1]) + 1
            n += 1
        best = max(best, n)
    return best


def settle(every):
    """Steps of all the conversations: a change that several noted stays with the one that made it, one that only a bystander noted
    goes to the command that did it. An agent's own edit is always its own; of two commands it's the one that names the file, else
    the one that took less time."""
    by, mute = {}, [s for s in every if s.get("mute")]
    for s in every:
        for f in s["files"]:
            by.setdefault(f["path"], []).append((s, _lines((r[1], r[2]) for r in f["rows"])))
        for p in s["more"]:
            by.setdefault(p, []).append((s, None))
    meet = lambda a, b: a is not b and a["at"] < b["until"] and b["at"] <= a["until"]
    says = lambda s, p: _names(s["told"], p) if "told" in s else 99
    rank = lambda s, p: (says(s, p), s["at"] - s["until"], -s["at"])
    lost, given = [], []
    for p, some in by.items():
        for s, own in some:
            if "told" not in s:
                continue
            others, near = [(t, l) for t, l in some if meet(s, t)], [t for t in mute if meet(s, t)]
            if not others and not near:
                continue
            mine = says(s, p)
            if any((own is None or l is None or own & l or not own and not l) and rank(t, p) > rank(s, p) and (not mine or own is None or own <= (l or set()))
                   for t, l in others):
                lost.append((s, p))
            elif not mine and (t := max((t for t in near if _names(t["told"], p)), key=lambda t: rank(t, p), default=None)):
                lost.append((s, p))
                given.append((t, s, p))
    for t, s, p in given:
        t["files"] = t["files"] + [f for f in s["files"] if f["path"] == p]
        t["more"] = t["more"] + [m for m in s["more"] if m == p]
    for s, p in lost:
        s["files"], s["more"] = [f for f in s["files"] if f["path"] != p], [m for m in s["more"] if m != p]


def turns_of(rec):
    """[[when, its words, its steps]]: every prompt of a conversation, the first first."""
    path = lib.conversation_file(rec["harness"], lib.rec_dir(rec), rec["id"]) if rec.get("harness") == "claude" and rec.get("id") else None   # (the others' are small, or a database)
    import chat   # (it imports this)
    kept, now = f"{KEPT}/{rec['id']}.json" if path else "", None
    try:
        st = os.stat(path)
        now = [path, st.st_size, st.st_mtime_ns, *(os.stat(m.__file__).st_mtime_ns for m in (edits, chat)), os.stat(__file__).st_mtime_ns]
        with open(kept) as f:
            if json.loads(f.readline()) == now:
                return json.loads(f.readline())
    except (OSError, TypeError, ValueError):
        pass
    items, _pos = across.conversation(rec, 0)
    out = [[mine.get("ts") or 0, mine["text"], _steps(rest)] for mine, rest in across.turns(items) if mine]
    if now:
        with contextlib.suppress(OSError):
            os.makedirs(KEPT, mode=0o700, exist_ok=True)
            with open(tmp := f"{kept}.{os.getpid()}", "w") as f:
                f.write(json.dumps(now) + "\n" + json.dumps(out))
            os.replace(tmp, kept)
    return out


def tidy():
    """What is kept of conversations that are gone, or not looked at for DAYS."""
    with contextlib.suppress(OSError), os.scandir(KEPT) as it:
        for e in it:
            with contextlib.suppress(OSError, ValueError):
                with open(e.path) as f:
                    there = os.path.exists(json.loads(f.readline())[0])
                if not there or time.time() - e.stat().st_mtime > DAYS * 86400:
                    os.unlink(e.path)


def copies_of(repo):
    """The repo's other working folders (git worktree), that are there."""
    rc, out = lib.git(repo, "worktree", "list", "--porcelain")
    return [p for l in out.splitlines() if l.startswith("worktree ") and (p := l[9:]) != os.path.realpath(repo) and os.path.isdir(p)] if rc == 0 else []


def _places(paths, folder, tracked, others=()):
    """{path: its place in the project}. others: the project's other working folders. A file of a copy of the project elsewhere (a git worktree, gone since) is the project's
    file; one in a temporary folder is nobody's; another project's keeps its whole path."""
    out, copies = {}, {o.rstrip("/") + "/" for o in others}
    for p in paths:
        if not p.startswith("/"):   # (from a shell command: from wherever it was; its file if only one ends so)
            end = "/" + re.sub(r"^(?:\.\.?/)+", "", p)
            same = [t for t in tracked if ("/" + t).endswith(end)]
            if len(same) == 1:
                out[p] = same[0]
            continue
        if p.startswith(folder + "/"):
            out[p] = p[len(folder) + 1:]
            continue
        if any(p.startswith(c) for c in copies):
            continue
        parts = p.strip("/").split("/")
        for k in range(1, len(parts) - 1):   # (two names at least: a lone "main.py" is in many a folder)
            if "/".join(parts[k:]) in tracked:
                out[p] = "/".join(parts[k:])
                copies.add("/" + "/".join(parts[:k]) + "/")
                break
    for p in paths:
        if p not in out and p.startswith("/"):
            copy = next((c for c in copies if p.startswith(c)), None)
            if copy:
                out[p] = p[len(copy):]
            elif not p.startswith(("/tmp/", "/run/", "/dev/", "/var/tmp/")):
                out[p] = p.replace(lib.HOME, "~", 1)
    return out


def of_project(folder, most=MOST):
    folder = folder.rstrip("/")
    tracked, others = set(), []
    for repo in lib.nested_repos(folder) or [folder]:
        others += copies_of(repo) if repo == folder else []   # (one of several side by side: its files' places start with its name)
        rc, out = lib.git(repo, "ls-files", "-z")
        tracked |= {os.path.relpath(os.path.join(repo, f), folder) for f in out.split("\0") if f} if rc == 0 else set()
    found, told, turns = [], set(), []
    for key, name, no, title, rec in conversations(folder, threads(folder)):
        for n, (ts, text, steps) in enumerate(turns_of(rec), 1):
            if ts and (ts, text) in told:   # (a conversation branched off another has its prompts too)
                continue
            told.add((ts, text))
            turns.append((key, name, no, title, lib.rec_dir(rec) or folder, n, ts, text, steps))   # (rec_dir: a worktree thread's own folder)
    settle([s for t in turns for s in t[-1]])
    tidy()
    for key, name, no, title, root, n, ts, text, steps in turns:
        if any(s["files"] or s["more"] for s in steps):
            files, more, _lost = edits.merged(steps)
            files += [{"path": p, "state": "changed", "rows": [], "adds": 0, "dels": 0, "cut": 0} for p in more]
            places = _places([f["path"] for f in files], root.rstrip("/"), tracked, [o for o in (*others, folder) if o != root.rstrip("/")])
            seen = {}
            for f in files:   # (the same file here and in a copy: the copy's work, merged since)
                at = places.get(f["path"])
                if at and (at not in seen or len(f["rows"]) > len(seen[at]["rows"])):
                    state = "new" if f["state"] == "wrote" and at not in tracked else f["state"]
                    seen[at] = {**f, "state": state, "place": at, "in": next((o for o in others if f["path"].startswith(o + "/")), "")}
            if seen:
                found.append({"thread": key, "of": name, "no": no, "title": title, "n": n,
                              "ts": ts, "text": said(text), "files": sorted(seen.values(), key=lambda f: f["place"])})
    return sorted(found, key=lambda p: -p["ts"])[:most]


def _lines(rows):
    return {(s, t.strip()) for s, t in rows if s in "+-" and t.strip(" \t{}()[];,")}   # (a lone bracket is anybody's)


def uncommitted(folder, made=None):
    """The newest prompt whose lines are among what git says isn't committed: another thread may have changed the same file since,
    and committed that. One most of whose lines there are committed gives way to one whose aren't: a shell command that ran while
    another thread wrote is noted with that one's lines too. Then who changed it last without a line to go by (a
    picture, only its name noted). A file new to git has all its lines waiting."""
    folder, out, waiting = folder.rstrip("/"), {}, {}
    for repo in lib.nested_repos(folder) or [folder]:
        rc, text = lib.git(repo, "diff", "HEAD", "-U0", "--no-color", "--no-ext-diff", "--no-renames", "--relative", "--src-prefix=a/", "--dst-prefix=b/")
        for part in re.split(r"^diff --git ", text, flags=re.M)[1:] if rc == 0 else ():
            head, _, body = part.partition("\n@@")
            name = re.search(r"^\+\+\+ b/(.*)$", head, re.M) or re.search(r"^--- a/(.*)$", head, re.M)
            if name:
                waiting[os.path.relpath(os.path.join(repo, name[1].rstrip("\t")), folder)] = _lines((l[:1], l[1:]) for l in body.split("\n") if l[:1] in ("+", "-"))
        rc, new = lib.git(repo, "ls-files", "-o", "--exclude-standard", "-z")
        for name in [n for n in new.split("\0") if n][:200] if rc == 0 else ():
            try:
                with open(os.path.join(repo, name), errors="replace") as f:
                    waiting[os.path.relpath(os.path.join(repo, name), folder)] = _lines(("+", l) for l in f.read(1 << 20).split("\n"))
            except OSError:
                pass
    made = of_project(folder) if made is None else made
    for least in (.5, 0, None):   # the part of its lines that must be among them (None: it has none to go by)
        for p in made:
            for f in p["files"]:
                if f["place"] in out:
                    continue
                own = _lines((r[1], r[2]) for r in f["rows"])
                same = waiting.get(f["place"], set()) & own
                if not own if least is None else same and len(same) >= least * len(own):
                    out[f["place"]] = [p["no"], p["n"], p["ts"]]
    return out


def diff(rows):
    """A file's rows as a diff's text, as diffview draws it. (Rows without numbers: an agent that notes only what it was told
    to write.)"""
    out, some, end = [], [], 0

    def flush():
        nonlocal end
        if not some:
            return
        olds = next((n - sum(r[1] != "+" for r in some[:k]) for k, (n, s, _t) in enumerate(some) if s == "-" and n), None)
        news = next((n - sum(r[1] != "-" for r in some[:k]) for k, (n, s, _t) in enumerate(some) if s != "-" and n), None)
        old, new = olds or news or 1, news or olds or 1
        if out and new < end:   # (an earlier place, changed in a later step)
            out.append("\u22ef")
        end = new + sum(r[1] != "-" for r in some)
        out.append(f"@@ -{old} +{new} @@")
        out.extend(s + t for _n, s, t in some)
        some.clear()
    for r in rows:
        if r[1] == "@":
            flush()
        else:
            some.append(r)
    flush()
    return "\n".join(out)
