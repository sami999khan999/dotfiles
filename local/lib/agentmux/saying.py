"""saying.py — what Claude Code has said on its screen that its log doesn't have yet.

Its log gets a message once all of it is there, the tool call after the words included: before a long file is written, the words
stood in its terminal up to a minute before the app had them. (Its MessageDisplay hook is no help: a paragraph comes with its line
break, which is at the end too.) Read by agentmuxd when the window asks, which it does while it shows a thread that thinks."""
import re
import lib

SGR = re.compile(r"\x1b\[([\d;]*)m")
OTHER = re.compile(r"\x1b\][^\x1b\x07]*(?:\x1b\\|\x07)|\x1b\[[\d;?]*[A-Za-ln-z]")   # links and the like
DOT = re.compile(r"(?:\x1b\[[\d;]*m)*\u25cf(?:\x1b\[[\d;]*m)* ")
TEXT = {"5;231", "5;16", "2;255;255;255", "2;0;0;0"}   # the dot before its words is in the text's colour, a step's is grey, green or red
GREY = {f"5;{n}" for n in range(244, 250)}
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
    """The line with its bold words as Markdown."""
    out, bold, at = "", False, 0
    for m in SGR.finditer(line):
        out, at = out + line[at:m.start()], m.end()
        codes = re.sub(r"[34]8;(5;\d+|2;\d+;\d+;\d+)", "", m[1]).split(";")
        now = True if "1" in codes else False if {"0", "22"} & set(codes) or not m[1] else bold
        if now != bold:
            room = "" if now else out[len(out.rstrip()):]   # (** goes right behind the word)
            out, bold = (out.rstrip() if room else out) + "**" + room, now
    return (out + line[at:] + ("**" if bold else "")).rstrip()


def blocks(screen):
    """What it says on that screen (tmux's, with colours) since your last message, each as Markdown, its wrapped lines whole again."""
    lines = [OTHER.sub("", l) for l in screen.split("\n")]
    rules = [i for i, l in enumerate(lines) if plain(l).startswith("\u2500" * 20)]
    if len(rules) < 2:   # (no box to write in: a dialog, its screen as it starts)
        return []
    wide = len(plain(lines[rules[-2]]).rstrip())
    lines = lines[:rules[-2]]
    start = max((i for i, l in enumerate(lines) if plain(l).startswith("\u276f")), default=-1) + 1
    out, on = [], None
    for l in lines[start:]:
        if DOT.match(l) and colour(l) in TEXT:
            on = [l[DOT.match(l).end():]]
            out.append(on)
        elif plain(l)[:1].strip():   # a step, or the line that says it works
            on = None
        elif plain(l).startswith("  \u23bf"):   # what a step did: its own line, whose dot is out as it blinks, isn't words
            while on and plain(on.pop()).strip():
                pass
            on = None
        elif plain(l).strip() and colour(l) in GREY:   # a step that is over, without a dot
            on = None
        elif on is not None:
            on.append(re.sub(r"^((?:\x1b\[[\d;]*m)*)  ", r"\1", l))
    return [t for t in (whole(b, wide - 2) for b in out) if t]


def whole(lines, wide):
    text, last = "", ""
    for l in lines:
        now = plain(l).rstrip()
        # wrapped: the next word had no room on the line before
        goes_on = last and now and not BLOCK.match(now) and len(last) + 1 + len(now.split()[0]) > wide - 2
        text += (" " + marked(l).lstrip()) if goes_on else ("\n" if text else "") + marked(l)
        last = now
    return re.sub(r"\*\* \*\*", " ", text).strip()


def words(text):
    return set(re.findall(r"\w+", text.lower()))


def unlogged(said, logged):
    """Of those, the ones the log doesn't have: by their words, as Markdown's marks and links aren't on the screen."""
    has = [words(t) for t in logged]
    return [s for s in said if (w := words(s)) and not any(len(w & h) >= 0.8 * len(w) for h in has)]


def now(name, logged):
    rc, screen = lib.agents("capture-pane", "-e", "-p", "-S", "-80", "-t", f"={name}:")
    return "\n\n".join(unlogged(blocks(screen), logged)) if rc == 0 else ""
