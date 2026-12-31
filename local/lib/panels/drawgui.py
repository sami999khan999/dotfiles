#!/usr/bin/env panel
# drawgui.py — Drawing: a diagram or a web UI an agent wrote, in a window of its own (agentmux's chat opens it: a click on
# a drawing, or Preview on a piece of code), or one in a file:
#   drawgui.py <file>       .mmd .mermaid .dot .gv .d2 .puml .svg .html .jsx .tsx .vl.json, or agentmux's own {"kind", "text"} (.draw)
#   drawgui.py --render     no window: the pictures for the chat (agentdraw.py asks, one JSON line each, on stdin)
#   a diagram   drag to move, the wheel to zoom, 0 or a double click fits it, + and - zoom
#   a UI        works as it would in a browser, at a phone's, a tablet's or the window's width (1 2 3); r starts it again
#
# What an agent wrote is run here, so it's shut in: a WebKit process of its own, a session nothing is kept of, no network
# (the page's Content-Security-Policy, sent with every answer, only allows draw://) and no files but the drawing libraries
# (setup/draw-libs.sh). Never give it more: anything a web page said can end up in an agent's answer.
import atexit, fcntl, json, mimetypes, os, re, signal, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gi
gi.require_version("WebKit", "6.0")
from gi.repository import GioUnix, Graphene, Gsk, WebKit
from gtkkit import Gdk, Gio, GLib, Gtk, PanelApp, View, box, button, label, main_loop_gc
from agentdraw import LIBS, look
import uikit

HERE = os.path.dirname(os.path.realpath(__file__))
LIBS = os.path.realpath(LIBS)
UI = ("html", "react")
NAMES = {"mermaid": "Mermaid", "dot": "Graphviz", "d2": "D2", "plantuml": "PlantUML", "vega": "Chart", "svg": "SVG", "html": "Web page",
         "react": "React component"}
FILES = {".mmd": "mermaid", ".mermaid": "mermaid", ".dot": "dot", ".gv": "dot", ".d2": "d2", ".puml": "plantuml", ".plantuml": "plantuml",
         ".svg": "svg", ".html": "html", ".htm": "html", ".jsx": "react", ".tsx": "react", ".vl": "vega", ".json": "vega"}
UI_SIZE = 1000, 640     # what a UI's picture is taken at
LONGEST = 15000         # ms for one drawing
CSP = ("default-src 'none'; script-src draw: 'unsafe-inline' 'unsafe-eval' blob:; style-src draw: 'unsafe-inline'; img-src draw: data: blob:; "
       "font-src draw: data:; media-src data: blob:; connect-src draw: data: blob:; worker-src blob:; frame-src 'none'; form-action 'none'; base-uri 'none'")
# a page's own libraries from the web that are here too
KNOWN = [(r"cdn\.tailwindcss\.com|@?tailwindcss", "tailwind"), (r"react-dom", "react-dom"), (r"\breact\b", "react"), (r"babel", "babel"),
         (r"mermaid", "mermaid"), (r"vega-embed", "vega-embed"), (r"vega-lite", "vega-lite"), (r"\bvega\b", "vega")]


def page(source):
    """The page that shows it: draw.js with the source in it, or a web page as the agent wrote it."""
    if source["kind"] != "html":
        given = json.dumps(source).replace("<", "\\u003c")
        c, ui = source["look"], source["kind"] == "react"
        return f"""<!doctype html><meta charset="utf-8"><style>
html, body {{ margin: 0; {'background: #fff; color: #111;' if ui else f'background: transparent; color: {c["text"]};'} font-family: {'system-ui, sans-serif' if ui else c['font']}; }}
{'' if ui else '#out { width: max-content; transform-origin: 0 0; }'}
#out.paper {{ background: #fff; color: #111; padding: 12px; border-radius: 6px; }}
body.moves {{ overflow: hidden; height: 100vh; cursor: grab; user-select: none; }} body.held {{ cursor: grabbing; }}
</style><div id="out"></div><script>window.SOURCE = {given}</script><script src="/draw.js"></script>"""
    text = source["text"]

    def ours(m):
        name = next((n for pattern, n in KNOWN if re.search(pattern, m[2])), None)
        return f'{m[1]}/lib/{name}.js{m[3]}' if name else m[0]
    text = re.sub(r"""(<script\b[^>]*\bsrc=["'])(https?:[^"']+)(["'])""", ours, text)
    text = re.sub(r"""\s(?:integrity|crossorigin)(?:=(?:"[^"]*"|'[^']*'))?(?=[\s>])""", "", text)
    if not re.search(r"<html|<body|<!doctype", text, re.I):   # a piece of a page: with room around it, and Tailwind if it has classes
        tail = '<script src="/lib/tailwind.js"></script>' if re.search(r"\bclass=", text) else ""
        text = f'<!doctype html><meta charset="utf-8">{tail}<body style="margin:0;padding:24px;font-family:system-ui,sans-serif;background:#fff;color:#111">{text}'
    # (Tailwind 3's page script had a global to configure it with)
    return re.sub(r"(<head[^>]*>|<meta charset[^>]*>|$)", lambda m: m[0] + "<script>window.tailwind = {}</script>", text, count=1, flags=re.I)


