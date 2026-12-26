"""aside.py — a side question: asked beside the conversation, answered from it, never a part of it (Claude Code's, agy's
and opencode's /btw, Codex's /side). None of them writes the answer into the conversation, so agentmuxd asks and gets it here.

  question(text)                   what "/btw …" or "/side …" asks; None: an ordinary message
  on_screen(name, harness, q, on)  Claude Code, agy: their own /btw typed in, the card it opens read (scrolled through, what it
                                   draws turned back into Markdown) and closed. on(text): what it has written so far
  opencode(sid, q, held)           through opencode's own server, with the words its /btw sends: nothing on its screen
  close_card(name)                 one that's open on the screen closed: Esc would only do that, instead of stopping the agent
Codex's: codexapp.Server.aside (a fork that's never saved, and may only read)."""
import json, re, subprocess, time

import lib

ASKS = re.compile(r"\s*/(?:btw|side)(?:\s+(.*))?$", re.S)
WAIT = 180       # s for an answer
# what opencode's own /btw puts before the question
OPENCODE = ("The user is asking a quick side question about the conversation so far. Answer directly and concisely in markdown "
            "from what you already know. Do not call any tools and do not take any actions.")
SGR = re.compile(r"\x1b\[([\d;]*)m|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b.")
GREY = {"38;5;248", "38;5;246", "38;5;244", "90", "37", "2"}
CODE = {"claude": {"38;5;153", "38;5;105"}, "agy": {"94"}}   # a `word`'s colour; another one is a code block's
MARKER = re.compile(r"\s*(?:[-*•]|\d+\.)\s")


def question(text):
    m = ASKS.match(text or "")
    return " ".join((m[1] or "").split()) if m else None


# ---- what's drawn, back into Markdown --------------------------------------------------------------------
def runs(lines):
    """Each line as [(character, bold, its colour)] (tmux says a colour only where it changes, over line ends too)."""
    bold, colour, out = False, "", []
    for line in lines:
        row, at = [], 0
        for m in [*SGR.finditer(line), None]:
            row += [(c, bold, colour) for c in line[at:m.start() if m else len(line)]]
            if not m:
                break
            at = m.end()
            if m[1] is None:
                continue
            codes = m[1].split(";") if m[1] else ["0"]
            if codes[0] == "38":
                colour = ";".join(codes)
                continue
            for c in codes:
                if c == "0":
                    bold, colour = False, ""
                elif c == "1":
                    bold = True
                elif c == "22":
                    bold = False
                elif c == "39":
                    colour = ""
                elif len(c) == 2 and c[0] in "39":
                    colour = c
        out.append(row)
    return out


def plain(row):
    return "".join(c for c, _, _ in row).rstrip()


def said(row, code):
    """A line of prose with its **bold** and `code`."""
    out, i = "", 0
    while i < len(row):
        kind = lambda x: "`" if x[2] in code else "**" if x[1] else ""
        j, k = i, kind(row[i])
        while j < len(row) and kind(row[j]) == k:
            j += 1
        text = "".join(c for c, _, _ in row[i:j])
        words = text.strip()
        out += text.replace(words, k + words + k, 1) if words and k else text
        i = j
    return out.rstrip()


def tabled(rows):
    """A table drawn with lines, as Markdown's (a cell over several lines is one again)."""
    out, cells = [], None
    for r in rows + ["├"]:
        if r.lstrip()[:1] in "┌├└╞":
            if cells:
                out.append(cells)
            cells = None
        else:
            now = [c.strip() for c in r.strip().strip("│|").split("│")]
            cells = [f"{a} {b}".strip() for a, b in zip(cells, now)] if cells and len(cells) == len(now) else now
    if not out:
        return []
    row = lambda c: "| " + " | ".join(c) + " |"
    return [row(out[0]), "|" + "---|" * len(out[0])] + [row(c) for c in out[1:]]


