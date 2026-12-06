# Getting started

From a fresh clone to a UART running on the chip's RTL in about five minutes, then the same on
the FPGA and on the Tiny Tapeout demo board, and one more protocol (I2C, SPI flash).

The simulation steps below were run as written on Ubuntu 24.04 with Python 3.13 (the times are
from that run). The FPGA and demo-board steps need hardware and Vivado, and have **not** been
run yet; they are marked.

## 1. Install the tools (about 2 minutes)

```sh
sudo apt-get update
sudo apt-get install -y iverilog verilator yosys micropython   # Icarus 12, Verilator 5.020
git clone https://github.com/ayushyadavnvs/jane_street.git
cd jane_street
python3 -m pip install -r verify/golden-model/differential/requirements.txt   # cocotb 2.0.1
```

(A virtual environment works too: `python3 -m venv .venv && .venv/bin/pip install -r ...`; then
use `.venv/bin/python3` below.)

## 2. Assemble a program (seconds)

Each engine has its own 256-word program memory. The assembler places each source at
`@engine:word` and writes one 512-line hex image (engine 0's words, then engine 1's):

```sh
mkdir -p pbe_v1/build
python3 pbe_v1/tools/pbe_asm.py -o pbe_v1/build/uart.hex \
    pbe_v1/programs/uart_tx.pbe@0:0 pbe_v1/programs/uart_rx.pbe@1:0
```

```
pbe_v1/programs/uart_tx.pbe: 8 words in engine 0 at 0..7
pbe_v1/programs/uart_rx.pbe: 8 words in engine 1 at 0..7
```

Read `pbe_v1/programs/uart_tx.pbe` (8 lines of code): the tick is half a bit, so every pair of
instructions is one bit. The instruction set is in `pbe_v1/README.md` and `docs/WRITEUP.md` §4.

## 3. Run the UART in simulation (about 5 seconds)

