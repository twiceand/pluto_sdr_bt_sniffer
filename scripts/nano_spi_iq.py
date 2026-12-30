# SPDX-License-Identifier: Apache-2.0
"""Offline checks / RAM-only load of the matched CLG400 SPI + IQ variant."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from fpga.spi_iq.build_probe import OUT, HERE, extend, build
from nano_verify import check_fpga, module_check, require, sha, read_meta
from nano_ram import Console, load

DRIVER = OUT / "driver"


def audit_design(stage):
    build.OUT = OUT
    import audit
    project = audit.audit_design(stage)
    bd = read_meta(OUT / stage / "system.bd")["design"]
    nets = [set(net["ports"]) for net in bd["nets"].values()]
    for cell, expected in (("VCC_1", "1"), ("btle_gnd1", "0")):
        require(bd["components"][cell]["parameters"]["CONST_VAL"]["value"] == expected,
                f"unexpected constant for {cell}")
    for pair in [("VCC_1/dout", "axi_ad9361_adc_dma/sync"),
                 ("btle_gnd1/dout", "axi_ad9361_dac_dma/sync"),
                 *[(p, "btle_rx/" + p) for p in
                   ("probe_ps_cs", "probe_ps_sck", "probe_miso", "probe_own", "probe_cs", "probe_serial_bit", "probe_mosi")]]:
        require(any(set(pair) <= net for net in nets), f"missing probe net {pair}")
    return project


def verify(scan=False, link=False):
    info, _, pl = check_fpga(OUT, spi_iq=True, scan=scan, link=link)
    for stage in ("b2", "b3"):
        audit_design(stage)
        if scan:
            bd = read_meta(OUT / stage / "system.bd")["design"]
            params = bd["components"]["axi_ad9361"]["parameters"]
            require(params["DAC_DDS_DISABLE"]["value"] == "1", "expected RX-only scan build")
    src = OUT / "sources"
    wrap = build.PLUTO / "hdl/btle_rx_bd_wrap.v"
    expected = extend(wrap.name, build.read(wrap)) + "\n" + build.read(HERE / "rx_probe_spi.v")
    if scan:
        if link:
            from fpga.link.build_link import wrapper
            from fpga.link.kernel import generate
            expected += "\n" + wrapper()
        else:
            from fpga.scan.build_scan import HERE as scan_dir
            from fpga.scan.stage_driver import generate
            expected += "\n" + "\n".join(build.read(f) for f in sorted((scan_dir / "rtl").glob("*.v")))
        require(build.read(DRIVER / "ble_adv_rx.c") == generate(), "stale scan driver")
    require(build.read(src / wrap.name) == expected, "changed SPI probe or wrapper")
    module = module_check(DRIVER, DRIVER / "ble_adv_rx.c")
    require(b"rx_probe\0" in module, "wrong SPI driver")
    require(build.read(HERE / "rx_probe.inc").strip() in build.read(DRIVER / "ble_adv_rx.c"),
            "stale driver source")
    info["module_sha256"] = sha(module)
    if scan:
        require(b"scan_test\0" in module, "not the scan driver")
    info["variant"] = "nano-scan" if scan else "nano-spi-iq-r3"
    if link:
        require(b"hr_follow\0" in module, "not the link driver")
        info["variant"] = "nano-link-v2"
    return info, pl, module


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM19")
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--link", action="store_true", help="HR link image, not the scan image")
    variant.add_argument("--scan", action="store_true", help="select the separate FPGA scan build")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--audit", action="store_true")
    mode.add_argument("--load", action="store_true")
    args = parser.parse_args()
    if args.scan:
        from fpga.scan.build_scan import OUT
        DRIVER = OUT / "driver"
    if args.link:
        from fpga.link.build_link import OUT
        DRIVER = OUT / "driver"
    if args.audit:
        audit_design("b2")
        project = audit_design("b3")
        import audit
        audit.audit_io(project)
        from fpga.spi_iq.audit_probe import audit_probe
        audit_probe(OUT, build.PLUTO, HERE)
    info, pl, driver = verify(scan=args.scan or args.link, link=args.link)
    manifest = OUT / "verified.json"
    if args.load:
        require(read_meta(manifest) == info, "run offline verification again")
        with Console(args.port) as board:
            load(board, pl, driver)
    else:
        manifest.write_text(json.dumps(info, indent=2) + "\n", encoding="ascii")
        print("Verified SPI/IQ RAM image:", info["bit_sha256"])
