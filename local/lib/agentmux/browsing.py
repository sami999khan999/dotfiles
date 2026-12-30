"""browsing.py — what an agent does in our two browsers, in words: `browser` (its own, in the background: browser-mcp)
and `my-chrome` (yours). Every reader of a conversation passes what it read through Pages.mark(): a call of theirs gets
"web", which the chat's browser card draws:

  {"who": "browser" | "my-chrome", "why": what for (my-chrome's agents say it), "page": [title, address],
   "steps": [{"kind", "now": "Clicking", "did": "Clicked", "what", "error"?: what went wrong, "skipped"?: not reached}],
   "shots": [the files of the pictures it took]}

An element is named by a ref ("1_26", "a5") that only the page's last text explains, so what was read is remembered."""
import json, re

BROWSER, CHROME = "browser", "my-chrome"
NAME = re.compile(r"^(?:mcp__|mcp_)?(browser|my-chrome)(?:__|_|\.)([a-z]\w*)$", re.I)   # (mcp__x__y, x.y, X_y: each agent its own way)
OURS = {CHROME: {"open", "read", "act", "look", "tabs"},
        BROWSER: {"batch", "click", "close_page", "drag", "emulate", "evaluate_script", "fill", "fill_form", "get_console_message",
                  "get_network_request", "handle_dialog", "hover", "list_console_messages", "list_network_requests", "list_pages",
                  "navigate_page", "new_page", "press_key", "resize_page", "select_page", "take_screenshot", "take_snapshot",
                  "tool_help", "type_text", "upload_file", "wait_for"}}
ELEMENT = re.compile(r'^\s*(?:\[\d+ \w+\]\s*)?(?:uid=)?(\d+_\d+|[a-z]{1,2}\d+) (\w+)(?: "(.*?)"(?=\s|$))?', re.M)
ROOT = re.compile(r'(?:RootWebArea|^\s*a0 page)(?: "(.*?)")? url="([^"\n]*)"', re.M)
LISTED = re.compile(r"^(?:\[\d+ \w+\]\s*)?(\d+): (.*?)(?: ?\((\S+?)\))?(?: isolatedContext=\S+)?( \[selected\])?(?: isolatedContext=\S+)?$", re.M)
TAB = re.compile(r'^\d+ \(current\) "(.*?)" (\S+)$', re.M)
SHOT = re.compile(r"\[Image: source: ([^\]\n]+)\]")
STEP = re.compile(r"^\[(\d+) \w+\]", re.M)
SECRET = re.compile(r"passw|passcode|secret|\bpin\b|\bcvc|\bcvv|card number|one-time|\botp\b|token", re.I)
SCRIPTED = re.compile(r"""\btools(?:\.|\[["'])(browser|my[-_]?chrome)(?:["']\])?\.(\w+)\(""", re.I)   # opencode: a script that calls them
LOOKUP = re.compile(r"""\bsearch\(\{[^)]*namespace["']?:\s*["'](browser|my[-_]?chrome)["']""", re.I)
TOKEN = re.compile(r"""("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*'|`(?:[^`\\]|\\.)*`)|([A-Za-z_$][\w$.]*)(\s*:)?|(-?\d+(?:\.\d+)?)|,(\s*[}\]])|(\s+|.)""", re.S)
HTTP = re.compile(r"^https?://")


def which(name):
    """(which browser, its tool), or None for any other tool."""
    m = NAME.match(name or "")
    who, tool = (m[1].lower(), m[2]) if m else ("", "")
    return (who, tool) if m and (tool in OURS[who] or name.startswith("mcp__")) else None


