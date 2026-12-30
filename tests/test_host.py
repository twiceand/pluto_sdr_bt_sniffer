# SPDX-License-Identifier: Apache-2.0
"""Offline integration tests, including the actual replay command."""

import contextlib
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from host.capture import main
from host.records import Record, crc24, local_name


# Scapy BTLE.compute_crc fixtures, independent of the host implementation.
PACKETS = [bytes.fromhex(x) for x in (
    "400d0605040302c10609506c75746f f56e64",
    "410c0605040302c10102030405c2 8e4d08",
    "420d0605040302c10609506c75746f 14f5bc",
    "440d0605040302c10609506c75746f 369961",
    "460d0605040302c10609506c75746f d702b9",
)]
FMT = "<BBBBIQI42s2s"
START = dict(v=1, t="status", event="start", board="pluto", tick_hz=16_000_000,
             sample_rate_hz=8_000_000, anchor_ticks=1_000_000)
PKT = dict(v=1, t="pkt", ch=37, kind="adv", aa="8e89bed6", hw_ticks=17_000_000,
           pdu_type=2, plen=13, pdu_hex=PACKETS[2].hex(), crc_ok=True)


def lines(*events):
    return "".join(json.dumps(e) + "\n" for e in events)


def frame(packet=PACKETS[2], *, channel=37, seq=0, ticks=5, kind=1, drops=0):
    return struct.pack(FMT, 1, kind, channel, len(packet), seq, ticks, drops, packet, b"")


def read_pcap(path):
    data = path.read_bytes()[24:]
    result = []
    while data:
        sec, ns, size, _ = struct.unpack_from("<IIII", data)
        result.append((sec * 1_000_000_000 + ns, data[16], data[30:16 + size]))
        data = data[16 + size:]
    return result


class HostTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.binary = Path(tmp.name) / "packets.bin"
        self.pcap = Path(tmp.name) / "adv.pcap"

    def replay(self, *extra):
        return subprocess.run([sys.executable, "-B", "-m", "host.capture",
                               "--replay", self.binary, "-o", self.pcap, *extra],
                              cwd=ROOT, capture_output=True, text=True, timeout=15)

    def test_pdu_types_and_names(self):
        for packet in PACKETS:
            record = Record(*struct.unpack(FMT, frame(packet)))
            self.assertEqual(crc24(packet[:-3]), packet[-3:])
            self.assertIsNone(record.error())
        self.assertNotIn("Pluto", Record(*struct.unpack(FMT, frame(PACKETS[1]))).describe())
        self.assertEqual(local_name(b"\x02\x08P\x06\x09Pluto"), "Pluto")
        self.assertEqual(local_name(b"\xff\x09x"), "")

    def test_replay_sorts_and_validates(self):
        bad = PACKETS[2][:-1] + b"\x00"
        self.binary.write_bytes(
            frame(channel=39, ticks=100) + frame(bad, channel=38)
            + frame(b"", kind=2, drops=7) + frame(ticks=6, drops=7)
            + frame(channel=38, seq=1, ticks=30) + frame(channel=12)
            + frame(PACKETS[0][:-1], seq=1, ticks=50)
            + frame(bytes.fromhex("430d0605040302c10609506c75746f e4d80a")))
        result = self.replay("--start-ns", "123")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("c1:02:03:04:05:06 ADV_NONCONN_IND name='Pluto'", result.stdout)
        self.assertIn("CH37 packets=1 status=1 bad_crc=0 invalid=2 drops=7 gaps=0", result.stdout)
        self.assertIn("CH38 packets=1 status=0 bad_crc=1 invalid=0 drops=0 gaps=0", result.stdout)
        self.assertIn("invalid_channel=1", result.stdout)
        self.assertEqual(read_pcap(self.pcap), [
            (183, 0, PACKETS[2]), (423, 12, PACKETS[2]), (1123, 39, PACKETS[2])])

    def test_quiet_and_gap(self):
        self.binary.write_bytes(frame(seq=2))
        result = self.replay("--quiet")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("ADV_NONCONN_IND", result.stdout)
        self.assertIn("gaps=2", result.stdout)
        self.assertEqual(read_pcap(self.pcap), [(50, 0, PACKETS[2])])
        self.assertNotEqual(self.replay().returncode, 0)

    def test_only_scan_req_filtered_after_sequence_and_crc_checks(self):
        scan = bytes([3, 12]) + bytes(range(12))
        connect = bytes([5, 34]) + bytes(range(34))
        self.binary.write_bytes(
            frame(seq=0) + frame(scan + crc24(scan), seq=1)
            + frame(connect + crc24(connect), seq=2)
            + frame(scan + b"\0\0\0", seq=3) + frame(seq=4))
        result = self.replay("--quiet")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CH37 packets=3 status=0 bad_crc=1 invalid=0 drops=0 gaps=0 "
                      "reordered=0 filtered_requests=1 connect_ind=1", result.stdout)
        self.assertEqual(read_pcap(self.pcap)[1], (50, 0, connect + crc24(connect)))

    def test_connect_ind_length_crc_and_summary(self):
        connect = bytes.fromhex("e522 010203040506 112233445566 23d4b9d7 d327da "
                                "02 0400 1800 0000 f401 ffffffff1f 2b")
        good = connect + crc24(connect)
        short = bytes([5, 33]) + connect[2:-1]
        self.binary.write_bytes(frame(short + crc24(short), channel=38, seq=0) +
                                frame(good[:-1] + bytes([good[-1] ^ 1]), channel=38, seq=1) +
                                frame(good, channel=38, ticks=40, seq=2))
        result = self.replay()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("CONNECT_IND 06:05:04:03:02:01 -> 66:55:44:33:22:11", result.stdout)
        self.assertIn("AA=0xd7b9d423 CRCInit=0xda27d3 interval=30ms", result.stdout)
        self.assertIn("CH38 packets=1 status=0 bad_crc=1 invalid=1", result.stdout)
        self.assertEqual(read_pcap(self.pcap), [(400, 12, good)])

    def test_truncation(self):
        self.binary.write_bytes(frame()[:-1])
        result = self.replay()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("truncated", result.stderr)
        self.assertFalse(self.pcap.exists())

    def test_ndjson_file_uses_start_anchor_and_received_crc(self):
        vector = bytes.fromhex("422006050403020119095344522f426c7565746f6f74682f4c6f772f"
                               "456e65726779e87d36")
        self.binary.write_text(lines(
            START, PKT, dict(PKT, crc_ok=False), dict(PKT, crc_checked=False),
            dict(PKT, crc_ok=None), dict(PKT, pdu_hex=PACKETS[2].hex()[:-2] + "ff"),
            dict(PKT, pdu_type=3, pdu_hex="430d0605040302c10609506c75746fe4d80a"),
            dict(PKT, pdu_type=1), dict(PKT, pdu_hex="123"), dict(PKT, aa="00000000"),
            dict(PKT, ch=39, hw_ticks=1_000_003, plen=32, pdu_hex=vector.hex()),
            dict(v=1, t="stats", crc_ok=100), dict(v=1, t="status", event="stop")),
            encoding="utf-8")
        result = subprocess.run([sys.executable, "-B", "-m", "host.capture",
                                 "--ndjson", self.binary, "-o", self.pcap],
                                cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("bad_crc=4 invalid=4", result.stdout)
        self.assertIn("SDR/Bluetooth/Low/Energy", result.stdout)
        self.assertEqual(read_pcap(self.pcap), [(187, 39, vector), (1_000_000_000, 0, PACKETS[2])])

    def test_ndjson_stdin_and_wrap(self):
        raw = lines(dict(START, anchor_ticks=(1 << 64) - 1), dict(PKT, hw_ticks=1))
        result = subprocess.run([sys.executable, "-B", "-m", "host.capture", "--ndjson", "-",
                                 "--start-ns", "999", "-o", self.pcap],
                                input=raw, cwd=ROOT, capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(read_pcap(self.pcap), [(1124, 0, PACKETS[2])])

    def test_ndjson_stdin_wall_clock(self):
        with patch("sys.stdin", io.StringIO(lines(START, PKT))), \
                patch("time.time_ns", return_value=1824), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["--ndjson", "-", "-o", str(self.pcap)]), 0)
        self.assertEqual(read_pcap(self.pcap), [(1_000_001_824, 0, PACKETS[2])])

    def test_ndjson_malformed_session(self):
        for i, raw in enumerate((lines(PKT), lines(dict(START, tick_hz=0)), "{oops\n")):
            out = self.pcap.with_suffix(f".{i}.pcap")
            with patch("sys.stdin", io.StringIO(raw)), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(main(["--ndjson", "-", "-o", str(out)]), 1)
            self.assertEqual(read_pcap(out), [])

    def test_live_clock_and_shutdown(self):
        closed = []

        @contextlib.contextmanager
        def pluto_records(uri, channel, *, duration_s=None):
            self.assertEqual((uri, channel), ("test:", 37))

            def stream():
                yield frame(ticks=200)
                self.assertEqual(read_pcap(self.pcap), [(5000, 0, PACKETS[2])])
                yield frame(ticks=209, seq=1)
                raise KeyboardInterrupt

            try:
                yield stream()
            finally:
                closed.append(True)

        fake = SimpleNamespace(pluto_records=pluto_records)
        with patch.dict(sys.modules, {"host.pluto": fake}), patch("time.time_ns", return_value=5000), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--live", "--uri", "test:", "-o", str(self.pcap)]), 0)
        self.assertTrue(closed)
        self.assertEqual(read_pcap(self.pcap)[1], (5090, 0, PACKETS[2]))
