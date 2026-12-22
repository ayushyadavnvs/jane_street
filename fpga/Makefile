# The FPGA prototype's checks that need no Vivado (D126). Run from fpga/:
#   make test        lint + the SRAM model against IHP's + chip testbenches on the FPGA model
#   make lint        Verilator -Wall: pbe_fpga_core, both board tops (with lint stubs; the
#                    simulation top is a testbench and is checked by compiling it)
#   make synth       Yosys synth_xilinx for Zynq-7000 (xc7) and UltraScale+ (xcup): resources
#   make test-package   package_kv260.sh on a stand-in bitstream (needs dtc)
#   make bitstream BOARD=kv260|zedboard   Vivado (not in this container): ./build.sh
REPO    := ..
CHIP    := $(addprefix $(REPO)/src/,pbe_fifo.sv pbe_host_spi.sv pbe_crc.sv pbe_line.sv pbe_bsync.sv pbe_engine.sv pbe_pmem_sram.sv tt_um_pbe.sv)
FPGA    := rtl/fpga_sram_256x16.v rtl/pbe_axi_fifo.sv rtl/pbe_axi_host.sv rtl/pbe_fpga_core.sv
IHP_SRAM := $(REPO)/macros/RM_IHPSG13_1P_256x16_c2_bm_bist/RM_IHPSG13_1P_core_behavioral_bm_bist.v
VL      := verilator --lint-only -Wall -Wno-DECLFILENAME
BUILD   := build

.PHONY: test lint test-sram test-chip test-package synth bitstream clean
test: lint test-sram test-chip

lint:
	$(VL) --top-module pbe_fpga_core $(CHIP) $(FPGA)
	$(VL) -Wno-PINCONNECTEMPTY --top-module pbe_top_kv260 $(CHIP) $(FPGA) sim/lint_stub_kv260.v boards/kv260/pbe_top_kv260.sv
	$(VL) -Wno-PINCONNECTEMPTY --top-module pbe_top_zedboard $(CHIP) $(FPGA) sim/lint_stub_zedboard.v boards/zedboard/pbe_top_zedboard.sv
	# Vivado wants a net type on input ports under default_nettype none (BUG-215); Verilator does not
	! grep -nE '^[[:space:]]*input[[:space:]]+logic' rtl/*.v rtl/*.sv boards/*/*.sv
	@echo "lint: PASS"

# fpga_sram_256x16.v against IHP's behavioural core: 200,000 random clocks, three seeds
test-sram:
	mkdir -p $(BUILD)
	iverilog -g2012 -o $(BUILD)/sram_equiv.vvp sim/tb_sram_equiv.sv rtl/fpga_sram_256x16.v $(IHP_SRAM)
	for s in 1 2 3; do vvp -n $(BUILD)/sram_equiv.vvp +seed=$$s | grep -q '^PASS' || exit 1; done
	@echo "test-sram: PASS"

# The chip's own testbenches with the FPGA model in place of IHP's (so the FPGA runs what the
# ASIC tests check): instruction fetch timing, PAGE, USB, the main protocols, the quad port
CHIP_BENCHES := tb_fetch tb_page tb_usb tb_pbe tb_quad
CHIP_FROM_TEST := $(addprefix ../../src/,pbe_fifo.sv pbe_host_spi.sv pbe_crc.sv pbe_line.sv pbe_bsync.sv pbe_engine.sv pbe_pmem_sram.sv tt_um_pbe.sv)
test-chip:
	$(MAKE) -C $(REPO)/pbe_v1 test/fetch_image.hex test/page_image.hex test/page_loop_image.hex test/usb_image.hex \
	  test/uart_image.hex test/spi_image.hex test/mixed_image.hex test/ow_image.hex test/modbus_image.hex \
	  test/conc_image.hex test/nop_image.hex test/la_image.hex
	mkdir -p $(BUILD)
	set -e; for tb in $(CHIP_BENCHES); do \
	  echo "== $$tb on the FPGA SRAM model"; \
	  (cd $(REPO)/pbe_v1/test && iverilog -g2012 -o ../../fpga/$(BUILD)/$$tb.vvp $$tb.sv \
	     $(CHIP_FROM_TEST) ../../fpga/rtl/fpga_sram_256x16.v && vvp -n ../../fpga/$(BUILD)/$$tb.vvp) \
	     > $(BUILD)/$$tb.log 2>&1 || { tail -20 $(BUILD)/$$tb.log; exit 1; }; \
	  grep -q '^PASS' $(BUILD)/$$tb.log || { tail -20 $(BUILD)/$$tb.log; exit 1; }; \
	done
	@echo "test-chip: PASS"

# the KV260 firmware folder (D142): the names xmutil and the overlay need, and the overlay compiles
PKG := $(BUILD)/test_package
test-package:
	rm -rf $(PKG) && mkdir -p $(PKG)
	! ./package_kv260.sh $(PKG) 2>/dev/null     # no bitstream: refused
	echo stand-in > $(PKG)/pbe_kv260.bin
	./package_kv260.sh $(PKG) > $(PKG)/log.txt
	tar -tzf $(PKG)/pbe_kv260_firmware.tar.gz | sort > $(PKG)/list.txt
	printf 'pbe/\npbe/BUILD_INFO.txt\npbe/pbe.bit.bin\npbe/pbe.dtbo\npbe/shell.json\n' | cmp - $(PKG)/list.txt
	cmp $(PKG)/pbe_kv260.bin $(PKG)/pbe/pbe.bit.bin
	dtc -I dtb -O dts $(PKG)/pbe/pbe.dtbo 2>/dev/null | grep -q 'firmware-name = "pbe.bit.bin"'
	python3 -m json.tool $(PKG)/pbe/shell.json > /dev/null
	@echo "test-package: PASS"

synth:
	mkdir -p $(BUILD)
	cd $(REPO) && FAMILY=xc7 yosys -q -c fpga/synth/synth_xilinx.tcl > fpga/$(BUILD)/synth_xc7.log 2>&1
	cd $(REPO) && FAMILY=xcup yosys -q -c fpga/synth/synth_xilinx.tcl > fpga/$(BUILD)/synth_xcup.log 2>&1
	@for f in xc7 xcup; do echo "== $$f"; grep -E "LUT[1-6] |FD[CPRS]E|RAMB|RAM32|RAM64|CARRY|MUXF" $(BUILD)/synth_xilinx_$$f.txt; done

bitstream:
	./build.sh $(BOARD)

clean:
	rm -rf $(BUILD)
