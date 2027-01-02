"""browserslim.py — fewer tokens from the agents' browser (used by browsermcp.py, on the server's answers).

- tools(): the tool list agents load. The everyday tools, in fewer words; the rest (EXTRA) stay usable through
  `batch`, and `tool_help` shows how. A direct call of one still works.
- `batch`: several calls in one, in order, stopping at the first that fails: one round trip instead of five.
- shorten(): the answers, with what an agent doesn't need left out. A snapshot has its plain text joined, its
  nameless boxes and the links' addresses left out (`links` shows those), and is cut at LIMIT characters (a long article was 570,000; `find` and `from`
  reach the rest). After an action only what changed on the page since the last snapshot is sent. The network
  list leaves out the scripts, styles and images that loaded fine; the console's shows repeats once.
- LOOKS wait for what an action asked the network for (browsermcp.py settles that): the server itself only waits
  until the page is still for a moment, and an app is still while its data is on the way.
- `pageId` can be left out: the page used last.

What it remembers (the page, its last snapshot) lives as long as the server: reset() as one starts.
"""
import itertools
import json
import re
from collections import Counter

LIMIT = 20000          # characters of one text answer, ~6k tokens
URL = 60               # of a link's address

EXTRA = {
    "emulate": "network / CPU throttling, dark mode, geolocation, user agent, mobile viewport",
    "get_css_styles": "an element's CSS and where it comes from",
    "get_console_message": "one console message with its stack trace",
    "set_logpoints": "log from running code without editing it",
    "lighthouse_audit": "accessibility, SEO, best practices",
    "performance_start_trace": "record a performance trace",
    "performance_stop_trace": "end it",
    "performance_analyze_insight": "details of one finding of a trace",
    "take_heapsnapshot": "memory",
    "screencast_start": "record a video",
    "screencast_stop": "end it",
    "drag": "drag an element onto another",
    "upload_file": "through a file input",
    "select_page": "bring a page to the front",
    "install_extension": "load an unpacked Chrome extension; then open its chrome-extension:// pages",
    "reload_extension": "after a build",
    "trigger_extension_action": "click its toolbar button",
    "list_extensions": "their ids",
    "uninstall_extension": "remove one",
}
# the everyday tools: what they say, and the parameters worth an agent's reading (the others still work, and
# tool_help shows them). A parameter's words: None = its name says it
TOOLS = {
    "click": ("Click an element", {"uid": None, "dblClick": None, "includeSnapshot": "Also say what changed on the page"}),
    "close_page": ("Close a tab (not the last one)", {"pageId": None}),
    "evaluate_script": ("Run JavaScript in the page; returns JSON", {
        "function": "e.g. () => document.title, or (el) => el.innerText with args", "args": "Element uids",
        "filePath": "Save the result here instead"}),
    "fill": ("Type into a field, pick a <select> option, or set a checkbox (\"true\" / \"false\")", {
        "uid": None, "value": None, "includeSnapshot": None}),
    "fill_form": ("Fill several fields at once", {"elements": None, "includeSnapshot": None}),
    "get_network_request": ("A request's headers and bodies", {"reqid": None}),
    "handle_dialog": ("Answer an open alert / confirm / prompt", {"action": None, "promptText": None}),
    "hover": ("Hover over an element", {"uid": None, "includeSnapshot": None}),
    "list_console_messages": ("Console messages since the page loaded", {"types": None, "pageSize": None, "pageIdx": None}),
    "list_network_requests": ("Requests since the page loaded; scripts, styles, images and fonts that loaded fine are "
                              "only counted, unless asked for by type", {"resourceTypes": None, "pageSize": None, "pageIdx": None}),
    "list_pages": ("The open tabs. Every tool's pageId may be left out: the page used last", {}),
    "navigate_page": ("Go to a url, or back / forward / reload", {
        "type": None, "url": None, "ignoreCache": None, "timeout": "ms", "includeSnapshot": None}),
    "new_page": ("Open a url in a new tab", {
        "url": None, "isolatedContext": "A name: tabs with the same one share cookies, apart from the others",
        "timeout": "ms", "includeSnapshot": None}),
    "press_key": ("Press a key or combination, e.g. Enter, Control+A", {"key": None, "includeSnapshot": None}),
    "resize_page": ("Set the page's size", {"width": None, "height": None}),
    "take_screenshot": ("A picture of the page or one element. To read or click, take_snapshot is cheaper", {
        "uid": None, "fullPage": None, "format": None, "filePath": "Save it here instead"}),
    "take_snapshot": ("The page as text, a line per element: uid role \"name\". uids stay valid until the page is "
                      "left. A long page is cut: use find", {"filePath": "Save it here instead"}),
    "type_text": ("Type into the focused field", {"text": None, "submitKey": "Pressed after, e.g. Enter"}),
    "wait_for": ("Wait until one of these texts is on the page; says what changed", {
        "text": None, "visible": None, "timeout": "ms"}),
}
# what can change a page, and what shows it: the first of these after one of those waits for the page's requests
ACTS = {"click", "drag", "evaluate_script", "fill", "fill_form", "handle_dialog", "hover", "navigate_page", "new_page",
        "press_key", "type_text", "upload_file"}
