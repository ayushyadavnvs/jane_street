# Host software for the Programmable Bit Engine

One Python API (`pbe`) for the chip, over three backends (D122):

| Backend | Where | How |
|---|---|---|
| `zynq` | Linux on the KV260 / ZedBoard ARM cores | `pbe_axi_host` (fpga/) through UIO or `/dev/mem`; no PYNQ |
| `sim` | a PC, in CI | the RTL (`pbe_axi_host` + the chip) in Icarus via cocotb (D120) |
| RP2350 | the Tiny Tapeout demo board | `micropython/pbe_tt.py` (D128), the same `pbe` modules |

```python
import pbe
from pbe import Image, protocols

chip = pbe.connect("zynq")                      # or pbe_tt.open() on the demo board
chip.load(Image.assemble("uart_tx@0:0", "uart_rx@1:0"))   # or Image.from_hex("x.hex")
protocols.uart_tx(chip, 0, pin=0, baud=115200)
protocols.uart_rx(chip, 1, pin=1, baud=115200)
chip.run(e0=True, e1=True)
chip.engine(0).send(b"hello")
print(chip.engine(1).recv(5, timeout=0.1))
if chip.lost_state():                           # reset, or the design was deselected
    chip.reload()                               # programs, settings, quad mode, running engines
```

## The API (`pbe/chip.py`)

- `Pbe(port)`: `write(addr, *bytes)`, `read(addr, n)` (one transaction each; auto-increment, or
  streaming at 0x07/0x16/0x26), `load(image, engines, verify)`, `write_program(e, word, words)`,
  `run(e0=, e1=)`, `stop_all()`, `pin_owner(mask)`, `pins()`, `status()`, `counts()`, `flags()`,
  `flags_set/clear(mask)`, `irq_pending()`, `irq_clear()`, `wait_irq(timeout)`, `set_quad(on)`,
  `recover()`, `reset(forget)`, `lost_state()`, `reload()`, `ensure()`.
- `chip.engine(e)`: `configure(clkdiv=, pin_base=, jmp_pin=, shift=, start_pc=, flag_base=,
  crc_poly=, crc_cfg=, crc_cfg2=, timeout=, line_cfg=, line=, sync=, crc_good=, line2=)`,
  `settings()`, `start()`, `stop()`, `restart()`, `send(data)` (waits for room), `stream(data)`
  (one burst with hardware flow control), `recv(n, timeout)`, `recv_available()`,
  `wait_tx_empty()`, `flush()`, `tx_flush()`, `status()`, `clear_status(bits)`, `crc()`,
  `can_counters()`, `flag_set/clear/flag(n)` (engine-relative), `link(on, flush)`.
- `Image`: `from_hex(path)`, `from_hex_text(text)`, `assemble("prog@engine:word", ...)` (runs
  `pbe_v1/tools/pbe_asm.py`; a bare name is looked up in `pbe_v1/programs`).
- `regs`: the register map; `protocols`: each program's settings (`pbe_v1/README.md`).
- The FPGA port (`pbe.axi.AxiHostPort`) adds `set_sck_hz/div`, `set_flow`, `set_drain`,
  `drain_read`, `set_ext_host`, `timer`, `pins`.

## Examples (`examples/`, each `--help`)

| Script | Protocol | Device |
|---|---|---|
| `uart.py` | UART | loopback wire, or a USB-serial adapter |
| `spi_flash.py` | SPI mode 0 | W25Q flash: JEDEC ID, read, erase/program |
| `i2c.py` | I2C | scan, 24C02 EEPROM, BME280 |
| `onewire_ds18b20.py` | 1-Wire | DS18B20 (ROM, temperature, both CRC checks) |
| `can.py` | CAN 2.0A | SN65HVD230 + a CANable: send, monitor, error counters |
| `usb_device.py` | USB low speed | enumerated by Linux on the KV260's hub (D121) |
| `ethernet.py` | 10BASE-T | TX to Wireshark, RX, an ARP/ping responder |
| `bridge.py` | UART <-> I2C bridge | set up, then a 24C02 tested from a serial port with the host idle |
| `two_protocols.py` | I2C + UART | EEPROM rounds printed on a PC terminal |
| `pin_finder.py` | UART | which Pmod pin is which uio (KV260 bring-up) |

Wiring and the bring-up order: `fpga/README.md`.

## Tests

```sh
make test          # all below
make test-unit     # the zynq backend without a board (a file as /dev/mem, a fake sysfs)
make test-host     # 17 cocotb tests against the RTL, about 5 minutes
make test-upy      # the RP2350's modules under MicroPython (Unix port) and CPython
```

`tests/run_sim.py [module] [-k name]` runs one module or test; `PBE_AXI_TRACE=1` prints
`pbe_axi_host`'s transactions. What runs against what:

| Test | Checks |
|---|---|
| `test_basic` | registers and readback, program load (words checked in the memories), UART loopback, quad mode, reload after a reset, long transactions and 1 MHz SCK, XFER while busy, IRQ, flow control, drain |
| `test_usb` | `usb_device.py` enumerated by tb_usb's host model (all of tb_usb's steps) |
| `test_examples` | `spi_flash.py` against engine 1 as a flash; `i2c.py` and `two_protocols.py` against a 24C02 model with a UART monitor; `bridge.py` from a UART terminal, CS_n checked idle; `can.py` two nodes and no-ACK to error-passive; `ethernet.py` TX→RX loop with ARP and ping |
| `test_rp2350` | `micropython/pbe_tt.py`'s bit-banging port driving the RTL pin by pin |
| `upy_smoke.py` | the shared modules and `pbe_tt` under MicroPython |

Not covered in simulation: 1-Wire (the program is tested by tb_pbe's DS18B20 models; the
example's host code only on hardware), the `zynq` backend's mmap (three lines), UIO interrupts.
