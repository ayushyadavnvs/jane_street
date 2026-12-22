# Testing the chip on the KV260, step by step

For the person at the bench. You need no Vivado and no knowledge of the design: load a ready-made
design onto the KV260, wire one device at a time, run one script and save its output. The full
plan, with the reasons, is in [`README.md`](README.md); if the two differ, ask Ayush.

The design builds and passes in simulation, but it had not run on a board when this was written.
Expect some debugging in steps 1 to 3.

## Rules

- **3.3 V only.** Set the USB-serial adapter's jumper to 3.3 V. Never connect 5 V to the Pmod.
- **Power off to change wires:** `sudo poweroff`, wait, unplug the supply. Then load the design
  again (step 2): it is lost at every power-off or reboot.
- **Never run a test before the design is loaded.** The board can freeze; if it does, power it off
  and on and load the design.
- **Connect all grounds:** board, device and adapter.
- **If a test fails:** run it once more, then stop. Save the output and a photo of the wiring and
  send them to Ayush. Do not change the code.

## What you need

| For | Parts |
|---|---|
| Everything | KV260 with its 12 V supply, microSD card (16 GB or more), micro-USB cable, Ethernet cable and internet, breadboard, jumper wires (male-to-male for the Pmod), multimeter |
| UART and bridge | USB-serial adapter set to 3.3 V, and its cable |
| SPI | W25Q64 flash module |
| I2C and bridge | The I2C device (**ask Ayush which one**), 2 × 4.7 kΩ if it has no pull-ups |
| 1-Wire | DS18B20, 1 × 4.7 kΩ |
| USB | A USB-A cable to cut (with data wires), 2 × 27 Ω, 1 × 1.5 kΩ |
| Helpful | A logic analyser, 8 channels at 24 MS/s |

You also need the file `pbe_kv260_firmware.tar.gz` from Ayush. It is not in the repository.

## The Pmod connector

Looking into the connector (J2), top row first:

| Row | Pin: signal |
|---|---|
| Top | 1: uio0, 2: uio1, 3: uio2, 4: uio3, 5: GND, 6: 3.3 V |
| Bottom | 7: uio4, 8: uio5, 9: uio6, 10: uio7, 11: GND, 12: 3.3 V |

Some KV260 guides number the same pins in a zigzag. Before the first wire, find the power pins with
the multimeter: 3.3 V at the end of each row, GND next to it. Pin 1 is at the other end of the top
row. Never connect a 3.3 V pin to a GND pin. The signal order is confirmed in step 4.

## 1. Boot Ubuntu 22.04

If the board already boots Ubuntu 22.04, go to 3. PYNQ is not needed.

