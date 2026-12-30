# SPDX-License-Identifier: Apache-2.0
"""Exercise the checked-in Lua plugin in an isolated Wireshark profile."""
import os
from pathlib import Path
import shutil
from struct import pack
import subprocess
import tempfile
from types import SimpleNamespace
import unittest

from ble_pcap import PcapWriter
from host.records import crc24


class GattTests(unittest.TestCase):
    def setUp(self):
        self.tshark = shutil.which("tshark") or Path(os.getenv("ProgramFiles", "")) / "Wireshark/tshark.exe"
        if not Path(self.tshark).is_file():
            self.skipTest("TShark unavailable")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "test.pcapng"
        ws = Path(__file__).resolve().parents[1] / "wireshark"
        shutil.copytree(ws / "PlutoSDR_BLE", self.root / "profiles/PlutoSDR_BLE")
        (self.root / "plugins").mkdir()
        shutil.copy(ws / "pluto_ble.lua", self.root / "plugins")

    def run_tshark(self, *args):
        result = subprocess.run([self.tshark, "-n", "-C", "PlutoSDR_BLE", "-r", self.path, *args],
                                env=dict(os.environ, WIRESHARK_CONFIG_DIR=str(self.root)),
                                capture_output=True, encoding="utf8", timeout=20)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("Lua", result.stderr)
        return result.stdout

    def trace(self, address="2632d44195fb"):
        req = bytes.fromhex("e522 010203040506 " + address +
                            " 23d4b9d7 d327da 02 0000 0600 0000 f401 ffffffff1f 2b")
        with PcapWriter(self.path) as out:
            out.write(req + crc24(req), 38, 0)
            for i, (direction, body) in enumerate([
                    (1, "0a 0f00"), (2, "0b 1800 2800 0000 9001"),
                    (2, "1b 1c00 0695"), (2, "1b 1200 40"),
                    (2, "1b 1c00 1f 2c01 0400 0004 0002"),
                    (2, "1b 1c00 01ff"), (2, "1b 1200 ff"), (2, "1b 9900 0695")]):
                att = bytes.fromhex(body)
                pdu = pack("<BBHH", 2 | ((i // 2 % 2) << 3), len(att)+4, len(att), 4) + att
                meta = SimpleNamespace(link_aa=0xd7b9d423, event=i, phy=1, direction=direction,
                                       hw_ticks=None)
                out.write(pdu + crc24(pdu, 0xda27d3), 15, (i+1)*7500000, metadata=meta)

    def test_cached_reads_and_notifications(self):
        self.trace()
        text = self.run_tshark("-Y", "btatt")
        self.assertIn("Peripheral Preferred Connection Parameters", text)
        self.assertIn("30 ms .. 50 ms, latency 0, timeout 4000 ms", text)
        self.assertIn("Heart Rate Measurement): 149 bpm", text)
        self.assertIn("Battery Level): 64%", text)
        self.assertIn("0x0099 (Unknown)", text)
        fields = self.run_tshark("-2", "-Y", "pluto_ble.bpm || pluto_ble.battery || _ws.malformed || _ws.lua.error",
                                 "-T", "fields", "-e", "frame.number", "-e", "pluto_ble.bpm",
                                 "-e", "pluto_ble.battery", "-e", "pluto_ble.energy_kj", "-e", "pluto_ble.rr")
        self.assertEqual([row.rstrip() for row in fields.splitlines()],
                         ["4\t149", "5\t\t64", "6\t300\t\t4\t1024,512"])

    def test_other_peripheral_does_not_inherit_hr_table(self):
        self.trace("1122334455ff")
        self.assertIn("0x001c (Unknown)", self.run_tshark("-Y", "btatt"))
        self.assertEqual(self.run_tshark("-Y", "pluto_ble.attribute || _ws.lua.error"), "")
