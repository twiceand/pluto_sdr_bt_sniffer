// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// 100 MHz. grant is set only after the PS driver drains and locks SPI0.
// Keep ownership through inter-frame gaps and finish any accepted command.
module scan_spi(
    input wire clk, rst, grant, request, ps_cs, ps_sck, miso,
    input wire valid, input wire [23:0] tx,
    output wire safe_cs, safe_sck, ready, output reg own, cs_n, sck, mosi,
    output reg done, conflict, output reg [7:0] rx
);
    (* ASYNC_REG="TRUE" *) reg [1:0] cs_sync, ck_sync, di_sync;
    reg [2:0] quiet_count, div;
    reg [4:0] bits;
    reg [23:0] shift;
    assign safe_cs=cs_sync[1];
    assign safe_sck=ck_sync[1];
    wire idle = cs_sync[1] && !ck_sync[1];
    wire claim = request && grant;
    assign ready = own && claim && idle && !conflict && cs_n && !done;
    always @(posedge clk) begin
        cs_sync <= {cs_sync[0],ps_cs};
        ck_sync <= {ck_sync[0],ps_sck};
        di_sync <= {di_sync[0],miso};
        done <= 0;
        if (rst) begin
            cs_sync<=0; ck_sync<=0; di_sync<=0;
            own<=0; cs_n<=1; sck<=0; mosi<=0; conflict<=0;
            quiet_count<=0; div<=0; bits<=0; rx<=0; shift<=0;
        end else if (!own) begin
            if (!request) conflict<=0;
            if (!claim || !idle || conflict) quiet_count<=0;
            else if (quiet_count==4) begin own<=1; quiet_count<=0; end
            else quiet_count<=quiet_count+1'b1;
        end else begin
            if (!idle || (!grant && request)) conflict<=1;
            if (cs_n) begin
                if (!claim && idle && !done) own<=0;
                if (valid && ready) begin
                    shift<=tx; cs_n<=0; bits<=0; div<=0;
                end
            end else if (div!=4) div<=div+1'b1;
            else begin
                div<=0;
                if (bits==24) begin
                    cs_n<=1; done<=1; mosi<=0; rx<=shift[7:0];
                end else if (!sck) begin sck<=1; mosi<=shift[23]; end
                else begin
                    sck<=0; shift<={shift[22:0],di_sync[1]}; bits<=bits+1'b1;
                end
            end
        end
    end
endmodule
