#!/usr/bin/env python3
"""Build the FPGA prototype's simulation (fpga/sim/pbe_sim_top.sv: pbe_axi_host, the chip with
the FPGA model of the SRAM macro, the pins' surroundings, tb_usb's USB host model) with Icarus
and run the host library's cocotb tests on it (D120). `make test-host` in host/ runs this.

    python3 run_sim.py                    # every test module
    python3 run_sim.py test_basic         # one module
    python3 run_sim.py test_basic -k uart # one test (cocotb's COCOTB_TEST_FILTER)
"""
import argparse
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from cocotb_tools.runner import get_runner

HERE = Path(__file__).resolve().parent
HOST = HERE.parent
REPO = HOST.parent
SRC = ["pbe_fifo.sv", "pbe_host_spi.sv", "pbe_crc.sv", "pbe_line.sv", "pbe_bsync.sv",
       "pbe_engine.sv", "pbe_pmem_sram.sv", "tt_um_pbe.sv"]
MODULES = ["test_basic", "test_usb", "test_examples", "test_rp2350"]


def sources():
    fpga = REPO / "fpga"
    return ([fpga / "sim" / "pbe_sim_top.sv", fpga / "sim" / "axil_master_bfm.sv",
             fpga / "sim" / "usb_host_bench.sv",
             fpga / "rtl" / "fpga_sram_256x16.v", fpga / "rtl" / "pbe_axi_fifo.sv",
             fpga / "rtl" / "pbe_axi_host.sv", fpga / "rtl" / "pbe_fpga_core.sv"]
            + [REPO / "src" / s for s in SRC])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("modules", nargs="*", default=MODULES)
    ap.add_argument("-k", dest="filter", help="run only tests whose name matches")
    ap.add_argument("--waves", action="store_true")
    a = ap.parse_args()
    build = REPO / "fpga" / "build" / "sim_host"
    build.mkdir(parents=True, exist_ok=True)
    os.environ["PYTHONPATH"] = os.pathsep.join([str(HOST), str(HERE), str(HOST / "examples"),
                                                os.environ.get("PYTHONPATH", "")])
    sys.path[:0] = [str(HOST), str(HERE), str(HOST / "examples")]
    r = get_runner("icarus")
    r.build(sources=sources(), hdl_toplevel="pbe_sim_top", build_dir=build,
            includes=[REPO / "pbe_v1" / "test"], build_args=["-g2012"] + (["-DPBE_AXI_TRACE"] if os.environ.get("PBE_AXI_TRACE") else []), timescale=("1ps", "1ps"),
            waves=a.waves)
    failed = 0
    for m in a.modules:
        xml = build / ("results_%s.xml" % m)
        r.test(hdl_toplevel="pbe_sim_top", test_module=m, test_dir=HERE, build_dir=build,
               results_xml=str(xml), testcase=None, test_filter=a.filter, waves=a.waves)
        root = ET.parse(xml).getroot()
        cases = root.findall(".//testcase")
        bad = root.findall(".//failure") + root.findall(".//error")
        print("%s: %d test(s), %d failed" % (m, len(cases), len(bad)))
        if not cases or bad:
            failed += 1
    if failed:
        raise SystemExit("host tests failed")


if __name__ == "__main__":
    main()
