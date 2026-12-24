import os
import subprocess
import sys
import unittest
from unittest.mock import patch

from harbor import run
from transfer import Transfer


class TestTransfer(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.events = []
        self.meter = Transfer("toolchain", self.events.append, lambda: self.now)

    def test_elan_terminal(self):
        self.meter.feed("\x1b[1minfo: \x1b(B\x1b[mdownloading https://example.test/lean\r\n")
        self.assertEqual(self.events[-1]["phase"], "downloading")
        self.meter.feed("\r 30.2 MiB / 579.")
        self.meter.feed("5 MiB (  5 %)   1 MiB/s ETA: Unknown")
        self.assertEqual(self.events[-1]["current"], round(30.2 * 1024**2))
        self.assertEqual(self.events[-1]["eta"], 549)
        self.now = 61
        self.meter.tick()
        self.assertTrue(self.events[-1]["stalled"])
        self.assertIsNone(self.events[-1]["eta"])
        self.now += 1
        self.meter.feed("\r 31 MiB / 579.5 MiB ( 5 %)")
        self.assertFalse(self.events[-1]["stalled"])
        self.meter.feed("\r\ninfo: installing component 'lean'")
        self.assertEqual(self.events[-1]["phase"], "extracting")
        self.assertIsNone(self.events[-1]["total"])

    def test_unknown_length(self):
        self.meter.feed("\rTotal: 15.0 MiB Speed: 2.0 MiB/s")
        self.assertEqual(self.events[-1]["speed"], 2 * 1024**2)
        self.assertIsNone(self.events[-1]["total"])
        self.assertIsNone(self.events[-1]["eta"])

    def test_cache(self):
        m = Transfer("cache", self.events.append, lambda: self.now)
        m.feed("Attempting to download 50 file(s)\nDownloaded: 3 file(s) [attempted 5/50 = 10%]")
        self.assertEqual(self.events[-1]["current"], 5)
        self.assertEqual(self.events[-1]["success"], 3)
        self.now = 2
        m.feed("\rDownloaded: 23 file(s) [attempted 25/50 = 50%]")
        self.assertEqual(self.events[-1]["speed"], 10)
        m.feed("\rDownloaded: 48 file(s) [attempted 50/50 = 100%]")
        self.assertEqual(self.events[-1]["success"], 48)
        m.feed("\nStill decompressing downloaded files...\n")
        self.assertEqual(self.events[-1]["phase"], "extracting")
        m.feed("Attempting to download 2 file(s)\n")
        self.assertIsNone(self.events[-1]["current"])
        self.assertEqual(self.events[-1]["total"], 2)

    def test_pty_and_fallback(self):
        code = "import os;print('1 MiB / 2 MiB ( 50 %)' if os.isatty(1) else 'pipe')"
        output = []
        run(sys.executable, "-c", code, output=output.append, transfer=self.meter, timeout=5)
        self.assertEqual(self.events[-1]["total"], 2 * 1024**2)
        with patch.object(os, "openpty", side_effect=OSError):
            run(sys.executable, "-c", code, output=output.append, transfer=self.meter, timeout=5)
        self.assertIn("pipe", "".join(output))
        with self.assertRaises(subprocess.TimeoutExpired):
            run(sys.executable, "-c", "import time; time.sleep(3)", output=output.append,
                transfer=self.meter, timeout=0.1)
