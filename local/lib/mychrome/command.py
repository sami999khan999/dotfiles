"""command.py — `my-chrome status | stop | ask-again | off | on | forget | block` (local/bin/my-chrome says what they do)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import host
import rules
import state
from state import tell


def show(now):
    if not state.is_on():
        print("switched off: no agent can use your Chrome (my-chrome on)")
    if now:
        print(f"connected: extension {now['version']}, stop: {now.get('shortcut') or 'no key set (chrome://extensions/shortcuts)'}")
    else:
        print(f"not connected: {state.why_not()}")
    for s in (now or {}).get("sessions", []):
        print(f"  {s['agent']} in {s['project']}: {s['tabs']} tab(s){', stopped' if s['stopped'] else ''}")
    sites = host.load_sites()
    print("always allowed: " + (", ".join(sites["always"]) or "none"))
    print("blocked by you: " + (", ".join(sites["blocked"]) or "none") + f" (and {len(rules.BLOCKED)} built in, and banks)")


def change(name, always):
    try:
        name = state.put_site(name, None if always else "blocked")
    except ValueError as e:
        return str(e)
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
        state.turn(False)
        print("off: no agent can use your Chrome until `my-chrome on` (downloads and the rest go on)")
    elif cmd == "on":
        state.turn(True)
        print("on: agents can ask again")
    else:
        return "usage: my-chrome [status | stop | ask-again | off | on | forget <site> | block <site>]"


if __name__ == "__main__":
    sys.exit(main(sys.argv))
