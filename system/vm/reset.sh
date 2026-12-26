#!/usr/bin/bash
# reset.sh — the isolated VM switched off at once and made new. Its disk goes whenever it stops (qemu-hook); here also
# its log and its network identity (a new MAC address and lease). The clean system (base.qcow2) is never written to.
# install.sh puts a root-owned copy in /usr/local/lib/dotfiles/, which `isolated-vm kill` runs through pkexec.
set -euo pipefail
export PATH=/usr/bin LC_ALL=C
DIR=/var/lib/libvirt/isolated
XML=/etc/libvirt/isolated-vm.xml
v() { virsh -q -c qemu:///system "$@"; }
[ "$(id -u)" = 0 ] || { echo "needs root: isolated-vm kill"; exit 1; }
[ -e "$DIR/base.qcow2" ] && [ -e "$XML" ] || { echo "the clean system is missing: nothing deleted"; exit 1; }

v list >/dev/null || { echo "can't reach libvirt: nothing deleted"; exit 1; }   # or a running VM would look gone
v destroy isolated 2>/dev/null || true
if v dominfo isolated >/dev/null 2>&1; then
  [ "$(v domstate isolated)" = "shut off" ] || { echo "the VM didn't stop: nothing deleted"; exit 1; }
  v undefine isolated --managed-save --snapshots-metadata --checkpoints-metadata
fi
/etc/libvirt/hooks/qemu isolated release end -
rm -rf /var/log/libvirt/qemu/isolated.log*
v net-destroy isolated 2>/dev/null || true
rm -f /var/lib/libvirt/dnsmasq/virbr-vm.*
v net-start isolated
v define "$XML"
echo "The isolated VM is wiped: the next start is a fresh one."
