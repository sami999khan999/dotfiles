"""state.py — what the Browser panel (panels/browsergui.py) and `my-chrome` (command.py) read and change of the agents'
two browser tools: the user's own Chrome (host.py) and the hidden one each thread has (agentmux/browsermcp.py).

Nothing here allows a step or a site for a session: that's only the popup's (host.py). "Always" is the user's own list.
"""
import json
import os
import re
import signal
import socket
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "agentmux")]
import host
import rules

POLICY = "/etc/opt/chrome/policies/managed/downloads.json"      # our extension: system/root-setup.sh
PACKED = os.path.join(os.environ.get("XDG_DATA_HOME") or f"{host.HOME}/.local/share", "downloads", "chrome")
HIDDEN = os.path.join(os.environ.get("XDG_CONFIG_HOME") or f"{host.HOME}/.config", "browser-mcp", "settings.json")


# ---- your Chrome --------------------------------------------------------------------------------------------
def tell(op, **more):
    """An order to host.py -> the state after it, or None: nothing is connected."""
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(f"{host.RUN}/sock")
            s.sendall(json.dumps({"op": op, **more}).encode() + b"\n")
            return json.loads(s.makefile().readline())
    except (OSError, ValueError):
        return None


def follow(on_state, stopped):
    """on_state(state) now and after each change, None while nothing is connected, until stopped (an Event) is set.
    Blocks: for a thread."""
    said = False      # that nothing is connected
    while not stopped.is_set():
        got = False
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.connect(f"{host.RUN}/sock")
                s.sendall(b'{"op": "watch"}\n')
                for line in s.makefile():
                    if stopped.is_set():
                        return
                    got, said = True, False
                    on_state(json.loads(line))
        except (OSError, ValueError):
            pass
        if not got and not said:      # (it answered and hung up: ask again before saying it's gone)
            said = True
            on_state(None)
        stopped.wait(2)      # Chrome may be opened meanwhile


def packed():
    """(the extension's id, its version) as this PC serves it; ("", "") when it was never packed."""
    try:
        with open(f"{PACKED}/id") as i, open(f"{PACKED}/update.xml") as x:
            return i.read().strip(), (re.search(r"<updatecheck [^>]*version='([^']+)'", x.read()) or ["", ""])[1]
    except OSError:
        return "", ""


def why_not():
    """Why nothing is connected, in a sentence."""
    ext_id, _ = packed()
    if not ext_id:
        return "The extension isn't packed for this PC yet: run  downloads enable"
    try:
        with open(POLICY) as f:
            installed = ext_id in f.read()
    except OSError:
        installed = False
    return "Chrome is closed, or the extension is switched off or still installing" if installed \
        else "Chrome doesn't have the extension yet: run  pkexec ~/dotfiles/system/root-setup.sh"


def is_on():
    return not os.path.exists(host.OFF)


def turn(on):
    if on:
        if not is_on():
            os.remove(host.OFF)
        return
    os.makedirs(os.path.dirname(host.OFF), exist_ok=True)
    open(host.OFF, "w").close()
    tell("stop")


def put_site(name, where):
    """A site (or an address on it) to "always" or "blocked", or None: asked about again. -> its name.
    ValueError when it can't be."""
    name = rules.site(name if "://" in name else "https://" + name)
    if not name or not re.fullmatch(r"(http://)?[\w.-]+(:\d+)?|chrome-extension://[a-p]{32}|\[[0-9a-f:]+\](:\d+)?", name):
        raise ValueError("That isn't a site")
    if where == "always" and built_in(name):
        raise ValueError(f"{name} is one no agent may use")
    d = host.load_sites()
    for k in ("always", "blocked"):
        d[k] = [s for s in d[k] if s != name]
    if where:
        d[where] = sorted([*d[where], name])
    host.save_sites(d)
    if where == "blocked":
        host.set_free(name, rules.GROUPS, False)
    if where != "always":
        tell("forget", site=name)
    return name


def built_in(name):
    if name.startswith(rules.EXT):
        return name.removeprefix(rules.EXT) in rules.BLOCKED_EXT
    bare = name.removeprefix("http://").split(":")[0]
    return any(bare == b or bare.endswith("." + b) for b in rules.BLOCKED)


# ---- the log ------------------------------------------------------------------------------------------------
def days():
    """The days there's a log of, the newest first."""
    try:
        return sorted((f[:-6] for f in os.listdir(host.STATE) if re.fullmatch(r"\d{4}-\d\d-\d\d\.jsonl", f)), reverse=True)
    except OSError:
        return []


def used(most=7):
    """The sites agents used on the last days there's a log of, the latest first."""
    out = {}
    for day in days()[:most]:
        for e in entries(day):
            if e.get("site") and not e.get("browser"):      # (a hidden browser needs no permission)
                out.setdefault(e["site"])
    return list(out)


