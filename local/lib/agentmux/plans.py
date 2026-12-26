"""plans.py: an agent's plan, for its review in the agentmux app (panels/agentplan.py). No GTK here.

A plan is Markdown. parts() cuts it where you can put a comment (a heading, a paragraph, a step of a list, a table, a
block of code), compare() says what changed since the version before, message() writes your comments as one message:
your words, each under a quote of the part it's about, and nothing added to them (agentmux never instructs an agent).
You can also change a part yourself: edits ({place: its new Markdown, "" for one taken out}) go into the plan with
apply(), and Claude Code starts with that one (its hook hands it over: no turn, no tokens more than the plan's own).

What you wrote and haven't sent is kept in ~/.cache/agentmux/plans.json (yours only), by the plan's own text: a new
version starts without comments, and shows what you asked for the last time (sent)."""
import difflib, hashlib, json, os, re, time

import lib

STORE = f"{lib.CACHE}/plans.json"
KEEP = 30 * 86400   # s: comments never sent, and those sent, are forgotten after this
START = "Implement the plan."   # what Codex's own window sends when you accept a plan: it has no other way to be told;
# Claude Code the same once you've written about the plan: it stopped waiting then, and goes on in the mode it's put in
FENCE, HEADING = re.compile(r"^\s*(```+|~~~+)"), re.compile(r"^#{1,6}\s+\S")
ITEM, RULE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+\S"), re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


def parts(text):
    """The plan in pieces, in order and with nothing left out: each its Markdown, as it's drawn and commented on."""
    lines = _lines(text)
    return ["\n".join(lines[a:b]).rstrip() for a, b in _spans(lines)]


def _apply(text, edits):
    """The plan with those parts ({place: Markdown, "": taken out}) in it, as changes were kept before they were one text."""
    lines = _lines(text)
    for at, (a, b) in reversed(list(enumerate(_spans(lines)))):
        new = edits.get(str(at))
        if new is not None:
            lines[a:b] = new.strip("\n").rstrip().split("\n") if new.strip() else []
    return "\n".join(lines)


def places(text):
    """[(where it begins, where it ends)] of each part in the text."""
    lines, at, starts = _lines(text), 0, []
    for line in lines:
        starts.append(at)
        at += len(line) + 1
    return [(starts[a], starts[b - 1] + len(lines[b - 1])) for a, b in _spans(lines)]


def flowed(text):
    """The plan to write in: its lines joined where they were only cut to a width (gather puts them back)."""
    lines = _lines(text)
    for a, b in reversed(_spans(lines)):
        lines[a:b] = flow("\n".join(lines[a:b])).split("\n")
    out = "\n".join(lines)
    return out if len(parts(out)) == len(parts(text)) else "\n".join(_lines(text))   # (one that reads otherwise joined: as it is)


def gather(text, shown, new):
    """What you wrote (new) over `shown`, the flowed text: the parts you left alone are the agent's to the letter."""
    if new == shown:
        return text
    was, lines = parts(text), _lines(new)
    spans = _spans(lines)
    keep = {j + n: i + n for i, j, size in difflib.SequenceMatcher(
        None, parts(shown), ["\n".join(lines[a:b]) for a, b in spans], autojunk=False).get_matching_blocks() for n in range(size)}
    for j, (a, b) in reversed(list(enumerate(spans))):
        if j in keep:
            lines[a:b] = was[keep[j]].split("\n")
    return "\n".join(lines)


def reach(part, letters, after=True):
    """The place in a part's Markdown after so many of the letters it shows; after: right behind the last of them, else
    before the next one. What isn't shown (a list's numbers, a link's address, a block's language) isn't counted."""
    hidden = [m.span() for m in re.finditer(r"(?m)^\s*(?:\d+[.)]|[-*+])\s+(?:\[[ xX]\]\s)?|\]\([^)\n]*\)|^\s*(?:```|~~~).*$", part)]
    seen = [i for i, c in enumerate(part) if c.isalnum() and not any(a <= i < b for a, b in hidden)]
    if not seen:
        return len(part)
    if letters and (after or letters >= len(seen)):
        return seen[min(letters, len(seen)) - 1] + 1
    return seen[letters]


