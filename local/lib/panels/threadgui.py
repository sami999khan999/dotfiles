#!/usr/bin/env panel
# threadgui.py — one agentmux thread in numbers (GTK 4): how many prompts and turns, how full its context is and
# how it grew, its tokens and their cost at API prices, how long it worked, the model, account and limit, what it
# did in git (commits, files, lines), and the prompts you typed, each to copy or to start a new thread with.
# Opened by `agentmux details <thread>` (i on a thread's row in Threads, in the Modern style; the Terminal style's
# page is agentmux/details.py). Everything is read from the agent's own files, the usage db and git: no agent is
# asked anything and nothing is sent anywhere (agentmux adds 0 tokens).
#
#   threadgui.py <thread>          F5  read again     Ctrl M  minimize     Esc  close
import os, subprocess, sys, tempfile, threading, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "agentmux"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "theme"))
from gtkkit import Gdk, GLib, Gtk, View, box, button, clear, icon, label, rule_heading, run, scrolled, setting_row
import lib
import themelib

MODERN = themelib.style() != themelib.TERMINAL
if MODERN:
    from uiframe import Bars, Ring, card, mark, pill, spread, stage, stats, table, titled
from uikit import loading

AGENTMUX = lib.BIN   # the live launcher, or a sandbox's (lib.NS)
STATES = {"needs": ("needs you", "red"), "error": ("error", "red"), "working": ("working", "green"),
          "done": ("done", "amber"), "idle": ("waiting", ""), "shell": ("agent exited", "")}
