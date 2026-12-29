#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/../.."
out="$PWD/build/nano-spi-iq-r3/driver"
src="$PWD/BTLE/firmware/pluto/iio"
mkdir -p "$out"
cp "$src/Makefile" "$out/"
sed -e '/^struct ble_rx {/a\    u32 probe_result;' \
    -e '/^static DEVICE_ATTR_RW(channel);/r fpga/spi_iq/rx_probe.inc' \
    -e '/^static struct attribute \*ble_attrs\[\] = {/a\    &dev_attr_rx_probe.attr,' \
    -e 's/resource_size(res) < BTLE_REG_HEAD_WORD0 + 4 \* BTLE_SLOT_WORDS/resource_size(res) < PROBE_REG + 4/' \
    "$src/ble_adv_rx.c" > "$out/ble_adv_rx.c"
bash scripts/build_nano_ram_driver.sh --spi-iq
