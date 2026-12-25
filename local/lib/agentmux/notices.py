"""notices.py — what a desktop notification about a thread says and shows (cli.py's notice, daemon.py's tell_user).

    portfolio-hub is done                 what happened, and where
    Claude Code · Redesign the home page  which thread, quietly
    The work is committed on…             what it said, or what it asks

Its picture is the project's own (else the agent's logo), made once into $XDG_RUNTIME_DIR. Read only by the detached
process that sends the notification, so a hook never waits for it."""
import glob, hashlib, json, os, re, time
from html import escape

import lib

LOGOS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "panels", "logos")
AGENTS = {"claude": "claude.svg", "codex": "codex.svg", "opencode": "opencode.svg", "agy": "agy.png"}
# where web and desktop projects keep their picture, the likeliest first ("" = the repo itself)
APPS = ("", "public/", "app/", "src/app/", "static/", "assets/", "media/", "icons/", "brand/", "public/brand/", "src-tauri/icons/", "app/icons/")
ROOTS = ("", "frontend/", "web/", "client/", "desktop/", "apps/web/", "apps/*/")
NAMES = ("favicon.svg", "icon.svg", "logo.svg", "favicon.png", "icon.png", "icon128.png", "logo.png", "app_icon.ico", "favicon.ico", "logo.ico")
ASKING = os.path.join(lib.RUN, "asking")   # <thread>: what its agent waits for (asking(), from `agentmux ask`)
SIZE = 96   # px
try:   # the Modern style's pictures have round corners
    ROUND = open(os.path.join(os.path.dirname(os.path.realpath(__file__)), "../../../config/themes/styles/active")).read().strip() == "modern"
except OSError:
    ROUND = False
TOOLS = {"Bash": "Run this command?", "Read": "Read this file?", "Write": "Write this file?", "Edit": "Change this file?",
         "MultiEdit": "Change this file?", "NotebookEdit": "Change this notebook?", "WebFetch": "Open this page?",
         "WebSearch": "Search the web?", "Agent": "Start an agent?", "Task": "Start an agent?"}


# ---- the picture -------------------------------------------------------------------------------------
def pictures(path):
    """The files in a project that could be its picture, the likeliest first."""
    for root in ROOTS:
        for base in sorted(glob.glob(os.path.join(glob.escape(path), root))) if "*" in root else [os.path.join(path, root)]:
            if os.path.isdir(base):
                for app in APPS:
                    if os.path.isdir(os.path.join(base, app)):
                        for name in NAMES:
                            f = os.path.join(base, app, name)
                            if os.path.isfile(f):
                                yield f


def as_png(path):
    """The picture as a PNG swaync can show (it's given SVGs and icons too), or None: unreadable, or too wide."""
    try:
        import gi
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf
        made = os.path.join(lib.RUN, "logos", hashlib.sha1(f"{path} {os.stat(path).st_mtime}".encode()).hexdigest()[:16] + ".png")
        if not os.path.exists(made):
            _f, w, h = GdkPixbuf.Pixbuf.get_file_info(path)
            if not w or not h or max(w, h) / min(w, h) >= 1.5:
                return None
            os.makedirs(os.path.dirname(made), exist_ok=True)
            GdkPixbuf.Pixbuf.new_from_file_at_scale(path, SIZE, SIZE, True).savev(made, "png", [], [])
        return made
    except Exception:   # (a notification without its picture is still one)
        return None


def with_logo(own, logo):
    """The agent's logo small on the corner of the project's picture, as one PNG. (swaync can put a second icon there
    itself, but loads it at the size of its empty place: a dot.)"""
    made = f"{own[:-4]}-{os.path.basename(logo)[:-4]}-{'round' if ROUND else 'square'}.png"
    if not os.path.exists(made):
        import cairo, math
        out = cairo.ImageSurface(cairo.FORMAT_ARGB32, 92, 92)
        cr = cairo.Context(out)

        def put(file, x, y, size):
            pic = cairo.ImageSurface.create_from_png(file)
            k = size / max(pic.get_width(), pic.get_height())
            cr.save()
            cr.translate(x + (size - pic.get_width() * k) / 2, y + (size - pic.get_height() * k) / 2)
            cr.scale(k, k)
            cr.set_source_surface(pic)
            cr.paint()
            cr.restore()
        cr.save()
        if ROUND:
            r = 18
            for x, y, a in ((82 - r, r, -90), (82 - r, 82 - r, 0), (r, 82 - r, 90), (r, r, 180)):
                cr.arc(x, y, r, math.radians(a), math.radians(a + 90))
            cr.clip()
        put(own, 0, 0, 82)
        cr.restore()
        cr.set_operator(cairo.OPERATOR_CLEAR)   # a gap around it, so it reads on any picture
        cr.arc(73, 73, 22, 0, 2 * math.pi)
        cr.fill()
        cr.set_operator(cairo.OPERATOR_OVER)
        put(logo, 56, 56, 34)
        out.write_to_png(made)
    return made


def picture(project, harness):
    """The picture of a thread's notification: its project's with the agent's logo on it, either alone, or None."""
    chosen = (lib.read_state().get("app_logos") or {}).get(project)
    own = next((p for f in ([chosen] if chosen else []) + list(pictures(project)) if (p := as_png(f))), None)
    logo = as_png(os.path.join(LOGOS, AGENTS[harness])) if harness in AGENTS else None
    try:
        return with_logo(own, logo) if own and logo else own or logo
    except Exception:
        return own


