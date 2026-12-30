# SPDX-License-Identifier: Apache-2.0
"""Isolated link build; adapt the pinned receiver without changing its scan ABI."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scan"))
import build_scan as scan
from build import read, write, replace

OUT = scan.r3.ROOT / "build/nano-link-v2"


def transform(name, src):
    if name == "btle_rx_axi.v":
        src = src.replace("12'h22c", "12'h234")
        # The case statement must still decode CLEAR and the byte port.
        return replace(src, "12'h21c, 12'h234:", "12'h21c, 12'h22c, 12'h230, 12'h234:")
    if name == "btle_rx_pluto_top.v":
        src = replace(src, "  scan_engine u_scan(", """  wire [31:0] link_aa;
  wire [23:0] link_crc;
  wire [15:0] link_event;
  wire [1:0] direction;
  wire [2:0] fragment;
  wire more_slots,two_m;
  wire data_rx=scan_bb && tuned_channel<37;
  scan_engine u_scan(
    .frame_data(pdu_bytes),.fragment(fragment),.frame_crc(meta_crc_flags[1]),
    .received_ch(meta_channel[5:0]),.now_tick(hw_tick_now[31:0]),.hit_tick(meta_hw_ticks[31:0]),
    .link_aa(link_aa),.link_crc(link_crc),.event_no(link_event),.two_m(two_m),.direction(direction),""")
        src = replace(src, "  btle_rx_capture u_cap (", """  btle_rx_capture u_cap (
    .two_m(data_rx && two_m),.fragment(fragment),.more_slots(more_slots),""")
        src = replace(src, ".crc_init           (CRC_INIT_ADV)", """.crc_init           (data_rx ? {link_crc[7:0],link_crc[15:8],link_crc[23:16]} : CRC_INIT_ADV)""")
        src = replace(src, ".access_address     (AA_ADV)", ".access_address     (data_rx ? link_aa : AA_ADV)")
        src = replace(src, "q_flags     = meta_crc_flags;", """q_flags     = meta_channel<37 ?
      {1'b1,two_m,direction,more_slots,1'b0,meta_crc_flags[1:0]} : meta_crc_flags;""")
        src = replace(src, "q_phase     = {5'd0, meta_best_phase};",
                      "q_phase     = {2'd0,fragment,meta_best_phase};")
        src = replace(src, "q_epoch     = meta_channel_epoch;",
                      "q_epoch     = meta_channel<37 ? {meta_channel_epoch[15:0],link_event} : meta_channel_epoch;")
        return replace(src, "if (frame_ack && !rearm_busy)", "if (frame_ack && frame_ready && !more_slots && !rearm_busy)")
    if name == "scramble_core.v":
        return replace(src, "(channel_number == 0? {CHANNEL_NUMBER_BIT_WIDTH{1'b1}} : channel_number)", "channel_number")
    if name == "crc24_core.v":
        return replace(src, "(crc_state_init_bit == 0? {(CRC_STATE_BIT_WIDTH/2){2'b01}} : crc_state_init_bit)", "crc_state_init_bit")
    if name == "btle_rx.v":
        src = replace(src, "  input wire clkb,", "  input wire clkb, input wire two_m,")
        src = src.replace("[13:0]", "[15:0]").replace("14'd12800", "16'd38400").replace("14'h3fff","16'hffff")
        src = replace(src, "if (iq_phase >= (SAMPLE_PER_SYMBOL[2:0] - 3'd1))",
                      "if (two_m) iq_phase <= iq_phase + 3'd2; else if (iq_phase == 7)")
        return src
    if name == "btle_rx_capture.v":
        src = replace(src, "  input  wire                        frame_ack,", """  input wire two_m,
  output reg [2:0] fragment,
  output wire more_slots,
  input  wire                        frame_ack,""")
        src = replace(src, "reg [5:0] copy_len;", """reg [5:0] copy_len;
reg [8:0] copy_base,remaining;
assign more_slots=remaining>42;""")
        src = replace(src, "    copy_len <= 6'd0;", "    copy_len <= 6'd0; copy_base<=0; remaining<=0; fragment<=0;")
        src = replace(src, "          if (pdu_octets_full > PDU_MAX_BYTES) begin",
                      """          copy_base<=0; remaining<=pdu_octets_full; fragment<=0;
          if (pdu_octets_full > PDU_MAX_BYTES) begin""")
        src = replace(src, "pdu_addr <= {3'b000, issue_idx};","pdu_addr <= copy_base + issue_idx;")
        src = replace(src, """        if (frame_ack) begin
          frame_ready <= 1'b0;""","""        if (frame_ack && more_slots) begin
          // Keep the phase RAM frozen. A fragment is one independent queue slot.
          frame_ready<=0; fragment<=fragment+1'b1; copy_base<=copy_base+42;
          remaining<=remaining-42;
          copy_len<=remaining>84 ? 42 : remaining-42;
          meta_pdu_len<=remaining>84 ? 42 : remaining-42;
          pdu_bytes<=0; issue_idx<=0; got_n<=0; cap_valid<=0; pend_valid<=0;
          cap_state<=C_COPY;
        end else if (frame_ack) begin
          frame_ready <= 1'b0;""")
        return replace(src, "  .rst(rst),", "  .rst(rst | soft_reset), .two_m(two_m),")
    return src


def scan_rtl(name, src):
    if name == "scan_scheduler.v":
        src = replace(src, "input wire success, failed,", "input wire success, failed, switch_req, data_mode,")
        return replace(src, "stopping || count==interval-1", "stopping || switch_req || (!data_mode && count==interval-1)")
    if name != "scan_engine.v":
        return src
    src = replace(src, "module scan_engine(", """module scan_engine(
    input wire [335:0] frame_data, input wire [2:0] fragment, input wire frame_crc,
    input wire [5:0] received_ch, input wire [31:0] now_tick,hit_tick,
    output wire [31:0] link_aa, output wire [23:0] link_crc, output wire [15:0] event_no,
    output wire [1:0] direction, output wire two_m,""")
    src = replace(src, "|| addr==11);", "|| addr==11 || addr==12 || addr==13);")
    src = replace(src, ".closed(closed),.opened(opened),", """.closed(closed && stable==15),.opened(opened),
        .switch_req(change),.data_mode(data_mode),""")
    src = replace(src, "    rx_profiles profiles(", read(HERE/"bridge.vh") + "\n    rx_profiles profiles(")
    src = replace(src, ".actual(actual));", ".actual());")
    a = src.index("    rx_fastlock tuner(")
    b = src.index("    scan_spi spi(", a)
    src = src[:a] + """    link_tuner tuner(.clk(clk),.rst(rst),.start(trigger),.data_ch(destination),
        .clear(write && addr==13 && !data[0]),.load_byte(write && addr==12),
        .load_adv(load && !data[18]),.prime(load && data[18]),.data(data),
        .loaded_bytes(table_size),.actual(actual),.target(target),.valid(spi_valid),
        .tx(tx),.ready(ready),.done(done),.rx(rx),.busy(tuning),.success(success),.failed(failed));
""" + src[b:]
    src = replace(src, ".channel(channel),.epoch(epoch)", ".channel(adv_channel),.epoch(epoch)")
    src = replace(src, "        default: rdata=0;", """        12: rdata={22'd0,table_size};
        13: rdata={24'h4c4e4b,7'd0,link_enable};
        default: rdata=0;""")
    return src


def wrapper():
    root=scan.HERE/"rtl"
    return "\n".join(scan_rtl(f.name,read(f)) for f in sorted(root.glob("*.v"))) + "\n" + \
        "\n".join(read(f) for f in sorted((HERE/"rtl").glob("*.v")))


def stage(source, work):
    adi, local = scan.stage(source, work)
    verilog=work/"rx_source/verilog"
    for name in ("btle_rx_axi.v","btle_rx_pluto_top.v","btle_rx_capture.v","btle_rx.v","scramble_core.v","crc24_core.v"):
        p=verilog/"pluto"/name if (verilog/"pluto"/name).exists() else verilog/name
        write(p,transform(name,read(p)))
        shutil.copyfile(p,OUT/"sources"/name)
    path=local/"hdl/btle_rx_bd_wrap.v"
    scan_sources="\n".join(read(f) for f in sorted((scan.HERE/"rtl").glob("*.v")))
    write(path,replace(read(path),scan_sources,wrapper()))
    shutil.copyfile(path,OUT/"sources"/path.name)
    return adi, local


if __name__=="__main__":
    scan.OUT=scan.r3.OUT=scan.r3.build.OUT=OUT
    scan.r3.build.stage=stage
    scan.r3.build.main()