The host library `pbe` (in `host/`) has a simulation backend: the same Python code that drives
the FPGA drives the RTL (`src/`, the chip unchanged, plus the FPGA's AXI host peripheral) in
Icarus through cocotb. The library's own UART loopback test: engine 0 transmits on uio0, a wire
takes it to uio1, engine 1 receives.

```sh
cd host/tests
python3 run_sim.py test_basic -k uart_loopback
```

The end of the output:

```
INFO     cocotb.pbe_sim_top     UART loopback: 38 bytes at 1000000 baud
...
** test_basic.uart_loopback       PASS     1861567.20           3.45  **
test_basic: 8 test(s), 0 failed
```

(The Icarus warnings "constant selects in always_* processes are not currently supported" are
harmless. "8 test(s)" counts the module's tests; the other 7 are skipped by `-k`.)

### Your own script

Save this as `host/tests/my_uart.py`. Inside the `body()` function is ordinary blocking code:
the same calls work on the FPGA and on the demo board.

```python
import cocotb
from pbe import Image, protocols
from pbe.backends import sim


@cocotb.test()
async def hello(dut):
    sim.init_pins(dut, 0xFF)
    await sim.wait_reset(dut)
    dut.loop01.value = 1                      # a wire from uio0 to uio1

    def body():                               # ordinary blocking library code
        chip = sim.open(dut)
        chip.load(Image.assemble("uart_tx@0:0", "uart_rx@1:0"))
        protocols.uart_tx(chip, 0, pin=0, baud=1_000_000)
        protocols.uart_rx(chip, 1, pin=1, baud=1_000_000)
        chip.run(e0=True, e1=True)
        chip.engine(0).send(b"hello")
        return chip.engine(1).recv(5, timeout=0.001)

    got = await sim.run_blocking(body)
    dut._log.info("received %r", got)
    assert got == b"hello"
```

```sh
python3 run_sim.py my_uart          # still in host/tests
```

```
INFO     cocotb.pbe_sim_top     received b'hello'
** my_uart.hello                  PASS     1404235.50           3.21  **
my_uart: 1 test(s), 0 failed
```

`Image.assemble` runs the assembler for you (a bare name is looked up in `pbe_v1/programs`);
`Image.from_hex("pbe_v1/build/uart.hex")` loads the image from step 2 instead.
`protocols.uart_tx` computes the engine's settings (`CLKDIV` for the baud rate, pin base, bit
order) from the clock. The simulated time is short (a few ms), so the test uses 1 Mbaud.
The wiring of the simulation top (`dut.loop01`, `dut.jumpers`) is in `fpga/sim/pbe_sim_top.sv`.

## 4. One more protocol: I2C and SPI flash (about 5 seconds each)

The examples in `host/examples/` are the scripts that run on the boards. Their tests run them
against device models in simulation:

```sh
python3 run_sim.py test_examples -k i2c_eeprom       # i2c.py against a 24C02 EEPROM model
python3 run_sim.py test_examples -k spi_flash_jedec  # spi_flash.py; engine 1 plays the flash
```

```
INFO     cocotb.pbe_sim_top     24C02 model: 9 STARTs, 8 STOPs; write/read back ok
INFO     cocotb.pbe_sim_top     JEDEC ID ef 40 18; the emulated flash saw 9f000000
```

The I2C test runs `i2c_ctrl.pbe` on engine 1 at 400 kHz: an address scan, a 10-byte write
across an EEPROM page boundary, and the read back. The SPI test is two protocols on one chip:
engine 0 runs the SPI controller (`spi_ctrl.pbe`), engine 1 the SPI peripheral
(`spi_periph.pbe`) answering as a W25Q128 would, with the two sets of pins wired together.

## 5. The design's own test suite (40 minutes to an hour)

```sh
cd ../../pbe_v1          # from host/tests
make test; echo "exit $?"            # every testbench (32), the model, the smoke differential
make test-verilator                  # the unit benches under Verilator and Icarus, identical logs
make test-blind                      # only the blind benchmark (DMX512 ... MDIO)
```

`make test` exits non-zero on any failure. Waveforms: each bench's `vvp` command in
`pbe_v1/Makefile` takes `+vcd`.

The host library's whole suite (`make -C host test`, about 3 minutes) runs 16 cocotb tests,
the zynq backend without a board, and the RP2350 module under MicroPython.

## 6. On the FPGA (needs Vivado and a board; not run yet)

Full plan, wiring and parts: `fpga/README.md`. In short:

```sh
# on a PC with Vivado 2022.2 or later and the board files
fpga/build.sh kv260                 # or zedboard -> fpga/build/<board>/pbe_<board>.bit/.bin

# on the board's Linux, with host/ and pbe_v1/ copied over
sudo fpgautil -b pbe_kv260.bin
cd host/examples
sudo PYTHONPATH=.. python3 uart.py --loopback                      # KV260; wire uio0 to uio1
sudo PYTHONPATH=.. python3 uart.py --loopback --base 0x43c00000    # ZedBoard
sudo PYTHONPATH=.. python3 i2c.py --scan                           # 4.7 kΩ pull-ups on uio4/uio5
```

The code is the same as in step 3 with `chip = pbe.connect("zynq")` in place of
`sim.open(dut)`. Status: the Vivado build scripts were fixed after the first two builds
(BUG-197, BUG-198); a full build and the board bring-up are still to do.

## 7. On the Tiny Tapeout demo board (needs the chip; not run yet)

The RP2350 on the demo board runs MicroPython. Copy the library and an image
(`host/micropython/README.md`):

```sh
mpremote mkdir :/lib/pbe
for f in __init__ chip image port protocols regs; do mpremote cp host/pbe/$f.py :/lib/pbe/$f.py; done
mpremote cp host/micropython/pbe_tt.py :/lib/pbe_tt.py
python3 pbe_v1/tools/pbe_asm.py -o uart.hex pbe_v1/programs/uart_tx.pbe@0:0 pbe_v1/programs/uart_rx.pbe@1:0
mpremote cp uart.hex :uart.hex
```

On the board:

```python
import pbe_tt
from pbe import Image, protocols
chip = pbe_tt.open()                    # select the design, clock 60 MHz, reset
chip.load(Image.from_hex("uart.hex"))
protocols.uart_tx(chip, 0, 0, 115200)   # uio0 = GPIO25 on the demo board
protocols.uart_rx(chip, 1, 1, 115200)
chip.run(e0=True, e1=True)
chip.engine(0).send(b"hi")
# after using another design, the program must be loaded again:
pbe_tt.reselect(chip)                   # select ours again and reload everything
```

What can be checked without a board: the same modules under MicroPython's Unix port against a
fake chip, and the bit-banged port against the RTL:

```sh
cd host && make test-upy                      # (from the repository root) prints PASS twice
cd tests && python3 run_sim.py test_rp2350    # pbe_tt's bit-banging driving the RTL pin by pin
```

## Where next

- `docs/WRITEUP.md`: the architecture, the evidence, the limits.
- `pbe_v1/README.md`: every register, instruction and program's host protocol.
- `docs/BOARD_PARTS.md`: what each protocol needs on the board.
- `host/README.md`: the library's API and the examples.
