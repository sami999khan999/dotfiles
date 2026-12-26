"""command.py — `my-chrome status | stop | ask-again | off | on | forget | block` (local/bin/my-chrome says what they do)."""
import json
import os
import socket
import sys

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "downloads")]
import host
import rules

POLICY = "/etc/opt/chrome/policies/managed/downloads.json"      # our extension: system/root-setup.sh


def tell(op):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(10)
            s.connect(f"{host.RUN}/sock")
            s.sendall(json.dumps({"op": op}).encode() + b"\n")
            return json.loads(s.makefile().readline())
    except (OSError, ValueError):
        return None


def show(state):
    import downloads
    try:
        ext_id = open(f"{downloads.EXT_DIR}/id").read().strip()
    except OSError:
        ext_id = ""
    try:
        installed = bool(ext_id) and ext_id in open(POLICY).read()
    except OSError:
        installed = False
    if os.path.exists(host.OFF):
        print("switched off: no agent can use your Chrome (my-chrome on)")
    if state:
        print(f"connected: extension {state['version']}, stop: {state.get('shortcut') or 'no key set (chrome://extensions/shortcuts)'}")
    elif not ext_id:
        print("not packed for this PC yet: downloads enable")
    elif not installed:
        print("Chrome doesn't have the extension yet: run  pkexec ~/dotfiles/system/root-setup.sh")
    else:
        print("not connected: Chrome is closed, or the extension is switched off or still installing")
    for s in (state or {}).get("sessions", []):
        print(f"  {s['agent']} in {s['project']}: {s['tabs']} tab(s){', stopped' if s['stopped'] else ''}")
    sites = host.load_sites()
    print("always allowed: " + (", ".join(sites["always"]) or "none"))
    print("blocked by you: " + (", ".join(sites["blocked"]) or "none") + f" (and {len(rules.BLOCKED)} built in, and banks)")


def change(name, always):
    name = rules.site(name if "://" in name else "https://" + name)
    if not name:
        return "not a site"
    d = host.load_sites()
    d["always"] = [s for s in d["always"] if s != name]
    d["blocked"] = [s for s in d["blocked"] if s != name] + ([] if always else [name])
    host.save_sites(d)
    print(f"{name}: " + ("asked about again" if always else "blocked"))


def main(argv):
    cmd = argv[1]
    if cmd == "status":
        show(tell("status"))
    elif cmd == "stop":
        print("stopped" if tell("stop") else "nothing to stop: not connected")
    elif cmd == "ask-again":
        print("agents can ask again about what you said no to" if tell("ask-again") else "nothing to do: not connected")
    elif cmd in ("forget", "block") and len(argv) == 3:
        return change(argv[2], cmd == "forget")
    elif cmd == "off":
        os.makedirs(os.path.dirname(host.OFF), exist_ok=True)
        open(host.OFF, "w").close()
        tell("stop")
        print("off: no agent can use your Chrome until `my-chrome on` (downloads and the rest go on)")
    elif cmd == "on":
        if os.path.exists(host.OFF):
            os.remove(host.OFF)
        print("on: agents can ask again")
    else:
        return "usage: my-chrome [status | stop | ask-again | off | on | forget <site> | block <site>]"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
