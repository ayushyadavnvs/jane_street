#!/bin/sh
# Build the bitstream for a board: fpga/build.sh kv260 | zedboard   (Vivado on the PATH)
set -e
cd "$(dirname "$0")/.."
board=${1:?usage: fpga/build.sh kv260|zedboard}
vivado -mode batch -nojournal -log fpga/build/$board.log -source fpga/vivado/build.tcl -tclargs "$board"
