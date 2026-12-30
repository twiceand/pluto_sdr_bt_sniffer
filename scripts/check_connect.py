# SPDX-License-Identifier: Apache-2.0
"""Run the four simulated FPGA slots through the live path and Wireshark."""
from datetime import datetime
from pathlib import Path
from struct import Struct
import subprocess
import sys

from check_live import ROOT, tool
from ble_pcap import PcapWriter
from host.capture import binary_records, capture, Stats
from host.pluto import normalize, ScanPlan
from host.records import CHANNELS

WORDS = Struct("<16I")


def main():
    source = ROOT / "build/scan-vectors/xsim/scan_slots.txt"
    plan = ScanPlan()
    records = [normalize(WORDS.pack(*(int(x, 16) for x in line.split())), plan)
               for line in source.read_text().splitlines()]
    stats = {ch: Stats(expected=None) for ch in CHANNELS}
    path = ROOT / "build" / datetime.now().strftime("sim-connect-%Y%m%d-%H%M%S-%f.pcap")
    with PcapWriter(path) as writer:
        capture(binary_records(records, 0, True), writer, live=True, quiet=True,
                stats=stats, binary=False)
    if sum(s.packets for s in stats.values()) != 4 or stats[38].connect_ind != 1:
        raise RuntimeError(f"missing verified CONNECT_IND: {stats}")
    fields = ["frame.number", "btle_rf.channel", "btle.access_address",
              "btle.link_layer_data.access_address", "btle.link_layer_data.crc_init",
              "btle.link_layer_data.interval", "btle.link_layer_data.channel_map",
              "btle.link_layer_data.hop", "_ws.malformed"]
    rows = subprocess.check_output([tool("tshark"), "-n", "-r", path,
                                    "-Y", "btle.advertising_header.pdu_type == 5",
                                    "-T", "fields", *(x for f in fields for x in ("-e", f))],
                                   text=True, timeout=15).splitlines()
    if len(rows) != 1:
        raise RuntimeError("Expected exactly one CONNECT_IND")
    row = rows[0].split("\t")
    if ([int(x, 0) for x in row[:6]] != [2, 12, 0x8e89bed6, 0xd7b9d423, 0xda27d3, 24]
            or row[6].replace(":", "").lower() != "ffffffff1f" or int(row[7], 0) != 11 or row[8]):
        raise RuntimeError(f"unexpected connection parameters: {row}")
    print("SIM_CONNECT_IND_PASS", path)


if __name__ == "__main__":
    main()
