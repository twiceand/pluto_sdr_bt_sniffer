# SPDX-License-Identifier: Apache-2.0
"""Check the packaged NANO kernel, rootfs, board description, and FPGA offline."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import struct
import zlib

from nano_verify import BUILD, RAM, check_fpga, read_meta, sha
from verify_candidate import cpio_files, fdt_properties, require


def check(fit):
    payload = fit.read_bytes()
    require(len(payload) < 0x1e00000 and struct.unpack_from(">I", payload, 4)[0] == len(payload),
            "Bad FIT length or larger than firmware partition")
    props = fdt_properties(payload)
    source = BUILD / "nano-linux"
    inputs = read_meta(source / "verification.json")
    files = {}
    for name in ("zImage", "rootfs.cpio.gz", "zynq-pluto-sdr.dtb"):
        files[name] = (source / name).read_bytes()
        require(sha(files[name]) == inputs["sha256"][name], f"Modified Linux build: {name}")
    info, bit, _ = check_fpga()
    require(info["bit_sha256"] == read_meta(RAM / "verified.json")["bit_sha256"], "Unexpected PL")
    expected = {"linux_kernel@1": files["zImage"], "ramdisk@1": files["rootfs.cpio.gz"],
                "fpga@1": bit, **{f"fdt@{i}": files["zynq-pluto-sdr.dtb"] for i in (1, 2, 3)}}
    require(set(k[8:] for k in props if k.startswith("/images/") and k.count("/") == 2)
            == set(expected), "FIT images differ")
    for name, image in expected.items():
        node = "/images/" + name
        require(props[node]["data"] == image, f"FIT payload changed: {name}")
        if not name.startswith("fdt@"):
            digest = props[node + "/hash@1"]
            require(digest["algo"] == b"md5\0" and
                    hashlib.md5(image, usedforsecurity=False).digest() == digest["value"],
                    f"Bad payload checksum: {name}")
    for i in range(11):
        cfg = props[f"/configurations/config@{i}"]
        dtb = 1 if i == 0 else 3 if i == 8 else 2
        for prop, image in (("kernel", "linux_kernel@1"), ("fpga", "fpga@1"),
                            ("ramdisk", "ramdisk@1"), ("fdt", f"fdt@{dtb}")):
            require(cfg[prop] == image.encode() + b"\0", f"Bad {prop} in config@{i}")
    tree = fdt_properties(files["zynq-pluto-sdr.dtb"])
    require(tree["/"]["model"] == b"PlutoSDR Nano (Z7010/AD9363)\0", "Wrong board")
    node = tree["/amba/spi@e0006000/ad9361-phy@0"]
    require(node["compatible"] == b"adi,ad9363a\0" and node["reset-gpios"][4:] == struct.pack(">II", 67, 0),
            "Bad AD9363 binding")
    devices = [p for p in tree.values() if p.get("reg", b"")[:4] == bytes.fromhex("43c00000")]
    require(len(devices) == 1 and devices[0]["compatible"] == b"pluto,ble-adv-rx-1.0\0",
            "Conflicting packet driver")
    kernel = files["zImage"]
    offset = kernel.find(b"\x1f\x8b\x08")
    require(offset >= 0, "Missing compressed zImage")
    raw = zlib.decompress(kernel[offset:], wbits=31)
    for tag in (b"Linux version 6.1.0-nano-ble-iio", b"pluto,ble-adv-rx-1.0", b"ble-adv-rx\0"):
        require(tag in raw, "NANO kernel/driver missing")
    rootfs = cpio_files(gzip.decompress(files["rootfs.cpio.gz"]))
    require("usr/sbin/iiod" in rootfs and "etc/init.d/S90btle_uio" not in rootfs,
            "Missing USB IIO or competing UIO service")
    return {"scope": "Nano CLG400 offline FIT only, no boot validation", "sha256": sha(payload),
            "bytes": len(payload), "configs": 11, "images": {k: sha(v) for k, v in expected.items()}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fit", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    report = check(args.fit)
    manifest = args.fit.with_suffix(".json")
    if args.write:
        manifest.write_text(json.dumps(report, indent=2) + "\n")
    else:
        require(read_meta(manifest) == report, "Manifest mismatch")
    print(json.dumps(report, indent=2))
