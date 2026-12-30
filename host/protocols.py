# SPDX-License-Identifier: Apache-2.0
"""Summarize BLE protocol layers already present in a Pluto or Nordic capture."""
from collections import Counter
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess

FIELDS = (
    "frame.number", "frame.protocols", "btle_rf.channel", "nordic_ble.channel",
    "btle_rf.flags.crc_checked", "btle_rf.flags.crc_valid", "nordic_ble.crcok",
    "btle.advertising_header.pdu_type", "btle.link_layer_data.access_address",
    "btle.link_layer_data.crc_init", "btle.link_layer_data.interval",
    "btle.link_layer_data.channel_map", "btle.link_layer_data.hop",
    "btle.data_header.llid", "btle.control_opcode", "btl2cap.cid",
    "btatt.opcode", "btsmp.opcode", "_ws.malformed",
)
RF_ADV = {0: 37, 12: 38, 39: 39}


def packets(path):
    """Leave LL context, L2CAP reassembly and ATT/SMP dissection to Wireshark."""
    tool = shutil.which("tshark") or Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Wireshark/tshark.exe"
    args = [tool, "-n", "-r", path, "-Y", "btle", "-T", "fields", "-E", "occurrence=f"]
    for key in FIELDS:
        args.extend(["-e", key])
    with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, encoding="utf-8") as process:
        for line in process.stdout:
            yield dict(zip(FIELDS, line.rstrip("\r\n").split("\t"), strict=True))
        if process.wait():
            raise RuntimeError(f"TShark failed on {path}")


def summarize(rows):
    result = dict(frames=0, rejected=0, connect_ind=[], ll_data_channel=0,
                  ll_control=Counter(), l2cap_cid=Counter(), att_opcode=Counter(),
                  smp_opcode=Counter(), layers=Counter())
    for row in rows:
        result["frames"] += 1
        if (row["_ws.malformed"] or row["nordic_ble.crcok"].lower() in ("0", "false") or
                (row["btle_rf.flags.crc_checked"].lower() in ("1", "true") and
                 row["btle_rf.flags.crc_valid"].lower() in ("0", "false"))):
            result["rejected"] += 1
            continue
        protocols = set(row["frame.protocols"].split(":"))
        result["layers"].update(sorted(protocols & {"btle", "btl2cap", "btatt", "btsmp"}))
        if int(row["btle.advertising_header.pdu_type"] or "-1", 0) == 5:
            channel = (int(row["nordic_ble.channel"], 0) if row["nordic_ble.channel"] else
                       RF_ADV.get(int(row["btle_rf.channel"] or "-1", 0)))
            interval = row["btle.link_layer_data.interval"]
            result["connect_ind"].append(dict(
                frame=int(row["frame.number"]), channel=channel,
                access_address=row["btle.link_layer_data.access_address"],
                crc_init=row["btle.link_layer_data.crc_init"],
                interval_ms=int(interval, 0) * 1.25 if interval else None,
                channel_map=row["btle.link_layer_data.channel_map"],
                hop=row["btle.link_layer_data.hop"]))
        if row["btle.data_header.llid"]:
            result["ll_data_channel"] += 1
        for key, field in (("ll_control", "btle.control_opcode"), ("l2cap_cid", "btl2cap.cid"),
                           ("att_opcode", "btatt.opcode"), ("smp_opcode", "btsmp.opcode")):
            if row[field]:
                result[key][row[field]] += 1
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    print(json.dumps(summarize(packets(args.capture)), indent=2))
