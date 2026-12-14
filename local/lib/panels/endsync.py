#!/usr/bin/env python3
# endsync.py — everything this PC shares with the other PCs, pushed before it stops: the session-end panel
# (sessionendgui.py: Log out, Restart, Shutdown) and the power menu's Suspend (powergui.py) run sync().
# The dotfiles (dotsync: commit what changed, pull, push), the project list (projects scan: a project
# cloned or made today gets listed, so `projects clone` finds it on the other PC) and token usage
# (tokens sync). The last two share the list repo, so they go one after the other; the dotfiles beside them.
# A project's own code is never committed or pushed for you: the power menu warns about it instead.
# Run by hand: endsync.py (prints each part as it ends).
import os, subprocess, sys, threading

BIN = os.path.expanduser("~/.local/bin")
DOTFILES = os.path.expanduser("~/dotfiles")
LIST_DIR = os.path.expanduser("~/code/.projects")
# (part, name, what it does); each takes 1–4 s, a timeout only stops a hung network from holding the end
PARTS = [("dotfiles", "Dotfiles", "commit, pull, push"),
         ("projects", "Project list", "new projects in ~/code"),
         ("tokens", "Token usage", "to the other PCs")]
TIMEOUT = 45


def run(argv, cwd=None):
    """(ok, the output's last line) of a command."""
    try:
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return False, "took too long (offline?)"
    except OSError as e:
        return False, str(e)
    lines = (r.stdout + r.stderr).strip().splitlines()
    return r.returncode == 0, lines[-1] if lines else ""


def rebasing(repo):
    return any(os.path.isdir(f"{repo}/.git/{d}") for d in ("rebase-merge", "rebase-apply"))


def dotfiles():
    ok, said = run([f"{BIN}/dotsync"])
    if ok:
        return ""
    if rebasing(DOTFILES):   # both PCs changed the same lines: left as it was (committed here) to merge by hand
        run(["git", "rebase", "--abort"], DOTFILES)
        return "changed on both PCs: dotsync by hand"
    return said or "dotsync failed"


def projects():
    ok, said = run([f"{BIN}/projects", "scan"])
    if not ok:
        return said or "scan failed"
    ok, ahead = run(["git", "rev-list", "--count", "@{u}..HEAD"], LIST_DIR)
    return "not pushed (offline?)" if ok and ahead not in ("", "0") else ""


def tokens():
    ok, said = run([f"{BIN}/tokens", "sync"])
    return "" if ok and not said else said or "tokens sync failed"


def sync(report):
    """Every part, in threads; report(part, problem) as each ends ("" when it went fine), from its thread.
    Returns at once: the caller waits for the reports."""
    def chain(*parts):
        for part in parts:
            try:
                problem = globals()[part]()
            except Exception as e:   # never hold the end on a bug here
                problem = str(e)
            report(part, problem)
    threading.Thread(target=chain, args=("dotfiles",), daemon=True).start()
    threading.Thread(target=chain, args=("projects", "tokens"), daemon=True).start()


if __name__ == "__main__":
    left = threading.Semaphore(0)

    def said(part, problem):
        print(f"{part}: {problem or 'synced'}", flush=True)
        left.release()
    sync(said)
    for _ in PARTS:
        left.acquire()
    sys.exit(0)
