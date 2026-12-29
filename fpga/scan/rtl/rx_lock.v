// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Run once per verified profile recall. Only completed 0x247 reads count.
// A stale high during the guard cannot qualify a new LO.
module rx_lock #(
    parameter integer GUARD=500, TIMEOUT=10000, GOOD=3
)(
    input wire clk, rst, start, sample_valid,
    input wire [7:0] sample,
    output reg busy, locked, fault,
    output wire poll
);
    reg [31:0] age;
    reg [7:0] consecutive;
    assign poll = busy && age >= GUARD;
    always @(posedge clk) begin
        if (rst || start) begin
            age <= 0;
            consecutive <= 0;
            busy <= !rst;
            locked <= 0;
            fault <= 0;
        end else if (busy) begin
            age <= age + 1;
            if (age >= TIMEOUT-1) begin
                busy <= 0;
                fault <= 1;
            end else if (poll && sample_valid) begin
                if (!sample[1] || sample == 8'hff) consecutive <= 0;
                else if (consecutive == GOOD-1) begin
                    busy <= 0;
                    locked <= 1;
                end else consecutive <= consecutive + 1'b1;
            end
        end
    end
endmodule
