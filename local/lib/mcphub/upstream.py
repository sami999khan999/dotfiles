"""upstream.py — a connection to one MCP server: a program of its own (Stdio) or an address (Http). Used by hub.py for
the agents' calls and by the panel to try a server and read its tools. Threads, no libraries: `mcp`'s own costs 60 MB."""
import http.client, itertools, json, os, signal, ssl, subprocess, threading, time, traceback, urllib.parse

import hublib, oauth

VERSION = "2025-06-18"
START = 90       # s for a server to be up: npx and uvx may be fetching it
LONG = 1800      # s for one call at most; the agents give up sooner by themselves
PATHS = f"{hublib.HOME}/.local/bin:{hublib.HOME}/.local/share/mise/shims:/usr/local/bin:/usr/bin"


class Trouble(Exception):
    """Something to tell the agent or the person."""


class SignIn(Trouble):
    def __init__(self, header=""):
        super().__init__("not signed in: open the MCP panel (Super + Ctrl + X) and press Sign in")
        self.header = header


class Answer(Exception):
    """The server's own JSON-RPC error."""
    def __init__(self, error):
        super().__init__(error.get("message") or "it failed")
        self.error = error


class Up:
    """hello() once, then ask(). changed(): the server says its tools did. news(method, params): its other notifications."""
    def __init__(self, s, folder=None, changed=None, news=None):
        self.s, self.folder = s, folder if folder and os.path.isdir(folder) else hublib.HOME
        self.changed, self.news = changed, news
        self.ids, self.about, self.words = itertools.count(1), {}, ""

    def hello(self):
        r = self.ask("initialize", {"protocolVersion": VERSION, "capabilities": {"roots": {}}, "clientInfo": {"name": "mcp-hub", "version": "1"}}, START)
        self.about, self.words, self.version = r.get("serverInfo") or {}, r.get("instructions") or "", r.get("protocolVersion") or VERSION
        self.tell("notifications/initialized")
        return self

    def tools(self):
        out, cursor = [], None
        for _ in range(50):
            r = self.ask("tools/list", {"cursor": cursor} if cursor else {}, START)
            out += [t for t in r.get("tools", []) if t.get("name")]
            cursor = r.get("nextCursor")
            if not cursor:
                break
        return out

    def heard(self, m):
        """A message that isn't an answer: a question back, or news."""
        if "id" in m:
            if m["method"] == "ping":
                r = {"result": {}}
            elif m["method"] == "roots/list":
                r = {"result": {"roots": [{"uri": "file://" + urllib.parse.quote(self.folder), "name": os.path.basename(self.folder)}]}}
            else:
                r = {"error": {"code": -32601, "message": "Method not found"}}
            self.send({"jsonrpc": "2.0", "id": m["id"], **r})
        elif m["method"] == "notifications/tools/list_changed":
            if self.changed:
                threading.Thread(target=self.changed, daemon=True).start()   # (it asks: not in the thread that reads the answers)
        elif self.news:
            self.news(m["method"], m.get("params") or {})

    def tell(self, method, params=None):
        self.send({"jsonrpc": "2.0", "method": method, **({"params": params} if params else {})})