def literal(text):
    """The first argument of a call in JavaScript (from its opening bracket on) as a value: {} when it isn't written out."""
    out, depth = [], 0
    for m in TOKEN.finditer(text):
        string, name, colon, number, comma, other = m.groups()
        if string:
            body = string[1:-1] if string[0] != '"' else None
            out.append(string if body is None else json.dumps(re.sub(r"\\(['`])", r"\1", body).replace("\\n", "\n")))
        elif name:
            out.append(json.dumps(name) + ":" if colon else name if name in ("true", "false", "null") else "null")
        elif number or comma:
            out.append(number or comma)
        else:
            out.append(other)
        for c in (comma or other or "").strip():
            depth += (c in "{[") - (c in "}]")
        if not depth:
            break
    try:
        v = json.loads("".join(out), strict=False)
    except ValueError:
        return {}
    return v if isinstance(v, dict) else {}


def scripted(item):
    """opencode's Execute: (browser, "batch", its calls) for the first browser its script uses, or None."""
    code = (item.get("input") or {}).get("code") if item.get("name") == "Execute" and isinstance(item.get("input"), dict) else None
    if not isinstance(code, str):
        return None
    whose = lambda w: BROWSER if w.lower() == BROWSER else CHROME
    found = [(whose(m[1]), m[2], literal(code[m.end():])) for m in SCRIPTED.finditer(code)]
    if found:
        calls = []
        for w, t, a in found:
            if w == found[0][0]:
                calls += [c for c in a.get("calls") or [] if isinstance(c, dict)] if t == "batch" else [{"tool": t, "args": a}]
        return found[0][0], "batch", {"calls": calls}
    m = LOOKUP.search(code)
    return (whose(m[1]), "tool_help", {}) if m else None


def words_in(result):
    """Every text in an answer that's JSON (a script's), one after the other; any other as it is."""
    try:
        v = json.loads(result) if result.lstrip()[:1] in ("{", "[") else None
    except ValueError:
        return result
    if v is None:
        return result
    out, left = [], [v]
    while left:
        x = left.pop()
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, (dict, list)):
            left += reversed(list(x.values() if isinstance(x, dict) else x))
    return "\n".join(out)


def short(url):
    """An address as you'd say it: without https:// and what follows a "?"."""
    return re.sub(r"^https?://(?:www\.)?", "", str(url or "")).split("?")[0].split("#")[0].rstrip("/")[:80]


def quote(text, most=60):
    text = " ".join(str(text).split())
    return f"\u201c{text[:most]}{'\u2026' if len(text) > most else ''}\u201d"


def step(kind, now, did, what="", **more):
    return {"kind": kind, "now": now, "did": did, "what": what, **more}


