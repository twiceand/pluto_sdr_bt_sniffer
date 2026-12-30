-- SPDX-License-Identifier: Apache-2.0
-- A postdissector, not a replacement for Wireshark BLE, L2CAP or ATT.
-- Only process our own versioned link-type 256 frames.
local pluto = Proto("pluto_ble", "PlutoSDR BLE Receiver")
local gatt = Proto("pluto_gatt", "Bluetooth GATT (PlutoSDR lab profile)")
local comment = Field.new("frame.comment")
local rf_channel = Field.new("btle_rf.channel")
local crc_valid = Field.new("btle_rf.flags.crc_valid")
local crc_checked = Field.new("btle_rf.flags.crc_checked")
local phy = Field.new("btle_rf.phy")
local adv = Field.new("btle.advertising_address")
local adv_type = Field.new("btle.advertising_header.pdu_type")
local peripheral = Field.new("btle.slave_bd_addr")
local device_name = Field.new("btcommon.eir_ad.entry.device_name")
local opcode = Field.new("btatt.opcode")
local handle = Field.new("btatt.handle")
local value = Field.new("btatt.value")
local uuid = Field.new("btatt.uuid16")
local uuid128 = Field.new("btatt.uuid128")
local cid = Field.new("btl2cap.cid")
local sensor = "fb:95:41:d4:32:26"
local ch_by_rf = {[0]=37, [12]=38, [39]=39}
for ch=0,36 do ch_by_rf[ch + (ch < 11 and 1 or 2)] = ch end
local f = {
    source = ProtoField.string("pluto_ble.source", "Estimated sender"),
    peer = ProtoField.string("pluto_ble.peer", "Advertiser / peripheral"),
    device = ProtoField.string("pluto_ble.device", "Device name (advertisement or lab profile)"),
    service = ProtoField.uint16("pluto_ble.service", "Service UUID", base.HEX),
    uuid = ProtoField.uint16("pluto_ble.uuid", "Attribute UUID", base.HEX),
    attribute = ProtoField.string("pluto_ble.attribute", "Attribute"),
    bpm = ProtoField.uint16("pluto_ble.bpm", "Heart rate (bpm)", base.DEC),
    flags = ProtoField.uint8("pluto_ble.hr_flags", "Heart rate flags", base.HEX),
    contact = ProtoField.bool("pluto_ble.contact", "Sensor contact"),
    energy = ProtoField.uint16("pluto_ble.energy_kj", "Energy expended (kJ)", base.DEC),
    rr = ProtoField.uint16("pluto_ble.rr", "RR interval (1/1024 s)", base.DEC),
    battery = ProtoField.uint8("pluto_ble.battery", "Battery level (%)", base.DEC),
    min_iv = ProtoField.double("pluto_ble.min_interval_ms", "Minimum interval (ms)"),
    max_iv = ProtoField.double("pluto_ble.max_interval_ms", "Maximum interval (ms)"),
    latency = ProtoField.uint16("pluto_ble.latency", "Peripheral latency", base.DEC),
    timeout = ProtoField.uint32("pluto_ble.timeout_ms", "Supervision timeout (ms)", base.DEC),
    ccc = ProtoField.uint16("pluto_ble.ccc", "Client configuration", base.HEX),
    appearance = ProtoField.uint16("pluto_ble.appearance", "Appearance", base.HEX),
    location = ProtoField.uint8("pluto_ble.location", "Body sensor location", base.DEC),
    text = ProtoField.string("pluto_ble.text", "Text value"),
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

-- Cached Android connections often skip discovery. This is the lab firmware
-- layout, not a universal handle table. Never register global btatt.handle
-- overrides: an unrelated peripheral can assign the same handles differently.
local attributes = {
    [0x0003]={0x1801,0x2a05,"Service Changed"},
    [0x0004]={0x1801,0x2902,"Service Changed CCCD"},
    [0x0006]={0x1801,0x2b29,"Client Supported Features"},
    [0x0008]={0x1801,0x2b2a,"Database Hash"},
    [0x000b]={0x1800,0x2a00,"Device Name"},
    [0x000d]={0x1800,0x2a01,"Appearance"},
    [0x000f]={0x1800,0x2a04,"Peripheral Preferred Connection Parameters"},
    [0x0012]={0x180f,0x2a19,"Battery Level"},
    [0x0013]={0x180f,0x2902,"Battery Level CCCD"},
    [0x0014]={0x180f,0x2904,"Battery Level Presentation Format"},
    [0x0017]={0x180a,0x2a24,"Model Number String"},
    [0x0019]={0x180a,0x2a29,"Manufacturer Name String"},
    [0x001c]={0x180d,0x2a37,"Heart Rate Measurement"},
    [0x001d]={0x180d,0x2902,"Heart Rate Measurement CCCD"},
    [0x001f]={0x180d,0x2a38,"Body Sensor Location"},
    [0x0021]={0x180d,0x2a39,"Heart Rate Control Point"}
}

local function heart_rate(t, v)
    local n = v:len()
    if n < 2 then return end
    local flags = v(0,1):uint()
    local width = 1 + bit.band(flags, 1)
    local energy = bit.band(flags, 8) ~= 0
    local rr = bit.band(flags, 16) ~= 0
    local pos = 1 + width + (energy and 2 or 0)
    if flags >= 32 or (rr and (n < pos+2 or (n-pos)%2 ~= 0)) or
            (not rr and n ~= pos) then return end
    t:add(f.flags, v(0,1))
    t:add_le(f.bpm, v(1,width))
    if bit.band(flags, 4) ~= 0 then
        t:add(f.contact, v(0,1), bit.band(flags, 2) ~= 0)
    end
    if energy then t:add_le(f.energy, v(pos-2,2)) end
    for k=pos,n-2,2 do t:add_le(f.rr, v(k,2)) end
    return v(1,width):le_uint() .. " bpm"
end

local function decode_value(t, id, v)
    local n = v:len()
    if id == 0x2a37 then return heart_rate(t,v) end
    if id == 0x2a19 and n == 1 and v:uint() <= 100 then
        t:add(f.battery,v)
        return v:uint() .. "%"
    elseif id == 0x2a04 and n == 8 then
        local function interval(field, offset)
            local r = v(offset,2)
            if r:le_uint() == 65535 then return "unspecified" end
            local ms = r:le_uint()*1.25
            t:add(field,r,ms)
            return ms .. " ms"
        end
        local lo, hi = interval(f.min_iv,0), interval(f.max_iv,2)
        t:add_le(f.latency,v(4,2))
        t:add(f.timeout,v(6,2),v(6,2):le_uint()*10)
        return lo .. " .. " .. hi .. ", latency " .. v(4,2):le_uint() ..
               ", timeout " .. v(6,2):le_uint()*10 .. " ms"
    elseif id == 0x2902 and n == 2 then
        t:add_le(f.ccc,v)
        return ({[0]="Disabled","Notifications","Indications","Both"})[v:le_uint()]
    elseif id == 0x2a01 and n == 2 then
        t:add_le(f.appearance,v)
        return string.format("0x%04x",v:le_uint())
    elseif id == 0x2a38 and n == 1 then
        t:add(f.location,v)
        return ({[0]="Other","Chest","Wrist","Finger","Hand","Ear lobe","Foot"})[v:uint()]
    elseif (id == 0x2a00 or id == 0x2a24 or id == 0x2a29) and n > 0 then
        t:add(f.text,v)
        return (v:string():gsub("%c"," ")):sub(1,64)
    end
end

-- Use only handles Wireshark actually associated with a single ATT operation.
-- In particular, do not pair orphan read responses with the last seen request.
local operations = {[0x0a]=true,[0x0b]=true,[0x0c]=true,[0x0d]=true,
                    [0x12]=true,[0x52]=true,[0x1b]=true,[0x1d]=true}
local function dissect_gatt(tree, pinfo)
    local op, h, c = opcode(), handle(), cid()
    if not op or not operations[op.value] or not h or not c or c.value ~= 4 then return end
    local a = attributes[h.value]
    if not a or uuid128() or (uuid() and uuid().value ~= a[2]) then return end
    local label = string.format("%s (0x%04x)",a[3],a[2])
    local t = tree:add(gatt, string.format("Bluetooth GATT (Zephyr HR profile): 0x%04x → %s",h.value,label))
    t:add(f.service,a[1]):set_generated()
    t:add(f.uuid,a[2]):set_generated()
    t:add(f.attribute,a[3]):set_generated()
    local v, summary = value(), nil
    -- Read Blob is only a fragment; do not interpret it as the whole value.
    if v and (op.value == 0x0b or op.value == 0x12 or op.value == 0x52 or
              op.value == 0x1b or op.value == 0x1d) then
        summary = decode_value(t,a[2],v.range)
    end
    local info = tostring(pinfo.cols.info)
    if info == "(info)" then return end
    info = info:gsub("%(Unknown: Unknown: ", "(")
    if info:find("(Unknown)",1,true) then
        info = info:gsub("%(Unknown%)", "(" .. a[3] .. ")", 1)
    elseif not info:find(a[3],1,true) then
        info = info .. " | " .. a[3]
    end
    if summary then info = info .. ": " .. summary end
    pinfo.cols.info:clear_fence()
    pinfo.cols.info:set(info)
end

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
    local peer = ch < 37 and peripheral() or adv()
    if peer then add(f.peer, tostring(peer)) end
    if device_name() then add(f.device, device_name().value) end
    if phy() then add(f.phy, ({[0]="LE 1M", [1]="LE 2M", [2]="LE Coded"})[phy().value]) end
    if ch < 37 then
        add(f.event, m.event)
        add(f.direction, ({[0]="Unknown", [1]="Central to peripheral", [2]="Peripheral to central"})[m.dir])
        add(f.source, ({[0]="Unknown", [1]="Central", [2]="Peripheral"})[m.dir])
        if m.event and peripheral() and tostring(peripheral()) == sensor and
                crc_checked() and crc_checked().value and crc_valid() and crc_valid().value then
            add(f.device, "Zephyr Heartrate Sensor")
            dissect_gatt(tree,pinfo)
        end
    elseif adv_type() then
        add(f.source, ({[3]="Scanner", [5]="Initiator"})[adv_type().value] or "Advertiser")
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
