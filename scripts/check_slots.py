# SPDX-License-Identifier: Apache-2.0
"""Check real AXI-Lite queue words through the USB IIO host adapter, offline."""

import argparse
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ble_pcap import PcapWriter
from host.capture import binary_records
from host.pluto import SLOT, normalize


def check_slots(source, dest):
    # Python V01 reference, including the CRC in the order transmitted.
    expected = bytes.fromhex("42200605040302011909") + b"SDR/Bluetooth/Low/Energy" + bytes.fromhex("e87d36")
    lines = source.read_text(encoding="ascii").splitlines()
    if len(lines) != 6:
        raise ValueError(f"expected six slots, got {len(lines)}")
    checked = []
    last_tick = 0
    for seq, line in enumerate(lines):
        channel = 37 + seq // 2
        raw = struct.pack("<16I", *(int(word, 16) for word in line.split()))
        _, _, flags, _, phase, ticks, epoch, _ = SLOT.unpack(raw)
        if epoch != channel - 36 or flags != 3 or phase not in (0, 4) or raw[-2:] != bytes(2):
            raise ValueError(f"bad slot metadata at seq={seq}")
        record, stamp, error = next(binary_records([normalize(raw, channel)], 0, False))
        if error or record.seq != seq or record.packet != expected:
            raise ValueError(f"bad packet at seq={seq}: {error or record}")
        if ticks <= last_tick or abs(2 * stamp - 125 * ticks) > 10:
            raise ValueError(f"bad timestamp at seq={seq}")
        checked.append((record.packet, channel, stamp))
        last_tick = ticks
    with PcapWriter(dest) as writer:
        for packet in checked:
            writer.write(*packet)
    print(f"PASS: six native AXI slots through the host IIO decoder to {dest}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("dest", type=Path)
    args = parser.parse_args()
    check_slots(args.source, args.dest)
