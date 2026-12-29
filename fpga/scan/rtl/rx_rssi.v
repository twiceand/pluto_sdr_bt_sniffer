// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// 32 accepted complex samples. 0 dBFS = complex RMS 2048 ADC codes.
// No analog gain correction: this is not a calibrated antenna dBm value.
module rx_rssi(
    input wire clk,rst,clear,valid,
    input wire signed [15:0] i,q,
    output reg [31:0] power_mean,
    output reg signed [7:0] dbfs, output reg strobe
);
    reg [31:0] ii,qq;
    reg [36:0] sum;
    reg [4:0] n;
    reg v,convert;
    wire [36:0] total=sum+{5'b0,ii}+{5'b0,qq};
    // Leading one and two fractional bits approximate 10*log10.
    function signed [7:0] log_power(input [31:0] p);
        integer k;
        reg [4:0] leading;
        reg [31:0] norm;
        begin
            leading=0;
            for(k=0;k<32;k=k+1) if(p[k]) leading=k;
            norm=p << (31-leading);
            log_power = !p ? -128 : (3*leading - 66 +
                        (norm[30:29]==3 ? 2 : norm[30:29]));
        end
    endfunction
    always @(posedge clk) begin
        if(rst || clear) begin
            sum<=0; n<=0; v<=0; convert<=0; strobe<=0;
            power_mean<=0; dbfs<=-128;
        end else begin
            v<=valid;
            if(valid) begin ii<=i*i; qq<=q*q; end
            convert<=v && n==31;
            if(v) begin
                n<=n+1'b1;
                if(n==31) begin power_mean<=total[36:5]; sum<=0; end
                else sum<=total;
            end
            strobe<=convert;
            if(convert) dbfs<=log_power(power_mean);
        end
    end
endmodule
