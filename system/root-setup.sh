#!/usr/bin/env bash
# Steps that require root. Idempotent, and safe on any PC: the data-drive line (this PC's HDD) is
# only added where that drive is attached.
# Run with: pkexec /home/sami/dotfiles/system/root-setup.sh
set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

echo "== 1. Chrome: block on-device AI model re-download; Memory Saver"
install -Dm644 "$REPO/system/disable_ondevice_ai.json" /etc/opt/chrome/policies/managed/disable_ondevice_ai.json
echo "   wrote /etc/opt/chrome/policies/managed/disable_ondevice_ai.json"
# with many tabs open their renderers took ~7 GB of the 15 and the rest went to swap (memory pressure stalls,
# the desktop stuttering), and each kept its timers running: Memory Saver on, Maximum (tabs you haven't used
# for a while are discarded — no memory, no CPU — and reload when you go back; playing audio / video, a call,
# a form being filled are kept), local dev servers never discarded (their page state is the work); no Chrome
# left running in the background once its last window closes. Its flags: config/chrome-flags.conf
install -Dm644 "$REPO/system/chrome_performance.json" /etc/opt/chrome/policies/managed/chrome_performance.json
echo "   wrote /etc/opt/chrome/policies/managed/chrome_performance.json"
# our extension, Desktop Companion (local/lib/chrome: downloads, tabs, the agents' way into Chrome), force-installed from
# the downloads service on localhost. Its id is this PC's own: `downloads enable` (setup/install.sh) packs it with a key
# made here
owner=$(stat -c %U "$REPO")
id_file="$(getent passwd "$owner" | cut -d: -f6)/.local/share/downloads/chrome/id"
id=$(tr -dc a-p < "$id_file" 2>/dev/null || true)
if [ ${#id} -eq 32 ]; then
  printf '{ "ExtensionInstallForcelist": ["%s;http://127.0.0.1:53319/update.xml"] }\n' "$id" \
    > /etc/opt/chrome/policies/managed/downloads.json
  echo "   wrote /etc/opt/chrome/policies/managed/downloads.json (Desktop Companion, $id)"
else
  echo "   the Chrome extension isn't packed yet: run setup/install.sh, then this again"
fi

echo "== 2. Firewall: LocalSend (lsend) and mirror from this network only"
if command -v ufw >/dev/null; then
  for net in 192.168.0.0/16 10.0.0.0/8 172.16.0.0/12; do
    ufw allow proto tcp from "$net" to any port 53317 comment LocalSend >/dev/null
    ufw allow proto udp from "$net" to any port 53317 comment LocalSend >/dev/null
  done
  echo "   port 53317 (tcp + udp) open to private networks"
  for net in 192.168.0.0/16 10.0.0.0/8 172.16.0.0/12; do
    ufw allow proto tcp from "$net" to any port 53321 comment Mirror >/dev/null
  done
  echo "   port 53321 (tcp) open to private networks: mirror, this screen on the phone"
else
  echo "   no ufw: skipped"
fi

echo "== 3. Snapshots readable by you (the Updates panel lists them), 10 kept: snapper's root config"
if [ -f /etc/snapper/configs/root ]; then
  owner=$(stat -c %U "$REPO")   # the dotfiles' owner, not root (pkexec / sudo)
  # a pre and a post snapshot per pacman run: 10 is the last 5 updates to roll back to, plus up to 4 marked
  # important (kernel updates). The default 50 keep every replaced file of 25 updates on the SSD; its space limit does
  # nothing without quotas (QGROUP), so the count is the only limit
  snapper -c root set-config "ALLOW_USERS=$owner" "SYNC_ACL=yes" "NUMBER_LIMIT=10" "NUMBER_LIMIT_IMPORTANT=4"
  snapper -c root cleanup number   # now, not at the daily cleanup
  echo "   $owner may list root's snapshots; the last 10 kept (+ 4 kernel updates)"
else
  echo "   no snapper root config: skipped"
fi

echo "== 4. Docker: containers unreachable from the network, an on/off switch, Dokploy off at boot"
if command -v docker >/dev/null; then
  owner=$(stat -c %U "$REPO")
  install -Dm755 "$REPO/system/docker/docker-firewall.sh" /usr/local/lib/dotfiles/docker-firewall
  install -Dm644 "$REPO/system/docker/50-docker-switch.rules" /etc/polkit-1/rules.d/50-docker-switch.rules
  mkdir -p /etc/systemd/system/docker.service.d
  install -Dm644 "$REPO/local/lib/dokploy/dokployctl.py" /usr/local/lib/dotfiles/dokployctl.py
  install -Dm755 "$REPO/system/docker/docker-access" /usr/local/lib/dotfiles/docker-access
  install -Dm644 "$REPO/system/docker/org.dotfiles.docker-access.policy" /usr/share/polkit-1/actions/org.dotfiles.docker-access.policy
  dokploy="/usr/bin/setpriv --reuid $owner --regid $(id -gn "$owner") --groups docker --inh-caps=-all --no-new-privs /usr/bin/env -i PATH=/usr/bin HOME=/var/empty DOCKER_CONFIG=/var/empty XDG_STATE_HOME=$(getent passwd "$owner" | cut -d: -f6)/.local/state /usr/bin/python3 -I /usr/local/lib/dotfiles/dokployctl.py"
  sed -e "s|@DOKPLOY@|$dokploy|g" \
    "$REPO/system/docker/docker.service.conf" > /etc/systemd/system/docker.service.d/dotfiles.conf
  systemctl daemon-reload
  # now too, not only from Docker's next start
  if systemctl -q is-active docker.service; then /usr/local/lib/dotfiles/docker-firewall; fi
  echo "   new connections from the network into containers dropped (DOCKER-USER)"
  if id -nG "$owner" | grep -qw docker; then
    gpasswd -d "$owner" docker >/dev/null
    echo "   $owner is out of the docker group (it is as good as root): RESTART THE PC, what's open now still has it"
  fi
  /usr/local/lib/dotfiles/docker-access lock
  echo "   Docker asks for your password, for an hour at a time: dockerlock, or the Docker panel"
  echo "   docker.service runs 'dokployctl down' as it starts and stops"
else
  echo "   no docker: skipped"
fi

echo "== 5. Dev servers: normal CPU priority, their memory swapped out last"
# CachyOS's ananicy-cpp ran node / bun / deno at idle priority: a dev server waited behind everything else
if [ -d /etc/ananicy.d ]; then
  install -Dm644 "$REPO/system/devspeed/node.rules" /etc/ananicy.d/99-local/node.rules
  systemctl try-restart ananicy-cpp
  echo "   wrote /etc/ananicy.d/99-local/node.rules"
fi
# The tmux panes (dev servers, agents) ask to be swapped out last (setup/systemd/tmux-pane-memory.conf); a
# cgroup is only protected up to what its parents are, and these parents are system units
for unit in user.slice user-.slice user@.service; do
  section=Slice; [ "$unit" = user@.service ] && section=Service
  mkdir -p "/etc/systemd/system/$unit.d"
  printf '# system/root-setup.sh: lets the tmux panes keep their memory (setup/systemd/tmux-pane-memory.conf)\n[%s]\nMemoryLow=4G\n' \
    "$section" > "/etc/systemd/system/$unit.d/memory.conf"
done
systemctl daemon-reload
echo "   MemoryLow=4G on user.slice, user-*.slice, user@*.service"

echo "== 6. Two networks at once: each answers from its own address, and everything is shared between them"
if [ -d /etc/NetworkManager/dispatcher.d ]; then
  install -Dm755 "$REPO/system/netsplit/netshare" /usr/local/lib/dotfiles/netshare
  install -Dm644 "$REPO/system/netsplit/netshare.service" /etc/systemd/system/netshare.service
  # where the Downloads panel's switches are said (names of networks to leave out, nothing that's run)
  echo "d /run/netshare 0755 $(stat -c %U "$REPO") root -" > /etc/tmpfiles.d/netshare.conf
  systemd-tmpfiles --create /etc/tmpfiles.d/netshare.conf
  systemctl daemon-reload
  install -Dm755 "$REPO/system/netsplit/90-dotfiles-netsplit" /etc/NetworkManager/dispatcher.d/90-dotfiles-netsplit
  /etc/NetworkManager/dispatcher.d/90-dotfiles-netsplit   # now too, not only at the next network change
  echo "   wrote /etc/NetworkManager/dispatcher.d/90-dotfiles-netsplit"
else
  echo "   no NetworkManager: skipped"
fi

echo "== 7. Drive health and memory sticks for the bar's cards (system/hwinfo: SMART, dmidecode into /run/hwinfo)"
install -Dm755 "$REPO/system/hwinfo/hwinfo.sh" /usr/local/lib/dotfiles/hwinfo
install -Dm644 "$REPO/system/hwinfo/hwinfo.service" /etc/systemd/system/hwinfo.service
install -Dm644 "$REPO/system/hwinfo/hwinfo.timer" /etc/systemd/system/hwinfo.timer
echo drivetemp > /etc/modules-load.d/drivetemp.conf   # SATA drives' temperatures in hwmon (NVMe has its own)
modprobe drivetemp || true
systemctl daemon-reload
systemctl enable --now hwinfo.timer
systemctl start hwinfo.service
echo "   /run/hwinfo: smart-<drive>.json, memory.txt (at boot, then every 30 min)"

echo "== 8. 1.1.1.1 (Cloudflare WARP): its service, switched from the Network panel"
if command -v warp-svc >/dev/null; then
  systemctl enable --now warp-svc
  echo "   warp-svc runs; once, as you: warp-cli registration new"
else
  echo "   no cloudflare-warp-bin: skipped"
fi

echo "== 9. Mount the data HDD at /mnt/data at every boot (system/fstab-data)"
uuid=$(grep -o '^UUID=[^ ]*' "$REPO/system/fstab-data")
if [ ! -e "/dev/disk/by-uuid/${uuid#UUID=}" ]; then
  echo "   that drive isn't in this PC: skipped"
  echo; echo "Done. /dev/sda was not touched."
  exit 0
elif grep -q "^$uuid[[:space:]]" /etc/fstab; then
  echo "   already in /etc/fstab"
else
  cp /etc/fstab /etc/fstab.bak
  { echo; cat "$REPO/system/fstab-data"; } >> /etc/fstab
  systemctl daemon-reload
  echo "   added to /etc/fstab (old one saved as /etc/fstab.bak)"
fi
mkdir -p /mnt/data
mountpoint -q /mnt/data || mount /mnt/data
findmnt /mnt/data || true

echo
echo "Done. /dev/sda was not touched."
