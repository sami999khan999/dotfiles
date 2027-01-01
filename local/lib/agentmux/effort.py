"""agentmux: a thread's model and how hard it thinks (its effort level): which there are, and changing them the way
you would in its own window (models: agy's, opencode's and a terminal Codex's own lists). Claude Code and agy: /effort <level>. opencode: its /effort list. Codex: with your next
message (a thread of the app's, codexapp.py), or its /model menu (one in a terminal). Nothing is sent to a model.

Every function here waits for a screen: agentmuxd runs them off its main loop."""
import functools, json, os, re, subprocess, time

import client
import lib

ORDER = ["default", "none", "minimal", "low", "medium", "high", "xhigh", "max"]
CLAUDE = ["low", "medium", "high", "xhigh", "max"]   # Claude Code's /effort (2.1.358)
AGY_MODELS = f"{lib.CACHE}/agy-models.json"
CODEX_ROWS = {"minimal": "Minimal", "low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}


def ordered(levels):
    return sorted(dict.fromkeys(levels), key=lambda l: ORDER.index(l) if l in ORDER else len(ORDER))


def unseen(fn):
    """The lists fn opens in the thread, to press something in them, aren't shown to you as a question."""
    @functools.wraps(fn)
    def run(name, *args, **more):
        with lib.pressing(name):
            return fn(name, *args, **more)
    return run


class Screen:
    """A thread's terminal: read, and pressed a key at a time."""

    def __init__(self, name):
        self.name = name

    def rows(self):
        return lib.agents("capture-pane", "-p", "-J", "-t", f"={self.name}:")[1].splitlines()

    def press(self, *keys):
        lib.agents("send-keys", "-t", f"={self.name}:", *keys)

    def type(self, text):
        """Words, as they are (tmux would take a ; at their end for the end of its command, a - at their start for an option)."""
        self.press("-l", "--", text[:-1] + "\\;" if text.endswith(";") else text)

    def until(self, test, seconds):
        end = time.time() + seconds
        while time.time() < end:
            got = test()
            if got:
                return got
            time.sleep(0.05)
        return None

    def box_is(self, text):
        """That and nothing else is in its box: on the cursor's row (the same words can also stand in the chat above)."""
        at = lib.agents("display-message", "-p", "-t", f"={self.name}:", "#{cursor_y}")[1].strip()
        rows = lib.agents("capture-pane", "-p", "-t", f"={self.name}:")[1].splitlines()
        if not at.isdigit() or int(at) >= len(rows):
            return False
        m = re.match(r"\s*([❯>›┃])\s*(.*?)\s*$", rows[int(at)])
        if not m or m[2] != text:
            return False
        if m[1] == "┃":   # opencode's box has its edge on every line: none written above this one
            for r in reversed(rows[:int(at)]):
                if not r.strip().startswith("┃") or re.search(r"\S\s+┃\s*$", r):   # (its list of commands, above the box)
                    break
                if r.strip() != "┃":
                    return False
        return True

    def box_empty(self):
        """The cursor stands right after the box's mark (what's there then is only its hint)."""
        at = lib.agents("display-message", "-p", "-t", f"={self.name}:", "#{cursor_x} #{cursor_y}")[1].split()
        rows = lib.agents("capture-pane", "-p", "-t", f"={self.name}:")[1].splitlines()
        return len(at) == 2 and int(at[1]) < len(rows) and rows[int(at[1])][:int(at[0])].strip() in ("❯", ">", "›", "┃")

    def command(self, text):
        """A slash command into its empty box; None, or why not. With a draft there it would be sent as a message
        ("fix this /effort low"), so what the box holds is read before Enter."""
        if lib.shows_dialog(self.name):
            return "A dialog is open in it: answer that first"
        self.press("-l", text)
        if not self.until(lambda: self.box_is(text), 4):
            if self.box_empty():   # it took no keys at all
                return "It isn't taking commands yet: try again in a moment"
            self.press("-N", str(len(text)), "BSpace")
            return "Something is written in its own box: send or clear that first"
        time.sleep(0.4)   # (its list of commands)
        self.press("Enter")
        return None


def claude_default(account, model):
    """The level Claude Code starts with on that model (its settings.json), "" if it was never set."""
    folder = lib.account_dir("claude", account) if account != "main" else f"{lib.HOME}/.claude"
    try:
        d = json.load(open(f"{folder}/settings.json"))
    except (OSError, ValueError):
        return ""
    per = d.get("modelSettings") or {}
    if "-" not in model:   # nothing said yet, or only its family ("opus"): the newest of that one
        family = model or re.sub(r"\[.*", "", str(d.get("model") or ""))
        number = lambda m: [int(n) for n in re.findall(r"\d+", m)]
        model = max((m for m in per if family and family in m), key=number, default="")
    return (per.get(model) or {}).get("effortLevel") or d.get("effortLevel") or ""


def agy_now(name):
    """(model, level) from agy's last line, "auto · Gemini Helium · hi"."""
    rows = [r for r in Screen(name).rows() if r.strip()]
    m = re.search(r"(?:^|·|\s{3})\s*([A-Z][^·]*?) · (l|m|hi|xh)\w*\s*$", rows[-1]) if rows else None
    return (m[1].strip(), {"l": "low", "m": "medium", "hi": "high", "xh": "xhigh"}[m[2]]) if m else ("", "")


def agy_drawn(t):
    """A thread just started is asked what it's on before agy has drawn its screen: until it says so, a few seconds at most."""
    if time.time() - t.get("created", 0) < 60:
        Screen(t["name"]).until(lambda: agy_now(t["name"])[0], 12)


def agy_listed(account):
    """What `agy models` lists for that account, [[its id, "Gemini Helium (High)"]]: the ones its plan has (agy's own /model list
    shows the paid ones too). Asked once an hour (it takes seconds); without an answer, what it said last."""
    try:
        kept = json.load(open(AGY_MODELS))
        kept = kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        kept = {}
    at, had = kept.get(account) or (0, [])
    had = [h for h in had if isinstance(h, list)]   # (before, only the names were kept)
    if had and time.time() - at < 3600:
        return had
    try:
        out = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                             env={**os.environ, **lib.account_env("agy", account)}).stdout
    except (OSError, subprocess.SubprocessError):
        return had
    new = [list(m) for m in re.findall(r"^([\w.-]+)\t(\S.*?)\s*$", out, re.M)]
    if new:
        os.makedirs(lib.CACHE, mode=0o700, exist_ok=True)
        with open(AGY_MODELS, "w") as f:
            json.dump({**kept, account: [time.time(), new]}, f)
    return new or had


def agy_names(account):
    return [n for _, n in agy_listed(account)]


def agy_models(account):
    """The models of that account's plan, without their levels."""
    return list(dict.fromkeys(re.sub(r" \(\w+\)$", "", n) for n in agy_names(account)))


