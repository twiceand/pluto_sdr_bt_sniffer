// SPDX-License-Identifier: Apache-2.0
// Included in scan_engine, not an independent clock domain. The BB plan
// is held from selection until the event ends. Sample only with IQ closed.
reg link_enable;
wire [9:0] table_size;
always @(posedge clk) begin
    if(rst || (write && addr==11)) link_enable<=0;
    else if(write && addr==13) link_enable<=data[0] && table_size==592;
end
(* ASYNC_REG="TRUE" *) reg [1:0] follow_sync;
reg ready_d;
reg [1:0] saved_direction;
wire [1:0] estimate;
wire [5:0] wanted;
wire link_toggle,computing,tracking;
wire [3:0] reason;
wire first_fragment=frame_ready && !ready_d && fragment==0;
assign direction=first_fragment ? estimate : saved_direction;
always @(posedge bb_clk) begin
    follow_sync<={follow_sync[0],link_enable};
    ready_d<=frame_ready;
    if(first_fragment) saved_direction<=estimate;
    if(bb_rst) begin follow_sync<=0; ready_d<=0; saved_direction<=0; end
end
link_tracker tracker(.clk(bb_clk),.rst(bb_rst),.enable(enable_bb && follow_sync[1]),
    .now_tick(now_tick),.hit_tick(hit_tick),.first(first_fragment),.crc_ok(frame_crc),
    .frame_busy(frame_busy),.rx_ch(received_ch),.pdu(frame_data),
    .access_address(link_aa),.crc_init(link_crc),.event_no(event_no),
    .two_m(two_m),.tracking(tracking),.toggle(link_toggle),.wanted(wanted),
    .computing(computing),.direction(estimate),.reason(reason));

reg calculating;
always @(posedge bb_clk) calculating<=computing;
(* ASYNC_REG="TRUE" *) reg [6:0] plan_a,plan_b;
(* ASYNC_REG="TRUE" *) reg [1:0] calc_sync;
reg [6:0] latched_plan;
reg [3:0] stable;
wire [5:0] destination=link_enable ? plan_b[5:0] : 6'd37;
wire data_mode=latched_plan[5:0]<37;
wire change=link_enable && plan_b[6]!=latched_plan[6];
always @(posedge clk) begin
    plan_a<={link_toggle,wanted}; plan_b<=plan_a;
    calc_sync<={calc_sync[0],calculating};
    if(rst || !closed || calc_sync[1]) stable<=0;
    else if(stable!=15) stable<=stable+1'b1;
    if(reset_scan) latched_plan<=7'd37;
    else if(trigger) latched_plan<={plan_b[6],destination};
end
// IQ stays closed for the complete profile upload and lock confirmation.
wire [5:0] adv_channel;
reg [5:0] open_ch;
always @(posedge bb_clk) begin
    if(bb_rst || !enable_bb) open_ch<=37;
    else if(gate_closed && want_open) open_ch<=wanted;
end
assign channel=(open_ch<37 && enable_bb) ? open_ch : adv_channel;
