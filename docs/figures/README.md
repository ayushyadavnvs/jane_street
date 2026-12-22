# docs/figures

The figures of [`docs/WRITEUP.md`](../WRITEUP.md) and the website.

| Files | Made by | From |
|---|---|---|
| `chip.svg`, `engine.svg`, `instruction.svg` | `extract.py` (`make diagrams`) | the block diagrams in `diagrams/pbe-diagrams.html` |
| `wave_*.svg` | `waves.py` (`make`) | the testbenches of `pbe_v1/test`, simulated (D142) |

## Waveforms from simulation

`make -C docs/figures` builds every waveform figure and then runs the decoder self-check; it
takes a few minutes, most of it `tb_pbe`. It needs Icarus Verilog 12 and Python 3.

1. `wavesim.py` compiles a bench exactly as `pbe_v1/Makefile`'s `make test` does (the same
   sources, the SRAM model, `-DFUNCTIONAL`) plus one extra top-level module, `fig_dump`, written
   to `build/`, that `$dumpvars` the pins (and for Ethernet the RX FIFO push) through
   hierarchical references. The bench and its checks are unchanged. If the bench exits non-zero
   or prints FAIL, the build stops: every figure is a passing run.
2. `decode.py` reads the protocol fields back from the dumped pins: CAN (destuffing, ID, DLC,
   data, CRC, ACK), USB low speed (NRZI, unstuffing, PID, address, data, CRC16, EOP), Manchester,
   I2C, SPI and UART. They are written from the specifications and read only the wires.
3. `wavesvg.py` draws the traces, the decoded fields and the markers as SVG on a light panel, so
   a figure reads the same on a light or a dark page.
4. `make check` (`waves.py --check`) compares the decoders with values the benches send (the CAN
   frames of scenario 6, the USB requests, the I2C transactions of test 3).

| Figure | Bench (run as) | Shows |
|---|---|---|
| `wave_usb.svg` | `tb_usb` | A GET_DESCRIPTOR control transfer: SETUP, DATA0, ACK; IN, NAK, IN, DATA1, ACK |
| `wave_ethernet.svg` | `tb_eth` | 10BASE-T: preamble, SFD and address on TD+/TD-; FCS and TP_IDL; a received frame and the bytes pushed into the RX FIFO |
| `wave_can_arbitration.svg` | `tb_can +ONLY=two` | Engines 0 and 1 as CAN nodes: arbitration 0x400 over 0x401, then the whole frame and its ACK |
| `wave_can_error.svg` | `tb_can +ONLY=biterr` | A forced bit error, both error flags, the delimiter and the resent frame |
| `wave_i2c_spi.svg` | `tb_pbe` | An I2C write, a read with repeated START, and an SPI mode-0 exchange |
| `wave_concurrent.svg` | `tb_pbe` | UART on engine 0 and I2C on engine 1 at the same time |
| `wave_dshot.svg` | `tb_dshot` | One DShot600 frame from the blind benchmark |
