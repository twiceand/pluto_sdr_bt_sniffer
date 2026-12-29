#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build a separate, unflashed IIO firmware candidate from a prepared v0.39 tree.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
fw=${PLUTOSDR_FW_DIR:-/root/src/plutosdr-fw-v0.39}
repo="$root/BTLE"
driver="$repo/firmware/pluto/iio"
out="$root/build/pluto-iio"
test "$(git -C "$fw/linux" rev-parse HEAD)" = f3da30df60047dc5a0b8fa8c640be774e0f784d9
test "$(git -C "$fw/hdl" rev-parse HEAD)" = 065c8f186ef87ff049d279ed5859ee8d97d91808
test -x "$fw/u-boot-xlnx/tools/mkimage"
test -s "$fw/buildroot/output/images/rootfs.cpio.gz"
for feature in IIO IIO_BUFFER IIO_KFIFO_BUF; do
    grep -qx "CONFIG_$feature=y" "$fw/linux/.config"
done
for src in ble_adv_rx.c ble-adv-rx.dtsi; do test -s "$driver/$src"; done
python3 "$repo/fpga/pluto/verify_candidate.py" --inputs-only
# The existing firmware checkout may contain local changes. Never build in it.
work=$(mktemp -d "${TMPDIR:-/tmp}/pluto-btle.XXXXXXXX")
echo "Isolated build: $work"
mkdir -p "$work"/{build,scripts,linux}
cd "$work"
rsync -a --exclude='/.git' "$fw/linux/" linux/
cp "$driver/ble_adv_rx.c" linux/drivers/iio/
echo 'obj-y += ble_adv_rx.o' >> linux/drivers/iio/Makefile
dts=linux/arch/arm/boot/dts
cp "$driver/ble-adv-rx.dtsi" "$dts/"
boards=(zynq-pluto-sdr zynq-pluto-sdr-revb zynq-pluto-sdr-revc)
for board in "${boards[@]}"; do
    # A single owner for 0x43c00000: do not install the UIO fragment here.
    sed -i '/^#include "pluto-btle.dtsi"/d; /^#include "zynq-pluto-sdr.dtsi"/a #include "ble-adv-rx.dtsi"' "$dts/$board.dts"
    grep -q '^#include "ble-adv-rx.dtsi"' "$dts/$board.dts"
done
export ARCH=arm CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
export LOCALVERSION=-btle-iio
export DTC_FLAGS=-@
make -C linux -j"${JOBS:-10}" zImage "${boards[@]/%/.dtb}"
grep -Eq ' [tT] ble_probe$' linux/System.map
for board in "${boards[@]}"; do
    dtc -q -@ -I dtb -O dts "$dts/$board.dtb" | sed 's/axi {/amba {/g' | dtc -q -@ -I dts -O dtb -o "build/$board.dtb"
done
cp linux/arch/arm/boot/zImage build/
cp "$fw/buildroot/output/images/rootfs.cpio.gz" build/
cp "$fw/scripts/pluto.its" scripts/
cp "$repo/fpga/pluto/out/b3/system_top.bit" build/
"$fw/u-boot-xlnx/tools/mkimage" -f scripts/pluto.its build/pluto.itb
md5sum build/pluto.itb | cut -d' ' -f1 | cat build/pluto.itb - > build/pluto.frm
python3 "$root/scripts/check_iio.py" build --write-manifest
mkdir -p "$out"
cp build/{pluto.itb,pluto.frm,verification.json,*.dtb,zImage,system_top.bit} "$out/"
echo "Offline candidate only (never flashed): $out"
