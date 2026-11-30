"""Shared command-line handling for the examples: connect to the chip on a Zynq board."""
import argparse


def parser(doc):
    ap = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--base", type=lambda x: int(x, 0), default=None,
                    help="pbe_axi_host's physical address (default: UIO, else the boards' defaults)")
    ap.add_argument("--uio", default=None, help="the UIO device (default: found by name)")
    ap.add_argument("--sck-div", type=int, default=4,
                    help="SCK half period in 60 MHz clocks (4 = 7.5 MHz; 30 = 1 MHz)")
    ap.add_argument("--quad", action="store_true", help="use the quad host port")
    return ap


def connect(args):
    import pbe
    chip = pbe.connect("zynq", base=args.base, uio=args.uio, sck_div=args.sck_div)
    chip.reset(forget=True)
    if args.quad:
        chip.set_quad(True)
    return chip
