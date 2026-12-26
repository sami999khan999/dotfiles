"""plans.py: an agent's plan, for its review in the agentmux app (panels/agentplan.py). No GTK here.

A plan is Markdown. parts() cuts it where you can put a comment (a heading, a paragraph, a step of a list, a table, a
block of code), compare() says what changed since the version before, message() writes your comments as one message:
your words, each under a quote of the part it's about, and nothing added to them (agentmux never instructs an agent).

What you wrote and haven't sent is kept in ~/.cache/agentmux/plans.json (yours only), by the plan's own text: a new
version starts without comments, and shows what you asked for the last time (sent)."""
import difflib, hashlib, json, os, re, time

import lib

STORE = f"{lib.CACHE}/plans.json"
KEEP = 30 * 86400   # s: comments never sent, and those sent, are forgotten after this
START = "Implement the plan."   # what Codex's own window sends when you accept a plan: it has no other way to be told
FENCE, HEADING = re.compile(r"^\s*(```+|~~~+)"), re.compile(r"^#{1,6}\s+\S")
ITEM, RULE = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+\S"), re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")


def parts(text):
    """The plan in pieces, in order and with nothing left out: each its Markdown, as it's drawn and commented on."""
    lines, out, i = (text or "").replace("\r\n", "\n").split("\n"), [], 0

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
        out.append("\n".join(lines[start:i]).rstrip())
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


def versions(plans, text):
    """The versions of the plan that `text` is one of, oldest first: a plan you approved ends its row, what comes later in
    that thread is another plan. plans: [{"text", "state", ...}] as the conversation has them."""
    row, rows = [], []
    for p in plans:
        if row and row[-1]["text"] == p["text"] and row[-1]["state"] != "approved":   # sent again as it was
            row[-1] = p
        else:
            row.append(p)
        if p["state"] == "approved":
            rows.append(row)
            row = []
    rows.append(row)
    found = next((r for r in reversed(rows) if any(p["text"] == text for p in r)), None)
    return found if found is not None else [*row, {"text": text, "state": "waiting"}]


def quote(part, most=240):
    """The part, as a quote short enough to say which one is meant."""
    lines = part.split("\n")
    if lines[0].lstrip().startswith("|"):   # a table: its head says which one
        lines = lines[:1]
    said = "\n".join(l.rstrip() for l in lines if l.strip())
    if len(said) > most:
        said = said[:most].rsplit(" ", 1)[0].rstrip() + " \u2026"
    return "\n".join(f"> {l}" for l in said.split("\n"))


def message(text, comments, note=""):
    """Your comments ({place of the part: words}) and your note as one message, "" if there are none. Each quote has the
    heading it stands under, as the same words may come twice in a plan."""
    all_, out, under = parts(text), [note.strip()] if note.strip() else [], None
    for at, part in enumerate(all_):
        if HEADING.match(part):
            under = part
        said = (comments.get(at) or "").strip()
        if said:
            head = f"> {under}\n" if under and under != part else ""
            out.append(f"{head}{quote(part)}\n\n{said}")
    return "\n\n".join(out)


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


def keep(text, comments, note):
    d, k = _load(), key(text)
    comments = {str(at): said for at, said in comments.items() if said.strip()}
    was = d.get(k) or {}
    if comments or note.strip():
        d[k] = {**was, "at": time.time(), "comments": comments, "note": note}
    elif was.get("sent"):
        d[k] = {"at": was["at"], "sent": was["sent"]}
    elif k in d:
        del d[k]
    else:
        return
    _save(d)


def sent(text, comments, note):
    """They went to the agent: no draft any more, but remembered to look at beside the next version."""
    all_, d = parts(text), _load()
    asked = [[title(all_[at]), said.strip()] for at, said in sorted(comments.items()) if said.strip() and at < len(all_)]
    d[key(text)] = {"at": time.time(), "sent": ([["", note.strip()]] if note.strip() else []) + asked}
    _save(d)


def asked(text):
    """[[the part, your words]] you sent about that version ("" the part: about all of it)."""
    return (_load().get(key(text)) or {}).get("sent") or []
