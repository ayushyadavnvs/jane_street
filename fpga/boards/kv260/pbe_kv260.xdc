## Kria KV260: the protocol pins uio[7:0] on the carrier's Pmod connector J2 (D125).
## Package pins from Xilinx's kv260_bist design (github.com/Xilinx/kria-vitis-platforms,
## kv260/platforms/kv260_bist/xdc/pin.xdc: PMOD_GPIO_tri_io[7:0] on HDA11..HDA18).
## The mapping of these to the connector's pin numbers (1-4, 7-10) is NOT confirmed here
## (UG1089 was not reachable): check it with host/examples/pin_finder.py before wiring
## (fpga/README.md, bring-up step 0). The bank is 3.3 V (LVCMOS33).
set_property PACKAGE_PIN H12 [get_ports {pmod[0]}]  ;# HDA11
set_property PACKAGE_PIN E10 [get_ports {pmod[1]}]  ;# HDA12
set_property PACKAGE_PIN D10 [get_ports {pmod[2]}]  ;# HDA13
set_property PACKAGE_PIN C11 [get_ports {pmod[3]}]  ;# HDA14
set_property PACKAGE_PIN B10 [get_ports {pmod[4]}]  ;# HDA15
set_property PACKAGE_PIN E12 [get_ports {pmod[5]}]  ;# HDA16_CC
set_property PACKAGE_PIN D11 [get_ports {pmod[6]}]  ;# HDA17
set_property PACKAGE_PIN B11 [get_ports {pmod[7]}]  ;# HDA18
set_property IOSTANDARD LVCMOS33 [get_ports {pmod[*]}]
set_property SLEW SLOW [get_ports {pmod[*]}]
set_property DRIVE 8 [get_ports {pmod[*]}]
## No internal pulls: open-drain protocols (I2C, 1-Wire, CAN RXD idle) need external resistors,
## and USB's D+ must not be pulled up (that would announce a full-speed device).

## The pins are asynchronous to the chip, which synchronizes every input (two flip-flops, and
## a falling-edge stage for Manchester receive): no timing relation to the clock.
set_false_path -from [get_ports {pmod[*]}]
set_false_path -to [get_ports {pmod[*]}]
