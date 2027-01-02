# unusedlib.py — what runs on this PC and isn't used: everything running (apps, agents' threads and what they left behind, dev
# servers, containers, services), each judged by when it was last used. The Unused panel (unusedgui.py) shows it, `unused`
# (local/bin) prints it, and its timer looks every 10 min so that "last used" is known. It never stops anything by itself.
#
#   look()            [item], the one that holds the most memory first. An item: key, kind, name, where, verdict, why, idle (s, None:
#                     not known), type (what it is for a person: TYPES), apps (names its logo may be under), mem (bytes), cpu (% of a core), act (what its button says, "" none), pids {pid: start}
#   stop(item)        (done, what to say): only what's still the same, and still as unused as it was
#   config() / set_config(after=, notify=)   minutes until it counts as unused; whether the timer may tell you
#   keep(item, on)    never list it as unused again (by its name)
#
# verdict: "unused"   nothing used it for that long, and stopping it loses nothing
#          "waiting"  quiet, but that's its job (the backup, LocalSend), or it can't be told: never in the count
#          "used"     looked at, heard, working, or used a moment ago
#          "system"   the desktop or the PC needs it
#
# Used means: an app had one of its windows in view, plays sound or works hard; a thread's conversation went on; a command an
# agent left used real CPU; a dev server and a Docker stack what `devservers` and `stacks` say. What can't be read counts as
# used. First seen counts as used too: nothing is unused before it was watched that long.
import datetime, fcntl, importlib.machinery, importlib.util, json, os, re, signal, subprocess, sys, time
from contextlib import contextmanager

HERE = os.path.dirname(os.path.realpath(__file__))
REPO = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "agentmux"), os.path.join(HERE, "..", "hypr")]
import usage
from hyprsock import query, request

STATE = os.environ.get("UNUSED_STATE") or os.path.expanduser("~/.local/state/unused.json")
RUNTIME = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
TICKS = os.sysconf("SC_CLK_TCK")
AFTER = 60            # minutes
GAP = 60              # s between two readings of CPU that say something
BUSY = {"app": 10, "quiet": 1, "job": .5}   # % of a core that is work: an app with windows idles at up to a few, a watcher at .03
TYPES = [("agent", "Agent thread"), ("app", "App"), ("panel", "Panel"), ("terminal", "Terminal"), ("background", "Background app"), ("command", "Command"),
         ("server", "Dev server"), ("container", "Container"), ("service", "Service"), ("root", "System service"), ("desktop", "Desktop")]
OF = {"thread": "agent", "job": "command", "stack": "container"}   # an item's kind (how it's stopped) -> its type, where they differ
SHELLS = {"fish", "zsh", "bash", "sh", "kitty", "kitten", "tmux", "tmux: client"}
TELL = 1 << 30        # bytes held by unused things that are worth a notification, once a day

# what the desktop is made of, by its unit's or its program's name
DESKTOP = {
    "wayland-wm": "Draws every window", "wayland-session-bindpid": "Part of the session", "Login session": "Your login",
    "waybar": "The bar", "swaync": "Notifications", "elephant": "The launcher's search", "elephant-guard": "The launcher's search",
    "walker": "The launcher", "swayosd-server": "The volume and brightness pop-ups", "awww-daemon": "The wallpaper", "hypridle": "Locks the screen",
    "panelspare.py": "Makes popups open at once", "windock.py": "The minimized panels", "polkit-agent": "Asks for your password",
    "pipewire": "Sound", "pipewire-pulse": "Sound", "wireplumber": "Sound", "playerctld": "The bar's play button",
    "dbus-broker": "How programs talk to each other", "dconf": "Settings", "gnome-keyring-daemon": "Keeps passwords",
    "at-spi-dbus-bus": "Accessibility", "at-spi2-registryd": "Accessibility", "xdg-": "File dialogs and links between apps",
    "pickergui.py": "File dialogs", "init": "Starts everything else", "agentmux.service": "Runs agentmux", "agentmux.threads": "Holds the agents' threads",
    "closed-windows": "Recently closed windows, and when you last looked at each",
}
# quiet because they wait for something: theirs to do, not waste
WAITS = {"codesync": ("Code backup", "Backs your code up when it changes"), "lsend": ("LocalSend", "Waits for files from your phone"),
         "downloads": ("Download manager", "Waits for downloads"), "mcphub": ("MCP servers", "Runs while an agent uses one")}
