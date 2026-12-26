# backuplib.py — every backup of this PC, read for the Backups panel (backupsgui.py), and what can be done with them:
#
#   old versions   codesync's .code-trash/<day>/: what a sync replaced or deleted. put_back() copies one into the code
#                  folder and never over something: what's there stays, the old one lands beside it
#   snapshots      snapper's, of the system (/): list, take, delete (never one marked important)
#   GitHub         what each project in ~/code has that no remote does, from the last fetch (`projects`)
#   other copies   folders and files kept by hand or by a tool, found by name (COPIES); one that holds git projects
#                  is never offered to the Trash, their work may be nowhere else
#
# The code backup itself is codesync's (syncpanel.cs). Nothing here writes to the backup drive.
import datetime, glob, importlib.machinery, importlib.util, json, os, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor

import syncpanel

cs = syncpanel.cs
HOME = os.path.expanduser("~")
COPIES = ("*.old", "*backup*", ".config-backup-*", ".local/share/*/backup-*", ".local/state/*-backup")
PERSONAL = ("Documents", "Pictures", "Music", "Videos", "Desktop", "Downloads")   # in no backup


# ---- old versions of code ---------------------------------------------------------------------------
def days():
    """The days that have old versions, newest first."""
    try:
        return sorted((d for d in os.listdir(cs.TRASH) if is_day(d)), reverse=True)
    except OSError:
        return []


def is_day(name):
    try:
        return bool(datetime.date.fromisoformat(name))
    except ValueError:
        return False


def old_path(day, rel):
    """Where that day's old version of rel is; ValueError for anything outside that day's folder."""
    rel = os.path.normpath(rel) if rel else ""
    if not is_day(day) or os.path.isabs(rel) or rel.split(os.sep)[0] == "..":
        raise ValueError(f"not an old version: {day}/{rel}")
    return os.path.join(cs.TRASH, day, rel) if rel not in ("", ".") else os.path.join(cs.TRASH, day)


def entries(day, rel=""):
    """[(name, is a folder, bytes, modified)] of a folder of that day: folders first, by name."""
    out = []
    with os.scandir(old_path(day, rel)) as it:
        for e in it:
            try:
                st = e.stat(follow_symlinks=False)
                out.append((e.name, e.is_dir(follow_symlinks=False), st.st_size, st.st_mtime))
            except OSError:
                pass
    return sorted(out, key=lambda e: (not e[1], e[0].lower()))


def only_git(day, rel, deep=4):
    """Nothing in this folder of that day but git's own files, which change whenever git looks at a project."""
    found = entries(day, rel)
    return bool(found) and all(name == ".git" or is_dir and deep > 0 and only_git(day, f"{rel}/{name}", deep - 1)
                               for name, is_dir, *_x in found)


def versions(rel):
    """[(day, bytes, modified)] of one file's old versions, newest first."""
    out = []
    for day in days():
        try:
            st = os.lstat(old_path(day, rel))
            out.append((day, st.st_size, st.st_mtime))
        except OSError:
            pass
    return out


def put_back(day, rel):
    """Copy an old version into the code folder; its path there. Something in its place is left alone: the old one
    goes beside it, with its day in the name."""
    src, dst = old_path(day, rel), os.path.join(cs.SRC, os.path.normpath(rel))
    folder = os.path.isdir(src) and not os.path.islink(src)
    stem, ext = (dst, "") if folder else os.path.splitext(dst)
    n = 1
    while os.path.lexists(dst):
        dst = f"{stem} (old {day}{f' {n}' if n > 1 else ''}){ext}"
        n += 1
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    if folder:
        shutil.copytree(src, dst, symlinks=True)
    else:
        shutil.copy2(src, dst, follow_symlinks=False)
    return dst


# ---- system snapshots -------------------------------------------------------------------------------
def snapper(*args):
    """(ok, output or what went wrong)."""
    try:
        r = subprocess.run(["snapper", *args], capture_output=True, text=True, timeout=60)
    except FileNotFoundError:
        return False, "snapper isn't installed"
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    return r.returncode == 0, r.stdout if r.returncode == 0 else (r.stderr or r.stdout).strip()


