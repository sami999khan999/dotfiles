"""found.py — MCP servers from elsewhere: what you paste into the panel (an address, a command, a line for `claude mcp add`,
the JSON a server's page gives), and the ones an agent already has by itself, to move them here."""
import json, os, re, shlex, subprocess, sys, tomllib, urllib.parse

import hublib

sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "agentmux"))
OURS = {"hub", "browser", "my-chrome"}   # agentmux's own: each thread has to have those for itself


def call_it(s):
    """A name for a server that came without: mcp.linear.app is Linear, @acme/server-github Github."""
    if s["kind"] == "http":
        u = urllib.parse.urlsplit(s["url"])
        parts = [p for p in (u.hostname or "").split(".") if p not in ("mcp", "www", "api", "app")]
        name = u.hostname if (u.hostname or "").replace(".", "").isdigit() or not parts else parts[-2] if len(parts) > 1 else parts[0]
    else:
        words = [w for w in s["command"][1:] if not w.startswith("-")] or s["command"][:1]
        if words[0] in ("run", "exec", "tool", "x", "dlx") and len(words) > 1:   # docker run, uv run, pnpm dlx
            words = words[-1:] if s["command"][0].endswith("docker") else words[1:]
        if words and re.fullmatch(r"(index|main|server|cli|run|dist|build|src)(\.\w+)?", os.path.basename(words[0])):   # …/notes-server/dist/index.js
            words = [next((p for p in reversed(words[0].split("/")[:-1]) if p not in ("dist", "build", "src", "bin", "")), words[0])]
        name = re.sub(r"(?<=.)@.*$|:[\w.]+$|\.\w{1,4}$", "", words[0]).rstrip("/").rpartition("/")[2] if words else ""
    name = re.sub(r"\b(mcp|server|modelcontextprotocol)\b", " ", re.sub(r"[-_.]+", " ", name or ""), flags=re.I)
    name = " ".join(name.split()) or "Server"
    return name[:1].upper() + name[1:]


def entry(name, d):
    """One server as an agent's settings write it, in any of their dialects."""
    s = {**hublib.SERVER, "name": name or ""}
    url = d.get("url") or d.get("serverUrl") or d.get("httpUrl")
    if url:
        s.update(kind="http", url=str(url), headers={k: str(v) for k, v in (d.get("headers") or d.get("http_headers") or {}).items()})
        if d.get("bearer_token_env_var") and os.environ.get(d["bearer_token_env_var"]):
            s["headers"]["Authorization"] = "Bearer " + os.environ[d["bearer_token_env_var"]]
    elif d.get("command"):
        c = d["command"]
        s.update(command=[*(c if isinstance(c, list) else [c]), *map(str, d.get("args") or [])],
                 env={k: str(v) for k, v in (d.get("env") or d.get("environment") or {}).items()}, folder=d.get("cwd") or "")
    else:
        return None
    s["name"] = s["name"][:1].upper() + s["name"][1:] or call_it(s)
    return s


def _all(d):
    """The servers in a piece of settings, however much of it was copied."""
    if not isinstance(d, dict):
        return []
    for key in ("mcpServers", "mcp_servers", "servers", "mcp"):
        if isinstance(d.get(key), dict):
            return _all(d[key])
    if one := entry("", d):
        return [one]
    return [s for k, v in d.items() if isinstance(v, dict) and (s := entry(k, v))]


def _line(words):
    """`claude mcp add …`, `codex mcp add …`, or a plain command."""
    env, head, rest, url = {}, {}, [], ""
    if words[1:3] == ["mcp", "add"] or words[1:3] == ["mcp", "add-json"]:
        json_too, words = words[2] == "add-json", words[3:]
        while words:
            w = words.pop(0)
            key, eq, value = w.partition("=")
            if w == "--":
                rest += words
                break
            if key in ("-e", "--env", "-H", "--header", "-t", "--transport", "-s", "--scope", "--url", "--bearer-token-env-var") and not (len(rest) > 1 and "://" not in rest[1]):
                value = value if eq else words.pop(0) if words else ""
                if key in ("-e", "--env"):
                    env.update([value.split("=", 1)] if "=" in value else [])
                elif key in ("-H", "--header"):
                    k, _, v = value.partition(":")
                    head[k.strip()] = v.strip()
                elif key == "--url":
                    url = value
            else:
                rest.append(w)
        name, rest = (rest[0] if rest else ""), rest[1:]
        if json_too:
            return entry(name, json.loads(rest[0]))
        return entry(name, {"url": url or rest[0], "headers": head} if url or rest and re.match(r"https?://", rest[0]) else {"command": rest, "env": env})
    while words and re.match(r"[A-Za-z_]\w*=", words[0]):
        k, _, v = words.pop(0).partition("=")
        env[k] = v
    return entry("", {"command": words, "env": env})