def end_pages():
    """WebKit's processes of this one, now: a page in an endless loop doesn't hear that its window is gone, and went on alone with a
    whole core."""
    parents = {}
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/stat") as f:
                parents.setdefault(int(f.read().rsplit(")", 1)[1].split()[1]), []).append(int(pid))
        except OSError:
            pass
    ours = parents.get(os.getpid(), [])
    for pid in ours:   # (it grows: theirs too)
        ours += parents.get(pid, [])
    for pid in reversed(ours):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


class Sheet:
    """A web view that shows one source at a time. on_done({"ok"…} or {"error"}): it's drawn, or can't be."""

    def __init__(self, on_done, on_stuck=None):
        self.on_stuck = on_stuck
        self.on_done, self.source, self.html, self.waiting = on_done, None, "", 0
        self.context = WebKit.WebContext()
        self.context.register_uri_scheme("draw", self.serve)
        sec = self.context.get_security_manager()
        sec.register_uri_scheme_as_secure("draw")
        sec.register_uri_scheme_as_cors_enabled("draw")
        self.content = WebKit.UserContentManager()
        self.content.register_script_message_handler("done", None)
        self.content.connect("script-message-received::done", lambda _c, v: self.told(v.to_string()))
        session = WebKit.NetworkSession.new_ephemeral()   # and what the policy might not cover finds no way out either
        session.set_proxy_settings(WebKit.NetworkProxyMode.CUSTOM, WebKit.NetworkProxySettings.new("http://127.0.0.1:9", None))
        settings = WebKit.Settings(enable_developer_extras=False, enable_html5_local_storage=False, enable_html5_database=False,
                                   enable_webrtc=False, enable_media_stream=False, enable_dns_prefetching=False,
                                   javascript_can_open_windows_automatically=False, enable_page_cache=False)
        self.view = WebKit.WebView(web_context=self.context, network_session=session,
                                   user_content_manager=self.content, settings=settings)
        self.view.connect("decide-policy", self.decide)
        self.view.connect("load-changed", self.loaded)
        self.view.connect("permission-request", lambda _v, r: r.deny() or True)
        self.view.connect("script-dialog", lambda *_: True)   # (an alert would hold everything)
        self.view.connect("context-menu", lambda *_: True)
        self.view.connect("web-process-terminated", lambda *_: self.finish({"error": "It took too much to draw"}))

    def show(self, source):
        self.source, self.html = source, page(source)
        self.view.set_background_color(Gdk.RGBA(1, 1, 1, 1) if source["kind"] in UI else Gdk.RGBA(0, 0, 0, 0))
        self.stop()
        self.waiting = GLib.timeout_add(LONGEST, self.late)
        self.view.load_uri(f"draw://app/{time.monotonic_ns()}")

    def late(self):
        self.waiting = 0
        said = {"error": "It took too long to draw"}   # (a loop that never ends, say)
        if self.on_stuck:
            self.on_stuck(said)
        self.finish(said)
        self.source = None
        end_pages()
        return False

    def stop(self):
        if self.waiting:
            GLib.source_remove(self.waiting)
            self.waiting = 0

    def told(self, said):
        try:
            said = json.loads(said)
        except ValueError:
            return
        if isinstance(said, dict) and self.source["kind"] != "html":
            self.finish(said)

    def finish(self, said):
        if self.source:
            self.stop()
            self.on_done(said)

    def loaded(self, _v, event):
        if event == WebKit.LoadEvent.FINISHED and self.source and self.source["kind"] == "html" and self.waiting:
            self.finish({"ok": True})

    def decide(self, _view, decision, kind):
        """It stays on its page: a link goes nowhere."""
        if kind in (WebKit.PolicyDecisionType.NAVIGATION_ACTION, WebKit.PolicyDecisionType.NEW_WINDOW_ACTION):
            uri = decision.get_navigation_action().get_request().get_uri()
            if kind == WebKit.PolicyDecisionType.NEW_WINDOW_ACTION or not uri.startswith("draw://app/"):
                decision.ignore()
                return True
        return False

    def serve(self, req):
        path = req.get_path()
        if path in ("/draw.js", "/dress.js"):
            with open(os.path.join(HERE, "draw-web", path[1:]), "rb") as f:
                data, mime = f.read(), "text/javascript"
        elif path.startswith("/lib/"):
            file = os.path.realpath(os.path.join(LIBS, path[5:]))
            if not file.startswith(LIBS + "/") or not os.path.isfile(file):
                return req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not here", Gio.IOErrorEnum.NOT_FOUND))
            with open(file, "rb") as f:
                data, mime = f.read(), mimetypes.guess_type(file)[0] or "application/octet-stream"
        elif re.fullmatch(r"/\d+", path):
            data, mime = self.html.encode(), "text/html"
        else:
            return req.finish_error(GLib.Error.new_literal(Gio.io_error_quark(), "not here", Gio.IOErrorEnum.NOT_FOUND))
        answer = WebKit.URISchemeResponse.new(Gio.MemoryInputStream.new_from_bytes(GLib.Bytes.new(data)), len(data))
        answer.set_content_type(mime + ("; charset=utf-8" if mime.startswith("text/") else ""))
        import gi.repository.Soup as Soup   # (WebKit's own)
        head = Soup.MessageHeaders.new(Soup.MessageHeadersType.RESPONSE)
        head.append("Content-Security-Policy", CSP)
        answer.set_http_headers(head)
        req.finish_with_response(answer)

    def js(self, code, done=None):
        self.view.evaluate_javascript(code, -1, None, None, None, lambda v, r: done and done(self.result(v, r)))

    @staticmethod
    def result(view, r):
        try:
            return view.evaluate_javascript_finish(r).to_string()
        except GLib.Error:
            return ""


