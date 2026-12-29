# SPDX-License-Identifier: Apache-2.0
"""Build an isolated Nano scan candidate using the verified R3 staging flow."""
from pathlib import Path
import sys
import shutil

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "spi_iq"))
import build_probe as r3
from build import read, write, replace

OUT = r3.ROOT / "build/nano-scan"
AXI_PORTS = """  output wire scan_write, scan_rx_run, scan_probe_busy,
  output wire [3:0] scan_addr, scan_read_addr,
  output wire [31:0] scan_data,
  input wire scan_ok, scan_armed, input wire [31:0] scan_rdata,
"""
AXI_LOGIC = """
  assign scan_write = cmd_state==C_IDLE && aw_hold && w_hold && !b_busy &&
      aw_addr_r>=12'h204 && aw_addr_r<=12'h22c && !aw_addr_r[1:0] && wstrb_r==4'hf;
  assign scan_rx_run = ctrl_run;
  assign scan_probe_busy = probe_status[8];
  assign scan_data = wdata_r;
  assign scan_addr = aw_addr_r[5:2];
  assign scan_read_addr = s_axi_araddr[5:2];
"""
CONNECT = """
    .scan_write(scan_write), .scan_rx_run(scan_rx_run), .scan_probe_busy(scan_probe_busy),
    .scan_addr(scan_addr), .scan_read_addr(scan_read_addr), .scan_data(scan_data),
    .scan_ok(scan_ok), .scan_armed(scan_armed), .scan_rdata(scan_rdata),
"""
ENGINE = """
  wire scan_write, scan_rx_run, scan_probe_busy, scan_armed, scan_ok;
  wire [3:0] scan_addr, scan_read_addr;
  wire [31:0] scan_data, scan_rdata;
  wire safe_cs, safe_sck;
  wire legacy_own, legacy_cs, legacy_serial_bit, legacy_mosi;
  wire scan_own, scan_cs, scan_sck, scan_mosi;
  wire adc_pass, bb_pass, scan_flush, scan_bb, sample_valid;
  wire [5:0] tuned_channel;
  wire [31:0] tuned_epoch;
  wire signed [15:0] sample_i, sample_q;
  assign probe_own = scan_own || legacy_own;
  assign probe_cs = scan_own ? scan_cs : legacy_cs;
  assign probe_serial_bit = scan_own ? scan_sck : legacy_serial_bit;
  assign probe_mosi = scan_own ? scan_mosi : legacy_mosi;
  scan_engine u_scan(
    .clk(axi_clk), .rst(axi_rst), .bb_clk(bb_clk), .bb_rst(bb_rst),
    .adc_clk(adc_clk), .adc_rst(adc_rst), .cfg_write(scan_write),
    .addr(scan_addr), .read_addr(scan_read_addr), .data(scan_data),
    .cfg_ok(scan_ok), .rdata(scan_rdata), .rx_run(scan_rx_run),
    .probe_busy(scan_probe_busy), .ps_cs(probe_ps_cs), .ps_sck(probe_ps_sck),
    .safe_cs(safe_cs), .safe_sck(safe_sck),
    .miso(probe_miso), .armed(scan_armed), .own(scan_own),
    .cs_n(scan_cs), .sck(scan_sck), .mosi(scan_mosi),
    .frame_busy(frame_busy), .frame_ready(frame_ready),
    .rearming(rearm_busy || rearm_clr || reset_hold), .recovery_busy(recovery_busy),
    .soft_reset(cap_soft_reset), .adc_pass(adc_pass), .bb_pass(bb_pass),
    .flush(scan_flush), .enable_bb(scan_bb), .i(bb_i), .q(bb_q), .valid(bb_iq_valid),
    .out_i(sample_i), .out_q(sample_q), .out_valid(sample_valid),
    .channel(tuned_channel), .epoch(tuned_epoch));
"""


def extend_axi(src):
    src = replace(src, "module btle_rx_axi (", "module btle_rx_axi (\n" + AXI_PORTS)
    src = replace(src, "  wire probe_write =", AXI_LOGIC + "  wire probe_write = !scan_armed &&")
    src = replace(src, "is_ro_reg = ", "is_ro_reg = (a>=12'h204 && a<=12'h22c) || ")
    src = replace(src, "default:      read_mux = 32'h0;", "default:      read_mux = scan_rdata;")
    keys = ", ".join(f"12'h{a:03x}" for a in (0x204,0x208,0x20c,0x210,0x214,0x218,0x21c,0x22c))
    return replace(src, "              case (aw_addr_r)", "              case (aw_addr_r)\n"
                   f"                {keys}: if (scan_ok) b_ok_now; else b_err;")


def extend_top(src):
    src = replace(src, "  assign clear_fifo_pulse = ", ENGINE + "  assign clear_fifo_pulse = scan_flush | ")
    # Use a single CDC boundary for the two PS outputs. The fixed probe's
    # own extra qualification happens before its CS goes low.
    src = replace(src, ".probe_ps_cs(probe_ps_cs), .probe_ps_sck(probe_ps_sck)",
                  ".probe_ps_cs(safe_cs), .probe_ps_sck(safe_sck)")
    for port in ("own", "cs", "serial_bit", "mosi"):
        src = replace(src, f"(probe_{port})", f"(legacy_{port})")
    src = replace(src, "  btle_rx_axi u_axi (", "  btle_rx_axi u_axi (" + CONNECT)
    for old, new in [
        ("assign rx_can_accept = run_bb", "assign rx_can_accept = bb_pass & run_bb"),
        (".wr_valid           (iq_valid)", ".wr_valid           (iq_valid && adc_pass)"),
        (".i_sample           (bb_i)", ".i_sample           (sample_i)"),
        (".q_sample           (bb_q)", ".q_sample           (sample_q)"),
        (".iq_valid           (bb_iq_valid)", ".iq_valid           (sample_valid)"),
        (".channel            (channel_bb[5:0])", ".channel            (scan_bb ? tuned_channel : channel_bb[5:0])"),
        (".channel_epoch      (epoch_bb)", ".channel_epoch      (scan_bb ? tuned_epoch : epoch_bb)"),
    ]:
        src = replace(src, old, new)
    return src


def stage(source, work):
    adi, local = r3.stage(source, work)
    # The RX-only build has no use for the four-channel transmit DDS.
    # Preserve DAC DMA, MMIO, the sample interface and all RX processing.
    bd = adi / "projects/pluto/system_bd.tcl"
    anchor = "ad_ip_parameter axi_ad9361 CONFIG.ADC_INIT_DELAY 21"
    write(bd, replace(read(bd), anchor, anchor + "\nad_ip_parameter axi_ad9361 CONFIG.DAC_DDS_DISABLE 1"))
    shutil.copyfile(bd, OUT / "sources" / bd.name)
    verilog = work / "rx_source/verilog/pluto"
    for filename, transform in (("btle_rx_axi.v", extend_axi), ("btle_rx_pluto_top.v", extend_top)):
        path = verilog / filename
        write(path, transform(read(path)))
        shutil.copyfile(path, OUT / "sources" / path.name)
    wrap = local / "hdl/btle_rx_bd_wrap.v"
    write(wrap, read(wrap) + "\n" + "\n".join(read(f) for f in sorted((HERE / "rtl").glob("*.v"))))
    shutil.copyfile(wrap, OUT / "sources" / wrap.name)
    return adi, local


if __name__ == "__main__":
    r3.OUT = r3.build.OUT = OUT
    r3.build.stage = stage
    r3.build.main()
