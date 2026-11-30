# The block design `pbe_bd` (D125): the processor system, a 60 MHz clock, the reset, and an
# AXI4-Lite master port M_AXI for pbe_axi_host (in the hand-written top, fpga/boards/*/).
# Sourced by build.tcl with $board set; one `proc bd_<board>` per board, so a new board is a
# new proc (and an XDC and a top), sharing bd_common.
#
# Ports of the wrapper (pbe_bd_wrapper): clk60 (out), resetn (out, synchronous to clk60),
# irq (in, to the PS), M_AXI_* (AXI4-Lite master, 32-bit), and per board:
#   zedboard: sys_clk (in, the 100 MHz oscillator) and the PS's DDR_* / FIXED_IO_* pins.
# Address of pbe_axi_host: KV260 0x8000_0000 (M_AXI_HPM0_LPD), ZedBoard 0x43C0_0000 (M_AXI_GP0).

# the newest installed version of an IP
proc ipdef {name} {
  set defs [lsort -dictionary [get_ipdefs -all "xilinx.com:ip:${name}:*"]]
  if {[llength $defs] == 0} { error "IP xilinx.com:ip:${name} is not installed" }
  return [lindex $defs end]
}

# The parts every board shares: an MMCM making 60 MHz from `clk_in` (a pin of the given
# frequency; prim_source: No_buffer for a PS clock, Single_ended_clock_capable_pin for a
# board oscillator), a reset from `ext_resetn`, a SmartConnect from `ps_master` to the external M_AXI
# port, the irq port into `ps_irq`, and the PS's AXI clock pin `ps_aclk` on the 60 MHz clock.
proc bd_common {clk_in clk_in_mhz prim_source ext_resetn ps_master ps_aclk ps_irq} {
  set clk [create_bd_cell -type ip -vlnv [ipdef clk_wiz] clk60_gen]
  # clk_in_mhz "" leaves PRIM_IN_FREQ to the block design, which propagates the source's real
  # frequency: the KV260's pl_clk0 is 99.999001 MHz, and a typed 100.000 fails validation
  # (BD 41-238, BUG-197)
  set cfg [list \
    CONFIG.CLKOUT1_REQUESTED_OUT_FREQ {60.000} \
    CONFIG.USE_RESET {true} CONFIG.RESET_TYPE {ACTIVE_LOW} CONFIG.USE_LOCKED {true} \
    CONFIG.PRIM_SOURCE $prim_source]
  if {$clk_in_mhz ne ""} { lappend cfg CONFIG.PRIM_IN_FREQ $clk_in_mhz }
  set_property -dict $cfg $clk
  connect_bd_net $clk_in [get_bd_pins clk60_gen/clk_in1]
  connect_bd_net $ext_resetn [get_bd_pins clk60_gen/resetn]

  set rst [create_bd_cell -type ip -vlnv [ipdef proc_sys_reset] rst60]
  connect_bd_net [get_bd_pins clk60_gen/clk_out1] [get_bd_pins rst60/slowest_sync_clk]
  connect_bd_net $ext_resetn [get_bd_pins rst60/ext_reset_in]
  connect_bd_net [get_bd_pins clk60_gen/locked] [get_bd_pins rst60/dcm_locked]

  set sc [create_bd_cell -type ip -vlnv [ipdef smartconnect] axi_sc]
  set_property -dict [list CONFIG.NUM_SI {1} CONFIG.NUM_MI {1}] $sc
  connect_bd_net [get_bd_pins clk60_gen/clk_out1] [get_bd_pins axi_sc/aclk] $ps_aclk
  connect_bd_net [get_bd_pins rst60/interconnect_aresetn] [get_bd_pins axi_sc/aresetn]
  connect_bd_intf_net $ps_master [get_bd_intf_pins axi_sc/S00_AXI]

  # the AXI4-Lite port to pbe_axi_host
  set m [create_bd_intf_port -mode Master -vlnv xilinx.com:interface:aximm_rtl:1.0 M_AXI]
  set_property -dict [list CONFIG.PROTOCOL {AXI4LITE} CONFIG.ADDR_WIDTH {32} \
    CONFIG.DATA_WIDTH {32} CONFIG.FREQ_HZ {60000000} CONFIG.HAS_BURST {0} \
    CONFIG.HAS_CACHE {0} CONFIG.HAS_LOCK {0} CONFIG.HAS_QOS {0} CONFIG.HAS_REGION {0}] $m
  connect_bd_intf_net [get_bd_intf_pins axi_sc/M00_AXI] $m

  set p_clk [create_bd_port -dir O -type clk clk60]
  set_property CONFIG.ASSOCIATED_BUSIF {M_AXI} $p_clk
  set_property CONFIG.ASSOCIATED_RESET {resetn} $p_clk
  set_property CONFIG.FREQ_HZ {60000000} $p_clk
  connect_bd_net [get_bd_pins clk60_gen/clk_out1] $p_clk
  set p_rst [create_bd_port -dir O -type rst resetn]
  connect_bd_net [get_bd_pins rst60/peripheral_aresetn] $p_rst
  set p_irq [create_bd_port -dir I -type intr irq]
  set_property CONFIG.SENSITIVITY {LEVEL_HIGH} $p_irq
  connect_bd_net $p_irq $ps_irq
}

