// SPDX-License-Identifier: Apache-2.0
    task automatic feed(input integer id,ch,phy);
        integer fi,vi,vq,res;
        $display("EVENT %d now=%t ch=%d phy=%b profile=%h",id,$time,dut.tuned_channel,dut.two_m,selected);
        if(!dut.u_scan.gate_open || dut.tuned_channel!==ch || dut.two_m!==phy)
            $fatal(1,"radio not ready, wanted=%d event=%d",dut.u_scan.wanted,dut.link_event);
        fi=$fopen($sformatf("iq%0d.txt",id),"r");
        if(!fi) $fatal;
        while(!$feof(fi)) begin
            res=$fscanf(fi,"%d %d\n",vi,vq);
            if(res!=2) $fatal;
            beat(vi,vq);
        end
        $fclose(fi);
    endtask
    integer k,fd,j;
    reg [31:0] status,value,seqno,count;
    time origin;
    initial #24000000 $fatal(1,"timeout");
    initial begin
        repeat(20) @(negedge bb_clk); rst=0; repeat(120) @(negedge bb_clk);
        wr('h008,0); command(4); wr('h010,38); command(1);
        wr('h22c,1); wr('h20c,'h00b4b4); wr('h20c,'h01b0b0);
        wr('h20c,'h02a6a6); wr('h20c,'h060000); wr('h210,2); wr('h208,1000000);
        wr('h234,0);
        for(k=0;k<592;k++) wr('h230,(k<<8)|(k&255));
        check_reg('h230,592); wr('h234,1); check_reg('h234,32'h4c4e4b01);
        wr('h204,1); do rd('h204,status); while(!status[5]);
        command(2); command(8); wr('h008,1); wr('h204,3);
        wait(dut.u_scan.gate_open); #5000;
        origin=$time;
        feed(0,38,0);
        while($time<origin+1852000) @(negedge bb_clk);
        feed(1,15,0);
        #138000; feed(2,15,0);
        while($time<origin+9352000) @(negedge bb_clk);
        feed(3,26,0);
        while($time<origin+16852000) @(negedge bb_clk);
        feed(4,36,1);
        #138000; feed(5,36,1);
        #350000;
        if(dut.u_scan.tracking || dut.tuned_channel!=38) $fatal(1,"no return to ADV");
        wr('h204,1); do rd('h204,status); while(status[3:2]!=0);
        wr('h008,0); command(16); wr('h204,0);
        rd('h020,count);
        fd=$fopen("link_slots.txt","w");
        for(k=0;k<count;k++) begin
            rd('h100,seqno); rd('h104,value);
            $display("SLOT %d meta=%h",k,value);
            for(j=0;j<16;j++) begin
                rd('h100+4*j,value); $fwrite(fd,"%08h ",value);
            end
            $fwrite(fd,"\n");
            wr('h024,seqno);
        end
        $fclose(fd);
        check_reg('h03c,6); check_reg('h040,0); check_reg('h04c,0);
        if(count!=12) $fatal(1,"fragment count %d",count);
        $display("PASS link RX"); $finish;
    end
endmodule
