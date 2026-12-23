#!/usr/bin/env python3
"""Build the project website (D105) into one static folder for GitHub Pages.

Everything on the page comes from the repository, so it stays current without hand edits:
  - protocols and verification layers: the tables in README.md
  - design decisions, bugs, testbenches: counted in docs/ and pbe_v1/test/
  - block diagrams and the instruction table: diagrams/pbe-diagrams.html (one source)
  - layout numbers: metrics.csv from the latest gds run (if given), else the values below
  - the FPGA and host-software section: host/README.md (examples, test count), fpga/README.md
  - the oscilloscope ("On the wire"): docs/figures/wave_*.svg, drawn from the testbenches (D142)

Usage: python3 site/build.py --out _site [--metrics metrics.csv] [--render gds_render.png]
                             [--viewer] [--run-url URL] [--commit SHA]
"""
import argparse
import csv
import hashlib
import json
import html
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(__file__).resolve().parent
REPO_URL = "https://github.com/ayushyadavnvs/jane_street"

# Fallback layout numbers (GDS run 43698688003, commit d5e4461), used when no metrics.csv is given.
FALLBACK = {
    "setup_slow": 1.194, "setup_typ": 2.526, "setup_fast": 3.365,
    "hold_slow": 0.605, "hold_typ": 0.286, "hold_fast": 0.107,
    "util": 36.9, "stdcell": 389114, "macros": 56254, "cells": 101053,
    "drc": 0, "lvs": 0, "antenna": 0,
}

# How each protocol uses the hardware (by its number in README.md's table). Groups:
#   a: a program only, written after the engine existed, with no RTL change
#   b: a program on the general hardware (the first protocols shaped that hardware)
#   c: a program that uses hardware added later, but general and shared by other protocols
#   d: a program that needs protocol-specific hardware
GROUP = {1: "b", 2: "b", 3: "a", 4: "b", 5: "a", 6: "a", 7: "a", 8: "c", 9: "a",
         10: "c", 11: "d", 12: "a", 13: "a", 14: "a", 15: "a", 16: "a", 17: "a", 18: "a", 19: "c",
         20: "a", 21: "a", 22: "a", 23: "a", 24: "a", 25: "a", 26: "a", 27: "a"}
# Groups as in docs/GENERALITY.md (from each protocol's decision entry); 20-27 are the blind
# benchmark, listed before any attempt.
BLIND = set(range(20, 28))
GROUP_LABEL = {
    "a": ("Program only", "Written after the hardware it runs on existed, with no RTL change"),
    "b": ("General hardware", "One of the first programs, which shaped the general hardware"),
    "c": ("New, general hardware", "Needed new hardware, built to be general and shared by other protocols"),
    "d": ("Protocol hardware", "Needs protocol-specific hardware (CAN's bit-synchronous block)"),
}

# The "On the wire" gallery (D142): waveforms drawn from the testbenches by docs/figures/waves.py.
WAVES = [
    ("usb", "USB", "wave_usb.svg", "USB 1.1 low speed",
     "A GET_DESCRIPTOR request: the engine checks SETUP and DATA0 and ACKs, NAKs an IN until the host has queued "
     "the data, then answers with DATA1 by itself about 3 bit times after the host's end of packet."),
    ("eth", "10BASE-T", "wave_ethernet.svg", "10BASE-T Ethernet",
     "Manchester on TD+/TD-: preamble, SFD and address; the FCS from the CRC-32 unit and TP_IDL; a received frame "
     "on RD with the bytes engine 1 pushes into its RX FIFO."),
    ("canarb", "CAN arb", "wave_can_arbitration.svg", "CAN arbitration",
     "Both engines as CAN nodes: ID 0x400 beats 0x401 at the last ID bit, where engine 0 stops driving in the same "
     "bit and then acknowledges the winner's frame."),
    ("canerr", "CAN error", "wave_can_error.svg", "CAN error frame",
     "A forced bit error: engine 0's error flag from the next bit, the other node's flag, the delimiter, and the "
     "frame sent again."),
    ("i2cspi", "I2C · SPI", "wave_i2c_spi.svg", "I2C and SPI",
     "The I2C controller writes two bytes, then reads them back after a repeated START; one SPI mode-0 exchange."),
    ("dual", "2 at once", "wave_concurrent.svg", "Two protocols at once",
     "Engine 0 sends UART bytes while engine 1 starts an I2C write: two unchanged programs, placed on their pins by "
     "PIN_BASE and PIN_OWN."),
    ("dshot", "DShot", "wave_dshot.svg", "DShot600, from the blind benchmark",
     "One frame: 16 bits at 600 kbit/s with the checksum from the CRC unit, a program written with no RTL change."),
]

