#!/usr/bin/env python3
# codeopen.py — a file in the agentmux app's files column (codepane.py), from anywhere: Commit's arrow, agentmux's Changes.
#   codeopen.py <folder> [file] [--against <commit>]     the app is brought to the front, started if it isn't running
import os, subprocess, sys, time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "hypr"))
import hyprsock

APP = "agentmux.app"
AT = "/" + APP.replace(".", "/")


def ask(folder, file, against):
    """Whether the app took it."""
    return subprocess.run(["busctl", "--user", "--auto-start=no", "call", APP, AT, "org.gtk.Actions", "Activate", "sava{sv}", "code", "1", "as", "3",
                           folder, file, against, "0"], capture_output=True).returncode == 0


def main():
    args = sys.argv[1:]
    against = args.pop(args.index("--against") + 1) if "--against" in args[:-1] else ""
    args = [a for a in args if a != "--against"]
    if not args:
        sys.exit("codeopen.py <folder> [file] [--against <commit>]")
    given = os.path.abspath(args[0]), args[1] if len(args) > 1 else "", against
    window = lambda: next((c for c in hyprsock.query("clients") or [] if c.get("class") == APP), None)
    if not window():
        subprocess.Popen(["uwsm", "app", "--", os.path.join(os.path.dirname(os.path.realpath(__file__)), "agentsgui.py")], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        until = time.time() + 20
        while not window() and time.time() < until:
            time.sleep(.2)
        time.sleep(1)   # (its threads are in)
    if not ask(*given):
        sys.exit("the agentmux app didn't answer")
    if win := window():
        hyprsock.request(f'dispatch hl.dsp.focus({{ window = "address:{win["address"]}" }})')


if __name__ == "__main__":
    main()
