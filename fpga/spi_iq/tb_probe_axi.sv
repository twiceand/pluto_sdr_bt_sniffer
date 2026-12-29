`timescale 1ns/1ps
module tb_probe_axi;
  bit clk, rst=1, aw, w, ar;
  bit [31:0] wd;
  bit [3:0] strb;
  wire [31:0] rd;
  wire [1:0] br, rr;
  wire bv, rv, own, cs_n, sclk, mosi;
  wire awready, wready, arready;
  integer frames=0;
  always #5 clk=~clk;
  always @(negedge cs_n) if (!rst) frames++;
  btle_rx_axi dut(
    .axi_clk(clk),.axi_rst(rst),.bb_clk(clk),.bb_rst(rst),.frame_busy(1'b0),
    .probe_ps_cs(1'b1),.probe_ps_sck(1'b0),.probe_miso(1'b1),.probe_own(own),.probe_cs(cs_n),
    .probe_serial_bit(sclk),.probe_mosi(mosi),
    .s_axi_awaddr(12'h200),.s_axi_awvalid(aw),.s_axi_awready(awready),
    .s_axi_wdata(wd),.s_axi_wstrb(strb),.s_axi_wvalid(w),.s_axi_wready(wready),
    .s_axi_bvalid(bv),.s_axi_bresp(br),.s_axi_bready(1'b1),
    .s_axi_araddr(12'h200),.s_axi_arvalid(ar),.s_axi_arready(arready),
    .s_axi_rdata(rd),.s_axi_rvalid(rv),.s_axi_rresp(rr),.s_axi_rready(1'b1));
  task automatic wr(input logic [3:0] mask,input bit reject);
    begin
      @(negedge clk); aw=1; wd=32'h003700; strb=mask;
      while(!awready) @(negedge clk);
      @(negedge clk); aw=0;
      repeat(2) @(negedge clk); w=1;
      while(!wready) @(negedge clk);
      @(negedge clk); w=0;
      while(!bv) @(negedge clk);
      if(br!==(reject ? 2 : 0)) $fatal(1,"write response");
    end
  endtask
  task automatic check_status(input logic [31:0] expected);
    begin
      @(negedge clk); ar=1;
      while(!arready) @(negedge clk);
      @(negedge clk); ar=0;
      while(!rv) @(negedge clk);
      if(rr!==0 || rd!==expected) $fatal(1,"response %h expected %h",rd,expected);
    end
  endtask
  initial begin
    repeat(5) @(negedge clk); rst=0;
    check_status(32'h53000000);
    wr(3,1); wr(15,0); check_status(32'h53010100);
    wr(15,1);
    wait(!own); check_status(32'h530100ff);
    if(frames!=1) $fatal(1,"extra SPI frame");
    $display("SPI_AXI_PASS"); $finish;
  end
  initial #10000 $fatal(1,"timeout");
endmodule