class Stdio(Up):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        s, self.waits, self.lock, self.said, self.ended = self.s, {}, threading.Lock(), [], False
        env = {**os.environ, "PATH": f"{PATHS}:{os.environ.get('PATH', '')}", **s["env"]}
        for var in ("LISTEN_FDS", "LISTEN_PID", "LISTEN_FDNAMES", "NOTIFY_SOCKET"):
            env.pop(var, None)
        folder = os.path.expanduser(s["folder"]) if s["folder"] else self.folder
        command = [os.path.expanduser(c) if c.startswith("~") else c for c in s["command"]]
        try:
            self.p = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      cwd=folder, env=env, start_new_session=True)
        except (OSError, IndexError) as e:
            raise Trouble(f"couldn't start it: {getattr(e, 'strerror', '') or e} ({' '.join(command[:1])})") from None
        threading.Thread(target=self.read, daemon=True).start()
        threading.Thread(target=self.errors, daemon=True).start()

    def errors(self):
        for line in self.p.stderr:   # the last lines: why it stopped
            self.said = [*self.said[-7:], line.decode(errors="replace").strip()[:300]]

    def read(self):
        for line in self.p.stdout:
            try:
                m = json.loads(line)
            except ValueError:   # some print a greeting
                continue
            for m in m if isinstance(m, list) else [m]:
                if not isinstance(m, dict):
                    continue
                if m.get("method"):
                    try:
                        self.heard(m)
                    except Exception:   # (its news, or a question of its own: the answers after it are still read)
                        traceback.print_exc()
                elif w := self.waits.pop(m.get("id"), None):
                    w[1] = m
                    w[0].set()
        self.ended = True
        for w in list(self.waits.values()):
            w[0].set()
        self.p.wait()   # or one that quit by itself stays in the process list

    def send(self, m):
        try:
            with self.lock:
                self.p.stdin.write(json.dumps(m, ensure_ascii=False).encode() + b"\n")
                self.p.stdin.flush()
        except (OSError, ValueError):
            self.ended = True

    def ask(self, method, params, timeout=LONG, begun=None):
        n, w = next(self.ids), [threading.Event(), None]
        self.waits[n] = w
        if begun:
            begun(n)
        if not self.ended:
            self.send({"jsonrpc": "2.0", "id": n, "method": method, "params": params})
        end = time.monotonic() + timeout
        while not w[0].wait(min(5, max(0, end - time.monotonic()))) and not self.ended and time.monotonic() < end:
            pass
        self.waits.pop(n, None)
        if w[1] is None:
            if self.ended:
                time.sleep(.1)   # (its last words)
                raise Trouble("it stopped" + (": " + " / ".join(self.said[-3:])[-400:] if self.said else ""))
            raise Trouble(f"no answer in {timeout} s")
        if "error" in w[1]:
            raise Answer(w[1]["error"])
        return w[1].get("result") or {}

    def stop(self):
        self.ended = True
        for end in (lambda: self.p.stdin.close(), lambda: os.killpg(self.p.pid, signal.SIGTERM), lambda: os.killpg(self.p.pid, signal.SIGKILL)):
            try:
                end()
            except (OSError, ValueError):
                pass
            try:
                self.p.wait(2)
                break
            except subprocess.TimeoutExpired:
                pass
        try:
            os.killpg(self.p.pid, signal.SIGKILL)   # what it left running (npx's node)
        except OSError:
            pass
        for w in list(self.waits.values()):
            w[0].set()


