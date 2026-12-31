# vmscreen.py — a VM's screen as a GTK 3 widget, over QEMU's own D-Bus display (docs: qemu.org "D-Bus display"), for
# vmwindow.py. Screen(fd, lost): fd is a private connection to QEMU (libvirt's openGraphics), lost(why) its end.
#
# Why not the SPICE widget: SPICE sends the screen every 30 ms and in strips, so the window showed 30 pictures a second
# at most, three in four of them torn. QEMU gives this one each picture as the VM finishes it, in shared memory: 58 a
# second, whole. They're taken in a thread of their own and the window draws the newest: taking them in GTK's loop left no
# time for the desktop's own messages, and Hyprland closed the window when 1 MB of those had piled up. Pictures, keys, the pointer and sound out are all it speaks: no clipboard, files, USB or microphone.
import mmap, os, socket, subprocess, threading
import cairo
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gio, GLib, Gtk

ROOT = "/org/qemu/Display1"
RGB = (0x20020888, 0x20028888)   # pixman's x8r8g8b8 and a8r8g8b8, cairo's RGB24: what virtio's screen is


def methods(name, **calls):
    """A D-Bus interface's XML: each method with the types it takes."""
    return f'<interface name="{name}">' + "".join(
        f'<method name="{m}">' + "".join(f'<arg type="{t}" direction="in"/>' for t in types.split()) + "</method>"
        for m, types in calls.items()) + '<property name="Interfaces" type="as" access="read"/></interface>'


PICTURES = methods("org.qemu.Display1.Listener", Scanout="u u u u ay", Update="i i i i u u ay", Disable="",
                   MouseSet="i i i", CursorDefine="i i i i ay")
SHARED = methods("org.qemu.Display1.Listener.Unix.Map", ScanoutMap="h u u u u u", UpdateMap="i i i i")
SOUND = methods("org.qemu.Display1.AudioOutListener", Init="t y b b u y u u b", Fini="t", SetEnabled="t b",
                SetVolume="t b ay", Write="t ay")

# a key's Linux code -> QEMU's number for it (the PC keyboard's own, +0x80 for the ones added later); the same below 89
KEYS = {n: n for n in range(1, 89)} | {
    89: 0x73, 92: 0x79, 93: 0x70, 94: 0x7B, 96: 0x9C, 97: 0x9D, 98: 0xB5, 99: 0x54, 100: 0xB8, 102: 0xC7, 103: 0xC8,
    104: 0xC9, 105: 0xCB, 106: 0xCD, 107: 0xCF, 108: 0xD0, 109: 0xD1, 110: 0xD2, 111: 0xD3, 113: 0xA0, 114: 0xAE,
    115: 0xB0, 117: 0x59, 119: 0xC6, 124: 0x7D, 125: 0xDB, 126: 0xDC, 127: 0xDD, 163: 0x99, 164: 0xA2, 165: 0x90, 166: 0xA4}
BUTTONS = {1: 0, 2: 1, 3: 2, 8: 5, 9: 6}   # GTK's button -> QEMU's
UP, DOWN, LEFT, RIGHT = 3, 4, 7, 8         # the wheel is buttons too


def peer(sock, flags=Gio.DBusConnectionFlags.NONE):
    """(stream, flags) for a connection straight to QEMU, no bus between."""
    return Gio.Socket.new_from_fd(sock.detach()).connection_factory_create_connection(), flags | Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT


class Screen(Gtk.DrawingArea):
    def __init__(self, fd, lost):
        super().__init__(can_focus=True)
        self.lost, self.pic, self.shared, self.voice = lost, None, None, None
        self.down, self.pressed, self.wheel = set(), set(), [0.0, 0.0]
        self.lock, self.dirty = threading.RLock(), None   # the picture and the sound; what changed since the last drawing
        stream, flags = peer(socket.socket(fileno=fd))
        self.qemu = Gio.DBusConnection.new_sync(stream, None, flags, None, None)
        self.qemu.connect("closed", lambda *_: self.over())
        self.ears = GLib.MainContext.new()
        threading.Thread(target=self.hear, daemon=True).start()
        m = Gdk.EventMask
        self.add_events(m.POINTER_MOTION_MASK | m.BUTTON_PRESS_MASK | m.BUTTON_RELEASE_MASK | m.SCROLL_MASK | m.SMOOTH_SCROLL_MASK |
                        m.KEY_PRESS_MASK | m.KEY_RELEASE_MASK | m.FOCUS_CHANGE_MASK | m.ENTER_NOTIFY_MASK | m.LEAVE_NOTIFY_MASK)
        for signal, act in (("draw", self.paint), ("motion-notify-event", self.moved), ("button-press-event", self.click),
                            ("button-release-event", self.click), ("scroll-event", self.scrolled), ("key-press-event", self.key),
                            ("key-release-event", self.key), ("enter-notify-event", self.entered), ("leave-notify-event", self.left),
                            ("focus-in-event", self.focused), ("focus-out-event", self.unfocused)):
            self.connect(signal, act)
        self.connect("realize", self.placed)
        self.at, self.sent_at = None, 0   # the pointer's newest place, and the timer that sends it
        self.seat, self.holds, self.inside = None, False, False

    # ---- talking to QEMU ---------------------------------------------------------------------------
    def hear(self):
        """The thread that takes the pictures and the sound."""
        self.ears.push_thread_default()   # what's registered here is answered here
        mine = []
        self.listen(mine, f"{ROOT}/Console_0", "org.qemu.Display1.Console", "RegisterListener", f"{ROOT}/Listener", (PICTURES, SHARED), self.picture)
        self.listen(mine, f"{ROOT}/Audio", "org.qemu.Display1.Audio", "RegisterOutListener", f"{ROOT}/AudioOutListener", (SOUND,), self.sound)
        while self.qemu:   # not loop.run(): a close() before it began would be missed
            self.ears.iteration(True)
        for c in mine:
            c.close(None, None)

    def listen(self, mine, path, iface, method, own, xml, answer):
        """Give QEMU one end of a new connection, on which it calls us (answer) with what's new.
        Nothing here waits: QEMU does, for our answers, while it sets each one up."""
        ours, theirs = socket.socketpair()
        fds = Gio.UnixFDList.new()
        handle = fds.append(theirs.fileno())
        theirs.close()
        nodes = [Gio.DBusNodeInfo.new_for_xml(f"<node>{x}</node>").interfaces[0] for x in xml]

        def called(_c, _who, _path, _iface, name, args, call):
            try:
                with self.lock:
                    answer(name, args, call)
            finally:
                call.return_value(None)

        def ready(_o, result):
            try:
                c = Gio.DBusConnection.new_finish(result)
            except GLib.Error:
                return   # it went meanwhile: "closed" says so
            for node in nodes:
                c.register_object(own, node, called, lambda *_: GLib.Variant("as", [n.name for n in nodes[1:]]), None)
            c.start_message_processing()
            mine.append(c)
        stream, flags = peer(ours, Gio.DBusConnectionFlags.DELAY_MESSAGE_PROCESSING)
        Gio.DBusConnection.new(stream, None, flags, None, None, ready)
        qemu = self.qemu
        if qemu:
            qemu.call_with_unix_fd_list(None, path, iface, method, GLib.Variant("(h)", (handle,)), None, Gio.DBusCallFlags.NONE, -1, fds, None, None)

    def tell(self, what, method, kinds, *values):
        if self.qemu:
            self.qemu.call(None, f"{ROOT}/Console_0", f"org.qemu.Display1.{what}", method, GLib.Variant(f"({kinds})", values) if kinds else None,
                           None, Gio.DBusCallFlags.NO_AUTO_START, -1, None, None)

    def over(self):
        if self.qemu:
            self.close()
            self.lost("")

    def close(self):
        qemu, self.qemu = self.qemu, None
        self.let_go()
        self.ears.wakeup()
        with self.lock:
            self.hush()
        if qemu and not qemu.is_closed():
            qemu.close(None, None)

    # ---- the picture -------------------------------------------------------------------------------
    def picture(self, name, args, call):
        """Copied before QEMU is answered, so the VM can't draw into it while it's being shown."""
        if name == "ScanoutMap":
            handle, offset, w, h, stride, form = args.unpack()
            fd = call.get_message().get_unix_fd_list().get(handle)
            try:
                self.shared = None
                if form in RGB and w and h and stride >= w * 4 and offset + stride * h <= os.fstat(fd).st_size:
                    memory = mmap.mmap(fd, offset + stride * h, mmap.MAP_PRIVATE, mmap.PROT_READ | mmap.PROT_WRITE)   # cairo wants it writable
                    self.shared = cairo.ImageSurface.create_for_data(memoryview(memory)[offset:], cairo.FORMAT_RGB24, w, h, stride)
            finally:
                os.close(fd)
            self.size(w, h)   # its UpdateMap follows
        elif name == "UpdateMap":
            self.copy(self.shared, *args.unpack())
        elif name == "Scanout":   # the same without shared memory: the picture is in the message
            w, h, stride, form = (args.get_child_value(i).get_uint32() for i in range(4))
            self.shared = None
            self.size(w, h)
            self.copy(self.sent(args, 4, w, h, stride, form), 0, 0, w, h)
        elif name == "Update":
            x, y, w, h = (args.get_child_value(i).get_int32() for i in range(4))
            stride, form = (args.get_child_value(i).get_uint32() for i in (4, 5))
            self.copy(self.sent(args, 6, w, h, stride, form), x, y, w, h, -x, -y)
        elif name == "Disable":
            self.shared = self.pic = None
            self.changed(0, 0, 0, 0)

    @staticmethod
    def sent(args, at, w, h, stride, form):
        data = bytearray(args.get_child_value(at).get_data_as_bytes().get_data())
        if form not in RGB or stride < w * 4 or len(data) < stride * (h - 1) + w * 4:
            return None
        data.extend(bytes(stride * h - len(data)) if len(data) < stride * h else b"")
        return cairo.ImageSurface.create_for_data(data, cairo.FORMAT_RGB24, w, h, stride)

    def size(self, w, h):
        if not self.pic or (self.pic.get_width(), self.pic.get_height()) != (w, h):
            self.pic = cairo.ImageSurface(cairo.FORMAT_RGB24, max(w, 1), max(h, 1))
            self.changed(0, 0, w, h)

    def copy(self, source, x, y, w, h, dx=0, dy=0):
        if not source or not self.pic:
            return
        source.mark_dirty()
        c = cairo.Context(self.pic)
        c.set_source_surface(source, -dx, -dy)
        c.rectangle(x, y, w, h)
        c.set_operator(cairo.OPERATOR_SOURCE)
        c.fill()
        self.changed(x, y, x + w, y + h)

    def changed(self, x, y, right, bottom):
        """Asks GTK's loop, once however many pictures come before it gets there, and after everything else it has to do."""
        if self.dirty:
            old = self.dirty
            self.dirty = min(x, old[0]), min(y, old[1]), max(right, old[2]), max(bottom, old[3])
        else:
            self.dirty = x, y, right, bottom
            GLib.idle_add(self.redraw, priority=GLib.PRIORITY_DEFAULT_IDLE)

    def redraw(self):
        with self.lock:
            (x, y, right, bottom), self.dirty = self.dirty, None
            scale, left, top = self.place()
        if self.pic and right:
            self.queue_draw_area(int(left + x * scale) - 1, int(top + y * scale) - 1, int((right - x) * scale) + 3, int((bottom - y) * scale) + 3)
        else:
            self.queue_draw()
        return False

    def place(self):
        """How the VM's screen lies in ours: shrunk to fit, never stretched, in the middle."""
        pic = self.pic   # the thread may take it away
        if not pic:
            return 1, 0, 0
        W, H, w, h = self.get_allocated_width(), self.get_allocated_height(), pic.get_width(), pic.get_height()
        scale = min(1, W / w, H / h)
        return scale, (W - w * scale) // 2, (H - h * scale) // 2

    def paint(self, _w, c):
        c.set_source_rgb(0, 0, 0)
        c.paint()
        with self.lock:
            if self.pic:
                scale, left, top = self.place()
                c.translate(left, top)
                c.scale(scale, scale)
                c.set_source_surface(self.pic, 0, 0)
                c.get_source().set_filter(cairo.FILTER_NEAREST if scale == 1 else cairo.FILTER_BILINEAR)
                c.rectangle(0, 0, self.pic.get_width(), self.pic.get_height())
                c.fill()
        return True

    def fit(self):
        """Tells the VM how big the screen this window is on is, so full screen is pixel for pixel: it's what the VM's own
        screen then says it is, and its desktop takes that as it starts (system/vm/hypr/vm.lua)."""
        top, display = self.get_toplevel().get_window(), self.get_display()
        monitor = top and display.get_monitor_at_window(top) or display.get_monitor(0)   # on none while it's minimized
        if monitor:
            size = monitor.get_geometry()
            self.tell("Console", "SetUIInfo", "qqiiuu", 0, 0, 0, 0, size.width, size.height)

    # ---- the pointer -------------------------------------------------------------------------------
    def placed(self, _w):
        self.fit()
        window = self.get_window()
        window.set_cursor(Gdk.Cursor.new_for_display(self.get_display(), Gdk.CursorType.BLANK_CURSOR))   # the VM draws its own
        # GTK's own thinning of pointer moves stops reading the desktop's messages until the next drawing: moved() thins them instead
        window.set_event_compression(False)

    def moved(self, _w, e):
        """A mouse reports up to 1000 moves a second: the newest goes to the VM every 8 ms, and before any click."""
        pic = self.pic
        scale, left, top = self.place()
        if pic and scale > 0:
            x, y = (min(max(int(v), 0), most - 1) for v, most in (((e.x - left) / scale, pic.get_width()), ((e.y - top) / scale, pic.get_height())))
            self.at = x, y
            if not self.sent_at:
                self.point()
                self.sent_at = GLib.timeout_add(8, self.rest)
        return True

    def point(self):
        if self.at:
            self.tell("Mouse", "SetAbsPosition", "uu", *self.at)
            self.at = None

    def rest(self):
        self.sent_at = 0
        self.point()
        return False

    def click(self, _w, e):
        n = BUTTONS.get(e.button)
        if n is None or e.type not in (Gdk.EventType.BUTTON_PRESS, Gdk.EventType.BUTTON_RELEASE):   # a double click also comes as its two
            return True
        self.grab_focus()
        self.moved(None, e)
        self.point()
        press = e.type == Gdk.EventType.BUTTON_PRESS
        (self.pressed.add if press else self.pressed.discard)(n)
        self.tell("Mouse", "Press" if press else "Release", "u", n)
        return True

    def scrolled(self, _w, e):
        ok, dx, dy = e.get_scroll_deltas()
        if not ok:
            D = Gdk.ScrollDirection
            dx, dy = {D.UP: (0, -1), D.DOWN: (0, 1), D.LEFT: (-1, 0), D.RIGHT: (1, 0)}.get(e.direction, (0, 0))
        for i, (d, back, on) in enumerate(((dx, LEFT, RIGHT), (dy, UP, DOWN))):   # a touchpad's small steps add up to notches
            self.wheel[i] += d
            while abs(self.wheel[i]) >= 1:
                n, step = (on, 1) if self.wheel[i] > 0 else (back, -1)
                self.wheel[i] -= step
                self.tell("Mouse", "Press", "u", n)
                self.tell("Mouse", "Release", "u", n)
        return True

    # ---- the keyboard ------------------------------------------------------------------------------
    def key(self, _w, e):
        n = KEYS.get(e.hardware_keycode - 8)
        if n is None:
            return True
        if e.type == Gdk.EventType.KEY_RELEASE:
            if n in self.down:
                self.down.discard(n)
                self.tell("Keyboard", "Release", "u", n)
        elif n not in self.down:   # held: the VM repeats it itself
            self.down.add(n)
            self.tell("Keyboard", "Press", "u", n)
        return True

    def hold(self):
        """With the pointer on the screen every key is the VM's, this desktop's Super shortcuts too."""
        if self.inside and self.has_focus() and not self.holds:
            self.seat = self.get_display().get_default_seat()
            self.holds = self.seat.grab(self.get_window(), Gdk.SeatCapabilities.KEYBOARD, False, None, None, None) == Gdk.GrabStatus.SUCCESS

    def let_go(self):
        if self.holds:
            self.holds = False
            self.seat.ungrab()

    def entered(self, *_):
        self.inside = True
        self.hold()

    def left(self, _w, e):
        if e.mode == Gdk.CrossingMode.NORMAL:
            self.inside = False
            self.let_go()

    def focused(self, *_):
        self.hold()

    def unfocused(self, _w, _e):
        """Nothing stays pressed in the VM when the keyboard goes elsewhere."""
        self.let_go()
        for what, keys in (("Keyboard", self.down), ("Mouse", self.pressed)):
            for n in keys:
                self.tell(what, "Release", "u", n)
            keys.clear()

    # ---- sound -------------------------------------------------------------------------------------
    def sound(self, name, args, _call):
        if name == "Init":
            self.hush()
            _id, bits, signed, floating, rate, channels, *_rest, big = args.unpack()
            form = "float32le" if floating else {8: "u8", 16: "s16le", 32: "s32le"}.get(bits)
            if form and not big and (floating or signed or bits == 8):
                self.voice = subprocess.Popen(["pacat", "--playback", "--raw", f"--format={form}", f"--rate={rate}", f"--channels={channels}",
                                               "--latency-msec=60", "--client-name=Isolated VM", "--stream-name=Isolated VM"],
                                              stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
                os.set_blocking(self.voice.stdin.fileno(), False)
        elif name == "Write" and self.voice:
            try:
                os.write(self.voice.stdin.fileno(), args.get_child_value(1).get_data_as_bytes().get_data())
            except BlockingIOError:   # it can't keep up: a moment lost, never the picture held
                pass
            except OSError:
                self.hush()
        elif name == "Fini":
            self.hush()

    def hush(self):
        v, self.voice = self.voice, None
        if v:
            v.stdin.close()
            v.terminate()
            v.wait()