def agy_levels(model, account):
    """The levels that model has."""
    return ordered(m[2].lower() for n in agy_names(account) if (m := re.fullmatch(r"(.+) \((\w+)\)", n)) and m[1] == model)


def agy_menu(scr):
    """agy's /model list on the screen: [(model, the pointer is on it, it's the one in use)]."""
    rows = scr.rows()
    at = max((i for i, r in enumerate(rows) if r.strip() == "Switch Model"), default=None)
    out = []
    for r in rows[at + 1:] if at is not None else []:
        m = re.match(r"(>|\s)\s(\w.*?)(\s+\(current\))?\s*$", r)
        if m and m[2].startswith("Effort"):
            break
        if m and "Search:" not in r:
            out.append((m[2], m[1] == ">", bool(m[3])))
    return out


def opencode_menu(scr):
    """opencode's /models list on the screen, the same way. It lies over the chat: only its own columns are read."""
    rows = scr.rows()
    at = next((i for i, r in enumerate(rows) if r.strip().strip("┃ ") == "Search" and i > 0), None)
    if at is None or not any(re.search(r"\besc\b", r) for r in rows[max(0, at - 3):at]):
        return []
    left, out = rows[at].index("Search"), []
    for r in rows[at + 1:]:
        name = re.split(r"\s{2,}", r[left:].strip())[0] if len(r) > left and not r[left:left + 1].isspace() else ""
        if not name:
            if out:
                break
            continue
        out.append((name, r[left - 4:left - 3] == "┃", r[left - 2:left - 1] == "▪"))
    return out


MODEL_MENU = {"agy": ("/model", agy_menu), "opencode": ("/models", opencode_menu)}


@unseen
def models(name, harness):
    """(the models, why not) from the agent's own list, which is closed again."""
    scr, (command, menu) = Screen(name), MODEL_MENU[harness]
    why = scr.command(command)
    if why:
        return [], why
    if not scr.until(lambda: menu(scr), 5):
        return [], f"{harness} didn't open its list of models"
    time.sleep(0.2)   # (drawn in one go, but read once it's all there)
    found = [m for m, _, _ in menu(scr)]
    scr.press("Escape")
    scr.until(lambda: not menu(scr), 2)
    return found, None


@unseen
def set_model(name, harness, model):
    """That model picked in agy's or opencode's own list; None, or what stopped it."""
    scr, (command, menu) = Screen(name), MODEL_MENU[harness]
    why = scr.command(command)
    if why:
        return why
    if not scr.until(lambda: menu(scr), 5):
        return f"{harness} didn't open its list of models"
    time.sleep(0.2)
    if not point_at(scr, lambda: [(m, on) for m, on, _ in menu(scr)], lambda m: m == model):
        scr.press("Escape")
        return f"{harness}'s list doesn't have that model any more"
    scr.press("Enter")
    if not scr.until(lambda: not menu(scr), 2):   # agy: "Paid plan · Available on paid plans. Not included …"
        paid = any("Not included with your current plan" in r for r in scr.rows())
        scr.press("Escape")
        return f"{model} needs a paid plan" if paid else f"{harness} didn't take it"
    scr.until(lambda: model_now(name, harness).startswith(model), 2)
    return None


def model_now(name, harness):
    """The model agy or opencode says it's on, on its own screen ("" if it doesn't)."""
    if harness == "agy":
        return agy_now(name)[0]
    for r in reversed(Screen(name).rows()):   # "┃  Build · Big Pickle OpenCode", a level after it
        m = re.match(r"\s*┃\s+\w+ · (\S.*?)(?: · [\w-]+)?\s*$", r)
        if m:
            return m[1]
    return ""


def opencode_list(scr):
    """opencode's list of variants on the screen: [(level, the pointer is on it, it's the one in use)]; None if not open."""
    rows = scr.rows()
    at = next((i for i, r in enumerate(rows) if re.search(r"\bSelect variant\b.*\besc\b", r)), None)
    if at is None:
        return None
    out = []
    for r in rows[at + 1:]:
        m = re.fullmatch(r"\s*(┃?)\s*(▪?)\s*([\w-]+)\s*┃?\s*", r)
        if m:
            out.append((m[3].lower(), bool(m[1]), bool(m[2])))
        elif out:
            break
    return out or None


def opencode_open(scr):
    """Its /effort list opened: (the rows, None) or (None, why not)."""
    why = scr.command("/effort")
    if why:
        return None, why
    none = lambda: any("No variants available" in r for r in scr.rows())
    scr.until(lambda: opencode_list(scr) or none(), 5)
    got = opencode_list(scr)
    if not got:
        if none():
            scr.press("Escape")
            return [], None
        return None, "opencode didn't open its list of levels"
    return got, None


@unseen
def opencode_levels(name):
    """(levels, the one in use, why not), read from its own list, which is closed again."""
    scr = Screen(name)
    got, why = opencode_open(scr)
    if got:
        scr.press("Escape")
        scr.until(lambda: opencode_list(scr) is None, 2)
    return [l for l, _, _ in got or []], next((l for l, _, on in got or [] if on), ""), why


def point_at(scr, rows, want):
    """The pointer moved onto the row want(row) is true for, one key at a time; rows() -> [(row, the pointer is on it)]."""
    for _ in range(40):
        now = rows() or []
        here = next((i for i, (_, on) in enumerate(now) if on), None)
        there = next((i for i, (r, _) in enumerate(now) if want(r)), None)
        if here is None or there is None:
            return False
        if here == there:
            return True
        scr.press("Down" if there > here else "Up")
        scr.until(lambda: (rows() or []) != now, 1)
    return False


def set_opencode(name, level):
    scr = Screen(name)
    got, why = opencode_open(scr)
    if why or not got:
        return why or "This model has no effort levels"
    if not point_at(scr, lambda: [(l, on) for l, on, _ in opencode_list(scr) or []], lambda l: l == level):
        scr.press("Escape")
        return "opencode's list doesn't have that level for this model"
    scr.press("Enter")
    return None if scr.until(lambda: opencode_list(scr) is None, 3) else "opencode didn't take it"


def codex_menu(scr, *titles):
    """The rows of Codex's menu under one of those titles: [(words, the pointer is on it)]."""
    rows = scr.rows()
    at = max((i for i, r in enumerate(rows) if r.strip().startswith(titles)), default=None)
    found = [re.match(r"\s*(›?)\s*\d+\. (.+)", r) for r in rows[at + 1:]] if at is not None else []
    return [(m[2], bool(m[1])) for m in found if m]


