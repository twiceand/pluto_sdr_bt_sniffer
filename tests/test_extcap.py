# SPDX-License-Identifier: Apache-2.0
from contextlib import redirect_stdout
import io
import unittest

from host.extcap import main


class ExtcapTests(unittest.TestCase):
    def query(self, option):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main([option, "--extcap-interface=pluto_ble"]), 0)
        return output.getvalue()

    def test_discovery(self):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--extcap-interfaces", "--extcap-version=4.2"]), 0)
        self.assertIn("interface {value=pluto_ble}{display=PlutoSDR BLE Sniffer}", output.getvalue())
        self.assertIn("{number=256}", self.query("--extcap-dlts"))

    def test_channels(self):
        config = self.query("--extcap-config")
        self.assertIn("{call=--channel}", config)
        self.assertEqual(config.count("{default=true}"), 1)
        for ch in (37, 38, 39):
            self.assertIn(f"{{value={ch}}}", config)
        self.assertIn("CH37 (2402 MHz)}{default=true}", config)
