# Coverage review of `src/` (D145)

`make coverage-ethernet` (`run.py --ethernet`: 219 functional bins) with Verilator 5.051 from the
OSS CAD Suite 2026-07-27, on the RTL of `main` 32942e4 (frozen; `src/` unchanged). One campaign;
the "before" columns are subsets of its data files (`summarize.py --exclude ... --tag ...`), so all
columns count the same RTL, the same instrumentation and the same point definitions. A source point
counts once however many module copies, hierarchies and benches contain it, and is hit if any of
them hits it (D60; BUG-220 fixed the module-copy case). `gaps.py` lists every missed point
(`pbe_v1/build/coverage/gaps*.md`).

| Inputs | Line | Branch | Expression | Toggle | Distinct lines | Bins (140 default / 219) |
|---|---|---|---|---|---|---|
| `make coverage` as on main: 14 benches, differential, line sweep | 310/322 (96.3 %) | 563/620 (90.8 %) | 1034/1112 (93.0 %) | 6066/7846 (77.3 %) | 292/304 | 140/140 |
| `make coverage-ethernet` as on main: 18 benches, both line sweeps, Ethernet directed, wide CRC, wire vectors | 320/322 (99.4 %) | 593/620 (95.6 %) | 1050/1112 (94.4 %) | 6954/7846 (88.6 %) | 302/304 | 219/219 |
| + the 22 other benches of `make test` | 321/322 (99.7 %) | 596/620 (96.1 %) | 1059/1112 (95.2 %) | 7065/7846 (90.0 %) | 303/304 | 219/219 |
| + `tb_gaps_units`, `tb_gaps_top` (this review) | 321/322 (99.7 %) | 617/620 (99.5 %) | 1102/1112 (99.1 %) | 7593/7846 (96.8 %) | 303/304 | 219/219 |

The 22 benches: `tb_link`, `tb_bridge`, `tb_bridge_random` (+SEED=1 +CMDS=25), `tb_reset_reload`,
`tb_ps2`, `tb_gpio`, `tb_la`, `tb_la` +QUAD, `tb_qspi`, `tb_dmx`, `tb_midi`, `tb_lin`, `tb_ir`,
`tb_wiegand`, `tb_i2s`, `tb_dshot`, `tb_mdio`, `tb_spimodes`, `tb_rates`, and
`verify/ethernet/`'s `tb_timeout_boundary`, `tb_parity_boundary`, `tb_manchester_idle_wait`.

## Points hit by the closure benches

`tb_gaps_units.sv` (unit level) and `tb_gaps_top.sv` (chip level, through the host port), both in
this directory and in the campaign. Each checks what it exercises (comments at their tops).

