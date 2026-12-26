#!/usr/bin/env python3
# details.py — one thread in numbers, as a terminal page over agentmux (the Terminal style's; the Modern one is
# panels/threadgui.py): its prompts and turns, how full its context is and how it grew, its tokens and their cost
# at API prices, how long it worked, the model, account and limit, its commits, and the prompts you typed.
# `agentmux details <thread>` opens it in a tmux popup (i on a thread's row in Threads). The same data as the
# window (lib.thread_details): the agent's own files, the usage db and git, never the agent itself.
#
#   details.py <thread>
# keys   ↑↓ / j k  a prompt     y  copy it     n  a new thread with it     PgUp PgDn / wheel  scroll
#        r  read again     q / Esc  close
import os, subprocess, sys, tempfile, threading, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib
from term import PAD, App, Line, fit, header, hints, rule, width

SPARK = "▁▂▃▄▅▆▇█"
STATES = {"needs": ("needs you", "red"), "error": ("error", "red"), "working": ("working", "green"),
          "done": ("done", "amber"), "limit": ("usage limit", "amber"), "idle": ("waiting", "muted"), "asleep": ("asleep", "muted"), "shell": ("agent exited", "muted")}
DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()
MONTHS = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()


def human(n):
    n = float(n or 0)
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if n >= size:
            return f"{n / size:.1f}{unit}".replace(".0", "")
    return f"{n:.0f}"


def span(secs):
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


def when(ts):
    """Today as 14:05, this week as Mon 14:05, before that 3 Dec (English, whatever the locale)."""
    if not ts:
        return ""
    t = time.localtime(ts)
    if time.strftime("%Y%m%d", t) == time.strftime("%Y%m%d"):
        return f"{t.tm_hour:02}:{t.tm_min:02}"
    if time.time() - ts < 6 * 86400:
        return f"{DAYS[t.tm_wday]} {t.tm_hour:02}:{t.tm_min:02}"
    return f"{t.tm_mday} {MONTHS[t.tm_mon - 1]}"


def spark(values, room):
    """The last `room` values as a row of block characters, the highest a full block."""
    values = values[-room:]
    top = max(values or [0]) or 1
    return "".join(SPARK[min(len(SPARK) - 1, int(v / top * (len(SPARK) - 1) + .5))] for v in values)


