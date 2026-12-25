#!/usr/bin/env python3
# notifications.py — the notification log, the bell beside the clock (waybar custom/notifications) and
# do not disturb. The panel (Super + Ctrl + N, or a click on the bell) is local/lib/panels/notifgui.py.
#
#   notifications.py log          swaync's script (config/swaync/config.json): keep that notification in the log
#   notifications.py bar          the bell for waybar (signal 10): unread or not, silenced or not
#   notifications.py seen         everything is read (the panel opened)
#   notifications.py dismiss <n>… take some out of the log (and off the screen if it's still there)
#   notifications.py clear        empty the log, dismiss what's on screen
#   notifications.py dnd [on|off|toggle]   do not disturb (swaync's)
#   notifications.py restore      show the last one again (its text: what it could do is gone with it)
#
# swaync only pops them up (config.json: "popup-only"), so the log is ours: ~/.local/state/notifications.json,
# the last LIMIT, newest last. Nothing polls: swaync runs `log` per notification (its details are in the
# environment, SWAYNC_*), which signals waybar.
import fcntl, html, json, os, re, subprocess, sys, time

LOG = os.path.expanduser("~/.local/state/notifications.json")
LIMIT = 200
SWAYNC = os.path.expanduser("~/.config/swaync/config.json")
DND_APP = "Do not disturb"   # the app name of its own confirmations (dnd), left out of the log
BELL, UNREAD, SILENCED = "\U000f009a", "\U000f116b", "\U000f009b"   # bell, bell with a dot, bell crossed out


def load():
    try:
        with open(LOG) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"items": [], "seen": 0}


def change(fn):
    """Run fn(log) under a lock (two can be logged at once) and save what it leaves."""
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG + ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = load()
        fn(data)
        data["items"] = data["items"][-LIMIT:]
        tmp = f"{LOG}.{os.getpid()}"
        with open(tmp, "w") as f:   # a plain file in ~/.local/state, not a dotfiles link
            json.dump(data, f)
        os.replace(tmp, LOG)
    signal_bar()


def signal_bar():
    sys.path.insert(0, os.path.expanduser("~/.local/lib/hypr"))
    import waybarsig   # waybar's pid, not a pkill process
    waybarsig.send(10)


def swaync(*args):
    """swaync-client's answer; "" when swaync isn't running (-sw: don't wait for it)."""
    try:
        r = subprocess.run(["swaync-client", "-sw", *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def close(nid):
    """Take a notification off the screen; whoever sent it and waits for an answer is told it's closed."""
    subprocess.run(["busctl", "--user", "call", "org.freedesktop.Notifications", "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications", "CloseNotification", "u", str(nid)], capture_output=True)


def silenced():
    return swaync("-D") == "true"


def hidden(app):
    """True for an app hidden in Settings (an "ignored" rule in swaync's config)."""
    try:
        with open(SWAYNC) as f:
            rules = json.load(f).get("notification-visibility", {}).values()
    except (OSError, ValueError):
        return False
    return any(r.get("state") == "ignored" and re.search(r.get("app-name", "$^"), app) for r in rules)


def log():
    env = os.environ.get
    nid, app = env("SWAYNC_ID", ""), env("SWAYNC_APP_NAME", "")
    if not nid.isdigit() or app == DND_APP:   # do not disturb's own "on / silenced": not worth keeping
        return
    # swaync never says "closed" for one it doesn't show, so a sender waiting for an answer (notify-send -A)
    # would wait for good; and it shows critical ones even when silenced
    if silenced() or hidden(app):
        close(nid)
    item = {"id": int(nid), "app": app, "summary": env("SWAYNC_SUMMARY", ""), "body": env("SWAYNC_BODY", ""),
            "urgency": env("SWAYNC_URGENCY", "normal").lower(), "time": time.time()}
    if app == "agentmux" and env("SWAYNC_CATEGORY", "").startswith("agentmux."):   # its thread; its words without their markup
        item["thread"] = env("SWAYNC_CATEGORY")[9:]
        item["body"] = html.unescape(re.sub(r"</?(span|tt)\b[^>]*>", "", item["body"]))
    elif env("SWAYNC_CATEGORY", "").startswith("file."):   # the picture it's about (screenshot.sh)
        item["file"] = env("SWAYNC_CATEGORY")[5:]
    # swaync's ids restart with it: the log's own key is the time it came, unique enough
    change(lambda d: d["items"].append(item))


def unread(data=None):
    data = data or load()
    return sum(1 for i in data["items"] if i["time"] > data.get("seen", 0))


def bar():
    data = load()
    n = unread(data)
    if silenced():
        text, cls, tip = SILENCED, "silenced", "<b>Do not disturb</b>\nNotifications are silenced"
    elif n:
        text, cls, tip = UNREAD, "unread", f"<b>Notifications</b>\n{n} new"
    else:
        text, cls, tip = BELL, "", "<b>Notifications</b>\nNothing new"
    tip += "\n<span alpha='55%'>Click: notifications · Right-click: do not disturb</span>"
    print(json.dumps({"text": text, "class": cls, "tooltip": tip}, ensure_ascii=False))


def seen():
    change(lambda d: d.update(seen=time.time()))


def dismiss(*keys):
    """keys: the items' times (the panel's handle on them)."""
    keys = {str(k) for k in keys}

    def drop(d):
        for i in [i for i in d["items"] if str(i["time"]) in keys]:
            close(i["id"])
            d["items"].remove(i)
    change(drop)


def clear():
    swaync("--close-all")
    change(lambda d: d.update(items=[], seen=time.time()))


def dnd(how="toggle"):
    on = {"on": True, "off": False}.get(how, not silenced())
    swaync("--dnd-on" if on else "--dnd-off")
    subprocess.run(["notify-send", "-a", DND_APP, "-u", "low", "-h", "boolean:SWAYNC_BYPASS_DND:true",
                    "\U000f009b  Notifications silenced" if on else "\U000f009a  Notifications on"])
    signal_bar()


def restore():
    items = load()["items"]
    if items:
        i = items[-1]
        subprocess.run(["notify-send", "-a", i["app"] or "notify-send", "-h", "boolean:SWAYNC_NO_SCRIPT:true",
                        "--", i["summary"] or i["app"], i["body"]])


def main(argv):
    cmd, args = (argv[1] if len(argv) > 1 else "bar"), argv[2:]
    {"log": log, "bar": bar, "seen": seen, "restore": restore, "dismiss": lambda: dismiss(*args),
     "clear": clear, "dnd": lambda: dnd(args[0] if args else "toggle")}.get(cmd, bar)()


if __name__ == "__main__":
    main(sys.argv)
