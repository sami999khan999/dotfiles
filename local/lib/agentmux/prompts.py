"""prompts.py — which prompt of which thread changed what: "thread #2, prompt 25" and its files, with the lines.

Read from the agents' own logs (across.conversation; edits.py: what each of their steps noted that it changed), so two threads
in one folder are told apart, and a commit takes nothing away: git only knows what the folder looks like. A prompt's number is
its place in its conversation, 1 for the first, as the chat shows it. A project's threads take 0.1 to 0.5 s: nothing is kept. Its
conversations of the last days that are no longer open are in it too: a thread's own from before a /clear, and closed ones.

  of_project(folder)   [{"thread", "no", "title", "n", "ts", "text", "files", "of"}], the newest first; the prompts that
                       changed something. thread: the open thread's name, else the conversation's id; of: the thread it was, or ""
  diff(rows)           a file's lines as a diff's text
  uncommitted(folder)  {file: [thread's number, prompt's number, when]}: whose lines in it aren't committed yet (`agentmux prompts <folder>`,
                       for the app)"""
import os, re, time
import across
import edits
import lib
import oldthreads

# whole files that git put there, from a commit made elsewhere: nobody's work here (a merge or a patch of the thread's own is,
# and a file put back with checkout -- is one step among its others)
BROUGHT = re.compile(r"\bgit\b[^\n;|&]*\s(?:pull|switch|stash|clone|rebase|checkout(?![^\n;|&]*(?:\s--\s|\.\w)))\b")
MOST = 80   # prompts
DAYS, CLOSED = 3, 10   # how far back conversations no longer open are read, and how many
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
    """What the steps changed, those that are done."""
    out = []
    for i in items:
        if i.get("kind") != "tool" or i.get("result") is None:
            continue
        if i.get("error") and not i.get("edits"):   # (a command that failed may have changed files first: then its agent noted them)
            continue
        if i.get("name") == "Bash" and BROUGHT.search(str((i.get("input") or {}).get("command") or "")):
            continue
        e = edits.of(i, whole=True)
        if e:
            out.append({**e, "files": [{"state": "changed", "rows": [], "adds": 0, "dels": 0, "cut": 0, **f} for f in e["files"] if f.get("path")]})
    return out


def _places(paths, folder, tracked):
    """{path: its place in the project}. A file of a copy of the project elsewhere (a git worktree, gone since) is the project's
    file; one in a temporary folder is nobody's; another project's keeps its whole path."""
    out, copies = {}, set()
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
    tracked = set()
    for repo in lib.nested_repos(folder) or [folder]:
        rc, out = lib.git(repo, "ls-files", "-z")
        tracked |= {os.path.relpath(os.path.join(repo, f), folder) for f in out.split("\0") if f} if rc == 0 else set()
    found, told = [], set()
    for key, name, no, title, rec in conversations(folder, threads(folder)):
        root = lib.rec_dir(rec) or folder   # (a worktree thread's own folder)
        items, _pos = across.conversation(rec, 0)
        for n, (mine, rest) in enumerate((t for t in across.turns(items) if t[0]), 1):
            if mine.get("ts") and (mine["ts"], mine["text"]) in told:   # (a conversation branched off another has its prompts too)
                continue
            told.add((mine.get("ts"), mine["text"]))
            files, more, _lost = edits.merged(_steps(rest))
            files += [{"path": p, "state": "changed", "rows": [], "adds": 0, "dels": 0, "cut": 0} for p in more]
            places = _places([f["path"] for f in files], root.rstrip("/"), tracked)
            seen = {}
            for f in files:   # (the same file here and in a copy: the copy's work, merged since)
                at = places.get(f["path"])
                if at and (at not in seen or len(f["rows"]) > len(seen[at]["rows"])):
                    seen[at] = {**f, "place": at}
            if seen:
                found.append({"thread": key, "of": name, "no": no, "title": title, "n": n,
                              "ts": mine.get("ts") or 0, "text": said(mine["text"]), "files": sorted(seen.values(), key=lambda f: f["place"])})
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