LOOKS = {"take_snapshot", "take_screenshot"}
CONSOLE = ["error", "warn", "log", "info", "debug", "issue"]
SNAPSHOT = {
    "find": {"type": "string", "description": "Only the lines with this text (any case), with their parents"},
    "from": {"type": "integer", "description": "Go on from this line of a snapshot that was cut"},
    "links": {"type": "boolean", "description": "With the links' addresses"},
}


def text(words, error=False):
    return {"content": [{"type": "text", "text": words}], **({"isError": True} if error else {})}


# ---- the tool list ----------------------------------------------------------------------------------
def _schema(node):
    """A JSON schema without its boilerplate."""
    if isinstance(node, list):
        return [_schema(n) for n in node]
    if not isinstance(node, dict):
        return node
    return {k: _schema(v) for k, v in node.items()
            if k != "$schema" and not (k == "additionalProperties" and v is False)
            and not (k in ("minimum", "maximum") and isinstance(v, int) and abs(v) == 2 ** 53 - 1)}


def _short(tool):
    """An everyday tool in TOOLS' words; one it doesn't know (a newer server's) as it is, less the boilerplate."""
    schema = _schema(tool.get("inputSchema") or {"type": "object"})
    out = {"name": tool["name"], "description": tool.get("description", ""), "inputSchema": schema}
    if (tool.get("annotations") or {}).get("readOnlyHint"):
        out["annotations"] = {"readOnlyHint": True}
    schema["required"] = [k for k in schema.get("required") or [] if k != "pageId" or tool["name"] == "close_page"]
    if tool["name"] in TOOLS:
        out["description"], keep = TOOLS[tool["name"]]
        have = schema.get("properties") or {}
        if tool["name"] in ("navigate_page", "new_page"):
            have["includeSnapshot"] = {"type": "boolean"}
        props = {}
        for name in ["pageId", *keep]:
            if name in have:
                props[name] = _bare(have[name])
                if keep.get(name):
                    props[name]["description"] = keep[name]
        if tool["name"] == "list_console_messages" and "types" in props:
            props["types"]["items"] = {"enum": CONSOLE}
        if tool["name"] == "take_snapshot":
            props.update(SNAPSHOT)
        schema["properties"] = props
    if not schema["required"]:
        del schema["required"]
    return out


def _bare(node):
    """A parameter's schema without the words and defaults, all the way down."""
    if isinstance(node, list):
        return [_bare(n) for n in node]
    if not isinstance(node, dict):
        return node
    return {k: {n: _bare(p) for n, p in v.items()} if k == "properties" else _bare(v)
            for k, v in node.items() if k not in ("description", "default")}


def tools(everything):
    out = [_short(t) for t in everything if t["name"] not in EXTRA]
    extra = [t["name"] for t in everything if t["name"] in EXTRA]
    out.append({
        "name": "batch",
        "description": "Several calls in one, in order; stops at the first that fails. Use it whenever the next "
                       "steps are known, e.g. fill_form, click, wait_for",
        "inputSchema": {"type": "object", "required": ["calls"], "properties": {"calls": {
            "type": "array", "minItems": 1, "items": {"type": "object", "required": ["tool"], "properties": {
                "tool": {"type": "string"}, "args": {"type": "object"}}}}}},
    })
    if extra:
        out.append({
            "name": "tool_help",
            "description": "All the arguments of a tool. These are run with batch: "
                           + "; ".join(f"{n} ({EXTRA[n]})" for n in extra),
            "inputSchema": {"type": "object", "required": ["tools"], "properties": {
                "tools": {"type": "array", "items": {"type": "string"}}}},
            "annotations": {"readOnlyHint": True},
        })
    return out


