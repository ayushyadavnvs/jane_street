"""A small SVG waveform renderer for the figures: digital traces, labelled field rows, markers.

Light panel with dark ink, so a figure reads the same on a light or a dark page (as the block
diagrams in this folder do). Colours and fonts follow diagrams/pbe-diagrams.html.
"""
import html
import math

INK, MUTED, RULE, PANEL = "#18211d", "#5d6b65", "#d5dbd8", "#ffffff"
BLUE, GREEN, ORANGE, PURPLE, RED = "#2b5f93", "#2e7a52", "#b0582a", "#7a4fa3", "#a83232"
FILL = {  # field kinds: (fill, stroke)
    "sync": ("#eef1f0", "#8a9792"), "pid": ("#efe8f6", PURPLE), "addr": ("#e6eef7", BLUE),
    "data": ("#e5f2ea", GREEN), "crc": ("#f8ece4", ORANGE), "eop": ("#f3f3f3", MUTED),
    "ack": ("#e5f2ea", GREEN), "nack": ("#f6e3e3", RED), "err": ("#f6e3e3", RED),
    "ctl": ("#eef1f0", "#8a9792"), "idle": ("#ffffff", RULE),
}
MONO = '"JetBrains Mono", ui-monospace, "SFMono-Regular", Menlo, Consolas, monospace'
SANS = '"Archivo", "Helvetica Neue", Arial, sans-serif'
LEFT, RIGHT = 132, 24        # label column, right margin
CHAR_W = 6.4                 # approximate width of one 10.5 px monospace character


def esc(s):
    return html.escape(str(s), quote=True)


def nice_step(span, target=8):
    raw = span / target
    p = 10 ** math.floor(math.log10(raw))
    for m in (1, 2, 5, 10):
        if m * p >= raw:
            return m * p
    return 10 * p


def fmt_t(t_ns, step):
    if step >= 1000:
        v = t_ns / 1000
        return (f"{v:.0f}" if step >= 1000 and abs(v - round(v)) < 1e-6 else f"{v:.1f}") + " µs"
    return f"{t_ns:.0f} ns"


class Panel:
    """One time window [t0, t1] (ns) with lanes stacked top to bottom."""

    def __init__(self, t0, t1, heading=None, origin=None):
        self.t0, self.t1, self.heading = t0, t1, heading
        self.origin = t0 if origin is None else origin   # the axis counts from here
        self.lanes = []      # (kind, height, payload)
        self.marks = []      # (t, text, color)
        self.spans = []      # (ta, tb, color): shaded backgrounds across all lanes

    def digital(self, label, ch, color=INK, driver=None, sub=None, colors=None, height=34):
        """A 1-bit trace. driver: change list whose '1' segments are drawn in colors[1]
        (and '0' in colors[0]), e.g. who drives the line."""
        self.lanes.append(("dig", height, (label, ch, color, driver, sub, colors)))

    def fields(self, items, label="", height=24):
        """A row of boxes: items = [(ta, tb, text, kind)]."""
        self.lanes.append(("fld", height, (label, items)))

    def ticks(self, items, label="", height=18, color=INK):
        """Small text at points in time: items = [(t, text)]."""
        self.lanes.append(("tck", height, (label, items, color)))

    def mark(self, t, text="", color=MUTED):
        self.marks.append((t, text, color))

    def shade(self, ta, tb, color="#f4f0e9"):
        self.spans.append((ta, tb, color))


