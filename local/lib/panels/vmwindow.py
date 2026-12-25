#!/usr/bin/env python3
# vmwindow.py — the isolated VM's window (`isolated-vm`; system/vm, MANUAL.md "Isolated VM"): a slim bar in this
# desktop's look over the VM's screen. Opening it starts the VM; closing it leaves the VM running.
#
#   The bar       drag it to move the window when it floats (Super + T); a double click is full screen
#   Full screen   the bar goes; the pointer at the top edge brings it back
#   Shut down     asks the VM to switch off; if it hasn't after 20 s the button becomes Force off
#   Kill and wipe two presses, then the password: everything in the VM deleted (isolated-vm kill)
#
# GTK 3, unlike the panels: the screen is a SPICE widget and that has no GTK 4 version. libvirt asks for the password
# (polkit) once per window. What virt-manager's window offers and this one must not: the clipboard, dropping files on
# the screen, USB, smart cards, a microphone. domain.xml refuses them too; here they're never asked for.
import os, subprocess, sys, threading
import gi

gi.require_version("Gdk", "3.0")   # or the newest is taken
gi.require_version("Gtk", "3.0")
gi.require_version("SpiceClientGLib", "2.0")
gi.require_version("SpiceClientGtk", "3.0")
from gi.repository import Gdk, Gio, GLib, GObject, Gtk, SpiceClientGLib as Spice, SpiceClientGtk as SpiceGtk

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "theme"))
import themelib

NAME, URI = "isolated", "qemu:///system"
MODERN = themelib.style() != themelib.TERMINAL
ICONS = os.path.join(themelib.STYLES, themelib.style(), "icons")
GLYPHS = {"shield": "\U000f0498", "play": "\uf04b", "power": "\uf011", "trash-bin-trash": "\uf1f8",
          "full-screen": "\uf065", "quit-full-screen": "\uf066", "close": "\uf00d", "danger-triangle": "\uf071"}
FORCE_AFTER = 20   # s without an answer to Shut down

CSS = """
window { background: #16161e; color: #c0caf5; font-family: %(font)s; font-size: %(size)s; }
.bar { background: #16161e; min-height: 38px; padding: 0 6px 0 14px; border-bottom: 1px solid alpha(#c0caf5, .08); }
.title { font-weight: 600; }
.state { color: #a9b1d6; font-size: %(small)s; }
.dot { font-size: 9px; color: #565f89; } .dot.on { color: #9ece6a; } .dot.wait { color: #e0af68; }
image { -gtk-icon-palette: success currentColor, warning alpha(currentColor, .64); }
.lead { color: %(lead)s; }
button { background: transparent; background-image: none; border: 1px solid transparent; box-shadow: none; text-shadow: none; -gtk-icon-shadow: none;
         color: #a9b1d6; border-radius: %(radius)s; min-height: 26px; padding: 0 10px; outline-offset: -2px; }
button.square { min-width: 26px; padding: 0 4px; }
button:hover { background: alpha(#c0caf5, .08); color: #c0caf5; }
button:active { background: alpha(#c0caf5, .13); }
button:disabled { color: #565f89; }
button.danger:hover { background: alpha(#f7768e, .13); color: #f7768e; }
button.armed, button.armed:hover { background: #f7768e; color: #16161e; }
button.primary { background: #6b8fe0; color: #15151d; font-weight: 600; min-height: 32px; padding: 0 16px; }
button.primary:hover { background: #7f9fe8; color: #15151d; }
.page { background: %(page)s; }
.big { font-size: %(large)s; font-weight: 600; }
.words { color: #a9b1d6; }
.notice { color: %(lead)s; } .notice.bad { color: #f7768e; }
.screen { background: black; }
"""
LOOK = {"font": '"Geist", "Adwaita Sans", "JetBrainsMono Nerd Font Propo"', "size": "14px", "small": "12px", "large": "18px", "radius": "8px",
        "page": "#0e0e13", "lead": "mix(#9ece6a, #a9b1d6, .55)"} if MODERN else \
       {"font": '"JetBrainsMono Nerd Font"', "size": "10pt", "small": "9pt", "large": "13pt", "radius": "0", "page": "#16161e", "lead": "#6b8fe0"}


def picture(name, size=16, *classes):
    """The style's own icon, or its Nerd Font glyph in Terminal."""
    path = os.path.join(ICONS, f"{name}-symbolic.svg")
    if MODERN and os.path.exists(path):
        w = Gtk.Image.new_from_gicon(Gio.FileIcon.new(Gio.File.new_for_path(path)), Gtk.IconSize.BUTTON)
        w.set_pixel_size(size)
    else:
        w = Gtk.Label()
        w.set_markup(f'<span size="{size * 700}">{GLYPHS[name]}</span>')
    return classed(w, *classes)


