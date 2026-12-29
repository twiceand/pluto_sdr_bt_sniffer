# SPDX-License-Identifier: Apache-2.0
"""Checks for the RAM loading gate. No FPGA, console, or build files needed."""
import struct
import sys
from pathlib import Path
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from nano_verify import to_bin
from nano_ram import load, refresh_iiod


def fake_bit(part=b"7z010clg400", payload=bytes.fromhex("ffffffffaa995566")):
    data = bytes.fromhex("00090ff00ff00ff00ff0000001")
    for tag, value in zip(b"abcd", (b"top;COMPRESS=TRUE", part, b"date", b"time")):
        data += struct.pack(">BH", tag, len(value) + 1) + value + b"\0"
    return data + b"e" + struct.pack(">I", len(payload)) + payload


class NanoTests(unittest.TestCase):
    def test_fpga_manager_payload(self):
        self.assertEqual(to_bin(fake_bit()), bytes.fromhex("ffffffff665599aa"))

    def test_reject_standard_pluto_and_bad_payloads(self):
        for bad in (fake_bit(b"7z010clg225"), b"", fake_bit()[:-4], fake_bit(payload=bytes(8)),
                    fake_bit(payload=bytes.fromhex("aa995566ff"))):
            with self.subTest(length=len(bad)), self.assertRaises(ValueError):
                to_bin(bad)

    def test_module_and_fpga_not_uploaded_on_wrong_kernel(self):
        board = Mock()
        board.check_image.side_effect = RuntimeError("Unexpected isolation FIT")
        with self.assertRaisesRegex(RuntimeError, "isolation FIT"):
            load(board, b"bad image", b"bad module")
        board.upload.assert_not_called()
        board.run.assert_not_called()

    def test_only_identified_iio_process_can_refresh(self):
        for pid in ("1", "0", "156 157", "158"):
            board = Mock()
            board.run.side_effect = [pid, "/usr/sbin/other"]
            with self.assertRaises(RuntimeError):
                refresh_iiod(board)
            self.assertFalse(any("kill" in args[0][0] for args in board.run.call_args_list))
