# SPDX-License-Identifier: Apache-2.0
import io
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path
import tempfile
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch

from ble_pcap import PcapWriter
from host.extcap import main
from host.link import LinkDecoder, ADVERTISER
from host.pluto import SLOT, ScanPlan, _read_slots
from host.records import crc24
from host.toolbar import DeviceList, DEVICE, SET

# Validated via XSim; CRC is in received byte order, not the Nordic RXCRC register.
REQ = bytes.fromhex("e5220102030405062632d44195fb23d4b9d7d327da02000006000000f401ffffffff1f2be692f4")
VERSION = bytes.fromhex("03060c0d590001002ca872")
NOTIFY = bytes.fromhex("0209050004001b1c000048af4864")


def feed(decoder, seq, data, *, channel=15, flags=0x93, frag=0, tick=100, event=0):
    return decoder.feed(SLOT.pack(seq, channel, flags, len(data), frag << 3, tick,
                                  (12 << 16) | event, data))


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.decoder = LinkDecoder((37,38,39))
        self.request = feed(self.decoder, 0, REQ, flags=3, channel=38, tick=1)
        self.assertIsNone(self.request.error())

    def test_data_channel_zero_and_empty_ll(self):
        empty = bytes.fromhex("0100")
        packet = empty + crc24(empty, 0xda27d3)
        row = feed(self.decoder, 1, packet, channel=0)
        self.assertIsNone(row.error())
        self.assertEqual(row.link_aa, 0xd7b9d423)
        self.assertEqual(row.event, 0)
        self.assertIsNone(row.pdu_type)
        self.assertEqual(replace(row, crc_init=0x555555).error(), "crc")

    def test_context_and_gaps_fail_closed(self):
        for ch, body in ((37, REQ), (39, REQ[:-1]+b"\x00")):
            dec = LinkDecoder((37,38,39))
            other = bytearray(body)
            if ch == 37:
                other[8] ^= 1
                other[-3:] = crc24(other[:-3])
            feed(dec, 0, other, channel=ch, flags=3)
            with self.assertRaisesRegex(ValueError, "CONNECT_IND"):
                feed(dec, 1, VERSION)
        with self.assertRaisesRegex(RuntimeError, "discontinuity"):
            feed(self.decoder, 2, VERSION)

    def test_reassemble_and_validate_slots(self):
        msg = bytes([2, 255]) + bytes(range(255))
        packet = msg + crc24(msg, 0xda27d3)
        for idx in range(7):
            result = feed(self.decoder, idx+1, packet[idx*42:(idx+1)*42],
                          flags=0xdb if idx<6 else 0xd3, frag=idx, event=65535)
            if idx < 6:
                self.assertIsNone(result)
        self.assertEqual(result.packet, packet)
        self.assertEqual((result.seq, result.event, result.phy), (1, 65535, 2))
        self.assertIsNone(result.error())
        self.decoder.finish()

    def test_wrong_fragment_context_or_missing_tail(self):
        feed(self.decoder, 1, bytes(42), flags=0x9b)
        with self.assertRaisesRegex(ValueError, "incomplete"):
            self.decoder.finish()
        with self.assertRaisesRegex(ValueError, "metadata"):
            feed(self.decoder, 2, bytes(8), frag=1, event=1)

    def test_encryption_setup_ends_plaintext_context(self):
        msg = bytes([3, 23, 3]) + bytes(22)
        feed(self.decoder, 1, msg+crc24(msg, 0xda27d3))
        with self.assertRaisesRegex(ValueError, "CONNECT_IND"):
            feed(self.decoder, 2, NOTIFY)

    def test_native_rf_fields_and_filter(self):
        device = DeviceList(lambda *a: None)
        device.control(DEVICE, SET, ADVERTISER.encode())
        row = feed(self.decoder, 1, NOTIFY, channel=36, flags=0xe3, event=2)
        self.assertIsNone(row.error())
        self.assertTrue(device(row))
        device.control(DEVICE, SET, b"01:02:03:04:05:06 public")
        self.assertFalse(device(row))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp)/"link.pcap"
            with PcapWriter(path) as out:
                out.write(row.packet, row.channel, 10, metadata=row)
            raw = path.read_bytes()[40:]
        self.assertEqual(raw[0], 38)
        self.assertEqual(raw[4:8], raw[10:14])
        self.assertEqual(raw[8:10], bytes.fromhex("914d"))
        self.assertEqual(raw[14:], NOTIFY)

    @patch("host.extcap.scan_modes", return_value=(True,False))
    def test_scan_image_does_not_offer_follow(self, available):
        with redirect_stdout(io.StringIO()) as output:
            main(["--extcap-interfaces"])
        self.assertIn("pluto_ble_scan", output.getvalue())
        self.assertNotIn("pluto_ble_hr", output.getvalue())

    def test_deadline_finishes_only_current_pdu(self):
        attrs = {k: NS(value="0") for k in ("queue_drops", "host_drops", "iq_overflows",
                                          "fault", "io_errors")}
        msg = bytes([2, 40]) + bytes(range(40))
        data = msg + crc24(msg, 0xda27d3)
        req = SLOT.pack(0, 38, 3, len(REQ), 0, 1, 1, REQ)
        first = SLOT.pack(1, 15, 0x9b, 42, 0, 100, 2<<16, data[:42])
        tail = SLOT.pack(2, 15, 0x93, 3, 8, 100, 2<<16, data[42:])
        extra = SLOT.pack(3, 15, 0xa3, len(NOTIFY), 0, 200, 2<<16, NOTIFY)
        heartbeat = SLOT.pack(0, 37, 0, 0, 0, 0, 0, b"")
        for last, times in [(tail + extra, [1, 2.1, 2.2]), (heartbeat, [1, 2.1, 3.2])]:
            buf = NS(refill=lambda: None, read=iter([req + first, last]).__next__)
            with patch("host.pluto.time.monotonic", side_effect=times):
                records = _read_slots(buf, NS(attrs=attrs), ScanPlan(follow=True), 1)
                if last == heartbeat:
                    with self.assertRaisesRegex(ValueError, "incomplete"):
                        list(records)
                else:
                    self.assertEqual([r.packet for r in records], [REQ, data])
