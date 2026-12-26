"""agentmux: a thread's model and how hard it thinks (its effort level): which there are, and changing them the way
you would in its own window (models: agy's, opencode's and a terminal Codex's own lists). Claude Code and agy: /effort <level>. opencode: its /effort list. Codex: with your next
message (a thread of the app's, codexapp.py), or its /model menu (one in a terminal). Nothing is sent to a model.

Every function here waits for a screen: agentmuxd runs them off its main loop."""
import json, os, re, subprocess, time

import lib

ORDER = ["default", "none", "minimal", "low", "medium", "high", "xhigh", "max"]
CLAUDE = ["low", "medium", "high", "xhigh", "max"]   # Claude Code's /effort (2.1.358)
AGY_MODELS = f"{lib.CACHE}/agy-models.json"
CODEX_ROWS = {"minimal": "Minimal", "low": "Low", "medium": "Medium", "high": "High", "xhigh": "Extra high", "max": "Max"}


def ordered(levels):
    return sorted(dict.fromkeys(levels), key=lambda l: ORDER.index(l) if l in ORDER else len(ORDER))


class Screen:
    """A thread's terminal: read, and pressed a key at a time."""

    def __init__(self, name):
        self.name = name

    def rows(self):
        return lib.agents("capture-pane", "-p", "-J", "-t", f"={self.name}:")[1].splitlines()

    def press(self, *keys):
        lib.agents("send-keys", "-t", f"={self.name}:", *keys)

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
    if not model:   # nothing said yet: the newest of the family it's set to
        family = re.sub(r"\[.*", "", str(d.get("model") or ""))
        number = lambda m: [int(n) for n in re.findall(r"\d+", m)]
        model = max((m for m in per if family and family in m), key=number, default="")
    return (per.get(model) or {}).get("effortLevel") or d.get("effortLevel") or ""


def agy_now(name):
    """(model, level) from agy's last line, "auto · Gemini Helium · hi"."""
    rows = [r for r in Screen(name).rows() if r.strip()]
    m = re.search(r"(?:^|·|\s{3})\s*([A-Z][^·]*?) · (l|m|hi|xh)\w*\s*$", rows[-1]) if rows else None
    return (m[1].strip(), {"l": "low", "m": "medium", "hi": "high", "xh": "xhigh"}[m[2]]) if m else ("", "")


def agy_names(account):
    """What `agy models` names for that account, "Gemini Helium (High)": the ones its plan has (agy's own /model list shows the
    paid ones too). Asked once an hour; without an answer, what it said last."""
    try:
        kept = json.load(open(AGY_MODELS))
        kept = kept if isinstance(kept, dict) else {}
    except (OSError, ValueError):
        kept = {}
    at, names = kept.get(account) or (0, [])
    if names and time.time() - at < 3600:
        return names
    try:
        out = subprocess.run(["agy", "models"], capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
                             env={**os.environ, **lib.account_env("agy", account)}).stdout
    except (OSError, subprocess.SubprocessError):
        return names
    new = [n.strip() for n in re.findall(r"\t(.+)", out)]
    if new:
        os.makedirs(lib.CACHE, mode=0o700, exist_ok=True)
        with open(AGY_MODELS, "w") as f:
            json.dump({**kept, account: [time.time(), new]}, f)
    return new or names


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


# ---- a question on Claude Code's own screen (no hook waits for the answer any more: client.ASK_WAIT) -----
def asked(name):
    """The permission its screen asks for: {"why", "title", "shown": what it would do, as much as the screen has of it,
    "options", "cut": there's more above}, or None. Only its numbered permissions: anything else is answered on its screen."""
    rows = [r.rstrip() for r in Screen(name).rows()]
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


def choose(name, question, n):
    """Its nth option, if it still asks exactly that. None, or why not."""
    if asked(name) != question:
        return "It asks something else now"
    scr = Screen(name)
    for _ in range(4):   # (it takes no keys in its first moment)
        if asked(name) != question:
            return None
        scr.press("-l", str(n))
        if scr.until(lambda: asked(name) != question, 1.2):
            return None
    return "It didn't take the answer: open its screen (Ctrl+T)"
