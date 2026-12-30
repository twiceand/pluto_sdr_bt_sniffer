// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_link_tuner;
    bit clk,rst=1,clear,load_byte,load_adv,prime,start,ready=1,done;
    bit [31:0] data; bit [1:0] target; bit [5:0] data_ch;
    wire [9:0] loaded_bytes; wire [23:0] actual,tx;
    wire valid,busy,success,failed; bit [7:0] rx;
    int k,n; bit [7:0] selected; bit [7:0] profile[0:15];
    link_tuner dut(.*);
    always #5 clk=~clk;
    always @(posedge clk) begin
        done<=valid && ready;
        if(valid && ready) case(tx[23:8])
            16'h825c: n=tx[3:0];
            16'h825d: profile[n]=tx[7:0];
            16'h825a: selected=tx[7:0];
            16'h025a: rx<=selected;
            16'h0247: rx<=2;
            default: ;
        endcase
    end
    task tick; @(negedge clk); endtask
    task tune(input integer ch,slot);
        begin
            data_ch=ch; start=1; tick(); start=0;
            wait(success || failed);
            if(failed || selected!=(slot*32+1)) $fatal;
            for(k=0;k<16;k=k+1) if(profile[k]!==((ch*16+k)&255)) $fatal(1,"word %d",k);
            tick();
        end
    endtask
    initial begin
        tick(); rst=0; start=1; tick(); if(!failed) $fatal; start=0;
        load_byte=1;
        for(k=0;k<592;k=k+1) begin data=(k<<8)|(k&255); tick(); end
        load_byte=0;
        if(loaded_bytes!=592) $fatal;
        tune(36,3); tune(0,4); tune(13,3);
        $display("PASS tb_link_tuner"); $finish;
    end
    initial #250000 $fatal;
endmodule
