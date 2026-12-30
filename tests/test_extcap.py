# SPDX-License-Identifier: Apache-2.0
from contextlib import redirect_stdout
import io
import unittest
from unittest.mock import patch

from host.extcap import main


class ExtcapTests(unittest.TestCase):
    def query(self, option):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main([option, "--extcap-interface=pluto_ble"]), 0)
        return output.getvalue()

    @patch("host.extcap.scan_modes", return_value=(False, False))
    def test_discovery(self, available):
        with redirect_stdout(io.StringIO()) as output:
            self.assertEqual(main(["--extcap-interfaces", "--extcap-version=4.2"]), 0)
        self.assertIn("interface {value=pluto_ble}{display=PlutoSDR BLE Sniffer}", output.getvalue())
        self.assertNotIn("pluto_ble_scan", output.getvalue())
        self.assertIn("{number=256}", self.query("--extcap-dlts"))

    def test_channels(self):
        config = self.query("--extcap-config")
        self.assertIn("{call=--channel}", config)
        self.assertEqual(config.count("{default=true}"), 1)
        for ch in (37, 38, 39):
            self.assertIn(f"{{value={ch}}}", config)
        self.assertIn("CH37 (2402 MHz)}{default=true}", config)

    @patch("host.extcap.scan_modes", return_value=(True, True))
    def test_scan_discovery_and_config(self, available):
        with redirect_stdout(io.StringIO()) as output:
            main(["--extcap-interfaces"])
            main(["--extcap-config", "--extcap-interface", "pluto_ble_scan"])
            main(["--extcap-dlts", "--extcap-interface", "pluto_ble_scan"])
        text = output.getvalue()
        self.assertIn("interface {value=pluto_ble_scan}{display=PlutoSDR BLE Auto Scan (advertising only)}", text)
        self.assertIn("{value=7}{display=37 + 38 + 39}{default=true}", text)
        self.assertIn("{value=5}{display=37 + 39}", text)
        self.assertIn("{range=1,1000}{default=10}", text)
        self.assertIn("{number=256}", text)
        self.assertIn("interface {value=pluto_ble_hr}{display=PlutoSDR BLE HR Follow}", text)
        available.assert_called_once_with()

    @patch("host.extcap.PcapWriter")
    @patch("host.extcap.pluto_records")
    def test_scan_capture(self, source, writer):
        args = ["--capture", "--extcap-interface", "pluto_ble_scan", "--fifo", "test"]
        self.assertEqual(main(args), 0)
        source.assert_called_once_with(None, "auto", scan_mask=7, dwell_ms=10, metadata=True)
        self.assertEqual(main(args + ["--scan-mask", "3", "--dwell-ms", "25"]), 0)
        source.assert_called_with(None, "auto", scan_mask=3, dwell_ms=25, metadata=True)
