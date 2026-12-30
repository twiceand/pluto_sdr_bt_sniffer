// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_link_csa;
    bit clk,rst=1,start,csa2;
    bit [31:0] aa; bit [15:0] event_no; bit [36:0] channel_map;
    bit [4:0] hop; bit [5:0] previous;
    wire busy,done,invalid; wire [5:0] channel,unmapped;
    integer f,n,want,raw,seen=0;
    link_csa dut(.*);
    always #5 clk=~clk;
    task run; begin start=1; @(negedge clk); start=0; wait(done); @(negedge clk); end endtask
    initial begin
        f=$fopen("csa.txt","r"); if(!f) $fatal;
        @(negedge clk); rst=0;
        while(!$feof(f)) begin
            n=$fscanf(f,"%d %h %d %h %d %d %d %d\n",csa2,aa,event_no,channel_map,hop,previous,raw,want);
            if(n!=8) $fatal;
            run(); if(invalid || channel!==want || unmapped!==raw) $fatal(1,"vector %d",seen);
            seen++;
        end
        channel_map=1; run(); if(!invalid || seen!=1596) $fatal;
        $display("PASS tb_link_csa"); $finish;
    end
    initial #3000000 $fatal;
endmodule
