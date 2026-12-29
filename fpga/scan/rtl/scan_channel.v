// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Four-phase bundled-data handshake. Source holds target from before
// open_req until closed returns. Decode only after settling while gated.
module scan_channel(
    input wire clk,rst,bb_clk,bb_rst,mode,open_req,
    input wire [1:0] target,
    input wire gate_open,gate_closed,
    output wire opened,closed,enable_bb,
    output reg want_open,
    output reg [5:0] channel,output reg [31:0] epoch
);
    (* ASYNC_REG="TRUE" *) reg [1:0] mode_sync, req_sync, open_sync, close_sync;
    (* ASYNC_REG="TRUE" *) reg [1:0] slot_a,slot_b;
    reg [1:0] settle,slot_last;
    reg ack_open,ack_close;
    assign enable_bb=mode_sync[1];
    assign opened=open_sync[1];
    assign closed=close_sync[1];
    always @(posedge clk) begin
        if(rst) begin open_sync<=0; close_sync<=0; end
        else begin
            open_sync<={open_sync[0],ack_open};
            close_sync<={close_sync[0],ack_close};
        end
    end
    always @(posedge bb_clk) begin
        if(bb_rst) begin
            mode_sync<=0; req_sync<=0; slot_a<=0; slot_b<=0; slot_last<=0;
            settle<=0; want_open<=0; channel<=37; epoch<=0;
            ack_open<=0; ack_close<=0;
        end else begin
            mode_sync<={mode_sync[0],mode};
            req_sync<={req_sync[0],open_req};
            slot_a<=target; slot_b<=slot_a; slot_last<=slot_b;
            ack_open<=gate_open && want_open;
            ack_close<=gate_closed && !req_sync[1] && enable_bb;
            if(!enable_bb || !req_sync[1]) begin
                settle<=0; want_open<=0;
            end else if(!want_open && gate_closed) begin
                if(slot_last!=slot_b || slot_b==3) settle<=0;
                else if(settle==2) begin
                    channel<=6'd37+slot_b;
                    epoch<=epoch+1;
                    want_open<=1;
                end else settle<=settle+1'b1;
            end
        end
    end
endmodule