def codex_now(name):
    """(model, level): what Codex last said it changed to, if that's still on its screen, or its line under the box,
    "GPT-6-Luna default · ~/dotfiles" (where it plays a little film for a moment after Max); ("", "") if neither is there."""
    rows = [r for r in Screen(name).rows() if r.strip()]
    for r in reversed(rows):
        m = re.match(r"• Model changed to (\S+) (\w+)\b", r)
        if m:
            return m[1], m[2].lower()
    for r in reversed(rows[-4:]):
        m = re.match(r"\s*(\S.*?) (default|none|minimal|low|medium|high|xhigh|extra high|max) · [~/]", r, re.I)
        if m:
            return m[1], m[2].lower().replace("extra high", "xhigh")
    return "", ""


@unseen
def set_codex(name, level, model=""):
    """Codex in a terminal: /model, the model (model: another one, by the name it lists), then the level, for this session
    only (its s). Another model that lacks the level: its own default."""
    scr, first, second, more = Screen(name), "Select Model and Effort", "Select Reasoning Level", "Advanced Reasoning"
    why = scr.command("/model")
    if why:
        return why
    def leave(why):
        for _ in range(3):
            if not codex_menu(scr, first, second, more):
                break
            scr.press("Escape")
            time.sleep(0.3)
        return why
    if not scr.until(lambda: codex_menu(scr, first), 5):
        starting = any("disabled until startup completes" in r for r in scr.rows())
        return "Codex is still starting: try again in a moment" if starting else "Codex didn't open its /model"
    named = lambda word: lambda r: re.match(re.escape(word) + r"(\s*\(|\s{2,}|\s*$)", r, re.I) is not None
    if model:
        if not point_at(scr, lambda: codex_menu(scr, first), named(model)):
            return leave("Codex's /model doesn't list that model")
    elif not any(on and "(current)" in r for r, on in codex_menu(scr, first)):
        return leave("Codex's /model looked different than expected")
    scr.press("Enter")
    if not scr.until(lambda: codex_menu(scr, second), 3):
        return leave("Codex's /model looked different than expected")
    word = CODEX_ROWS.get(level, level.capitalize())
    is_it = named(word)
    menu = lambda: codex_menu(scr, second, more)
    lacks = not any(is_it(r) for r, _ in menu())
    if lacks and not (model and level != "max") and point_at(scr, menu, lambda r: r.startswith("More reasoning")):
        scr.press("Enter")   # the highest are on a page of their own
        scr.until(lambda: codex_menu(scr, more), 2)
    if not (model and lacks and level != "max") and not point_at(scr, menu, is_it):
        return leave("Codex's list doesn't have that level for this model")
    scr.press("-l", "s")
    return None if scr.until(lambda: not menu(), 3) else leave("Codex didn't take it")


def set_typed(name, harness, level):
    """Claude Code, agy: /effort <level>, and their own word that it's done."""
    scr = Screen(name)
    said = re.compile(r"(Set effort level to|Effort set to) (\w+)")
    count = lambda: sum(1 for r in scr.rows() if (m := said.search(r)) and m[2] == level)
    before = count()
    why = scr.command(f"/effort {level}")
    if why:
        return why
    answer = lambda: next((r.split("⎿", 1)[1].strip() for r in reversed(scr.rows()) if "⎿" in r), "")
    if scr.until(lambda: count() > before or (before and said.search(answer()) and level in answer()), 5):
        return None
    return answer()[:160] or f"{'Claude Code' if harness == 'claude' else 'agy'} didn't answer"


@unseen
def change(name, harness, level):
    """The thread's agent set to that level; None, or what stopped it."""
    if level not in ORDER:   # (typed into a terminal: never anything else)
        return "No such level"
    if harness in ("claude", "agy"):
        return set_typed(name, harness, level)
    return {"opencode": set_opencode, "codex": set_codex}.get(harness, lambda *_: "This agent has no effort levels")(name, level)


# ---- an agent's modes: each has its own, and goes round them with Shift+Tab ------------------------------
# in that key's order. Claude Code's are named as --permission-mode does, agy's as its --mode
MODES = {"claude": ["auto", "manual", "acceptEdits", "plan"],
         "agy": ["auto", "plan", "default", "accept-edits"],
         "opencode": ["build", "plan"],   # (its agents: one of your own is read too, as the one it's on)
         "codex": ["default", "plan"]}
STARTS = {"claude": ("--permission-mode", MODES["claude"]), "agy": ("--mode", ["auto", "plan", "accept-edits"])}   # what one can start in
CLAUDE_SAYS = {"auto mode": "auto", "manual mode": "manual", "accept edits": "acceptEdits", "plan mode": "plan",
               "bypass permissions": "bypassPermissions"}   # (the last only in a thread started with it)


def mode_now(name, harness="claude"):
    """The mode the agent's own screen names, "" while it names none (a question lies over it)."""
    rows = [r for r in Screen(name).rows() if r.strip()]
    if harness == "claude":
        return next((CLAUDE_SAYS[m[1]] for r in reversed(rows[-3:]) if (m := re.search(rf"({'|'.join(CLAUDE_SAYS)}) on\b", r))), "")
    if harness == "agy":   # its last line, "plan · Gemini Helium · high"; in its default one only the model
        m = re.search(r"(?:^|\s)(?:(auto|plan|accept-edits) · )?[A-Z][^·]* · (?:l|m|hi|xh)\w*\s*$", rows[-1]) if rows else None
        return m[1] or "default" if m else ""
    if harness == "opencode":   # "┃  Build · Big Pickle OpenCode"
        return next((m[1].lower() for r in reversed(rows) if (m := re.match(r"\s*┃\s+(\w[\w-]*) · \S", r))), "")
    if harness == "codex":   # said only while it plans, on the line under its model's
        last = "\n".join(rows[-4:])
        return "plan" if "Plan mode (" in last else "default" if re.search(r" · [~/]", last) else ""
    return ""


def usual_mode(harness="claude"):
    """The mode new threads start in: for Claude Code settings.json's (the accounts share it), else the agent's own."""
    if harness != "claude":
        return MODES.get(harness, [""])[0]
    try:
        with open(f"{lib.HOME}/.claude/settings.json") as f:
            mode = (json.load(f).get("permissions") or {}).get("defaultMode")
    except (OSError, ValueError, AttributeError):
        mode = ""
    return mode if mode in MODES["claude"] else "manual" if mode == "default" else "auto"


def set_mode(name, mode, harness="claude"):
    """The agent in that mode, with its own key, Shift+Tab, a press at a time, reading what it says after each; also while
    it works, as in its own window. None, or why not."""
    scr, was = Screen(name), mode_now(name, harness)
    # (agy writes "esc to cancel" also while it works: its dialogs are known by their list)
    asks = (lambda: any("Navigate" in r for r in scr.rows()[-12:])) if harness == "agy" else lambda: lib.shows_dialog(name)
    for _ in range(8):   # (round once; not there: on to where it stood)
        now = mode_now(name, harness)
        if now == mode:
            return None
        if asks() or not now:   # before every press: in a permission's question this key says yes
            return "It asks you something: answer that first"
        scr.press("BTab")
        if not scr.until(lambda: mode_now(name, harness) not in (now, ""), 1.5):
            return "It didn't change its mode"
        time.sleep(0.1)
        if mode_now(name, harness) == was:
            return "It doesn't offer that mode there"
    return "It didn't change its mode"


