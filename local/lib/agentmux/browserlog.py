"""browserlog.py — what agents do in their hidden browsers, a line a step, for the Browser panel's Activity: into the same
files as the steps in your own Chrome (mychrome/host.py log(): ~/.local/state/my-chrome/<day>.jsonl, 30 days).

browsermcp.py hands every answered call to Log.add(); the ones that do something are written, not the looks at a page.
Typed text only as its length, addresses without what follows a "?", a script only as that."""
import json
import os
import re
import time

import browsing

STATE = os.path.join(os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "my-chrome")   # (as host.py's)
KEEP_DAYS = 30
DOES = {"click", "drag", "evaluate_script", "fill", "fill_form", "handle_dialog", "hover", "navigate_page", "new_page", "press_key",
        "type_text", "upload_file"}
NAMES = {"claude-code": "Claude", "claude": "Claude", "codex": "Codex", "codex-mcp-client": "Codex", "opencode": "opencode",
         "antigravity": "Antigravity", "agy": "Antigravity"}      # (as mychrome/client.py's)


def hidden(given):
    """The call without the words it types."""
    size = lambda v: f"{len(str(v))} characters"
    out = {k: size(v) if k in ("value", "text") else v for k, v in given.items()}
    if isinstance(given.get("elements"), list):
        out["elements"] = [{**e, "value": size(e.get("value", ""))} for e in given["elements"] if isinstance(e, dict)]
    return out


def site(url):
    m = re.match(r"https?://(?:[^/?#@]*@)?(?:www\.)?([^/?#]+)", url or "")
    return m[1] if m else ""


class Log:
    def __init__(self, client):
        self.agent = NAMES.get(client.lower(), client or "An agent")
        self.pages, self.n = browsing.Pages(), 0      # what's open, and the names on it
        self.prune()

    def add(self, tool, given, result):
        text = "\n".join(p.get("text") or "" for p in result.get("content") or [] if isinstance(p, dict))
        self.n += 1
        before = (self.pages.at.get(browsing.BROWSER) or ["", ""])[1]
        item = {"id": self.n, "input": hidden(given) if tool in DOES else given, "result": text, "error": bool(result.get("isError"))}
        self.pages.note(item, browsing.BROWSER, tool)
        self.pages.told.clear()
        if tool not in DOES or item["error"]:
            return
        now = item["web"]["page"][1]
        url = (now if tool in ("new_page", "navigate_page") else before or now).split("?")[0].split("#")[0]
        lines = [{"at": time.strftime("%H:%M:%S"), "agent": self.agent, "project": os.path.basename(os.getcwd()), "browser": "hidden",
                  "did": re.sub("\u201c(\\d+ characters)\u201d", r"\1", f"{s['did']} {s['what']}".strip()), "site": site(url), "url": url[:500]}
                 for s in item["web"]["steps"]]
        os.makedirs(STATE, mode=0o700, exist_ok=True)
        with open(f"{STATE}/{time.strftime('%Y-%m-%d')}.jsonl", "a", encoding="utf-8") as f:
            f.write("".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lines))

    @staticmethod
    def prune():
        try:
            for f in os.scandir(STATE):
                if f.name.endswith(".jsonl") and time.time() - f.stat().st_mtime > KEEP_DAYS * 86400:
                    os.unlink(f.path)
        except OSError:
            pass
