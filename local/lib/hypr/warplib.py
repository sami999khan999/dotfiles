#!/usr/bin/env python3
# warplib.py — Cloudflare's 1.1.1.1 client (warp-cli, the warp-svc system service) for our own UI: the Network
# panel's switch and the bar's hub row. Cloudflare's tray app stays off (setup/install.sh masks it).
#
#   warplib.py toggle   on / off (the hub row's right-click)
#   warplib.py bar      waybar JSON, a line per change (custom/warp)
#
# Two modes: "warp" (everything through Cloudflare's tunnel) and "doh" (only DNS, encrypted, no tunnel). The
# service remembers on / off and the mode by itself, across reboots. follow() is its own event stream: no polling.
import json, shutil, subprocess, sys, threading

MODES = [("warp", "WARP"), ("doh", "DNS only")]
WHAT = {"warp": "All traffic through Cloudflare", "doh": "Only DNS, encrypted"}
ICON = "\U000f0582"


def installed():
    return shutil.which("warp-cli") is not None


def cli(*args):
    """(ok, output) of one warp-cli command."""
    try:
        p = subprocess.run(["warp-cli", *args], capture_output=True, text=True, timeout=20)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return p.returncode == 0, (p.stdout if p.returncode == 0 else p.stderr or p.stdout).strip()


def mode():
    """The mode the service is set to ("warp", "doh", or another one set from a terminal)."""
    ok, out = cli("-j", "settings")
    try:
        return json.loads(out)["settings"]["operation_mode"] if ok else ""
    except (ValueError, KeyError, TypeError):
        return ""


def status():
    """Connected, Connecting, Disconnected…; "" when the service doesn't answer."""
    ok, out = cli("-j", "status")
    try:
        return json.loads(out).get("status", "") if ok else ""
    except (ValueError, AttributeError):
        return ""


def is_on(state):
    return state in ("Connected", "Connecting")


def switch(on):
    """Turn it on or off: "" or what went wrong."""
    ok, out = cli("connect" if on else "disconnect")
    if ok:
        return ""
    if "registration" in out.lower():   # a new PC: Cloudflare's terms are the user's to accept
        return "Not registered: run warp-cli registration new"
    return out.splitlines()[0] if out else "warp-cli failed"


def set_mode(value):
    """Change the mode (the service reconnects by itself if it's on): "" or what went wrong."""
    ok, out = cli("mode", value)
    return "" if ok else (out.splitlines()[0] if out else "warp-cli failed")


class Follow:
    """on_change(status, mode) now and on every change, from a thread of its own, until stop()."""

    def __init__(self, on_change):
        self.on_change, self.proc, self.ended = on_change, None, threading.Event()
        self.lock = threading.Lock()
        threading.Thread(target=self.run, daemon=True).start()

    def stop(self):
        with self.lock:
            self.ended.set()
            if self.proc:
                self.proc.terminate()

    def run(self):
        pause = 5
        while not self.ended.is_set():
            with self.lock:
                if self.ended.is_set():
                    return
                # setpriv: it ends with us however we end (a closed popup, a bar restarted), never left behind
                self.proc = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "warp-cli", "-j", "-l", "status"],
                                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
            last, current = None, ""
            for line in self.proc.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if last is None or event.get("update") == "SettingsUpdated":
                    current = mode()
                now = (event.get("status") or (last[0] if last else ""), current)
                if now != last and not self.ended.is_set():   # connecting comes as a dozen steps
                    last = now
                    self.on_change(*now)
            self.proc.wait()
            if self.ended.is_set():
                return
            if last:
                pause = 5
            self.on_change("", "")   # the service stopped or isn't running: look again, ever less often
            self.ended.wait(pause)
            pause = min(pause * 2, 300)


def bar_line(state, current):
    name = dict(MODES).get(current, current)
    if not state:
        text, sub = "Unavailable", "Its service isn't running"
    elif state == "Connected":
        text, sub = name, WHAT.get(current, "Connected")
    elif state == "Disconnected":
        text, sub = "Off", f"{name} when on"
    else:
        text, sub = name, f"{state}…"
    tip = (f"<b>1.1.1.1</b> · {text}\n<span alpha='55%'>{sub}</span>\n"
           "<span alpha='55%'>Click: network · Right-click: on / off</span>")
    return json.dumps({"text": ICON, "class": "on" if state == "Connected" else "off", "tooltip": tip})


def main():
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if not installed():
        return   # no output: the bar's module stays hidden
    if what == "toggle":
        error = switch(not is_on(status()))
        if error:
            subprocess.run(["notify-send", "-a", "1.1.1.1", "1.1.1.1", error])
    elif what == "bar":
        done = threading.Event()

        def show(state, current):
            try:
                print(bar_line(state, current), flush=True)
            except OSError:   # the bar went
                done.set()
        follow = Follow(show)
        try:
            done.wait()
        finally:
            follow.stop()
    else:
        sys.exit("usage: warplib.py toggle | bar")


if __name__ == "__main__":
    main()
