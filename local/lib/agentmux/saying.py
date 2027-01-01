"""saying.py — what Claude Code has said on its screen that its log doesn't have yet.

Its log gets a message once all of it is there, the tool call after the words included: before a long file is written, the words
stood in its terminal up to a minute before the app had them. (Its MessageDisplay hook is no help: a paragraph comes with its line
break, which is at the end too.) Read by agentmuxd when the window asks, a few times a second while it shows a thread that works (4 ms each).

The screen is all there is: Claude Code draws on the alternate one, so what scrolls off its top is gone, and an answer longer
than that lost its first line, by which it's known. Screen keeps what went by and adds what's new under it."""
import re
import lib

SGR = re.compile(r"\x1b\[([\d;]*)m")
OTHER = re.compile(r"\x1b\][^\x1b\x07]*(?:\x1b\\|\x07)|\x1b\[[\d;?]*[A-Za-ln-z]")   # links and the like
DOT = re.compile(r"(?:\x1b\[[\d;]*m)*\u25cf(?:\x1b\[[\d;]*m)* ")
TEXT = {"5;231", "5;16", "2;255;255;255", "2;0;0;0"}   # the dot before its words is in the text's colour, a step's is grey, green or red
GREY = {f"5;{n}" for n in range(244, 250)}
CODE = {"5;153", "2;177;185;249"}   # `code` in a sentence
PAINTED = re.compile(r"\x1b\[(?:3[1-6]|9[1-6])m")   # the colours of a code block's words
WORKS = re.compile(r"[\u273b\u273d\u2736\u2733\u2722\u00b7*] \S")   # the line that says it works, or how long it did
STEP = re.compile(r"(?:\u25cf |  )((?:Running|Reading|Searching|Editing|Writing|Creating|Updating|Listing|Fetching|Finding)\b.*?)(\u2026)?$")
# that line while the context is made smaller ("✻ Compacting conversation… (7s · ↓ 576 tokens)"), and while the API fails
# ("✻ 529 Overloaded · retrying in 3s · attempt 3/10")
COMPACTS = re.compile(r"[\u273b\u273d\u2736\u2733\u2722\u00b7*] Compacting\b[^(]*(?:\((.*)\))?")
RETRIES = re.compile(r"[\u273b\u273d\u2736\u2733\u2722\u00b7*] (.+?) \u00b7 retrying in (\w+(?: \w+)?) \u00b7 attempt (\d+)/(\d+)")
KEPT = 1500   # lines of a turn
BLOCK = re.compile(r"\s*([-*\u2022] |\d+[.)] |[\u2500-\u257f#>|])")   # begins a line of its own


def plain(line):
    return SGR.sub("", line)


def colour(line):
    """The colour its first character is in ("": the terminal's own)."""
    on, at = "", 0
    for m in SGR.finditer(line):
        if line[at:m.start()].strip():
            break
        at = m.end()
        now = re.search(r"(?:^|;)38;(5;\d+|2;\d+;\d+;\d+)", m[1])
        on = now[1] if now else "" if m[1] in ("", "0", "39") else on
    return on


def marked(line):
    """The line with its bold words and its `code` as Markdown."""
    out, on, at = "", "", 0   # on: the mark it's in
    for m in SGR.finditer(line):
        out, at = out + line[at:m.start()], m.end()
        bare = re.sub(r"[34]8;(5;\d+|2;\d+;\d+;\d+)", "", m[1]).split(";")
        ink = re.search(r"(?:^|;)38;(5;\d+|2;\d+;\d+;\d+)", m[1])
        now = "`" if ink and ink[1] in CODE else "" if on == "`" and (ink or {"0", "39"} & set(bare) or not m[1]) else on
        if now != "`":
            now = "**" if "1" in bare else "" if {"0", "22"} & set(bare) or not m[1] else now
        if now != on:
            room = out[len(out.rstrip()):] if on else ""   # (the mark goes right behind the word)
            out, on = (out.rstrip() if room else out) + on + room + now, now
    return (out + line[at:] + on).rstrip()