def snapshots():
    """([{numbers, date, what, keep}], problem), newest first; the ones before and after one change are one row.
    keep: marked important, so never deleted here."""
    ok, out = snapper("--jsonout", "-c", "root", "list")
    if not ok:
        return [], out
    rows, before = [], {}
    for s in json.loads(out or "{}").get("root", []):
        if not s["number"]:   # 0: the running system
            continue
        keep = (s.get("userdata") or {}).get("important") == "yes"
        pre = before.get(s.get("pre-number"))
        if s.get("type") == "post" and pre:
            pre["numbers"].append(s["number"])
            pre["keep"] |= keep
            continue
        row = {"numbers": [s["number"]], "date": s.get("date", ""), "what": s.get("description", ""), "keep": keep}
        before[s["number"]] = row
        rows.append(row)
    return sorted(rows, key=lambda r: r["numbers"][0], reverse=True), ""


def snapshot_sizes(rows):
    """{numbers: bytes deleting them would free} for rows of snapshots() (snapsize.py: seconds, more the first time)."""
    r = subprocess.run([sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), "snapsize.py"),
                        *(",".join(map(str, n)) for n in rows)], capture_output=True, text=True, timeout=600)
    if r.returncode:
        raise RuntimeError((r.stderr.strip().splitlines() or ["snapsize.py failed"])[-1])
    return {tuple(map(int, k.split(","))): n for k, n in json.loads(r.stdout).items()}


def take_snapshot(what="Taken by hand"):
    """One that stays until it's deleted (no cleanup rule: pacman's are thinned out by snapper)."""
    return snapper("-c", "root", "create", "--description", what)


def delete_snapshot(numbers):
    kept = {n for r in snapshots()[0] if r["keep"] for n in r["numbers"]}
    if kept & set(numbers):
        return False, "that one is marked important"
    return snapper("-c", "root", "delete", *map(str, numbers))


# ---- GitHub -----------------------------------------------------------------------------------------
def github():
    """{total, risk: [(project, [what only this PC has])], local: [projects with no remote]}, as of the last fetch."""
    loader = importlib.machinery.SourceFileLoader("projects", os.path.expanduser("~/.local/bin/projects"))
    P = importlib.util.module_from_spec(importlib.util.spec_from_loader("projects", loader))
    loader.exec_module(P)
    data = P.load()
    here = [e["path"] for e in data["projects"] if P.is_repo(f"{P.ROOT}/{e['path']}")]
    with ThreadPoolExecutor(6) as pool:
        found = list(zip(here, pool.map(P.at_risk, here)))
    return {"total": len(here), "risk": [(p, why) for p, why in found if why],
            "local": [e["path"] for e in data["local_only"]]}


# ---- other copies, and what has none ----------------------------------------------------------------
def size_of(path):
    try:
        out = subprocess.run(["du", "-s", "--block-size=1", "--", path], capture_output=True, text=True, timeout=120).stdout
        return int(out.split()[0]) if out else 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return 0


def projects_in(path, deep=4):
    """How many git projects a folder holds."""
    n, base = 0, path.count(os.sep)
    for d, dirs, files in os.walk(path):
        if ".git" in dirs or ".git" in files:
            n += 1
            dirs[:] = []
        elif d.count(os.sep) - base >= deep:
            dirs[:] = []
        else:
            dirs[:] = [x for x in dirs if x != "node_modules"]
    return n


def copies():
    """[{path, size, date, projects}] of the copies kept by hand or by a tool, biggest first."""
    paths = {p for pattern in COPIES for p in glob.glob(os.path.join(HOME, pattern), include_hidden=True)
             if not os.path.islink(p)}
    return sorted(({"path": p, "size": size_of(p), "date": os.lstat(p).st_mtime,
                    "projects": projects_in(p) if os.path.isdir(p) else 0} for p in paths),
                  key=lambda c: -c["size"])


def personal():
    """[(folder, bytes)] of the home folders with something in them: no backup covers these."""
    found = [(n, size_of(p)) for n in PERSONAL if os.path.isdir(p := os.path.join(HOME, n)) and cs.has_entries(p)]
    return sorted((f for f in found if f[1]), key=lambda f: -f[1])


def to_trash(path):
    """(ok, what went wrong). Only a copy copies() lists, and never one with projects in it."""
    found = next((c for c in copies() if c["path"] == path), None)
    if not found or found["projects"]:
        return False, "it holds projects" if found else "it isn't there any more"
    r = subprocess.run(["gio", "trash", "--", path], capture_output=True, text=True)
    return r.returncode == 0, r.stderr.strip()
