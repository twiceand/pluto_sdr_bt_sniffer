# SPDX-License-Identifier: Apache-2.0
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from host.scan_test import pack, parse, scan, repeat_scans, reconcile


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

    def test_accounting(self):
        row = dict(fpga_good=12, fpga_bad=4, good=[3, 4, 5], records=16)
        reconcile(row)
        for key in ("fpga_good", "fpga_bad", "records"):
            with self.assertRaises(RuntimeError):
                reconcile({**row, key: row[key] + 1})

    @patch("host.scan_test.scan")
    def test_repeat_keeps_failures(self, do_scan):
        ctx = Mock()
        ctx.find_device.return_value.attrs = {"rx_good": Mock(value="12"), "rx_bad": Mock(value="4")}
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "repeat.jsonl"
            do_scan.side_effect = [dict(hops=90, good=[3, 4, 5], records=16),
                                   RuntimeError("iq_overflows: 1")]
            with self.assertRaisesRegex(RuntimeError, "iq_overflows"):
                repeat_scans(None, ctx, [0, 0, 0], 3, path)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            self.assertEqual(rows[0]["fpga_good"], 12)
            self.assertEqual(rows[1], dict(run=2, error="iq_overflows: 1"))

    @patch("host.scan_test.scan")
    def test_repeat_sums_windows_and_channels(self, do_scan):
        ctx = Mock()
        ctx.find_device.return_value.attrs = {"rx_good": Mock(value="12"), "rx_bad": Mock(value="4")}
        do_scan.side_effect = [dict(hops=90, good=[3, 4, 5], records=16),
                               dict(hops=90, good=[5, 4, 3], records=16)]
        with TemporaryDirectory() as tmp:
            result = repeat_scans(None, ctx, [0, 0, 0], 2, Path(tmp) / "repeat.jsonl")
        self.assertEqual(result, dict(runs=2, hops=180, records=32, good=[8, 8, 8], fpga_bad=8))
