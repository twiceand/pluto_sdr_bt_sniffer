# SPDX-License-Identifier: Apache-2.0
"""Verify the wire format independently of the demodulator."""

import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ble_pcap import PcapWriter


# ADV_NONCONN_IND with AdvA c1:02:03:04:05:06. CRC checked against Scapy.
ADV = bytes.fromhex("42 09 06 05 04 03 02 c1 02 01 06 c0 7a c0")


class PcapTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "adv.pcap"

    def test_primary_channels_and_unix_nanoseconds(self):
        with PcapWriter(self.path) as out:
            for ch in (37, 38, 39):
                out.write(ADV, ch, 1_700_000_000_123_456_789)
            out.flush()
            data = self.path.read_bytes()

        self.assertEqual(struct.unpack("<IHHIIII", data[:24]),
                         (0xA1B23C4D, 2, 4, 0, 0, 65535, 256))
        data = data[24:]
        for rf_index in (0, 12, 39):
            self.assertEqual(struct.unpack("<IIII", data[:16]),
                             (1_700_000_000, 123_456_789, 28, 28))
            self.assertEqual(struct.unpack("<BbbBIH", data[16:26]),
                             (rf_index, 0, 0, 0, 0x8E89BED6, 0x0C11))
            self.assertEqual(data[26:44], bytes.fromhex("d6 be 89 8e") + ADV)
            data = data[44:]
        self.assertEqual(data, b"")

    def test_no_clobber_after_interrupt(self):
        with self.assertRaises(KeyboardInterrupt):
            with PcapWriter(self.path) as out:
                out.write(ADV, 37, 0)
                raise KeyboardInterrupt
        with self.assertRaises(FileExistsError):
            PcapWriter(self.path)
        self.assertTrue(self.path.read_bytes().endswith(ADV))

    def test_invalid_record_does_not_write(self):
        with PcapWriter(self.path) as out:
            for args in ((ADV, 12, 0), (ADV[:-1], 38, 0), (ADV, 39, -1)):
                with self.assertRaises(ValueError):
                    out.write(*args)
        self.assertEqual(self.path.stat().st_size, 24)