def help(everything, given):
    names = given.get("tools") or []
    found = [t for t in everything if t["name"] in names]
    if not found:
        return text("No such tool. There are: " + ", ".join(t["name"] for t in everything), error=True)
    return text("\n".join(json.dumps({"tool": t["name"], "description": t.get("description", ""),
                                      "args": _schema(t["inputSchema"])}, separators=(",", ":"), ensure_ascii=False)
                          for t in found))


# ---- batch ------------------------------------------------------------------------------------------
def batch_calls(given):
    """[(tool, args, label)], or what is wrong with them. No label: a call of ours, after the one it belongs to."""
    calls = given.get("calls")
    if not isinstance(calls, list) or not calls:
        return "calls must be a list of {tool, args}"
    out = []
    for c in calls:
        if not isinstance(c, dict) or not isinstance(c.get("tool"), str) or not isinstance(c.get("args") or {}, dict):
            return "each call must be {tool, args}"
        if c["tool"] in ("batch", "tool_help"):
            return f"{c['tool']} can't run in a batch"
        name, given = c["tool"], c.get("args") or {}
        (name, given, _), *more = both(name, given) or [(name, given, None)]
        out += [(name, given, f"{len([1 for o in out if o[2]]) + 1} {name}"), *more]
    return out


def batch_add(batch, message):
    """Keep a call's answer; True = there is a next one to make."""
    result = message.get("result")
    if result is None:
        result = text(str((message.get("error") or {}).get("message", "failed")), error=True)
    label = batch["calls"][batch["done"]][2]
    batch["done"] += 1
    if label:
        batch["content"].append({"type": "text", "text": f"[{label}]"})
    batch["content"] += result.get("content") or []
    batch["failed"] = bool(result.get("isError"))
    # a dialog opened: nothing can be read until it's answered, and the action's own answer says so
    if not batch["failed"] and any("# Open dialog\n" in str(p.get("text")) for p in result.get("content") or []):
        while batch["done"] < len(batch["calls"]) and not batch["calls"][batch["done"]][2]:
            batch["done"] += 1
    return not batch["failed"] and batch["done"] < len(batch["calls"])


def batch_result(batch):
    left = [name for name, _, label in batch["calls"][batch["done"]:] if label]
    if left:
        batch["content"].append({"type": "text", "text": "Stopped there. Not run: " + ", ".join(left)})
    out = []
    if not batch["calls"][0][2] and not batch["failed"] and re.fullmatch(r"\d+: .*\[selected\]\s*", str(batch["content"][0].get("text"))):
        del batch["content"][0]      # the snapshot's first line says it
    for part in batch["content"]:      # one text instead of many small ones
        if out and part["type"] == out[-1]["type"] == "text":
            out[-1] = {"type": "text", "text": out[-1]["text"] + (" " if re.search(r"(^|\n)\[\d+ \S+\]$", out[-1]["text"]) and "\n" not in part["text"]
                                                                          else "\n") + part["text"]}
        else:
            out.append(part)
    return {"content": out, **({"isError": True} if batch["failed"] else {})}


# ---- the answers ------------------------------------------------------------------------------------
class Page:
    used = 1           # the page of the last call
    seen = {}          # page -> the lines of the last whole snapshot sent
    acted = set()      # pages something was done to since they were last looked at
    hung = set()       # (page, request) that didn't end while it was waited for: not waited for again


def reset():
    Page.used, Page.seen, Page.acted, Page.hung = 1, {}, set(), set()


PENDING = re.compile(r"^reqid=(\d+) .*\[pending\]", re.M)


def pending(result, page):
    """The requests of a page still on their way, from list_network_requests' answer; None = it can't say."""
    if result is None or result.get("isError"):
        return None
    words = "\n".join(str(p.get("text")) for p in result.get("content") or [])
    return None if "# Open dialog\n" in words else {(page, i) for i in PENDING.findall(words)} - Page.hung


