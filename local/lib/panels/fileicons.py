# fileicons.py — the pictures of files and folders: VS Code's Material Icon Theme (MIT), read where VS Code keeps its
# extensions (Settings Sync brings it to every PC). Without it, None: the caller draws a glyph.
#   gicon("src/app.py")   gicon("src/", expanded=True)
import functools, glob, json, os, re

from gi.repository import Gio


@functools.cache
def theme():
    """(its table, its folder), the newest version there is, or (None, "")."""
    number = lambda p: [int(n) for n in re.findall(r"\d+", p.rsplit("-", 1)[-1])]
    for at in sorted(glob.glob(os.path.expanduser("~/.vscode*/extensions/pkief.material-icon-theme-*")), key=number, reverse=True):
        try:
            with open(f"{at}/dist/material-icons.json") as f:
                return json.load(f), f"{at}/dist"
        except (OSError, ValueError):
            continue
    return None, ""


@functools.cache
def _drawn(name):
    d, at = theme()
    path = os.path.normpath(os.path.join(at, d["iconDefinitions"].get(name, {}).get("iconPath", "")))
    return Gio.FileIcon.new(Gio.File.new_for_path(path)) if os.path.isfile(path) else None


def gicon(path, expanded=False):
    d, _ = theme()
    if not d:
        return None
    name = path.rstrip("/").rsplit("/", 1)[-1].lower()
    if path.endswith("/"):
        names, usual = ("folderNamesExpanded", "folderExpanded") if expanded else ("folderNames", "folder")
        return _drawn(d[names].get(name) or d[usual])
    found, end = d["fileNames"].get(name), name
    while not found and "." in end:   # "x.d.ts": d.ts before ts
        end = end.split(".", 1)[1]
        found = d["fileExtensions"].get(end)
    return _drawn(found or d["file"])
