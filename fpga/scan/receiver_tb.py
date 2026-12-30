# SPDX-License-Identifier: Apache-2.0
"""Reuse the original ADI AXI BFM tasks and run the real receive/queue path."""
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
# Keep the original fixed-channel regression vectors intact. Only the
# scan test substitutes a known CONNECT_IND for the CH38 advertisement.
out = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(ROOT / "BTLE/verilog/pluto/tb"))
import gen_pluto_rx_vectors as vectors

vectors.OUT_DIR = str(out.parent.parent)
payload = "e52201020304050611223344556623d4b9d7d327da02040018000000f401ffffffff1f2b"
i, q, _ = vectors.modulate(payload, 38)
vectors.save_case("scan_ch38", i, q, vectors.pdu_body_bytes(payload))
source = (ROOT / "BTLE/verilog/pluto/tb/tb_iio_rx.sv").read_text()
prefix = source.split("    integer ch, frame, word_idx, fd;")[0]
assert "task automatic send_packet" in prefix
prefix = prefix.replace("    always #5 axi_clk = ~axi_clk;", """    always #5 axi_clk = ~axi_clk;
    wire own, cs_n, sck, mosi;
    bit miso;
    bit [23:0] op;
    bit [7:0] selected, answer;
    int n;
    always @(negedge cs_n) begin n=0; op=0; end
    always @(posedge sck) begin
        if(n==16) answer=op[15:0]==16'h025a ? selected : 8'd2;
        miso<=#8 answer[7-n%8];
    end
    always @(negedge sck) if(!rst) begin op={op[22:0],mosi}; n++; end
    always @(posedge cs_n) if(!rst && op[23:8]==16'h825a) selected=op[7:0];
""").replace("btle_rx_pluto_top dut (", """btle_rx_pluto_top dut (
        .probe_ps_cs(1'b1),.probe_ps_sck(1'b0),.probe_miso(miso),
        .probe_own(own),.probe_cs(cs_n),.probe_serial_bit(sck),.probe_mosi(mosi),""")
prefix = prefix.replace('count != 2800', 'count != (ch==38 ? 2928 : 2800)')
# Avoid conditional string expressions in XSim 2026.1 $fopen.
prefix = prefix.replace("../v01_ch", "../scan_ch")
for ch in (37, 39):
    for axis in ("i", "q"):
        folder = out.parent.parent
        shutil.copyfile(folder / f"v01_ch{ch}_{axis}.txt", folder / f"scan_ch{ch}_{axis}.txt")
# Deliberately exceed the 300 us dwell with a 350 us vector; the
# scheduler must not truncate the already acquired Access Address.
prefix = prefix.replace("        integer fi, fq, ni, nq, vi, vq, count;", """
        integer fi, fq, ni, nq, vi, vq, count;
        real angle, hz;
        hz=(ch==38 ? 175000.0 : (ch==39 ? -200000.0 : 0.0));
""").replace("            beat(vi, vq);", """
            angle=6.283185307179586*hz*count/8000000.0;
            beat($rtoi(vi*$cos(angle)-vq*$sin(angle)),
                 $rtoi(vi*$sin(angle)+vq*$cos(angle)));
""")
suffix = """
    int k, fd, word_idx;
    reg [31:0] word_value;
    reg [31:0] status, seqno, meta, last_tick, tick;
    initial #5000000 $fatal(1,"receiver timeout");
    initial begin
        repeat(20) @(negedge bb_clk); rst=0; repeat(120) @(negedge bb_clk);
        wr('h008,0); command(4); wr('h010,37); command(1);
        // Reproduce the old accounting boundary: ADC writes continue while
        // idle. A receiver reset clears the fault but not the accumulated count.
        command(8);
        repeat(1400) beat(0,0);
        command(2); command(16);
        rd('h04c,status); if(status!=1) $fatal(1,"expected an idle overflow, got %d",status);
        check_reg('h030,0);
        wr('h22c,1); wr('h20c,'h00b4b4); wr('h20c,'h01b0b0);
        wr('h20c,'h02a6a6); wr('h20c,'h060000); wr('h210,7); wr('h208,30000);
        wr('h214,0); wr('h218,367002); wr('h21c,-419430);
        wr('h204,1);
        do rd('h204,status); while(!status[5]);
        // New boundary: reset and clear only after CLOSED.
        command(2); command(8);
        repeat(1400) beat(0,0);
        wr('h008,1); wr('h204,3);
        for(k=0;k<4;k++) begin
            do rd('h204,status); while(!status[4] || status[13:12]!=k%3);
            if(!own || selected!=1+32*(k%3)) $fatal(1,"LO mismatch");
            repeat(16) beat(0,0);
            send_packet(37+k%3);
            repeat(200) beat(0,0);
            check_reg('h020,k+1);
        end
        wr('h204,1); do rd('h204,status); while(status[3:2]!=0);
        if(status[19:16] || own) $fatal(1,"bad stop");
        wr('h008,0);
        repeat(1400) beat(0,0);
        command(16); check_reg('h030,0);
        wr('h204,0);
        check_reg('h030,0); check_reg('h04c,0); check_reg('h050,0);
        check_reg('h03c,4); check_reg('h020,4);
        fd=$fopen("scan_slots.txt", "w");
        if(!fd) $fatal(1,"slot dump open failed");
        last_tick=0;
        for(k=0;k<4;k++) begin
            rd('h100,seqno); rd('h104,meta); rd('h108,tick); check_reg('h110,k+1);
            if(meta[7:0]!=37+k%3 || meta[15:8]!=3 || tick<=last_tick || seqno!=k)
                $fatal(1,"bad metadata %h seq=%d tick=%d",meta,seqno,tick);
            for(word_idx=0; word_idx<16; word_idx++) begin
                rd('h100 + word_idx*4,word_value);
                if(k==1 && word_idx==5 && (word_value[3:0]!=5 || meta[23:16]!=39))
                    $fatal(1,"bad CONNECT_IND");
                $fwrite(fd,"%08h ",word_value);
            end
            $fwrite(fd,"\\n");
            last_tick=tick; wr('h024,seqno);
        end
        $fclose(fd);
        check_reg('h020,0);
        $display("PASS scan RX: 4/4 CRC-good ordered slots"); $finish;
    end
endmodule
"""
out.write_text(prefix + suffix, encoding="utf8")
