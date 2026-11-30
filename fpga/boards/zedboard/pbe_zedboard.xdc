## ZedBoard: Pmods JA-JD (bank 13, 3.3 V), LEDs (bank 33, 3.3 V), the 100 MHz oscillator (D125).
## Package pins from Digilent's Zedboard-Master.xdc (github.com/Digilent/digilent-xdc).
## Pmod pin numbers: 1-4 on the top row, 7-10 on the bottom row; 5, 11 GND; 6, 12 3.3 V.

set_property PACKAGE_PIN Y9 [get_ports sys_clk]
set_property IOSTANDARD LVCMOS33 [get_ports sys_clk]
create_clock -period 10.000 -name sys_clk [get_ports sys_clk]

## JA: uio[7:0], the protocol pins
set_property PACKAGE_PIN Y11  [get_ports {ja[0]}]  ;# JA1
set_property PACKAGE_PIN AA11 [get_ports {ja[1]}]  ;# JA2
set_property PACKAGE_PIN Y10  [get_ports {ja[2]}]  ;# JA3
set_property PACKAGE_PIN AA9  [get_ports {ja[3]}]  ;# JA4
set_property PACKAGE_PIN AB11 [get_ports {ja[4]}]  ;# JA7
set_property PACKAGE_PIN AB10 [get_ports {ja[5]}]  ;# JA8
set_property PACKAGE_PIN AB9  [get_ports {ja[6]}]  ;# JA9
set_property PACKAGE_PIN AA8  [get_ports {ja[7]}]  ;# JA10

## JB: uo_out[7:0]
set_property PACKAGE_PIN W12 [get_ports {jb[0]}]   ;# JB1  MISO / Q0
set_property PACKAGE_PIN W11 [get_ports {jb[1]}]   ;# JB2  IRQ / Q1
set_property PACKAGE_PIN V10 [get_ports {jb[2]}]   ;# JB3  E0 running / Q2
set_property PACKAGE_PIN W8  [get_ports {jb[3]}]   ;# JB4  E1 running / Q3
set_property PACKAGE_PIN V12 [get_ports {jb[4]}]   ;# JB7  E0 RX has data
set_property PACKAGE_PIN W10 [get_ports {jb[5]}]   ;# JB8  E1 RX has data
set_property PACKAGE_PIN V9  [get_ports {jb[6]}]   ;# JB9  E0 TX full
set_property PACKAGE_PIN V8  [get_ports {jb[7]}]   ;# JB10 E1 TX full

## JC: the host port (for a logic analyser)
set_property PACKAGE_PIN AB7 [get_ports {jc[0]}]   ;# JC1 (JC1_P) SCK
set_property PACKAGE_PIN AB6 [get_ports {jc[1]}]   ;# JC2 (JC1_N) CS_n
set_property PACKAGE_PIN Y4  [get_ports {jc[2]}]   ;# JC3 (JC2_P) MOSI / D0
set_property PACKAGE_PIN AA4 [get_ports {jc[3]}]   ;# JC4 (JC2_N) D1
set_property PACKAGE_PIN R6  [get_ports {jc[4]}]   ;# JC7 (JC3_P) D2
set_property PACKAGE_PIN T6  [get_ports {jc[5]}]   ;# JC8 (JC3_N) D3
set_property PACKAGE_PIN T4  [get_ports {jc[6]}]   ;# JC9 (JC4_P) chip rst_n
set_property PACKAGE_PIN U4  [get_ports {jc[7]}]   ;# JC10 (JC4_N) 0

## JD: an external host (pbe_axi_host CTRL.EXT_HOST, D127) and ui_in[7:6]
set_property PACKAGE_PIN V7 [get_ports {jd[0]}]    ;# JD1  (JD1_P) SCK
set_property PACKAGE_PIN W7 [get_ports {jd[1]}]    ;# JD2  (JD1_N) CS_n
set_property PACKAGE_PIN V5 [get_ports {jd[2]}]    ;# JD3  (JD2_P) MOSI / D0
set_property PACKAGE_PIN V4 [get_ports {jd[3]}]    ;# JD4  (JD2_N) D1
set_property PACKAGE_PIN W6 [get_ports {jd[4]}]    ;# JD7  (JD3_P) D2
set_property PACKAGE_PIN W5 [get_ports {jd[5]}]    ;# JD8  (JD3_N) D3
set_property PACKAGE_PIN U6 [get_ports {jd[6]}]    ;# JD9  (JD4_P) ui_in[6]
set_property PACKAGE_PIN U5 [get_ports {jd[7]}]    ;# JD10 (JD4_N) ui_in[7]
set_property PULLDOWN true [get_ports {jd[0] jd[2] jd[3] jd[4] jd[5] jd[6] jd[7]}]
set_property PULLUP true [get_ports {jd[1]}]

## LEDs: uo_out
set_property PACKAGE_PIN T22 [get_ports {led[0]}]
set_property PACKAGE_PIN T21 [get_ports {led[1]}]
set_property PACKAGE_PIN U22 [get_ports {led[2]}]
set_property PACKAGE_PIN U21 [get_ports {led[3]}]
set_property PACKAGE_PIN V22 [get_ports {led[4]}]
set_property PACKAGE_PIN W22 [get_ports {led[5]}]
set_property PACKAGE_PIN U19 [get_ports {led[6]}]
set_property PACKAGE_PIN U14 [get_ports {led[7]}]

set_property IOSTANDARD LVCMOS33 [get_ports {ja[*] jb[*] jc[*] jd[*] led[*]}]
set_property SLEW SLOW [get_ports {ja[*] jb[*] jc[*] led[*]}]
set_property DRIVE 8 [get_ports {ja[*] jb[*] jc[*] led[*]}]
## No internal pulls on JA (see the KV260 file): external resistors per protocol.

## Asynchronous pins: the chip synchronizes its inputs; the outputs are for probes and LEDs.
set_false_path -from [get_ports {ja[*] jd[*]}]
set_false_path -to [get_ports {ja[*] jb[*] jc[*] led[*]}]
