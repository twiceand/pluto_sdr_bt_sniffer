// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_scan_scheduler;
    bit clk,rst=1,run,primed=1,own,conflict,closed=1,opened,success,failed;
    bit [2:0] mask=7,loaded=7; bit [31:0] dwell=4;
    wire request,open_req,trigger,active; wire [1:0] target; wire [3:0] fault;
    wire [31:0] hops;
    scan_scheduler #(.WATCHDOG(15)) dut(.*);
    always #5 clk=~clk;
    task tick; @(negedge clk); endtask
    task one(input integer k);
        begin
            wait(trigger); if(target!=k || !closed) $fatal;
            tick(); success=1; tick(); success=0; closed=0;
            if(!open_req) $fatal;
            repeat(3) tick(); opened=1; tick();
            repeat(4) begin if(!open_req) $fatal; tick(); end
            if(open_req) $fatal;
            opened=0; repeat(4) begin if(trigger) $fatal; tick(); end
            closed=1;
        end
    endtask
    initial begin
        tick(); rst=0; run=1; tick(); own=1;
        // Accelerated dwell and synthetic handshakes, not a board soak.
        for(integer k=0;k<10000;k++) one(k%3);
        run=0; tick(); own=0; repeat(3) tick();
        if(active || request || fault || hops!=10000) $fatal;
        mask=5; run=1; tick(); own=1; one(0); one(2);
        wait(trigger); tick(); failed=1; tick(); failed=0;
        if(open_req || request || fault!=3) $fatal;
        own=0; run=0; repeat(3) tick(); mask=0;run=1; tick();
        if(fault!=1 || request) $fatal;
        run=0; tick(); run=1; mask=7; repeat(20) tick();
        if(fault!=4 || request) $fatal;
        $display("PASS tb_scan_scheduler"); $finish;
    end
    initial #3000000 $fatal;
endmodule
