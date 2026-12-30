# agentstats.py — what a thread uses of this PC, for the card in the agentmux app (agentcard.py), and which MCP servers
# its project has. Only small files are read: its pane's cgroup (each tmux pane is one, usage.py), its hidden Chrome's, and the MCP panel's list.
#
#   read(pid, last)     {"cpu" (100 = a whole core), "memory" (bytes), "browser", "chrome" (in use by it)} and the
#                       reading to hand in the next time (CPU is what was used in between); None when it's gone
#   servers(folder)     [(id, name)] of the MCP servers a thread in that folder has through the hub
#   elsewhere(folder)   [(name, projects)] of those it keeps for other projects
#   own(harness, account, folder)   [(id, name)] of those the agent has besides, by its own settings
import json, os, re, sys, time, tomllib

import usage

sys.path.append(os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "mcphub"))
import hublib
import lib

CORES = os.cpu_count() or 1
RAM = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
_known = [None, []]   # the list's stamp, its servers
_files = {}   # a settings file -> (when it was looked at, its stamp, what it says)
OUR_OWN = {"browser", "my-chrome", "hub"}   # (agentmux puts these in every agent's: cli.install_browser)


def _kids(pid):
    out = []
    try:
        for t in os.listdir(f"/proc/{pid}/task"):
            out += usage.read(f"/proc/{pid}/task/{t}/children").split()
    except OSError:   # it just ended
        pass
    return out


def read(pid, last=None):
    path = usage.cgroup_of(pid)
    if not path:
        return None, None
    out, groups = {"cpu": 0.0, "memory": 0, "browser": False, "chrome": False}, {path}
    for p in usage.read(f"{usage.ROOT}/{path}/cgroup.procs").split():
        if usage.read(f"/proc/{p}/comm").startswith("python"):
            for a in usage.read(f"/proc/{p}/cmdline").split("\0")[1:6]:
                if a.endswith("/mychrome/client.py"):   # (browserwait stands in for it, and for the other, while unused)
                    out["chrome"] = True
                elif a.endswith("/agentmux/browsermcp.py"):   # open is its Chrome, not its server: that stays when the window is closed
                    for c in (c for server in _kids(p) for c in _kids(server) if usage.read(f"/proc/{c}/comm").strip() == "chrome"):
                        out["browser"] = True
                        own = usage.cgroup_of(c)   # (Chrome moves itself into a group of its own)
                        if own and own.endswith(f"-{c}.scope"):
                            groups.add(own)
    now, used = time.time(), {g: usage.usec(g) for g in groups}
    if last and now > last[1]:
        out["cpu"] = max(0.0, sum(u - last[0][g] for g, u in used.items() if g in last[0]) / (now - last[1]) / 10_000)
    for g in groups:   # (not the files it read: those are given back)
        out["memory"] += sum(int(l.split(" ", 1)[1]) for l in usage.read(f"{usage.ROOT}/{g}/memory.stat").splitlines() if l.startswith(("anon ", "shmem ")))
    return out, (used, now)


def _config(path):
    """A settings file of an agent's as a dict, read again once it changed (at most every 20 s: Claude Code writes its own all
    the time, 400 KB). {} when there's none; as it was while it's being written."""
    at, stamp, have = _files.get(path, (0, None, {}))
    if time.time() - at < 20:
        return have
    try:
        now = os.stat(path).st_mtime_ns
        if now != stamp:
            with open(path, "rb") as f:
                have = tomllib.load(f) if path.endswith(".toml") else json.load(f)
            stamp = now
    except FileNotFoundError:
        stamp, have = None, {}
    except (OSError, ValueError):
        pass
    _files[path] = time.time(), stamp, have if isinstance(have, dict) else {}
    return _files[path][2]


def own(harness, account, folder):
    """[(id, name)] of the MCP servers an agent has besides the hub's, by its own settings: yours and the project's."""
    if harness == "claude":   # (what a thread really has is in its log: tally.py's "has")
        mine = _config(lib.account_config("claude", account))
        found = [mine.get("mcpServers"), ((mine.get("projects") or {}).get(folder) or {}).get("mcpServers"), _config(f"{folder}/.mcp.json").get("mcpServers"),
                 {re.sub(r"[^A-Za-z0-9_-]", "_", n): {} for n in mine.get("claudeAiMcpEverConnected") or []}]
    elif harness == "codex":
        found = [_config(f"{lib.HOME}/.codex/config.toml").get("mcp_servers"), _config(f"{folder}/.codex/config.toml").get("mcp_servers")]
    elif harness == "opencode":
        found = [_config(f"{lib.HOME}/.config/opencode/opencode.json").get("mcp"), _config(f"{folder}/opencode.json").get("mcp")]
    elif harness == "agy":
        found = [_config(f"{lib.HOME}/.gemini/config/mcp_config.json").get("mcpServers")]
    else:
        found = []
    out = {}
    for some in found:
        for s, how in (some or {}).items():
            how = how if isinstance(how, dict) else {}
            if s not in OUR_OWN and how.get("enabled", True) and not how.get("disabled"):
                out[s] = named(s)
    return list(out.items())


def named(server):
    """A server's id as words: "claude_ai_Google_Drive" is Google Drive, "plugin_design_figma" Figma (design)."""
    whose, _, name = server.removeprefix("plugin_").partition("_") if server.startswith("plugin_") else ("", "", server.removeprefix("claude_ai_"))
    name = (name[:1].upper() + name[1:]).replace("_", " ").replace("-", " ")
    return f"{name} ({whose})" if whose else name


def _over(folder, projects):
    """The nearest of them that a folder is in, or None."""
    while folder not in projects:
        up = os.path.dirname(folder)
        if up == folder:
            return None
        folder = up
    return folder


def servers(folder):
    where = _where(folder)
    return [(s["id"], s["name"] or s["id"]) for s in _known[1] if not s["projects"] or where in s["projects"]]


def elsewhere(folder):
    where = _where(folder)
    return [(s["name"] or s["id"], ", ".join(os.path.basename(p) for p in s["projects"])) for s in _known[1] if s["projects"] and where not in s["projects"]]


def _where(folder):
    """The folder a thread's servers go by. As hubwait.c works it out: by the folder, else (a worktree) by its repo's."""
    try:
        stamp = os.stat(hublib.CONF).st_mtime_ns
    except OSError:
        _known[:] = None, []
        return None
    if _known[0] != stamp:
        _known[:] = stamp, [s for s in hublib.servers() if s["on"]]
    projects = {p for s in _known[1] for p in s["projects"]}
    where = _over(folder, projects) if projects else None
    if projects and not where:
        git = usage.read(os.path.join(folder, ".git")) if os.path.isfile(os.path.join(folder, ".git")) else ""
        repo, cut, _ = git.removeprefix("gitdir: ").partition("/.git/worktrees/")
        where = _over(repo, projects) if cut else None
    return where
