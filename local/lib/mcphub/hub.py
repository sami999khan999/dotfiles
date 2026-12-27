#!/usr/bin/python3
"""hub.py — the running half of the agents' MCP hub: started by systemd on the first call (mcphub.socket), gone again when
no server it started is in use. hubwait.c, one per thread, sends it the agent's calls; it starts the server a tool
belongs to, asks it, and hands the answer back. Everything else a thread asks is answered without it (hublib.py).

A line of JSON each way. thread -> hub: {"folder": …} first, then the agent's own tools/call and cancelled messages;
hub -> thread: the answers, progress, and {"bye": true} before it hangs up (a call that crossed it is sent again).

A server is one process per thread, as when the agents started them: some keep state (a login, a page). "shared" ones
are one for all. Each stops after its idle minutes without a call, and with its thread."""
import ctypes, json, os, select, socket, sys, threading, time

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
import hublib, upstream

GRACE = float(os.environ.get("MCPHUB_GRACE", 30))   # s without any thread connected until it ends itself


def one_for_all(s):
    return s["shared"] or s["kind"] == "http"   # (an address has no process to have two of)


class Held:
    """A server that runs, or is starting: whoever asks first starts it, the others wait."""
    def __init__(self, s):
        self.s, self.lock, self.up, self.busy, self.used, self.gone = s, threading.Lock(), None, 0, time.monotonic(), False

    def due(self):
        """When it may stop; None: not by itself."""
        return None if self.busy or not self.s["idle"] else self.used + self.s["idle"] * 60


class Hub:
    def __init__(self, listener):
        self.listener, self.lock = listener, threading.Lock()
        self.threads, self.shared, self.quiet = set(), {}, time.monotonic()
        self.wake_r, self.wake_w = os.pipe()
        libc = ctypes.CDLL(None)
        self.eyes = libc.inotify_init1(os.O_CLOEXEC)
        libc.inotify_add_watch(self.eyes, os.fsencode(hublib.ROOT), 0x80)   # IN_MOVED_TO

    def wake(self):
        os.write(self.wake_w, b".")

    def run(self):
        while True:
            wait = self.tidy()
            if wait is not None and wait <= 0:
                return
            ready, *_ = select.select([self.listener, self.wake_r, self.eyes], [], [], wait)
            if self.eyes in ready:   # servers.json is another file
                os.read(self.eyes, 4096)
            if self.wake_r in ready:
                os.read(self.wake_r, 4096)
            if self.listener in ready:
                conn, _ = self.listener.accept()
                t = Thread(self, conn)
                with self.lock:
                    self.threads.add(t)
                threading.Thread(target=t.read, daemon=True).start()

    def tidy(self):
        """Stops what's idle. -> the seconds until there's something to do again; 0: nothing left to be here for."""
        now, dues, old, have = time.monotonic(), [], [], {s["id"]: s for s in hublib.servers() if s["on"]}
        with self.lock:
            for held in [self.shared, *(t.held for t in self.threads)]:
                for sid, h in list(held.items()):
                    due = h.due()
                    s = have.get(sid)
                    if not h.busy and (not s or (held is self.shared) != one_for_all(s)):   # removed, or off, in the panel
                        due = now
                    if due and due <= now:
                        h.gone = True
                        old.append(held.pop(sid))
                    elif due:
                        dues.append(due)
            idle = [t for t in self.threads if not t.held and not t.calls and now - t.used > 5]
            dues += [t.used + 5.1 for t in self.threads if not t.held and not t.calls and t not in idle]
        for h in old:
            threading.Thread(target=self.end, args=(h,), daemon=True).start()
        for t in idle:
            t.bye()
        with self.lock:
            if self.threads or self.shared:
                self.quiet = now
            else:
                dues.append(self.quiet + GRACE)
        return max(0, min(dues) - now) if dues else None

    @staticmethod
    def end(h):
        with h.lock:
            if h.up:
                h.up.stop()

    def left(self, t):
        with self.lock:
            self.threads.discard(t)
            old, t.held = list(t.held.values()), {}
            for h in old:
                h.gone = True
        for h in old:
            self.end(h)
        self.wake()


