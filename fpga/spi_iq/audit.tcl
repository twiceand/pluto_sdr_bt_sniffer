# SPDX-License-Identifier: Apache-2.0
# RX DMA sync is constant high: unlike B3 there must be no needs_sync flop.
if {[catch {
    set_param general.maxThreads 2
    open_checkpoint ../b3/system_top_constrained_routed.dcp
    set arb {i_system_wrapper/system_i/axi_ad9361_adc_dma/inst/i_transfer/i_request_arb}
    set mover $arb/i_src_dma_fifo/i_data_mover
    if {[llength [get_pins -quiet $mover/needs_sync_reg/D]]} {error "ADC DMA still gated"}
    set eot [get_pins $mover/last_eot_reg/D]
    if {[llength $eot] != 1} {error "Missing ADC EOT"}
    set fh [open fanin.tsv w]
    foreach src [lsort [all_fanin -flat -startpoints_only -to $eot]] {
        puts $fh $src
    }
    close $fh
    set info [open handshake.txt w]
    foreach stage {1 2} {
        set cell [get_cells -hier -filter "NAME =~ *axi_ad9361_adc_dma*/i_src_req_fifo/zerodeep.i_waddr_sync/*cdc_sync_stage${stage}_reg*"]
        if {[llength $cell]!=1 || [get_property ASYNC_REG $cell] ni {TRUE 1}} {error "Missing pointer synchronizer"}
        puts $info "$cell ASYNC_REG=1"
    }
    set descriptors [get_cells -hier -filter {NAME =~ *axi_ad9361_adc_dma*/i_src_req_fifo/zerodeep.cdc_sync_fifo_ram_reg* && IS_SEQUENTIAL}]
    puts $info "descriptors=[llength $descriptors]"
    close $info
    set stats [open spi_resources.txt w]
    foreach kind {LUT FD} {
        set cells [get_cells -quiet -hier -filter "NAME =~ */u_probe/* && REF_NAME =~ ${kind}*"]
        puts $stats "$kind [llength $cells]"
    }
    close $stats
    foreach signal {cs_sync sck_sync data_sync} {
        set sync [get_cells -quiet -hier -filter "NAME =~ */u_probe/${signal}_reg* && ASYNC_REG == 1"]
        if {[llength $sync]!=2} {error "Missing two-stage $signal CDC"}
    }
    if {[info exists ::env(BTLE_SCAN_AUDIT)] && $::env(BTLE_SCAN_AUDIT) eq "1"} {
        set info [open scan_sync.txt w]
        foreach signal {cs_sync ck_sync di_sync enable_adc ack_bb req_sync mode_sync close_sync open_sync} {
            set regs [get_cells -quiet -hier -filter "NAME =~ */u_scan/*/${signal}_reg* && ASYNC_REG == 1"]
            if {[llength $regs] != 2} {error "Missing two-stage scan synchronizer $signal"}
            puts $info "$signal $regs"
        }
        close $info
    }
    set targets [open critical_targets.tsv r]
    set bounds [open critical_bounds.tsv w]
    set count 0
    while {[gets $targets line] >= 0} {
        lassign [split $line "\t"] id from to
        set src [get_pins -quiet -hier -filter "NAME == \"$from\""]
        set dst [get_pins -quiet -hier -filter "NAME == \"$to\""]
        if {[llength $src]!=1 || [llength $dst]!=1} {error "Missing endpoint: $line"}
        set path [get_timing_paths -quiet -from $src -to $dst -max_paths 1]
        if {[llength $path]!=1} {error "Untimed: $line"}
        set req [get_property REQUIREMENT $path]
        set slack [get_property SLACK $path]
        set sp [get_property PERIOD [get_clocks [get_property STARTPOINT_CLOCK $path]]]
        set dp [get_property PERIOD [get_clocks [get_property ENDPOINT_CLOCK $path]]]
        if {$req<=0 || $req>max($sp,$dp)+0.001 || $slack<0} {error "Bad timing: $line"}
        puts $bounds "$line\t$req\t$slack"
        incr count
    }
    close $targets
    close $bounds
    if {$count != 66} {error "Unexpected DMA path count"}
    puts BTLE_PLATFORM_NETLIST_AUDIT_PASSED
} msg]} {
    puts stderr "Probe audit error: $msg"
    exit 1
}
exit 0