def unqueued(lines):
    """Without the messages of yours that wait for the turn to end: they stand under what it says, looking like those it has."""
    while (at := next((n for n in range(len(lines) - 1, -1, -1) if plain(lines[n]).strip()), None)) is not None \
            and plain(lines[at]).startswith("  \u23bf  Queued"):
        mine = next((n for n in range(at, -1, -1) if plain(lines[n]).startswith("\u276f")), None)
        if mine is None:
            break
        lines = lines[:mine]
        while (up := next((n for n in range(len(lines) - 1, -1, -1) if plain(lines[n]).strip()), None)) is not None \
                and plain(lines[up]).startswith("\u276f"):   # (several: only the last one says so)
            lines = lines[:up]
    return lines


def region(screen):
    """(its lines since your last message, whether that is on it, how wide it is); None without a box to write in: a dialog, its
    screen as it starts."""
    lines = [OTHER.sub("", l) for l in screen.split("\n")]
    rules = [i for i, l in enumerate(lines) if plain(l).startswith("\u2500" * 20)]
    if len(rules) < 2:
        return None
    wide = len(plain(lines[rules[-2]]).rstrip())
    lines = unqueued(lines[:rules[-2]])
    start = max((i for i, l in enumerate(lines) if plain(l).startswith("\u276f")), default=-1) + 1
    lines = lines[start:]
    end = next((i for i, l in enumerate(lines) if WORKS.match(plain(l))), len(lines))   # (it, and its tip under it)
    while end and not plain(lines[end - 1]).strip():
        end -= 1
    return lines[:end], bool(start), wide


def blocks(lines, wide):
    """What it says in those lines (tmux's, with colours), each as Markdown, its wrapped lines whole again."""
    out, on = [], None
    for l in lines:
        if DOT.match(l) and colour(l) in TEXT and not STEP.match(plain(l)):
            on = [l[DOT.match(l).end():]]
            out.append(on)
        elif plain(l)[:1].strip():   # a step
            on = None
        elif plain(l).startswith("  \u23bf"):   # what a step did: its own line, whose dot is out as it blinks, isn't words
            while on and plain(on.pop()).strip():
                pass
            on = None
        elif (m := STEP.match(plain(l).rstrip())) and m[2] or plain(l).strip() and colour(l) in GREY:   # a step without a dot
            on = None
        elif on is not None:
            on.append(re.sub(r"^((?:\x1b\[[\d;]*m)*)  ", r"\1", l))
    return [t for t in (whole(b, wide - 2) for b in out) if t]


def whole(lines, wide):
    text, last, i = "", "", 0
    while i < len(lines):
        l = lines[i]
        now = plain(l).rstrip()
        if now.startswith("\u250c"):   # a table, drawn in lines
            end = next((n for n in range(i, len(lines)) if plain(lines[n])[:1] not in tuple("\u250c\u2502\u251c\u2514")), len(lines))
            text, last, i = text + "\n" + table(lines[i:end]), "", end
            continue
        if now and not last and PAINTED.search(l):   # a code block: up to the empty line after which nothing is painted
            end = i
            while end < len(lines):
                stop = next((n for n in range(end, len(lines)) if not plain(lines[n]).strip()), len(lines))
                if not any(PAINTED.search(x) for x in lines[end:stop]):
                    break
                end = stop
                while end < len(lines) and not plain(lines[end]).strip():
                    end += 1
            code = "\n".join(plain(x).rstrip() for x in lines[i:end]).rstrip()
            text, last, i = f"{text}\n```\n{code}\n```\n", "", end
            continue
        # wrapped: the next word had no room on the line before
        goes_on = last and now and not BLOCK.match(now) and len(last) + 1 + len(now.split()[0]) > wide - 2
        text += (" " + marked(l).lstrip()) if goes_on else ("\n" if text else "") + marked(l)
        last, i = now, i + 1
    return re.sub(r"\*\* \*\*|(?<=\w)` `(?=\w)", " ", text).strip()


def table(lines):
    """A table drawn in lines as Markdown's; a cell on several lines is one again."""
    rows, new = [], True
    for l in lines:
        if plain(l)[:1] != "\u2502":
            new = True
            continue
        cells = [c.strip() for c in marked(l).strip().strip("\u2502").split("\u2502")]
        if new or len(cells) != len(rows[-1]):
            rows.append(cells)
        else:
            rows[-1] = [f"{a} {b}".strip() for a, b in zip(rows[-1], cells)]
        new = False
    if not rows:
        return ""
    return "\n".join(["| " + " | ".join(r) + " |" for r in rows[:1]] + ["|" + " --- |" * len(rows[0])] + ["| " + " | ".join(r) + " |" for r in rows[1:]])


