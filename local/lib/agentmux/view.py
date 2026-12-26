#!/usr/bin/env python3
# view.py — search, filter and sort for agentmux's two sidebars (sidebar.py): which rows a list shows and
# in what order. Pure: the sidebar hands it its rows, each with `meta` (what it knows of the project or
# thread, gathered while building them), and gets back the ones to show; nothing here reads a file
# except a thread's own prompts, and only for a `>` search (meta["prompts"], read by the sidebar, cached).
#
# A view is {"q": search text, "filter": id, "sort": id, "scope": "project" | "all"}. Only filter, sort
# and scope are kept in agentmux's state (view_projects / view_threads); the search text is for now.
import re

# filters: id -> (label, test(meta)). Agent filters (threads) are added for the agents listed.
FILTERS = {
    "projects": [
        ("all", "All", lambda m: True),
        ("needs", "Needs you", lambda m: m["rank"] <= 1),
        ("working", "Working", lambda m: m["busy"] > 0),
        ("done", "Done", lambda m: m["done"] > 0),
        ("threads", "Has threads", lambda m: m["threads"] > 0),
        ("idle", "No threads", lambda m: m["threads"] == 0),
        ("changes", "Changes", lambda m: m["changes"] > 0),
        ("sync", "Ahead / behind", lambda m: m["ahead"] or m["behind"]),
        ("vscode", "In VS Code", lambda m: m["vscode"]),
        ("norepo", "Not a repo", lambda m: not m["repo"]),
    ],
    "threads": [
        ("all", "All", lambda m: True),
        ("needs", "Needs you", lambda m: m["state"] in ("needs", "error")),
        ("working", "Working", lambda m: m["state"] == "working"),
        ("done", "Done", lambda m: m["state"] == "done"),
        ("waiting", "Waiting", lambda m: m["state"] in ("idle", "limit")),
        ("asleep", "Asleep", lambda m: m["state"] == "asleep"),
        ("exited", "Exited", lambda m: m["state"] == "shell"),
        ("pinned", "Pinned", lambda m: m["pinned"]),
        ("subthreads", "Subthreads", lambda m: m["parent"] or m["kids"]),
        ("worktree", "Worktree", lambda m: bool(m["branch"])),
        ("context", "Context ≥ 60%", lambda m: (m["ctx"] or 0) >= 60),
        ("cold", "Cold cache", lambda m: m["cold"]),
        ("noted", "Has a note", lambda m: bool(m["note"])),
        ("snoozed", "Snoozed", lambda m: m["fold"] == "snoozed"),
        ("shelved", "Archived", lambda m: m["fold"] == "shelved"),
    ],
}
AGENT_NAMES = {"claude": "Claude", "codex": "Codex", "opencode": "opencode", "agy": "Antigravity", "": "Shell"}

# sorts: id -> (label, key(meta), newest / biggest first). "manual" is the order you dragged them in.
SORTS = {
    "projects": [
        ("manual", "Manual", None, False),
        ("active", "Last active", lambda m: m["active"], True),
        ("status", "Status", lambda m: (m["rank"], -m["active"]), False),
        ("name", "Name", lambda m: m["name"].lower(), False),
        ("cost", "Cost today", lambda m: m["cost"], True),
        ("changes", "Changes", lambda m: (m["changes"], m["ahead"] + m["behind"]), True),
    ],
    "threads": [
        ("manual", "Manual", None, False),
        ("active", "Last active", lambda m: m["active"], True),
        ("status", "Status", lambda m: (m["rank"], -m["active"]), False),
        ("created", "Newest", lambda m: m["created"], True),
        ("context", "Context", lambda m: m["ctx"] or 0, True),
        ("cost", "Cost", lambda m: m["cost"], True),
        ("tokens", "Tokens", lambda m: m["tokens"], True),
        ("name", "Name", lambda m: m["name"].lower(), False),
    ],
}

EMPTY = {"q": "", "filter": "all", "sort": "manual", "scope": "project"}


def filters(role, metas=()):
    """The filters a list offers: the fixed ones, then (threads) one per agent among metas."""
    out = list(FILTERS[role])
    if role == "threads":
        for h in sorted({m["harness"] for m in metas}):
            out.append((f"agent:{h}", AGENT_NAMES.get(h, h), lambda m, h=h: m["harness"] == h))
    return out


def label(role, kind, value, metas=()):
    """The words for a filter or sort id."""
    pool = filters(role, metas) if kind == "filter" else SORTS[role]
    return next((x[1] for x in pool if x[0] == value), value)