def flow(part):
    """The part with its lines joined where they were only cut to a width: the panel wraps them to its own."""
    out, fence = [], None
    for line in part.split("\n"):
        mark = FENCE.match(line)
        joins = out and not fence and not mark and line.strip() and out[-1].strip() and not out[-1].endswith(("  ", "\\")) \
            and not any(x.match(line) for x in (HEADING, ITEM, RULE)) and not HEADING.match(out[-1]) and not RULE.match(out[-1]) \
            and line.lstrip()[:1] not in ("|", ">") and out[-1].lstrip()[:1] not in ("|", ">") and not FENCE.match(out[-1])
        if joins:
            out[-1] = f"{out[-1].rstrip()} {line.strip()}"
        else:
            out.append(line)
        if mark:
            fence = None if fence and line.strip().startswith(fence) else fence or mark[1]
    return "\n".join(out)


def _lines(text):
    return (text or "").replace("\r\n", "\n").split("\n")


def _spans(lines):
    """[(first line, the one after its last)] of each part."""
    out, i = [], 0

    def fenced(at):
        """The line after the block of code that starts at `at`."""
        mark, at = FENCE.match(lines[at])[1], at + 1
        while at < len(lines) and not lines[at].strip().startswith(mark):
            at += 1
        return min(at + 1, len(lines))

    def plain(line):   # goes on with the paragraph it's in
        return line.strip() and not (FENCE.match(line) or HEADING.match(line) or ITEM.match(line) or RULE.match(line)
                                     or line.lstrip().startswith("|") or line.startswith(">"))
    while i < len(lines):
        line, start = lines[i], i
        if not line.strip() or RULE.match(line):
            i += 1
            continue
        if FENCE.match(line):
            i = fenced(i)
        elif HEADING.match(line):
            i += 1
        elif line.lstrip().startswith("|") or line.startswith(">"):
            mark = line.lstrip()[0]
            while i < len(lines) and lines[i].lstrip().startswith(mark):
                i += 1
        elif m := ITEM.match(line):   # a step, with what's indented under it (its own steps, its code)
            depth, i = len(m[1].expandtabs(4)), i + 1
            while i < len(lines):
                inner = len(lines[i].expandtabs(4)) - len(lines[i].expandtabs(4).lstrip())
                if not lines[i].strip():   # an empty line ends it, unless what follows is still indented
                    after = next((x for x in lines[i:] if x.strip()), "")
                    if len(after.expandtabs(4)) - len(after.expandtabs(4).lstrip()) <= depth:
                        break
                    i += 1
                elif FENCE.match(lines[i]) and inner > depth:
                    i = fenced(i)
                elif inner > depth or plain(lines[i]):
                    i += 1
                else:
                    break
        else:
            i += 1
            while i < len(lines) and plain(lines[i]):
                i += 1
        out.append((start, i))
    return out


