// SPDX-License-Identifier: Apache-2.0
`timescale 1ns/1ps
// Three-clock scan path. AXI writes are accepted only with cfg_ok asserted.
// PS holds the SPI bus lock from ARM until status says inactive and !own.
module scan_engine(
    input wire clk,rst,bb_clk,bb_rst,adc_clk,adc_rst,
    input wire cfg_write, input wire [3:0] addr, read_addr,
    input wire [31:0] data, output wire cfg_ok, output reg [31:0] rdata,
    input wire rx_run, probe_busy, ps_cs,ps_sck,miso,
    output wire safe_cs,safe_sck,armed,own,cs_n,sck,mosi,
    input wire frame_busy,frame_ready,rearming,recovery_busy,soft_reset,
    output wire adc_pass,bb_pass,flush,enable_bb,
    input wire signed [15:0] i,q, input wire valid,
    output wire signed [15:0] out_i,out_q,output wire out_valid,
    output wire [5:0] channel,output wire [31:0] epoch
);
    reg mode,go;
    reg [2:0] mask;
    reg [31:0] dwell;
    reg signed [23:0] trims[0:2];
    wire [1:0] target,active_slot;
    wire [2:0] loaded;
    wire [3:0] fault;
    wire [31:0] hops;
    wire primed,usable,rewrite,request,conflict,active,trigger,success,failed;
    wire [7:0] next_alc,rx;
    wire [23:0] actual,tx;
    wire spi_valid,ready,done,tuning,open_req,opened,closed;
    wire gate_open,gate_closed,want_open;
    wire [1:0] slot=data[17:16];
    wire idle=!mode && !active && !own && !rx_run && !probe_busy;
    wire stop_ok=!active && !own && !rx_run && !tuning;
    assign armed=mode;
    assign cfg_ok = addr==1 ?
        (data==0 ? stop_ok : data==1 ? (idle || mode) :
         data==3 && mode && closed && rx_run && primed && !active && !fault) :
        idle && ((addr==2 && data!=0) || (addr==3 && slot<3) ||
                 (addr==4 && data[2:0]!=0) || (addr>=5 && addr<=7) || addr==11);
    wire write=cfg_write && cfg_ok;
    wire load=write && addr==3;
    wire invalidate=(write && addr==11) || failed || conflict;
    // Explicitly clear a faulted session by dropping GO and reloading profiles.
    wire reset_scan=rst || (!mode && !own && !active);
    always @(posedge clk) begin
        if(rst) begin
            mode<=0; go<=0; mask<=7; dwell<=1000000;
            trims[0]<=0; trims[1]<=0; trims[2]<=0;
        end else if(write) case(addr)
            1: begin mode<=data[0]; go<=data[1]; end
            2: dwell<=data;
            4: mask<=data[2:0];
            5: trims[0]<=data[23:0];
            6: trims[1]<=data[23:0];
            7: trims[2]<=data[23:0];
            default: ;
        endcase
    end
    rx_profiles profiles(.clk(clk),.rst(rst),.running(active),.invalidate(invalidate),
        .load(load && !data[18]),.slot(slot),.target(target),.original(data[7:0]),
        .programmed(data[15:8]),.prime(load && data[18]),.commit(success),
        .loaded(loaded),.primed(primed),.active_slot(active_slot),.usable(usable),
        .rewrite(rewrite),.next_alc(next_alc),.actual(actual));
    scan_scheduler scheduler(.clk(clk),.rst(reset_scan),.run(go && rx_run),
        .primed(primed),.own(own),.conflict(conflict),.closed(closed),.opened(opened),
        .mask(mask),.loaded(loaded),.dwell(dwell),.success(success),.failed(failed),
        .request(request),.open_req(open_req),.trigger(trigger),.target(target),
        .fault(fault),.active(active),.hops(hops));
    rx_fastlock tuner(.clk(clk),.rst(rst),.start(trigger),.usable(usable),
        .rewrite(rewrite),.target(target),.next_alc(next_alc),.valid(spi_valid),
        .tx(tx),.ready(ready),.done(done),.rx(rx),.busy(tuning),.success(success),.failed(failed));
    scan_spi spi(.clk(clk),.rst(rst),.grant(mode),.request(request),
        .safe_cs(safe_cs),.safe_sck(safe_sck),
        .ps_cs(ps_cs),.ps_sck(ps_sck),.miso(miso),.valid(spi_valid),.tx(tx),
        .ready(ready),.own(own),.cs_n(cs_n),.sck(sck),.mosi(mosi),
        .done(done),.conflict(conflict),.rx(rx));
    scan_channel manager(.clk(clk),.rst(rst),.bb_clk(bb_clk),.bb_rst(bb_rst),
        .mode(mode),.open_req(open_req),.target(target),.gate_open(gate_open),
        .gate_closed(gate_closed),.opened(opened),.closed(closed),.enable_bb(enable_bb),
        .want_open(want_open),.channel(channel),.epoch(epoch));
    iq_gate gate(.bb_clk(bb_clk),.bb_rst(bb_rst),.adc_clk(adc_clk),.adc_rst(adc_rst),
        .enable(enable_bb),.want_open(want_open),.frame_busy(frame_busy),
        .frame_ready(frame_ready),.rearming(rearming),.recovery_busy(recovery_busy),
        .adc_pass(adc_pass),.bb_pass(bb_pass),.opened(gate_open),.closed(gate_closed),.flush(flush));

    // The trim remains unchanged throughout tuning, well before the open handshake.
    reg [23:0] step_hold;
    (* ASYNC_REG="TRUE" *) reg [23:0] step_a,step_b;
    always @(posedge clk) if(trigger) step_hold<=trims[target];
    always @(posedge bb_clk) begin step_a<=step_hold; step_b<=step_a; end
    wire clear=soft_reset || !bb_pass;
    wire signed [15:0] ci,cq;
    wire cv;
    rx_cfo mixer(.clk(bb_clk),.rst(bb_rst),.clear(clear),.valid(valid),
        .step(step_b),.i(i),.q(q),.out_i(ci),.out_q(cq),.out_valid(cv));
    assign out_i=enable_bb ? ci : i;
    assign out_q=enable_bb ? cq : q;
    assign out_valid=bb_pass && (enable_bb ? cv : valid);

    // Publish completed windows through a one-entry bundled-data mailbox.
    wire signed [7:0] db;
    wire strobe;
    rx_rssi meter(.clk(bb_clk),.rst(bb_rst),.clear(clear),.valid(valid && enable_bb),
        .i(i),.q(q),.power_mean(),.dbfs(db),.strobe(strobe));
    reg [13:0] mailbox;
    reg publish, consumed, pub_settled;
    (* ASYNC_REG="TRUE" *) reg [1:0] pub_sync,ack_sync;
    (* ASYNC_REG="TRUE" *) reg [13:0] mail_a,mail_b;
    reg [14:0] measurement;
    always @(posedge bb_clk) begin
        ack_sync<={ack_sync[0],consumed};
        if(bb_rst) begin publish<=0; mailbox<=0; ack_sync<=0; end
        else if(strobe && !clear && publish==ack_sync[1]) begin
            mailbox<={channel,db}; publish<=!publish;
        end
    end
    always @(posedge clk) begin
        pub_settled<=pub_sync[1];
        pub_sync<={pub_sync[0],publish};
        mail_a<=mailbox; mail_b<=mail_a;
        if(rst) begin consumed<=0; pub_sync<=0; pub_settled<=0; measurement<=0; end
        else if(pub_settled!=consumed) begin
            consumed<=pub_settled; measurement<={1'b1,mail_b};
        end else if(!mode) measurement<=0;
    end
    always @* case(read_addr)
        1: rdata={8'h54,4'd0,fault,2'd0,target,active_slot,loaded,primed,closed,opened,active,own,go,mode};
        2: rdata=dwell;
        4: rdata={29'd0,mask};
        5: rdata={8'd0,trims[0]};
        6: rdata={8'd0,trims[1]};
        7: rdata={8'd0,trims[2]};
        8: rdata=hops;
        9: rdata={8'd0,actual};
        10: rdata={17'd0,measurement};
        default: rdata=0;
    endcase
endmodule
