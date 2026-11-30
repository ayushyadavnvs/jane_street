"""The zynq backend without a board: the register window on a plain file (as /dev/mem would
be), the UIO lookup on a fake sysfs, and AxiHostPort's ID check. `make -C host test-upy`."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pbe.axi import AxiError, AxiHostPort, ID_VALUE  # noqa: E402
from pbe.backends import zynq  # noqa: E402


class ZynqBackend(unittest.TestCase):
    def window(self):
        fd, path = tempfile.mkstemp()
        os.write(fd, b"\0" * zynq.WINDOW)
        os.close(fd)
        self.addCleanup(os.unlink, path)
        return zynq.Mmio(os.open(path, os.O_RDWR), 0)

    def test_mmio(self):
        m = self.window()
        m.write32(0x10, 0xDEADBEEF)
        m.write32(0x14, -1)
        self.assertEqual(m.read32(0x10), 0xDEADBEEF)
        self.assertEqual(m.read32(0x14), 0xFFFFFFFF)

    def test_id_check(self):
        m = self.window()
        with self.assertRaises(AxiError):
            AxiHostPort(m)
        m.write32(0, ID_VALUE)
        AxiHostPort(m)

    def test_find_uio(self):
        # BUG-196: the module's own open() shadowed the builtin find_uio used for sysfs
        with tempfile.TemporaryDirectory() as d:
            for n, name in (("uio0", "axi-pmon"), ("uio3", "pbe_axi_host")):
                os.mkdir(os.path.join(d, n))
                with open(os.path.join(d, n, "name"), "w") as f:
                    f.write(name + "\n")
            self.assertEqual(zynq.find_uio(base=d), "/dev/uio3")


if __name__ == "__main__":
    unittest.main()