class Pages:
    """One conversation's browsers: what's open in each, and the names on the page."""

    def __init__(self):
        self.count = {}   # who -> how many pages its newest list of them had, without empty ones
        self.names, self.open, self.at, self.told = {}, {}, {}, {}   # (who, ref) -> name; (who, page id) -> [title, address];
        # who -> the page it's on; our item's id -> its "web"

    def mark(self, ops):
        for _op, item in ops:
            if item.get("kind") == "tool":
                it = which(item.get("name")) or scripted(item)
                if it:
                    self.note(item, *it)
        return ops

    def note(self, item, who, tool, given=None):
        script = given is not None
        given = given if script else item.get("input") if isinstance(item.get("input"), dict) else {}
        web = self.told.get(item["id"])
        if web is None or web["given"] != given:   # (opencode's comes in while it's being written)
            web = self.told[item["id"]] = {"given": given, "who": who, "why": str(given.get("why") or "").strip(), "shots": [],
                                           "steps": self.steps(who, tool, given), "page": self.at.get(who) or ["", ""], "read": None}
            given_id = given.get("pageId", given.get("tab"))
            if (who, str(given_id)) in self.open:
                web["page"] = self.open[who, str(given_id)]
            if HTTP.match(str(given.get("url") or "")):
                web["page"] = ["", given["url"]]
        result = item.get("result")
        if isinstance(result, str) and web["read"] != (result, bool(item.get("error"))):
            web["read"] = (result, bool(item.get("error")))
            self.answered(web, tool, given, words_in(result) if script else result, bool(item.get("error")))
        item["web"] = {k: v for k, v in web.items() if k not in ("given", "read")}

    # ---- what it was asked to do ----
    def called(self, who, ref):
        return self.names.get((who, str(ref)), "")

    def steps(self, who, tool, a):
        out = self.act(a) if tool == "act" else \
            [s for c in a.get("calls") or [] if isinstance(c, dict)
             for s in (self.act if c.get("tool") == "act" else lambda a, c=c: self.one(who, str(c.get("tool")), a))(
                 c.get("args") if isinstance(c.get("args"), dict) else {})] if tool == "batch" else \
            self.one(who, tool, a)
        return out or [step("other", "Using the page", "Used the page")]

    def one(self, who, tool, a):
        """One call's step (a form's: one a field, told apart in a batch by "more")."""
        ref = a.get("uid") or a.get("ref")
        url = str(a.get("url") or "")
        if tool in ("open", "navigate_page", "new_page"):
            way = a.get("go") or a.get("type")
            if way == "reload":
                return [step("go", "Loading it again", "Loaded it again")]
            if way in ("back", "forward"):
                return [step("go", f"Going {way}", f"Went {way}")]
            return [step("go", "Opening", "Opened", short(url) or "a page")]
        if tool in ("read", "take_snapshot"):
            return [step("read", "Looking for", "Looked for", quote(a["find"])) if a.get("find") else step("read", "Reading the page", "Read the page")]
        if tool in ("look", "take_screenshot"):
            return [step("look", "Taking a picture", "Took a picture", *(("",) if not ref else ()), **({"of": str(ref)} if ref else {}))]
        if tool == "click":
            twice = a.get("dblClick")
            return [step("click", "Double-clicking" if twice else "Clicking", "Double-clicked" if twice else "Clicked", "", of=str(ref))]
        if tool == "hover":
            return [step("click", "Pointing at", "Pointed at", "", of=str(ref))]
        if tool == "drag":
            return [step("click", "Dragging", "Dragged", "", of=str(a.get("from_uid")))]
        if tool == "fill":
            return [step("type", "Typing", "Typed", quote(a.get("value", "")), into=str(ref))]
        if tool == "fill_form":
            return [step("type", "Typing", "Typed", quote(e.get("value", "")), into=str(e.get("uid")), more=n > 0)
                    for n, e in enumerate(a.get("elements") or []) if isinstance(e, dict)]
        if tool == "type_text":
            return [step("type", "Typing", "Typed", quote(a.get("text", "")))]
        if tool == "press_key":
            return [step("type", "Pressing", "Pressed", str(a.get("key", ""))[:40])]
        if tool == "wait_for":
            words = a.get("text")
            words = words if isinstance(words, list) else [words] if words else []
            return [step("wait", "Waiting for", "Waited for", " or ".join(quote(w, 30) for w in words[:2]) + (" \u2026" if len(words) > 2 else "")) if words
                    else step("wait", "Waiting", "Waited")]
        if tool == "evaluate_script":
            return [step("script", "Running a script on the page", "Ran a script on the page")]
        if tool == "resize_page":
            return [step("size", "Changing its size to", "Changed its size to", f"{a.get('width')} \u00d7 {a.get('height')}")]
        if tool == "emulate":
            size = re.match(r"(\d+)x(\d+)", str(a.get("viewport") or ""))
            phone = "mobile" in str(a.get("viewport") or "")
            if size:
                return [step("size", "Showing it as on a", "Showed it as on a", f"{'phone' if phone else 'screen of'} {size[1]} \u00d7 {size[2]}")]
            if a.get("colorScheme"):
                return [step("size", "Switching it to", "Switched it to", f"{a['colorScheme']} mode")]
            return [step("size", "Changing how it's shown", "Changed how it's shown")]
        if tool == "tabs" and a.get("close") or tool == "close_page":
            return [step("tabs", "Closing a page", "Closed a page")]
        if tool in ("tabs", "list_pages", "select_page"):
            return [step("tabs", "Switching to another page", "Switched to another page") if tool == "select_page" else
                    step("tabs", "Asking which tab you're on", "Asked which tab you're on") if a.get("ask") else
                    step("tabs", "Looking at the open pages", "Looked at the open pages")]
        if tool == "handle_dialog":
            yes = a.get("action") == "accept"
            return [step("click", "Accepting a dialog" if yes else "Dismissing a dialog", "Accepted a dialog" if yes else "Dismissed a dialog")]
        if tool in ("list_console_messages", "get_console_message"):
            return [step("script", "Reading its console", "Read its console")]
        if tool in ("list_network_requests", "get_network_request"):
            return [step("script", "Looking at what it loads", "Looked at what it loads")]
        if tool == "upload_file":
            return [step("type", "Giving it", "Gave it", str(a.get("filePath") or "a file").rpartition("/")[2], into=str(ref))]
        if tool == "tool_help":
            return [step("other", "Looking up a tool", "Looked up a tool")]
        words = tool.replace("_", " ")
        return [step("other", "Using", "Used", words)]

    def act(self, a):
        """my-chrome's steps, each a verb and what it's done to."""
        out = []
        for s in a.get("steps") or []:
            if not isinstance(s, dict):
                continue
            ref = s.get("ref")
            if "click" in s:
                spot = not isinstance(s["click"], str)
                now, did = ("Double-clicking", "Double-clicked") if s.get("double") else ("Right-clicking", "Right-clicked") if s.get("right") else ("Clicking", "Clicked")
                out.append(step("click", now, did, "on the page" if spot else "", **({} if spot else {"of": s["click"]})))
            elif "type" in s:
                out.append(step("type", "Typing", "Typed", quote(s["type"]), into=str(ref or "")))
            elif "key" in s:
                out.append(step("type", "Pressing", "Pressed", str(s["key"])[:40]))
            elif "select" in s:
                out.append(step("click", "Choosing", "Chose", quote(s["select"]), into=str(ref or "")))
            elif "scroll" in s:
                out.append(step("click", "Scrolling", "Scrolled", ""))
            elif "hover" in s:
                out.append(step("click", "Pointing at", "Pointed at", "", of=str(s["hover"])))
            elif "drag" in s:
                out.append(step("click", "Dragging", "Dragged", "", of=str(s["drag"])))
            elif "wait" in s:
                out.append(step("wait", "Waiting for", "Waited for", quote(s["wait"], 30)))
            elif "upload" in s:
                out.append(step("type", "Giving it", "Gave it", str(s["upload"]).rpartition("/")[2], into=str(ref or "")))
            elif "dialog" in s:
                yes = s["dialog"] == "accept"
                out.append(step("click", "Accepting a dialog" if yes else "Dismissing a dialog", "Accepted a dialog" if yes else "Dismissed a dialog"))
        for s in out:
            self.name(CHROME, s)
        return out

    def name(self, who, s, last=False):
        """The refs in a step become names, once the page has told them (last: it won't any more)."""
        if "of" in s:
            called = self.called(who, s["of"])
            if called or last:
                s.pop("of")
                s["what"] = called if s["kind"] != "look" else f"of {called}" if called else ""
                s["what"] = s["what"] or ("something on the page" if s["kind"] != "look" else "")
        if "into" in s:
            called = self.called(who, s["into"])
            if called or last:
                s.pop("into")
                if SECRET.search(called):   # (never what you'd not want read over your shoulder)
                    s["what"] = "a password" if "pass" in called.lower() else "something secret"
                s["what"] += f" into {called}" if called and s["did"] in ("Typed", "Gave it") else f" in {called}" if called else ""

    # ---- what came of it ----
    def answered(self, web, tool, given, result, error):
        who = web["who"]
        for s in web["steps"]:   # (by the names the page had when it was asked)
            self.name(who, s)
        self.read(who, result, given)
        for s in web["steps"]:
            self.name(who, s, last=True)
        page = self.at.get(who)
        if page and page[1] and not (error and web["page"][1]):
            web["page"] = page
        web["shots"] = SHOT.findall(result)
        saved = [c.get("args") or {} for c in given.get("calls") or [] if isinstance(c, dict)] if tool == "batch" else [given]
        web["shots"] += [] if error else [a["filePath"] for a in saved if isinstance(a, dict) and re.search(r"\.(png|jpe?g|webp)$", str(a.get("filePath") or ""), re.I)]
        for s in web["steps"]:
            s.pop("error", None)
            s.pop("skipped", None)
        if error:
            at = 0
            if tool == "batch":   # it stops at the first that fails
                reached = [int(n) for n in STEP.findall(result)]
                starts = [n for n, s in enumerate(web["steps"]) if not s.get("more")]
                at = starts[min(max(reached or [1]), len(starts)) - 1] if starts else 0
                result = result[[m.start() for m in STEP.finditer(result)][-1]:] if reached else result
            elif tool == "act":
                which_ = re.match(r"Step (\d+) of \d+ failed: ", result)
                at = min(int(which_[1]), len(web["steps"])) - 1 if which_ else 0
            web["steps"][at]["error"] = re.sub(r"\b([a-z]{1,2}\d+): ", lambda m: f"{self.called(who, m[1]) or 'It'}: ", wrong(result))
            for s in web["steps"][at + 1:]:
                s["skipped"] = True

    def read(self, who, text, given):
        for ref, role, name in ELEMENT.findall(text):
            if role not in ("RootWebArea", "page"):
                self.names[who, ref] = " ".join(name.split())[:60] or {"textbox": "a text box", "combobox": "a box", "img": "an image", "image": "an image"}.get(
                    role, f"{'an' if role[0] in 'aeiou' else 'a'} {role}")
        now = None
        if "## Pages" in text or re.search(r"^\[\d+ \w+\]\s*\d+: ", text, re.M) or re.search(r"^\d+: .*\[selected\]$", text, re.M):
            listed = set()
            for m in LISTED.finditer(text):
                n, title, url, on = m.groups(default="")
                if m[0].startswith("["):   # (a batch: each answer that lists them begins anew)
                    listed.clear()
                if not title.startswith("about:") and not url.startswith("about:"):   # (the empty one it starts with)
                    listed.add(n)
                if not url and "://" in title or title.startswith("about:"):
                    title, url = "", title
                self.open[who, n] = [title, url]
                now = [title, url] if on else now
            self.count[who] = len(listed)
        for title, url in TAB.findall(text) + ROOT.findall(text):
            now = [title, url]
        if now:
            self.at[who] = now if HTTP.match(now[1]) else ["", ""]


