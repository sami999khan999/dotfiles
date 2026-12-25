# waiter.sh — sourced by local/bin/browser-mcp and local/bin/my-chrome: sets $waiter to browserwait (browserwait.c, which
# holds an MCP server's place in under 1 MB until it's used), compiled the first time and after a change; empty without
# a compiler, when the server's Python does its own waiting.
waiter="${XDG_CACHE_HOME:-$HOME/.cache}/browser-mcp/browserwait"
if [[ ! -x "$waiter" || "$HOME/.local/lib/agentmux/browserwait.c" -nt "$waiter" ]]; then
  mkdir -p "${waiter%/*}"
  # static: no libc pages of its own to relocate. Renamed into place: other threads may be starting too
  if cc -Os -s -static -o "$waiter.$$" "$HOME/.local/lib/agentmux/browserwait.c" 2>/dev/null; then
    mv -f "$waiter.$$" "$waiter"
  else
    waiter=""
  fi
fi
