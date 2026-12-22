# hint.py — `agentmux hint --from <agent>`: a hook on each message you send (Claude Code and Codex:
# UserPromptSubmit; agy: PreInvocation). A message that names another agent gets one line telling the agent
# how to hand it a task (agentmux spawn, a subthread); every other message gets nothing, so it costs no
# tokens. Never in a subthread (they can't hand tasks on: no loops), never on agentmux's own reports, and
# not when "subthread-hint" is off (Ctrl+Alt+S). Apart from cli.py and lib.py, importing nothing until a
# message matches: the agent waits for it before sending. Any trouble prints nothing (the message goes on).
import hashlib, json, os, re, sys

AGENTS = {"claude": "claude", "codex": "codex", "agy": "agy", "antigravity": "agy", "opencode": "opencode"}
WORDS = re.compile(r"\b(claude|codex|agy|antigravity|opencode)\b", re.I)


def line(cmd):
    return (f"agentmux: to hand a task to another agent, write a full, self-contained prompt to a file, then run "
            f"`{cmd} spawn <claude|codex|agy|opencode> <file>`. It opens as your subthread; its reply is sent to "
            f"you when done. Don't wait or poll.")


def wanted(src, prompt):
    """The message names an agent other than the one reading it (and isn't agentmux's report)."""
    if not prompt or prompt.lstrip().startswith("[agentmux]"):
        return False
    return any(AGENTS[w.lower()] != src for w in WORDS.findall(prompt))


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
        if not wanted(src, prompt):
            return
        conf = os.environ.get("AGENTMUX_CONF") or os.path.expanduser("~/.config/agentmux")
        try:
            if json.load(open(f"{conf}/settings.json")).get("options", {}).get("subthread-hint", True) is False:
                return
        except (OSError, ValueError):
            pass
        import subprocess
        parent = subprocess.run(["tmux", "-S", sock, "display-message", "-p", "-t", pane, "#{@parent}"],
                                capture_output=True, text=True, timeout=2).stdout.strip()
        if parent:
            return   # a subthread: it reports to its parent, it doesn't hand tasks on
        cmd = (ns and os.environ.get("AGENTMUX_BIN")) or "agentmux"
        if src == "agy":
            print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": line(cmd)}}]}))
        else:
            print(line(cmd))
    except Exception:
        return
