# codefiles.py — what the files column (codepane.py) does to files, without its window: made, named, moved, copied, put in the
# Trash and back, and a text written. Nothing here ever writes over a file it wasn't asked to, or outside the folder shown.
#   wrong_name(folder, name, was)   why a name can't be used ("": it can)
#   make(path, folder)  move(old, new)  copy(old, new)   each raises OSError (FileExistsError: something is there)
#   trash(path) / untrash(path)     to the Trash; the newest of that path back out of it
#   Text(raw)                       a file's bytes as a text to edit: .text, .why (it can't be), .bytes(text) as they were kept
#   keep(path, text, raw) / kept(root) / forget(path)   what isn't saved yet, kept so that closing the app loses nothing
import glob, hashlib, json, os, shutil, time, urllib.parse

from gi.repository import Gio, GLib

import lib

UNSAVED = os.path.join(os.path.dirname(lib.STATE), "unsaved")
LINE_LONG = 20_000     # characters in a line: with longer ones (a bundle) typing froze
LINES_MOST = 40_000
BOM = b"\xef\xbb\xbf"


# ---- names -----------------------------------------------------------------------------------------
def wrong_name(folder, name, was=""):
    """Why folder can't have that name; slashes in it make folders. was: its name until now (renaming)."""
    name = name.strip()
    parts = name.rstrip("/").split("/")
    if not name.strip("/"):
        return "Type a name"
    if name.startswith("/"):
        return "A name can't start with a slash"
    if any(p in ("", ".", "..") for p in parts) or "\0" in name or "\n" in name:
        return "That isn't a name"
    if any(p == ".git" for p in parts):
        return "That name is git's own"
    if any(len(p.encode()) > 255 for p in parts):
        return "That name is too long"
    if was and name.rstrip("/") == was:
        return ""
    at = folder
    for p in parts[:-1]:
        at = os.path.join(at, p)
        if os.path.lexists(at) and not os.path.isdir(at):
            return f"\u201c{p}\u201d is a file, not a folder"
    to = os.path.join(at, parts[-1])
    if os.path.lexists(to):
        return f"\u201c{parts[-1]}\u201d is already there"
    return ""


def copy_name(folder, name):
    """A free name for a copy, as VS Code gives them: "a copy.py", "a copy 2.py"."""
    if not os.path.lexists(os.path.join(folder, name)):
        return name
    stem, dot, end = name.rpartition(".") if "." in name[1:] and not os.path.isdir(os.path.join(folder, name)) else (name, "", "")
    for n in range(1, 10000):
        new = f"{stem} copy{f' {n}' if n > 1 else ''}{dot}{end}"
        if not os.path.lexists(os.path.join(folder, new)):
            return new
    raise FileExistsError(name)


def within(path, folder):
    """Whether path is that folder or in it."""
    return (path.rstrip("/") + "/").startswith(folder.rstrip("/") + "/")


# ---- files -----------------------------------------------------------------------------------------
def make(path, folder=False):
    """An empty file or folder, and the folders it's in: [those made], the outermost first."""
    new, up = [], os.path.dirname(path)
    while not os.path.isdir(up):
        new.insert(0, up)
        up = os.path.dirname(up)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if folder:
        os.mkdir(path)
    else:
        os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o666))
    return [*new, path]


def move(old, new):
    if os.path.lexists(new) and not (old.lower() == new.lower() and os.path.samefile(old, new)):
        raise FileExistsError(17, "Something of that name is already there", new)
    if within(new, old) and new != old:
        raise OSError(22, "A folder can't go into itself")
    os.makedirs(os.path.dirname(new), exist_ok=True)
    try:
        os.rename(old, new)
    except OSError as e:
        if e.errno != 18:   # (from another drive: copied there, then gone here)
            raise
        shutil.move(old, new)


def copy(old, new):
    if os.path.lexists(new):
        raise FileExistsError(17, "Something of that name is already there", new)
    if os.path.isdir(old) and not os.path.islink(old):
        if within(new, old):   # (beside itself is fine; in itself it would never end)
            raise OSError(22, "A folder can't go into itself")
        shutil.copytree(old, new, symlinks=True)
    else:
        shutil.copy2(old, new, follow_symlinks=False)