# Which capture shows each protocol (by its number in README.md): its tile opens that capture.
PROTO_WAVE = {1: "dual", 2: "i2cspi", 4: "i2cspi", 10: "usb", 11: "canarb", 19: "eth", 26: "dshot"}

# The signal style of each protocol, for the small trace on its tile:
#   async: idle-high frames (start, 8 data bits, stop); sync: a clock and a data line;
#   pulse: pulse-width or pulse-distance bits; manch: Manchester; diff: a differential NRZI pair;
#   multi: several independent lines (logic analyser / generator)
SIGNAL = {1: "async", 2: "sync", 3: "sync", 4: "sync", 5: "sync", 6: "sync", 7: "pulse", 8: "async",
          9: "pulse", 10: "diff", 11: "async", 12: "sync", 13: "sync", 14: "sync", 15: "sync", 16: "multi",
          17: "sync", 18: "diff", 19: "manch", 20: "async", 21: "async", 22: "async", 23: "pulse",
          24: "pulse", 25: "sync", 26: "pulse", 27: "sync"}


def tile_trace(kind, seed):
    """A small SVG trace in the protocol's style, two periods wide so it can scroll seamlessly."""
    bits = [(seed >> i) & 1 for i in range(32)]
    W, P = 240, 120                      # drawn width, period (the visible window is P wide)
    hi, lo = 4, 16
    paths = []

    def nrz(levels, step, y_hi, y_lo):
        x, y = 0.0, y_hi if levels[0] else y_lo
        d = f"M0,{y}"
        for lv in levels:
            ny = y_hi if lv else y_lo
            if ny != y:
                d += f"V{ny}"
                y = ny
            x += step
            d += f"H{x:.1f}"
        return d

    if kind == "async":
        lv = [1, 1]
        for k in range(2):
            lv += [0] + bits[k * 8:k * 8 + 8] + [1, 1]
        step = P / len(lv)
        paths.append(nrz(lv * 2, step, hi, lo))
    elif kind == "sync":
        n = 12
        step = P / (2 * n)
        clk = [0, 1] * n
        paths.append(nrz(clk * 2, step, 2, 9))
        data = []
        for b in bits[:n]:
            data += [b, b]
        paths.append(nrz(data * 2, step, 12, 19))
    elif kind == "pulse":
        lv = []
        for b in bits[:10]:
            lv += [1, 1, 0, 0] if b else [1, 0, 0, 0]
        step = P / len(lv)
        paths.append(nrz(lv * 2, step, hi, lo))
    elif kind == "manch":
        lv = []
        for b in bits[:16]:
            lv += [0, 1] if b else [1, 0]
        step = P / len(lv)
        paths.append(nrz(lv * 2, step, hi, lo))
    elif kind == "diff":
        lv, cur = [], 1
        for b in bits[:20]:
            if b == 0:
                cur ^= 1
            lv.append(cur)
        step = P / len(lv)
        paths.append(nrz(lv * 2, step, 2, 9))
        paths.append(nrz([1 - v for v in lv] * 2, step, 12, 19))
    else:  # multi
        for j in range(3):
            lv = [(seed >> ((i * 3 + j) % 31)) & 1 for i in range(16)]
            step = P / len(lv)
            y0 = 2 + j * 6.5
            paths.append(nrz(lv * 2, step, y0, y0 + 4.5))
    body = "".join(f'<path d="{d}"/>' for d in paths)
    return (f'<svg class="trace" viewBox="0 0 {P} 21" preserveAspectRatio="none" aria-hidden="true">'
            f'<g class="tr">{body}</g></svg>')



def md_inline(text):
    """The little Markdown the README tables use: code spans and links."""
    text = html.escape(text, quote=False)
    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", lambda m: m.group(1), text)
    return re.sub(r"`([^`]+)`", r"<code>\1</code>", text)


def md_table(md, heading):
    """Rows of the first table after a '## heading' line, as lists of cells."""
    part = md.split(heading, 1)[1]
    rows = []
    for line in part.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if set("".join(cells)) <= set("-: "):
                continue
            rows.append(cells)
        elif rows:
            break
    return rows[1:]  # without the header