def entries(day):
    """Its steps and questions, the newest first."""
    out = []
    try:
        with open(f"{host.STATE}/{day}.jsonl", encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass      # cut off as it was written
    except OSError:
        pass
    return out[::-1]


def refusals(s):
    """What the user said No to that session s can't ask for again yet: [{about, until}]. host.py only counts them; which
    they are is in the log."""
    out, now = {}, time.time()
    for day in days()[:2] if s.get("refused") else []:      # (just after midnight: yesterday's too)
        for e in entries(day):
            if e.get("answer") != "no" or e.get("asked") in (None, "step") or (e.get("agent"), e.get("project")) != (s["agent"], s["project"]):
                continue
            until = time.mktime(time.strptime(f"{day} {e['at']}", "%Y-%m-%d %H:%M:%S")) + host.QUIET_S
            if until > now and len(out) < s["refused"]:
                about = {"tab": "the tab you were on", "resume": "going on after you stopped it"}.get(e["asked"], e.get("about"))
                out.setdefault(about, until)
    return [{"about": a, "until": u} for a, u in out.items()]


def words(e):
    """An entry in a few words."""
    if e.get("did"):      # a hidden browser's (agentmux/browserlog.py)
        return e["did"]
    step, on = e.get("step"), e.get("on")
    if e.get("stopped"):
        return "You stopped it"
    if e.get("asked"):
        return {"site": f"Asked to use {e.get('about')}", "tab": "Asked for the tab you were on",
                "resume": "Asked to go on after you stopped it"}.get(e["asked"], f"Asked: {step}")
    if step == "upload":
        return "Uploaded " + ", ".join(os.path.basename(f) for f in e.get("files") or [])
    if step == "open":
        return f"Opened {re.sub(r'^https?://(www[.])?', '', e.get('url') or '')}"
    if step == "type":
        return f"Typed {e.get('characters')} characters"
    if step == "key":
        return f"Pressed {e.get('key')}"
    if step == "select":
        return f"Chose \"{e.get('value')}\""
    if step == "dialog":
        return "Answered the page's question: " + ("OK" if e.get("accept") else "Cancel")
    done = {"click": "Clicked", "hover": "Pointed at", "drag": "Dragged"}.get(step, str(step))
    return f'{done} "{on}"' if on else {"click": "Clicked something without a name", "hover": "Pointed at something"}.get(step, done)


# ---- the hidden browsers ------------------------------------------------------------------------------------
def hidden_settings():
    try:
        with open(HIDDEN, encoding="utf-8") as f:
            d = json.load(f)
        return {"idle": float(d.get("idle", 30)), "show": bool(d.get("show"))}
    except (OSError, ValueError, TypeError, AttributeError):
        return {"idle": 30.0, "show": False}


def set_hidden(**change):
    os.makedirs(os.path.dirname(HIDDEN), exist_ok=True)
    d = {**hidden_settings(), **change}
    with open(HIDDEN, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2)


def _read(path):
    try:
        with open(path, "rb") as f:
            return f.read().decode(errors="replace")
    except OSError:
        return ""


def hidden():
    """The hidden browsers that are open: [{pid (its server's), project, pane, since, memory (bytes)}]."""
    kids, waits = {}, []
    for p in os.listdir("/proc"):
        if not p.isdigit():
            continue
        stat = _read(f"/proc/{p}/stat").rpartition(")")[2].split()
        if len(stat) > 19:
            kids.setdefault(stat[1], []).append((p, int(stat[19])))
            args = _read(f"/proc/{p}/cmdline").split("\0")
            if os.path.basename(args[0]).startswith("python") and any(a.endswith("/browsermcp.py") for a in args[1:6]):
                waits.append(p)
    up = float(_read("/proc/uptime").split()[0])
    out = []
    for p in waits:
        for server, began in kids.get(p, []):
            if not any(_read(f"/proc/{k}/comm").strip() == "chrome" for k, _ in kids.get(server, [])):
                continue      # its window was closed: the server waits for the next call, or its time
            size, todo = 0, [server]
            while todo:
                one = todo.pop()
                todo += [k for k, _ in kids.get(one, [])]
                m = re.search(r"^Pss:\s+(\d+)", _read(f"/proc/{one}/smaps_rollup"), re.M)
                size += int(m[1]) * 1024 if m else 0
            env = dict(v.partition("=")[::2] for v in _read(f"/proc/{p}/environ").split("\0"))
            try:
                where = os.readlink(f"/proc/{p}/cwd")
            except OSError:
                continue
            out.append({"pid": int(server), "parent": int(p), "project": where,
                        "pane": env.get("TMUX_PANE") if "/agents," in env.get("TMUX", "") else None,
                        "since": time.time() - (up - began / os.sysconf("SC_CLK_TCK")), "memory": size})
    return sorted(out, key=lambda b: b["since"])


def close_hidden(b):
    """End one's server, which closes its Chrome; the thread's next browser call starts a new one. Only if it's still that."""
    if any(x["pid"] == b["pid"] and x["parent"] == b["parent"] for x in hidden()):
        os.kill(b["pid"], signal.SIGTERM)