# ---- the pictures for the chat --------------------------------------------------------------------
class Render:
    """{"id", "kind", "text", "look", "fit": [w, h], "scale", "out"} in, {"id", "ok"} or {"id", "error"} out, one after the other.
    It ends when the app closes its stdin."""

    def __init__(self):
        self.jobs, self.job = [], None
        fcntl.fcntl(1, fcntl.F_SETFD, fcntl.FD_CLOEXEC)   # the app hears the end when this ends, not WebKit's processes
        self.sheet = Sheet(self.drawn, self.stuck)
        self.loop = GLib.MainLoop()
        self.input = Gio.DataInputStream.new(GioUnix.InputStream.new(0, False))
        self.read()
        self.loop.run()

    def read(self):
        self.input.read_line_async(GLib.PRIORITY_DEFAULT, None, self.line)

    def line(self, stream, r):
        data, _n = stream.read_line_finish_utf8(r)
        if data is None:
            return self.loop.quit()
        self.read()
        self.jobs.append(json.loads(data))
        self.next()

    def size(self, w, h):
        self.sheet.view.measure(Gtk.Orientation.HORIZONTAL, -1)
        self.sheet.view.allocate(w, h, -1, None)

    def next(self):
        if self.job or not self.jobs:
            return
        job = self.job = self.jobs.pop(0)
        try:
            self.sheet.view.set_zoom_level(job["scale"])
            self.size(*(UI_SIZE if job["kind"] in UI else (1600, 1200)))
            self.sheet.show({"kind": job["kind"], "text": job["text"], "look": job["look"], "fit": job["fit"], "live": False})
        except Exception as e:   # (this one only: the drawings after it waited for it for good)
            self.answer({"error": f"{type(e).__name__}: {e}"})

    def drawn(self, said):
        if not self.job:
            return
        if "error" in said:
            return self.answer({"error": said["error"]})
        if self.job["kind"] in UI:   # its styles and first effects; then as tall as what's on it
            GLib.timeout_add(500, lambda: self.sheet.js(
                "(() => { const b = document.body.getBoundingClientRect(), s = document.scrollingElement; return s.scrollHeight > innerHeight ? 0 : Math.ceil(b.bottom + 0) })()",
                self.tall) and False)
        else:
            self.shoot(said["w"], said["h"])

    def stuck(self, said):
        """The page answers nothing any more: this process ends with it, and the app starts another for the rest."""
        print(json.dumps({"id": self.job["id"], **said}), flush=True)
        end_pages()
        os._exit(1)

    def tall(self, said):
        h = float(said or 0) if re.fullmatch(r"[\d.]+", said or "") else 0
        self.shoot(UI_SIZE[0], int(min(UI_SIZE[1], h)) if h > 40 else UI_SIZE[1])

    def shoot(self, w, h):
        k = self.job["scale"]
        self.size(max(1, round(w * k)), max(1, round(h * k)))
        GLib.timeout_add(60, lambda: self.sheet.view.get_snapshot(
            WebKit.SnapshotRegion.VISIBLE, WebKit.SnapshotOptions.TRANSPARENT_BACKGROUND, None, self.shot) and False)

    def shot(self, view, r):
        job = self.job
        try:
            pic = view.get_snapshot_finish(r)
            if job["kind"] in UI:
                pix = Gdk.pixbuf_get_from_texture(pic)
                k = min(1, job["fit"][0] * job["scale"] / pix.get_width())
                pic = Gdk.Texture.new_for_pixbuf(pix.scale_simple(round(pix.get_width() * k), round(pix.get_height() * k), 3))   # (HYPER)
            tmp = f"{job['out']}.{os.getpid()}"
            pic.save_to_png(tmp)
            os.replace(tmp, job["out"])
            self.answer({"ok": True})
        except (GLib.Error, OSError) as e:
            self.answer({"error": str(e)})

    def answer(self, said):
        print(json.dumps({"id": self.job["id"], **said}), flush=True)
        self.job = None
        GLib.idle_add(lambda: self.next() and False)


