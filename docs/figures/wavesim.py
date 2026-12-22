"""Run the real testbenches of pbe_v1/test with a dump wrapper, and read the VCDs they write.

The benches are compiled exactly as `make test` compiles them (same files, same defines); the
only addition is one extra top-level module, fig_dump, that names the signals to record with
$dumpvars through hierarchical references. Nothing in the benches or their checks changes, and a
run whose bench reports a failure (non-zero exit or a FAIL line) stops the figure build.
"""
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TEST = ROOT / "pbe_v1" / "test"
BUILD = Path(__file__).resolve().parent / "build"

SRC = ["pbe_fifo.sv", "pbe_host_spi.sv", "pbe_crc.sv", "pbe_line.sv", "pbe_bsync.sv",
       "pbe_engine.sv", "pbe_pmem_sram.sv", "tt_um_pbe.sv"]
SRAM = "../../macros/RM_IHPSG13_1P_256x16_c2_bm_bist/"
TOP = (["-DFUNCTIONAL"] + ["../src/" + s for s in SRC]
       + [SRAM + "RM_IHPSG13_1P_256x16_c2_bm_bist.v", SRAM + "RM_IHPSG13_1P_core_behavioral_bm_bist.v"])

# name: (bench, extra model files, program images, plusargs, signals to dump)
SIMS = {
    "usb": ("tb_usb", [], ["usb"], [],
            ["bus", "uio_oe"]),
    "eth": ("tb_eth", ["eth_model.sv"], ["eth"], [],
            ["tdp", "tdm", "rd", "loop", "dut.rx_push", "dut.rx_din", "dut.tx_pop", "dut.tx_data"]),
    "can_two": ("tb_can", ["can_ref_node.sv"], ["can"], ["+ONLY=two"],
                ["e0_txd", "e1_txd", "rb_txd", "bus"]),
    "can_err": ("tb_can", ["can_ref_node.sv"], ["can"], ["+ONLY=biterr"],
                ["e0_txd", "ra_txd", "force_dom", "bus"]),
    "pbe": ("tb_pbe", [], ["nop", "uart", "spi", "mixed", "ow", "modbus", "conc"], [],
            ["bus", "uio_oe"]),
    "dshot": ("tb_dshot", [], ["dshot"], [],
              ["d"]),
}


def run(name, force=False):
    """Simulate SIMS[name] (if its VCD is missing or force) and return the VCD's path."""
    tb, models, images, plusargs, sigs = SIMS[name]
    BUILD.mkdir(exist_ok=True)
    vcd = BUILD / f"{name}.vcd"
    if vcd.exists() and not force:
        return vcd
    subprocess.run(["make", "-s", "-C", str(ROOT / "pbe_v1")] + [f"test/{i}_image.hex" for i in images],
                   check=True)
    wrap = BUILD / f"{name}_dump.sv"
    refs = ", ".join(f"{tb}.{s}" for s in sigs)
    wrap.write_text("`timescale 1ns / 1ps\n"
                    "module fig_dump;\n"
                    f"  initial begin\n    $dumpfile(\"{vcd}\");\n    $dumpvars(0, {refs});\n  end\n"
                    "endmodule\n")
    vvp = BUILD / f"{name}.vvp"
    subprocess.run(["iverilog", "-g2012", "-o", str(vvp), f"{tb}.sv"] + models + TOP + [str(wrap)],
                   cwd=TEST, check=True, stderr=subprocess.DEVNULL)
    r = subprocess.run(["vvp", "-n", str(vvp)] + plusargs, cwd=TEST, capture_output=True, text=True)
    (BUILD / f"{name}.log").write_text(r.stdout + r.stderr)
    if r.returncode != 0 or re.search(r"^\s*FAIL|\bFAIL\b", r.stdout, flags=re.M):
        vcd.unlink(missing_ok=True)
        raise SystemExit(f"{tb} failed (see {BUILD / (name + '.log')}); no figure from a failing run")
    print(f"{tb} {' '.join(plusargs)}: passed; {vcd.stat().st_size // 1024} KiB of VCD")
    return vcd