# ---- what an agent's own screen asks (no hook waits for the answer) --------------------------------------
FOOT = re.compile(r"\b(enter|esc) (to )?(confirm|select|continue|cancel|exit|go back)\b|\u2191/\u2193 navigate", re.I)   # under a list to choose from
RULE = re.compile(r"\s*[\u2500\u2501\u254c\u2581\u2594]{8,}")
TICK = re.compile(r"\[.\]|[\u2610\u2611\u2612\u25ef\u25c9]")   # several can be chosen: that one is done on its screen
OWN_WORDS = re.compile(r"(type something|write-in|other\b|tell claude|no, and tell|chat about)", re.I)   # it wants words next: on its screen


def asked(name):
    """What its screen asks: {"title", "why", "options"…}, or None. A permission ("shown": what it would do, as much as the
    screen has of it, "cut": there's more above); any other list to choose from (listed); its usage limit (limited)."""
    rows = [r.rstrip() for r in Screen(name).rows()]
    return claude_question(name, rows) or limited(rows) or permission(rows) or opencode_permission(rows) or opencode_question(name, rows) or \
        (choices(rows) or (None,))[0]


def choices(rows):
    """(the question, the option the pointer is on) of what can be chosen from there: earlier conversations, any other list, or a panel
    of its own that only its screen can work ("options" empty)."""
    edge = max((i for i, r in enumerate(rows) if r.startswith("\u2594" * 8)), default=0) if lib.shows_panel(rows) else 0
    return conversations(rows) or (None if closes(rows) else listed(rows[edge:])) or panel(rows)   # (over a panel stand your commands, "\u276f /model")


# ---- a panel you opened with a command: /resume, /status, /mcp… ---------------------------------------
def closes(rows):
    """One that only shows or sets things: its Esc closes it, nothing waits for an answer."""
    return bool(re.search(r"\besc to (close|go back)$", lib.foot(rows))) and lib.shows_panel(rows)


def panel(rows):
    if not lib.shows_panel(rows):
        return None
    edge = max((i for i, r in enumerate(rows) if r.startswith("\u2594" * 8)), default=None)
    said = [r.strip() for r in rows[edge + 1:] if r.strip()] if edge is not None else []
    head = next((m[1] for r in rows if (m := lib.PANEL_HEAD.match(r))), "") or next(
        (r.strip().removeprefix(">_ ").split("  ")[0] for r in reversed(rows) if re.match(r"\s*(Resume a previous session|>_ (?!OpenAI)\S)", r)), "")
    title = re.split(r"\s{2,}", said[0])[0] if said else head
    return {"title": title or "A panel of its own is open", "why": "", "shown": "", "facts": {}, "options": [], "about": [], "own": [], "panel": True}, None


def conversations(rows):
    """/resume. Claude Code's says only that it's open: the app lists them from its files (panels/agentresume.py), all of them and
    by their names. agy's: those in view, each on one line."""
    edge = max((i for i, r in enumerate(rows) if r.startswith("\u2594" * 8)), default=None)
    if edge is not None and closes(rows) and any(r.strip().startswith("Resume session") for r in rows[edge + 1:edge + 4]):
        return {"title": "Resume a conversation", "why": "", "shown": "", "facts": {}, "options": [], "about": [], "own": [], "panel": True, "resume": True}, None
    agy = [m for r in rows if (m := re.match(r"([> ]) (\S.*?)\s{2,}(\S+)\s+(\d+ steps?)\s+(\S.*)$", r))]
    if any(r.strip() == "Conversations" for r in rows) and lib.shows_panel(rows) and any(m[1] == ">" for m in agy):
        return {"title": "Resume a conversation", "why": "", "shown": "", "facts": {}, "options": [m[2] for m in agy],
                "about": [f"{m[5]} \u00b7 {m[3]} \u00b7 {m[4]}" for m in agy], "own": [False] * len(agy), "panel": True}, next(i for i, m in enumerate(agy) if m[1] == ">")
    return None


def resume(name, sid):
    """Claude Code back in that conversation: its list closed, then /resume with its id. None, or why not."""
    why = close_panel(name) or Screen(name).command(f"/resume {sid}")
    if why:
        return why
    gone = lambda: any("was not found" in r for r in Screen(name).rows()[-12:])
    there = lambda: (lib.read_state().get("sessions", {}).get(name) or {}).get("id") == sid or lib.shows_dialog(name)
    Screen(name).until(lambda: there() or gone(), 8)
    return None if there() else "Claude Code didn't find that conversation" if gone() else "It hasn't opened it yet: look at its screen (Ctrl+T)"


def close_panel(name):
    """Its own Esc, as often as it takes (a panel in a panel): looked at before each, one more would stop the agent."""
    scr = Screen(name)
    up = lambda: lib.shows_panel(scr.rows())
    for _ in range(4):
        if not up():
            return None
        was = scr.rows()
        scr.press("Escape")
        scr.until(lambda: not up() or scr.rows() != was, 1.5)
        time.sleep(0.15)
    return "It didn't close: open its screen (Ctrl+T)" if up() else None


def settled(name, shown=None):
    """(what it asks, whether it asks anything), read until two readings agree: one can fall in the middle of a redraw. shown: what
    was read before, enough by itself when it's still that."""
    last = 0
    for _ in range(6):
        on = asked(name)
        now = on, bool(on) or lib.shows_dialog(name)
        if now == last and (on or not now[1]) or on and on == shown:
            break
        last = now
        time.sleep(0.12)
    return now


# ---- Claude Code's own question on its screen: a tab per question, then a page to send them ------------
ASK_HEAD = re.compile(r"\s*Ask(?: \u00b7 |\s{2,})(?=\S)")
CHOICE = re.compile(r"\s*([\u276f\u203a>])?\s*(\d)\. (?:\[(.)\] ?)?(.*)$")
bare = lambda x: re.sub(r"\s+", "", x)


def as_question(qs, **more):
    return {"title": qs[0].get("question", ""), "why": "", "shown": "", "options": [], "questions": qs, **more}


