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
TOOLS = {"Bash": "Run this command?", "Read": "Read this file?", "Write": "Write this file?", "Edit": "Change this file?",
         "MultiEdit": "Change this file?", "NotebookEdit": "Change this notebook?", "WebFetch": "Open this page?",
         "WebSearch": "Search the web?", "Agent": "Start an agent?", "Task": "Start an agent?", "ExitPlanMode": "Is this plan good?"}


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


def picture(project, harness):
    """(the project's picture or None, the agent's logo or None)"""
    chosen = (lib.read_state().get("app_logos") or {}).get(project)
    own = next((p for f in ([chosen] if chosen else []) + list(pictures(project)) if (p := as_png(f))), None)
    return own, as_png(os.path.join(LOGOS, AGENTS[harness])) if harness in AGENTS else None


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


def first_words(text, size=190):
    """An answer's start as plain words: its first paragraph (and the next while that says little), no Markdown."""
    text = re.sub(r"```.*?(```|\Z)", " ", text, flags=re.S)
    out = ""
    for part in re.split(r"\n\s*\n", text):
        lines = [l for l in part.splitlines() if not re.match(r"\s*(\||[-=*_]{3,}\s*$)", l)]   # (no tables, no rules)
        lines = [re.sub(r"^\s*([-*+]|\d+[.)])\s+", "\u2022 ", l) for l in lines]   # (a list's marks keep its items apart)
        said = " ".join(" ".join(re.sub(r"^\s*(#+|>)\s+", "", l) for l in lines).split())
        said = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", said)
        said = re.sub(r"(\*\*|__|`)(.+?)\1", r"\2", said)
        out = f"{out} {said}".strip()
        if len(out) >= 60:
            break
    return short(out, size)


def title_words(title):
    """A thread's title, or "" when it's only what was typed to start it with nothing left to say."""
    title = re.sub(r"\[Image #\d+\]\s*|\s*\(Branch(?: \d+)?\)\s*$", "", title or "")
    return short(title, 34)


def words(name, kind, project, harness, title="", note="", said=""):
    """(summary, body): the body is Pango markup, everything in it escaped."""
    where = lib.project_name(project)
    agent = lib.HARNESSES.get(harness, (harness or "Agent",))[0]
    lines = [f'<span size="small" alpha="65%">{escape(" · ".join(w for w in (agent, title_words(title)) if w), False)}</span>']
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
