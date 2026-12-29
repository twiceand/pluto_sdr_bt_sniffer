// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_rx_lock;
    bit clk, rst=1, start, sample_valid;
    bit [7:0] sample;
    wire busy, locked, fault, poll;
    always #5 clk=~clk;
    rx_lock #(.GUARD(3),.TIMEOUT(15),.GOOD(3)) dut(.*);
    task tick; @(negedge clk); endtask
    initial begin
        tick(); rst=0; start=1; tick(); start=0;
        sample_valid=1; sample=2;
        repeat(3) tick();
        if (!poll || locked) $fatal;
        repeat(2) tick(); sample=0; tick(); sample=2;
        repeat(2) tick(); if(locked) $fatal;
        tick(); if(!locked || busy || fault) $fatal;
        start=1; tick(); start=0; sample=255;
        repeat(15) tick(); if(!fault || busy || locked) $fatal;
        start=1; tick(); start=0; sample_valid=0;
        repeat(15) tick(); if(!fault || locked) $fatal;
        $display("PASS tb_rx_lock"); $finish;
    end
endmodule