def classed(w, *classes):
    for c in classes:
        w.get_style_context().add_class(c)
    return w


def button(text, glyph, act, *classes, tip=None):
    b = classed(Gtk.Button(relief=Gtk.ReliefStyle.NONE, valign=Gtk.Align.CENTER, tooltip_text=tip), *classes, *(() if text else ("square",)))
    b.words = Gtk.Label(label=text)
    line = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    if glyph:
        line.add(picture(glyph, 15))
    if text:
        line.add(b.words)
    b.add(line)
    b.set_can_focus("primary" in classes)   # keys belong to the VM, not to the bar
    b.connect("clicked", lambda _b: act())
    return b


class Machine:
    """The VM through libvirt, in threads: a call can wait for the password. changed(state, problem) comes in GTK's:
    state is on, off, or gone (no VM by that name, or no libvirt)."""

    def __init__(self, changed):
        self.changed, self.conn = changed, None

    def connect(self):
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        import libvirt
        self.lib = libvirt
        libvirt.registerErrorHandler(lambda *_: None, None)   # or it prints each one itself
        libvirt.virEventRegisterDefaultImpl()
        try:
            self.conn = libvirt.open(URI)
        except libvirt.libvirtError as e:
            self.tell("gone", str(e))
            return
        self.conn.domainEventRegisterAny(None, libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE, lambda _c, dom, *_: dom.name() == NAME and self.tell(self.state()), None)
        self.tell(self.state())
        while libvirt.virEventRunDefaultImpl() >= 0:
            pass

    def tell(self, state, problem=""):
        GLib.idle_add(lambda: self.changed(state, problem) and False)

    def state(self):
        try:
            on = self.conn.lookupByName(NAME).state()[0] not in (self.lib.VIR_DOMAIN_SHUTOFF, self.lib.VIR_DOMAIN_CRASHED)
            return "on" if on else "off"
        except self.lib.libvirtError:
            return "gone"

    def ask(self, what):
        """create, shutdown or destroy."""
        def work():
            try:
                getattr(self.conn.lookupByName(NAME), what)()
            except self.lib.libvirtError as e:
                self.tell(self.state(), str(e))
        threading.Thread(target=work, daemon=True).start()

    def screen(self):
        """A connection to its screen: a file descriptor, never a network port."""
        return self.conn.lookupByName(NAME).openGraphicsFD(0, 0)


