# SPDX-License-Identifier: Apache-2.0
import sys
from pathlib import Path
from unittest import TestCase
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nano_stream_upgrade as upgrade


class UpgradeTests(TestCase):
    @staticmethod
    def board():
        board = Mock()
        board.run.side_effect = ["operating", "stream-v1", "f" * 64, "a" * 64, "", "", "", "no"]
        board.upload.return_value = "/tmp/new.ko"
        return board

    @patch.object(upgrade, "read_meta", return_value={"ram_sha256": "f" * 64, "module_sha256": "a" * 64})
    def test_wrong_fabric_blocks_unload(self, meta):
        board = self.board()
        with self.assertRaisesRegex(ValueError, "different PL"):
            upgrade.upgrade(board, {"ram_sha256": "b" * 64}, b"new")
        board.upload.assert_not_called()
        self.assertFalse(any("rmmod" in c.args[0] for c in board.run.call_args_list))

    @patch.object(upgrade, "read_meta", return_value={"ram_sha256": "f" * 64, "module_sha256": "a" * 64})
    @patch.object(upgrade, "bind")
    def test_load_failure_restores_verified_module(self, bind, meta):
        board = self.board()
        bind.side_effect = [RuntimeError("new module rejected"), None]
        with patch("builtins.print"), self.assertRaisesRegex(RuntimeError, "new module rejected"):
            upgrade.upgrade(board, {"ram_sha256": "f" * 64}, b"new")
        self.assertEqual(bind.call_count, 2)
        self.assertEqual(bind.call_args.args[1], "/tmp/ble-aaaaaaaaaaaa-ble_adv_rx.ko")
