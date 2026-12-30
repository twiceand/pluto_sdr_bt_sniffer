-- SPDX-License-Identifier: Apache-2.0
-- A postdissector, not a replacement for Wireshark BLE, L2CAP or ATT.
-- Read only the numeric, versioned comment on our own link-type 256 frames.
local pluto = Proto("pluto_ble", "PlutoSDR BLE Receiver")
local comment = Field.new("frame.comment")
local rf_channel = Field.new("btle_rf.channel")
local crc_valid = Field.new("btle_rf.flags.crc_valid")
local crc_checked = Field.new("btle_rf.flags.crc_checked")
local phy = Field.new("btle_rf.phy")
local ch_by_rf = {[0]=37, [12]=38, [39]=39}
for ch=0,36 do ch_by_rf[ch + (ch < 11 and 1 or 2)] = ch end
local f = {
    event = ProtoField.uint16("pluto_ble.event", "Connection event", base.DEC),
    direction = ProtoField.string("pluto_ble.direction", "Estimated direction"),
    channel = ProtoField.uint8("pluto_ble.channel", "BLE channel", base.DEC),
    mhz = ProtoField.uint16("pluto_ble.mhz", "Center frequency (MHz)", base.DEC),
    phy = ProtoField.string("pluto_ble.phy", "PHY"),
    crc = ProtoField.string("pluto_ble.crc", "CRC"),
    seq = ProtoField.uint32("pluto_ble.seq", "FPGA packet sequence", base.DEC),
    epoch = ProtoField.uint32("pluto_ble.epoch", "Channel epoch", base.DEC),
    tick = ProtoField.uint64("pluto_ble.tick", "FPGA AA timestamp (16 MHz ticks)", base.DEC),
    phase = ProtoField.uint8("pluto_ble.phase", "Selected sample phase", base.DEC),
    drops = ProtoField.uint32("pluto_ble.drops", "Last sampled queue + host drops", base.DEC),
    air = ProtoField.uint16("pluto_ble.air_us", "Time on air (us)", base.DEC),
    delta = ProtoField.double("pluto_ble.delta_us", "Previous reported start to start (us)"),
    gap = ProtoField.double("pluto_ble.gap_us", "Previous reported end to start (us)")
}
pluto.fields = f

function pluto.dissector(tvb, pinfo, tree)
    local rf, note = rf_channel(), comment()
    if not rf or not note then return end
    local text = note.value
    if #text > 320 or not text:match("^PlutoSDR BLE v1 ") then return end
    local m = {}
    for key, value in text:gmatch(" ([a-z_]+)=(%-?%d+)") do
        if #value > 20 then return end
        m[key] = tonumber(value)
    end
    local ch = ch_by_rf[rf.value]
    if not ch or ch ~= m.ch or m.mhz ~= 2402 + 2 * rf.value then return end
    local sub = tree:add(pluto, "PlutoSDR BLE Receiver: CH" .. ch .. " / " .. m.mhz .. " MHz")
    local function add(field, value)
        if value ~= nil then sub:add(field, value):set_generated() end
    end
    add(f.channel, ch)
    add(f.mhz, m.mhz)
    if phy() then add(f.phy, ({[0]="LE 1M", [1]="LE 2M", [2]="LE Coded"})[phy().value]) end
    if ch < 37 then
        add(f.event, m.event)
        add(f.direction, ({[0]="Unknown", [1]="Central to peripheral", [2]="Peripheral to central"})[m.dir])
    end
    if crc_checked() and crc_checked().value and crc_valid() then
        add(f.crc, crc_valid().value and "OK" or "Bad")
    end
    add(f.air, m.air_us)
    add(f.seq, m.seq)
    add(f.epoch, m.epoch)
    add(f.phase, m.phase)
    add(f.drops, m.drops)
    if m.tick then
        local ticks = UInt64(0, 0)
        for digit in text:match(" tick=(%d+)"):gmatch("%d") do
            ticks = ticks * 10 + tonumber(digit)
        end
        add(f.tick, ticks)
    end
    if m.delta_ns then add(f.delta, m.delta_ns / 1000) end
    if m.gap_ns then add(f.gap, m.gap_ns / 1000) end
end
register_postdissector(pluto)
