#!/usr/bin/env python3
# closedlib.py — the windows closed since the login, and opening them again where they were (Ctrl + Shift + T
# for the whole desktop).
#   closedlib.py watch           the service (closed-windows.service): follows Hyprland's events, no polling
#   closedlib.py reopen [id…]    Super + Z: the last one closed, with those closed together with it; or these
#   closedlib.py show            print the list
#
# A closed window can't be asked anything any more (its process may be gone), so the service knows every open
# one beforehand: its workspace, title, command, and a terminal's folder, read again at each change of its title
# (the shell sets it at every prompt). Closed, it becomes one of sessionlib's items, what Setups opens windows
# from. Only Chrome is read afterwards: its session file says which tabs a closed window had.
# The list is CLOSED, in the runtime directory: this login's, never on disk, never synced. Popups, panels and the
# kitty beside a VS Code window aren't kept (sessionlib.SKIP), nor is anything of an incognito window.
#
# It notes when each window was last in front, too (FOCUS, by address only), for the Unused panel.
#
# It also puts your Chrome before the hidden ones agents test with (setup/systemd/chrome-cpu.conf): a Chrome with
# a window gets YOURS as its share of a busy CPU, as only what follows the windows can tell them apart.
import fcntl, glob, json, os, re, subprocess, sys, threading, time, uuid
from contextlib import contextmanager

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sessionlib, usage
from sessionlib import CHROME, CODE, RUNTIME
from hyprsock import follow, query

FOCUS = os.path.join(RUNTIME, "focus.json")     # {session, windows: {address: when it was last in front}}: what the Unused panel goes by
CLOSED = os.path.join(RUNTIME, "closed.json")   # {session, windows: [{id, at, pid, item}]}, oldest first
KEEP = 20          # windows remembered
TOGETHER = 2       # seconds between two closes that count as one (a mass close comes back in one go)
SUFFIX = " - Google Chrome"
YOURS = 400        # CPUWeight of a Chrome with a window (the others: 20)
CHROME_WRITES = 3  # Chrome writes its session file up to 2.5 s late


