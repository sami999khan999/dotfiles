#!/usr/bin/env panel
# threadgui.py — one agentmux thread at a glance (GTK 4), in one narrow column: how full its context is and how it
# grew, its prompts, tokens, cost at API prices and working time, where and on what it runs, the commits made since
# it started, and the prompts you typed, each to copy or to start a new thread with. What it has none of isn't
# there, and the window opens as tall as what there is (read first: a tenth of a second).
# Opened by `agentmux details <thread>` (i on a thread's row in Threads, in the Modern style; the Terminal style's
# page is agentmux/details.py). Everything is read from the agent's own files, the usage db and git: no agent is
# asked anything and nothing is sent anywhere (agentmux adds 0 tokens).
#
#   threadgui.py <thread>          F5  read again     Ctrl M  minimize     Esc  close
import os, re, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "agentmux"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "theme"))
from gtkkit import hushed, Gdk, GLib, Gtk, View, box, button, clear, label, rgbf, run, scrolled
import lib

sys.path.insert(0, os.path.join(os.path.dirname(HERE), "hypr"))
import agentlogos
import hyprsock
from uikit import loading

AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
STATES = {"needs": ("needs you", "red"), "error": ("error", "red"), "working": ("working", "green"),
          "done": ("done", "amber"), "idle": ("waiting", ""), "shell": ("agent exited", "")}
WIDTH, TALLEST = 520, 620
FEW = 3   # prompts and commits shown until "Show all"
CSS = """
.td-body { padding: 14px 18px 16px 18px; }
.td-title { font-weight: 700; color: #c0caf5; }
.td-sub, .td-name { color: #a9b1d6; }
.td-sub { font-size: 9pt; }
.td-value { font-weight: 700; font-size: 13pt; color: #c0caf5; }
.td-part { padding-top: 12px; border-top: 1px solid alpha(#3b4261, .7); }
.td-head { color: #c0caf5; font-weight: 700; }
.td-row { padding: 2px 0; min-height: 24px; }
.td-row button.small { min-height: 22px; min-width: 24px; padding: 0; margin: 0; }
.td-state { font-size: 9pt; }
.td-when { margin-top: 2px; }
.td-side button { margin: -2px 0; }   /* no taller than the logo at the other end */
levelbar.td-bar trough { min-height: 5px; padding: 0; border: none; }
levelbar.td-bar block.empty { background: #292e42; }
levelbar.td-bar block.filled { background: #6b8fe0; }
levelbar.td-bar.amber block.filled { background: #e0af68; }
levelbar.td-bar.red block.filled { background: #f7768e; }
.td-row button { opacity: 0; } .td-row:hover button, .td-row button:focus-visible { opacity: 1; }
"""


def human(n):
    """1234 -> 1.2K, 3500000 -> 3.5M."""
    n = float(n or 0)
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}".replace(".0", "")
    return f"{n:.0f}"


def span(secs):
    """3725 -> 1h 2m."""
    secs = int(secs or 0)
    h, m = secs // 3600, secs % 3600 // 60
    return f"{h}h {m}m" if h else f"{m}m" if m else f"{secs}s"


def ago(ts):
    if not ts:
        return "—"
    s = max(time.time() - ts, 0)
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if s >= size:
            return f"{int(s // size)}{unit} ago"
    return "just now"


DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def when(ts):
    """A time of today as 14:05, an earlier one as 'Mon 14:05' or '3 Dec' (in English, whatever the locale)."""
    if not ts:
        return ""
    t = time.localtime(ts)
    if time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d"):
        return f"{t.tm_hour:02}:{t.tm_min:02}"
    if time.time() - ts < 6 * 86400:
        return f"{DAYS[t.tm_wday]} {t.tm_hour:02}:{t.tm_min:02}"
    return f"{t.tm_mday} {MONTHS[t.tm_mon - 1]}"