# root's services: what they're for, and (where it can be told) what shows that one has nothing to do
ROOTS = {
    "docker": ("Runs containers", "containers"), "containerd": ("Runs containers", "containers"),
    "libvirtd": ("Runs the isolated VM", "machines"), "virtlogd": ("The isolated VM's log", "machines"), "systemd-machined": ("Lists virtual machines", "machines"),
    "warp-svc": ("Off now, but its switch in the bar needs it", "warp"), "bluetooth": ("Bluetooth", "bluetooth"),
    "avahi-daemon": ("Finds printers and devices on the network", None), "cups": ("Printing", None),
}


def _tool(name):
    """A command of local/bin as a module."""
    loader = importlib.machinery.SourceFileLoader("tool_" + name, os.path.join(REPO, "local", "bin", name))
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
    sys.dont_write_bytecode, was = True, sys.dont_write_bytecode
    try:
        loader.exec_module(mod)
    finally:
        sys.dont_write_bytecode = was
    return mod


# ---- what's kept ---------------------------------------------------------------------------------------------
def _boot():
    return usage.read("/proc/sys/kernel/random/boot_id").strip()


def _load():
    try:
        with open(STATE) as f:
            s = json.load(f)
        if not isinstance(s, dict):
            s = {}
    except (OSError, ValueError):
        s = {}
    if s.get("boot") != _boot():   # (process numbers start again: what was seen is of no use)
        s.update(boot=_boot(), seen={}, since=time.time())
    return s


@contextmanager
def _state():
    """The state, written back: the timer and the panel both change it."""
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        s = _load()
        yield s
        tmp = f"{STATE}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(s, f, indent=1)
        os.replace(tmp, STATE)


def config():
    s = _load()
    return {"after": s.get("after", AFTER), "notify": s.get("notify", True), "keep": s.get("keep", []), "since": s["since"]}


def set_config(**new):
    with _state() as s:
        s.update(new)


def keep(item, on=True):
    with _state() as s:
        s["keep"] = sorted({*s.get("keep", []), item["id"]} if on else {*s.get("keep", [])} - {item["id"]})


# ---- what runs -----------------------------------------------------------------------------------------------
def processes():
    """{pid: {ppid, sid, start, cpu (s, its ended children's too), cg}}, the kernel's own left out."""
    out = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        s, cg = usage.read(f"/proc/{pid}/stat").rpartition(")")[2].split(), usage.cgroup_of(pid)
        if len(s) > 19 and s[0] != "Z" and cg:
            out[int(pid)] = {"ppid": int(s[1]), "sid": int(s[3]), "start": int(s[19]), "cpu": sum(map(int, s[11:15])) / TICKS, "cg": cg}
    return out


def _exe(pid):
    """Its program's path (a browser's walled-off processes only say it in their command line)."""
    try:
        return os.readlink(f"/proc/{pid}/exe").removesuffix(" (deleted)")
    except OSError:
        return usage.read(f"/proc/{pid}/cmdline").split("\0")[0].split(" --")[0]


WM = ("start-hyprland", "Hyprland", "Xwayland")


def _under_wm(p, procs):
    """What Hyprland itself started shares its cgroup: the program right under it that p belongs to (0: Hyprland's own)."""
    while usage.label_of(p) not in WM:
        up = procs[p]["ppid"]
        if up not in procs or procs[up]["cg"] != procs[p]["cg"] or usage.label_of(up) in WM:
            return p
        p = up
    return 0


def units(procs, panes):
    """The processes as the things a person would name: [{pids}]. One is a cgroup (systemd gives each app and service its own);
    in a thread's, a session: its agent, and each command it started. An app in several (VS Code, Chrome) is one again."""
    place = lambda p: (procs[p]["cg"], procs[p]["sid"] if "/tmux-spawn-" in procs[p]["cg"] else
                       _under_wm(p, procs) if "/wayland-wm@" in procs[p]["cg"] else 0)
    top = {}

    def root(k):
        while top.setdefault(k, k) != k:
            k = top[k]
        return k
    for p, d in procs.items():
        mine, up = place(p), d["ppid"]
        root(mine)
        if up in procs and os.path.basename(d["cg"]).startswith("kitty-") and place(up) != mine:   # (what a terminal runs, wherever it was started)
            top[root(mine)] = root(place(up))
            continue
        if up not in procs or "/app.slice/" not in d["cg"] or "/app.slice/" not in procs[up]["cg"] or place(up) == mine:
            continue
        above = place(up)
        if d["sid"] in panes or procs[up]["sid"] in panes:   # (a thread's agent isn't what it started)
            continue
        if above[0] == mine[0] and above[1] or \
                (exe := _exe(p)) and exe == _exe(up) and not re.match(r"python|node|bun|deno|.*sh$", os.path.basename(exe)):   # (two scripts are two things)
            top[root(mine)] = root(above)
    for p in procs:   # an app's crash reporter cuts itself loose from it
        if "/app.slice/" in procs[p]["cg"] and "crashpad" in (exe := _exe(p)):
            app = next((o for o, d in procs.items() if "/app.slice/" in d["cg"] and "crashpad" not in (its := _exe(o)) and
                        os.path.dirname(its) == os.path.dirname(exe) and "--type=" in _command(o)), None)
            if app:
                top[root(place(p))] = root(place(app))
    out = {}
    for p in procs:
        out.setdefault(root(place(p)), []).append(p)
    return [sorted(ps, key=lambda p: (procs[p]["start"], p)) for ps in out.values()]


