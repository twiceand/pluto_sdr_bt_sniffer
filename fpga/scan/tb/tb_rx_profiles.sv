// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_rx_profiles;
    bit clk,rst=1,running,invalidate,load,prime,commit;
    bit [1:0] slot,target;
    bit [7:0] original,programmed;
    wire [2:0] loaded; wire primed,usable,rewrite;
    wire [1:0] active_slot; wire [7:0] next_alc; wire [23:0] actual;
    rx_profiles dut(.*);
    always #5 clk=~clk;
    task tick; @(negedge clk); endtask
    initial begin
        tick(); rst=0; prime=1; tick(); if(primed) $fatal;
        prime=0; load=1; original=10; programmed=10; tick();
        slot=1; original=11; programmed=11; tick();
        slot=2; original=12; programmed=12; tick();
        load=0; prime=1; slot=0; tick(); prime=0;
        running=1; target=1; tick();
        if(!usable || !rewrite || next_alc!=13) $fatal;
        commit=1; tick(); commit=0;
        if(active_slot!=1 || actual[15:8]!=13) $fatal;
        target=2; tick(); if(!rewrite || next_alc!=14) $fatal;
        target=1; tick(); if(!rewrite || next_alc!=11) $fatal;
        target=3; load=1; slot=0; tick(); if(usable || actual[7:0]!=10) $fatal;
        invalidate=1; tick(); if(loaded || primed) $fatal;
        $display("PASS tb_rx_profiles"); $finish;
    end
endmodule
