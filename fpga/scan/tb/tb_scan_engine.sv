// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_scan_engine;
    wire safe_cs,safe_sck;
    bit clk,rst=1,bb_clk,bb_rst=1,adc_clk,adc_rst=1,cfg_write;
    bit [3:0] addr, read_addr=1; bit [31:0] data;
    wire cfg_ok; wire [31:0] rdata;
    bit rx_run,probe_busy,ps_cs=1,ps_sck,miso;
    wire armed,own,cs_n,sck,mosi;
    bit frame_busy,frame_ready,rearming,recovery_busy,soft_reset;
    wire adc_pass,bb_pass,flush,enable_bb;
    bit signed [15:0] i=1024,q;
    wire signed [15:0] out_i,out_q;
    wire valid=adc_pass && bb_pass && rx_run;
    wire out_valid; wire [5:0] channel; wire [31:0] epoch;
    scan_engine dut(.*);
    always #5 clk=~clk;
    always #31.25 bb_clk=~bb_clk;
    always #15.625 adc_clk=~adc_clk;
    always @(posedge flush) begin
        @(negedge bb_clk); recovery_busy=1;
        repeat(8) @(negedge bb_clk);
        recovery_busy=0;
    end
    integer n,recalls,windows;
    logic [23:0] cmd;
    bit [7:0] profile,reply;
    bit lose_lock;
    always @(negedge cs_n) begin
        if(!own || adc_pass || bb_pass || frame_ready) $fatal(1,"unsafe retune");
        n=0; cmd=0;
    end
    always @(posedge sck) begin
        if(n==16) case(cmd[15:0])
            16'h025a: reply=profile;
            16'h0247: reply=lose_lock?0:2;
            default: reply=0;
        endcase
        miso<=#6 reply[7-n%8];
    end
    always @(negedge sck) if(!rst) begin cmd={cmd[22:0],mosi}; n++; end
    always @(posedge cs_n) if(!rst) begin
        if(n!=24) $fatal;
        if(cmd[23:8]==16'h825a) begin profile=cmd[7:0]; recalls++; end
    end
    always @(posedge bb_clk) if(enable_bb && out_valid) begin
        if(channel!=37+profile[6:5] || epoch!=recalls || out_i!=1024 || out_q!=0)
            $fatal(1,"bad channel, epoch or IQ");
        windows++;
    end
    task wr(input [3:0] a,input [31:0] d);
        @(negedge clk); addr=a; data=d; cfg_write=1; #1;
        if(!cfg_ok) $fatal(1,"rejected reg %d status %h",a,rdata);
        @(negedge clk); cfg_write=0;
    endtask
    initial begin
        #300; rst=0; bb_rst=0; adc_rst=0;
        wr(2,1000); wr(3,32'h00000a0a); wr(3,32'h00010a0a);
        wr(3,32'h00021010); wr(3,32'h00040000);
        wr(1,1); wait(rdata[5]); rx_run=1; wr(1,3);
        wait(epoch==1 && out_valid); frame_busy=1;
        #14000; if(recalls!=1 || !own) $fatal;
        frame_ready=1; frame_busy=0; #1000; frame_ready=0;
        wait(epoch==4 && out_valid); #5000;
        read_addr=10; #2;
        if(!rdata[14] || rdata[13:8]!=37 || rdata[7:0]!=8'hfa) $fatal(1,"RSSI %h",rdata);
        read_addr=1; wr(1,1); wait(!own && !rdata[3]);
        if(recalls!=4 || windows<300 || rdata[19:16]) $fatal;
        lose_lock=1; wr(1,3); wait(rdata[19:16]!=0); wait(!own);
        if(rdata[19:16]!=3 || adc_pass || epoch!=4) $fatal;
        wr(1,1); rx_run=0; wait(!rdata[3]); wr(1,0);
        wait(!enable_bb && adc_pass && bb_pass);
        $display("PASS tb_scan_engine"); $finish;
    end
    initial #700000 $fatal(1,"timeout, status=%h epoch=%d",rdata,epoch);
endmodule
