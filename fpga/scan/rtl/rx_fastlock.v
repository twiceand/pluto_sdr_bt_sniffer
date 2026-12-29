// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Precondition: RX Fast Lock prepared by the ADI driver, pin-select off.
// Latch an immutable request. Never interrupt a write/clock-stop pair.
module rx_fastlock #(
    parameter integer GUARD=500, TIMEOUT=10000, SETTLE=1500
)(
    input wire clk,rst,start,usable,rewrite,
    input wire [1:0] target, input wire [7:0] next_alc,
    output wire valid, output reg [23:0] tx,
    input wire ready, done, input wire [7:0] rx,
    output reg busy, success, failed
);
    localparam ADDR=0, DATA=1, WRITE=2, HALT=3, RECALL=4, VERIFY=5,
               LOCK=6, STABLE=7, FINAL_CHECK=8;
    reg [3:0] state;
    reg [1:0] index;
    reg [7:0] alc;
    reg pending, arm;
    reg [31:0] age, delay_count;
    wire poll, locked, fault;
    wire [7:0] selected = {1'b0,index,5'b00001};
    rx_lock #(.GUARD(GUARD),.TIMEOUT(TIMEOUT)) monitor(
        .clk(clk),.rst(rst),.start(arm),.sample_valid(done && pending && state==LOCK),
        .sample(rx),.poll(poll),.locked(locked),.fault(fault),.busy());
    assign valid = busy && !pending && state!=STABLE && (state!=LOCK || (poll && !arm));
    always @* begin
        case (state)
            ADDR: tx={16'h825c,2'b00,index,4'hf};
            DATA: tx={16'h825d,alc};
            WRITE: tx=24'h825f03;
            HALT: tx=24'h825f00;
            RECALL: tx={16'h825a,selected};
            VERIFY: tx=24'h025a00;
            default: tx=24'h024700;
        endcase
    end
    always @(posedge clk) begin
        arm<=0; success<=0; failed<=0;
        if (rst) begin
            busy<=0; pending<=0; age<=0; delay_count<=0; state<=0; index<=0; alc<=0;
        end else if (!busy) begin
            if (start) begin
                if (!usable || target==3) failed<=1;
                else begin
                    index<=target; alc<=next_alc; busy<=1; age<=0;
                    state<=rewrite ? ADDR : RECALL;
                end
            end
        end else begin
            age<=age+1;
            if (valid && ready) pending<=1;
            if (pending && done) begin
                pending<=0;
                case (state)
                    VERIFY: if (rx!=selected) begin failed<=1; busy<=0; end
                            else begin arm<=1; state<=LOCK; end
                    LOCK: ; // completed reads feed the monitor
                    FINAL_CHECK: begin
                        busy<=0; success<=rx[1] && rx!=255; failed<=!rx[1] || rx==255;
                    end
                    default: state<=state+1'b1;
                endcase
            end
            if (state==LOCK && !arm) begin
                if (fault) begin busy<=0; failed<=1; pending<=0; end
                else if (locked) begin state<=STABLE; delay_count<=SETTLE; end
            end
            if (state==STABLE) begin
                if (delay_count==0) state<=FINAL_CHECK;
                else delay_count<=delay_count-1;
            end
            if (age>=TIMEOUT+SETTLE+4096) begin
                busy<=0; success<=0; failed<=1; pending<=0;
            end
        end
    end
endmodule
