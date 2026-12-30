# SPDX-License-Identifier: Apache-2.0
"""Validate the actual XSim AXI slots through the same Pluto/Wireshark path."""
import argparse
from datetime import datetime
from pathlib import Path
from struct import Struct
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from types import SimpleNamespace as NS
from unittest.mock import patch
from host.extcap import FOLLOW, main as extcap
from host.pluto import SLOT
from host.link import LinkDecoder
from host.protocols import packets, summarize

WORDS=Struct("<16I")


def replay_live(slots, path):
    """Simulate only USB reads. Exercise real session, decoding and extcap code."""
    class Control:
        mask = "0"

        @property
        def value(self):
            return self.mask

        @value.setter
        def value(self, text):
            if text != "0" and text != "7 10 1":
                raise RuntimeError("unexpected link request")
            self.mask = text.split()[0]

    # A block boundary immediately after the first fragment must not emit a
    # partial PDU. Include a heartbeat which consumes no hardware sequence.
    marker = SLOT.pack(1, 37, 0, 0, 0, 0, 0, b"S5RX")
    beat = SLOT.pack(0, 37, 0, 0, 0, 0, 0, b"")
    stream = [marker, *slots[:5], beat, *slots[5:], beat, beat, beat]
    blocks = iter(b"".join(stream[k:k+4]) for k in range(0, len(stream), 4))

    def read():
        try:
            return next(blocks)
        except StopIteration:
            raise KeyboardInterrupt

    ctl = Control()
    channel = NS(enabled=False)
    attrs = {key: NS(value="0") for key in ("channel", "queue_drops", "host_drops",
             "iq_overflows", "fault", "io_errors", "scan_stream_id", "hr_follow")}
    attrs["scan_stream_v2"] = ctl
    rx = NS(attrs=attrs, sample_size=64, find_channel=lambda *args: channel,
            set_kernel_buffers_count=lambda count: None)
    channels = {("altvoltage1", True): NS(attrs={"powerdown": NS(value="1")}),
                ("voltage0", False): NS(attrs=dict(sampling_frequency=NS(value="30720000"),
                    rf_bandwidth=NS(value="18000000"), gain_control_mode=NS(value="slow_attack")))}
    phy = NS(reg_read=lambda reg: 0, find_channel=lambda *args: channels[args])
    ctx = NS(find_device={"ble-adv-rx": rx, "ad9361-phy": phy}.get, set_timeout=lambda ms: None)
    api = NS(Buffer=lambda *args: NS(refill=lambda: None, read=read))
    path.touch(exist_ok=False)
    with patch("host.pluto.iio_context", return_value=(api, ctx)):
        result = extcap(["--extcap-interface", FOLLOW, "--capture", "--fifo", str(path)])
    if result or ctl.value != "0" or channel.enabled:
        raise RuntimeError("extcap failed or did not disarm")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edge", action="store_true", help="CSA1/CH0 empty and long PDU regression")
    edge=parser.parse_args().edge
    decoder=LinkDecoder((38,))
    records=[]
    slots=[]
    name="edge_slots.txt" if edge else "link_slots.txt"
    for line in (ROOT/"build/link-vectors/xsim"/name).read_text().splitlines():
        slots.append(WORDS.pack(*(int(word,16) for word in line.split())))
        record=decoder.feed(slots[-1])
        if record:
            if record.error():
                raise ValueError(f"invalid simulated PDU: {record.error()}")
            records.append(record)
    decoder.finish()
    expected = [(38,None,1,39),(15,0,1,11),(15,0,1,14),(26,1,1,10),(36,2,2,260),(36,2,2,7)]
    if edge:
        expected = [(38,None,1,39),(0,0,1,5),(0,0,1,256),(0,1,1,10),(0,2,2,260),(0,2,2,7)]
    if [(r.channel,r.event,r.phy,r.length) for r in records] != expected:
        raise RuntimeError("event/channel mismatch")
    if records[4].packet[9:-3] != bytes(range(248)) or (edge and records[2].packet[9:-3] != bytes(range(244))):
        raise RuntimeError("fragment corruption")
    prefix="sim-edge-" if edge else "sim-link-"
    path=ROOT/"build"/datetime.now().strftime(prefix+"%Y%m%d-%H%M%S-%f.pcapng")
    replay_live(slots,path)
    layers=summarize(packets(path))
    print(path,layers)
    if (layers["rejected"] or len(layers["connect_ind"])!=1 or
        layers["ll_data_channel"]!=5 or layers["att_opcode"].get("0x1b")!=2 or
        layers["l2cap_cid"].get("0x0004")!=2 or sum(layers["ll_control"].values())!=(2 if edge else 3)):
        raise RuntimeError("unexpected TShark protocol layers")
    print("LINK_PROTOCOLS_PASS")


if __name__=="__main__":
    main()
