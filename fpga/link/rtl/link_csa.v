// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// ACL channel selection. No divide by a variable, no 37-way combinational
// priority chain. Inputs are sampled at start and held internally.
module link_csa(
    input wire clk, rst, start, csa2,
    input wire [31:0] aa, input wire [15:0] event_no,
    input wire [36:0] channel_map, input wire [4:0] hop,
    input wire [5:0] previous,
    output reg busy, done, invalid,
    output reg [5:0] channel, unmapped
);
    localparam MIX=0, PICK=1, COUNT=2, INDEX=3, WALK=4;
    reg [2:0] state;
    reg [1:0] round;
    reg [15:0] id, prn;
    reg [36:0] map;
    reg [5:0] pos, count, index;
    reg algorithm;
    wire [15:0] chan_id=aa[31:16]^aa[15:0];
    wire [6:0] sum={1'b0,previous}+hop;
    wire [15:0] perm;
    genvar j;
    generate for(j=0;j<16;j=j+1) begin: reverse_byte
        assign perm[j]=prn[j^7];
    end endgenerate
    wire [15:0] mixed=perm+(perm<<4)+id;
    wire [21:0] product=prn*count;
    always @(posedge clk) begin
        done<=0;
        if(rst) begin
            busy<=0; invalid<=0; channel<=0; unmapped<=0; state<=MIX;
        end else if(start && !busy) begin
            busy<=1; invalid<=0; algorithm<=csa2; map<=channel_map;
            id<=chan_id; prn<=event_no^chan_id; round<=0;
            unmapped<=sum>=37 ? sum-37 : sum;
            state<=csa2 ? MIX : PICK;
        end else if(busy) case(state)
            MIX: begin
                prn<=mixed; round<=round+1'b1;
                if(round==2) begin
                    prn<=mixed^id;
                    unmapped<=(mixed^id)%37;
                    state<=PICK;
                end
            end
            PICK: begin
                pos<=0; count<=0;
                if((map & (map-1'b1))==0 || unmapped>36) begin
                    invalid<=1; done<=1; busy<=0;
                end else if(map[unmapped]) begin
                    channel<=unmapped; done<=1; busy<=0;
                end else state<=COUNT;
            end
            COUNT: begin
                count<=count+map[pos]; pos<=pos+1'b1;
                if(pos==36) state<=INDEX;
            end
            INDEX: begin
                pos<=0;
                if(algorithm) begin index<=product[21:16]; state<=WALK; end
                else if(unmapped>=count) begin
                    // Keep the unmapped CSA#1 state for the next event.
                    index<=unmapped-count; state<=WALK;
                end else begin index<=unmapped; state<=WALK; end
            end
            WALK: if(!algorithm && index>=count) index<=index-count;
                  else if(map[pos] && index==0) begin
                      channel<=pos; done<=1; busy<=0;
                  end else begin
                      if(map[pos]) index<=index-1'b1;
                      pos<=pos+1'b1;
                  end
            default: begin invalid<=1; done<=1; busy<=0; end
        endcase
    end
endmodule
