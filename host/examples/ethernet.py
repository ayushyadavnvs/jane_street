#!/usr/bin/env python3
"""10BASE-T Ethernet: eth_tx.pbe on engine 0 (TD+ = pin 0, TD- = pin 1, through the line
driver network into an HR911105A MagJack's TX pair), eth_rx.pbe on engine 1 (RD = pin 2, from
a TLV3501 comparator on the RX pair). Full duplex only: set the switch port (or the PC's NIC)
to 10 Mbit/s full duplex, no auto-negotiation. Wiring: fpga/README.md.

    sudo python3 ethernet.py --tx            # broadcast test frames (EtherType 0x88B5): Wireshark
    sudo python3 ethernet.py --rx            # print received frames (FCS checked by the engine)
    sudo python3 ethernet.py --ip 192.168.10.2   # answer ARP and ping for that address

The host must move 1.25 MB/s each way, more than Python can by itself: the quad host port,
pbe_axi_host's flow control for transmit and its drain for receive do it in the fabric.
"""
import struct
import sys

from pbe import Image, protocols

ETH_TYPE_TEST = 0x88B5
BROADCAST = b"\xff" * 6


def eth_tx_bytes(frame):
    """The TX FIFO bytes of one frame: [n][n bytes]... (n <= 255), then [0]. Padded to 60."""
    frame = bytes(frame)
    if len(frame) < 60:
        frame += bytes(60 - len(frame))
    out = bytearray()
    for i in range(0, len(frame), 255):
        chunk = frame[i:i + 255]
        out.append(len(chunk))
        out += chunk
    out.append(0)
    return bytes(out)


class RxParser:
    """eth_rx.pbe's RX stream: the frame's bytes with the FCS (a data 0x7E twice), then
    [0x7E][status] (0x02: FCS ok; bit 4: a byte lost; bit 3: the FIFO was full)."""

    def __init__(self):
        self.buf = bytearray()
        self.cur = bytearray()

    def feed(self, data):
        self.buf += data
        frames = []
        i = 0
        b = self.buf
        while i < len(b):
            if b[i] != 0x7E:
                self.cur.append(b[i])
                i += 1
            elif i + 1 >= len(b):
                break                      # wait for the next byte
            elif b[i + 1] == 0x7E:
                self.cur.append(0x7E)
                i += 2
            else:
                frames.append((bytes(self.cur), b[i + 1]))
                self.cur = bytearray()
                i += 2
        del self.buf[:i]
        return frames


def checksum(data):
    if len(data) % 2:
        data += b"\0"
    s = sum(struct.unpack("!%dH" % (len(data) // 2), data))
    while s >> 16:
        s = (s & 0xFFFF) + (s >> 16)
    return (~s) & 0xFFFF


class Eth10:
    def __init__(self, chip, mac=b"\x02\x50\x42\x45\x00\x01", tx_pins=0, rx_pin=2, load=True):
        self.chip = chip
        self.mac = bytes(mac)
        if load:
            chip.load(Image.assemble("eth_tx@0:0", "eth_rx@1:0"))
        protocols.eth_tx(chip, 0, tx_pins)
        protocols.eth_rx(chip, 1, rx_pin)
        protocols.own_pins(chip, 1, 1 << rx_pin)
        chip.set_quad(True)
        self.port = chip.port
        self.hw_drain = hasattr(self.port, "set_drain")
        if self.hw_drain:
            self.port.set_drain(0b10)      # engine 1's RX FIFO into the peripheral's drain FIFO
        chip.run(e0=True, e1=True)
        self.rx = RxParser()
        self.tx_status = []

    def send(self, frame):
        self.chip.engine(0).stream(eth_tx_bytes(frame))

    def poll_tx_status(self):
        """One status byte per frame sent (bit 4 underrun, bit 2 aborted)."""
        self.tx_status += self.chip.engine(0).recv_available()
        return self.tx_status

    def receive(self):
        """Frames received since the last call: (frame without FCS, status)."""
        data = self.port.drain_read() if self.hw_drain else self.chip.engine(1).recv_available()
        return [(f[:-4], st) for f, st in self.rx.feed(data)]

    # ---- a minimal ARP and ICMP echo responder ----
    def serve(self, ip, frames):
        ip = bytes(ip)
        for f, st in frames:
            if st != 0x02 or len(f) < 42:
                continue
            dst, src, et = f[0:6], f[6:12], struct.unpack("!H", f[12:14])[0]
            if dst not in (self.mac, BROADCAST):
                continue
            if et == 0x0806 and f[20:22] == b"\x00\x01" and f[38:42] == ip:     # ARP request
                reply = (src + self.mac + b"\x08\x06" + b"\x00\x01\x08\x00\x06\x04\x00\x02"
                         + self.mac + ip + f[22:28] + f[28:32])
                self.send(reply)
            elif et == 0x0800 and f[23] == 1 and f[30:34] == ip:              # IPv4 ICMP
                ihl = (f[14] & 15) * 4
                total = struct.unpack("!H", f[16:18])[0]
                icmp = bytearray(f[14 + ihl:14 + total])
                if icmp and icmp[0] == 8:                                       # echo request
                    icmp[0] = 0
                    icmp[2:4] = b"\0\0"
                    icmp[2:4] = struct.pack("!H", checksum(bytes(icmp)))
                    hdr = bytearray(f[14:14 + ihl])
                    hdr[8] = 64
                    hdr[12:16], hdr[16:20] = f[30:34], f[26:30]
                    hdr[10:12] = b"\0\0"
                    hdr[10:12] = struct.pack("!H", checksum(bytes(hdr)))
                    self.send(src + self.mac + b"\x08\x00" + bytes(hdr) + bytes(icmp))


def test_frame(mac, seq, n=64):
    payload = b"PBE 10BASE-T test frame %06d " % seq
    payload += bytes((i * 7) & 0xFF for i in range(max(0, n - 14 - len(payload))))
    return BROADCAST + mac + struct.pack("!H", ETH_TYPE_TEST) + payload


def main():
    from common import parser, connect
    ap = parser(__doc__)
    ap.add_argument("--tx", action="store_true")
    ap.add_argument("--rx", action="store_true")
    ap.add_argument("--ip", default=None)
    ap.add_argument("--count", type=int, default=10)
    a = ap.parse_args()
    chip = connect(a)
    eth = Eth10(chip)
    if a.tx:
        for s in range(a.count):
            eth.send(test_frame(eth.mac, s, 64 + 100 * (s % 15)))
            chip.port.sleep(0.1)
        print("sent %d frames; TX status bytes: %s" % (a.count, bytes(eth.poll_tx_status()).hex()))
    if a.rx or a.ip:
        ip = bytes(int(x) for x in a.ip.split(".")) if a.ip else None
        print("receiving (Ctrl-C to stop)")
        try:
            while True:
                frames = eth.receive()
                for f, st in frames:
                    if a.rx:
                        print("%s -> %s type %04x len %d status %02x%s" % (
                            f[6:12].hex(":"), f[0:6].hex(":"), struct.unpack("!H", f[12:14])[0],
                            len(f), st, "" if st == 0x02 else " BAD"))
                if ip:
                    eth.serve(ip, frames)
                chip.port.sleep(0.001)
        except KeyboardInterrupt:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
