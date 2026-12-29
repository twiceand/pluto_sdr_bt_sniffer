`timescale 1ns/1ps
module tb_probe;
  bit clk, start, miso;
  bit rst=1, ps_cs=1, ps_sck=0;
  logic [23:0] command;
  wire own, cs_n, sclk, mosi;
  wire [31:0] status;
  rx_probe_spi dut(.*);
  always #5 clk=~clk;
  integer pulses;
  time rising;
  logic [23:0] got;
  logic [7:0] reply;

  always @(negedge cs_n) if(!rst) begin
    if (!own || sclk) $fatal(1,"unsafe CS");
    pulses=0;
  end
  always @(posedge sclk) begin
    if (!own || cs_n || (pulses && $time-rising!=100)) $fatal(1,"bad leading edge");
    rising=$time;
    miso <= #8 reply[7-pulses%8];
  end
  always @(negedge sclk) if(!rst) begin
    if (cs_n || $time-rising!=50) $fatal(1,"bad trailing edge");
    got={got[22:0],mosi};
    pulses=pulses+1;
  end
  always @(posedge cs_n) if (!rst && (pulses!=24 || got!==command)) $fatal(1,"bad frame");
  task automatic send(input logic [23:0] cmd,input logic [7:0] answer,input bit reject);
    begin
      @(negedge clk);
      pulses=0; command=cmd; reply=answer; start=1;
      @(negedge clk); start=0;
      while(status[8]) @(negedge clk);
      if (status[9]!==reject || own || sclk || !cs_n) $fatal(1,"status");
      if (reject ? pulses!=0 : (pulses!=24 || status[7:0]!==answer)) $fatal(1,"data");
    end
  endtask
  initial begin
    repeat(4) @(negedge clk); rst=0; repeat(5) @(negedge clk);
    send(24'h003700,8'h0a,0);
    send(24'h024700,8'h02,0);
    send(24'h03f600,0,0);
    send(24'h83f41b,0,0);
    send(24'h03f400,8'h1b,0);
    send(24'h83f400,0,0);
    send(24'h83f403,0,1);
    ps_sck=1; repeat(5) @(negedge clk);
    send(24'h003700,0,1);
    ps_sck=0; ps_cs=0; repeat(5) @(negedge clk);
    send(24'h003700,0,1);
    $display("SPI_PROBE_PASS"); $finish;
  end
  initial #50000 $fatal(1,"timeout");
endmodule
