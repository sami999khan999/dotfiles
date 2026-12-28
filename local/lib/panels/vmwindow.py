#!/usr/bin/env python3
# vmwindow.py — the isolated VM's window (`isolated-vm`; system/vm, MANUAL.md "Isolated VM"): a slim bar in this
# desktop's look over the VM's screen. Opening it starts the VM. Closing it, or anything else that ends it (a crash, logging out),
# switches the VM off, and whenever the VM goes off everything in it is deleted (system/vm/qemu-hook).
#
#   The bar       drag it to move the window when it floats (Super + T); a double click is full screen
#   Full screen   the bar goes; the pointer at the top edge brings it back
#   Minimize      F12 (or Ctrl+Alt+M), also from inside the VM: into the panels' dock (windock.py); not Ctrl+M, Enter in a terminal.
#                 Hyprland itself does it (hypr/modules/vm.lua), so it works at once when this program is stuck; the keys
#                 here are for when that config isn't loaded. The VM is frozen while it's there, and goes on where it was when the window is back
#   Start fresh   the VM off at once, everything in it deleted, and a new one started. With newer code than this window
#                 runs, the window starts again too (and asks for the password)
#   That and closing take two presses: what was in the VM can't be brought back.
#
# GTK 3, unlike the panels: it began around SPICE's widget. The screen is vmscreen.py. libvirt asks for the password
# (polkit) once per window. What virt-manager's window offers and this one must not: the clipboard, dropping files on
# the screen, USB, smart cards, a microphone. domain.xml has none of them; here they're never asked for.
import ctypes, os, socket, subprocess, sys, threading, time
import xml.etree.ElementTree as ET
import gi

gi.require_version("Gdk", "3.0")   # or the newest is taken
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [os.path.join(HERE, "..", "theme"), os.path.join(HERE, "..", "hypr")]
import hyprsock
import themelib
import vmscreen
from vmscreen import Screen

NAME, URI = "isolated", "qemu:///system"
MODERN = themelib.style() != themelib.TERMINAL
ICONS = os.path.join(themelib.STYLES, themelib.style(), "icons")
GLYPHS = {"shield": "\U000f0498", "play": "\uf04b", "restart": "\uf021",
          "full-screen": "\uf065", "quit-full-screen": "\uf066", "close": "\uf00d", "danger-triangle": "\uf071",
          "minus": "\uf068"}
DOCK = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "panels-dock")   # as in gtkkit.py, which is GTK 4
DISK = "/dev/mapper/isolated-vm"   # there while the VM has one: qemu-hook
STALE = 60   # seconds frozen after which its connections count as dead


def code():
    """When the files this window runs were written."""
    return [os.stat(f).st_mtime_ns for f in (__file__, vmscreen.__file__, hyprsock.__file__, themelib.__file__)]


