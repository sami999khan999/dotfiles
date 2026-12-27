"""edits.py — what a step of an agent changed in files, in one form whichever agent it was (chat.py's and codexapp.py's
items; the app draws it: panels/agentcode.py). Only read from what the agent noted down itself, never from the disk.

  of(item)          {"files": [file], "more": [paths it says it changed too], "bulk": True for a checkout, a pull…}, or None
  a file            {"path", "state", "was"?, "adds", "dels", "rows", "cut"}
                      state  new | gone | moved (was: from where) | wrote (new or not, it didn't say) | changed
                      rows   [number or None, sign, text]: sign "+", "-", " ", or "@" for what lies between two changes
                      cut    how many rows were left out (adds and dels count them all)
  merged([edits])   several steps' as one: a file changed three times is there once

Where each has it: Claude Code notes a patch with real line numbers for its edits (structuredPatch) and for what a shell
command changed (bashEditDiff), opencode one per file (metadata), Codex its changes; agy only what it was told to write."""
import difflib, os, re

MOST = 400      # rows of a file sent to a window
WIDE = 600      # characters of a row
NAMES = 300     # paths without their changes
AROUND = 3      # unchanged lines round a change
SLOW = 4000     # lines past which old and new aren't compared, only told one after the other
TOOLS = ("Edit", "MultiEdit", "Write", "Patch", "NotebookEdit")

