"""prompts.py — which prompt of which thread changed what: "thread #2, prompt 25" and its files, with the lines.

Read from the agents' own logs (across.conversation; edits.py: what each of their steps noted that it changed), so two threads
in one folder are told apart, and a commit takes nothing away: git only knows what the folder looks like. A prompt's number is
its place in its conversation, 1 for the first, as the chat shows it. All threads of a project take 0.1 to 0.3 s: nothing is kept.

  of_project(folder)   [{"thread", "no", "title", "n", "ts", "text", "files"}], the newest first; the prompts that changed something
  diff(rows)           a file's lines as a diff's text
  last(folder)         {file: [thread's number, prompt's number, when]}: who changed it last (`agentmux prompts <folder>`, for the app)"""
import os, re
import across
import edits
import lib

# whole files that git put there, from a commit made elsewhere: nobody's work here (a merge or a patch of the thread's own is)
BROUGHT = re.compile(r"\bgit\b[^\n;|&]*\s(?:pull|checkout|switch|stash|clone|restore|rebase)\b")
MOST = 80   # prompts
PICTURE = re.compile(r"\S*/agentmux/pasted/\S+\s*|\[Image #\d+\]\s*")   # a picture sent with it: its path says nothing


def said(text):
    """A prompt in one line, without its pictures' paths."""
    return " ".join(PICTURE.sub("", text).split()) or "A picture"


def of_file(who):
    """What stands over the files a prompt changed: who = [thread's number, prompt's number, …], or nothing."""
    return f"Thread #{who[0]} \u00b7 Prompt {who[1]}" if who else "You, or a closed thread"


def number(items):
    """The next prompt's number in that conversation."""
    return next((i.get("n", 0) for i in reversed(items) if i["kind"] == "user"), 0) + 1


def threads(folder):
    """{name: its record} of the project's open threads."""
    st = lib.read_state()
    open_ = {t["name"] for t in lib.threads()}
    some = {n: r for n, r in st.get("sessions", {}).items() if n in open_ and folder in (r.get("project"), lib.rec_dir(r))}
    return {**some, **{n: r for n, r in st.get("app_threads", {}).items() if folder in (r.get("project"), lib.rec_dir(r))}}


def _steps(items):
    """What the steps changed, those that are done and went well."""
    out = []
    for i in items:
        if i.get("kind") != "tool" or i.get("error") or i.get("result") is None:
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
    found, titles = [], {t["name"]: lib.thread_title(t) for t in lib.threads()}
    for name, rec in threads(folder).items():
        root = lib.rec_dir(rec) or folder   # (a worktree thread's own folder)
        items, _pos = across.conversation(rec, 0)
        for n, (mine, rest) in enumerate((t for t in across.turns(items) if t[0]), 1):
            files, more, _lost = edits.merged(_steps(rest))
            files += [{"path": p, "state": "changed", "rows": [], "adds": 0, "dels": 0, "cut": 0} for p in more]
            places = _places([f["path"] for f in files], root.rstrip("/"), tracked)
            seen = {}
            for f in files:   # (the same file here and in a copy: the copy's work, merged since)
                at = places.get(f["path"])
                if at and (at not in seen or len(f["rows"]) > len(seen[at]["rows"])):
                    seen[at] = {**f, "place": at}
            if seen:
                found.append({"thread": name, "no": name.rsplit(lib.SEP, 1)[-1], "title": titles.get(name) or rec.get("title", ""), "n": n,
                              "ts": mine.get("ts") or 0, "text": said(mine["text"]), "files": sorted(seen.values(), key=lambda f: f["place"])})
    return sorted(found, key=lambda p: -p["ts"])[:most]


def last(folder):
    out = {}
    for p in of_project(folder):
        for f in p["files"]:
            out.setdefault(f["place"], [p["no"], p["n"], p["ts"]])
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
