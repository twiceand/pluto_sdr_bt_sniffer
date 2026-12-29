// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_scan_spi;
    wire safe_cs,safe_sck;
    bit clk,rst=1,grant,request,ps_cs,ps_sck,miso,valid;
    bit [23:0] tx=24'h025a00, got;
    wire ready,own,cs_n,sck,mosi,done,conflict;
    wire [7:0] rx;
    bit [7:0] answer=8'ha5;
    int n;
    always #5 clk=~clk;
    scan_spi dut(.*);
    always @(posedge sck) miso <= #8 answer[7-n%8];
    always @(negedge sck) if (!rst) begin
        if (!own || cs_n) $fatal;
        n++; got={got[22:0],mosi};
    end
    initial begin
        repeat(4) @(negedge clk); rst=0; request=1; grant=1;
        repeat(12) @(negedge clk); if(own) $fatal;
        ps_cs=1;
        repeat(2) begin
            wait(ready); @(negedge clk); valid=1;
            @(negedge clk); valid=0;
            if(n==24) request=0;
            wait(done); if(rx!==answer || got!==tx || !own || !cs_n) $fatal;
            repeat(8) @(negedge clk);
            if(own!=request) $fatal;
        end
        if(n!=48) $fatal;
        request=1; wait(ready); ps_cs=0;
        repeat(5) @(negedge clk); if(!conflict || ready) $fatal;
        request=0; repeat(4) @(negedge clk); if(!own) $fatal;
        ps_cs=1; repeat(6) @(negedge clk); if(own) $fatal;
        $display("PASS tb_scan_spi"); $finish;
    end
    initial #20000 $fatal;
endmodule