class Details(App):
    def __init__(self, name):
        super().__init__()
        self.name, self.d, self.sel, self.scroll = name, None, 0, 0
        self.msg = ""
        self.prompt_at = {}   # screen row -> prompt index (clicks)
        self.read_r, self.read_w = os.pipe()
        self.watch(self.read_r, self.got)
        self.read()

    def read(self):
        """Git and the transcripts in a thread: the page shows at once, the numbers when they're read."""
        def work():
            try:
                self.fresh = lib.thread_details(self.name)
            except Exception as e:
                self.fresh = {"error": str(e)}
            os.write(self.read_w, b"x")
        threading.Thread(target=work, daemon=True).start()

    def got(self):
        os.read(self.read_r, 64)
        self.d = self.fresh

    # ---- the page ----
    def render(self, w, h):
        d = self.d
        if not d:
            return header("\U000f06a9", "Thread", "reading…", w) + [Line()]
        if d.get("error"):
            return header("\U000f06a9", "Thread", "", w) + [Line(), Line().pad(PAD).add(fit(d["error"], w - 2 * PAD), "red")]
        title = d["title"] or d["agent_title"] or f"thread #{d['number']}"
        top = header("\U000f06a9", fit(title, w // 2), f"{lib.project_name(d['project'])} #{d['number']} · {d['agent']}", w)
        body = self.body(d, w)
        foot = [Line().pad(PAD).add(fit(self.msg, w - 2 * PAD), "muted") if self.msg else
                hints([("↑↓", "a prompt"), ("y", "copy"), ("n", "new thread with it"), ("r", "read again"),
                       ("Esc", "close")], w)]
        room = max(h - len(top) - len(foot), 1)
        # the selected prompt kept in view
        rows = [i for i, (_l, p) in enumerate(body) if p == self.sel]
        if rows:
            if rows[0] < self.scroll:
                self.scroll = rows[0]
            if rows[-1] >= self.scroll + room:
                self.scroll = rows[-1] - room + 1
        self.scroll = max(0, min(self.scroll, max(len(body) - room, 0)))
        shown = body[self.scroll:self.scroll + room]
        self.prompt_at = {len(top) + n: p for n, (_l, p) in enumerate(shown) if p is not None}
        lines = top + [l for l, _p in shown]
        while len(lines) < h - len(foot):
            lines.append(Line())
        return lines + foot

    def body(self, d, w):
        """[(Line, the prompt it belongs to or None)]."""
        out = []
        add = lambda l, p=None: out.append((l, p))
        state, sfg = STATES.get(d["state"], (d["state"] or "", "muted"))
        line = Line().pad(PAD).add(state, sfg, bold=True)
        if d["note"]:
            line.add("  \u270e " + d["note"], "amber")
        add(Line())
        add(line)
        add(Line())
        ctx, tok = d["context"], d["tokens"]
        pct = ctx["used"] * 100 / ctx["window"] if ctx["window"] else None
        cfg = "text" if pct is None or pct < 60 else "amber" if pct < 80 else "red"
        tiles = [("Prompts", str(len(d["prompts"])), "text", f"{d['turns']} turns"),
                 ("Context", f"{pct:.0f}%" if pct is not None else human(ctx["used"]), cfg,
                  f"{human(ctx['used'])} of {human(ctx['window'])}" if ctx["window"] else "tokens"),
                 ("Tokens", human(tok.get("work", 0)), "text", f"{human(tok['cache_read'])} cached"),
                 ("Cost", f"${tok['cost']:.2f}", "text", "API prices"),
                 ("Working", span(d["working"]), "text", f"longest {span(d['longest'])}")]
        col = max((w - 2 * PAD) // len(tiles), 12)
        for part in (0, 1, 3):   # names, numbers, notes: five columns
            l = Line().pad(PAD)
            for name, value, fg, note in tiles:
                text, colour, bold = ((name, "muted", False), (value, fg, True), None, (note, "muted", False))[part]
                l.add(fit(text, col - 2), colour, bold=bold).pad(col - width(fit(text, col - 2)))
            add(l)
        add(Line())
        add(rule("Context by turn", w))
        hist = ctx["history"]
        if hist:
            room = w - 2 * PAD
            add(Line().pad(PAD).add(spark(hist, room), "accent"))
            add(Line().pad(PAD).add(f"{len(hist)} turns · now {human(ctx['used'])} · most {human(max(hist))} · "
                                    f"{d['compactions']} compaction{'s' * (d['compactions'] != 1)}", "muted"))
        else:
            add(Line().pad(PAD).add("No turns yet", "muted"))
        hours = tok["hours"]
        if hours:
            add(Line())
            add(rule("Tokens by hour", w))
            add(Line().pad(PAD).add(spark([x[1] for x in hours], w - 2 * PAD), "green"))
            add(Line().pad(PAD).add(f"{len(hours)} hour{'s' * (len(hours) != 1)} with work · in {human(tok['input'])} · out {human(tok['output'])}"
                                    f" · cache read {human(tok['cache_read'])} · written {human(tok['cache_write'])}", "muted"))
        add(Line())
        add(rule("About it", w))
        lim = d["limit"]
        facts = [("Agent", d["agent"] + (f" · {d['account']}" if d["account"] else "")),
                 ("Model", ", ".join(lib.pretty_model(m) for m in d["models"]) if len(d["models"]) > 1 else d["model"] or "—"),
                 ("Started", f"{when(d['created'])} · {ago(d['created'])}"), ("Last active", ago(d["active"]))]
        if lim:
            facts.append(("Account limit", f"{lim[1]:.0f}% of its {lim[0]} window"))
        if d["branch"]:
            facts.append(("Branch", d["branch"] + (" (its own worktree)" if d["worktree"] else "")))
        facts.append(("Folder", d["folder"].replace(os.path.expanduser("~"), "~", 1)))
        if d["kids"]:
            facts.append(("Subthreads", ", ".join("#" + k.rsplit(lib.SEP, 1)[-1] for k in d["kids"])))
        if d["queued"]:
            facts.append(("Queued", f"{d['queued']} message{'s' * (d['queued'] > 1)}"))
        for k, v in facts:
            add(Line().pad(PAD).add(k.ljust(15), "muted").add(fit(v, w - 2 * PAD - 15), "text"))
        g = d["git"]
        add(Line())
        add(rule("Git", w))
        if not g["repo"]:
            add(Line().pad(PAD).add("Its folder isn't a git repo", "muted"))
        else:
            add(Line().pad(PAD).add(f"{len(g['commits'])} commits in its folder since it started (anyone's) · "
                                    f"{g['files']} files · ", "muted").add(f"+{g['added']:,}", "green").add(" ")
                .add(f"−{g['removed']:,}", "red").add(f" · {g['uncommitted']} not committed" if g["uncommitted"] else "", "muted"))
            for sha, subject, at in g["commits"][:8]:
                add(Line().pad(PAD).add(sha + " ", "accent").add(fit(subject, w - 2 * PAD - 9 - 10), "sub")
                    .right(when(at), "muted", w))
        add(Line())
        add(rule("Prompts", w))
        prompts = list(reversed(d["prompts"]))   # the newest first
        if not prompts:
            add(Line().pad(PAD).add("None found in its conversation", "muted"))
        for i, (at, text) in enumerate(prompts):
            sel = i == self.sel
            bg = "overlay" if sel else None
            bar = ("▎", "accent") if sel else (" ", None)
            words = " ".join(text.split())
            room = w - PAD - 1 - 8 - PAD
            first, rest = fit(words, room), ""
            if width(words) > room:   # a second line, then …
                cut = words[:len(first) - 1].rfind(" ")
                first = words[:cut] if cut > room // 2 else first[:-1]
                rest = fit(words[len(first):].strip(), room)
            add(Line(bg).add(*bar).pad(PAD - 1).add(when(at).ljust(8), "muted").add(first, "text" if sel else "sub"), i)
            if rest:
                add(Line(bg).add(*bar).pad(PAD - 1 + 8).add(rest, "text" if sel else "sub"), i)
        add(Line())
        return out

    # ---- keys ----
    def key(self, k):
        self.msg = ""
        n = len(self.d["prompts"]) if self.d and not self.d.get("error") else 0
        if k in ("q", "esc"):
            self.quit = True
        elif k in ("down", "j") and n:
            self.sel = min(self.sel + 1, n - 1)
        elif k in ("up", "k") and n:
            self.sel = max(self.sel - 1, 0)
        elif k == "pgdn":
            self.scroll += 10
            self.sel = -1
        elif k == "pgup":
            self.scroll = max(self.scroll - 10, 0)
            self.sel = -1
        elif isinstance(k, tuple) and k[0] == "wheel":
            self.scroll = max(self.scroll + 3 * k[1], 0)
            self.sel = -1
        elif isinstance(k, tuple) and k[0] == "click" and k[2] in self.prompt_at:
            self.sel = self.prompt_at[k[2]]
        elif k == "r":
            self.read()
            self.msg = "reading again…"
        elif k in ("y", "n") and 0 <= self.sel < n:
            text = list(reversed(self.d["prompts"]))[self.sel][1]
            if k == "y":
                subprocess.run(["wl-copy"], input=text, text=True)
                self.msg = "copied"
            else:
                self.new_thread(text)
        else:
            self.still = True

    def new_thread(self, text):
        """A fresh thread of the same agent, in its project, on its account, with only this prompt."""
        d = self.d
        os.makedirs(lib.RUN, exist_ok=True)
        fd, path = tempfile.mkstemp(prefix="prompt-", dir=lib.RUN)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        acct = (lib.read_state().get("sessions", {}).get(self.name) or {}).get("account")
        new = [lib.BIN, "new-thread", d["harness"], "--prompt-file", path] + \
            (["--account", acct] if acct and d["harness"] in lib.ACCOUNT_AGENTS else [])
        if lib.read_state().get("project") != d["project"]:
            new = ["sh", "-c", '"$0" project "$1" && shift 2 && exec "$@"', lib.BIN, d["project"], *new]
        subprocess.Popen(new, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.quit = True   # the new thread is what you'll look at


if __name__ == "__main__":
    Details(sys.argv[1] if len(sys.argv) > 1 else "").run()
