# panelspare.py — the next popup, waiting: Python, GTK, the fonts and the GL renderer already started, no
# window. local/bin/panel (the popups' #! line) hands it a panel's file, with the caller's arguments,
# environment, folder and stdio, and this process becomes that popup; a new spare starts right after.
# It only waits on its socket (no timer). Started by `panel --spare`.
import fcntl, os, socket, sys

RUN = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
SOCK = f"{RUN}/panel-spare.sock"
PANEL = os.path.expanduser("~/.local/bin/panel")

lock = open(f"{RUN}/panel-spare.lock", "w")
try:
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    sys.exit()   # there's a spare already

# The panels draw with GL (gtkkit), but warm_up's render_texture had GTK start Vulkan as well: 45 MB, and an
# NVIDIA driver thread that woke up 100 times a second for as long as the spare waited. Read as GTK starts.
os.environ["GDK_DISABLE"] = ",".join(filter(None, [os.environ.get("GDK_DISABLE"), "vulkan"]))

import importlib.machinery, marshal, subprocess, types
import json, re, threading, time   # what nearly every panel imports
import gtkkit
from gtkkit import Gdk, Gio, GLib, Graphene, Gtk, Pango, themelib

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))) + "/"


def loaded_files():
    """What this process has already read, with its time: changed since, it would open an old popup."""
    files = [os.path.realpath(m.__file__) for m in list(sys.modules.values()) if getattr(m, "__file__", None)]
    files = [f for f in files if f.startswith(REPO)]
    out = {}
    for f in files + themelib.style_files() + [REPO + "config/themes/active", "/usr/lib/libgtk-4.so.1", "/usr/bin/python3"]:
        try:
            out[f] = os.stat(f).st_mtime_ns
        except OSError:
            out[f] = 0
    return out


def warm_up():
    """The parts of a first window that take time: the session bus, the GL context, the shaders a panel uses
    (text, colour, the backdrop's blur) and the font. The window is realized, never shown."""
    Gio.bus_get_sync(Gio.BusType.SESSION)
    win = Gtk.Window(decorated=False)
    win.realize()
    layout = win.create_pango_layout("abcdefghijklmnopqrstuvwxyz ABCDEFGHIJKLMNOPQRSTUVWXYZ 0123456789 .,:·…/-")
    colour = Gdk.RGBA()
    colour.parse("#c0caf5")
    snap = Gtk.Snapshot()
    rect = Graphene.Rect().init(0, 0, 64, 64)
    snap.push_blur(16)
    snap.append_color(colour, rect)
    snap.pop()
    for font in themelib.style_info().get("fonts", ("JetBrainsMono Nerd Font 10", "JetBrainsMono Nerd Font Bold 10")):
        layout.set_font_description(Pango.FontDescription.from_string(font))
        snap.append_layout(layout, colour)
    win.get_renderer().render_texture(snap.to_node(), None)
    return win   # kept: the renderer's shaders live as long as a window that uses them


def receive(conn):
    """A request from `panel`: (argv, folder, environment, [stdin, stdout, stderr])."""
    conn.settimeout(1)
    head, fds, _flags, _addr = socket.recv_fds(conn, 4, 3)
    size, data = int.from_bytes(head, "little"), b""
    while len(data) < size:
        part = conn.recv(size - len(data))
        if not part:
            raise OSError("the caller went away")
        data += part
    return (*marshal.loads(data), fds)


def wait():
    """Wait for a request, on GLib's loop: the display's and the bus's messages are read meanwhile."""
    server = socket.socket(socket.AF_UNIX)
    if os.path.exists(SOCK):   # a spare that was killed
        os.unlink(SOCK)
    server.bind(SOCK)
    server.listen(4)
    loop, got = GLib.MainLoop(), []

    def request(*_):
        conn = server.accept()[0]
        try:
            req = receive(conn)
            conn.sendall(b"1")   # from here on it's ours; until then the caller opens it itself
        except (OSError, ValueError, EOFError):
            return True
        got.append(req)
        os.unlink(SOCK)
        server.close()
        lock.close()
        loop.quit()
        return False
    GLib.io_add_watch(server.fileno(), GLib.PRIORITY_DEFAULT, GLib.IOCondition.IN, request)
    loop.run()
    return got[0]


def next_spare():
    """Once: a new spare, and this process (and what it starts) may be swapped again like any other."""
    global replaced
    if not replaced:
        replaced = True
        subprocess.run([PANEL, "--spare"])
        unit = open("/proc/self/cgroup").read().strip().rsplit("/", 1)[-1]
        if unit.startswith("run-"):
            subprocess.Popen(["systemctl", "--user", "set-property", "--runtime", unit, "MemorySwapMax=infinity"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return False


replaced = False
kept = warm_up()
files = loaded_files()
argv, folder, env, fds = wait()
for i, fd in enumerate(fds):
    os.dup2(fd, i)
    os.close(fd)
os.environ.clear()
os.environ.update(env)
os.environ.setdefault("GSK_RENDERER", "gl")   # as gtkkit does
themelib.refresh()   # the caller's DOTFILES_STYLE / DOTFILES_THEME, if it has them
os.chdir(folder)
if loaded_files() != files:
    next_spare()
    os.execvp("python3", ["python3", *argv])
sys.argv = argv
path = os.path.abspath(argv[0])
main = types.ModuleType("__main__")
main.__file__ = path
sys.modules["__main__"] = main
GLib.timeout_add(700, next_spare)   # once the popup is up: starting one takes a core for a moment
try:   # get_code: the compiled file from __pycache__, where running a script compiles it every time
    exec(importlib.machinery.SourceFileLoader("__main__", path).get_code("__main__"), vars(main))
finally:
    next_spare()
