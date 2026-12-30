#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build only the optional module for the Dec 19 isolation kernel in RAM.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
fw=${PLUTOSDR_FW_DIR:-/root/src/plutosdr-fw-v0.39}
src="$root/BTLE/firmware/pluto/iio"
out="$root/build/nano-ram"
if [[ ${1-} == --spi-iq ]]; then
    src="$root/build/nano-spi-iq-r3/driver"
    out="$src"
elif [[ ${1-} == --link ]]; then
    src="$root/build/nano-link-v2/driver"
    out="$src"
    python3 "$root/fpga/link/kernel.py"
elif [[ ${1-} == --scan ]]; then
    src="$root/build/nano-scan/driver"
    out="$src"
    python3 "$root/fpga/scan/stage_driver.py"
fi
k="$fw/linux"
test "$(cat "$k/include/config/kernel.release")" = 6.1.0-23073-gf3da30df6004-dirty
echo "84675f9308b654e7b27879493960f40d0f678e4d8f641b2b1de728e20caf3d75  $k/arch/arm/boot/zImage" | sha256sum -c -
test -s "$k/vmlinux.symvers"
for feature in MODULES MODVERSIONS IIO IIO_BUFFER IIO_KFIFO_BUF; do
    grep -qx "CONFIG_$feature=y" "$k/.config"
done
work=$(mktemp -d "${TMPDIR:-/tmp}/pluto-ram-module.XXXXXXXX")
mkdir "$work"/{mod,kernel}
# Preserve the exact original kernel build, including generated headers and CRCs.
rsync -a --exclude='/.git' "$k/" "$work/kernel/"
cp "$work/kernel/vmlinux.symvers" "$work/kernel/Module.symvers"
cp "$src/Makefile" "$src/ble_adv_rx.c" "$work/mod/"
export ARCH=arm CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
make -C "$work/kernel" KERNELRELEASE="$(cat "$k/include/config/kernel.release")" modules_prepare
make -C "$work/kernel" M="$work/mod" W=1 modules
ko="$work/mod/ble_adv_rx.ko"
"${CROSS_COMPILE}strip" --strip-debug "$ko"
"${CROSS_COMPILE}readelf" -p .modinfo "$ko" | grep -F 'vermagic=6.1.0-23073-gf3da30df6004-dirty '
"${CROSS_COMPILE}readelf" -SW "$ko" | grep -F '__versions'
mkdir -p "$out"
cp "$ko" "$out/"
sha256sum "$src/ble_adv_rx.c" "$out/ble_adv_rx.ko" | tee "$out/driver.sha256"
