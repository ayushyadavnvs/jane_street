"""Program images: the assembler's output (pbe_v1/tools/pbe_asm.py).

An image is 512 words: engine 0's 256-word memory, then engine 1's. `Image.from_hex` reads the
assembler's hex file (one 16-bit word per line); `Image.assemble` runs the assembler (CPython
only) on `prog.pbe@engine:word` sources. MicroPython: copy .hex files to the board and use
from_hex.
"""

PM_WORDS = 256


class Image:
    def __init__(self, words=None, engines=None):
        # words: 512 ints; engines: which engines the image is meant for (both by default)
        self.words = list(words) if words is not None else [0] * (2 * PM_WORDS)
        if len(self.words) != 2 * PM_WORDS:
            raise ValueError("an image has 512 words, got %d" % len(self.words))
        self.engines = tuple(engines) if engines is not None else self.used_engines()

    def used_engines(self):
        """The engines whose memory holds any non-zero word."""
        out = []
        for e in (0, 1):
            if any(self.words[e * PM_WORDS:(e + 1) * PM_WORDS]):
                out.append(e)
        return tuple(out)

    def engine_words(self, e):
        return self.words[e * PM_WORDS:(e + 1) * PM_WORDS]

    def engine_bytes(self, e):
        """Engine e's memory as the 512 bytes the host streams into PM_DATA (high byte first)."""
        b = bytearray(2 * PM_WORDS)
        for i, w in enumerate(self.engine_words(e)):
            b[2 * i] = (w >> 8) & 0xFF
            b[2 * i + 1] = w & 0xFF
        return bytes(b)

    @classmethod
    def from_hex_text(cls, text, engines=None):
        words = []
        for line in text.split("\n"):
            line = line.split("//")[0].strip()
            if not line or line.startswith("@"):
                continue
            words.append(int(line, 16) & 0xFFFF)
        if len(words) < 2 * PM_WORDS:
            words += [0] * (2 * PM_WORDS - len(words))
        return cls(words[:2 * PM_WORDS], engines)

    @classmethod
    def from_hex(cls, path, engines=None):
        with open(path) as f:
            return cls.from_hex_text(f.read(), engines)

    @classmethod
    def assemble(cls, *sources, engines=None):
        """Assemble `file.pbe[@[engine:]word]` sources with pbe_v1/tools/pbe_asm.py (CPython)."""
        from .tools import assemble_sources
        return cls.from_hex_text(assemble_sources(sources), engines)

    def __repr__(self):
        return "Image(engines=%r)" % (self.engines,)
