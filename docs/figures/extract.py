#!/usr/bin/env python3
"""Write the block diagrams of diagrams/pbe-diagrams.html as stand-alone SVG files, so that
docs/WRITEUP.md can show them (GitHub renders an SVG image but not an inline <svg> in Markdown).

The diagrams page stays the one source: rerun this after editing it.

    python3 docs/figures/extract.py
"""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
NAMES = ["chip.svg", "engine.svg", "instruction.svg"]


def main():
    src = (ROOT / "diagrams" / "pbe-diagrams.html").read_text()
    style = re.search(r"<style>(.*?)</style>", src, flags=re.S).group(1)
    # the light theme's colour tokens (the first :root block), substituted into the SVG rules
    tokens = dict(re.findall(r"--([a-z]+):\s*([^;]+);", style.split("@media")[0]))
    css = "\n".join(l.strip() for l in style.splitlines() if l.strip().startswith("svg "))
    css = re.sub(r"var\(--([a-z]+)\)", lambda m: tokens[m.group(1)], css).replace("svg ", "")
    svgs = re.findall(r"<svg\b.*?</svg>", src, flags=re.S)
    for name, svg in zip(NAMES, svgs):
        vb = re.search(r'viewBox="0 0 (\d+) (\d+)"', svg)
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{vb.group(1)}" '
                f'height="{vb.group(2)}"')
        svg = svg.replace("<svg", head, 1)
        bg = f'<rect width="100%" height="100%" fill="{tokens["panel"]}"/>'
        svg = re.sub(r"(<svg\b[^>]*>)", r"\1<style>" + css + "</style>" + bg, svg, count=1)
        (OUT / name).write_text(svg + "\n")
        print("wrote", OUT / name)


if __name__ == "__main__":
    main()
