# SPDX-License-Identifier: Apache-2.0
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from host.pluto import SessionBoundary, ScanPlan, arm_scan, normalize, scan_available, SLOT
from host.records import RECORD, Record


def sample(ch, seq, ticks, epoch, size=12, flags=3):
    return SLOT.pack(seq, ch, flags, size, 0, ticks, epoch, bytes(42))


class AutoScanTests(unittest.TestCase):
    def test_mixed_channels_global_sequence_and_epoch_wrap(self):
        plan = ScanPlan()
        rows = [sample(37, 0xfffffffe, 16, 0xfffffffe), sample(37, 0, 0, 0, size=0),
                sample(38, 0xffffffff, 32, 0xffffffff, flags=1), sample(39, 0, 48, 0),
                sample(38, 1, 64, 2)]
        out = [Record(*RECORD.unpack(normalize(r, plan))) for r in rows]
        self.assertEqual([r.channel for r in out], [37, 37, 38, 39, 38])
        self.assertEqual([r.ticks for r in out], [100, 0, 200, 300, 400])

    def test_mask_and_order(self):
        plan = ScanPlan(5, 20)
        normalize(sample(37, 10, 100, 1), plan)
        normalize(sample(39, 11, 110, 2), plan)
        with self.assertRaises(ValueError):
            normalize(sample(38, 12, 120, 3), plan)
        for bad in (sample(39, 12, 120, 3), sample(37, 13, 120, 3),
                    sample(37, 12, 90, 3), sample(37, 12, 120, 1)):
            with self.assertRaises(RuntimeError):
                normalize(bad, plan)
        for mask, ms in [(0, 10), (8, 10), (7, 0), (7, 1001)]:
            with self.assertRaises(ValueError):
                ScanPlan(mask, ms)

    def test_old_driver_rejected(self):
        ctx = NS(find_device=lambda name: NS(attrs={"scan_test": None}))
        with patch("host.pluto.iio_context", return_value=(None, ctx)):
            self.assertFalse(scan_available())
        with self.assertRaisesRegex(RuntimeError, "continuous"), arm_scan(None, NS(attrs={}), ScanPlan()):
            self.fail()

    def test_failed_buffer_disarms_without_host_lo_writes(self):
        events = []

        class Ctl:
            @property
            def value(self):
                return events[-1].split()[0] if events else "0"

            @value.setter
            def value(self, v):
                events.append(v)

        rx_attrs = dict(sampling_frequency=NS(value="30720000"), rf_bandwidth=NS(value="18000000"),
                        gain_control_mode=NS(value="slow_attack"))

        class Phy:
            def find_channel(self, name, output):
                if (name, output) == ("voltage0", False):
                    return NS(attrs=rx_attrs)
                assert (name, output) == ("altvoltage1", True)
                return NS(attrs={"powerdown": NS(value="1")})

            def reg_read(self, address):
                assert address == 0x25a
                return 0

        with self.assertRaises(OSError), arm_scan(Phy(), NS(attrs={"scan_stream_v2": Ctl()}), ScanPlan(6, 25)):
            self.assertEqual([v.value for v in rx_attrs.values()], ["8000000", "2000000", "fast_attack"])
            raise OSError("failed to open")
        self.assertEqual(events, ["6 25", "0"])
        with arm_scan(Phy(), NS(attrs={"scan_stream_v2": Ctl()}), 38):
            self.assertEqual(events[-1], "2 0")
        self.assertEqual(events[-1], "0")

    def test_only_board_managed_streaming_is_advertised(self):
        for attr, expected in (("scan_test", False), ("scan_stream", False), ("scan_stream_v2", True)):
            ctx = NS(find_device=lambda name: NS(attrs={attr: None}))
            with patch("host.pluto.iio_context", return_value=(None, ctx)):
                self.assertEqual(scan_available(), expected)

    def test_stale_usb_tail_only_ignored_before_matching_boundary(self):
        boundary = SessionBoundary(0xffffffff)
        def marker(seq):
            return SLOT.pack(seq, 37, 0, 0, 0, 0, 0, b"S5RX")
        wrong = sample(38, 20, 16, 7)
        self.assertFalse(boundary.accept(wrong))
        self.assertFalse(boundary.accept(marker(0xffffffff)))
        self.assertFalse(boundary.accept(marker(1)))
        self.assertTrue(boundary.accept(wrong))
        with self.assertRaises(ValueError):
            normalize(wrong, ScanPlan(5, 20))

    def test_missing_start_marker_fails_closed(self):
        boundary = SessionBoundary(21)
        for _ in range(512):
            self.assertFalse(boundary.accept(sample(37, 20, 16, 7)))
        with self.assertRaisesRegex(RuntimeError, "missing"):
            boundary.accept(sample(37, 21, 32, 8))
