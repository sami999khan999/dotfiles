# agentdraw.py — what an agent draws in its answer, drawn, in the agentmux app's chat (agentchat.markdown calls block() for each
# piece of code). A diagram (Mermaid, Graphviz, D2, PlantUML), a chart (Vega-Lite), an SVG and a whole web page or React
# component show as a picture, the code a click away; a piece of HTML or React has a Preview. A click opens drawgui.py.
#
# Only what the agents write anyway is read: nothing asks them to draw (0 tokens). The pictures are made by a process of its own
# (drawgui.py --render: WebKit never runs in the app), started by the first one that isn't in ~/.cache/agentmux/drawings yet
# and gone 20 s after the last. While it works, and when it can't be drawn, the code stands there as before.
import hashlib, json, os, re, subprocess, threading

from gtkkit import Gdk, GLib, Graphene, Gtk, Pango, box, button, label, recolor
import themelib

HERE = os.path.dirname(os.path.abspath(__file__))
LIBS = os.environ.get("DRAW_LIBS") or os.path.expanduser("~/.local/share/agentmux-draw")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "agentmux", "drawings")
OPEN = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or "/tmp", "agentmux", "drawings")
FIT = 700, 520        # px: a picture in the chat, at most
KEPT = 300            # pictures
REST = 20             # s without work until the process that draws ends
VERSION = 3           # another one when drawgui.py, draw.js or dress.js draws the same thing otherwise
MONO = "'JetBrainsMono Nerd Font', monospace"
BIG = 200_000         # characters: more is a file somebody pasted
LANGS = {"mermaid": "mermaid", "mmd": "mermaid", "dot": "dot", "graphviz": "dot", "gv": "dot", "d2": "d2", "plantuml": "plantuml", "puml": "plantuml",
         "uml": "plantuml", "vega-lite": "vega", "vegalite": "vega", "vega": "vega", "svg": "svg", "html": "html", "jsx": "react", "tsx": "react"}
# without its language, or with a wider one: by how it starts
STARTS = [(re.compile(r"\s*(?:%%.*\n\s*)*(?:(?:graph|flowchart)\s+(?:TB|TD|BT|RL|LR)\b|(?:sequenceDiagram|classDiagram|stateDiagram(?:-v2)?|erDiagram|gantt|gitGraph|mindmap|"
                      r"journey|quadrantChart|xychart(?:-beta)?|sankey(?:-beta)?|block-beta|C4Context)\s*$)", re.M), "mermaid"),
          (re.compile(r"\s*@start\w+"), "plantuml"), (re.compile(r"\s*(?:strict\s+)?(?:di)?graph\b[^\n{]*\{"), "dot"),
          (re.compile(r"\s*(?:<\?xml[^>]*>\s*)?(?:<!--.*?-->\s*)*<svg\b", re.S), "svg"), (re.compile(r"\s*<!doctype html|\s*<html\b", re.I), "html"),
          (re.compile(r'\s*\{\s*"\$schema"\s*:\s*"[^"]*vega'), "vega")]
LINES = re.compile("[\u2500-\u257f\u25b2\u25bc\u25b6\u25c0\u25ba\u25c4]")   # drawn with characters: box lines and arrow heads


def kind_of(lang, text):
    lang = lang.lower()
    if lang in LANGS and not (lang == "html" and STARTS[3][0].match(text)):
        return LANGS[lang]
    if lang in ("", "text", "txt", "xml", "json", "html", "diagram"):
        return next((k for pattern, k in STARTS if pattern.match(text)), None)
    return None


def whole(kind, text):
    """It's something to look at by itself, not a piece of code that's being talked about."""
    if kind == "html":
        return bool(re.search(r"<!doctype html|<html\b|<body\b", text, re.I))
    if kind == "react":
        return bool(re.search(r"\bexport\s+default\b|\bcreateRoot\(", text)) and "<" in text
    return True