def read_metrics(path):
    if not path:
        return dict(FALLBACK)
    m = {}
    with open(path) as f:
        for row in csv.reader(f):
            if len(row) == 2:
                m[row[0]] = row[1]
    c = "__corner:nom_{}"
    corners = {"slow": "slow_1p08V_125C", "typ": "typ_1p20V_25C", "fast": "fast_1p32V_m40C"}
    out = {}
    for k, v in corners.items():
        out["setup_" + k] = float(m["timing__setup__ws" + c.format(v)])
        out["hold_" + k] = float(m["timing__hold__ws" + c.format(v)])
    out["util"] = round(float(m["design__instance__utilization"]) * 100, 1)
    out["stdcell"] = round(float(m["design__instance__area__stdcell"]))
    out["macros"] = round(float(m.get("design__instance__area__macros", 0)))
    out["cells"] = int(float(m.get("design__instance__count", 0)))
    out["drc"] = int(float(m.get("route__drc_errors", 0)))
    out["lvs"] = int(float(m.get("design__lvs_error__count", 0)))
    out["antenna"] = int(float(m.get("antenna__violating__nets", 0)))
    return out


def diagram_parts():
    src = (ROOT / "diagrams" / "pbe-diagrams.html").read_text()
    svgs = re.findall(r"<svg\b.*?</svg>", src, flags=re.S)
    style = re.search(r"<style>(.*?)</style>", src, flags=re.S).group(1)
    svg_css = "\n".join(l for l in style.splitlines() if l.strip().startswith("svg "))
    isa = re.search(r"<thead><tr><th>OP</th>.*?</tbody>", src, flags=re.S).group(0)
    return svgs, svg_css, isa


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="_site")
    ap.add_argument("--metrics")
    ap.add_argument("--render")
    ap.add_argument("--viewer", action="store_true", help="a 3D viewer is published at viewer/")
    ap.add_argument("--run-url", default="")
    ap.add_argument("--commit", default="")
    a = ap.parse_args()

    readme = (ROOT / "README.md").read_text()
    protos = md_table(readme, "## Protocols")
    layers = md_table(readme, "## Verification in brief")
    decisions = len(re.findall(r"^## D\d+", (ROOT / "docs/DESIGN_DECISIONS.md").read_text(), re.M))
    bugs = len(re.findall(r"^## BUG-\d+", (ROOT / "docs/BUG_LOG.md").read_text(), re.M))
    benches = len(list((ROOT / "pbe_v1/test").glob("tb_*.sv")))
    # the FPGA prototype and host software (D117-D129, D131): from host/README.md and fpga/README.md
    host_readme = (ROOT / "host" / "README.md").read_text()
    fpga_readme = (ROOT / "fpga" / "README.md").read_text()
    examples = md_table(host_readme, "## Examples")
    host_tests = re.search(r"(\d+) cocotb tests", host_readme).group(1)
    luts = re.search(r"\| Zynq-7000 \(xc7\) \| ~([\d,]+) \|", fpga_readme).group(1)
    board_names = {"kv260": "KV260", "zedboard": "ZedBoard"}
    boards = " · ".join(board_names.get(d.name, d.name)
                        for d in sorted((ROOT / "fpga" / "boards").iterdir()) if d.is_dir())
    m = read_metrics(a.metrics)
    svgs, svg_css, isa = diagram_parts()

    words = []
    cards = []
    pdata = []
    for row in protos:
        num, name, prog, tested = row[0], row[1], row[2], row[3]
        n = int(num)
        g = GROUP.get(n, "b")
        sizes = [int(x) for x in re.findall(r"\((\d+)\)", prog)]
        words += sizes
        size = " + ".join(str(s) for s in sizes) + " words" if sizes else md_inline(prog)
        short = re.sub(r"\s*\(.*?\)", "", re.sub(r"`", "", name)).strip()
        seed = int.from_bytes(hashlib.sha1(short.encode()).digest()[:4], "little") | 1
        total = sum(sizes)
        cards.append(
            f'<button class="ptile g{g}" type="button" data-group="{g}" data-i="{len(pdata)}"'
            f' aria-label="{html.escape(short)}">'
            f'<span class="cn">{n:02d}{"<i>blind</i>" if n in BLIND else ""}</span>'
            f'<span class="cname">{html.escape(short)}</span>'
            f'{tile_trace(SIGNAL.get(n, "async"), seed)}'
            f'<span class="cw"><span>{total if total else "shared"}<small>{" words" if total else ""}</small></span>'
            f'{"<span class=scopeln>▶ capture</span>" if n in PROTO_WAVE else ""}</span></button>')
        pdata.append({"n": n, "name": md_inline(name), "group": g, "glabel": GROUP_LABEL[g][0],
                      "gdesc": GROUP_LABEL[g][1], "size": size, "tested": md_inline(tested),
                      "blind": n in BLIND, "wave": PROTO_WAVE.get(n, "")})
    counts = {g: sum(1 for r in protos if GROUP.get(int(r[0])) == g) for g in "abcd"}

    layer_cards = "".join(
        f'<div class="layer"><h3>{md_inline(l[0])}</h3><p>{md_inline(l[1])}</p></div>' for l in layers)

    out = Path(a.out)
    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True)
    render_name = "assets/gds_render.jpg"
    if a.render:
        from PIL import Image  # pip install pillow
        Image.MAX_IMAGE_PIXELS = None
        im = Image.open(a.render).convert("RGB")
        im.thumbnail((2200, 2200))
        im.save(out / render_name, quality=86, optimize=True)
    else:
        shutil.copy(SITE / "assets" / "gds_render.jpg", out / render_name)
    shutil.copy(ROOT / "diagrams" / "pbe-diagrams.html", out / "diagrams.html")
    shutil.copy(SITE / "assets" / "favicon.svg", out / "assets" / "favicon.svg")
    (out / "assets" / "waves").mkdir()
    scope_keys = []
    wdata = {}
    for key, label, name, title, cap in WAVES:
        shutil.copy(ROOT / "docs" / "figures" / name, out / "assets" / "waves" / name)
        wdata[key] = {"src": f"assets/waves/{name}", "title": title, "cap": cap}
        scope_keys.append(f'<button type="button" class="key" data-w="{key}" aria-pressed="false">'
                          f'{html.escape(label)}</button>')

    def ns(x):
        return f"{x:+.2f} ns"

    built = datetime.now(timezone.utc).strftime("%d %b %Y")
    commit = a.commit[:7]
    viewer_btn = ('<a class="btn" href="viewer/">3D layout viewer</a>' if a.viewer else "")
    run_link = (f' · <a href="{a.run_url}">GDS run</a>' if a.run_url else "")
    page = (SITE / "template.html").read_text()
    repl = {
        "SVG_CSS": svg_css,
        "FIG1": svgs[0], "FIG2": svgs[1], "FIG3": svgs[2], "ISA": isa,
        "PROTOS": "\n".join(cards), "LAYERS": layer_cards,
        "N_PROTOS": str(len(protos)), "N_DECISIONS": str(decisions), "N_BUGS": str(bugs),
        "N_BENCHES": str(benches), "MIN_WORDS": str(min(words)), "MAX_WORDS": str(max(words)),
        "N_A": str(counts["a"]), "N_B": str(counts["b"]), "N_C": str(counts["c"]), "N_D": str(counts["d"]),
        "N_AB": str(counts["a"] + counts["b"]), "N_BLIND": str(len(BLIND & {int(r[0]) for r in protos})),
        "SETUP_SLOW": ns(m["setup_slow"]), "SETUP_TYP": ns(m["setup_typ"]), "SETUP_FAST": ns(m["setup_fast"]),
        "HOLD_SLOW": ns(m["hold_slow"]), "HOLD_TYP": ns(m["hold_typ"]), "HOLD_FAST": ns(m["hold_fast"]),
        "UTIL": f'{m["util"]:.1f}', "STDCELL": f'{m["stdcell"]:,}', "MACROS": f'{m["macros"]:,}',
        "CELLS": f'{m["cells"]:,}', "DRC": str(m["drc"]), "LVS": str(m["lvs"]), "ANTENNA": str(m["antenna"]),
        "VIEWER_BTN": viewer_btn, "RUN_LINK": run_link, "BUILT": built,
        "COMMIT": (f'<a href="{REPO_URL}/commit/{a.commit}">{commit}</a>' if commit else "main"),
        "REPO": REPO_URL,
        "WRITEUP": f"{REPO_URL}/blob/main/docs/WRITEUP.md",
        "HOST_EXAMPLES": "\n".join(
            f"<tr><td>{md_inline(e[0])}</td><td>{md_inline(e[1])}</td><td>{md_inline(e[2])}</td></tr>"
            for e in examples),
        "SCOPE_KEYS": "\n".join(scope_keys),
        "PDATA": json.dumps(pdata).replace("</", "<\\/"),
        "WDATA": json.dumps(wdata).replace("</", "<\\/"),
        "HOST_TESTS": host_tests, "FPGA_LUTS": luts, "FPGA_BOARDS": boards,
    }
    for k, v in repl.items():
        page = page.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_0-9]+\}\}", page)
    if left:
        raise SystemExit(f"unfilled placeholders: {left}")
    (out / "index.html").write_text(page)
    (out / ".nojekyll").write_text("")
    print(f"built {out}/index.html: {len(protos)} protocols, {decisions} decisions, {bugs} bugs, "
          f"{benches} benches, slow setup {ns(m['setup_slow'])}")


if __name__ == "__main__":
    main()
