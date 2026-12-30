# SPDX-License-Identifier: Apache-2.0
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nano_stream_upgrade as upgrade
from nano_console import Console


class UpgradeTests(TestCase):
    def test_login_handles_fragmented_rejection_without_echoing_input(self):
        console = Console.__new__(Console)
        console.io = Mock(in_waiting=32)
        console.io.read.side_effect = [b"Login incor", b"rect\r\n"]
        with self.assertRaisesRegex(PermissionError, "no upgrade"):
            console._read(b"# ", login=True)

    def test_login_accepts_fragmented_prompt(self):
        console = Console.__new__(Console)
        console.io = Mock(in_waiting=32)
        console.io.read.side_effect = [b"BusyBox\r\n#", b" "]
        self.assertTrue(console._read(b"# ", login=True).endswith(b"# "))

    @staticmethod
    def board():
        board = Mock()
        board.run.side_effect = ["operating", "stream-v1", "", "f" * 64, "a" * 64, "", "", "", "no"]
        board.upload.return_value = "/tmp/new.ko"
        return board

    @patch.object(upgrade, "read_meta", return_value={"ram_sha256": "f" * 64, "module_sha256": "a" * 64})
    def test_wrong_fabric_blocks_unload(self, meta):
        board = self.board()
        with self.assertRaisesRegex(ValueError, "different PL"):
            upgrade.upgrade(board, {"ram_sha256": "b" * 64}, b"new", Path("scan"))
        meta.assert_called_once_with(Path("scan/driver-stream-v1/verified.json"))
        board.upload.assert_not_called()
        self.assertFalse(any("rmmod" in c.args[0] for c in board.run.call_args_list))

    @patch.object(upgrade, "read_meta", return_value={"ram_sha256": "f" * 64, "module_sha256": "a" * 64})
    @patch.object(upgrade, "bind")
    def test_load_failure_restores_verified_module(self, bind, meta):
        board = self.board()
        bind.side_effect = [RuntimeError("new module rejected"), None]
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "new module rejected"):
            upgrade.upgrade(board, {"ram_sha256": "f" * 64, "module_sha256": "b" * 64}, b"new", Path("scan"))
        self.assertEqual(bind.call_count, 2)
        self.assertEqual(bind.call_args.args[1], "/tmp/ble-aaaaaaaaaaaa-ble_adv_rx.ko")