class Vcd:
    """The changes of every dumped signal: self.ch[short name] = [(time ns, value str)...]."""

    def __init__(self, path):
        self.ch = {}
        self.width = {}
        ids = {}
        scale = 1e-3  # default ps -> ns
        scope = []
        t = 0.0
        with open(path) as f:
            header = True
            for line in f:
                if header:
                    if line.startswith("$timescale"):
                        ts = line.split()[1] if len(line.split()) > 2 else next(f).split()[0]
                        m = re.match(r"(\d+)(\w+)", ts)
                        scale = int(m.group(1)) * {"s": 1e9, "ms": 1e6, "us": 1e3, "ns": 1, "ps": 1e-3, "fs": 1e-6}[m.group(2)]
                    elif line.startswith("$scope"):
                        scope.append(line.split()[2])
                    elif line.startswith("$upscope"):
                        scope.pop()
                    elif line.startswith("$var"):
                        p = line.split()
                        name = ".".join(scope[1:] + [p[4]])
                        ids.setdefault(p[3], []).append(name)
                        self.ch.setdefault(name, [])
                        self.width[name] = int(p[2])
                    elif line.startswith("$enddefinitions"):
                        header = False
                    continue
                c = line[:1]
                if c == "#":
                    t = int(line[1:]) * scale
                elif c in "01xzXZ":
                    for n in ids.get(line[1:].strip(), []):
                        self.ch[n].append((t, c.lower()))
                elif c in "bB":
                    v, i = line[1:].split()
                    v = v.lower()
                    for n in ids.get(i, []):
                        w = self.width[n]
                        pad = "0" if v[0] == "1" else v[0]     # VCD left-extension
                        self.ch[n].append((t, pad * (w - len(v)) + v))

    def names(self):
        return sorted(self.ch)

    def sig(self, name):
        """Changes of one signal; `name` may be the full dumped name or its last part."""
        if name in self.ch:
            return self.ch[name]
        hits = [n for n in self.ch if n.split(".")[-1] == name or n.endswith("." + name)]
        if len(hits) != 1:
            raise KeyError(f"{name}: {hits or self.names()}")
        return self.ch[hits[0]]

    def field(self, name, lo, n):
        """Changes of bits [lo + n - 1 : lo] of a vector, as (t, int or None)."""
        out = []
        for t, v in self.sig(name):
            w = len(v)
            part = v[w - lo - n:w - lo]
            val = int(part, 2) if set(part) <= {"0", "1"} else None
            if not out or out[-1][1] != val:
                out.append((t, val))
        return out

    def bit(self, name, k=0):
        """Changes of bit k of a vector signal, as (t, '0'/'1'/'x'/'z'), merged."""
        out = []
        for t, v in self.sig(name):
            b = v[-1 - k] if k < len(v) else (v[0] if v[0] in "xz" else "0")
            if not out or out[-1][1] != b:
                if out and out[-1][0] == t:
                    out[-1] = (t, b)
                else:
                    out.append((t, b))
        return out


def value_at(ch, t):
    """The value of a change list at time t."""
    v = ch[0][1] if ch else "x"
    lo, hi = 0, len(ch)
    while lo < hi:
        m = (lo + hi) // 2
        if ch[m][0] <= t:
            lo = m + 1
        else:
            hi = m
    return ch[lo - 1][1] if lo else v


def edges(ch, kind="any", t0=0.0, t1=float("inf")):
    """Times of the 0->1 ('rise'), 1->0 ('fall') or any changes in [t0, t1)."""
    out = []
    prev = None
    for t, v in ch:
        if prev is not None and t0 <= t < t1:
            if kind == "any" or (kind == "rise" and prev == "0" and v == "1") or \
                    (kind == "fall" and prev == "1" and v == "0"):
                out.append(t)
        prev = v
        if t >= t1:
            break
    return out