def look():
    """The theme's colours, the font and the style's corners (sharp: Terminal's), for a drawing to belong to the page it's on."""
    sharp = themelib.style() == themelib.TERMINAL
    font = Pango.FontDescription.from_string(Gtk.Settings.get_default().props.gtk_font_name or "sans").get_family() or "sans-serif"
    font = re.sub(r"[\s\d.]+$", "", font)
    c = {"card": "#16161e", "page": "#0e0e13", "raised": "#292e42", "line": "#3b4261", "muted": "#565f89", "sub": "#a9b1d6", "text": "#c0caf5",
         "surface": "#24283b", "accent": "#6b8fe0", "alert": "#f7768e"}
    c = {k: recolor(v) for k, v in c.items()}
    hues = [recolor(h) for h in ("#6b8fe0", "#9ece6a", "#e0af68", "#f7768e", "#bb9af7", "#7dcfff")]
    return {**c, "dark": sum(bytes.fromhex(c["page"][1:7])) < 380, "hues": hues, "sharp": sharp,
            "font": MONO if sharp else f"'Geist', '{font}', sans-serif", "mono": MONO}


class Artist:
    """The process that draws, while there's something to draw."""

    def __init__(self):
        self.process, self.jobs, self.failed, self.resting = None, {}, {}, 0   # jobs: key -> (the line for it, [done, …])

    def ask(self, key, job, done):
        """done(what went wrong, or None), later."""
        if key in self.failed:
            return done(self.failed[key])
        if key in self.jobs:
            return self.jobs[key][1].append(done)
        line = json.dumps({"id": key, **job}) + "\n"
        self.jobs[key] = line, [done]
        if self.resting:
            GLib.source_remove(self.resting)
            self.resting = 0
        self.send([line]) if self.process else self.start()

    def start(self):
        os.makedirs(CACHE, exist_ok=True)
        try:
            self.process = subprocess.Popen(["nice", "-n", "5", "python3", os.path.join(HERE, "drawgui.py"), "--render"], stdin=subprocess.PIPE,
                                            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        except OSError as e:
            return self.over(None, str(e))
        threading.Thread(target=self.listen, args=(self.process,), daemon=True).start()
        self.send([line for line, _ in self.jobs.values()])

    def send(self, lines):
        def write(to):   # (a pipe that's full would hold the app)
            try:
                to.write("".join(lines))
                to.flush()
            except (OSError, ValueError):
                pass   # it ended: listen() sees that too
        threading.Thread(target=write, args=(self.process.stdin,), daemon=True).start()

    def listen(self, process):
        n = 0
        for line in process.stdout:
            try:
                said = json.loads(line)
            except ValueError:
                continue
            n += 1
            GLib.idle_add(self.answered, said)
        process.wait()
        GLib.idle_add(self.over, process, "" if n else "The process that draws didn't start")

    def answered(self, said):
        _line, waiting = self.jobs.pop(said["id"], ("", []))
        if said.get("error"):
            self.failed[said["id"]] = said["error"]
        for done in waiting:
            done(said.get("error"))
        if not self.jobs and not self.resting:
            self.resting = GLib.timeout_add_seconds(REST, self.rest)
        return False

    def rest(self):
        self.resting = 0
        if self.process:
            try:
                self.process.stdin.close()
            except OSError:
                pass
        threading.Thread(target=tidy, daemon=True).start()
        return False

    def over(self, process, why):
        """It ended: at rest, or on something it couldn't draw. What still waits gets another one, unless that didn't start either."""
        if process is self.process:
            self.process = None
            if self.jobs and why:
                for key in list(self.jobs):
                    self.answered({"id": key, "error": why})
            elif self.jobs:
                self.start()
        return False


def tidy():
    try:
        files = sorted((f for f in os.scandir(CACHE)), key=lambda f: f.stat().st_mtime, reverse=True)
        for f in files[KEPT:]:
            os.unlink(f.path)
    except OSError:
        pass


artist = Artist()


def show(kind, text):
    """In the window (drawgui.py)."""
    os.makedirs(OPEN, mode=0o700, exist_ok=True)
    path = os.path.join(OPEN, hashlib.sha1(f"{kind}\n{text}".encode()).hexdigest()[:16] + ".draw")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"kind": kind, "text": text}, f)
    subprocess.Popen([os.path.join(HERE, "drawgui.py"), path], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def small(glyph, tip, fn):
    return button("", fn, "flat", "am-copy", tooltip=tip, icon=glyph)


class Drawing(Gtk.Box):
    """The picture, or the code until it's there."""

    def __init__(self, kind, text, code):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, css_classes=["am-draw"])
        self.kind, self.text, self.code, self.pic, self.asked = kind, text, code, None, False
        self.append(code)
        self.note = None
        self.look, self.scale = look(), max(1, self.get_scale_factor())
        self.key = hashlib.sha1(json.dumps([VERSION, kind, text, self.look, FIT, self.scale]).encode()).hexdigest()
        self.path = os.path.join(CACHE, self.key + ".png")
        if not self.there():
            self.connect("map", self.ask)

    def ask(self, *_):
        if not self.asked:
            self.asked = True
            artist.ask(self.key, {"kind": self.kind, "text": self.text, "look": self.look, "fit": FIT, "scale": self.scale, "out": self.path}, self.done)

    def done(self, wrong):
        if not wrong and self.there() or self.note:
            return
        self.note = label("Couldn't be drawn", "am-draw-note")
        self.note.set_tooltip_text(wrong or "The picture couldn't be read")
        self.append(self.note)

    def there(self):
        """Its picture, if it's made."""
        try:
            tex = Gdk.Texture.new_from_filename(self.path)
            os.utime(self.path)   # (tidy() drops those not seen for longest)
        except (GLib.Error, OSError):
            return False
        w, h = tex.get_width() / self.scale, tex.get_height() / self.scale
        snap = Gtk.Snapshot()
        snap.append_texture(tex, Graphene.Rect().init(0, 0, w, h))
        shot = Gtk.Picture(paintable=snap.to_paintable(Graphene.Size().init(w, h)), can_shrink=True, content_fit=Gtk.ContentFit.SCALE_DOWN)
        b = Gtk.Button(child=shot, css_classes=["flat", "am-drawn", *(["am-drawn-ui"] if self.kind in ("html", "react") else [])],
                       tooltip_text="Open it: move, zoom, try it out", halign=Gtk.Align.START if self.kind in ("html", "react") else Gtk.Align.FILL)
        b.connect("clicked", lambda *_: show(self.kind, self.text))
        shot.set_halign(Gtk.Align.CENTER)
        self.pic = Gtk.Overlay(child=b, css_classes=["md-block"])
        acts = box(False, 0, small("\uf121", "Show the code", lambda: self.turn(True)), classes=("am-draw-acts",))
        acts.set_halign(Gtk.Align.END)
        acts.set_valign(Gtk.Align.START)
        self.pic.add_overlay(acts)
        self.append(self.pic)
        self.back = box(False, 0, button("Show the drawing", lambda: self.turn(False), "flat", "small"), classes=("am-draw-back",))
        self.append(self.back)
        self.turn(False)
        return True

    def turn(self, code):
        self.code.set_visible(code)
        self.back.set_visible(code)
        self.pic.set_visible(not code)


def installed():
    return os.path.exists(os.path.join(LIBS, "mermaid.js"))


def block(lang, text, code):
    """The widget for a piece of code in an answer. code(): the one it has otherwise."""
    kind = kind_of(lang, text) if len(text) < BIG and text.strip() else None
    if not kind or not installed():
        return code()
    if whole(kind, text):
        return Drawing(kind, text, code())
    return box(True, 0, code(), box(False, 0, button("Preview", lambda: show(kind, text), "flat", "small", icon="\uf06e", tooltip="See it as it looks"),
                                    classes=("am-draw-back",)))