def parse(text):
    """What was pasted -> its servers. ValueError says what's wrong with it."""
    text = text.strip().strip("`").strip().removeprefix("$ ")
    if not text:
        raise ValueError("Paste its address, its command or its JSON")
    if re.fullmatch(r"https?://\S+", text):
        return [entry("", {"url": text})]
    if text[0] in '{"':
        body = re.sub(r",(\s*[}\]])", r"\1", re.sub(r"^\s*//.*$", "", text, flags=re.M)).rstrip(",")
        for t in (body, "{" + body + "}"):
            try:
                got = _all(json.loads(t))
                break
            except ValueError:
                got = None
        if got is None:
            raise ValueError("That JSON isn't whole: copy it again, from the first { to the last }")
    elif re.match(r"\[mcp_servers", text):
        try:
            got = _all(tomllib.loads(text))
        except tomllib.TOMLDecodeError as e:
            raise ValueError(f"That isn't right: {e}") from None
    else:
        try:
            got = [s for s in [_line(shlex.split(text.replace("\\\n", " ").replace("\n", " ")))] if s]
        except (ValueError, IndexError):
            got = []
    if not got:
        raise ValueError("There's no server in that: paste its address, its command or its JSON")
    return got


# ---- what the agents have by themselves ----------------------------------------------------------------
def _load(path, kind=json):
    try:
        with open(os.path.expanduser(path), "rb") as f:
            return kind.load(f)
    except (OSError, ValueError):
        return {}


def agents():
    """[(server, [(where, how to take it out there)])], one for each different server; how: (command, environment, folder)."""
    import lib
    out = {}

    def add(name, d, where, how, project=None):
        s = entry(name, d)
        if name in OURS or not s or d.get("enabled") is False:
            return
        s["projects"] = [project] if project else []
        out.setdefault((name, project, s["url"], tuple(s["command"])), (s, []))[1].append((where, how))
    for account in lib.accounts("claude"):
        folder = lib.account_dir("claude", account)
        d = _load("~/.claude.json" if account == "main" else f"{folder}/.claude.json")
        env = {} if account == "main" else {"CLAUDE_CONFIG_DIR": folder}
        for name, x in (d.get("mcpServers") or {}).items():
            add(name, x, "Claude Code", (["claude", "mcp", "remove", "--scope", "user", name], env, None))
        for path, p in (d.get("projects") or {}).items():
            for name, x in (p.get("mcpServers") or {}).items():
                if os.path.isdir(path):
                    add(name, x, "Claude Code", (["claude", "mcp", "remove", "--scope", "local", name], env, path), path)
    for name, x in (_load("~/.codex/config.toml", tomllib).get("mcp_servers") or {}).items():
        add(name, x, "Codex", (["codex", "mcp", "remove", name], {}, None))
    for name, x in (_load("~/.gemini/config/mcp_config.json").get("mcpServers") or {}).items():
        add(name, x, "Antigravity", (["agy", "mcp", "remove", name], {}, None))
    for name, x in (_load("~/.config/opencode/opencode.json").get("mcp") or {}).items():
        add(name, x, "opencode", (None, name, None))
    return list(out.values())


def chats():
    """{Claude account: (when, its servers, those that wait for a sign-in)}, as its newest chat had them besides the hub's: Claude
    Code notes in its log which tools a chat has. An account's connectors are said nowhere else on this PC (its settings keep
    every one that ever was). Reads whole logs: for a thread."""
    import lib, tally
    newest, out = {}, {}
    for rec in lib.read_state().get("sessions", {}).values():
        if rec.get("id") and (rec.get("harness") or "claude") == "claude":
            path = lib.conversation_file("claude", lib.rec_dir(rec), rec["id"])
            try:
                newest.setdefault(rec.get("account") or "main", []).append((os.path.getmtime(path), path))
            except OSError:
                pass
    for account, some in newest.items():
        for at, path in sorted(some, reverse=True)[:3]:   # (one just begun may not have it yet)
            offered = set()
            try:
                with open(path, "rb") as f:
                    for line in f:
                        if b'"deferred_tools_delta"' in line:
                            a = json.loads(line).get("attachment")
                            if isinstance(a, dict) and a.get("type") == "deferred_tools_delta":
                                offered.difference_update(a.get("removedNames") or [])
                                offered.update(n for n in a.get("addedNames") or [] if n.startswith("mcp__"))
            except (OSError, ValueError):
                continue
            if offered:
                out[account] = at, tally.has(offered), tally.has(offered, waiting=True)
                break
    return out


def take_out(places):
    """Once it's here: out of the agents' own settings, or its tools would be there twice. -> where that failed"""
    bad = []
    for where, (command, env, folder) in places:
        try:
            if command:
                subprocess.run(command, env={**os.environ, **env}, cwd=folder, check=True, capture_output=True, timeout=30)
            else:
                path = os.path.expanduser("~/.config/opencode/opencode.json")
                with open(path) as f:
                    d = json.load(f)
                d["mcp"].pop(env, None)
                with open(path, "w") as f:
                    json.dump(d, f, indent=2)
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            bad.append(where)
    return bad
