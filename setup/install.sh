#!/usr/bin/env bash
# Bootstrap this configuration onto a machine.
# Idempotent: safe to re-run. Existing real files are backed up, never deleted.
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"  # the repo root; this script lives in setup/
BACKUP="$HOME/.config-backup-$(date +%Y%m%d-%H%M%S)"
DRY=0 PKGS=0
for arg in "$@"; do
  case "$arg" in
    --dry-run)  DRY=1 ;;
    --packages) PKGS=1 ;;   # also install packages + root-owned system files
    *) echo "usage: $0 [--dry-run] [--packages]" >&2; exit 1 ;;
  esac
done

say()  { printf '  %s\n' "$*"; }
head_() { printf '\n== %s\n' "$*"; }

if (( PKGS )); then
  head_ "packages"
  # packages.txt carries the NVIDIA PC's driver; a PC without an NVIDIA card leaves those out
  pacman_list=$(grep -v '^#' "$REPO/setup/packages.txt")
  if ! lspci | grep -qi nvidia; then
    say "no NVIDIA card: skipping $(grep -i nvidia <<< "$pacman_list" | xargs)"
    pacman_list=$(grep -vi nvidia <<< "$pacman_list")
  fi
  if (( DRY )); then
    say "would install $(wc -l <<< "$pacman_list") pacman + $(wc -l < "$REPO/setup/packages-aur.txt") AUR packages"
    say "would copy system/ files into /etc"
  else
    sudo pacman -S --needed - <<< "$pacman_list"
    paru -S --needed - < "$REPO/setup/packages-aur.txt"
    sudo install -Dm644 "$REPO/system/disable_ondevice_ai.json" \
      /etc/opt/chrome/policies/managed/disable_ondevice_ai.json
    fc-cache -f >/dev/null
  fi
fi

