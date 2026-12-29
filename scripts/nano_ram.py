# SPDX-License-Identifier: Apache-2.0
"""Bring up the Nano BLE core on the December isolation kernel, in RAM only.

Only use with the matching CLG400 NANO. A power cycle returns the board to
the existing boot image. No boot configuration, USB drive or flash writes.
"""
import argparse
import hashlib
import time

from nano_console import Console
from nano_verify import RAM, check_fpga, module_check, read_meta

MANAGER = "/sys/class/fpga_manager/fpga0"
PLATFORM = "/sys/bus/platform"
RECEIVER = "43c00000.btle_rx"
RF = "/sys/bus/spi/devices/spi0.0"
DEV = f"{PLATFORM}/devices/{RECEIVER}"
SPI = "/sys/bus/spi/drivers/ad9361"
DMA = f"{PLATFORM}/drivers/dma-axi-dmac"
NAMES = "cat /sys/bus/iio/devices/iio:device*/name"


def preflight(board):
    board.check_image()
    if board.run(f"cat {MANAGER}/state") != "operating":
        raise RuntimeError("FPGA manager is not idle")
    if board.run(f"cat {DEV}/of_node/reg | hexdump -v -e '1/1 \"%02x\"'") != "43c0000000001000":
        raise RuntimeError("Wrong AXI register range")
    board.run(f"test ! -L {DEV}/driver && test ! -L {RF}/driver && test ! -d /sys/module/ble_adv_rx")
    board.run(f"test -e {DMA}/7c400000.dma && test -e {DMA}/7c420000.dma")
    board.run("test ! -L /sys/bus/platform/devices/79020000.cf-ad9361-lpc/driver"
              " && test ! -L /sys/bus/platform/devices/79024000.cf-ad9361-dds-core-lpc/driver")
    board.run("test \"$(cat /proc/sys/kernel/modules_disabled)\" = 0")
    if "xadc" not in board.run(NAMES).splitlines():
        raise RuntimeError("Unexpected IIO inventory")
    print("Isolation kernel, FIT, RAM mounts, FPGA manager and idle peripherals verified.")


def refresh_iiod(board):
    # libiio 0.26 keeps the FunctionFS control fd across SIGUSR1 and opens
    # a fresh local context. Never stop USB or restart the composite gadget.
    pid = board.run("pidof iiod")
    if not pid.isdigit() or int(pid) <= 1 or board.run(f"readlink /proc/{pid}/exe") != "/usr/sbin/iiod":
        raise RuntimeError("Cannot identify the running iiod")
    board.run(f"kill -USR1 {pid}")
    time.sleep(1)
    board.run(f"test -d /proc/{pid} && test -e /dev/iio_ffs/ep0")


def bind_radio(board):
    for dev in ("7c400000.dma", "7c420000.dma"):
        board.run(f"echo {dev} > {DMA}/bind && test -L {DMA}/{dev}")
    board.run(f"echo spi0.0 > {SPI}/bind", seconds=20)
    board.run("for d in /sys/bus/iio/devices/iio:device*; do "
              "if [ \"$(cat $d/name)\" = ad9361-phy ]; then "
              "echo 1 > $d/out_altvoltage1_TX_LO_powerdown && "
              "test \"$(cat $d/out_altvoltage1_TX_LO_powerdown)\" = 1; exit $?; fi; done; exit 1")
    for _ in range(20):
        names = board.run(NAMES).splitlines()
        if {"ad9361-phy", "cf-ad9361-lpc", "cf-ad9361-dds-core-lpc"} <= set(names):
            print("RF and DMA devices:", ", ".join(names), flush=True)
            return
        time.sleep(0.25)
    raise RuntimeError(f"Incomplete IIO inventory after binding AD9363: {names}")


def load_ble_driver(board, module):
    # Driver probe does not access AXI. Enabling a buffer later checks the ID/ABI.
    board.run(f"insmod {module}")
    board.run(f"echo ble-adv-rx > {DEV}/driver_override")
    board.run(f"echo {RECEIVER} > {PLATFORM}/drivers/ble-adv-rx/bind")
    board.run(f"test -L {DEV}/driver; grep -qs '^ble-adv-rx$' /sys/bus/iio/devices/iio:device*/name")
    print("IIO devices:", ", ".join(board.run(NAMES).splitlines()), flush=True)
    refresh_iiod(board)


def verified_payload():
    info, _, pl = check_fpga()
    driver = module_check()
    info["module_sha256"] = hashlib.sha256(driver).hexdigest()
    if info != read_meta(RAM / "verified.json") or pl != (RAM / "nano-pl.bin").read_bytes():
        raise RuntimeError("Run scripts/nano_verify.py on the final matching artifacts")
    return pl, driver


def load(board, pl, driver):
    preflight(board)
    module = board.upload(driver, "ble_adv_rx.ko")
    firmware = board.upload(pl, "nano-pl.bin")
    name = firmware.split("/")[-1]
    dest = "/lib/firmware/" + name
    board.run(f"test ! -e {dest} && test ! -L {dest} && cp {firmware} {dest}")
    if board.run(f"sha256sum {dest}").split()[0] != hashlib.sha256(pl).hexdigest():
        raise RuntimeError("Incorrect RAM image")
    print("Staged FPGA and kernel module in volatile RAM. SHA-256 verified.", flush=True)
    # Isolation image has no RF bound. Detach dormant PL clients before
    # resetting the fabric. The Nano has no external ADM1177.
    xiic = f"{PLATFORM}/drivers/xiic-i2c"
    board.run(f"if [ -L {xiic}/41600000.i2c ]; then echo 41600000.i2c > {xiic}/unbind; fi")
    for dev in ("7c400000.dma", "7c420000.dma"):
        board.run(f"echo {dev} > {DMA}/unbind && test ! -L {DMA}/{dev}")
    board.run(f"echo {name} > {MANAGER}/firmware", seconds=15)
    if board.run(f"cat {MANAGER}/state") != "operating":
        raise RuntimeError("FPGA manager reported a load failure")
    print("PL configured, checking the AD9363.", flush=True)
    bind_radio(board)
    load_ble_driver(board, module)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM19")
    parser.add_argument("--load", action="store_true", help="load verified Nano PL and IIO module into RAM")
    args = parser.parse_args()
    if args.load:
        payload = verified_payload()
    with Console(args.port) as board:
        if args.load:
            load(board, *payload)
        else:
            preflight(board)


if __name__ == "__main__":
    main()
