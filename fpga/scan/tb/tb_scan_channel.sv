// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_scan_channel;
    bit clk,rst=1,bb_clk,bb_rst=1,mode,open_req,gate_open,gate_closed;
    bit [1:0] target;
    wire opened,closed,enable_bb,want_open;
    wire [5:0] channel; wire [31:0] epoch;
    always #5 clk=~clk;
    always #31 bb_clk=~bb_clk;
    scan_channel dut(.*);
    initial begin
        #130; rst=0; bb_rst=0; mode=1; wait(enable_bb);
        gate_closed=1; wait(closed);
        for(integer k=0;k<6;k++) begin
            target=k%3; #190; open_req=1; wait(want_open); #1;
            if(channel!=37+k%3 || epoch!=k+1 || closed) $fatal;
            gate_closed=0; gate_open=1; wait(opened); #300;
            if(epoch!=k+1) $fatal;
            open_req=0; wait(!want_open); gate_open=0; #210;
            if(closed || opened) $fatal;
            gate_closed=1; wait(closed);
        end
        target=3; #180; open_req=1; #600;
        if(want_open || epoch!=6) $fatal;
        $display("PASS tb_scan_channel"); $finish;
    end
    initial #20000 $fatal;
endmodule
