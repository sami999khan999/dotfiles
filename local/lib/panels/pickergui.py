#!/usr/bin/env python3
# pickergui.py — the file picker: the Open / Save dialogs every app gets through the desktop portal (a browser's
# upload, VS Code's Open Folder, Save as…) are Files windows (filesgui.py) in the panels' look and the colour theme.
# A D-Bus service (org.freedesktop.impl.portal.desktop.sami, started by D-Bus on the first dialog:
# local/share/dbus-1/services/), the FileChooser backend of xdg-desktop-portal: config/xdg-desktop-portal/
# picks it for Hyprland, GTK's own picker after it if this one isn't there (system/portal/ installs sami.portal).
# Each request is a window: Open (a file, files, a folder) or Save (a name, a folder; Save files: a folder),
# the app's file types as a filter. Enter or a double click chooses, Esc or Close cancels. Rename, trash and
# paste are off here: it picks, it doesn't change files. It remembers its own last folder (picker.json).
# The same service is the AppChooser backend too: "Open with…" is an openwithgui.py window.
import fnmatch, gc, os, sys

# xdg-desktop-portal starts this backend at its own start-up and waits for it; GTK asking that portal for its
# settings meanwhile deadlocked both until systemd's timeout (waybar and every GTK app waited with them).
os.environ["GDK_DEBUG"] = ",".join(filter(None, (os.environ.get("GDK_DEBUG"), "no-portals")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gtkkit import Gdk, Gio, GLib, Gtk, ViewHost, box, button, collect, dropdown, install_css, label, themelib
import filesgui as fg
from openwithgui import CSS as OPENWITH_CSS, OpenWith

BUS = "org.freedesktop.impl.portal.desktop.sami"
PATH = "/org/freedesktop/portal/desktop"
XML = """<node>
  <interface name="org.freedesktop.impl.portal.FileChooser">""" + "".join(f"""
    <method name="{m}">
      <arg type="o" name="handle" direction="in"/><arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/><arg type="s" name="title" direction="in"/>
      <arg type="a{{sv}}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/><arg type="a{{sv}}" name="results" direction="out"/>
    </method>""" for m in ("OpenFile", "SaveFile", "SaveFiles")) + """
  </interface>
  <interface name="org.freedesktop.impl.portal.AppChooser">
    <method name="ChooseApplication">
      <arg type="o" name="handle" direction="in"/><arg type="s" name="app_id" direction="in"/>
      <arg type="s" name="parent_window" direction="in"/><arg type="as" name="choices" direction="in"/>
      <arg type="a{sv}" name="options" direction="in"/>
      <arg type="u" name="response" direction="out"/><arg type="a{sv}" name="results" direction="out"/>
    </method>
    <method name="UpdateChoices">
      <arg type="o" name="handle" direction="in"/><arg type="as" name="choices" direction="in"/>
    </method>
  </interface>
  <interface name="org.freedesktop.impl.portal.Request"><method name="Close"/></interface>
</node>"""
CHOOSER, APPS, REQUEST = Gio.DBusNodeInfo.new_for_xml(XML).interfaces
CSS = fg.CSS + """
.pick-bar { border-top: 1px solid alpha(#3b4261, .7); padding-top: 10px; }
dropdown.filter > button { min-width: 0; padding: 3px 10px; }
"""


def path_of(value):
    """A portal path (ay, NUL-terminated) as a str, or None."""
    if not value:
        return None
    raw = bytes(value).rstrip(b"\0")
    return os.fsdecode(raw) if raw else None


class Picker(fg.Files):
    state_file = os.path.join(os.path.dirname(fg.STATE), "picker.json")
    css = CSS
    manages = False

    def __init__(self, mode, title, opts, done):
        """mode: "open", "save" or "saves" (SaveFiles: a folder for the files named in opts["files"]).
        done(response, uris, current filter) answers the request: 0 chosen, 1 cancelled."""
        self.mode, self.opts, self.done = mode, opts, done
        self.multiple = bool(opts.get("multiple")) and mode == "open"
        self.directory = bool(opts.get("directory")) or mode == "saves"
        self.filters = [f for f in opts.get("filters", []) if f and f[1]]
        cur = opts.get("current_filter")
        self.filter_i = next((i for i, f in enumerate(self.filters) if cur and f[0] == cur[0]), 0)
        self.answered = False
        current_file = path_of(opts.get("current_file"))
        start = path_of(opts.get("current_folder")) or (os.path.dirname(current_file) if current_file else None)
        super().__init__(start)
        self.title = title or ("Save" if mode != "open" else "Choose a folder" if self.directory else "Open")
        self.name = opts.get("current_name") or (os.path.basename(current_file) if current_file else "")
        # GTK marks the shortcut letter with "_" ("_Open"): the label without it ("__" is an underscore)
        accept = (opts.get("accept_label") or "").replace("__", "\0").replace("_", "").replace("\0", "_")
        self.accept_label = accept or ("Save" if mode != "open" else "Select" if self.directory
                                                         else "Open")
        self.hints = [("Enter", "open folder / choose"), ("Bksp", "back"), ("Ctrl+Shift+N", "new folder"),
                      ("Ctrl+H", "hidden"), ("/", "filter"),
                      ("Ctrl+L", "type a path"), ("Ctrl+1 / 2", "list / grid"), ("Ctrl+I", "details"), ("Esc", "cancel")]

    def build(self):
        page = super().build()
        if fg.MODERN:   # the page's border and margins take their room from it, so the dialog isn't wider
            self.filter.set_width_chars(5)   # (else its own width is the least it takes)
            self.details.set_size_request(240, -1)
            self.details.connect("notify::visible", lambda *_: self.fit_filter())
            self.fit_filter()
        bits = []
        if self.mode == "save":
            self.name_entry = Gtk.Entry(text=self.name, hexpand=True)
            self.name_entry.connect("activate", lambda *_: self.choose())
            bits += [label("Name", "dim"), self.name_entry]
            GLib.idle_add(self.focus_name)
        else:
            self.name_entry = None
            what = "the folder you're in, or the one selected" if self.directory else \
                "files" if self.multiple else "a file"
            bits.append(label(f"Choose {what}", "dim", ellipsize=True))
            bits[-1].set_hexpand(True)
        if len(self.filters) > 1 or (self.filters and self.mode == "open"):
            dd = dropdown([(i, f[0]) for i, f in enumerate(self.filters)], self.filter_i, self.pick_filter)
            dd.add_css_class("filter")
            dd.set_tooltip_text("which files show")
            bits.append(dd)
        self.go_btn = button(self.accept_label, self.choose, "primary")
        bits += [button("Cancel", self.cancel, "flat"), self.go_btn]
        self.main.append(box(False, 8, *bits, classes=("pick-bar",)))
        self.sel.connect("selection-changed", lambda *_: self.picked_row())
        return page

    def fit_filter(self):
        """Beside the details the toolbar has less room: the filter gives way, not the dialog's width."""
        self.filter.set_size_request(100 if self.details.get_visible() else 170, -1)

    def focus_name(self):
        self.name_entry.grab_focus()
        stem = self.name.rfind(".") if "." in self.name[1:] else len(self.name)
        self.name_entry.select_region(0, stem)
        return False

    def pick_filter(self, i):
        self.filter_i = i
        self.refilter()

    def visible(self, e):
        if not super().visible(e):
            return False
        if e.is_dir:
            return True
        if self.directory:
            return False   # a folder is what's chosen: files aren't shown
        if not self.filters:
            return True
        for kind, pattern in self.filters[self.filter_i][1]:
            if kind == 0 and fnmatch.fnmatch(e.name.casefold(), pattern.casefold()):
                return True
            if kind == 1:
                ctype = Gio.content_type_guess(e.name, None)[0]
                if ctype and Gio.content_type_is_a(ctype, Gio.content_type_from_mime_type(pattern) or pattern):
                    return True
        return False

    def picked_row(self):
        """Save: a file clicked puts its name in the Name field (to save over it)."""
        sel = self.selected()
        if self.name_entry and len(sel) == 1 and not sel[0].is_dir:
            self.name_entry.set_text(sel[0].name)

    def open_entry(self, e):
        if e is None:
            return
        if e.is_dir:
            self.go(e.path)
        elif self.name_entry:
            self.name_entry.set_text(e.name)
            self.choose()
        else:
            self.finish([e.path])

    def choose(self):
        if self.mode == "save":
            name = self.name_entry.get_text().strip()
            if not name:
                self.say("type a name", "bad")
                return
            target = os.path.join(self.cwd, os.path.expanduser(name))
            if os.path.isdir(target):   # a folder's name (or a path) typed: go there
                self.go(target)
                self.name_entry.set_text("")
                return
            if not os.path.isdir(os.path.dirname(target)):
                self.say(f"no folder {os.path.dirname(target)}", "bad")
                return
            if os.path.exists(target):
                self.ask(f"“{os.path.basename(target)}” is already here. Replace it?",
                         lambda _v: self.finish([target]), ok="Replace", danger=True)
                return
            self.finish([target])
        elif self.directory:
            sel = [e for e in self.selected() if e.is_dir]
            folder = sel[0].path if len(sel) == 1 else self.cwd
            if self.mode == "saves":
                names = [path_of(f) for f in self.opts.get("files", [])]
                targets = [os.path.join(folder, os.path.basename(n)) for n in names if n]
                taken = [t for t in targets if os.path.exists(t)]
                if taken:
                    self.ask(f"{len(taken)} of the files are already in {os.path.basename(folder)}. Replace them?",
                             lambda _v: self.finish(targets), ok="Replace", danger=True)
                    return
                self.finish(targets)
            else:
                self.finish([folder])
        else:
            sel = self.selected()
            files = [e.path for e in sel if not e.is_dir]
            if not files:
                if len(sel) == 1:   # a folder selected: open it
                    self.go(sel[0].path)
                else:
                    self.say("select a file", "bad")
                return
            self.finish(files if self.multiple else files[:1])

    def finish(self, paths):
        self.answered = True
        f = self.filters[self.filter_i] if self.filters else None
        self.done(0, [Gio.File.new_for_path(p).get_uri() for p in paths], f)
        self.host.win.close()

    def cancelled(self):
        """Answer "cancelled", once (the window closing for any reason: Esc, Close, the backdrop)."""
        if not self.answered:
            self.answered = True
            self.done(1, [], None)

    def cancel(self):
        self.cancelled()
        self.host.win.close()

    # picking only: nothing here changes files except a new folder
    def rename(self):
        pass

    def trash(self, permanent=False):
        pass

    def paste(self):
        pass

    def extract(self, entries=None):
        pass

    def compress(self):
        pass

    def copy(self, cut=False):
        if not cut:
            super().copy()

    def menu(self, sel, parent, x, y):
        pop = Gtk.Popover(has_arrow=False)
        pop.add_css_class("files-menu")
        pop.set_parent(parent)
        rect = Gdk.Rectangle()
        rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
        pop.set_pointing_to(rect)
        col = box(True, 0)
        for text, fn in (("New folder…", self.new_folder), ("Copy path", self.copy_path),
                         ("Details", lambda: self.toggle_details(True)),
                         ("Hide hidden files" if self.show_hidden else "Show hidden files", self.toggle_hidden)):
            b = button(text, lambda fn=fn: (pop.popdown(), fn()), "flat", "menu-btn")
            col.append(b)
        pop.set_child(col)
        pop.connect("closed", lambda p: GLib.idle_add(lambda: p.unparent() and False))
        pop.popup()

    def new_items(self):   # a picker makes folders, not empty files
        return [("New folder…", self.new_folder, "Ctrl+Shift+N")]

    def key(self, keyval, state):
        if Gdk.keyval_to_lower(keyval) == Gdk.KEY_n and state & Gdk.ModifierType.CONTROL_MASK \
                and not state & Gdk.ModifierType.SHIFT_MASK:
            return True   # Ctrl+N: no new file here (see new_items)
        if keyval == Gdk.KEY_Escape and not (self.prompt.get_visible() or self.path_entry.get_visible()
                                             or self.filter.get_text()):
            self.cancel()
            return True
        if keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter) and not self.typing():
            self.enter()
            return True
        return super().key(keyval, state)

    def enter(self):
        sel = self.selected()
        if len(sel) == 1 and sel[0].is_dir and not self.directory:
            self.go(sel[0].path)
        else:
            self.choose()


class Dialog(ViewHost):
    """A picker's window, a popup like every panel's (gtkkit.ViewHost): the screen blurred behind it, a click
    there or a workspace switch cancels, as Esc and Close do."""
    def __init__(self, view, app, size=(0.70, 0.78)):
        self.view, self.app, view.host = view, app, self
        self.backdrop = self.make_backdrop() if view.backdrop else None
        self.build_window(app, size)
        self.win.connect("close-request", lambda *_: view.cancelled() or False)
        # once it's gone, its folder listing and thumbnails go back to the system, not in a minute
        self.win.connect("unrealize", lambda *_: GLib.timeout_add_seconds(1, lambda: collect() and False))
        self.present()


class Service(Gtk.Application):
    """The portal backend: owns BUS, answers each FileChooser call with a Dialog."""
    def __init__(self):
        super().__init__(application_id="panels.picker", flags=Gio.ApplicationFlags.NON_UNIQUE)

    def do_startup(self):
        Gtk.Application.do_startup(self)
        self.hold()   # a service: it stays for the next dialog
        install_css(CSS + OPENWITH_CSS, "pickergui")
        self.choosers = {}   # an AppChooser request's handle → its OpenWith (UpdateChoices)
        Gio.bus_own_name(Gio.BusType.SESSION, BUS, Gio.BusNameOwnerFlags.REPLACE, self.on_bus, None,
                         lambda *_: self.quit())   # the name taken by another one: this one goes
        # it lives from the first dialog to the logout and takes its look as it starts: another theme or style
        # (`theme`, a sync) and it goes once no dialog is open; D-Bus starts it again, in the new look, for the next
        self.stale = False
        self.monitors = []
        for path in (os.path.join(themelib.THEMES, "active"), os.path.join(themelib.STYLES, "active")):
            m = Gio.File.new_for_path(path).monitor_file(Gio.FileMonitorFlags.NONE, None)
            m.connect("changed", self.look_changed)
            self.monitors.append(m)
        self.connect("window-removed", lambda *_: self.leave_if_stale())

    def look_changed(self, _m, _f, _o, event):
        if event in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED):
            self.stale = True
            self.leave_if_stale()

    def leave_if_stale(self):
        if self.stale and not self.get_windows() and not self.choosers:
            self.quit()

    def do_activate(self):
        pass

    def on_bus(self, conn, _name):
        conn.register_object_with_closures2(PATH, CHOOSER, self.call, None, None)
        conn.register_object_with_closures2(PATH, APPS, self.call, None, None)

    def call(self, conn, _sender, _path, _iface, method, params, invocation):
        if method == "UpdateChoices":
            handle, choices = params.unpack()
            if handle in self.choosers:
                self.choosers[handle].update(choices)
            invocation.return_value(None)
            return
        if method == "ChooseApplication":
            handle, _app, _parent, choices, options = params.unpack()
        else:
            handle, _app, _parent, title, options = params.unpack()
        state = {"replied": False, "view": None}

        def reply(code, results):
            if state["replied"]:
                return
            state["replied"] = True
            conn.unregister_object(request)
            self.choosers.pop(handle, None)
            invocation.return_value(GLib.Variant("(ua{sv})", (code, results)))

        def done(code, uris, flt):   # a file picker's answer
            results = {}
            if code == 0:
                results["uris"] = GLib.Variant("as", uris)
                if flt:
                    results["current_filter"] = GLib.Variant("(sa(us))", flt)
            reply(code, results)

        def chose(code, app_id):   # an app chooser's
            reply(code, {"choice": GLib.Variant("s", app_id)} if code == 0 else {})

        def close(_c, _s, _p, _i, _m, _params, inv):   # the app gave up on the dialog
            if state["view"] and not state["view"].answered:
                state["view"].answered = True
                reply(2, {})
                state["view"].host.win.close()
            inv.return_value(None)
        request = conn.register_object_with_closures2(handle, REQUEST, close, None, None)
        if method == "ChooseApplication":
            view = OpenWith(choices, options, chose)
            self.choosers[handle] = view
            state["view"] = view
            Dialog(view, self, (560, 520))
            return
        mode = {"OpenFile": "open", "SaveFile": "save", "SaveFiles": "saves"}[method]
        view = Picker(mode, title, options, done)
        state["view"] = view
        Dialog(view, self)


def main():
    gc.disable()   # as gtkkit.run: the collector only on the main loop (GTK is main-thread only)
    GLib.timeout_add_seconds(30, collect)
    Service().run([sys.argv[0]])


if __name__ == "__main__":
    main()