def markdown(rows, width, harness):
    """The card's lines (runs) as Markdown: its paragraphs whole again, so they fit the window they're shown in."""
    code, out, block = CODE.get(harness, set()), [], []

    def flush():
        if not block:
            return
        shown = [plain(r) for r in block]
        colours = {c for r in block for ch, _, c in r if c and ch.strip()} - GREY
        if shown[0].lstrip()[:1] == "┌":
            out.extend(tabled(shown) or shown)
        elif colours - code:
            least = min(len(s) - len(s.lstrip()) for s in shown if s)
            if out and out[-1] == "" and len(out) > 1 and out[-2] == "```":   # (an empty line inside it, not its end)
                out.pop(-2)
            else:
                out.append("```")
            out.extend([s[least:] for s in shown] + ["```"])
        elif len(block) == 1 and all(b for c, b, _ in block[0] if c.strip()):
            out.append("### " + shown[0].strip())
        else:
            before = ""
            for r, s in zip(block, shown):
                text = re.sub(r"^(\s*)•", r"\1-", said(r, code))
                # the line before it was full: the same sentence goes on
                if before and not MARKER.match(s) and len(before) + 1 + len(s.split()[0]) > width - 6:
                    out[-1] += " " + text.strip()
                else:
                    out.append(text)
                before = s
        block.clear()

    for r in rows:
        if plain(r).strip():
            block.append(r)
        else:
            flush()
            if out and out[-1] != "":
                out.append("")
    flush()
    return "\n".join(out).strip("\n")


# ---- the card on the agent's screen ------------------------------------------------------------------------
def screen(name):
    return lib.agents("capture-pane", "-p", "-e", "-t", f"={name}:")[1].splitlines()


def card(lines, harness):
    """The side question's card, or None: {"q" (as much as it shows), "rows" (the answer's, in view), "busy", "up", "down",
    "span" ((first, last, of) agy says), "short" (agy shows only its start)}."""
    rows = runs(lines)
    text = [plain(r) for r in rows]
    if harness == "agy":
        at = [n for n, t in enumerate(text) if t.startswith(" ┃")]
        if not at or not (m := re.match(r" ┃ /btw (.*)", text[at[0]])):
            return None
        inner = [rows[n][3:] for n in at]
        text = [plain(r) for r in inner]
        gap = next((n for n, t in enumerate(text) if not t.strip()), len(text))
        end = next((n for n in range(len(text) - 1, gap, -1) if re.search(r"Tab to (?:expand|collapse)|Enter/Esc|to scroll", text[n])), len(text))
        while end - 1 > gap and re.search(r"to scroll|\(truncated\)|Tab to", text[end - 1]):   # (its own line of keys, wrapped)
            end -= 1
        foot = " ".join(text[end:])
        span = re.search(r"\((\d+)-(\d+) of (\d+)\)", foot)
        return {"q": " ".join([m[1]] + text[1:gap]), "rows": [r[2:] for r in inner[gap + 1:end]], "busy": "to cancel)" in foot or "to dismiss" not in foot,
                "up": False, "down": False, "span": tuple(map(int, span.groups())) if span else None, "short": "(truncated)" in foot}
    top = next((n for n in range(len(text) - 1, -1, -1) if len(text[n]) > 20 and not text[n].strip("▔")), None)
    if top is None or not any(t.startswith("  /btw ") for t in text[top + 1:top + 3]):   # (many: "↑ 2 earlier" stands over them)
        return None
    foot = next((n for n in range(len(text) - 1, top, -1) if re.search(r"tab to browse|to scroll|to copy|esc to close", text[n])), None)
    if foot is None:
        return None
    while re.search(r"tab to browse|to scroll|to copy|esc to close", text[foot - 1]):
        foot -= 1
    asked = [n for n in range(top + 1, foot) if text[n].startswith("  /btw ")]
    at = asked[-1]
    body, up, down = [r[4:] for r in rows[at + 1:foot]], False, False
    text = [plain(r) for r in body]
    while text and not text[-1].strip():
        body.pop(), text.pop()
    if text and not text[0].strip():
        body.pop(0), text.pop(0)
    if text and re.search(r"(?:^|\s{2,})↑$", text[0]):
        up, body[0] = True, body[0][:text[0].rindex("↑")]
    if text and re.search(r"(?:^|\s{2,})↓$", text[-1]):
        down, body[-1] = True, body[-1][:text[-1].rindex("↓")]
    return {"q": plain(rows[at])[7:], "rows": body, "busy": len(text) <= 1 and bool(re.search(r"Answering…", " ".join(text))) or not body,
            "up": up, "down": down, "span": None, "short": False}


def same(shown, q):
    """The card is that question's (a long one is cut on it)."""
    shown = " ".join(shown.rstrip("… ").split())
    return bool(shown) and " ".join(q.split()).startswith(shown[:30])


def joined(have, more):
    """have with the lines more shows after it was scrolled (three at a time, fewer at its end)."""
    a, b = [plain(r) for r in have], [plain(r) for r in more]
    for step in [3, 2, 1, *range(4, len(b))]:
        if step < len(b) and a[-(len(b) - step):] == b[:len(b) - step]:
            return have + more[len(b) - step:]
    return have if a[-len(b):] == b else have + more


