// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Frame-friendly BB-domain gate. Synchronize the write enable into the ADC
// domain and observe it coming back before flushing the sample FIFO.
// The packet queue and free-running timebase are deliberately not reset.
module iq_gate(
    input wire bb_clk, bb_rst, adc_clk, adc_rst, enable, want_open,
    input wire frame_busy, frame_ready, rearming, recovery_busy,
    output wire adc_pass, bb_pass, opened, closed,
    output reg flush
);
    localparam FIXED=0, DRAIN=1, BLOCK=2, WAIT_RESET=3,
               WAIT_CLEAR=4, CLOSED=5, START=6, LISTEN=7;
    reg [2:0] state;
    reg permit;
    (* ASYNC_REG="TRUE" *) reg [1:0] enable_adc, ack_bb;
    wire idle = !frame_busy && !frame_ready && !rearming && !recovery_busy;
    assign adc_pass = enable_adc[1] && !adc_rst;
    assign bb_pass = state==FIXED || state==LISTEN || state==DRAIN;
    assign closed = state==CLOSED && !ack_bb[1] && idle;
    assign opened = state==LISTEN;
    always @(posedge adc_clk)
        if(adc_rst) enable_adc<=0;
        else enable_adc<={enable_adc[0],permit};
    always @(posedge bb_clk) begin
        ack_bb<={ack_bb[0],enable_adc[1]};
        flush<=0;
        if(bb_rst) begin state<=FIXED; permit<=1; ack_bb<=0; end
        else case(state)
            FIXED: if(enable) state<=DRAIN;
            LISTEN: if(!want_open || !enable) state<=DRAIN;
            DRAIN: if(idle) begin permit<=0; state<=BLOCK; end
            BLOCK: if(!ack_bb[1] && !rearming && !recovery_busy && !frame_ready) begin
                flush<=1; state<=WAIT_RESET;
            end
            WAIT_RESET: if(recovery_busy) state<=WAIT_CLEAR;
            WAIT_CLEAR: if(idle) state<=CLOSED;
            CLOSED: if(!enable || (want_open && idle)) begin
                permit<=1; state<=START;
            end
            START: if(ack_bb[1] && !recovery_busy) state<=enable ? LISTEN : FIXED;
            default: begin permit<=0; state<=BLOCK; end
        endcase
    end
endmodule
