#!/usr/bin/env python3
# dbdiagram.py — the database client's schema diagram (dbgui.py: Diagram, or d, on a Postgres connection,
# schema or table, or a SQLite file): the page in dbdiagram-web/ in a web view inside the panel. Each
# driver's diagram() (dblib.py) gives the schema; this hands it and the page to the view from memory, through
# its own dbdiagram: scheme (no server, nothing on the network), in the active theme's colours.
#
# It was Liam ERD, which makes every table, column and line a page element: 90 tables were 12,000 of them, and
# a pan ran at 16 frames a second. The page is DevFlow's diagram instead: a worker paints tiles, and a frame
# only puts them in place on one canvas, however big the schema is.
#
#   the bar   the schema picker; search (/): only the tables whose name has it (just that one on an exact
#             name); Related (r): the tables they join too, by a key or by a column that only stores their
#             id (guessed from its name and the key's type; such a key is named "guessed: …"); All tables:
#             the search cleared and everything in view; Close (Esc)
#   the page  drag to move, Ctrl+scroll to zoom, drag a table to put it elsewhere, a click shows its columns
#             and keys; all fields / keys / names; Export saves a PNG in Downloads
#
# The view (a WebKit process, ~150 MB) is made when the diagram opens and dropped when it closes.
import base64, json, mimetypes, os, time

from gtkkit import Gdk, Gio, GLib, Gtk, box, button, dropdown, label, recolor
import gi
try:
    gi.require_version("WebKit", "6.0")
    from gi.repository import WebKit
except (ValueError, ImportError):   # webkitgtk-6.0 not installed (setup/packages.txt has it)
    WebKit = None

SCHEME = "dbdiagram"
PAGE = os.path.join(os.path.dirname(os.path.realpath(__file__)), "dbdiagram-web")


def guessed_keys(schema):
    """Columns that store another table's id without a foreign key: x_id (or published_version_id, by its
    last words) → the table x / xs / *_x whose single-column primary key has the same type; x_by → the user
    table. Only one candidate counts. [(table, column, target table, its key column)]."""
    tables = schema["tables"]
    pk, keyed = {}, set()
    for name, t in tables.items():
        for k in t["constraints"].values():
            if k["type"] == "PRIMARY KEY" and len(k["columnNames"]) == 1:
                pk[name] = k["columnNames"][0]
            elif k["type"] == "FOREIGN KEY":
                keyed |= {(name, c) for c in k["columnNames"]}
    users = next((n for n in ("user", "users", "account", "accounts") if n in pk), None)

    def base(typ):
        return typ.split("(")[0]
    out = []
    for name, t in tables.items():
        for c in t["columns"].values():
            n = c["name"]
            if (name, n) in keyed or pk.get(name) == n:
                continue
            if n.endswith("_id"):
                words, cands = n[:-3].split("_"), []
                while words and not cands:   # published_version → version: the longest that names one
                    b = "_".join(words)
                    cands = [x for x in {b, b + "s", b + "es", b.removesuffix("s")} if x in pk] or \
                        [x for x in pk if x.endswith("_" + b)]
                    words = words[1:]
                if len(cands) > 1:   # entry_id in content_translation: the content_ table
                    same = [x for x in cands if x.split("_")[0] == name.split("_")[0]]
                    cands = same if len(same) == 1 else cands
                cands = [x for x in cands if x != name]   # account.account_id: some other system's id
            elif n.endswith("_by") and users:
                cands = [users]
            else:
                continue
            if len(cands) == 1 and base(tables[cands[0]]["columns"][pk[cands[0]]]["type"]) == base(c["type"]):
                out.append((name, n, cands[0], pk[cands[0]]))
    return out


