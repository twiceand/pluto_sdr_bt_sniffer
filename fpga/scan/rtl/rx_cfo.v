// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Complex multiply by exp(-j*phase). Signed step = round(CFO_Hz*2^24/Fs).
// Phase advances on accepted samples only, not on the BB clock.
// Positive and negative trims share a Q14 quarter wave ROM.
module rx_cfo(
    input wire clk,rst,clear,valid,
    input wire signed [23:0] step,
    input wire signed [15:0] i,q,
    output reg signed [15:0] out_i,out_q,
    output reg out_valid
);
    function signed [15:0] quarter(input [6:0] a);
        begin
            case(a)
                7'd0: quarter=16'sd0;
                7'd1: quarter=16'sd402;
                7'd2: quarter=16'sd804;
                7'd3: quarter=16'sd1205;
                7'd4: quarter=16'sd1606;
                7'd5: quarter=16'sd2006;
                7'd6: quarter=16'sd2404;
                7'd7: quarter=16'sd2801;
                7'd8: quarter=16'sd3196;
                7'd9: quarter=16'sd3590;
                7'd10: quarter=16'sd3981;
                7'd11: quarter=16'sd4370;
                7'd12: quarter=16'sd4756;
                7'd13: quarter=16'sd5139;
                7'd14: quarter=16'sd5520;
                7'd15: quarter=16'sd5897;
                7'd16: quarter=16'sd6270;
                7'd17: quarter=16'sd6639;
                7'd18: quarter=16'sd7005;
                7'd19: quarter=16'sd7366;
                7'd20: quarter=16'sd7723;
                7'd21: quarter=16'sd8076;
                7'd22: quarter=16'sd8423;
                7'd23: quarter=16'sd8765;
                7'd24: quarter=16'sd9102;
                7'd25: quarter=16'sd9434;
                7'd26: quarter=16'sd9760;
                7'd27: quarter=16'sd10080;
                7'd28: quarter=16'sd10394;
                7'd29: quarter=16'sd10702;
                7'd30: quarter=16'sd11003;
                7'd31: quarter=16'sd11297;
                7'd32: quarter=16'sd11585;
                7'd33: quarter=16'sd11866;
                7'd34: quarter=16'sd12140;
                7'd35: quarter=16'sd12406;
                7'd36: quarter=16'sd12665;
                7'd37: quarter=16'sd12916;
                7'd38: quarter=16'sd13160;
                7'd39: quarter=16'sd13395;
                7'd40: quarter=16'sd13623;
                7'd41: quarter=16'sd13842;
                7'd42: quarter=16'sd14053;
                7'd43: quarter=16'sd14256;
                7'd44: quarter=16'sd14449;
                7'd45: quarter=16'sd14635;
                7'd46: quarter=16'sd14811;
                7'd47: quarter=16'sd14978;
                7'd48: quarter=16'sd15137;
                7'd49: quarter=16'sd15286;
                7'd50: quarter=16'sd15426;
                7'd51: quarter=16'sd15557;
                7'd52: quarter=16'sd15679;
                7'd53: quarter=16'sd15791;
                7'd54: quarter=16'sd15893;
                7'd55: quarter=16'sd15986;
                7'd56: quarter=16'sd16069;
                7'd57: quarter=16'sd16143;
                7'd58: quarter=16'sd16207;
                7'd59: quarter=16'sd16261;
                7'd60: quarter=16'sd16305;
                7'd61: quarter=16'sd16340;
                7'd62: quarter=16'sd16364;
                7'd63: quarter=16'sd16379;
                7'd64: quarter=16'sd16384;
                default: quarter=0;
            endcase
        end
    endfunction
    function signed [15:0] sine(input [7:0] a);
        reg signed [15:0] mag;
        begin
            mag=quarter(a[6] ? 7'd64-{1'b0,a[5:0]} : {1'b0,a[5:0]});
            sine=a[7] ? -mag : mag;
        end
    endfunction
    function signed [15:0] clip(input signed [32:0] v);
        reg signed [32:0] r;
        begin
            r=(v+33'sd8192) >>> 14;
            if(r>32767) clip=16'sh7fff;
            else if(r < -32768) clip=16'sh8000;
            else clip=r[15:0];
        end
    endfunction
    reg [23:0] phase;
    reg [1:0] pipe_v;
    reg signed [15:0] x,y,c,s;
    reg signed [31:0] xc,xs,yc,ys;
    always @(posedge clk) begin
        if(rst || clear) begin
            phase<=0; pipe_v<=0; out_valid<=0; out_i<=0; out_q<=0;
        end else begin
            pipe_v<={pipe_v[0],valid};
            out_valid<=pipe_v[1];
            if(valid) begin
                phase<=phase+step;
                x<=i; y<=q; c<=sine(phase[23:16]+8'd64); s<=sine(phase[23:16]);
            end
            if(pipe_v[0]) begin xc<=x*c; xs<=x*s; yc<=y*c; ys<=y*s; end
            if(pipe_v[1]) begin out_i<=clip(xc+ys); out_q<=clip(yc-xs); end
        end
    end
endmodule
