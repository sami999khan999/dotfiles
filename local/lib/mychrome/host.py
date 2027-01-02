#!/usr/bin/env python3
"""host.py — my-chrome: the agents' way into your Chrome, and what stands in it.

Chrome starts this (its native-messaging host, sami.my_chrome) when the extension (local/lib/chrome, agents.js) connects, and it lives
as long as that does: nothing runs while Chrome is closed. Agents reach it through client.py, over
$XDG_RUNTIME_DIR/my-chrome/sock, one connection = one session with a tab group of its own.

Everything an agent asks passes here: the site must be allowed (asked in a popup: once, this session, always, no), a
risky step is asked about each time (rules.py), blocked sites and password / code / card fields are refused, and each
step is written to ~/.local/state/my-chrome/<day>.jsonl (typed text only as its length). The extension checks again
that the site and the element are the approved ones as it acts. Stop (in Chrome) ends every session.

This guards against mistakes and against pages that try to steer an agent. It's no wall against a program that
already runs as you.
"""
import base64
import itertools
import json
import mimetypes
import os
import queue
import re
import select
import socket
import struct
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path[:0] = [HERE, os.path.join(HERE, "..", "agentmux")]
import browserslim as slim
import rules

slim.LIMIT = 12000                       # characters of a page in one answer, ~3k tokens
HOME = os.path.expanduser("~")
RUN = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}", "my-chrome")
STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or f"{HOME}/.local/state", "my-chrome")
SITES = os.path.join(os.environ.get("XDG_CONFIG_HOME") or f"{HOME}/.config", "my-chrome", "sites.json")
OFF = os.path.join(os.path.dirname(SITES), "off")      # there: `my-chrome off`, nothing is done for any agent
POPUP = os.path.join(HERE, "..", "panels", "mychromegui.py")
PIECE, MOST = 699_999, 200 << 20        # of a file in one message (a multiple of 3, for base64); of an upload
ASK_S, QUIET_S, KEEP_DAYS = 120, 600, 30  # to answer; not asked again after a no; the log
REPEAT_S = 600                           # "the same for 10 minutes"


class Refused(Exception):
    """Not done, and why: the agent reads it."""


# ---- the extension ------------------------------------------------------------------------------------------
class Extension:
    def __init__(self, on_event):
        self.waiting, self.ids, self.lock, self.on_event = {}, itertools.count(1), threading.Lock(), on_event

    def __call__(self, op, wait=45, **args):
        i, answer = next(self.ids), queue.Queue()
        self.waiting[i] = answer
        data = json.dumps({"id": i, "op": op, **args}).encode()
        try:
            with self.lock:
                sys.stdout.buffer.write(struct.pack("<I", len(data)) + data)
                sys.stdout.buffer.flush()
            m = answer.get(timeout=wait)
        except queue.Empty:
            raise Refused("Chrome didn't answer") from None
        finally:
            self.waiting.pop(i, None)
        if "error" in m:
            raise Refused(m["error"])
        return m.get("result")

    def read(self):
        """Until Chrome closes the port."""
        stdin = sys.stdin.buffer
        while len(size := stdin.read(4)) == 4:
            m = json.loads(stdin.read(struct.unpack("<I", size)[0]))
            if "event" in m:
                self.on_event(m)
            elif m.get("id") in self.waiting:
                self.waiting[m["id"]].put(m)


