# SPDX-License-Identifier: Apache-2.0
"""Validate the actual XSim AXI slots through the same Pluto/Wireshark path."""
from datetime import datetime
from pathlib import Path
from struct import Struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from ble_pcap import PcapWriter
from host.capture import capture, binary_records, Stats
from host.link import LinkDecoder
from host.protocols import packets, summarize

WORDS=Struct("<16I")


def main():
    decoder=LinkDecoder((38,))
    records=[]
    for line in (ROOT/"build/link-vectors/xsim/link_slots.txt").read_text().splitlines():
        record=decoder.feed(WORDS.pack(*(int(word,16) for word in line.split())))
        if record:
            if record.error():
                raise ValueError(f"invalid simulated PDU: {record.error()}")
            records.append(record)
    decoder.finish()
    if [(r.channel,r.event,r.phy,r.length) for r in records] != [
            (38,None,1,39),(15,0,1,11),(15,0,1,14),(26,1,1,10),(36,2,2,260),(36,2,2,7)]:
        raise RuntimeError("event/channel mismatch")
    if records[4].packet[9:-3] != bytes(range(248)):
        raise RuntimeError("fragment corruption")
    path=ROOT/"build"/datetime.now().strftime("sim-link-%Y%m%d-%H%M%S-%f.pcapng")
    with PcapWriter(path,interface="pluto_ble_hr") as writer:
        capture(binary_records(records,1700000000000000000,False),writer,live=True,
                quiet=True,stats={k:Stats() for k in range(40)},binary=False)
    layers=summarize(packets(path))
    print(path,layers)
    if (layers["rejected"] or len(layers["connect_ind"])!=1 or
        layers["ll_data_channel"]!=5 or layers["att_opcode"].get("0x1b")!=2 or
        layers["l2cap_cid"].get("0x0004")!=2 or sum(layers["ll_control"].values())!=3):
        raise RuntimeError("unexpected TShark protocol layers")
    print("LINK_PROTOCOLS_PASS")


if __name__=="__main__":
    main()
