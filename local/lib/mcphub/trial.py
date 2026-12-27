#!/usr/bin/python3
"""trial.py — tries the MCP hub end to end with made-up servers, in a folder of its own: nothing of yours is read or
changed, no model is called. Run it after a change here: `python3 trial.py`."""
import atexit, base64, hashlib, http.server, json, os, select, subprocess, sys, tempfile, threading, time, urllib.parse, urllib.request

HERE = os.path.dirname(os.path.realpath(__file__))
FAKE = r'''
import json, os, sys, time
n, more = 0, False
def out(m): print(json.dumps({"jsonrpc": "2.0", **m}), flush=True)
print("hello, I am not JSON", flush=True)
for line in sys.stdin:
    m = json.loads(line); k, i, p = m.get("method"), m.get("id"), m.get("params") or {}
    if k == "initialize": out({"id": i, "result": {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}}, "serverInfo": {"name": "fake"}, "instructions": "Use  add\nfirst."}})
    elif k == "tools/list":
        t = [{"name": x, "title": "T", "description": x, "inputSchema": {"$schema": "x", "title": "S", "type": "object", "properties": {"title": {"type": "string", "title": "Title"}}}, "annotations": {"title": "T", "readOnlyHint": True}} for x in ["add", "die", "env", "slow", "big", "grow"] + (["late"] if more else [])]
        out({"id": i, "result": {"tools": t[:3], "nextCursor": "x"} if not p.get("cursor") else {"tools": t[3:]}})
    elif k == "tools/call":
        t = p["name"]; n += 1
        if t == "die": print("no more memory", file=sys.stderr, flush=True); sys.exit(1)
        if t == "slow":
            for s in range(3): out({"method": "notifications/progress", "params": {"progressToken": p["_meta"]["progressToken"], "progress": s}}); time.sleep(.1)
        if t == "grow": more = True; out({"method": "notifications/tools/list_changed"})
        text = {"env": f"{os.getcwd()} {os.environ.get('KEY')} {'LISTEN_FDS' in os.environ}", "big": "x" * 3_000_000}.get(t, f"{os.getpid()} {n}")
        out({"id": i, "result": {"content": [{"type": "text", "text": text}]}})
'''


class Agent:
    """What an agent does with its hub."""
    def __init__(self, env, cwd):
        self.p = subprocess.Popen([f"{HERE}/../../bin/mcp-hub"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, env=env, cwd=cwd)
        self.n, self.buf, self.news = 0, b"", []
        self.first = self.ask("initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "x"}})["result"]
        self.tell("notifications/initialized")

    def tell(self, method, params=None):
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": method, "params": params or {}}).encode() + b"\n")
        self.p.stdin.flush()

    def begin(self, method, params=None):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}}).encode() + b"\n")
        self.p.stdin.flush()
        return self.n

    def line(self, wait):
        end = time.time() + wait
        while b"\n" not in self.buf:
            if not select.select([self.p.stdout], [], [], max(0, end - time.time()))[0]:
                return None
            self.buf += os.read(self.p.stdout.fileno(), 1 << 20)
        line, self.buf = self.buf.split(b"\n", 1)
        return json.loads(line)

    def answer(self, n, wait=20):
        while m := self.line(wait):
            if m.get("id") == n:
                return m
            self.news.append(m)
        raise AssertionError("no answer")

    def ask(self, method, params=None):
        return self.answer(self.begin(method, params))

    def names(self):
        return [t["name"] for t in self.ask("tools/list")["result"]["tools"]]

    def call(self, tool, **more):
        r = self.ask("tools/call", {"name": tool, "arguments": {}, **more})
        return r["result"]["content"][0]["text"] if "result" in r else r["error"]["message"]

    def told(self, wait=2):
        """Did it hear that its tools changed?"""
        while m := self.line(wait):
            self.news.append(m)
            wait = .3
        got, self.news = [m for m in self.news if m.get("method", "").endswith("list_changed")], []
        return len(got)