# ---- your answers -------------------------------------------------------------------------------------------
class Asker:
    """One popup at a time. ask() gives the answer's word, "no" when there is none."""
    def __init__(self):
        self.lock = threading.Lock()

    def ask(self, session, question):
        with self.lock:
            if session.gone.is_set():
                return "no"
            try:
                p = subprocess.Popen([POPUP, json.dumps(question)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
            except OSError as e:
                raise Refused(f"the permission popup didn't open: {e}") from None
            # `panel` hands it to a waiting process, so p itself ends at once: its stdout closing is the end, and
            # closing its stdin is how it's told to go
            end, out = time.monotonic() + ASK_S, b""
            while time.monotonic() < end and not session.gone.is_set():
                if select.select([p.stdout], [], [], 0.1)[0]:
                    data = os.read(p.stdout.fileno(), 1024)
                    if not data:
                        break
                    out += data
            p.stdin.close()
            p.stdout.close()
            p.wait()
            return "no" if session.gone.is_set() else (out.decode().split() or ["no"])[-1]


def load_sites():
    try:
        with open(SITES, encoding="utf-8") as f:
            d = json.load(f)
        return {"always": list(d.get("always") or []), "blocked": list(d.get("blocked") or [])}
    except (OSError, ValueError, AttributeError):
        return {"always": [], "blocked": []}


def load_free():
    """site -> the steps (rules.GROUPS) agents may do there without asking: the user's, from the panel or a popup."""
    try:
        with open(SITES, encoding="utf-8") as f:
            free = json.load(f).get("free") or {}
        return {s: [g for g in rules.GROUPS if g in some] for s, some in free.items()}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


def save_sites(d, free=None):
    d = {"always": d["always"], "blocked": d["blocked"], "free": {s: g for s, g in (load_free() if free is None else free).items() if g}}
    os.makedirs(os.path.dirname(SITES), exist_ok=True)
    with open(SITES, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=2, ensure_ascii=False)


def set_free(site, some, on):
    free = load_free()
    free[site] = sorted({*free.get(site, []), *some} if on else {*free.get(site, [])} - {*some})
    save_sites(load_sites(), free)


def save_always(site):
    d = load_sites()
    if site not in d["always"]:
        d["always"] = sorted([*d["always"], site])
        save_sites(d)


def log(session, **what):
    if "step" in what and "asked" not in what:
        session.last = {**what, "time": time.time()}
        session.host.changed()
    try:
        os.makedirs(STATE, mode=0o700, exist_ok=True)
        with open(f"{STATE}/{time.strftime('%Y-%m-%d')}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%H:%M:%S"), "agent": session.agent, "project": session.project, **what},
                               ensure_ascii=False) + "\n")
    except OSError:
        pass


def prune():
    try:
        for f in os.scandir(STATE):
            if f.name.endswith(".jsonl") and time.time() - f.stat().st_mtime > KEEP_DAYS * 86400:
                os.unlink(f.path)
    except OSError:
        pass


