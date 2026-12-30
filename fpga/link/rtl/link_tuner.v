// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// AD9363 has only eight hardware profiles. Keep ADV 0..2 intact and
// alternate two inactive scratch slots (3,4) for the 37 calibrated LOs.
module link_tuner(
    input wire clk,rst,clear,load_byte,load_adv,prime,start,
    input wire [31:0] data, input wire [1:0] target,
    input wire [5:0] data_ch,
    output reg [9:0] loaded_bytes,
    output wire [23:0] actual,
    output reg valid,output reg [23:0] tx,
    input wire ready,done,input wire [7:0] rx,
    output reg busy,success,failed
);
    localparam IDLE=0,FETCH=1,ADDR=2,DATA=3,WRITE=4,HALT=5,RECALL=6,
               VERIFY=7,ARM=8,LOCK=9,SETTLE=10,CHECK=11;
    reg [3:0] state,word_no;
    reg [2:0] slot;
    reg [5:0] channel;
    reg [7:0] original[0:2],changed[0:2];
    reg [7:0] last_alc, new_alc;
    reg [7:0] bank[0:591];
    reg [7:0] bank_word;
    reg [15:0] age;
    reg [10:0] delay_count;
    reg waiting,scratch;
    wire [1:0] idx=data[17:16];
    wire [7:0] old=changed[target];
    wire [7:0] base=original[target];
    wire fix_adv=old[7:1]==last_alc[7:1];
    wire [7:0] adj_adv=old[7:1]==base[7:1] ? old+8'd2 : base;
    wire [7:0] adj_data=bank_word[7:1]==last_alc[7:1] ? bank_word+8'd2 : bank_word;
    wire [7:0] profile={slot,5'd1};
    wire poll,locked,lock_fault;
    assign actual={changed[2],changed[1],changed[0]};
    always @(posedge clk) begin
        if(load_byte && loaded_bytes<592 && data[17:8]==loaded_bytes)
            bank[loaded_bytes]<=data[7:0];
        bank_word<=bank[{channel,word_no}];
    end
    rx_lock monitor(.clk(clk),.rst(rst),.start(state==ARM),
        .sample_valid(state==LOCK && waiting && done),.sample(rx),
        .busy(),.locked(locked),.fault(lock_fault),.poll(poll));
    always @* begin
        valid=!waiting;
        case(state)
            ADDR: tx={16'h825c,1'b0,slot,word_no};
            DATA: tx={16'h825d,word_no==15 ? new_alc : bank_word};
            WRITE: tx=24'h825f03;
            HALT: tx=24'h825f00;
            RECALL: tx={16'h825a,profile};
            VERIFY: tx=24'h025a00;
            LOCK: begin tx=24'h024700; valid=poll && !waiting; end
            CHECK: tx=24'h024700;
            default: begin tx=0; valid=0; end
        endcase
    end
    integer k;
    always @(posedge clk) begin
        success<=0; failed<=0;
        if(rst) begin
            state<=IDLE; busy<=0; waiting<=0; scratch<=0; loaded_bytes<=0;
            channel<=0; word_no<=0; last_alc<=0; age<=0; slot<=0;
            for(k=0;k<3;k=k+1) begin original[k]<=0; changed[k]<=0; end
        end else if(!busy) begin
            if(clear) loaded_bytes<=0;
            else if(load_byte && loaded_bytes<592 && data[17:8]==loaded_bytes)
                loaded_bytes<=loaded_bytes+1'b1;
            if(load_adv && idx<3) begin original[idx]<=data[7:0]; changed[idx]<=data[15:8]; end
            if(prime && idx<3) begin last_alc<=changed[idx]; scratch<=0; end
            if(start) begin
                age<=0;
                if(data_ch<37 && loaded_bytes!=592) failed<=1;
                else if(data_ch<37) begin
                    channel<=data_ch; word_no<=0; slot<=scratch ? 4 : 3;
                    state<=FETCH; busy<=1;
                end else if(target<3) begin
                    slot<={1'b0,target}; word_no<=15; new_alc<=fix_adv ? adj_adv : old;
                    state<=fix_adv ? ADDR : RECALL; busy<=1;
                end else failed<=1;
            end
        end else begin
            age<=age+1'b1;
            if(valid && ready) waiting<=1;
            if(state==FETCH) state<=ADDR;
            if(state==ADDR && word_no==15 && slot>=3) new_alc<=adj_data;
            if(waiting && done) begin
                waiting<=0;
                case(state)
                    ADDR: state<=DATA;
                    DATA: state<=WRITE;
                    WRITE: state<=HALT;
                    HALT: if(word_no==15) state<=RECALL;
                          else begin word_no<=word_no+1'b1; state<=FETCH; end
                    RECALL: state<=VERIFY;
                    VERIFY: if(rx==profile) state<=ARM;
                            else begin state<=IDLE; busy<=0; failed<=1; end
                    CHECK: begin
                        state<=IDLE; busy<=0;
                        if(rx[1] && rx!=255) begin
                            success<=1; last_alc<=new_alc;
                            if(slot>=3) scratch<=!scratch;
                            else changed[slot[1:0]]<=new_alc;
                        end else failed<=1;
                    end
                    default: ;
                endcase
            end
            if(state==ARM) state<=LOCK;
            if(state==LOCK && locked) begin state<=SETTLE; delay_count<=1500; end
            if(state==SETTLE) begin
                if(delay_count==0) state<=CHECK;
                else delay_count<=delay_count-1'b1;
            end
            if(age>=40000 || (state==LOCK && lock_fault)) begin
                state<=IDLE; waiting<=0; failed<=1; success<=0; busy<=0;
            end
        end
    end
endmodule
