# SPDX-License-Identifier: Apache-2.0
"""RX-only PS reference for the scan engine. No profile data in flash."""
from contextlib import contextmanager
import json
import time
from pathlib import Path

from doctor import host, choose_usb
from .pluto import LO, _stream, _write, tune
from .records import Record, RECORD, DATA


def save(attrs, slot):
    attrs["fastlock_save"].value = str(slot)
    idx, words = attrs["fastlock_save"].value.strip().split()
    values = bytes(map(int, words.split(",")))
    if int(idx) != slot or len(values) != 16:
        raise RuntimeError("invalid RX profile readback")
    return values


def recall(phy, slot):
    attrs = phy.find_channel("altvoltage0", True).attrs
    attrs["fastlock_recall"].value = str(slot)
    time.sleep(0.010)  # PS functional test only; not a PL latency measurement
    status = phy.reg_read(0x25a)
    locks = [phy.reg_read(0x247) for _ in range(3)]
    if status != (slot << 5 | 1) or any(x == 255 or not x & 2 for x in locks):
        raise RuntimeError(f"slot {slot}: setup={status:#x}, lock={locks}")
    return status


@contextmanager
def profiles(phy, rx):
    attrs = phy.find_channel("altvoltage0", True).attrs
    tx = phy.find_channel("altvoltage1", True).attrs["powerdown"]
    if phy.reg_read(0x037) != 10 or phy.reg_read(0x25a) != 0 or tx.value.strip() != "1":
        raise RuntimeError("expected idle Nano with RX fast lock disabled and TX off")
    freq = attrs["frequency"]
    original = int(freq.value)
    selector = int(attrs["fastlock_save"].value.split()[0])
    old = {}
    changed = []
    try:
        with tune(phy, rx, 37):
            try:
                for slot in range(3):
                    old[slot] = save(attrs, slot)
                calibrated = []
                for slot in range(3):
                    _write(freq, LO[37 + slot], tolerance_hz=10)
                    time.sleep(0.010)
                    changed.append(slot)
                    attrs["fastlock_store"].value = str(slot)
                    calibrated.append(save(attrs, slot))
                if len({p[:5] for p in calibrated}) != 3:
                    raise RuntimeError("RX profiles do not have distinct divider words")
                yield calibrated
            finally:
                # Force an ordinary rate change even if the clock cache already
                # reports the target. This invokes the driver's unprepare path.
                if changed:
                    _write(freq, LO[38], tolerance_hz=10)
                    _write(freq, LO[37], tolerance_hz=10)
                    if phy.reg_read(0x25a):
                        raise RuntimeError("RX Fast Lock did not exit; check the board")
                    for slot in changed:
                        attrs["fastlock_load"].value = f"{slot} " + ",".join(map(str, old[slot]))
                        if save(attrs, slot) != old[slot]:
                            raise RuntimeError(f"profile {slot} restoration failed")
    finally:
        attrs["fastlock_save"].value = str(selector)
        if abs(int(freq.value) - original) > 10 or phy.reg_read(0x25a) or tx.value.strip() != "1":
            raise RuntimeError("RX LO / Fast Lock / TX state not restored")


def pack(words):
    return int.from_bytes(bytes(p[15] for p in words), "little")


@contextmanager
def primed_profiles(phy, rx):
    """Handoff slot 2 and both ALC snapshots. Reclaim only after buffer close."""
    with profiles(phy, rx) as original:
        recall(phy, 2)
        lo = phy.find_channel("altvoltage0", True)
        actual = [save(lo.attrs, k) for k in range(3)]
        if any(a[:15] != b[:15] for a, b in zip(original, actual)):
            raise RuntimeError("calibration changed while preparing the scan")
        yield pack(original), pack(actual)


def count_frames(api, rx, channel):
    _write(rx.attrs["channel"], channel)
    buf = api.Buffer(rx, 4, False)
    stream = _stream(buf, rx, channel, 1.0)
    try:
        good = 0
        for chunk in stream:
            row = Record(*RECORD.unpack(chunk))
            if row.kind == DATA and not row.error():
                good += 1
        return good
    finally:
        stream.close()
        del buf


def main():
    api = host()
    ctx = api.Context(choose_usb(api.scan_contexts()))
    ctx.set_timeout(4000)
    phy, rx = ctx.find_device("ad9361-phy"), ctx.find_device("ble-adv-rx")
    scan = rx.find_channel("count0", False)
    scan.enabled = True
    rows = []
    try:
        with profiles(phy, rx) as calibrated:
            for slot in (0, 1, 2, 0):
                status = recall(phy, slot)
                current = save(phy.find_channel("altvoltage0", True).attrs, slot)
                row = dict(channel=37 + slot, setup=status, orig=calibrated[slot][15],
                           written=current[15], crc_ok=count_frames(api, rx, 37 + slot))
                print(row, flush=True)
                rows.append(row)
    finally:
        scan.enabled = False
    path = Path("build") / f"ps-fastlock-{time.time_ns()}.json"
    path.write_text(json.dumps(rows, indent=2) + "\n")
    print("PS Fast Lock restored:", path)


if __name__ == "__main__":
    main()
