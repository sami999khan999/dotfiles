#!/usr/bin/env python3
# endsync.py — everything this PC shares with the other PCs, pushed before it stops: the session-end panel
# (sessionendgui.py: Log out, Restart, Shutdown) and the power menu's Suspend (powergui.py) run sync().
# The dotfiles (dotsync: commit what changed, pull, push), the project list (projects scan: a project
# cloned or made today gets listed, so `projects clone` finds it on the other PC) and token usage
# (tokens sync). The last two share the list repo, so they go one after the other; the dotfiles beside them.
# If the dotfiles can't be pushed, both stop and ask: try again, or go anyway.
# A project's own code is never committed or pushed for you: the power menu warns about it instead.
# Run by hand: endsync.py (prints each part as it ends).
import os, signal, subprocess, sys, threading

BIN = os.path.expanduser("~/.local/bin")
DOTFILES = os.path.expanduser("~/dotfiles")
LIST_DIR = os.path.expanduser("~/code/.projects")
# (part, name, what it does); each takes 1–4 s, a timeout only stops a hung network from holding the end
PARTS = [("dotfiles", "Dotfiles", "commit, pull, push"),
         ("projects", "Project list", "new projects in ~/code"),
         ("tokens", "Token usage", "to the other PCs")]
TIMEOUT = 45


def run(argv, cwd=None):
    """(ok, the output's last line; when it failed, the first one that says why) of a command."""
    try:
        p = subprocess.Popen(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        return False, str(e)
    try:
        out, err = p.communicate(timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGTERM)   # its git too, which takes its lock files along: trying again needs them gone
            p.communicate(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        return False, "took too long (offline?)"
    lines = (out + err).strip().splitlines()
    if p.returncode and "Could not resolve host" in err:
        return False, "no internet"
    why = [l for l in lines if l.startswith(("ssh:", "fatal:", "error:", " ! ["))] if p.returncode else []
    return p.returncode == 0, (why or lines[-1:] or [""])[0].strip()


def rebasing(repo):
    return any(os.path.isdir(f"{repo}/.git/{d}") for d in ("rebase-merge", "rebase-apply"))


def pushed():
    """Whether GitHub has all of the dotfiles' branch: dotsync can also fail (or be slow) after its push."""
    clean, changes = run(["git", "status", "--porcelain"], DOTFILES)
    ok, ahead = run(["git", "rev-list", "--count", "@{u}..HEAD"], DOTFILES)
    return clean and not changes and ok and ahead == "0"


def dotfiles():
    ok, said = run([f"{BIN}/dotsync"])
    if ok:
        return ""
    if rebasing(DOTFILES):   # left as it was (committed here)
        run(["git", "rebase", "--abort"], DOTFILES)
        if not said.startswith("took too long"):   # both PCs changed the same lines: to merge by hand
            return "changed on both PCs: dotsync by hand"
    elif pushed():
        return ""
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


def sync(report, only=None):
    """Every part (or only the one named), in threads; report(part, problem) as each ends ("" when it went fine), from its thread.
    Returns at once: the caller waits for the reports."""
    def chain(*parts):
        for part in parts:
            try:
                problem = globals()[part]()
            except Exception as e:   # never hold the end on a bug here
                problem = str(e)
            report(part, problem)
    for parts in [(only,)] if only else [("dotfiles",), ("projects", "tokens")]:
        threading.Thread(target=chain, args=parts, daemon=True).start()


if __name__ == "__main__":
    left = threading.Semaphore(0)

    def said(part, problem):
        print(f"{part}: {problem or 'synced'}", flush=True)
        left.release()
    sync(said)
    for _ in PARTS:
        left.acquire()
    sys.exit(0)