def cycle(role, kind, value, step, metas):
    """The next filter (skipping the ones no row passes: nothing to see there) or sort, step = 1 / -1."""
    if kind == "sort":
        ids = [s[0] for s in SORTS[role]]
    else:
        ids = [f[0] for f in filters(role, metas) if f[0] == "all" or any(f[2](m) for m in metas)]
    i = ids.index(value) if value in ids else 0
    return ids[(i + step) % len(ids)]


def is_set(view):
    return any(view.get(k, v) != v for k, v in EMPTY.items())


# ---- matching ----
def fuzzy(q, text):
    """The letters of q in order in text (cc in claude-code): their positions, or None."""
    hits, pos = [], 0
    for ch in q:
        pos = text.find(ch, pos)
        if pos < 0:
            return None
        hits.append(pos)
        pos += 1
    return hits


def match_word(w, name, fields):
    """How well one search word fits: (score, positions in name), or None. The name first (whole,
    a word's start, inside, its letters in order), then the other fields (agent, branch, note…)."""
    low = name.lower()
    i = low.find(w)
    if i >= 0:
        words_at = [0] + [m.end() for m in re.finditer(r"[\s\-_./]+", low)]
        score = 1000 if low == w else 900 if i == 0 else 800 if i in words_at else 700
        return score, set(range(i, i + len(w)))
    for f in fields:
        if w in f.lower():
            return 500, set()
    if len(w) > 1:
        hits = fuzzy(w, low)
        if hits is not None and hits[-1] - hits[0] < len(w) * 3:   # close together, not one letter per word
            return 300 - (hits[-1] - hits[0]), set(hits)
    return None


def match(q, meta):
    """Every word of q must fit (match_word); `>words` searches the thread's own prompts instead.
    (score, positions in the name, a line to show under the row or "") or None."""
    q = q.strip().lower()
    if not q:
        return 0, set(), ""
    if q.startswith(">"):
        want = q[1:].strip()
        if not want or "prompts" not in meta:
            return None
        for text in reversed(meta["prompts"]()):   # the last one you typed that says it
            low = text.lower()
            i = low.find(want)
            if i >= 0:
                start = max(0, i - 16)
                if start:   # from the start of a word
                    start = text.find(" ", start, i) + 1 or start
                snip = ("…" if start else "") + " ".join(text[start:start + 80].split())
                return 400, set(), snip
        return None
    score, hits = 0, set()
    for w in q.split():
        got = match_word(w, meta["name"], meta["fields"])
        if got is None:
            return None
        score += got[0]
        hits |= got[1]
    return score, hits, ""


# ---- applying it ----
def apply(view, rows, role):
    """rows: the list's item rows in their manual order, each with .meta (and .sub: under its parent).
    Returns (the rows to show, in order; {fold: how many folded away}). Sets each shown row's .hits
    (search matches in its name) and .snip (the prompt a `>` search found)."""
    q = (view.get("q") or "").strip()
    flt = dict((f[0], f[2]) for f in filters(role, [r.meta for r in rows])).get(view.get("filter", "all"))
    flt = flt or (lambda m: True)
    want_fold = view.get("filter") if view.get("filter") in ("snoozed", "shelved") else None
    shown, folded, score = [], {}, {}
    for r in rows:
        r.hits, r.snip = set(), ""
        fold = r.meta.get("fold")
        if not flt(r.meta):
            continue
        got = match(q, r.meta) if q else (0, set(), "")
        if got is None:
            continue
        # snoozed and shelved threads stay folded, unless that's what's asked for or searched
        if fold and not q and fold != want_fold and not r.meta.get("unfolded"):
            folded[fold] = folded.get(fold, 0) + 1
            continue
        r.hits, r.snip = got[1], got[2]
        score[id(r)] = got[0]
        shown.append(r)
    keep = {id(r) for r in shown}
    for r in shown:   # a subthread whose parent isn't shown stands on its own
        r.lone = bool(r.sub) and r.meta.get("parent") not in {x.meta.get("key") for x in shown}
    sort = next((s for s in SORTS[role] if s[0] == view.get("sort", "manual")), SORTS[role][0])
    if sort[2] is None and not q:
        return shown, folded
    # units: a thread and its subthreads move together (their own order kept inside)
    units = []
    for r in shown:
        if r.sub and not r.lone and units:
            units[-1].append(r)
        else:
            units.append([r])
    pinned = (lambda u: not u[0].meta.get("pinned")) if role == "threads" else (lambda u: 0)
    if sort[2] is None:   # manual order, searched: the best match first
        units.sort(key=lambda u: -max(score[id(x)] for x in u))
    else:
        units.sort(key=lambda u: sort[2](u[0].meta), reverse=sort[3])
        units.sort(key=pinned)   # stable: pinned threads first in every sort
    return [r for u in units for r in u if id(r) in keep], folded
