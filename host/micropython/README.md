# The chip on the Tiny Tapeout demo board (RP2350), in MicroPython

`pbe_tt.py` (D128) gives the same `pbe` API on the demo board. Files to copy (with `mpremote`):

```sh
mpremote mkdir :/lib/pbe
for f in __init__ chip image port protocols regs; do mpremote cp host/pbe/$f.py :/lib/pbe/$f.py; done
mpremote cp host/micropython/pbe_tt.py :/lib/pbe_tt.py
python3 pbe_v1/tools/pbe_asm.py -o uart.hex pbe_v1/programs/uart_tx.pbe@0:0 pbe_v1/programs/uart_rx.pbe@1:0
mpremote cp uart.hex :uart.hex
```

(`pbe/__init__.py` imports the backends only when `pbe.connect` is called, so the board needs
none of them.) On the board:

```python
import pbe_tt
from pbe import Image, protocols
chip = pbe_tt.open()              # select tt_um_ayushyadavnvs_pbe, clock 60 MHz, reset
chip.load(Image.from_hex("uart.hex"))
protocols.uart_tx(chip, 0, 0, 115200)   # uio0 = GPIO25 on the demo board's header
protocols.uart_rx(chip, 1, 1, 115200)
chip.run(e0=True, e1=True)
chip.engine(0).send(b"hi")
# ... after using another design:
pbe_tt.reselect(chip)             # select ours again and reload everything
```

- Pins (TT firmware, `gpio_map_dbv3.py`): SCK GPIO17, CS_n 18, MOSI/D0 19, D1-D3 20-22;
  MISO/Q0 33, IRQ/Q1 34, Q2-Q3 35-36, TX full 39-40; uio 25-32 (inputs here); clock 16; reset 14.
- Speed: bit-banged SCK is slow (a few hundred kHz); `chip.set_quad(True)` quadruples it;
  `pbe_tt.open(pio=True)` tries a PIO SPI (single lane) and falls back if it cannot.
- `half_period_us`: slow the bit-banging down if the design's clock is low (SCK ≤ clk / 8).
- Not confirmed without a board: the PIO path, the SDK's clock at 60 MHz, the power-down of a
  deselected design (see `fpga/README.md`, "RP2350 demo board").
- Before silicon: a Raspberry Pi Pico wired to the ZedBoard's JD (inputs) and JB (outputs), with
  `pbe_axi_host` in EXT_HOST mode (D127), runs this module against the FPGA; give
  `Rp2350Pins`-like pins with the Pico's GPIO numbers.

Tested: `host/tests/test_rp2350.py` (the bit-banging against the RTL) and
`host/tests/upy_smoke.py` (under MicroPython 1.22).
