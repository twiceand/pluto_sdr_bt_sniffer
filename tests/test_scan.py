# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest.mock import Mock
from host.scan_test import pack, parse, scan


class ScanTest(unittest.TestCase):
    def test_alc_order(self):
        self.assertEqual(pack([bytes(15) + bytes([k]) for k in (180,176,166)]), 0xa6b0b4)

    def test_numeric_status(self):
        valid = [0x54000021, 90, 11, 12, 13, 0x65fa, 38, 0, 0, 0]
        summary = parse(" ".join(map(str, valid)))
        self.assertEqual((summary["last_dbfs"], summary["last_channel"]), (-6, 37))
        for idx, val in [(0, 0x54000025), (0, 0x54030021), (1, 89), (5, 0), (6, 30),
                         (7, 1), (8, 1), (9, 1)]:
            bad = valid.copy()
            bad[idx] = val
            with self.assertRaises(RuntimeError):
                parse(" ".join(map(str, bad)))

    def test_old_driver_rejected_before_tuning(self):
        ctx = Mock()
        ctx.find_device.return_value.attrs = {}
        with self.assertRaisesRegex(RuntimeError, "R3"):
            scan(None, ctx, [0,0,0])
        ctx.find_device.return_value.reg_read.assert_not_called()