# ---- a session: one agent -----------------------------------------------------------------------------------
class Session:
    ids = itertools.count(1)

    def __init__(self, host, agent, project):
        self.host, self.ext, self.agent, self.project = host, host.ext, agent, project
        self.id = f"s{next(self.ids)}"
        self.tabs, self.tab = [], None
        self.allowed = set()              # sites, for this session
        self.once = {}                    # tab -> site, while it stays there
        self.no = {}                      # what was refused -> until when it isn't asked again
        self.seen, self.pictures = {}, {}
        self.drawing = set()              # sites whose canvas may be clicked
        self.grants = {}                  # a step allowed for a while -> {id, what, site, until}
        self.last = None                  # the last step, for the panel
        self.why = ""
        self.stopped = False
        self.gone = threading.Event()     # the agent hung up, or cancelled

    # ---- permission
    def ask(self, kind, key, **question):
        if self.no.get(key, 0) > time.monotonic():
            raise Refused("The user said no to this a moment ago. Don't try again; ask them in your reply. "
                          "If they change their mind, `my-chrome ask-again` is theirs to run.")
        a = self.host.asker.ask(self, {"kind": kind, "agent": self.agent, "project": self.project, "why": self.why, **question,
                                        **({"site": rules.shown(question["site"])} if "site" in question else {})})
        log(self, asked=kind, about=question.get("site") or key, step=question.get("step"), answer=a)
        if self.gone.is_set():
            raise Refused("cancelled")
        if a == "no":
            if kind != "step":
                self.no[key] = time.monotonic() + QUIET_S
            raise Refused(f"The user didn't allow {'going on' if kind == 'resume' else question.get('what') or key}.")
        return a

    def allow(self, url, tab=None):
        """The site of url may be used, or Refused. Asks when it's new."""
        name = rules.site(url)
        if not name:
            raise Refused(f"Only http, https and extensions' pages can be used, not {str(url)[:80]}")
        mine = load_sites()
        if rules.blocked(name, **mine):
            raise Refused(f"{rules.shown(name)} is blocked for agents (passwords, banks, payments and the user's own list). "
                          "The user has to do this there themselves.")
        if self.once.get(tab) not in (None, name):
            del self.once[tab]
        if name in mine["always"] or name in self.allowed or self.once.get(tab) == name:
            return name
        a = self.ask("site", name, site=name, url=url[:300], note=rules.look_alike(name), what=rules.shown(name))
        if a == "always":
            save_always(name)
        elif a == "session":
            self.allowed.add(name)
        else:
            self.once[tab] = name
        return name

    def may_show(self, url, main):
        """For a frame inside a page: shown when its site is the page's or allowed already; never asked about."""
        name = rules.site(url)
        if name is None:
            return url.startswith("about:")
        mine = load_sites()
        return not rules.blocked(name, **mine) and (name == main or name in mine["always"] or name in self.allowed)

    # ---- the page
    def current(self, tab=None):
        tab = tab or self.tab
        if tab not in self.tabs:
            raise Refused("No tab open: use open first" if not self.tabs else f"No tab {tab}; there are {self.tabs}")
        self.tab = tab
        return tab

    def page(self, tab, links=False):
        """(site, lines) of the page as it is now, once its site is allowed."""
        info = self.ext("info", tab=tab)
        name = self.allow(info["url"], tab)
        if info["dialog"]:
            raise Refused(self.dialog(info["dialog"]))
        r = self.ext("read", tab=tab, links=links)
        frames = r["frames"]
        if not frames or rules.site(frames[0]["url"]) != name:      # it went on while being read
            return self.page(tab, links) if frames else (name, [f'"(empty page) {info["url"]}"'])
        main = frames[0]
        lines = [f'{main["prefix"]}0 page "{main["title"][:120]}" url="{main["url"][:200]}"', *main["lines"]]
        for f in frames[1:]:
            where = rules.site(f["url"]) or "in the page"
            if self.may_show(f["url"], name):
                lines += [f' {f["prefix"]}0 frame "{where}"', *(" " + w for w in f["lines"])]
            else:
                lines.append(f' "(a frame of {where}, not shown: that site isn\'t allowed)"')
        return name, lines

    @staticmethod
    def dialog(d):
        return (f'The page shows a dialog: {d["type"]} "{d["message"][:300]}". Nothing else works until it\'s answered: '
                'act {"dialog":"accept"} or {"dialog":"dismiss"}')

    def show(self, tab, find=None, start=0, links=False, changes=False):
        _, lines = self.page(tab, links)
        if find:
            hits = slim._find(lines, find)
            if not hits:
                return f'Nothing on the page has "{find}" ({len(lines)} lines).'
            found = slim._with_parents(lines, hits)
            shown, end = slim._cut(found)
            more = f"\n… cut: {len(found) - end} more lines. Use a longer find." if end < len(found) else ""
            return f'{len(hits)} of {len(lines)} lines; from:{min(hits)} reads on from the first\n' + "\n".join(shown) + more
        old, self.seen[tab] = self.seen.get(tab), lines
        if changes:
            c = slim._changes(old, lines)
            if c:
                return c.replace("take_snapshot shows", "read shows")
        start = min(max(0, int(start or 0)), len(lines))
        shown, end = slim._cut(lines, start)
        more = f'\n… cut: lines {start}-{end - 1} of {len(lines)}. read with find:"text", or from:{end}.' if end < len(lines) else ""
        return "\n".join(shown) + more

    # ---- the tools
    def call(self, tool, args):
        if os.path.exists(OFF):
            raise Refused("The user has switched the agents' use of their Chrome off. Don't go on; `my-chrome on` is theirs to run.")
        if self.stopped:
            self.ask("resume", "resume")
            self.stopped = False
        do = getattr(self, "tool_" + str(tool), None)
        if not do:
            raise Refused(f"No tool {tool}")
        try:
            return do(**args)
        except TypeError as e:
            if "argument" in str(e):
                raise Refused(re.sub(r"^\S+\(\) ", "", str(e))) from None
            raise

    def tool_open(self, url=None, go=None, tab=None, new=False, why=None):
        self.why = str(why or self.why)[:200]
        if go:
            tab = self.current(tab)
            if go not in ("back", "forward", "reload"):
                raise Refused("go is back, forward or reload")
            self.allow(self.ext("info", tab=tab)["url"], tab)
            self.ext("go", tab=tab, how=go)
        else:
            if not url:
                raise Refused("open needs a url, or go")
            if not re.match(r"[a-z][a-z0-9+.-]*:", url, re.I) or re.match(r"localhost:|[\w.-]+:\d+(/|$)", url):
                url = ("http://" if re.match(r"localhost|127\.", url) else "https://") + url
            fresh = new or not self.tabs
            # Chrome lets no extension send a tab to another one's page, only open a tab on it
            if not fresh and (to := rules.site(url) or "").startswith(rules.EXT):
                fresh = rules.site(self.ext("info", tab=self.current(tab))["url"]) != to
            name = self.allow(url, None if fresh else (tab or self.tab))
            log(self, step="open", site=name, url=url[:500])
            if fresh:
                r = self.ext("open", session=self.id, title=self.agent, url=url)
                self.tabs.append(r["tab"])
                self.tab = r["tab"]
                if self.once.get(None):
                    self.once[self.tab] = self.once.pop(None)
            else:
                self.ext("go", tab=self.current(tab), url=url)
        return self.show(self.tab)

    def tool_read(self, find=None, tab=None, links=False, **more):
        return self.show(self.current(tab), find, more.get("from") or 0, links)

    def tool_look(self, ref=None, tab=None, width=None):
        tab = self.current(tab)
        self.allow(self.ext("info", tab=tab)["url"], tab)
        if ref:
            about = self.ext("about", tab=tab, ref=ref)
            if not about or not self.may_show(about["url"], rules.site(self.ext("info", tab=tab)["url"])):
                raise Refused(f"{ref} isn't on the page any more: read it again")
        r = self.ext("look", tab=tab, ref=ref, width=min(int(width or 1024), 2000))
        self.pictures[tab] = r
        return [{"type": "image", "data": r["data"], "mimeType": "image/webp"}]

    def tool_tabs(self, close=None, ask=False):
        if close:
            self.ext("close", tab=self.current(close))
            self.drop(close)
        if ask:
            t = self.ext("front")
            if not t:
                raise Refused("The user has no web page in front in Chrome")
            name = rules.site(t["url"])
            if not name or rules.blocked(name, **load_sites()):
                raise Refused("The tab the user is on is blocked for agents")
            self.ask("tab", "their tab", site=name, url=t["url"][:300], step=t["title"][:120], what="using their tab")
            self.ext("adopt", tab=t["tab"], session=self.id, title=self.agent, url=t["url"])
            self.tabs.append(t["tab"])
            self.tab = t["tab"]
            self.once[self.tab] = name
        out = []
        for t in self.tabs:
            i = self.ext("info", tab=t)
            out.append(f'{t}{" (current)" if t == self.tab else ""} "{i["title"][:80]}" {i["url"][:120]}')
        return "\n".join(out) or "No tabs open"

    def tool_act(self, steps=None, tab=None, why=None):
        self.why = str(why or self.why)[:200]
        tab = self.current(tab)
        if isinstance(steps, dict):
            steps = [steps]
        if not isinstance(steps, list) or not steps:
            raise Refused("steps is a list like [{\"click\":\"a12\"}]")
        if tab not in self.seen:
            self.page(tab)
        for n, step in enumerate(steps, 1):
            try:
                if not isinstance(step, dict):
                    raise Refused("a step is an object like {\"click\":\"a12\"}")
                self.step(tab, step, last=n == len(steps))
            except Refused as e:
                left = f" Not done: the {len(steps) - n} after it." if n < len(steps) else ""
                done = f"Step {n} of {len(steps)} failed: {e}{left}"
                if self.stopped or self.gone.is_set() or tab not in self.tabs or n == 1:
                    raise Refused(done) from None
                try:      # the ones before it did something: say what
                    return done + "\n" + self.show(tab, changes=True)
                except Refused:
                    raise Refused(done) from None
        if tab not in self.tabs:
            return "The tab closed." + (f" Now on tab {self.tab}." if self.tab else "")
        extra = f"\n(A new tab opened: {self.tabs[-1]}. Use tab:{self.tabs[-1]})" if self.new_tab else ""
        return self.show(tab, changes=True) + extra

    def hand(self, tab, files):
        """The approved files' bytes to the extension, in pieces: Chrome takes no message over 1 MB."""
        for n, path in enumerate(files):
            try:
                with open(path, "rb") as f:
                    first = {"name": os.path.basename(path), "at": int(os.path.getmtime(path) * 1000),
                             "type": mimetypes.guess_type(path)[0] or "application/octet-stream"}
                    while (part := f.read(PIECE)) or first:
                        self.ext("hold", tab=tab, n=n, part=base64.b64encode(part).decode(), **first)
                        first = {}
            except OSError as e:
                raise Refused(f"can't read {path}: {e.strerror}") from None

    def named(self, tab, ref):
        """The ref of what a step names by its words, so a step can use what the ones before it bring up without a read
        in between. It may still be on its way. Two that fit are never guessed between; what the ref may do is checked
        after this, as for any other."""
        if not isinstance(ref, str) or not ref.strip() or re.fullmatch(r"[a-z]+\d+", ref):
            return ref
        want, end = " ".join(ref.replace('"', "'").split()).casefold(), time.monotonic() + 4
        while True:
            all_ = [m for m in (re.match(r'\s*([a-z]+\d+) (?!page |frame )\S+ "(.*?)"(?= |$)', w) for w in self.page(tab)[1]) if m]
            hits = [m for m in all_ if m[2].casefold() == want] or [m for m in all_ if want in m[2].casefold()]
            if len(hits) == 1:
                return hits[0][1]
            if hits:
                raise Refused(f'{len(hits)} are named "{ref[:80]}", use a ref: ' + ", ".join(m[0].strip()[:90] for m in hits[:6]))
            if time.monotonic() > end or self.gone.is_set():
                raise Refused(f'nothing named "{ref[:80]}" is on the page')
            time.sleep(0.15)

    new_tab = False
    STEPS = ("click", "type", "key", "select", "scroll", "hover", "drag", "wait", "upload", "dialog")

    def step(self, tab, step, last):
        self.new_tab = False
        kind = next((k for k in self.STEPS if k in step), None)
        if not kind:
            raise Refused(f"a step has one of {', '.join(self.STEPS)}")
        what, ref = step[kind], step.get("ref")
        info = self.ext("info", tab=tab)
        site = self.allow(info["url"], tab)
        if info["dialog"] and kind != "dialog":
            raise Refused(self.dialog(info["dialog"]))
        at = {"tab": tab, "site": info["url"].split("/")[2].rpartition("@")[2]}
        if kind in ("click", "hover", "scroll"):
            what = self.named(tab, what)
        ref = self.named(tab, ref)

        def target(ref):
            """What a ref names. One in a frame that isn't shown to the agent can only be a guess."""
            about = self.ext("about", tab=tab, ref=str(ref or ""))
            if not about or not self.may_show(about["url"], site):
                raise Refused(f"{ref} isn't on the page any more: read it again")
            return about

        def confirm(reason, name, how=None, about=None, more=(), open_files=True):
            """Ask when there's a reason to; what's approved is this element, on this page. With `about`, and where rules.py
            finds it safe, the user may allow the same for a while: this kind of step, on what has this name (and `more`)."""
            if not reason:
                return {}
            same = (kind, site, about["host"], about["role"], about["name"], *more) if about and rules.repeats(kind, about) else None
            if same and self.grants.get(same, {}).get("until", 0) > time.monotonic():
                return {"by": "10 minutes"}
            some = rules.groups(kind, about, reason) if about else None
            if some and some <= set(load_free().get(site, [])) and open_files:
                return {"by": "your setting"}
            free = bool(some) and "delete" not in some and open_files      # that one only in the panel, not in passing
            a = self.ask("step", name, site=site, url=info["url"][:300], step=name, reason=reason, how=how, what=name,
                         repeat=bool(same), free=sorted(some) if free else None, folder=more[-1] if kind == "upload" and same else None)
            if a == "free" and free:
                set_free(site, some, True)
            if a == "repeat" and same:
                what = f"Upload from {more[-1]} with \"{about['name'][:80]}\"" if kind == "upload" else name
                self.grants[same] = {"id": next(Session.ids), "what": what, "site": site, "until": time.monotonic() + REPEAT_S}
            return {}

        if kind in ("click", "hover"):
            xy = {}
            if isinstance(what, list):
                p = self.pictures.get(tab)
                if not p or len(what) != 2:
                    raise Refused("click [x,y] is a place in the last look: use look first")
                xy = {"x": what[0] / p["scale"] + p["x"], "y": what[1] / p["scale"] + p["y"]}
                about = self.ext("about", tab=tab, **xy)
            else:
                ref = str(what)
                about = target(ref)
            if not about:
                raise Refused(f"{what} isn't on the page any more: read it again")
            if about["disabled"]:
                raise Refused(f"{what} is disabled")
            if about["tag"] == "iframe" and not ref:
                raise Refused("that's inside a frame: use a ref from read")
            if kind == "click":
                if about["type"] == "file":
                    raise Refused("that opens a file window: use upload")
                reason, by = rules.click(about), {}
                if about["role"] == "canvas":
                    if site not in self.drawing:
                        self.ask("step", "drawing", site=site, url=info["url"][:300], step="Click in the page's drawing area", reason=reason,
                                 how="Allowed for this whole session", what="clicking there")
                        self.drawing.add(site)
                else:
                    by = confirm(reason, f'Click "{about["name"][:120] or ref or what}"', about=about)
            log(self, step=kind, site=site, on=about["name"][:80], role=about["role"], **(by if kind == "click" else {}))
            self.ext("click", **at, **xy, ref=ref if not xy else None, approved=about, hover=kind == "hover",
                     count=2 if step.get("double") else 1, button="right" if step.get("right") else "left")
        elif kind == "type":
            if ref:
                target(ref)
            log(self, step=kind, site=site, characters=len(str(what)))
            self.ext("type", **at, ref=ref, text=str(what), add=bool(step.get("add")))
            if not last:
                return
        elif kind == "key":
            about = self.ext("about", tab=tab)
            name = (about or {}).get("name") or ""
            by = confirm(rules.key(str(what), about), f"Press {what}" + (f' in "{name[:80]}"' if name else ""), about=about,
                         more=(str(what).lower(),))
            log(self, step=kind, site=site, key=str(what), **by)
            self.ext("key", **at, key=str(what), approved=about)
        elif kind == "select":
            target(ref)
            log(self, step=kind, site=site, value=str(what)[:80])
            self.ext("select", **at, ref=ref, value=what)
        elif kind == "scroll":
            by = what if isinstance(what, (int, float)) and not isinstance(what, bool) else 0
            ref = ref or (what if isinstance(what, str) else None)
            if ref:
                target(ref)
            self.ext("scroll", **at, ref=ref, by=by)
        elif kind == "drag":
            target(what), target(step.get("to"))
            log(self, step=kind, site=site)
            self.ext("drag", **at, ref=str(what), to=str(step.get("to")))
        elif kind == "wait":
            end = time.monotonic() + min(float(step.get("seconds") or 10), 30)
            while not self.ext("has", tab=tab, words=str(what)):
                if time.monotonic() > end or self.gone.is_set():
                    raise Refused(f'"{what}" didn\'t appear')
                time.sleep(0.1)
            return
        elif kind == "upload":
            files = [os.path.expanduser(str(f)) for f in (what if isinstance(what, list) else [what])]
            for f in files:
                if not os.path.isabs(f) or not os.path.isfile(f):
                    raise Refused(f"no file {f} (give its whole path)")
            files = [os.path.realpath(f) for f in files]
            if sum(map(os.path.getsize, files)) > MOST:
                raise Refused(f"more than {MOST >> 20} MB: the user has to upload that")
            about = target(ref)
            if about["disabled"]:
                raise Refused(f"{ref} is disabled")
            reason, name = "gives the site your file", "Upload " + ", ".join(f.replace(HOME, "~", 1) for f in files)
            if about["type"] != "file":      # the button that opens the file window: a click, asked about as one too
                if about["tag"] == "iframe" or about["role"] == "canvas" or about.get("field"):
                    raise Refused(f"{ref} isn't a file field or a button that opens the file window")
                also = rules.click(about)
                reason += f", with a button that {also}" if also else ""
                name += f' with "{about["name"][:80] or ref}"'
            # the same again is only for this folder's files: one yes mustn't let any file go out
            folders = {os.path.dirname(f) for f in files}
            by = confirm(reason, name, about=about if len(folders) == 1 else None, more=(min(folders, default="").replace(HOME, "~", 1),),
                         open_files=all(rules.shareable(f, mimetypes.guess_type(f)[0]) for f in files))
            log(self, step=kind, site=site, files=files, on=about["name"][:80], **by)
            self.hand(tab, files)
            self.ext("upload", **at, ref=ref, approved=about)
        elif kind == "dialog":
            d = info["dialog"]
            if not d:
                raise Refused("no dialog is open")
            yes = what in (True, "accept", "ok", "yes")
            if yes and d["type"] != "alert":
                confirm("the page asks to confirm", f'Answer OK to "{d["message"][:200]}"')
            log(self, step=kind, site=site, accept=yes)
            self.ext("dialog", tab=tab, accept=yes, text=step.get("text"))
        try:
            self.ext("settle", tab=tab, most=2500 if last else 1200)
        except Refused:
            if tab in self.tabs:
                raise

    # ---- what happens to it
    def drop(self, tab):
        if tab in self.tabs:
            self.tabs.remove(tab)
        for d in (self.seen, self.once, self.pictures):
            d.pop(tab, None)
        if self.tab == tab:
            self.tab = self.tabs[-1] if self.tabs else None

    def stop(self):
        self.stopped = True
        self.grants.clear()
        for t in list(self.tabs):
            self.drop(t)


