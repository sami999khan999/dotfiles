#!/usr/bin/env bash
# disk.sh — in the "tools" container (build.sh runs it): /in/rootfs.tar -> /out/isolated.qcow2, bootable (BIOS,
# limine). No loop device or mount, so no root on the PC: the filesystems are made straight from the files.
set -euo pipefail
SIZE_G=${SIZE_G:-30} BOOT_M=512
uuid=$(cat /proc/sys/kernel/random/uuid)
mkdir /work && cd /work && mkdir root
tar -C root --numeric-owner --xattrs --xattrs-include="*" -xf /in/rootfs.tar
rm -f root/.dockerenv
echo isolated > root/etc/hostname
printf "127.0.0.1 localhost isolated\n::1 localhost\n" > root/etc/hosts
rm -f root/etc/resolv.conf; : > root/etc/resolv.conf
: > root/etc/machine-id   # its own, at the first boot
mkdir -p boot; cp -a root/boot/. boot/; rm -rf root/boot; mkdir root/boot
bootid=$(printf "%04X-%04X" $RANDOM $RANDOM)
printf "UUID=%s / ext4 rw,noatime 0 1\nUUID=%s /boot vfat rw,umask=0077 0 2\n" "$uuid" "$bootid" > root/etc/fstab
kernel=$(cd boot && ls vmlinuz-* | head -1); name=${kernel#vmlinuz-}
# zswap off: the VM's swap is compressed memory already (overlay/etc/systemd/zram-generator.conf)
cat > boot/limine.conf <<L
timeout: 0
quiet: yes
/CachyOS
    protocol: linux
    path: boot():/$kernel
    module_path: boot():/initramfs-$name.img
    cmdline: root=UUID=$uuid rw quiet loglevel=3 zswap.enabled=0
L
cp /usr/share/limine/limine-bios.sys boot/
disk=/out/disk.raw; rm -f "$disk"; truncate -s "${SIZE_G}G" "$disk"
printf "label: dos\nstart=1MiB, size=%sMiB, type=c, bootable\ntype=83\n" "$BOOT_M" | sfdisk -q "$disk"
truncate -s "${BOOT_M}M" fat.img && mkfs.vfat -F32 -i "${bootid/-/}" fat.img >/dev/null
mcopy -s -i fat.img boot/* ::/
dd if=fat.img of="$disk" bs=1M seek=1 conv=notrunc,sparse status=none
off=$(( (1 + BOOT_M) * 1048576 ))
mkfs.ext4 -q -U "$uuid" -L isolated -d root -E "offset=$off" "$disk" "$(( SIZE_G * 1048576 - off / 1024 ))k"
limine bios-install "$disk"
qemu-img convert -f raw -O qcow2 "$disk" /out/isolated.qcow2
rm -f "$disk"
chown "$OWNER" /out/isolated.qcow2
