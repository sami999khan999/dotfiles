#!/usr/bin/env bash
# build.sh — makes the isolated VM disk (~/.cache/isolated-vm/isolated.qcow2): CachyOS + Hyprland with this desktop
# look and a browser. Needs Docker and no root; run it as yourself, then: sudo system/vm/install.sh
# Run it again for a fresh, up-to-date VM (install.sh --replace puts it in place of the old one).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUT="${XDG_CACHE_HOME:-$HOME/.cache}/isolated-vm"
CTX="$OUT/context"
[ "$(id -u)" != 0 ] || { echo "run this as yourself, not root"; exit 1; }
grep -qw avx2 /proc/cpuinfo || { echo "this CPU lacks AVX2, which this CachyOS build (x86-64-v3) needs"; exit 1; }
mkdir -p "$OUT"
"$HERE/../../local/bin/dockerlock" unlock

echo "== 1. The look, without anything personal"
python3 "$HERE/stage.py" "$CTX"
cp -r "$HERE/Containerfile" "$HERE/disk.sh" "$HERE/overlay" "$CTX/"

echo "== 2. The system (downloads a few GB the first time)"
fresh=$(date +%s)   # one for both builds: they share the updated base
docker build --pull --build-arg "FRESH=$fresh" -f "$CTX/Containerfile" --target tools -t isolated-vm-tools "$CTX"
trap 'rm -f "$OUT/rootfs.tar"' EXIT
# straight to a tar: saving it as an image first only compresses it for minutes
docker build -f "$CTX/Containerfile" --target system --build-arg "FRESH=$fresh" --build-arg "TZ=$(timedatectl show -P Timezone)" --output "type=tar,dest=$OUT/rootfs.tar" "$CTX"

echo "== 3. The disk"
docker run --rm -e OWNER="$(id -u):$(id -g)" -v "$OUT:/in:ro" -v "$OUT:/out" isolated-vm-tools bash /disk.sh
ls -lh "$OUT/isolated.qcow2"
echo "Done. Next: sudo $HERE/install.sh"
