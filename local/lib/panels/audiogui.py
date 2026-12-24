#!/usr/bin/env panel
# audiogui.py — the audio panel as a GTK window (Tokyo Night): outputs, inputs and what's playing.
# Running it again closes it. Also a section of the Control Center.
#
#   each row   name, volume slider, percentage, Mute, Use (outputs and inputs: the one in use says so)
#   keys       ↑↓ select   ←→ volume   m mute   Enter use it   w wiremix (everything else)
#
# Reading and changing the volumes is audiopanel.py's (pactl); this only draws it.
import os, subprocess, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, debounced, icon, label, rule_heading, run, scrolled, themelib
from uikit import carded_rows
import audiopanel

CSS = """
/* the slider itself is styled in gtkkit.py */
/* the Control Center card: a thin volume line, no knob, like the terminal card's meter */
.audio-tile scale trough, .audio-tile scale highlight { min-height: 2px; }
.audio-tile scale slider { min-width: 0; min-height: 0; margin: 0; padding: 0; background: transparent; }
.audio-tile scale { min-height: 0; padding: 0; margin: 0; }
.audio-tile scale contents, .audio-tile scale trough { margin: 0; padding: 0; }
.audio-tile scale:disabled trough { background: #292e42; }
.audio-tile scale:disabled highlight { background: transparent; }
.red { color: #f7768e; }
.in-use { color: #9ece6a; }
"""
WHAT = {"sink": "sink", "source": "source", "input": "sink-input"}   # pactl's word for each kind
TUI = os.path.expanduser("~/.config/hypr/scripts/tui.sh")


MODERN = themelib.style() != themelib.TERMINAL
G_LOUD, G_MUTED = "\U000f057e", "\U000f0581"
G_KIND = {"sink": "\U000f04c3", "source": "\U000f036c", "input": "\U000f0387"}