1. Write the Kria Ubuntu **22.04** image (from <https://ubuntu.com/download/amd>, not 24.04) to the
   microSD card, for example with Raspberry Pi Imager.
2. Put in the card, connect Ethernet, and connect micro-USB (J4) to your PC. Plug in the supply.
3. Open the serial console on the PC: `picocom -b 115200 /dev/ttyUSB1` (try the other `ttyUSB`
   ports if it stays silent). Log in as `ubuntu`, password `ubuntu`, and set a new password.
4. `ip a` shows the board's address. From now on you can use `ssh ubuntu@<address>`.

If it does not boot, the board's boot firmware may be too old: Ubuntu 22.04 does not boot with the
2021.1 firmware and needs the 2022.1 one.
See [AMD's boot guide](https://xilinx.github.io/kria-apps-docs/kv260/2022.1/build/html/docs/kria_starterkit_linux_boot.html).

## 2. Load the design

Once, on the PC: `scp pbe_kv260_firmware.tar.gz ubuntu@<address>:~`. Then on the board:

```sh
cd ~
git clone --depth 1 -b feature/fpga-bringup https://github.com/ayushyadavnvs/jane_street.git
sudo tar -C /lib/firmware/xilinx --no-same-owner -xzf pbe_kv260_firmware.tar.gz
cat /lib/firmware/xilinx/pbe/BUILD_INFO.txt
```

**After every boot:**

```sh
sudo xmutil unloadapp
sudo xmutil loadapp pbe
sudo xmutil listapps          # pbe must be shown as active
cd ~/jane_street/host/examples
mkdir -p ~/evidence
```

Then check that Linux can talk to the design (no wires needed):

```sh
sudo PYTHONPATH=.. python3 -c "import pbe; print('PASS, version', hex(pbe.connect('zynq').port.version))"
```

**Pass:** `PASS, version 0x10000`. If `xmutil` is not found or the load fails, send the output and the
last lines of `sudo dmesg`.

## Running and recording a test

Every test below is run like this, which also saves the output (change the file name each time):

```sh
sudo PYTHONPATH=.. python3 -u uart.py --loopback 2>&1 | tee ~/evidence/03-uart-loopback.txt
```

The steps show only the part after `python3 -u`. For each test keep the saved output, a photo of the
wiring and, if you have the logic analyser, a capture.

## 3. UART loopback (one wire)

- **Wire:** uio0 to uio1.
- **Run:** `uart.py --loopback`, then `uart.py --loopback --baud 1000000`.
- **Pass:** both print `PASS (256 bytes)`.
- **Then 100 resets** (each run resets the chip): this must print 100.

```sh
for i in $(seq 100); do sudo PYTHONPATH=.. python3 uart.py --loopback; done | tee ~/evidence/03-resets.txt | grep -c PASS
```

## 4. Pin check (USB-serial adapter)

Do this before wiring any device: everything after it depends on the pin order.

- **Wire:** adapter GND to a Pmod GND; adapter RXD to the pin being checked. Leave the adapter's
  VCC unconnected, here and in every later step. Plug the adapter into the PC.
- **PC:** `picocom -b 115200 /dev/ttyUSB0` (check the port name with `ls /dev/ttyUSB*`; the board's
  own console uses some too).
- **Run:** `pin_finder.py`, and move the RXD wire from pin to pin. Stop with Ctrl-C.
- **Pass:** each pin prints its own name about every 8 seconds, `uio[0]` on pin 1 to `uio[7]` on
  pin 10, as in the table above. If the order differs, stop and tell Ayush.

## 5. UART to the PC

- **Wire:** uio0 to adapter RXD, uio1 to adapter TXD, GND to GND.
- **Run:** `uart.py`, with picocom open on the PC.
- **Pass:** a line typed on either side appears correctly on the other. On the board, press Enter to
  send. Stop with Ctrl-D.

## 6. SPI flash

- **Wire:** uio0 to CLK, uio1 to DI, uio2 to DO, uio3 to CS; VCC to 3.3 V, GND to GND. If the module
  has WP and HOLD pins, connect them to 3.3 V.
- **Run:** `spi_flash.py`, then `spi_flash.py --write 0x10000` (this erases that part of the flash).
- **Pass:** `JEDEC ID: ef 40 17`, then `program/read back: PASS`. Another ID that starts with `ef` is
  fine, but note it.

## 7. I2C

**Wait for Ayush to say which device to use.** The scan works with any of them.

- **Wire:** uio4 to SDA, uio5 to SCL; VCC to 3.3 V, GND to GND. Add 4.7 kΩ from SDA to 3.3 V and from
  SCL to 3.3 V, unless the module has its own pull-ups.
- **Run:** `i2c.py --scan`.
- **Pass:** the device's address is listed (EEPROM: 50, a 24C04 also 51; MPU sensors: 68 or 69;
  BME280: 76 or 77).
- **EEPROM only:** connect WP (and A0-A2, if present) to GND, then run `i2c.py --eeprom` and
  `i2c.py --eeprom --fast`. **Pass:** `24C02 write/read back: PASS`.

## 8. UART to I2C bridge (EEPROM only for now)

**Do not run this with a sensor:** the test writes to the device and would change its settings.

- **Wire:** the adapter as in step 5, but plugged into a **KV260 USB port**. The I2C device moves:
  **uio2 to SDA, uio3 to SCL**, with the same pull-ups.
- **Run:** `ls /dev/ttyUSB*` to find the adapter, then `bridge.py --serial /dev/ttyUSB0`.
- **Pass:** `PASS: 250 rounds written and read back, 1000 commands`.

## 9. 1-Wire temperature sensor

- **Wire:** DS18B20 data to uio2, VDD to 3.3 V, GND to GND, 4.7 kΩ from data to 3.3 V.
- **Run:** `onewire_ds18b20.py -n 100`. Hold the sensor between your fingers for part of it.
- **Pass:** the ROM starts with `28`, 100 readings, and the temperature rises while you hold it.

## 10. USB low speed

- **Cable:** cut it and keep the USB-A end. Usual colours are red 5 V, black GND, white D-, green D+,
  but check them with the multimeter. **Insulate the red wire and leave it unconnected.**
- **Wire:** uio0 through 27 Ω to D-; uio1 through 27 Ω to D+; 1.5 kΩ from uio0 to 3.3 V; black to GND.
  Keep the wires short. Do not plug it in yet.
- **Run:** `usb_device.py`. Then plug the cable into a KV260 USB port. In a second SSH window:
  `lsusb -v -d 1234:5678 2>&1 | tee ~/evidence/10-lsusb.txt` and
  `sudo dmesg | tail -40 | tee ~/evidence/10-dmesg.txt`.
- **Pass:** `lsusb` shows `1234:5678`, and shows it again after each of 20 unplug-and-replug rounds.
  Record a short video of this one.
- **`error -71` in `dmesg`:** check the 1.5 kΩ (it must be on the D- side) and that D- and D+ are not
  swapped.

## Not yet

CAN (no parts), Ethernet (the circuit in `README.md` is being corrected: do not build it), the
overnight run (after the I2C device is chosen) and the ZedBoard.

## Send back

A zip of `~/evidence`, the photos and captures, `BUILD_INFO.txt`, and this table filled in:

| Step | Pass or fail | Notes |
|---|---|---|
| 2. Load and version | | |
| 3. UART loopback, 100 resets | | |
| 4. Pin check | | |
| 5. UART to the PC | | |
| 6. SPI flash | | |
| 7. I2C | | |
| 8. Bridge | | |
| 9. 1-Wire | | |
| 10. USB | | |
