# SPDX-License-Identifier: Apache-2.0
"""Exercise USB selection and the board/host distinction with no hardware."""

import contextlib
import io
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from doctor import check_devices, choose_usb


class DoctorTests(unittest.TestCase):
    def test_discovery(self):
        contexts = {"ip:pluto.local": "PlutoSDR", "usb:1.1.0": "Unrelated IIO board"}
        with self.assertRaisesRegex(RuntimeError, "No USB"):
            choose_usb(contexts)
        contexts["usb:1.47.5"] = "0456:b673"
        self.assertEqual(choose_usb(contexts), "usb:1.47.5")
        contexts["usb:1.48.5"] = "Analog Devices PlutoSDR"
        with self.assertRaisesRegex(RuntimeError, "Multiple"):
            choose_usb(contexts)

    def test_monitoring_only_firmware(self):
        iio = Mock()
        ctx = iio.Context.return_value
        ctx.attrs = {}
        ctx.devices = [SimpleNamespace(name=n) for n in ("adm1177-iio", "xadc")]
        with contextlib.redirect_stdout(io.StringIO()) as report:
            self.assertFalse(check_devices(iio, "usb:1.1.5"))
            self.assertIn("ad9361-phy", report.getvalue())
            ctx.devices.extend(SimpleNamespace(name=n) for n in
                               ("ad9361-phy", "cf-ad9361-lpc", "cf-ad9361-dds-core-lpc"))
            self.assertTrue(check_devices(iio, "usb:1.1.5"))