def step(lines):
    """The step it's at, in its own words ("Running 1 shell command"): its log has it only once it's done."""
    under = next((l for l in reversed(lines) if plain(l).strip() and not plain(l).startswith("     ")), "")   # (a long command goes on so far in)
    if plain(under).startswith("  \u23bf  $ "):   # its own name for it is over that
        return "Running a command"
    at = next((n for n in range(len(lines) - 1, -1, -1) if plain(lines[n]).strip() and not re.match(r"  \u23bf|    ", plain(lines[n]))), None)
    m = at is not None and STEP.match(plain(lines[at]).rstrip())
    return m[1] if m and (m[2] or plain("".join(lines[at + 1:at + 2])).startswith("  \u23bf")) else ""


def status(screen):
    """What it's at that no log says: {"what": "compact", "secs", "tokens" (its words, "1.2k")}, {"what": "retry", "why", "in", "try", "of"}
    or {}. Only the line over its box: the same words in an answer don't count."""
    lines = [plain(OTHER.sub("", l)).rstrip() for l in screen.split("\n")]
    rules = [i for i, l in enumerate(lines) if l.startswith("\u2500" * 20)]
    line = next((l for l in reversed(lines[:rules[-2]]) if WORKS.match(l)), "") if len(rules) > 1 else ""
    if m := RETRIES.match(line):
        return {"what": "retry", "why": m[1], "in": m[2], "try": int(m[3]), "of": int(m[4])}
    if m := COMPACTS.match(line):
        time = re.match(r"(?:(\d+)h ?)?(?:(\d+)m ?)?(?:(\d+)s)?", m[1] or "")
        tokens = re.search(r"([\d.,]+k?) tokens", m[1] or "")
        h, mins, s = (int(n or 0) for n in time.groups())
        return {"what": "compact", "secs": h * 3600 + mins * 60 + s, "tokens": tokens[1] if tokens else ""}
    return {}


class Screen:
    """What Claude Code said since your last message, put together from its screens as they go by."""

    def __init__(self):
        self.lines, self.wide, self.turn = [], 0, None

    def feed(self, screen, turn=None):
        """turn: which of your messages it's on; with another one (sent while nobody looked) the lines begin anew."""
        seen = region(screen)
        if seen is None:
            return
        lines, top, self.wide = seen
        new, self.turn = turn != self.turn, turn
        if top or new or not self.lines:
            self.lines = lines
        elif lines:
            self.lines = self.joined(lines)[-KEPT:]

    def joined(self, new):
        """The new lines where they go on from what is there. Nothing in common (it's drawn at another width, or went by
        too fast): what is there stays, the log has the rest in a moment."""
        old, now = [plain(l).rstrip() for l in self.lines], [plain(l).rstrip() for l in new]
        best, at = 0, None
        for d in range(max(0, len(old) - len(now) - 200), len(old)):
            same = sum(1 for a, b in zip(old[d:], now) if a and a == b)
            if same and same >= best:
                best, at = same, d
        over = sum(1 for a in old[at:at + len(now)] if a) if at is not None else 0
        return self.lines[:at] + new if at is not None and best >= max(1, over // 2) else self.lines

    def said(self, logged):
        """All it says that the log hasn't yet (logged: what that has since your last message); not a list's mark still without words."""
        return re.sub(r"\n\s*(?:[-*\u2022]|\d+[.)]?)$", "", "\n\n".join(unlogged(blocks(self.lines, self.wide), logged)))

    def step(self):
        return step(self.lines)


def words(text):
    return set(re.findall(r"\w+", text.lower()))


def unlogged(said, logged):
    """Of those, the ones the log doesn't have: by their words, as Markdown's marks and links aren't on the screen. Each it has
    stands for one of them: the first words of an answer are in many an earlier one."""
    has, out = [words(t) for t in logged], []
    for s in said:
        w = words(s)
        same = next((h for h in has if len(w & h) >= 0.8 * len(w)), None)
        if same is not None:
            has.remove(same)
        elif w:
            out.append(s)
    return out


def screen(name):
    rc, seen = lib.agents("capture-pane", "-e", "-p", "-t", f"={name}:")
    return seen if rc == 0 else ""
