// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// AXI domain. Stop is level sensitive; latch it until SPI and IQ are idle.
module scan_scheduler #(parameter integer WATCHDOG=200000)(
    input wire clk,rst,run,primed,own,conflict,closed,opened,
    input wire [2:0] mask, loaded,
    input wire [31:0] dwell,
    input wire success, failed,
    output reg request, open_req, trigger,
    output reg [1:0] target, output reg [3:0] fault,
    output wire active, output reg [31:0] hops
);
    localparam IDLE=0, CLAIM=1, TUNE=2, OPEN=3, RX=4, CLOSE=5, DROP=6, STOP=7;
    reg [2:0] state, enabled;
    reg [31:0] interval, count;
    reg stopping;
    assign active = state!=IDLE && state!=STOP;
    function [1:0] next_slot(input [1:0] current,input [2:0] choices);
        case (current)
            0: next_slot=choices[1]?1:choices[2]?2:0;
            1: next_slot=choices[2]?2:choices[0]?0:1;
            default: next_slot=choices[0]?0:choices[1]?1:2;
        endcase
    endfunction
    always @(posedge clk) begin
        trigger<=0;
        if (rst) begin
            state<=IDLE; request<=0; open_req<=0; count<=0;
            target<=0; fault<=0; stopping<=0; enabled<=0; interval<=0; hops<=0;
        end else begin
            if (!run) stopping<=1;
            if (active && state!=RX && state!=DROP) count<=count+1;
            if (active && state!=DROP && (conflict || failed ||
                    (state!=RX && count>=WATCHDOG))) begin
                open_req<=0; fault<=conflict?2:failed?3:4;
                request<=0; state<=DROP;
            end else case (state)
                IDLE: if (run) begin
                    count<=0; stopping<=0; hops<=0;
                    if (!primed || !mask || (mask & loaded)!=mask || !dwell) begin
                        fault<=1; state<=STOP;
                    end else begin
                        enabled<=mask; interval<=dwell; target<=next_slot(2,mask);
                        request<=1; state<=CLAIM; fault<=0;
                    end
                end
                CLAIM: if (!run || stopping) begin request<=0; state<=DROP; end
                       else if (own && closed) begin trigger<=1; count<=0; state<=TUNE; end
                TUNE: if (success) begin
                    count<=0;
                    if (!run || stopping) begin request<=0; state<=DROP; end
                    else begin open_req<=1; state<=OPEN; end
                end
                OPEN: if (opened) begin state<=RX; count<=0; hops<=hops+1; end
                RX: if (!run || stopping || count==interval-1) begin
                    state<=CLOSE; open_req<=0; count<=0;
                end else count<=count+1;
                CLOSE: if (closed) begin
                    if (!run || stopping) begin request<=0; state<=DROP; end
                    else begin
                        target<=next_slot(target,enabled); trigger<=1; count<=0; state<=TUNE;
                    end
                end
                DROP: if (!own && closed) state<=STOP;
                STOP: if (!run) state<=IDLE;
                default: begin state<=STOP; request<=0; open_req<=0; fault<=5; end
            endcase
        end
    end
endmodule