LOADED = code()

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
    b.words = Gtk.Label(label=text, no_show_all=True, visible=bool(text))
    line = Gtk.Box(spacing=7, halign=Gtk.Align.CENTER)
    if glyph:
        line.add(picture(glyph, 15))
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
        self.still, self.turn = False, threading.Lock()   # whether it's to be frozen; one freezing or thawing at a time
        self.frozen = False   # whether it is
        self.since = self.card = None   # when it was frozen; its network card while that's out

    def connect(self):
        import libvirt
        if not self.conn:   # its events come through GTK's own loop: a loop of libvirt's would run GTK's in a second thread
            libvirt.virEventRegisterDefaultImpl()
        threading.Thread(target=self.listen, daemon=True).start()

    def listen(self):
        import libvirt
        self.lib = libvirt
        libvirt.registerErrorHandler(lambda *_: None, None)   # or it prints each one itself
        try:
            self.conn = libvirt.open(URI)
        except libvirt.libvirtError as e:
            self.tell("gone", str(e))
            return
        self.conn.domainEventRegisterAny(None, libvirt.VIR_DOMAIN_EVENT_ID_LIFECYCLE, lambda _c, dom, *_: dom.name() == NAME and self.tell(self.state()), None)
        self.tell(self.state())

    def tell(self, state, problem=""):
        GLib.idle_add(lambda: self.changed(state, problem) and False)

    def state(self):
        try:
            on = self.conn.lookupByName(NAME).state()[0] not in (self.lib.VIR_DOMAIN_SHUTOFF, self.lib.VIR_DOMAIN_CRASHED)
            return "on" if on else "off"
        except self.lib.libvirtError:
            return "gone"

    def ask(self, what):
        """create, or fresh: off at once (and so wiped) first."""
        def work():
            try:
                dom = self.conn.lookupByName(NAME)
                self.current(dom)
                self.card = None   # a new start has its own
                if what == "fresh" and dom.isActive():
                    dom.destroy()
                dom.createWithFlags(self.lib.VIR_DOMAIN_START_AUTODESTROY)   # off when this window's connection ends, however that happens
            except (self.lib.libvirtError, RuntimeError) as e:
                self.tell(self.state(), str(e))
        threading.Thread(target=work, daemon=True).start()

    def pause(self, still):
        """Everything in it stops where it is (its processors get no time), or goes on. Quick changes of mind end at the last."""
        self.still = still

        def work():
            with self.turn:
                try:
                    dom = self.conn.lookupByName(NAME)
                    now = dom.state()[0]
                    if self.still and now == self.lib.VIR_DOMAIN_RUNNING:
                        dom.suspend()
                        self.frozen, self.since = True, time.clock_gettime(time.CLOCK_BOOTTIME)   # counts this PC's own sleep too
                    elif not self.still and now == self.lib.VIR_DOMAIN_PAUSED:
                        dom.resume()
                    if not self.still:
                        self.frozen = False
                        since, self.since = self.since, None
                        if self.card or since is not None and time.clock_gettime(time.CLOCK_BOOTTIME) - since > STALE:
                            self.replug(dom)
                except self.lib.libvirtError as e:
                    self.tell(self.state(), str(e))
        if self.conn:
            threading.Thread(target=work, daemon=True).start()

    def replug(self, dom):
        """Its network card out and in again, half a second without network. While it was frozen, sites and the router dropped its
        connections, but its own clock stood still: Chromium took them for fresh and waited on them for minutes, every page
        stuck. Losing its address makes it drop them at once. (Only the cable out: the VM keeps its address for 6 s.)"""
        def card():
            return ET.fromstring(dom.XMLDesc()).find("devices/interface")
        nic = card()
        if nic is not None:
            for name in ("alias", "target"):   # made anew by libvirt; the rest (its MAC address, its slot) stays
                for old in nic.findall(name):
                    nic.remove(old)
            self.card = ET.tostring(nic, encoding="unicode")
            dom.detachDeviceFlags(self.card, self.lib.VIR_DOMAIN_AFFECT_LIVE)
        until = time.monotonic() + 60
        while self.card and not self.still and time.monotonic() < until:   # minimized meanwhile: the rest when it's back
            if card() is None:   # the VM lets go of it itself, later when it's busy
                try:
                    dom.attachDeviceFlags(self.card, self.lib.VIR_DOMAIN_AFFECT_LIVE)
                    self.card = None
                except self.lib.libvirtError:
                    if not dom.isActive():
                        raise
            time.sleep(.05)

    def current(self, dom):
        if DISK not in dom.XMLDesc():
            raise RuntimeError("Its setup is an older one that keeps what's in it. Shut it down, then run: sudo ~/dotfiles/system/vm/install.sh")

    def end(self, then):
        """Off, for closing the window. then() in GTK's thread once it's off, and so wiped."""
        def work():
            for again in (False, True):   # a second time on a new connection, if the first was lost (libvirt restarted)
                try:
                    conn = self.lib.open(URI) if again else self.conn
                    dom = conn.lookupByName(NAME)
                    if dom.isActive():
                        dom.destroy()
                    break
                except Exception:
                    pass
            GLib.idle_add(then)
        threading.Thread(target=work, daemon=True).start()

    def screen(self):
        """A connection to its screen: a file descriptor, never a network port."""
        dom = self.conn.lookupByName(NAME)
        self.current(dom)
        ours, theirs = socket.socketpair()   # made here, not by openGraphicsFD: QEMU lets in who made it, and that is root there
        with theirs:
            dom.openGraphics(0, theirs.fileno(), 0)
        return ours.detach()


