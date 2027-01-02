#!/usr/bin/env python3
"""trial.py — how fast the agents' two browser tools are, how much they send, and whether they read a page too early.

    trial.py [browser | my-chrome] [extension] [another copy of the dotfiles]      both, of this copy, when not said;
                                       extension: only the part on another extension's pages, a few seconds

Run it before and after changing how either waits or what it sends (agents.js settle(), browsermcp.py look(),
browserslim.py), e.g. with a git worktree of the version before. It opens pages of its own on localhost whose content
comes late, never, or in part. Each line: how long, how many characters came back, and "EARLY" when what the page was
about to show isn't in it. About half a minute each; run one at a time, they'd slow each other down.

Never your Chrome: my-chrome runs in a headless one with an empty profile, no policies, and a folder of its own for
its socket and allowed sites, so no popup opens either.
"""
import hashlib
import itertools
import json
import os
import re
import shutil
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.realpath(__file__))
SERVER = os.path.expanduser("~/.local/share/browser-mcp/node_modules/.bin/chrome-devtools-mcp")


# ---- the pages ----------------------------------------------------------------------------------------------
def app(ms, first=""):
    return (f"<title>App</title><div id=r>{first}</div><script>fetch('/api?{ms}').then(() => r.innerHTML = "
            "'<h1>Loaded</h1><button>Go</button>')</script>")


def swap(n):
    rows = "".join(f"<p><a href='#x{i}'>Menu entry number {i} with words</a></p>" for i in range(40))
    return (f"<title>Swap</title><button id=b>Next</button><div id=m>{rows}</div><script>b.onclick = () => [...m.children]"
            f".slice(0, {n}).forEach((p, i) => p.innerHTML = `<a href=#y>New item ${{i}} here with words</a>`)</script>")


BUTTONS = """<title>Buttons</title><button id=now>Now</button><button id=late>Later</button><button id=net>Network</button>
<button id=chain>Chain</button><button id=none>Nothing</button><button id=nav>Navigate</button><input id=i placeholder=Words>
<p id=o>zero</p><p id=s></p><script>
let k = 0; const show = (t) => o.textContent = t, get = (ms) => fetch("/api?" + ms);
now.onclick = () => show("now " + ++k); late.onclick = () => setTimeout(() => show("later"), 150);
net.onclick = () => get(700).then(() => show("network"));
chain.onclick = () => get(400).then(() => get(400)).then(() => show("chain"));
nav.onclick = () => location = "/a1000"; i.oninput = () => setTimeout(() => s.textContent = "suggested " + i.value, 150);
</script>"""
PAGES = {
    "a300": app(300), "a1000": app(1000), "a2000": app(2000), "words": app(900, "<p>Loading…</p>"),
    "hangs": "<title>Hangs</title><script>fetch('/api?60000')</script>" + BUTTONS,
    "picture": "<title>Picture</title><div style='width:300px;height:300px;background:red'></div>",
    "buttons": BUTTONS, "swap10": swap(10), "swap24": swap(24), "swap39": swap(39),
}


def extension(tmp):
    """Another extension, as one under development is: its page, with a way on inside it, a late answer and a script's world
    of its own. -> its folder, its id"""
    path = os.path.realpath(tmp) + "/other"
    os.makedirs(path)
    for name, words in {
            "manifest.json": json.dumps({"manifest_version": 3, "name": "Other", "version": "1"}),
            "index.html": "<title>Other</title><div style='display:contents'><h1 id=h>Home</h1></div><div style='display:none'><div style='display:contents'>"
                          "Not there</div></div><button id=late>Later</button><a href='#/two'>Second</a>"
                          "<a href='more.html'>More</a><input id=i placeholder=Words><p id=o>zero</p><p id=s></p>"
                          "<div style='height:60px;overflow:auto'><div style='height:90px'></div><a href='#/deep'>Deep</a></div>"
                          "<div style='height:200px;position:relative;background:#eee'>Under the list</div><script src=app.js></script>",
            "more.html": "<title>More</title><h1>More here</h1><a href='index.html'>Return</a>",
            "app.js": "late.onclick = (e) => setTimeout(() => o.textContent = 'later ' + e.isTrusted, 150);"
                      "const show = () => h.textContent = location.hash ? 'Part ' + location.hash : 'Home'; onhashchange = show; show();"
                      "i.oninput = () => s.textContent = 'written ' + i.value;"}.items():
        with open(f"{path}/{name}", "w") as f:
            f.write(words)
    return path, folder_id(path)