class Figure:
    def __init__(self, title, caption=None, width=1120):
        self.title, self.caption, self.width = title, caption, width
        self.panels = []
        self.legend = []     # (color, text)

    def panel(self, *a, **k):
        p = Panel(*a, **k)
        self.panels.append(p)
        return p

    # ---------------------------------------------------------------- rendering
    def svg(self):
        W = self.width
        pw = W - LEFT - RIGHT
        out = []
        y = 30
        out.append(f'<text x="16" y="{y}" class="t">{esc(self.title)}</text>')
        if self.legend:
            x = W - RIGHT
            for color, text in reversed(self.legend):
                tw = len(text) * CHAR_W + 8
                x -= tw
                out.append(f'<text x="{x:.0f}" y="{y}" class="s">{esc(text)}</text>')
                x -= 26
                out.append(f'<line x1="{x:.0f}" y1="{y - 4}" x2="{x + 18:.0f}" y2="{y - 4}" '
                           f'stroke="{color}" stroke-width="2.4"/>')
                x -= 12
        y += 14
        for p in self.panels:
            y = self._panel(out, p, y, pw)
        if self.caption:
            import textwrap
            lines = []
            for para in self.caption.split("\n"):
                lines += textwrap.wrap(para, int((W - 32) / CHAR_W))
            for line in lines:
                y += 16
                out.append(f'<text x="16" y="{y}" class="s">{esc(line)}</text>')
        H = y + 16
        style = (f"text {{ font-family: {MONO}; font-size: 10.5px; fill: {INK}; }}\n"
                 f".t {{ font-family: {SANS}; font-size: 15px; font-weight: 600; }}\n"
                 f".h {{ font-family: {SANS}; font-size: 12.5px; font-weight: 600; }}\n"
                 f".s {{ font-size: 10.5px; fill: {MUTED}; }}\n"
                 f".l {{ font-size: 11.5px; font-weight: 600; }}\n"
                 f".f {{ font-size: 10px; }}\n")
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
                f'viewBox="0 0 {W} {H}" role="img" aria-label="{esc(self.title)}">'
                f"<style>{style}</style>"
                f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="6" fill="{PANEL}" '
                f'stroke="{RULE}"/>' + "".join(out) + "</svg>\n")

    def _panel(self, out, p, y, pw):
        def X(t):
            return LEFT + (t - p.t0) / (p.t1 - p.t0) * pw

        if p.heading:
            y += 22
            out.append(f'<text x="16" y="{y}" class="h">{esc(p.heading)}</text>')
        y += 10
        # marker labels: each on the first row where it does not overlap an earlier one
        rows, placed = [], []
        for t, text, color in sorted(p.marks):
            if not text or not (p.t0 <= t <= p.t1):
                continue
            w = len(text) * 6.0 + 6
            a = X(t) - w if X(t) + w > LEFT + pw else X(t)
            r = 0
            while r < len(rows) and any(not (a + w < s0 or a > s1) for s0, s1 in rows[r]):
                r += 1
            if r == len(rows):
                rows.append([])
            rows[r].append((a, a + w))
            placed.append((t, r))
        label_row = dict(placed)
        top = y + 14 * len(rows)
        height = sum(h for _, h, _ in p.lanes)
        bottom = top + height
        # shading and markers first (under the traces)
        for ta, tb, color in p.spans:
            xa, xb = max(X(ta), LEFT), min(X(tb), LEFT + pw)
            if xb > xa:
                out.append(f'<rect x="{xa:.1f}" y="{top}" width="{xb - xa:.1f}" height="{height}" '
                           f'fill="{color}"/>')
        for t, text, color in p.marks:
            if p.t0 <= t <= p.t1:
                out.append(f'<line x1="{X(t):.1f}" y1="{top - 2}" x2="{X(t):.1f}" y2="{bottom}" '
                           f'stroke="{color}" stroke-width="1" stroke-dasharray="3 3"/>')
                if text:
                    anchor = "end" if X(t) + len(text) * 6.0 + 6 > LEFT + pw else "start"
                    dx = -3 if anchor == "end" else 3
                    ty = top - 4 - 14 * label_row.get(t, 0)
                    out.append(f'<line x1="{X(t):.1f}" y1="{ty + 2}" x2="{X(t):.1f}" y2="{top - 2}" '
                               f'stroke="{color}" stroke-width="1" stroke-dasharray="3 3"/>')
                    out.append(f'<text x="{X(t) + dx:.1f}" y="{ty}" class="f" '
                               f'text-anchor="{anchor}" style="fill:{color}">{esc(text)}</text>')
        y = top
        for kind, h, pay in p.lanes:
            if kind == "dig":
                self._digital(out, p, X, y, h, pw, *pay)
            elif kind == "fld":
                label, items = pay
                if label:
                    out.append(f'<text x="{LEFT - 10}" y="{y + h / 2 + 4:.1f}" class="s" '
                               f'text-anchor="end">{esc(label)}</text>')
                for ta, tb, text, k in items:
                    xa, xb = max(X(ta), LEFT), min(X(tb), LEFT + pw)
                    if xb - xa < 1.5:
                        continue
                    fill, stroke = FILL.get(k, FILL["ctl"])
                    out.append(f'<rect x="{xa:.1f}" y="{y + 3}" width="{xb - xa:.1f}" height="{h - 6}" '
                               f'rx="2" fill="{fill}" stroke="{stroke}" stroke-width="0.8"/>')
                    for fs, cw in ((10, 6.0), (8.5, 5.1), (7.5, 4.5)):   # the largest that fits
                        if text and len(str(text)) * cw + 3 <= xb - xa:
                            out.append(f'<text x="{(xa + xb) / 2:.1f}" y="{y + h / 2 + 3.5:.1f}" '
                                       f'class="f" style="font-size:{fs}px" text-anchor="middle">'
                                       f'{esc(text)}</text>')
                            break
            elif kind == "tck":
                label, items, color = pay
                if label:
                    out.append(f'<text x="{LEFT - 10}" y="{y + h / 2 + 4:.1f}" class="s" '
                               f'text-anchor="end">{esc(label)}</text>')
                for t, text in items:
                    if p.t0 <= t <= p.t1:
                        out.append(f'<text x="{X(t):.1f}" y="{y + h / 2 + 4:.1f}" class="f" '
                                   f'text-anchor="middle" style="fill:{color}">{esc(text)}</text>')
            y += h
        # time axis
        step = nice_step(p.t1 - p.t0)
        out.append(f'<line x1="{LEFT}" y1="{y + 4}" x2="{LEFT + pw}" y2="{y + 4}" stroke="{RULE}"/>')
        k = math.ceil((p.t0 - p.origin) / step)
        while p.origin + k * step <= p.t1 + 1e-9:
            t = p.origin + k * step
            out.append(f'<line x1="{X(t):.1f}" y1="{y + 4}" x2="{X(t):.1f}" y2="{y + 8}" stroke="{MUTED}"/>')
            out.append(f'<text x="{X(t):.1f}" y="{y + 19}" class="s" text-anchor="middle">'
                       f'{fmt_t(k * step, step)}</text>')
            k += 1
        return y + 24

    def _digital(self, out, p, X, y, h, pw, label, ch, color, driver, sub, colors):
        from wavesim import value_at
        hi, lo = y + 6, y + h - 8
        out.append(f'<text x="{LEFT - 10}" y="{(hi + lo) / 2 + (0 if sub else 4):.1f}" class="l" '
                   f'text-anchor="end">{esc(label)}</text>')
        if sub:
            out.append(f'<text x="{LEFT - 10}" y="{(hi + lo) / 2 + 12:.1f}" class="s" '
                       f'text-anchor="end">{esc(sub)}</text>')
        # the segments of the trace inside the window: (ta, tb, value)
        pts = [(p.t0, value_at(ch, p.t0))] + [(t, v) for t, v in ch if p.t0 < t < p.t1]
        cuts = sorted(set([p.t0, p.t1] + [t for t, _ in pts] +
                          ([t for t, _ in driver if p.t0 < t < p.t1] if driver else [])))
        segs = []
        for a, b in zip(cuts, cuts[1:]):
            v = value_at(ch, a)
            c = color
            if driver is not None:
                c = colors[1] if value_at(driver, a) == "1" else colors[0]
            segs.append((a, b, v, c))
        # merge equal neighbours, then draw a path per colour run
        prev_y = None
        for a, b, v, c in segs:
            xa, xb = X(a), X(b)
            if v in "xz":
                ym = (hi + lo) / 2
                dash = ' stroke-dasharray="2 2"' if v == "z" else ""
                out.append(f'<path d="M{xa:.1f},{ym:.1f}H{xb:.1f}" fill="none" stroke="{c}" '
                           f'stroke-width="1.4"{dash}/>')
                prev_y = ym
                continue
            yv = hi if v == "1" else lo
            d = f"M{xa:.1f},{prev_y:.1f}V{yv:.1f}" if prev_y is not None and prev_y != yv else f"M{xa:.1f},{yv:.1f}"
            out.append(f'<path d="{d}H{xb:.1f}" fill="none" stroke="{c}" stroke-width="1.6" '
                       f'stroke-linejoin="round"/>')
            prev_y = yv
