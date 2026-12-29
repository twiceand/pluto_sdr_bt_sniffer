// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_iq_gate;
    bit bb_clk,adc_clk,bb_rst=1,adc_rst=1,enable,want_open;
    bit frame_busy,frame_ready,rearming,recovery_busy;
    wire adc_pass,bb_pass,opened,closed,flush;
    iq_gate dut(.*);
    always #5 bb_clk=~bb_clk;
    always #7 adc_clk=~adc_clk;
    task tick; @(negedge bb_clk); endtask
    task drain;
        begin
            wait(flush); if(adc_pass || bb_pass || closed) $fatal;
            tick(); recovery_busy=1; repeat(4) tick();
            if(closed || adc_pass) $fatal;
            recovery_busy=0; tick(); if(!closed) $fatal;
        end
    endtask
    initial begin
        repeat(4) tick(); adc_rst=0; bb_rst=0;
        repeat(6) tick(); if(!adc_pass || !bb_pass) $fatal;
        enable=1; drain(); want_open=1; wait(opened);
        if(!adc_pass || !bb_pass) $fatal;
        frame_busy=1; want_open=0; repeat(7) tick();
        if(!bb_pass || !adc_pass || flush) $fatal;
        frame_ready=1; frame_busy=0; repeat(3) tick();
        if(!bb_pass) $fatal;
        frame_ready=0; rearming=1; repeat(4) tick(); rearming=0;
        drain(); enable=0; repeat(10) tick();
        if(!bb_pass || !adc_pass || opened) $fatal;
        $display("PASS tb_iq_gate"); $finish;
    end
    initial #5000 $fatal;
endmodule