def both(name, given):
    """An action with includeSnapshot (ours for navigate_page and new_page): the calls it stands for, so that the
    snapshot is taken once the page has what the action asked for."""
    if name in ACTS and given.get("includeSnapshot"):
        return [(name, {k: v for k, v in given.items() if k != "includeSnapshot"}, None),
                ("take_snapshot", {"changes": name not in ("navigate_page", "new_page"),
                                   **({"pageId": given["pageId"]} if "pageId" in given else {})}, None)]
    return None


def own_options(name, given):
    """The arguments for the server (with the page, if it was left out), and what shorten() needs to know."""
    given = dict(given)
    own = {k: given.pop(k) for k in (*SNAPSHOT, "changes") if k in given} if name == "take_snapshot" else {}
    if name in ("navigate_page", "new_page"):
        given.pop("includeSnapshot", None)
    if name == "navigate_page" and given.get("url") and "type" not in given:
        given["type"] = "url"
    if name not in ("new_page", "list_pages") and "extension" not in name:
        if isinstance(given.get("pageId"), int):
            Page.used = given["pageId"]
        elif name != "close_page":
            given["pageId"] = Page.used
    own["page"] = given.get("pageId")
    own["all"] = bool(given.get("resourceTypes") or given.get("pageSize"))
    return given, own


HEAD = "## Latest page snapshot\n"
LINE = re.compile(r"( *)uid=(\S+) ?(.*)", re.S)
LINK = re.compile(r' url="([^"]*)"')
NOISE = re.compile(r' (?:(?:live|relevant|keyshortcuts|autocomplete|haspopup)="[^"]*"|atomic|focusable)(?= |$)')


def _elements(block):
    """The snapshot's lines; a name with a line break in it goes on over several."""
    out = []
    for line in block.strip("\n").split("\n"):
        if LINE.match(line) or not out:
            out.append(line)
        else:
            out[-1] += "\\n" + line
    return out


def _compact(block, links=False):
    lines = _elements(block)
    page = LINK.search(lines[0])
    page = page[1] if page else ""
    site = re.match(r"https?://[^/]+", page)
    site = site[0] if site else None

    def link(m):
        url = m[1]
        if page and url.startswith(page.split("#")[0] + "#"):
            url = url[url.index("#"):]
        elif site and url.startswith(site + "/"):
            url = url[len(site):]
        if url.startswith("data:"):
            url = "data:…"
        return f' url="{url[:URL]}…"' if len(url) > URL else f' url="{url}"'

    # names: of the elements this one is in, by depth; only roles whose name is their text (a region's isn't)
    out, names = [], []
    for n, line in enumerate(lines):
        m = LINE.match(line)
        if not m:
            if line.strip():
                out.append(line)
            continue
        indent, uid, rest = m.groups()
        depth = len(indent) // 2
        pad = " " * depth
        del names[depth:]
        if rest.startswith('"'):      # plain text: nothing to click, so no uid; the pieces of a sentence joined
            words = rest[1:-1] if rest.endswith('"') else rest[1:]
            if words.strip() and not any(words.strip() in name for name in names[-1:]):
                if out and out[-1].startswith(pad + '"'):
                    glue = "" if out[-1][-2:-1].isspace() or words[:1].isspace() else " "
                    out[-1] = out[-1][:-1] + glue + words + '"'
                else:
                    out.append(f'{pad}"{words}"')
            names.append("")
            continue
        names += [""] * (depth - len(names))
        name = re.match(r'(?:link|button|heading|option|tab|menuitem|cell|checkbox|radio) "((?:[^"\\]|\\.)*)"', rest)
        names.append(name[1] if name else "")
        if rest.startswith("LineBreak"):
            continue
        if n:      # the first line keeps the page's whole address
            rest = NOISE.sub("", LINK.sub(link if links and not rest.startswith("image") else "", rest))
            if rest.startswith("heading "):
                rest = re.sub(r' level="(\d)"', r" h\1", rest)
        out.append(pad + uid + (" " + rest if rest else ""))
    # a box with no name and nothing in it
    out = [w for k, w in enumerate(out) if not re.fullmatch(r" *\S+ (generic|status|image)", w)
           or (k + 1 < len(out) and _depth(out[k + 1]) > _depth(w))]
    return _unboxed(out)


