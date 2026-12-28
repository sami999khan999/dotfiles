# hint.py — `agentmux hint --from <agent>`: a hook on each message you send (Claude Code and Codex:
# UserPromptSubmit; agy: PreInvocation). A message that names another agent gets one line telling the agent
# how to hand it a task (agentmux spawn, a subthread); every other message gets nothing, so it costs no
# tokens. Never in a subthread (they can't hand tasks on: no loops), never on agentmux's own reports, and
# not when "subthread-hint" is off (Ctrl+Alt+S). A message that names another thread of the project by its number
# ("thread 2") lets this one read that thread, and only that one (across.py), and gets one line saying how. Apart from
# cli.py and lib.py, importing nothing until a message matches: the agent waits for it before sending. Any trouble
# prints nothing (the message goes on).
import hashlib, json, os, re, sys

AGENTS = {"claude": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy", "opencode": "opencode"}
WORDS = re.compile(r"\b(claude|codex|agy|antigravity|opencode)\b", re.I)

# "thread 2", "thread #2", "threads 2, 3 and 5" (not "subthread 2"; a bare #2 may be a pull request)
THREADS = re.compile(r"\bthreads?[ \t]*#?\d+(?:[ \t]*(?:,|&|\band\b|\bor\b)+[ \t]*#?\d+\b)*", re.I)
PASTE = re.compile(r'<pasted_content id="(\w+)"[^>\n]*>.*?</pasted_content id="\1">', re.S)   # (what you pasted, not your words)
NOT_YOURS = "[agentmux]", "<task-notification", "<cross-session-message"   # written by a program, or another agent


def line(cmd):
    return (f"agentmux: to hand a task to another agent, write a full, self-contained prompt to a file, then run "
            f"`{cmd} spawn <claude|codex|agy|opencode> <file>`. It opens as your subthread; its reply is sent to "
            f"you when done. Don't wait or poll.")


def wanted(src, prompt):
    """The message names an agent other than the one reading it (and isn't agentmux's report)."""
    if not prompt or prompt.lstrip().startswith("[agentmux]"):
        return False
    return any(AGENTS[w.lower()] != src for w in WORDS.findall(prompt))


def named(prompt):
    """The thread numbers your message names, in its order."""
    if not prompt or prompt.lstrip().startswith(NOT_YOURS):
        return []
    return list(dict.fromkeys(str(int(n)) for m in THREADS.findall(PASTE.sub("", prompt)) for n in re.findall(r"\d+", m)))


def may_read(cmd, reader, numbers, src):
    """The threads of those numbers may be read by reader (an agent of kind src) from now on: the line telling it how ("" when
    there are none). Called by the hook, and for agents without one by what sends your message (daemon.py, cli.py)."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import across
    alive = across.alive()
    found = {n: across.beside(reader, n) for n in numbers}
    found = {n: t for n, t in found.items() if t in alive and t != reader}
    if not found:
        return ""
    across.allow(reader, {t: alive[t] for t in found.values()})
    which = " and ".join(found)
    key = f" --pass {across.pass_of(reader)}" if src in ("codex", "opencode") else ""
    return (f"agentmux: the user lets you read thread {which}, another conversation in this project: "
            f"`{cmd} read {'<number>' if len(found) > 1 else which}{key}` prints its last turn (add a number for more turns, or `all`). "
            f"Only if you need it.")


def with_note(name, src, text, cmd="agentmux"):
    """Your message to an agent that has no hooks and nowhere else to be told (opencode), with that line under it when it names a
    thread; the app and the lists leave the line out again (lib.NOTED). Only for words of yours, never a subthread's task."""
    numbers = named(text) if src == "opencode" else []
    said = may_read(cmd, name, numbers, src) if numbers else ""
    return f"{text}\n\n[{said}]" if said else text


def first_call(run, pane, prompt):
    """agy calls PreInvocation before every model call of a turn: True only on the first for a new message."""
    mark = f"{run}/hint-{pane.lstrip('%')}"
    digest = hashlib.sha1(prompt.encode()).hexdigest()
    try:
        if open(mark).read() == digest:
            return False
    except OSError:
        pass
    os.makedirs(run, exist_ok=True)
    with open(mark, "w") as f:
        f.write(digest)
    return True


def main(argv):
    try:
        src = argv[argv.index("--from") + 1] if "--from" in argv else "claude"
        ns = re.sub(r"[^a-z0-9]", "", os.environ.get("AGENTMUX_NS", "").lower())
        sock, pane = os.environ.get("TMUX", "").split(",")[0], os.environ.get("TMUX_PANE", "")
        if os.path.basename(sock) != ("agents-" + ns if ns else "agents") or not pane:
            return   # not an agentmux thread
        data = json.loads(sys.stdin.read() or "{}")
        prompt = str(data.get("lastUserInput") if src == "agy" else data.get("prompt") or "")
        if src == "agy" and not first_call(f"{os.environ.get('XDG_RUNTIME_DIR', '/tmp')}/agentmux{'-' + ns if ns else ''}",
                                           pane, prompt):
            return
        task, numbers = wanted(src, prompt), named(prompt)
        if not task and not numbers:
            return
        conf = os.environ.get("AGENTMUX_CONF") or os.path.expanduser("~/.config/agentmux")
        try:
            if json.load(open(f"{conf}/settings.json")).get("options", {}).get("subthread-hint", True) is False:
                task = False
        except (OSError, ValueError):
            pass
        import subprocess
        me, _, parent = subprocess.run(["tmux", "-S", sock, "display-message", "-p", "-t", pane, "#{session_name}\t#{@parent}"],
                                       capture_output=True, text=True, timeout=2).stdout.strip("\n").partition("\t")
        if parent:
            return   # a subthread: it reports to its parent, it doesn't hand tasks on (and its tasks are an agent's words, not yours)
        cmd = (ns and os.environ.get("AGENTMUX_BIN")) or "agentmux"
        said = "\n".join(filter(None, [task and line(cmd), numbers and may_read(cmd, me, numbers, src)]))
        if not said:
            return
        if src == "agy":
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": said}}]}))
        else:
            print(said)
    except Exception:
        return
