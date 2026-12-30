# SPDX-License-Identifier: Apache-2.0
"""Verify the CLG400 implementation and derive the RAM-only PL payload."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
HDL = BUILD / "nano-hdl"
RAM = BUILD / "nano-ram"
PLUTO = ROOT / "BTLE/fpga/pluto"
sys.path.insert(0, str(PLUTO))

PART = "xc7z010clg400-1"
SPI = dict(spi_csn="Y19", spi_clk="W20", spi_mosi="V20", spi_miso="Y18",
           gpio_resetb="W19", rx_clk_in="H16", rx_frame_in="K19")
KVER = b"6.1.0-23073-gf3da30df6004-dirty"


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def to_bin(bit):
    """Parse a Xilinx .bit, check the part, swap bytes within 32-bit words."""
    require(bit.startswith(bytes.fromhex("00090ff00ff00ff00ff0000001")), "Not a .bit file")
    pos = 13
    fields = {}
    for code in b"abcd":
        require(bit[pos:pos + 1] == bytes([code]), "Missing .bit metadata")
        n = int.from_bytes(bit[pos + 1:pos + 3], "big")
        pos += 3
        fields[code] = bit[pos:pos + n].rstrip(b"\0")
        pos += n
    require(fields[ord("b")] == b"7z010clg400", "Wrong Zynq package, CLG400 only")
    require(b"COMPRESS=TRUE" in fields[ord("a")], "Expected compressed bitstream")
    require(bit[pos:pos + 1] == b"e", "No bitstream payload")
    size = int.from_bytes(bit[pos + 1:pos + 5], "big")
    payload = bit[pos + 5:]
    require(size == len(payload) and size % 4 == 0, "Malformed bit length")
    result = bytearray(size)
    for offset in range(4):
        result[offset::4] = payload[3-offset::4]
    sync = result.find(bytes.fromhex("665599aa"), 0, 128)
    require(sync >= 0 and sync % 4 == 0, "Missing Zynq sync word")
    return bytes(result)


def pins(xdc):
    result = {}
    for line in xdc.splitlines():
        match = re.search(r"PACKAGE_PIN\s+([A-Z]\d+)\b.*?\[get_ports\s+\{?(\w+(?:\[\d+\])?)\}?\]", line)
        if match:
            require(match[2] not in result, f"Duplicate constraint for {match[2]}")
            result[match[2]] = match[1]
    require(len(result) == len(set(result.values())) == 35, "Unexpected PL pin count")
    for port, ball in SPI.items():
        require(result.get(port) == ball, f"Wrong pin for {port}")
    return result


def read_meta(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check_sources(hdl=HDL, *, spi_iq=False, scan=False, link=False):
    sources = hdl / "sources"
    expected = pins((sources / "system_constr.xdc").read_text())
    board = dict(line.split("=", 1) for line in
                 (hdl / "b2/bd_map.txt").read_text().splitlines() if "=" in line)
    for name, value in dict(part=PART, axi_base="0x43C00000", axi_span="0x1000",
                            bb_clk_hz="16000000", sample_per_symbol="8", rx_phase_mask="0x11").items():
        require(board.get(name) == value, f"Unexpected BD property {name}")
    baseline = read_meta(PLUTO / "out/b3/latest_attempt.json")["rtl"]
    require(len(baseline) == 15, "Wrong RTL count")
    for row in baseline:
        path = hdl / "b2/rtl" / row["name"]
        expected_hash = row["sha256"].lower()
        has_spi = spi_iq and path.name in ("btle_rx_axi.v", "btle_rx_pluto_top.v")
        link_rtl = link and path.name in ("btle_rx_capture.v", "btle_rx.v", "scramble_core.v", "crc24_core.v")
        if has_spi or link_rtl:
            original = ROOT / "BTLE/verilog/pluto" / path.name
            if not original.is_file():
                original = ROOT / "BTLE/verilog" / path.name
            require(sha(original.read_bytes()) == expected_hash, "Changed BLE baseline")
            source = original.read_text(encoding="utf-8")
            if has_spi:
                from fpga.spi_iq.build_probe import extend
                source = extend(path.name, source)
                if scan:
                    from fpga.scan.build_scan import extend_axi, extend_top
                    source = (extend_axi if path.name == "btle_rx_axi.v" else extend_top)(source)
            if link:
                from fpga.link.build_link import transform
                source = transform(path.name, source)
            expected_hash = sha(source.encode())
        require(sha(path.read_bytes()) == expected_hash, f"RTL mismatch: {path.name}")
    return expected


def module_check(ram=RAM, src=ROOT / "BTLE/firmware/pluto/iio/ble_adv_rx.c"):
    driver = ram / "ble_adv_rx.ko"
    hashes = (ram / "driver.sha256").read_text().splitlines()
    for path, row in zip([src, driver], hashes, strict=True):
        require(sha(path.read_bytes()) == row.split()[0], f"Changed driver: {path}")
    mod = driver.read_bytes()
    require(mod.startswith(b"\x7fELF\x01\x01") and mod[18:20] == b"\x28\x00", "Expected ARM ELF")
    require(b"vermagic=" + KVER + b" SMP preempt mod_unload modversions ARMv7" in mod,
            "Module built against different kernel")
    require(b"__versions\x00" in mod and b"ble-adv-rx\x00" in mod, "Unexpected driver")
    return mod


def check_fpga(hdl=HDL, *, spi_iq=False, scan=False, link=False):
    # Host setup and parser tests also run before the nested BTLE checkout.
    from compare_cdc_reports import critical_rows

    expected = check_sources(hdl, spi_iq=spi_iq, scan=scan, link=link)
    state = read_meta(hdl / "status.json")
    require(state["part"] == PART and state["stage"] == "b3_passed", "Nano B3 not ready")
    b3 = hdl / "b3"
    log = (b3 / "vivado_b3.log").read_text(encoding="utf8", errors="replace")
    require("BTLE_FINAL_VALIDATION_PASSED" in log and "BTLE_BATCH_ERROR" not in log, "Unverified B3 log")
    bit = (b3 / "system_top.bit").read_bytes()
    require(sha(bit) == state["bit_sha256"].lower(), "Bitstream digest mismatch")
    with zipfile.ZipFile(b3 / "system_top.xsa") as archive:
        require(archive.read("system_top.bit") == bit, "Bitstream differs from XSA")
    dcp = b3 / "system_top_constrained_routed.dcp"
    with zipfile.ZipFile(dcp) as archive:
        actual = pins(archive.read("system_top.xdc").decode())
        require(actual == expected, "Routed I/O differs from Nano source")
    budget = dict(line.split("=", 1) for line in (b3 / "budget.txt").read_text().splitlines() if "=" in line)
    require(budget["timing"] == "met" and min(float(budget[k]) for k in ("wns_ns","whs_ns")) >= 0,
            "Timing did not close")
    rows = critical_rows(b3 / "cdc.rpt")
    base = critical_rows(PLUTO / "out/b3/cdc.rpt")
    def endpoints(entries):
        return Counter((row["id"], row["source_clock"], row["destination_clock"],
                        row["destination"]) for row in entries)
    require(not endpoints(rows) - endpoints(base), "Unexpected critical CDC endpoints")
    for row in rows:
        for field in ("source", "destination"):
            require(re.search(r"/axi_ad9361_(adc|dac)_dma/", row[field]) is not None,
                    f"New critical CDC path: {row[field]}")
    audit = hdl / "platform_cdc"
    review = read_meta(audit / "review.json")
    states = (("adc_sync_high_verified",) if spi_iq else
              ("same_dma_cones_changed_last_eot_representative", "same_critical_endpoints"))
    require(review["state"] in states and review["dma_handshake_unchanged"] and
            review["current_checkpoint_sha256"] == sha(dcp.read_bytes()) and
            review["critical_paths"] == len(rows) and not review["new_fanin_startpoints"]
            and review["critical_min_slack_ns"] >= 0, "Incomplete DMA CDC review")
    require("BTLE_PLATFORM_NETLIST_AUDIT_PASSED" in (audit / "audit.log").read_text(
            encoding="utf8", errors="replace"), "Missing Vivado netlist audit marker")
    require(rows == read_meta(audit / "comparison.json")["current_rows"], "CDC report mismatch")
    for name, digest in review["evidence"].items():
        require(sha((audit / name).read_bytes()) == digest, f"Changed audit data: {name}")
    bin_data = to_bin(bit)
    report = {"part": PART, "pins": expected, "timing": budget,
              "critical_dma_paths": len(rows), "bit_sha256": sha(bit),
              "dcp_sha256": sha(dcp.read_bytes()), "ram_sha256": sha(bin_data)}
    return report, bit, bin_data


if __name__ == "__main__":
    info, _, payload = check_fpga()
    info["module_sha256"] = sha(module_check())
    (RAM / "nano-pl.bin").write_bytes(payload)
    (RAM / "verified.json").write_text(json.dumps(info, indent=2) + "\n", encoding="ascii")
    print(json.dumps(info, indent=2))