# link <source-in-repo> <destination-in-home>
link() {
  local src="$1" dst="$2"
  [[ -e "$src" ]] || return 0

  # already correct
  if [[ -L "$dst" && "$dst" -ef "$src" ]]; then   # -ef: the same file once resolved (no readlink processes)
    say "ok       ${dst/#$HOME/\~}"
    return 0
  fi
  if (( DRY )); then
    say "would link ${dst/#$HOME/\~}"
    return 0
  fi

  mkdir -p "$(dirname "$dst")"
  # move anything real out of the way first
  if [[ -e "$dst" || -L "$dst" ]]; then
    mkdir -p "$BACKUP/$(dirname "${dst#$HOME/}")"
    mv "$dst" "$BACKUP/${dst#$HOME/}"
    say "backed up ${dst/#$HOME/\~}"
  fi
  ln -s "$src" "$dst"
  say "linked   ${dst/#$HOME/\~}"
}

# link every child of a repo dir into a target dir
link_children() {
  local srcdir="$1" dstdir="$2"
  [[ -d "$srcdir" ]] || return 0
  local entry
  for entry in "$srcdir"/*; do
    [[ -e "$entry" ]] || continue
    link "$entry" "$dstdir/$(basename "$entry")"
  done
}

head_ "config  ->  ~/.config"
link_children "$REPO/config" "$HOME/.config"

head_ "assets  ->  ~/.local/share"
# icons/ themes/ fonts/ are SHARED namespaces - packages install into them too.
# Link the individual themes inside, never the directory itself.
for group in "$REPO"/local/share/*; do
  [[ -d "$group" ]] || continue
  link_children "$group" "$HOME/.local/share/$(basename "$group")"
done

head_ "scripts ->  ~/.local/bin"
link_children "$REPO/local/bin" "$HOME/.local/bin"

head_ "panels  ->  ~/.local/lib"
link_children "$REPO/local/lib" "$HOME/.local/lib"

head_ "waybar  ->  one bar per screen (a drop-in for its systemd service)"
link "$REPO/config/waybar/waybar.service.conf" "$HOME/.config/systemd/user/waybar.service.d/screens.conf"
link "$REPO/config/swaync/swaync.service.conf" "$HOME/.config/systemd/user/swaync.service.d/top.conf"   # the pictures at the top

head_ "the password prompt (polkit agent, a user service)"
link "$REPO/setup/systemd/polkit-agent.service" "$HOME/.config/systemd/user/polkit-agent.service"

head_ "recently closed windows, for Super + Z (a user service)"
link "$REPO/setup/systemd/closed-windows.service" "$HOME/.config/systemd/user/closed-windows.service"

head_ "the bar's play button (playerctld, back after a crash: a user service D-Bus starts)"
link "$REPO/setup/systemd/playerctld.service" "$HOME/.config/systemd/user/playerctld.service"

head_ "the agents' MCP servers (a user socket: the service starts when one is used)"
link "$REPO/setup/systemd/mcphub.socket" "$HOME/.config/systemd/user/mcphub.socket"
link "$REPO/setup/systemd/mcphub.service" "$HOME/.config/systemd/user/mcphub.service"

head_ "tmux panes (dev servers, agents) swapped out last, your windows first on a busy CPU (systemd drop-ins)"
link "$REPO/setup/systemd/tmux-pane-memory.conf" "$HOME/.config/systemd/user/tmux-spawn-.scope.d/memory.conf"
link "$REPO/setup/systemd/chrome-cpu.conf" "$HOME/.config/systemd/user/app-com.google.Chrome-.scope.d/10-cpu.conf"   # (10-: read before the 50-CPUWeight.conf closedlib.py has systemd write, which must win)
for slice in app app-graphical; do
  link "$REPO/setup/systemd/app-memory.conf" "$HOME/.config/systemd/user/$slice.slice.d/memory.conf"
done
link "$REPO/setup/systemd/session-memory.conf" "$HOME/.config/systemd/user/session.slice.d/memory.conf"
head_ "1.1.1.1 (Cloudflare WARP): its own tray app off, the Network panel switches it"
link /dev/null "$HOME/.config/systemd/user/warp-taskbar.service"
(( DRY )) || systemctl --user daemon-reload

head_ "cursors ->  ~/.icons"
link_children "$REPO/icons" "$HOME/.icons"

# the agents' shared skills: a private repo of their own (projects clone puts it in ~/code/skills).
# Every skill is a folder of its skills/; only those named in its in-use.txt are linked into each agent's
# user skills folder (Claude Code's other accounts link to ~/.claude). A link of ours to a skill no longer
# in use (or moved) is removed, never backed up: the skill itself stays in the repo.
head_ "agent skills (~/code/skills, in-use.txt)  ->  Claude Code, Codex, opencode"
SKILLS="$HOME/code/skills"
in_use=()
[[ -f "$SKILLS/in-use.txt" ]] && while read -r name _; do
  [[ -z "$name" || "$name" == \#* ]] && continue
  [[ -f "$SKILLS/skills/$name/SKILL.md" ]] && in_use+=("$name") || say "no such skill: $name (in-use.txt)"
done < "$SKILLS/in-use.txt"
for agent in "$HOME/.claude/skills" "$HOME/.codex/skills" "$HOME/.config/opencode/skills"; do
  for dst in "$agent"/*; do
    [[ -L "$dst" && "$(readlink "$dst")" == "$SKILLS"/* ]] || continue
    [[ " ${in_use[*]} " == *" $(basename "$dst") "* && "$dst" -ef "$SKILLS/skills/$(basename "$dst")" ]] && continue
    if (( DRY )); then say "would unlink ${dst/#$HOME/\~}"; else rm "$dst"; say "unlinked ${dst/#$HOME/\~}"; fi
  done
  for name in "${in_use[@]}"; do
    link "$SKILLS/skills/$name" "$agent/$name"
  done
done

head_ "directories Noctalia regenerates"
if (( DRY )); then
  say "would create ~/.local/share/color-schemes, ~/.config/qt6ct/colors"
else
  mkdir -p "$HOME/.local/share/color-schemes" "$HOME/.config/qt6ct/colors"
  say "ok"
fi

# user timers, written by the tools themselves (idempotent, no questions): dotperf once a day, agentmux's
# usage at midnight (the daily budget), stacks (idle Docker stacks) every 15 min where Docker is installed,
# devservers (agents' dev servers nobody uses) every 15 min, unused (when everything running was last used) every 10 min;
# lsend, the LocalSend service (receives from the phone); downloads, the download manager (and its Chrome extension)
head_ "background checks (systemd user timers)"
if (( DRY )); then
  say "would enable dotperf.timer, agentmux-usage.timer, devservers.timer, unused.timer$(command -v docker >/dev/null && echo ', stacks.timer'), lsend.service, downloads.service, mcphub.socket"
else
  "$REPO/local/bin/dotperf" enable >/dev/null
  "$REPO/local/bin/agentmux" usage enable >/dev/null
  "$REPO/local/bin/devservers" enable >/dev/null
  "$REPO/local/bin/unused" enable >/dev/null
  "$REPO/local/bin/lsend" enable >/dev/null
  "$REPO/local/bin/downloads" enable >/dev/null
  systemctl --user enable --now mcphub.socket 2>/dev/null
  if command -v docker >/dev/null; then "$REPO/local/bin/stacks" enable >/dev/null; fi
  say "ok"
fi

if (( PKGS )); then
  if (( DRY )); then
    head_ "dev toolchains"
    say "would run setup-dev.sh (rust stable, node LTS/pnpm/bun, docker, VS Code extensions)"
  else
    "$REPO/setup/setup-dev.sh"
  fi
fi

if [[ -d "$BACKUP" ]]; then
  printf '\nReplaced files were saved to: %s\n' "$BACKUP"
fi

cat <<'EOF'

Done. Log out and back in so Hyprland reloads.
(Without --packages, install them with: ~/dotfiles/setup/install.sh --packages)

Once on a new PC, to make it the same as the others (MANUAL.md "Bootstrap a new machine"):
  pkexec ~/dotfiles/system/greeter/install.sh   login screen (greetd + the lock screen's look)
  pkexec ~/dotfiles/system/boot-splash.sh       loading screen at boot and shutdown
  pkexec ~/dotfiles/system/swap-setup.sh        SSD swapfile after zram
  pkexec ~/dotfiles/system/root-setup.sh        Chrome policy, LocalSend through the firewall, dev servers at normal priority + kept in RAM, snapshots listable + 10 kept, Docker closed to the network + its on/off switch, downloads over two networks, drive health + memory sticks for the bar (hwinfo), the 1.1.1.1 service, the data drive where it's attached
  pkexec ~/dotfiles/system/dokploy-setup.sh     Dokploy (deploy dashboard on localhost:23300), off at boot
  system/vm/build.sh && sudo system/vm/install.sh   the isolated VM (optional: a walled-off CachyOS with a browser)
  warp-cli registration new                     1.1.1.1 (after root-setup.sh; asks you to accept Cloudflare's terms)
  codesync enable                               code backup (asks where the code is)
  sign in: VS Code Settings Sync, Chrome, claude / codex / opencode / agy
EOF
