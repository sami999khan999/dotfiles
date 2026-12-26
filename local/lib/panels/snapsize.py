#!/usr/bin/env python3
# snapsize.py — what deleting each system snapshot would free. Backups runs it beside itself, at low priority:
#
#   snapsize.py 122,123 120,121 16      a row's snapshots together (before + after) → {"122,123": bytes, …}
#
# btrfs only knows this with quotas on, which slow every write, or as root. So: a file's version (inode, time, size)
# that's in no other snapshot nor in the running system is kept by that row alone. Of a big file only the parts that
# are, by where they lie on the disk. A snapshot never changes, so each is read once (4 to 7 s) and kept in the cache;
# after that only the running system is. Before compression, and without what only root can read (Docker's own files).
import array, fcntl, json, os, struct, sys
from concurrent.futures import ProcessPoolExecutor

SNAPS = "/.snapshots"
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "snapsize")
BIG = 1 << 20
MASK = (1 << 64) - 1
FIEMAP = 0xC020660B


def walk(root):
    """({version: bytes}, {inode: path} of the big ones) in one subvolume."""
    seen, big, todo, dev = {}, {}, [root], os.lstat(root).st_dev
    while todo:
        try:
            entries = os.scandir(todo.pop())
        except OSError:   # only root's
            continue
        with entries:
            for e in entries:
                try:
                    s = e.stat(follow_symlinks=False)
                    if e.is_dir(follow_symlinks=False):
                        if s.st_dev == dev:
                            todo.append(e.path)
                    elif s.st_blocks:
                        seen[hash((s.st_ino, s.st_mtime_ns, s.st_size)) & MASK] = s.st_blocks * 512
                        if s.st_size >= BIG:
                            big[s.st_ino] = e.path, hash((s.st_ino, s.st_mtime_ns, s.st_size)) & MASK
                except OSError:
                    continue
    return seen, big


def snapshot(n):
    """walk() of a snapshot, from the cache if it was read before."""
    root = f"{SNAPS}/{n}/snapshot"
    kept = os.path.join(CACHE, f"{n}-{os.stat(root).st_ino}-{os.stat(root).st_ctime_ns}-{sys.hexversion:x}")   # (hash() may differ in another Python)
    try:
        with open(kept, "rb") as f:
            head = json.loads(f.readline())
            keys, sizes = array.array("Q"), array.array("Q")
            keys.fromfile(f, head["n"])
            sizes.fromfile(f, head["n"])
        return dict(zip(keys, sizes)), {int(i): tuple(v) for i, v in head["big"].items()}
    except (OSError, ValueError, KeyError, EOFError):
        pass
    seen, big = walk(root)
    os.makedirs(CACHE, exist_ok=True)
    with open(kept + ".new", "wb") as f:
        f.write(json.dumps({"n": len(seen), "big": big}).encode() + b"\n")
        array.array("Q", seen.keys()).tofile(f)
        array.array("Q", seen.values()).tofile(f)
    os.replace(kept + ".new", kept)
    return seen, big


def extents(path):
    """[(where on the disk, bytes)] of a file; None if it can't be read."""
    out, at = [], 0
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        while True:
            buf = bytearray(struct.pack("=QQLLLL", at, MASK - at, 0, 0, 256, 0) + bytes(256 * 56))
            fcntl.ioctl(fd, FIEMAP, buf)
            n = struct.unpack_from("=L", buf, 20)[0]
            for i in range(n):
                logical, physical, length, _, _, flags = struct.unpack_from("=QQQQQL", buf, 32 + i * 56)
                if physical and not flags & 0x206:   # (not inline, or not on the disk yet)
                    out.append((physical, length))
                at = logical + length
            if not n or flags & 1:
                return out
    except OSError:
        return None
    finally:
        os.close(fd)


def alone(mine, others):
    """Bytes of mine [(from, length)] that lie in none of the others."""
    def joined(parts):
        out = []
        for a, b in sorted((p, p + n) for p, n in parts):
            if out and a <= out[-1][1]:
                out[-1][1] = max(out[-1][1], b)
            else:
                out.append([a, b])
        return out
    mine, others, total, i = joined(mine), joined(others), 0, 0
    for a, b in mine:
        while i and others[i - 1][1] > a:
            i -= 1
        while i < len(others) and others[i][1] <= a:
            i += 1
        while i < len(others) and others[i][0] < b:
            total += max(0, others[i][0] - a)
            a = max(a, others[i][1])
            i += 1
        total += max(0, b - a)
    return total


def sizes(rows, read=None, live=None):
    """{row: bytes}, a row being the numbers of the snapshots that go together."""
    every = [n for r in rows for n in r]
    if read is None:
        with ProcessPoolExecutor(3) as pool:
            now = pool.submit(walk, "/")
            read = dict(zip(every, pool.map(snapshot, every)))
            live = now.result()
    out = {}
    for row in rows:
        rest = [read[n] for n in every if n not in row] + [live]
        mine = {k: v for n in row for k, v in read[n][0].items()}
        for seen, _ in rest:
            for k in mine.keys() & seen.keys():
                del mine[k]
        paths = {}   # inode → its big versions that are this row's alone
        for n in row:
            for ino, (path, key) in read[n][1].items():
                if key in mine:
                    paths.setdefault(ino, {})[key] = path
        for ino, versions in paths.items():
            held = [e for e in (extents(big[ino][0]) for _, big in rest if ino in big) if e]
            if held:   # another version of it elsewhere: they may share most of it
                own = [extents(p) for p in versions.values()]
                if all(e is not None for e in own):
                    for k in versions:
                        del mine[k]
                    mine[("part", ino)] = alone([x for e in own for x in e], held)
        out[row] = sum(mine.values())
    return out


def main():
    rows = [tuple(map(int, a.split(","))) for a in sys.argv[1:]]
    os.nice(10)
    got = sizes(rows)
    there = {str(n) for r in rows for n in r}
    for f in os.listdir(CACHE) if os.path.isdir(CACHE) else ():   # deleted since
        if f.split("-")[0] not in there:
            os.remove(os.path.join(CACHE, f))
    print(json.dumps({",".join(map(str, r)): n for r, n in got.items()}))


if __name__ == "__main__":
    main()