def unbarred(rows):
    """A dialog's rows without the empty ones, the bar beside a long question, and what plan mode has over it (the plan's file, on
    as many rows as the pane is narrow). Its tabs, wrapped there too, are one row again."""
    said = [r for r in (re.sub(r"^(\s*)\u2502 ?", r"\1", r) for r in rows) if r.strip()]
    if said and said[0].strip().startswith("Planning:"):
        first = next((i for i, r in enumerate(said) if CHOICE.match(r)), len(said))
        said = said[next((i for i, r in enumerate(said[:first]) if ASK_HEAD.match(r)), 0):]
    if said and ASK_HEAD.match(said[0]) and "\u00b7" not in said[0][:8]:
        end = next((i for i, r in enumerate(said[:6]) if CHOICE.match(r) or re.search(r"\bSubmit\W*$", r)), 0)   # (the last tab)
        if end and not CHOICE.match(said[end]):
            said[:end + 1] = ["  ".join([said[0]] + [r.strip() for r in said[1:end + 1]])]
    return said


def key_hints(rows):
    """The row a page's key hints begin on ("↑/↓ to navigate · … · esc to cancel", wrapped in a narrow pane) and the one after
    them; (0, 0): none."""
    for i in range(len(rows) - 1, -1, -1):
        if "\u2191/\u2193" in rows[i]:
            for end in range(i + 1, min(i + 5, len(rows)) + 1):
                if re.search(r"to navigate\b.*\besc to cancel", " ".join(" ".join(rows[i:end]).split())):
                    return i, end
    return 0, 0


def claude_page(rows):
    """The page shown: {"question", "options": [{"text", "about", "on"}], the last one your own words, "at": which the pointer is on
    (-1: the button under them), "tabs", "many": to be ticked, "review": all answered}, or None."""
    foot, under = key_hints(rows)
    edge = max((i for i, r in enumerate(rows[:foot]) if RULE.match(r)), default=None)
    if edge is None or any(re.match(r"\s*[\u276f\u203a>]", r) for r in rows[under:]):   # (its box is back under it: only words in the chat)
        return None
    said = unbarred(rows[edge + 1:foot])
    if not said or not ASK_HEAD.match(said[0]):
        return None
    page = {"question": "", "options": [], "at": None, "tabs": "\u00b7" not in said[0][:8], "many": False, "review": False}
    for r in said[1:]:
        m, opts = CHOICE.match(r), page["options"]
        if m and int(m[2]) == len(opts) + 1:
            if m[1]:
                page["at"] = len(opts)
            page["many"] = page["many"] or m[3] is not None
            opts.append({"text": re.sub(r"\s+\u2714$", "", m[4].strip()), "about": "", "on": m[3] not in (None, " ") or m[4].rstrip().endswith("\u2714")})
        elif not opts:
            page["question"] = f"{page['question']} {r.strip()}".strip()
        elif re.fullmatch(r"\s*[\u276f\u203a>]?\s*(Next|Submit)", r):
            page["at"] = -1 if re.match(r"\s*[\u276f\u203a>]", r) else page["at"]
        else:
            opts[-1]["about"] = f"{opts[-1]['about']} {r.strip()}".strip()
    page["review"] = bool(page["options"]) and page["options"][0]["text"] == "Submit answers"
    return page if len(page["options"]) > 1 else None


def is_page(page, q):
    """That question is the one shown."""
    return bool(page) and not page["review"] and len(page["options"]) == len(q.get("options") or []) + 1 and (
        bare(page["question"]) == bare(q.get("question", "")) or
        all(bare(o["text"]) == bare(l.get("label", "")) for o, l in zip(page["options"], q["options"])))


def claude_question(name, rows):
    """Claude Code's question as it was asked (its hook keeps it: client.keep_question), while it's on the screen. One nobody kept
    is read from the screen, if it's the only one: of several only the tab shown is there."""
    page = claude_page(rows)
    if not page:
        return None
    qs = client.kept_question(name)
    if qs and (len(qs) > 1) == page["tabs"] and (page["review"] or any(is_page(page, q) for q in qs)):
        return as_question(qs, claude=True)
    if page["tabs"]:
        return None
    return as_question([{"question": page["question"], "header": ASK_HEAD.sub("", next(r for r in reversed(rows) if ASK_HEAD.match(r))).strip(),
                         "multiSelect": page["many"], "options": [{"label": o["text"], "description": o["about"]} for o in page["options"][:-1]]}], claude=True)


def answer_claude(name, question, each):
    """Your answers pressed into it, what it shows read after every key. None, or why not (nothing is sent then: it still asks)."""
    qs, scr = question["questions"], Screen(name)
    page = lambda: claude_page([r.rstrip() for r in scr.rows()])
    failed = "It didn't take the answer: open its screen (Ctrl+T)"
    if not scr.until(page, 4):
        return "It isn't asking any more"
    if asked(name) != question:
        return "It asks something else now"

    def move(key, there, most):
        for _ in range(most):
            now = page()
            if not now or there(now):
                return now
            scr.press(key)
            scr.until(lambda: page() != now, 0.6)
        now = page()
        return now if now and there(now) else None

    def press(key, there):
        """The key, again if nothing came of it: a page just drawn takes none for a moment."""
        time.sleep(0.1)
        shown = (page() or {}).get("question")
        for _ in range(3):
            if there():
                return True
            if (page() or {}).get("question") != shown:   # (never into another question)
                return False
            scr.press(key)
            if scr.until(there, 1.5):
                return True
        return False

    own = lambda p: p["options"][-1]
    writing = lambda p: not p["review"] and p["at"] == len(p["options"]) - 1   # (numbers and arrows are written into it there)
    leave = lambda: move("Up", lambda p: not writing(p), 40)

    def write(words):
        for _ in range(60):   # (Ctrl+U clears a row of it at a time)
            now = page()
            if not now or not writing(now):
                return False
            if own(now)["text"].startswith("Type something"):
                break
            scr.press("C-e", "C-u")
            scr.until(lambda: page() != now, 0.4)
        scr.type(words)
        return scr.until(lambda: (p := page()) and bare(own(p)["text"] + own(p)["about"]) == bare(words), 4)

    if len(qs) > 1:   # from its first one, wherever you left it
        for _ in range(len(qs) + 1):
            if is_page(leave(), qs[0]):
                break
            was = page()
            press("Left", lambda: page() != was)
        else:
            return failed
    for q, e in zip(qs, each):
        if not scr.until(lambda: is_page(page(), q), 3) or not leave():
            return failed
        now, last = page(), len(q["options"])
        words = " ".join(lib.plain(e.get("own") or "").split())
        picked = [n for n, o in enumerate(q["options"]) if o.get("label") in e.get("picked", ())]
        if not words and not picked and (len(qs) == 1 or any(o["on"] for o in now["options"])):   # (it can't be passed over then)
            words = client.SKIPPED
        gone = lambda: not is_page(page(), q)
        if not words and not picked:
            done = press("Right", gone)
        elif now["many"]:
            for n in range(last + 1):
                want = n in picked or n == last and bool(words)
                if not (n == last and want) and not press(str(n + 1), lambda: (p := page()) and p["options"][n]["on"] == want):
                    return failed
            if words:
                if not move("Down", writing, last + 2) or not write(words):
                    return failed
                if not press("Enter", lambda: (p := page()) and own(p)["on"]):
                    return failed
            if not move("Down", lambda p: p["at"] == -1, last + 40):
                return failed
            done = press("Enter", gone)
        elif words:
            if not move("Down", writing, last + 2) or not write(words):   # (its number would send what's written there already)
                return failed
            done = press("Enter", gone)
        else:
            done = press(str(picked[0] + 1), gone)
        if not done:
            return failed
    if len(qs) > 1:
        if not scr.until(lambda: (p := page()) and p["review"], 3) or not move("Up", lambda p: p["at"] == 0, 3):
            return "It didn't take all the answers: open its screen (Ctrl+T)"
        press("Enter", lambda: not page())
    return None if scr.until(lambda: not page(), 4) else failed


