# SPDX-License-Identifier: Apache-2.0
"""Extend the unmodified BLE IIO driver only in the scan build."""
from pathlib import Path
import shutil

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
SRC = ROOT / "BTLE/firmware/pluto/iio"
OUT = ROOT / "build/nano-scan/driver"


def generate():
    src = (SRC / "ble_adv_rx.c").read_text()
    probe = (HERE.parent / "spi_iq/rx_probe.inc").read_text()
    scan = (HERE / "scan_driver.inc").read_text()
    scan = scan.replace("/* RADIO_SESSION */", (HERE / "radio_session.inc").read_text())
    types, functions = scan.split("static int scan_drain(", 1)
    for anchor, value in [
        ("struct ble_rx {", types + "struct ble_rx {\n    u32 probe_result, scan_last_ch;\n    struct scan_result scan;\n    struct scan_stream live;"),
        ("writel(0, rx->regs + BTLE_REG_IRQ_ENABLE);",
         "if (rx->live.mask)\n\t\treturn scan_stream_enable(indio);\n\twritel(0, rx->regs + BTLE_REG_IRQ_ENABLE);"),
        ("kthread_stop(rx->thread);",
         "if (rx->live.mask)\n\t\treturn scan_stream_disable(indio);\n\tkthread_stop(rx->thread);"),
        ("WRITE_ONCE(rx->channel, channel);",
         "WRITE_ONCE(rx->live.mask, 0);\n\tWRITE_ONCE(rx->channel, channel);"),
        ("static DEVICE_ATTR_RW(channel);", probe + "\nstatic int scan_drain(" + functions +
         "\nstatic DEVICE_ATTR_RW(channel);"),
        ("&dev_attr_channel.attr,", "&dev_attr_channel.attr,\n    &dev_attr_rx_probe.attr,\n    &dev_attr_scan_test.attr,\n    &dev_attr_scan_stream_v2.attr,\n    &dev_attr_fixed_stream_v2.attr,\n    &dev_attr_scan_stream_id.attr,"),
        ("resource_size(res) < BTLE_REG_HEAD_WORD0 + 4 * BTLE_SLOT_WORDS", "resource_size(res) < SC_CLEAR + 4"),
    ]:
        if src.count(anchor) != 1:
            raise ValueError(f"Unexpected IIO driver: {anchor}")
        src = src.replace(anchor, value)
    return src


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(SRC / "Makefile", OUT / "Makefile")
    (OUT / "ble_adv_rx.c").write_bytes(generate().encode())
