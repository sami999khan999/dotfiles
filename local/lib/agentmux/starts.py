"""agentmux: what a new thread can start on: each model of the agent's with the levels it thinks at (its effort), and which are its
usual ones. Claude Code's the app's window knows (effort.py), Codex's its app-server says (codexapp.py); here agy's, from `agy
models`, and opencode's, from its own server on this PC, where a session can be made on a model and a level before its window opens it
(it takes neither on its command line). Nothing is sent to a model. All of this waits: agentmuxd runs it off its main loop."""
import base64, json, os, re, subprocess, time, urllib.error, urllib.parse, urllib.request

import effort
import lib

OPENCODE = f"{lib.HOME}/.local/state/opencode"   # its server's address, the model it was on last


def offer(harness, account, project, ask):
    """{"models": [[id, name, [levels], its usual level]], "usual": id or ""}; "unread": it's only known once asked for (ask)."""
    if harness == "agy":
        return agy(account)
    if harness == "opencode":
        return opencode(project, ask)
    return {"models": [], "usual": ""}


def chosen(harness, model, level):
    """(model, level) as the agent is told them: agy's model and level are one name."""
    return (f"{model}-{level}", "") if harness == "agy" and model and level else (model, level)


# ---- agy ----
def agy(account):
    set_to = ""
    try:
        set_to = str(json.load(open(lib.CONFIGURED_MODEL["agy"])).get("model") or "")   # "Gemini Helium (Medium)"
    except (OSError, ValueError, AttributeError):
        pass
    models, usual = {}, ""
    for mid, name in effort.agy_listed(account):
        m = re.fullmatch(r"(.+) \((\w+)\)", name)
        level = m[2].lower() if m else ""
        if not m or not mid.endswith(f"-{level}"):   # (one without levels)
            models[mid] = [mid, name, [], ""]
            usual = mid if name == set_to else usual
            continue
        row = models.setdefault(mid[:-len(level) - 1], [mid[:-len(level) - 1], m[1], [], ""])
        row[2].append(level)
        if name == set_to:
            usual, row[3] = row[0], level
    for row in models.values():
        row[2] = effort.ordered(row[2])
        row[3] = row[3] or next((l for l in ("medium", *row[2]) if l in row[2]), "")
    return {"models": list(models.values()), "usual": usual}


# ---- opencode ----
def call(path, body=None, seconds=5):
    """Its server's answer. It asks for the password it keeps in a file only you can read."""
    with open(f"{OPENCODE}/service.json") as f:
        at = json.load(f)
    key = base64.b64encode(f"opencode:{at.get('password', '')}".encode()).decode()
    ask = urllib.request.Request(at["url"] + path, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", "Authorization": f"Basic {key}"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(ask, timeout=seconds) as r:
        return json.load(r).get("data")


def up(start):
    """Its server answers. start: started if it doesn't (its window would, too)."""
    for again in (False, True):
        try:
            call("/api/session/active", seconds=3)
            return True
        except (OSError, ValueError, KeyError):
            if again or not start:
                return False
        try:
            subprocess.run(["opencode", "service", "start"], stdin=subprocess.DEVNULL, capture_output=True, timeout=25, env=lib.no_tmux_env())
        except (OSError, subprocess.SubprocessError):
            return False


def opencode(project, ask):
    none = {"models": [], "usual": "", "unread": True}
    if not up(ask):
        return none
    where = "?" + urllib.parse.urlencode({"location[directory]": project or lib.HOME})
    try:
        end = time.time() + 6
        while not (listed := call("/api/model" + where)) and time.time() < end:   # (a server just started hasn't read them yet)
            time.sleep(0.3)
        first = call("/api/model/default" + where) or {}
    except (OSError, ValueError, KeyError):
        return none
    def read(path):
        try:
            got = json.load(open(path))
            return got if isinstance(got, dict) else {}
        except (OSError, ValueError):
            return {}
    last = read(f"{OPENCODE}/model.json")
    levels_kept = last.get("variant") or {}
    listed = [m for m in listed or [] if m.get("enabled", True)]
    names = [m.get("name") or m["id"] for m in listed]
    models = []
    for m, name in zip(listed, names):
        mid, levels = f"{m['providerID']}/{m['id']}", [v["id"] for v in m.get("variants") or [] if v.get("id")]
        kept = levels_kept.get(mid)
        models.append([mid, f"{name} \u00b7 {m['providerID']}" if names.count(name) > 1 else name,
                       effort.ordered(["default", *levels]) if levels else [], (kept if kept in levels else "default") if levels else ""])
    # (as its window does: the one your settings name, else the one used last, else its own)
    would = [read(f"{lib.HOME}/.config/opencode/opencode.json").get("model"),
             *(f"{r.get('providerID')}/{r.get('modelID')}" for r in (last.get("recent") or [])[:1]), f"{first.get('providerID')}/{first.get('id')}"]
    return {"models": models, "usual": next((w for w in would if w in [m[0] for m in models]), "")}


def opencode_session(sid, folder, model, level):
    """The session its window then opens, made on that model at that level."""
    provider, _, mid = model.partition("/")
    try:
        if not up(True):
            raise OSError("its server doesn't answer")
        got = call("/api/session", {"id": sid, "location": {"directory": folder},
                                    "model": {"providerID": provider, "id": mid, **({"variant": level} if level else {})}})
        if (got or {}).get("id") != sid:
            raise ValueError("it made no session")
    except (OSError, ValueError, KeyError) as e:
        raise RuntimeError(f"opencode couldn't start on that model: {e}")
