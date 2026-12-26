#!/usr/bin/env python3
# windock.py — the dock of minimized panels (Modern), after DevFlow's: a small bar at the bottom of the screen, on
# every workspace, with a chip for each; a click brings the window back where it was, its x closes it. Dragged, by
# any part of it, it goes anywhere on any screen and stays there (PLACE).
# Started by the first panel that's minimized (gtkkit's ViewHost.minimize, with gtk4-layer-shell loaded first) and
# gone with the last one. What's in it is what waits on Hyprland's hidden workspace; it follows Hyprland's events,
# nothing polls.
import json, os, sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import gi
gi.require_version("Gtk4LayerShell", "1.0")
from gtkkit import (DOCK, DOCK_SPACE, Gdk, Gio, GLib, Gtk, animations_on, box, button, hypr_events, hypr_query, hypr_socket, icon,
                    install_css, label, undock)
from gi.repository import Gtk4LayerShell as Layer

PLACE = os.path.expanduser("~/.local/state/panels/dock.json")   # its middle, as parts of the screen's width and height
FIRST = (.5, 1)      # nowhere yet: the bottom, in the middle
EDGE = 14            # px it keeps from the screen's edges
NEAR = 14            # px from the middle, and it's in it
HELD = 6             # px the mouse goes before a press on a chip is a drag

CSS = """
window.panel.dock { background: transparent; backdrop-filter: none; }
.dock-bar { background: var(--raised); border: 1px solid alpha(var(--text), .14); border-radius: 16px; padding: 5px; }
.chip { background: var(--hover); border-radius: 11px; }
.chip:hover { background: alpha(var(--text), .12); }
.chip button, .chip button:hover, .chip button:active { background: transparent; border-color: transparent; box-shadow: none; }
.chip .open { min-height: 34px; padding: 0 4px 0 11px; font-size: 13px; font-weight: 500; }
.chip .shut { min-height: 24px; min-width: 24px; margin-right: 5px; border-radius: 6px; }
.dock-bar.held { border-color: alpha(var(--text), .4); }
.chip .shut:hover { background: alpha(var(--text), .14); }
"""


class Dock(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="panels.dock", flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.win, self.shown, self.screen, self.held = None, None, "", None
        try:
            with open(PLACE) as f:
                self.at = tuple(min(1, max(0, float(n))) for n in json.load(f))[:2]
            assert len(self.at) == 2
        except (OSError, ValueError, TypeError, AssertionError):
            self.at = FIRST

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
        Layer.set_anchor(self.win, Layer.Edge.LEFT, True)
        self.on_screen(next((m for m in self.screens() if m["focused"]), None))
        drag = Gtk.GestureDrag(propagation_phase=Gtk.PropagationPhase.CAPTURE)   # (before the chips' buttons)
        drag.connect("drag-begin", lambda *_: self.hold())
        drag.connect("drag-update", self.drag)
        drag.connect("end", lambda *_: self.let_go())
        self.win.add_controller(drag)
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
        self.put()
        self.win.present()
        return False

    # ---- where it is --------------------------------------------------------------------------------
    def screens(self):
        return hypr_query("monitors") or []

    def on_screen(self, m):
        """On that screen (Hyprland's word for it), if it isn't."""
        if not m or m["name"] == self.screen:
            return
        shown = self.win.get_display().get_monitors()
        for i in range(shown.get_n_items()):
            if shown.get_item(i).get_connector() == m["name"]:
                self.screen = m["name"]
                Layer.set_monitor(self.win, shown.get_item(i))

    def room(self):
        """Its screen without the bar: x, y, width, height."""
        m = next((m for m in self.screens() if m["name"] == self.screen), None)
        if not m:
            return None
        wide, high = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
        left, top, right, bottom = m["reserved"]
        return m["x"] + left, m["y"] + top, wide / m["scale"] - left - right, high / m["scale"] - top - bottom

    def size(self):
        wide = self.bar.measure(Gtk.Orientation.HORIZONTAL, -1)[1]
        return wide, self.bar.measure(Gtk.Orientation.VERTICAL, wide)[1]

    def put(self):
        """Its middle at self.at, all of it on the screen. From the nearer of the top and the bottom: the bar at the top
        coming and going doesn't move it."""
        room = self.room()
        if not room:
            return
        (_, _, wide, high), (w, h) = room, self.size()
        x = max(EDGE, min(self.at[0] * wide - w / 2, wide - w - EDGE))
        y = max(EDGE, min(self.at[1] * high - h / 2, high - h - EDGE))
        low = y + h / 2 > high / 2
        near, far = (Layer.Edge.BOTTOM, Layer.Edge.TOP) if low else (Layer.Edge.TOP, Layer.Edge.BOTTOM)
        Layer.set_anchor(self.win, near, True)
        Layer.set_anchor(self.win, far, False)
        Layer.set_margin(self.win, near, round(high - h - y if low else y))
        Layer.set_margin(self.win, Layer.Edge.LEFT, round(x))

    # The mouse is asked of Hyprland: in the dock's own window it's where it is from a corner that moves with it.
    def hold(self):
        mouse, room = hypr_query("cursorpos"), self.room()
        self.held = None
        if mouse and room:
            (x, y, wide, high), (w, h) = room, self.size()
            middle = (max(EDGE + w / 2, min(self.at[0] * wide, wide - w / 2 - EDGE)), max(EDGE + h / 2, min(self.at[1] * high, high - h / 2 - EDGE)))
            self.held = mouse["x"] - x - middle[0], mouse["y"] - y - middle[1], mouse["x"], mouse["y"]
            self.moving = False

    def drag(self, gesture, _dx, _dy):
        mouse = self.held and hypr_query("cursorpos")
        if not mouse:
            return
        if not self.moving:
            if max(abs(mouse["x"] - self.held[2]), abs(mouse["y"] - self.held[3])) < HELD:
                return
            self.moving = True
            gesture.set_state(Gtk.EventSequenceState.CLAIMED)   # no click on what it was held by
            self.bar.add_css_class("held")
            self.win.set_cursor_from_name("grabbing")
        x, y, wide, high = self.room() or (0, 0, 1, 1)
        across, down = mouse["x"] - x - self.held[0], mouse["y"] - y - self.held[1]
        if abs(across - wide / 2) < NEAR:
            across = wide / 2
        self.at = min(1, max(0, across / wide)), min(1, max(0, down / high))
        self.put()

    def let_go(self):
        if not self.held or not self.moving:
            self.held = None
            return
        mouse = hypr_query("cursorpos")
        for m in self.screens() if mouse else ():   # let go on another screen: there
            wide, high = (m["height"], m["width"]) if m.get("transform", 0) % 2 else (m["width"], m["height"])
            wide, high = wide / m["scale"], high / m["scale"]
            if m["name"] != self.screen and m["x"] <= mouse["x"] < m["x"] + wide and m["y"] <= mouse["y"] < m["y"] + high:
                self.at = (mouse["x"] - m["x"]) / wide, (mouse["y"] - m["y"]) / high
                self.on_screen(m)
                self.put()
                break
        self.held = None
        self.bar.remove_css_class("held")
        self.win.set_cursor(None)
        os.makedirs(os.path.dirname(PLACE), exist_ok=True)
        with open(PLACE, "w") as f:
            json.dump([round(n, 4) for n in self.at], f)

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
