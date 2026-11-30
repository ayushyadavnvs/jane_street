# Build the FPGA prototype's bitstream (D125). Vivado 2022.2 or later, batch mode:
#
#   vivado -mode batch -source fpga/vivado/build.tcl -tclargs kv260     (or zedboard)
#
# or fpga/build.sh kv260. Output in fpga/build/<board>/: pbe_<board>.bit, .bin (for Linux's
# fpga manager / fpgautil), .xsa (for PetaLinux / the device tree), timing and utilization
# reports. A third board: a proc bd_<board> in bd.tcl, a top and an XDC in fpga/boards/<board>/,
# and its part and board-part pattern in the table below.
set board [lindex $argv 0]
set here [file dirname [file normalize [info script]]]
set fpga [file dirname $here]
set repo [file dirname $fpga]

# board -> {part, board_part pattern, top module}
array set boards {
  kv260    {xck26-sfvc784-2LV-c   *kv260_som*   pbe_top_kv260}
  zedboard {xc7z020clg484-1       *zed*         pbe_top_zedboard}
}
if {![info exists boards($board)]} { error "usage: -tclargs <[join [array names boards] |]>" }
lassign $boards($board) part bp_pattern top

set out [file join $fpga build $board]
file mkdir $out
create_project -force pbe_$board [file join $out project] -part $part

# the board part (for the PS presets): the newest installed match
set bps [lsort -dictionary [get_board_parts -quiet -latest_file_version $bp_pattern]]
if {[llength $bps] == 0} {
  error "no board files for $board ($bp_pattern): install them (Vivado: Tools > Vivado Store > Boards)"
}
set_property board_part [lindex $bps end] [current_project]
if {$board eq "kv260"} {
  # the KV260 carrier: the SOM's connector to the carrier card
  set conn [lsort -dictionary [get_board_parts -quiet *kv260_carrier*]]
  # (the connector's name follows Xilinx's kv260 board files; if it does not apply, the
  # PS presets of the SOM alone are enough for this design: no carrier peripheral is used)
  if {[llength $conn] > 0} {
    if {[catch {set_property board_connections \
          [list som240_1_connector [string map {":part0:" ":som240_1_connector:"} [lindex $conn end]]] \
          [current_project]} msg]} {
      puts "NOTE: carrier connection not set ($msg)"
    }
  }
}

# the chip, unchanged (src/), with the FPGA model of its SRAM macro instead of the black box
set chip_src {pbe_fifo.sv pbe_host_spi.sv pbe_crc.sv pbe_line.sv pbe_bsync.sv pbe_engine.sv
              pbe_pmem_sram.sv tt_um_pbe.sv}
foreach f $chip_src { add_files -norecurse [file join $repo src $f] }
add_files -norecurse [list \
  [file join $fpga rtl fpga_sram_256x16.v] \
  [file join $fpga rtl pbe_axi_fifo.sv] \
  [file join $fpga rtl pbe_axi_host.sv] \
  [file join $fpga rtl pbe_fpga_core.sv] \
  [file join $fpga boards $board ${top}.sv]]
set_property file_type SystemVerilog [get_files *.sv]
add_files -fileset constrs_1 -norecurse [file join $fpga boards $board pbe_${board}.xdc]

source [file join $here bd.tcl]
make_bd $board
set bd_file [get_files pbe_bd.bd]
generate_target all $bd_file
make_wrapper -files $bd_file -top
add_files -norecurse [file join $out project pbe_$board.gen sources_1 bd pbe_bd hdl pbe_bd_wrapper.v]
set_property top $top [current_fileset]
update_compile_order -fileset sources_1

# SYNTHESIS is defined by Vivado: the SRAM model's simulation checks drop out
launch_runs synth_1 -jobs 4
wait_on_run synth_1
if {[get_property PROGRESS [get_runs synth_1]] ne "100%"} { error "synthesis failed" }
launch_runs impl_1 -to_step write_bitstream -jobs 4
wait_on_run impl_1
if {[get_property PROGRESS [get_runs impl_1]] ne "100%"} { error "implementation failed" }

open_run impl_1
report_timing_summary -file [file join $out timing_summary.rpt]
report_utilization -hierarchical -file [file join $out utilization.rpt]
report_clocks -file [file join $out clocks.rpt]
set wns [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -setup]]
set whs [get_property SLACK [get_timing_paths -max_paths 1 -nworst 1 -hold]]
puts "TIMING: worst setup slack $wns ns, worst hold slack $whs ns (60 MHz: 16.667 ns period)"

set bit [file join $out pbe_$board.bit]
file copy -force [glob [file join $out project pbe_$board.runs impl_1 *.bit]] $bit
# a .bin for Linux (fpgautil -b / the fpga manager): the bitstream without its header, byte-swapped
write_cfgmem -force -format bin -interface SMAPx32 -disablebitswap -loadbit "up 0 $bit" \
  [file join $out pbe_$board.bin]
write_hw_platform -fixed -include_bit -force [file join $out pbe_$board.xsa]
if {$wns < 0 || $whs < 0} {
  puts "WARNING: timing not met at 60 MHz; see timing_summary.rpt"
  exit 2
}
puts "DONE: $bit"
