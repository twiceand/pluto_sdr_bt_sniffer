// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// PS stores calibrated AD9363 profiles 0..2 and prepares Fast Lock first.
// Shadow both original and actually programmed word 15, including its low bit.
module rx_profiles(
    input wire clk, rst, running, invalidate, load,
    input wire [1:0] slot, target,
    input wire [7:0] original, programmed,
    input wire prime, commit,
    output reg [2:0] loaded, output reg primed,
    output reg [1:0] active_slot,
    output wire usable, rewrite, output wire [7:0] next_alc,
    output wire [23:0] actual
);
    reg [7:0] orig[0:2], alc[0:2];
    wire [7:0] old = alc[active_slot];
    wire [7:0] cur = target<3 ? alc[target] : 0;
    wire [7:0] base = target<3 ? orig[target] : 0;
    assign actual = {alc[2],alc[1],alc[0]};
    assign usable = primed && target<3 && loaded[target];
    assign rewrite = usable && (old[7:1]==cur[7:1]);
    assign next_alc = !rewrite ? cur : (base[7:1]==cur[7:1] ? cur+8'd2 : base);
    integer i;
    always @(posedge clk) begin
        if (rst || invalidate) begin
            primed<=0; loaded<=0; active_slot<=0;
            for(i=0;i<3;i=i+1) begin orig[i]<=0; alc[i]<=0; end
        end else if (!running) begin
            if (load && slot<3) begin
                loaded[slot]<=1; orig[slot]<=original; alc[slot]<=programmed;
                primed<=0;
            end else if (prime) begin
                primed<=slot<3 && loaded[slot];
                if (slot<3) active_slot<=slot;
            end
        end else if (commit && usable) begin
            alc[target]<=next_alc;
            active_slot<=target;
        end
    end
endmodule
