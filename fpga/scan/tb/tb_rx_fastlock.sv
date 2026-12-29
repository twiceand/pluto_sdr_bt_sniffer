// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_rx_fastlock;
    bit clk,rst=1,start,usable=1,rewrite=1,ready=1,done;
    bit [1:0] target=2;
    bit [7:0] next_alc=8'h55,rx;
    wire valid,busy,success,failed; wire [23:0] tx;
    rx_fastlock #(.GUARD(4),.TIMEOUT(45),.SETTLE(3)) dut(.*);
    always #5 clk=~clk;
    task tick; @(negedge clk); endtask
    task launch; start=1; tick(); start=0; endtask
    task transfer(input [23:0] cmd, input [7:0] data);
        while(!valid) tick();
        if(tx!==cmd) $fatal(1,"got %h want %h",tx,cmd);
        tick(); rx=data; done=1; tick(); done=0;
    endtask
    initial begin
        tick(); rst=0; launch(); target=0;
        transfer(24'h825c2f,0); transfer(24'h825d55,0);
        transfer(24'h825f03,0); transfer(24'h825f00,0);
        transfer(24'h825a41,0); transfer(24'h025a00,8'h41);
        repeat(4) transfer(24'h024700,2);
        if(!success || busy) $fatal;
        rewrite=0; launch(); transfer(24'h825a01,0); transfer(24'h025a00,8'h21);
        if(!failed || success) $fatal;
        launch(); transfer(24'h825a01,0); transfer(24'h025a00,1);
        ready=0; wait(failed); if(success) $fatal;
        tick(); usable=0; launch(); if(!failed || valid) $fatal;
        $display("PASS tb_rx_fastlock"); $finish;
    end
    initial #12000 $fatal;
endmodule
