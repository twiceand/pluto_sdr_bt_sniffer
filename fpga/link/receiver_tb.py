# SPDX-License-Identifier: Apache-2.0
"""Synthetic lab IQ only; no RF transmitter. Exercise the staged PL over AXI."""
from pathlib import Path
import sys
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
out = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "BTLE/verilog/pluto/tb"))
import gen_pluto_rx_vectors as vec

bl=vec.bl
connect="e5220102030405062632d44195fb23d4b9d7d327da02000006000000f401ffffffff1f2b"
# One version exchange, a notification, an instant PHY change, then a
# long LL PDU with a complete L2CAP SDU and a termination.
cases=[
    (38,connect,False),
    (15,"03060c0d59000100",False),
    (15,"0209050004001b1c000048",False),
    (26,"03051802020200",False),
    (36,"02fffb0004001b1c00"+bytes(range(248)).hex(),True),
    (36,"03020213",True),
]
edge = "--edge" in sys.argv[2:]
if edge:
    # CSA1, two enabled channels, hop=10: remap 10, 20, 30 back to CH0.
    # Verify an empty PDU and a long 1M one, including the old timeout boundary.
    req = bytearray.fromhex(connect)
    req[0] &= ~0x20
    req[30:36] = bytes.fromhex("03000000000a")
    cases[0] = (38, req.hex(), False)
    cases[1] = (0, "0100", False)
    cases[2] = (0, "02fbf70004001b1c00"+bytes(range(244)).hex(), False)
    for idx in (3,4,5):
        cases[idx] = (0, *cases[idx][1:])
for idx,(ch,packet,two) in enumerate(cases):
    init="555555" if ch==38 else "d327da"
    aa="D6BE898E" if ch==38 else "23d4b9d7"
    i,q,bits,_=bl.btle_tx(bl.hex_string_to_bit(packet),ch,bl.hex_string_to_bit(init),aa)
    if two:
        _,_,i,q=bl.gfsk_modulation_fixed_point(np.concatenate([bits[:8],bits]))
        i,q=i[::2],q[::2]
    np.savetxt(out.parent/f"iq{idx}.txt",np.column_stack((np.pad(i,(32,64)),np.pad(q,(32,64)))),fmt="%d")

source=(ROOT/"BTLE/verilog/pluto/tb/tb_iio_rx.sv").read_text()
prefix=source.split("    task automatic send_packet")[0]
prefix=prefix.replace("    btle_rx_pluto_top dut (","""
    wire own,cs_n,sck,mosi;
    bit miso;
    bit [23:0] op;
    bit [7:0] selected,answer;
    int n;
    always @(negedge cs_n) begin n=0; op=0; end
    always @(posedge sck) begin
        if(n==16) answer=op[15:0]==16'h025a ? selected : 8'd2;
        miso<=#6 answer[7-n%8];
    end
    always @(negedge sck) if(!rst) begin op={op[22:0],mosi}; n++; end
    always @(posedge cs_n) if(!rst && op[23:8]==16'h825a) selected=op[7:0];
    btle_rx_pluto_top dut (
        .probe_ps_cs(1'b1),.probe_ps_sck(1'b0),.probe_miso(miso),
        .probe_own(own),.probe_cs(cs_n),.probe_serial_bit(sck),.probe_mosi(mosi),""")
suffix=(ROOT/"fpga/link/receiver_tasks.svh").read_text()
if edge:
    for ch in (15,26,36):
        suffix=suffix.replace(f",{ch},",",0,")
    suffix=suffix.replace("count!=12","count!=18").replace("link_slots.txt","edge_slots.txt")
out.write_text(prefix+suffix)