def narrowed(schema, text, related):
    """The schema with only what the search shows: the tables whose name has text (just the one named
    exactly that, if there is one) and, with related, the tables they join; with related, the guessed keys
    too. Keys to a table left out go with it."""
    tables = schema["tables"]
    guesses = guessed_keys(schema) if related else []
    names = set(tables)
    if text:
        exact = [n for n in tables if n.lower() == text]
        names = set(exact or [n for n in tables if text in n.lower()])
        if related:
            pairs = [(n, k["targetTableName"]) for n, t in tables.items() for k in t["constraints"].values()
                     if k["type"] == "FOREIGN KEY"] + [(g[0], g[2]) for g in guesses]
            names |= {b for a, b in pairs if a in names} | {a for a, b in pairs if b in names}
    out = {}
    for n in sorted(names):
        t = tables[n]
        keys = {k: v for k, v in t["constraints"].items()
                if v["type"] != "FOREIGN KEY" or v["targetTableName"] in names}
        for a, col, b, bcol in guesses:
            if a == n and b in names:
                name = f"guessed: {col} → {b}"
                keys[name] = {"type": "FOREIGN KEY", "name": name, "columnNames": [col], "targetTableName": b,
                              "targetColumnNames": [bcol], "updateConstraint": "NO_ACTION", "deleteConstraint": "NO_ACTION"}
        out[n] = {**t, "constraints": keys}
    return {**schema, "tables": out}


