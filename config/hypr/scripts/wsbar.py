#!/usr/bin/env python3
"""wsbar.py — state for waybar's workspace buttons (custom/ws1 … custom/ws10).

Why not waybar's hyprland/workspaces: its click sends the legacy `dispatch workspace N`, which the
Lua config rejects, so the buttons did nothing. Each custom/wsN button runs a Lua dispatch on click
instead, and reads its look from a small file this daemon keeps current:

    $XDG_RUNTIME_DIR/wsbar/N.json   {"text": icon, "class": "active|occupied|empty|urgent"}

After a change it signals waybar, a signal per button (SIGRTMIN+16 … +25 for 1 … 10), so only the ones that
changed re-read their file: a process each. The buttons have no tooltip: GTK hides a tooltip on every click, so it blinked
while clicking a button to cycle its windows (the group count by the title shows the same).
Started by waybar itself (custom/wsbar, which prints nothing and stays hidden).
"""
import json, os, signal, sys, time

WORKSPACES = range(1, 11)
CONF = os.path.expanduser("~/.config/hypr/workspaces.conf")
RUN = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "wsbar")
SIGNAL = 15   # + the workspace's number
REFRESH = (b"workspace", b"createworkspace", b"destroyworkspace", b"focusedmon", b"openwindow",
           b"closewindow", b"movewindow", b"urgent", b"configreloaded")


sys.path.insert(0, os.path.expanduser("~/.local/lib/hypr"))
from hyprsock import follow, query as hypr   # the socket, not a hyprctl process per question
import waybarsig


last = None    # what the buttons show now, to skip updates that change nothing
glyphs = None  # workspaces.conf's icons, read again after a config reload (Settings saves, then reloads)


def icons():
    """Each workspace's glyph: the 6th column of workspaces.conf (it moves with its app when the
    workspaces are reordered in Settings)."""
    out = {}
    try:
        for line in open(CONF):
            parts = [p.strip() for p in line.split("|")]
            if not line.lstrip().startswith("#") and len(parts) > 5 and parts[0].isdigit() and parts[5]:
                out[int(parts[0])] = parts[5]
    except OSError:
        pass
    return out


def write(urgent):
    global last, glyphs
    if glyphs is None:
        glyphs = icons()
    active = (hypr("activeworkspace") or {}).get("id")
    counts = {w["id"]: w.get("windows", 0) for w in hypr("workspaces") or []}
    urgent.discard(active)
    states = {}
    for ws in WORKSPACES:
        n = counts.get(ws, 0)
        cls = "active" if ws == active else "urgent" if ws in urgent else "occupied" if n else "empty"
        states[ws] = {"text": glyphs.get(ws, str(ws % 10)), "class": cls}
    if states == last:
        return
    changed = {ws: state for ws, state in states.items() if not last or last[ws] != state}
    last = states
    for ws, state in changed.items():
        path = os.path.join(RUN, f"{ws}.json")
        with open(path + ".tmp", "w") as f:
            json.dump(state, f, ensure_ascii=False)
        os.replace(path + ".tmp", path)  # a button never reads a half-written file
    for ws in changed:
        waybarsig.send(SIGNAL + ws)


def main():
    os.makedirs(RUN, exist_ok=True)
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    urgent = set()

    def events(lines):
        global glyphs
        changed = False
        for e in lines:
            kind, _, arg = e.partition(b">>")
            if kind == b"urgent":  # remember which workspace holds the urgent window
                addr = "0x" + arg.decode(errors="ignore")
                for c in hypr("clients") or []:
                    if c.get("address") == addr:
                        urgent.add(c["workspace"]["id"])
            if kind == b"configreloaded":
                glyphs = None
            changed |= kind in REFRESH
        if changed:
            time.sleep(0.02)  # let a burst of events (move + focus) settle
            write(urgent)
    follow(events, lambda: write(urgent))


if __name__ == "__main__":
    main()
