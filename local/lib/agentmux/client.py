"""client.py — talking to agentmuxd (daemon.py) over its socket: the app's connection, and the hook side of
an agent's question (`agentmux ask`).

The hook is Claude Code's own (PermissionRequest; PreToolUse for AskUserQuestion), so answering there is
the way Claude Code offers. When nothing can answer (no agentmuxd, no window open, the window says "in the
terminal") the hook prints nothing and the agent shows its own dialog, as it would without agentmux."""
import json, os, socket, sys, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lib

SOCK = f"{lib.RUN}/app.sock"
ASK_WAIT = 580   # s; then the agent's own dialog comes, when nobody answers
SKIPPED = "Skipped"   # a question you left unanswered: Claude Code has no empty answer
PLAN_WAIT = 86400 - 60   # a plan takes longer to read (the hook itself: cli._ask_hooks)


def connect(timeout=2):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(SOCK)
    return s


def ask(payload, wait=ASK_WAIT):
    """The window's answer to an agent's question, or None (nobody to answer: the agent's own dialog)."""
    try:
        s = connect()
        s.sendall((json.dumps({"op": "ask", **payload}) + "\n").encode())
        s.settimeout(wait)
        buf = b""
        while b"\n" not in buf:
            chunk = s.recv(65536)
            if not chunk:
                return None
            buf += chunk
        s.close()
        return json.loads(buf.split(b"\n", 1)[0]).get("answer")
    except (OSError, ValueError):
        return None


def question_file(thread):
    return f"{lib.RUN}/questions/{urllib.parse.quote(thread, safe='')}.json"


def keep_question(thread, qs):
    """What Claude Code asks, in full (None: answered): its screen shows one tab of it, its own log has it only once it's answered."""
    path = question_file(thread)
    try:
        if not qs:
            return os.remove(path)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w") as f:
            json.dump(qs, f)
    except OSError:
        pass


def kept_question(thread):
    try:
        with open(question_file(thread)) as f:
            qs = json.load(f)
        return qs if isinstance(qs, list) and qs and all(isinstance(q, dict) and isinstance(q.get("options"), list) for q in qs) else None
    except (OSError, ValueError):
        return None


def keep_plan(thread, text):
    """The same for a plan it hands in (None: answered): its own log may have it only once it's answered."""
    path = question_file(thread).removesuffix(".json") + ".plan"
    try:
        if text is None:
            return os.unlink(path)
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "w") as f:
            f.write(text)
    except OSError:
        pass


def kept_plan(thread):
    try:
        with open(question_file(thread).removesuffix(".json") + ".plan") as f:
            return f.read()
    except OSError:
        return ""


def hook_reply(event, thread):
    """What the hook prints for Claude Code's event (stdin's JSON), or "" to leave it to its own dialog."""
    name, tool = event.get("hook_event_name"), event.get("tool_name", "")
    if name == "PermissionRequest" or tool == "AskUserQuestion":   # what the notification says it waits for
        import notices
        notices.asking(thread, tool, event.get("tool_input"))
    if name == "PermissionRequest" and tool == "ExitPlanMode":
        given = event.get("tool_input") or {}
        keep_plan(thread, str(given.get("plan") or ""))
        answer = ask({"thread": thread, "kind": "plan", "tool": tool, "input": given}, PLAN_WAIT)
        if not isinstance(answer, dict):
            return ""   # (asked on its screen now: effort.plan_asked)
        keep_plan(thread, None)
        if answer.get("allow"):   # and how it goes on: in auto mode, editing by itself, or asking before each edit
            mode = answer.get("mode") if answer.get("mode") in ("auto", "acceptEdits", "default") else "default"
            if isinstance(answer.get("plan"), str) and answer["plan"].strip():   # with what you changed in it
                given = {**given, "plan": answer["plan"]}
            decision = {"behavior": "allow", "updatedInput": given,
                        "updatedPermissions": [{"type": "setMode", "mode": mode, "destination": "session"}]}
        else:   # it only stops, still planning: what you want changed comes as your own message (daemon.change_plan);
            # said here it would be a tool's error, which an agent rightly doesn't take for your words
            decision = {"behavior": "deny", "message": "Changes to the plan were asked for", "interrupt": True}
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})
    if name == "PermissionRequest" and tool != "AskUserQuestion":   # (a question: asked as one, below)
        answer = ask({"thread": thread, "kind": "permission", "tool": tool, "input": event.get("tool_input") or {}})
        if not isinstance(answer, dict):
            return ""
        decision = {"behavior": "allow"} if answer.get("allow") else \
            {"behavior": "deny", "message": answer.get("message") or "Denied in agentmux"}
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": decision}})
    if name == "PreToolUse" and tool == "AskUserQuestion":
        given = event.get("tool_input") or {}
        keep_question(thread, given.get("questions"))
        answer = ask({"thread": thread, "kind": "question", "tool": tool, "input": given})
        if not isinstance(answer, dict) or not answer.get("answers"):
            return ""   # (asked on its screen now: effort.claude_question)
        keep_question(thread, None)
        return json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                                  "updatedInput": {**given, "answers": {
                                                      q: a or SKIPPED for q, a in answer["answers"].items()}}}})
    return ""


class Conn:
    """The app's connection: send(obj), and lines() read by the caller's loop (a GLib watch in the window)."""

    def __init__(self):
        self.sock = connect()
        self.sock.settimeout(5)   # (agentmuxd stuck: the window froze with it, waiting for it to read)
        self.buf = b""

    def send(self, obj):
        try:
            self.sock.sendall((json.dumps(obj) + "\n").encode())
        except TimeoutError:   # part of it may have gone: this connection is over, lines() says so and the window makes another
            self.sock.shutdown(socket.SHUT_RDWR)
            raise

    def lines(self):
        """The whole lines that have come in (call when the socket is readable); None once it's closed."""
        chunk = self.sock.recv(1 << 20)
        if not chunk:
            return None
        self.buf += chunk
        *done, self.buf = self.buf.split(b"\n")
        out = []
        for raw in done:
            try:
                out.append(json.loads(raw))
            except ValueError:
                pass
        return out
