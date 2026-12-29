// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
module tb_rx_rssi;
    bit clk,rst=1,clear,valid;
    bit signed [15:0] i,q;
    wire signed [7:0] dbfs; wire [31:0] power_mean; wire strobe;
    always #5 clk=~clk;
    rx_rssi dut(.*);
    task window(input integer x,y,input [31:0] power_ref,input integer db);
        begin
            i=x; q=y;
            repeat(32) begin
                valid=1; @(negedge clk); valid=0; @(negedge clk);
                if(strobe) $fatal;
            end
            @(negedge clk);
            if(!strobe || power_mean!==power_ref || dbfs!=db)
                $fatal(1,"power=%d dbfs=%d",power_mean,dbfs);
        end
    endtask
    initial begin
        @(negedge clk); rst=0; i=1; valid=1; repeat(14) @(negedge clk);
        clear=1; @(negedge clk); clear=0;
        window(-2048,0,4194304,0); window(0,1024,1048576,-6);
        window(-32768,-32768,32'h80000000,27);
        window(0,0,0,-128);
        $display("PASS tb_rx_rssi"); $finish;
    end
endmodule
