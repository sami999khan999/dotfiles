#!/usr/bin/env python3
# windock.py — the dock of minimized panels (Modern), after DevFlow's: a small bar at the bottom of the screen, on
# every workspace, with a chip for each; a click brings the window back where it was, its x closes it.
# Started by the first panel that's minimized (gtkkit's ViewHost.minimize, with gtk4-layer-shell loaded first) and
# gone with the last one. What's in it is what waits on Hyprland's hidden workspace; it follows Hyprland's events,
# nothing polls.
import os, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import gi
gi.require_version("Gtk4LayerShell", "1.0")
from gtkkit import (DOCK, DOCK_SPACE, Gio, GLib, Gtk, animations_on, box, button, hypr_events, hypr_query, hypr_socket, icon,
                    install_css, label, undock)
from gi.repository import Gtk4LayerShell as Layer

CSS = """
window.panel.dock { background: transparent; backdrop-filter: none; }
.dock-bar { background: var(--raised); border: 1px solid alpha(var(--text), .14); border-radius: 16px; padding: 5px; }
.chip { background: var(--hover); border-radius: 11px; }
.chip:hover { background: alpha(var(--text), .12); }
.chip button, .chip button:hover, .chip button:active { background: transparent; border-color: transparent; box-shadow: none; }
.chip .open { min-height: 34px; padding: 0 4px 0 11px; font-size: 13px; font-weight: 500; }
.chip .shut { min-height: 24px; min-width: 24px; margin-right: 5px; border-radius: 6px; }
.chip .shut:hover { background: alpha(var(--text), .14); }
"""


class Dock(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="panels.dock", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.win, self.shown = None, None

    def do_activate(self):
        if self.win:
            return self.update()
        install_css(CSS)
        self.bar = box(False, 4, classes=("dock-bar",))
        self.win = Gtk.ApplicationWindow(application=self, title="Minimized panels", child=self.bar, decorated=False)
        self.win.add_css_class("panel")
        self.win.add_css_class("dock")
        if animations_on():
            self.win.add_css_class("motion")
        Layer.init_for_window(self.win)
        Layer.set_namespace(self.win, "panels-dock")
        Layer.set_layer(self.win, Layer.Layer.TOP)
        Layer.set_anchor(self.win, Layer.Edge.BOTTOM, True)   # to one edge only: centred along it
        Layer.set_margin(self.win, Layer.Edge.BOTTOM, 14)
        self.win.realize()
        hypr_events(self.win, (b"movewindowv2>>", b"closewindow>>", b"windowtitlev2>>"), lambda _e: self.update())
        self.update()

    def update(self):
        """Its chips, if they changed: the windows waiting on the hidden workspace."""
        waiting = [(c["address"], c["title"]) for c in (hypr_query("clients") or []) if c["workspace"]["name"] == DOCK_SPACE]
        if waiting == self.shown:
            return False
        self.shown = waiting
        for name in os.listdir(DOCK) if os.path.isdir(DOCK) else ():   # Hyprland gives a closed window's address again
            if name not in dict(waiting):
                os.remove(os.path.join(DOCK, name))
        if not waiting:
            self.quit()
            return False
        while w := self.bar.get_first_child():
            self.bar.remove(w)
        for address, title in waiting:
            self.bar.append(self.chip(address, title))
        self.win.set_default_size(-1, -1)   # as wide as its chips again, also when there are fewer
        self.win.present()
        return False

    def chip(self, address, title):
        try:
            with open(os.path.join(DOCK, address)) as f:
                glyph = f.read()
        except OSError:
            glyph = "\uf2d0"
        name = label(title, ellipsize=True)
        name.set_max_width_chars(20)
        back = Gtk.Button(child=box(False, 8, icon(glyph), name), css_classes=["open"])
        back.connect("clicked", lambda *_: undock(address))
        shut = button("", lambda: hypr_socket(f'dispatch hl.dsp.window.close({{ window = "address:{address}" }})'), "shut",
                      icon="\uf00d", tooltip=f"Close {title}")
        shut.set_valign(Gtk.Align.CENTER)
        return box(False, 0, back, shut, classes=("chip",))


if __name__ == "__main__":
    Dock().run([])