# ---- what it asks ------------------------------------------------------------------------------------
def _asking(name):
    return os.path.join(ASKING, name.replace("/", "_"))


def asking(name, tool, given):
    """The agent of thread name waits for you: kept so the notification can say for what (None: no longer)."""
    try:
        if tool is None:
            return os.remove(_asking(name))
        os.makedirs(ASKING, mode=0o700, exist_ok=True)
        what = question(tool, given or {})
        with open(os.open(_asking(name), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
            json.dump({"time": time.time(), "what": what}, f)
    except OSError:
        pass


def question(tool, given):
    """["Run this command?", "npm test"]"""
    if tool == "AskUserQuestion":
        asked = given.get("questions") or [{}]
        more = f" (and {len(asked) - 1} more)" if len(asked) > 1 else ""
        return [str(asked[0].get("question") or "It has a question") + more, ""]
    if tool == "ExitPlanMode":
        import plans
        return ["Its plan is ready to review", plans.title(str(given.get("plan") or ""))]
    what = next((str(given[k]) for k in ("command", "file_path", "notebook_path", "url", "query", "description") if given.get(k)), "")
    if tool.startswith("mcp__"):
        whose, _, name = tool[5:].partition("__")
        return [f"Use {name or tool} from {whose}?", ""]
    return [TOOLS.get(tool, f"Use {tool}?"), what.replace(lib.HOME, "~")]


def asked(name):
    try:
        with open(_asking(name)) as f:
            was = json.load(f)
        return was["what"] if time.time() - was["time"] < 900 else None
    except (OSError, ValueError, KeyError):
        return None


# ---- the words ---------------------------------------------------------------------------------------
def short(text, size):
    text = " ".join(text.split())
    return text if len(text) <= size else text[:size].rsplit(" ", 1)[0].rstrip(" ,.;:") + "\u2026"


def first_words(text, least=70, most=170):
    """An answer's start as plain words, in whole sentences: enough of them to say something, no Markdown, a link by its
    site. Only a first sentence longer than `most` is cut."""
    text = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.S)
    out = ""
    for part in re.split(r"\n\s*\n", text):
        lines = [l for l in part.splitlines() if not re.match(r"\s*(\||[-=*_]{3,}\s*$)", l)]   # (no tables, no rules)
        lines = [re.sub(r"^\s*(#+|>|[-*+]|\d+[.)])\s+", "", l) for l in lines]
        said = " ".join(" ".join(lines).split())
        said = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", said)
        said = re.sub(r"(\*\*|__|`)(.+?)\1", r"\2", said)
        said = re.sub(r"https?://([^/\s]+)\S*", r"\1", said)
        for sentence in re.split(r"(?<=[.!?])\s+(?=[^a-z])", said):
            more = f"{out} {sentence}".strip()
            if out and len(more) > most:
                return out.rstrip(":")
            out = more
            if len(out) >= least:
                return short(out, most).rstrip(":")
    return out.rstrip(":")


def title_words(title):
    """A thread's title when it is one, else "": what you typed to start it (Claude Code names a branched thread by
    that) says nothing in a line."""
    title = re.sub(r"\[Image #\d+\]\s*", "", title or "").strip()
    typed = re.search(r"\(Branch(?: \d+)?\)$", title) or re.search(r"[.!?,]\s", title) or len(title) > 60 \
        or " " in title and title[:1].islower()
    return "" if typed else short(title, 40)


def number(name):
    """"thread 2", for one without a title of its own (the first needs none)."""
    n = name.rsplit(lib.SEP, 1)[-1]
    return f"thread {n}" if n.isdigit() and n != "1" else ""


def words(name, kind, project, harness, title="", note="", said=""):
    """(summary, body): the body is Pango markup, everything in it escaped."""
    where = lib.project_name(project)
    named = lib.read_state().get("names", {}).get(name)   # (the name you gave it, whatever it looks like)
    agent = lib.HARNESSES.get(harness, (harness or "Agent",))[0]
    # (its line a little taller than its letters: the space between it and the text)
    lines = [f'<span size="small" alpha="60%" line_height="1.55">{escape(" · ".join(w for w in (agent, short(named, 40) if named else title_words(title) or number(name)) if w), False)}</span>']
    if kind == "needs":
        what, detail = asked(name) or ("", "")
        if not what:   # (Claude Code's own "needs your permission to use Bash" says no more than this)
            what = "" if re.match(r"(Claude (Code )?)?needs your", note, re.I) else note
        lines += [escape(short(what, 180), False)] if what else []
        lines += [f'<span size="small"><tt>{escape(short(detail, 110), False)}</tt></span>'] if detail else []
        head = f"{where} is asking" if what else f"{where} needs you"
    elif kind == "done":
        head = f"{where} is done"
        lines += [escape(said, False)] if said else []
    elif kind == "error":
        head = f"{where} ran into an error"
        lines += [escape(short(note, 180), False)] if note and note != "Stopped with an error" else []
    else:
        head = f"{where}: the agent quit"
        lines.append("Restart goes on with the same conversation.")
    return head, "\n".join(lines)