def summary(text):
    """What it's about: its first paragraph as plain words, "" without one."""
    first = next((p for p in parts(text) if not (HEADING.match(p) or ITEM.match(p) or FENCE.match(p) or p.lstrip()[:1] in ("|", ">"))), "")
    return " ".join(re.sub(r"\*\*|__|`", "", re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", first)).split())[:600]


def title(text):
    """What it's called: its first heading, else its first words."""
    first = next((p for p in parts(text) if HEADING.match(p)), None) or next(iter(parts(text)), "")
    words = " ".join(re.sub(r"\*\*|__|`|^\s*(#+|[-*+>]|\d+[.)])\s+", "", first).split())
    return re.sub(r"^plan:\s+", "", words, flags=re.I)[:120] or "The plan"


def _same(part):
    """How two parts are told to be the same one: by their words (a step with another number is the same step)."""
    return " ".join(re.sub(r"^\s*\d+[.)]\s+", "", part).split())


def compare(old, new):
    """[(sign, part, its place in new)]: " " as it was, "+" new, "-" gone (no place). What went stands before what came."""
    a, b, out = parts(old), parts(new), []
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, [*map(_same, a)], [*map(_same, b)], autojunk=False).get_opcodes():
        if op != "equal":
            out += [("-", p, None) for p in a[i1:i2]]
        out += [(" " if op == "equal" else "+", b[j], j) for j in range(j1, j2)]
    return out


def changes(old, new):
    """[(what, its place in old, its place in new)] of every part in reading order: "same", "changed", "gone", "added".
    By their letters, but a step's number: one put before it changes the numbers of all that follow."""
    said = lambda text: [re.sub(r"^\s*\d+[.)]\s+", "", p).rstrip() for p in parts(text)]
    out = []
    for op, a, b, c, d in difflib.SequenceMatcher(None, said(old), said(new), autojunk=False).get_opcodes():
        n = min(b - a, d - c)
        out += [("same" if op == "equal" else "changed", a + i, c + i) for i in range(n)]
        out += [("gone", i, None) for i in range(a + n, b)] + [("added", None, j) for j in range(c + n, d)]
    return out


def count(text):
    """How many parts you changed on that version, not sent yet."""
    mine = edited(text)
    return 0 if mine is None else sum(what != "same" for what, _i, _j in changes(told(text) or text, mine))


def starts(text):
    """Is this message the one Start working sends (with your changes under it, if there are any)?"""
    return (text or "").strip().split("\n")[0].strip() == START


def rows(plans):
    """The thread's plans, oldest first, each the row of its versions: one you approved ends its row, what comes later is
    another plan. plans: [{"text", "state", ...}] as the conversation has them."""
    row, rows = [], []
    for p in plans:
        if row and row[-1]["text"] == p["text"] and row[-1]["state"] != "approved":   # sent again as it was
            row[-1] = p
        else:
            row.append(p)
        if p["state"] == "approved":
            rows.append(row)
            row = []
    return rows + [row] if row else rows


def versions(plans, text):
    """The versions of the plan that `text` is one of, oldest first."""
    all_ = rows(plans)
    found = next((r for r in reversed(all_) if any(p["text"] == text for p in r)), None)
    if found is None:
        found = [*(all_[-1] if all_ and all_[-1][-1]["state"] != "approved" else []), {"text": text, "state": "waiting"}]
    return found


def quote(part, most=240):
    """The part, as a quote short enough to say which one is meant."""
    lines = part.split("\n")
    if lines[0].lstrip().startswith("|"):   # a table: its head says which one
        lines = lines[:1]
    said = "\n".join(l.rstrip() for l in lines if l.strip())
    if len(said) > most:
        said = said[:most].rsplit(" ", 1)[0].rstrip() + " \u2026"
    return "\n".join(f"> {l}" for l in said.split("\n"))


def message(text, comments, note="", mine=None, told=None):
    """Your comments ({place of the part: words}), what you changed (mine: the plan as you want it) and your note as one
    message, "" if there are none. Each quote has the heading it stands under, as the same words may come twice in a plan.
    told: the plan with the changes the agent knows of already, if there are any."""
    base = told or text
    had, now, at_old, out = parts(base), parts(mine) if mine is not None else [], {}, []
    if base != text:   # a comment's part, in the text the agent has
        at_old = {i: j for _w, i, j in changes(text, base) if i is not None and j is not None}
    def quoted(i, part):
        under = next((p for p in reversed(had[:i + 1]) if HEADING.match(p)), None)
        return (f"> {under}\n" if under and under != part else "") + quote(part)
    said = {}   # place in base -> what's said of it, in order
    if mine is not None:
        last = -1
        for what, i, j in changes(base, mine):
            if what == "changed":
                said.setdefault(i, []).append(f"Changed to:\n\n{now[j]}")
            elif what == "gone":
                said.setdefault(i, []).append("Taken out.")
            elif what == "added":
                new = said.setdefault(last, [])
                if new and new[-1].startswith(("Added after this:", "Added at the start:")):
                    new[-1] += "\n\n" + now[j]
                else:
                    new.append(f"Added {'after this' if last >= 0 else 'at the start'}:\n\n{now[j]}")
            last = i if i is not None else last
    lost = []   # on a part it doesn't have any more
    for at, words in sorted(comments.items()):
        if words.strip() and at < len(parts(text)):
            i = at_old.get(at) if base != text else at
            (lost if i is None else said.setdefault(i, [])).append((parts(text)[at], words.strip()) if i is None else words.strip())
    for i in sorted(said):
        out.append((quoted(i, had[i]) + "\n\n" if i >= 0 else "") + "\n\n".join(said[i]))
    out += [f"{quote(part)}\n\n{words}" for part, words in lost]
    return "\n\n".join(([note.strip()] if note.strip() else []) + out)


# ---- what you wrote ---------------------------------------------------------------------------------
def key(text):
    return hashlib.sha1((text or "").encode("utf-8", "replace")).hexdigest()[:20]


def _load():
    try:
        with open(STORE) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(d):
    d = {k: v for k, v in d.items() if time.time() - v.get("at", 0) < KEEP}
    os.makedirs(os.path.dirname(STORE), mode=0o700, exist_ok=True)
    made = f"{STORE}.{os.getpid()}"
    with open(os.open(made, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(d, f)
    os.replace(made, STORE)


def draft(text):
    """({place: words}, note) written on that version and not sent."""
    was = _load().get(key(text)) or {}
    return {int(k): v for k, v in (was.get("comments") or {}).items()}, was.get("note", "")


def _whole(text, kept):
    """A plan's text as kept: whole, or (before) only its changed parts."""
    return kept if isinstance(kept, str) else _apply(text, kept) if kept else None


def edited(text):
    """That version as you changed it and haven't sent, or None."""
    was = _load().get(key(text)) or {}
    return _whole(text, was.get("mine", was.get("edits")))


def told(text):
    """That version with your changes the agent has (it started with them, or they were sent to it), or None."""
    return _whole(text, (_load().get(key(text)) or {}).get("told"))


def keep(text, comments, note, mine=None):
    d, k = _load(), key(text)
    comments = {str(at): said for at, said in comments.items() if said.strip()}
    was = d.get(k) or {}
    if comments or note.strip() or mine is not None:
        d[k] = {**{x: v for x, v in was.items() if x not in ("edits", "mine")}, "at": time.time(), "comments": comments, "note": note,
                **({"mine": mine} if mine is not None else {})}
    elif was.get("sent") or was.get("told"):
        d[k] = {x: was[x] for x in ("at", "sent", "told") if x in was}
    elif k in d:
        del d[k]
    else:
        return
    _save(d)


def sent(text, comments, note, mine=None):
    """They went to the agent: no draft any more, but remembered to look at beside the next version. mine: the plan as you
    changed it, for one that gets no next version: it's shown so from now on (told)."""
    all_, d = parts(text), _load()
    now = mine if mine is not None else (d.get(key(text)) or {}).get("told")
    asked = [[title(all_[at]), said.strip()] for at, said in sorted(comments.items()) if said.strip() and at < len(all_)]
    d[key(text)] = {"at": time.time(), "sent": ([["", note.strip()]] if note.strip() else []) + asked,
                    **({"told": now} if now and now != text else {})}
    _save(d)


def asked(text):
    """[[the part, your words]] you sent about that version ("" the part: about all of it)."""
    return (_load().get(key(text)) or {}).get("sent") or []
