"""CPython-only helpers: the assembler and the repository's paths."""
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
PBE_V1 = os.path.join(REPO, "pbe_v1")
PROGRAMS = os.path.join(PBE_V1, "programs")
ASM = os.path.join(PBE_V1, "tools", "pbe_asm.py")


def program(name):
    """Path of a program in pbe_v1/programs ('uart_tx' or 'uart_tx.pbe')."""
    if not name.endswith(".pbe"):
        name += ".pbe"
    return os.path.join(PROGRAMS, name)


def assemble_sources(sources):
    """Run pbe_asm.py on `file.pbe[@[engine:]word]` sources; returns the hex text.

    A bare program name ('uart_tx@1:8') is looked up in pbe_v1/programs."""
    args = []
    for s in sources:
        path, _, at = s.partition("@")
        if not os.path.exists(path):
            path = program(path)
        args.append(path + ("@" + at if at else ""))
    with tempfile.TemporaryDirectory() as d:
        out = os.path.join(d, "image.hex")
        r = subprocess.run([sys.executable, ASM, "-o", out] + args, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError("pbe_asm.py failed:\n" + r.stdout + r.stderr)
        with open(out) as f:
            return f.read()


def assemble_text(text, at="0:0"):
    """Assemble program text placed at `engine:word`; returns the hex text."""
    with tempfile.TemporaryDirectory() as d:
        src = os.path.join(d, "prog.pbe")
        with open(src, "w") as f:
            f.write(text)
        return assemble_sources([src + "@" + at])