def wrong(text):
    """What went wrong, in a line you can read."""
    text = re.sub(r"^\[\d+ \w+\]\s*", "", text.strip())
    text = re.sub(r"\AStep \d+ of \d+ failed: ", "", text.removeprefix("Task failed: "))
    line = next((l for l in text.split("\n") if re.search(r"Error:|Unable to|not |n't |no |timed out|timeout|too long", l, re.I)), text.split("\n")[0])
    line = re.sub(r"^(?:MCP error -?\d+: |Error: )+", "", line.strip())
    no = re.search(r"The user didn't allow (.+?)\.?$", line)
    if no:
        return f"You didn't allow {no[1]}"
    if line.startswith("The user said no to this"):
        return "You said no to this a moment ago"
    if re.search(r"\btook too long|timed out\. Increase", line):
        return "It took too long"
    refused = re.search(r"net::(ERR_\w+)(?: at (\S+))?", line)
    if refused:
        why = {"ERR_CONNECTION_REFUSED": "Nothing answers", "ERR_NAME_NOT_RESOLVED": "There's no such site", "ERR_INTERNET_DISCONNECTED": "No internet"}
        return f"{why.get(refused[1], 'It could not be opened')}{' at ' + short(refused[2]) if refused[2] else ''}"
    late = re.search(r"(?:timeout of|after waiting) (\d+) ?ms", line, re.I)
    if late:
        return f"It took longer than {int(late[1]) // 1000} seconds"
    return line[:160] or "It failed"
