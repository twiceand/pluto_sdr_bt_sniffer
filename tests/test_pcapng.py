# SPDX-License-Identifier: Apache-2.0
"""Validate frame bytes and timestamps independently of the installed profile."""
from pathlib import Path
from struct import unpack_from
import tempfile
import unittest

from ble_pcap import PcapWriter
from host.capture import Stats, binary_records, capture
from host.pluto import SLOT, normalize
from host.records import crc24


def blocks(data):
    while data:
        kind, length = unpack_from("<II", data)
        if length < 12 or length % 4 or length > len(data) or unpack_from("<I", data, length - 4)[0] != length:
            raise ValueError("invalid pcapng block framing")
        yield kind, data[8:length - 4]
        data = data[length:]


def packet(body):
    interface, hi, lo, size, original = unpack_from("<IIIII", body)
    if interface or size != original:
        raise ValueError("incorrect interface or truncated packet")
    pos = 20 + ((size + 3) & ~3)
    kind, length = unpack_from("<HH", body, pos)
    if kind != 1 or body[-4:] != bytes(4):
        raise ValueError("missing comment or end-of-options")
    return (hi << 32) | lo, body[20:20+size], body[pos+4:pos+4+length].decode("ascii")


class EnhancedTests(unittest.TestCase):
    def test_filtered_adv_to_connection_gap_and_raw_ticks(self):
        def slot(header, size, seq, tick):
            pdu = bytes([header, size]) + bytes(range(size))
            data = pdu + crc24(pdu)
            raw = SLOT.pack(seq, 38, 3, len(data), 4, tick, 107, data)
            return normalize(raw, 38, metadata=True)

        rows = [slot(0, 17, 30, 1), slot(2, 6, 31, 500), slot(5, 34, 32, 5851)]
        stats = {38: Stats(expected=None)}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.pcapng"
            with PcapWriter(path) as writer:
                capture(binary_records(rows, 0, False), writer, live=False, quiet=True,
                        stats=stats, binary=True, device_filter=lambda r: r.seq != 31)
            parts = list(blocks(path.read_bytes()))
        self.assertEqual([k for k, _ in parts], [0x0A0D0D0A, 1, 6, 6])
        self.assertEqual(unpack_from("<H", parts[1][1])[0], 256)
        self.assertIn(bytes.fromhex("09 00 01 00 09 00 00 00"), parts[1][1])
        start, first, comment = packet(parts[2][1])
        self.assertEqual(start, 62)
        self.assertNotIn("gap_ns", comment)
        self.assertIn("ch=38 mhz=2426 air_us=216", comment)
        self.assertEqual(first[0], 12)
        end, second, comment = packet(parts[3][1])
        self.assertEqual(second[10:], bytes.fromhex("d6be898e") + rows[2].packet)
        self.assertEqual(end - start, 365625)
        self.assertIn("seq=32 tick=5851 phase=4 epoch=107 drops=0", comment)
        self.assertIn("delta_ns=365625 gap_ns=149625", comment)
        self.assertEqual(stats[38].gaps, 0)

    def test_legacy_input_has_no_invented_hardware_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "example.pcapng"
            with PcapWriter(path) as writer:
                writer.write(bytes.fromhex("42090605040302c1020106c07ac0"), 37, 1700000000123456789)
            t, _, note = packet(list(blocks(path.read_bytes()))[2][1])
        self.assertEqual(t, 1700000000123456789)
        self.assertNotIn("phase=", note)
        self.assertNotIn("tick=", note)
