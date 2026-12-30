"""browsermcp.py — stands in for the agents' browser server until a thread really uses a browser.

    python3 -I -S browsermcp.py [--waiter <browserwait> <fd>] <server> [args…]      (local/bin/browser-mcp)

chrome-devtools-mcp is ~90 MB of Node in every agent thread, and most threads never open a page. This
(~5 MB) speaks MCP to the agent instead: it answers the start-up questions (initialize, tools/list) with
the server's own answers, kept in ~/.cache/browser-mcp, and starts the server on the first browser call.
After IDLE_MIN minutes without a call it stops the server and its Chrome; the next call starts a new one
(a fresh browser: the pages that were open are gone). The Browser panel changes that, and whether its window shows
(CONFIG, read as a server starts); BROWSER_MCP_IDLE_MIN (0 = never) and BROWSER_MCP_SHOW=1 do for one agent.

While no server runs it isn't this that waits but browserwait.c (a fraction of a MB), each becoming the other
with exec; without a compiler this does the waiting too.

The answers are kept per server version, arguments and protocol version; with none kept yet, the server
is started once and its answers are recorded.

It also saves the agent tokens (browserslim.py, loaded with the first server): a shorter tool list, with the
rarely used tools behind `tool_help` + `batch` (several calls in one), and page snapshots without the padding,
cut at a length, with `find` and `from` to get at the rest.

And it waits where the server doesn't: the first look at a page after an action comes once what the action asked the
network for is there (look()), with the server's own list of requests.

Each step is noted for the Browser panel's Activity (browserlog.py).

Only the few modules needed: each one is memory per thread.
"""
import binascii
import json
import os
import select
import signal
import sys
import time

IDLE_MIN = 30
UNUSED_S = 10      # a server started only to record its answers goes after this
SETTLE_S = 2.5     # the longest a snapshot waits for the page's requests (some never end)
STOP_S = 8         # what it gets to close Chrome and delete the profile, before SIGTERM and then SIGKILL
HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "browser-mcp", "settings.json")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "browser-mcp")


def send(fd, line):
    view = memoryview(line + b"\n")
    while view:
        view = view[os.write(fd, view):]


def pack(message):
    return json.dumps(message, separators=(",", ":"), ensure_ascii=False).encode()


def package_stamp(server):
    """What changes when another version is installed (the package.json above the server's script) or
    browserslim.py, which shortens the tool list, is edited."""
    slim = os.stat(os.path.join(HERE, "browserslim.py")).st_mtime_ns
    folder = os.path.dirname(os.path.realpath(server))
    while folder != "/":
        try:
            st = os.stat(folder + "/package.json")
            return f"{folder} {st.st_mtime_ns} {st.st_size} {slim}"
        except OSError:
            folder = os.path.dirname(folder)
    return server


def slim():
    """browserslim, imported when first needed (-I leaves this folder off the path)."""
    if HERE not in sys.path:
        sys.path.append(HERE)
    import browserslim
    return browserslim


def settings():
    """(seconds without a call until it stops, 0 = never; whether its window shows)."""
    idle, show = IDLE_MIN, False
    try:
        with open(CONFIG, encoding="utf-8") as f:
            d = json.load(f)
        idle, show = float(d.get("idle", IDLE_MIN)), bool(d.get("show"))
    except (OSError, ValueError, TypeError, AttributeError):
        pass
    try:
        idle = float(os.environ["BROWSER_MCP_IDLE_MIN"])
    except (KeyError, ValueError):
        pass
    return idle * 60, show


