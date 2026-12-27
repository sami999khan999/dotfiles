"""hublib.py — the agents' MCP servers in one place: which there are, what each offers, and what a thread is told.

Every agent has one server registered, `hub` (local/bin/mcp-hub). In a thread that's hubwait.c, which answers "which
tools?" from a file made here (`build`) and tells the agent when that file changes: a server added in the panel
(panels/mcpgui.py) is in the threads already open. A call goes to hub.py, which starts the server it's for.

In ~/.local/share/mcphub (only yours to read: it holds keys), never in the dotfiles repo:
  servers.json        what the panel writes (SERVER says the fields)
  lists/<id>.json     what a server answered last: its tools, its instructions
  auth/<id>.json      a sign-in (oauth.py)
  offer/all.json      the tools for a thread anywhere; <crc32 of a folder>.json: for one in that project
  offer/*.words       the servers' own instructions, as one JSON string
  offer/names.json    a tool's name here -> [server, its name there]
"""
import contextlib, fcntl, json, os, re, tempfile, zlib

HOME = os.path.expanduser("~")
ROOT = os.environ.get("MCPHUB_DIR") or f"{os.environ.get('XDG_DATA_HOME') or HOME + '/.local/share'}/mcphub"
SOCK = os.environ.get("MCPHUB_SOCK") or f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/mcphub.sock"
OFFER, LISTS, AUTH, CONF = f"{ROOT}/offer", f"{ROOT}/lists", f"{ROOT}/auth", f"{ROOT}/servers.json"
LONGEST = 54       # a tool's name: the models take 64, and an agent puts "mcp__hub__" before it
WORDS = 600        # characters of a server's own instructions: every thread that starts reads them
SERVER = {"id": "", "name": "", "kind": "stdio",   # or "http"
          "command": [], "env": {}, "folder": "",   # stdio; folder: "" = the thread's project
          "url": "", "headers": {},                  # http
          "on": True, "projects": [],               # projects: folders; none = everywhere
          "off": [],                                # its tools switched off, by their names there
          "shared": False, "idle": 15}              # one process for all threads; minutes without a call until it stops (0 = never)


def _read(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write(path, data):
    """Whole or not at all, and only yours to read. True if it's different from what was there."""
    text = data if isinstance(data, str) else json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    try:
        with open(path) as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".")   # (mkstemp: 0600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
    os.replace(tmp, path)
    return True


@contextlib.contextmanager
def locked(name="lock"):
    """The panel and the hub may write at once."""
    os.makedirs(ROOT, mode=0o700, exist_ok=True)
    with open(f"{ROOT}/.{name}", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def servers():
    return [{**SERVER, **s} for s in _read(CONF, {}).get("servers", [])]


def server(sid):
    return next((s for s in servers() if s["id"] == sid), None)


def new_id(name):
    """Short, and part of every tool's name: "Google Drive" -> google-drive."""
    base = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:20].strip("-") or "server"
    have, sid, n = {s["id"] for s in servers()}, base, 2
    while sid in have:
        sid, n = f"{base}-{n}", n + 1
    return sid


def save(s):
    """Add it, or put it in the place of the one with its id."""
    s = {k: s.get(k, v) for k, v in SERVER.items()}
    with locked():
        many = servers()
        at = next((i for i, o in enumerate(many) if o["id"] == s["id"]), len(many))
        many[at:at + 1] = [s]
        write(CONF, {"servers": many})
        _build()


def remove(sid):
    with locked():
        write(CONF, {"servers": [s for s in servers() if s["id"] != sid]})
        for f in (f"{LISTS}/{sid}.json", f"{AUTH}/{sid}.json"):
            with contextlib.suppress(FileNotFoundError):
                os.remove(f)
        _build()


def listed(sid):
    return _read(f"{LISTS}/{sid}.json", {})


def keep(sid, tools, words="", about=None):
    """What a server answered. Threads only hear of it if what they're offered changed."""
    with locked():
        if server(sid):
            write(f"{LISTS}/{sid}.json", {"tools": tools, "words": words or "", "about": about or {}})
            _build()


# ---- what the threads are offered ----------------------------------------------------------------------
def _schema(s, names=False):
    """A tool's schema without what no model needs. names: s maps property names, which may be called "title" too."""
    if isinstance(s, list):
        return [_schema(x) for x in s]
    if not isinstance(s, dict):
        return s
    if names:
        return {k: _schema(v) for k, v in s.items()}
    return {k: _schema(v, k in ("properties", "$defs", "definitions", "patternProperties"))
            if k not in ("default", "const", "enum", "examples", "required") else v
            for k, v in s.items() if not (k in ("$schema", "$id", "$comment") or k == "title" and isinstance(v, str))}


def slim(tool, name):
    """A tool as the threads get it. outputSchema goes too: agents don't show it to the model."""
    out = {"name": name, "description": tool.get("description") or tool.get("title") or "",
           "inputSchema": _schema(tool.get("inputSchema") or {"type": "object"})}
    hints = {k: v for k, v in (tool.get("annotations") or {}).items() if k != "title"}
    if hints:
        out["annotations"] = hints
    if tool.get("_meta"):
        out["_meta"] = tool["_meta"]
    return out


def tool_name(sid, tool):
    name = re.sub(r"[^A-Za-z0-9_-]", "_", f"{sid}__{tool}")
    if len(name) > LONGEST:
        name = f"{name[:LONGEST - 7]}_{zlib.crc32(name.encode()) & 0xffffff:06x}"
    return name


def scope(folder):
    """The offer's name for a project's folder; hubwait.c works it out the same way."""
    return f"{zlib.crc32(os.fsencode(folder)):08x}"


def _build():
    many = [s for s in servers() if s["on"]]
    names, made = {}, {}
    ready = []
    for s in many:
        got = listed(s["id"])
        tools = []
        for t in sorted(got.get("tools", []), key=lambda t: t["name"]):   # (the same order each time: the agents' cache)
            if t["name"] not in s["off"]:
                n = tool_name(s["id"], t["name"])
                names[n] = [s["id"], t["name"]]
                tools.append(slim(t, n))
        words = " ".join((got.get("words") or "").split())
        if len(words) > WORDS:
            words = words[:WORDS].rsplit(" ", 1)[0] + " …"
        ready.append((s, tools, f"{s['id']}{': ' + words if words else ''}" if tools else ""))   # (its name: Codex and opencode say only "hub")
    for where in {None, *(p for s in many for p in s["projects"])}:
        mine = [r for r in ready if not r[0]["projects"] or where in r[0]["projects"]]
        base = scope(where) if where else "all"
        made[f"{base}.json"] = {"tools": [t for _s, tools, _w in mine for t in tools]}
        some = [w for *_x, w in mine if w]
        made[f"{base}.words"] = "Servers here:\n" + "\n".join(some) if some else ""
    write(f"{OFFER}/names.json", names)   # first: a thread told of a tool may call it at once
    for name, data in made.items():
        write(f"{OFFER}/{name}", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    for name in os.listdir(OFFER):
        if name != "names.json" and name not in made and not name.startswith("."):
            os.remove(f"{OFFER}/{name}")


def build():
    with locked():
        _build()


def names():
    return _read(f"{OFFER}/names.json", {})


def tokens(sid, off=()):
    """About what its tools cost: (their names, which every thread reads; all of it, for an agent that loads them whole)."""
    some = [slim(t, tool_name(sid, t["name"])) for t in listed(sid).get("tools", []) if t["name"] not in off]
    return (round(sum(len(t["name"]) + 11 for t in some) / 3.5), round(sum(len(json.dumps(t)) for t in some) / 3.8))