def _unboxed(lines):
    """Without the nameless boxes that only hold other elements. One with nothing but text stays: its uid is the only
    way to click that."""
    out, boxes = [], []      # boxes: the depths of those left out that this line is in
    for n, line in enumerate(lines):
        depth = _depth(line)
        while boxes and boxes[-1] >= depth:
            boxes.pop()
        if n and re.fullmatch(r" *\S+ generic", line):
            inside = itertools.takewhile(lambda w: _depth(w) > depth, itertools.islice(lines, n + 1, None))
            if any(not w.lstrip().startswith('"') for w in inside):
                boxes.append(depth)
                continue
        out.append(line[len(boxes):])
    return out


def _depth(line):
    return len(line) - len(line.lstrip(" "))


def _with_parents(lines, wanted):
    """The lines whose numbers are wanted, each under its parents (which say where on the page it is; not the
    page itself, line 0)."""
    keep, parents = set(), []
    for n, line in enumerate(lines):
        while parents and _depth(lines[parents[-1]]) >= _depth(line):
            parents.pop()
        if n in wanted:
            keep.update(parents)
            keep.add(n)
        if n:
            parents.append(n)
    return [lines[n] for n in sorted(keep)]


def _find(lines, words):
    words = words.lower()
    hits = {n for n, line in enumerate(lines) if words in line.lower()}
    if not hits:      # then all the words, in any order
        each = words.split()
        hits = {n for n, line in enumerate(lines) if each and all(w in line.lower() for w in each)}
    return hits


def _changes(old, new):
    """What an action did to the page, or None when it's another page, or saying it is hardly shorter than the page:
    then the whole of it."""
    if not old or old[0].split()[0] != new[0].split()[0]:
        return None
    bare = [w.strip().replace(" focused", "") for w in new]      # the focus moves with every action
    before = Counter(w.strip().replace(" focused", "") for w in old)
    added = set()
    for n, line in enumerate(bare):
        if before[line] > 0:
            before[line] -= 1
        else:
            added.add(n)
    now = {w.split()[0] for w in new if not w.lstrip().startswith('"')}
    gone, inside = [], None      # inside: the depth of what went, which says that all in it did
    for line in old:
        w = line.strip().replace(" focused", "")
        if inside is not None and _depth(line) <= inside:
            inside = None
        if before[w] > 0:
            before[w] -= 1
            if inside is None and (w.startswith('"') or w.split()[0] not in now):
                gone.append(w)
                inside = None if w.startswith('"') else _depth(line)
    if not added and not gone:
        focus = next((w.strip() for w in new if w.endswith(" focused")), "")
        return "Nothing changed on the page." + (f" Focus: {focus[:80]}" if focus else "")
    out, end = _cut(_with_parents(new, added))
    text_ = "Changed on the page:" + "".join("\n" + w for w in out)
    if end < len(out):
        text_ += "\n… cut: take_snapshot shows the rest"
    if gone:
        text_ += "\nGone: " + "; ".join(w[:60] for w in gone[:8]) + (f" and {len(gone) - 8} more" if len(gone) > 8 else "")
    return text_ if len(text_) < 0.8 * len("\n".join(_cut(new)[0])) else None


def _cut(lines, start=0):
    size, end = 0, start
    while end < len(lines) and (end == start or size + len(lines[end]) < LIMIT):
        size += len(lines[end]) + 1
        end += 1
    return lines[start:end], end


def _snapshot(block, tool, own):
    plain = _compact(block)
    lines = _compact(block, links=True) if own.get("links") else plain
    page = own.get("page")
    words = str(own.get("find") or "")
    if words:
        hits = _find(lines, words)
        if not hits:
            return f'Nothing on the page has "{words}" ({len(lines)} lines).'
        found = _with_parents(lines, hits)
        shown, end = _cut(found)
        more = f"\n… cut: {len(found) - end} more lines. Use a longer find." if end < len(found) else ""
        return (f'{len(hits)} of {len(lines)} lines have "{words}"; from:{min(hits)} reads on from the first\n'
                + "\n".join(shown) + more)
    old, Page.seen[page] = Page.seen.get(page), plain
    if tool != "take_snapshot" or own.get("changes"):
        changes = _changes(old, lines)
        if changes:
            return changes
    try:
        start = min(max(0, int(own.get("from") or 0)), len(lines))
    except (TypeError, ValueError):
        start = 0
    shown, end = _cut(lines, start)
    more = (f'\n… cut: lines {start}-{end - 1} of {len(lines)}. take_snapshot with find:"text" for one part, '
            f"or from:{end} to go on.") if end < len(lines) else ""
    return "\n".join(shown) + more