HUNK = re.compile(r"@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
MOVED = re.compile(r"\n+Moved to: ([^\n]+)\s*\Z")   # how Codex ends the diff of a file it renamed
# git putting whole files in place: not written by the agent
GIT = re.compile(r"\bgit\b[^\n;|&]*\s(?:pull|checkout|switch|merge|rebase|stash|reset|restore|cherry-pick|revert|clone|apply|am)\b")
HEREDOC = re.compile(r"(?:^|[\n;&|({]\s*|\bsudo )(?P<head>(?:cat|tee)\b[^\n]*?<<(?P<dash>-?)\s*(?P<q>['\"]?)(?P<tag>\w+)(?P=q)[^\n]*)\n(?P<body>.*?)\n?^(?P<end>\t*)(?P=tag)[ \t]*$",
                     re.S | re.M)
TO = re.compile(r">(>?)\|?\s*('[^']+'|\"[^\"]+\"|[^\s;&|<>]+)")
TEE = re.compile(r"\btee\s+(-a\s+)?('[^']+'|\"[^\"]+\"|[^\s;&|<>-][^\s;&|<>]*)")
PATCH = re.compile(r"^\*\*\* Begin Patch[ \t]*$.*?(?:^\*\*\* End Patch|\Z)", re.S | re.M)


def _lines(text):
    """A text's lines; what ends the last one isn't a line more."""
    text = str(text or "").replace("\r\n", "\n")
    return (text[:-1] if text.endswith("\n") else text).split("\n") if text else []


def _file(path, rows, state="changed", was=None):
    out = {"path": str(path or ""), "state": state, "adds": sum(r[1] == "+" for r in rows), "dels": sum(r[1] == "-" for r in rows),
           "rows": rows, "cut": 0}
    if was:
        out["was"] = was
    return out


def _all(text, sign="+"):
    return [[n, sign, l] for n, l in enumerate(_lines(text), 1)]


def _hunks(hunks):
    """Claude Code's: [{"oldStart", "newStart", "lines"}]"""
    rows = []
    for h in hunks or []:
        if not isinstance(h, dict):
            continue
        rows += [[None, "@", ""]] if rows else []
        old, new = h.get("oldStart") or 1, h.get("newStart") or 1
        for l in h.get("lines") or []:
            old, new = _row(rows, str(l), old, new)
    return rows


def _row(rows, l, old, new):
    """A diff's line put with its number (the new file's; a removed line's: the old one's); the numbers after it."""
    if l.startswith("\\"):   # "\ No newline at end of file"
        return old, new
    sign, text = (l[0], l[1:]) if l[:1] in ("+", "-", " ") else (" ", l)
    rows.append([old if sign == "-" else new, sign, text.rstrip("\r")])
    return old and old + (sign != "+"), new and new + (sign != "-")


def unified(diff):
    """A unified diff's rows; "@@" without numbers (apply_patch's) gives rows without them."""
    rows, old, new, inside = [], None, None, False
    for l in _lines(diff):
        if l.startswith("@@"):
            m = HUNK.match(l)
            old, new, inside = int(m[1]) if m else None, int(m[2]) if m else None, True
            rows += [[None, "@", ""]] if rows else []
        elif inside or l[:1] in ("+", "-", " ") and not l.startswith(("+++", "---")):   # (its head's --- / +++ come before any @@)
            old, new = _row(rows, l, old, new)
    return rows


def compare(old, new, start=None):
    """What became of a piece of text. start: the line it's at in its file, if that's known."""
    a, b = _lines(old), _lines(new)
    if not a or not b or len(a) + len(b) > SLOW:
        return [[start and start + n, sign, l] for sign, ls in (("-", a), ("+", b)) for n, l in enumerate(ls)]
    rows, out = [], list(difflib.unified_diff(a, b, lineterm="", n=AROUND))[2:]
    for l in out:
        m = HUNK.match(l)
        if m:
            rows += [[None, "@", ""]] if rows else []
            i, j = (start + int(m[k]) - 1 if start else None for k in (1, 2))
        else:
            i, j = _row(rows, l, i, j)
    return rows


def patch(text):
    """apply_patch's own format, what GPT models write: "*** Update File: …"."""
    files = []
    for part in re.split(r"^(?=\*\*\* (?:Add|Update|Delete) File: )", str(text or ""), flags=re.M)[1:]:
        head, _, body = part.partition("\n")
        how, _, path = head[4:].partition(" File: ")
        body = re.split(r"^\*\*\* End Patch", body, maxsplit=1, flags=re.M)[0]
        to = re.match(r"\*\*\* Move to: ([^\n]+)\n?", body)
        body = body[to.end():] if to else body
        body = re.sub(r"^\*\*\* End of File[^\n]*\n?", "", body, flags=re.M)
        path = path.strip()
        if how == "Add":
            files.append(_file(path, _all("\n".join(l[1:] for l in _lines(body))), "new"))
        elif how == "Delete":
            files.append(_file(path, [], "gone"))
        else:
            files.append(_file(to[1].strip() if to else path, unified(body), "moved" if to else "changed", path if to else None))
    return files


def written(command):
    """The files a shell command writes out of its own text (cat > a.py <<EOF, tee, apply_patch): for an agent that notes
    nothing else of it."""
    command = str(command or "").replace("\r\n", "\n")
    files = [f for m in PATCH.finditer(command) for f in patch(m[0])]
    for m in HEREDOC.finditer(command) if "<<" in command else ():
        head = m["head"].replace(f"<<{m['dash']}", " <<", 1)
        to = TO.search(re.sub(r"\d>&?\d?\s*\S*", "", head)) if head.startswith("cat") else TEE.search(head)
        path = to and to[2].strip("'\"")
        if not path or path.startswith(("/dev/", "&")) or "$" in path or "*** Begin Patch" in m["body"]:   # (a variable's isn't known)
            continue
        body = re.sub(r"^\t+", "", m["body"], flags=re.M) if m["dash"] else m["body"]
        rows = _all(body + "\n")   # (its last line ends before the tag)
        files.append(_file(path, [[None, s, l] for _n, s, l in rows] if to[1] else rows, "changed" if to[1] else "wrote"))
    return files


def _given(item):
    """From what a tool was given: before its result, and from an agent that notes no patch."""
    i, name = item.get("input") or {}, item.get("name")
    path = i.get("file_path") or i.get("path") or i.get("notebook_path") or ""
    if name == "Bash":
        return written(i.get("command")) if isinstance(i.get("command"), str) else []
    if name == "Patch":
        if isinstance(i.get("patch"), str):
            return patch(i["patch"])
        files = []
        for c in i.get("changes") or []:
            kind = c.get("kind")
            kind, to = (kind.get("type"), kind.get("move_path")) if isinstance(kind, dict) else (kind, None)
            diff = str(c.get("diff") or "").replace("\r\n", "\n")
            if kind in ("add", "delete"):   # (these two are the file itself, not a diff; an older Codex's may be one)
                rows = unified(diff) if HUNK.search(diff[:2000]) and diff.startswith(("---", "@@", "diff ")) else _all(diff, "+" if kind == "add" else "-")
                files.append(_file(c.get("path"), rows, "new" if kind == "add" else "gone"))
                continue
            moved = MOVED.search(diff)
            to = to or moved and moved[1].strip()
            files.append(_file(to or c.get("path"), unified(diff[:moved.start()] if moved else diff), "moved" if to else "changed", c.get("path") if to else None))
        return files
    if name == "Write":
        return [_file(path, _all(i.get("content")), "wrote")]
    if name == "NotebookEdit":
        how = i.get("edit_mode") or "replace"
        return [_file(path, [] if how == "delete" else [[None, "+", l] for l in _lines(i.get("new_source"))])]
    if name in ("Edit", "MultiEdit"):
        rows = []
        for e in (i.get("edits") or [] if name == "MultiEdit" else [i]):
            if not isinstance(e, dict):
                continue
            start = e.get("start")
            some = compare(e.get("old_string"), e.get("new_string"), start if isinstance(start, int) and start > 0 else None)
            rows += ([[None, "@", ""]] if rows and some else []) + some
        return [_file(path, rows)]
    return []


def from_claude(item, how):
    """What Claude Code noted of a finished step (its toolUseResult), or None: then what it was given says it."""
    if not isinstance(how, dict):
        return None
    name, given = item.get("name"), item.get("input") or {}
    if name == "Bash":
        shell = how.get("bashEditDiff")
        if not isinstance(shell, dict):
            return None
        files = [_file(f.get("filePath"), _hunks(f.get("hunks")), "new" if f.get("created") else "gone" if f.get("deleted") else "changed")
                 for f in shell.get("files") or [] if isinstance(f, dict)]
        had = {f["path"] for f in files}
        more = [str(p) for p in shell.get("changedFiles") or [] if p not in had]
        bulk = bool(GIT.search(str(given.get("command") or "")))
        return {"files": files, "more": more, "bulk": bulk} if files or more else None
    if name not in TOOLS or name == "NotebookEdit" or not isinstance(how.get("structuredPatch"), list):
        return None
    path, new = how.get("filePath") or given.get("file_path"), how.get("type") == "create" or name == "Edit" and given.get("old_string") == ""
    if how["structuredPatch"]:
        return {"files": [_file(path, _hunks(how["structuredPatch"]), "new" if new else "changed")], "more": []}
    if how.get("type") == "create":
        return {"files": [_file(path, _all(how.get("content") or given.get("content")), "new")], "more": []}
    return {"files": [], "more": []} if name == "Write" else None   # (written again as it was)


def from_opencode(files, folder):
    """opencode's metadata of a finished step: a patch per file."""
    out = []
    for f in files if isinstance(files, list) else []:
        if not isinstance(f, dict) or not isinstance(f.get("patch"), str):
            continue
        path = str(f.get("file") or f.get("filePath") or f.get("path") or "")
        state = {"added": "new", "deleted": "gone"}.get(f.get("status"), "changed")
        out.append(_file(os.path.normpath(os.path.join(folder or "", path)) if path else "", unified(f["patch"]), state))
    return {"files": out, "more": []} if out else None


def _short(files):
    """Cut to what a window is sent."""
    out = []
    for f in files:
        rows = [[n, s, t if len(t) <= WIDE else f"{t[:WIDE]} \u2026 {len(t) - WIDE:,} more characters"] for n, s, t in f["rows"][:MOST]]
        out.append({**f, "rows": rows, "cut": f["cut"] + max(0, len(f["rows"]) - MOST)})
    return out


def of(item, whole=False):
    """What a step changes or changed. whole: nothing cut (a question whether it may)."""
    if item.get("edits"):
        return item["edits"]
    if item.get("kind", "tool") != "tool" or item.get("name") not in (*TOOLS, "Bash") or item.get("web"):
        return None
    files = _given(item)
    if not files:
        return None
    return {"files": files if whole else _short(files), "more": []}


def noted(edits):
    """What an agent noted, as an item's "edits" (cut)."""
    return edits and {**edits, "files": _short(edits["files"]), "more": edits["more"][:NAMES], **(
        {"lost": len(edits["more"]) - NAMES} if len(edits["more"]) > NAMES else {})}


def plan(path):
    """A plan's own file: the plan is in the chat already."""
    return path.endswith(".md") and "/plans/" in path and ("/.claude/" in path or "/accounts/claude/" in path)


def merged(many):
    """Several steps' edits, the files in the order they were first touched: (files, the paths known by name only, how
    many more). Each file's "bulk": it came in with a checkout or a pull, or among more files than were told."""
    files, more, lost = {}, {}, 0
    for e in many:
        bulk = bool(e.get("bulk") or e.get("more"))
        more.update(dict.fromkeys(e.get("more") or ()))
        lost += e.get("lost", 0)
        for f in e["files"]:
            if plan(f["path"]):
                continue
            was = files.pop(f.get("was"), None) if f["state"] == "moved" else None
            had = files.get(f["path"]) or was
            if not had:
                files[f["path"]] = {**f, "bulk": bulk}
                continue
            state = f["state"]
            if state != "gone" and had["state"] != "gone":   # (new, then changed: still new)
                state = had["state"] if had["state"] in ("new", "moved") else "changed" if state == "wrote" else state
            elif had["state"] == "gone" and state != "gone":
                state = "changed"
            anew = f["state"] in ("new", "wrote")   # all of it again: what it was before is no longer in it
            files[f["path"]] = {
                **had, **({"was": f["was"]} if f.get("was") and had["state"] != "new" else {}), "path": f["path"], "state": state, "bulk": had["bulk"] and bulk,
                "rows": f["rows"] if anew else had["rows"] + ([[None, "@", ""]] if had["rows"] and f["rows"] else []) + f["rows"],
                "adds": f["adds"] + (0 if anew else had["adds"]), "dels": f["dels"] + (0 if anew else had["dels"]),
                "cut": f["cut"] + (0 if anew else had["cut"])}
    return list(files.values()), [p for p in more if p not in files and not plan(p)], lost
