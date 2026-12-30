# SPDX-License-Identifier: Apache-2.0
"""Upgrade the idle scan module in RAM. Never reconfigure PL."""
import argparse

from serial.tools.list_ports import comports

from nano_ram import Console, DEV, MANAGER, PLATFORM, RECEIVER, refresh_iiod
from nano_verify import require, read_meta


def bind(board, path):
    board.run(f"insmod {path}")
    board.run(f"if [ ! -L {DEV}/driver ]; then echo {RECEIVER} > "
              f"{PLATFORM}/drivers/ble-adv-rx/bind; fi; test -L {DEV}/driver")
    refresh_iiod(board)


def upgrade(board, info, driver, output_dir):
    board.check_image()
    require(board.run(f"cat {MANAGER}/state") == "operating", "PL not running")
    variant = board.run(f"if test -f {DEV}/iio:device*/fixed_stream_v2; then echo fixed-v2; "
                        f"elif test -f {DEV}/iio:device*/scan_stream_v2; then echo stream-v2a; "
                        f"elif test -f {DEV}/iio:device*/scan_stream; then echo stream-v1; else echo bounded; fi")
    require(variant in ("fixed-v2", "stream-v2a", "stream-v1", "bounded"), "unknown module")
    previous = read_meta(output_dir / f"driver-{variant}/verified.json")
    require(info["ram_sha256"] == previous["ram_sha256"], "different PL; use normal RAM loading")
    board.run(f"test ! -f {DEV}/iio:device*/scan_stream_id")
    old_hash = previous["module_sha256"]
    require(old_hash != info["module_sha256"], "module already staged")
    old = f"/tmp/ble-{old_hash[:12]}-ble_adv_rx.ko"
    pl = "/lib/firmware/ble-" + info["ram_sha256"][:12] + "-nano-pl.bin"
    for path, digest in ((pl, info["ram_sha256"]), (old, old_hash)):
        require(board.run(f"sha256sum {path}").split()[0] == digest, f"Unverified RAM file: {path}")
    new = board.upload(driver, "ble_adv_rx.ko")
    board.run(f"test -L {DEV}/driver && test -f {DEV}/iio:device*/scan_test && "
              f'test "$(cat {DEV}/iio:device*/buffer/enable)" = 0 && '
              'test "$(cat /sys/module/ble_adv_rx/refcnt)" = 0')
    # The normal (non-forced) unload must also refuse an in-use module.
    board.run("rmmod ble_adv_rx && test ! -d /sys/module/ble_adv_rx")
    try:
        bind(board, new)
        board.run(f"test -f {DEV}/iio:device*/scan_stream_v2 && test -f {DEV}/iio:device*/scan_stream_id")
    except Exception:
        if board.run("test -d /sys/module/ble_adv_rx && echo yes || echo no") == "yes":
            board.run("rmmod ble_adv_rx")
        bind(board, old)
        print("Restored previous scan module.")
        raise
    print("SCAN_STREAM_READY: IIO driver updated in RAM; FPGA unchanged.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port")
    args = parser.parse_args()
    # Only the hardware workflow needs the separately restored BTLE build tools.
    import nano_spi_iq as check
    from fpga.scan.build_scan import OUT

    ports = [p.device for p in comports() if (p.vid, p.pid) == (0x0456, 0xb673)]
    require(args.port in ports if args.port else len(ports) == 1, "Select a unique Pluto console")
    check.OUT = OUT
    check.DRIVER = OUT / "driver"
    info, _, driver = check.verify(scan=True)
    require(info == read_meta(OUT / "verified.json") and b"scan_stream_v2\0" in driver,
            "Verify the continuous scan module first")
    with Console(args.port or ports[0]) as board:
        upgrade(board, info, driver, OUT)
