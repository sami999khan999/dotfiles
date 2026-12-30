#!/usr/bin/env bash
# Set up the dev toolchains that don't come straight from pacman. Idempotent: safe to re-run.
# Run by `setup/install.sh --packages` after the packages are installed; can also be run on its own.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"  # the repo root; this script lives in setup/
say()   { printf '  %s\n' "$*"; }
head_() { printf '\n== %s\n' "$*"; }

head_ "rust (rustup, stable)"
if command -v rustup >/dev/null; then
  rustup default stable
  rustup component add rust-analyzer clippy rustfmt
else
  say "rustup missing - install packages first"
fi

head_ "node LTS, pnpm, bun (mise)"
if command -v mise >/dev/null; then
  mise trust --quiet "$REPO/config/mise/config.toml" 2>/dev/null || true
  mise install --yes
else
  say "mise missing - install packages first"
fi

head_ "coding agents (agentmux harnesses)"
# opencode and Codex (openai-codex) come from packages.txt. Claude Code and Antigravity (agy) have
# no package: their official installers put one self-updating binary in ~/.local/bin.
install_agent() {   # install_agent <command> <installer url>
  if command -v "$1" >/dev/null || [[ -x "$HOME/.local/bin/$1" ]]; then
    say "ok       $1"
  elif curl -fsSL "$2" | bash >/dev/null; then
    say "installed $1"
  else
    say "FAILED   $1 (network?) - re-run setup/setup-dev.sh"
  fi
}
install_agent claude https://claude.ai/install.sh
install_agent agy    https://antigravity.google/cli/install.sh
for cmd in opencode codex; do
  command -v "$cmd" >/dev/null && say "ok       $cmd" || say "$cmd missing - install packages first"
done
# the agents' browser (local/bin/browser-mcp): chrome-devtools-mcp at a pinned version, in a folder
# of its own (not npm -g: mise's node versions each have their own globals)
BROWSER_MCP_VERSION=1.13.0
bdir="$HOME/.local/share/browser-mcp"
if [[ "$(node -p "require('$bdir/node_modules/chrome-devtools-mcp/package.json').version" 2>/dev/null)" == "$BROWSER_MCP_VERSION" ]]; then
  say "ok       chrome-devtools-mcp $BROWSER_MCP_VERSION"
elif npm install --silent --no-fund --no-audit --prefix "$bdir" "chrome-devtools-mcp@$BROWSER_MCP_VERSION" >/dev/null; then
  say "installed chrome-devtools-mcp $BROWSER_MCP_VERSION"
else
  say "FAILED   chrome-devtools-mcp (network?) - re-run setup/setup-dev.sh"
fi
# what the agentmux app draws diagrams and web UI with (local/lib/panels/agentdraw.py)
"$(dirname "${BASH_SOURCE[0]}")/draw-libs.sh" || say "FAILED   drawing libraries (network?) - re-run setup/setup-dev.sh"
# Audio Cursor (npm: audio-cursor), reads the selected text aloud: `audio-cursor gui` opens it and sets its keys
if npm ls -g audio-cursor >/dev/null 2>&1; then
  say "ok       audio-cursor"
elif npm install -g --silent --no-fund --no-audit audio-cursor >/dev/null; then
  mise reshim
  say "installed audio-cursor"
else
  say "FAILED   audio-cursor (network?) - re-run setup/setup-dev.sh"
fi
# agentmux's voice (local/lib/agentmux/voice.py): Piper (speech made on this PC) and edge-tts, in a folder of its own with its own
# Python (uv's: a new system Python doesn't break it)
PIPER_VERSION=1.9.2
EDGE_TTS_VERSION=7.4.3   # Microsoft's online voices; refused by the service one day: a newer version
vdir="$HOME/.local/share/agentmux-voice"
if [[ "$("$vdir/env/bin/python" -c 'import importlib.metadata as m; print(m.version("piper-tts"), m.version("edge-tts"))' 2>/dev/null)" == "$PIPER_VERSION $EDGE_TTS_VERSION" ]]; then
  say "ok       piper-tts $PIPER_VERSION, edge-tts $EDGE_TTS_VERSION"
elif mkdir -p "$vdir" && { [[ -x "$vdir/env/bin/python" ]] || uv venv -q --clear --python 3.13 --managed-python "$vdir/env"; } \
    && uv pip install -q --python "$vdir/env/bin/python" "piper-tts==$PIPER_VERSION" "edge-tts==$EDGE_TTS_VERSION"; then
  say "installed piper-tts $PIPER_VERSION, edge-tts $EDGE_TTS_VERSION"
else
  say "FAILED   piper-tts, edge-tts (network?) - re-run setup/setup-dev.sh"
fi
# the chosen voice and the spare one (voices/voices.json has their sums)
python3 "$REPO/local/lib/agentmux/voice.py" get 2>/dev/null | sed 's/^/  /' || say "FAILED   the voices (network?) - re-run setup/setup-dev.sh"
# agentmux hears from the agents through their own hooks (Claude Code, Codex, agy configs live
# outside this repo): install them, merged into whatever is there; it also gives each the browser
[[ -x "$HOME/.local/bin/agentmux" ]] && "$HOME/.local/bin/agentmux" hooks | sed 's/^/  /'

head_ "docker"
if command -v docker >/dev/null; then
  systemctl is-enabled --quiet docker.socket || sudo systemctl enable --now docker.socket
  say "ok       locked: dockerlock unlock opens it for an hour (your account stays out of the docker group: that is root)"
else
  say "docker missing - install packages first"
fi

head_ "vs code extensions"
if command -v code >/dev/null; then
  installed="$(code --list-extensions)"
  while read -r ext; do
    [[ -z "$ext" || "$ext" == \#* ]] && continue
    if grep -qix "$ext" <<<"$installed"; then say "ok       $ext"
    elif code --install-extension "$ext" --force >/dev/null 2>&1; then say "installed $ext"
    else say "FAILED   $ext (network?) - re-run setup/setup-dev.sh"
    fi
  done < "$REPO/setup/vscode-extensions.txt"
else
  say "code missing - install setup/packages-aur.txt first"
fi

head_ "vs code keyring"
# VS Code picks its secret store by desktop; Hyprland isn't one it knows, so it found no keyring and
# asked to use "weaker encryption" on every start. Point it at gnome-keyring (Secret Service) instead.
argv="$HOME/.vscode/argv.json"
if grep -q '"password-store"' "$argv" 2>/dev/null; then
  say "ok       $(grep -o '"password-store"[^,]*' "$argv")"
elif [[ -s "$argv" ]]; then   # VS Code's own file (JSONC, crash reporter id): add the key after its "{"
  sed -i '0,/{/s//{\n\t"password-store": "gnome-libsecret",/' "$argv"
  say "set      password-store gnome-libsecret in $argv"
else
  mkdir -p "$HOME/.vscode"
  printf '{\n\t"password-store": "gnome-libsecret"\n}\n' > "$argv"
  say "wrote    $argv (password-store gnome-libsecret)"
fi