# ---- the list ----------------------------------------------------------------------------------------------
@contextmanager
def locked(name):
    os.makedirs(RUNTIME, mode=0o700, exist_ok=True)
    with open(os.path.join(RUNTIME, name + ".lock"), "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def load():
    """The windows closed in this Hyprland session, oldest first (another session's list doesn't count)."""
    try:
        kept = json.load(open(CLOSED))
        return kept["windows"] if kept["session"] == os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else []
    except (OSError, ValueError, KeyError):
        return []


def last_looked():
    """{window's address: when it was last in front}, of this Hyprland session."""
    try:
        with open(FOCUS) as f:
            kept = json.load(f)
        return kept["windows"] if kept["session"] == os.environ.get("HYPRLAND_INSTANCE_SIGNATURE") else {}
    except (OSError, ValueError, KeyError):
        return {}


def change(fn):
    """The list through fn(windows) -> windows, whole at once for whoever reads it: the service, Super + Z and
    the panel all change it."""
    with locked("closed"):
        windows = fn(load())[-KEEP:]
        with open(os.open(CLOSED + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"session": os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"), "windows": windows}, f)
        os.replace(CLOSED + ".tmp", CLOSED)


def clear():
    change(lambda windows: [])


def groups():
    """The list as groups of windows closed together, the newest first (in a group too)."""
    out = []
    for w in reversed(load()):
        if out and out[-1][-1]["at"] - w["at"] <= TOGETHER:
            out[-1].append(w)
        else:
            out.append([w])
    return out


# ---- the service -------------------------------------------------------------------------------------------
class Watch:
    def __init__(self):
        self.open = {}      # address -> what's known of an open window
        self.taken = set()  # Chrome's closed windows already matched to one of ours (their closing times)
        self.first = set()  # the scopes of Chromes put first
        self.lock = threading.RLock()   # Chrome's second look runs on a timer's thread
        self.looked, self.front = last_looked(), None   # address -> when it was last in front; the one that is

    def catch_up(self):
        """Every open window, as the service starts or Hyprland's socket comes back."""
        with self.lock:
            self.open = {}
            self.read_clients()
            there = {c["address"] for c in query("clients") or []}   # (one never looked at since: from now)
            self.looked = {a: self.looked.get(a, time.time()) for a in there}
            self.in_front((query("activewindow") or {}).get("address"))

    def in_front(self, addr):
        """Another window has the keyboard: the one before was looked at until now."""
        now = time.time()
        for a in (self.front, addr):
            if a:
                self.looked[a] = now
        self.front = addr
        os.makedirs(RUNTIME, mode=0o700, exist_ok=True)
        with open(os.open(FOCUS + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"session": os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"), "windows": self.looked}, f)
        os.replace(FOCUS + ".tmp", FOCUS)

    def read_clients(self):
        for c in query("clients") or []:
            addr = c["address"]
            if c.get("class") == CHROME:
                self.put_first(c["pid"])
            if addr in self.open or not c.get("class") or c["class"].startswith(sessionlib.SKIP):
                continue
            win = {"class": c["class"], "title": c["title"], "pid": c["pid"], "workspace": c["workspace"]["name"]}
            if win["class"] == "kitty":
                win["cwd"] = sessionlib.shell_cwd(c["pid"])
            elif win["class"] not in (CHROME, "agentmux", *CODE):
                win["name"] = sessionlib.name_of(c)
                win["argv"], win["cwd"] = command(c)
            self.open[addr] = win

    def put_first(self, pid):
        """The Chrome of this window before the hidden ones, once per Chrome (until it quits)."""
        scope = os.path.basename(usage.cgroup_of(pid) or "")
        if scope in self.first or not re.fullmatch(r"app-com\.google\.Chrome-\d+\.scope", scope):
            return
        r = subprocess.run(["systemctl", "--user", "set-property", "--runtime", scope, f"CPUWeight={YOURS}"], capture_output=True)
        if r.returncode == 0:
            self.first.add(scope)

    def events(self, lines):
        with self.lock:
            for line in lines:
                name, _, data = line.decode(errors="replace").partition(">>")
                if name == "openwindow":
                    self.read_clients()
                    self.splash(self.open.get("0x" + data.split(",", 1)[0]))
                elif name == "windowtitlev2":
                    addr, _, title = data.partition(",")
                    self.titled(self.open.get("0x" + addr), title)
                elif name == "movewindowv2":
                    addr, _id, ws = data.split(",", 2)
                    if "0x" + addr in self.open:
                        self.open["0x" + addr]["workspace"] = ws
                elif name == "activewindowv2":
                    self.in_front("0x" + data if data else None)
                elif name == "closewindow":
                    self.looked.pop("0x" + data, None)
                    if self.front == "0x" + data:
                        self.front = None
                    win = self.open.pop("0x" + data, None)
                    if win:
                        self.closed(win)

    def titled(self, win, title):
        if not win:
            return
        if win["class"] == "kitty":   # a new prompt, maybe in another folder; gone already: the last one known
            win["cwd"] = sessionlib.shell_cwd(win["pid"]) or win.get("cwd")
        if win["class"] not in CODE or sessionlib.code_folder_name(title):
            win["title"] = title

    def splash(self, win):
        """A window of a process that closed another moments ago (Discord's updater, then Discord): that one
        wasn't closed by you."""
        if win and win.get("argv"):
            now = time.time()
            if any(w["pid"] == win["pid"] and now - w["at"] < 10 for w in load()):
                change(lambda ws: [w for w in ws if w["pid"] != win["pid"] or now - w["at"] >= 10])

    def closed(self, win):
        cls, ws, at = win["class"], win["workspace"], time.time()
        if cls == CHROME:
            return self.chrome_closed(win, at)
        if cls in CODE:
            item = sessionlib.make_item("code", cls, ws, folder=sessionlib.resolve_folder(
                sessionlib.code_folder_name(win["title"])))
        elif cls == "kitty":
            item = sessionlib.make_item("kitty", cls, ws, cwd=win.get("cwd"))
        elif cls == "agentmux":
            item = sessionlib.make_item("agentmux", cls, ws, project=sessionlib.agentmux_project())
        elif win.get("argv"):
            item = sessionlib.make_item("app", cls, ws, name=win["name"], argv=win["argv"], cwd=win["cwd"])
        else:
            return
        self.remember(uuid.uuid4().hex[:12], at, win, item)

    def remember(self, wid, at, win, item):
        entry = {"id": wid, "at": at, "pid": win["pid"], "item": item}
        change(lambda ws: sorted(ws + [entry], key=lambda w: w["at"]))

    # ---- Chrome ----
    def chrome_closed(self, win, at):
        """Its tabs as the session file has them now, so Super + Z works at once, then again when Chrome has
        written the close: what it had to the last tab. An incognito window is never in that file: not kept."""
        if win["title"].endswith("(Incognito)"):
            return
        wid = uuid.uuid4().hex[:12]
        item = self.chrome_item(win, self.still_listed(win))
        if item:
            self.remember(wid, at, win, item)
        timer = threading.Timer(CHROME_WRITES, self.chrome_again, (wid, win, at, bool(item)))
        timer.daemon = True
        timer.start()

    def chrome_again(self, wid, win, at, kept):
        with self.lock:
            found = self.just_closed(win, at) or (None if kept else self.still_listed(win))
            item = self.chrome_item(win, found)
            if item and kept:   # opened again meanwhile: it isn't in the list any more, and stays out
                change(lambda ws: [dict(w, item=item) if w["id"] == wid else w for w in ws])
            elif item:
                self.remember(wid, at, win, item)

    def session_file(self):
        files = glob.glob(os.path.join(sessionlib.chrome_sessions(), "Session_*"))
        return max(files, key=os.path.getmtime) if files else None

    def still_listed(self, win):
        """The window in the file's open ones: the one showing its title that isn't another open window's."""
        path = self.session_file()
        others = [w["title"] for w in self.open.values() if w["class"] == CHROME]
        found = []
        for w in (sessionlib.chrome_session(path) if path else None) or []:
            title = (w["title"] or "") + SUFFIX
            if title in others:
                others.remove(title)
            elif title == win["title"]:
                found.append(w)
        return found[0] if found else None

    def just_closed(self, win, at):
        """The window among those the file says closed at that moment: by its title, else the only one."""
        path = self.session_file()
        near = [w for w in (sessionlib.chrome_session(path, closed=True) if path else None) or []
                if abs(w["closed"] - at) < CHROME_WRITES and w["closed"] not in self.taken]
        found = next((w for w in near if any((t["title"] or "") + SUFFIX == win["title"] for t in w["tabs"])),
                     near[0] if len(near) == 1 else None)
        if found:
            self.taken.add(found["closed"])
        return found

    def chrome_item(self, win, found):
        tabs = [t for t in (found or {}).get("tabs", []) if t["url"] and not t["url"].startswith("chrome://newtab")]
        if not tabs:   # nothing but a new tab: nothing to bring back
            return None
        return sessionlib.make_item("chrome", CHROME, win["workspace"], urls=[t["url"] for t in tabs], groups=[],
                                    pinned=[i for i, t in enumerate(tabs) if t["pinned"]],
                                    title=win["title"].removesuffix(SUFFIX))


def command(client):
    """(argv, folder) that starts an app's window again: its workspace group's command, a Chrome app by its id,
    else how its process was started."""
    argv = sessionlib.group_command(client["class"])
    if argv:
        return argv, None
    if client["class"].startswith("chrome-"):
        app = re.fullmatch(r"chrome-([a-p]{32})-(.+)", client["class"])
        return (["google-chrome-stable", f"--profile-directory={app[2].replace('_', ' ')}", f"--app-id={app[1]}"]
                if app else None), None
    try:
        return (open(f"/proc/{client['pid']}/cmdline").read().split("\0")[:-1],
                os.readlink(f"/proc/{client['pid']}/cwd"))
    except OSError:
        return None, None


# ---- opening again -----------------------------------------------------------------------------------------
def start_reopen(ids):
    """reopen(ids) in a transient unit (the panel closes meanwhile). False if it couldn't start."""
    return subprocess.run(["systemd-run", "--user", "--quiet", "--collect", "-p", "KillMode=process", sys.executable,
                           os.path.abspath(__file__), "reopen", *ids], capture_output=True).returncode == 0


def say(text):
    subprocess.run(["notify-send", "-t", "2000", "Recently closed", text], capture_output=True)


def reopen(ids):
    """These, or the last ones closed together: each on its workspace, then you're taken to the last. One reopen
    at a time: each waits for its window, which another one opening the same app would take for its own."""
    with locked("reopen"):
        if not ids:
            ids = [w["id"] for w in next(iter(groups()), [])]
        windows = [w for w in load() if w["id"] in ids]
        if not windows:
            return say("nothing to reopen")
        change(lambda ws: [w for w in ws if w["id"] not in ids])
        at = None
        for w in windows:
            addr = open_again(w["item"])
            at = addr or at
            if not addr:   # it can be tried again
                change(lambda ws, w=w: sorted(ws + [w], key=lambda x: x["at"]))
                say(f"{w['item']['name']} didn't open")
        if at:
            sessionlib.wsgroups.dispatch(f'hl.dsp.focus({{ window = "address:{at}" }})')


def open_again(item):
    """Its window's address, or None. One that's open already (the VS Code folder, a single-window app
    that only comes forward) is that window."""
    def theirs():
        return [c for c in query("clients") or [] if c["class"] == item["class"]]
    if item["kind"] == "code" and item.get("folder"):
        name = os.path.basename(item["folder"])
        same = next((c for c in theirs() if sessionlib.code_folder_name(c["title"]) == name), None)
        if same:
            return same["address"]
    opened = []
    sessionlib.open_gently(item, lambda: False, opened=opened, timeout=20, settle=0)
    if opened:
        return opened[0]
    there = theirs() if item["kind"] in ("app", "agentmux") else []
    return there[0]["address"] if there else None


def main(argv):
    if argv[:1] == ["watch"]:
        watch = Watch()
        follow(watch.events, watch.catch_up)
    elif argv[:1] == ["reopen"]:
        reopen(argv[1:])
    elif argv[:1] == ["show"]:
        for group in groups():
            for w in group:
                it = w["item"]
                print(time.strftime("%H:%M:%S", time.localtime(w["at"])), w["id"], f"[{it['workspace']}]", it["name"],
                      it.get("detail", ""))
    else:
        print("usage: closedlib.py watch|reopen [id…]|show")
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