class Proxy:
    def __init__(self, argv):
        self.argv, self.idle = argv, IDLE_MIN * 60
        self.stamp = "\0".join([package_stamp(argv[0]), *argv[1:]])
        self.protocol = ""
        self.hello = self.hello_id = None      # the agent's initialize, said again to every server started
        self.hello_answered = False
        self.initialized = None                # its "initialized" notification, the same
        self.pid = self.to = self.out = None   # the server: process, its stdin, its stdout
        self.buf = bytearray()
        self.ready = False                     # it has answered initialize
        self.queue = []                        # (id, line) waiting for that
        self.pending = {}                      # request id -> (method, tool, its own options), not answered yet
        self.given = {}                        # request id -> the arguments of that call, for the log
        self.log = None                        # browserlog's, one per server
        self.batches = {}                      # id of the call that is running -> its batch
        self.waits = {}                        # id of a question of ours -> the look that waits for its answer
        self.later = []                        # (when, look): to ask again then
        self.count = 0
        self.used = False                      # a browser call was made (not just a recording)
        self.last = 0.0

    # ---- the kept answers ----------------------------------------------------------------------
    def cache_path(self, method):
        """browserwait.c's kept() makes the same name: keep them the same."""
        key = f"{self.stamp}\0{self.protocol}".encode()
        return f"{CACHE}/{binascii.crc32(key):08x}.{method.split('/')[0]}"

    def cached(self, method):
        """Read when asked, not kept in memory: the tool list is long."""
        try:
            with open(self.cache_path(method), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def record(self, method, result):
        path = self.cache_path(method)
        try:
            os.makedirs(CACHE, exist_ok=True)
            with open(f"{path}.{os.getpid()}", "wb") as f:
                f.write(pack(result))
            os.replace(f"{path}.{os.getpid()}", path)
        except OSError:
            pass      # only a slower start next time

    # ---- the server ----------------------------------------------------------------------------
    def start(self):
        slim().reset()
        child_in, self.to = os.pipe()
        self.out, child_out = os.pipe()
        self.idle, show = settings()
        # not left out in local/bin/browser-mcp: the arguments are part of the kept answers' name
        argv = [a for a in self.argv if not (show and a == "--headless")]
        try:
            self.pid = os.posix_spawn(argv[0], argv, os.environ,
                                      file_actions=[(os.POSIX_SPAWN_DUP2, child_in, 0),
                                                    (os.POSIX_SPAWN_DUP2, child_out, 1)],
                                      setsigdef=[signal.SIGPIPE])      # Python ignores it, Node shouldn't
        finally:
            os.close(child_in)
            os.close(child_out)
        self.ready = self.used = False
        self.log = None      # a new browser: no page open
        self.last = time.monotonic()
        self.buf.clear()
        if self.hello:
            self.write(self.hello)

    def write(self, line):
        try:
            send(self.to, line)
        except BrokenPipeError:
            pass      # it died: its stdout closes too, and lost() answers for it

    def stop(self):
        """Its stdin closing is how it's told to go (it closes Chrome and deletes the profile)."""
        if self.pid is None:
            return
        os.close(self.to)
        os.close(self.out)
        for sig in (None, signal.SIGTERM, signal.SIGKILL):
            if sig:
                os.kill(self.pid, sig)
            end = time.monotonic() + STOP_S
            while time.monotonic() < end:
                if os.waitpid(self.pid, os.WNOHANG)[0]:
                    self.pid = self.to = self.out = None
                    self.ready = False
                    return
                time.sleep(0.05)
        self.pid = self.to = self.out = None
        self.ready = False

    def lost(self):
        """It ended by itself: say so to whoever waits, and let the next call start a new one."""
        self.stop()
        waiting = [self.batches[i]["id"] if i in self.batches else i for i in self.pending]
        self.pending, self.given, self.batches, self.queue, self.waits, self.later = {}, {}, {}, [], {}, []
        if self.hello_id is not None and not self.hello_answered:
            waiting.append(self.hello_id)
        for i in waiting:
            self.reply(i, error={"code": -32000, "message": "The browser server stopped; "
                                                            "call again to start a new browser."})

    # ---- messages ------------------------------------------------------------------------------
    def reply(self, i, result=None, error=None):
        send(1, pack({"jsonrpc": "2.0", "id": i, **({"error": error} if error else {"result": result})}))

    def from_agent(self, line):
        try:
            m = json.loads(line)
        except ValueError:
            return
        if not isinstance(m, dict):
            return
        method, i = m.get("method"), m.get("id")
        if method == "initialize":
            self.hello, self.hello_id = line, i
            self.protocol = str((m.get("params") or {}).get("protocolVersion", ""))
            known = self.cached(method)
            self.hello_answered = known is not None
            if known is not None:
                self.reply(i, known)
            else:
                self.start()
        elif method == "notifications/initialized":
            self.initialized = line
            if self.ready:
                self.write(line)
        elif i is None or method is None:      # a notification, or the answer to the server's question
            if method == "notifications/cancelled":
                gone = (m.get("params") or {}).get("requestId")
                for i, batch in list(self.batches.items()):
                    if batch["id"] == gone:      # the server knows it by the call that is running
                        del self.batches[i]
                        m["params"]["requestId"] = gone = i
                        line = pack(m)
                self.pending.pop(gone, None)
                self.given.pop(gone, None)
                self.queue = [q for q in self.queue if q[0] != gone]
            if self.ready:
                self.write(line)
        elif method == "ping":
            self.reply(i, {})
        elif method == "server/discover" or not self.hello:
            # newer agents ask this before initialize, to see if a server speaks the next protocol. As the server says it;
            # and nothing starts one before initialize: never greeted, it kept every browser call waiting for good
            self.reply(i, error={"code": -32601, "message": "Method not found"})
        else:
            known = None
            if method == "tools/list" and not (m.get("params") or {}).get("cursor"):
                known = self.cached(method)
            elif method.startswith(("resources/", "prompts/")):
                able = (self.cached("initialize") or {}).get("capabilities")
                if able is not None and method.split("/")[0] not in able:
                    return self.reply(i, error={"code": -32601, "message": "Method not found"})
            if known is not None:
                return self.reply(i, known)
            if method == "tools/call":
                params = m.get("params") or {}
                name, given = params.get("name"), params.get("arguments") or {}
                if name == "tool_help":
                    return self.reply(i, slim().help(self.cached("all") or [], given))
                if name == "batch":
                    calls = slim().batch_calls(given)
                    if isinstance(calls, str):
                        return self.reply(i, slim().text(calls, error=True))
                    return self.step({"id": i, "calls": calls, "done": 0, "content": []})
                both = slim().both(name, given)
                if both:
                    return self.step({"id": i, "calls": both, "done": 0, "content": []})
                return self.call(i, name, given, m)
            self.ask(i, line, (method, None, None))

    def call(self, i, name, given, m):
        given, own = slim().own_options(name, given)
        m["params"] = {**m["params"], "arguments": given}
        self.given[i] = given
        if name in slim().LOOKS and own["page"] in slim().Page.acted and self.ready:
            self.pending[i] = ("tools/call", name, own)
            slim().Page.acted.discard(own["page"])
            return self.look({"id": i, "line": pack(m), "page": own["page"], "end": time.monotonic() + SETTLE_S})
        self.ask(i, pack(m), ("tools/call", name, own))

    # a look at the page: its requests are asked for until none is left, then the page gets a moment to show them
    # (the server's own wait, after a script that does nothing), then once more, as an answer may ask for more
    def look(self, look, tool="list_network_requests", **given):
        given = given or {"resourceTypes": ["fetch", "xhr", "script"]}
        self.count += 1
        i = f"browsermcp-look-{self.count}"
        self.waits[i] = look
        self.last = time.monotonic()
        self.write(pack({"jsonrpc": "2.0", "id": i, "method": "tools/call",
                         "params": {"name": tool, "arguments": {**given, "pageId": look["page"]}}}))

    def looked(self, look, m):
        if look["id"] not in self.pending:      # cancelled
            return
        if look.pop("shown", False):
            look["came"] = False
            return self.look(look)
        left = slim().pending(m.get("result"), look["page"])
        if left and time.monotonic() < look["end"]:
            look["came"] = True
            self.later.append((time.monotonic() + 0.05, look))
        elif left == set() and look.get("came"):
            look["shown"] = True
            self.look(look, "evaluate_script", function="() => 0")
        else:
            slim().Page.hung |= left or set()
            self.write(look["line"])

    def ask(self, i, line, what):
        if self.pid is None:
            self.start()
        self.used = self.used or what[0] != "tools/list"
        self.pending[i] = what
        self.last = time.monotonic()
        if self.ready:
            self.write(line)
        else:
            self.queue.append((i, line))

    def step(self, batch):
        """The batch's next call, under an id of ours."""
        self.count += 1
        i = f"browsermcp-{self.count}"
        name, given, _ = batch["calls"][batch["done"]]
        self.batches[i] = batch
        if self.pid is None:      # before the options: a new server starts with no page remembered
            self.start()
        self.call(i, name, given, {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": name}})

    def stepped(self, batch, m):
        if slim().batch_add(batch, m):
            self.step(batch)
        else:
            self.reply(batch["id"], slim().batch_result(batch))

    def from_server(self, line):
        try:
            m = json.loads(line)
        except ValueError:
            return
        self.last = time.monotonic()
        if "method" not in m and not self.ready and m.get("id") == self.hello_id:
            self.ready = True
            if "result" in m:
                self.record("initialize", m["result"])
            if not self.hello_answered:
                self.hello_answered = True
                send(1, line)
            if self.initialized:
                self.write(self.initialized)
            queue, self.queue = self.queue, []
            for _, waiting in queue:
                self.write(waiting)
            return
        if "method" not in m and str(m.get("id")).startswith("browsermcp-look-"):
            look = self.waits.pop(m["id"], None)
            return self.looked(look, m) if look else None
        if "method" not in m:
            method, tool, own = self.pending.pop(m.get("id"), (None, None, None))
            if method == "tools/list" and "result" in m and not m["result"].get("nextCursor"):
                self.record("all", m["result"]["tools"])
                m["result"]["tools"] = slim().tools(m["result"]["tools"])
                self.record(method, m["result"])
                line = pack(m)
            elif method == "tools/call" and "result" in m:
                if slim().shorten(m["result"], tool, own or {}):
                    line = pack(m)
                if tool in slim().ACTS:
                    slim().Page.acted.add(slim().Page.used if tool == "new_page" else own["page"])
                self.note(tool, self.given.pop(m.get("id"), {}), m["result"])
            batch = self.batches.pop(m.get("id"), None)
            if batch:
                return self.stepped(batch, m)
        send(1, line)

    def note(self, tool, given, result):
        """For the Browser panel. Whatever goes wrong here, the browser goes on."""
        try:
            if self.log is None:
                slim()
                import browserlog
                hello = json.loads(self.hello).get("params") or {}
                self.log = browserlog.Log(str((hello.get("clientInfo") or {}).get("name", "")))
            self.log.add(tool, given, result)
        except Exception:
            pass

    # ---- the loop ------------------------------------------------------------------------------
    def wait_ms(self):
        """How long to sleep: until the server's time is up, or for ever with none running."""
        if self.later:
            return max(0, int((min(when for when, _ in self.later) - time.monotonic()) * 1000) + 1)
        if self.pid is None or self.pending or not self.ready:
            return None
        limit = self.idle if self.used else UNUSED_S
        return None if not limit else max(0, int((self.last + limit - time.monotonic()) * 1000) + 1)

    def become_waiter(self, waiter, agent):
        """Nothing runs and nobody waits: be browserwait again, with what it needs to go on."""
        fd = os.memfd_create("browser-mcp", 0)
        send(fd, self.hello)
        send(fd, self.initialized or b"")
        if agent:
            os.write(fd, agent)
        os.lseek(fd, 0, os.SEEK_SET)
        os.execve(waiter, [waiter, os.path.abspath(__file__), *self.argv], {**os.environ, "BROWSER_MCP_FROM": str(fd)})

    def run(self, waiter=None, fd=None):
        agent = bytearray()
        if fd is not None:
            with open(fd, "rb") as f:
                hello, initialized, rest = f.read().split(b"\n", 2)
            if hello:
                self.hello, self.hello_answered = hello, True
                m = json.loads(hello)
                self.hello_id, self.protocol = m.get("id"), str(m["params"]["protocolVersion"])
            self.initialized = initialized or None
            self.lines(agent, rest, self.from_agent)
        while True:
            if waiter and self.pid is None and self.hello:
                self.become_waiter(waiter, agent)
            poll = select.poll()
            poll.register(0, select.POLLIN)
            if self.out is not None:
                poll.register(self.out, select.POLLIN)
            ms = self.wait_ms()
            events = poll.poll(ms)
            now = time.monotonic()
            due = [look for when, look in self.later if when <= now]
            if due:
                self.later = [(when, look) for when, look in self.later if when > now]
                for look in due:
                    self.look(look)
            elif not events and self.later:
                continue
            elif not events:
                self.stop()
                continue
            for fd, _ in events:
                if fd == 0:
                    data = os.read(0, 65536)
                    if not data:
                        return
                    self.lines(agent, data, self.from_agent)
                elif fd == self.out:
                    data = os.read(fd, 1 << 20)
                    if data:
                        self.lines(self.buf, data, self.from_server)
                    else:
                        self.lost()

    @staticmethod
    def lines(buf, data, handle):
        buf += data
        if b"\n" not in data:
            return
        *whole, rest = bytes(buf).split(b"\n")
        buf[:] = rest
        for line in whole:
            if line.strip():
                handle(line)


def main():
    argv, waiter = sys.argv[1:], ()
    if argv[0] == "--waiter":
        waiter, argv = (argv[1], int(argv[2])), argv[3:]
    proxy = Proxy(argv)
    try:
        proxy.run(*waiter)
    except (BrokenPipeError, KeyboardInterrupt):
        pass      # the agent is gone
    finally:
        proxy.stop()


if __name__ == "__main__":
    main()
