#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Produce only an offline NANO FIT. No flash transport or bootloader image.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
fw=${PLUTOSDR_FW_DIR:-/root/src/plutosdr-fw-v0.39}
images="$root/build/nano-linux"
dest="$root/build/nano-iio"
mkimage="$fw/u-boot-xlnx/tools/mkimage"
test -x "$mkimage"
test -s "$root/build/nano-ram/verified.json"
work=$(mktemp -d "${TMPDIR:-/tmp}/nano-fit.XXXXXXXX")
cd "$work"
mkdir scripts build
# Match the legacy config table (the connected U-Boot selects config@1).
# Every entry must resolve to the very same CLG400 NANO board definition.
cp "$fw/scripts/pluto.its" scripts/
cp "$images/zImage" "$images/rootfs.cpio.gz" build/
for suffix in "" "-revb" "-revc"; do
    cp "$images/zynq-pluto-sdr.dtb" "build/zynq-pluto-sdr${suffix}.dtb"
done
cp "$root/build/nano-hdl/b3/system_top.bit" build/
"$mkimage" -f scripts/pluto.its build/pluto-nano.itb
python3 -B "$root/scripts/check_nano_fit.py" build/pluto-nano.itb --write
mkdir -p "$dest"
cp build/{pluto-nano.itb,pluto-nano.json} "$dest/"
echo "Experimental FIT only: $dest/pluto-nano.itb"
