# SPDX-License-Identifier: Apache-2.0
"""Run the bounded FPGA scan test. No per-hop IIO writes or packet payloads."""
import argparse
import json
from pathlib import Path
import time
from doctor import host, choose_usb
from .fastlock import profiles, recall, save


def pack(words):
    return int.from_bytes(bytes(p[15] for p in words), "little")


def parse(text):
    status, hops, ch37, ch38, ch39, sample, total, gaps, tags, backwards = map(int, text.split())
    db = (sample & 255) - (256 if sample & 128 else 0)
    if (status >> 24 != 0x54 or (status & 0xf000f) != 1 or hops < 90 or
            not sample & 0x4000 or (sample >> 8 & 63) not in (37, 38, 39) or
            gaps or tags or backwards or total < ch37 + ch38 + ch39):
        raise RuntimeError(f"scan status or continuity failure: {text}")
    return dict(hops=hops, good=[ch37, ch38, ch39], records=total,
                last_channel=(sample >> 8) & 63, last_dbfs=db,
                gaps=gaps, wrong_epoch=tags, timestamp_backwards=backwards)


def scan(api, ctx, trim_hz):
    phy = ctx.find_device("ad9361-phy")
    rx = ctx.find_device("ble-adv-rx")
    if not phy or not rx or "scan_test" not in rx.attrs:
        raise RuntimeError("Scan image and driver required. R3 is not a scan image.")
    if len(trim_hz) != 3 or any(abs(x) > 250000 for x in trim_hz):
        raise ValueError("specify three signed corrections within +/-250 kHz")
    steps = [round(f * (1 << 24) / 8000000) for f in trim_hz]
    attr = rx.attrs["scan_test"]
    with profiles(phy, rx) as original:
        recall(phy, 2)
        lo = phy.find_channel("altvoltage0", True)
        actual = [save(lo.attrs, k) for k in range(3)]
        if any(a[:15] != b[:15] for a, b in zip(original, actual)):
            raise RuntimeError("calibration changed while preparing the scan")
        try:
            attr.value = " ".join(map(str, [pack(original), pack(actual), *steps]))
        except OSError:
            print("Scan failure counters:", attr.value)
            raise
        result = parse(attr.value)
        result["trim_hz"] = trim_hz
        for key in ("queue_drops", "iq_overflows", "fault"):
            result[key] = int(rx.attrs[key].value)
            if result[key]:
                raise RuntimeError(f"{key}: {result[key]}")
    return result


def reconcile(row):
    if row["fpga_good"] != sum(row["good"]):
        raise RuntimeError(f"channel CRC-good counts disagree with FPGA: {row}")
    if row["records"] != row["fpga_good"] + row["fpga_bad"]:
        raise RuntimeError(f"unaccounted FPGA records: {row}")


def repeat_scans(api, ctx, trim_hz, runs, path):
    """Exercise complete start/stop cycles, not a single continuous dwell train."""
    rx = ctx.find_device("ble-adv-rx")
    totals = dict(runs=0, hops=0, records=0, good=[0, 0, 0], fpga_bad=0)
    with path.open("x", encoding="utf-8") as log:
        for index in range(1, runs + 1):
            try:
                row = scan(api, ctx, trim_hz)
                row.update(run=index, fpga_good=int(rx.attrs["rx_good"].value),
                           fpga_bad=int(rx.attrs["rx_bad"].value))
            except (RuntimeError, ValueError, OSError) as exc:
                print(json.dumps(dict(run=index, error=str(exc))), file=log, flush=True)
                raise
            print(json.dumps(row), file=log, flush=True)
            reconcile(row)
            if not all(row["good"]):
                raise RuntimeError(f"missing channel coverage in run {index}: {path}")
            totals["runs"] += 1
            for key in ("hops", "records", "fpga_bad"):
                totals[key] += row[key]
            for k, good in enumerate(row["good"]):
                totals["good"][k] += good
    return totals


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trim-hz", nargs=3, type=int, default=[0, 0, 0])
    parser.add_argument("--runs", type=int, default=1, help="independent 90-window scans")
    args = parser.parse_args()
    if args.runs < 1:
        parser.error("--runs must be positive")
    api = host()
    ctx = api.Context(choose_usb(api.scan_contexts()))
    ctx.set_timeout(6000)
    if args.runs > 1:
        path = Path("build") / f"scan-repeat-{time.time_ns()}.jsonl"
        print("Logging scan counters:", path, flush=True)
        print("PL_REPEAT_PASS", repeat_scans(api, ctx, args.trim_hz, args.runs, path))
        raise SystemExit(0)
    result = scan(api, ctx, args.trim_hz)
    path = Path("build") / f"pl-scan-{time.time_ns()}.json"
    path.write_text(json.dumps(result, indent=2) + "\n")
    if not all(result["good"]):
        raise RuntimeError(f"not all channels have a CRC-good frame: {path}")
    print("PL_SCAN_PASS", path, result)