class Host:
    def __init__(self):
        self.ext, self.asker, self.sessions = Extension(self.event), Asker(), {}
        self.news, self.count = threading.Condition(), 0      # something the panel shows changed

    def changed(self):
        with self.news:
            self.count += 1
            self.news.notify_all()

    def state(self):
        """For `my-chrome status` and the panel."""
        def page(tab):
            try:
                i = self.ext("info", tab=tab, wait=2)
                return {"tab": tab, "url": i["url"], "title": i["title"]}
            except Refused:
                return {"tab": tab, "url": "", "title": ""}
        now = time.monotonic()
        return {"version": self.ext("version"), "shortcut": self.ext("shortcut"), "sessions": [
            {"id": s.id, "agent": s.agent, "project": s.project, "tabs": len(s.tabs), "stopped": s.stopped, "current": s.tab,
             "pages": [page(t) for t in list(s.tabs)], "last": s.last, "sites": sorted(s.allowed),
             "refused": sum(t > now for t in list(s.no.values())),
             "grants": [{"id": g["id"], "what": g["what"], "site": g["site"], "left": round(g["until"] - now)}
                        for g in list(s.grants.values()) if g["until"] > now]}
            for s in list(self.sessions.values())]}

    def order(self, m):
        """What the user does in the panel or with the command. Nothing here allows anything: that's only the popup's."""
        op, sessions = m["op"], list(self.sessions.values())
        one = next((s for s in sessions if s.id == m.get("session")), None)
        if op == "stop" and "session" not in m:
            self.ext("halt")
        elif op == "stop" and one:
            one.stop()
            log(one, stopped=True)
            self.ext("release", session=one.id, wait=5)
        elif op == "ask-again":      # one session, or all: the next try asks
            for s in [one] if one else sessions:
                s.no.clear()
        elif op == "end" and one:
            for k, g in list(one.grants.items()):
                if g["id"] == m.get("grant"):
                    one.grants.pop(k, None)
        elif op == "forget":      # a site, by one session or by all
            for s in [one] if one else sessions:
                s.allowed.discard(m.get("site"))
                s.once = {t: x for t, x in s.once.items() if x != m.get("site")}
        elif op == "reveal" and any(m.get("tab") in s.tabs for s in sessions):
            self.ext("reveal", tab=m["tab"], wait=5)
        self.changed()

    def watch(self, c, gone):
        """The state to the panel, now and after each change, until it closes."""
        seen = -1
        while not gone.is_set():
            with self.news:
                self.news.wait_for(lambda: self.count != seen or gone.is_set())
                seen = self.count
            if gone.is_set():
                return
            try:
                c.sendall(json.dumps(self.state()).encode() + b"\n")
            except (OSError, Refused):
                return
            gone.wait(0.25)      # several steps at once are one picture

    def event(self, m):
        if m["event"] == "stop":
            for s in list(self.sessions.values()):
                s.stop()
                log(s, stopped=True)
        elif m["event"] == "closed":
            for s in self.sessions.values():
                s.drop(m["tab"])
        elif m["event"] == "opened" and m["session"] in self.sessions:
            s = self.sessions[m["session"]]
            s.tabs.append(m["tab"])
            s.new_tab = True
        self.changed()

    def serve(self):
        os.makedirs(RUN, mode=0o700, exist_ok=True)
        path = f"{RUN}/sock"
        while True:      # another Chrome profile's may be serving: this one takes over when it ends
            with socket.socket(socket.AF_UNIX) as other:
                try:
                    other.connect(path)
                    while other.recv(1):
                        pass
                    continue
                except OSError:
                    pass
            server = socket.socket(socket.AF_UNIX)
            try:
                if os.path.exists(path):
                    os.unlink(path)
                server.bind(path)
            except OSError:
                time.sleep(1)
                continue
            os.chmod(path, 0o600)
            server.listen(16)
            break
        while True:
            c, _ = server.accept()
            threading.Thread(target=self.client, args=(c,), daemon=True).start()

    def client(self, c):
        """One line of JSON each way: {agent, project} first, then {id, tool, args} -> {id, content, error}."""
        session, calls, gone = None, queue.Queue(), threading.Event()
        lock = threading.Lock()

        def work():
            while (m := calls.get()) is not None:
                bad = False
                try:
                    out = session.call(m.get("tool"), m.get("args") or {})
                except Refused as e:
                    bad, out = True, "The user stopped this in Chrome. Don't go on; tell them where you were." \
                        if session.stopped and "didn't allow" not in str(e) and not os.path.exists(OFF) else str(e)
                except Exception as e:
                    bad, out = True, f"my-chrome failed: {type(e).__name__}: {e}"
                self.changed()
                content = out if isinstance(out, list) else [{"type": "text", "text": out}]
                try:
                    with lock:
                        c.sendall(json.dumps({"id": m.get("id"), "content": content, "error": bad}, ensure_ascii=False).encode() + b"\n")
                except OSError:
                    return
        try:
            with c.makefile("rb") as f:
                for line in f:
                    m = json.loads(line)
                    if session is None and m.get("op"):      # the panel or the command, not an agent
                        if m["op"] == "watch":
                            threading.Thread(target=self.watch, args=(c, gone), daemon=True).start()
                            continue      # until it closes
                        try:
                            self.order(m)
                            out = self.state()
                        except Refused as e:
                            out = {"error": str(e)}
                        c.sendall(json.dumps(out).encode() + b"\n")
                        break
                    if session is None:
                        session = Session(self, str(m.get("agent") or "An agent")[:40], str(m.get("project") or "")[:80])
                        self.sessions[session.id] = session
                        threading.Thread(target=work, daemon=True).start()
                    elif m.get("cancel"):
                        session.gone.set()
                        calls.put({"id": None, "tool": None})      # clears it once the call has ended
                    else:
                        if calls.empty():
                            session.gone.clear()
                        calls.put(m)
        except (OSError, ValueError):
            pass
        finally:
            gone.set()
            self.changed()
            if session:
                session.gone.set()
                calls.put(None)
                self.sessions.pop(session.id, None)
                self.changed()
                try:
                    self.ext("release", session=session.id, wait=5)      # its tabs stay, and are yours
                except Refused:
                    pass
            c.close()


def main():
    host = Host()
    prune()
    threading.Thread(target=host.serve, daemon=True).start()
    host.ext.read()
    if any(True for _ in host.sessions):
        time.sleep(0.1)      # the agents hear it from their connection closing
    os._exit(0)


if __name__ == "__main__":
    main()