| Points (file:line) | What hits them |
|---|---|
| `pbe_bsync.sv` 210, 228, 240, 244, 248, 265, 303, 318-322, 333-336, 345, 391-392, 398, 408, 412, 419, 425, 439, 469, 482, 503, 506, 533; toggles of `cnt`, `n_per`, `spv`, `sp_add` (but bit 15), `tsh`, `rsh`, `rbits` (a LINECTL width change inside a unit), `rest`, `q_rest`, `e_tx8`, `rec_add`, `cfg`, `cfg2`, `period_m1` | `tb_gaps_units` A: the CAN coder under random stimulus within the engine's contract (one of OUT, IN, LINECTL per clock; OUT only when ready; configuration changed only while cleared), a bus that is quiet, noisy, held dominant, an ACKing partner, or a pin that ignores the node; then CLKDIV 0xFFFF and every sample point at the longest period. Checked every clock: an active flag drives dominant, a silent or bus-off node does not drive, `passive` follows TEC/REC |
| `pbe_engine.sv` 268, 310, 680, 715-718; toggles of `l_mask`, `l_val` | `tb_gaps_units` C: IN in bit mode MSB first; OUTOD through the coder on every pin base in pair mode; CRCRST in the clock of a line error, of an arbitration loss, of a bit error and of a frame sent (counted; each must occur) |
| `pbe_line.sv` 285; toggles of `tcnt`, `n_per`, `sp_sel`, `sp_add`, `sp_base`, `sp_q`, `m_t[20]` | `tb_gaps_units` B: Manchester receive with SYNC 0x03 and with mid-bit edges moved by a clock (two jittered frames must deliver their payloads), every sample point at the longest period, a 65536-clock transmit bit |
| `tt_um_pbe.sv` 228; toggles of every configuration register of both engines (in `tt_um_pbe` and at `pbe_engine`'s ports: `clkdiv`, `start_pc`, `crc_poly`, `timeout`, `coder_cfg`, `coder_cfg2`, `sync`), `pins_out`, `pins_oe`, `pout`, `poe`, `flag_clr`, `can_rec` of `pbe_engine`, `pin_own`, `flag_base`, `fbase`, `set2`, `clr2`, `f_set`, `f_clr`, `p_set`, `p_clr`, `e_out`, `e_oe`, `uio_out[7]`, `uio_oe[7]`, `e_status[13]`, `can_tec`, `can_rec`, `can_state`, `link_flush` | `tb_gaps_top`: 0xFF then 0x00 into every writable register (read back), FLAG 0-3 SET/CLR and PIN 0-7 DRV1/DRV0/REL on both engines at every FLAG_BASE, CAN on both engines: noise to REC 255, engine 1 to bus-off and back, one bus with arbitration between the engines and frames engine 0 acknowledges (TEC and REC checked) |

## Points that cannot be hit

| Point (file:line) | Why it cannot be hit |
|---|---|
| line `tt_um_pbe.sv:379` `default: eng_rd = 8'h00` | `rd_reg` has 4 bits and all 16 values have their own arm |
| expressions `pbe_bsync.sv:96`, `:103`, `pbe_engine.sv:484`, `pbe_line.sv:138`, `:208`, `tt_um_pbe.sv:601` | `_unused* = &{..., 1'b0}`: lint sinks for unused bits; an AND with a constant 0 is never 1 |
| expression `pbe_fifo.sv:63` `(mark==1) => 0` (a pop and a mark in one clock) | TX FIFOs: `tx_pop` needs `arg[7]` = 0 and `tx_mark` `arg[7:6]` = 2 in the same instruction (`pbe_engine.sv:555-556`), one instruction per clock; RX FIFOs tie `mark` to 0 (`tt_um_pbe.sv:520`) |
| expression `pbe_line.sv:445` `(drive==0) => 0` in `manch && tmid && drive` | the arm is in `T_RUN` when neither `boundary` nor `kick`; in `T_RUN` the transmitter drives in every clock but the kick clock: proven for any input sequence (`unreachable.py`, `line_drive`, ABC PDR) |
| toggles `tt_um_pbe.sv` `ui_in[7:6]`, `ena` | unused inputs (`_unused`, line 601); Tiny Tapeout holds `ena` high while the design is selected |
| toggles `tt_um_pbe.sv` `pc_copy` (48 bits) | `PC_COPIES` = 0 in the SRAM build (`tt_um_pbe.sv:439`): `assign pc_copy = '0` (`pbe_engine.sv:549`) |
| toggles `tt_um_pbe.sv` `g_eng[e].set2[15:11]`, `clr2[15:11]` | `{12'b0, 4 bits} << fbase` with `fbase` <= 7: bits above 10 are 0 |
| toggles `pbe_line.sv` `m_8p[2:0]`, `[23:19]`; `m_16p[3:0]`, `[23:20]`; `m_end[2:0]`, `[3]`, `[23:20]` | concatenations of `period_m1` with constant bits (`m_end[3]` is 1) |
| toggles `pbe_bsync.sv` `hdr_end[0]`, `[1]`, `[3]`, `[6]` | `hdr_end` is 18 or 38: those bits are 0, 1, 0, 0 in both |
| toggles `pbe_bsync.sv` `n8[2:0]`, `flast[1]` | `n8` is 0, 64 or DLC x 8; `flast` = `hdr_end` + 15 + `n8` = 33 or 53 plus a multiple of 8: bit 1 is 0 |
| toggles `pbe_bsync.sv` `start_w[2:1]`, `pbe_line.sv` `width[2:1]` | 1 or 8 |
| toggles `pbe_bsync.sv`, `pbe_line.sv` `run_n[2]` (1 -> 0) | 5 or 6: bit 2 is always 1 |
| toggles `pbe_bsync.sv` `need[0]`, `[1]` (1 -> 0), `[2]`, `[4]` | `need` = (`after` ? 3 : 11) + (`susp` ? 8 : 0), and `susp` is only set with `after`: 3 or 11, never 19: proven (`unreachable.py`, `bsync_need`, ABC PDR) |
| toggle `pbe_bsync.sv` `tleft[3]` | loaded with `width` - 1 (at most 7, LINECTL widths 1-8) and counted down |
| toggle `pbe_bsync.sv` `tec_add[9]` | TEC stops counting at bus-off (TEC > 255, at most 263); `tec_add` <= 271 |
| toggles `pbe_bsync.sv`, `pbe_line.sv` `sp_add[15]` | at most (65535 >> 2) + (65535 >> 3) = 0x5FFE |
| toggle `pbe_crc.sv` `mask[0]` (1 -> 0) | `(top << 1) - 1` has bit 0 set for every width (width 32: all ones) |

Both proofs: `python3 ../verify/coverage/unreachable.py` from `pbe_v1/` (OSS CAD Suite on PATH).