class Audio(View):
    title = "Audio"
    interval = 0   # no timer: follow() reloads when PipeWire reports a change
    hints = [("↑↓", "select"), ("←→", "volume"), ("m", "mute"), ("Enter", "use it"), ("w", "wiremix"),
             ("Esc", "close")]
    css = CSS
    icon = "\U000f057e"   # as the terminal card

    @property
    def tile_info(self):
        return next((d["name"] for k, d in self.rows if k == "sink" and d["default"]), "no output")

    def __init__(self):
        super().__init__()
        self.rows = []          # audiopanel.load(): ("#", title) headings and (kind, device) entries
        self.shape = None       # what the list was built from; rebuilt only when it changes
        self.widgets = {}       # (kind, id) -> {"row", "name", "scale", "pct", "mute", "default"}
        self.sel = None         # (kind, id) of the selected row, kept across rebuilds
        self.updating = False   # while refresh() moves the sliders, their changes aren't user input
        self.reload_queued = False
        self.shown, self.stale = True, False   # hidden (the Control Center's workspace): reload once shown
        # a slider drag sets the volume once it rests a moment, not a pactl process per pixel
        self.set_volume = debounced(lambda args: audiopanel.pactl(*args), 60)

    popup = "~/.local/lib/panels/audiogui.py"

    def header_extra(self):
        return [button("Wiremix", self.wiremix, "flat", tooltip="Everything else: per-app routing, profiles (w)")]

    def build(self):
        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE)
        if self.compact:
            self.list.add_css_class("audio-tile")
            self.hints = [("←→", "volume"), ("m", "mute"), ("enter", "default"), ("w", "wiremix")]
        self.list.connect("row-selected", lambda _l, row: row and setattr(self, "sel", row.key))
        self.list.set_activate_on_single_click(False)   # a click selects; Enter / double-click makes default
        self.list.connect("row-activated", lambda _l, row: self.act("ENTER", row.key))
        wrap = box(True, 0, self.list)
        for edge in ("start", "end"):
            getattr(wrap, f"set_margin_{edge}")(8 if not MODERN else 0 if self.compact else 22)
        wrap.set_margin_bottom(12)
        wrap.set_margin_top(12 if not self.compact else 0 if MODERN else 4)
        self.refresh()
        threading.Thread(target=self.follow, daemon=True).start()
        return scrolled(wrap)

    def follow(self):
        """pactl subscribe: a sink, source, stream or the defaults changed, reload (once for a burst).
        It was 5 pactl runs every second; pactl's own runs only show as "client" events, ignored."""
        while True:
            # it ends with this program: left running, a few dozen of them used up PipeWire's connections (no sound)
            p = subprocess.Popen(["setpriv", "--pdeathsig", "TERM", "pactl", "subscribe"], stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, text=True)
            for line in p.stdout:
                if " on client " not in line and not self.reload_queued:
                    self.reload_queued = True
                    GLib.timeout_add(100, self.reload)
            p.wait()
            GLib.idle_add(lambda: self.refresh() and False)   # PipeWire restarted: catch up
            time.sleep(2)

    def reload(self):
        self.reload_queued = False
        if not self.shown:   # nobody sees it: five pactl runs once it shows again, not on every change
            self.stale = True
            return False
        self.refresh()
        if self.on_change:
            self.on_change()
        return False

    def shown_changed(self, shown):
        self.shown = shown
        if shown and self.stale:
            self.stale = False
            self.refresh()

    # ---- drawing ---------------------------------------------------------------------------------
    def refresh(self):
        self.rows = audiopanel.load()
        shape = [(k, d.get("id"), d.get("name")) if k not in ("#", "") else (k, d) for k, d in self.rows]
        if shape != self.shape:
            self.shape = shape
            self.rebuild()
        self.update()

    def rebuild(self):
        clear(self.list)
        self.widgets = {}
        for kind, d in self.rows:
            if kind == "#":
                head = rule_heading(d)
                if self.compact and MODERN:
                    head = label(d, "caption")
                if self.compact and d != "Output":
                    head.set_margin_top(8)
                row = Gtk.ListBoxRow(selectable=False, activatable=False, child=head)
                row.key = None
            elif kind == "none":
                row = Gtk.ListBoxRow(selectable=False, activatable=False, child=label("nothing playing" if self.compact else "Nothing is playing", "dim"))
                row.key = None
            elif kind:
                row = self.device_row(kind, d)
            else:
                continue
            self.list.append(row)
        keys = [k for k in self.widgets]
        if not self.compact:
            carded_rows(self.list)
        if self.sel not in keys and keys:   # start on the default output
            self.sel = next((k for k, d in self.devices() if d["default"] and k[0] == "sink"), keys[0])
        if self.sel in self.widgets:
            row = self.widgets[self.sel]["row"]
            self.list.select_row(row)
            row.grab_focus()

    def device_row(self, kind, d):
        key = (kind, d["id"])
        look = MODERN and not self.compact   # an icon for the kind, Mute as an icon, "Default" as a word
        name = label(d["name"], ellipsize=True)
        name.set_hexpand(False)   # the slider takes the spare width
        name.set_size_request(150 if self.compact else 220, -1)
        if not self.compact:   # a long one is cut: every slider starts in the same place
            name.set_max_width_chars(1)
        scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, audiopanel.STEP)
        scale.set_draw_value(False)
        scale.set_hexpand(True)
        scale.set_size_request(90 if self.compact else 160, -1)
        scale.connect("value-changed", lambda s, k=key: self.slid(k, s.get_value()))
        if self.compact:   # the card's line is a meter, not a slider: a click (to focus the card)
            scale.set_can_target(False)   # mustn't set the volume; ←→ change it, like the terminal card
            scale.set_focusable(False)
        pct = label("", xalign=1.0)
        pct.set_size_request(48 if self.compact else 56, -1)
        mute = button("Mute", lambda k=key: self.act("m", k))
        mute.set_size_request(70 if self.compact else 84, -1)
        if look:
            mute = button("", lambda k=key: self.act("m", k), "flat", tooltip="Mute (m)", icon=G_LOUD)
        # a dot for the default device (hollow for the others), as on the Control Center card
        mark = label(" " if kind == "input" else "\u25cb", "dim")
        if look:
            mark = icon(G_KIND[kind], "dim")
        if self.compact and MODERN:   # the level stays a meter; the icon at the end mutes
            mark = icon(G_KIND[kind], "dim")
            mute = button("", lambda k=key: self.act("m", k), "flat", "small", tooltip="Mute (m)", icon=G_LOUD)
            line = box(False, 10, mark, name, scale, pct, mute)
        elif self.compact:
            line = box(False, 8, mark, name, scale, pct)
        else:
            line = box(False, 12, mark, name, scale, pct, mute)
        default = None
        if kind != "input" and not self.compact:   # compact (a Control Center tile): Enter / double-click
            default = button("Use", lambda k=key: self.act("ENTER", k), tooltip="Play through this one (Enter)" if kind == "sink"
                             else "Record with this one (Enter)")
            in_use = label("In use", "in-use", xalign=0.5)
            for w in (default, in_use):   # one or the other, in the same place
                w.set_size_request(76, -1)
                line.append(w)
        elif not self.compact:   # a playing app has no default: keep the space so every slider lines up
            gap = Gtk.Box()
            gap.set_size_request(76, -1)
            line.append(gap)
        row = Gtk.ListBoxRow(child=line)
        row.key = key
        self.widgets[key] = {"row": row, "name": name, "scale": scale, "pct": pct, "mute": mute, "default": default,
                             "mark": mark, "in_use": in_use if default else None}
        return row

    def update(self):
        """Values into the existing rows. A slider being dragged is left alone."""
        self.updating = True
        for key, d in self.devices():
            w = self.widgets.get(key)
            if not w:
                continue
            if not w["scale"].get_state_flags() & Gtk.StateFlags.ACTIVE:
                w["scale"].set_value(min(d["vol"], 100))
            w["scale"].set_sensitive(not d["mute"])
            w["pct"].set_text(("mute" if self.compact else "muted") if d["mute"] else f"{d['vol']}%")
            if key[0] != "input" and not MODERN:
                w["mark"].set_text("\u25cf" if d["default"] else "\u25cb")
                (w["mark"].add_css_class if d["default"] else w["mark"].remove_css_class)("accent")
            (w["pct"].add_css_class if d["mute"] else w["pct"].remove_css_class)("red")
            if MODERN:
                w["mute"].set_child(icon(G_MUTED if d["mute"] else G_LOUD, *(["red"] if d["mute"] else [])))
                w["mute"].set_tooltip_text("Unmute (m)" if d["mute"] else "Mute (m)")
            else:
                w["mute"].set_label("Unmute" if d["mute"] else "Mute")
            (w["name"].add_css_class if d["default"] else w["name"].remove_css_class)("bold")
            (w["row"].add_css_class if d["default"] else w["row"].remove_css_class)("default")
            if w["default"]:
                w["default"].set_visible(not d["default"])
                w["in_use"].set_visible(d["default"])
        self.updating = False

    def devices(self):
        return [((k, d["id"]), d) for k, d in self.rows if k in WHAT]

    # ---- actions ---------------------------------------------------------------------------------
    def slid(self, key, value):
        if self.updating:
            return
        self.set_volume((f"set-{WHAT[key[0]]}-volume", str(key[1]), f"{round(value)}%"))

    def act(self, k, key=None):
        """audiopanel's keys (LEFT/RIGHT volume, m mute, ENTER default) on a device."""
        key = key or self.sel
        d = dict(self.devices()).get(key)
        if not d:
            return
        audiopanel.act(key[0], d, k)
        if k == "ENTER" and key[0] != "input":
            self.say(f"{d['name']} is now the {'output' if key[0] == 'sink' else 'input'}")
        # no refresh() here: the change comes back as a PipeWire event, and follow() reloads then

    def wiremix(self):
        subprocess.Popen([TUI, "wiremix"], start_new_session=True,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.close()   # as Network's nmtui: a popup pinned above its backdrop would cover wiremix

    def key(self, keyval, state):
        if self.typing():
            return False
        name = Gdk.keyval_name(keyval) or ""
        if name in ("Left", "Right", "h", "l"):
            self.act("LEFT" if name in ("Left", "h") else "RIGHT")
        elif name == "m":
            self.act("m")
        elif name == "w":
            self.wiremix()
        else:
            return False
        return True


def make():
    """The view, for run() here and for the Control Center."""
    return Audio()


def main():
    run(make(), "panels.audio", (820, 630))


if __name__ == "__main__":
    main()
