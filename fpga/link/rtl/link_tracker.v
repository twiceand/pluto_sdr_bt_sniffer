// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Passive lab receiver. This is the random AdvA in src/hr_link.c.
// All comparisons are modulo 2^32 in the free-running 16 MHz AA clock.
module link_tracker #(
    parameter [47:0] SENSOR=48'hfb9541d43226,
    parameter integer LEAD=8000
)(
    input wire clk,rst,enable,
    input wire [31:0] now_tick,hit_tick,
    input wire first,crc_ok,frame_busy,
    input wire [5:0] rx_ch,
    input wire [335:0] pdu,
    output reg [31:0] access_address, output reg [23:0] crc_init,
    output reg [15:0] event_no, output reg two_m,
    output reg tracking, output reg toggle, output reg [5:0] wanted,
    output wire computing, output wire [1:0] direction,
    output reg [3:0] reason
);
    // PDU byte 0 is header, byte 14 begins CONNECT_IND LLData.
    wire [31:0] aa=pdu[112+:32];
    wire [23:0] ci=pdu[144+:24];
    wire [39:0] map=pdu[240+:40];
    wire [4:0] hop_field=pdu[280+:5];
    wire [15:0] interval=pdu[192+:16], offset=pdu[176+:16];
    wire [15:0] timeout_units=pdu[224+:16];
    reg [31:0] anchor, period, lifetime, last_rx, win;
    reg [36:0] used, future_map;
    reg [4:0] hop;
    reg [5:0] previous;
    reg csa2, launch, seen, synchronized_anchor;
    reg [1:0] last_dir;
    reg [15:0] map_at, phy_at, timing_at;
    reg change_map, change_phy, change_time;
    reg [7:0] next_tx,next_rx;
    reg [31:0] new_period,new_offset,new_lifetime,new_win;
    wire [15:0] following=event_no+1'b1;
    wire [31:0] next_anchor=anchor+period;
    wire [31:0] before_next=next_anchor-now_tick;
    wire [31:0] since_rx=now_tick-last_rx;
    wire signed [31:0] drift=hit_tick-anchor;
    wire first_in_window=drift >= -1920 &&
        drift <= (synchronized_anchor ? 32'sd1920 : $signed(win)+32'sd1920);
    // Unknown if the first packet arrived too late to infer the central.
    assign direction=!seen ? (first_in_window ? 2'd1 : 2'd0) :
                     last_dir==1 ? 2'd2 : last_dir==2 ? 2'd1 : 2'd0;
    function map_ok(input [39:0] m);
        map_ok=m[39:37]==0 && (m & (m-1'b1))!=0;
    endfunction
    function timing_ok(input [71:0] t);
        reg [15:0] iv,lat,to;
        reg [32:0] span;
        begin
            iv=t[24+:16]; lat=t[40+:16]; to=t[56+:16];
            span=(lat+1)*iv;
            timing_ok=iv>=6 && iv<=3200 && t[7:0]>=1 && t[7:0]<=8 && t[7:0]<iv &&
                t[8+:16]<=iv && lat<=499 && to>=10 && to<=3200 && to*4>span;
        end
    endfunction
    function future(input [15:0] instant);
        reg [15:0] d;
        begin d=instant-event_no; future=d!=0 && !d[15]; end
    endfunction
    wire busy,done,invalid;
    wire [5:0] chosen,unmapped;
    assign computing=busy || launch || done;
    link_csa csa(.clk(clk),.rst(rst || !enable),.start(launch),.csa2(csa2),
        .aa(access_address),.event_no(event_no),.channel_map(used),.hop(hop),
        .previous(previous),.busy(busy),.done(done),.invalid(invalid),
        .channel(chosen),.unmapped(unmapped));

    task leave_link(input [3:0] why);
        begin
            tracking<=0; wanted<=37; toggle<=!toggle; reason<=why;
            launch<=0;
        end
    endtask

    always @(posedge clk) begin
        launch<=0;
        if(rst || !enable) begin
            tracking<=0; toggle<=0; wanted<=37; reason<=0;
            access_address<=0; crc_init<=0; event_no<=0; two_m<=0;
            seen<=0; last_dir<=0; synchronized_anchor<=0;
            change_map<=0; change_time<=0; change_phy<=0;
        end else if(!tracking) begin
            if(first && crc_ok && rx_ch>=37 && rx_ch<=39 &&
               pdu[3:0]==5 && pdu[15:8]==34 && pdu[7] && pdu[64+:48]==SENSOR &&
               aa!=0 && aa!=32'h8e89bed6 && aa!=32'hffffffff &&
               hop_field>=5 && hop_field<=16 && map_ok(map) && timing_ok(pdu[168+:72])) begin
                tracking<=1; reason<=0; access_address<=aa; crc_init<=ci;
                event_no<=0; previous<=0; used<=map[36:0]; hop<=hop_field; csa2<=pdu[5];
                // AA-to-AA distance includes the complete 352 us request.
                anchor<=hit_tick+5632+(offset+1)*20000;
                period<=interval*20000; lifetime<=timeout_units*160000;
                win<=pdu[168+:8]*20000; last_rx<=hit_tick;
                seen<=0; synchronized_anchor<=0; two_m<=0; launch<=1;
                change_map<=0; change_time<=0; change_phy<=0;
            end
        end else if(done) begin
            if(invalid) leave_link(4);
            else begin wanted<=chosen; previous<=unmapped; toggle<=!toggle; end
        end else if(first && crc_ok && rx_ch<37 && rx_ch==wanted && !computing) begin
            last_rx<=hit_tick; seen<=1; last_dir<=direction;
            if(!seen && first_in_window) begin anchor<=hit_tick; synchronized_anchor<=1; end
            if(pdu[1:0]==3 && pdu[15:8]!=0) case(pdu[23:16])
                8'h00: if(pdu[15:8]==12 && timing_ok(pdu[24+:72]) && future(pdu[96+:16])) begin
                    timing_at<=pdu[96+:16]; change_time<=1;
                    new_offset<=pdu[32+:16]*20000; new_period<=pdu[48+:16]*20000;
                    new_lifetime<=pdu[80+:16]*160000; new_win<=pdu[24+:8]*20000;
                end
                8'h01: if(pdu[15:8]==8 && map_ok(pdu[24+:40]) && future(pdu[64+:16])) begin
                    map_at<=pdu[64+:16]; future_map<=pdu[24+:37]; change_map<=1;
                end
                8'h02: leave_link(1); // termination
                8'h03,8'h04,8'h05,8'h06: leave_link(2); // no encrypted sessions
                8'h18: if(pdu[15:8]==5 && future(pdu[40+:16])) begin
                    phy_at<=pdu[40+:16]; change_phy<=1;
                    next_tx<=pdu[31:24]==0 ? (two_m?2:1) : pdu[31:24];
                    next_rx<=pdu[39:32]==0 ? (two_m?2:1) : pdu[39:32];
                end
                default: ;
            endcase
        end else if(!computing && !frame_busy) begin
            if(since_rx>=lifetime) leave_link(3);
            else if(before_next[31] || before_next<=LEAD) begin
                event_no<=following; anchor<=next_anchor; seen<=0; launch<=1;
                if(change_map && following==map_at) begin
                    used<=future_map; change_map<=0;
                end
                if(change_time && following==timing_at) begin
                    period<=new_period; anchor<=next_anchor+new_offset;
                    lifetime<=new_lifetime; win<=new_win; synchronized_anchor<=0; change_time<=0;
                end
                if(change_phy && following==phy_at) begin
                    change_phy<=0;
                    if(next_tx!=next_rx || (next_tx!=1 && next_tx!=2)) leave_link(5);
                    else two_m<=next_tx==2;
                end
            end
        end
    end
endmodule