class Diagram(Gtk.Box):
    """The bar and, under it, the page. on_close(); on_schema(name): another schema picked; say(text, kind)."""
    registered = False   # the dbdiagram: scheme, once per process (WebKit's default context)
    current = None       # the Diagram the scheme serves

    def __init__(self, on_close, on_schema, say=lambda *_: None):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, hexpand=True, vexpand=True)
        self.on_close, self.on_schema, self.say = on_close, on_schema, say
        self.schema, self.json, self.focus = None, b"{}", None
        self.view = None
        self.schemas = box(False, 8)
        self.search = Gtk.SearchEntry(placeholder_text="find a table  /", width_chars=16)
        self.search.connect("search-changed", lambda *_: self.load())
        self.search.connect("stop-search", lambda *_: self.search.set_text(""))
        self.related = Gtk.ToggleButton(label="Related", tooltip_text="the tables these join too, by a key or by a "
                                        "column that stores their id (r; such a key is named \"guessed: …\")")
        self.related.add_css_class("flat")
        self.related.add_css_class("dg-toggle")
        self.related.connect("toggled", lambda *_: self.load())
        self.count = label("", "dim")
        bar = box(False, 8, self.schemas, self.search, self.related, self.count, Gtk.Box(hexpand=True),
                  button("All tables", self.everything, "flat", tooltip="every table again: clears the "
                         "search and shows all of it"),
                  button("Close", on_close, "flat", tooltip="Esc"))
        bar.add_css_class("dg-bar")
        self.append(bar)
        self.holder = box(True, 0)
        self.holder.set_vexpand(True)
        self.append(self.holder)

    # ---- the view ------------------------------------------------------------------------------------
    @classmethod
    def register(cls):
        if cls.registered:
            return
        ctx = WebKit.WebContext.get_default()
        ctx.register_uri_scheme(SCHEME, lambda req: cls.current and cls.current.serve(req))
        sec = ctx.get_security_manager()
        sec.register_uri_scheme_as_secure(SCHEME)        # its module script and fetch() load as from https
        sec.register_uri_scheme_as_cors_enabled(SCHEME)
        cls.registered = True

    def serve(self, req):
        """dbdiagram://app/<path>: the page's files (index.html in the theme's colours), schema.json from memory."""
        path = req.get_path().lstrip("/") or "index.html"
        if path == "schema.json":
            data, mime = self.json, "application/json"
        elif path in os.listdir(PAGE):
            with open(os.path.join(PAGE, path), "rb") as f:
                data = f.read()
            if path == "index.html":
                data = recolor(data.decode()).encode()
            mime = mimetypes.guess_type(path)[0] or "application/octet-stream"
        else:
            return req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), f"no {path}", Gio.IOErrorEnum.NOT_FOUND))
        req.finish(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data), mime)

    def make_view(self):
        self.register()
        content = WebKit.UserContentManager()
        content.register_script_message_handler("save", None)
        content.connect("script-message-received::save", lambda _c, value: self.save(value.to_string()))
        view = WebKit.WebView(user_content_manager=content, hexpand=True, vexpand=True)
        view.set_background_color(Gdk.RGBA(*[c / 255 for c in bytes.fromhex(recolor("#16161e")[1:])], 1))
        view.connect("decide-policy", self.decide)
        keys = Gtk.EventControllerKey()   # Esc closes (the page takes it first when a table is picked)
        keys.connect("key-pressed", lambda _c, k, _code, _s: k == Gdk.KEY_Escape and (self.on_close() or True))
        view.add_controller(keys)
        return view

    def decide(self, _view, decision, kind):
        """The view shows the page and nothing else."""
        if kind in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION) and \
                not decision.get_navigation_action().get_request().get_uri().startswith(SCHEME + ":"):
            decision.ignore()
            return True
        return False

    def save(self, data):
        """Export: the page's PNG (base64) into Downloads."""
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.expanduser("~")
        path = os.path.join(folder, time.strftime("diagram-%Y-%m-%d-%H%M%S.png"))
        try:
            with open(path, "wb") as f:
                f.write(base64.b64decode(data))
        except OSError as e:
            return self.say(f"couldn't save the picture: {e}", "bad")
        self.say(f"saved {path}")

    def drop(self):
        """Closed: the view and its WebKit process go (it's made again on the next open)."""
        if self.view:
            self.holder.remove(self.view)
            self.view.terminate_web_process()
            self.view = None

    # ---- what it shows ---------------------------------------------------------------------------------
    def show(self, schema, schemas=(), current=None, focus=None):
        """schema: a driver's diagram(); schemas: the picker's choices (none: no picker, SQLite); focus: a table
        to centre on."""
        if WebKit is None:
            raise RuntimeError("the diagram needs WebKitGTK: sudo pacman -S webkitgtk-6.0")
        self.schema, self.focus = schema, focus
        for w in list(self.schemas):
            self.schemas.remove(w)
        self.schemas.set_visible(bool(schemas))
        if schemas:
            self.schemas.append(label("schema", "dim"))
            self.schemas.append(dropdown([(s, s) for s in schemas], current, self.on_schema))
        self.search.set_text("")
        if not self.view:
            self.view = self.make_view()
            self.holder.append(self.view)
        Diagram.current = self
        self.load()
        self.view.grab_focus()

    def everything(self):
        """Every table again: the search cleared, no table's details open."""
        self.focus = None
        if self.search.get_text():
            self.search.set_text("")   # its search-changed loads
        else:
            self.load()

    def load(self):
        if not self.view or not self.schema:
            return
        text = self.search.get_text().strip().lower()
        shown = narrowed(self.schema, text, self.related.get_active())
        self.json = json.dumps(shown).encode()
        n, total = len(shown["tables"]), len(self.schema["tables"])
        keys = sum(k["type"] == "FOREIGN KEY" for t in shown["tables"].values() for k in t["constraints"].values())
        self.count.set_text(f"{n} of {total} tables · {keys} keys" if text else f"{n} tables · {keys} keys")
        focus = text if text in shown["tables"] else self.focus if self.focus in shown["tables"] else ""
        if self.view.get_uri():   # open already: only the tables change (a page still loading reads the new ones)
            self.view.evaluate_javascript(f"window.refresh?.({json.dumps(focus)})", -1, None, None, None, None)
        else:
            self.view.load_uri(f"{SCHEME}://app/index.html?active={GLib.Uri.escape_string(focus, None, False)}")

    def key_pressed(self, keyval):
        """From dbgui's key handler while the diagram shows and the view hasn't the keyboard."""
        if keyval == Gdk.KEY_Escape:
            if self.search.get_text():
                self.search.set_text("")
            else:
                self.on_close()
        elif keyval == Gdk.KEY_slash:
            self.search.grab_focus()
        elif keyval == Gdk.KEY_r:
            self.related.set_active(not self.related.get_active())
        else:
            return False
        return True