def answer_question(name, question, given):
    """given: {"answers": {question: words}, "each": [{"picked", "own"}]}, one for each question."""
    return answer_claude(name, question, given["each"]) if question.get("claude") else answer_opencode(name, question, given)


# ---- opencode's two dialogs, at the foot of its screen behind a ┃ ------------------------------------
OC_CHOICES = ["Allow once", "Always allow", "Reject"]


def opencode_permission(rows):
    """Its choices stand side by side, so they're taken with the arrows and Enter (choose_opencode)."""
    foot = max((i for i, r in enumerate(rows) if re.search(r"┃\s+Allow once\s+Always allow\s+Reject", r)), default=None)
    if foot is None:
        return None
    top = max((i for i, r in enumerate(rows[:foot]) if "Permission required" in r), default=None)
    said = [r.strip().removeprefix("┃").rstrip() for r in rows[(foot - 14 if top is None else top + 1):foot]]
    said = [r.strip() for r in said if r.strip() and not r.strip().startswith(("This will always allow", "- "))]
    why = next((r[2:] for r in said if r.startswith("→ ")), "")
    shown = "\n".join(r.removeprefix("$ ") for r in said if not r.startswith("→ "))
    return {"title": "Permission required", "why": why, "shown": shown, "options": list(OC_CHOICES), "beside": True, "cut": top is None}


def opencode_at(name):
    """Which of a permission's choices is marked (by its colour only): 0…2, or None."""
    for r in reversed(lib.agents("capture-pane", "-p", "-e", "-t", f"={name}:")[1].splitlines()):
        backs, back, last = [], "", 0
        if "Allow once" not in r or "Reject" not in r:
            continue
        for m in re.finditer(r"\x1b\[([\d;]*)m|(" + "|".join(OC_CHOICES) + ")", r):
            if m[2]:
                backs.append(back)
            elif "48;2;" in m[1]:
                back = m[1].split("48;2;")[1]
        alone = [i for i, b in enumerate(backs) if backs.count(b) == 1]
        return alone[0] if len(backs) == 3 and len(alone) == 1 else None
    return None


def choose_opencode(name, question, n):
    scr = Screen(name)
    asks = lambda: opencode_permission([r.rstrip() for r in scr.rows()])
    def same(on):   # (on "Always allow" it says what that allows instead of what it asks)
        now = asks()
        return now and (on == 1 or (now["shown"], now["why"]) == (question["shown"], question["why"]))
    for _ in range(12):
        on = opencode_at(name)
        if not same(on):
            return None if not asks() else "It asks something else now"
        if on is None:
            time.sleep(0.15)
        elif on == n - 1:
            scr.press("Enter")
            if scr.until(lambda: not same(opencode_at(name)), 1.5):
                return None
        else:
            scr.press("Right" if on < n - 1 else "Left")
            scr.until(lambda: opencode_at(name) != on, 0.8)
    return "It didn't take the answer: open its screen (Ctrl+T)"


def opencode_question(name, rows):
    """Its question as its own database has it: {"title", "questions": as Claude Code's…}, while its first one is on the screen."""
    if not any(re.search(r"↑↓ select\s+enter (submit|confirm|toggle)\s+esc dismiss", r) for r in rows[-8:]):
        return None
    import json, sqlite3
    sid = (lib.load_state().get("sessions", {}).get(name) or {}).get("id")
    try:
        db = sqlite3.connect(f"file:{lib.HOME}/.local/share/opencode/opencode.db?mode=ro", uri=True, timeout=0.5)
        got = db.execute("SELECT data FROM session_part WHERE session_id = ? AND type = 'tool' ORDER BY time_created DESC LIMIT 6", (sid,)).fetchall()
        db.close()
    except sqlite3.Error:
        return None
    for (data,) in got:
        d = json.loads(data)
        st = d.get("state") or {}
        qs = (st.get("input") or {}).get("questions")
        if d.get("name") == "question" and st.get("status") in ("pending", "running") and isinstance(qs, list) and qs:
            qs = [{"question": q.get("question", ""), "header": q.get("header", ""), "multiSelect": bool(q.get("multiple")),
                   "options": [{"label": o.get("label", ""), "description": o.get("description", "")} for o in q.get("options") or []]} for q in qs]
            if on_screen(rows, qs[0]["question"]) and all(0 < len(q["options"]) < 9 for q in qs):
                return {"title": qs[0]["question"], "why": "", "shown": "", "options": [], "questions": qs}
    return None


def on_screen(rows, text):
    bare = lambda x: re.sub(r"[\s┃]+", "", x)
    return bare(text) in bare("".join(rows))


def answer_opencode(name, question, given):
    """Your answers pressed into it, each question looked at first. None, or why not. given: answer_question's."""
    if asked(name) != question:
        return "It asks something else now"
    scr, qs = Screen(name), question["questions"]
    for q, e in zip(qs, given["each"]):
        if not scr.until(lambda: on_screen(scr.rows(), q["question"]) and any("esc dismiss" in r for r in scr.rows()), 3):
            return "Its question isn't on its screen: open it (Ctrl+T)"
        labels, picked, own = [o["label"] for o in q["options"]], list(e["picked"]), e["own"].strip()
        if not picked and not own and len(qs) == 1 and not q["multiSelect"]:   # skipped: it can pass over one of several, not the only one
            own = client.SKIPPED
        for label in picked:
            scr.press("-l", str(labels.index(label) + 1))
            time.sleep(0.25)
        if own:
            scr.press("-l", str(len(labels) + 1))
            if not scr.until(lambda: any("esc close" in r for r in scr.rows()), 2):
                return "It didn't take your words: open its screen (Ctrl+T)"
            scr.type(" ".join(lib.plain(own).split()))
            time.sleep(0.3)
            scr.press("Enter")
            scr.until(lambda: not any("esc close" in r for r in scr.rows()), 2)
        if q["multiSelect"] or not (picked or own):
            scr.press("Tab")
            time.sleep(0.25)
    if len(qs) > 1 or qs[0]["multiSelect"]:   # its last page: what you said, and Enter
        last = lambda: any(re.search(r"enter submit\s+esc dismiss", r) and "select" not in r for r in scr.rows())
        if not scr.until(last, 3):
            return "It didn't take all the answers: open its screen (Ctrl+T)"
        scr.press("Enter")
    return None if scr.until(lambda: not lib.shows_dialog(name), 3) else "It didn't take the answer: open its screen (Ctrl+T)"


