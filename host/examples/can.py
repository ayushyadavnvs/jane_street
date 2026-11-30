#!/usr/bin/env python3
"""CAN 2.0A: can_node.pbe on engine 0, TXD = pin 0 and RXD = pin 1 to an SN65HVD230
transceiver (3.3 V), CANH/CANL to a CANable (or any CAN adapter) with 120 ohm at each end.

    sudo python3 can.py --bitrate 500000 --send 0x123 11223344     # one frame
    sudo python3 can.py --bitrate 500000 --monitor                 # print every frame, the
                                                                   # error counters and state
On the PC (CANable with candleLight firmware): sudo ip link set can0 up type can bitrate 500000;
candump -e can0 (shows error frames); cansend can0 123#DEADBEEF.

Host protocol (can_node.pbe's header): TX FIFO [ID>>4] [(ID&15)<<4] [RTR<<7 | DLC3<<4]
[DLC2:0<<5] [data], then FLAG0; RX records (the received units, right-justified):
[ID10:4] [ID3:0] [RTR<<3|IDE<<2|r0<<1|DLC3] [DLC2:0] [data] [status], one IRQ each
(tb_can's parser).
"""
import sys

from pbe import Image, protocols, regs as R

ST_SENT, ST_CRC_OK, ST_ERROR, ST_ARB_LOST, ST_BIT_ERROR, ST_OVERFLOW = 0x80, 0x02, 0x10, 0x20, 0x40, 0x08


def frame_bytes(can_id, data=b"", rtr=False, dlc=None):
    if not 0 <= can_id < 0x800:
        raise ValueError("standard IDs are 11 bits")
    dlc = len(data) if dlc is None else dlc
    out = bytes([can_id >> 4, (can_id & 15) << 4, (int(rtr) << 7) | ((dlc >> 3) & 1) << 4,
                 (dlc & 7) << 5])
    return out + (b"" if rtr else bytes(data[:8]))


def parse_records(buf):
    """Split RX bytes into records: (id, rtr, ide, r0, dlc, data, status). A record whose
    third byte says IDE or r0 (an extended frame, received passively) is 4 bytes; a frame cut
    short by an error is shorter: what is left when the expected length does not fit is
    returned as one record with the last byte as its status."""
    recs = []
    i = 0
    while i < len(buf):
        if len(buf) - i >= 4:
            b2 = buf[i + 2]
            ide, r0 = (b2 >> 2) & 1, (b2 >> 1) & 1
            rtr = (b2 >> 3) & 1
            dlc = ((b2 & 1) << 3) | (buf[i + 3] & 7)
            if ide or r0:
                n = 4
            else:
                n = 5 + (0 if rtr else min(dlc, 8))
            if len(buf) - i >= n:
                r = buf[i:i + n]
                can_id = ((r[0] & 0x7F) << 4) | (r[1] & 0x0F)
                if ide or r0:
                    recs.append((can_id, 0, ide, r0, 0, b"", r[3]))
                else:
                    recs.append((can_id, rtr, 0, 0, dlc, bytes(r[4:n - 1]), r[n - 1]))
                i += n
                continue
        recs.append((None, 0, 0, 0, 0, bytes(buf[i:-1]), buf[-1]))   # cut short
        break
    return recs


def parse_read(buf):
    """The bytes of one read after an IRQ: whole records if they split exactly, else one
    record cut short by an error (its fields as far as they came, the last byte its status),
    as tb_can parses each IRQ's read."""
    recs = parse_records(buf)
    if all(r[0] is not None for r in recs):
        return recs
    can_id = None
    if len(buf) >= 3:
        can_id = ((buf[0] & 0x7F) << 4) | (buf[1] & 0x0F)
    return [(can_id, 0, 0, 0, 0, bytes(buf[2:-1]), buf[-1])]


class CanNode:
    def __init__(self, chip, engine=0, pin_base=0, bitrate=500000, sample_875=False, load=True):
        self.chip = chip
        self.e = engine
        self.eng = chip.engine(engine)
        if load:
            chip.load(Image.assemble("can_node@%d:0" % engine), engines=(engine,))
        protocols.can_node(chip, engine, pin_base, bitrate, sample_875)
        self.eng.start()
        self.inbox = []          # records collected while send() waited

    def send(self, can_id, data=b"", rtr=False, timeout=0.1):
        """Queue one frame and set FLAG0; wait until the engine clears it (sent)."""
        self.eng.wait_tx_empty()
        self.eng.send(frame_bytes(can_id, data, rtr))
        self.eng.flag_set(0)
        t_end = self.chip.port.now() + timeout
        while self.eng.flag(0):
            # every attempt (an error too) gives a record: read them, or the 16-byte RX FIFO
            # fills and the engine stops
            self.inbox += self._collect()
            if self.chip.port.now() > t_end:
                self.abort()
                raise TimeoutError("frame not sent (no ACK? bus-off?): TEC/REC/state %s"
                                   % (self.eng.can_counters(),))
            self.chip.wait_irq(100e-6)   # the next record (or 100 us)

    def abort(self):
        self.eng.flag_clear(0)
        self.eng.tx_flush()

    def _collect(self):
        """Whole records only: each one ends with an IRQ, so read the RX FIFO only when this
        engine's IRQ is pending (clear it, then RX_COUNT and that many bytes at once, before
        the next record starts: about 16 bit times, as tb_can's reader does)."""
        if not self.chip.irq_pending() & (1 << self.e):
            return []
        self.chip.irq_clear(1 << self.e)
        data = self.eng.recv_available()
        return parse_read(data) if data else []

    def receive(self, timeout=0.0):
        """Records that arrived (each ends with its status byte), including those collected
        while send() waited. Call it at least every 13 bytes' worth of frames (each IRQ)."""
        if timeout and not self.chip.port.irq():
            self.chip.wait_irq(timeout)
        recs, self.inbox = self.inbox, []
        return recs + self._collect()

    def counters(self):
        tec, rec, st = self.eng.can_counters()
        state = "bus-off" if st & 4 else "error-passive" if st & 2 else "error-active"
        return tec | ((st & 1) << 8), rec, state


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--bitrate", type=int, default=500000)
    ap.add_argument("--send", nargs="+", metavar=("ID", "HEXDATA"))
    ap.add_argument("--monitor", action="store_true")
    a = ap.parse_args()
    chip = connect(a)
    node = CanNode(chip, bitrate=a.bitrate)
    if a.send:
        cid = int(a.send[0], 0)
        data = bytes.fromhex(a.send[1]) if len(a.send) > 1 else b""
        node.send(cid, data)
        print("sent %03x %s" % (cid, data.hex()))
    if a.monitor or not a.send:
        print("monitoring (Ctrl-C to stop)")
        last = None
        try:
            while True:
                for cid, rtr, ide, r0, dlc, data, st in node.receive(timeout=0.1):
                    kind = "ext" if ide else "r0" if r0 else "RTR" if rtr else "std"
                    print("%s %s dlc %d %s status %02x%s" % ("---" if cid is None else "%03x" % cid,
                          kind, dlc, data.hex(), st, " ERROR" if st & ST_ERROR else ""))
                c = node.counters()
                if c != last:
                    print("TEC %d REC %d %s" % c)
                    last = c
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
