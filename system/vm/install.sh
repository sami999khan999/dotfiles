#!/usr/bin/env bash
# install.sh — sets up the isolated VM on this PC: QEMU / libvirt, its firewall and network, its disk
# (made first by build.sh, as you) and `isolated-vm kill` (reset.sh). Idempotent; the clean system is kept, unless --replace.
#   sudo ~/dotfiles/system/vm/install.sh [--replace]     --replace: the newly built system; the old VM is wiped
#   sudo ~/dotfiles/system/vm/install.sh --remove        the VM, its disk, network and firewall gone (packages stay)
# You are not put in the libvirt group on purpose: any program of yours could then drive the VM. Its window
# (local/lib/panels/vmwindow.py) asks for your password instead.
set -euo pipefail
[ "$(id -u)" = 0 ] || { echo "run it with sudo"; exit 1; }
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OWNER=$(stat -c %U "$HERE")
IMAGE="$(getent passwd "$OWNER" | cut -d: -f6)/.cache/isolated-vm/isolated.qcow2"
DIR=/var/lib/libvirt/isolated
BASE=$DIR/base.qcow2   # the clean system, never written to; what the VM writes goes when it stops (qemu-hook)
RULES=/etc/polkit-1/rules.d/49-isolated-vm.rules
RESET=/usr/local/lib/dotfiles/isolated-vm-reset
v() { LC_ALL=C virsh -q -c qemu:///system "$@"; }
case "${1:-}" in ""|--replace|--remove) ;; *) echo "usage: $0 [--replace | --remove]"; exit 1 ;; esac

if [ "${1:-}" = --remove ]; then
  v destroy isolated 2>/dev/null || true
  v undefine isolated --managed-save --snapshots-metadata 2>/dev/null || true
  v net-destroy isolated 2>/dev/null || true
  v net-undefine isolated 2>/dev/null || true
  nft delete table inet isolated_vm 2>/dev/null || true
  if command -v ufw >/dev/null; then
    ufw delete allow in on virbr-vm to any port 67 proto udp >/dev/null || true
    ufw route delete allow in on virbr-vm >/dev/null || true
  fi
  [ ! -x /etc/libvirt/hooks/qemu ] || /etc/libvirt/hooks/qemu isolated release end - || true
  [ ! -e "$BASE" ] || chattr -i "$BASE"
  rm -f /etc/libvirt/hooks/network /etc/libvirt/hooks/qemu "$RULES" /usr/local/lib/dotfiles/isolated-qemu /etc/libvirt/isolated-vm.nft /etc/libvirt/isolated-vm.xml "$RESET" \
    /usr/share/polkit-1/actions/org.dotfiles.isolated-vm.policy /etc/ananicy.d/99-local/isolated-vm.rules /etc/systemd/system/machine.slice.d/isolated-vm.conf /var/log/libvirt/qemu/isolated.log*
  systemctl daemon-reload
  [ ! -d "$DIR" ] || find "$DIR" -mindepth 1 -delete
  [ ! -d "$DIR" ] || btrfs subvolume delete "$DIR" 2>/dev/null || rmdir "$DIR"
  echo "The isolated VM is gone."
  exit 0
fi

if [ ! -e "$BASE" ] || [ "${1:-}" = --replace ]; then
  [ -e "$IMAGE" ] || { echo "no disk yet: run $HERE/build.sh first (as $OWNER, without sudo)"; exit 1; }
fi
# before anything is touched: its network is made again below, and a running VM would lose it
state=$(v domstate isolated 2>/dev/null || true)
if [ -n "$state" ] && [ "$state" != "shut off" ]; then echo "the VM is running: close its window first"; exit 1; fi

echo "== 1. Packages"
pacman -S --needed --noconfirm qemu-desktop libvirt dnsmasq cryptsetup libvirt-python ||
  { echo "   couldn't download: update the PC first (paru), then run this again"; exit 1; }
