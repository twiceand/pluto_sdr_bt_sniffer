# SPDX-License-Identifier: Apache-2.0
"""Offline FIT/Kbuild checks for the IIO variant, independent of the UIO image."""
import gzip
import hashlib
import json
from pathlib import Path
import struct
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "BTLE/fpga/pluto"))
from verify_candidate import cpio_files, fdt_properties, require, sha


def check(directory):
    itb = (directory / "pluto.itb").read_bytes()
    frm = (directory / "pluto.frm").read_bytes()
    trailer = hashlib.md5(itb, usedforsecurity=False).hexdigest().encode() + b"\n"
    require(frm == itb + trailer, "Bad FRM trailer")
    props = fdt_properties(itb)
    images = {node[8:]: info["data"] for node, info in props.items()
              if node.startswith("/images/") and node.count("/") == 2}
    for node, info in props.items():
        if node.startswith("/images/") and "/hash" in node:
            data = images[node.split("/")[2]]
            algorithm = info["algo"].rstrip(b"\0").decode()
            require(hashlib.new(algorithm, data).digest() == info["value"], node)
    configs = [v for k, v in props.items() if k.startswith("/configurations/") and k.count("/") == 2]
    require(len(configs) == 11, "Unexpected FIT configuration count")
    for cfg in configs:
        for name in ("fdt", "kernel", "fpga", "ramdisk"):
            require(cfg[name].rstrip(b"\0").decode() in images, "Unknown FIT reference")
    require(images["fpga@1"] == (directory / "system_top.bit").read_bytes(), "Bad FPGA payload")
    require(sha(images["fpga@1"]) == "8d26cbca3f1e62bdf64e5ac5b029af091e1b34a814ca8ec059f4ca66651db5ce",
            "Unexpected routed bitstream, review the hardware binding")
    require(images["linux_kernel@1"] == (directory / "zImage").read_bytes(), "Bad kernel")
    zimage = images["linux_kernel@1"]
    header = zimage.find(b"\x1f\x8b\x08")
    require(header >= 0, "Expected gzip-compressed ARM zImage")
    kernel = zlib.decompress(zimage[header:], wbits=31)
    for tag in (b"pluto,ble-adv-rx-1.0", b"Linux version 6.1.0-btle-iio", b"ble-adv-rx\0"):
        require(tag in kernel, "Missing built-in BLE driver or kernel release")
    files = cpio_files(gzip.decompress(images["ramdisk@1"]))
    require("usr/sbin/iiod" in files and "etc/init.d/S90btle_uio" not in files, "Bad rootfs")
    for i, rev in enumerate(("", "-revb", "-revc"), start=1):
        data = images[f"fdt@{i}"]
        require(data == (directory / f"zynq-pluto-sdr{rev}.dtb").read_bytes(), "DTB mismatch")
        dt = fdt_properties(data)
        devices = [p for p in dt.values() if p.get("reg", b"")[:4] == struct.pack(">I", 0x43c00000)]
        require(len(devices) == 1 and devices[0]["compatible"] == b"pluto,ble-adv-rx-1.0\0", "AXI conflict")
        require(devices[0]["reg"] == struct.pack(">II", 0x43c00000, 4096), "Wrong window")
        require(any(b"adi,ad9363a" in p.get("compatible", b"") for p in dt.values()), "Missing AD9363")
    report = {"status": "offline verified only, no RF or boot validation",
              "sha256": sha(frm), "bytes": len(frm), "fit_configs": len(configs),
              "images": {k: sha(v) for k, v in images.items()}}
    print(json.dumps(report, indent=2))
    return report


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    report = check(directory)
    if "--write-manifest" in sys.argv[2:]:
        (directory / "verification.json").write_text(json.dumps(report, indent=2) + "\n")
    else:
        require(json.loads((directory / "verification.json").read_text()) == report, "Manifest mismatch")
