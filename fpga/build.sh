#!/bin/sh
# Build the bitstream for a board: fpga/build.sh kv260 | zedboard   (Vivado on the PATH)
set -e
cd "$(dirname "$0")/.."
board=${1:?usage: fpga/build.sh kv260|zedboard}
mkdir -p fpga/build   # Vivado opens its -log file before build.tcl creates the folder (BUG-197)
mkdir -p "fpga/build/$board"
git describe --always --dirty --abbrev=12 > "fpga/build/$board/commit.txt" 2>/dev/null || true  # for package_kv260.sh
vivado -mode batch -nojournal -log fpga/build/$board.log -source fpga/vivado/build.tcl -tclargs "$board"
