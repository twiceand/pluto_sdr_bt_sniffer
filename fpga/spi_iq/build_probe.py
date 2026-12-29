# SPDX-License-Identifier: Apache-2.0
"""Build the isolated CLG400 RX SPI + IQ variant; never overwrite nano-hdl."""
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "BTLE/fpga/pluto/nano"))
import build
from build import read, write, replace

OUT = ROOT / "build/nano-spi-iq-r3"
PORTS = """  input wire probe_ps_cs, probe_ps_sck, probe_miso,
  output wire probe_own, probe_cs, probe_serial_bit, probe_mosi,
"""
CONNECT = """    .probe_ps_cs(probe_ps_cs), .probe_ps_sck(probe_ps_sck), .probe_miso(probe_miso),
    .probe_own(probe_own), .probe_cs(probe_cs),
    .probe_serial_bit(probe_serial_bit), .probe_mosi(probe_mosi),
"""
ENGINE = """
  wire [31:0] probe_status;
  wire probe_write = cmd_state == C_IDLE && aw_hold && w_hold && !b_busy &&
      aw_addr_r == 12'h200 && wstrb_r == 4'hf && !ctrl_run && !probe_status[8];
  rx_probe_spi u_probe(.clk(axi_clk), .rst(axi_rst), .start(probe_write),
    .command(wdata_r[23:0]), .ps_cs(probe_ps_cs), .ps_sck(probe_ps_sck), .miso(probe_miso),
    .own(probe_own), .cs_n(probe_cs), .sclk(probe_serial_bit), .mosi(probe_mosi),
    .status(probe_status));
"""
MUX = """
  wire ps_cs, ps_clk, ps_mosi, probe_own, probe_cs, probe_serial_bit, probe_mosi;
  assign spi_csn = probe_own ? probe_cs : ps_cs;
  assign spi_clk = probe_own ? probe_serial_bit : ps_clk;
  assign spi_mosi = probe_own ? probe_mosi : ps_mosi;
  system_wrapper i_system_wrapper (
    .probe_ps_cs(ps_cs), .probe_ps_sck(ps_clk), .probe_miso(spi_miso),
    .probe_own(probe_own), .probe_cs(probe_cs),
    .probe_serial_bit(probe_serial_bit), .probe_mosi(probe_mosi),
"""
EXPOSE = """
foreach {name dir} {probe_ps_cs I probe_ps_sck I probe_miso I probe_own O probe_cs O probe_serial_bit O probe_mosi O} {
  create_bd_port -dir $dir $name
  connect_bd_net [get_bd_ports $name] [get_bd_pins btle_rx/$name]
}
"""


def extend(name, src):
    anchor = "  input  wire        axi_clk,"
    if name == "btle_rx_bd_wrap.v":
        anchor = '  (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 adc_clk CLK" *)'
    src = replace(src, anchor, PORTS + anchor)
    if name == "btle_rx_axi.v":
        src = replace(src, "  function is_ro_reg;", ENGINE + "\n  function is_ro_reg;")
        src = replace(src, "is_ro_reg = ", "is_ro_reg = (a == 12'h200) || ")
        src = replace(src, "      case (a)", "      case (a)\n        12'h200: read_mux = probe_status;")
        return replace(src, "              case (aw_addr_r)", """              case (aw_addr_r)
                12'h200: if (probe_write) b_ok_now; else b_err;""")
    anchor = "  btle_rx_axi u_axi (" if name == "btle_rx_pluto_top.v" else "  btle_rx_pluto_top u_top ("
    return replace(src, anchor, anchor + "\n" + CONNECT)


base_stage = build.stage


def stage(source, work):
    adi, local = base_stage(source, work)
    repo = work / "rx_source"
    shutil.copytree(build.REPO / "verilog", repo / "verilog", ignore=shutil.ignore_patterns("out", "*.vcd"))
    for name in ("btle_rx_axi.v", "btle_rx_pluto_top.v", "btle_rx_bd_wrap.v"):
        path = (local / "hdl" if "wrap" in name else repo / "verilog/pluto") / name
        write(path, extend(name, read(path)))
        shutil.copyfile(path, OUT / "sources" / name)
    path = local / "build_win_common.ps1"
    write(path, replace(read(path), "-Repo $env:NANO_RTL_REPO", "-Repo '" + str(repo) + "'"))
    wrap = local / "hdl/btle_rx_bd_wrap.v"
    # Compile the SPI engine in the same translation unit as the BD wrapper.
    write(wrap, read(wrap) + "\n" + read(HERE / "rx_probe_spi.v"))
    top = adi / "projects/pluto/system_top.v"
    src = read(top)
    for before, after in (("spi_csn","ps_cs"), ("spi_clk","ps_clk"), ("spi_mosi","ps_mosi")):
        src = replace(src, "(" + before + ")", "(" + after + ")")
    write(top, replace(src, "  system_wrapper i_system_wrapper (", MUX))
    tcl = local / "system_ble.tcl"
    # The stock TDD pulse generator was removed. Permit continuous RX DMA;
    # leave TX DMA and the data-enable output tied low.
    write(tcl, replace(read(tcl),
        "  connect_bd_net [get_bd_pins btle_gnd1/dout] [get_bd_pins axi_ad9361_adc_dma/sync]",
        "  ad_connect VCC axi_ad9361_adc_dma/sync") + EXPOSE)
    for path in (wrap, top, tcl):
        shutil.copyfile(path, OUT / "sources" / path.name)
    return adi, local


if __name__ == "__main__":
    build.OUT = OUT
    build.stage = stage
    build.main()