def limited(rows):
    """Claude Code out of usage: {"limit": it goes on by itself then, "when": as it says it, "title", "options": []}, from its line under
    the box."""
    end = [r.strip() for r in rows if r.strip()][-6:]
    at = next((i for i, r in enumerate(end) if re.search(r"usage limit reached", r, re.I)), None)
    if at is None:
        return None
    resets = re.search(r"resets? (?:at )?([^\u00b7]+)", end[at])
    on = next((m for r in end[at:] if (m := re.search(r"continuing (?:automatically|shortly)(?: at ([^\u00b7]+))?", r, re.I))), None)
    when = (on and on[1] or resets and resets[1] or "").strip()
    return {"limit": bool(on), "when": when, "title": "Usage limit reached", "shown": "", "options": []}


def left_until(when, now=None):
    """"1 h 38 min" until a time of day ("12:20am", "3pm"); "" for a time said any other way (a date with it), or one just past."""
    m = re.fullmatch(r"(\d{1,2})(?::(\d\d))?\s*([ap])m", when.strip(), re.I)
    if not m:
        return ""
    now = time.localtime(now)
    left = (int(m[1]) % 12 + 12 * (m[3].lower() == "p")) * 60 + int(m[2] or 0) - now.tm_hour * 60 - now.tm_min
    left %= 1440
    if not left or left > 1430:   # (the reset has come: not tomorrow's)
        return ""
    return " ".join(x for x in (f"{left // 60} h" if left >= 60 else "", f"{left % 60} min" if left % 60 else "") if x)


def listed(rows):
    """(the question, the option the pointer is on) of a list on the screen, one to be chosen with the arrows and Enter; None: none
    that can surely be read. "facts": its "name   value" lines; "about": a line under each option; "own": those that want words next."""
    at = max((i for i, r in enumerate(rows) if re.match(r"\s*[\u276f\u203a>]\s+\S", r)), default=None)
    if at is None or not any(FOOT.search(r) for r in rows[at + 1:]):
        return None
    left = re.match(r"\s*[\u276f\u203a>]\s+", rows[at]).end()   # where the options' words begin
    numbered = bool(re.match(r"\d+\. ", rows[at][left:]))
    mine = lambda r: len(r) > left and not r[:left].strip() and not r[left].isspace() and not FOOT.search(r) and bool(re.match(r"\d+\. ", r[left:])) == numbered
    under = lambda r: len(r) > left and not r[:left + 1].strip() and not FOOT.search(r)
    first = last = at
    while first and (mine(rows[first - 1]) or under(rows[first - 1])):
        first -= 1
    if numbered and not rows[first][left:].startswith("1. "):   # (options that wrap to the screen's edge, agy's)
        first = max((i for i in range(at) if rows[i][left:].startswith("1. ") and not rows[i][:left].strip()), default=first)
    while first < at and not mine(rows[first]):   # (what's over the first option isn't one's)
        first += 1
    options, about = [], []
    for i in range(first, len(rows)):
        r = rows[i]
        if i == at or mine(r):
            options.append(r[left:].strip())
            about.append("")
        elif under(r) and options:
            about[-1] = f"{about[-1]} {r.strip()}".strip()
        elif numbered and r.strip() and options and not RULE.match(r) and not FOOT.search(r) and (
                any(re.match(rf"\s*(?:[\u276f\u203a>]\s+)?{len(options) + 1}\. ", x) for x in rows[i + 1:i + 5])):
            options[-1] += " " + r.strip()   # (the rest of one that wrapped to the edge)
        elif not (numbered and (not r.strip() or RULE.match(r)) and any(re.match(rf"\s*{len(options) + 1}\. ", x) for x in rows[i + 1:i + 3])):
            break   # (a numbered one may go on after a line or a gap)
        last = i
    above = rows[:first]
    edge = max((i for i, r in enumerate(above) if RULE.match(r)), default=-1)
    if edge == first - 1 or len(options) < 2 or any(TICK.match(re.sub(r"^\d+\. ", "", o)) for o in options):
        return None   # (right under a line: the box you write in, not a list)
    head = [r.strip() for r in above[max(edge + 1, first - 24):]]
    while head and (not head[0] or TICK.match(head[0])):   # (a question's name in a word or two)
        head.pop(0)
    if not head or head[0].startswith("\u2190"):   # (several questions: its tabs)
        return None
    if numbered:
        if [re.match(r"\d+", o)[0] for o in options] != [str(n) for n in range(1, len(options) + 1)]:
            return None
        options = [re.sub(r"^\d+\. (?:\u2713 )?", "", o) for o in options]
    codex = max((i for i, h in enumerate(head) if re.match(r"Would you like to .*\?$", h)), default=None)
    if codex is not None:   # Codex's permission: its question, "Reason: …", then the command or the file
        why, shown = [], []
        for h in head[codex + 1:]:
            if h.startswith("Reason:"):
                why.append(h[7:].strip())
            elif h.startswith("$ ") or shown:
                shown.append(h.removeprefix("$ ") if not shown else h)
            elif why and h:   # (a reason that wrapped)
                why.append(h)
        options = [re.sub(r"\s*\((?:[a-z]|esc)\)$", "", f"{o} {a}".strip()) for o, a in zip(options, about)]
        return {"title": head[codex], "why": " ".join(why), "shown": "\n".join(shown).strip(), "facts": {}, "options": options,
                "about": [""] * len(options), "own": [False] * len(options)}, sum(i == at or mine(rows[i]) for i in range(first, at))
    agy = next((i for i, h in enumerate(head) if h.startswith("Requesting permission for:")), None)
    if agy is not None and head[-1].endswith("?"):   # "Run this command?", what it is over it
        return {"title": head[-1], "why": "", "shown": "\n".join(h for h in head[agy + 1:-1] if h), "facts": {}, "options": options,
                "about": about, "own": [False] * len(options)}, sum(i == at or mine(rows[i]) for i in range(first, at))
    for i, o in enumerate(options):   # (what's said about one, beside it: "Start a new conversation  Claude can look …")
        said = re.split(r"\s{2,}", o, maxsplit=1)
        if len(said) > 1:
            options[i], about[i] = said[0], f"{said[1]} {about[i]}".strip()
    head = [h.strip() for h in unbarred(head)] if any(ASK_HEAD.match(h) for h in head) else head
    if len(head) > 1 and ASK_HEAD.match(head[0]):   # (Claude Code's tabs, over its question)
        head.pop(0)
    head[0] = re.sub(r"^Question 1/1: ", "", head[0])   # (agy's)
    facts = {m[1]: m[2] for h in head[1:] if (m := re.match(r"(\S(?:.{0,22}\S)?)\s{2,}(\S.*)$", h))}
    said = "\n".join("" if re.match(r"\S(?:.{0,22}\S)?\s{2,}\S", h) else h for h in head[1:])
    why = "\n".join(" ".join(part.split()) for part in re.split(r"\n\s*\n", said) if part.strip()).removesuffix(" Learn more")
    on = sum(i == at or mine(rows[i]) for i in range(first, at))
    return {"title": head[0], "why": why, "shown": "", "facts": facts, "options": options, "about": about,
            "own": [bool(OWN_WORDS.match(o)) for o in options]}, on