def whole(name, harness, first):
    """All of the answer's lines, the card scrolled through."""
    keys = lambda *k: lib.agents("send-keys", "-t", f"={name}:", *k)

    def changed(was, seconds=1.5):
        end = time.time() + seconds
        while time.time() < end:
            time.sleep(0.03)
            now = card(screen(name), harness)
            if not now or now != was:
                return now
        return was
    now = first
    if harness == "agy":
        if now["short"]:
            keys("Tab")
            now = changed(now) or now
        if not now["span"]:
            return now["rows"]
        got = {}
        for _ in range(400):
            a, b, of = now["span"]
            got.update(zip(range(a, b + 1), now["rows"]))
            if b >= of:
                break
            step = min(b - a, of - b)
            keys(*["Down"] * step)
            end = time.time() + 2   # (the keys are taken one by one: read once it stands where they lead)
            while time.time() < end and not ((now := card(screen(name), harness)) and now["span"] and now["span"][0] == a + step):
                time.sleep(0.03)
            if not now or not now["span"] or now["span"][0] <= a:
                break
        return [got.get(n, []) for n in range(1, max(got) + 1)]
    rows = now["rows"]
    for _ in range(400):
        if not now["down"]:
            break
        keys("Down")
        after = changed(now)
        if not after or after == now:
            break
        rows, now = joined(rows, after["rows"]), after
    return rows


def close_card(name, harness=""):
    """An open card closed with its own Esc; whether there was one. Looked at right before: with none there, Esc stops the agent."""
    harness = harness or lib.agents("display-message", "-p", "-t", f"={name}:", "#{@harness}")[1].strip()
    if harness not in ("claude", "agy") or not card(screen(name), harness):
        return False
    lib.agents("send-keys", "-t", f"={name}:", "Escape")
    end = time.time() + 1.5
    while time.time() < end and card(screen(name), harness):
        time.sleep(0.05)
    return True


def on_screen(name, harness, q, on, gone=lambda: False):
    """(the answer, "") or ("", why there's none). gone(): you closed it here meanwhile."""
    close_card(name, harness)
    if not lib.type_message(name, "/btw " + q):
        return "", "It asks you something on its own screen: answer that first"
    width = int(lib.agents("display-message", "-p", "-t", f"={name}:", "#{window_width}")[1].strip() or 80)
    if harness == "agy":
        width -= 3
    began, seen, told = time.time(), False, None
    while time.time() - began < WAIT:
        now = card(screen(name), harness)
        if now and same(now["q"], q):
            seen = True
            if gone():
                close_card(name, harness)
                return "", "Closed"
            if not now["busy"]:
                with lib.typing(name):   # (nobody types into it while it's scrolled)
                    text = markdown(whole(name, harness, now), width, harness)
                    close_card(name, harness)
                return (text, "") if text else ("", "It gave no answer")
            if harness == "agy" and now["rows"] and now["rows"] != told:
                told = now["rows"]
                on(markdown([r for r in told if "Working..." not in plain(r)], width, harness))
        elif seen:
            return "", "Its card was closed on its own screen before the answer came"
        elif time.time() - began > 30:   # (a PC short of memory takes its time)
            return "", "It didn't take the question. Its own screen shows why (Ctrl+T)"
        time.sleep(0.3)
    close_card(name, harness)
    return "", "No answer after three minutes"


# ---- opencode ----------------------------------------------------------------------------------------------
def opencode(sid, q, held):
    """(the answer, "") or ("", why there's none). held(process): kept, to end it if you close the question."""
    try:
        p = subprocess.Popen(["opencode", "api", "session.generate", "--param", f"sessionID={sid}", "--data",
                              json.dumps({"prompt": f"{OPENCODE}\n\n{q}"})], stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, cwd=lib.HOME, env=lib.no_tmux_env())
        held(p)
        out, err = p.communicate(timeout=WAIT)
    except subprocess.TimeoutExpired:
        p.kill()
        p.communicate()
        return "", "No answer after three minutes"
    except OSError as e:
        return "", str(e)
    try:
        got = json.loads(out)
        text = ((got.get("data") or {}).get("text") or "").strip()
    except (ValueError, AttributeError):
        got, text = {}, ""
    if text:
        return text, ""
    why = (got.get("message") or (got.get("error") or {}) if isinstance(got, dict) else "") or (err or out).strip()
    return "", (why if isinstance(why, str) else json.dumps(why)).split("\n")[0][:200] or "It gave no answer"
