// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_link_tracker;
    bit clk,rst=1,enable=1,first,crc_ok=1,frame_busy;
    bit [31:0] now_tick,hit_tick; bit [5:0] rx_ch=38;
    bit [335:0] pdu;
    wire [31:0] access_address; wire [23:0] crc_init;
    wire [15:0] event_no; wire two_m,tracking,toggle,computing;
    wire [5:0] wanted; wire [1:0] direction; wire [3:0] reason;
    link_tracker dut(.*);
    always #5 clk=~clk;
    task tick; @(negedge clk); endtask
    task send; begin first=1; tick(); first=0; tick(); wait(!computing); tick(); end endtask
    task advance; begin
        now_tick=dut.anchor+dut.period-8000;
        tick(); wait(!computing); tick();
    end endtask
    initial begin
        tick(); rst=0;
        pdu[15:0]=16'h22e5; pdu[64+:48]=48'hfb9541d43226;
        pdu[112+:32]=32'hd7b9d423; pdu[144+:24]=24'hda27d3;
        pdu[168+:8]=2; pdu[176+:16]=4; pdu[192+:16]=24;
        pdu[224+:16]=500; pdu[240+:40]=40'h1fffffffff; pdu[280+:5]=11;
        hit_tick=32'hffff1000; now_tick=hit_tick+5100;
        crc_ok=0; send(); if(tracking) $fatal;
        crc_ok=1; pdu[65]=0; send(); if(tracking) $fatal;
        pdu[65]=1; send();
        if(!tracking || wanted!=15 || event_no!=0 || dut.anchor!=hit_tick+105632 ||
           access_address!=32'hd7b9d423 || crc_init!=24'hda27d3) $fatal;
        rx_ch=wanted; hit_tick=dut.anchor+2500; now_tick=hit_tick+1500;
        pdu=0; pdu[39:0]=40'h0202180503; pdu[40+:16]=2; send();
        if(!dut.synchronized_anchor || dut.anchor!=hit_tick) $fatal;
        advance(); if(event_no!=1 || wanted!=26 || two_m) $fatal;
        advance(); if(event_no!=2 || wanted!=36 || !two_m) $fatal;
        rx_ch=wanted; pdu=0; pdu[23:0]=24'h010803; pdu[24+:40]=3;
        pdu[64+:16]=3; hit_tick=dut.anchor; now_tick=hit_tick+1000; send();
        advance(); if(wanted>1 || event_no!=3) $fatal;
        rx_ch=wanted; pdu=0; pdu[23:0]=24'h000c03; pdu[24+:8]=1; pdu[32+:16]=2;
        pdu[48+:16]=12; pdu[80+:16]=200; pdu[96+:16]=4;
        hit_tick=dut.anchor; now_tick=hit_tick+1000; send(); advance();
        if(dut.period!=240000 || dut.anchor!=hit_tick+520000) $fatal;
        rx_ch=wanted; pdu[23:0]=24'h031703; send();
        if(tracking || reason!=2 || wanted!=37) $fatal;
        $display("PASS tb_link_tracker"); $finish;
    end
    initial #20000 $fatal;
endmodule
