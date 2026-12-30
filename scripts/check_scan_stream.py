# SPDX-License-Identifier: Apache-2.0
"""Verify the installed extcap with TShark; check real RX state after stop."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
import json
import subprocess
import time

from check_live import COUNTERS, RF, ROOT, tool
from host.pluto import iio_context


def state():
    _, ctx = iio_context()
    phy = ctx.find_device("ad9361-phy")
    rx = ctx.find_device("ble-adv-rx")
    if not phy or not rx or "scan_stream_v2" not in rx.attrs:
        raise RuntimeError("Need the board-managed continuous scan module")
    armed = int(rx.attrs["scan_stream_v2"].value)
    if armed:
        return {"armed": armed}
    return dict(armed=0, lo=int(phy.find_channel("altvoltage0", True).attrs["frequency"].value),
                tx_off=int(phy.find_channel("altvoltage1", True).attrs["powerdown"].value),
                fastlock=phy.reg_read(0x25a), counts={k: int(rx.attrs[k].value) for k in COUNTERS})


def inspect(path, channels):
    reverse = {value: ch for ch, value in RF.items()}
    fields = ["frame.time_epoch", "btle_rf.channel", "btle.crc", "_ws.malformed"]
    rows = subprocess.check_output([tool("tshark"), "-r", path, "-T", "fields",
                                    *(x for key in fields for x in ("-e", key))],
                                   text=True, timeout=30).splitlines()
    counts, last = Counter(), Decimal(0)
    for row in rows:
        stamp, rf, crc, malformed = row.split("\t")
        if rf not in reverse or not crc or malformed or Decimal(stamp) < last:
            raise RuntimeError(f"Bad RF record or timestamp in {path}")
        counts[reverse[rf]] += 1
        last = Decimal(stamp)
    if set(counts) != set(channels):
        raise RuntimeError(f"Expected {channels}, decoded {counts}")
    return dict(counts)


def main():
    before = state()
    if before["armed"] or before["fastlock"] or not before["tx_off"]:
        raise RuntimeError(f"Radio not idle: {before}")
    out = ROOT / "build" / datetime.now().strftime("s5-%Y%m%d-%H%M%S")
    out.mkdir(parents=True)
    print(out, flush=True)
    results = {}
    for name, channels, options in [
        ("auto", [37, 38, 39], []),
        ("mask5", [37, 39], ["-o", "extcap.pluto_ble_scan.scanmask:5",
                             "-o", "extcap.pluto_ble_scan.dwellms:20"]),
        ("fixed", [37], ["-o", "extcap.pluto_ble.channel:37"]),
    ]:
        interface = "pluto_ble" if name == "fixed" else "pluto_ble_scan"
        path = out / (name + ".pcapng")
        subprocess.run([tool("tshark"), "-i", interface, *options, "-a", "duration:6",
                        "-w", path], timeout=30, check=True)
        after = state()
        deadline = time.monotonic() + 6
        while after["armed"] and time.monotonic() < deadline:
            time.sleep(0.15)
            after = state()
        results[name] = dict(after=after)
        print(name, after, flush=True)
        (out / "results.json").write_text(json.dumps(results, indent=2))
        if after["armed"] or after["fastlock"] or not after["tx_off"]:
            raise RuntimeError("PS radio control not restored")
        if abs(after["lo"] - before["lo"]) > 10:
            raise RuntimeError("RX LO changed after stop")
        results[name]["frames"] = inspect(path, channels)
        print(results[name]["frames"], flush=True)
        (out / "results.json").write_text(json.dumps(results, indent=2))
        if any(after["counts"][k] for k in ("queue_drops", "host_drops", "fault", "io_errors", "iq_overflows")):
            raise RuntimeError("Capture fault or dropped IIO records")
    print("S5_CHANNELS_AND_HANDOFF_PASS", out)


if __name__ == "__main__":
    main()