def permission(rows):
    """Claude Code's numbered permission."""
    at = max((i for i, r in enumerate(rows) if r.strip().startswith("Do you want to ")), default=None)
    if at is None or not any("esc to cancel" in r.lower() for r in rows[at:]):
        return None
    options = []
    for r in rows[at + 1:]:
        m = re.match(r"\s*(?:❯\s*)?(\d)\. (.+)", r)
        if m and int(m[1]) == len(options) + 1:
            options.append(m[2].strip())
        elif options and re.match(r"\s{4,}\S", r) and "esc to cancel" not in r.lower():   # (one that wrapped)
            options[-1] += " " + r.strip()
        elif options:
            break
    edge = max((i for i, r in enumerate(rows[:at]) if re.match(r"\s*[╌─]{8,}", r)), default=-1)
    why = " ".join(r.strip() for r in rows[edge + 1:at] if r.strip()) if edge >= 0 else ""
    shown = "\n".join(r.strip()[1:].removeprefix(" ") for r in rows[:at] if r.strip().startswith("│"))
    if not shown and edge >= 0:   # (a short one has no bar at its left: all between its two lines)
        top = max((i for i, r in enumerate(rows[:edge]) if re.match(r"\s*[╌─]{8,}", r)), default=edge)
        shown = "\n".join(r.strip() for r in rows[top + 1:edge] if r.strip())
    return {"why": why, "title": rows[at].strip(), "shown": shown, "options": options,
            "cut": any(re.search(r"\d+ more lines", r) for r in rows[at:])} if len(options) > 1 else None


def stop_waiting(name):
    """Claude Code doesn't go on by itself when its usage limit resets, or a panel of an agent's closed: its own Esc for that. None, or why not."""
    if (asked(name) or {}).get("panel"):
        return close_panel(name)
    scr = Screen(name)
    waits = lambda: (limited([r.rstrip() for r in scr.rows()]) or {}).get("limit")
    if not waits():
        return "It isn't waiting any more"
    scr.press("Escape")
    return None if scr.until(lambda: not waits(), 2) else "It still goes on by itself: open its screen (Ctrl+T)"


def plan_asked(name):
    """Claude Code's plan waiting on its own screen: that list (listed), or None."""
    on = asked(name)
    return on if is_plan(on) else None


def is_plan(on):
    return bool(on) and on["title"] == "Would you like to proceed?" and any(o.startswith("Tell Claude") for o in on["options"])


def start_plan(name, mode):
    """Its plan approved there, going on in that mode (its hook's words for it: auto, acceptEdits, default). None, or why not."""
    on, says = plan_asked(name), {"auto": r"auto mode", "acceptEdits": r"(auto-)?accept edits", "default": r"manually approve"}
    if not on:
        return "That plan isn't waiting any more"
    find = lambda m: next((n for n, o in enumerate(on["options"], 1) if o.startswith("Yes") and re.search(says[m], o, re.I)), None)
    n = find(mode)
    if n or not find("default"):
        return choose(name, on, n) if n else "It doesn't offer that: open its screen (Ctrl+T)"
    why = choose(name, on, find("default"))   # (a mode it doesn't offer there: put in it once it has begun)
    if why:
        return why
    Screen(name).until(lambda: mode_now(name, "claude") not in ("", "plan"), 3)
    set_mode(name, mode)
    return None


def stop_plan(name):
    """It stops there, still planning, and takes a message (what to change). None, or why not."""
    scr = Screen(name)
    if not plan_asked(name):
        return "That plan isn't waiting any more"
    scr.press("Escape")
    return None if scr.until(lambda: not lib.shows_dialog(name) and scr.box_empty(), 8) else "Its own screen isn't ready for a message (Ctrl+T shows it)"


def next_asked(name, was):
    """What it asks right after was got its answer (going on on another account asks two things in a row), or None: its box is
    back, or nothing came. A permission is mostly followed by work: hardly waited for."""
    scr, end = Screen(name), time.time() + (1.2 if "about" in was else 0.3)
    while time.time() < end:
        now = asked(name)
        if now and now != was:
            time.sleep(0.05)
            if asked(name) == now:   # (all of it drawn)
                return now
        elif not now and scr.box_empty():
            return None
        else:
            time.sleep(0.05)
    return None


def choose(name, question, n):
    """Its nth option, if it still asks exactly that. None, or why not."""
    if question.get("beside"):
        return choose_opencode(name, question, n)
    if asked(name) != question:
        return "It asks something else now"
    scr = Screen(name)
    if "about" in question:   # a list: the pointer onto it, looked at after every key, then Enter
        now = lambda: choices([r.rstrip() for r in scr.rows()]) or (None, None)
        for _ in range(3 * len(question["options"])):
            q, on = now()
            if q != question:
                return "It asks something else now"
            if on == n - 1:
                time.sleep(0.1)
                if now() != (q, on):
                    continue
                scr.press("Enter")
                ticked = lambda: any(re.match(rf"\s*[\u276f\u203a>]\s+{n}\. \u2713 ", r) for r in scr.rows())
                if scr.until(lambda: now()[0] != question or ticked(), 3) and now()[0] == question:   # (agy: ticked first, then sent)
                    scr.press("Enter")
                return None if scr.until(lambda: now()[0] != question, 3) else "It didn't take the answer: open its screen (Ctrl+T)"
            scr.press("Down" if on < n - 1 else "Up")
            scr.until(lambda: now()[1] != on, 0.6)
        return "It didn't take the answer: open its screen (Ctrl+T)"
    for again in range(4):   # (it takes no keys in its first moment)
        if asked(name) == question:
            scr.press("-l", str(n))
            if not scr.until(lambda: asked(name) != question, 2.5):
                continue
        # one pressed again while it was only slow lands in its box, and it asks nothing more while something is written there
        extra = again and scr.until(lambda: next((k for k in range(1, again + 1) if scr.box_is(str(n) * k)), 0), 1)
        if extra:
            scr.press("-N", str(extra), "BSpace")
        return None
    return "It didn't take the answer: open its screen (Ctrl+T)"
