#!/usr/bin/env python3
"""USB low-speed device: usb_dev.pbe on one engine, its firmware here (D121).

The engine answers every token itself (ACK, NAK, STALL, the CRCs, the bit stuffing); this
firmware answers the control requests through the host port: descriptors, SET_ADDRESS (it
rewrites the address in the running program), SET_CONFIGURATION, GET_STATUS, a vendor write
and read, STALL for the rest; it sends an IN packet again when the host's ACK is lost, and
handles a bus reset. It is pbe_v1/test/tb_usb.sv's firmware model ported to Python, record for
record (the host protocol is in pbe_v1/README.md, "USB low-speed device host protocol").

Wiring (fpga/README.md): D- = pin base (with a 1.5 kohm pull-up to 3.3 V), D+ = pin base + 1,
each through 27-33 ohm. On the KV260, plug the cable into the board's own USB hub and run

    sudo python3 usb_device.py            # then: lsusb -> 1234:5678, dmesg

The same code runs in simulation against tb_usb's USB host model (host/tests/test_usb.py).
"""
import sys

from pbe import Image, protocols, regs as R

DEV_DESC = bytes([0x12, 0x01, 0x10, 0x01, 0xFF, 0x00, 0x00, 0x08, 0x34, 0x12,
                  0x78, 0x56, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01])
CFG_DESC = bytes([0x09, 0x02, 0x12, 0x00, 0x01, 0x01, 0x00, 0x80, 0x32,
                  0x09, 0x04, 0x00, 0x00, 0x00, 0xFF, 0x00, 0x00, 0x00])

PID_DATA0, PID_DATA1 = 0xC3, 0x4B
REC_ACK = 0xD2


def usb_tok(addr, ep):
    """Token bytes 2 and 3 (16 bits, low byte first on the wire) for an address and endpoint:
    the 11 bits and their CRC5 (poly 0x05, init all ones, inverted)."""
    v = (ep << 7) | addr
    c = 0x1F
    for k in range(11):
        bit = (v >> k) & 1
        top = (c >> 4) & 1
        c = ((c << 1) & 0x1F) ^ (0x05 if bit ^ top else 0)
    f = 0
    for k in range(5):
        f |= (((~c) >> (4 - k)) & 1) << k
    return (f << 11) | v


assert usb_tok(0, 0) == 0x1000  # docs/USB_NOTES.md