def folder_id(path):
    """The id Chrome gives an extension loaded from this folder."""
    return "".join(chr(97 + int(c, 16)) for c in hashlib.sha256(path.encode()).hexdigest()[:32])


class Pages(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        path, _, ms = self.path[1:].partition("?")
        if path == "api":
            time.sleep(int(ms) / 1000)
        body = PAGES.get(path, "ok").encode()
        try:
            self.send_response(200)
            self.send_header("content-type", "text/html; charset=utf-8")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass


# ---- the two tools, by the same few verbs -------------------------------------------------------------------
class Browser:
    """The hidden browser: browsermcp.py over MCP, with the real server."""
    def __init__(self, root, tmp, _port):
        env = {**os.environ, "XDG_CACHE_HOME": tmp, "XDG_STATE_HOME": tmp, "PATH": os.path.expanduser("~/.local/share/mise/shims:") + os.environ["PATH"]}
        self.p = subprocess.Popen(
            ["/usr/bin/python3", "-I", "-S", "-B", f"{root}/local/lib/agentmux/browsermcp.py", SERVER, "--isolated", "--headless",
             "--categoryExtensions", "--executablePath", "/usr/bin/google-chrome-stable", "--no-usage-statistics", "--viewport", "1366x768"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.ids = itertools.count(1)
        self.ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "trial", "version": "1"})
        self.say({"method": "notifications/initialized"})
        self.call("list_pages")      # started before anything is timed

    def say(self, m):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", **m}).encode() + b"\n")
        self.p.stdin.flush()

    def ask(self, method, **params):
        i = next(self.ids)
        self.say({"id": i, "method": method, "params": params})
        for line in self.p.stdout:
            m = json.loads(line)
            if m.get("id") == i:
                return m.get("result") or {"content": [{"text": str(m.get("error"))}]}
        raise SystemExit("the browser's server stopped")

    def call(self, tool, **given):
        return "\n".join(p.get("text", "") for p in self.ask("tools/call", name=tool, arguments=given)["content"])

    def open(self, url):
        return self.call("navigate_page", url=url, includeSnapshot=True)

    def read(self):
        return self.call("take_snapshot")

    def click(self, *refs):
        calls = [{"tool": "click", "args": {"uid": r}} for r in refs]
        calls[-1]["args"]["includeSnapshot"] = True
        return self.call("batch", calls=calls) if len(calls) > 1 else self.call("click", **calls[0]["args"])

    def write(self, ref, words):
        return self.call("fill", uid=ref, value=words, includeSnapshot=True)

    def front(self, url):
        return False      # it has no other

    def install(self, path):
        return self.call("batch", calls=[{"tool": "install_extension", "args": {"path": path}}])

    def picture(self):
        return any(p["type"] == "image" for p in self.ask("tools/call", name="take_screenshot", arguments={})["content"])

    def close(self):
        self.p.stdin.close()
        self.p.wait(20)


class MyChrome:
    """host.py and the extension, in a Chrome of its own; spoken to as client.py does."""
    def __init__(self, root, tmp, port):
        ext = f"{root}/local/lib/chrome"
        for d in ("run", "config/my-chrome", "state", "profile/NativeMessagingHosts"):
            os.makedirs(f"{tmp}/{d}", mode=0o700)
        with open(f"{tmp}/config/my-chrome/sites.json", "w") as f:
            json.dump({"always": [f"localhost:{port}", "chrome-extension://" + folder_id(os.path.realpath(tmp) + "/other")], "blocked": []}, f)
        ext_id = folder_id(ext)
        with open(f"{tmp}/profile/NativeMessagingHosts/sami.my_chrome.json", "w") as f:
            json.dump({"name": "sami.my_chrome", "description": "trial", "path": f"{root}/local/lib/mychrome/host.py",
                       "type": "stdio", "allowed_origins": [f"chrome-extension://{ext_id}/"]}, f)
        env = {k: v for k, v in os.environ.items() if k not in ("WAYLAND_DISPLAY", "DISPLAY", "DBUS_SESSION_BUS_ADDRESS")}
        env.update(XDG_RUNTIME_DIR=f"{tmp}/run", XDG_CONFIG_HOME=f"{tmp}/config", XDG_STATE_HOME=f"{tmp}/state")
        theirs, self.to = os.pipe()
        self.out, back = os.pipe()

        def pipes():      # Chrome reads its commands from 3 and answers on 4
            a, b = os.dup(theirs), os.dup(back)
            os.dup2(a, 3)
            os.dup2(b, 4)
        self.p = subprocess.Popen(
            ["bwrap", "--dev-bind", "/", "/", "--tmpfs", "/etc/opt/chrome", "--die-with-parent", "google-chrome-stable",
             "--headless=new", f"--user-data-dir={tmp}/profile", "--remote-debugging-pipe", "--enable-unsafe-extension-debugging",
             "--extensions-on-extension-urls", "--no-first-run", "--mute-audio", "--window-size=1366,768", "about:blank"],
            env=env, preexec_fn=pipes, close_fds=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(theirs)
        os.close(back)
        self.ids, self.buf = itertools.count(1), b""
        if self.chrome("Extensions.loadUnpacked", path=ext).get("id") != ext_id:
            raise SystemExit("the extension didn't load")
        self.sock = socket.socket(socket.AF_UNIX)
        for _ in range(100):
            try:
                self.sock.connect(f"{tmp}/run/my-chrome/sock")
                break
            except OSError:
                time.sleep(0.1)
        self.lines = self.sock.makefile("rb")
        self.sock.sendall(b'{"agent":"Trial","project":"trial"}\n')

    def chrome(self, method, **params):
        i = next(self.ids)
        os.write(self.to, json.dumps({"id": i, "method": method, "params": params}).encode() + b"\0")
        while True:
            while b"\0" not in self.buf:
                data = os.read(self.out, 1 << 16)
                if not data:
                    raise SystemExit("Chrome didn't start")
                self.buf += data
            m, self.buf = self.buf.split(b"\0", 1)
            m = json.loads(m)
            if m.get("id") == i:
                return m.get("result") or m

    def call(self, tool, **given):
        self.sock.sendall(json.dumps({"id": 1, "tool": tool, "args": given}).encode() + b"\n")
        return json.loads(self.lines.readline())["content"][0].get("text", "")

    def open(self, url):
        return self.call("open", url=url)

    def read(self):
        return self.call("read")

    def click(self, *refs):
        return self.call("act", steps=[{"click": r} for r in refs])

    def write(self, ref, words):
        return self.call("act", steps=[{"type": words, "ref": ref}])

    def front(self, url):
        tab = next(t["targetId"] for t in self.chrome("Target.getTargets")["targetInfos"] if t["url"] == url)
        self.chrome("Target.activateTarget", targetId=tab)
        return True

    def install(self, path):
        return self.chrome("Extensions.loadUnpacked", path=path)["id"]

    def picture(self):
        self.sock.sendall(b'{"id":1,"tool":"look","args":{}}\n')
        return json.loads(self.lines.readline())["content"][0]["type"] == "image"

    def close(self):
        self.p.terminate()
        self.p.wait(20)


# ---- the trial ----------------------------------------------------------------------------------------------
def trial(kind, root, at, tmp, port, only):
    tool, bad, page = kind(root, tmp, port), 0, ""

    def timed(what, want, do, *args):
        nonlocal bad
        began = time.monotonic()
        got = do(*args)
        early = want not in got
        bad += early
        print(f"  {what:20}{(time.monotonic() - began) * 1000:6.0f} ms {len(got):6} characters{'   EARLY: ' + got[:300] if early else ''}", flush=True)

    def ref(name):
        return re.search(rf'(\w+) \w+ "{name}', page)[1]

    def on_extension():
        nonlocal page
        path, ext_id = extension(tmp)
        here = f"chrome-extension://{ext_id}/index.html"
        timed("install an extension", ext_id, tool.install, path)
        for where in ("behind", "in front"):
            timed(f"its page, {where}", "Home", tool.open, here)
            if where == "in front" and not tool.front(here):
                break
            page = tool.read()
            timed("click Later", "later true", tool.click, ref("Later"))
            timed("type", "written hello", tool.write, ref("Words"), "hello")
            timed("click to a part of it", "Part #/two", tool.click, ref("Second"))
            timed("click in a list, scrolled away", "Part #/deep", tool.click, ref("Deep"))
            timed("open another part", "Part #/3", tool.open, here + "#/3")
            timed("a picture", "True", lambda: str(tool.picture()))
            page = tool.read()
            timed("click to its next page", "More here", tool.click, ref("More"))
            timed("open the first again", "Home", tool.open, here)
        timed("a website after it", "Loaded", tool.open, f"{at}/a300")
        timed("and back to it", "Home", tool.open, here)

    try:
        if only:
            on_extension()
            return bad
        for name, want in (("a300", "Loaded"), ("a1000", "Loaded"), ("a2000", "Loaded"), ("words", "Loaded"),
                           ("hangs", "zero"), ("picture", "Picture")):
            timed("open " + name, want, tool.open, f"{at}/{name}")
        for name in ("buttons", "hangs"):
            tool.open(f"{at}/{name}")
            in_front = name == "buttons" and tool.front(f"{at}/{name}")
            page = tool.read()
            print(f" {name}{', the tab in front' if in_front else ''}")
            for b, want in (("Now", "now 1"), ("Later", "later"), ("Network", "network"), ("Chain", "chain"), ("Nothing", "Nothing changed")):
                timed("click " + b, want, tool.click, ref(b))
            timed("type", "suggested hello", tool.write, ref("Words"), "hello")
            for what, refs, times in (("a click", 1, 11), ("four at once", 4, 5)):
                took = []
                for _ in range(times):
                    began = time.monotonic()
                    tool.click(*[ref("Now")] * refs)
                    took.append(time.monotonic() - began)
                print(f"  {what:20}{statistics.median(took) * 1000:6.0f} ms, the median of {times}", flush=True)
            timed("click to a new page", "Loaded", tool.click, ref("Navigate"))
        for name in ("swap10", "swap24", "swap39"):
            page = tool.open(f"{at}/{name}")
            timed(name + " of 40", "New item 9 ", tool.click, ref("Next"))
        on_extension()
    finally:
        tool.close()
    return bad


def main(argv):
    kinds = {"browser": Browser, "my-chrome": MyChrome}
    only = "extension" in argv
    argv = [a for a in argv if a != "extension"]
    names = [a for a in argv if a in kinds] or list(kinds)
    root = os.path.realpath(next((a for a in argv if a not in kinds), f"{HERE}/../../.."))
    server = ThreadingHTTPServer(("127.0.0.1", 0), Pages)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    bad = 0
    for name in names:
        print(name)
        tmp = tempfile.mkdtemp(prefix="trial-")
        try:
            bad += trial(kinds[name], root, f"http://localhost:{server.server_port}", tmp, server.server_port, only)
        finally:
            for _ in range(20):      # Chrome may still be writing its profile
                shutil.rmtree(tmp, ignore_errors=True)
                if not os.path.exists(tmp):
                    break
                time.sleep(0.1)
    print("nothing read too early" if not bad else f"{bad} read too early")
    return bool(bad)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