class Http(Up):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        u = self.u = urllib.parse.urlsplit(self.s["url"])
        if u.scheme not in ("http", "https") or not u.hostname:
            raise Trouble("its address has to start with https:// or http://")
        self.session, self.version, self.ended, self.free, self.live = None, None, False, [], set()

    def line(self):
        """A connection: the one used last, if that was a moment ago (a new one costs a TLS handshake)."""
        while self.free:
            c, at = self.free.pop()
            if time.monotonic() - at < 20:
                return c
            c.close()
        kind = http.client.HTTPSConnection if self.u.scheme == "https" else http.client.HTTPConnection
        return kind(self.u.hostname, self.u.port, timeout=30, **({"context": ssl.create_default_context()} if self.u.scheme == "https" else {}))

    def post(self, m, timeout, again=True):
        """(the connection, its response) for a message sent."""
        given = {k.lower() for k in self.s["headers"]}
        head = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream", "User-Agent": "mcp-hub", **self.s["headers"]}
        token = None if "authorization" in given else oauth.token(self.s["id"], self.s["url"])
        if token:
            head["Authorization"] = f"Bearer {token}"
        if self.session:
            head["Mcp-Session-Id"] = self.session
        if self.version:
            head["MCP-Protocol-Version"] = self.version
        c = self.line()
        self.live.add(c)
        try:
            if not c.sock:
                c.timeout = 20
                c.connect()
            c.request("POST", (self.u.path or "/") + (f"?{self.u.query}" if self.u.query else ""), json.dumps(m, ensure_ascii=False).encode(), head)
            c.sock.settimeout(timeout)
            r = c.getresponse()
        except (OSError, http.client.HTTPException) as e:
            self.drop(c)
            raise Trouble(f"couldn't reach it: {getattr(e, 'strerror', '') or e or type(e).__name__}") from None
        if r.status < 300:
            self.session = r.getheader("Mcp-Session-Id") or self.session
            return c, r
        said = r.read(2000).decode(errors="replace")
        self.drop(c)
        if r.status == 401:
            if token and again and oauth.token(self.s["id"], self.s["url"], refused=token):
                return self.post(m, timeout, False)
            raise SignIn(r.getheader("WWW-Authenticate") or "")
        if r.status == 404 and self.session and again and m.get("method") != "initialize":   # it forgot the session: a new one
            self.session = self.version = None
            self.hello()
            return self.post(m, timeout, False)
        try:
            said = json.loads(said)
            said = (said.get("error") or {}).get("message") if isinstance(said.get("error"), dict) else said.get("error_description") or said.get("error") or ""
        except (ValueError, AttributeError):
            said = "" if "<" in said else said
        raise Trouble(f"it answered {r.status}{': ' + str(said)[:200] if said else ''}" + (" (it moved: use its new address)" if r.status in (301, 302, 307, 308) else ""))

    def drop(self, c):
        self.live.discard(c)
        c.close()

    def send(self, m):
        try:
            c, r = self.post(m, 30)
            r.read()
            self.drop(c)
        except Trouble:
            pass

    def ask(self, method, params, timeout=LONG, begun=None):
        n = next(self.ids)
        if begun:
            begun(n)
        c, r = self.post({"jsonrpc": "2.0", "id": n, "method": method, "params": params}, timeout)
        try:
            for m in self.messages(r):
                if m.get("method"):
                    self.heard(m)
                elif m.get("id") == n:
                    if "error" in m:
                        raise Answer(m["error"])
                    return m.get("result") or {}
            raise Trouble("it gave no answer" if not self.ended else "it was stopped")
        except (OSError, http.client.HTTPException, AttributeError) as e:   # (AttributeError: closed by stop())
            raise Trouble("it was stopped" if self.ended else f"the connection broke: {e or type(e).__name__}") from None
        finally:
            if r.isclosed() and not self.ended:
                self.live.discard(c)
                self.free.append((c, time.monotonic()))
            else:
                self.drop(c)

    def messages(self, r):
        if "text/event-stream" not in (r.getheader("Content-Type") or ""):
            body = r.read()
            try:
                m = json.loads(body) if body.strip() else []
            except ValueError:
                raise Trouble("that address isn't an MCP server") from None
            yield from m if isinstance(m, list) else [m]
            return
        data = []
        while line := r.readline():
            line = line.decode(errors="replace").rstrip("\r\n")
            if line.startswith("data:"):
                data.append(line[5:].removeprefix(" "))
            elif not line and data:
                text, data = "\n".join(data), []
                try:
                    m = json.loads(text)
                except ValueError:
                    continue
                yield from m if isinstance(m, list) else [m]

    def stop(self):
        self.ended = True
        for c in list(self.live):   # a call still waiting ends too
            if c.sock:
                try:
                    c.sock.shutdown(2)
                except OSError:
                    pass
        for c, _at in self.free:
            c.close()
        self.free = []


def connect(s, folder=None, changed=None, news=None):
    up = (Http if s["kind"] == "http" else Stdio)(s, folder, changed, news)
    try:
        return up.hello()
    except Exception:
        up.stop()
        raise


def read(s, folder=None):
    """Start it, ask what it has, stop it: (tools, its instructions, about). For the panel."""
    up = connect(s, folder or (s["projects"] or [None])[0])
    try:
        return up.tools(), up.words, up.about
    finally:
        up.stop()
