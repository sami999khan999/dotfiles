#!/usr/bin/env python3
# snapshot.py — a GTK panel (local/lib/panels/*gui.py) drawn off-screen and saved as PNG, so it can be looked at
# without a window on the user's screen. It runs under gtk4-broadwayd :7 (started if needed); Broadway has no
# compositor, so the blurred backdrop and the window's transparency don't show (that's checked by reading
# the view: see SKILL.md), everything inside the window does.
#
#   snapshot.py <module> "<view expr>" out.png [--size 900x560] [--setup "<python>"] [--then "<python>"] [--wait 300]
#
#   module      the panel's module, e.g. setupsgui
#   view expr   evaluated in that module: Setups(), make(), Restore(saved)…
#   --size      the size its window rule in config/hypr/modules/windowrules.lua gives it
#   --setup     run before the view is made, with the module as `m` (stub out what saves, pulls or opens:
#               m.sessionlib.save_setups = lambda s: None)
#   --then      run once it's drawn, with the view as `view` and click("Label") / find("Label") for its buttons
#               (another state: view.selected = "a"; view.paint() — or click("Add"))
#   --wait      ms from there to the picture (300): longer for what a thread still has to read
#   --filled    hosted as a workspace app (Control Center, Projects, Docker…: the frame filling the workspace)
#   --style     terminal / modern: that style, whatever is active (as DOTFILES_STYLE=)
#   --theme     a colour theme by id, whatever is active (as DOTFILES_THEME=)
#
# DOTFILES_THEME=crimson in front checks it in another colour theme, DOTFILES_STYLE=modern in another style.
# SNAPSHOT_DISPLAY=8 in front uses a server of its own: two snapshots on one display disturb each other.
# Broadway has no password: it listens on this PC only (--address), not on every network as it does by default.
import argparse, fcntl, os, subprocess, sys, time

ap = argparse.ArgumentParser()
ap.add_argument("module")
ap.add_argument("expr")
ap.add_argument("out")
ap.add_argument("--size", default="900x560")
ap.add_argument("--setup", default="")
ap.add_argument("--then", default="")
ap.add_argument("--wait", type=int, default=300)
ap.add_argument("--filled", action="store_true")
ap.add_argument("--style", default="")
ap.add_argument("--theme", default="")
a = ap.parse_args()
DISPLAY = f":{int(os.environ.get('SNAPSHOT_DISPLAY', 7))}"
width, height = (int(x) for x in a.size.split("x"))

# one server for all: snapshots started together would each start one, and the ones that lose the port have
# already replaced the winner's socket ("no display" for everybody)
with open(f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/snapshot-broadway.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    if subprocess.run(["pgrep", "-f", f"^gtk4-broadwayd .*{DISPLAY}$"], capture_output=True).returncode != 0:
        subprocess.Popen(["gtk4-broadwayd", "--address", "127.0.0.1", DISPLAY], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
        time.sleep(1)
os.environ.update(GDK_BACKEND="broadway", BROADWAY_DISPLAY=DISPLAY)
# the desktop's GTK theme (adw-gtk3-dark), which broadway doesn't read from gsettings: without it a snapshot missed
# what the theme draws (a divider's line as a box-shadow) and looked right while the real window didn't
if "GTK_THEME" not in os.environ:
    gtk_theme = subprocess.run(["gsettings", "get", "org.gnome.desktop.interface", "gtk-theme"],
                               capture_output=True, text=True).stdout.strip().strip("'")
    if gtk_theme:
        os.environ["GTK_THEME"] = gtk_theme
if a.style:
    os.environ["DOTFILES_STYLE"] = a.style
if a.theme:
    os.environ["DOTFILES_THEME"] = a.theme

# this checkout's panels, so a git worktree's snapshots show the worktree
REPO = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", ".."))
sys.path.insert(0, os.path.join(REPO, "local", "lib", "panels"))
import importlib
import gtkkit
from gtkkit import GLib, Gtk

m = importlib.import_module(a.module)
if a.setup:
    exec(a.setup, {"m": m})
view = eval(a.expr, vars(m))
tries = [0]


def words(w):
    """The text of the first label inside w."""
    child = w.get_first_child()
    while child:
        if isinstance(child, Gtk.Label) or type(child).__name__ == "CutLabel":
            return child.get_label()
        found = words(child)
        if found:
            return found
        child = child.get_next_sibling()
    return None

def find(text, widget=None):
    """The button labelled text in the window (depth first), or None."""
    w = widget or view.host.win
    if isinstance(w, Gtk.Button) and text in (w.get_label(), words(w)):   # an icon button's words are in a label inside
        return w
    child = w.get_first_child()
    while child:
        found = find(text, child)
        if found:
            return found
        child = child.get_next_sibling()
    return None


def click(text):
    """Press the button labelled text, as a click would (its "clicked" signal); False if there's none."""
    b = find(text)
    if b:
        b.emit("clicked")
    else:
        print(f"snapshot.py: no button {text!r}", file=sys.stderr)
    return bool(b)


def shoot():
    win = view.host.win
    paintable = Gtk.WidgetPaintable.new(win)
    snap = Gtk.Snapshot()
    paintable.snapshot(snap, win.get_width(), win.get_height())
    node = snap.to_node()
    if node is None and tries[0] < 20:   # not drawn yet: try again in a moment
        tries[0] += 1
        win.queue_draw()
        GLib.timeout_add(200, shoot)
        return False
    if node is None:
        print("snapshot.py: the window never drew", file=sys.stderr)
    else:
        win.get_native().get_renderer().render_texture(node, None).save_to_png(a.out)
        print(a.out)
    view.host.quit()
    return False


def ready():
    view.host.win.remove_css_class("motion")   # Broadway stops drawing between changes: a transition was caught halfway
    view.host.win.set_size_request(width, height)   # Broadway's screen is 1024 wide: a wider window was cut to it
    if a.then:
        try:
            exec(a.then, {"view": view, "m": m, "click": click, "find": find})
        except Exception:   # a broken --then would leave the window open for ever
            import traceback
            traceback.print_exc()
            view.host.quit()
            return False
    GLib.timeout_add(a.wait, shoot)
    return False


GLib.timeout_add(1200, ready)
gtkkit.run(view, f"panels.snapshot{os.getpid()}", (width, height), toggle=not a.filled)
