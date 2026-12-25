# agentlogos.py — the pictures of the agentmux app: each agent's logo (logos/, their makers' own marks) and each
# project's (the favicon or logo its repo ships, or one you chose), as small widgets.
#   agent(harness, size)      its logo; None for an agent without one here
#   family(name, size)        Claude's mark in the model family's colour, on a tile (the model list)
#   project(path, size)       its picture, or None: it has none (or one too wide for a square)
#   choose(path, file)        the project's picture from now on ("" = its own again); state "app_logos"
import glob, os

from gi.repository import GdkPixbuf

from gtkkit import Gdk, Gio, GLib, Gtk
import lib

HERE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logos")
AGENTS = {"claude": "claude.svg", "codex": "codex.svg", "opencode": "opencode.svg", "agy": "agy.png"}
FAMILIES = {"opus": "amber", "sonnet": "violet", "fable": "red", "haiku": "cyan"}
# where web and desktop projects keep theirs, the likeliest first; {} = the repo and the usual app folders in it
APPS = ("", "public/", "app/", "src/app/", "static/", "assets/", "media/", "icons/", "brand/", "public/brand/", "src-tauri/icons/", "app/icons/")
ROOTS = ("", "frontend/", "web/", "client/", "desktop/", "apps/web/", "apps/*/")
NAMES = ("favicon.svg", "icon.svg", "logo.svg", "favicon.png", "icon.png", "icon128.png", "logo.png", "app_icon.ico", "favicon.ico", "logo.ico")
_pics = {}   # (file, size) -> texture
_found = {}  # project -> its picture's file


def picture(path, size, *classes):
    """An image file in a square of size px, or None (unreadable, or far from square: a wordmark)."""
    if (path, size) not in _pics:
        try:
            _f, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
            fits = w and h and max(w, h) / min(w, h) < 1.5
            pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, size * 2, size * 2, True) if fits else None
            _pics[path, size] = Gdk.Texture.new_for_pixbuf(pix) if pix else None
        except (GLib.Error, TypeError):
            _pics[path, size] = None
    tex = _pics[path, size]
    if not tex:
        return None
    return Gtk.Image(paintable=tex, pixel_size=size, css_classes=["am-logo", *classes], valign=Gtk.Align.CENTER,
                     halign=Gtk.Align.CENTER, overflow=Gtk.Overflow.HIDDEN)


def agent(harness, size=16):
    return picture(os.path.join(HERE, AGENTS[harness]), size) if harness in AGENTS else None


def family(name, size=16):
    mark = Gtk.Image(gicon=Gio.FileIcon.new(Gio.File.new_for_path(os.path.join(HERE, "claude-symbolic.svg"))), pixel_size=size)
    return Gtk.CenterBox(center_widget=mark, css_classes=["mark", "am-family", FAMILIES.get(name, "blue")],
                         valign=Gtk.Align.CENTER)


def own(path):
    for root in ROOTS:
        for base in sorted(glob.glob(os.path.join(glob.escape(path), root))) if "*" in root else [os.path.join(path, root)]:
            if os.path.isdir(base):
                for app in APPS:
                    if os.path.isdir(os.path.join(base, app)):
                        for name in NAMES:
                            f = os.path.join(base, app, name)
                            if os.path.isfile(f) and picture(f, 16):
                                return f
    return ""


def project(path, size=20):
    chosen = (lib.read_state().get("app_logos") or {}).get(path)
    if chosen and os.path.isfile(chosen):
        w = picture(chosen, size)
        if w:
            return w
    if path not in _found:   # (looked for once per window)
        _found[path] = own(path)
    return picture(_found[path], size) if _found[path] else None


def choose(path, file):
    lib.edit_state(lambda s: s.setdefault("app_logos", {}).__setitem__(path, file) if file
                   else s.get("app_logos", {}).pop(path, None))
