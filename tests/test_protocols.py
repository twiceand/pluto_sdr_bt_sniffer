# SPDX-License-Identifier: Apache-2.0
from contextlib import nullcontext
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from ble_pcap import PcapWriter
from host.extcap import AUTO, INTERFACE, main
from host.protocols import FIELDS, summarize
from host.records import DATA, RECORD


class ProtocolTests(unittest.TestCase):
    def test_connect_ind_keeps_original_bytes_on_both_interfaces(self):
        # Valid synthetic CONNECT_IND, including the received three-byte CRC.
        pdu = bytes.fromhex("e522 010203040506 112233445566 23d4b9d7 d327da "
                            "02 0400 1800 0000 f401 ffffffff1f 2b e30be6")
        slot = RECORD.pack(1, DATA, 38, len(pdu), 7, 128, 0, pdu, b"")
        with tempfile.TemporaryDirectory() as tmp:
            for name in (INTERFACE, AUTO):
                path = Path(tmp) / name
                args = ["--capture", "--extcap-interface", name, "--fifo", str(path)]
                if name == INTERFACE:
                    args.extend(["--channel", "38"])
                with patch("host.extcap.pluto_records", return_value=nullcontext([slot])), \
                     patch("host.extcap.PcapWriter", return_value=PcapWriter(path)):
                    self.assertEqual(main(args), 0)
                raw = path.read_bytes()
                self.assertEqual(raw[40], 12)
                self.assertEqual(raw[50:], bytes.fromhex("d6be898e") + pdu)

    def test_connect_is_not_data_or_att(self):
        row = dict.fromkeys(FIELDS, "")
        row.update({"frame.number": "1", "frame.protocols": "bluetooth:btle_rf:btle",
                    "btle.advertising_header.pdu_type": "0x05", "btle_rf.channel": "12",
                    "btle.link_layer_data.interval": "24"})
        result = summarize([row])
        self.assertEqual(result["connect_ind"][0]["channel"], 38)
        self.assertEqual(result["connect_ind"][0]["interval_ms"], 30)
        self.assertEqual(result["ll_data_channel"], 0)
        self.assertFalse(result["att_opcode"])

    def test_ll_and_att_fields_and_rejected_crc(self):
        base = dict.fromkeys(FIELDS, "")
        ctrl = {**base, "frame.protocols": "nordic_ble:btle", "btle.data_header.llid": "0x03",
                "btle.control_opcode": "0x00"}
        att = {**base, "frame.protocols": "nordic_ble:btle:btl2cap:btatt",
               "btle.data_header.llid": "0x02", "btatt.opcode": "0x1b", "btl2cap.cid": "0x0004"}
        result = summarize([ctrl, att, {**att, "nordic_ble.crcok": "False"},
                            {**att, "btle_rf.flags.crc_checked": "1", "btle_rf.flags.crc_valid": "0"}])
        self.assertEqual(result["rejected"], 2)
        self.assertEqual(result["ll_data_channel"], 2)
        self.assertEqual(result["ll_control"], {"0x00": 1})
        self.assertEqual(result["att_opcode"], {"0x1b": 1})
        self.assertEqual(result["l2cap_cid"], {"0x0004": 1})