def held(pids, procs):
    """Bytes in memory and swapped out: a whole cgroup's as the kernel counts it (without the files it only keeps at hand),
    part of one process by process."""
    every, total = {}, 0
    for p, d in procs.items():
        every.setdefault(d["cg"], set()).add(p)
    mine = {}
    for p in pids:
        mine.setdefault(procs[p]["cg"], set()).add(p)
    for cg, ps in mine.items():
        said = re.search(r"^anon (\d+)", usage.read(f"{usage.ROOT}/{cg}/memory.stat"), re.M)
        if said and ps == every[cg]:
            total += int(said[1]) + int(usage.read(f"{usage.ROOT}/{cg}/memory.swap.current", "0").strip() or 0)
            continue
        for p in ps:
            if said := re.findall(r"^(?:Pss_Anon|SwapPss):\s+(\d+)", usage.read(f"/proc/{p}/smaps_rollup"), re.M):
                total += sum(map(int, said)) << 10
            elif len(n := usage.read(f"/proc/{p}/statm").split()) > 2:   # (Hyprland's own is closed to us: what it shares with nobody)
                total += (int(n[1]) - int(n[2])) * os.sysconf("SC_PAGE_SIZE")
    return total


def heard():
    """The processes that play sound."""
    try:
        out = subprocess.run(["pactl", "-f", "json", "list", "sink-inputs"], capture_output=True, text=True, timeout=3).stdout
        return {int(s["properties"].get("application.process.id", 0)) for s in json.loads(out or "[]") if not s.get("corked")}
    except (OSError, ValueError, KeyError, AttributeError, subprocess.SubprocessError):
        return set()


def looked_at():
    """{window's address: when it was last in front} (closedlib.py's service notes it)."""
    try:
        with open(os.path.join(RUNTIME, "setups", "focus.json")) as f:
            s = json.load(f)
        return s["windows"] if s["session"] == os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else {}
    except (OSError, ValueError, KeyError):
        return {}


def last_said(path):
    """When the last message of a Claude Code conversation was written. (Its file's own time says nothing: titles and
    settings are written to it while nobody uses it.)"""
    with open(path, "rb") as f:
        size_, part = os.fstat(f.fileno()).st_size, 1 << 18
        while True:
            f.seek(max(0, size_ - part))
            for line in reversed(f.read().split(b"\n")):
                if b'"type":"assistant"' in line or b'"type":"user"' in line:
                    try:
                        d = json.loads(line)
                        if d.get("type") in ("user", "assistant"):
                            return datetime.datetime.fromisoformat(d["timestamp"]).timestamp()
                    except (ValueError, KeyError, AttributeError):   # (cut in the middle)
                        pass
            if part >= min(size_, 1 << 25):
                return os.path.getmtime(path)
            part *= 8


def _project(pid):
    """The ~/code project a process works in, "" when none."""
    try:
        cwd = os.readlink(f"/proc/{pid}/cwd")
    except OSError:
        return ""
    code = os.path.expanduser("~/code") + "/"
    return cwd[len(code):].split("/")[0] if cwd.startswith(code) else ""


def _command(pid):
    return " ".join(usage.read(f"/proc/{pid}/cmdline").replace("\0", " ").split())


def _script(pid):
    """A script's own name, where an app runs it: VS Code's program running ~/…/inkspect/hub/hub.js is "inkspect hub"."""
    for a in usage.read(f"/proc/{pid}/cmdline").split("\0")[1:3]:
        if re.search(r"\.(?:[cm]?js|ts|py|sh)$", a) and "/" in a:
            words = [w for w in os.path.dirname(a).split("/") if w not in ("bin", "dist", "src", "build", "lib", "out", "")][-2:]
            stem = os.path.basename(a).rpartition(".")[0]
            return " ".join(dict.fromkeys([*words, *([stem] if stem not in ("index", "main", "cli") else [])]))
    return ""