class UsbDevice:
    def __init__(self, chip, engine=0, pin_base=0, dev_desc=DEV_DESC, cfg_desc=CFG_DESC,
                 strings=None, log=None):
        self.chip = chip
        self.e = engine
        self.eng = chip.engine(engine)
        self.pin_base = pin_base
        self.dev_desc = bytes(dev_desc)
        self.cfg_desc = bytes(cfg_desc)
        self.strings = strings or {}
        self.log = log or (lambda *a: None)
        self.address = 0
        self.configuration = 0
        self.vendor_mem = bytearray()
        # counters (as tb_usb's)
        self.setups = self.bad = self.acks = self.resends = self.resets = self.records = 0
        self.max_pile = 0
        self._forget()

    def _forget(self):
        self.tx = bytearray()      # the rest of the reply
        self.want = 0
        self.sent = 0
        self.toggle = 1
        self.reading = self.writing = self.zlp = self.set_addr = False
        self.addr_pending = 0
        self.vlen = 0
        self.last = b""            # the IN packet in the TX FIFO, kept until it is ACKed
        self.unacked = False
        self.drained_at = None
        self.in_reset = False

    # ---- setup ----
    def start(self, start_pc=0):
        img = Image.assemble("usb_dev@%d:%d" % (self.e, start_pc))
        self.chip.load(img, engines=(self.e,))
        protocols.usb_device(self.chip, self.e, self.pin_base, start_pc=start_pc)
        self.start_pc = start_pc
        self.eng.start()
        self.next_poll = self.chip.port.now()

    # ---- the engine's program: the address in words 6 and 9 ----
    def _set_program_address(self, addr):
        t = usb_tok(addr, 0)
        self.chip.write_program(self.e, self.start_pc + 6, [0x9000 | ((t & 0xFF) << 4)])
        self.chip.write_program(self.e, self.start_pc + 9, [0x9000 | ((t >> 8) << 4)])
        self.address = addr

    # ---- IN packets ----
    def _put(self):
        self.chip.write(R.fifo(self.e), self.last)
        self.unacked = True
        self.drained_at = None
        self.eng.flag_set(0)

    def _queue(self):
        n = min(len(self.tx), 8)
        pkt = bytes([PID_DATA1 if self.toggle else PID_DATA0]) + bytes(self.tx[:n])
        del self.tx[:n]
        self.sent += n
        self.zlp = False
        self.toggle ^= 1
        self.last = pkt
        self._put()

    def _status_zlp(self):
        self.tx = bytearray()
        self.toggle = 1
        self.reading = False
        self._queue()

    def _reply(self, data):
        self.tx = bytearray(data[:self.want])
        self.reading = True
        self.sent = 0
        self.toggle = 1
        self._queue()

    # ---- records ----
    def _setup(self, rec):
        rt, rq, wvl, wvh = rec[2], rec[3], rec[4], rec[5]
        wix = rec[6] | (rec[7] << 8)
        self.want = rec[8] | (rec[9] << 8)
        self.setups += 1
        self.chip.write(R.TX_FLUSH, 1 << self.e)  # a stale reply; not the RX FIFO
        self.unacked = False
        self.eng.flag_clear(0)
        self.eng.flag_clear(1)
        self.writing = self.reading = False
        self.log("SETUP %02x %02x %02x%02x %04x len %d" % (rt, rq, wvh, wvl, wix, self.want))
        if rt == 0x80 and rq == 0x06 and wvh in (1, 2):          # GET_DESCRIPTOR
            self._reply(self.dev_desc if wvh == 1 else self.cfg_desc)
        elif rt == 0x80 and rq == 0x06 and wvh == 3 and wvl in self.strings:
            self._reply(self.strings[wvl])
        elif rt == 0x00 and rq == 0x05:                           # SET_ADDRESS, after the status stage
            self.addr_pending = wvl & 0x7F
            self.set_addr = True
            self._status_zlp()
        elif rt == 0x00 and rq == 0x09:                           # SET_CONFIGURATION
            self.configuration = wvl
            self._status_zlp()
        elif rt == 0x80 and rq == 0x08:                           # GET_CONFIGURATION
            self._reply(bytes([self.configuration]))
        elif rt in (0x80, 0x81, 0x82) and rq == 0x00:             # GET_STATUS
            self._reply(b"\x00\x00")
        elif rt == 0x40 and rq == 0x01:                           # vendor write: data follows
            self.writing = True
            self.vlen = self.want
            self.vendor_mem = bytearray()
        elif rt == 0xC0 and rq == 0x02:                           # vendor read: reversed + 0x55
            self._reply(bytes(reversed(self.vendor_mem)) + b"\x55")
        else:
            self.eng.flag_set(1)                                  # STALL

    def _record(self, rec):
        self.records += 1
        if len(rec) == 1 and rec[0] == REC_ACK:                   # the host ACKed our IN packet
            self.acks += 1
            self.unacked = False
            self.eng.flag_clear(0)
            if self.set_addr:
                self._set_program_address(self.addr_pending)
                self.set_addr = False
                self.log("address %d" % self.address)
            elif self.reading and (self.tx or (self.sent % 8 == 0 and self.sent < self.want
                                               and not self.zlp)):
                self._queue()
            return
        st = rec[-1]
        if not st & R.ST_CRC_OK or st & R.ST_LINE_ERR:            # not ACKed: the host resends
            self.bad += 1
        elif rec[0] == 0x2D and len(rec) == 14:
            self._setup(rec)
        elif rec[0] == 0xE1 and self.writing:
            self.vendor_mem += bytes(rec[2:len(rec) - 4])
            if len(self.vendor_mem) >= self.vlen:
                self.writing = False
                self._status_zlp()

    @staticmethod
    def split_records(buf):
        """Split the RX FIFO's bytes into records, from the end: a status byte is below 0x20,
        the byte before it is 255 - n; an ACK record is the single byte 0xD2."""
        ends = []
        j = len(buf) - 1
        while j >= 0:
            ends.insert(0, j)
            if buf[j] == REC_ACK:
                j -= 1
            else:
                c = 255 - buf[j - 1]
                j = j - 1 - c - 3                                 # [tag] [pid] [c bytes] [count] [status]
        if j != -1:
            raise ValueError("%d bytes do not split into records" % len(buf))
        out, start = [], 0
        for end in ends:
            out.append(bytes(buf[start:end + 1]))
            start = end + 1
        return out

    def _service_irq(self):
        c = self.chip
        c.irq_clear(1 << self.e)       # first: a record arriving meanwhile raises it again
        buf = self.eng.recv_available()
        self.eng.flag_clear(2)
        if not buf:
            return
        recs = self.split_records(buf)
        self.max_pile = max(self.max_pile, len(recs))
        for rec in recs:
            self._record(rec)

    def _bus_reset(self):
        self._set_program_address(0)
        self.chip.write(R.TX_FLUSH, 1 << self.e)
        self.chip.flags_clear(sum(1 << self.eng._phys(n) for n in range(3)))  # FLAG0-2
        self._forget()
        self.in_reset = True
        self.configuration = 0
        self.resets += 1
        self.log("bus reset")

    def _poll(self):
        port = self.chip.port
        p = (self.chip.pins() >> self.pin_base) & 3
        if p == 0:                     # SE0: a reset if it lasts 2.5 us (an EOP is 1.33 us)
            t = port.now()
            p = (self.chip.pins() >> self.pin_base) & 3
            while p == 0 and port.now() - t < 2.5e-6:
                p = (self.chip.pins() >> self.pin_base) & 3
            if p == 0:
                if not self.in_reset:
                    self._bus_reset()
                self.in_reset = True
                return
        self.in_reset = False
        if self.unacked:
            if self.eng.tx_count() != 0:
                self.drained_at = None
            elif self.drained_at is None:
                self.drained_at = port.now()
            elif port.now() - self.drained_at >= 100e-6 and not port.irq():
                self.resends += 1         # the host's ACK was lost: the same packet again
                self._put()

    def step(self, poll_s=50e-6):
        """One turn of the main loop: records if IRQ, else the timer every poll_s."""
        port = self.chip.port
        wait = max(0.0, self.next_poll - port.now())
        if port.wait_irq(wait):
            self._service_irq()
        if port.now() >= self.next_poll:
            self.next_poll = port.now() + poll_s
            self._poll()

    def run(self, until=None):
        while until is None or not until():
            self.step()


def main():
    import argparse
    import pbe
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", type=int, default=0)
    ap.add_argument("--pin", type=int, default=0, help="D- pin (D+ is the next)")
    a = ap.parse_args()
    chip = pbe.connect("zynq")
    dev = UsbDevice(chip, a.engine, a.pin, log=lambda s: print(s, flush=True),
                    strings={0: b"\x04\x03\x09\x04"})
    dev.start()
    print("USB device running: plug it in; Ctrl-C to stop")
    try:
        dev.run()
    except KeyboardInterrupt:
        print("setups %d, acks %d, resends %d, resets %d, bad %d" %
              (dev.setups, dev.acks, dev.resends, dev.resets, dev.bad))
    return 0


if __name__ == "__main__":
    sys.exit(main())