CSS = """
.prompt-row { padding: 8px 4px; }
.prompt-when { min-width: 70px; }
.prompt-text { font-size: 0.95em; }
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
    header = not MODERN   # Modern: the stage's head says it
    framed = not MODERN

    def __init__(self, name):
        super().__init__()
        self.name, self.d, self.reading = name, None, False

    # ---- reading (git and the transcripts in a thread: the window opens at once) ----
    def build(self):
        self.root = box(True, 0)
        self.root.append(loading("Reading the thread"))
        self.read()
        return self.root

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
        clear(self.root)
        if not d or d.get("error"):
            self.root.append(label(f"No such thread: {self.name}" if not d else d["error"], "dim", wrap=True))
            return
        title = d["title"] or d["agent_title"] or f"thread #{d['number']}"
        self.set_subtitle(f"{lib.project_name(d['project'])} #{d['number']} · {d['agent']}")
        if MODERN:
            self.root.append(self.modern(d, title))
        else:
            self.root.append(self.terminal(d, title))

    def numbers(self, d):
        """The facts both styles show, as (name, value, note, colour class)."""
        ctx, tok = d["context"], d["tokens"]
        pct = ctx["used"] * 100 / ctx["window"] if ctx["window"] else None
        ctx_colour = "" if pct is None or pct < 60 else "amber" if pct < 80 else "red"
        return [
            ("Prompts", str(len(d["prompts"])), f"{d['turns']} turns · {d['tools']:,} tool calls", ""),
            ("Context", f"{pct:.0f}%" if pct is not None else human(ctx["used"]),
             (f"{human(ctx['used'])} of {human(ctx['window'])}" if ctx["window"] else "tokens held") +
             (f" · {d['compactions']} compacted" if d["compactions"] else ""), ctx_colour),
            ("Tokens", human(tok.get("work", 0)), f"{human(tok['cache_read'])} read from cache", ""),
            ("Cost", f"${tok['cost']:.2f}", "at API prices", ""),
            ("Working", span(d["working"]), f"longest turn {span(d['longest'])}", ""),
        ]

    def facts(self, d):
        """The rest, as (name, value) rows."""
        lim = d["limit"]
        out = [("Agent", d["agent"] + (f" · {d['account']}" if d["account"] else "")),
               ("Model", d["model"] or "—" if len(d["models"]) < 2 else ", ".join(lib.pretty_model(m) for m in d["models"])),
               ("Started", f"{when(d['created'])} · {ago(d['created'])}"),
               ("Last active", ago(d["active"]))]
        if lim:
            out.append(("Account limit", f"{lim[1]:.0f}% of its {lim[0]} window"))
        if d["branch"]:
            out.append(("Branch", d["branch"] + (" (its own worktree)" if d["worktree"] else "")))
        out.append(("Folder", d["folder"].replace(os.path.expanduser("~"), "~", 1)))
        if d["kids"]:
            out.append(("Subthreads", ", ".join("#" + k.rsplit(lib.SEP, 1)[-1] for k in d["kids"])))
        if d["parent"]:
            out.append(("Works for", "#" + d["parent"].rsplit(lib.SEP, 1)[-1]))
        if d["queued"]:
            out.append(("Queued", f"{d['queued']} message{'s' * (d['queued'] > 1)}"))
        if d["sid"]:
            out.append(("Conversation", d["sid"]))
        return out

    def actions(self, d):
        return [button("Show", lambda: self.run_agentmux("show", self.name), "flat", icon="\uf06e",
                       tooltip="Show the thread in agentmux"),
                button("Note", lambda: self.run_agentmux("note", self.name), "flat", icon="\U000f082e",
                       tooltip="Your note on it, under its name in Threads")]

    def modern(self, d, title):
        state, colour = STATES.get(d["state"], (d["state"] or "", ""))
        rel = os.path.relpath(d["project"], os.path.expanduser("~/code")) if d["project"].startswith(
            os.path.expanduser("~/code/")) else os.path.basename(d["project"])
        after = [pill(state, colour)] if state else []
        if d["note"]:
            after.append(pill("\u270e " + d["note"], "amber"))
        ctx, tok = d["context"], d["tokens"]
        # how full: the window as a ring (the part in use, in its warning colour past 60 / 80 %)
        whole = ctx["window"] or ctx["used"] or 1
        pct = ctx["used"] * 100 / whole
        fill = "#6b8fe0" if pct < 60 else "#e0af68" if pct < 80 else "#f7768e"
        ring = Ring([("In context", ctx["used"], fill)], f"{pct:.0f}%" if ctx["window"] else human(ctx["used"]),
                    f"of {human(ctx['window'])}" if ctx["window"] else "tokens", whole)
        expires = ctx["ended"] + ctx["ttl"] if ctx["ended"] else 0
        cache = ("cache cold: the next message reads it all" if expires and time.time() > expires and d["state"] != "working"
                 else f"cache warm for {span(expires - time.time())}" if expires and d["state"] != "working" else "")
        legend = box(True, 6, label(f"{human(ctx['used'])} tokens held", "bold"),
                     label(f"{d['compactions']} compaction{'s' * (d['compactions'] != 1)}", "setting-sub"),
                     *([label(cache, "setting-sub", wrap=True)] if cache else []))
        legend.set_valign(Gtk.Align.CENTER)
        grew = Bars("#6b8fe0", lambda n: f"{n:,} tokens in context")
        grew.set([(str(i + 1), f"Turn {i + 1}", v) for i, v in enumerate(ctx["history"][-40:])])
        per_hour = Bars("#9ece6a", lambda n: f"{n:,} tokens")
        hours, by = self.buckets(tok["hours"])
        per_hour.set(hours)
        cards = [stats([(n, v, note, *([c] if c else [])) for n, v, note, c in self.numbers(d)]),
                 spread(card(titled("Context", "How full it is now"), box(False, 22, ring, legend)),
                        card(titled("Context by turn", "What it held at the end of each turn"),
                             grew if ctx["history"] else label("No turns yet", "dim"))),
                 spread(card(titled(f"Tokens by {by}", f"In, out and cache writes · {tok['msgs']:,} answers"),
                             per_hour if hours else label("Nothing counted yet (the usage db is written as each turn ends)", "dim", wrap=True)),
                        card(titled("About it", ""), *[self.fact_row(k, v) for k, v in self.facts(d)], spacing=6)),
                 self.git_card(d), self.prompts_card(d)]
        page = stage(mark(rel), title, self.actions(d), *cards, after=after)
        page.set_vexpand(True)
        return page

    @staticmethod
    def buckets(hours):
        """[(epoch hour, work, $)] as even bars: each hour of the last day it worked (gaps as 0), or each day
        when it ran longer. ([(label, tooltip, work)], "hour" / "day")."""
        if not hours:
            return [], "hour"
        last, first = hours[-1][0], hours[0][0]
        if last - first < 36 * 3600:
            got = {h: (w, c) for h, w, c in hours}
            start = max(first, last - 23 * 3600)
            return [(f"{time.localtime(h).tm_hour:02}", f"{when(h)} · ${got.get(h, (0, 0))[1]:.2f}", got.get(h, (0, 0))[0])
                    for h in range(int(start), int(last) + 1, 3600)], "hour"
        days = {}
        for h, w, c in hours:
            t = time.localtime(h)
            key = (t.tm_year, t.tm_mon, t.tm_mday)
            days[key] = (days.get(key, (0, 0))[0] + w, days.get(key, (0, 0))[1] + c)
        return [(str(k[2]), f"{k[2]} {MONTHS[k[1] - 1]} · ${c:.2f}", w) for k, (w, c) in sorted(days.items())[-30:]], "day"

    def fact_row(self, name, value):
        k = label(name, "setting-sub")
        k.set_size_request(110, -1)
        v = label(value, ellipsize=True)
        v.set_hexpand(True)
        v.set_tooltip_text(value)
        v.set_selectable(True)
        return box(False, 12, k, v)

    def git_card(self, d):
        g = d["git"]
        if not g["repo"]:
            return card(titled("Git", "Its folder isn't a git repo"))
        sub = f"{len(g['commits'])} commit{'s' * (len(g['commits']) != 1)} in its folder since it started (anyone's) · {g['files']} files · " \
              f"+{g['added']:,} −{g['removed']:,}" + (f" · {g['uncommitted']} changed, not committed" if g["uncommitted"] else "")
        if not g["commits"]:
            return card(titled("Git", sub))
        rows = [(sha, [label(sha, "accent"), label(subject, ellipsize=True), label(when(at), "dim", xalign=1)])
                for sha, subject, at in g["commits"][:12]]
        return card(titled("Git", sub), table([("Commit", 70, 0), ("", None, 0), ("When", 90, 1)], rows))

    def prompts_card(self, d):
        prompts = d["prompts"]
        lst = box(True, 0)
        for at, text in reversed(prompts[-60:]):   # the newest first
            lst.append(self.prompt_row(d, at, text))
        sub = f"{len(prompts)} you typed, newest first" + (" (the last 60)" if len(prompts) > 60 else "")
        return card(titled("Prompts", sub), lst if prompts else label("None found in its conversation", "dim"))

    def prompt_row(self, d, at, text):
        one = " ".join(text.split())
        words = label(one[:400], "prompt-text", wrap=True)
        words.set_hexpand(True)
        words.set_lines(3)
        words.set_ellipsize(3)   # Pango END: three lines at most
        words.set_tooltip_text(text[:2000])
        acts = box(False, 4, button("", lambda: self.copy(text), "flat", "small", icon="\uf0c5", tooltip="Copy"),
                   button("", lambda: self.new_thread(d, text), "flat", "small", icon="\uf067",
                          tooltip="New thread with this prompt"))
        acts.set_valign(Gtk.Align.START)
        stamp = label(when(at), "dim", "prompt-when")
        stamp.set_valign(Gtk.Align.START)
        return box(False, 12, stamp, words, acts, classes=("prompt-row",))

    def terminal(self, d, title):
        """The Terminal style: the same, as headings and rows (no charts)."""
        body = box(True, 6)
        body.append(rule_heading(title, STATES.get(d["state"], (d["state"],))[0]))
        if d["note"]:
            body.append(label("\u270e " + d["note"], "amber"))
        for name, value, note, colour in self.numbers(d):
            body.append(setting_row(name, note, label(value, "bold", *([colour] if colour else []))))
        body.append(rule_heading("About it", spaced=True))
        for k, v in self.facts(d):
            body.append(setting_row(k, "", label(v, xalign=1, ellipsize=True)))
        g = d["git"]
        body.append(rule_heading("Git", f"{len(g['commits'])} commits · {g['files']} files" if g["repo"] else "not a repo",
                                 spaced=True))
        for sha, subject, at in g["commits"][:12]:
            body.append(setting_row(subject, f"{sha} · {when(at)}"))
        body.append(rule_heading("Prompts", str(len(d["prompts"])), spaced=True))
        for at, text in reversed(d["prompts"][-60:]):
            body.append(self.prompt_row(d, at, text))
        body.append(box(False, 8, *self.actions(d)))
        for edge in ("start", "end", "top", "bottom"):
            getattr(body, f"set_margin_{edge}")(16)
        return scrolled(body)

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


def make(name=""):
    return ThreadDetails(name)


def main():
    run(make(sys.argv[1] if len(sys.argv) > 1 else ""), "panels.thread", (1100, 720))


if __name__ == "__main__":
    main()
