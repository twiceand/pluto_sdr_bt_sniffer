// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// One 24-bit mode-1 transfer per strobe. The caller must hold the Linux
// SPI bus lock until busy drops. Never mux clocks in the middle of a frame.
module rx_probe_spi(
    input wire clk, rst, start,
    input wire [23:0] command,
    input wire ps_cs, ps_sck, miso,
    output reg own, cs_n, sclk, mosi,
    output wire [31:0] status
);
    localparam IDLE=0, CLAIM=1, SETUP=2, SHIFT=3, HOLD=4, RELEASE_BUS=5;
    reg [2:0] state, div;
    reg [4:0] bits;
    reg [23:0] shift;
    reg [7:0] result, seq;
    reg error;
    (* ASYNC_REG="TRUE" *) reg [1:0] cs_sync, sck_sync, data_sync;
    wire idle = cs_sync[1] && !sck_sync[1];
    wire allowed = command == 24'h003700 || command == 24'h024700 ||
                   command == 24'h03f400 || command == 24'h03f600 ||
                   command == 24'h83f41b || command == 24'h83f400;
    assign status = {8'h53,seq,6'b0,error,state!=IDLE,result};
    always @(posedge clk) begin
        cs_sync <= {cs_sync[0],ps_cs};
        sck_sync <= {sck_sync[0],ps_sck};
        data_sync <= {data_sync[0],miso};
        if (rst) begin
            state<=IDLE; own<=0; cs_n<=1; sclk<=0; mosi<=0;
            seq<=0; result<=0; error<=0; bits<=0; div<=0; shift<=0;
            cs_sync<=0; sck_sync<=0; data_sync<=0;
        end else case (state)
            IDLE: if (start) begin
                error <= !allowed || !idle;
                seq <= seq + 1'b1;
                if (allowed && idle) begin
                    shift<=command; bits<=0; div<=0; state<=CLAIM;
                end
            end
            CLAIM: begin
                if (!idle) begin error<=1; state<=IDLE; end
                else begin own<=1; state<=SETUP; end
            end
            SETUP: begin cs_n<=0; state<=SHIFT; end
            SHIFT: if (div==4) begin
                div<=0; sclk<=!sclk;
                if (!sclk) mosi<=shift[23];
                else begin
                    shift<={shift[22:0],data_sync[1]};
                    bits<=bits+1'b1;
                    if (bits==23) state<=HOLD;
                end
            end else div<=div+1'b1;
            HOLD: if (div==4) begin
                cs_n<=1; result<=shift[7:0]; state<=RELEASE_BUS;
            end else div<=div+1'b1;
            default: begin own<=0; state<=IDLE; mosi<=0; end
        endcase
    end
endmodule
