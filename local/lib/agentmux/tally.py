"""tally.py — what a conversation used, in numbers: the calls to each MCP server and to our two browsers. The daemon
sends it with a thread's messages, for the card at the chat's top right (panels/agentcard.py). Counted from the items
already read of the agents' own files (chat.py, codexapp.py): nothing is asked of an agent.

  {"mcp": {server: calls}, "web": {"browser" | "my-chrome": calls}, "pages": how many the hidden browser had open last,
   "has"?: [the servers it has now but for our hub's and browsers] (Claude Code's, once it has noted them)}"""
import re

import browsing

# each agent its own way: mcp__x__tool (Claude Code, agy), x.tool (Codex), Hub_x__tool (opencode); behind our hub the
# server is the tool's first part
NAMES = re.compile(r"^mcp__(?:hub__)?(.+?)__|^[Hh]ub_(.+?)__|^([\w-]+)\.[\w-]+$")
SCRIPTED = re.compile(r"""\btools(?:\.|\[["'])hub(?:["']\])?(?:\.|\[["'])([\w-]+?)__\w""")   # opencode: a script that calls them


def servers(item):
    """The MCP servers a tool call went to: none, one, or those a script used."""
    name = item.get("name") or ""
    if name == "Execute":
        return SCRIPTED.findall(str((item.get("input") or {}).get("code") or "")) if isinstance(item.get("input"), dict) else []
    m = NAMES.match(name)
    return [m[1] or m[2] or m[3]] if m else []


def has(offered, waiting=False):
    """The servers of the tools a thread has. One that only offers to sign in isn't connected: those with waiting."""
    tools = {}
    for name in offered:
        server, _, tool = name[5:].partition("__")
        tools.setdefault(server, set()).add(tool)
    return sorted(s for s, t in tools.items() if s not in ("hub", browsing.BROWSER, browsing.CHROME) and bool(t - {"authenticate", "complete_authentication"}) != waiting)


class Tally:
    """One conversation's. It keeps its place: only the items new since the last time are looked at."""

    def __init__(self):
        self.begin(None)

    def begin(self, items):
        self.items, self.at, self.last, self.mcp, self.web = items, 0, None, {}, {}

    @staticmethod
    def mark(item):
        return item["kind"], item.get("name"), item.get("ts")

    def of(self, items, pages=None, offered=None):
        """pages: the conversation's browsing.Pages; offered: the MCP tools it has (chat.Reader)."""
        if items is not self.items or self.at > len(items) or self.at and self.mark(items[self.at - 1]) != self.last:
            self.begin(items)   # another conversation, or gone back to an earlier message
        for n in range(self.at, len(items)):
            i = items[n]
            if i["kind"] == "tool":
                if i.get("name") == "Execute" and i.get("result") is None:   # (opencode's comes in while it's being written)
                    break
                if i.get("web"):
                    who = i["web"]["who"]
                    self.web[who] = self.web.get(who, 0) + 1
                else:
                    for s in servers(i):
                        self.mcp[s] = self.mcp.get(s, 0) + 1
            self.at, self.last = n + 1, self.mark(i)
        return {"mcp": dict(self.mcp), "web": dict(self.web), "pages": pages.count.get(browsing.BROWSER, 0) if pages else 0,
                **({"has": has(offered)} if offered else {})}