class Thread:
    """One agent's connection."""
    def __init__(self, hub, conn):
        self.hub, self.conn, self.out = hub, conn, threading.Lock()
        self.folder, self.held, self.calls, self.used = None, {}, {}, time.monotonic()

    def send(self, m):
        try:
            with self.out:
                self.conn.sendall(json.dumps(m, ensure_ascii=False, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass

    def read(self):
        try:
            with self.conn.makefile("rb") as f:
                for line in f:
                    m = json.loads(line)
                    if self.folder is None:
                        self.folder = m.get("folder") or hublib.HOME
                    elif m.get("method") == "tools/call":
                        with self.hub.lock:
                            self.calls[json.dumps(m["id"])] = None
                        threading.Thread(target=self.call, args=(m,), daemon=True).start()
                    elif m.get("method") == "notifications/cancelled":
                        self.cancel(m.get("params") or {})
        except (OSError, ValueError):
            pass
        self.hub.left(self)

    def bye(self):
        """Hang up while nothing is asked: the thread connects again when it needs to."""
        with self.hub.lock:
            if self.calls or self.held or select.select([self.conn], [], [], 0)[0]:
                return
            self.hub.threads.discard(self)
        self.send({"bye": True})
        try:
            self.conn.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def cancel(self, p):
        at = self.calls.get(json.dumps(p.get("requestId")))
        if at:
            at[0].tell("notifications/cancelled", {**p, "requestId": at[1]})

    def call(self, m):
        n, p = m["id"], m.get("params") or {}
        try:
            r = {"result": self.ask(json.dumps(n), p)}
        except upstream.Answer as e:
            r = {"error": e.error}
        except upstream.Trouble as e:   # as the tool's own failure: the model reads why, and can say so
            r = {"result": {"content": [{"type": "text", "text": f"{p.get('name', '').partition('__')[0]}: {e}"}], "isError": True}}
        except Exception as e:
            r = {"error": {"code": -32603, "message": f"mcp-hub: {type(e).__name__}: {e}"}}
        with self.hub.lock:
            self.calls.pop(json.dumps(n), None)
            self.used = time.monotonic()
        self.send({"jsonrpc": "2.0", "id": n, **r})
        self.hub.wake()

    def ask(self, key, p):
        sid, tool = hublib.names().get(p.get("name"), (None, None))
        s = sid and hublib.server(sid)
        if not s or not s["on"] or tool in s["off"]:
            raise upstream.Trouble("this tool was switched off or removed")
        meta = dict(p.get("_meta") or {})
        progress = meta.pop("progressToken", None)
        for again in (False, True):
            h = self.take(s)
            try:
                with h.lock:
                    if h.gone:
                        continue
                    fresh = h.up is None
                    if h.up is None or h.up.ended:
                        fresh, h.up = True, self.start(h)
                up = h.up
                if progress is not None:   # a token of ours: two threads may use the same one
                    ours = f"{id(self)}-{key}"
                    meta["progressToken"], up.tokens[ours] = ours, (self, progress)
                try:
                    return up.ask("tools/call", {"name": tool, "arguments": p.get("arguments") or {}, **({"_meta": meta} if meta else {})},
                                  begun=lambda i: self.calls.__setitem__(key, (up, i)))
                finally:
                    if progress is not None:
                        up.tokens.pop(ours, None)
                    if fresh and up.about != hublib.listed(sid).get("about"):   # updated since its tools were read (only then: a
                        # server whose tools depend on the project would have every thread told at each start)
                        threading.Thread(target=self.reread, args=(up,), daemon=True).start()
            finally:
                with self.hub.lock:
                    h.busy -= 1
                    h.used = time.monotonic()
        raise upstream.Trouble("it was just stopped: try again")

    def take(self, s):
        """The process for this server: this thread's, or everyone's. One started with other settings is replaced."""
        same = ("kind", "command", "env", "folder", "url", "headers", "shared")
        with self.hub.lock:
            held = self.hub.shared if one_for_all(s) else self.held
            h = held.get(s["id"])
            old = h if h and any(h.s[k] != s[k] for k in same) else None
            if old:
                old.gone = True
            if not h or old:
                h = held[s["id"]] = Held(s)
            h.s, h.busy = s, h.busy + 1
        if old:
            threading.Thread(target=self.hub.end, args=(old,), daemon=True).start()
        return h

    def start(self, h):
        tokens = {}

        def news(method, params):
            if method == "notifications/progress" and params.get("progressToken") in tokens:
                t, theirs = tokens[params["progressToken"]]
                t.send({"jsonrpc": "2.0", "method": method, "params": {**params, "progressToken": theirs}})
        up = upstream.connect(h.s, self.folder, lambda: self.reread(up), news)
        up.tokens = tokens
        return up

    @staticmethod
    def reread(up):
        try:
            hublib.keep(up.s["id"], up.tools(), up.words, up.about)
        except (upstream.Trouble, upstream.Answer):
            pass


def main():
    if os.environ.get("LISTEN_PID") == str(os.getpid()):
        listener = socket.socket(fileno=3)
    else:   # by hand, for a test
        if os.path.exists(hublib.SOCK):
            os.remove(hublib.SOCK)
        listener = socket.socket(socket.AF_UNIX)
        os.umask(0o077)
        listener.bind(hublib.SOCK)
        listener.listen(64)
    hub = Hub(listener)
    try:
        hub.run()
    finally:
        for h in [*hub.shared.values(), *(h for t in hub.threads for h in t.held.values())]:
            hub.end(h)


if __name__ == "__main__":
    main()
