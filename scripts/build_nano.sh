#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Nano kernel, one DTB, and initramfs only. Never touches the board or bootloader.
set -euo pipefail
root=$(cd "$(dirname "$0")/.." && pwd)
fw=${PLUTOSDR_FW_DIR:-/root/src/plutosdr-fw-v0.39}
nano="$root/BTLE/firmware/pluto/nano"
iio="$root/BTLE/firmware/pluto/iio"
out="$root/build/nano-linux"
original="$fw/buildroot/output/images/rootfs.cpio.gz"
test "$(git -C "$fw/linux" rev-parse HEAD)" = f3da30df60047dc5a0b8fa8c640be774e0f784d9
test -s "$original"
for feature in IIO IIO_BUFFER IIO_KFIFO_BUF SPI_ZYNQ_QSPI SPI_CADENCE AD9361 MTD_SPI_NOR USB_CHIPIDEA_UDC; do
    grep -qx "CONFIG_$feature=y" "$fw/linux/.config"
done
work=$(mktemp -d "${TMPDIR:-/tmp}/pluto-nano.XXXXXXXX")
echo "Isolated kernel and DT build: $work"
mkdir -p "$work"/{linux,images}
cd "$work"
rsync -a --exclude='/.git' "$fw/linux/" linux/
cp "$iio/ble_adv_rx.c" linux/drivers/iio/
echo 'obj-y += ble_adv_rx.o' >> linux/drivers/iio/Makefile
dts=linux/arch/arm/boot/dts
cp "$iio/ble-adv-rx.dtsi" "$nano/zynq-pluto-nano.dts" "$dts/"
nor=linux/drivers/mtd/spi-nor
cp "$nano/w25q256-uid.h" "$nor/"
sed -i '/^static int spi_nor_probe(struct spi_mem \*spimem)$/i #include "w25q256-uid.h"
        s/^\s*spi_nor_debugfs_register(nor);$/\tpluto_nano_uid(nor);\n&/
' "$nor/core.c"
test "$(grep -c 'pluto_nano_uid(nor);' "$nor/core.c")" -eq 1
export ARCH=arm CROSS_COMPILE=${CROSS_COMPILE:-arm-linux-gnueabihf-}
export LOCALVERSION=-nano-ble-iio DTC_FLAGS=-@
export KBUILD_BUILD_USER=pluto KBUILD_BUILD_HOST=nano KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP='2026-01-01 00:00:00 UTC'
make -C linux -j"${JOBS:-10}" zImage zynq-pluto-nano.dtb
grep -Eq ' [tT] ble_probe$' linux/System.map
cp linux/arch/arm/boot/zImage images/
# Keep the /amba path expected by the v0.39 U-Boot DT fixups.
dtc -q -@ -I dtb -O dts "$dts/zynq-pluto-nano.dtb" |
    sed 's/axi {/amba {/g; s|"/axi/|"/amba/|g' | dtc -q -@ -I dts -O dtb -o images/zynq-pluto-sdr.dtb
python3 "$nano/prepare.py" "$original" images
mkdir -p "$out"
cp images/{zImage,zynq-pluto-sdr.dtb,rootfs.cpio.gz,verification.json} "$out/"
echo "Nano Linux inputs only, no FIT or flashing: $out"
