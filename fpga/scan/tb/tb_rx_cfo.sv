// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_rx_cfo;
    bit clk,rst=1,clear,valid;
    bit signed [23:0] step;
    bit signed [15:0] i,q;
    wire signed [15:0] out_i,out_q; wire out_valid;
    int seen;
    rx_cfo dut(.*);
    always #5 clk=~clk;
    task tick; @(negedge clk); endtask
    always @(negedge clk) if(out_valid) begin
        seen++;
        if(out_i<999 || out_i>1001 || out_q>25 || out_q< -25) $fatal(1,"%d %d",out_i,out_q);
    end
    task tone(input integer hz);
        real angle;
        begin
            clear=1; tick(); clear=0;
            step=$rtoi(hz*16777216.0/8000000.0);
            for(integer k=0;k<256;k++) begin
                angle=6.283185307179586*k*hz/8000000.0;
                i=$rtoi(1000*$cos(angle)); q=$rtoi(1000*$sin(angle));
                valid=1; tick(); valid=0;
                if(k%3==0) tick();
            end
            repeat(4) tick();
        end
    endtask
    initial begin
        tick(); rst=0;
        tone(0); tone(250000); tone(-250000); tone(100000); tone(-100000);
        if(seen!=1280) $fatal;
        valid=1; tick(); valid=0; clear=1; tick(); clear=0;
        repeat(4) tick(); if(seen!=1280) $fatal;
        $display("PASS tb_rx_cfo"); $finish;
    end
endmodule