proc bd_kv260 {} {
  set ps [create_bd_cell -type ip -vlnv [ipdef zynq_ultra_ps_e] ps]
  apply_bd_automation -rule xilinx.com:bd_rule:zynq_ultra_ps_e -config {apply_board_preset "1"} $ps
  # only the low-power-domain master (M_AXI_HPM0_LPD, 0x8000_0000), pl_clk0 at 100 MHz,
  # one PL-to-PS interrupt (pl_ps_irq0)
  set_property -dict [list \
    CONFIG.PSU__USE__M_AXI_GP0 {0} CONFIG.PSU__USE__M_AXI_GP1 {0} CONFIG.PSU__USE__M_AXI_GP2 {1} \
    CONFIG.PSU__MAXIGP2__DATA_WIDTH {32} \
    CONFIG.PSU__FPGA_PL0_ENABLE {1} CONFIG.PSU__CRL_APB__PL0_REF_CTRL__FREQMHZ {100} \
    CONFIG.PSU__USE__IRQ0 {1}] $ps
  bd_common [get_bd_pins ps/pl_clk0] "" No_buffer [get_bd_pins ps/pl_resetn0] \
    [get_bd_intf_pins ps/M_AXI_HPM0_LPD] [get_bd_pins ps/maxihpm0_lpd_aclk] [get_bd_pins ps/pl_ps_irq0]
  assign_bd_address -offset 0x80000000 -range 0x00001000 \
    -target_address_space [get_bd_addr_spaces ps/Data] [get_bd_addr_segs M_AXI/Reg] -force
}

proc bd_zedboard {} {
  set ps [create_bd_cell -type ip -vlnv [ipdef processing_system7] ps]
  apply_bd_automation -rule xilinx.com:bd_rule:processing_system7 \
    -config {make_external "FIXED_IO, DDR" apply_board_preset "1" Master "Disable" Slave "Disable"} $ps
  set_property -dict [list \
    CONFIG.PCW_USE_M_AXI_GP0 {1} \
    CONFIG.PCW_USE_FABRIC_INTERRUPT {1} CONFIG.PCW_IRQ_F2P_INTR {1} \
    CONFIG.PCW_EN_CLK0_PORT {1} CONFIG.PCW_EN_RST0_PORT {1}] $ps
  # the 60 MHz clock comes from the board's own 100 MHz oscillator, not FCLK_CLK0: then it does
  # not depend on how the boot image configured the PS's fabric clocks
  set sys_clk [create_bd_port -dir I -type clk sys_clk]
  set_property CONFIG.FREQ_HZ {100000000} $sys_clk
  bd_common $sys_clk 100.000 Single_ended_clock_capable_pin [get_bd_pins ps/FCLK_RESET0_N] \
    [get_bd_intf_pins ps/M_AXI_GP0] [get_bd_pins ps/M_AXI_GP0_ACLK] [get_bd_pins ps/IRQ_F2P]
  assign_bd_address -offset 0x43C00000 -range 0x00001000 \
    -target_address_space [get_bd_addr_spaces ps/Data] [get_bd_addr_segs M_AXI/Reg] -force
}

proc make_bd {board} {
  create_bd_design pbe_bd
  bd_$board
  validate_bd_design
  save_bd_design
}