# ---- judging ---------------------------------------------------------------------------------------------------
def span(s):
    """5 min, 3 h, 2 days."""
    m = int(s // 60)
    return f"{max(1, m)} min" if m < 60 else f"{m // 60} h" if m < 2880 else f"{m // 1440} days"


def size(n):
    return f"{n / 2 ** 30:.1f} GB" if n >= 1000 << 20 else f"{n >> 20} MB" if n >= 1 << 20 else "under 1 MB"


def _desktop(*names):
    return next((why for n in names for k, why in DESKTOP.items() if n == k or k.endswith("-") and n.startswith(k) or n.startswith(k + "@")
                 or k == "Login session" and n.startswith(k)), "")


class _Look:
    def __init__(self):
        import lib
        self.lib, self.now, self.procs = lib, time.time(), processes()
        self.threads, self.saved = {t["name"]: t for t in lib.threads()}, lib.read_state()
        out = lib.agents("list-panes", "-a", "-F", "#{pane_pid}\t#{session_name}")[1]
        self.panes = {}   # a pane's session -> its thread
        for line in out.splitlines():
            pid, _, name = line.partition("\t")
            if pid.isdigit() and int(pid) in self.procs:
                self.panes[self.procs[int(pid)]["sid"]] = name
        self.sound, self.focus = heard(), looked_at()
        self.windows = {}
        for c in query("clients") or []:
            self.windows.setdefault(c["pid"], []).append(c)
        self.shown = {(m.get(k) or {}).get("name") for m in query("monitors") or [] for k in ("activeWorkspace", "specialWorkspace")} - {"", None}
        self.containers = {d["cg"] for d in self.procs.values() if "/docker-" in "/" + d["cg"]}

    # an item's parts come from one of these: {kind, name, where, verdict (None: by time), why, used (when, if known), busy, act…}
    def judge(self, pids):
        first = pids[0]
        cg, sid = self.procs[first]["cg"], self.procs[first]["sid"]
        leaf = os.path.basename(cg)
        name, kind = usage.describe(cg, [str(p) for p in pids])
        label = usage.label_of(first)
        if leaf.startswith("wayland-wm@") and label not in WM:   # (started by Hyprland itself: not a part of it)
            name, leaf = usage.TITLES.get(label, label), ""
        if cg.startswith("system.slice/docker-"):
            return None   # (Docker's: containers())
        if sid in self.panes:
            return self.thread(self.threads.get(self.panes[sid]), pids)
        if os.getpid() in pids or any(c["class"] == "panels.unused" for p in pids for c in self.windows.get(p, [])):
            return None   # (who's asking, and the panel that shows this)
        if any(p in self.windows for p in pids) and not leaf.startswith("app-agentmux."):
            return self.app(pids, name)
        if leaf.startswith("app-agentmux.app"):
            return {"kind": "desktop", "name": "agentmux", "verdict": "system", "why": "Shows the agents' threads"}
        if "user@" not in cg and "user.slice" not in cg or cg == "init.scope":
            return self.root_service(name, leaf)
        m = re.search(r"agentmux\.(?:service|threads)", leaf)
        unit = re.sub(r"(?:@.*)?\.(?:service|scope)$", "", leaf)
        if why := _desktop(m[0] if m else "", unit, name, label, name.replace("Login session (Hyprland)", "Login session")) or \
                name in usage.TITLES.values() and next((w for k, w in DESKTOP.items() if usage.TITLES.get(k) == name), ""):
            return {"kind": "desktop", "name": m[0].replace(".service", "'s service").replace(".threads", "'s threads") if m else name, "verdict": "system", "why": why}
        if unit in WAITS:
            return {"kind": "service", "name": WAITS[unit][0], "verdict": "waiting", "why": WAITS[unit][1], "unit": leaf, "act": "Stop"}
        if "/tmux-spawn-" in cg:
            return self.left(pids, usage.pane_name(cg))
        if label in SHELLS or label.lstrip("-") in SHELLS:   # (agentmux's own pane, a shell with nothing in it)
            return {"kind": "terminal", "name": label.lstrip("-"), "verdict": "waiting", "why": "A shell with nothing running in it"}
        if leaf.endswith(".service") and not leaf.startswith(("run-", "dbus-")):
            title = name if name != name.lower() else name.replace("-", " ").capitalize()
            return {"kind": "service", "name": title, "where": "starts with the desktop", "busy": "quiet", "unit": leaf, "act": "Stop", "quiet": "No work"}
        script = "Hidden browser" if "--headless" in _command(first) else _script(first)
        return {"kind": "app", "type": "background", "name": script or name, "where": "in the background" + (f" · {_project(first)}" if _project(first) else ""), "busy": "quiet",
                "quiet": "No window, no work", "act": "Stop"}

    def thread(self, t, pids):
        if not t:
            return None
        lib, state = self.lib, self.lib.state_of(t)
        nr = t["name"].rsplit(lib.SEP, 1)[-1]
        name = f"{lib.project_name(t['project'])} · thread {nr}" if t["project"] else t["name"]
        if state == "asleep":
            return None   # (only a shell that waits: nothing runs)
        if t["kind"] != "agent" or not lib.runs_agent(t) or state == "shell":
            rest = [usage.label_of(p) for p in pids if usage.label_of(p).lstrip("-") not in SHELLS]
            return {"kind": "terminal", "name": "Terminal", "where": lib.project_name(t["project"]) or t["name"], "verdict": "used" if rest else "waiting",
                    "why": f"Runs {rest[0]}" if rest else "A shell with nothing running in it"}
        out = {"kind": "thread", "name": name, "where": lib.thread_title(t, self.saved), "thread": t["name"], "act": "Sleep",
               "id": "thread " + t["name"], "harness": t["harness"]}
        if state != "idle":
            return {**out, "verdict": "used", "act": "", "why": {"working": "Its agent is working", "needs": "Its agent waits for your answer",
                                                                 "limit": "Waits for its usage limit"}.get(state, "Its agent stopped on an error")}
        if why := lib.cant_sleep(t, self.saved):
            return {**out, "verdict": "waiting" if t["attached"] == 0 else "used", "act": "", "why": why}
        rec = self.saved.get("sessions", {}).get(t["name"]) or {}
        try:
            out["used"] = last_said(lib.conversation_file(t["harness"], lib.rec_dir(rec), rec["id"]))
        except (OSError, TypeError, KeyError):
            pass
        return {**out, "quiet": "Nothing said"}

    def left(self, pids, thread):
        """A command an agent (or you) started in a thread, in a session of its own."""
        t, main = self.threads.get(thread or ""), pids[0]
        names = [usage.label_of(p) for p in sorted(pids, key=lambda p: -int((usage.read(f"/proc/{p}/statm").split() or [0, 0])[1]))]   # (the biggest names it)
        name = next((n for n in names if n.lstrip("-") not in SHELLS | usage.INTERPRETERS | {"npm", "npx", "pnpm", "yarn"}), names[0].lstrip("-"))
        where = f"left by {self.lib.project_name(t['project'])} · thread {thread.rsplit(self.lib.SEP, 1)[-1]}" if t else _project(main)
        if re.search(r"(^|[-_/@. ])mcp([-_/@. ]|$)|browser-mcp|remote-debugging", " ".join(_command(p)[:300] for p in pids[:4])):
            return {"kind": "job", "name": name, "where": where, "verdict": "waiting", "why": "Its agent's own tool: goes with it"}
        if t and self.lib.state_of(t) == "working":
            return {"kind": "job", "name": name, "where": where, "verdict": "used", "why": "Its agent is working", "act": ""}
        return {"kind": "job", "name": name, "where": where, "busy": "job", "quiet": "No work", "act": "Stop"}

    def app(self, pids, name):
        mine = [c for p in pids for c in self.windows.get(p, [])]
        classes = {c["class"] for c in mine}
        title = next((c["title"] for c in mine if c["title"]), "")
        spot = [c["workspace"]["name"] for c in mine]
        n = len(mine)
        out = {"kind": "app", "windows": [c["address"] for c in mine], "act": "Close", "busy": "app", "quiet": "Not looked at",
               "where": title if n == 1 else f"{n} windows"}
        if all(c.startswith(("sami.", "panels.")) for c in classes):
            out.update(name=mine[0]["title"] if n == 1 else name, where=f"workspace {spot[0]}" if not spot[0].startswith("special") else "minimized")
        else:
            out["name"] = {"kitty": "Terminal"}.get(name, name) if name != "xdg-open" else title
        out["type"] = "panel" if all(c.startswith(("sami.", "panels.")) for c in classes) else "terminal" if name in ("kitty", "Terminal") else "app"
        out["class"] = mine[0]["class"]
        if any(c.startswith("code-term") for c in classes):   # (goes with its VS Code)
            return {**out, "name": "Terminal beside VS Code", "verdict": "waiting", "why": "Closes with its VS Code window", "act": ""}
        if out["type"] == "terminal" and (runs := [usage.label_of(p) for p in pids if usage.label_of(p).lstrip("-") not in SHELLS]):   # (closing it would end that)
            return {**out, "verdict": "used", "why": f"Runs {runs[0]}", "act": ""}
        if set(spot) & self.shown:
            out.update(verdict="used", why="In view")
        elif set(pids) & self.sound:
            out.update(verdict="used", why="Plays sound")
        elif all(c.startswith("sami.") for c in classes):
            out.update(verdict="waiting", why="Kept open for its workspace: shown at once when you go there")
        at = [self.focus[c["address"]] for c in mine if c["address"] in self.focus]
        if at:
            out["used"] = max(at)
        return out

    def root_service(self, name, leaf):
        unit = re.sub(r"(?:@.*)?\.service$", "", leaf)
        why, needs = ROOTS.get(unit, ("Part of the system", None))
        out = {"kind": "root", "name": {"warp-svc": "1.1.1.1 (WARP)", "libvirtd": "Virtual machines (libvirtd)"}.get(unit, name), "verdict": "system", "why": why, "unit": leaf}
        if needs == "containers":
            return {**out, "verdict": "used", "why": f"Runs {len(self.containers)} container{'s' * (len(self.containers) != 1)}"} if self.containers else \
                {**out, "verdict": None, "quiet": "No container runs", "act": "Stop"}
        if needs == "machines":
            on = any("machine.slice" in d["cg"] for d in self.procs.values())
            return {**out, "verdict": "used", "why": "A virtual machine runs"} if on else {**out, "verdict": None, "quiet": "No virtual machine runs", "act": "Stop"}
        if needs == "warp":
            return {**out, "verdict": "used", "why": "1.1.1.1 is on"} if os.path.exists("/sys/class/net/CloudflareWARP") else {**out, "verdict": "waiting"}
        if needs == "bluetooth" and not (os.path.isdir("/sys/class/bluetooth") and os.listdir("/sys/class/bluetooth")):
            return {**out, "verdict": None, "quiet": "This PC has no Bluetooth on", "act": "Stop"}
        return out

    def docker(self):
        """The containers: a Compose stack as one, by what `stacks` knows of it. Locked, Docker says nothing of them."""
        if not self.containers:
            return []
        of = lambda cgs: [p for p, d in self.procs.items() if d["cg"] in cgs]
        try:
            r = subprocess.run(["docker", "ps", "--no-trunc", "--format", '{{.ID}}\t{{.Names}}\t{{.Label "com.docker.compose.project"}}'],
                               capture_output=True, text=True, timeout=5)
        except (OSError, subprocess.SubprocessError):
            r = None
        if not r or r.returncode:
            n = len(self.containers)
            return [({"kind": "stack", "name": f"{n} container{'s' * (n != 1)}", "where": "Docker is locked", "id": "docker locked", "verdict": "waiting",
                      "why": "Unlock Docker in its panel to see whose they are"}, of(self.containers))]
        groups, out = {}, []
        for line in r.stdout.splitlines():
            cid, name, project = line.split("\t")
            groups.setdefault((project, "" if project else name), []).append(next((c for c in self.containers if cid in c), ""))
        stacks = _tool("stacks")
        known, seen = stacks.running(), stacks.load()
        for (project, name), cgs in groups.items():
            item = {"kind": "stack", "name": project or name, "where": f"Docker · {len(cgs)} container{'s' * (len(cgs) != 1)}", "act": "Stop",
                    "stack": project, "container": name, "id": f"docker {project or name}"}
            if project:
                root = stacks.project_root(known.get(project, ("", 0))[0] or "/")
                who = stacks.users(root) if root else []
                item.update({"verdict": "used", "why": f"{', '.join(who[:3])} work{'s' * (len(who) == 1)} in its project"} if who else
                            {"used": seen.get(project, {}).get("used", self.now), "quiet": "Nothing open in its project" if root else "Its project's folder is gone"})
            else:
                item.update(busy="quiet", quiet="No work")
            out.append((item, of(cgs)))
        return out

    def servers(self, found):
        """A command that is a dev server is judged as `devservers` does."""
        if not any(i["kind"] == "job" for i, _ in found):
            return
        dev = _tool("devservers")
        try:
            there, seen = dev.servers(), dev.load()
        except (OSError, subprocess.SubprocessError, ValueError, IndexError, KeyError):
            return
        for s in there:
            for i, pids in found:
                if i["kind"] == "job" and set(s["pids"]) & set(pids):
                    i.update(kind="server", name=f"{s['what']} on port {s['port']}", server=s["key"], id=f"server {s['project']} {s['what']}",
                             quiet="Nothing asked of it", busy="job")
                    if s["key"] in seen:
                        i["used"] = seen[s["key"]]["used"]

    def all(self):
        found = [(i, pids) for pids in units(self.procs, self.panes) if (i := self.judge(pids))]
        self.servers(found)
        return found + [(i, pids) for i, pids in self.docker() if pids]


def look():
    l = _Look()
    found, now = l.all(), l.now
    out = []
    with _state() as s:
        seen, fresh, limit = s["seen"], {}, s.get("after", AFTER) * 60
        kept = set(s.get("keep", []))
        for i, pids in found:
            first = pids[0]
            key = f"{first}:{l.procs[first]['start']}"
            cpu = sum(l.procs[p]["cpu"] for p in pids)
            was = seen.get(key) or {"used": now, "first": now, "cpu": cpu, "at": now, "pct": 0}
            rec = dict(was)
            if now - was["at"] >= GAP:
                rec.update(cpu=cpu, at=now, pct=max(0, cpu - was["cpu"]) / (now - was["at"]) * 100)
                if "busy" in i and rec["pct"] >= BUSY[i["busy"]] or cpu < was["cpu"] and i["kind"] in ("job", "server"):   # (something in it ended)
                    rec["used"] = now
            if i.get("verdict") == "used":
                rec["used"] = now
            known = i.pop("used", None)
            last = rec["used"] if known is None else max(known, rec["used"] if rec["used"] > rec["first"] else 0)   # (its own clock knows it from before it was first seen)
            fresh[key] = rec
            idle = max(0, now - last)
            quiet = i.pop("quiet", "Not used")
            i.update(key=key, idle=idle, cpu=rec["pct"], pids={p: l.procs[p]["start"] for p in pids}, mem=held(pids, l.procs), command=_command(first)[:400])
            i.setdefault("type", OF.get(i["kind"], i["kind"]))
            i["apps"] = [n for n in (i.get("class"), re.sub(r"^app-|(?:@.*)?\.service$", "", usage.unescaped(i.get("unit", ""))), os.path.basename(_exe(first))) if n] \
                if i["type"] in ("app", "background", "service") or i.get("class") == "kitty" else []
            i.setdefault("where", "")
            i.setdefault("act", "")
            i.setdefault("id", f"{i['kind']} {i['name']}")
            i["kept"] = i["id"] in kept
            if not i.get("verdict"):
                busy = rec["pct"] >= BUSY.get(i.get("busy"), 1e9)
                i["verdict"] = "used" if idle < limit else "unused"
                i["why"] = "Working" if busy else f"{quiet} for {span(idle)}" if idle >= 60 else "Used just now" if now - rec["first"] >= GAP else "Just seen: watched from now on"
                if i["verdict"] == "unused" and i["kept"]:
                    i["verdict"], i["why"] = "waiting", i["why"] + ". You keep it"
            out.append(i)
        s["seen"] = fresh   # (what ended is forgotten)
    return sorted(out, key=lambda i: -i["mem"])


# ---- stopping --------------------------------------------------------------------------------------------------
def _left(pids):
    now = processes()
    return [p for p, start in pids.items() if p in now and now[p]["start"] == start]


def _end(pids, force=False):
    """Asked to end, then looked at for 4 s: those still there. A number is only its own with the same start."""
    for p in _left(pids):
        try:
            os.kill(p, signal.SIGKILL if force else signal.SIGTERM)
        except OSError:
            pass
    till = time.time() + 4
    while (left := _left(pids)) and time.time() < till:
        time.sleep(.1)
    return left


def stop(item, force=False):
    """(done, what to say). Looked at again first: what has been used since stays."""
    i = next((i for i in look() if i["key"] == item["key"]), None)
    name = item["name"]
    if not i:
        return True, f"{name} had ended already"
    if item["verdict"] == "unused" and i["verdict"] != "unused" and not force:
        return False, f"{name} is in use again: left as it is"
    if not i["act"]:
        return False, f"{name}: {i['why']}"
    if i["kind"] == "thread":
        import lib
        why = lib.put_to_sleep(i["thread"])
        return not why, why or f"{name} sleeps: opening it wakes it, with its conversation"
    if i.get("windows"):
        for a in i["windows"]:
            request(f'dispatch hl.dsp.window.close({{ window = "address:{a}" }})')
        till = time.time() + 4
        while time.time() < till:
            if not {c["address"] for c in query("clients") or []} & set(i["windows"]):
                return True, f"{name} closed"
            time.sleep(.15)
        return False, f"{name} is still open: it may ask you something"
    if i.get("server"):
        return (True, f"{name} stopped") if _tool("devservers").stop(i["server"]) else (False, f"{name} isn't there any more")
    if i["kind"] == "stack":
        cmd = ["docker", "compose", "-p", i["stack"], "stop"] if i["stack"] else ["docker", "stop", i["container"]]
    elif i.get("unit"):   # root's: systemd asks for your password
        cmd = ["systemctl", *([] if i["kind"] == "root" else ["--user"]), "stop", i["unit"]]
    else:
        left = _end(i["pids"], force)
        return (False, f"{name} didn't stop when asked") if left else (True, f"{name} stopped")
    r = subprocess.run(cmd, capture_output=True, text=True)
    back = {"root": ", until something needs it or the PC restarts", "service": " until you log in again"}.get(i["kind"], "")
    return (True, f"{name} stopped{back}") if r.returncode == 0 else (False, f"{name}: {(r.stderr.strip().splitlines() or ['it could not be stopped'])[-1]}")


# ---- the timer, the command -----------------------------------------------------------------------------------
SERVICE = """[Unit]
Description=unused: notes when everything running was last used (see unused)

[Service]
Type=oneshot
ExecStart=%h/.local/bin/unused check
# its notification waits for an answer after the check has ended
KillMode=process
"""
TIMER = """[Unit]
Description=unused check every 10 minutes

[Timer]
OnBootSec=5min
OnUnitActiveSec=10min

[Install]
WantedBy=timers.target
"""


def check():
    """One look; told once a day when what's unused holds a lot. Dev servers and stacks have questions of their own."""
    idle = [i for i in look() if i["verdict"] == "unused" and i["kind"] not in ("server", "stack")]
    total = sum(i["mem"] for i in idle)
    with _state() as s:
        if total < TELL or not s.get("notify", True) or time.time() - s.get("told", 0) < 86400:
            return
        s["told"] = time.time()
    subprocess.Popen([os.path.join(REPO, "local", "bin", "unused"), "tell", f"{size(total)} held by things you don't use",
                      ", ".join(i["name"] for i in idle[:3]) + (f" and {len(idle) - 3} more" if len(idle) > 3 else "")],
                     start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def tell(title, words):
    r = subprocess.run(["notify-send", "-a", "unused", "-i", "system-run", "--action=look=Look", "--wait", title, words], capture_output=True, text=True)
    if r.stdout.strip() == "look":
        subprocess.Popen([os.path.join(HERE, "unusedgui.py")], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def show():
    every = look()
    for verdict, title in (("unused", "Unused"), ("waiting", "Standby"), ("used", "In use"), ("system", "System")):
        its = [i for i in every if i["verdict"] == verdict]
        print(f"\n{title} ({len(its)}, {size(sum(i['mem'] for i in its))})")
        for i in its:
            print(f"  {size(i['mem']):>10}  {i['name'][:34]:34}  {i['where'][:38]:38}  {i['why']}")


def enable():
    units_, changed = os.path.expanduser("~/.config/systemd/user"), False
    os.makedirs(units_, exist_ok=True)
    for unit, text in (("unused.service", SERVICE), ("unused.timer", TIMER)):   # (install.sh runs this on every dotsync)
        path = os.path.join(units_, unit)
        if usage.read(path) != text:
            with open(path, "w") as f:
                f.write(text)
            changed = True
    if changed:
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    if changed or subprocess.run(["systemctl", "--user", "is-enabled", "-q", "unused.timer"]).returncode:
        subprocess.run(["systemctl", "--user", "enable", "--now", "unused.timer"], check=True)
    print("unused: what runs is looked at every 10 min")


def disable():
    subprocess.run(["systemctl", "--user", "disable", "--now", "unused.timer"])


def main(argv):
    cmd = argv[0] if argv else "show"
    if cmd == "tell" and len(argv) == 3:
        return tell(*argv[1:])
    actions = {"show": show, "check": check, "enable": enable, "disable": disable}
    if cmd not in actions:
        sys.exit("usage: unused [show | check | enable | disable]")
    actions[cmd]()