def trash(path):
    """Raises OSError where there's no Trash (another drive)."""
    try:
        Gio.File.new_for_path(path).trash(None)
    except GLib.Error as e:
        raise OSError(e.message) from e


def delete(path):
    """For good."""
    shutil.rmtree(path) if os.path.isdir(path) and not os.path.islink(path) else os.remove(path)


def untrash(path):
    """The newest of that path in the Trash, back where it was."""
    bin_ = os.path.join(GLib.get_user_data_dir(), "Trash")
    found = []
    for info in glob.glob(glob.escape(bin_) + "/info/*.trashinfo"):
        try:
            with open(info, encoding="utf-8") as f:
                said = dict(line.rstrip("\n").split("=", 1) for line in f if "=" in line)
        except (OSError, ValueError):
            continue
        real = os.path.join(bin_, "files", os.path.basename(info).removesuffix(".trashinfo"))
        if urllib.parse.unquote(said.get("Path", "")) == path and os.path.lexists(real):
            found.append((said.get("DeletionDate", ""), os.path.getmtime(info), info, real))
    if not found:
        raise OSError(2, "It isn't in the Trash any more")
    *_, info, real = max(found)
    move(real, path)
    os.remove(info)


def count(folder):
    """How many files are in it (1000: that or more)."""
    n = 0
    for _at, _dirs, names in os.walk(folder):
        n += len(names)
        if n >= 1000:
            return 1000
    return n


# ---- a text ----------------------------------------------------------------------------------------
class Text:
    """A file's bytes as a text to edit, and back: its line ends and its byte order mark stay what they were."""

    def __init__(self, raw):
        self.bom = raw.startswith(BOM)
        body = raw[3:] if self.bom else raw
        self.text, self.why, self.crlf = "", "", False
        if b"\0" in body:
            self.why = "it isn't text"
            return
        try:
            self.text = body.decode()
        except UnicodeDecodeError:
            self.text, self.why = body.decode(errors="replace"), "it isn't UTF-8"
            return
        ends = self.text.count("\r\n")
        if ends and ends == self.text.count("\n") and ends == self.text.count("\r"):
            self.crlf, self.text = True, self.text.replace("\r\n", "\n")   # (mixed ones are left as they are)
        lines = self.text.split("\n")
        if len(lines) > LINES_MOST:
            self.why = "it's too long"
        elif max(map(len, lines)) > LINE_LONG:
            self.why = "its lines are too long"

    def bytes(self, text):
        if self.crlf:
            text = text.replace("\r\n", "\n").replace("\n", "\r\n")
        return BOM * self.bom + text.encode()


def read(path):
    """Its bytes; None: it isn't there."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return None


def write(path, data):
    """In place: a link stays a link, and its owner and permissions stay. What was there is put back if it can't all be written."""
    was = read(path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    try:
        with open(path, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        if was is not None and read(path) != was:   # (a full drive)
            try:
                with open(path, "wb") as f:
                    f.write(was)
            except OSError:
                pass
        raise


# ---- what isn't saved yet --------------------------------------------------------------------------
def _slot(path):
    return os.path.join(UNSAVED, hashlib.sha1(path.encode(errors="surrogateescape")).hexdigest() + ".json")


def mark(raw):
    """What the file was, to know later whether something else wrote to it meanwhile."""
    return hashlib.sha1(raw).hexdigest() if raw is not None else ""


def keep(path, text, raw):
    os.makedirs(UNSAVED, mode=0o700, exist_ok=True)
    slot = _slot(path)
    fd = os.open(slot + ".new", os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with open(fd, "w", encoding="utf-8") as f:
        json.dump({"path": path, "text": text, "was": mark(raw), "at": int(time.time())}, f)
    os.replace(slot + ".new", slot)


def kept(root):
    """[(path, text, was)] kept for the files of that folder."""
    out = []
    for slot in glob.glob(glob.escape(UNSAVED) + "/*.json"):
        try:
            with open(slot, encoding="utf-8") as f:
                d = json.load(f)
            if within(d["path"], root):
                out.append((d["path"], d["text"], d["was"]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return sorted(out)


def forget(path):
    try:
        os.remove(_slot(path))
    except FileNotFoundError:
        pass