class Held(Gtk.Widget):
    """The view at a width (0: all there is), in the middle. (A web view asks for all it had last: no box makes it narrower.)"""

    def __init__(self, child):
        super().__init__(hexpand=True, vexpand=True)
        self.child, self.wide = child, 0
        child.set_parent(self)
        self.connect("destroy", lambda *_: child.unparent())

    def do_measure(self, orientation, for_size):
        self.child.measure(orientation, for_size)
        return 0, 0, -1, -1

    def do_size_allocate(self, width, height, _baseline):
        w = min(width, self.wide or width)
        self.child.allocate(w, height, -1, Gsk.Transform().translate(Graphene.Point().init((width - w) // 2, 0)))


# ---- the window -------------------------------------------------------------------------------------
class Drawing(View):
    icon = "\uf1fe"
    title = "Drawing"
    interval = 0
    css = """
.draw-page { background: #16161e; border-radius: 8px; }
.draw-ui { border: 1px solid alpha(#3b4261, .7); }
"""

    def __init__(self, path):
        super().__init__()
        self.path, self.source, self.wide = path, None, "full"

    def build(self):
        self.sheet = Sheet(self.drawn)
        self.frame = box(False, 0, self.sheet.view, classes=("draw-page",))
        self.frame.set_overflow(Gtk.Overflow.HIDDEN)
        self.sheet.view.set_hexpand(True)
        self.held = Held(self.frame)
        self.note = label("", "dim", ellipsize=True)
        self.note.set_hexpand(True)
        self.widths = uikit.segments([("phone", "Phone"), ("tablet", "Tablet"), ("full", "Full width")], "full", self.set_width)
        self.zooms = box(False, 4, button("", lambda: self.sheet.js("zoomed(1/1.25)"), "flat", tooltip="Smaller (-)", icon="\uf068"),
                         button("", lambda: self.sheet.js("zoomed(1.25)"), "flat", tooltip="Larger (+)", icon="\uf067"),
                         button("Fit", lambda: self.sheet.js("fitted()"), "flat", tooltip="All of it (0)"))
        self.again = button("Restart", self.reload, "flat", tooltip="Start it again (r)")
        bar = box(False, 8, self.widths, self.zooms, self.again, self.note, button("Copy the code", self.copy, "flat"),
                  button("Save", self.save, "flat", tooltip="Into Downloads"))
        page = box(True, 10, bar, self.held)
        for edge in ("start", "end", "top", "bottom"):
            getattr(page, f"set_margin_{edge}")(12)
        self.go(self.path)
        return page

    def go(self, path):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            if path.endswith(".draw"):
                given = json.loads(text)
                kind, text = given["kind"], given["text"]
            else:
                kind = FILES.get(os.path.splitext(path)[1].lower())
            if kind not in NAMES:
                raise ValueError("this kind of file can't be drawn")
        except (OSError, ValueError, KeyError) as e:
            return self.note.set_text(f"Can't be shown: {getattr(e, 'strerror', None) or e}")
        self.source = {"kind": kind, "text": text, "look": look(), "fit": None, "live": True}
        ui = kind in UI
        self.widths.set_visible(ui)
        self.again.set_visible(ui)
        self.zooms.set_visible(not ui)
        (self.frame.add_css_class if ui else self.frame.remove_css_class)("draw-ui")
        self.set_width(self.wide if ui else "full")
        self.set_subtitle(NAMES[kind] if path.endswith(".draw") else os.path.basename(path))
        self.reload()

    def reload(self):
        if self.source:
            self.note.set_text("")
            self.sheet.show(self.source)

    def drawn(self, said):
        if "error" in said:
            self.note.set_text("Can't be drawn: " + " ".join(said["error"].split()))
        elif said.get("missing"):
            self.note.set_text("Shown without " + ", ".join(said["missing"]))

    def set_width(self, wide):
        self.wide = wide
        self.held.wide = {"phone": 390, "tablet": 820}.get(wide, 0)
        self.held.queue_allocate()

    def copy(self):
        if self.source:
            self.frame.get_clipboard().set(self.source["text"])
            self.say("Copied")

    def save(self):
        if not self.source:
            return
        folder = GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.expanduser("~")
        name = os.path.join(folder, time.strftime("drawing-%Y-%m-%d-%H%M%S"))

        def write(path, data):
            try:
                with open(path, "wb") as f:
                    f.write(data)
                self.say(f"Saved in Downloads: {os.path.basename(path)}")
            except OSError as e:
                self.say(f"Couldn't save it: {e.strerror}", "bad")
        if self.source["kind"] in UI:
            return write(name + (".html" if self.source["kind"] == "html" else ".tsx"), self.source["text"].encode())
        self.sheet.js("(() => { const s = document.querySelector('#out svg').cloneNode(true); s.setAttribute('xmlns', 'http://www.w3.org/2000/svg'); "
                      "return new XMLSerializer().serializeToString(s) })()",
                      lambda svg: write(name + ".svg", svg.encode()) if svg else self.say("There is nothing drawn to save", "bad"))

    def key(self, keyval, _state):
        c = chr(keyval) if 0 < keyval < 128 else ""
        if self.source and self.source["kind"] in UI:
            if c in "123" and c:
                b = self.widths.get_first_child()
                for _ in range(int(c) - 1):
                    b = b.get_next_sibling()
                b.set_active(True)
                return True
            if c == "r":
                self.reload()
                return True
        elif c and c in "+=-0":
            self.sheet.js({"0": "fitted()", "-": "zoomed(1/1.25)"}.get(c, "zoomed(1.25)"))
            return True
        return False


def make(path):
    return Drawing(path)


def main():
    args = sys.argv[1:]
    atexit.register(end_pages)
    if args == ["--render"]:
        Gtk.init()
        return Render()
    if len(args) != 1:
        sys.exit("drawgui.py <file>")
    path = os.path.abspath(args[0])
    main_loop_gc()
    view = make(path)
    app = PanelApp(view, "panels.drawing", (0.80, 0.86))
    act = Gio.SimpleAction.new("open", GLib.VariantType.new("s"))

    def opened(_a, given):
        view.go(given.unpack())
        app.bring_back() if app.windowed and not app.win.is_active() else app.win.present()
    act.connect("activate", opened)
    app.add_action(act)
    app.register(None)
    if app.get_is_remote():   # open already: it shows this one
        app.activate_action("open", GLib.Variant("s", path))
        Gio.bus_get_sync(Gio.BusType.SESSION, None).flush_sync(None)
        return
    app.run([])


if __name__ == "__main__":
    main()