class Window(Gtk.Window):
    def __init__(self, machine):
        super().__init__(title="Isolated VM", decorated=False)
        self.set_default_size(1200, 740)
        self.vm = machine(self.changed)
        self.state, self.display = "wait", None
        self.begun = self.full = False
        self.asked = None

        self.dot = classed(Gtk.Label(label="\u25cf"), "dot")
        self.says = classed(Gtk.Label(), "state")
        self.fresh = button("Start fresh", "restart", self.start_fresh, "danger", tip="Delete everything in it and start a new one")
        self.shut = button("", "close", self.close, tip="Close: the VM goes off and everything in it is deleted")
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
        for w in (self.shut, self.wide, button("", "minus", self.minimize, tip="Minimize and pause the VM (F12)"), self.fresh):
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
        self.connect("key-press-event", self.shortcut)   # before the VM's screen gets the key
        self.connect("delete-event", self.closing)   # its button, Super + W
        self.connect("destroy", lambda *_: Gtk.main_quit())
        self.page("shield", "Opening the VM", "It may ask for your password.")
        self.paint()
        self.docked = False
        threading.Thread(target=hyprsock.follow, args=(self.moved, self.where), daemon=True).start()
        self.vm.connect()

    # ---- frozen while it's in the dock -------------------------------------------------------------
    def moved(self, events):
        if any(e.startswith((b"movewindowv2>>", b"activespecial>>")) for e in events):
            self.where()

    def where(self):
        """Asked of Hyprland, however the window went into the dock or came out of it. (In hyprsock's thread.)
        Until it answers: on a busy PC it can take longer than hyprsock waits, and the VM stayed frozen with its window back."""
        while (windows := hyprsock.query("clients")) is None or (screens := hyprsock.query("monitors")) is None:
            time.sleep(.3)
        me = next((c for c in windows if c["pid"] == os.getpid()), None)
        if me:
            place = me["workspace"]["name"]   # the dock's workspace can itself be in view: focusing a window on it does that
            GLib.idle_add(self.put, place == "special:panels" and all(m["specialWorkspace"]["name"] != place for m in screens))

    def touched(self, _w, event):
        """The pointer or a key on the VM's screen: it's in view, whatever else was said, so the VM goes on."""
        if event.type not in (Gdk.EventType.MOTION_NOTIFY, Gdk.EventType.BUTTON_PRESS, Gdk.EventType.KEY_PRESS):
            return False
        if self.docked:
            self.put(False)
        elif self.vm.frozen and not self.vm.turn.locked():   # thawing it failed
            self.rest()
        return False

    def put(self, docked):
        if docked != self.docked:
            self.docked = docked
            self.rest()
            self.paint()
        return False

    def rest(self):
        self.vm.pause(self.docked and self.state == "on")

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
                       "fresh": ("Starting", "wait")}[self.state]
        if self.state == "on" and self.docked:
            words, kind = "Paused", "wait"
        self.says.set_text(words)
        for c in ("on", "wait"):
            (self.dot.get_style_context().add_class if c == kind else self.dot.get_style_context().remove_class)(c)
        self.fresh.set_visible(self.state == "on")

    def changed(self, state, problem=""):
        """What libvirt says, now or after something happened."""
        first, self.begun = not self.begun, True
        if state == "on":
            if self.state != "on":
                self.state = "on"
                if self.docked:   # minimized while it was starting
                    self.rest()
            if not self.display:
                self.open_screen()
        elif state == "off" and self.state == "fresh" and not problem:
            return   # the old one has gone, the new one is on its way
        else:
            self.close_screen()
            self.state = state
            if state == "gone":
                self.page("danger-triangle", "Can't open the VM", problem or "It isn't set up on this PC: system/vm/install.sh", ("Try again", None, self.again), True)
            elif problem:
                self.page("danger-triangle", "The VM didn't start", problem, ("Try again", "play", self.start), True)
            elif first:   # opening the window is asking for the VM
                self.start()
            elif os.path.lexists(DISK):
                self.page("danger-triangle", "The VM is off, but not wiped", "Its disk is still in use. Starting it again wipes it first.", ("Start", "play", self.start), True)
            else:
                self.page("shield", "The VM is off", "Everything in it is deleted. The next start is a fresh one.", ("Start", "play", self.start))
        self.paint()

    # ---- its screen --------------------------------------------------------------------------------
    def open_screen(self):
        try:
            self.display = Screen(self.vm.screen(), self.lost)
        except Exception as e:   # libvirtError, or a screen that went as it was asked for
            self.lost(str(e))
            return
        self.display.connect("event", self.touched)   # comes before the screen's own handlers, which end each event
        self.fill(classed(self.display, "screen"))
        self.display.grab_focus()

    def lost(self, why=""):
        """The screen's connection ended: the VM is going off (libvirt says so in a moment), or another window took it."""
        self.close_screen()
        if self.state == "on":
            self.page("shield", "The screen was closed", why or "The VM is still running. Another window may be showing it.",
                      ("Show it here", None, lambda: self.changed("on")))

    def close_screen(self):
        old, self.display = self.display, None
        if old:
            old.close()

    # ---- the buttons -------------------------------------------------------------------------------
    def start(self, what="create"):
        self.state = "fresh" if what == "fresh" else "wait"
        self.close_screen()
        self.page("shield", "Starting", "Its desktop shows in a moment.")
        self.paint()
        if code() != LOADED:
            self.vm.end(lambda: os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)]))
        else:
            self.vm.ask(what)

    def start_fresh(self):
        if self.sure(self.fresh, "Delete everything?"):
            self.start("fresh")

    def again(self):
        self.begun, self.state = False, "wait"
        self.page("shield", "Opening the VM", "It may ask for your password.")
        self.paint()
        self.vm.connect()

    def closing(self, *_):
        """True keeps the window: it asks first while the VM has something to lose, and goes when the VM is off."""
        if self.state == "on":
            if self.full:
                self.slide.set_reveal_child(True)
            if not self.sure(self.shut, "Close and delete everything?"):
                return True
        self.hide()
        self.close_screen()
        self.vm.end(self.destroy)
        return True

    def sure(self, b, question):
        """The first press asks, in the button; the same again within 3 s means yes."""
        if self.asked == b:
            GLib.source_remove(self.disarm)
            self.calm_down()
            return True
        if self.asked:
            GLib.source_remove(self.disarm)
            self.calm_down()
        self.asked, self.was = b, b.words.get_text()
        b.words.set_text(question)
        b.words.show()
        classed(b, "armed")
        self.disarm = GLib.timeout_add(3000, self.calm_down)
        return False

    def calm_down(self):
        b, self.asked = self.asked, None
        b.get_style_context().remove_class("armed")
        b.words.set_text(self.was)
        b.words.set_visible(bool(self.was))
        return False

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

    def shortcut(self, _w, e):
        both = Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.MOD1_MASK
        held = e.state & (both | Gdk.ModifierType.SHIFT_MASK | Gdk.ModifierType.MOD4_MASK)
        if e.hardware_keycode == 96 and not held or e.hardware_keycode == 58 and e.state & both == both:   # F12 alone; the M key, whatever the layout
            self.minimize()
            return True
        return False

    def minimize(self):
        """Into the dock like the panels (gtkkit's ViewHost.minimize): a click there, or opening the VM again, brings it back."""
        me = next((c["address"] for c in hyprsock.query("clients") or [] if c["pid"] == os.getpid()), None)
        if not me:
            return
        if self.display:
            self.display.unfocused(None, None)   # Ctrl and Alt are still down in the VM
        os.makedirs(DOCK, exist_ok=True)
        with open(os.path.join(DOCK, me), "w") as f:
            f.write(GLYPHS["shield"])
        hyprsock.request(f'dispatch hl.dsp.window.move({{ workspace = "special:panels", follow = false, window = "address:{me}" }})')
        subprocess.Popen([sys.executable, os.path.join(HERE, "windock.py")], start_new_session=True,   # ends at once if it's up
                         env={**os.environ, "LD_PRELOAD": "/usr/lib/libgtk4-layer-shell.so", "GSK_RENDERER": "cairo", "GDK_DISABLE": "vulkan,gl"})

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


def private():
    """The VM's picture passes through this program: not in a crash dump, not readable by the user's other programs, not
    swapped out to the SSD. And drawn in time: ahead of the other apps while every core is busy."""
    ctypes.CDLL(None).prctl(4, 0)   # PR_SET_DUMPABLE: also no debugger, no /proc/<pid>/mem
    try:
        with open("/proc/self/cgroup") as f:
            own = f.read().strip().split("::")[-1]
        if own.endswith(".scope") and "vmwindow" in own:   # a scope of its own (uwsm), not a terminal's
            for name, value in (("memory.swap.max", "0"), ("cpu.weight", "1000")):
                with open(f"/sys/fs/cgroup{own}/{name}", "w") as f:
                    f.write(value)
    except OSError:
        pass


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
    private()
    main()
    Gtk.main()