FINE = re.compile(r"(\.(m?[jt]sx?|css|scss|vue|svelte|map|woff2?|ttf|otf|png|jpe?g|gif|svg|webp|avif|ico)(\?\S*)?"
                  r"|/@\S*|/node_modules/\S*|data:\S*) \[(200|304)\]")


def _requests(words, own):
    lines = []
    fine = 0
    for line in words.split("\n"):
        if line.startswith("reqid="):
            if not own.get("all") and FINE.search(line):
                fine += 1
                continue
            if len(line) > 200:
                line = line[:150] + "…" + line[-30:]
        elif line.startswith(("## Network", "Showing ")) and "Page 1 of 1" in words:
            continue
        lines.append(line)
    if fine:
        lines.append(f"({fine} scripts, styles, images and fonts loaded fine)")
    return _capped(lines, "Use pageSize and pageIdx, or resourceTypes.")


def _console(words):
    """Long addresses cut, and one line for the messages that only differ in them."""
    lines, like = [], {}      # like: the message without addresses -> [its line's number, how many more, the last's id]
    for line in words.split("\n"):
        m = re.match(r"msgid=(\d+) (.*)", line)
        if m:
            what = re.sub(r"https?://[^\s'\"]+", "", m[2])
            if what in like:
                like[what][1:] = like[what][1] + 1, m[1]
                continue
            like[what] = [len(lines), 0, None]
        line = re.sub(r"(https?://[^\s'\"]{80})[^\s'\"]+", r"\1…", line)
        lines.append(line if len(line) <= 600 else line[:600] + "…")
    for n, more, last in like.values():
        if more:
            lines[n] += f" (+{more} more like it, the last msgid={last})"
    return _capped(lines, "Use pageSize and pageIdx, or types.")


def _capped(lines, how):
    lines = [w if len(w) <= LIMIT // 2 else w[:LIMIT // 2] + "…" for w in lines]
    shown, end = _cut(lines)
    return "\n".join(shown + ([f"… cut: {len(lines) - end} more lines. {how}"] if end < len(lines) else []))


DONE = re.compile(r"\ASuccessfully (clicked|double clicked|hovered|filled|pressed|typed|resized)[^\n]*")


def _plain(words, tool, own):
    """The answer without the wrapping around it."""
    if tool == "evaluate_script":
        m = re.fullmatch(r"Script ran on page and returned:\n```json\n(.*)\n```\s*", words, re.S)
        words = m[1] if m else words
        return words if len(words) <= LIMIT else (
            words[:LIMIT] + f"\n… cut: {len(words)} characters. Return less, or save it with filePath.")
    if tool == "list_network_requests":
        return _requests(words, own)
    if tool == "list_console_messages":
        words = re.sub(r"\A## Console messages\n(Showing \S+ of \S+ \(Page 1 of 1\)\.\n)?", "", words)
        return _console(words)
    if tool in ("navigate_page", "new_page"):      # the page's title and address say it
        return re.sub(r"\ASuccessfully [^\n]*\n## Pages\n", "", words)
    if tool == "wait_for":
        words = re.sub(r"\AElement matching one of [^\n]* found\.", "found", words)
    return DONE.sub("ok", words)


def shorten(result, tool, own):
    """Shorten a call's answer in place; True = something changed."""
    changed = False
    for part in result.get("content") or []:
        if part.get("type") != "text":
            continue
        words = part["text"]
        if tool in ("navigate_page", "new_page", "list_pages", "close_page", "select_page"):
            m = re.search(r"^(\d+): .*\[selected\]", words, re.M)
            if m:
                Page.used = int(m[1])
        before, head, block = words.partition(HEAD)
        after = ""
        if head:
            m = re.search(r"\n## ", block)
            if m:
                block, after = block[:m.start()], block[m.start():]
            block = _snapshot(block, tool, own)
        short = _plain(before.rstrip("\n") if head else before, tool, own)
        short = short + ("\n" if short and block else "") + block + after
        if short != words:
            part["text"] = short
            changed = True
    return changed