pacman -D --asexplicit libvirt-python >/dev/null   # its window needs it, whatever else goes

echo "== 2. The wall: the VM reaches the internet only, nothing reaches the VM"
nft -c -f "$HERE/firewall.nft"
for h in network qemu; do
  if [ -e /etc/libvirt/hooks/$h ] && ! grep -q isolated-vm /etc/libvirt/hooks/$h; then
    echo "   /etc/libvirt/hooks/$h is something else's: stopping"; exit 1
  fi
done
install -Dm644 "$HERE/firewall.nft" /etc/libvirt/isolated-vm.nft
install -Dm755 "$HERE/network-hook" /etc/libvirt/hooks/network
install -Dm755 "$HERE/qemu-hook" /etc/libvirt/hooks/qemu
install -Dm755 "$HERE/isolated-qemu" /usr/local/lib/dotfiles/isolated-qemu
install -Dm644 "$HERE/polkit.rules" "$RULES"
nft -f /etc/libvirt/isolated-vm.nft
if command -v ufw >/dev/null; then   # ufw and Docker drop what isn't allowed: let through what the wall leaves
  ufw allow in on virbr-vm to any port 67 proto udp comment "isolated VM: DHCP" >/dev/null
  ufw route allow in on virbr-vm comment "isolated VM: internet (firewall.nft blocks the rest)" >/dev/null
fi

echo "== 3. The service (starts when its window asks, stops when unused)"
systemctl enable --now libvirtd.socket
systemctl try-restart libvirtd.service   # it looks for hooks as it starts
install -Dm644 "$HERE/machine.slice.conf" /etc/systemd/system/machine.slice.d/isolated-vm.conf   # its share of the CPU
systemctl daemon-reload
if [ -d /etc/ananicy.d ]; then
  install -Dm644 "$HERE/qemu.rules" /etc/ananicy.d/99-local/isolated-vm.rules
  systemctl try-restart ananicy-cpp
fi

echo "== 4. The network, the VM's settings, and its kill switch"
v net-destroy isolated 2>/dev/null || true
v net-undefine isolated 2>/dev/null || true   # defined again over itself, libvirt refuses: it has another uuid
v net-define "$HERE/network.xml"
v net-autostart isolated
v net-start isolated
install -Dm644 "$HERE/domain.xml" /etc/libvirt/isolated-vm.xml
install -Dm755 "$HERE/reset.sh" "$RESET"
install -Dm644 "$HERE/org.dotfiles.isolated-vm.policy" /usr/share/polkit-1/actions/org.dotfiles.isolated-vm.policy

echo "== 5. The disk"
if [ ! -d "$DIR" ]; then   # its own subvolume: snapper's snapshots of / would keep every old block of it
  btrfs subvolume create "$DIR" >/dev/null 2>&1 || mkdir -p "$DIR"
  chattr +C "$DIR" 2>/dev/null || true   # no copy-on-write: a disk image fragments badly with it
fi
chmod 711 "$DIR"
if [ ! -e "$BASE" ] || [ "${1:-}" = --replace ]; then
  cp --reflink=never --sparse=always "$IMAGE" "$DIR/base.new"
  [ ! -e "$BASE" ] || chattr -i "$BASE"
  mv "$DIR/base.new" "$BASE"
  rm -f "$IMAGE"
fi
chattr -i "$BASE"   # nothing may change the clean system, the VM's own program least of all
chown root:root "$BASE"; chmod 444 "$BASE"
chattr +i "$BASE"
"$RESET"

echo "== 6. Check"
nft list table inet isolated_vm >/dev/null && echo "   wall up"
v net-list --all | grep isolated
v list --all | grep isolated
[ "$(stat -c %U "$BASE")" = root ] && echo "   clean system locked"
echo
echo "Done. Open it (as yourself, it asks for your password):"
echo "  isolated-vm          (or Super + Space: Isolated VM)"
echo "  isolated-vm kill     switches it off and deletes everything in it"