class ThreadDetails(View):
    title = "Thread"
    subtitle = ""
    icon = "\U000f06a9"   # robot: agentmux's threads
    interval = 15         # while shown: a working thread's numbers move
    hints = [("F5", "read again"), ("Esc", "close")]
    css = CSS

    def __init__(self, name, d=None):
        super().__init__()
        self.name, self.d, self.reading = name, d, False
        self.all = set()   # the lists shown whole: "prompts", "commits"

    # ---- reading (git and the transcripts in a thread) ----
    def build(self):
        self.body = box(True, 12, classes=("td-body",))
        if self.d is None:
            self.body.append(loading("Reading the thread"))
            self.read()
        else:
            self.paint()
        return scrolled(self.body)

    def refresh(self):
        self.read()

    def read(self):
        if self.reading:
            return
        self.reading = True

        def work():
            try:
                d = lib.thread_details(self.name)
            except Exception as e:   # shown, not a dead window
                d = {"error": str(e)}
            GLib.idle_add(self.got, d)
        threading.Thread(target=work, daemon=True).start()

    def got(self, d):
        self.reading = False
        same = d == self.d
        self.d = d
        if not same:
            self.paint()
        return False

    def key(self, keyval, state):
        if keyval == Gdk.KEY_F5:
            self.read()
            return True
        return False

    # ---- the page ----
    def paint(self):
        d = self.d
        clear(self.body)
        if not d or d.get("error"):
            self.body.append(label(f"No such thread: {self.name}" if not d else d["error"], "dim", wrap=True))
            return
        self.set_subtitle(f"{lib.project_name(d['project'])} #{d['number']}")
        for part in (self.head(d), self.context(d), self.numbers(d), self.facts(d), self.prompts(d), self.commits(d)):
            if part:
                self.body.append(part)

    def head(self, d):
        """Its agent's logo, its title, its state; under it the account, the model, the branch."""
        title = re.sub(r"\[Image #\d+\]\s*", "", d["title"] or d["agent_title"]).strip() or f"Thread #{d['number']}"
        name = label(title, "td-title", wrap=True)
        name.set_lines(2)
        name.set_ellipsize(3)
        name.set_tooltip_text(title)
        models = ", ".join(lib.pretty_model(m) for m in d["models"]) if len(d["models"]) > 1 else d["model"]
        sub = label(" \u00b7 ".join(x for x in (d["account"] or d["agent"], models, d["branch"]) if x), "td-sub", ellipsize=True)
        words = box(True, 2, name, sub)
        if d["note"]:
            words.append(label("\u270e " + d["note"], "td-sub", "amber", wrap=True))
        words.set_hexpand(True)
        state, colour = STATES.get(d["state"], (d["state"] or "", ""))
        logo = agentlogos.agent(d["harness"], 22)
        out = box(False, 10, *([logo] if logo else []), words)
        note = button("", lambda: self.run_agentmux("note", self.name), "flat", "small", icon="\U000f082e",
                      tooltip="Edit the note" if d["note"] else "Add a note")
        side = box(False, 6, *([label(state, "td-state", *([colour] if colour else ["dim"]))] if state else []), note,
                   classes=("td-side",))
        for w in list(side):   # in the middle of each other, on the title's line
            w.set_valign(Gtk.Align.CENTER)
        out.append(side)
        for w in list(out):
            w.set_valign(Gtk.Align.CENTER if w is words else Gtk.Align.START)
        return out

    def context(self, d):
        ctx = d["context"]
        if not ctx["used"]:
            return None
        pct = ctx["used"] * 100 / ctx["window"] if ctx["window"] else None
        expires = ctx["ended"] + ctx["ttl"] if ctx["ended"] else 0
        cold = expires and time.time() > expires and d["state"] != "working"
        notes = [f"compacted {d['compactions']}\u00d7"] if d["compactions"] else []
        notes += ["cache cold: the next message reads it all"] if cold else []
        held = f"{human(ctx['used'])} of {human(ctx['window'])}" if ctx["window"] else f"{human(ctx['used'])} tokens"
        top = box(False, 8, label("Context", "td-name"), Gtk.Box(hexpand=True),
                  label(held, "td-sub"), *([label(f"{pct:.0f}%", "td-head")] if pct is not None else []))
        out = box(True, 6, top, classes=("td-part",))
        if pct is not None:
            bar = Gtk.LevelBar(min_value=0, max_value=1, value=min(1, pct / 100), css_classes=["td-bar"])
            for offset in ("low", "high", "full"):   # (GTK's own colours for a level: ours are by class)
                bar.remove_offset_value(offset)
            if pct >= 60:
                bar.add_css_class("amber" if pct < 80 else "red")
            out.append(bar)
        if len(ctx["history"]) > 2:
            out.append(self.grew(ctx["history"][-60:]))
        if notes:
            out.append(label(" \u00b7 ".join(notes), "td-sub", wrap=True))
        return out

    @staticmethod
    def grew(history):
        """What it held at the end of each turn, as small bars (a drop is a compaction)."""
        area = Gtk.DrawingArea(content_height=30, hexpand=True, margin_top=4,
                               tooltip_text=f"What it held after each of its last {len(history)} turns (a drop: compacted)")

        def draw(_a, cr, w, h):
            slot, top = min(14, w / len(history)), max(history)
            cr.set_source_rgba(*rgbf("#6b8fe0")[:3], .55)
            for i, v in enumerate(history):
                tall = max(2, h * v / top)
                cr.rectangle(round(i * slot), h - tall, max(1, round(slot - 2)), tall)
            cr.fill()
        area.set_draw_func(draw)
        return area

    def numbers(self, d):
        """Four numbers side by side, the rest of each in its tooltip."""
        tok = d["tokens"]
        if not d["prompts"] and not tok["msgs"]:
            return label("Nothing sent yet.", "td-sub", "td-part")
        cells = [("Prompts", str(len(d["prompts"])), f"{d['turns']} turns, {d['tools']:,} tool calls"),
                 ("Tokens", human(tok.get("work", 0)), f"In, out and cache writes; {human(tok['cache_read'])} more read from cache"),
                 ("Cost", f"${tok['cost']:.2f}", "At API prices: not what a subscription pays"),
                 ("Worked", span(d["working"]), f"Longest turn {span(d['longest'])}")]
        out = box(False, 8, classes=("td-part",))
        out.set_homogeneous(True)
        for name, value, tip in cells:
            cell = box(True, 0, label(value, "td-value"), label(name, "td-sub"))
            cell.set_tooltip_text(tip)
            out.append(cell)
        return out

    def facts(self, d):
        lim, out = d["limit"], []
        started = f"{when(d['created'])} \u00b7 {ago(d['created'])}"
        if d["active"] - d["created"] > 60:
            started += f", active {ago(d['active'])}"
        out.append(("Started", started))
        if lim:
            out.append((f"{lim[0]} limit", f"{lim[1]:.0f}% used"))
        out.append(("Worktree" if d["worktree"] else "Folder", d["folder"].replace(os.path.expanduser("~"), "~", 1)))
        if d["kids"]:
            out.append(("Subthreads", ", ".join("#" + k.rsplit(lib.SEP, 1)[-1] for k in d["kids"])))
        if d["parent"]:
            out.append(("Works for", "#" + d["parent"].rsplit(lib.SEP, 1)[-1]))
        if d["queued"]:
            out.append(("Queued", f"{d['queued']} message{'s' * (d['queued'] > 1)}"))
        if d["sid"]:
            out.append(("Conversation", d["sid"]))
        return box(True, 0, *[self.fact(k, v) for k, v in out], classes=("td-part",))

    def fact(self, name, value):
        k = label(name, "td-sub")
        k.set_size_request(96, -1)
        v = label(value, ellipsize=True)
        v.set_hexpand(True)
        v.set_tooltip_text(value)
        row = box(False, 10, k, v, classes=("td-row",))
        if name in ("Folder", "Worktree", "Conversation"):
            row.append(self.small("\uf0c5", "Copy", lambda: self.copy(os.path.expanduser(value))))
        return row

    @staticmethod
    def small(glyph, tip, do):
        b = button("", do, "flat", "small", icon=glyph, tooltip=tip)
        b.set_valign(Gtk.Align.START)
        return b

    def listed(self, what, title, note, rows):
        """A list's newest few, and a button for the rest."""
        shown = rows if what in self.all else rows[:FEW]
        head = box(False, 8, label(title, "td-head"), label(note, "td-sub", ellipsize=True))
        head.get_last_child().set_hexpand(True)
        if len(rows) > FEW:
            def turn():
                self.all ^= {what}
                self.paint()
            head.append(button("Show less" if what in self.all else f"Show all {len(rows)}", turn, "flat", "small"))
        return box(True, 4, head, *[make() for make in shown], classes=("td-part",))

    def commits(self, d):
        g = d["git"]
        if not g["commits"]:
            return None

        def row(sha, subject, at):
            words = label(subject, ellipsize=True)
            words.set_hexpand(True)
            words.set_tooltip_text(f"{sha} {subject}")
            return box(False, 10, words, label(when(at), "td-sub"), classes=("td-row",))
        note = ("" if hushed("whose") else "since it started, anyone's \u00b7 ") + f"+{g['added']:,} \u2212{g['removed']:,}"
        return self.listed("commits", "Commits", note, [lambda c=c: row(*c) for c in g["commits"]])

    def prompts(self, d):
        if not d["prompts"]:
            return None
        newest = list(reversed(d["prompts"][-60:]))
        return self.listed("prompts", "Prompts", "" if hushed("newest first") else "newest first", [lambda p=p: self.prompt_row(d, *p) for p in newest])

    def prompt_row(self, d, at, text):
        words = label(" ".join(text.split())[:400], wrap=True)
        words.set_hexpand(True)
        words.set_lines(2)
        words.set_ellipsize(3)   # Pango END: two lines at most
        words.set_tooltip_text(text[:2000])
        words.set_valign(Gtk.Align.START)
        stamp = label(when(at), "td-sub", "td-when")
        stamp.set_valign(Gtk.Align.START)
        stamp.set_size_request(62, -1)
        return box(False, 10, stamp, words, self.small("\uf0c5", "Copy", lambda: self.copy(text)),
                   self.small("\uf067", "New thread with this prompt", lambda: self.new_thread(d, text)), classes=("td-row",))

    # ---- what it can do ----
    def copy(self, text):
        subprocess.run(["wl-copy"], input=text, text=True)
        self.say("Copied")

    def new_thread(self, d, text):
        """A fresh thread of the same agent, in the same project, on the same account, with only this prompt
        (what you typed, nothing added): for a thread whose context is full."""
        os.makedirs(lib.RUN, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix="prompt-", dir=lib.RUN)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        acct = (lib.read_state().get("sessions", {}).get(self.name) or {}).get("account")
        new = [AGENTMUX, "new-thread", d["harness"], "--prompt-file", path] + \
            (["--account", acct] if acct and d["harness"] in lib.ACCOUNT_AGENTS else [])
        if lib.read_state().get("project") != d["project"]:   # its project first: a new thread opens in the shown one
            subprocess.Popen(["sh", "-c", '"$0" project "$1" && shift 2 && exec "$@"', AGENTMUX, d["project"], *new],
                             start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            subprocess.Popen(new, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.say("Starting a new thread with that prompt")

    def run_agentmux(self, *args):
        subprocess.Popen([AGENTMUX, *args], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def make(name="", d=None):
    return ThreadDetails(name, d)


def height(d):
    """About as tall as what there is to show, in the window's frame."""
    if not d or d.get("error"):
        return 200
    ctx, h = d["context"], 290 + 24 * bool(d["note"])
    if ctx["used"]:
        h += 58 + 40 * (len(ctx["history"]) > 2) + 24 * bool(ctx["ended"])
    h += 40 * bool(d["prompts"] or d["tokens"]["msgs"])
    h += 28 * sum(map(bool, (d["limit"], d["kids"], d["parent"], d["queued"], d["sid"])))
    for rows, each in ((d["git"]["commits"], 32), (d["prompts"], 48)):
        h += (56 + each * min(FEW, len(rows))) if rows else 0
    return min(h, TALLEST)


def main():
    name = sys.argv[1] if len(sys.argv) > 1 else ""
    try:
        d = lib.thread_details(name)
    except Exception as e:   # shown, not a dead window
        d = {"error": str(e)}
    size = (WIDTH, height(d))
    # Hyprland sizes every panel by a rule: this one's by what it shows
    hyprsock.request("eval hl.window_rule({ name = 'thread-details-size', match = { tag = 'floating-window', "
                     f"class = '^(panels[.]thread)$' }}, size = {{ {size[0]}, {size[1]} }} }})")
    run(make(name, d), "panels.thread", size)


if __name__ == "__main__":
    main()