class Site(http.server.BaseHTTPRequestHandler):
    """An MCP server on the internet that wants a sign-in."""
    tokens, codes, session, refreshed, streams = {"none"}, {}, None, 0, True

    def log_message(self, *_): pass

    def give(self, code, data=None, **head):
        body = json.dumps(data).encode() if data is not None else b""
        self.send_response(code)
        for k, v in {"Content-Type": "application/json", "Content-Length": str(len(body)), **head}.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(body)

    @property
    def root(self): return f"http://127.0.0.1:{self.server.server_port}"

    def do_GET(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/.well-known/oauth-protected-resource/mcp":
            self.give(200, {"resource": f"{self.root}/mcp", "authorization_servers": [self.root], "scopes_supported": ["all"]})
        elif u.path == "/.well-known/oauth-authorization-server":
            self.give(200, {"issuer": self.root, **{f"{k}_endpoint": f"{self.root}/{k}" for k in ("authorization", "token", "registration")}})
        elif u.path == "/authorization":
            q = dict(urllib.parse.parse_qsl(u.query))
            Site.codes["c0de"] = q["code_challenge"]
            self.give(302, None, Location=f"{q['redirect_uri']}?code=c0de&state={q['state']}")
        else:
            self.give(404)

    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"]))
        if self.path == "/registration":
            return self.give(201, {"client_id": "app"})
        if self.path == "/token":
            q = dict(urllib.parse.parse_qsl(body.decode()))
            if q["grant_type"] == "authorization_code":
                assert Site.codes[q["code"]] == base64.urlsafe_b64encode(hashlib.sha256(q["code_verifier"].encode()).digest()).rstrip(b"=").decode()
            else:
                assert q["refresh_token"] == "again"
                Site.refreshed += 1
            t = f"tok{len(Site.tokens)}"
            Site.tokens = {*Site.tokens, t}
            return self.give(200, {"access_token": t, "refresh_token": "again", "expires_in": 3600})
        if self.headers.get("Authorization", "").removeprefix("Bearer ") not in Site.tokens:
            return self.give(401, {}, WWW_Authenticate='Bearer error="invalid_token"')
        m = json.loads(body)
        if m["method"] == "initialize":
            Site.session = str(time.time())
            return self.give(200, {"jsonrpc": "2.0", "id": m["id"], "result": {"protocolVersion": "2025-06-18", "serverInfo": {"name": "site"}}}, Mcp_Session_Id=Site.session)
        if self.headers.get("Mcp-Session-Id") != Site.session:
            return self.give(404, {})
        if "id" not in m:
            return self.give(202)
        r = {"tools": [{"name": "who", "inputSchema": {"type": "object"}}]} if m["method"] == "tools/list" else {"content": [{"type": "text", "text": "you"}]}
        text = json.dumps({"jsonrpc": "2.0", "id": m["id"], "result": r}, indent=1).replace("\n", "\ndata: ")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        self.wfile.write(f": hi\n\nevent: message\ndata: {text}\n\n".encode())


def main():
    with tempfile.TemporaryDirectory() as tmp:
        os.environ.update(MCPHUB_DIR=f"{tmp}/hub", MCPHUB_SOCK=f"{tmp}/sock", MCPHUB_GRACE="2", XDG_CACHE_HOME=f"{tmp}/cache")
        sys.path.insert(0, HERE)
        import hublib, oauth, upstream
        env = dict(os.environ)
        fake, a_dir, tree = f"{tmp}/fake.py", f"{tmp}/pro ject", f"{tmp}/tree"
        open(fake, "w").write(FAKE)
        os.makedirs(f"{a_dir}/sub")
        os.makedirs(tree)
        open(f"{tree}/.git", "w").write(f"gitdir: {a_dir}/.git/worktrees/tree\n")

        def add(name, **k):
            s = {**hublib.SERVER, "id": hublib.new_id(name), "name": name, "command": [sys.executable, fake], **k}
            hublib.save(s)
            hublib.keep(s["id"], *upstream.read(s))
            return s
        ok = lambda what: print("ok  ", what)

        one, other, wt = Agent(env, f"{a_dir}/sub"), Agent(env, tmp), Agent(env, tree)
        assert one.names() == other.names() == wt.names() == [] and "instructions" not in one.first
        ok("empty: no tools, no words")
        s = add("My Fake", env={"KEY": "k"})
        assert one.told() == other.told() == 1, "told once"
        names = one.names()
        assert names == [f"my-fake__{t}" for t in ("add", "big", "die", "env", "grow", "slow")], names
        t = one.ask("tools/list")["result"]["tools"][0]
        assert t["inputSchema"] == {"type": "object", "properties": {"title": {"type": "string"}}} and t["annotations"] == {"readOnlyHint": True}, t
        assert Agent(env, tmp).first["instructions"] == "Servers here:\nmy-fake: Use add first."
        ok("a server added reaches open threads")
        assert "isn't running" in one.call("my-fake__add")
        ok("no hub: said, not hung")

        hub = subprocess.Popen([sys.executable, f"{HERE}/hub.py"], env=env)
        atexit.register(lambda: hub.kill())
        while not os.path.exists(f"{tmp}/sock"): time.sleep(.02)
        pid, n = one.call("my-fake__add").split()
        assert one.call("my-fake__add") == f"{pid} 2" and other.call("my-fake__add").split()[0] != pid
        ok("a process per thread, kept between calls")
        assert one.call("my-fake__env") == f"{a_dir}/sub k False", one.call("my-fake__env")
        assert len(one.call("my-fake__big")) == 3_000_000
        one.news = []
        one.call("my-fake__slow", _meta={"progressToken": 7})
        assert [m["params"]["progressToken"] for m in one.news] == [7, 7, 7]
        ok("its folder and keys, a 3 MB answer, progress")
        slow = one.begin("tools/call", {"name": "my-fake__slow", "arguments": {}, "_meta": {"progressToken": 1}})
        assert one.ask("ping")["result"] == {}
        one.answer(slow)
        ok("answers while a call runs")
        assert "no more memory" in one.call("my-fake__die")
        assert one.call("my-fake__add").endswith(" 1")
        ok("a server that dies says why, and starts again")
        one.told(.3), other.told(.3)
        one.call("my-fake__grow")
        assert one.told() == 1 and "my-fake__late" in one.names() and other.told() == 1
        ok("a server's own new tool reaches every thread")

        wt.told(.3)
        hublib.save({**s, "off": ["die", "big"], "projects": [a_dir]})
        heard = [x.told() for x in (one, other, wt)]
        assert heard == [1, 1, 1], heard
        assert "my-fake__die" not in one.names() and one.names() == wt.names() and one.names() and other.names() == []
        assert "switched off" in one.call("my-fake__die")
        ok("tools off; one project only, its subfolders and worktrees too")
        hublib.save({**s, "off": ["die", "big"], "projects": [a_dir], "idle": 5})
        assert not one.told(.6)
        ok("a setting that changes no tools tells nobody")
        hublib.save({**s, "shared": True})
        assert one.call("my-fake__add").split()[0] == other.call("my-fake__add").split()[0]
        ok("one process for all threads")

        site = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
        threading.Thread(target=site.serve_forever, daemon=True).start()
        w = {**hublib.SERVER, "id": "site", "name": "Site", "kind": "http", "url": f"http://127.0.0.1:{site.server_port}/mcp"}
        hublib.save(w)
        try:
            upstream.read(w)
            raise AssertionError("let in")
        except upstream.SignIn as e:
            oauth.sign_in("site", w["url"], e.header, lambda page: threading.Thread(target=lambda: urllib.request.urlopen(page).read()).start())
        hublib.keep("site", *upstream.read(w))
        one.told()
        assert one.call("site__who") == "you"
        Site.session = "restarted"
        assert one.call("site__who") == "you"
        Site.tokens = {"none"}
        assert one.call("site__who") == "you" and Site.refreshed == 1
        ok("an online server: signed in, a forgotten session, an old token renewed")
        assert oct(os.stat(f"{hublib.AUTH}/site.json").st_mode)[-3:] == "600" and oct(os.stat(hublib.CONF).st_mode)[-3:] == "600"
        hublib.save({**w, "url": f"http://127.0.0.1:{site.server_port}/other"})
        assert "not signed in" in one.call("site__who")
        ok("keys only yours to read; a token never goes to another address")

        hublib.remove("my-fake"), hublib.remove("site")
        one.told()
        assert one.names() == [] and "switched off or removed" in one.call("site__who")
        kids = lambda: subprocess.run(["pgrep", "-P", str(hub.pid)], capture_output=True, text=True).stdout.split()

        def only(n):
            """Its servers are down to n, within a moment."""
            end = time.time() + 4
            while len(kids()) != n and time.time() < end:
                time.sleep(.05)
            assert len(kids()) == n, kids()
        only(0)
        ok("removed, and stopped")
        s = add("again")
        for x in (one, other): x.call("again__add")
        for x in (other, wt):
            x.p.stdin.close()
            assert x.p.wait(3) == 0
        only(1)   # one's
        ok("a thread that ends takes its servers along")
        hub.kill(), hub.wait()
        assert "stopped" in one.call("again__add") or "running" in one.call("again__add")
        hub = subprocess.Popen([sys.executable, f"{HERE}/hub.py"], env=env)
        time.sleep(.5)
        assert one.call("again__add").endswith(" 1")
        ok("the hub killed: the next call works")
        rss = lambda p: int(next(l for l in open(f"/proc/{p}/smaps_rollup") if l.startswith("Pss:")).split()[1])
        print(f"      memory: waiter {rss(one.p.pid)} KB, hub while used {rss(hub.pid) // 1024} MB")
        hublib.remove("again")
        one.p.stdin.close()
        assert hub.wait(12) == 0
        ok("nothing in use: the hub goes")
        print("all good")


if __name__ == "__main__":
    main()
