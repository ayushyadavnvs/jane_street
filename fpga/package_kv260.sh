#!/bin/sh
# Package the KV260 build for xmutil (D142): fpga/package_kv260.sh [build folder]
# After fpga/build.sh kv260. Makes, in the build folder (default fpga/build/kv260):
#   pbe/pbe.bit.bin, pbe/pbe.dtbo, pbe/shell.json   what dfx-mgr loads from /lib/firmware/xilinx/pbe
#   pbe/BUILD_INFO.txt                              commit, worst slacks, checksums (for the evidence)
#   pbe_kv260_firmware.tar.gz                       the folder, to copy to the board
# Needs dtc (Ubuntu: device-tree-compiler).
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/build/kv260}
bin=$out/pbe_kv260.bin
dtso=$here/vivado/pbe_overlay_kv260.dtso
pkg=$out/pbe

[ -s "$bin" ] || { echo "no $bin: run fpga/build.sh kv260 first" >&2; exit 1; }
command -v dtc >/dev/null || { echo "dtc not found: sudo apt install device-tree-compiler" >&2; exit 1; }
# the overlay names the bitstream the kernel loads: a mismatch fails only on the board
grep -q 'firmware-name = "pbe.bit.bin";' "$dtso" || { echo "$dtso does not name pbe.bit.bin" >&2; exit 1; }

mkdir -p "$pkg"
cp "$bin" "$pkg/pbe.bit.bin"
dtc -@ -I dts -O dtb -o "$pkg/pbe.dtbo" "$dtso"
printf '{\n  "shell_type": "XRT_FLAT",\n  "num_slots": "1"\n}\n' > "$pkg/shell.json"
{
  echo "built from commit: $(cat "$out/commit.txt" 2>/dev/null || echo unknown)"
  echo "packaged: $(date -u +%Y-%m-%dT%H:%M:%SZ)"
  grep '^TIMING:' "$here/build/kv260.log" 2>/dev/null | tail -1 || true
  (cd "$pkg" && sha256sum pbe.bit.bin pbe.dtbo)
} > "$pkg/BUILD_INFO.txt"
tar -C "$out" -czf "$out/pbe_kv260_firmware.tar.gz" pbe

cat "$pkg/BUILD_INFO.txt"
cat <<EOF

Copy $out/pbe_kv260_firmware.tar.gz to the KV260, then there:
  sudo tar -C /lib/firmware/xilinx --no-same-owner -xzf pbe_kv260_firmware.tar.gz
  sudo xmutil unloadapp
  sudo xmutil loadapp pbe
EOF
