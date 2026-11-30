# Yosys sanity synthesis of the fabric design (D126): pbe_fpga_core (the chip with the FPGA
# SRAM model, pbe_axi_host and its FIFOs) for a Xilinx family. It checks that everything maps
# (block RAMs inferred, no latches) and estimates the resources; Vivado's numbers will differ.
#   yosys -c fpga/synth/synth_xilinx.tcl          (FAMILY=xc7: Zynq-7000; FAMILY=xcup: KV260)
yosys -import
set family [expr {[info exists ::env(FAMILY)] ? $::env(FAMILY) : "xc7"}]
set src {src/pbe_fifo.sv src/pbe_host_spi.sv src/pbe_crc.sv src/pbe_line.sv src/pbe_bsync.sv
         src/pbe_engine.sv src/pbe_pmem_sram.sv src/tt_um_pbe.sv
         fpga/rtl/pbe_axi_fifo.sv fpga/rtl/pbe_axi_host.sv fpga/rtl/pbe_fpga_core.sv}
read_verilog -DSYNTHESIS fpga/rtl/fpga_sram_256x16.v
foreach f $src { read_verilog -sv -DSYNTHESIS $f }
synth_xilinx -family $family -top pbe_fpga_core -flatten
tee -o fpga/build/synth_xilinx_$family.txt stat
check -assert
