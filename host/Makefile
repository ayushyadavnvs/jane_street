# The host library's tests (D120, D128). Run from host/:
#   make test        all of the below
#   make test-unit   the zynq backend without a board
#   make test-host   the library, its backends' shared driver and the examples against the RTL
#                    (cocotb + Icarus: fpga/sim/pbe_sim_top.sv), about 3.5 minutes
#   make test-upy    the modules the RP2350 runs, under MicroPython (Unix port) and CPython
# Needs: iverilog, cocotb 2 (verify/golden-model/differential/requirements.txt), micropython.
PYTHON ?= python3
MICROPYTHON ?= micropython

.PHONY: test test-host test-upy test-unit
test: test-unit test-upy test-host

# the zynq backend without a board (a file as the register window, a fake sysfs)
test-unit:
	$(PYTHON) tests/test_zynq.py

test-host:
	cd tests && $(PYTHON) run_sim.py

test-upy:
	cd .. && $(PYTHON) host/tests/upy_smoke.py
	cd .. && MICROPYPATH=host:host/micropython $(MICROPYTHON) host/tests/upy_smoke.py