class Window(Gtk.Window):
    def __init__(self, machine):
        super().__init__(title="Isolated VM", decorated=False)
        self.set_default_size(1200, 740)
        self.vm = machine(self.changed)
        self.state, self.session, self.display = "wait", None, None
        self.begun = self.full = self.armed = False
        self.force = self.disarm = 0

        self.dot = classed(Gtk.Label(label="\u25cf"), "dot")
        self.says = classed(Gtk.Label(), "state")
        self.wipe = button("Kill and wipe", "trash-bin-trash", self.kill, "danger", tip="Delete everything in it")
        self.off = button("Shut down", "power", self.shut_down)
        self.wide = button("", "full-screen", self.toggle_full, tip="Full screen")
        line = classed(Gtk.Box(spacing=6), "bar")
        self.bar = Gtk.EventBox()   # what the pointer drags the window by
        self.bar.add(line)
        self.bar.add_events(Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.bar.connect("button-press-event", self.grab)
        self.bar.connect("motion-notify-event", self.pull)
        self.held = None
        for w in (picture("shield", 16, "lead"), classed(Gtk.Label(label="Isolated VM", margin_start=4), "title"), self.dot, self.says):
            line.pack_start(w, False, False, 0)
        self.dot.set_margin_start(8)
        for w in (button("", "close", self.close, tip="Close (the VM keeps running)"), self.wide, self.off, self.wipe):
            line.pack_end(w, False, False, 0)

        self.holder = Gtk.Box()
        self.slide = Gtk.Revealer(valign=Gtk.Align.START, no_show_all=True)   # the bar's place in full screen
        edge = Gtk.EventBox(valign=Gtk.Align.START, height_request=2, no_show_all=True)
        edge.connect("enter-notify-event", lambda *_: self.slide.set_reveal_child(True))
        self.edge = edge
        self.under = Gtk.EventBox()   # the bar in full screen: leaving it (not for one of its buttons) hides it
        self.under.connect("leave-notify-event", lambda _w, e: e.detail != Gdk.NotifyType.INFERIOR and self.slide.set_reveal_child(False))
        self.slide.add(self.under)
        over = Gtk.Overlay()
        over.add(self.holder)
        over.add_overlay(edge)
        over.add_overlay(self.slide)
        self.root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.root.pack_start(self.bar, False, False, 0)
        self.root.pack_start(over, True, True, 0)
        self.add(self.root)
        self.connect("window-state-event", self.state_event)
        self.connect("destroy", lambda *_: Gtk.main_quit())
        self.page("shield", "Opening the VM", "It may ask for your password.")
        self.paint()
        self.vm.connect()

    # ---- what's shown ------------------------------------------------------------------------------
    def fill(self, w):
        for old in self.holder.get_children():
            self.holder.remove(old)
        self.holder.pack_start(w, True, True, 0)
        w.show_all()

    def page(self, glyph, title, words, act=None, bad=False):
        inside = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8, halign=Gtk.Align.CENTER, valign=Gtk.Align.CENTER)
        inside.add(picture(glyph, 40, "notice", *(["bad"] if bad else [])))
        inside.add(classed(Gtk.Label(label=title, margin_top=8), "big"))
        inside.add(classed(Gtk.Label(label=words, wrap=True, max_width_chars=60, justify=Gtk.Justification.CENTER), "words"))
        if act:
            b = button(*act, "primary")
            b.set_halign(Gtk.Align.CENTER)
            b.set_margin_top(10)
            inside.add(b)
        page = classed(Gtk.Box(), "page")
        page.pack_start(inside, True, True, 0)
        self.fill(page)

    def paint(self):
        words, kind = {"on": ("Running", "on"), "off": ("Off", ""), "gone": ("Not available", ""), "wait": ("Starting", "wait"),
                       "stopping": ("Shutting down", "wait"), "wiping": ("Wiping", "wait")}[self.state]
        self.says.set_text(words)
        for c in ("on", "wait"):
            (self.dot.get_style_context().add_class if c == kind else self.dot.get_style_context().remove_class)(c)
        self.off.set_visible(self.state in ("on", "stopping"))
        self.off.set_sensitive(self.state == "on" or bool(self.force == -1))
        self.off.words.set_text("Force off" if self.force == -1 else "Shut down")
        self.wipe.set_sensitive(self.state in ("on", "off", "stopping"))

    def changed(self, state, problem=""):
        """What libvirt says, now or after something happened."""
        first, self.begun = not self.begun, True
        if self.state == "wiping" and not problem:   # it goes and comes back meanwhile: kill() says when it's over
            return
        if state == "on":
            if self.state != "stopping" or problem:
                self.state = "on"
                self.calm()
            if not self.session:
                self.open_screen()
        else:
            self.calm()
            self.close_screen()
            self.state = state
            if state == "gone":
                self.page("danger-triangle", "Can't open the VM", problem or "It isn't set up on this PC: system/vm/install.sh", ("Try again", None, self.again), True)
            elif problem:
                self.page("danger-triangle", "The VM didn't start", problem, ("Try again", "play", self.start), True)
            elif first:   # opening the window is asking for the VM
                self.start()
            else:
                self.page("shield", "The VM is off", "What you did in it is kept until you wipe it.", ("Start", "play", self.start))
        self.paint()

    def calm(self):
        """No longer waiting for it to switch off."""
        if self.force > 0:
            GLib.source_remove(self.force)
        self.force = 0

    # ---- its screen --------------------------------------------------------------------------------
    def open_screen(self):
        s = self.session = Spice.Session()
        for prop in ("enable-usbredir", "enable-smartcard"):
            s.set_property(prop, False)
        shared = SpiceGtk.GtkSession.get(s)
        shared.set_property("auto-clipboard", False)
        shared.set_property("auto-usbredir", False)
        GObject.GObject.connect(s, "channel-new", self.channel)   # its own connect() is SPICE's
        try:
            s.open_fd(self.vm.screen())
        except Exception as e:   # libvirtError, or a screen that went as it was asked for
            self.lost(str(e))

    def channel(self, session, ch):
        GObject.GObject.connect(ch, "open-fd", lambda c, _tls: c.open_fd(self.vm.screen()))
        if isinstance(ch, Spice.MainChannel):
            ch.connect_after("channel-event", lambda _c, event: event != Spice.ChannelEvent.OPENED and session is self.session and self.lost())
        elif isinstance(ch, Spice.DisplayChannel) and not self.display and ch.get_property("channel-id") == 0:
            d = self.display = SpiceGtk.Display.new(session, 0)
            d.set_property("scaling", True)
            d.set_property("only-downscale", True)
            d.drag_dest_unset()   # a file dropped on it stays here
            self.fill(classed(d, "screen"))
            d.grab_focus()
        elif isinstance(ch, Spice.PlaybackChannel):
            self.sound = Spice.Audio.get(session, None)   # held, or there's no sound

    def lost(self, why=""):
        """The screen's connection ended: the VM is going off (libvirt says so in a moment), or another window took it."""
        self.close_screen()
        if self.state == "on":
            self.page("shield", "The screen was closed", why or "The VM is still running. Another window may be showing it.",
                      ("Show it here", None, lambda: self.changed("on")))

    def close_screen(self):
        old, self.session, self.display, self.sound = self.session, None, None, None
        if old:
            old.disconnect()

    # ---- the buttons -------------------------------------------------------------------------------
    def start(self):
        self.state = "wait"
        self.page("shield", "Starting", "Its desktop shows in a moment.")
        self.paint()
        self.vm.ask("create")

    def again(self):
        self.begun, self.state = False, "wait"
        self.page("shield", "Opening the VM", "It may ask for your password.")
        self.paint()
        self.vm.connect()

    def shut_down(self):
        if self.force == -1:
            self.vm.ask("destroy")
            return
        self.state = "stopping"
        self.force = GLib.timeout_add_seconds(FORCE_AFTER, self.no_answer)
        self.vm.ask("shutdown")
        self.paint()

    def no_answer(self):
        self.force = -1
        self.paint()
        return False

    def kill(self):
        ctx = self.wipe.get_style_context()

        def rest():
            self.armed, self.disarm = False, 0
            ctx.remove_class("armed")
            self.wipe.words.set_text("Kill and wipe")
            return False
        if not self.armed:
            self.armed = True
            ctx.add_class("armed")
            self.wipe.words.set_text("Delete everything?")
            self.disarm = GLib.timeout_add(3000, rest)
            return
        GLib.source_remove(self.disarm)
        rest()
        before, self.state = self.state, "wiping"
        self.paint()

        def work():
            r = subprocess.run([os.path.join(HERE, "..", "..", "bin", "isolated-vm"), "kill"], capture_output=True, text=True)
            GLib.idle_add(lambda: done(r.returncode, (r.stdout + r.stderr).strip().split("\n")[-1]) and False)

        def done(code, said):
            self.state = before
            now = self.vm.state()
            if code == 0:
                self.calm()
                self.close_screen()
                self.state = now
                self.page("shield", "Wiped", "Everything in it is gone. The next start is a fresh one.", ("Start", "play", self.start))
                self.paint()
            else:   # the password prompt was closed (126), or it says what's wrong
                self.changed(now, "" if code == 126 or now == "on" else said)
        threading.Thread(target=work, daemon=True).start()

    # ---- moving it, full screen --------------------------------------------------------------------
    def grab(self, _w, event):
        """The bar dragged moves the window when it floats (Super + T); a double click is full screen."""
        if event.button != 1:
            return False
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self.toggle_full()
        self.held = (event.x, event.y) if event.type == Gdk.EventType.BUTTON_PRESS and not self.full else None
        return True

    def pull(self, bar, event):
        """Moving starts once the pointer has gone a little way: at once, it would take the double click's second press."""
        if self.held and event.state & Gdk.ModifierType.BUTTON1_MASK and \
                bar.drag_check_threshold(int(self.held[0]), int(self.held[1]), int(event.x), int(event.y)):
            self.held = None
            self.begin_move_drag(1, int(event.x_root), int(event.y_root), event.time)
        return False

    def toggle_full(self):
        self.unfullscreen() if self.full else self.fullscreen()

    def state_event(self, _w, event):   # also when Hyprland does it (Super + F)
        full = bool(event.new_window_state & Gdk.WindowState.FULLSCREEN)
        if full == self.full:
            return
        self.full = full
        self.bar.get_parent().remove(self.bar)
        if full:
            self.under.add(self.bar)
        else:
            self.root.pack_start(self.bar, False, False, 0)
            self.root.reorder_child(self.bar, 0)
        self.slide.set_reveal_child(False)
        for w in (self.edge, self.slide):
            w.set_visible(full)
        self.under.show()
        self.wide.set_tooltip_text("Leave full screen" if full else "Full screen")
        line = self.wide.get_child()
        line.remove(line.get_children()[0])
        line.add(picture("quit-full-screen" if full else "full-screen", 15))
        line.show_all()


def main(machine=Machine):
    GLib.set_prgname("isolated-vm")   # its class, for Hyprland
    css = Gtk.CssProvider()
    css.load_from_data(themelib.recolor(CSS % LOOK).encode())
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_USER)
    w = Window(machine)
    w.show_all()
    w.paint()
    return w


if __name__ == "__main__":
    main()
    Gtk.main()
